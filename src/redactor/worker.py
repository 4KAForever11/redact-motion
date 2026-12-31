import json, os, sys, time, threading
from .media import index, export
from .storage import write


def pipe(name, fd, mode):
    stream = getattr(sys, name)
    if stream is not None:
        return stream.buffer
    import ctypes, msvcrt

    get = ctypes.windll.kernel32.GetStdHandle
    get.restype = ctypes.c_void_p
    return os.fdopen(
        msvcrt.open_osfhandle(
            get(fd), os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY)
        ),
        mode,
    )


def run():
    src = pipe("stdin", -10, "rb")
    dst = pipe("stdout", -11, "wb")
    job = json.loads(src.readline())
    stop = threading.Event()

    def listen():
        if src.readline():
            stop.set()

    threading.Thread(target=listen, daemon=True).start()

    def send(event, **data):
        msg = dict(
            protocolVersion=1, jobId=job["jobId"], revision=job["revision"], event=event, **data
        )
        dst.write(json.dumps(msg).encode() + b"\n")
        dst.flush()

    last = 0
    last_stage = None

    def progress(stage, done, total):
        nonlocal last, last_stage
        if stop.is_set():
            raise InterruptedError
        if stage != last_stage or time.monotonic() - last > 0.12 or done == total:
            last_stage = stage
            send("progress", stage=stage, doneFrames=done, totalFrames=total)
            last = time.monotonic()

    send("started")
    try:
        op = job["op"]
        args = job["args"]
        if op == "export":
            result = export(**args, progress=progress)
        elif op == "seekcache":
            from .seekcache import SeekCache
            from .media import frames
            import numpy as np

            m = args["m"]
            cache = SeekCache(m)
            try:
                cache.build()
                for n in args["positions"]:
                    cached = cache.read(n, stop.is_set)
                    raw = next(frames(m, n, raw=True))
                    if not np.array_equal(cached.to_ndarray(), raw.to_ndarray()):
                        raise ValueError("无损缓存与原片不符")
                result = len(cache.entries)
            finally:
                cache.close()
        elif op == "decode":
            from .decode import HardwareReader
            from .media import pixels

            m = args["m"]
            reader = HardwareReader()
            try:
                backend = reader.select(m, True, stop.is_set)
                result = {"backend": backend, "pts": []}
                if backend:
                    for n in args["positions"]:
                        frame = next(reader.frames(m, n, stop.is_set))
                        if pixels(frame).shape[:2] != (m["height"], m["width"]):
                            raise ValueError("解码尺寸不符")
                        result["pts"].append(frame.pts)
            finally:
                reader.close()
        elif op == "index":
            from .proxy import Proxies

            name = args.pop("cache_name", None)
            cache = Proxies(name) if name else None
            result = index(**args, progress=progress, proxies=cache)
            if cache:
                result["proxyIndex"] = [cache.stride, cache.entries]
                cache.close()
        elif op == "install":
            from .detectors import install

            result = install(**args, progress=progress)
        else:
            from .analysis import analyze, propagate

            result = (analyze if op == "analyze" else propagate)(**args, progress=progress)
        write(job["output"], result)
        send("completed")
    except InterruptedError:
        send("cancelled")
    except Exception as e:
        send("failed", error=str(e)[:320])
    # The control thread may still be blocked reading stdin at interpreter shutdown.
    os._exit(0)
