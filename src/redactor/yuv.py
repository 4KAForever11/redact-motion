"""Paint high-privacy masks directly in the displayed YUV420 coordinate system."""

import av
import cv2 as cv
import numpy as np
from .core import geometry, patch, texture


def view(plane):
    return np.ndarray(
        (plane.height, plane.width), np.uint8, buffer=plane, strides=(plane.line_size, 1)
    )


def convert(bgr, hd, full):
    b, g, r = cv.split(bgr.astype(np.float32))
    kr, kb = (0.2126, 0.0722) if hd else (0.299, 0.114)
    y = kr * r + kb * b + (1 - kr - kb) * g
    factor = 1 if full else 224 / 255
    return (
        y if full else 16 + 219 / 255 * y,
        128 + factor * (b - y) / (2 - 2 * kb),
        128 + factor * (r - y) / (2 - 2 * kr),
    )


def paint(f, tracks, n, pts):
    if f.format.name == "nv12":
        f = f.reformat(format="yuv420p")
    h, w = (f.width, f.height) if f.rotation % 180 else (f.height, f.width)
    output = av.VideoFrame(w, h, "yuv420p")
    planes = [view(p) for p in output.planes]
    for plane, src in zip(planes, f.planes):
        plane[:] = np.rot90(view(src), f.rotation // 90)
    full = f.color_range == 2 or f.format.name == "yuvj420p"
    for t in sorted(tracks, key=lambda t: t["mode"] == "solid"):
        if not t["enabled"]:
            continue
        p = geometry(t, n, pts)
        if p is None:
            continue
        roi = patch(t, p, n, w, h)
        if not roi:
            continue
        (ys, xs), a, q = roi
        top, left = ys.start % 2, xs.start % 2
        y, x = ys.start - top, xs.start - left
        a = np.pad(a, ((top, ys.stop % 2), (left, xs.stop % 2)))
        height, width = a.shape
        if t["mode"] == "synthetic":
            tile = texture(np.float32(q + [left, top]), width, height, t["strength"])
            colors = convert(tile, f.colorspace == 1, full)
        else:
            colors = (0 if full else 16, 128, 128)
        chroma = a.reshape(height // 2, 2, width // 2, 2).max(axis=(1, 3))
        for c, plane in enumerate(planes):
            d = 1 if c == 0 else 2
            mask = (a if c == 0 else chroma).astype(np.float32) / 255
            region = plane[y // d : (y + height) // d, x // d : (x + width) // d]
            color = colors[c]
            if c and isinstance(color, np.ndarray):
                color = cv.resize(color, (width // 2, height // 2), interpolation=cv.INTER_AREA)
            region[:] = np.rint(region * (1 - mask) + color * mask).clip(0, 255)
    return output
