from pathlib import Path
from functools import lru_cache
import numpy as np
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from .core import box, geometry


def handles(xy, shape):
    return box(xy) if shape in ("rect", "ellipse") else xy


def contains(xy, shape, point):
    if shape == "ellipse":
        radius = np.maximum(np.ptp(xy, axis=0) / 2, 1e-6)
        return np.linalg.norm((point - xy.mean(axis=0)) / radius) <= 1
    polygon = G.QPolygonF([C.QPointF(*p) for p in handles(xy, shape)])
    return polygon.containsPoint(C.QPointF(*point), C.Qt.OddEvenFill)


@lru_cache(64)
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
        width, height = self.editor.m["width"], self.editor.m["height"]
        self.pic.setTransform(G.QTransform.fromScale(width / w, height / h))
        w, h = width, height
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
            pts = G.QPolygonF([C.QPointF(*a) for a in handles(np.asarray(xy), shape)])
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
        p = self.viewportTransform().inverted()[0].map(e.position())
        return np.array([p.x(), p.y()])

    def mousePressEvent(self, e):
        ed = self.editor
        if not ed.m or ed.compare or ed.n != ed.slider.value():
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
                dist = (
                    np.linalg.norm(handles(p, t["shape"]) - self.start, axis=1)
                    * self.transform().m11()
                )
                hit = dist.min() < 10
                if hit or contains(p, t["shape"], self.start):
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
            shape = self.editor.current["shape"]
            if k is None:
                q += current - self.start
            elif shape in ("rect", "ellipse"):
                # Keep each axis attached to its original endpoint for interpolation.
                corner = box(p)[k]
                axes = np.arange(2)
                q[np.abs(p - corner).argmin(axis=0), axes] += current - self.start
            else:
                q[k] += current - self.start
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


class SeekBar(W.QSlider):
    def __init__(self):
        super().__init__(C.Qt.Horizontal)
        self.setFixedHeight(36)
        self.setCursor(C.Qt.PointingHandCursor)
        self.media = None

    def move_to(self, x):
        self.setValue(round((x - 7) * self.maximum() / max(1, self.width() - 14)))

    def mousePressEvent(self, e):
        if e.button() == C.Qt.LeftButton:
            self.setFocus()
            self.setSliderDown(True)
            self.move_to(e.position().x())

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.move_to(e.position().x())

    def mouseReleaseEvent(self, e):
        if self.isSliderDown():
            self.move_to(e.position().x())
            self.setSliderDown(False)

    def paintEvent(self, e):
        p = G.QPainter(self)
        span = self.width() - 14
        steps = max(1, span // 100)
        p.setFont(G.QFont("Consolas", 9))
        for i in range(steps * 5 + 1):
            x = 7 + round(span * i / (steps * 5))
            p.setPen(G.QColor("#56606b"))
            p.drawLine(x, 22 if i % 5 == 0 else 25, x, 28)
            if i % 5 == 0 and self.media:
                pts = self.media["pts"]
                num, den = self.media["timeBase"]
                sec = (pts[round(self.maximum() * i / (steps * 5))] - pts[0]) * num / den
                p.setPen(G.QColor("#a1aab6"))
                p.drawText(
                    max(1, min(self.width() - 65, x - 30)),
                    14,
                    f"{int(sec // 60):02}:{sec % 60:04.1f}",
                )
        x = 7 + round(span * self.value() / max(1, self.maximum()))
        p.fillRect(7, 28, span, 3, G.QColor("#39404b"))
        p.fillRect(7, 28, x - 7, 3, G.QColor("#55d9be"))
        p.setRenderHint(G.QPainter.Antialiasing)
        p.setPen(C.Qt.NoPen)
        p.setBrush(G.QColor("#6aefd1"))
        p.drawEllipse(C.QPoint(x, 29), 6, 6)


class Timeline(W.QWidget):
    def __init__(self, ed):
        super().__init__()
        self.ed = ed
        self.setMinimumHeight(50)
        self.setCursor(C.Qt.PointingHandCursor)
        self.layer = None

    def rebuild(self):
        self.layer = None
        self.setMinimumHeight(max(50, 24 * len(self.ed.tracks)))
        self.update()

    def paintEvent(self, e):
        ed = self.ed
        p = G.QPainter(self)
        span = self.width() - 14
        if self.layer is None or self.layer.size() != self.size():
            self.layer = G.QPixmap(self.size())
            self.layer.fill(G.QColor("#141619"))
            brush = G.QPainter(self.layer)
            for y in range(0, self.height(), 24):
                brush.fillRect(7, y + 2, span, 20, G.QColor("#202329"))
            dx = span / max(1, ed.slider.maximum())
            for i, t in enumerate(ed.tracks):
                y = i * 24 + 2
                left = t["start"]
                color = "#246a60" if t is ed.current else "#374b67"
                brush.fillRect(
                    round(left * dx) + 7,
                    y,
                    max(2, round((t["endExclusive"] - left) * dx)),
                    20,
                    G.QColor(color if t["enabled"] else "#444448"),
                )
                brush.setPen(G.QColor("#c7d8e7"))
                marks = {
                    round(int(k) * dx)
                    for k in set(t["keys"]) | set(t["overrides"])
                    if left <= int(k) < t["endExclusive"]
                }
                for x in marks:
                    brush.drawText(x + 1, y + 15, "◆")
                for x in {round(int(k) * dx) for k in t["review"]}:
                    brush.fillRect(x + 6, y, 3, 20, G.QColor("#ffb05e"))
            brush.end()
        p.drawPixmap(0, 0, self.layer)
        if ed.m:
            p.fillRect(
                round(ed.slider.value() * span / max(1, ed.slider.maximum())) + 6,
                0,
                2,
                self.height(),
                G.QColor("#67e9cc"),
            )

    def mousePressEvent(self, e):
        if self.ed.m and e.button() == C.Qt.LeftButton:
            self.ed.select(int(e.position().y() // 24))
            self.ed.slider.setSliderDown(True)
            self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        s = self.ed.slider
        if s.isSliderDown():
            s.setValue(round((e.position().x() - 7) * s.maximum() / max(1, self.width() - 14)))

    def mouseReleaseEvent(self, e):
        self.mouseMoveEvent(e)
        self.ed.slider.setSliderDown(False)
