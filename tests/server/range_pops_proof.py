"""The proof of the pose stages (server/range_flight.py: updraft, wallkick, gong, float, backdoor,
highpad, rampart, longhall): the real sim, a grid of launches, each kind of player.

The owner's rules (2026-12-09): no timed windows, the skill is the choice. So each player of the
proof holds keys. No player lets a key go at a moment.

The players (one flight each, the same launch):

- ``none``    no key and no toy. The floor of each stage: this player clears 0 times.
- ``ball``    A held from the pull: a ball that pops off each surface.
- ``brace``   S held from the pull: a stiff body.
- ``spread``  Space held from the launcher's end.
- ``puff``    D held from the launcher's end: the balloon, to the end of his lung.
- a way of the stage, by its name (``STAGES[stage]["ways"]``): the keys and the toys of one way to
  clear it.
- ``late:`` before a name: the same play, but each key of the start goes down at LATE_SHARE of
  the approach flight (the flight from the launcher to the first hit). It is the check for a
  hidden window: a stage must clear with the key down at any point of the first 80 percent.

Usage:
  python tests/server/range_pops_proof.py [--stage backdoor,highpad] [--players none,ball]
      [--helmet 2] [--preset 1]
  python tests/server/range_pops_proof.py --windows [--jobs 6]
  python tests/server/range_pops_proof.py --search [--jobs 6]

``--windows`` measures each set of WINDOW_SETS and writes tests/server/range_pops_windows.json: the
result of each launch with each player, the counts, and the picks (the launches that the tests
fly, tests/server/test_range_pops.py). The file is measured data. A change of his body or of a
stage needs a new measure: run the command again and commit the file. No number in it is set by
hand. The file names the solver core of the measure (SOFTCORE, server/soft_core.py).

``--search`` is the measure of the open stages (OPEN_STAGES) and of the cost of the toys. It writes
tests/server/range_open_search.json (tests/server/test_range_open.py reads it):

- the search: SEARCH_N simple random setups on each open stage. A setup is a launch, zero to two
  poses with random times, and a random build of the toys that he owns. Each clear is then made
  small: a tool goes when the flight clears without it. The tools that stay are the kind of the
  clear. A kind that is no planned way of the stage is a way that nobody planned.
- each toy alone: on each stage that takes a build, ALONE_N random launches with no key. Each
  launch flies with no toy, and with each toy alone at a random place.
"""
from __future__ import annotations

import argparse
import functools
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
from server import toybox as tbx  # noqa: E402

BODY_R_M = 0.40  # his half size in a curl (the "floor" rule of a key event reads it)
PARTS = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")


def _grid(pulls: tuple[float, ...], angles: tuple[float, ...]) -> list[tuple[float, float]]:
    return [(p, a) for p in pulls for a in angles]


_FAN = rf.UPDRAFT_FAN
_BALL = [["curl", True, "start"]]
_PUFF = [["air", True, "t", 0.0]]
# Each stage: the launches of the proof and its ways to clear (a name in plain words, and the key
# and toy events of ``plan``). The first way is the way that the stage teaches. ``fails``: a play
# that the stage answers with a clear failure (the same format). ``also``: a play that the table
# shows next to a way, to compare them. The gear is the
# stage's own: the lent kit of a teacher, or the kit that the stage was built for, with the sling.
STAGES: dict[str, dict[str, Any]] = {
    "updraft": {"grid": _grid((0.45, 0.55, 0.65, 0.75, 0.85, 0.95), (10.0, 14.0, 18.0, 22.0)),
                "ways": {"spread from the launch": [["spread", True, "t", 0.15]],
                         "spread at the fan": [["spread", True, "x", _FAN["x"] - _FAN["radius"], 0.1]],
                         # (the Space key down in the pull: it goes with the launch)
                         "spread from the pull": [["spread", True, "start"]]},
                # (too late is no lift: the key goes down behind the fan)
                "fails": {"spread after the fan": [["spread", True, "x", _FAN["x"] + _FAN["radius"] + 0.2, -0.05]]}},
    "wallkick": {"grid": _grid((0.6, 0.7, 0.8), (26.0, 29.0, 32.0)), "ways": {"ball off the foam": _BALL}},
    "gong": {"grid": _grid((0.6, 0.7, 0.8, 0.9, 1.0), (16.0, 20.0, 24.0, 28.0)), "ways": {"brace into the gong": [["brace", True, "start"]]}},
    "float": {"grid": _grid((0.44, 0.48, 0.52, 0.56), (46.0, 50.0, 54.0, 58.0, 62.0)),
              "ways": {"balloon after the wall": [["air", True, "x", rf.FLOAT_DIVIDER_X_M, -0.05]], "balloon from the launch": _PUFF}},
    # (an open stage: its ways differ in kind. "band": the launch angles of the search)
    "backdoor": {"grid": _grid((0.6, 0.65, 0.7, 0.75, 0.8), (26.0, 29.0, 32.0, 35.0)), "band": (20.0, 40.0),
                 "ways": {"ball off the foam": _BALL, "balloon off the foam": _PUFF,
                          "ball, then spread": [*_BALL, ["curl", False, "pops", 1], ["spread", True, "pops", 1]],
                          # (the glass is thick from the join of 2026-12-09: after the bounce he braces for it)
                          "ball, then brace": [*_BALL, ["curl", False, "pops", 1], ["brace", True, "pops", 1]],
                          "rocket": [["pack", "rocket"], ["fire", "t", 0.5]],
                          "fan and balloon": [["place", "fan", 3.4], ["air", True, "t", 0.25]]}},
    "highpad": {"grid": _grid((0.6, 0.65, 0.7, 0.75, 0.8), (26.0, 29.0, 32.0, 35.0)), "band": (20.0, 40.0), "ways": {"ball off the pad": _BALL}},
    "rampart": {"grid": _grid((0.5, 0.6, 0.7, 0.8, 0.9, 1.0), (12.0, 16.0, 20.0, 24.0)), "band": (5.0, 24.0),
                "ways": {"spring": [["place", "spring", 7.5]],
                         "balloons": [["pack", "balloons"]],
                         "rocket": [["pack", "rocket"], ["fire", "t", 0.3]],
                         "fan and balloon": [["place", "fan", 11.0], ["air", True, "t", 0.2]],
                         "fan and spread": [["place", "fan", 12.5], ["spread", True, "x", 11.1, 0.1]]}},
    "longhall": {"grid": _grid((0.5, 0.6, 0.7, 0.8, 0.9, 1.0), (10.0, 16.0, 22.0, 28.0)), "band": (4.0, 30.0),
                 "ways": {"fan and spread": [["place", "fan", 9.0], ["spread", True, "t", 0.05], ["spread", False, "t", 1.15]],
                          "balloon": [["air", True, "t", 0.25]],
                          "balloons": [["pack", "balloons"]],
                          "rocket": [["pack", "rocket"], ["fire", "t", 0.4]],
                          # (two builds with no pose, from the join of 2026-12-09: a toy that lifts with a toy that pushes)
                          "fan and balloons": [["place", "fan", 9.0], ["pack", "balloons"]],
                          "balloons and rocket": [["pack", "balloons"], ["pack", "rocket"], ["fire", "t", 0.4]]},
                 # (the same build with the key held for the whole flight: the price of the spread)
                 "also": {"fan and spread, held": [["place", "fan", 9.0], ["spread", True, "t", 0.05]]}},
}
OPEN_STAGES = tuple(k for k in STAGES if rf.LONG_COURSES[k].get("open"))
# The toys of the proof's player: the free set, and one of each toy for Boop
PROOF_TOYS: dict[str, int] = {"balloons": 1, "rocket": 1}
HELD = ("ball", "brace", "spread", "puff")  # each pose held for the whole flight


LATE_SHARE = 0.8  # the "late" player: his first pose key goes down at this share of the approach flight


def stage_kit(stage: str) -> dict[str, int]:
    """The gear of the proof on a stage: the sling, and the lent kit of a teacher or the kit that
    the stage was built for."""
    row = rf.LONG_COURSES[stage]
    return {"sling": 1, "cannon": 0, "glide": 0, **row["tests"]["kit"], **row.get("default_kit", {}), **STAGES[stage].get("kit", {})}


@functools.lru_cache(maxsize=None)
def approach_ticks(stage: str, pull: float, ang_deg: float, preset: int = 1) -> int:
    """The ticks from the end of the launcher's push to the first hit of a flight with no key."""
    dr = DirectRunner(seed=7, preset=preset)
    rw = dr.rw
    assert dr.cmd("range_kit", {**stage_kit(stage), "open": 6, "carry": False}).ok
    assert dr.cmd("range_level", {"course": stage, "launcher": "sling"}).ok
    dr.step(2)
    a = math.radians(ang_deg)
    assert dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": "sling"}).ok
    n = 0
    for _ in range(600):
        if rw.phase != "flight":
            break
        if rw._piston is None:
            if rw.acts.push_peak > 0.0:
                break
            n += 1
        dr.step(1)
    return n


KEYS = ("curl", "brace", "air", "spread")


def plan(stage: str, player: str) -> list[list[Any]]:
    """The events of one player. A key event: [key ("curl", "brace", "air" or "spread"), down
    (bool), kind, numbers]. Kinds: "start" (before the launch), "t" (seconds after the launcher
    lets him go), "share" (a share of the approach flight, 0..1), "pops" (after this count of pops,
    when the pop is over), "x" (a face ahead at x: this many seconds before he meets it), "x-" (a
    face behind him on his way back), "floor" (this many seconds before the floor).
    A toy event: ["place", toy, x] and ["pack", toy] before the launch, ["fire", kind, numbers] in
    the flight (the rocket).
    The players: "none", "ball" (A held), "brace" (S held), "spread" (Space held), "puff" (D
    held), a way of the stage by its name, and "late:" before a name (each key of the start goes
    down late in the approach flight)."""
    spec = STAGES[stage]
    if player == "none":
        return []
    if player == "ball":
        return [["curl", True, "start"]]
    if player == "brace":
        return [["brace", True, "start"]]
    if player == "spread":
        return [["spread", True, "t", 0.15]]
    if player == "puff":
        return [["air", True, "t", 0.0]]
    if player.startswith("late:"):
        return [[e[0], e[1], "share", LATE_SHARE] if (e[0] in KEYS and e[2] == "start") else list(e) for e in plan(stage, player[5:])]
    return [list(e) for e in {**spec.get("fails", {}), **spec.get("also", {}), **spec["ways"]}[player]]


def fly(stage: str, pull: float, ang_deg: float, player: str, *, kit: dict[str, int] | None = None,
        preset: int = 1, max_s: float = 20.0, events: list[list[Any]] | None = None,
        toys: dict[str, int] | None = None) -> dict[str, Any]:
    """One flight of one player. Returns the run's result, the force on each goal and the pops.
    ``events``: the events of the flight, in the place of the player's plan (the search of the open
    stages). ``toys``: the count of each toy that he owns (None: PROOF_TOYS)."""
    events = [list(e) for e in events] if events is not None else plan(stage, player)
    share_ticks = approach_ticks(stage, pull, ang_deg, preset) if any(e[0] in KEYS and e[2] == "share" for e in events) else 0
    dr = DirectRunner(seed=7, preset=preset)
    rw = dr.rw
    assert dr.cmd("range_kit", {**stage_kit(stage), **(kit or {}), "open": 6, "carry": False}).ok
    assert dr.cmd("range_level", {"course": stage, "launcher": "sling"}).ok
    if kit:  # (a stage that lends its kit set the lent rows again: the kit of this flight wins)
        assert dr.cmd("range_kit", dict(kit)).ok
    rw.toybox.set_owned({**rw.toybox.owned, **(PROOF_TOYS if toys is None else toys)})
    dr.step(2)

    def key(e: list[Any]) -> None:
        if e[0] == "air":
            assert dr.cmd("air_puff", {"on": bool(e[1])}).ok
        elif e[0] == "spread":
            assert dr.cmd("range_hold", {"on": bool(e[1])}).ok
        elif e[0] == "fire":
            assert dr.cmd("toy_fire", {}).ok
        else:
            assert dr.cmd("range_act", {"act": e[0], "on": bool(e[1])}).ok

    for e in events:  # the toys, before the launch
        if e[0] == "place":
            out = dr.cmd("toy_place", {"toy": e[1], "x": float(e[2])})
            assert out.ok, (e, out)
        elif e[0] == "pack":
            out = dr.cmd("toy_pack", {"toy": e[1], "on": True})
            assert out.ok, (e, out)
    events = [e for e in events if e[0] not in ("place", "pack")]
    dr.step(2)
    # (the Space key down in the pull goes with the launch, as the page sends it: `hold`)
    held = any(e[0] == "spread" and e[2] == "start" and e[1] for e in events)
    for e in [e for e in events if e[2] == "start" and e[0] != "spread"]:
        key(e)
    events = [e for e in events if e[2] != "start"]
    x0 = float(rw._com[0])
    y0 = float(rw.room_min[1])
    a = math.radians(ang_deg)
    out = dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": "sling", **({"hold": True} if held else {})})
    assert out.ok and out.result.get("launched"), out
    lim = rw.limits()
    worst = np.zeros(len(lim))
    tick = 0
    free_ticks = 0
    while rw.phase == "flight" and tick * TICK_S < max_s:
        if rw._piston is None:
            x = float(rw._com[0]) - x0
            y = float(rw._com[1]) - y0
            vx, vy = float(rw._vcom[0]), float(rw._vcom[1])
            for e in list(events):
                kind = e[1] if e[0] == "fire" else e[2]
                if e[0] == "fire":
                    e = ["fire", True, *e[1:]]
                if kind == "t":
                    go = free_ticks * TICK_S >= float(e[3])
                elif kind == "share":
                    go = free_ticks >= float(e[3]) * share_ticks
                elif kind == "pops":
                    go = rw.acts.pops >= int(e[3]) and rw.acts.pop_t <= 0.0
                elif kind == "x":
                    go = (x >= float(e[3])) if vx <= 1.0 else (float(e[3]) - x) / vx <= float(e[4])
                elif kind == "x-":
                    go = vx < 0.0 and (x <= float(e[3]) or (x - float(e[3])) / max(1e-6, -vx) <= float(e[4]))
                else:  # "floor"
                    go = vy < -1.0 and (y - BODY_R_M) / -vy <= float(e[3])
                if go:
                    key(e)
                    events[:] = [q for q in events if q is not e and not (q[0] == "fire" and e[0] == "fire")]
            free_ticks += 1
        dr.tb.step(5, DT, dr.frame, dr.sim_t, busy_cb=_nob)
        dr.frame += 1
        dr.sim_t += TICK_S
        tick += 1
        worst = np.maximum(worst, np.asarray(rw.part_crush) / lim)
    r = rw.last_run or {}
    return {
        "stage": stage, "pull": pull, "ang": ang_deg, "player": player,
        "result": str(r.get("result", "")), "part": str(r.get("part") or ""),
        "goals": {g.key: round(float(g.best_n)) for g in rw.pieces.goals()},
        "pops": int(rw.acts.pops),
        "keys_left": len(events),
        "rest_x": round(float(rw._com[0]) - x0, 2),
        "worst": {k: round(float(w), 2) for k, w in zip(PARTS, worst) if w > 0.3},
    }


def _need(stage: str) -> float:
    return max(float((pc.get("params") or {}).get("need_n", 0.0)) for pc in rf.LONG_COURSES[stage]["pieces"])


def has_late(stage: str) -> bool:
    """The late check is for a pose with no store: a key of the first way that is down from the
    start (the ball, the brace). The spread and the balloon have their own plays with a later key."""
    return any(e[0] in KEYS and e[2] == "start" for e in next(iter(STAGES[stage]["ways"].values())))


def players_of(stage: str) -> tuple[str, ...]:
    """The players of a stage's table: no key, each way, the late check of its first way, each
    play that fails, and each pose held for the whole flight (a held pose that is a way of the
    stage has its column there)."""
    spec = STAGES[stage]
    ways = spec["ways"]
    plans = [plan(stage, w) for w in ways]
    held = tuple(h for h in HELD if plan(stage, h) not in plans)
    late = ("late:" + next(iter(ways)),) if has_late(stage) else ()
    return ("none", *ways, *late, *spec.get("fails", {}), *spec.get("also", {}), *held)


def table(stage: str, players: tuple[str, ...], *, kit: dict[str, int] | None = None, preset: int = 1, out: Any = None) -> dict[str, dict[str, int]]:
    """Each launch of the stage's grid with each player. Returns for each player the count of
    clears, of hurt runs and of launches."""
    total: dict[str, dict[str, int]] = {p: {"clear": 0, "hurt": 0, "n": 0, "best": 0} for p in players}
    print(f"== {stage}  need {_need(stage):g} N  kit {kit or 'the stage kit'}  preset {preset}", file=out, flush=True)
    for pull, ang in STAGES[stage]["grid"]:
        cells = []
        for p in players:
            r = fly(stage, pull, ang, p, kit=kit, preset=preset)
            t = total[p]
            t["n"] += 1
            t["clear"] += r["result"] == "clear"
            t["hurt"] += r["result"] in ("ko", "pop")
            best = max(r["goals"].values()) if r["goals"] else 0
            t["best"] = max(t["best"], best if r["result"] != "clear" else 0)
            mark = "CLEAR" if r["result"] == "clear" else (f"{r['result']}:{r['part']}" if r["part"] else r["result"])
            cells.append(f"{p} {mark} {best} N")
        print(f"  {pull:.2f} {ang:4.1f}  " + "  |  ".join(cells), file=out, flush=True)
    for p in players:
        t = total[p]
        print(f"  {p:24s} clears {t['clear']:2d} of {t['n']}  hurt {t['hurt']:2d}  the most force with no clear {t['best']} N", file=out, flush=True)
    return total


WINDOWS_FILE = Path(__file__).with_name("range_pops_windows.json")
# Each set of the windows file: its name, the stage, the players (None: players_of), the gear
# that is not the stage's own, and the material.
WINDOW_SETS: tuple[tuple[str, str, tuple[str, ...] | None, dict[str, int] | None, int], ...] = (
    *((k, k, None, None, 1) for k in STAGES),
    ("gong helmet 2", "gong", ("none", "brace into the gong"), {"helmet": 2}, 1),
    ("jelly wallkick", "wallkick", ("none", "ball off the foam"), None, 0),
    ("dough backdoor", "backdoor", ("none", "ball off the foam"), None, 3),
)
SOFT_SHARE = 0.2  # a player who "touches no goal": under this share of the goal's need


def _cell(a: tuple[str, float, float, str, dict[str, int] | None, int]) -> dict[str, Any]:
    stage, pull, ang, player, kit, preset = a
    r = fly(stage, pull, ang, player, kit=kit, preset=preset)
    return {"result": r["result"], "part": r["part"], "best_n": max(r["goals"].values()) if r["goals"] else 0, "pops": r["pops"],
            "head": r["worst"].get("head", 0.0)}


def _picks(sets: dict[str, Any]) -> dict[str, Any]:
    """The launches that the tests fly, by rule: for each stage and each of its ways, up to two
    launches where the way clears and the flight with no key does not clear. ``late``: one launch
    where the first way clears also with the key down late in the approach. A pick has a margin:
    a launch whose neighbours in the grid clear too comes first."""
    picks: dict[str, Any] = {}
    for stage, spec in STAGES.items():
        rows = sets[stage]["rows"]
        grid = {(r["pull"], r["ang"]): r for r in rows}
        pulls = sorted({r["pull"] for r in rows})
        angs = sorted({r["ang"] for r in rows})

        def near(r: dict[str, Any], way: str) -> int:
            i, j = pulls.index(r["pull"]), angs.index(r["ang"])
            n = 0
            for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                if 0 <= i + di < len(pulls) and 0 <= j + dj < len(angs):
                    n += grid[(pulls[i + di], angs[j + dj])][way]["result"] == "clear"
            return n

        by: dict[str, Any] = {}
        for way in spec["ways"]:
            good = [r for r in rows if r[way]["result"] == "clear" and r["none"]["result"] == "weak"]
            good.sort(key=lambda r: -near(r, way))
            by[way] = [[r["pull"], r["ang"]] for r in good[:2]]
        first = next(iter(spec["ways"]))
        if has_late(stage):
            late = [r for r in rows if r[first]["result"] == "clear" and r["late:" + first]["result"] == "clear" and r["none"]["result"] == "weak"]
            late.sort(key=lambda r: -near(r, first))
            by["late"] = [late[0]["pull"], late[0]["ang"]] if late else None
        picks[stage] = by
    # The price of the brace: one launch of the Gong that clears with the Dome Helmet and is a
    # knock-out of his head with the helmet below it
    ko = [r for r in sets["gong helmet 2"]["rows"]
          if (r["brace into the gong"]["result"], r["brace into the gong"]["part"]) == ("ko", "head")
          and next(q for q in sets["gong"]["rows"] if (q["pull"], q["ang"]) == (r["pull"], r["ang"]))["brace into the gong"]["result"] == "clear"]
    picks["gong_helmet_2"] = [ko[0]["pull"], ko[0]["ang"]] if ko else None
    for name in ("jelly wallkick", "dough backdoor"):
        good = [r for r in sets[name]["rows"] if r["ball off the foam"]["result"] == "clear" and r["none"]["result"] == "weak"]
        picks[name.replace(" ", "_")] = [good[0]["pull"], good[0]["ang"]] if good else None
    return picks


def windows(jobs: int) -> dict[str, Any]:
    """Fly each set of WINDOW_SETS. Returns the data of the windows file."""
    import os
    from concurrent.futures import ProcessPoolExecutor

    todo = [(name, stage, players or players_of(stage), kit, preset) for name, stage, players, kit, preset in WINDOW_SETS]
    work = [(name, (stage, pull, ang, player, kit, preset))
            for name, stage, players, kit, preset in todo for pull, ang in STAGES[stage]["grid"] for player in players]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        cells = list(pool.map(_cell, [w[1] for w in work], chunksize=4))
    sets: dict[str, Any] = {}
    for name, stage, players, kit, preset in todo:
        sets[name] = {"stage": stage, "preset": preset, "kit": kit or {}, "need_n": _need(stage), "n": len(STAGES[stage]["grid"]),
                      "clears": {p: 0 for p in players}, "hurt": {p: 0 for p in players}, "rows": [{"pull": pull, "ang": ang} for pull, ang in STAGES[stage]["grid"]]}
    for (name, a), cell in zip(work, cells):
        st = sets[name]
        next(r for r in st["rows"] if (r["pull"], r["ang"]) == (a[1], a[2]))[a[3]] = cell
        st["clears"][a[3]] += cell["result"] == "clear"
        st["hurt"][a[3]] += cell["result"] in ("ko", "pop")
    return {"made_by": "python tests/server/range_pops_proof.py --windows", "core": os.environ.get("SOFTCORE", "") or "default",
            "late_share": LATE_SHARE, "soft_share": SOFT_SHARE, "sets": sets, "picks": _picks(sets)}


# ---------------------------------------------------------------------------
# The open stages: the search of simple random setups, and each toy alone
# ---------------------------------------------------------------------------
SEARCH_FILE = Path(__file__).with_name("range_open_search.json")
SEARCH_N = 300
SEARCH_SEED = 11
ALONE_N = 40
ALONE_SEED = 31
POSE_KEYS = ("spread", "curl", "brace", "air")
COURSE_TOYS = ("fan", "pad", "mattress", "spring")
BODY_TOYS = ("balloons", "rocket")
TOOL_NAMES = {"spread": "pose:spread", "curl": "pose:ball", "brace": "pose:brace", "air": "pose:balloon",
              **{k: "toy:" + k for k in (*COURSE_TOYS, *BODY_TOYS)}}
BODY_SHARE = 0.15  # the share of the setups with each toy for Boop


def tool_of(e: list[Any]) -> str:
    """The tool of an event: a pose or a toy, by its plain name."""
    return TOOL_NAMES[e[1] if e[0] in ("place", "pack") else ("rocket" if e[0] == "fire" else e[0])]


def tools_of(events: list[list[Any]]) -> tuple[str, ...]:
    return tuple(sorted({tool_of(e) for e in events}))


def build_stages() -> tuple[str, ...]:
    """The stages of the proof that take a build (server/toybox.py: their spots)."""
    return tuple(k for k in STAGES if tbx.build_rules(k, rf.LONG_COURSES[k])["slots"] > 0)


def search_setups(stage: str, n: int, seed: int) -> list[tuple[float, float, list[list[Any]]]]:
    """``n`` simple random setups of a stage: (pull, angle, events). The same seed gives the same
    setups. A build keeps the stage's rules: the spots, the cost of each toy, the places."""
    import random

    rng = random.Random(seed)
    rules = tbx.build_rules(stage, rf.LONG_COURSES[stage])
    band = STAGES[stage]["band"]
    out = []
    for _ in range(n):
        pull = round(rng.uniform(0.45, 1.0), 2)
        ang = round(rng.uniform(*band), 1)
        ev: list[list[Any]] = []
        for pose in rng.sample(POSE_KEYS, rng.choice((0, 1, 1, 2))):
            if pose in ("curl", "brace") and rng.random() < 0.5:
                ev.append([pose, True, "start"])
                t0 = 0.0
            else:
                t0 = round(rng.uniform(0.0, 1.2), 2)
                ev.append([pose, True, "t", t0])
            if rng.random() < 0.4:  # (he lets the key go later)
                ev.append([pose, False, "t", round(t0 + rng.uniform(0.3, 1.5), 2)])
        used = 0
        others: list[tuple[str, float]] = []
        for toy in rng.sample(COURSE_TOYS, rng.choice((0, 1, 1, 2))):
            if used + tbx.TOY_SPOTS[toy] > rules["slots"]:
                break
            for _try in range(30):
                x = round(rng.uniform(rules["x_min"], rules["x_max"]), 1)
                if tbx.fits(toy, x, rules, others):
                    others.append((toy, x))
                    ev.append(["place", toy, x])
                    used += tbx.TOY_SPOTS[toy]
                    break
        for toy in BODY_TOYS:
            if rng.random() < BODY_SHARE and used + tbx.TOY_SPOTS[toy] <= rules["slots"]:
                ev.append(["pack", toy])
                used += tbx.TOY_SPOTS[toy]
                if toy == "rocket":
                    ev.append(["fire", "t", round(rng.uniform(0.05, 1.5), 2)])
        out.append((pull, ang, ev))
    return out


def alone_setups(stage: str, n: int, seed: int) -> list[dict[str, Any]]:
    """``n`` random launches of a stage, each with one place for each course toy and one time for
    the rocket: {"pull", "ang", toy: events}. The same launch flies with no toy and with each toy."""
    import random

    rng = random.Random(seed)
    rules = tbx.build_rules(stage, rf.LONG_COURSES[stage])
    band = STAGES[stage]["band"]
    out = []
    for _ in range(n):
        row: dict[str, Any] = {"pull": round(rng.uniform(0.45, 1.0), 2), "ang": round(rng.uniform(*band), 1), "nothing": []}
        for toy in COURSE_TOYS:
            x = next(x for x in (round(rng.uniform(rules["x_min"], rules["x_max"]), 1) for _try in range(200)) if tbx.fits(toy, x, rules, []))
            row[toy] = [["place", toy, x]]
        row["balloons"] = [["pack", "balloons"]]
        row["rocket"] = [["pack", "rocket"], ["fire", "t", round(rng.uniform(0.05, 1.5), 2)]]
        out.append(row)
    return out


def _search_cell(a: tuple[str, float, float, list[list[Any]]]) -> dict[str, Any]:
    stage, pull, ang, events = a
    r = fly(stage, pull, ang, "search", events=events)
    return {"result": r["result"], "part": r["part"], "best_n": max(r["goals"].values()) if r["goals"] else 0}


def open_search(jobs: int) -> dict[str, Any]:
    """The search of each open stage and each toy alone. Returns the data of the search file."""
    import os
    from concurrent.futures import ProcessPoolExecutor

    stages: dict[str, Any] = {}
    alone: dict[str, Any] = {}
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for stage in OPEN_STAGES:
            sets = search_setups(stage, SEARCH_N, SEARCH_SEED)
            res = list(pool.map(_search_cell, [(stage, *s) for s in sets], chunksize=4))
            cur = [(pull, ang, list(ev)) for (pull, ang, ev), r in zip(sets, res) if r["result"] == "clear"]
            by_tools: dict[str, list[int]] = {}
            for (_pull, _ang, ev), r in zip(sets, res):
                t = by_tools.setdefault(" + ".join(tools_of(ev)) or "nothing", [0, 0, 0])
                t[0] += 1
                t[1] += r["result"] == "clear"
                t[2] += r["result"] in ("ko", "pop")
            # Make each clear small: a tool goes when the flight clears without it
            for tool in sorted(set(TOOL_NAMES.values())):
                idx = [i for i, c in enumerate(cur) if any(tool_of(e) == tool for e in c[2])]
                trial = [(stage, cur[i][0], cur[i][1], [e for e in cur[i][2] if tool_of(e) != tool]) for i in idx]
                for i, t, r in zip(idx, trial, pool.map(_search_cell, trial, chunksize=1)):
                    if r["result"] == "clear":
                        cur[i] = (t[1], t[2], t[3])
            planned = {" + ".join(tools_of(ev)) for ev in STAGES[stage]["ways"].values()}
            kinds: dict[str, Any] = {}
            for pull, ang, ev in cur:
                k = kinds.setdefault(" + ".join(tools_of(ev)) or "nothing", {"count": 0, "planned": False, "pull": pull, "ang": ang, "events": ev})
                k["count"] += 1
            for name, k in kinds.items():
                k["planned"] = name in planned
            stages[stage] = {"need_n": _need(stage), "size": list(rf.LONG_COURSES[stage]["size"]),
                             "spots": tbx.build_rules(stage, rf.LONG_COURSES[stage])["slots"],
                             "clears": len(cur), "hurt": sum(r["result"] in ("ko", "pop") for r in res),
                             "by_tools": {k: {"tries": v[0], "clears": v[1], "hurt": v[2]} for k, v in sorted(by_tools.items())},
                             "kinds": dict(sorted(kinds.items(), key=lambda kv: (-kv[1]["count"], kv[0])))}
        for stage in build_stages():
            rows = alone_setups(stage, ALONE_N, ALONE_SEED)
            cols = ("nothing", *COURSE_TOYS, *BODY_TOYS)
            res = list(pool.map(_search_cell, [(stage, r["pull"], r["ang"], r[c]) for r in rows for c in cols], chunksize=4))
            it = iter(res)
            tab = {c: {"clears": 0, "hurt": 0, "more": 0} for c in cols}
            for _r in rows:
                cells = {c: next(it) for c in cols}
                for c in cols:
                    tab[c]["clears"] += cells[c]["result"] == "clear"
                    tab[c]["hurt"] += cells[c]["result"] in ("ko", "pop")
                    # (a launch that the toy clears and the flight with no toy does not clear)
                    tab[c]["more"] += cells[c]["result"] == "clear" and cells["nothing"]["result"] != "clear"
            alone[stage] = tab
    return {"made_by": "python tests/server/range_pops_proof.py --search", "core": os.environ.get("SOFTCORE", "") or "default",
            "n": SEARCH_N, "seed": SEARCH_SEED, "alone_n": ALONE_N, "alone_seed": ALONE_SEED,
            "toy_spots": dict(tbx.TOY_SPOTS), "stages": stages, "alone": alone}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", action="store_true", help="measure each set and write the windows file")
    ap.add_argument("--search", action="store_true", help="search each open stage, fly each toy alone, and write the search file")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--stage", default=",".join(STAGES))
    ap.add_argument("--players", default="")
    ap.add_argument("--helmet", type=int, default=-1)
    ap.add_argument("--preset", type=int, default=1)
    args = ap.parse_args()
    if args.windows:
        data = windows(args.jobs)
        WINDOWS_FILE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        for name, st in data["sets"].items():
            print(f"{name:16s} of {st['n']:2d}: " + ", ".join(f"{p} {c} ({st['hurt'][p]} hurt)" for p, c in st["clears"].items()))
        print("picks:", json.dumps(data["picks"]))
        return 0
    if args.search:
        data = open_search(args.jobs)
        SEARCH_FILE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        for stage, st in data["stages"].items():
            print(f"{stage}: {st['clears']} clears of {data['n']} setups, {len(st['kinds'])} kinds")
            for name, k in st["kinds"].items():
                print(f"  {name:44s} {k['count']:3d}  {'planned' if k['planned'] else 'not planned'}")
        for stage, tab in data["alone"].items():
            print(f"{stage} alone, of {data['alone_n']}: " + ", ".join(f"{c} {v['clears']} (+{v['more']})" for c, v in tab.items()))
        return 0
    kit = {"helmet": args.helmet} if args.helmet >= 0 else None
    for stage in [x for x in args.stage.split(",") if x]:
        players = tuple(x for x in args.players.split(",") if x) or players_of(stage)
        table(stage, players, kit=kit, preset=args.preset)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
