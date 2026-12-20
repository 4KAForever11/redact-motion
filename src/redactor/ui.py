import json, sys, uuid, os
from pathlib import Path
from copy import deepcopy
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from .core import KINDS, SHAPES, MODES, INTERP, geometry, track, render, appendix
from .canvas import Canvas, Timeline, icon
from .media import frames, index
from .jobs import Jobs
from .preview import Decoder
from .review import Review, pending
from .detectors import required, weights
from . import storage

STYLE = """
QWidget{background:#1c1e22;color:#e6e9ee;font:13px 'Microsoft YaHei UI'}
QLabel#brand{font:bold 17px 'Segoe UI';color:#66eaca;padding:6px}
QLabel#muted{color:#9fa9b9;padding:4px}
QLabel#heading{font-weight:bold;padding:7px 0;color:#efeff1}
QPushButton,QComboBox,QSpinBox,QLineEdit{border:1px solid #393e45;background:#292d33;border-radius:5px;padding:6px 8px;min-height:18px}
QPushButton:hover,QComboBox:hover{background:#373f47;border-color:#52616b}
QPushButton:disabled,QComboBox:disabled,QSpinBox:disabled{color:#74787e}
QPushButton#primary{background:#57dfc1;color:#0d2723;border:none;font-weight:bold;padding:8px 15px}
QPushButton#primary:hover{background:#77efd3}
QGraphicsView,QListWidget{background:#0e1013;border:1px solid #31343b;border-radius:6px}
QListWidget::item{padding:9px}
QListWidget::item:selected{background:#20473e;color:#92f7df}
QSlider::groove:horizontal{height:4px;background:#444b55}
QSlider::sub-page:horizontal{background:#4ec8ae}
QSlider::handle:horizontal{width:12px;background:#7bf2d5;margin:-5px 0;border-radius:5px}
QScrollArea{border:none}
QToolTip{background:#373d44;color:white}
"""


def label(name, style="heading"):
    w = W.QLabel(name)
    w.setObjectName(style)
    return w


def button(parent, caption, fn=None, symbol=None, tip=None, primary=False):
    w = W.QPushButton(caption)
    w.setCursor(C.Qt.PointingHandCursor)
    w.setFocusPolicy(C.Qt.NoFocus)
    if primary:
        w.setObjectName("primary")
    if symbol:
        w.setIcon(icon(symbol, "#112f28" if primary else "#d2d8df"))
    if tip:
        w.setToolTip(tip)
    if fn:
        w.clicked.connect(lambda: fn())
    parent.addWidget(w)
    return w


def combo(items):
    w = W.QComboBox()
    for k, v in items.items():
        w.addItem(v, k)
    return w


def row(parent):
    r = W.QHBoxLayout()
    parent.addLayout(r)
    return r


def scroll(widget, width=0):
    area = W.QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    if width:
        area.setFixedWidth(width)
    return area


class Editor(W.QWidget, Jobs):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Redact Motion · 视频打码")
        self.setWindowIcon(icon("shield-check", "#57dfc1"))
        self.setStyleSheet(STYLE)
        self.setup()
        self.recovery = (
            Path(os.environ.get("LOCALAPPDATA", Path.home()))
            / "RedactMotion"
            / "recovery"
            / (uuid.uuid4().hex + ".redact.json")
        )
        self.autosave = C.QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.timeout.connect(self.backup)
        self.resize(1240, 800)
        self.m = self.frame = None
        self.decoder = Decoder(self)
        self.decoder.ready.connect(self.decoded)
        self.playing = False
        self.clock = C.QElapsedTimer()
        self.compare = self.syncing = False
        self.tracks = []
        self.sel = -1
        self.n = self.rev = 0
        self.dirty = False
        self.past, self.future = [], []
        self.timer = C.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        header = row(layout)
        header.addWidget(label("Redact Motion", "brand"))
        button(header, "打开", self.load, "folder-open", "视频或工程")
        button(header, "保存工程", self.save_project, "save")
        button(header, "", self.undo, "undo-2", "撤销")
        button(header, "", self.redo, "redo-2", "重做")
        header.addStretch()
        button(header, "复核", self.review, "list-checks")
        button(header, "导出 MP4", self.save, "download", primary=True)
        main = row(layout)
        layout.setStretch(1, 1)
        left = W.QWidget()
        left.setFixedWidth(180)
        side = W.QVBoxLayout(left)
        side.setContentsMargins(0, 0, 5, 0)
        main.addWidget(left)
        side.addWidget(label("打码目标"))
        self.kind = combo(KINDS)
        for i, name in enumerate(["box", "car", "scan-face", "scan-text"]):
            self.kind.setItemIcon(i, icon(name))
        side.addWidget(self.kind)
        self.shape = combo(SHAPES)
        self.shape.currentIndexChanged.connect(lambda: self.select(-1))
        side.addWidget(self.shape)
        button(side, "完整扫描", self.scan, "scan-search")
        side.addSpacing(10)
        side.addWidget(label("轨迹"))
        self.filter = combo(
            {
                "all": "全部轨迹",
                **KINDS,
                "review": "待复核",
                "hidden": "隐藏辅助线",
                "locked": "已锁定",
            }
        )
        self.filter.currentIndexChanged.connect(self.refresh)
        side.addWidget(self.filter)
        self.list = W.QListWidget()
        self.list.itemClicked.connect(lambda it: self.select(self.list.row(it), True))
        side.addWidget(self.list, 1)
        button(side, "导入轨迹 JSON", self.import_tracks)
        center = W.QVBoxLayout()
        main.addLayout(center, 1)
        self.info = label("未打开视频", "muted")
        center.addWidget(self.info)
        self.canvas = Canvas(self)
        stack = W.QGridLayout()
        stack.setContentsMargins(0, 0, 0, 0)
        center.addLayout(stack, 1)
        stack.addWidget(self.canvas, 0, 0)
        self.empty = W.QWidget()
        self.empty.setStyleSheet("background:transparent")
        empty = W.QVBoxLayout(self.empty)
        mark = label("")
        mark.setPixmap(icon("film", "#67717c").pixmap(48, 48))
        mark.setAlignment(C.Qt.AlignCenter)
        empty.addWidget(mark)
        button(empty, "打开本地视频", self.load, "folder-open", primary=True)
        stack.addWidget(self.empty, 0, 0, C.Qt.AlignCenter)
        tools = row(center)
        button(tools, "", lambda: self.step(-1), "step-back", "上一帧")
        self.playbtn = button(tools, "", self.play, "play", "播放 / 暂停")
        button(tools, "", lambda: self.step(1), "step-forward", "下一帧")
        tools.addStretch()
        eye = button(tools, "", None, "eye", "按住对照原片")
        eye.pressed.connect(lambda: self.original(True))
        eye.released.connect(lambda: self.original(False))
        button(tools, "1:1", self.canvas.actual)
        button(tools, "", self.canvas.fit, "maximize", "适应画布")
        self.panel = W.QWidget()
        main.addWidget(scroll(self.panel, 234))
        props = W.QVBoxLayout(self.panel)
        props.setContentsMargins(7, 0, 5, 0)
        props.addWidget(label("轨迹属性"))
        form = W.QFormLayout()
        props.addLayout(form)
        self.fields = {}
        for name, title, opts in [
            ("start", "入点", None),
            ("endExclusive", "出点", None),
            ("mode", "样式", MODES),
            ("margin", "边距", None),
            ("feather", "羽化", None),
            ("strength", "强度", None),
            ("interpolation", "插值", INTERP),
        ]:
            w = combo(opts) if opts else W.QSpinBox()
            if opts:
                w.currentIndexChanged.connect(lambda _, k=name: self.change(k))
            else:
                w.setRange(2 if name == "strength" else 0, 20 if name == "feather" else 100)
                w.setKeyboardTracking(False)
                w.valueChanged.connect(lambda _, k=name: self.change(k))
            self.fields[name] = w
            form.addRow(title, w)
        self.first, self.last = self.fields["start"], self.fields["endExclusive"]
        for name, title in [
            ("locked", "锁定轨迹"),
            ("hidden", "隐藏辅助线"),
            ("enabled", "启用打码"),
        ]:
            w = W.QCheckBox(title)
            self.fields[name] = w
            w.clicked.connect(lambda _, k=name: self.change(k))
            props.addWidget(w)
        self.single = W.QCheckBox("仅修当前帧")
        props.addWidget(self.single)
        self.revert_frame = button(props, "恢复本帧原轨迹", self.clear_override)
        button(props, "添加关键帧", self.key, "diamond-plus")
        edit = row(props)
        button(edit, "拆分", self.split, "scissors")
        button(edit, "删除", self.remove, "trash-2")
        flow = row(props)
        button(flow, "反追", lambda: self.follow(-1), "arrow-left")
        button(flow, "前追", lambda: self.follow(1), "arrow-right")
        props.addStretch()
        self.slider = W.QSlider(C.Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.seek)
        self.slider.sliderPressed.connect(self.stop)
        self.slider.setTracking(True)
        layout.addWidget(self.slider)
        self.timeline = Timeline(self)
        area = scroll(self.timeline)
        area.setFixedHeight(80)
        layout.addWidget(area)
        bottom = row(layout)
        self.status = label("本地处理", "muted")
        bottom.addWidget(self.status, 1)
        self.cancelbtn = button(bottom, "取消", self.cancel, "x")
        self.cancelbtn.hide()
        self.audio = combo({-1: "静音"})
        bottom.addWidget(self.audio)
        self.strict = W.QCheckBox("高隐私")
        self.strict.setChecked(True)
        bottom.addWidget(self.strict)
        self.refresh()
        self.setAcceptDrops(True)
        for shortcut, fn in [
            ("Ctrl+O", self.load),
            ("Ctrl+S", self.save_project),
            ("Ctrl+Z", self.undo),
            ("Ctrl+Y", self.redo),
            ("F8", self.review),
        ]:
            G.QShortcut(G.QKeySequence(shortcut), self, activated=fn)

    @property
    def current(self):
        return self.tracks[self.sel] if 0 <= self.sel < len(self.tracks) else None

    def warn(self, text):
        W.QMessageBox.warning(self, "Redact Motion", str(text))

    def ask(self, text):
        return (
            W.QMessageBox.question(
                self, "Redact Motion", text, W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No
            )
            == W.QMessageBox.Yes
        )

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load(e.mimeData().urls()[0].toLocalFile())

    def load(self, path=None):
        self.stop()
        if self.dirty and not self.ask("放弃未保存的修改？"):
            return
        path = (
            path
            or W.QFileDialog.getOpenFileName(
                self,
                "打开视频或工程",
                "",
                "视频和工程 (*.mp4 *.mkv *.mov *.avi *.webm *.json);;所有文件 (*)",
            )[0]
        )
        if path:
            try:
                self.open(path, True)
            except Exception as e:
                self.warn(e)

    def open(self, path, background=False):
        data = None
        if Path(path).suffix.lower() == ".json":
            data = json.loads(Path(path).read_text("utf-8"))
            path = Path(path).parent / data["media"]["relativePath"]
            if not path.exists():
                path = W.QFileDialog.getOpenFileName(self, "重新关联原片")[0]
                if not path:
                    return
        if background:
            return self.launch("index", lambda m: self.attach(m, data), path=str(path))
        self.attach(index(path), data)

    def attach(self, m, data):
        path = m["path"]
        tracks = storage.validate(data, m) if data else []
        self.stop()
        self.clear_backup()
        self.m, self.tracks = m, tracks
        self.past.clear()
        self.future.clear()
        self.decoder.shutdown()
        self.decoder.deleteLater()
        self.decoder = Decoder(self)
        self.decoder.ready.connect(self.decoded)
        self.sel = -1
        self.rev = data["revision"] if data else 0
        self.dirty = False
        self.empty.hide()
        self.canvas.reset()
        self.audio.clear()
        for i, a in enumerate(m["audio"]):
            self.audio.addItem(f"音轨 {i + 1} · {a['codec']}", i)
        self.audio.addItem("静音", -1)
        self.syncing = True
        with C.QSignalBlocker(self.slider):
            for w in [self.first, self.last, self.slider]:
                w.setMaximum(len(m["pts"]) - 1)
            self.slider.setValue(0)
        self.syncing = False
        self.canvas.setEnabled(True)
        self.frame = next(frames(m, 0))
        self.display(0)
        self.canvas.fit()
        self.select(0)
        self.setWindowTitle(Path(path).name + " · Redact Motion")

    def scan(self):
        if not self.m:
            return self.load()
        kind = self.kind.currentData()
        if kind == "custom":
            return self.warn("自定义目标请先圈选，再进行前追或反追。")
        try:
            for k in required(kind):
                weights(k)
        except ValueError as e:
            if self.ask(f"{e}。从 GitHub 或 PyPI 下载并校验该类模型？视频保留在本机。"):
                self.launch(
                    "install", lambda _: self.status.setText("已安装模型，可开始扫描"), kind=kind
                )
            return
        options = {}
        if kind == "text":
            rules = {
                "全部文字": "all",
                "大陆手机": "phone",
                "邮箱": "email",
                "关键词": "literal",
                "指定字段": "field",
            }
            name, ok = W.QInputDialog.getItem(self, "文字扫描", "遮挡范围", list(rules), 0, False)
            if not ok:
                return
            options["rule"] = rules[name]
            if options["rule"] in ("literal", "field"):
                title = (
                    "字段标签（每行一项）" if options["rule"] == "field" else "关键词（每行一项）"
                )
                words, ok = W.QInputDialog.getMultiLineText(self, "匹配文字", title)
                if not ok or not words.strip():
                    return
                options["words"] = [line.strip() for line in words.splitlines() if line.strip()]
        self.launch("analyze", self.detected, m=self.m, kind=kind, options=options)

    def detected(self, ts):
        if not ts:
            self.status.setText("未检测到候选，仍需人工检查")
            return
        self.record()
        self.tracks.extend(ts)
        self.select(len(self.tracks) - len(ts), True)
        self.status.setText(f"新增 {len(ts)} 条轨迹，请检查漏检及边界")

    def follow(self, d):
        t = self.current
        if not t or t["locked"]:
            return

        def apply(result):
            self.record()
            self.tracks[self.tracks.index(t)] = result
            self.refresh()
            self.status.setText("追踪已停止，请复核" if result["review"] else "追踪完成")

        self.launch("track", apply, m=self.m, t=t, n=self.n, d=d)

    def backup(self):
        if self.m and self.dirty:
            try:
                self.recovery.parent.mkdir(exist_ok=True, parents=True)
                storage.save(self.recovery, self.m, self.tracks, self.rev)
            except OSError:
                self.status.setText("自动恢复副本写入失败，请手动保存")

    def clear_backup(self):
        self.autosave.stop()
        try:
            self.recovery.unlink(missing_ok=True)
        except OSError:
            self.status.setText("恢复副本未清除")

    def recover(self):
        copies = list(self.recovery.parent.glob("*.redact.json"))
        if copies and self.ask("发现自动保存的工程，打开最近的副本？"):
            path = max(copies, key=lambda p: p.stat().st_mtime)
            self.load(str(path))

    def save_project(self):
        if not self.m:
            return
        path = W.QFileDialog.getSaveFileName(
            self, "保存工程", str(Path(self.m["path"]).with_suffix(".redact.json")), "工程 (*.json)"
        )[0]
        if path:
            try:
                storage.save(path, self.m, self.tracks, self.rev)
                self.dirty = False
                self.clear_backup()
                self.status.setText("已保存工程")
            except Exception as e:
                self.warn(e)

    def import_tracks(self):
        if not self.m:
            return
        path = W.QFileDialog.getOpenFileName(self, "导入轨迹", "", "JSON (*.json)")[0]
        if path:
            try:
                d = json.loads(Path(path).read_text("utf-8"))
                if (d["width"], d["height"], d["frames"]) != (
                    self.m["width"],
                    self.m["height"],
                    len(self.m["pts"]),
                ):
                    raise ValueError("素材尺寸或帧数不匹配")
                ts = appendix(d)
                self.record()
                self.tracks.extend(ts)
                self.select(len(self.tracks) - len(ts), True)
            except Exception as e:
                self.warn(e)

    def record(self):
        self.past.append((deepcopy(self.tracks), self.sel))
        self.past = self.past[-40:]
        self.future.clear()
        self.rev += 1
        self.dirty = True
        self.autosave.start(1200)

    def restore(self, src, dst):
        if src:
            dst.append((self.tracks, self.sel))
            self.tracks, self.sel = src.pop()
            self.rev += 1
            self.dirty = True
            self.autosave.start(1200)
            self.refresh()

    def undo(self):
        self.restore(self.past, self.future)

    def redo(self):
        self.restore(self.future, self.past)

    def select(self, i, jump=False):
        self.sel = i if 0 <= i < len(self.tracks) else -1
        if jump and self.current:
            self.slider.setValue(self.current["start"])
        self.refresh()

    def refresh(self):
        self.syncing = True
        self.list.clear()
        filt = self.filter.currentData()
        for i, t in enumerate(self.tracks):
            flags = (
                (" ! " if t["review"] else "")
                + (" 锁" if t["locked"] else "")
                + (" 停用" if not t["enabled"] else "")
            )
            self.list.addItem(f"{i + 1:02}   {KINDS[t['kind']]}{flags}")
            self.list.item(i).setHidden(filt not in ("all", t["kind"]) and not t.get(filt))
        self.list.setCurrentRow(self.sel)
        t = self.current
        self.panel.setEnabled(bool(t) and self.canvas.isEnabled())
        if t:
            for k, w in self.fields.items():
                w.setEnabled(k in ("locked", "hidden") or not t["locked"])
                if isinstance(w, W.QSpinBox):
                    w.setValue(t[k] - int(k == "endExclusive"))
                elif isinstance(w, W.QComboBox):
                    w.setCurrentIndex(w.findData(t[k]))
                else:
                    w.setChecked(t[k])
            self.fields["strength"].setEnabled(not t["locked"] and t["mode"] != "solid")
        self.timeline.setMinimumHeight(max(50, 23 * len(self.tracks)))
        self.timeline.update()
        self.syncing = False
        self.preview()

    def clear_override(self):
        if not self.canvas.isEnabled():
            return
        t = self.current
        k = str(self.n)
        if t and not t["locked"] and k in t["overrides"]:
            self.record()
            del t["overrides"][k]
            t["review"][k] = "单帧修正已撤回，请核对"
            self.refresh()

    def add(self, xy):
        self.record()
        self.tracks.append(
            track(self.kind.currentData(), self.shape.currentData(), xy, self.n, len(self.m["pts"]))
        )
        self.select(len(self.tracks) - 1)

    def change(self, k):
        t = self.current
        if self.syncing or not t or (t["locked"] and k not in ("locked", "hidden")):
            return
        w = self.fields[k]
        if isinstance(w, W.QSpinBox):
            v = w.value() + int(k == "endExclusive")
        elif isinstance(w, W.QComboBox):
            v = w.currentData()
        else:
            v = w.isChecked()
        if k == "enabled" and not v and not self.ask("停用后这条轨迹将不再遮挡，确认停用？"):
            return self.refresh()
        if (k == "start" and v >= t["endExclusive"]) or (k == "endExclusive" and v <= t["start"]):
            return self.refresh()
        self.record()
        t[k] = v
        if k == "margin":
            t.pop("marginSteps", None)
        self.refresh()

    def key(self, xy=None):
        if not self.canvas.isEnabled():
            return
        t = self.current
        if not t or t["locked"]:
            return
        p = geometry(t, self.n, self.m["pts"])
        if p is None:
            return
        self.record()
        group = "overrides" if self.single.isChecked() or str(self.n) in t["overrides"] else "keys"
        t[group][str(self.n)] = xy or p.tolist()
        if str(self.n) in t.get("reviewed", {}):
            t["review"][str(self.n)] = "已确认的遮挡发生变化，请核对"
        self.refresh()

    def split(self):
        if not self.canvas.isEnabled():
            return
        t = self.current
        if not t or t["locked"] or not t["start"] < self.n < t["endExclusive"]:
            return
        self.record()
        u = deepcopy(t)
        u.update(start=self.n, id=uuid.uuid4().hex)
        t["endExclusive"] = self.n
        for item in (t, u):
            item["review"] = {
                k: v
                for k, v in item["review"].items()
                if item["start"] <= int(k) < item["endExclusive"]
            }
        self.tracks.insert(self.sel + 1, u)
        self.select(self.sel + 1)

    def remove(self):
        if self.current and not self.current["locked"]:
            self.record()
            self.tracks.pop(self.sel)
            self.select(-1)

    def review(self):
        risks = pending(self.tracks)
        if not risks:
            self.status.setText("没有待复核项，仍需检查漏检")
            return
        n, i, why = next((r for r in risks if r[0] >= self.n), risks[0])
        self.stop()
        if n != self.n or self.slider.value() != self.n:
            self.canvas.reset()
            self.decoder.serial += 1
            self.canvas.setEnabled(True)
            try:
                self.frame = next(frames(self.m, n))
            except Exception as e:
                with C.QSignalBlocker(self.slider):
                    self.slider.setValue(self.n)
                return self.warn(e)
            with C.QSignalBlocker(self.slider):
                self.slider.setValue(n)
            self.display(n)
        self.select(i)
        t = self.current
        try:
            dialog = Review(self, n, i, why, len(risks))
            action = dialog.exec()
            dialog.deleteLater()
        except Exception as e:
            return self.warn(e)
        if self.current is not t or self.n != n:
            return
        if action == 2 and not t["locked"]:
            self.single.setChecked(True)
            self.canvas.setFocus()
            return
        if action == 3:
            if t["locked"] or not self.ask(f"第 {n} 帧将不再应用当前轨迹的遮挡，确认排除？"):
                return
        if action in (1, 3):
            self.record()
            if action == 3:
                t["overrides"][str(n)] = None
            t["review"].pop(str(n), None)
            t.setdefault("reviewed", {})[str(n)] = {
                "reason": why,
                "action": "exclude" if action == 3 else "confirm",
            }
            self.status.setText(f"剩余 {len(pending(self.tracks))} 项待复核")
            self.refresh()

    def seek(self, n):
        if self.m:
            self.canvas.reset()
            self.canvas.setEnabled(False)
            self.panel.setEnabled(False)
            self.decoder.request(self.m, n)

    def decoded(self, token, frame, error):
        if self.sender() is not self.decoder or token != self.decoder.serial:
            return
        self.canvas.setEnabled(True)
        self.panel.setEnabled(bool(self.current))
        if error:
            self.stop()
            with C.QSignalBlocker(self.slider):
                self.slider.setValue(self.n)
            self.warn(error)
            return
        self.frame = frame
        self.display(self.slider.value())
        if self.playing:
            self.schedule()

    def display(self, n):
        self.n = n
        self.timeline.update()
        m = self.m
        secs = (m["pts"][n] - m["pts"][0]) * m["timeBase"][0] / m["timeBase"][1]
        self.info.setText(
            f"{m['width']} × {m['height']}     {int(secs // 60):02}:{secs % 60:06.3f}     帧 {n} / {len(m['pts']) - 1}"
        )
        self.preview()

    def preview(self):
        self.revert_frame.setVisible(
            bool(self.current and str(self.n) in self.current["overrides"])
        )
        if self.m and self.frame is not None:
            self.canvas.show_frame(
                self.frame
                if self.compare
                else render(self.frame, self.tracks, self.n, self.m["pts"])
            )

    def original(self, flag):
        self.compare = flag
        self.preview()

    def event(self, e):
        if e.type() == C.QEvent.WindowDeactivate and getattr(self, "compare", False):
            self.original(False)
        return super().event(e)

    def stop(self):
        self.playing = False
        self.timer.stop()
        self.playbtn.setIcon(icon("play"))

    def step(self, d):
        self.stop()
        self.slider.setValue(self.slider.value() + d)

    def play(self):
        if not self.m:
            return
        if self.playing:
            return self.stop()
        self.playing = True
        self.playbtn.setIcon(icon("pause"))
        self.clock.start()
        self.start_n = 0 if self.n == self.slider.maximum() else self.n
        if self.start_n != self.n:
            self.slider.setValue(0)
        else:
            self.schedule()

    def schedule(self):
        if self.n >= self.slider.maximum():
            return self.stop()
        m = self.m
        dt = (m["pts"][self.n + 1] - m["pts"][self.start_n]) * m["timeBase"][0] / m["timeBase"][1]
        self.timer.start(max(1, round(1000 * dt) - self.clock.elapsed()))

    def advance(self):
        if self.playing:
            self.slider.setValue(self.n + 1)

    def keyPressEvent(self, e):
        if isinstance(self.focusWidget(), (W.QLineEdit, W.QSpinBox)):
            return super().keyPressEvent(e)
        actions = {
            C.Qt.Key_Space: self.play,
            C.Qt.Key_Left: lambda: self.step(-1),
            C.Qt.Key_Right: lambda: self.step(1),
            C.Qt.Key_K: self.key,
            C.Qt.Key_I: lambda: self.first.setValue(self.n),
            C.Qt.Key_O: lambda: self.last.setValue(self.n),
            C.Qt.Key_Escape: self.canvas.reset,
        }
        if e.key() in actions:
            if not self.canvas.isEnabled() and e.key() in (C.Qt.Key_I, C.Qt.Key_O, C.Qt.Key_K):
                return
            actions[e.key()]()
        else:
            super().keyPressEvent(e)

    def save(self):
        self.stop()
        if not self.m:
            return
        if self.strict.isChecked() and (
            pending(self.tracks)
            or any(t["enabled"] and t["mode"] in ("blur", "mosaic") for t in self.tracks)
        ):
            return self.warn("高隐私导出需要完成复核并使用纯色或合成格纹")
        if not self.strict.isChecked() and not self.ask("弱效果或未复核区域可能泄露信息，仍导出？"):
            return
        audio = self.audio.currentData()
        if (
            audio >= 0
            and self.m["audio"][audio]["codec"] != "aac"
            and not self.ask("所选音轨将转为 AAC，继续导出？")
        ):
            return
        path = W.QFileDialog.getSaveFileName(
            self, "导出", str(Path(self.m["path"]).with_suffix(".redacted.mp4")), "MP4 (*.mp4)"
        )[0]
        if path:
            rev = self.rev
            self.launch(
                "export",
                lambda _: self.status.setText(f"版本 {rev} 已导出并校验"),
                m=self.m,
                tracks=self.tracks,
                target=path,
                audio=self.audio.currentData(),
            )

    def closeEvent(self, e):
        if self.process:
            self.cancel()
            e.ignore()
            return
        if self.dirty and not self.ask("关闭并放弃未保存的修改？"):
            e.ignore()
        else:
            self.clear_backup()
            self.stop()
            self.decoder.shutdown()


def main():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Editor()
    window.show()
    if len(sys.argv) > 1:
        window.load(sys.argv[1])
    else:
        window.recover()
    app.exec()
