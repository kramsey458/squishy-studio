#!/usr/bin/env python3
"""Compare 132 short-stage (S1-S6) launches between base (`main`) and current branch (`fly`).

Runs the exact same 132 launches (90 pull-sweep + 18 weak/clear/hard + 16 material + 8 full-pull
angle checks) in two separate subprocesses (base vs current) on the same machine so float results
are directly comparable with zero architecture drift. Target: 0 differences.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _run_132(server_parent: Path) -> list[dict[str, Any]]:
    code = r"""
import json, math, sys
from pathlib import Path
import numpy as np

base_parent = Path(sys.argv[1])
repo_root = Path(sys.argv[2])
sys.path.insert(0, str(base_parent))
sys.path.insert(0, str(repo_root / "tests" / "server"))

from server import range_levels as rl, range_world as rw_mod
from server.toy_backend import ToyBackend
assert Path(rw_mod.__file__).resolve().parent.parent == base_parent.resolve(), rw_mod.__file__

DT = 1.0 / 300.0
TICK_S = 1.0 / 60.0
def _nob(*_a, **_k): return None

tb = ToyBackend(repo_root=repo_root, seed=7)
tb.initialize(_nob)
frame = 0
sim_t = 0.0
def cmd(n, a=None): return tb.apply_command(n, a or {}, frame=frame, busy_cb=_nob)
def step(k=1):
    global frame, sim_t
    for _ in range(k):
        tb.step(5, DT, frame, sim_t, busy_cb=_nob)
        frame += 1; sim_t += TICK_S

cmd("range", {"on": True})
step(2)
rw = tb._range
ZERO = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}

def launch(tag, idx, kit, launcher, pull, ang, preset=0):
    cmd("set_preset", {"preset": preset})
    cmd("range_kit", {**ZERO, **kit, "open": 6})
    cmd("range_level", {"level": idx, "launcher": launcher})
    step(2)
    a = math.radians(ang)
    cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    t = 0.0
    while rw.phase == "flight" and t < 30.0:
        step(1)
        t += TICK_S
    run = dict(rw.last_run or {})
    b = tb._bodies[0]
    m = run.get("measures", {})
    goals = [(g["key"], round(g["force_n"], 2), g["met"]) for g in run.get("goals", [])]
    return {
        "tag": tag,
        "result": run.get("result", ""),
        "part": run.get("part", ""),
        "why": run.get("why", ""),
        "dist": round(float(m.get("distance_m", 0.0)), 4),
        "top_v": round(float(m.get("top_speed_mps", 0.0)), 4),
        "launch_crush": round(float(run.get("launch_crush", 0.0)), 4),
        "goals": goals,
        "pos_hash": float(np.sum(b.pos.astype(np.float64))),
        "vel_hash": float(np.sum(b.vel.astype(np.float64))),
    }

rows = []
for i, row in enumerate(rl.LEVELS):
    t = row["tests"]
    kit = dict(t["kit"])
    bl, ba, _bh = t["band"]
    # 15 pull-sweep launches per stage = 90
    for k in range(15):
        p = round(0.30 + k * 0.05, 4)
        rows.append(launch(f"{row['key']}_sweep_{p:.2f}", i, kit, bl, p, ba))
    # weak, clear, hard = 18
    for nm in ("weak", "clear"):
        ln, pl, an, _hd = t[nm]
        rows.append(launch(f"{row['key']}_{nm}", i, kit, ln, pl, an))
    ln, pl, an, _hd, chg = t["hard"]
    rows.append(launch(f"{row['key']}_hard", i, {**kit, **chg}, ln, pl, an))
# 16 material launches (S5, S6 x 4 presets x 2 pulls)
for i in (4, 5):
    row = rl.LEVELS[i]
    t = row["tests"]
    kit = dict(t["kit"])
    bl, ba, _bh = t["band"]
    for preset in range(4):
        for pl in (0.75, 0.90):
            rows.append(launch(f"{row['key']}_mat{preset}_{pl:.2f}", i, kit, bl, pl, ba, preset=preset))
# 8 full-pull angle checks across S1-S6 = 132 total
for i, (ln, ang) in enumerate([("sling", 0), ("sling", 45), ("cannon", 0), ("cannon", 25), ("cannon", -15), ("cannon", 15)]):
    row = rl.LEVELS[i]
    rows.append(launch(f"{row['key']}_full_{ln}_{ang}", i, dict(row["tests"]["kit"]), ln, 1.0, float(ang)))
rows.append(launch("s5_full_sling_40", 4, {**rl.LEVELS[4]["tests"]["kit"], "sling": 2}, "sling", 1.0, 40.0))
rows.append(launch("s6_full_sling_30", 5, {**rl.LEVELS[5]["tests"]["kit"], "sling": 2}, "sling", 1.0, 30.0))
assert len(rows) == 132, len(rows)
print(json.dumps(rows))
"""
    r = subprocess.run(
        [sys.executable, "-c", code, str(server_parent), str(REPO_ROOT)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(r.stdout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="folder containing main's server/ directory")
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    t0 = time.perf_counter()
    base_rows = _run_132(Path(args.base).resolve())
    cur_rows = _run_132(REPO_ROOT)
    diffs = []
    bit_eq = 0
    max_dist_diff = 0.0
    max_force_diff = 0.0
    for a, b in zip(base_rows, cur_rows):
        assert a["tag"] == b["tag"]
        same_end = a["pos_hash"] == b["pos_hash"] and a["vel_hash"] == b["vel_hash"]
        if same_end:
            bit_eq += 1
        dd = abs(a["dist"] - b["dist"])
        max_dist_diff = max(max_dist_diff, dd)
        fd = max((abs(ga[1] - gb[1]) for ga, gb in zip(a["goals"], b["goals"])), default=0.0)
        max_force_diff = max(max_force_diff, fd)
        if a["result"] != b["result"] or a["part"] != b["part"] or a["why"] != b["why"] or dd > 1e-4 or fd > 0.1:
            diffs.append({"tag": a["tag"], "base": a, "cur": b})
    rep = {
        "n_launches": len(cur_rows),
        "n_diffs": len(diffs),
        "bit_equal": bit_eq,
        "max_dist_diff_m": round(max_dist_diff, 5),
        "max_force_diff_n": round(max_force_diff, 3),
        "diffs": diffs[:20],
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "ok": len(diffs) == 0,
    }
    print(
        f"132-LAUNCH COMPARE: {rep['n_diffs']} diffs, {rep['bit_equal']}/{rep['n_launches']} bit-equal, "
        f"max_dist_diff={rep['max_dist_diff_m']}m, max_force_diff={rep['max_force_diff_n']}N ({rep['elapsed_s']}s)",
        flush=True,
    )
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
