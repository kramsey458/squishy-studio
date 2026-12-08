"""The toy box on the Range (server/toybox.py, docs/worklog/toybox.md).

Part 1, the Build step: the placing rules of a stage, the wire (place, move, take back), the build
that stays for Again, and the three first toys on a real run: a fan lifts Boop, a pad throws him up
and on (never back), a mattress catches him with a softer hit. The same build and the same pull
give the same run.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from server import range_flight as rf  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import toybox as tbx  # noqa: E402
from range_rig import StageRig  # noqa: E402

S4_KIT = {"cannon": 1, "sling": 1}


def _trace(r: StageRig, launcher: str, pull: float, ang: float, max_s: float = 12.0) -> tuple[dict[str, Any], list[tuple[float, float]]]:
    """One launch; the run record and the path of Boop's centre (rig x, y) at each tick."""
    rw = r.rw
    if rw.phase == "tally":
        r.again()
    a = math.radians(ang)
    r.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    ox, oy = rw.rig_origin()
    pts: list[tuple[float, float]] = []
    t = 0.0
    while rw.phase == "flight" and t < max_s:
        r.p.tick(1)
        t += 1.0 / 60.0
        pts.append((float(rw._com[0] - ox), float(rw._com[1] - oy)))
    return dict(rw.last_run or {}), pts


def _build(r: StageRig, stage: str, items: list[tuple[str, float]]) -> None:
    if r.rw.phase == "tally":
        r.again()
    for p in list(r.rw.toybox.pieces(stage)):
        assert r.p.command({"cmd": "toy_take", "id": p.tid})["ok"]
    for toy, x in items:
        res = r.p.command({"cmd": "toy_place", "toy": toy, "x": x})
        assert res["ok"], (toy, x, res)


# ---------------------------------------------------------------------------
# The rules (pure)
# ---------------------------------------------------------------------------


def test_rules_of_each_stage_keep_the_launcher_and_the_goals_free() -> None:
    for row in rl.LEVELS:
        rules = tbx.build_rules(row["key"], row)
        assert rules["slots"] >= 1
        assert rules["x_min"] >= 1.5  # no toy in the launcher
        lx = float(row["launch"][0])
        assert any(a <= lx <= b for a, b in rules["no_place"])
        for pc in row["pieces"]:
            if pc["kind"] not in ("barrier", "target"):
                continue
            a = float(pc["angle"])
            hl = 0.5 * float(pc["length"])
            low = float(pc["pos"][1]) - abs(math.sin(a)) * hl
            if low > tbx.FLOOR_REACH_M:
                continue
            x = float(pc["pos"][0])
            # No toy of any kind can stand on the goal's floor
            for toy in tbx.COURSE_TOYS:
                assert not tbx.fits(toy, x, rules, []), (row["key"], pc["key"], toy)
    # The endless Field takes no build: it builds its course as he flies
    assert tbx.build_rules("field", rf.LONG_COURSES["field"])["slots"] == 0


def test_fits_keeps_toys_apart_and_on_the_course() -> None:
    row = rl.LEVELS[0]
    rules = tbx.build_rules("s1", row)
    assert tbx.fits("fan", 4.0, rules, [])
    assert not tbx.fits("fan", 4.0, rules, [("pad", 4.5)])  # on top of another toy
    assert not tbx.fits("fan", 0.0, rules, [])  # in the launcher
    assert not tbx.fits("mattress", rules["x_max"], rules, [])  # past the end
    assert not tbx.fits("fan", float("nan"), rules, [])
    assert not tbx.fits("rocket_ship", 4.0, rules, [])


def test_a_toy_box_counts_each_toy_on_each_stage() -> None:
    box = tbx.ToyBox()
    rules = {"slots": 5, "no_place": [[-3.0, 1.6]], "x_min": 1.6, "x_max": 40.0}
    a = box.place("s1", "fan", 3.0, rules)
    b = box.place("s1", "fan", 7.0, rules)
    assert a and b
    assert box.place("s1", "fan", 11.0, rules) is None  # two owned
    assert box.left("s1", "fan") == 0
    assert box.left("s2", "fan") == 2  # each stage has its own build
    assert box.move("s1", a.tid, 4.0, rules) is not None
    assert box.move("s1", a.tid, 7.0, rules) is None  # onto the other fan
    assert box.take("s1", b.tid) and not box.take("s1", b.tid)
    assert [p.toy for p in box.pieces("s1")] == ["fan"]
    two = {"slots": 1, "no_place": [], "x_min": 1.6, "x_max": 40.0}
    assert box.place("s3", "pad", 3.0, two) and box.place("s3", "pad", 8.0, two) is None  # one spot


# ---------------------------------------------------------------------------
# The wire and the stage
# ---------------------------------------------------------------------------


def test_the_wire_places_moves_and_takes_back_and_the_build_stays_for_again() -> None:
    r = StageRig()
    r.stage(0, {})
    h = r.rw.hello()
    assert h["toybox"]["order"][:3] == ["fan", "pad", "mattress"]
    sc = r.rw.scene()["toybox"]
    assert sc["stage"] == "s1" and sc["slots"] == 2 and sc["pieces"] == []
    n0 = len(r.rw.pieces.space.pieces)
    res = r.p.command({"cmd": "toy_place", "toy": "pad", "x": 5.0})
    assert res["ok"]
    tid = res["result"]["piece"]["id"]
    assert len(r.rw.pieces.space.pieces) == n0 + 1  # the pad is a piece of the stage's space
    assert not r.p.command({"cmd": "toy_place", "toy": "fan", "x": 8.0})["ok"]  # the door
    assert r.p.command({"cmd": "toy_place", "toy": "fan", "x": 3.0})["ok"] is False  # on the pad
    assert r.p.command({"cmd": "toy_move", "id": tid, "x": 6.0})["ok"]
    assert r.p.command({"cmd": "toy_place", "toy": "fan", "x": 3.0})["ok"]
    assert sum(1 for o in r.rw.objects.values() if o.kind == "fan") == 1
    assert not r.p.command({"cmd": "toy_place", "toy": "mattress", "x": 10.5})["ok"]  # two spots, both used
    r.launch("sling", 0.5, 20.0)
    assert not r.p.command({"cmd": "toy_move", "id": tid, "x": 5.0})["ok"]  # no change after the launch
    r.again()
    sc = r.rw.scene()["toybox"]
    assert sorted(p["toy"] for p in sc["pieces"]) == ["fan", "pad"]
    assert len(r.rw.pieces.space.pieces) == n0 + 1 and sum(1 for o in r.rw.objects.values() if o.kind == "fan") == 1
    # Another stage has its own build; the build of stage 1 comes back with stage 1
    r.stage(3, S4_KIT)
    assert r.rw.scene()["toybox"]["pieces"] == []
    assert not any(o.kind == "fan" for o in r.rw.objects.values())
    r.stage(0, {})
    assert len(r.rw.scene()["toybox"]["pieces"]) == 2
    assert r.p.command({"cmd": "toy_take", "id": tid})["ok"]
    assert len(r.rw.pieces.space.pieces) == n0


def test_the_fan_lifts_the_pad_throws_on_and_the_mattress_catches_softly() -> None:
    r = StageRig()
    r.stage(3, S4_KIT)
    # A soft lob that lands at about 6.5 m, short of the bricks at 12 m
    _build(r, "s4", [])
    bare, p0 = _trace(r, "sling", 0.35, 40.0)
    top0 = max(y for _, y in p0)
    assert bare["result"] == "weak"
    # The fan under the way down: he rises again and goes on to the wall
    _build(r, "s4", [("fan", 5.5)])
    fan, p1 = _trace(r, "sling", 0.35, 40.0)
    assert max(y for x, y in p1 if x > 5.0) > top0 + 1.0
    assert max(x for x, _ in p1) > 10.5
    # The pad at the landing throws him up and on, never back to the launcher
    _build(r, "s4", [("pad", 6.3)])
    pad, p2 = _trace(r, "sling", 0.35, 40.0)
    k = next(i for i, (x, _) in enumerate(p2) if x > 5.5)
    assert max(x for x, _ in p2) > 10.5
    assert min(x for x, _ in p2[k:]) > 4.5
    # The mattress at the landing: he stays on it, and the landing loads his body less
    _build(r, "s4", [("mattress", 6.5)])
    mat, p3 = _trace(r, "sling", 0.35, 40.0)
    assert abs(p3[-1][0] - 6.5) < 1.3
    legs = lambda run: max(run["crush_share"].get("leg_l", 0.0), run["crush_share"].get("leg_r", 0.0))  # noqa: E731
    assert legs(mat) < legs(bare)


def test_the_same_build_and_the_same_pull_give_the_same_run() -> None:
    runs = []
    for _ in range(2):
        r = StageRig()
        r.stage(3, S4_KIT)
        _build(r, "s4", [("fan", 5.5), ("pad", 9.0)])
        run, path = _trace(r, "sling", 0.4, 35.0)
        runs.append((run.get("result"), run.get("measures"), path))
    assert runs[0] == runs[1]


def test_toy_commands_are_known_to_the_core() -> None:
    from server.core import _NORMAL_COMMANDS

    assert tbx.TOY_COMMANDS <= _NORMAL_COMMANDS


@pytest.mark.parametrize("toy", ["fan", "pad", "mattress"])
def test_each_course_toy_builds_rows_or_objects(toy: str) -> None:
    rows, objs = tbx.range_rows(toy, 5.0, 9)
    assert rows or objs
    for row in rows:
        assert row["key"] == "toy_9" and row["params"]["toy"] == toy
