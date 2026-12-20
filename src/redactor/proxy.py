"""Session-only JPEG seek cache shared with the indexing process on Windows."""

import mmap
import os
import uuid
import cv2 as cv
import numpy as np


def small_image(frame):
    scale = min(1, 768 / max(frame.width, frame.height))
    w, h = (max(2, 2 * round(x * scale / 2)) for x in (frame.width, frame.height))
    small = frame.reformat(width=w, height=h, format="yuv420p", interpolation="FAST_BILINEAR")
    return cv.cvtColor(small.to_ndarray(), cv.COLOR_YUV2BGR_I420)


class Proxies:
    budget = 128 << 20

    def __init__(self, name=None):
        self.name = name or uuid.uuid4().hex
        self.entries = []
        self.stride = 1
        try:
            kwargs = {"tagname": self.name} if os.name == "nt" else {}
            self.buffer = mmap.mmap(-1, self.budget, **kwargs)
        except (OSError, MemoryError):
            self.buffer = None

    def append(self, n, frame):
        if self.buffer is None or n % self.stride:
            return
        rgb = small_image(frame)
        ok, jpg = cv.imencode(".jpg", rgb, [cv.IMWRITE_JPEG_QUALITY, 85])
        if not ok or jpg.size > self.budget:
            self.entries.clear()
            self.close()
            return
        while self.buffer.tell() + jpg.size > self.budget:
            # Thin the entire clip evenly, preserving the frame-to-offset mapping.
            self.stride *= 2
            self.buffer.seek(0)
            entries = []
            for start, end in self.entries[::2]:
                pos = self.buffer.tell()
                self.buffer.move(pos, start, end - start)
                self.buffer.seek(pos + end - start)
                entries.append((pos, self.buffer.tell()))
            self.entries = entries
            if n % self.stride:
                return
        pos = self.buffer.tell()
        self.buffer.write(jpg)
        self.entries.append((pos, self.buffer.tell()))

    def read(self, n, rotation):
        i = min(round(n / self.stride), len(self.entries) - 1)
        if i < 0 or self.buffer is None:
            return None
        start, end = self.entries[i]
        img = cv.imdecode(np.frombuffer(self.buffer[start:end], np.uint8), cv.IMREAD_COLOR)
        if img is not None:
            return i * self.stride, np.ascontiguousarray(np.rot90(img, rotation // 90))

    def close(self):
        if self.buffer is not None:
            self.buffer.close()
            self.buffer = None
