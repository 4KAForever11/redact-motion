from PySide6.QtCore import Qt, QPoint
from redactor.ui import Editor
from test_media import sample


def test_editor(tmp_path, qtbot):
    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.show()
    w.open(sample(tmp_path / "视频.mp4"))
    qtbot.wait(80)
    view = w.canvas.viewport()
    center = view.rect().center()
    qtbot.mousePress(view, Qt.LeftButton, pos=center - QPoint(40, 40))
    qtbot.mouseRelease(view, Qt.LeftButton, pos=center + QPoint(40, 40))
    assert len(w.tracks) == 1
    x, y = w.tracks[0]["keys"]["0"][0]
    scale = w.canvas.transform().m11()
    assert abs(x - (80 - 40 / scale)) < 1 and abs(y - (48 - 40 / scale)) < 1
    w.canvas.scale(2, 2)
    w.canvas.centerOn(x, y)
    pt = w.canvas.mapFromScene(x, y)
    qtbot.mousePress(view, Qt.LeftButton, pos=pt)
    qtbot.mouseRelease(view, Qt.LeftButton, pos=pt + QPoint(20, 10))
    a, b = w.tracks[0]["keys"]["0"][0]
    assert abs(a - x - 10 / scale) < 1 and abs(b - y - 5 / scale) < 1
    w.last.setValue(4)
    assert w.tracks[0]["endExclusive"] == 5
    w.undo()
    assert w.last.value() == 11
    w.redo()
    assert w.last.value() == 4
    w.slider.setValue(2)
    qtbot.waitUntil(lambda: w.n == 2)
    w.split()
    assert len(w.tracks) == 2
    w.fields["locked"].click()
    w.remove()
    assert len(w.tracks) == 2
    w.grab().save(str(tmp_path / "ui.png"))


def test_jobs(tmp_path, qtbot):
    w = Editor()
    qtbot.addWidget(w)
    errors = []
    w.warn = errors.append
    w.ask = lambda _: True
    w.load(str(sample(tmp_path / "输入.mp4")))
    qtbot.waitUntil(lambda: w.process is None, timeout=20000)
    assert not errors and w.m
    w.add([[2, 2], [52, 52]])
    w.launch("track", w.detected, m=w.m, t=w.current, n=0, d=1)
    w.record()
    qtbot.waitUntil(lambda: w.process is None, timeout=20000)
    assert not errors and "版本" in w.status.text()
    w.launch("export", lambda _: None, m=w.m, tracks=w.tracks, target=str(tmp_path / "输出.mp4"))
    w.cancel()
    qtbot.waitUntil(lambda: w.process is None, timeout=20000)
    assert not errors and not (tmp_path / "输出.mp4").exists()


def test_autosave(tmp_path, qtbot):
    w = Editor()
    w.ask = lambda _: True
    qtbot.addWidget(w)
    w.recovery = tmp_path / "recovery.redact.json"
    w.open(sample(tmp_path / "clip.mp4"))
    w.add([[10, 10], [50, 60]])
    qtbot.waitUntil(w.recovery.is_file, timeout=5000)
    b = Editor()
    qtbot.addWidget(b)
    b.open(w.recovery)
    assert b.tracks == w.tracks
    w.clear_backup()
    assert not w.recovery.exists()


def test_scrub_and_play(tmp_path, qtbot):
    w = Editor()
    qtbot.addWidget(w)
    errors = []
    w.warn = lambda message: errors.append(message)
    w.open(sample(tmp_path / "preview.mp4", count=50))
    for n in [38, 1, 10, 2, 45, 26, 8, 36, 24]:
        w.slider.setValue(n)
    qtbot.waitUntil(lambda: w.n == 24)
    assert w.frame[50, 24].max() < 25
    w.play()
    qtbot.waitUntil(lambda: w.n == 49 and not w.playing)
    w.step(-1)
    qtbot.waitUntil(lambda: w.n == 48)
    assert w.frame[50, 48].max() < 25
    assert not errors
