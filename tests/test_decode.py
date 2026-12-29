from threading import Event

import pytest

from redactor import preview
from redactor.decode import HardwareReader
from redactor.media import index, pixels
from redactor.ui import Editor
from test_media import sample


def test_scrub_during_blocked_decode(qtbot, tmp_path, monkeypatch):
    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(False))
    w.open(sample(tmp_path / "scrub.mp4", count=140))
    w.ask = lambda _: True
    w.add([[70, 20], [115, 80]])
    entered, release = Event(), Event()
    frames = preview.frames

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(5)
        yield from frames(*args, **kwargs)

    monkeypatch.setattr(preview, "frames", blocked)
    w.slider.setValue(120)
    try:
        qtbot.waitUntil(entered.is_set)
        w.slider.setSliderDown(True)
        for n in [5, 130, 53, 138, 32]:
            w.slider.setValue(n)
        qtbot.waitUntil(lambda: w.n == 32 and w.proxy, timeout=1500)
        assert w.frame[50, 32].max() < 25
        assert w.canvas.pic.pixmap().toImage().pixelColor(90, 50).red() == 0
        w.slider.setSliderDown(False)
    finally:
        release.set()
    qtbot.waitUntil(lambda: w.n == 32 and not w.proxy)
    assert w.frame[50, 32].max() < 25


def test_late_thumbnail_does_not_replace_exact_frame(qtbot, tmp_path, monkeypatch):
    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(False))
    w.open(sample(tmp_path / "late.mp4"))
    cache = w.decoder.cache
    read = cache.read
    entered, release, done = Event(), Event(), Event()

    def slow(*args):
        entered.set()
        release.wait(5)
        result = read(*args)
        done.set()
        return result

    monkeypatch.setattr(cache, "read", slow)
    w.slider.setValue(8)
    try:
        qtbot.waitUntil(entered.is_set)
        qtbot.waitUntil(lambda: w.n == 8 and not w.proxy, timeout=1500)
    finally:
        release.set()
    qtbot.waitUntil(done.is_set)
    qtbot.wait(40)
    assert w.n == 8 and not w.proxy


def test_device_loss_retries_target_on_cpu(qtbot, tmp_path, monkeypatch):
    def select(self, *args):
        self.device = "d3d11va"
        return self.device

    def fail(*args):
        raise RuntimeError("device lost")

    monkeypatch.setattr(HardwareReader, "select", select)
    monkeypatch.setattr(HardwareReader, "frames", fail)
    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(True))
    w.open(sample(tmp_path / "lost.mp4"))
    w.slider.setValue(10)
    qtbot.waitUntil(lambda: w.n == 10 and not w.proxy)
    assert w.frame[50, 10].max() < 25
    assert w.decode_name == "CPU 回退"


def test_hardware_seek_if_available(tmp_path):
    m = index(sample(tmp_path / "seek.mp4", count=64))
    reader = HardwareReader()
    try:
        if not reader.select(m, True, lambda: False):
            pytest.skip("No hardware decoder for this clip")
        for n in [50, 8, 63, 0]:
            frame = next(reader.frames(m, n, lambda: False))
            assert frame.pts == m["pts"][n]
            assert pixels(frame)[50, n].max() < 25
        assert reader.select(m, False, lambda: False) is None
        assert reader.container is None
    finally:
        reader.close()


def test_distant_targets_survive_intermediate_frames():
    import av

    frame = av.VideoFrame(320, 180, "yuv420p")
    history = preview.SeekHistory()
    history.budget = 8 * sum(p.buffer_size for p in frame.planes)
    for n in [200, 600, 1100]:
        for k in range(n - 7, n + 1):
            history.remember(k, frame, target=k == n)
    assert {200, 600, 1100, 1099, 1098, 1097, 1096} <= history.frames.keys()
    assert history.size <= history.budget
