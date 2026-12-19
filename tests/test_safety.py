import av
import numpy as np
import pytest
from redactor.core import track
from redactor.media import export, index
from redactor.yuv import paint, view
from redactor import detectors
from test_media import sample


@pytest.mark.parametrize("mode", ["solid", "synthetic"])
def test_stride_chroma(mode):
    t = track("plate", "quad", [[5, 7], [37, 7], [38, 26], [5, 25]], 0, 1)
    t.update(margin=0, mode=mode)

    def protected(value):
        inp = av.VideoFrame(70, 42, "yuv420p")
        for p in inp.planes:
            view(p).fill(value)
        vf = paint(inp, [t], 0, [0])
        return [view(p).copy() for p in vf.planes]

    a, b = protected(20), protected(210)
    assert np.array_equal(a[0][7:26, 5:38], b[0][7:26, 5:38])
    for c in [1, 2]:
        assert np.array_equal(a[c][3:13, 2:19], b[c][3:13, 2:19])
    assert a[0][40, 60] == 20 and b[0][40, 60] == 210


def test_abort_existing(tmp_path):
    source = sample(tmp_path / "原片.mp4")
    m = index(source)
    dst = tmp_path / "旧成片.mp4"
    dst.write_bytes(b"previous")

    def stop(stage, done, total):
        if stage == "校验" and done == 3:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        export(m, [track("custom", "rect", [[12, 24], [41, 53]], 0, 1)], dst, progress=stop)
    assert dst.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.partial.mp4"))
    alias = tmp_path / "alias.mp4"
    alias.hardlink_to(source)
    with pytest.raises(ValueError, match="原始文件"):
        export(m, [], alias)


def test_corrupt_model(tmp_path, monkeypatch):
    monkeypatch.setattr(detectors, "ROOT", tmp_path)
    (tmp_path / "face.onnx").write_bytes(b"broken")
    with pytest.raises(ValueError, match="校验失败"):
        detectors.Detector("face", {})


def test_single_frame_and_24(tmp_path):
    m = index(sample(tmp_path / "short.mp4", count=40, audio=False))
    ts = [track("custom", "rect", [[25, 25], [55, 55]], a, b) for a, b in [(2, 3), (9, 33)]]
    out = tmp_path / "output.mp4"
    export(m, ts, out)
    with av.open(str(out)) as c:
        assert [n for n, f in enumerate(c.decode(video=0)) if view(f.planes[0])[40, 40] < 40] == [
            2,
            *range(9, 33),
        ]
