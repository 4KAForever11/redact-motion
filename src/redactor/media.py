import hashlib
import os
import tempfile
from bisect import bisect_right
from time import perf_counter
from fractions import Fraction
from pathlib import Path
import av
import numpy as np
from .core import render
from .yuv import paint


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def video(c):
    return next(
        (v for v in c.streams.video if not v.disposition.attached_pic & v.disposition), None
    )


def index(path, progress=lambda *a: None, proxies=None):
    path = Path(path).resolve()
    first = None
    pts = []
    keys = []
    with av.open(str(path)) as c:
        v = video(c)
        if v is None:
            raise ValueError("没有可用的视频流")
        if v.sample_aspect_ratio not in (None, 1):
            raise ValueError("请先转为方形像素")
        tb = v.time_base
        v.thread_type = "AUTO"
        for f in c.decode(v):
            if f.pts is None or (pts and f.pts <= pts[-1]):
                raise ValueError("展示时间戳缺失或不递增，请先修复视频")
            if (
                f.is_corrupt
                or f.interlaced_frame
                or f.format.name not in ("yuv420p", "yuvj420p", "nv12")
                or f.color_trc in (16, 18)
            ):
                raise ValueError("需要完整、逐行的 8 位 SDR 4:2:0 视频")
            info = (f.width, f.height, f.rotation)
            if f.rotation % 90 or f.width % 2 or f.height % 2 or (pts and info != first):
                raise ValueError("不支持此旋转角度、奇数尺寸或动态分辨率")
            if not pts:
                first = info
            if f.key_frame:
                keys.append(f.pts)
            if proxies is not None:
                proxies.append(len(pts), f)
            pts.append(f.pts)
            progress("索引", len(pts), v.frames)
        if not pts or v.frames and v.frames != len(pts):
            raise ValueError("视频为空或解码帧数不符")
        tail = f.duration or (v.duration and v.duration + pts[0] - pts[-1])
        if not tail or tail <= 0:
            raise ValueError("无法确定末帧时长")
        w, h, rot = first
        if rot % 180:
            w, h = h, w
        return dict(
            path=str(path),
            fingerprint=digest(path),
            width=w,
            height=h,
            rotation=rot,
            pts=pts,
            keys=keys,
            timeBase=[tb.numerator, tb.denominator],
            tail=tail,
            audio=[
                dict(
                    codec=a.codec_context.name,
                    rate=a.rate,
                    start=a.start_time,
                    base=str(a.time_base),
                )
                for a in c.streams.audio
            ],
        )


def pixels(f):
    return np.ascontiguousarray(np.rot90(f.to_ndarray(format="bgr24"), f.rotation // 90))


def seek_decode(c, v, m, start, cancelled, *, reused=False):
    """Skip non-reference pictures only during preview pre-roll."""
    pts = m["pts"]
    i = bisect_right(m["keys"], pts[start])
    key = m["keys"][i - 1] if i else None
    ctx = v.codec_context
    fast = (
        cancelled is not None
        and ctx.name in ("h264", "hevc")
        and ctx.has_b_frames
        and start >= 24
        and key is not None
        and key <= pts[start - 24]
    )
    if reused or (start and key is not None):
        c.seek(key if key is not None else pts[0], stream=v)
    if not fast:
        yield from c.decode(v)
        return

    # Packet order can differ from display order. Restore normal decoding
    # before the requested window, and never skip again after crossing it.
    previous = ctx.skip_frame

    def preroll():
        ctx.skip_frame = "NONREF"
        skipping = True
        for packet in c.demux(v):
            if cancelled():
                return
            if skipping and (packet.pts is None or packet.pts >= pts[start - 4]):
                ctx.skip_frame = previous
                skipping = False
            yield from packet.decode()

    stream = preroll()
    first = None
    try:
        first = next((f for f in stream if f.pts is not None and f.pts >= pts[start]), None)
    except (av.FFmpegError, ValueError):
        pass
    finally:
        ctx.skip_frame = previous
    if cancelled():
        return
    if first is not None and first.pts == pts[start] and not first.is_corrupt:
        yield first
        yield from stream
    else:
        c.seek(key, stream=v)
        yield from c.decode(v)


def frames(m, start=0, end=None, *, gray=False, cancelled=None, raw=False):
    with av.open(m["path"]) as c:
        v = video(c)
        if gray or cancelled:
            v.thread_type = "AUTO"
        pts = m["pts"]
        n = start
        for f in seek_decode(c, v, m, start, cancelled):
            if cancelled and cancelled():
                return
            if f.pts < pts[start]:
                continue
            if f.pts != pts[n]:
                raise ValueError("定位失败，请重新打开源文件")
            if raw:
                yield f
            elif gray:
                plane = f.planes[0]
                y = np.ndarray(
                    (f.height, f.width), np.uint8, buffer=plane, strides=(plane.line_size, 1)
                )
                yield np.rot90(y, m["rotation"] // 90).copy()
            else:
                yield pixels(f)
            n += 1
            if n == (end or len(pts)):
                return
        raise ValueError("视频提前结束")


def protect(target, source):
    p = Path(target)
    if p.resolve() == Path(source).resolve() or (p.exists() and p.samefile(source)):
        raise ValueError("不能覆盖原始文件")


def verify(path, m, audio, progress):
    tb = Fraction(*m["timeBase"])
    with av.open(str(path)) as c:
        v = c.streams.video[0]
        v.thread_type = "AUTO"
        if len(c.streams) != 1 + int(audio) or len(c.streams.audio) != int(audio):
            raise ValueError("输出流清单异常")
        count = 0
        for f in c.decode(v):
            if f.is_corrupt or (f.width, f.height, f.rotation) != (m["width"], m["height"], 0):
                raise ValueError("成片解码或方向异常")
            if abs(f.pts * f.time_base - (m["pts"][count] - m["pts"][0]) * tb) > f.time_base:
                raise ValueError("成片时间戳不符")
            count += 1
            progress("校验", count, len(m["pts"]))
        if count != len(m["pts"]):
            raise ValueError("成片帧数不符")


def audio_check(path, m, i):
    def payload(c, a):
        hasher = hashlib.sha256()
        for p in c.demux(a):
            if p.size:
                hasher.update(bytes(p))
        return hasher.digest()

    with av.open(m["path"]) as src, av.open(str(path)) as dst:
        a, b = src.streams.audio[i], dst.streams.audio[0]
        delay = (a.start_time or 0) * a.time_base - m["pts"][0] * Fraction(*m["timeBase"])
        if abs((b.start_time or 0) * b.time_base - delay) > 0.023:
            raise ValueError("音频相对起点变化，请检查原片或选择静音")
        if a.codec_context.name == "aac" and payload(src, a) != payload(dst, b):
            raise ValueError("音频载荷校验失败")
    with av.open(str(path)) as c:
        if not sum(f.samples for f in c.decode(audio=0)):
            raise ValueError("输出音轨为空")


HARDWARE = ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf")
ENCODERS = {
    "h264_nvenc": ("NVENC", "yuv420p", {"preset": "p4", "rc": "constqp", "qp": "16"}),
    "h264_qsv": ("Intel QSV", "nv12", {"global_quality": "16"}),
    "h264_amf": ("AMD AMF", "nv12", {"rc": "cqp", "qp_i": "16", "qp_p": "17"}),
    "h264_mf": (
        "Windows MF",
        "nv12",
        {"hw_encoding": "1", "rate_control": "quality", "quality": "90"},
    ),
    "libx264": ("CPU", "yuv420p", {"crf": "15", "preset": "veryfast"}),
}


def benchmark(m, encoder):
    # Feed both encoders the same source segment and drain delayed packets.
    # No sample packets are written to disk.
    _, fmt, options = ENCODERS[encoder]
    ctx = av.CodecContext.create(encoder, "w")
    ctx.width, ctx.height = m["width"], m["height"]
    ctx.time_base = Fraction(*m["timeBase"])
    ctx.pix_fmt = fmt
    ctx.options = options.copy()
    ctx.max_b_frames = 0
    count = 0
    with av.open(m["path"]) as src:
        v = video(src)
        ctx.framerate = v.average_rate or Fraction(30)
        ctx.open()
        start = perf_counter()
        for i, f in enumerate(src.decode(v)):
            vf = paint(f, [], i, m["pts"])
            vf.pts = f.pts - m["pts"][0]
            vf.time_base = ctx.time_base
            count += len(ctx.encode(vf))
            if i == 23:
                break
        count += len(ctx.encode(None))
        if count != min(24, len(m["pts"])):
            raise ValueError("编码器测试帧数不符")
        return perf_counter() - start


def export(m, tracks, target, audio=0, progress=lambda *a: None, gpu=False):
    protect(target, m["path"])
    source = Path(m["path"])
    initial = source.stat()
    if digest(m["path"]) != m["fingerprint"]:
        raise ValueError("源视频已改变")
    if not any(t["enabled"] for t in tracks):
        raise ValueError("请先添加有效遮挡")
    cpu_label = "CPU 回退" if gpu else "CPU"
    if gpu:
        for encoder in HARDWARE:
            if encoder not in av.codecs_available or encoder not in ENCODERS:
                continue
            label = "GPU · " + ENCODERS[encoder][0]
            progress("尝试 " + label, 0, len(m["pts"]))
            try:
                if gpu == "auto":
                    elapsed = benchmark(m, encoder)
                    progress("编码自动测速 · CPU", 0, len(m["pts"]))
                    if benchmark(m, "libx264") <= elapsed:
                        cpu_label = "CPU"
                        break
                return encode_file(m, tracks, target, audio, progress, encoder, label)
            except InterruptedError:
                raise
            except (av.FFmpegError, ValueError, KeyError):
                # Avoid rehashing a large video for every unavailable encoder.
                # Full SHA-256 checks still guard entry and final publication.
                now = source.stat()
                if (now.st_size, now.st_mtime_ns, now.st_ino) != (
                    initial.st_size,
                    initial.st_mtime_ns,
                    initial.st_ino,
                ) and digest(source) != m["fingerprint"]:
                    raise ValueError("导出期间原片已改变")
    return encode_file(m, tracks, target, audio, progress, "libx264", cpu_label)


def encode_file(m, tracks, target, audio, progress, encoder, label):
    _, pixel_format, settings = ENCODERS[encoder]
    fd, tmp = tempfile.mkstemp(dir=Path(target).parent, suffix=".partial.mp4")
    os.close(fd)
    try:
        pts = m["pts"]
        tb = Fraction(*m["timeBase"])
        n = 0
        with (
            av.open(m["path"]) as src,
            av.open(
                tmp, "w", options={"movflags": "+faststart", "movie_timescale": "1000000"}
            ) as out,
        ):
            v = video(src)
            dst = out.add_stream(encoder, rate=v.average_rate or 30, options=settings.copy())
            dst.width = m["width"]
            dst.height = m["height"]
            dst.pix_fmt = pixel_format
            direct = all(t["mode"] in ("solid", "synthetic") or not t["enabled"] for t in tracks)
            if direct:
                for attr in ("color_range", "color_trc", "color_primaries", "colorspace"):
                    setattr(dst.codec_context, attr, getattr(v.codec_context, attr))
            dst.codec_context.max_b_frames = 0
            dst.time_base = dst.codec_context.time_base = tb
            streams = [v]
            a = None
            if audio >= 0 and src.streams.audio:
                a = src.streams.audio[audio]
                streams.append(a)
                copy = a.codec_context.name == "aac"
                if copy:
                    ao = out.add_stream_from_template(a)
                else:
                    ao = out.add_stream("aac", rate=48000)
                    ao.layout = "stereo"
                    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
                ao.metadata.clear()
            durations = {p - pts[0]: q - p for p, q in zip(pts, pts[1:] + [pts[-1] + m["tail"]])}

            def mux(packets):
                for packet in packets:
                    packet.duration = durations[packet.pts]
                    out.mux(packet)

            for packet in src.demux(streams):
                if packet.stream == a:
                    if not copy:
                        for af in packet.decode():
                            if af.pts is not None:
                                af.pts -= round(pts[0] * tb / af.time_base)
                            for x in resampler.resample(af):
                                out.mux(ao.encode(x))
                        continue
                    if packet.dts is None:
                        continue
                    offset = round(pts[0] * tb / packet.time_base)
                    packet.dts -= offset
                    packet.pts -= offset
                    packet.stream = ao
                    out.mux(packet)
                    continue
                for f in packet.decode():
                    if f.pts != pts[n] or f.is_corrupt:
                        raise ValueError("源视频帧不匹配")
                    if direct:
                        vf = paint(f, tracks, n, pts)
                    else:
                        data = render(pixels(f), tracks, n, pts)
                        vf = av.VideoFrame.from_ndarray(data, format="bgr24")
                    vf.pts = f.pts - pts[0]
                    vf.time_base = tb
                    mux(dst.encode(vf))
                    n += 1
                    progress(f"编码 · {label}", n, len(pts))
            mux(dst.encode(None))
            if a and not copy:
                for x in resampler.resample(None):
                    out.mux(ao.encode(x))
                out.mux(ao.encode(None))
        if n != len(pts):
            raise ValueError("源视频提前结束")
        verify(tmp, m, a is not None, progress)
        if a is not None:
            audio_check(tmp, m, audio)
        progress("完成", n, n)
        protect(target, m["path"])
        if digest(m["path"]) != m["fingerprint"]:
            raise ValueError("导出期间原片已改变")
        progress("写入", n, n)
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)
