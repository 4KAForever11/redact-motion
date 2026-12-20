from PySide6 import QtWidgets as W, QtCore as C
from pathlib import Path
from .canvas import icon

C.QDir.setSearchPaths("rmicons", [str(Path(__file__).parent / "icons")])

STYLE = """
QWidget{background:#1d2024;color:#e6e9ee;font:13px 'Microsoft YaHei UI'}
QLabel,QCheckBox{background:transparent}
QLabel#brand{font:bold 18px 'Segoe UI';color:#f7f8fa;padding-right:18px}
QLabel#muted{color:#a5afbe;padding:2px;font-size:12px}
QLabel#heading{font-weight:bold;padding:5px 0;color:#f1f4fa}
QLabel#time{font:bold 15px 'Consolas';color:#70e6cd}
QLabel#emptyTitle{font:bold 19px 'Microsoft YaHei UI';padding:6px}
QLabel:disabled,QCheckBox:disabled{color:#89909b}
QPushButton,QComboBox,QSpinBox,QLineEdit{border:1px solid #3b4048;background:#2b2e35;border-radius:5px;padding:5px 9px;min-height:19px}
QPushButton:hover,QComboBox:hover{background:#3b434d;border-color:#5b6978}
QPushButton:disabled,QComboBox:disabled,QSpinBox:disabled{color:#8a909c;background:#24272d;border-color:#30343c}
QPushButton:pressed{background:#141819}
QPushButton:checked,QPushButton#scan{background:#1a403a;color:#8df1d8;border-color:#347766}
QPushButton#scan:hover{background:#22524a}
QPushButton#scan:disabled{background:#24272d;color:#89909b;border-color:#343941}
QPushButton#primary{background:#61e0c0;color:#102b25;border:none;font-weight:bold;padding:8px 16px}
QPushButton#primary:hover{background:#80efd4}
QPushButton#play{background:#61e0c0;border-radius:16px;padding:0;border:none}
QPushButton#plain{border:none;background:transparent}
QPushButton#plain:hover{background:#343a42}
QComboBox,QSpinBox{background:#16191d;padding:4px 8px}
QComboBox::drop-down{border:0;width:23px}
QComboBox::down-arrow,QSpinBox::down-arrow{image:url(rmicons:chevron-down.svg);width:13px;height:13px}
QSpinBox::up-arrow{image:url(rmicons:chevron-up.svg);width:13px;height:13px}
QSpinBox::up-button,QSpinBox::down-button{border:0;width:23px}
QSpinBox:focus,QComboBox:focus{border-color:#49b79f}
QComboBox QAbstractItemView{selection-background-color:#235046;padding:4px}
QGraphicsView{background:#0c0e10;border:none}
QListWidget{background:#171a1e;border:1px solid #2e3239;border-radius:4px;outline:0}
QListWidget::item{padding:9px 5px;border-bottom:1px solid #272c32}
QListWidget::item:selected{background:#20473e;color:#92f7df}
QFrame#rule{background:#33373e;max-height:1px;min-height:1px}
QScrollArea{border:none}
QScrollBar:vertical{background:#191b1f;width:7px}
QScrollBar::handle:vertical{background:#454b55;min-height:24px;border-radius:3px}
QScrollBar::sub-line:vertical,QScrollBar::add-line:vertical{height:0}
QCheckBox{spacing:6px;padding:2px 0}
QCheckBox::indicator{width:14px;height:14px;border:1px solid #515964;border-radius:3px;background:#17191e}
QCheckBox::indicator:checked{background:#19725d;border-color:#42c8a6;image:url(rmicons:check.svg)}
QToolTip{background:#373d44;color:white;padding:4px}
"""


def rule(parent):
    line = W.QFrame()
    line.setObjectName("rule")
    parent.addWidget(line)


def heading(parent, text, symbol):
    r = W.QHBoxLayout()
    parent.addLayout(r)
    mark = W.QLabel()
    mark.setPixmap(icon(symbol, "#75dec9").pixmap(17, 17))
    r.addWidget(mark)
    title = W.QLabel(text)
    title.setObjectName("heading")
    r.addWidget(title)
    r.addStretch()
    return r


class Choices(W.QWidget):
    currentIndexChanged = C.Signal(int)

    def __init__(self, items, symbols, compact=False):
        super().__init__()
        self.keys = list(items)
        self.group = W.QButtonGroup(self)
        grid = W.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(5)
        cols = 4 if compact else 2
        for i, (title, symbol) in enumerate(zip(items.values(), symbols)):
            w = W.QPushButton("" if compact else title)
            w.setToolTip(title)
            w.setAccessibleName(title)
            w.setIcon(icon(symbol))
            w.setCheckable(True)
            w.setCursor(C.Qt.PointingHandCursor)
            w.setFixedHeight(33 if compact else 38)
            w.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
            self.group.addButton(w, i)
            w.setChecked(i == 0)
            grid.addWidget(w, i // cols, i % cols)
        self.group.idClicked.connect(self.currentIndexChanged)

    def currentData(self):
        return self.keys[self.group.checkedId()]
