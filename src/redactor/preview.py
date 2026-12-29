import threading
from bisect import bisect_left, bisect_right
from collections import OrderedDict
import cv2 as cv
import numpy as np
from PySide6.QtCore import QThread, Signal
from .accelerate import device, preview_gpu
from .media import frames, pixels
from .decode import HardwareReader
from .proxy import small_image
from .core import render, geometry


class SeekHistory:
    """Retain decoded YUV frames near a seek without converting skipped frames to RGB."""

    budget = 96 << 20

    def __init__(self):
        self.frames = OrderedDict()
        self.targets = OrderedDict()
        self.size = 0

    def visit(self, n):
        self.frames.move_to_end(n)
        self.targets[n] = None
        self.targets.move_to_end(n)
        if len(self.targets) > 3:
            self.targets.popitem(last=False)

    def remember(self, n, frame, target=False):
        size = sum(p.buffer_size for p in frame.planes)
        if size > self.budget:
            return
        if n in self.frames:
            self.size -= self.frames.pop(n)[1]
        self.frames[n] = (frame, size)
        if target:
            self.visit(n)
        self.size += size
        while len(self.frames) > 32 or self.size > self.budget:
            # Keep the last few landing frames when crossing distant GOPs.
            evict = next((k for k in self.frames if k not in self.targets and k != n), None)
            if evict is None:
                evict = next(iter(self.frames))
            self.targets.pop(evict, None)
            self.size -= self.frames.pop(evict)[1]

    def start(self, m, n):
        # Stay in the target GOP so retaining earlier frames never adds a seek.
        i = bisect_right(m["keys"], m["pts"][n])
        key = bisect_left(m["pts"], m["keys"][i - 1]) if i else 0
        capacity = min(32, self.budget // (m["width"] * m["height"] * 3 // 2))
        return max(key, n - max(0, capacity - 1))


class Decoder(QThread):
    ready = Signal(int, object, str)
    backend = Signal(str)
    decoding = Signal(str)

    def __init__(self, parent, cache=None):
        super().__init__(parent)
        self.condition = threading.Condition()
        self.task = None
        self.quick_task = None
        self.quick_thread = None
        self.finished_token = 0
        self.closed = False
        self.serial = 0
        self.cache = cache
        self.warm = False
        self.media = None

    def request(self, m, n, tracks, revision, dragging, playing, gpu):
        # Resolve only the visible shapes before crossing the thread boundary.
        nearby = min(round(n / self.cache.stride), len(self.cache.entries) - 1) * self.cache.stride
        layers = {}
        for k in {n, nearby}:
            if k < 0:
                continue
            layers[k] = []
            for t in tracks:
                if t["enabled"]:
                    p = geometry(t, k, m["pts"])
                    if p is not None:
                        layers[k].append(dict(t, overrides={str(k): p}))
        with self.condition:
            self.serial += 1
            task = (self.serial, m, n, layers, revision, dragging, playing, gpu)
            cached = not playing and nearby >= 0 and self.cache.buffer is not None
            self.quick_task = task if cached else None
            self.task = None if cached and dragging else task
            if cached and self.quick_thread is None:
                self.quick_thread = threading.Thread(target=self.quick_loop)
                self.quick_thread.start()
            self.condition.notify_all()
        if not self.isRunning():
            self.start()

    def quick_loop(self):
        # JPEG previews must not queue behind a seek, a GPU probe or a driver flush.
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.quick_task is not None)
                if self.closed:
                    return
                task = self.quick_task
                self.quick_task = None
            token, m, n, layers, revision, dragging, _, _ = task
            try:
                k, frame = self.cache.read(n, m["rotation"])
                size = (m["width"], m["height"])
                painted = render(frame, layers[k], k, m["pts"], source_size=size)
            except Exception:
                with self.condition:
                    if dragging and token == self.serial:
                        self.task = task
                        self.condition.notify_all()
                continue
            with self.condition:
                if token == self.serial and token != self.finished_token:
                    self.ready.emit(token, (k, frame, painted, True, revision), "")

    def shutdown(self):
        with self.condition:
            self.serial += 1
            self.closed = True
            self.condition.notify_all()
        self.wait()
        if self.quick_thread:
            self.quick_thread.join()
        if self.cache:
            self.cache.close()

    def run(self):
        stream = None
        pos = -1
        recent = SeekHistory()
        reader = HardwareReader()
        mode = None

        def configure(m, gpu):
            nonlocal stream, mode
            if mode == gpu:
                return
            stream = None
            mode = gpu
            hw = reader.select(m, gpu, lambda: self.closed)
            desc = "CPU 回退" if gpu and reader.auto is not False else "CPU"
            self.decoding.emit(hw.upper() if hw else desc)

        name = device() if self.warm else None
        auto = preview_gpu() if self.warm == "auto" and name else None
        backend = None
        if self.warm:
            backend = "CPU" if auto is False else name
            self.backend.emit(backend)
            if self.media is not None:
                configure(self.media, self.warm)

        def cancelled():
            return token != self.serial

        def deliver(k, frame, proxy):
            nonlocal name, auto, backend
            if cancelled():
                return
            if gpu and name is None:
                name = device()
            if gpu == "auto" and auto is None and name:
                auto = preview_gpu()
            use_gpu = bool(name) and (gpu is True or (gpu == "auto" and auto))
            current = name if use_gpu else ("CPU" if name or not gpu else "")
            if backend != current:
                backend = current
                self.backend.emit(backend)
            size = (m["width"], m["height"])
            try:
                painted = render(frame, layers[k], k, m["pts"], source_size=size, gpu=use_gpu)
            except (cv.error, RuntimeError):
                if not use_gpu:
                    raise
                name = ""
                backend = ""
                self.backend.emit(backend)
                painted = render(frame, layers[k], k, m["pts"], source_size=size)
            with self.condition:
                if not cancelled():
                    self.finished_token = token
                    self.ready.emit(token, (k, frame, painted, proxy, revision), "")

        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.task is not None)
                if self.closed:
                    break
                token, m, n, layers, revision, dragging, playing, gpu = self.task
                self.task = None
            try:
                configure(m, gpu)
                if cancelled():
                    continue
                if n in recent.frames and not (dragging or playing):
                    recent.visit(n)
                    deliver(n, pixels(recent.frames[n][0]), False)
                    continue
                if playing and self.cache.stride == 1:
                    quick = self.cache.read(n, m["rotation"])
                    if quick:
                        deliver(*quick, True)
                        continue
                # On sparse clips advance the decoder past late frames without RGB conversion.
                while True:
                    try:
                        if stream is None or not pos < n <= pos + 90:
                            start = n if playing or dragging else recent.start(m, n)
                            stream = (
                                reader.frames(m, start, cancelled)
                                if reader.device
                                else frames(m, start, cancelled=cancelled, raw=True)
                            )
                            pos = start - 1
                        while pos < n:
                            source = next(stream)
                            pos += 1
                            if not playing or pos == n:
                                recent.remember(
                                    pos, source, target=pos == n and not (playing or dragging)
                                )
                        break
                    except Exception:
                        stream = None
                        if cancelled() or not reader.device:
                            raise
                        reader.disable()
                        self.decoding.emit("CPU 回退")
                if playing:
                    small = np.ascontiguousarray(np.rot90(small_image(source), m["rotation"] // 90))
                    deliver(n, small, True)
                    continue
                deliver(n, pixels(source), False)
            except Exception as e:
                stream = None
                with self.condition:
                    if not cancelled():
                        self.finished_token = token
                        self.ready.emit(token, None, str(e) or "定位失败")
        if stream is not None:
            stream.close()
        reader.close()
