import json, sys, uuid, os
from bisect import bisect_right
from .proxy import Proxies
from pathlib import Path
from copy import deepcopy
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from .core import KINDS, SHAPES, MODES, INTERP, geometry, track, render, appendix
from .canvas import Canvas, Timeline, SeekBar, icon
from .media import frames, index
from .jobs import Jobs
from .preview import Decoder
from .seekcache import SeekCache
from .review import Review, pending
from .detectors import required, weights
from . import storage

from .controls import Choices, STYLE, heading, rule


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
    if not caption:
        w.setObjectName("plain")
        w.setFixedWidth(34)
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
        self.proxy = False
        self.device_name = None
        self.decode_name = ""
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
        logo = label("")
        logo.setPixmap(icon("shield-check", "#68e5c6").pixmap(26, 26))
        header.addWidget(logo)
        header.addWidget(label("Redact Motion", "brand"))
        button(header, "打开", self.load, "folder-open", "视频或工程")
        button(header, "保存工程", self.save_project, "save")
        button(header, "", self.undo, "undo-2", "撤销")
        button(header, "", self.redo, "redo-2", "重做")
        header.addStretch()
        self.cache_button = button(
            header, "无损缓存", self.toggle_cache, "film", "为原分辨率跳转生成临时缓存"
        )
        self.cache_button.setEnabled(False)
        button(header, "复核", self.review, "list-checks")
        button(header, "导出 MP4", self.save, "download", primary=True)
        rule(layout)
        main = row(layout)
        main.setSpacing(10)
        layout.setStretch(2, 1)
        left = W.QWidget()
        left.setFixedWidth(202)
        side = W.QVBoxLayout(left)
        side.setContentsMargins(0, 0, 5, 0)
        main.addWidget(left)
        heading(side, "打码目标", "crosshair")
        self.symbols = ["box", "car", "scan-face", "scan-text"]
        self.kind = Choices(KINDS, self.symbols)
        side.addWidget(self.kind)
        self.shape = Choices(
            SHAPES, ["rectangle-horizontal", "circle", "vector-square", "pentagon"], True
        )
        self.shape.currentIndexChanged.connect(lambda: self.select(-1))
        side.addWidget(self.shape)
        self.scanbtn = button(side, "完整扫描", self.scan, "scan-search")
        self.scanbtn.setObjectName("scan")
        self.kind.currentIndexChanged.connect(self.target_changed)
        self.target_changed()
        side.addSpacing(5)
        rule(side)
        self.track_count = label("0", "muted")
        heading(side, "轨迹", "layers").addWidget(self.track_count)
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
        button(side, "导入轨迹", self.import_tracks, "file-json")
        center = W.QVBoxLayout()
        main.addLayout(center, 1)
        title = row(center)
        self.media_name = label("预览", "heading")
        self.media_name.setTextFormat(C.Qt.PlainText)
        self.media_name.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        title.addWidget(self.media_name, 1)
        self.resolution = label("", "muted")
        title.addWidget(self.resolution)
        self.info = label("", "muted")
        title.addWidget(self.info)
        self.canvas = Canvas(self)
        stack = W.QGridLayout()
        stack.setContentsMargins(0, 0, 0, 0)
        center.addLayout(stack, 1)
        stack.addWidget(self.canvas, 0, 0)
        self.empty = W.QWidget()
        self.empty.setObjectName("empty")
        self.empty.setStyleSheet("QWidget#empty{background:transparent}")
        empty = W.QVBoxLayout(self.empty)
        mark = label("")
        mark.setPixmap(icon("film", "#7edac7").pixmap(46, 46))
        mark.setAlignment(C.Qt.AlignCenter)
        empty.addWidget(mark)
        empty.addWidget(label("还没有打开视频", "emptyTitle"), 0, C.Qt.AlignCenter)
        empty.addWidget(label("拖入视频或 Redact Motion 工程", "muted"), 0, C.Qt.AlignCenter)
        empty.addSpacing(8)
        button(empty, "打开文件", self.load, "folder-open", primary=True)
        stack.addWidget(self.empty, 0, 0, C.Qt.AlignCenter)
        tools = row(center)
        self.clock_label = label("00:00.000", "time")
        tools.addWidget(self.clock_label)
        self.frame_label = label("", "muted")
        tools.addWidget(self.frame_label)
        tools.addStretch()
        button(tools, "", lambda: self.step(-1), "step-back", "上一帧  ←")
        self.playbtn = button(tools, "", self.play, "play", "播放 / 暂停")
        self.playbtn.setObjectName("play")
        self.playbtn.setFixedSize(32, 32)
        self.playbtn.setIcon(icon("play", "#102b25"))
        button(tools, "", lambda: self.step(1), "step-forward", "下一帧  →")
        tools.addStretch()
        eye = button(tools, "", None, "eye", "按住对照原片")
        eye.pressed.connect(lambda: self.original(True))
        eye.released.connect(lambda: self.original(False))
        button(tools, "1:1", self.canvas.actual, tip="原始尺寸").setObjectName("plain")
        button(tools, "", self.canvas.fit, "maximize", "适应画布")
        self.panel = W.QWidget()
        main.addWidget(scroll(self.panel, 234))
        props = W.QVBoxLayout(self.panel)
        props.setContentsMargins(7, 0, 5, 0)
        props.setSpacing(6)
        heading(props, "轨迹属性", "sliders-horizontal")
        form = W.QFormLayout()
        form.setFieldGrowthPolicy(W.QFormLayout.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(5)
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
        rule(props)
        flags = W.QGridLayout()
        flags.setHorizontalSpacing(3)
        props.addLayout(flags)
        for name, title in [
            ("locked", "锁定轨迹"),
            ("hidden", "隐藏辅助线"),
            ("enabled", "启用打码"),
        ]:
            w = W.QCheckBox(title)
            self.fields[name] = w
            w.clicked.connect(lambda _, k=name: self.change(k))
            flags.addWidget(w, flags.count() // 2, flags.count() % 2)
        self.single = W.QCheckBox("仅修当前帧")
        flags.addWidget(self.single, 1, 1)
        rule(props)
        heading(props, "运动追踪", "scan-line")
        flow = row(props)
        button(flow, "反向追踪", lambda: self.follow(-1), "arrow-left")
        button(flow, "向前追踪", lambda: self.follow(1), "arrow-right")
        self.revert_frame = button(props, "恢复本帧原轨迹", self.clear_override)
        button(props, "添加关键帧", self.key, "diamond-plus")
        edit = row(props)
        button(edit, "拆分", self.split, "scissors")
        button(edit, "删除", self.remove, "trash-2")
        props.addStretch()
        self.slider = SeekBar()
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(self.seek)
        self.slider.sliderPressed.connect(self.stop)
        self.slider.sliderReleased.connect(self.refine)
        self.scrub_timer = C.QTimer(self)
        self.scrub_timer.setSingleShot(True)
        self.scrub_timer.timeout.connect(self.scrub_latest)
        self.scrub_frame = None
        self.slider.setTracking(True)
        layout.addWidget(self.slider)
        self.timeline = Timeline(self)
        area = scroll(self.timeline)
        area.setFixedHeight(56)
        layout.addWidget(area)
        bottom = row(layout)
        self.status = label("本地处理", "muted")
        bottom.addWidget(self.status, 1)
        self.cancelbtn = button(bottom, "取消", self.cancel, "x")
        self.cancelbtn.hide()
        self.accel = combo({"auto": "自动测速", True: "GPU 优先", False: "仅 CPU"})
        self.accel.currentIndexChanged.connect(self.backend_changed)
        self.accel.setToolTip(
            "原片定位支持 D3D11VA、CUDA、DXVA2 硬解。预览合成与追踪使用 OpenCL，"
            "完整扫描使用 DirectML，导出使用 H.264 硬件编码。"
        )
        self.device_label = label("", "muted")
        bottom.addWidget(self.device_label)
        bottom.addWidget(self.accel)
        self.audio = combo({-1: "静音"})
        bottom.addWidget(self.audio)
        self.strict = W.QCheckBox("高隐私")
        self.strict.setChecked(True)
        bottom.addWidget(self.strict)
        self.refresh()
        self.setAcceptDrops(True)
        W.QApplication.instance().installEventFilter(self)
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

    def toggle_cache(self):
        if not self.m:
            return
        if self.decoder.lossless:
            cache = self.decoder.lossless
            self.decoder.lossless = None
            cache.close()
            self.cache_button.setText("无损缓存")
            self.cache_button.setToolTip("为原分辨率跳转生成临时缓存")
            return
        if not self.ask(
            "生成无损跳转缓存？\n\n未打码画面将临时写入系统临时盘，未加密。"
            "4K 长片可能占用数十 GiB。剩余空间低于 4 GiB 时停止生成。"
            "再次点击、切换视频或退出时删除。"
        ):
            return
        cache = self.decoder.lossless = SeekCache(self.m)
        self.cache_button.setText("缓存 0%")
        self.cache_button.setToolTip("点击停止并删除缓存")
        cache.progress.connect(self.cache_progress)
        cache.start()

    def cache_progress(self, text):
        if self.sender() is self.decoder.lossless:
            self.cache_button.setText("缓存 " + text.split(" · ")[0])
            self.cache_button.setToolTip(text + "\n点击停止并删除缓存")

    def open(self, path, background=False):
        data = None
        if Path(path).suffix.lower() == ".json":
            data = json.loads(Path(path).read_text("utf-8"))
            path = Path(path).parent / data["media"]["relativePath"]
            if not path.exists():
                path = W.QFileDialog.getOpenFileName(self, "重新关联原片")[0]
                if not path:
                    return
        cache = Proxies()
        if background:
            name = cache.name if os.name == "nt" and cache.buffer is not None else None
            return self.launch(
                "index", lambda m: self.attach(m, data, cache), path=str(path), cache_name=name
            )
        self.attach(index(path, proxies=cache), data, cache)

    def attach(self, m, data, cache):
        if "proxyIndex" in m:
            cache.stride, cache.entries = m.pop("proxyIndex")
        self.proxy = False
        path = m["path"]
        tracks = storage.validate(data, m) if data else []
        self.stop()
        self.clear_backup()
        self.m, self.tracks = m, tracks
        self.past.clear()
        self.future.clear()
        self.decoder.shutdown()
        self.decoder.deleteLater()
        self.scrub_timer.stop()
        self.decode_name = ""
        self.device_name = None
        self.backend_changed(False)
        self.decoder = Decoder(self, cache)
        self.decoder.media = m
        self.cache_button.setEnabled(not m["rotation"])
        self.cache_button.setText("无损缓存")
        self.cache_button.setToolTip(
            "旋转素材暂不支持" if m["rotation"] else "为原分辨率跳转生成临时缓存"
        )
        self.decoder.decoding.connect(self.set_decoder)
        self.decoder.backend.connect(self.set_device)
        if self.accel.currentData():
            self.decoder.warm = self.accel.currentData()
            self.decoder.start()
        self.slider.media = m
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
        self.media_name.setText(
            self.media_name.fontMetrics().elidedText(Path(path).name, C.Qt.ElideMiddle, 240)
        )
        self.media_name.setToolTip(path)
        self.resolution.setText(f"{m['width']} × {m['height']}")
        self.status.setText("本地处理")
        self.canvas.setFocus()

    def target_changed(self):
        custom = self.kind.currentData() == "custom"
        self.scanbtn.setEnabled(not custom)
        self.scanbtn.setToolTip("选择车牌、人脸或文字进行扫描" if custom else "扫描整个视频")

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
        self.launch(
            "analyze",
            self.detected,
            m=self.m,
            kind=kind,
            options=options,
            gpu=self.accel.currentData(),
        )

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
        if not t or t["locked"] or self.slider.value() != self.n:
            return

        def apply(result):
            self.record()
            self.tracks[self.tracks.index(t)] = result
            self.refresh()
            self.status.setText("追踪已停止，请复核" if result["review"] else "追踪完成")

        self.launch("track", apply, m=self.m, t=t, n=self.n, d=d, gpu=self.accel.currentData())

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
        self.track_count.setText(str(len(self.tracks)))
        self.list.clear()
        filt = self.filter.currentData()
        for i, t in enumerate(self.tracks):
            flags = (
                (" ! " if t["review"] else "")
                + (" 锁" if t["locked"] else "")
                + (" 停用" if not t["enabled"] else "")
            )
            self.list.addItem(
                W.QListWidgetItem(
                    icon(self.symbols[list(KINDS).index(t["kind"])]),
                    f" {KINDS[t['kind']]}  {i + 1:02}{flags}",
                )
            )
            self.list.item(i).setHidden(filt not in ("all", t["kind"]) and not t.get(filt))
        self.list.setCurrentRow(self.sel)
        t = self.current
        self.panel.setEnabled(
            bool(t)
            and self.slider.value() == self.n
            and not self.playing
            and not self.slider.isSliderDown()
        )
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
        self.timeline.rebuild()
        self.syncing = False
        self.preview()

    def clear_override(self):
        if self.slider.value() != self.n:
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
        if self.slider.value() != self.n:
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
        if self.slider.value() != self.n:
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
        if self.proxy or n != self.n or self.slider.value() != self.n:
            self.canvas.reset()
            self.decoder.serial += 1
            self.canvas.setEnabled(True)
            try:
                self.frame = next(frames(self.m, n))
                self.proxy = False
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

    def set_device(self, name):
        if self.sender() is self.decoder:
            self.device_name = name
            self.backend_changed(False)

    def set_decoder(self, name):
        if self.sender() is self.decoder:
            self.decode_name = name
            self.backend_changed(False)

    def backend_changed(self, request=True):
        gpu = self.accel.currentData()
        decode = (self.decode_name or "检测中") if gpu else "CPU"
        paint = (self.device_name or "CPU") if gpu else "CPU"
        self.device_label.setText(f"解码 · {decode}" if self.m else "")
        self.device_label.setToolTip(f"原片解码 · {decode}\n预览合成 · {paint}")
        if request is not False and self.m:
            self.seek(self.slider.value())

    def refine(self):
        if self.m:
            self.seek(self.slider.value())

    def seek(self, n):
        if self.m:
            if n != self.n or self.slider.isSliderDown():
                self.panel.setEnabled(False)
            self.canvas.reset()
            self.timeline.update()
            if self.slider.isSliderDown():
                if not self.scrub_timer.isActive():
                    self.scrub_frame = None
                    self.scrub_latest()
                return
            self.scrub_timer.stop()
            self.request_frame(n)

    def scrub_latest(self):
        n = self.slider.value()
        if self.slider.isSliderDown() and self.scrub_frame != n:
            self.scrub_frame = n
            self.request_frame(n)
            self.scrub_timer.start(16)

    def request_frame(self, n):
        if self.m:
            self.decoder.request(
                self.m,
                n,
                self.tracks,
                self.rev,
                self.slider.isSliderDown(),
                self.playing,
                self.accel.currentData(),
            )

    def decoded(self, token, result, error):
        if self.sender() is not self.decoder or token != self.decoder.serial:
            return
        if error:
            self.playing = False
            self.stop()
            self.panel.setEnabled(bool(self.current))
            with C.QSignalBlocker(self.slider):
                self.slider.setValue(self.n)
            self.warn(error)
            return
        n, self.frame, painted, self.proxy, revision = result
        self.panel.setEnabled(
            bool(self.current)
            and n == self.slider.value()
            and not self.playing
            and not self.slider.isSliderDown()
        )
        self.display(n, painted if revision == self.rev else None)
        if self.playing:
            self.schedule()

    def display(self, n, painted=None):
        self.n = n
        self.timeline.update()
        m = self.m
        secs = (m["pts"][n] - m["pts"][0]) * m["timeBase"][0] / m["timeBase"][1]
        mode = "快速预览" if self.proxy else "原分辨率"
        self.info.setText(mode)
        self.clock_label.setText(f"{int(secs // 60):02}:{secs % 60:06.3f}")
        self.frame_label.setText(f"{n} / {len(m['pts']) - 1} 帧")
        self.preview(painted)

    def preview(self, painted=None):
        self.revert_frame.setVisible(
            bool(self.current and str(self.n) in self.current["overrides"])
        )
        if self.m and self.frame is not None:
            if self.compare:
                painted = self.frame
            elif painted is None:
                painted = render(
                    self.frame,
                    self.tracks,
                    self.n,
                    self.m["pts"],
                    source_size=(self.m["width"], self.m["height"]),
                )
            self.canvas.show_frame(painted)

    def original(self, flag):
        self.compare = flag
        self.preview()

    def event(self, e):
        if e.type() == C.QEvent.WindowDeactivate and getattr(self, "compare", False):
            self.original(False)
        return super().event(e)

    def stop(self):
        was_playing = self.playing
        self.playing = False
        if was_playing and self.m and not self.slider.isSliderDown():
            self.refine()
        self.timer.stop()
        self.playbtn.setIcon(icon("play", "#102b25"))

    def step(self, d):
        self.stop()
        self.slider.setValue(self.slider.value() + d)

    def play(self):
        if not self.m:
            return
        if self.playing:
            return self.stop()
        self.playing = True
        self.playbtn.setIcon(icon("pause", "#102b25"))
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
            pts = self.m["pts"]
            num, den = self.m["timeBase"]
            now = pts[self.start_n] + self.clock.elapsed() * den / (1000 * num)
            self.slider.setValue(max(self.n + 1, bisect_right(pts, now) - 1))

    def eventFilter(self, obj, e):
        if (
            e.type() == C.QEvent.KeyPress
            and self.m
            and isinstance(obj, W.QWidget)
            and obj.window() is self
            and not isinstance(obj, (W.QLineEdit, W.QAbstractSpinBox))
            and not W.QApplication.activePopupWidget()
            and not W.QApplication.activeModalWidget()
        ):
            if e.modifiers() == C.Qt.AltModifier and e.key() in (
                C.Qt.Key_Left,
                C.Qt.Key_Right,
                C.Qt.Key_Up,
                C.Qt.Key_Down,
            ):
                t = self.current
                if t and not (
                    t["locked"] or t["hidden"] or self.playing or self.slider.isSliderDown()
                ):
                    p = geometry(t, self.n, self.m["pts"])
                    if p is not None:
                        dx = int(e.key() == C.Qt.Key_Right) - int(e.key() == C.Qt.Key_Left)
                        dy = int(e.key() == C.Qt.Key_Down) - int(e.key() == C.Qt.Key_Up)
                        self.key((p + [dx, dy]).tolist())
                return True
            if not e.modifiers() and e.key() in (C.Qt.Key_Left, C.Qt.Key_Right):
                self.step(1 if e.key() == C.Qt.Key_Right else -1)
                return True
        return super().eventFilter(obj, e)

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
            if self.slider.value() != self.n and e.key() in (C.Qt.Key_I, C.Qt.Key_O, C.Qt.Key_K):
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
                gpu=self.accel.currentData(),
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
