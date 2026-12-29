import cv2 as cv
import numpy as np
from scipy.optimize import linear_sum_assignment
from .core import track, geometry, box
from .media import frames
from .detectors import Detector
from .accelerate import device, faster_on_gpu


def association_cost(active, items, n, pts):
    cost = np.empty((len(active), len(items)))
    if not cost.size:
        return cost
    rects = np.asarray([rect for rect, _ in items], dtype=float)
    edges = rects[:, 1] - rects[:, 0]
    areas = np.maximum(edges, 0).prod(axis=1)
    sizes = np.linalg.norm(edges, axis=1)
    centers = rects.mean(axis=1)
    # Vectorize over detections, keeping temporary arrays bounded to one row.
    for i, t in enumerate(active):
        prev, _ = prediction(t, n, pts)
        edge = prev[1] - prev[0]
        size = np.linalg.norm(edge)
        span = np.minimum(rects[:, 1], prev[1]) - np.maximum(rects[:, 0], prev[0])
        inter = np.maximum(span, 0).prod(axis=1)
        iou = inter / np.maximum(1, areas + np.maximum(edge, 0).prod() - inter)
        d = np.linalg.norm(centers - prev.mean(0), axis=1) / max(1, size)
        diff = np.abs(size - sizes) / max(1, size)
        cost[i] = 0.65 * (1 - iou) + 0.25 * np.minimum(1, d) + 0.1 * np.minimum(1, diff)
    return cost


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
    cost = association_cost(active, items, n, pts)
    used = set()
    for i, j in matches(cost, items):
        t = active[i]
        rect, score = items[j]
        if (
            cost[i, j] > 0.52
            or np.count_nonzero(cost[:, j] < 0.65) > 1
            or np.count_nonzero(cost[i] < 0.65) > 1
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


def analyze(m, kind, progress, options, gpu=False):
    total = len(m["pts"])
    stage = "CPU"
    detector = None
    if gpu:
        progress("初始化 DirectML", 0, total)
        try:
            detector = Detector(kind, options, gpu=True)
            stage = "GPU · DirectML"
        except Exception:
            stage = "CPU 回退"
    if detector is None:
        detector = Detector(kind, options)
    all_tracks = []
    active = []
    prev = None
    for n, image in enumerate(frames(m)):
        thumb = cv.resize(image, (64, 36), interpolation=cv.INTER_AREA)
        cut = prev is not None and cv.absdiff(thumb, prev).mean() > 38
        prev = thumb
        if n == 0 and gpu == "auto" and detector.gpu:
            progress("扫描 · 自动测速", 0, total)
            cpu = Detector(kind, options)
            if not faster_on_gpu(lambda use: (detector if use else cpu).local(image)):
                detector = cpu
                stage = "CPU"
            del cpu
        try:
            items = detector.detect(image)
        except Exception:
            if not detector.gpu:
                raise
            # Retry the same input before advancing any tracks.
            detector = Detector(kind, options)
            stage = "CPU 回退"
            items = detector.detect(image)
        new = advance_tracks(active, items, n, kind, m, cut)
        all_tracks.extend(t for t in new if t["start"] == n)
        active = new
        progress(f"扫描 · {stage}", n + 1, total)
    return all_tracks


def motion(a, b, p, shape, gpu=False):
    # Retain the full-resolution texture and enough context for the LK pyramid.
    pad = max(96, int(0.5 * np.linalg.norm(np.ptp(p, axis=0))))
    x, y = np.maximum(0, np.floor(p.min(0)).astype(int) - pad)
    r, h = np.minimum(a.shape[::-1], np.ceil(p.max(0)).astype(int) + pad + 1)
    if x >= r or y >= h:
        return
    a, b = a[y:h, x:r], b[y:h, x:r]
    p = p - [x, y]
    u, v = np.maximum(0, np.floor(p.min(0)).astype(int) - 4)
    right, bottom = np.minimum(a.shape[::-1], np.ceil(p.max(0)).astype(int) + 5)
    if u >= right or v >= bottom:
        return
    area = a[v:bottom, u:right]
    mask = np.zeros_like(area)
    outline = box(p) if shape in ("rect", "ellipse") else p
    cv.fillPoly(mask, [np.int32(outline - [u, v])], 255)
    features = cv.goodFeaturesToTrack(area, 100, 0.01, 4, mask=mask)
    if features is None or len(features) < 8:
        return
    features += np.float32([u, v])

    def flow(x, y, points):
        return cv.calcOpticalFlowPyrLK(x, y, points, None, winSize=(21, 21), maxLevel=3)

    if gpu:
        a, b = cv.UMat(a), cv.UMat(b)
        dest, ok, _ = flow(a, b, cv.UMat(features))
        back, ok2, _ = flow(b, a, dest)
        dest, ok, back, ok2 = (u.get() for u in (dest, ok, back, ok2))
    else:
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
    return q + [x, y]


def propagate(m, t, n, d, progress, gpu=False):
    p = geometry(t, n, m["pts"])
    if p is None or t["locked"]:
        raise ValueError("请选中有效且未锁定的轨迹")

    name = device() if gpu else ""

    def walk():
        if d > 0:
            yield from frames(m, n, t["endExclusive"], gray=True)
        else:
            chunk = max(1, min(250, (192 << 20) // (m["width"] * m["height"])))
            for end in range(n + 1, t["start"], -chunk):
                yield from reversed(list(frames(m, max(t["start"], end - chunk), end, gray=True)))

    prev = None
    total = t["endExclusive"] - n if d > 0 else n - t["start"] + 1
    for step, img in enumerate(walk()):
        k = str(n + step * d)
        if prev is not None:
            if k in t["keys"] or k in t["overrides"]:
                break
            if name and gpu == "auto" and step == 1:
                if not faster_on_gpu(lambda use: motion(prev, img, p, t["shape"], gpu=use)):
                    name = ""
            try:
                q = motion(prev, img, p, t["shape"], gpu=bool(name))
            except (cv.error, RuntimeError):
                if not name:
                    raise
                name = ""
                q = motion(prev, img, p, t["shape"])
            if q is None or cv.norm(img, prev, cv.NORM_L1) > 39 * img.size:
                t["review"][k] = "跟踪已中止，请检查余下区间并补关键帧"
                break
            p = q
            t["samples"][k] = p.tolist()
        prev = img
        stage = f"追踪 · GPU {name}" if name else "追踪 · CPU"
        progress("追踪 · 自动测速" if not step and gpu == "auto" else stage, step + 1, total)
    return t
