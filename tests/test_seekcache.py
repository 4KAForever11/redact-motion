import numpy as np
import pytest
from PySide6.QtCore import Qt

from redactor.canvas import contains
from redactor.media import frames, index
from redactor.seekcache import SeekCache
from redactor.ui import Editor
from test_media import sample


def test_cache_integrity_and_cleanup(tmp_path):
    m = index(sample(tmp_path / "seek.mp4", count=39))
    cache = SeekCache(m)
    try:
        cache.build()
        stream = cache.file
        for n, f in enumerate(frames(m, raw=True)):
            cached = cache.read(n, lambda: False)
            assert cached.pts == f.pts
            np.testing.assert_array_equal(cached.to_ndarray(), f.to_ndarray())
        assert cache.read(20, lambda: True) is None
        stream.seek(0)
        stream.write(b"CORRUPT")
        with pytest.raises(ValueError, match="缓存校验"):
            cache.read(5, lambda: False)
    finally:
        cache.close()
    assert stream.closed and cache.read(0, lambda: False) is None


def test_cache_low_space(tmp_path, monkeypatch):
    cache = SeekCache(index(sample(tmp_path / "full.mp4")))
    monkeypatch.setattr(cache, "reserve", 1 << 60)
    try:
        with pytest.raises(OSError, match="空间不足"):
            cache.build()
        assert not cache.entries
    finally:
        cache.close()


def test_cache_editor_fallback(tmp_path, qtbot):
    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(False))
    w.open(sample(tmp_path / "fallback.mp4", count=60))
    w.ask = lambda _: False
    w.cache_button.click()
    assert w.decoder.lossless is None
    w.ask = lambda _: True
    w.cache_button.click()
    cache = w.decoder.lossless
    qtbot.waitUntil(lambda: len(cache.entries) == 60)
    w.slider.setValue(51)
    qtbot.waitUntil(lambda: w.n == 51 and not w.proxy)
    assert w.frame[50, 51].max() < 25
    cache.file.seek(0)
    cache.file.write(b"broken")
    w.slider.setValue(8)
    qtbot.waitUntil(lambda: w.n == 8 and not w.proxy)
    assert w.frame[50, 8].max() < 25
    w.cache_button.click()
    assert cache.file is None


def test_shape_hit():
    assert not contains(np.array([[0, 0], [100, 100]]), "ellipse", np.array([3, 3]))
    assert not contains([[0, 0], [100, 0], [0, 100]], "polygon", [95, 95])
    assert contains([[0, 0], [100, 0], [0, 100]], "polygon", [25, 25])


def test_forward_retarget_reuses_decoder(tmp_path, qtbot, monkeypatch):
    from threading import Event
    from redactor import preview

    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(False))
    w.open(
        sample(
            tmp_path / "forward.mp4",
            count=151,
            options={"x264-params": "keyint=120:scenecut=0:bframes=0"},
        )
    )
    started, resume = Event(), Event()
    opens = []
    original = preview.frames

    def slow(m, start, **options):
        opens.append(start)
        started.set()
        resume.wait(5)
        yield from original(m, start, **options)

    monkeypatch.setattr(preview, "frames", slow)
    w.slider.setValue(41)
    try:
        qtbot.waitUntil(started.is_set)
        w.slider.setValue(82)
    finally:
        resume.set()
    qtbot.waitUntil(lambda: w.n == 82 and not w.proxy)
    assert len(opens) == 1
    assert w.frame[50, 82].max() < 25
    last_key = w.m["pts"].index(w.m["keys"][-1])
    w.slider.setValue(last_key)
    qtbot.waitUntil(lambda: w.n == last_key and not w.proxy)
    assert opens[-1] == last_key
    assert w.frame[50, last_key].max() < 25


def test_hardware_downloads_only_requested_frames(tmp_path, qtbot, monkeypatch):
    from redactor.decode import HardwareReader

    w = Editor()
    qtbot.addWidget(w)
    w.accel.setCurrentIndex(w.accel.findData(True))
    w.open(sample(tmp_path / "surfaces.mp4", count=50))
    qtbot.waitUntil(lambda: bool(w.decode_name), timeout=10000)
    if "CPU" in w.decode_name:
        pytest.skip("No hardware decoder available")
    downloads = []
    original = HardwareReader.download

    def counted(f, m, n):
        downloads.append(n)
        return original(f, m, n)

    monkeypatch.setattr(HardwareReader, "download", staticmethod(counted))
    for target in [42, 41, 38]:
        w.slider.setValue(target)
        qtbot.waitUntil(lambda: w.n == target and not w.proxy)
        assert w.frame[50, target].max() < 25
    assert downloads == [42, 41, 38]


def test_pixel_nudge_and_opposite_corner(tmp_path, qtbot):
    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.show()
    w.open(sample(tmp_path / "edit.mp4"))
    w.add([[10, 10], [120, 75]])
    w.single.setChecked(True)
    qtbot.keyClick(w.canvas, Qt.Key_Left, Qt.AltModifier)
    assert w.n == 0 and w.current["overrides"]["0"] == [[9, 10], [119, 75]]
    w.undo()
    assert not w.current["overrides"]
    view = w.canvas.viewport()
    offset = w.canvas.mapFromScene(120, 10)
    offset.setX(offset.x() - 6)
    qtbot.mousePress(view, Qt.LeftButton, pos=offset)
    qtbot.mouseRelease(
        view,
        Qt.LeftButton,
        pos=offset + w.canvas.mapFromScene(110, 15) - w.canvas.mapFromScene(120, 10),
    )
    np.testing.assert_allclose(w.current["overrides"]["0"], [[10, 15], [110, 75]], atol=0.5)
    w.fields["locked"].click()
    revision = w.rev
    qtbot.keyClick(w.canvas, Qt.Key_Down, Qt.AltModifier)
    assert w.rev == revision
