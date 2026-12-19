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
    w.last.setValue(4)
    assert w.tracks[0]["endExclusive"] == 5
    w.undo()
    assert w.last.value() == 11
    w.redo()
    assert w.last.value() == 4
    w.slider.setValue(2)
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
