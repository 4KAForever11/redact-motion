import numpy as np
import cv2 as cv
from redactor.analysis import associate, motion


def test_optical_flow():
    a = np.zeros((150, 200), np.uint8)
    p = np.array([[30, 30], [98, 98]])
    assert motion(a, a, p, "rect") is None
    a[30:99, 30:99] = np.random.default_rng(1).integers(0, 255, (69, 69), np.uint8)
    b = cv.warpAffine(a, np.float32([[1, 0, 6], [0, 1, -2]]), (200, 150))
    np.testing.assert_allclose(motion(a, b, p, "rect"), p + [6, -2], atol=0.3)
    np.testing.assert_allclose(motion(b, a, p + [6, -2], "rect"), p, atol=0.3)


def test_crossing():
    r = np.array([[0.0, 0.0], [40, 40]])
    a = associate([], [(r, 0.8), (r + 8, 0.9)], 0, "face", [0, 1])
    b = associate(a, [(r + 4, 0.8), (r + 5, 0.95)], 1, "face", [0, 1])
    assert len(b) == 2 and all("1" in t["review"] for t in b)
    assert not associate(b, [], 2, "face", [0, 1, 2])


def test_dense_cost_matches_pairwise_formula():
    from redactor.analysis import association_cost

    rng = np.random.default_rng(46)
    rects = np.sort(rng.uniform(-20, 400, (50, 2, 2)), axis=1)
    rects[0] = 0
    items = [(r, 0.8) for r in rects]
    active = associate([], items, 0, "text", [0, 1])
    cost = association_cost(active, items, 1, [0, 1])
    expected = np.empty_like(cost)
    for i, a in enumerate(rects):
        size = np.linalg.norm(a[1] - a[0])
        for j, (b, _) in enumerate(items):
            inter = np.maximum(0, np.minimum(a[1], b[1]) - np.maximum(a[0], b[0])).prod()
            union = (a[1] - a[0]).prod() + (b[1] - b[0]).prod() - inter
            d = np.linalg.norm(b.mean(0) - a.mean(0)) / max(1, size)
            diff = abs(size - np.linalg.norm(b[1] - b[0])) / max(1, size)
            expected[i, j] = (
                0.65 * (1 - inter / max(1, union)) + 0.25 * min(1, d) + 0.1 * min(1, diff)
            )
    np.testing.assert_allclose(cost, expected, atol=1e-12, rtol=0)
