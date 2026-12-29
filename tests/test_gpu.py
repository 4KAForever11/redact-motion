import av
import cv2 as cv
import numpy as np
import pytest
from redactor import media
from redactor.analysis import analyze
from redactor.core import track
from redactor.detectors import ROOT, Detector
from test_media import sample


def test_hardware_or_fallback(tmp_path):
    src = tmp_path / "encode.mp4"
    with av.open(str(src), "w") as out:
        v = out.add_stream("libx264", rate=30)
        v.width, v.height = 1280, 720
        for i in range(20):
            frame = np.full((720, 1280, 3), 195, np.uint8)
            frame[60:140, 40 + i * 10 : 60 + i * 10] = 0
            out.mux(v.encode(av.VideoFrame.from_ndarray(frame, format="bgr24")))
        out.mux(v.encode(None))
    m = media.index(src)
    stages = []
    dest = tmp_path / "out.mp4"
    t = track("custom", "rect", [[300, 300], [500, 500]], 4, 12)
    media.export(m, [t], dest, gpu=True, progress=lambda stage, *_: stages.append(stage))
    assert any(x.startswith(("编码 · GPU", "编码 · CPU 回退")) for x in stages)
    frames = list(media.frames(media.index(dest)))
    assert len(frames) == 20
    for i, f in enumerate(frames):
        assert (f[400, 400].max() < 40) == (4 <= i < 12)
        assert f[100, 50 + i * 10].max() < 40
    stages.clear()
    media.export(m, [t], dest, gpu="auto", progress=lambda stage, *_: stages.append(stage))
    assert any(x.startswith("编码 · ") for x in stages)


def test_no_hardware_and_cancel(tmp_path, monkeypatch):
    m = media.index(sample(tmp_path / "in.mp4"))
    t = track("custom", "rect", [[20, 20], [90, 80]], 0, 10)
    path = tmp_path / "existing.mp4"
    path.write_bytes(b"old")
    monkeypatch.setattr(media, "HARDWARE", ["missing_encoder"])

    def cancel(stage, *_):
        if "编码" in stage:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        media.export(m, [t], path, gpu=True, progress=cancel)
    assert path.read_bytes() == b"old" and not list(tmp_path.glob("*.partial.mp4"))
    media.export(m, [t], path, gpu=True)
    assert len(media.index(path)["pts"]) == 12 and media.index(path)["audio"][0]["codec"] == "aac"


@pytest.mark.parametrize("kind", ["face", "plate", "text"])
def test_scan_backends(kind, tmp_path):
    if not (ROOT / ("det.onnx" if kind == "text" else kind + ".onnx")).exists():
        pytest.skip("external model not installed")
    m = media.index(sample(tmp_path / "scan.mp4", count=3))
    stages = []
    result = analyze(m, kind, lambda stage, *_: stages.append(stage), {"rule": "all"}, gpu=True)
    assert not result
    assert any("DirectML" in x or "CPU 回退" in x for x in stages)
    if kind == "text" and any("GPU" in x for x in stages):
        image = np.full((130, 440, 3), 255, np.uint8)
        cv.putText(
            image, "TEST 1234", (10, 90), cv.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4, cv.LINE_AA
        )
        d = Detector(kind, {"rule": "literal", "words": ["TEST"]}, gpu=True)
        assert d.detect(image)


def test_scan_fallback_same_frame(tmp_path, monkeypatch):
    import redactor.analysis as scan

    m = media.index(sample(tmp_path / "fallback.mp4", count=4))

    class FailingDevice:
        def __init__(self, kind, options, gpu=False):
            self.gpu = gpu

        def detect(self, image):
            n = int(image[45, :, 0].argmin())
            if self.gpu and n == 2:
                raise RuntimeError("device lost")
            return [(np.array([[5 + n, 10], [65 + n, 60]]), 0.95)]

    monkeypatch.setattr(scan, "Detector", FailingDevice)
    tracks = scan.analyze(m, "plate", lambda *_: None, {}, gpu=True)
    assert len(tracks) == 1 and set(tracks[0]["keys"]) == {"0", "1", "2", "3"}


def test_encoder_retries_keep_both_fingerprint_checks(tmp_path, monkeypatch):
    src = sample(tmp_path / "retry.mp4")
    m = media.index(src)
    t = track("custom", "rect", [[30, 30], [70, 70]], 0, 12)
    dest = tmp_path / "out.mp4"
    checks = []
    attempts = []
    digest = media.digest

    def counted(path):
        checks.append(path)
        return digest(path)

    def unavailable(m, encoder):
        attempts.append(encoder)
        raise ValueError("unsupported")

    monkeypatch.setattr(media, "digest", counted)
    monkeypatch.setattr(media, "benchmark", unavailable)
    monkeypatch.setattr(media, "HARDWARE", ["h264_nvenc", "h264_qsv"])
    monkeypatch.setattr(av, "codecs_available", set(media.HARDWARE))
    media.export(m, [t], dest, gpu="auto")
    assert attempts == list(media.HARDWARE) and len(checks) == 2
    before = digest(dest)

    def change(stage, *_):
        if stage == "完成":
            with src.open("ab") as f:
                f.write(b"changed")

    with pytest.raises(ValueError, match="原片已改变"):
        media.export(m, [t], dest, gpu="auto", progress=change)
    assert digest(dest) == before
