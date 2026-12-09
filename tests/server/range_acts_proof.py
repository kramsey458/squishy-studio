"""Boop acts: the measures behind the poses, the pop and the Wall Kick stage.

    python tests/server/range_acts_proof.py [--json FILE] [--part wall|kick|all]

Part "wall": the same launch (stage 4, sling, full pull, 28 degrees, the wall never breaks) with
each pose, and with a pop. It prints the wall's force, the speed of the rebound and the share of
each part's limit that the hit used.

Part "kick": the Wall Kick stage (server/range_flight.py LONG_COURSES["wallkick"]) with its lent
kit. It prints the drum's force with the key held, with no key, and with a release at each tick
from before to after the stop at the foam, for a grid of pulls and angles. "@x" is the place where
he comes down after the stop, in metres from the launcher.

Each flight runs the product solver at fixed ticks (range_flight_proof.DirectRunner). The same
call gives the same numbers.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from range_flight_proof import DT, TICK_S, DirectRunner, _nob  # noqa: E402

from server import range_levels as rl  # noqa: E402

ACTS = ("curl", "brace")
FULL_KIT = {"helmet": 3, "kneepads": 3, "chestpad": 3, "sling": 1, "cannon": 2}
HIT_WINDOW_S = 0.25  # the hit's own time: the crush of each part is read in this window
LAND_Y_M = 0.6  # his centre this low after the stop: he comes down


def flight(
    pose: str,
    *,
    level: int | None = 3,
    course: str = "",
    launcher: str = "sling",
    pull: float = 1.0,
    ang_deg: float = 28.0,
    kit: dict[str, int] | None = None,
    wall_holds: bool = True,
    release: int | None = None,
    stop_tick: int | None = None,
    again: int | None = None,
    max_s: float = 6.0,
    preset: int = 1,
) -> dict[str, Any]:
    """One launch. ``pose``: "tuck" (no key), "spread", "curl" or "brace". ``release``: the tick
    of the key's release, counted from ``stop_tick`` (the tick of the hard stop in a run with the
    key held). ``again``: the key goes down again this many ticks after the release (None: never).
    ``wall_holds``: the stage's goal never breaks, so the force of the whole hit is read."""
    dr = DirectRunner(seed=7, preset=preset)
    rw = dr.rw
    assert dr.cmd("range_kit", {**(kit or FULL_KIT), "open": 6, "carry": False}).ok
    args: dict[str, Any] = {"course": course} if course else {"level": int(level or 0)}
    assert dr.cmd("range_level", {**args, "launcher": launcher}).ok
    dr.step(2)
    goal = rw.pieces.goals()[0]
    if wall_holds:
        goal.need_n = 1e9
        goal.need_base = 1e9
    if pose in ACTS:
        assert dr.cmd("range_act", {"act": pose, "on": True}).ok
    x0 = float(rw._com[0])
    land_x: float | None = None
    a = math.radians(ang_deg)
    out = dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    assert out.ok and out.result.get("launched"), out
    lim = rw.limits()
    tick = 0
    stop: int | None = None
    hit: int | None = None
    v_in = 0.0
    v_back = 0.0
    lead = 0.0
    size = 0.0
    peak = np.zeros(len(rl.PARTS))
    spread_on = False
    released = False
    while rw.phase == "flight" and tick * TICK_S < max_s:
        if pose == "spread" and tick > 9 and not spread_on:
            dr.cmd("range_hold", {"on": True})
            spread_on = True
        if release is not None and stop_tick is not None:
            if not released and tick == stop_tick + release:
                dr.cmd("range_act", {"act": pose, "on": False})
                released = True
            elif released and again is not None and tick == stop_tick + release + again:
                dr.cmd("range_act", {"act": pose, "on": True})
        vx0 = float(rw._vcom[0])
        if hit is None:
            sp = float(np.linalg.norm(rw._vcom))
            line = (rw._lead_row @ dr.body.pos).astype(np.float64)
            lead_now = float(line @ rw._vcom) / max(1e-6, sp * float(np.linalg.norm(line)))
            p = dr.body.pos
            size_now = float((p.max(axis=0) - p.min(axis=0)).max())
        dr.tb.step(5, DT, dr.frame, dr.sim_t, busy_cb=_nob)
        dr.frame += 1
        dr.sim_t += TICK_S
        tick += 1
        vx1 = float(rw._vcom[0])
        if stop is None and rw._piston is None and vx0 > 4.0 and vx1 < 0.6 * vx0:
            stop = tick
        if hit is None and (goal.hits > 0 or goal.touch):
            hit = tick
            v_in = vx0
            lead = lead_now
            size = size_now
        if stop is not None and land_x is None and float(rw._com[1]) - float(rw.room_min[1]) < LAND_Y_M:
            land_x = float(rw._com[0]) - x0
        if hit is not None and (tick - hit) * TICK_S < HIT_WINDOW_S:
            peak = np.maximum(peak, np.asarray(rw.part_crush) / lim)
            v_back = min(v_back, vx1)
    run = rw.last_run or {}
    return {
        "pose": pose,
        "release": release,
        "result": run.get("result"),
        "part": run.get("part") or "",
        "stop_tick": stop,
        "v_in": round(v_in, 2),
        "rebound": round(-v_back, 2),
        "lead_cos": round(lead, 2),  # +1: his head leads into the hit
        "size_m": round(size, 2),  # his longest side just before the hit
        "force_n": round(float(goal.best_n)),
        "hit_share": {p: round(float(peak[i]), 2) for i, p in enumerate(rl.PARTS)},
        "land_x": None if land_x is None else round(land_x, 2),  # where he comes down after the stop (m from the launcher)
        "pops": int(rw.acts.pops),
    }


def wall_table() -> list[dict[str, Any]]:
    """The same launch at one wall with each pose, and with the pop at its best tick."""
    rows = []
    for pose in ("tuck", "spread", "curl", "brace"):
        base = flight(pose)
        rows.append(base)
        if pose in ACTS:
            best = None
            for off in (-4, 0, 2):
                r = flight(pose, release=off, stop_tick=base["stop_tick"])
                if best is None or r["rebound"] > best["rebound"]:
                    best = r
            assert best is not None
            best["pose"] = pose + " + pop"
            rows.append(best)
    return rows


def kick_table(pulls: tuple[float, ...], angles: tuple[float, ...], offsets: tuple[int, ...], again: int | None) -> list[dict[str, Any]]:
    """The Wall Kick's window: the drum's force for each launch and each release tick."""
    rows = []
    for pull in pulls:
        for ang in angles:
            kw = {"course": "wallkick", "pull": pull, "ang_deg": ang, "kit": {}, "wall_holds": True}
            held = flight("curl", **kw)
            free = flight("tuck", **kw)
            row = {"pull": pull, "ang": ang, "no_key": [free["force_n"], free["land_x"]], "held": [held["force_n"], held["land_x"]], "release": {}}
            for off in offsets:
                r = flight("curl", release=off, stop_tick=held["stop_tick"], again=again, **kw)
                row["release"][off] = [r["force_n"], r["result"], r["part"], r["land_x"], r["pops"]]
            rows.append(row)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    ap.add_argument("--part", default="all", choices=("wall", "kick", "all"))
    ap.add_argument("--pulls", type=float, nargs="+", default=(0.6, 0.7, 0.8, 0.9, 1.0))
    ap.add_argument("--angles", type=float, nargs="+", default=(26.0, 29.0, 32.0))
    ap.add_argument("--offsets", type=int, nargs="+", default=(-8, -6, -3, 0, 2, 3, 5))
    ap.add_argument("--again", type=int, default=12, help="ticks from the release to the new curl (0: no new curl)")
    ns = ap.parse_args()
    out: dict[str, Any] = {}
    if ns.part in ("wall", "all"):
        out["wall"] = wall_table()
        for r in out["wall"]:
            print(f"{r['pose']:12s} in {r['v_in']:5.1f} m/s  wall {r['force_n']:5d} N  rebound {r['rebound']:4.1f} m/s  "
                  f"lead {r['lead_cos']:+.2f}  size {r['size_m']:.2f} m  {r['result']} {r['part']}  {r['hit_share']}", flush=True)
    if ns.part in ("kick", "all"):
        out["kick"] = kick_table(ns.pulls, ns.angles, ns.offsets, ns.again if ns.again > 0 else None)
        for r in out["kick"]:
            rel = "  ".join(f"{k:+d}:{v[0]}@{v[3]}{'!' + v[2] if v[1] in ('ko', 'pop') else ''}" for k, v in r["release"].items())
            print(f"pull {r['pull']:.2f} ang {r['ang']:.0f}  no key {r['no_key'][0]} N @{r['no_key'][1]}  "
                  f"held {r['held'][0]} N @{r['held'][1]}  release {rel}", flush=True)
    if ns.json:
        Path(ns.json).write_text(json.dumps(out, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
