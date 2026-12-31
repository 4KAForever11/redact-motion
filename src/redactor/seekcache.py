"""Opt-in, session-only lossless preview segments. Never used for export."""

from fractions import Fraction
import shutil
import tempfile
import threading
import zlib

import av
from PySide6.QtCore import QThread, Signal

from .media import video


class SeekCache(QThread):
    progress = Signal(str)
    interval = 12
    reserve = 4 << 30

    def __init__(self, media):
        super().__init__()
        self.media = media
        self.lock = threading.Lock()
        self.file = None
        self.entries = []

    def close(self):
        self.requestInterruption()
        self.wait()
        with self.lock:
            if self.file:
                self.file.close()
                self.file = None
            self.entries.clear()

    def run(self):
        try:
            self.build()
        except Exception as exc:
            self.progress.emit("已停止 · " + str(exc)[:120])

    def build(self):
        m = self.media
        if m["rotation"]:
            raise ValueError("暂不支持旋转视频")
        self.file = tempfile.TemporaryFile()
        codec = av.CodecContext.create("libx264", "w")
        codec.width, codec.height = m["width"], m["height"]
        codec.pix_fmt = "yuv420p"
        codec.time_base = Fraction(1, 60)
        codec.thread_count = 4
        codec.options = {
            "qp": "0",
            "preset": "ultrafast",
            "tune": "zerolatency",
            "x264-params": f"keyint={self.interval}:scenecut=0:repeat-headers=1",
        }
        total = len(m["pts"])
        with av.open(m["path"]) as src:
            v = video(src)
            v.thread_type = "AUTO"
            v.thread_count = 3
            for n, frame in enumerate(src.decode(v)):
                if self.isInterruptionRequested():
                    return
                if frame.format.name != "yuv420p":
                    raise ValueError("仅支持 yuv420p 原片")
                if frame.pts != m["pts"][n] or frame.is_corrupt:
                    raise ValueError("视频与索引不符")
                if n % self.interval == 0:
                    if shutil.disk_usage(tempfile.gettempdir()).free < self.reserve:
                        raise OSError("临时盘剩余空间不足 4 GiB")
                frame.pict_type = 0
                frame.time_base = codec.time_base
                frame.pts = n
                (packet,) = codec.encode(frame)
                if packet.pts != n or (n % self.interval == 0 and not packet.is_keyframe):
                    raise ValueError("无损分段失败")
                checksum = zlib.crc32(packet)
                with self.lock:
                    offset = self.file.seek(0, 2)
                    self.file.write(packet)
                    self.entries.append(
                        (offset, packet.size, checksum, frame.color_range, frame.colorspace)
                    )
                if n % 30 == 0 or n + 1 == total:
                    self.progress.emit(
                        f"{(n + 1) * 100 // total}% · {(offset + packet.size) / (1 << 30):.2f} GiB"
                    )
        if len(self.entries) != total:
            raise ValueError("源视频提前结束")

    def read(self, n, cancelled):
        start = n - n % self.interval
        with self.lock:
            if not self.file or n >= len(self.entries):
                return
            rows = self.entries[start : n + 1]
            self.file.seek(rows[0][0])
            data = self.file.read(sum(row[1] for row in rows))
        codec = av.CodecContext.create("h264", "r")
        codec.thread_type = "SLICE"
        offset = 0
        for k, (_, size, checksum, color_range, colorspace) in enumerate(rows, start):
            if cancelled():
                return
            packet = av.Packet(data[offset : offset + size])
            if zlib.crc32(packet) != checksum:
                raise ValueError("缓存校验不符")
            offset += size
            packet.pts = packet.dts = self.media["pts"][k]
            (frame,) = codec.decode(packet)
            if frame.is_corrupt or frame.pts != packet.pts:
                raise ValueError("缓存帧与索引不符")
        frame.color_range = color_range
        frame.colorspace = colorspace
        return frame
