"""What each part of Boop really reaches in a stage's key hits (the limits come from these numbers).

Usage:
  python tests/server/measure_range_hits.py --stage 4 --launcher cannon --angles 8,12 \
      --pulls 0.6:1.0:0.1 [--kit cannon=2,helmet=1] [--hold spread] [--open] [--preset 0]

``--open``: no limit acts (no knock-out, no pop), so each run shows the whole hit. Each line: the
pull, the result, each goal's best impulse over its need (N s, a * when met), the peak crush of
each part (J/kg: head torso pelvis arm_l arm_r leg_l leg_r), the peak tear of each limb, the
peak crush of the trunk during the launch push (J/kg), the top speed and the distance.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from measure_range_stages import parse_hold, parse_kit  # noqa: E402
from range_rig import StageRig  # noqa: E402

from server import range_levels as rl  # noqa: E402
from server.range_pieces import BREAK_TAU_S  # noqa: E402

SHORT = {"head": "hd", "torso": "to", "pelvis": "pv", "arm_l": "al", "arm_r": "ar", "leg_l": "ll", "leg_r": "lr"}


def line(run: dict) -> str:
    if not run:
        return "no launch"
    if run.get("_void"):
        return "void (under 2 m)"
    res = run.get("result", "")
    if run.get("part"):
        res += f" {run['part']}/{run.get('why', '')}"
    elif run.get("why"):
        res += f" {run['why']}"
    goals = " ".join(
        f"{g['key']} {g['force_n'] * BREAK_TAU_S:.0f}/{g['need_n'] * BREAK_TAU_S:.0f}{'*' if g['met'] else ''}"
        for g in run.get("goals", [])
    )
    cr = run.get("crush", {})
    crush = " ".join(f"{SHORT[p]} {cr.get(p, 0):4.0f}" for p in rl.PARTS)
    te = run.get("tear", {})
    tear = " ".join(f"{SHORT[p]} {te.get(p, 1):.2f}" for p in rl.PARTS if p in rl.TEAR_LIMIT)
    m = run.get("measures", {})
    return (
        f"{res:22s} | {goals:24s} | crush {crush} | tear {tear} | launch {run.get('launch_crush_jkg', 0):4.0f} "
        f"| top {m.get('top_speed_mps', 0):4.1f} dist {m.get('distance_m', 0):4.1f}"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", type=int, default=1, help="1-based")
    ap.add_argument("--launcher", default="sling")
    ap.add_argument("--angles", default="20")
    ap.add_argument("--pulls", default="0.4:1.0:0.1")
    ap.add_argument("--kit", default="")
    ap.add_argument("--hold", default="")
    ap.add_argument("--preset", type=int, default=0)
    ap.add_argument("--open", action="store_true", help="no limit acts")
    args = ap.parse_args()
    if args.open:
        for k in rl.PART_LIMIT_JKG:
            rl.PART_LIMIT_JKG[k] = 1e9
        for k in rl.TEAR_LIMIT:
            rl.TEAR_LIMIT[k] = 1e9
    lo, hi, step = (float(x) for x in args.pulls.split(":"))
    pulls = []
    v = lo
    while v <= hi + 1e-9:
        pulls.append(round(v, 4))
        v += step
    rig = StageRig(preset=args.preset)
    rig.stage(args.stage - 1, parse_kit(args.kit))
    hold = parse_hold(args.hold)
    for ang in (float(a) for a in args.angles.split(",")):
        for pull in pulls:
            run = rig.launch(args.launcher, pull, ang, hold)
            print(f"a {ang:5.1f} p {pull:.2f}: {line(run)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
