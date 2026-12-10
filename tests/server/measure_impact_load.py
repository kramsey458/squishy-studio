#!/usr/bin/env python3
"""Measure what a hit on a wall does at each speed, in the real sim.

The speed gauge of the Range (client/src/range_meters.js) marks two speeds on each stage: the speed
at which a hit starts to hurt Boop, and the speed that breaks the stage's goal. The sim has no
formula for either. This tool launches the real sim into a probe wall: a barrier that never breaks
(its need is 1e9 N), so it measures the hit's force with the goals' own measure (the impulse of
the last 0.1 s over 1/30 s: server/range_pieces.py). It records, for each speed of his centre just
before the hit:

- "force_n": the force of the hit on the wall (N, the measure of a goal's need): the middle one of
  the hits at that speed;
- "crush": the top crush of each part in the hit (J/kg; the launch's own load is left out): the
  largest of the hits at that speed;
- "tear": the top stretch ratio of each limb in the hit: the largest of the hits.

A soft body meets a wall in many ways. At each speed the tool makes one hit for each of HITS (a
short flight at three heights, and a long flight as to a stage's goal: he meets the wall after a
different arc, so turned in a different way), in no pose (his flight pose). The load is the largest of them: the speed where a hit CAN start to hurt him. The force is
the middle one: what a hit at that speed usually gives a goal.

Each pose has a table of its own (``--poses``): the same hits with the pose's key down from the
launch (Space: the spread; A: the ball; S: the brace; D: the balloon, server/range_progress.py
POSES). A pose changes which part leads into the wall and how stiff he is, so it changes where a
hit starts to hurt him. A brace counts more on a goal (range_acts.BRACE_SMASH): its force is the
goal's own measure, with that gain. The page shows the marks of the pose that the player holds
(client/src/range_meters.js). ``--poses`` keeps the rows with no pose and writes ``poses``.

The gear does not change the load (only the limits), so he wears the top gear. A part that gives
out in the hit has at least the limit of the top gear: the file keeps that limit for it (its crush
after it gave out is no load). A run where a part gives out in the launch is left out. Each
material (preset) has its own rows.

It writes ``server/range_impact_load.json``. ``server/range_meters.py`` reads it. Run it again after
each change of the solver or of Boop. ``tests/server/test_range_meters.py`` launches the real sim at
a measured speed and fails when the file does not agree with the sim.

Usage:
  python tests/server/measure_impact_load.py
  python tests/server/measure_impact_load.py --poses spread,ball,brace,air
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import TICK_S, StageRig  # noqa: E402

from server import range_levels as rl  # noqa: E402
from server.range_pieces import seg  # noqa: E402

OUT = REPO_ROOT / "server" / "range_impact_load.json"
PRESETS = (0, 1, 2, 3)
SPEEDS = (4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 25.0, 28.0, 31.0, 34.0)
CANNON_TIER = 4  # 37 m/s at a full pull
TOP_GEAR = {"helmet": 3, "kneepads": 3, "chestpad": 3}
G = 9.81
SEAT_Y = 0.45  # about his centre's height when he leaves the seat (m)
HITS = ((4.0, 0.6), (4.0, 1.0), (4.0, 1.6), (10.0, 1.0))
POSES = ("spread", "ball", "brace", "air")  # the key of each pose, held from the launch: see one()  # (the wall's farthest distance, the hit's height) (m)
AFTER_TICKS = 8  # the crush is a mean of 3 ticks: read it this many ticks after the last touch


def probe_row(d: float) -> dict[str, Any]:
    """A stage with one probe wall at x = d (m) from the launcher."""
    return {
        "key": "probe",
        "name": "Probe Wall",
        "goal_text": "",
        "size": [d + 4.0, 8.0],
        "launch": [0.0, 0.0],
        "pieces": [seg("barrier", (d, 0.0), (d, 8.0), key="probe", need_n=1e9, mat="steel", w=0.3)],
        "pay": {"rate": 0.0, "first": 0.0, "repeat": 0.0},
        "tests": {"kit": {}},
    }


def aim_for(v: float, hit_y: float = 1.0, d_max: float = 4.0) -> tuple[float, float]:
    """(wall distance, angle in degrees): a flight that meets the wall at about ``hit_y``."""
    d = max(1.0, min(d_max, 0.55 * v * v / G))
    best = (1e9, 10.0)
    for deg in range(0, 61):
        a = math.radians(deg)
        vx, vy = v * math.cos(a), v * math.sin(a)
        t = d / max(1e-6, vx)
        y = SEAT_Y + vy * t - 0.5 * G * t * t
        best = min(best, (abs(y - hit_y), float(deg)))
    return d, best[1]


def one(preset: int, v: float, hit_y: float = 1.0, d_max: float = 4.0, pose: str = "") -> dict[str, Any] | None:
    d, deg = aim_for(v, hit_y, d_max)
    rl.LEVELS = (probe_row(d),) + tuple(rl.LEVELS[1:])
    rig = StageRig(seed=7, preset=preset)
    rig.p.command({"cmd": "set_preset", "preset": int(preset)})  # the rig skips preset 0 (its default is 1)
    rig.stage(0, {"cannon": CANNON_TIER, "sling": 1, **TOP_GEAR})
    rw = rig.rw
    top = 37.0
    a = math.radians(deg)
    # The pose's key is down before the launch and stays down (a key held through the launch holds)
    if pose == "ball":
        rig.p.command({"cmd": "range_act", "act": "curl", "on": True})
    elif pose == "brace":
        rig.p.command({"cmd": "range_act", "act": "brace", "on": True})
    hold = {"hold": True} if pose == "spread" else {}
    rig.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": v / top, "launcher": "cannon", **hold})
    if pose == "air":
        # The balloon's key: the launch gives him a fresh lung (server/range_world.py _fresh_body),
        # so the key goes down as he leaves the launcher
        rig.p.command({"cmd": "air_puff", "on": True})
    run = rw.run
    zeroed = False
    vring: list[float] = []
    v_hit = None
    t_touch = None
    touched = False
    after = 0
    t = 0.0
    while rw.phase == "flight" and t < 6.0:
        rig.p.tick(1)
        t += TICK_S
        run = rw.run or run
        g = next((x for x in rw.pieces.goals() if x.key == "probe"), None)
        if not zeroed and not run.launching:
            # The plate's push is over: the load from here on is the flight's and the hit's
            run.crush[:] = 0.0
            run.tear[:] = 1.0
            zeroed = True
        if g is not None and g.touch and v_hit is None:
            v_hit = max(vring[-8:]) if vring else float(np.linalg.norm(rw._vcom))
            t_touch = run.time_s
            touched = True
        vring.append(float(np.linalg.norm(rw._vcom)))
        if touched and g is not None and not g.touch:
            after += 1
            if after >= AFTER_TICKS:
                break
    if v_hit is None:
        return None
    if any(run.gave_t.get(i, 0.0) < t_touch - 1e-9 for i in run.gave):
        return None  # a part gave out in the launch: no hit to measure
    lim = rw.limits()
    tlim = rw.tear_limits()
    crush = {}
    tear = {}
    for i, p in enumerate(rl.PARTS):
        gave = i in run.gave
        crush[p] = round(float(lim[i]) if gave and run.gave_how.get(i) == "crush" else min(float(run.crush[i]), float(lim[i]) * 1.5), 2)
        if p in rl.TEAR_LIMIT:
            tear[p] = round(float(tlim[i]) if gave and run.gave_how.get(i) == "tear" else min(float(run.tear[i]), float(tlim[i])), 3)
    g = next(x for x in rw.pieces.goals() if x.key == "probe")
    return {"v": round(v_hit, 2), "force_n": round(float(g.best_n), 1), "crush": crush, "tear": tear, "gave": [rl.PARTS[i] for i in run.gave]}


def pose_note(pose: str) -> str:
    """The table's note: how the pose was held."""
    if pose == "air":
        return "The same hits with the balloon (D) on from just after the launch (a launch gives a fresh balloon)"
    return f"The same hits with the key of the pose {pose} down from the launch"


def measure(pose: str = "") -> dict[str, Any]:
    """The rows of each preset for one pose ("": no pose)."""
    levels0 = rl.LEVELS
    presets: dict[str, Any] = {}
    try:
        for preset in PRESETS:
            rows = []
            for v in SPEEDS:
                hits = []
                for d_max, hy in HITS:
                    r = one(preset, v, hy, d_max, pose)
                    rl.LEVELS = levels0
                    if r is not None:
                        hits.append(r)
                if not hits:
                    print(f"preset {preset} v {v}: no clean hit", flush=True)
                    continue
                forces = sorted(h["force_n"] for h in hits)
                r = {
                    "v": round(sum(h["v"] for h in hits) / len(hits), 2),
                    "force_n": forces[len(forces) // 2],
                    "crush": {p: max(h["crush"][p] for h in hits) for p in rl.PARTS},
                    "tear": {p: max(h["tear"][p] for h in hits) for p in rl.TEAR_LIMIT},
                }
                rows.append(r)
                print(f"{pose or 'no pose'} preset {preset} v {v}: {len(hits)} hits at {r['v']} m/s, {r['force_n']} N, head {r['crush']['head']} J/kg, gave {[h['gave'] for h in hits]}", flush=True)
            rows.sort(key=lambda r: r["v"])
            presets[str(preset)] = {
                "v": [r["v"] for r in rows],
                "force_n": [r["force_n"] for r in rows],
                "crush": {p: [r["crush"][p] for r in rows] for p in rl.PARTS},
                "tear": {p: [r["tear"][p] for r in rows] for p in rl.TEAR_LIMIT},
            }
    finally:
        rl.LEVELS = levels0
    return presets


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--poses", default="", help="comma list of poses to measure (keeps the rows with no pose)")
    a = ap.parse_args()
    poses = [p for p in a.poses.split(",") if p]
    for p in poses:
        if p not in POSES:
            ap.error(f"no such pose: {p} (one of {', '.join(POSES)})")
    t0 = time.time()
    if poses:
        out = json.loads(OUT.read_text(encoding="utf-8"))
        out.setdefault("poses", {})
        for p in poses:
            out["poses"][p] = {"note": pose_note(p), "presets": measure(p)}
    else:
        out = {
            "note": "A head-first hit on a rigid wall, no pose: tests/server/measure_impact_load.py",
            "parts": list(rl.PARTS),
            "presets": measure(""),
        }
        old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        if "poses" in old:
            out["poses"] = old["poses"]
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"wrote {OUT.relative_to(REPO_ROOT)} in {time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
