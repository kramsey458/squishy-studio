"""The hurt window of each stage: where a too-hard pull hurts Boop (docs/worklog/opus-hurt-window.md).

    python tests/server/measure_hurt_window.py [--json FILE] [--workers N] [--only s4,viaduct] [--kits free,mid]

The owner's goal for the Range: "hit a target/break through a barrier with enough force without
killing boop or dismembering him ... too hard and he just dies. too weak and you dont reach the
target". So a too-hard pull must hurt him where the player looks: at the barrier or at the landing,
not in the launcher.

For each stage, the Greenhouse (a spring under the glass) and the Brick Viaduct (the dive policy of
tests/server/measure_field_kits.py), with two kits (KITS: what a player has when the stage opens with
no buy, and a kit of the middle of the track; ``--kits stage``: the stage's own least kit,
``--kits top``: all the kit), the stage's own launcher and aim, it launches the real
sim at each pull of PULLS on a whole stage, and prints:

- the pulls that clear;
- the pulls that hurt him in the launch (the sim's rule: a part over its limit while the plate
  pushes or in the crush window after it);
- the pulls that hurt him after the launch, and where: at the goal (he touches it in that tick),
  after the goal (the landing or the backstop), after a hit that did not break it, or before it (a
  beam, the floor);
- the launcher's hurt zone on the gauge at that aim (server/range_launch.py launch_zone: the pull
  where the page's red zone starts);
- the peak share of a limit in the hits (from CLEAR_OF_LAUNCH_S after the plate stopped), at the
  largest pull under the red zone: how near the stop at the wall comes to hurting him.

Each job runs in a process of its own.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
for _p in (str(REPO_ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PULLS = tuple(round(0.30 + 0.05 * i, 2) for i in range(15))  # 0.30 .. 1.00
MAX_S = 40.0
CLEAR_OF_LAUNCH_S = 0.25  # the hit's share counts from this long after the plate stopped

# The courses: (key, level index or course key, launcher, angle, hold policy, toys)
COURSES: dict[str, dict[str, Any]] = {
    "s1": {"level": 0, "launcher": "sling", "angle": 20.0},
    "s2": {"level": 1, "launcher": "sling", "angle": 65.0},
    "s3": {"level": 2, "launcher": "cannon", "angle": 20.0},
    "s4": {"level": 3, "launcher": "cannon", "angle": 12.0},
    "s5": {"level": 4, "launcher": "cannon", "angle": -6.0},
    "s6": {"level": 5, "launcher": "cannon", "angle": 5.0},
    "greenhouse": {"course": "greenhouse", "launcher": "sling", "angle": 25.0, "toys": (("spring", 12.5),)},
    "viaduct": {"course": "viaduct", "launcher": "cannon", "angle": 28.0, "policy": "dive"},
}
ZERO = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0}
# "free": the kit of a player who reaches the stage and buys nothing (the Spring Cannon comes free
# with the clear of stage 2). "mid": a kit of the middle of the track (the Greenhouse proof's "mid",
# with Paper Wings for the Viaduct).
MID = {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1, "glide": 1}


def kit_for(course: str, name: str) -> dict[str, int]:
    if name == "mid":
        return dict(MID)
    if name == "top":
        # All the kit: the top tier of each row (the end of the shop)
        from server import range_progress as rp

        return {key: int(rp.kit_top(key)) for key in ZERO}
    if name == "stage":
        # The stage's own least kit (its ``tests["kit"]``), the kit that the economy model
        # (tests/server/range_economy.py) holds his body to
        from server import range_flight as rf
        from server import range_levels as rl

        row = rf.LONG_COURSES[course] if course in rf.LONG_COURSES else rl.LEVELS[int(course[1:]) - 1]
        kit = {**ZERO, **row["tests"].get("kit", {})}
        if course not in ("s1", "s2") and not kit["cannon"]:
            kit["cannon"] = 1
        return kit
    kit = dict(ZERO)
    if course not in ("s1", "s2"):
        kit["cannon"] = 1
    return kit


def viaduct_dive(t: float, x: float, sup: bool, broke: bool) -> bool:
    """tests/server/measure_field_kits.py viaduct_dive: spread to the fan and over the pier, a tuck
    into the wall, a spread to brake after the break."""
    if broke:
        return not sup
    if t < 0.35 or sup:
        return False
    return x < 86.0


def run_job(job: tuple[str, str]) -> dict[str, Any]:
    import numpy as np

    from range_flight_proof import DirectRunner, TICK_S

    from server import range_hurt as rh
    from server import range_launch as rlaunch
    from server import range_levels as rl
    from server import range_progress as rp

    course, kit_name = job
    c = COURSES[course]
    kit = kit_for(course, kit_name)
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    launcher = c["launcher"]
    if kit[launcher] == 0 and launcher == "cannon":
        return {"course": course, "kit": kit_name, "skip": "no cannon in this kit"}
    lv = {"level": c["level"]} if "level" in c else {"course": c["course"]}
    assert dr.cmd("range_kit", {**kit, "open": 6, "carry": False}).ok
    assert dr.cmd("range_level", {**lv, "launcher": launcher}).ok
    dr.step(2)
    if c.get("toys"):
        rw.toybox.set_owned({k: 3 for k in rw.toybox.owned})
        for toy, x in c["toys"]:
            out = dr.cmd("toy_place", {"toy": toy, "x": x})
            assert out.ok, (job, toy, x)
    lim = rw.limits()
    tlim = rw.tear_limits(1)
    zone = rlaunch.launch_zone(launcher, rw.power_mps(launcher), limits=lim, tear_limits=tlim, preset=1, angle_deg=c["angle"])
    rows = []
    for pull in PULLS:
        if rw.phase == "tally":
            dr.cmd("range_again", {})
            dr.step(2)
        assert dr.cmd("range_kit", {**kit, "open": 6, "carry": False}).ok
        a = math.radians(c["angle"])
        out = dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        if not out.ok or not out.result.get("launched", True):
            rows.append({"pull": pull, "result": "no_launch"})
            continue
        x0 = float(rw.launch_point()[0])
        y0 = float(rw.room_min[1])
        t = 0.0
        held = False
        broke = False
        peak_after = np.zeros(len(rl.PARTS))  # the peak share of a limit in the hits, before a part gave out
        first: dict[str, Any] = {}
        n_gave = 0
        torn: set[str] = set()
        limb_tear = {rl.PARTS[i]: 0.0 for i in rh.LIMB_PARTS}  # the peak share of the flight tear rule of each limb
        while rw.phase == "flight" and t < MAX_S:
            run = rw.run
            if c.get("policy") == "dive":
                if not broke and rw.pieces.goals() and rw.pieces.goals()[0].broken:
                    broke = True
                want = viaduct_dive(t, float(rw._com[0]) - x0, bool(dr.body.touching_support), broke)
                if want != held:
                    dr.cmd("range_hold", {"on": want})
                    held = want
            dr.step(1)
            t += TICK_S
            run = rw.run
            if run is None:
                break
            # The hit: 0.25 s after the plate stopped, the launch's own push has left the body
            clear_of_launch = run.launch_end_s >= 0.0 and run.time_s - run.launch_end_s >= CLEAR_OF_LAUNCH_S
            if clear_of_launch and not run.gave:
                cs = rw.part_crush / np.maximum(1e-6, rw.limits())
                tl = rw.tear_limits(1)
                ts = np.where(np.isfinite(tl), (rw.part_tear - 1.0) / np.maximum(1e-6, tl - 1.0), 0.0)
                peak_after = np.maximum(peak_after, np.maximum(cs, ts))
                ldv = rw.part_local_dv
                core = float(np.mean(ldv[:3]))
                for i in rh.LIMB_PARTS:
                    g = float(ldv[i]) / math.sqrt(rw.gear(rl.PARTS[i]))
                    asym = float(ldv[i]) - max(core, float(ldv[rh.LIMB_MATE[i]]))
                    if i in (3, 4):
                        sh = max(g / rh.ARM_FLIGHT_TEAR_GDV if asym >= rh.ARM_FLIGHT_TEAR_ASYM else 0.0, g / rh.ARM_FLIGHT_TEAR_ABS_GDV)
                    else:
                        sh = g / rh.LEG_FLIGHT_TEAR_GDV if asym >= rh.LEG_FLIGHT_TEAR_ASYM else 0.0
                    limb_tear[rl.PARTS[i]] = max(limb_tear[rl.PARTS[i]], sh)
            if len(run.gave) > n_gave and not first:
                i = run.gave[0]
                com = rw._com
                goals = rw.pieces.goals()
                cx = float(com[0]) - x0
                where = "launch" if run.gave_when.get(i) == "launch" else ""
                if not where:
                    if any(g.touch or g.was_touch for g in goals):
                        where = "at_goal"
                    elif run.goal_met:
                        where = "after_goal"
                    elif any(g.hits > 0 for g in goals):
                        where = "after_hit"
                    else:
                        where = "before_goal"
                first = {"part": rl.PARTS[i], "how": run.gave_how.get(i, ""), "where": where, "x": round(cx, 2),
                         "y": round(float(com[1]) - y0, 2), "t": round(float(run.time_s), 3)}
            n_gave = len(run.gave)
            torn |= {rl.PARTS[i] for i, how in run.gave_how.items() if how == "tear"}
        last = dict(rw.last_run or {})
        goals = last.get("goals") or []
        rows.append(
            {
                "pull": pull,
                "result": last.get("result", "no_end") if rw.phase == "tally" else "no_end",
                "part": last.get("part", ""),
                "why": last.get("why", ""),
                "gave": last.get("gave", []),
                "first": first,
                "goal_share": round(max((g["force_n"] / max(1.0, g["need_n"]) for g in goals), default=0.0), 3),
                "met": [g["key"] for g in goals if g.get("met")],
                "launch_crush": last.get("launch_crush", 0.0),
                "peak_after": {p: round(float(peak_after[k]), 3) for k, p in enumerate(rl.PARTS)},
                "limb_tear": {k: round(v, 3) for k, v in limb_tear.items()},
                "torn": sorted(torn),
                "speed": (last.get("launch") or {}).get("speed_mps", 0.0),
                "top": (last.get("measures") or {}).get("top_speed_mps", 0.0),
                "dist": (last.get("measures") or {}).get("distance_m", 0.0),
            }
        )
    return {"course": course, "kit": kit_name, "kit_tiers": kit, "launcher": launcher, "angle": c["angle"],
            "power_mps": rw.power_mps(launcher), "gear": rp.gear_factors(kit) if hasattr(rp, "gear_factors") else {},
            "zone": zone, "rows": rows}


def band(pulls: list[float]) -> str:
    """0.45-0.60, 0.70 (runs of the grid)."""
    if not pulls:
        return "-"
    out = []
    start = prev = pulls[0]
    for p in pulls[1:]:
        if abs(p - prev - 0.05) < 1e-6:
            prev = p
            continue
        out.append(f"{start:.2f}" if start == prev else f"{start:.2f}-{prev:.2f}")
        start = prev = p
    out.append(f"{start:.2f}" if start == prev else f"{start:.2f}-{prev:.2f}")
    return ", ".join(out)


def table(results: list[dict[str, Any]]) -> str:
    lines = ["| course | kit | launcher, aim | clears | hurt after the launch (where) | hurt in the launch | red zone from | wall share under the zone |",
             "|---|---|---|---|---|---|---|---|"]
    for r in results:
        if r.get("skip"):
            lines.append(f"| {r['course']} | {r['kit']} | - | {r['skip']} | | | | |")
            continue
        rows = r["rows"]
        clear = [x["pull"] for x in rows if x["result"] == "clear"]
        hurt_launch = [x["pull"] for x in rows if x["result"] in ("ko", "pop") and x["first"].get("where") == "launch"]
        hurt_after = [x for x in rows if x["result"] in ("ko", "pop") and x["first"].get("where") != "launch"]
        after_txt = "; ".join(
            f"{x['pull']:.2f} {x['result']} {x['first'].get('part', x['part'])} {x['first'].get('where', '?')}"
            + (f" (torn: {', '.join(x['torn'])})" if x.get("torn") else "")
            for x in hurt_after
        ) or "-"
        z = r["zone"] or {}
        zh = z.get("hurt", 1.0)
        under = [x for x in rows if x["pull"] < zh - 1e-9 and x["result"] not in ("no_launch", "no_end")]
        top = max(under, key=lambda x: x["pull"]) if under else None
        share = ""
        if top:
            part, s = max(top["peak_after"].items(), key=lambda kv: kv[1])
            share = f"{s:.2f} {part} at {top['pull']:.2f}"
        lines.append(
            f"| {r['course']} | {r['kit']} | {r['launcher']} {r['angle']:g} | {band(clear)} | {after_txt} | {band(hurt_launch)} | "
            f"{'none' if zh >= 1.0 else f'{zh:.2f}'} | {share} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", default="", help="a list of course keys")
    ap.add_argument("--kits", default="free,mid")
    args = ap.parse_args()
    courses = [c for c in COURSES if not args.only or c in args.only.split(",")]
    todo = [(c, k) for c in courses for k in args.kits.split(",")]
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        results = list(ex.map(run_job, todo))
    for r in results:
        if r.get("skip"):
            continue
        print(f"== {r['course']} {r['kit']} {r['launcher']} {r['angle']:g} deg, {r['power_mps']:.0f} m/s, zone {r['zone']}")
        for x in r["rows"]:
            pk = sorted(x.get("peak_after", {}).items(), key=lambda kv: -kv[1])[:2]
            print(f"  {x['pull']:.2f} {x['result']:6s} {x.get('part', ''):7s} {x.get('why', ''):13s} first {x.get('first') or '-'} "
                  f"goal {x.get('goal_share', 0):.2f} launch {x.get('launch_crush', 0):.2f} after {' '.join(f'{k} {v:.2f}' for k, v in pk)} "
                  f"limb {max((x.get('limb_tear') or {'-': 0.0}).items(), key=lambda kv: kv[1])} torn {x.get('torn') or '-'} "
                  f"v {x.get('speed', 0):.1f} top {x.get('top', 0):.1f}", flush=True)
    print(table(results))
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
