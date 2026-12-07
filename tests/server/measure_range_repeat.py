"""Scatter of one launch: the same launch must give the same result (a level is a force window).

Three ways to repeat one launch (pull and angle fixed, no input in the air):

- ``session``: N runs in one core, with "Again" between them (a running session);
- ``fresh``: one run in each of N new cores;
- ``jitter``: N runs in one core, stepped like the web preview (a wall-clock dt
  that varies from tick to tick, at most 5 substeps).

For each run it prints the wall's hit force, the distance and the part loads, then
the spread (max - min) / median of the wall force for each way and for all runs.

Usage: python tests/server/measure_range_repeat.py [--runs 5] [--pull 1.0] [--angle 20] [--sling 4]
"""
from __future__ import annotations

import argparse
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from economy_sim import Player, make_core  # noqa: E402


def _tick_jitter(p: Player, rng: random.Random) -> None:
    wall_dt = (1.0 / 60.0) * rng.uniform(0.7, 1.3)
    bundle = p.core.step_tick_bundle(wall_dt=wall_dt, max_substeps=5)
    p._read_frames(bundle.reliable_frames)


def one_run(p: Player, args: argparse.Namespace, jitter: random.Random | None, level: Any = None) -> dict[str, Any]:
    rw = p.core.backend._range
    a = math.radians(args.angle)
    cmd: dict[str, Any] = {"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": args.pull}
    if args.launcher:
        cmd["launcher"] = args.launcher
    p.command(cmd)
    n = 0
    while rw.phase == "flight" and n < 60 * 30:
        if jitter is None:
            p.tick(1)
        else:
            _tick_jitter(p, jitter)
        n += 1
    run = rw.last_run or {}
    walls = run.get("walls", [])
    out = {
        "force_n": float(walls[0]["force_n"]) if walls else float(run.get("goal", {}).get("force_n", 0.0) or 0.0),
        "distance_m": float(run.get("measures", {}).get("distance_m", 0.0)),
        "loads": run.get("loads", {}),
        "result": run.get("result", ""),
    }
    p.command({"cmd": "range_again"})
    p.wait(0.6)
    return out


def setup(seed: int, args: argparse.Namespace) -> Player:
    core = make_core(seed=seed)
    p = Player(core)
    p.command({"cmd": "set_preset", "preset": args.preset})
    p.command({"cmd": "range", "on": True})
    if args.level:
        p.command({"cmd": "range_level", "level": args.level})
    else:
        p.command({"cmd": "range_levels", "sling": args.sling, "walls": 0})
    p.wait(0.5)
    return p


def spread(xs: list[float]) -> float:
    xs = [x for x in xs if x > 0.0]
    if len(xs) < 2:
        return 0.0
    return (max(xs) - min(xs)) / statistics.median(xs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--pull", type=float, default=1.0)
    ap.add_argument("--angle", type=float, default=20.0)
    ap.add_argument("--sling", type=int, default=4)
    ap.add_argument("--preset", type=int, default=0)
    ap.add_argument("--level", type=int, default=0)
    ap.add_argument("--launcher", type=str, default="")
    ap.add_argument("--ways", type=str, default="session,fresh,jitter")
    args = ap.parse_args()
    allf: list[float] = []
    for way in args.ways.split(","):
        forces: list[float] = []
        if way == "fresh":
            rows = [one_run(setup(7 + i, args), args, None) for i in range(args.runs)]
        else:
            p = setup(7, args)
            jr = random.Random(3) if way == "jitter" else None
            # a few idle seconds and one throwaway run first, so that the session is "running"
            p.wait(2.0)
            rows = [one_run(p, args, jr) for _ in range(args.runs)]
        for i, r in enumerate(rows):
            loads = " ".join(f"{k} {v / 1000:.2f}" for k, v in sorted(r["loads"].items()))
            print(f"{way:7s} {i}: force {r['force_n'] / 1000:.3f} kN  dist {r['distance_m']:.2f} m  {r['result']}  {loads}", flush=True)
            forces.append(r["force_n"])
        allf += forces
        print(f"{way}: spread {100 * spread(forces):.1f} %", flush=True)
    print(f"all: spread {100 * spread(allf):.1f} %", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
