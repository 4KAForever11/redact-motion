import uuid
from bisect import bisect_right
from functools import lru_cache
import cv2 as cv
import numpy as np
from scipy.interpolate import PchipInterpolator

KINDS = {"custom": "自定义", "plate": "车牌", "face": "人脸", "text": "文字"}
SHAPES = {"rect": "矩形", "ellipse": "椭圆", "quad": "四边形", "polygon": "多边形"}
MODES = {"solid": "纯色", "synthetic": "合成格纹", "mosaic": "普通马赛克", "blur": "高斯模糊"}
INTERP = {"linear": "线性", "hold": "保持", "pchip": "PCHIP"}


def track(kind, shape, xy, n, end):
    return dict(
        id=uuid.uuid4().hex,
        kind=kind,
        shape=shape,
        start=n,
        endExclusive=end,
        keys={str(n): xy},
        overrides={},
        enabled=True,
        locked=False,
        hidden=False,
        interpolation="linear",
        mode="synthetic" if kind == "plate" else "solid",
        margin=6,
        feather=2,
        strength=18,
        review={},
        samples={},
    )


def appendix(data):
    def as_map(rows):
        return {str(n): np.reshape(xy, (-1, 2)).tolist() for n, *xy in rows}

    tracks = []
    for row in data["tracks"]:
        t = track("plate", "quad", [], row["start"], row["endExclusive"])
        t.update(
            keys=as_map(row["keys"]),
            overrides=as_map(row["overrides"]),
            marginSteps=row["marginSteps"],
            interpolation="pchip",
        )
        tracks.append(t)
    return tracks


@lru_cache(32)
def curve(x, y):
    return PchipInterpolator(x, y, axis=0, extrapolate=False)


def geometry(t, n, pts):
    if not t["start"] <= n < t["endExclusive"]:
        return None
    for group in ("overrides", "keys", "samples"):
        if str(n) in t[group]:
            xy = t[group][str(n)]
            return np.asarray(xy, float) if xy is not None else None
    keys = t["keys"]
    times = sorted(map(int, keys))
    i = bisect_right(times, n)
    a = np.array(keys[str(times[max(i - 1, 0)])], float)
    if not i or i == len(times) or t["interpolation"] == "hold":
        return a
    if len(times) > 2 and t["interpolation"] == "pchip":
        x = tuple(pts[k] - pts[times[0]] for k in times)
        y = tuple(tuple(map(tuple, keys[str(k)])) for k in times)
        return curve(x, y)(pts[n] - pts[times[0]])
    l, r = times[i - 1 : i + 1]
    return a + (np.array(keys[str(r)]) - a) * ((pts[n] - pts[l]) / (pts[r] - pts[l]))


def box(p):
    x, y = p.min(0)
    r, b = p.max(0)
    return np.array([[x, y], [r, y], [r, b], [x, b]])


def patch(t, p, n, width, height):
    margin = t["margin"]
    for k, d in t.get("marginSteps", []):
        if k <= n:
            margin = d
    f = t["feather"]
    pad = margin + 3 * f + 4
    if not np.isfinite(p).all() or abs(p).max() > 1e7:
        raise ValueError("坐标超出范围")
    lo = np.maximum(np.floor(p.min(0)).astype(int) - pad, -pad)
    hi = np.minimum(np.ceil(p.max(0)).astype(int) + pad + 1, [width + pad, height + pad])
    w, h = map(int, hi - lo)
    if min(w, h) <= 0 or (lo >= [width, height]).any() or (hi <= 0).any():
        return
    core = np.zeros((h, w), np.uint8)
    q = (p - lo).astype(np.float32)
    quad = box(q).astype(np.float32)
    shape = t["shape"]
    if shape == "quad" and cv.isContourConvex(q) and cv.contourArea(q) > 1:
        quad = q
    if shape == "ellipse":
        cv.ellipse(
            core,
            tuple(np.rint(q.mean(0)).astype(int)),
            tuple(np.ceil(np.ptp(q, 0) / 2).astype(int)),
            0,
            0,
            360,
            255,
            -1,
        )
    else:
        outline = q if shape == "polygon" and cv.contourArea(q) > 1 else quad
        cv.fillPoly(core, [np.rint(outline).astype(np.int32)], 255)

    def grow(mask, d):
        return (
            cv.dilate(mask, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * d + 1,) * 2))
            if d
            else mask
        )

    core = grow(core, margin)
    alpha = (
        np.maximum(core, cv.GaussianBlur(grow(core, f), (4 * f + 1,) * 2, max(0.5, f / 2)))
        if f
        else core
    )
    x, y = np.maximum(lo, 0)
    r, b = np.minimum(hi, [width, height])
    return (
        np.s_[y:b, x:r],
        alpha[y - lo[1] : b - lo[1], x - lo[0] : r - lo[0]],
        np.float32(quad + lo - [x, y]),
    )


def texture(quad, w, h, strength):
    cols = int(np.clip(np.linalg.norm(quad[1] - quad[0]) / strength, 3, 8))
    levels = np.array(
        [
            [1, 0, 2, 1, 3, 0, 2, 1],
            [2, 3, 1, 0, 2, 1, 3, 2],
            [0, 1, 3, 2, 0, 2, 1, 0],
            [3, 0, 1, 0, 2, 3, 0, 2],
        ]
    )
    palette = np.array([[77, 39, 11], [104, 53, 23], [122, 65, 36], [146, 86, 53]], np.uint8)
    tile = cv.resize(palette[levels[:, :cols]], (cols * 32, 128), interpolation=cv.INTER_NEAREST)
    src = np.float32([[0, 0], [cols * 32, 0], [cols * 32, 128], [0, 128]])
    return cv.warpPerspective(
        tile, cv.getPerspectiveTransform(src, quad), (w, h), borderMode=cv.BORDER_REPLICATE
    )


def render(frame, tracks, n, pts, *, source_size=None, gpu=False):
    out = frame
    scale = None
    if source_size and source_size != frame.shape[:2][::-1]:
        scale = np.array(frame.shape[:2][::-1]) / source_size
    for t in sorted(tracks, key=lambda t: {"solid": 2, "synthetic": 1}.get(t["mode"], 0)):
        if not t["enabled"]:
            continue
        p = geometry(t, n, pts)
        if p is None:
            continue
        if scale is not None:
            p = p * scale

            def scaled(value):
                return int(np.ceil(value * scale.max()))

            t = dict(
                t,
                margin=scaled(t["margin"]),
                feather=scaled(t["feather"]),
                strength=max(1, scaled(t["strength"])),
                marginSteps=[(k, scaled(d)) for k, d in t.get("marginSteps", [])],
            )
        mask = patch(t, p, n, frame.shape[1], frame.shape[0])
        if mask is None:
            continue
        sl, alpha, q = mask
        if out is frame:
            out = frame.copy()
        roi = out[sl]
        h, w = roi.shape[:2]
        s = t["strength"]
        if t["mode"] == "solid":
            effect = np.zeros_like(roi) if source_size or gpu else 0
        elif t["mode"] == "synthetic":
            effect = texture(q, w, h, s)
        elif t["mode"] == "blur":
            effect = cv.GaussianBlur(cv.UMat(roi) if gpu else roi, (2 * s + 1,) * 2, s / 2)
        else:
            small = cv.resize(roi, (max(1, w // s), max(1, h // s)), interpolation=cv.INTER_AREA)
            effect = cv.resize(small, (w, h), interpolation=cv.INTER_NEAREST)
        a = alpha.astype(np.float32) / 255
        if gpu:
            overlay = effect if isinstance(effect, cv.UMat) else cv.UMat(effect)
            roi[:] = cv.blendLinear(cv.UMat(roi), overlay, cv.UMat(1 - a), cv.UMat(a)).get()
        elif source_size:
            roi[:] = cv.blendLinear(roi, effect, 1 - a, a)
        else:
            a = a[:, :, None]
            roi[:] = np.rint(roi * (1 - a) + effect * a)
    return out
