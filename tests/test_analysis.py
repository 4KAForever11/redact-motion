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
