import numpy as np
from PySide6 import QtCore as C
from redactor.analysis import advance_tracks
from redactor.core import geometry
from redactor.review import pending, Review
from redactor.ui import Editor
from redactor.storage import save
from test_media import sample


def test_reacquire():
    m = {"pts": list(range(12)), "timeBase": [1, 30]}
    p = np.array([[10, 10], [40, 30]], float)
    active = []
    for n in range(5):
        items = [] if n in (2, 3) else [(p + [n * 5, 0], 0.95)]
        active = advance_tracks(active, items, n, "text", m, False)
        assert len(active) == 1
        if n == 0:
            initial = active[0]
    assert active[0] is initial and initial["endExclusive"] == 5
    for n in (2, 3):
        a, b = geometry(initial, n, m["pts"])
        assert a[0] <= 15 and b[0] >= 60 and str(n) in initial["review"]
    assert "4" in initial["review"]
    assert advance_tracks(active, [], 5, "text", m, True) == []
    assert initial["endExclusive"] == 5


def test_stop_after_three():
    m = {"pts": list(range(6)), "timeBase": [1, 60]}
    active = advance_tracks([], [(np.array([[3.0, 5.0], [30.0, 60.0]]), 0.9)], 0, "plate", m, False)
    t = active[0]
    for n in range(1, 5):
        active = advance_tracks(active, [], n, "plate", m, False)
    assert not active and t["endExclusive"] == 4


def test_no_prediction_across_vfr_pause():
    m = {"pts": [0, 70], "timeBase": [1, 100]}
    active = advance_tracks([], [(np.array([[3.0, 5.0], [30.0, 60.0]]), 0.9)], 0, "face", m, False)
    assert not advance_tracks(active, [], 1, "face", m, False)


def test_review_exclusion(qtbot, tmp_path):
    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.open(sample(tmp_path / "input.mp4"))
    w.add([[20, 20], [80, 65]])
    w.current["review"] = {"3": "低置信度"}

    def dismiss():
        d = w.findChild(Review)
        if d:
            d.grab().save(str(tmp_path / "dialog.png"))
            d.done(3)

    C.QTimer.singleShot(100, dismiss)
    w.review()
    assert w.n == 3 and not pending(w.tracks)
    assert geometry(w.current, 3, w.m["pts"]) is None
    assert geometry(w.current, 4, w.m["pts"]) is not None
    w.undo()
    assert pending(w.tracks)
    w.redo()
    p = tmp_path / "p.redact.json"
    save(p, w.m, w.tracks, w.rev)
    w.open(p)
    w.slider.setValue(3)
    assert not w.panel.isEnabled()
    qtbot.waitUntil(lambda: w.n == 3)
    assert w.current["overrides"]["3"] is None
    w.clear_override()
    assert pending(w.tracks)
    assert geometry(w.current, 3, w.m["pts"]) is not None
