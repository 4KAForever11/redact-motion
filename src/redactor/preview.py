import threading
from bisect import bisect_left, bisect_right
from collections import OrderedDict
import cv2 as cv
import numpy as np
from PySide6.QtCore import QThread, Signal
from .accelerate import device, preview_gpu
from .media import frames, pixels
from .proxy import small_image
from .core import render, geometry


class SeekHistory:
    """Retain decoded YUV frames near a seek without converting skipped frames to RGB."""

    budget = 96 << 20

    def __init__(self):
        self.frames = OrderedDict()
        self.size = 0

    def remember(self, n, frame):
        size = sum(p.buffer_size for p in frame.planes)
        if size > self.budget:
            return
        if n in self.frames:
            self.size -= self.frames.pop(n)[1]
        self.frames[n] = (frame, size)
        self.size += size
        while len(self.frames) > 32 or self.size > self.budget:
            self.size -= self.frames.popitem(last=False)[1][1]

    def start(self, m, n):
        # Stay in the target GOP so retaining earlier frames never adds a seek.
        i = bisect_right(m["keys"], m["pts"][n])
        key = bisect_left(m["pts"], m["keys"][i - 1]) if i else 0
        capacity = min(32, self.budget // (m["width"] * m["height"] * 3 // 2))
        return max(key, n - max(0, capacity - 1))


class Decoder(QThread):
    ready = Signal(int, object, str)
    backend = Signal(str)

    def __init__(self, parent, cache=None):
        super().__init__(parent)
        self.condition = threading.Condition()
        self.task = None
        self.closed = False
        self.serial = 0
        self.cache = cache
        self.warm = False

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
            self.task = (self.serial, m, n, layers, revision, dragging, playing, gpu)
            self.condition.notify()
        if not self.isRunning():
            self.start()

    def shutdown(self):
        with self.condition:
            self.serial += 1
            self.closed = True
            self.condition.notify()
        self.wait()
        if self.cache:
            self.cache.close()

    def run(self):
        stream = None
        pos = -1
        recent = SeekHistory()
        name = device() if self.warm else None
        auto = preview_gpu() if self.warm == "auto" and name else None
        backend = None
        if self.warm:
            backend = "CPU" if auto is False else name
            self.backend.emit(backend)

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
            if not cancelled():
                self.ready.emit(token, (k, frame, painted, proxy, revision), "")

        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.task is not None)
                if self.closed:
                    break
                token, m, n, layers, revision, dragging, playing, gpu = self.task
                self.task = None
            try:
                if n in recent.frames and not (dragging or playing):
                    recent.frames.move_to_end(n)
                    deliver(n, pixels(recent.frames[n][0]), False)
                    continue
                quick = (
                    None if playing and self.cache.stride > 1 else self.cache.read(n, m["rotation"])
                )
                if quick:
                    deliver(*quick, True)
                    if dragging or playing:
                        continue
                    if stream is None or n != pos + 1:
                        with self.condition:
                            if self.condition.wait_for(cancelled, timeout=0.085):
                                continue
                # On sparse clips advance the decoder past late frames without RGB conversion.
                if stream is None or not pos < n <= pos + 90:
                    start = n if playing or dragging else recent.start(m, n)
                    stream = frames(m, start, cancelled=cancelled, raw=True)
                    pos = start - 1
                while pos < n:
                    source = next(stream)
                    pos += 1
                    if not playing or pos == n:
                        recent.remember(pos, source)
                if playing:
                    small = np.ascontiguousarray(np.rot90(small_image(source), m["rotation"] // 90))
                    deliver(n, small, True)
                    continue
                deliver(n, pixels(source), False)
            except Exception as e:
                stream = None
                if not cancelled():
                    self.ready.emit(token, None, str(e) or "定位失败")
        if stream is not None:
            stream.close()
