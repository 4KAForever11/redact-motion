import threading
from bisect import bisect_left, bisect_right
from collections import OrderedDict, deque
import av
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
        self.scrub_target = None
        self.closed = False
        self.serial = 0
        self.cache = cache
        self.warm = False
        self.media = None
        self.lossless = None

    def request(self, m, n, tracks, revision, dragging, playing, gpu):
        # A release at the same position can use the seek already in flight.
        with self.condition:
            if (
                not dragging
                and not playing
                and self.scrub_target == (self.serial, n, revision, gpu)
                and self.finished_token != self.serial
            ):
                self.scrub_target = None
                self.condition.notify_all()
                return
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
            self.task = task
            self.scrub_target = (self.serial, n, revision, gpu) if cached and dragging else None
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
                        self.scrub_target = None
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
        if self.lossless:
            self.lossless.close()
        if self.cache:
            self.cache.close()

    def run(self):
        stream = None
        pos = -1
        recent = SeekHistory()
        history = deque(maxlen=4)
        reader = HardwareReader()
        mode = None

        def configure(m, gpu):
            nonlocal stream, mode
            if mode == gpu:
                return
            stream = None
            history.clear()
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

        def stop_decode():
            if not cancelled():
                return False
            # Keep the reference chain while the slider is moving forward
            # inside the same GOP. Never deliver the superseded target.
            task = self.task
            if self.closed or not task or task[7] != gpu or task[2] <= n:
                return True
            next_key = bisect_right(m["keys"], m["pts"][n])
            return next_key < len(m["keys"]) and m["keys"][next_key] <= m["pts"][task[2]]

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
                if dragging and self.scrub_target:
                    self.condition.wait_for(
                        lambda: cancelled() or self.scrub_target is None, timeout=0.060
                    )
                    if cancelled():
                        continue
            try:
                configure(m, gpu)
                if cancelled():
                    continue
                if n in recent.frames and not playing:
                    recent.visit(n)
                    deliver(n, pixels(recent.frames[n][0]), False)
                    continue
                if not playing:
                    # Keep the few preceding surfaces on the device. Only transfer
                    # one if the user actually steps back to it.
                    surface = next((f for k, f in history if k == n), None)
                    exact = None
                    if surface is not None:
                        try:
                            exact = reader.download(surface, m, n)
                        except Exception:
                            history.clear()
                        finally:
                            del surface
                    cache = self.lossless
                    if exact is None and cache and not (stream and pos + 1 == n):
                        try:
                            exact = cache.read(n, cancelled)
                        except (ValueError, OSError, av.FFmpegError):
                            pass
                    if cancelled():
                        continue
                    if exact is not None:
                        recent.remember(n, exact, target=True)
                        deliver(n, pixels(exact), False)
                        continue
                if playing and self.cache.stride == 1:
                    quick = self.cache.read(n, m["rotation"])
                    if quick:
                        deliver(*quick, True)
                        continue
                # On sparse clips advance the decoder past late frames without RGB conversion.
                history.clear()
                while True:
                    try:
                        i = bisect_right(m["keys"], m["pts"][n])
                        same_gop = i == 0 or pos >= 0 and m["keys"][i - 1] <= m["pts"][pos]
                        if stream is None or not (pos + 1 == n or (pos < n and same_gop)):
                            start = n if playing else recent.start(m, n)
                            if reader.device:
                                start = max(start, n - history.maxlen)
                            stream = (
                                reader.frames(m, start, stop_decode, True)
                                if reader.device
                                else frames(m, start, cancelled=stop_decode, raw=True)
                            )
                            pos = start - 1
                        while pos < n:
                            source = next(stream)
                            pos += 1
                            if cancelled():
                                break
                            if reader.device:
                                if pos < n:
                                    if not playing and pos >= n - 4:
                                        history.append((pos, source))
                                    continue
                                source = reader.download(source, m, n)
                            if not playing or pos == n:
                                recent.remember(pos, source, target=pos == n and not playing)
                        break
                    except Exception:
                        stream = None
                        history.clear()
                        if cancelled() or not reader.device:
                            raise
                        reader.disable()
                        self.decoding.emit("CPU 回退")
                if cancelled():
                    continue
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
