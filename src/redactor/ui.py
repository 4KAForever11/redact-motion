import sys
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from .core import render,track
from .media import frames,index,export

class Canvas(W.QGraphicsView):
    def __init__(self,editor):
        super().__init__()
        self.editor=editor
        self.setScene(W.QGraphicsScene(self))
        self.pic=self.scene().addPixmap(G.QPixmap())
        self.setRenderHint(G.QPainter.SmoothPixmapTransform)
        self.setMinimumSize(360,200)
        self.setCursor(C.Qt.CrossCursor)
    def show_frame(self,bgr):
        h,w=bgr.shape[:2]
        img=G.QImage(bgr.data,w,h,bgr.strides[0],G.QImage.Format_BGR888)
        self.pic.setPixmap(G.QPixmap.fromImage(img))
        self.setSceneRect(0,0,w,h)
        self.fitInView(self.sceneRect(),C.Qt.KeepAspectRatio)
    def mousePressEvent(self,e):
        self.anchor=self.mapToScene(e.pos())
    def mouseReleaseEvent(self,e):
        if self.editor.m:
            b=self.mapToScene(e.pos())
            self.editor.add([[self.anchor.x(),self.anchor.y()],[b.x(),b.y()]])

class Editor(W.QWidget):
    def __init__(self):
        super().__init__()
        self.resize(1120,720)
        self.setWindowTitle("Redact Motion · 视频打码")
        self.m=None
        layout=W.QVBoxLayout(self)
        row=W.QHBoxLayout()
        layout.addLayout(row)
        for name,action in [("打开视频",self.load),("导出 MP4",self.save)]:
            btn=W.QPushButton(name)
            btn.clicked.connect(action)
            row.addWidget(btn)
        self.canvas=Canvas(self)
        layout.addWidget(self.canvas)
        self.slider=W.QSlider(C.Qt.Horizontal)
        self.slider.valueChanged.connect(self.seek)
        layout.addWidget(self.slider)
        self.first=W.QSpinBox()
        self.last=W.QSpinBox()
        for name,w in [("入点",self.first),("出点",self.last)]:
            row.addWidget(W.QLabel(name))
            row.addWidget(w)
            w.valueChanged.connect(self.change)
    def load(self):
        path=W.QFileDialog.getOpenFileName(self,"打开视频")[0]
        if path:
            try:self.open(path)
            except Exception as e:W.QMessageBox.warning(self,"打开失败",str(e))
    def open(self,path):
        self.m=index(path)
        self.tracks=[]
        for w in [self.first,self.last,self.slider]:w.setMaximum(len(self.m["pts"])-1)
        self.slider.setValue(0)
        self.seek(0)
    def add(self,xy):
        self.tracks=[track("custom","rect",xy,self.n,len(self.m["pts"]))]
        self.last.setValue(self.last.maximum())
        self.first.setValue(self.n)
        self.change()
    def change(self):
        if self.m and self.tracks:
            self.tracks[0].update(start=self.first.value(),endExclusive=self.last.value()+1)
            self.preview()
    def seek(self,n):
        if self.m:
            self.n=n
            self.frame=next(frames(self.m,n))
            self.preview()
    def preview(self):
        self.canvas.show_frame(render(self.frame,self.tracks,self.n,self.m["pts"]))
    def save(self):
        if not self.m:return
        path=W.QFileDialog.getSaveFileName(self,"导出","","MP4 (*.mp4)")[0]
        if path:
            try:export(self.m,self.tracks,path)
            except Exception as e:W.QMessageBox.warning(self,"导出失败",str(e))

def main():
    app=W.QApplication(sys.argv)
    window=Editor()
    window.show()
    app.exec()
