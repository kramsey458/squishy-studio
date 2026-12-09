"""Measure whole flights on the Far Field with the real sim, for each kit and each rail.

The rows feed the simulated player (tests/server/range_economy.py, FAR) and the Far Field's
design values (server/range_far.py). Each flight runs to its own end.

Two players fly each kit:

- ``casual`` holds the spread key from 1.2 s and does nothing else.
- ``sailor`` plays the body: he goes TENSE just before a touchdown, and he spreads in an updraft
  and in the gale.

Usage:
  python tests/server/measure_far.py [--only TEXT] [--rail 0,1,2] [--policy casual,sailor]
                                     [--pull 0.85] [--json out.json] [--trace] [--crew 0]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from range_flight_proof import TICK_S, DirectRunner  # noqa: E402

from server import range_far as rfar  # noqa: E402
from server import range_flight as rf  # noqa: E402

# The kits of a player's path, weakest first: [name, kit]. The rail comes from --rail.
KITS: tuple[tuple[str, dict[str, int]], ...] = (
    ("c1 w0 g1", {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 0}),
    ("c1 w1 g1", {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 1}),
    ("c2 w0 g1", {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1, "glide": 0}),
    ("c2 w1 g1", {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1, "glide": 1}),
    ("c2 w2 g1", {"sling": 1, "cannon": 2, "helmet": 2, "kneepads": 1, "chestpad": 1, "glide": 2}),
    ("c3 w1 g2", {"sling": 1, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 1}),
    ("c3 w2 g2", {"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}),
    ("c3 w3 g2", {"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 3}),
    ("c4 w2 g2", {"sling": 2, "cannon": 4, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}),
    ("c4 w3 g2", {"sling": 2, "cannon": 4, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 3}),
    ("c3 w2 g3", {"sling": 3, "cannon": 3, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 2}),
    ("c4 w3 g3", {"sling": 3, "cannon": 4, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 3}),
)
# The aim: flat with no rail, up with a rail (the rail's card says "Aim up")
ANGLE_DEG = {0: 28.0, 1: 40.0, 2: 40.0, 3: 40.0}

Policy = Callable[[float, float, float, float, float, bool, Any], tuple[bool, bool]]


def casual(t: float, d: float, h: float, vx: float, vy: float, sup: bool, far: Any) -> tuple[bool, bool]:
    return (t >= 1.2 and not sup), False


def skipper(t: float, d: float, h: float, vx: float, vy: float, sup: bool, far: Any) -> tuple[bool, bool]:
    """Spread on the way down, TENSE when low and falling."""
    low = h < 2.2 + max(0.0, -vy) * 0.22
    tense = low and vy < 0.5 and d > 100.0
    hold = (not tense) and t > 1.0 and vy < 2.0 and not sup
    return hold, tense


def sailor(t: float, d: float, h: float, vx: float, vy: float, sup: bool, far: Any) -> tuple[bool, bool]:
    """The skipper, who also spreads in an updraft and in the gale."""
    if far.in_updraft or h > 55.0:
        return (not sup), False
    return skipper(t, d, h, vx, vy, sup, far)


def popper(t: float, d: float, h: float, vx: float, vy: float, sup: bool, far: Any) -> tuple[bool, bool]:
    """The skipper, who lets go of TENSE just before each touchdown: a pop (POP_LEAD_S before it)."""
    low = h < 2.2 + max(0.0, -vy) * 0.22
    to_ground_s = (h - 0.45) / max(-vy, 0.1)
    tense = low and vy < 0.5 and to_ground_s > POP_LEAD_S
    hold = (not low) and t > 1.0 and vy < 2.0 and not sup
    return hold, tense


def nokey(t: float, d: float, h: float, vx: float, vy: float, sup: bool, far: Any) -> tuple[bool, bool]:
    return False, False


POP_LEAD_S = 0.10  # the popper lets go this long before the ground
POLICIES: dict[str, Policy] = {"casual": casual, "skipper": skipper, "sailor": sailor, "popper": popper, "nokey": nokey}


def fly(
    dr: DirectRunner,
    kit: dict[str, int],
    rail: int,
    policy: Policy,
    pull: float = 0.85,
    ang_deg: float | None = None,
    launcher: str = "cannon",
    trace: bool = False,
    crew: int = 0,
) -> dict[str, Any]:
    """One whole flight on the Far Field. Returns its measures."""
    rw = dr.rw
    assert dr.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **kit, "rail": int(rail), "crew": int(crew)}).ok
    assert dr.cmd("range_level", {"course": "field", "launcher": launcher}).ok
    a = math.radians(ANGLE_DEG[int(rail)] if ang_deg is None else ang_deg)
    out = dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    assert out.ok, out
    far = rw.far
    t = 0.0
    t0 = time.perf_counter()
    rail_end_v = 0.0
    on_rail = False
    next_trace = 0.0
    while rw.phase == "flight" and t < rf.FIELD_RUN_MAX_S + 5.0:
        d = far.dist(rw._com[0])
        h = far.height(rw._com[1])
        vx, vy = float(rw._vcom[0]), float(rw._vcom[1])
        hold, tense = policy(t, d, h, vx, vy, bool(dr.body.touching_support), far)
        if hold != rw.hold:
            dr.cmd("range_hold", {"on": hold})
        if tense != far.tense_on:
            dr.cmd("range_tense", {"on": tense})
        if far.rail_left > 0.0:
            on_rail = True
        elif on_rail:
            on_rail = False
            rail_end_v = math.hypot(vx, vy)
        dr.step(1)
        t += TICK_S
        if trace and t >= next_trace:
            next_trace += 2.0
            print(f"  t {t:6.1f}  d {d:9.1f}  h {h:7.1f}  v ({vx:7.1f}, {vy:6.1f})  {far.band:6s} wind {far.wind:5.1f}  skips {far.skips}  catches {far.catches}", flush=True)
    assert rw.phase != "flight", "the flight did not end"
    run = rw.last_run or {}
    m = run.get("measures") or {}
    pay = run.get("pay") or {}
    row = {
        "res": str(run.get("result", "")),
        "part": str(run.get("part", "")),
        "d": round(float(m.get("distance_m", 0.0)), 1),
        "H": round(float(m.get("max_height_m", 0.0)), 1),
        "air_s": round(float(m.get("air_time_s", 0.0)), 1),
        "top_v": round(float(m.get("top_speed_mps", 0.0)), 1),
        "rail_v": round(rail_end_v, 1),
        "peak_n": round(float(m.get("peak_force_n", 0.0)), 0),
        "t": round(t, 1),
        "skips": int(far.best_skips),
        "pops": int(far.pops),
        "chain": int(far.best_chain),
        "catches": int(far.catches),
        "deck": int(far.top_gale),
        "pay": round(sum(float(ln.get("cents", 0)) for ln in pay.get("lines", [])) / 100.0, 2),
        "wall_s": round(time.perf_counter() - t0, 1),
    }
    dr.cmd("range_again", {})
    dr.step(2)
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="fly only the kits with this text in their name")
    ap.add_argument("--rail", default="0,1,2,3")
    ap.add_argument("--policy", default="casual,sailor")
    ap.add_argument("--pull", default="0.85", help="one pull or a list with commas")
    ap.add_argument("--angle", type=float, default=None)
    ap.add_argument("--preset", type=int, default=1)
    ap.add_argument("--json", default="")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--crew", type=int, default=0, help="the Band Crew's level (0 to 4)")
    args = ap.parse_args()
    dr = DirectRunner(seed=7, preset=args.preset)
    rows: list[dict[str, Any]] = []
    rails = [int(v) for v in args.rail.split(",") if v != ""]
    pulls = [float(v) for v in args.pull.split(",") if v != ""]
    for name, kit in KITS:
        if args.only and args.only not in name:
            continue
        for rail in rails:
            for pname in args.policy.split(","):
                for pull in pulls:
                    r = fly(dr, kit, rail, POLICIES[pname], pull=pull, ang_deg=args.angle, trace=args.trace, crew=args.crew)
                    r.update({"kit": name, "rail": rail, "policy": pname, "pull": pull})
                    rows.append(r)
                    print(
                        f"{name} rail {rail} {pname:7s} pull {pull:.2f}  {r['res']:5s} {r['part']:6s} d {r['d']:8.1f} m  H {r['H']:6.1f}  "
                        f"t {r['t']:5.1f} s  air {r['air_s']:5.1f} s  top {r['top_v']:5.1f}  skips {r['skips']}  pops {r['pops']}  catches {r['catches']}  "
                        f"deck {r['deck']}  pay ${r['pay']:.2f}  ({r['wall_s']:.0f} s)",
                        flush=True,
                    )
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
