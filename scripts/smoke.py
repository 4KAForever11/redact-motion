"""Exercise the frozen binary using only its published worker protocol."""

import json, subprocess, sys, tempfile, os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
sys.path.insert(0, str(root / "src"))
from test_media import sample
from redactor.core import track
from redactor.media import frames, index
from redactor.proxy import Proxies

exe = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else root / "dist/RedactMotion/RedactMotion.exe"
)
with tempfile.TemporaryDirectory() as d:
    folder = Path(d)
    src = sample(folder / "输入 (1).mp4")
    dst = folder / "成片.mp4"
    env = dict(os.environ, PATH=str(Path(os.environ["SystemRoot"]) / "System32"))

    def run(op, **args):
        result = folder / (op + ".json")
        msg = dict(op=op, args=args, revision=2, jobId="frozen", output=str(result))
        r = subprocess.run(
            [exe, "--worker", op],
            input=json.dumps(msg).encode() + b"\n",
            capture_output=True,
            timeout=45,
            env=env,
            cwd=d,
        )
        events = [json.loads(x) for x in r.stdout.splitlines()]
        assert not r.returncode and events and events[-1]["event"] == "completed", (
            r.returncode,
            r.stdout,
            r.stderr,
        )
        print(op, events[-1]["event"])
        if op in ("analyze", "export"):
            stages = [x["stage"] for x in events if x["event"] == "progress"]
            print(list(dict.fromkeys(stages)))
            if op == "analyze" and os.environ.get("REDACT_REQUIRE_GPU"):
                assert any("DirectML" in s and "GPU" in s for s in stages)
                assert all("CPU" not in s for s in stages)
        return json.loads(result.read_text("utf-8"))

    cache = Proxies()
    m = run("index", path=str(src), cache_name=cache.name)
    cache.stride, cache.entries = m.pop("proxyIndex")
    assert cache.read(5, 0)[1][50, 5].max() < 25
    cache.close()
    positions = [10, 2, 11, 0]
    assert run("seekcache", m=m, positions=positions) == len(m["pts"])
    decoded = run("decode", m=m, positions=positions)
    print("Hardware decoder:", decoded["backend"])
    if os.environ.get("REDACT_REQUIRE_GPU"):
        assert decoded["backend"]
    if decoded["backend"]:
        assert decoded["pts"] == [m["pts"][i] for i in positions]
    t = track("custom", "rect", [[10, 10], [60, 60]], 1, 6)
    t["keys"].update({"3": [[15, 10], [65, 60]], "5": [[12, 12], [62, 62]]})
    t["interpolation"] = "pchip"
    assert run("track", m=m, t=t, n=1, d=1, gpu=True)["review"]
    run("export", m=m, tracks=[t], target=str(dst), gpu=True)
    assert [i for i, f in enumerate(frames(index(dst))) if f[30, 30].max() < 30] == [1, 2, 3, 4, 5]
    if "REDACT_MODELS" in env:
        for kind in ("face", "plate", "text"):
            run("analyze", m=m, kind=kind, options={"rule": "literal", "words": ["TEST"]}, gpu=True)
    print("PASS frozen worker")
