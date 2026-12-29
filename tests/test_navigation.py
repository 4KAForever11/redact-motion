import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt, QPoint
from redactor.core import render, track
from redactor.ui import Editor
from redactor.analysis import motion
from test_media import sample


def test_arrows_and_focus(qtbot, tmp_path):
    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.show()
    w.open(sample(tmp_path / "keys.mp4"))
    w.add([[40, 20], [120, 80]])
    for i, widget in enumerate([w.canvas, w.slider, w.kind, w.list], 1):
        widget.setFocus()
        qtbot.keyClick(widget, Qt.Key_Right)
        assert w.slider.value() == i
    qtbot.keyClick(w.list, Qt.Key_Left)
    qtbot.waitUntil(lambda: w.n == 3)
    assert w.frame[50, 3].max() < 25
    w.last.setFocus()
    qtbot.keyClick(w.last, Qt.Key_Left)
    assert w.slider.value() == 3
    w.play()
    qtbot.keyClick(w.canvas, Qt.Key_Left)
    assert not w.playing and w.slider.value() == 2


def test_click_and_drag(qtbot, tmp_path):
    w = Editor()
    qtbot.addWidget(w)
    w.show()
    w.open(sample(tmp_path / "seek.mp4", count=101))
    s = w.slider
    qtbot.mousePress(s, Qt.LeftButton, pos=s.rect().center())
    assert s.value() == 50
    qtbot.mouseMove(s, QPoint(s.width() - 1, 6))
    qtbot.mouseRelease(s, Qt.LeftButton, pos=QPoint(s.width() - 1, 6))
    qtbot.waitUntil(lambda: w.n == 100)
    assert w.frame[50, 100].max() < 25


def test_proxy_original_coordinates():
    source = np.full((100, 200, 3), 200, np.uint8)
    t = track("custom", "rect", [[200, 100], [300, 160]], 0, 1)
    out = render(source, [t], 0, [0], source_size=(400, 200), gpu=True)
    assert out[65, 125].max() == 0 and out[15, 15].min() == 200 and source.min() == 200


def test_sparse_cache_and_refine(qtbot, tmp_path):
    w = Editor()
    qtbot.addWidget(w)
    w.open(sample(tmp_path / "cache.mp4", count=40))
    w.slider.setSliderDown(True)
    w.slider.setValue(35)
    qtbot.waitUntil(lambda: w.n == 35)
    assert w.proxy and w.frame[50, 35].max() < 25
    w.slider.setSliderDown(False)
    qtbot.waitUntil(lambda: not w.proxy)
    assert w.frame[50, 35].max() < 25


def test_flow_with_offset():
    a = np.zeros((720, 1280), np.uint8)
    a[430:550, 780:940] = np.random.default_rng(8).integers(0, 255, (120, 160), np.uint8)
    b = cv.warpAffine(a, np.float32([[1, 0, 8], [0, 1, -3]]), (1280, 720))
    p = np.array([[780, 430], [940, 550]])
    for enabled in [False, True]:
        np.testing.assert_allclose(motion(a, b, p, "rect", gpu=enabled), p + [8, -3], atol=0.35)


def test_reverse_step_reuses_exact_frames(qtbot, tmp_path, monkeypatch):
    from redactor import preview

    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.open(sample(tmp_path / "reverse.mp4", count=48))
    w.add([[70, 15], [110, 85]])
    opens = []
    decode = preview.frames

    def counted(m, start, **kwargs):
        opens.append(start)
        return decode(m, start, **kwargs)

    monkeypatch.setattr(preview, "frames", counted)
    for n in [39, 38, 37, 36, 37, 40]:
        w.slider.setValue(n)
        qtbot.waitUntil(lambda: w.n == n and not w.proxy)
        assert w.frame[50, n].max() < 25
        assert w.canvas.pic.pixmap().toImage().pixelColor(90, 50).red() == 0
    assert len(opens) == 1


def test_seek_history_limits():
    import av
    from redactor.preview import SeekHistory

    history = SeekHistory()
    f = av.VideoFrame(320, 180, "yuv420p")
    size = sum(p.buffer_size for p in f.planes)
    history.budget = 2 * size
    for i in [0, 1, 1, 2]:
        history.remember(i, f)
    assert history.size == history.budget and list(history.frames) == [1, 2]
    m = dict(width=320, height=180, pts=[0, 2, 6, 7, 8], keys=[0, 7])
    assert history.start(m, 3) == 3
    assert history.start(m, 4) == 3


def test_bounded_cache(tmp_path, monkeypatch):
    from redactor.proxy import Proxies
    from redactor.media import index

    monkeypatch.setattr(Proxies, "budget", 6000)
    cache = Proxies()
    try:
        index(sample(tmp_path / "bounded.mp4", count=88), proxies=cache)
        assert cache.stride > 1
        for n in range(88):
            k, img = cache.read(n, 0)
            assert 0 <= k < 88 and abs(n - k) < cache.stride
            assert img[50, k].max() < 25
    finally:
        cache.close()


def test_backend_switch_and_sparse_seek(qtbot, tmp_path, monkeypatch):
    from redactor.proxy import Proxies

    monkeypatch.setattr(Proxies, "budget", 6000)
    w = Editor()
    qtbot.addWidget(w)
    w.ask = lambda _: True
    w.open(sample(tmp_path / "modes.mp4", count=88))
    w.add([[60, 20], [120, 70]])
    assert w.accel.currentData() == "auto"
    for gpu, n in [(True, 73), (False, 35), ("auto", 15)]:
        w.accel.setCurrentIndex(w.accel.findData(gpu))
        w.slider.setValue(n)
        qtbot.waitUntil(lambda: w.n == n and not w.proxy)
        assert w.frame[50, n].max() < 25
        assert w.canvas.pic.pixmap().toImage().pixelColor(75, 50).red() == 0
    w.play()
    qtbot.waitUntil(lambda: w.n == 87 and not w.proxy and not w.playing)


def test_tracking_both_directions(tmp_path):
    import av
    from redactor.media import index
    from redactor.analysis import propagate

    path = tmp_path / "travel.mp4"
    patch = np.random.default_rng(4).integers(0, 255, (64, 64, 3), np.uint8)
    with av.open(str(path), "w") as out:
        v = out.add_stream("libx264", rate=30)
        v.width, v.height = 320, 180
        for n in range(12):
            f = np.zeros((180, 320, 3), np.uint8)
            f[40:104, 70 + 4 * n : 134 + 4 * n] = patch
            out.mux(v.encode(av.VideoFrame.from_ndarray(f, format="bgr24")))
        out.mux(v.encode(None))
    m = index(path)
    for gpu, dest, d in [(False, 11, 1), (True, 0, -1), ("auto", 11, 1)]:
        t = track("custom", "rect", [[94, 40], [158, 104]], 6, 12)
        t["start"] = 0
        result = propagate(m, t, 6, d, lambda *_: None, gpu=gpu)
        assert not result["review"]
        np.testing.assert_allclose(result["samples"][str(dest)][0], [70 + 4 * dest, 40], atol=0.8)
