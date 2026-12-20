import cv2 as cv
import numpy as np
from scipy.optimize import linear_sum_assignment
from .core import track, geometry, box
from .media import frames
from .detectors import Detector


def overlap(a, b):
    area = lambda x: np.maximum(0, x).prod()
    inter = area(np.minimum(a[1], b[1]) - np.maximum(a[0], b[0]))
    return inter / max(1, area(a[1] - a[0]) + area(b[1] - b[0]) - inter)


def prediction(t, n, pts):
    # Only measured points determine velocity. A wider fallback box must not feed back.
    last = int(next(reversed(t["keys"])))
    anchor = np.array(t["keys"][str(last)], float)
    pred = anchor.copy()
    if str(last - 1) in t["keys"]:
        velocity = (anchor - np.array(t["keys"][str(last - 1)])) / (pts[last] - pts[last - 1])
        pred += velocity * (pts[n] - pts[last])
    return pred, anchor


def matches(cost, items):
    available = list(range(len(cost)))
    for high in (True, False):
        columns = [j for j, (_, score) in enumerate(items) if (score >= 0.6) == high]
        if not available or not columns:
            continue
        subset = cost[np.ix_(available, columns)]
        pairs = linear_sum_assignment(np.where(subset > 0.75, 10.0, subset))
        used = set()
        for r, c in zip(*pairs):
            if subset[r, c] <= 0.75:
                used.add(available[r])
                yield available[r], columns[c]
        available = [i for i in available if i not in used]


def associate(active, items, n, kind, pts):
    results = []
    cost = np.ones((len(active), len(items)))
    for i, t in enumerate(active):
        prev, _ = prediction(t, n, pts)
        size = np.linalg.norm(prev[1] - prev[0])
        for j, (rect, score) in enumerate(items):
            d = np.linalg.norm(rect.mean(0) - prev.mean(0)) / max(1, size)
            diff = abs(size - np.linalg.norm(rect[1] - rect[0])) / max(size, 1)
            cost[i, j] = 0.65 * (1 - overlap(prev, rect)) + 0.25 * min(1, d) + 0.1 * min(1, diff)
    used = set()
    for i, j in matches(cost, items):
        t = active[i]
        rect, score = items[j]
        if (
            cost[i, j] > 0.52
            or sum(cost[:, j] < 0.65) > 1
            or sum(cost[i] < 0.65) > 1
            or score < 0.6
        ):
            t["review"][str(n)] = "交叉、低置信度或位置跳变"
        last = int(next(reversed(t["keys"])))
        if last < n - 1:
            for k in range(last + 1, n):
                pending = np.array(t["samples"][str(k)])
                t["samples"][str(k)] = np.stack(
                    [np.minimum(pending[0], rect[0]), np.maximum(pending[1], rect[1])]
                ).tolist()
            t["review"][str(n)] = "重新检测到目标，请确认关联"
        t["keys"][str(n)] = rect.tolist()
        t["endExclusive"] = n + 1
        results.append(t)
        used.add(j)
    for j, (rect, score) in enumerate(items):
        if j in used:
            continue
        t = track(kind, "rect", rect.tolist(), n, n + 1)
        t["review"][str(n)] = "检查目标与起始边界"
        results.append(t)
    return results


def advance_tracks(active, items, n, kind, media, cut):
    pts = media["pts"]
    new = associate([] if cut else active, items, n, kind, pts)
    matched = {t["id"] for t in new}
    numerator, denominator = media["timeBase"]
    for t in active:
        if t["id"] in matched:
            continue
        last = int(next(reversed(t["keys"])))
        elapsed = (pts[n] - pts[last]) * numerator / denominator
        if cut or n - last > 3 or elapsed > 0.15:
            t["review"][str(n - 1)] = "切镜或跟丢，请检查目标末帧及后续画面"
            continue
        predicted, anchor = prediction(t, n, pts)
        size = np.maximum(anchor[1] - anchor[0], 1)
        delta = np.clip(predicted - anchor, -size * 1.5, size * 1.5)
        pad = np.maximum(3, size * 0.08 * (n - last))
        region = np.stack(
            [anchor[0] + np.minimum(0, delta[0]) - pad, anchor[1] + np.maximum(0, delta[1]) + pad]
        )
        t["samples"][str(n)] = region.tolist()
        t["endExclusive"] = n + 1
        t["review"][str(n)] = "暂时漏检，已扩大遮挡，请核对位置"
        new.append(t)
    return new


def analyze(m, kind, progress, options):
    detector = Detector(kind, options)
    all_tracks = []
    active = []
    prev = None
    for n, image in enumerate(frames(m)):
        thumb = cv.resize(image, (64, 36), interpolation=cv.INTER_AREA)
        cut = prev is not None and cv.absdiff(thumb, prev).mean() > 38
        prev = thumb
        items = detector.detect(image)
        new = advance_tracks(active, items, n, kind, m, cut)
        all_tracks.extend(t for t in new if t["start"] == n)
        active = new
        progress("分析", n + 1, len(m["pts"]))
    return all_tracks


def motion(a, b, p, shape):
    mask = np.zeros_like(a)
    cv.fillPoly(mask, [np.int32(box(p) if shape in ("rect", "ellipse") else p)], 255)
    features = cv.goodFeaturesToTrack(a, 100, 0.01, 4, mask=mask)
    if features is None or len(features) < 8:
        return

    def flow(x, y, points):
        return cv.calcOpticalFlowPyrLK(x, y, points, None, winSize=(21, 21), maxLevel=3)

    dest, ok, _ = flow(a, b, features)
    back, ok2, _ = flow(b, a, dest)
    valid = ((ok & ok2).ravel() > 0) & (np.linalg.norm(back - features, axis=2).ravel() <= 1.5)
    if valid.sum() < 8:
        return
    mat, inliers = cv.estimateAffinePartial2D(features[valid], dest[valid], method=cv.RANSAC)
    if mat is None or inliers.sum() < 8 or inliers.mean() < 0.6:
        return
    src = features[valid][inliers.ravel() > 0].reshape(-1, 2)
    if (np.ptp(src, axis=0) < 0.22 * np.ptp(p, axis=0)).any():
        return
    scale = np.linalg.det(mat[:, :2])
    q = cv.transform(np.float32([p]), mat)[0]
    if not 0.5 < scale < 2 or np.linalg.norm(q.mean(0) - p.mean(0)) > max(
        12, 0.5 * np.linalg.norm(np.ptp(p, axis=0))
    ):
        return
    return q


def propagate(m, t, n, d, progress):
    p = geometry(t, n, m["pts"])
    if p is None or t["locked"]:
        raise ValueError("请选中有效且未锁定的轨迹")

    def gray(frame):
        return cv.cvtColor(frame, cv.COLOR_BGR2GRAY)

    def walk():
        if d > 0:
            for frame in frames(m, n, t["endExclusive"]):
                yield gray(frame)
        else:
            for end in range(n + 1, t["start"], -8):
                yield from reversed([gray(f) for f in frames(m, max(t["start"], end - 8), end)])

    prev = None
    total = t["endExclusive"] - n if d > 0 else n - t["start"] + 1
    for step, img in enumerate(walk()):
        k = str(n + step * d)
        if prev is not None:
            if k in t["keys"] or k in t["overrides"]:
                break
            q = motion(prev, img, p, t["shape"])
            if q is None or cv.absdiff(img, prev).mean() > 45:
                t["review"][k] = "跟踪已中止，请检查余下区间并补关键帧"
                break
            p = q
            t["samples"][k] = p.tolist()
        prev = img
        progress("追踪", step + 1, total)
    return t
