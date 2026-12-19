import os, json, tempfile
from pathlib import Path
from .media import protect
from .core import KINDS, SHAPES, INTERP, MODES
import numpy as np


def write(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, allow_nan=False)
        except Exception:
            f.close()
            tmp.unlink()
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(path, m, tracks, revision):
    protect(path, m["path"])
    media = {k: m[k] for k in ("width", "height", "fingerprint", "rotation", "timeBase")}
    try:
        media["relativePath"] = os.path.relpath(m["path"], Path(path).resolve().parent)
    except ValueError:
        media["relativePath"] = m["path"]
    media.update(frameCount=len(m["pts"]), firstVideoPts=m["pts"][0])
    write(path, dict(schemaVersion=1, revision=revision, media=media, tracks=tracks))


def validate(data, m):
    info = data["media"]
    count = len(m["pts"])
    if (
        data["schemaVersion"] != 1
        or info["frameCount"] != count
        or any(info[k] != m[k] for k in ("fingerprint", "width", "height", "timeBase", "rotation"))
    ):
        raise ValueError("工程版本或原片指纹不符，请重新关联正确的原片")
    for t in data["tracks"]:
        if (
            t["shape"] not in SHAPES
            or t["mode"] not in MODES
            or t["interpolation"] not in INTERP
            or t["kind"] not in KINDS
            or not 0 <= t["start"] < t["endExclusive"] <= count
            or not t["keys"]
        ):
            raise ValueError("轨迹格式无效")
        for k, low, high in [("margin", 0, 100), ("strength", 2, 100), ("feather", 0, 20)]:
            if not low <= t[k] <= high:
                raise ValueError("效果参数越界")
        for n, d in t.get("marginSteps", []):
            if not 0 <= d <= 100:
                raise ValueError("边距越界")
        size = len(next(iter(t["keys"].values())))
        for group in ("keys", "samples", "overrides"):
            for k, xy in t[group].items():
                if xy is None and group == "overrides":
                    continue
                p = np.array(xy, float)
                if (
                    not 0 <= int(k) < count
                    or p.shape != (size, 2)
                    or size < 2
                    or not np.isfinite(p).all()
                    or abs(p).max() > 1e7
                ):
                    raise ValueError("坐标错误")
    return data["tracks"]
