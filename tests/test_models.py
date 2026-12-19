import cv2 as cv
import numpy as np
import pytest
from redactor.detectors import ROOT, Detector


@pytest.mark.parametrize("kind", ["text", "plate", "face"])
def test_real_models(kind):
    if not (ROOT / (("det" if kind == "text" else kind) + ".onnx")).is_file():
        pytest.skip("external model not installed")
    image = np.full((240, 640, 3), 255, np.uint8)
    d = Detector(kind, dict(rule="literal", words=["TEST"]))
    assert not d.detect(image)
    if kind == "text":
        cv.putText(
            image, "TEST 1234", (50, 135), cv.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4, cv.LINE_AA
        )
        assert d.detect(image)
        assert "TEST" in d.model.read(image[70:155, 35:425])[0]
    if kind == "plate":
        a = np.full((400, 640, 3), 60, np.uint8)
        cv.rectangle(a, (170, 180), (470, 255), (255, 255, 255), -1)
        cv.rectangle(a, (175, 185), (465, 250), (0, 0, 0), 2)
        cv.putText(
            a, "TEST 123", (190, 238), cv.FONT_HERSHEY_SIMPLEX, 1.8, (12, 12, 12), 4, cv.LINE_AA
        )
        rect, score = d.detect(a)[0]
        assert score > 0.35 and np.linalg.norm(rect.mean(0) - [320, 218]) < 15
