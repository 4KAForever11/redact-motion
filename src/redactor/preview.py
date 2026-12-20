import threading
from PySide6.QtCore import QThread, Signal
from .media import frames


class Decoder(QThread):
    ready = Signal(int, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.condition = threading.Condition()
        self.task = None
        self.closed = False
        self.serial = 0

    def request(self, m, n):
        with self.condition:
            self.serial += 1
            self.task = (self.serial, m, n)
            self.condition.notify()
        if not self.isRunning():
            self.start()

    def shutdown(self):
        with self.condition:
            self.serial += 1
            self.closed = True
            self.condition.notify()
        self.wait()

    def run(self):
        stream = media = None
        pos = -1
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.task is not None)
                if self.closed:
                    break
                token, m, n = self.task
                self.task = None
            try:
                if media is not m or pos + 1 != n or stream is None:
                    media = m
                    stream = frames(media, n)
                frame = next(stream)
                pos = n
                if token == self.serial:
                    self.ready.emit(token, frame, "")
            except Exception as e:
                stream = None
                if token == self.serial:
                    self.ready.emit(token, None, str(e))
        if stream is not None:
            stream.close()
