import av
import numpy as np
import pytest
from redactor.core import track, render
from redactor.media import digest, index, export, frames


def sample(path, count=12, rate=60, audio=True, options=None):
    with av.open(str(path), "w") as out:
        v = out.add_stream("libx264", rate=rate)
        if options:
            v.options = options
        v.width, v.height = 160, 96
        if audio:
            a = out.add_stream("aac", rate=48000)
        for n in range(count):
            frame = np.full((96, 160, 3), 210, np.uint8)
            frame[:, n % 160] = 0
            out.mux(v.encode(av.VideoFrame.from_ndarray(frame, format="bgr24")))
            if audio:
                af = av.AudioFrame.from_ndarray(
                    np.zeros((2, 800), np.float32), format="fltp", layout="stereo"
                )
                af.sample_rate = 48000
                out.mux(a.encode(af))
        out.mux(v.encode(None))
        if audio:
            out.mux(a.encode(None))
    return path


def test_roundtrip(tmp_path):
    source = sample(tmp_path / "测试 (1).mp4")
    m = index(source)
    t = track("custom", "rect", [[10, 10], [70, 60]], 2, 7)
    dst = tmp_path / "成片.mp4"
    export(m, [t], dst)
    result = list(frames(index(dst)))
    assert len(result) == 12
    assert [n for n, f in enumerate(result) if f[30, 30].max() < 30] == list(range(2, 7))
    assert digest(source) == m["fingerprint"]
    with pytest.raises(ValueError):
        export(m, [t], source)
    assert index(dst)["audio"][0]["codec"] == "aac"


def test_solid():
    t = track("custom", "rect", [[20, 10], [70, 70]], 0, 1)
    for x in (0, 255):
        assert render(np.full((80, 80, 3), x, np.uint8), [t], 0, [0])[30, 40].max() < 30


from fractions import Fraction


@pytest.mark.parametrize("rot,rate", [(90, Fraction(30000, 1001)), (0, Fraction(60))])
def test_vfr(tmp_path, rot, rate):
    src = tmp_path / "旋转.mov"
    with av.open(str(src), "w") as out:
        v = out.add_stream("libx264", rate=rate)
        v.width, v.height = 160, 96
        v.set_display_rotation(rot)
        v.codec_context.time_base = 1 / rate
        out.metadata["title"] = "private"
        for n in [0, 1, 3, 4, 7]:
            f = av.VideoFrame.from_ndarray(np.full((96, 160, 3), 180, np.uint8), format="bgr24")
            f.pts = n
            f.time_base = 1 / rate
            out.mux(v.encode(f))
        out.mux(v.encode(None))
    m = index(src)
    assert m["height"] == (160 if rot else 96)
    dst = tmp_path / "out.mp4"
    export(m, [track("custom", "rect", [[1, 1], [30, 30]], 1, 2)], dst)
    info = index(dst)
    assert not info["rotation"]
    assert len(set(np.diff(info["pts"]))) > 1
    assert info["tail"] * Fraction(*info["timeBase"]) == m["tail"] * Fraction(*m["timeBase"])
    with av.open(str(dst)) as c:
        assert "title" not in c.metadata


def test_pcm_and_mute(tmp_path):
    src = tmp_path / "双音轨.mov"
    with av.open(str(src), "w") as out:
        v = out.add_stream("libx264", rate=60)
        v.width, v.height = 160, 96
        audio = [out.add_stream(codec, rate=48000) for codec in ["aac", "pcm_s16le"]]
        for n in range(60):
            out.mux(
                v.encode(
                    av.VideoFrame.from_ndarray(np.full((96, 160, 3), 160, np.uint8), format="bgr24")
                )
            )
            for a in audio:
                af = av.AudioFrame.from_ndarray(
                    np.zeros((2, 800), np.float32), format="fltp", layout="stereo"
                )
                af.sample_rate = 48000
                af.time_base = Fraction(1, 48000)
                af.pts = n * 800 + 4800
                out.mux(a.encode(af))
        for a in [v, *audio]:
            out.mux(a.encode(None))
    m = index(src)
    target = tmp_path / "静音.mp4"
    for i in (-1, 0, 1):
        export(m, [track("custom", "rect", [[10, 10], [50, 60]], 1, 2)], target, i)
        assert len(index(target)["audio"]) == int(i >= 0)
