from PySide6.QtCore import Qt,QPoint
from redactor.ui import Editor
from test_media import sample

def test_editor(tmp_path,qtbot):
    w=Editor()
    qtbot.addWidget(w)
    w.show()
    w.open(sample(tmp_path/"视频.mp4"))
    qtbot.wait(80)
    view=w.canvas.viewport()
    center=view.rect().center()
    qtbot.mousePress(view,Qt.LeftButton,pos=center-QPoint(40,40))
    qtbot.mouseRelease(view,Qt.LeftButton,pos=center+QPoint(40,40))
    assert len(w.tracks)==1
    w.last.setValue(4)
    assert w.tracks[0]["endExclusive"]==5
