"""Create and check the 4K plate regression movie, without private footage."""

from pathlib import Path
import sys, json
import av
import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from redactor.core import appendix
from redactor.media import index, export
from redactor.yuv import view


def run(folder):
    folder.mkdir(parents=True, exist_ok=True)
    data = json.loads((root / "tests/fixtures/plate_tracks.json").read_text("utf-8"))
    src = folder / "synthetic.mp4"
    dst = folder / "redacted.mp4"
    with av.open(str(src), "w") as out:
        v = out.add_stream("libx264", rate=60, options={"preset": "ultrafast", "crf": "14"})
        v.width, v.height = 3840, 2160
        for n in range(1168):
            f = av.VideoFrame(3840, 2160, "yuv420p")
            for p, val in zip(f.planes, [200, 128, 128]):
                view(p).fill(val)
            view(f.planes[0])[0:40, n : n + 60] = 80
            f.pts = n
            out.mux(v.encode(f))
        out.mux(v.encode(None))
    m = index(src)
    export(m, appendix(data), dst)
    with av.open(str(dst)) as c:
        changed = []
        for i, f in enumerate(c.decode(video=0)):
            y = view(f.planes[0])
            if np.min(y[1200:1900]) < 130:
                changed.append(i)
            if i == 596:
                assert y[1380, 300] < 125
            if i == 597:
                assert y[1380, 34] < 125 and y[1380, 300] > 180
        assert i == 1167
        assert changed == [*range(73, 279), *range(346, 370), *range(551, 598)]
        print("PASS 4K frames:", i + 1, "protected:", len(changed))


if __name__ == "__main__":
    run(root / "build" / "fixture")
