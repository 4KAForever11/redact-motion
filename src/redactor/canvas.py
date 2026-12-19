from pathlib import Path
import numpy as np
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from .core import box, geometry


def icon(name, color="#dde3e8"):
    data = (Path(__file__).parent / "icons" / (name + ".svg")).read_bytes()
    pm = G.QPixmap()
    pm.loadFromData(data.replace(b"currentColor", color.encode()), "SVG")
    return G.QIcon(pm)


class Canvas(W.QGraphicsView):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setScene(W.QGraphicsScene(self))
        self.pic = self.scene().addPixmap(G.QPixmap())
        self.setRenderHint(G.QPainter.SmoothPixmapTransform)
        self.setMinimumSize(320, 190)
        self.setMouseTracking(True)
        self.setCursor(C.Qt.CrossCursor)
        self.setFocusPolicy(C.Qt.StrongFocus)
        self.setTransformationAnchor(W.QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.auto = True
        self.reset()

    def reset(self):
        self.drag = self.pan = self.draft = None
        self.poly = []
        self.viewport().update()

    def fit(self):
        self.auto = True
        self.fitInView(self.sceneRect(), C.Qt.KeepAspectRatio)

    def actual(self):
        self.auto = False
        self.resetTransform()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.auto:
            self.fit()

    def wheelEvent(self, e):
        z = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        if 0.01 < self.transform().m11() * z < 30:
            self.auto = False
            self.scale(z, z)

    def show_frame(self, bgr):
        h, w = bgr.shape[:2]
        img = G.QImage(bgr.data, w, h, bgr.strides[0], G.QImage.Format_BGR888)
        self.pic.setPixmap(G.QPixmap.fromImage(img))
        if self.sceneRect().size() != C.QSizeF(w, h):
            self.setSceneRect(0, 0, w, h)
            self.fit()
        self.viewport().update()

    def drawForeground(self, p, rect):
        ed = self.editor
        if not ed.m or ed.compare:
            return
        s = 4 / self.transform().m11()
        p.setRenderHint(G.QPainter.Antialiasing)

        def outline(xy, shape, active):
            pts = G.QPolygonF([C.QPointF(*a) for a in xy])
            c = G.QColor("#57eed1" if active else "#abb7c4")
            p.setPen(G.QPen(c, 1.5 * s / 4, C.Qt.DashLine))
            p.setBrush(C.Qt.NoBrush)
            if shape == "ellipse":
                p.drawEllipse(pts.boundingRect())
            elif shape == "rect":
                p.drawRect(pts.boundingRect())
            else:
                p.drawPolygon(pts)
            if active:
                p.setBrush(c)
                for a in pts:
                    p.drawRect(C.QRectF(a.x() - s, a.y() - s, s * 2, s * 2))

        for t in ed.tracks:
            if t["hidden"]:
                continue
            xy = geometry(t, ed.n, ed.m["pts"])
            if xy is not None:
                outline(xy, t["shape"], t is ed.current)
        if self.draft is not None:
            outline(*self.draft, True)
        if self.poly:
            outline(self.poly, "polygon", True)

    def point(self, e):
        p = self.mapToScene(e.position().toPoint())
        return np.array([p.x(), p.y()])

    def mousePressEvent(self, e):
        ed = self.editor
        if not ed.m or ed.compare:
            return
        ed.stop()
        self.setFocus()
        if e.button() != C.Qt.LeftButton:
            self.pan = e.position().toPoint()
            return
        self.start = self.point(e)
        if ed.shape.currentData() == "polygon" and (self.poly or ed.current is None):
            self.poly.append(self.start.tolist())
            self.viewport().update()
            return
        if not e.modifiers() & C.Qt.ShiftModifier:
            for i in reversed(range(len(ed.tracks))):
                t = ed.tracks[i]
                p = geometry(t, ed.n, ed.m["pts"])
                if p is None or t["hidden"] or t["locked"]:
                    continue
                dist = np.linalg.norm(p - self.start, axis=1) * self.transform().m11()
                hit = dist.min() < 10
                if hit or ((self.start >= p.min(0)) & (self.start <= p.max(0))).all():
                    ed.select(i)
                    self.drag = (p, int(dist.argmin()) if hit else None)
                    return
        if ed.shape.currentData() == "polygon":
            self.poly.append(self.start.tolist())
        else:
            self.drag = (None, None)

    def mouseDoubleClickEvent(self, e):
        if self.poly:
            pts = self.poly
            self.reset()
            if len(pts) >= 3:
                self.editor.add(pts)

    def update_drag(self, e):
        p, k = self.drag
        current = self.point(e)
        if p is None:
            q = np.array([self.start, current])
            shape = self.editor.shape.currentData()
            if shape == "quad":
                q = box(q)
        else:
            q = p.copy()
            if k is None:
                q += current - self.start
            else:
                q[k] = current
            shape = self.editor.current["shape"]
        self.draft = (q, shape)
        self.viewport().update()

    def mouseMoveEvent(self, e):
        if self.pan is not None:
            d = self.pan - e.position().toPoint()
            self.pan = e.position().toPoint()
            for bar, delta in [
                (self.horizontalScrollBar(), d.x()),
                (self.verticalScrollBar(), d.y()),
            ]:
                bar.setValue(bar.value() + delta)
        elif self.drag is not None:
            self.update_drag(e)

    def mouseReleaseEvent(self, e):
        self.pan = None
        if self.drag is None:
            return
        self.update_drag(e)
        q, shape = self.draft
        new = self.drag[0] is None
        self.reset()
        if np.ptp(q, axis=0).min() >= 1 and np.linalg.norm(self.point(e) - self.start) > 0:
            if new:
                self.editor.add(q.tolist())
            else:
                self.editor.key(q.tolist())


class Timeline(W.QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.setMinimumHeight(50)

    def paintEvent(self, e):
        ed = self.ed
        if not ed.m:
            return
        p = G.QPainter(self)
        dx = (self.width() - 4) / len(ed.m["pts"])
        for i, t in enumerate(ed.tracks):
            y = i * 23 + 2
            left = t["start"]
            color = "#266e63" if t is ed.current else "#35475e"
            p.fillRect(
                int(left * dx) + 2,
                y,
                max(2, int((t["endExclusive"] - left) * dx)),
                19,
                G.QColor(color if t["enabled"] else "#444448"),
            )
            p.setPen(G.QColor("#c7d8e7"))
            for k in set(t["keys"]) | set(t["overrides"]):
                if left <= int(k) < t["endExclusive"]:
                    p.drawText(int(int(k) * dx), y + 14, "◆")
            p.setPen(G.QColor("#ffbc74"))
            for k in t["review"]:
                p.drawText(int(int(k) * dx) + 2, y + 14, "!")
        p.fillRect(int(ed.n * dx) + 2, 0, 2, self.height(), G.QColor("#5deacb"))

    def mousePressEvent(self, e):
        if self.ed.m:
            self.ed.select(int(e.position().y() // 23))
            self.ed.slider.setValue(
                round((e.position().x() - 2) * len(self.ed.m["pts"]) / (self.width() - 4))
            )
