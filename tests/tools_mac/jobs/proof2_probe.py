"""A probe of proof 2 (tests/e2e/range_page_proof.py): the same run at one size, with one line for
each launch (the look's level, the page's frame rate, the launch that the server got, the result).

    python tests/tools_mac/jobs/proof2_probe.py [sizes] [gpu]

With ``gpu`` the browser draws on the machine's real GPU (Metal on a Mac), where the proof itself
asks for the CPU renderer: the same run and the same checks, with the Range's look as a player
with a graphics driver sees it.
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests" / "e2e"))
import range_page_proof as rp  # noqa: E402

_fly = rp.Proof.fly


def fly(self, where, *a, **k):
    try:
        lk = self.pg.evaluate("() => window.__squishyLook ? window.__squishyLook.stats() : null")
    except Exception as e:  # noqa: BLE001
        lk = {"error": str(e)[:80]}
    fps0 = round(self.fps(1000), 1)
    t0 = time.monotonic()
    err = None
    s = {}
    try:
        s = _fly(self, where, *a, **k)
    except Exception as e:  # noqa: BLE001
        err = e
    lr = s.get("lastRun") or {}
    row = {
        "look": lk and {x: lk.get(x) for x in ("quality", "soft", "steps", "fixed", "error") if x in lk},
        "fps_before": fps0,
        "fps_flight": self.fps_flight[-1:] and round(self.fps_flight[-1], 1),
        "args": [a, k],
        "result": lr.get("result"),
        "launch": lr.get("launch"),
        "keys": sorted(lr.keys())[:30],
        "secs": round(time.monotonic() - t0, 1),
        "gear": s.get("gear"),
        "launcher": s.get("launcher"),
        "error": err and str(err)[:120],
    }
    print("PROBE", where, json.dumps(row, default=str), flush=True)
    if err:
        raise err
    return s


rp.Proof.fly = fly
size = sys.argv[1] if len(sys.argv) > 1 else "1280x720"
GPU_ARGS = ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]


class _Chromium:
    def __init__(self, real):
        self._real = real

    def launch(self, **k):
        return self._real.launch(**{**k, "args": GPU_ARGS})


class _Pw:
    def __init__(self, real):
        self.chromium = _Chromium(real.chromium)


if "gpu" in sys.argv[2:]:
    _run_size = rp.run_size
    rp.run_size = lambda pw, *a, **k: _run_size(_Pw(pw), *a, **k)
sys.argv = ["range_page_proof.py", "--sizes", size, "--out", "out/probe", "--json", "out/probe.json"]
sys.exit(rp.main())
