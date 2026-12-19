from PySide6.QtCore import Qt,QPoint
from redactor.ui import Editor
from test_media import sample

def test_editor(tmp_path,qtbot):
    w=Editor()
    qtbot.addWidget(w)
    w.ask=lambda _:True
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
    w.undo()
    assert w.last.value()==11
    w.redo()
    assert w.last.value()==4
    w.slider.setValue(2)
    w.split()
    assert len(w.tracks)==2
    w.fields["locked"].click()
    w.remove()
    assert len(w.tracks)==2
    w.grab().save(str(tmp_path/"ui.png"))
