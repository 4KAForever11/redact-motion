import sys, json, tempfile, uuid
from pathlib import Path
from PySide6 import QtCore as C


class Jobs:
    def setup(self):
        self.process = None

    def launch(self, op, callback, **args):
        if self.process:
            return self.warn("已有后台任务正在进行")
        self.stop()
        self.work = tempfile.TemporaryDirectory()
        self.output = Path(self.work.name) / "result.json"
        p = self.process = C.QProcess(self)
        self.job = dict(op=op, jobId=uuid.uuid4().hex, revision=self.rev, output=str(self.output))
        self.callback = callback
        self.result = {}
        self.last_backend = ""
        p.readyReadStandardOutput.connect(self.events)
        p.finished.connect(self.finished)
        p.readyReadStandardError.connect(lambda: p.readAllStandardError())
        cmd = (
            []
            if getattr(sys, "frozen", False)
            else [str(Path(__file__).resolve().parents[2] / "run.py")]
        )
        self.status.setText("正在启动后台任务…")
        self.cancelbtn.show()
        p.start(sys.executable, cmd + ["--worker", op])
        if not p.waitForStarted(5000):
            self.finished()
            return
        p.write(json.dumps(dict(self.job, args=args)).encode() + b"\n")

    def cancel(self):
        p = self.process
        if p:
            p.write(b'{"event":"cancel"}\n')
            self.status.setText("正在取消…")
            C.QTimer.singleShot(5000, lambda: p.kill() if p is self.process else None)

    def events(self):
        p = self.process
        while p and p.canReadLine():
            try:
                r = json.loads(bytes(p.readLine()))
            except ValueError:
                continue
            if r.get("jobId") != self.job["jobId"] or r.get("protocolVersion") != 1:
                continue
            self.result = r
            if r["event"] == "progress":
                if r["stage"].startswith(("编码 · ", "扫描 · ")) and "测速" not in r["stage"]:
                    self.last_backend = r["stage"].split(" · ", 1)[1]
                self.status.setText(
                    f"{r['stage']}   ·   {r['doneFrames']} / {r['totalFrames'] or '?'}"
                )

    def finished(self, *_):
        self.events()
        p = self.process
        self.process = None
        p.deleteLater()
        self.cancelbtn.hide()
        self.status.setText("任务结束")
        work = self.work
        try:
            event = self.result.get("event")
            if event == "cancelled":
                self.status.setText("已取消")
            elif event != "completed":
                self.warn(self.result.get("error", "后台进程意外退出"))
            elif self.rev != self.job["revision"] and self.job["op"] not in ("export", "install"):
                self.status.setText("编辑版本已变更，未应用旧结果")
            else:
                self.callback(json.loads(self.output.read_text("utf-8")))
                if self.last_backend:
                    self.status.setText(self.status.text() + "  ·  " + self.last_backend)
        except Exception as e:
            self.warn(e)
        finally:
            self.callback = None
            work.cleanup()
