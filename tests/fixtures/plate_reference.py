"""Reference only. Run next to plate_tracks.json, without Python -O."""
import json
from pathlib import Path

import cv2 as cv
import numpy as np
from scipy.interpolate import PchipInterpolator

DATA = json.loads(Path(__file__).with_name("plate_tracks.json").read_text("utf-8"))
W, H = DATA["width"], DATA["height"]
LEVELS = np.array([[1,0,2,1,3,0,2,1], [2,3,1,0,2,1,3,2],
                   [0,1,3,2,0,2,1,0], [3,0,1,0,2,3,0,2]])
Y = {"rear":[41,55,65,79], "front":[28,39,48,59], "sedan":[29,40,54,66]}

def samples(track):
    keys = np.array(track["keys"], dtype=float)
    curve = PchipInterpolator(keys[:,0], keys[:,1:], axis=0, extrapolate=False)
    single = {k[0]:np.array(k[1:], dtype=float) for k in track["overrides"]}
    for n in range(track["start"], track["endExclusive"]):
        xy = single[n] if n in single else curve(n)
        assert np.isfinite(xy).all(), ("missing frame", n)
        margin = [d for first,d in track["marginSteps"] if first <= n][-1]
        yield n, xy.reshape(4,2), margin

def paint_patch(name, n, quad, d):
    lo = ((quad.min(0)-d-8)//2*2).astype(int)
    hi = ((quad.max(0)+d+10)//2*2).astype(int)
    w,h = map(int, hi-lo)
    q = quad-lo
    core = np.zeros((h,w), np.uint8)
    cv.fillConvexPoly(core, np.rint(q).astype(np.int32), 255)
    kernel = cv.getStructuringElement(cv.MORPH_ELLIPSE, (2*d+1, 2*d+1))
    expanded = cv.dilate(core, kernel)
    # Reproduce the original clip's edge treatment for regression only.
    alpha = cv.GaussianBlur(expanded,(7,7),1.35).astype(np.float32)/255
    assert np.all(alpha[core > 0] == 1)
    cols = 8
    if name == "rear" and n > 265:
        cols = 3
    if name == "front" and n < 355:
        cols = 4
    palette = np.array([Y[name], [151,148,153,147], [116,115,113,118]],
                       dtype=np.uint8).T
    tile = cv.resize(palette[LEVELS[:,:cols]], (cols*36,144),
                     interpolation=cv.INTER_NEAREST)
    src = np.float32([[0,0],[cols*36,0],[cols*36,144],[0,144]])
    mat = cv.getPerspectiveTransform(src, q.astype(np.float32))
    patch = cv.warpPerspective(tile, mat, (w,h), flags=cv.INTER_LINEAR,
                               borderMode=cv.BORDER_REPLICATE)
    patch = cv.GaussianBlur(patch,(3,3),0.65)
    x,y = np.maximum(lo,0)
    r,b = np.minimum(hi,[W,H])
    if r <= x or b <= y:
        return None
    sl = np.s_[y-lo[1]:b-lo[1], x-lo[0]:r-lo[0]]
    return (int(x),int(y)), patch[sl], alpha[sl]

def main():
    counts, opaque, checked = [], [], {}
    for track in DATA["tracks"]:
        seq = list(samples(track))
        counts.append(len(seq))
        for n,quad,d in seq:
            checked[n] = quad
            out = paint_patch(track["id"], n, quad, d)
            if out is None:
                continue
            (x,y),tile,alpha = out
            h,w = alpha.shape
            assert tile.shape == (h,w,3)
            assert 0 <= x < x+w <= W and 0 <= y < y+h <= H
            assert not any(t % 2 for t in [x,y,w,h])
            full = alpha > 0.999
            if full.any():
                opaque.append(n)
                # Two distinct source brightness values must produce identical cores.
                a = np.rint(16*(1-alpha)+tile[:,:,0]*alpha)
                b = np.rint(235*(1-alpha)+tile[:,:,0]*alpha)
                assert np.array_equal(a[full], b[full])
    assert counts == [206,24,47]
    assert set(checked) == set(range(73,279)) | set(range(346,370)) | set(range(551,598))
    assert len(opaque) == 276 and set(checked)-set(opaque) == {73}
    assert checked[596][1,0] == 391 and checked[597][1,0] == 90
    assert np.array_equal(checked[100][0],[-2,1306])
    print("PASS", counts, "opaque frames",len(opaque))

if __name__ == "__main__":
    main()
