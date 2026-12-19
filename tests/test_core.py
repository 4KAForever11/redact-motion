import json
import numpy as np
import pytest
from redactor.core import appendix, geometry, render, track, patch
from redactor.storage import save, validate
from redactor.media import index
from test_media import sample
from fixtures import plate_reference as ref


def test_plate():
    ref.main()
    pts = list(range(1168))
    ts = appendix(ref.DATA)
    assert [sum(geometry(t, n, pts) is not None for n in pts) for t in ts] == [206, 24, 47]
    for t, row in zip(ts, ref.DATA["tracks"]):
        for n, xy, d in ref.samples(row):
            p = geometry(t, n, pts)
            np.testing.assert_allclose(p, xy, atol=1e-6)
            assert patch(t, p, n, 3840, 2160)[1].max() == 255
    assert geometry(ts[-1], 596, pts)[1, 0] == 391
    assert geometry(ts[-1], 597, pts)[1, 0] == 90
    assert geometry(ts[-1], 598, pts) is None


def test_time():
    t = track("face", "ellipse", [[1, 2], [10, 9]], 0, 3)
    t["keys"]["2"] = [[21, 2], [30, 9]]
    assert geometry(t, 1, [100, 101, 110])[0, 0] == 3


@pytest.mark.parametrize("mode", ["solid", "synthetic"])
def test_privacy(mode):
    t = track("plate", "quad", [[-8, 3], [85, 7], [87, 81], [-1, 86]], 0, 1)
    t.update(mode=mode, feather=5)
    a, b = (render(np.full((96, 96, 3), v, np.uint8), [t], 0, [0]) for v in [0, 250])
    assert np.array_equal(a[10:81, :85], b[10:81, :85])


def test_relink(tmp_path):
    m = index(sample(tmp_path / "中文.mp4"))
    t = track("custom", "rect", [[1, 2], [5, 8]], 0, 2)
    p = tmp_path / "1.redact.json"
    save(p, m, [t], 1)
    data = json.loads(p.read_text("utf-8"))
    assert validate(data, m) == [t]
    with pytest.raises(ValueError):
        validate(data, dict(m, fingerprint="other"))
