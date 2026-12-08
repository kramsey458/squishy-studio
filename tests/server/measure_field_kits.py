"""Measure a flight on the Open Field and the Brick Viaduct for each kit (no test of its own).

The simulated player of ``tests/server/test_range_economy.py`` needs the distance, the airtime
and the result of a flight for each kit that a player can own. This script flies the real
stand-in sim with two plain policies and prints one row for each kit:

- ``casual``: the spread from 1.2 s after the launch to the end (a new player holds one key);
- ``skilled``: the chain policy of ``tests/server/range_flight_proof.py`` (fans, pads, dives).

One flight says little on the Field: the chain of fans and pads makes the distance change much
with a small change of the launch. ``--spread`` flies the casual policy at more pulls for each
cannon kit, so that the simulated player can use a mean.

Usage:
  python tests/server/measure_field_kits.py [--course field|viaduct] [--spread] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_flight_proof import DirectRunner  # noqa: E402

from server import range_flight as rf  # noqa: E402

# The kits of a player's path, weakest first: [name, launcher, pull, angle, kit].
KITS: tuple[tuple[str, str, float, float, dict[str, int]], ...] = (
    ("sling0 bare", "sling", 0.80, 40.0, {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0}),
    ("cannon1 bare", "cannon", 0.85, 28.0, {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 0, "chestpad": 0, "glide": 0}),
    ("cannon1 wings1", "cannon", 0.85, 28.0, {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 1}),
    ("cannon1 wings2", "cannon", 0.85, 28.0, {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 2}),
    ("cannon2 bare", "cannon", 0.85, 28.0, {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1, "glide": 0}),
    ("cannon2 wings1", "cannon", 0.85, 28.0, {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1, "glide": 1}),
    ("cannon2 wings2", "cannon", 0.85, 28.0, {"sling": 1, "cannon": 2, "helmet": 2, "kneepads": 1, "chestpad": 1, "glide": 2}),
    ("cannon3 bare", "cannon", 0.85, 28.0, {"sling": 1, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 0}),
    ("cannon3 wings1", "cannon", 0.85, 28.0, {"sling": 1, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 1}),
    ("cannon3 wings2", "cannon", 0.85, 28.0, {"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}),
    ("sling2 wings2", "sling", 0.85, 36.0, {"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}),
    ("sling3 wings2", "sling", 0.85, 36.0, {"sling": 3, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}),
    # The far end (2026-12-08): the dream gear, the Comet Coil and the Comet Wing
    ("cannon3 wings2 g3", "cannon", 0.85, 28.0, {"sling": 3, "cannon": 3, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 2}),
    ("cannon3 wings3 g3", "cannon", 0.85, 28.0, {"sling": 3, "cannon": 3, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 3}),
    ("cannon4 wings2 g3", "cannon", 0.85, 28.0, {"sling": 3, "cannon": 4, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 2}),
    ("cannon4 wings3 g3", "cannon", 0.85, 28.0, {"sling": 3, "cannon": 4, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 3}),
)


# --spread: the pulls of the casual policy (the table's own pull is 0.85)
SPREAD_PULLS = (0.70, 1.00)


def casual(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
    return t >= 1.2 and not sup


def skilled(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
    if t < 0.35 or sup:
        return False
    if x < 30.0:
        return t >= 1.4
    sec = rf.field_section_for_x(x)
    loc = x - (rf.FIELD_START_X_M + sec * rf.FIELD_SECTION_M)
    odd = sec % 2
    fan_x = 2.0 if odd else 0.0
    targets = (25.5, 49.0, 66.0) if odd else (25.0, 47.5, 65.0)
    if (abs(loc - fan_x) <= 10.0 or loc >= rf.FIELD_SECTION_M - 14.0) and y < 23.0:
        return True
    if y > 14.0 and vx < 16.0 and vy < 2.0:
        return False
    for tx in targets:
        if -1.0 <= tx - loc <= 7.0 and y < 6.5 and vy < 1.5:
            return False
    return vy <= 3.5


def viaduct_dive(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
    """Spread to the fan and over the pier, then a tuck into the wall, then a spread to brake."""
    if tb > 0:
        return not sup
    if t < 0.35 or sup:
        return False
    return x < 86.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--course", default="field", choices=("field", "viaduct"))
    ap.add_argument("--json", default="")
    ap.add_argument("--spread", action="store_true", help="the casual policy at SPREAD_PULLS for each cannon kit")
    ap.add_argument("--only", default="", help="fly only the kits with this text in their name")
    args = ap.parse_args()
    dr = DirectRunner(seed=7, preset=1)
    rows: list[dict[str, Any]] = []
    policies = (("casual", casual), ("skilled", skilled)) if args.course == "field" else (("dive", viaduct_dive),)
    kits = KITS
    if args.spread:
        policies = (("casual", casual),)
        kits = tuple((f"{n} p{pl:.2f}", la, pl, an, k) for n, la, _pl, an, k in KITS if la == "cannon" for pl in SPREAD_PULLS)
    for name, launcher, pull, ang, kit in kits:
        if args.only and args.only not in name:
            continue
        for pname, pol in policies:
            # The Field ends a flight at rf.FIELD_RUN_MAX_S: fly to that end (a flight that this
            # loop cut short would read the row of the flight before it)
            r = dr.fly(args.course, launcher, pull, ang, pol, kit=kit, max_s=rf.FIELD_RUN_MAX_S + 5.0)
            assert dr.rw.phase != "flight", f"{name} {pname}: the flight did not end"
            run = dr.rw.last_run or {}
            air = float((run.get("measures") or {}).get("air_time_s", 0.0))
            peak = float((run.get("measures") or {}).get("peak_force_n", 0.0))
            row = {"kit": name, "policy": pname, "res": r["res"], "part": r["part"], "d": r["d"], "H": r["H"], "air_s": round(air, 2),
                   "peak_n": round(peak, 0), "top_v": r["top_v"], "wall": r["wall"], "need": r["need"], "t": r["time_s"]}
            rows.append(row)
            print(f"{name:22s} {pname:8s} {row['res']:6s} {row['part']:6s} d {row['d']:7.1f} m  H {row['H']:5.1f}  air {row['air_s']:5.1f} s  "
                  f"peak {row['peak_n']:6.0f} N  wall {row['wall']:6.0f}/{row['need']:.0f}  t {row['t']:5.1f} s", flush=True)
            dr.cmd("range_again", {})
            dr.step(2)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
