"""Three-frame review using transient, in-memory crops."""

import numpy as np
from PySide6 import QtWidgets as W, QtGui as G, QtCore as C

from .core import geometry, render, KINDS
from .media import frames


def pending(tracks):
    return sorted(
        (int(k), i, why)
        for i, t in enumerate(tracks)
        if t["enabled"]
        for k, why in t["review"].items()
        if t["start"] <= int(k) < t["endExclusive"]
    )


def crops(m, tracks, t, n):
    pts = m["pts"]
    first, last = max(n - 1, 0), min(n + 2, len(pts))
    points = [geometry(t, k, pts) for k in range(first, last)]
    valid = [a for a in points if a is not None]
    width, height = m["width"], m["height"]
    x, y, r, b = 0, 0, width, height
    if valid:
        all_pts = np.concatenate(valid)
        pad = np.maximum([35, 30], np.ptp(all_pts, axis=0) * 0.6)
        l, top = np.maximum(0, np.floor(all_pts.min(0) - pad)).astype(int)
        right, bottom = np.minimum([width, height], np.ceil(all_pts.max(0) + pad)).astype(int)
        if right > l and bottom > top:
            x, y, r, b = l, top, right, bottom
    for k, frame in enumerate(frames(m, first, last), first):
        masked = render(frame, tracks, k, pts)
        yield k, masked[y:b, x:r], frame[y:b, x:r]


def pixmap(bgr):
    h, w = bgr.shape[:2]
    img = G.QImage(np.ascontiguousarray(bgr).tobytes(), w, h, w * 3, G.QImage.Format_BGR888)
    return G.QPixmap.fromImage(
        img.scaled(242, 168, C.Qt.KeepAspectRatio, C.Qt.SmoothTransformation)
    )


class Review(W.QDialog):
    def __init__(self, editor, n, i, why, total):
        super().__init__(editor)
        self.setWindowTitle("逐帧复核")
        self.setModal(True)
        t = editor.tracks[i]
        self.images = []
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addWidget(
            W.QLabel(f"{KINDS[t['kind']]} {i + 1:02}   ·   第 {n} 帧   ·   待复核 {total} 项")
        )
        reason = W.QLabel(why)
        reason.setTextFormat(C.Qt.PlainText)
        layout.addWidget(reason)
        panels = W.QHBoxLayout()
        layout.addLayout(panels)
        for k, masked, raw in crops(editor.m, editor.tracks, t, n):
            col = W.QVBoxLayout()
            panels.addLayout(col)
            title = W.QLabel(f"{['上一帧', '当前帧', '下一帧'][k - n + 1]}   {k}")
            title.setAlignment(C.Qt.AlignCenter)
            col.addWidget(title)
            preview = W.QLabel()
            preview.setFixedSize(248, 174)
            preview.setAlignment(C.Qt.AlignCenter)
            color = "#57dfc1" if k == n else "#383f49"
            preview.setStyleSheet(f"background:#101114;border:1px solid {color};border-radius:4px")
            self.images.append((preview, pixmap(masked), pixmap(raw)))
            col.addWidget(preview)
        self.compare(False)
        controls = W.QHBoxLayout()
        layout.addLayout(controls)
        original = W.QPushButton("按住对照")
        original.pressed.connect(lambda: self.compare(True))
        original.released.connect(lambda: self.compare(False))
        original.setAutoDefault(False)
        controls.addWidget(original)
        controls.addStretch()
        for code, name in [(2, "修这一帧"), (3, "此帧无需遮挡"), (1, "确认遮挡")]:
            btn = W.QPushButton(name)
            btn.setAutoDefault(False)
            btn.setEnabled(code == 1 or not t["locked"])
            if code == 1:
                btn.setObjectName("primary")
            btn.clicked.connect(lambda _, v=code: self.done(v))
            controls.addWidget(btn)

    def compare(self, raw):
        for label, masked, source in self.images:
            label.setPixmap(source if raw else masked)

    def event(self, e):
        if e.type() == C.QEvent.WindowDeactivate and hasattr(self, "images"):
            self.compare(False)
        return super().event(e)
