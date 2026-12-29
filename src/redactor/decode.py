"""Hardware decoding for precise seeks. One session per preview thread."""

from bisect import bisect_right
from time import perf_counter

import av
from av.codec.hwaccel import HWAccel, hwdevices_available

from .media import video


class HardwareReader:
    def __init__(self):
        self.container = None
        self.device = None
        self.failed = set()
        self.auto = None

    def close(self):
        if self.container is not None:
            self.container.close()
            self.container = None
        self.device = None

    def disable(self):
        self.failed.add(self.device)
        self.close()
        self.auto = None

    def select(self, m, mode, stopped):
        if not mode or (mode == "auto" and self.auto is False):
            self.close()
            return
        if self.container is None:
            for backend in ("d3d11va", "cuda", "dxva2"):
                if backend in self.failed or backend not in hwdevices_available() or stopped():
                    continue
                self.device = backend
                try:
                    hw = HWAccel(backend, allow_software_fallback=False, is_hw_owned=True)
                    self.container = av.open(m["path"], hwaccel=hw)
                    v = video(self.container)
                    if not v.codec_context.is_hwaccel:
                        raise ValueError("硬件解码不可用")
                    self.download(next(self.container.decode(v)), m, 0)
                    break
                except Exception:
                    self.disable()
        if mode == "auto" and self.container is not None and self.auto is None:
            try:
                # Include transfers to system memory. Keep device initialization out
                # of the comparison because the session is reused across seeks.
                gpu = self.measure(self.container, m, stopped)
                with av.open(m["path"]) as cpu:
                    video(cpu).thread_type = "AUTO"
                    self.auto = gpu < self.measure(cpu, m, stopped)
                if not self.auto:
                    self.close()
            except Exception:
                self.disable()
        return self.device

    @staticmethod
    def download(f, m, n):
        if f.sw_format is None or f.sw_format.name not in ("nv12", "yuv420p", "yuvj420p"):
            raise ValueError("不支持的硬件解码格式")
        f = f.reformat(format=f.sw_format.name)
        dims = (f.height, f.width) if f.rotation % 180 else (f.width, f.height)
        if (
            f.is_corrupt
            or f.pts != m["pts"][n]
            or f.rotation != m["rotation"]
            or dims != (m["width"], m["height"])
            or f.format.name not in ("nv12", "yuv420p", "yuvj420p")
        ):
            raise ValueError("硬件解码帧与索引不符")
        return f

    def measure(self, container, m, stopped):
        v = video(container)
        container.seek(m["pts"][0], stream=v)
        count = min(20, len(m["pts"]))
        start = perf_counter()
        for i, f in enumerate(container.decode(v)):
            if stopped():
                raise InterruptedError
            if container is self.container and i >= count - 4:
                self.download(f, m, i)
            if i == 0 and count > 1:
                start = perf_counter()
            if i + 1 == count:
                return perf_counter() - start
        raise ValueError("解码测速提前结束")

    def frames(self, m, start, cancelled):
        v = video(self.container)
        pts = m["pts"]
        i = bisect_right(m["keys"], pts[start])
        self.container.seek(m["keys"][i - 1] if i else pts[0], stream=v)
        n = start
        for f in self.container.decode(v):
            if cancelled():
                return
            if f.pts is not None and f.pts < pts[start]:
                continue
            # Keep skipped GOP frames on the device. Only the seek history and
            # displayed frames need host memory.
            yield self.download(f, m, n)
            n += 1
            if n == len(pts):
                return
        raise ValueError("硬件解码提前结束")
