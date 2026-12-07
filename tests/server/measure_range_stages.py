"""Sweep the pull of one launch on one stage and print each run (the tuning tool of the stages).

Usage:
  python tests/server/measure_range_stages.py --stage 1 --launcher sling --angle 20 \
      --pulls 0.3:1.0:0.05 [--kit helmet=1,sling=1] [--hold spread | --hold 0.2-0.6,1.0-9] [--preset 0]

Each line: the pull, the result, the share of the goal, each goal's best force over its
need (a * when met), the three parts nearest their crush limit (share of the limit), the
two limbs nearest their tear limit, the trunk's crush share during the launch push, the
distance and the top speed.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from range_rig import StageRig, summary  # noqa: E402


def parse_kit(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for part in filter(None, text.split(",")):
        k, v = part.split("=")
        out[k.strip()] = int(v)
    return out


def parse_hold(text: str) -> object:
    if text in ("", "spread"):
        return text
    spans = []
    for part in text.split(","):
        a, b = part.split("-")
        spans.append([float(a), float(b)])
    return spans


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", type=int, default=1, help="1-based")
    ap.add_argument("--launcher", default="sling")
    ap.add_argument("--angle", type=float, default=20.0)
    ap.add_argument("--angles", default="", help="a list of angles instead of --angle, e.g. 10,15,20")
    ap.add_argument("--pulls", default="0.3:1.0:0.1")
    ap.add_argument("--kit", default="")
    ap.add_argument("--hold", default="")
    ap.add_argument("--preset", type=int, default=0)
    args = ap.parse_args()
    lo, hi, step = (float(x) for x in args.pulls.split(":"))
    pulls = []
    v = lo
    while v <= hi + 1e-9:
        pulls.append(round(v, 4))
        v += step
    angles = [float(a) for a in args.angles.split(",")] if args.angles else [args.angle]
    rig = StageRig(preset=args.preset)
    rig.stage(args.stage - 1, parse_kit(args.kit))
    hold = parse_hold(args.hold)
    for ang in angles:
        for pull in pulls:
            t0 = time.perf_counter()
            run = rig.launch(args.launcher, pull, ang, hold)
            dt = time.perf_counter() - t0
            print(f"a {ang:5.1f} p {pull:.3f}: {summary(run)}  [{dt:.1f} s]", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
