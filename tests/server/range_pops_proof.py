"""The proof of the pop stages (server/range_flight.py: backdoor, highpad, kickhop, steel, and the
Wall Kick): the real sim, a grid of launches, each kind of player.

The players (one flight each, the same launch):

- ``none``   no key.
- ``held``   the curl key down for the whole flight. He never lets go.
- ``pop``    the curl key down from the pull. He lets go ``lead_s`` before each pop surface of the
             stage (its ``pops`` list below) and presses again after the pop.
- ``pop1``   as ``pop``, but only at the first surface: the proof that a chain needs each pop.
- ``brace``  the brace key down for the whole flight.
- ``bpop``   the brace key, with the releases of ``pop``.

The release is a rule of time to contact: the time that his body needs to reach the surface at
his speed of now. A player on the page reads the same thing: the gap between Boop and the surface.

Usage:
  python tests/server/range_pops_proof.py [--stage backdoor,highpad] [--players none,held,pop]
      [--leads 0.10] [--helmet 2] [--preset 1] [--json out.json]
  python tests/server/range_pops_proof.py --windows [--jobs 6]

``--windows`` measures each set of WINDOW_SETS and writes tests/server/range_pops_windows.json: the
result of each launch with each player, the counts, and the picks (the launches that the tests
fly, tests/server/test_range_pops.py). The file is measured data. A change of his body or of a
stage needs a new measure: run the command again and commit the file. No number in it is set by
hand.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import numpy as np  # noqa: E402
from range_flight_proof import DT, TICK_S, DirectRunner, _nob  # noqa: E402

from server import range_acts as ract  # noqa: E402
from server import range_flight as rf  # noqa: E402

BODY_R_M = 0.40  # his half size in a curl (the gap that the release rule reads)
LEAD_S = 0.10  # the usual release: this long before the contact
PARTS = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")


def _grid(pulls: tuple[float, ...], angles: tuple[float, ...]) -> list[tuple[float, float]]:
    return [(p, a) for p in pulls for a in angles]


# Each stage: the surfaces that a pop player lets go at, in their order (["x", the face's x] is a
# wall ahead of him, ["floor"] is the floor under him), the launches of the proof and the gear
# (the kit of the stage's row with the sling).
STAGES: dict[str, dict[str, Any]] = {
    "wallkick": {"pops": [["x", rf.WALLKICK_WALL_X_M]], "grid": _grid((0.6, 0.7, 0.8), (26.0, 29.0, 32.0)),
                 "kit": {"helmet": 3, "kneepads": 3, "chestpad": 3}},
    "backdoor": {"pops": [["x", rf.BACKDOOR_WALL_X_M]], "grid": _grid((0.6, 0.65, 0.7, 0.75, 0.8), (26.0, 29.0, 32.0, 35.0))},
    "highpad": {"pops": [["x", rf.HIGHPAD_PAD_X_M]], "grid": _grid((0.6, 0.65, 0.7, 0.75, 0.8), (26.0, 29.0, 32.0, 35.0))},
    "steel": {"pops": [["x", rf.STEEL_WALL_X_M]], "grid": _grid((0.56, 0.59, 0.62, 0.65, 0.68), (31.0, 33.0, 35.0, 37.0))},
    "kickhop": {"pops": [["x", rf.KICKHOP_WALL_X_M], ["floor"]], "grid": _grid((0.64, 0.67, 0.70, 0.73, 0.76), (27.0, 29.0, 31.0, 33.0))},
}
PLAYERS = ("none", "held", "pop", "pop1", "brace", "bpop")


def fly(stage: str, pull: float, ang_deg: float, player: str, *, lead_s: float = LEAD_S, kit: dict[str, int] | None = None,
        preset: int = 1, max_s: float = 6.0) -> dict[str, Any]:
    """One flight of one player. Returns the run's result, the force on each goal and the pops."""
    spec = STAGES[stage]
    row = rf.LONG_COURSES[stage]
    dr = DirectRunner(seed=7, preset=preset)
    rw = dr.rw
    gear = {"sling": 1, "cannon": 0, "glide": 0, **row["tests"]["kit"], **spec.get("kit", {}), **(kit or {})}
    assert dr.cmd("range_kit", {**gear, "open": 6, "carry": False}).ok
    assert dr.cmd("range_level", {"course": stage, "launcher": "sling"}).ok
    dr.step(2)
    act = "brace" if player in ("brace", "bpop") else "curl"
    keyed = player != "none"
    releases = player in ("pop", "pop1", "bpop")
    if keyed:
        assert dr.cmd("range_act", {"act": act, "on": True}).ok
    x0 = float(rw._com[0])
    y0 = float(rw.room_min[1])
    a = math.radians(ang_deg)
    out = dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": "sling"})
    assert out.ok and out.result.get("launched"), out
    lim = rw.limits()
    worst = np.zeros(len(lim))
    script = list(spec["pops"]) if releases else []
    if player == "pop1":
        script = script[:1]
    step_i = 0
    down = keyed
    press_at = -1
    pops_seen = 0
    tick = 0
    lead_ticks = lead_s / TICK_S
    late = 0  # ticks since the contact time passed (a late release: lead_s under 0)
    while rw.phase == "flight" and tick * TICK_S < max_s:
        free = rw._piston is None
        if free and step_i < len(script) and down:
            x = float(rw._com[0]) - x0
            y = float(rw._com[1]) - y0
            vx, vy = float(rw._vcom[0]), float(rw._vcom[1])
            kind = script[step_i][0]
            if kind == "x":
                ttc = (float(script[step_i][1]) - BODY_R_M - x) / vx if vx > 1.0 else 1.0e9
            else:
                ttc = (y - BODY_R_M) / -vy if vy < -1.0 else 1.0e9
            if ttc <= 0.0:
                late += 1
            if ttc <= lead_s if lead_s >= 0.0 else late >= -lead_ticks:
                assert dr.cmd("range_act", {"act": act, "on": False}).ok
                down = False
                late = 0
                step_i += 1
                press_at = tick + int(round(ract.ARM_S / TICK_S)) + 2  # (a press before the pop takes the arm away)
        elif free and not down and releases and step_i < len(script):
            if rw.acts.pops > pops_seen and rw.acts.pop_t <= 0.0 or tick >= press_at:
                pops_seen = rw.acts.pops
                assert dr.cmd("range_act", {"act": act, "on": True}).ok
                down = True
        dr.tb.step(5, DT, dr.frame, dr.sim_t, busy_cb=_nob)
        dr.frame += 1
        dr.sim_t += TICK_S
        tick += 1
        worst = np.maximum(worst, np.asarray(rw.part_crush) / lim)
    r = rw.last_run or {}
    return {
        "stage": stage, "pull": pull, "ang": ang_deg, "player": player, "lead_s": lead_s,
        "result": str(r.get("result", "")), "part": str(r.get("part") or ""),
        "goals": {g.key: round(float(g.best_n)) for g in rw.pieces.goals()},
        "pops": int(rw.acts.pops),
        "rest_x": round(float(rw._com[0]) - x0, 2),
        "worst": {k: round(float(w), 2) for k, w in zip(PARTS, worst) if w > 0.3},
    }


def table(stage: str, players: tuple[str, ...], *, lead_s: float = LEAD_S, kit: dict[str, int] | None = None, preset: int = 1,
          out: Any = None) -> dict[str, dict[str, int]]:
    """Each launch of the stage's grid with each player. Returns for each player the count of
    clears, of hurt runs and of launches."""
    need = max(g_need for g_need in [float((pc.get("params") or {}).get("need_n", 0.0)) for pc in rf.LONG_COURSES[stage]["pieces"]])
    total: dict[str, dict[str, int]] = {p: {"clear": 0, "hurt": 0, "n": 0, "best": 0} for p in players}
    print(f"== {stage}  need {need:g} N  lead {lead_s:g} s  kit {kit or 'the stage kit'}  preset {preset}", file=out, flush=True)
    for pull, ang in STAGES[stage]["grid"]:
        cells = []
        for p in players:
            r = fly(stage, pull, ang, p, lead_s=lead_s, kit=kit, preset=preset)
            t = total[p]
            t["n"] += 1
            t["clear"] += r["result"] == "clear"
            t["hurt"] += r["result"] in ("ko", "pop")
            best = max(r["goals"].values()) if r["goals"] else 0
            t["best"] = max(t["best"], best if r["result"] != "clear" else 0)
            mark = "CLEAR" if r["result"] == "clear" else (f"{r['result']}:{r['part']}" if r["part"] else r["result"])
            cells.append(f"{p} {mark} {best} N p{r['pops']}")
        print(f"  {pull:.2f} {ang:4.1f} | " + " | ".join(cells), file=out, flush=True)
    for p in players:
        t = total[p]
        print(f"  {p:6s} clears {t['clear']:2d} of {t['n']}  hurt {t['hurt']:2d}  the most force with no clear {t['best']} N", file=out, flush=True)
    return total


WINDOWS_FILE = Path(__file__).with_name("range_pops_windows.json")
# Each set of the windows file: its name, the stage, the players, the release time, the gear that
# is not the stage's own, and the material.
WINDOW_SETS: tuple[tuple[str, str, tuple[str, ...], float, dict[str, int] | None, int], ...] = (
    ("wallkick", "wallkick", ("none", "held", "pop"), LEAD_S, None, 1),
    ("backdoor", "backdoor", ("none", "held", "pop"), LEAD_S, None, 1),
    ("backdoor lead 0.2", "backdoor", ("pop",), 0.20, None, 1),
    ("backdoor lead 0.03", "backdoor", ("pop",), 0.03, None, 1),
    ("backdoor lead 0.45", "backdoor", ("pop",), 0.45, None, 1),
    ("highpad", "highpad", ("none", "held", "pop"), LEAD_S, None, 1),
    ("steel", "steel", ("none", "held", "pop", "brace"), LEAD_S, None, 1),
    ("steel helmet 2", "steel", ("held", "pop", "brace"), LEAD_S, {"helmet": 2}, 1),
    ("kickhop", "kickhop", ("none", "held", "pop", "pop1"), LEAD_S, None, 1),
    ("jelly highpad", "highpad", ("none", "pop"), LEAD_S, None, 0),
    ("dough backdoor", "backdoor", ("none", "pop"), LEAD_S, None, 3),
    ("rubber highpad", "highpad", ("none", "pop"), LEAD_S, None, 2),
    ("rubber steel", "steel", ("brace",), LEAD_S, None, 2),
)
SOFT_SHARE = 0.2  # a player who "touches no goal": under this share of the goal's need


def _need(stage: str) -> float:
    return max(float((pc.get("params") or {}).get("need_n", 0.0)) for pc in rf.LONG_COURSES[stage]["pieces"])


def _cell(a: tuple[str, float, float, str, float, dict[str, int] | None, int]) -> dict[str, Any]:
    stage, pull, ang, player, lead, kit, preset = a
    r = fly(stage, pull, ang, player, lead_s=lead, kit=kit, preset=preset)
    return {"result": r["result"], "part": r["part"], "best_n": max(r["goals"].values()) if r["goals"] else 0, "pops": r["pops"],
            "head": r["worst"].get("head", 0.0)}


def _picks(sets: dict[str, Any]) -> dict[str, Any]:
    """The launches that the tests fly, by rule (None: no launch of the grid has the property)."""
    def rows(name: str) -> list[dict[str, Any]]:
        return sets[name]["rows"]

    def soft(row: dict[str, Any], player: str, name: str, pops: int = 0) -> bool:
        return row[player]["result"] == "weak" and row[player]["pops"] == pops and row[player]["best_n"] < SOFT_SHARE * sets[name]["need_n"]

    def at(name: str, launch: list[float]) -> dict[str, Any]:
        return next(r for r in rows(name) if [r["pull"], r["ang"]] == launch)

    def only_pop(name: str, pops: int) -> list[list[float]]:
        return [[r["pull"], r["ang"]] for r in rows(name)
                if r["pop"]["result"] == "clear" and r["pop"]["pops"] == pops and soft(r, "none", name) and soft(r, "held", name)]

    def first(found: list[list[float]]) -> list[float] | None:
        return found[0] if found else None

    p: dict[str, Any] = {}
    # Only the pop clears (two launches of each stage)
    p["backdoor"] = only_pop("backdoor", 1)[:2]
    p["highpad"] = only_pop("highpad", 1)[:2]
    # The Kick Hop needs both pops: the kick alone touches no goal
    p["kickhop"] = [la for la in only_pop("kickhop", 2) if soft(at("kickhop", la), "pop1", "kickhop", pops=1)][:2]
    # The Steel Wall: the brace clears with the Dome Helmet and no hurt, and the curl pop clears too
    steel = [la for la in only_pop("steel", 1) if at("steel", la)["brace"]["result"] == "clear" and at("steel", la)["brace"]["head"] < 1.0]
    p["steel"] = steel[:2]
    # One of them with the helmet below: the brace is a knock-out (head), the timed curl pop clears
    p["steel_helmet_2"] = first([la for la in steel
                                 if (at("steel helmet 2", la)["brace"]["result"], at("steel helmet 2", la)["brace"]["part"]) == ("ko", "head")
                                 and at("steel helmet 2", la)["pop"]["result"] == "clear" and soft(at("steel helmet 2", la), "held", "steel helmet 2")])
    # The release window: the same pop at 0.20 s, 0.10 s and 0.03 s, and no pop at 0.45 s
    p["lead"] = first([la for la in only_pop("backdoor", 1)
                       if at("backdoor lead 0.2", la)["pop"]["result"] == "clear" and at("backdoor lead 0.03", la)["pop"]["result"] == "clear"
                       and len({at(n, la)["pop"]["best_n"] for n in ("backdoor", "backdoor lead 0.2", "backdoor lead 0.03")}) == 1
                       and at("backdoor lead 0.45", la)["pop"]["result"] == "weak"
                       and at("backdoor lead 0.45", la)["pop"]["best_n"] < SOFT_SHARE * sets["backdoor"]["need_n"]])
    # The materials
    p["jelly_highpad"] = first([[r["pull"], r["ang"]] for r in rows("jelly highpad") if r["none"]["result"] == "weak" and r["pop"]["result"] == "clear"])
    p["dough_backdoor"] = first([[r["pull"], r["ang"]] for r in rows("dough backdoor") if soft(r, "none", "dough backdoor") and r["pop"]["result"] == "clear"])
    p["rubber_highpad"] = first([[r["pull"], r["ang"]] for r in rows("rubber highpad")
                                 if r["none"]["result"] == "clear" and (r["pop"]["result"], r["pop"]["part"]) == ("ko", "head")])
    p["rubber_steel_brace"] = first([[r["pull"], r["ang"]] for r in rows("rubber steel") if (r["brace"]["result"], r["brace"]["part"]) == ("ko", "head")])
    return p


def windows(jobs: int) -> dict[str, Any]:
    """Fly each set of WINDOW_SETS. Returns the data of the windows file."""
    from concurrent.futures import ProcessPoolExecutor

    work = [(name, (stage, pull, ang, player, lead, kit, preset))
            for name, stage, players, lead, kit, preset in WINDOW_SETS for pull, ang in STAGES[stage]["grid"] for player in players]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        cells = list(pool.map(_cell, [w[1] for w in work], chunksize=4))
    sets: dict[str, Any] = {}
    for name, stage, players, lead, kit, preset in WINDOW_SETS:
        sets[name] = {"stage": stage, "preset": preset, "lead_s": lead, "kit": kit or {}, "need_n": _need(stage), "n": len(STAGES[stage]["grid"]),
                      "clears": {p: 0 for p in players}, "hurt": {p: 0 for p in players}, "rows": [{"pull": pull, "ang": ang} for pull, ang in STAGES[stage]["grid"]]}
    for (name, a), cell in zip(work, cells):
        s = sets[name]
        next(r for r in s["rows"] if (r["pull"], r["ang"]) == (a[1], a[2]))[a[3]] = cell
        s["clears"][a[3]] += cell["result"] == "clear"
        s["hurt"][a[3]] += cell["result"] in ("ko", "pop")
    return {"made_by": "python tests/server/range_pops_proof.py --windows", "soft_share": SOFT_SHARE, "sets": sets, "picks": _picks(sets)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", action="store_true", help="measure each set and write the windows file")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--stage", default=",".join(k for k in STAGES if k != "wallkick"))
    ap.add_argument("--players", default="none,held,pop")
    ap.add_argument("--leads", default=str(LEAD_S))
    ap.add_argument("--helmet", type=int, default=-1)
    ap.add_argument("--preset", type=int, default=1)
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    if args.windows:
        data = windows(args.jobs)
        WINDOWS_FILE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        for name, s in data["sets"].items():
            print(f"{name:20s} of {s['n']:2d}: " + ", ".join(f"{p} {c} ({s['hurt'][p]} hurt)" for p, c in s["clears"].items()))
        print("picks:", json.dumps(data["picks"]))
        missing = [k for k, v in data["picks"].items() if not v or (k in ("backdoor", "highpad", "steel", "kickhop") and len(v) < 2)]
        print("no launch for:", missing or "none")
        return 1 if missing else 0
    kit = {"helmet": args.helmet} if args.helmet >= 0 else None
    rows: dict[str, Any] = {}
    for stage in args.stage.split(","):
        for lead in (float(x) for x in args.leads.split(",")):
            rows[f"{stage} lead {lead:g}"] = table(stage, tuple(args.players.split(",")), lead_s=lead, kit=kit, preset=args.preset)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
