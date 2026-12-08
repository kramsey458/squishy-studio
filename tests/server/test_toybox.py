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


# ---------------------------------------------------------------------------
# Part 2: the same toys in the play room (server/room_build.py)
# ---------------------------------------------------------------------------


def _room(width: float = 2.4, height: float = 1.5) -> Any:
    from test_room_build import _backend, _Run

    r = _Run(_backend())
    if (width, height) != (2.4, 1.5):
        r.cmd("set_room", width=width, height=height)
    return r


def _room_com(r: Any) -> tuple[float, float]:
    from test_room_build import _com

    c = _com(r.tb)
    return float(c[0]), float(c[1])


def test_the_room_takes_up_to_the_owned_count_of_each_toy() -> None:
    r = _room(4.8, 1.5)
    owned = r.tb._range.toybox.owned
    assert r.tb._build.room_json(r.tb)["toys"]["owned"] == owned, "one inventory: the room reads the Range's counts"
    ids = [r.cmd("place_piece", toy="fan", pos=[x, 0.9])["id"] for x in (-1.5, 1.5)[: owned["fan"]]]
    out = r.try_cmd("place_piece", toy="fan", pos=[0.0, 0.0])
    assert not out.ok and out.result == {"reason": "no_toys"}, "no third fan"
    assert r.tb._build.room_json(r.tb)["toys"]["used"] == {"fan": 2}
    r.cmd("remove_piece", id=ids[0])
    r.cmd("place_piece", toy="fan", pos=[0.0, 0.0])  # taken back: it is in the box again
    assert not r.try_cmd("place_piece", toy="rocket", pos=[0.0, 0.0]).ok
    # The room's toys do not use up the stage's: the count is the limit in each place
    assert r.tb._range.toybox.left("s1", "fan") == owned["fan"]


def test_a_room_toy_stands_on_the_floor_and_a_pad_faces_the_room() -> None:
    r = _room(4.8, 1.5)
    floor = float(r.tb._room_min[1])
    fid = r.cmd("place_piece", toy="fan", pos=[-1.0, 1.2])["id"]
    pid = r.cmd("place_piece", toy="pad", pos=[-1.4, 0.8])["id"]
    mid = r.cmd("place_piece", toy="mattress", pos=[1.2, 0.5])["id"]
    sp = r.tb._build.space.pieces
    assert sp[fid].kind == "fan" and sp[fid].y == pytest.approx(floor) and sp[fid].angle == 0.0
    assert sp[mid].kind == "foam" and sp[mid].y == pytest.approx(floor)
    assert sp[pid].kind == "pad" and sp[pid].nx > 0.4, "a pad on the left throws to the right"
    assert min(sp[pid].y0, sp[pid].y1) >= floor - 0.02, "the pad's low end is on the floor"
    r.cmd("move_piece", id=pid, pos=[1.8, 1.0])
    assert sp[pid].nx < -0.4 and sp[pid].x == pytest.approx(1.8), "moved to the right, it turns to the room"
    assert sp[pid].params["toy"] == "pad", "a moved toy stays a toy"
    # A toy keeps inside the room
    r.cmd("move_piece", id=mid, pos=[30.0, 0.0])
    assert sp[mid].x + 0.5 * sp[mid].length <= float(r.tb._room_max[0])


def test_a_saved_room_build_restores_its_toys_up_to_the_count() -> None:
    r = _room(4.8, 1.5)
    r.cmd("place_piece", toy="pad", pos=[-1.0, 0.0])
    r.cmd("place_piece", kind="plank", pos=[0.0, 0.8], angle=0.0, length=0.6)
    saved = r.tb._build.pieces_json()
    extra = dict(saved[0], pos=[1.0, 0.0])
    r2 = _room()
    res = r2.cmd("restore_build", room={"width": 4.8, "height": 1.5}, pieces=[*saved, extra, dict(extra, pos=[1.5, 0.0])])
    assert res["placed"] == 4 - 1, "the third pad is over the count"
    assert r2.tb._build.room_json(r2.tb)["toys"]["used"] == {"pad": 2}


def test_the_room_fan_floats_boop_the_pad_throws_him_into_the_room_the_mattress_catches_him() -> None:
    # The fan: Boop floats over it, about 1 m up, and stays over it
    r = _room(2.4, 3.0)
    r.cmd("place_piece", toy="fan", pos=[0.0, 0.0])
    r.place_boop(0.0, 0.5)
    ys, xs = [], []
    for _ in range(240):
        r.step()
        x, y = _room_com(r)
        ys.append(y)
        xs.append(x)
    assert min(ys[60:]) > 0.6 and sum(ys[60:]) / len(ys[60:]) > 1.0, "the fan keeps him in the air"
    assert max(abs(x) for x in xs) < 0.3, "the jet keeps him over the fan"

    # The pad: dropped on a pad at the left, he flies up and to the right
    r = _room(4.8, 3.0)
    r.cmd("place_piece", toy="pad", pos=[-0.6, 0.0])
    r.place_boop(-0.6, 1.0)
    pts = []
    for _ in range(120):
        r.step()
        pts.append(_room_com(r))
    assert max(y for _x, y in pts) > 1.3, "the pad throws him up"
    assert max(x for x, _y in pts) > 1.0, "and into the room"

    # The mattress: a hard drop squashes him flat on the floor, the mattress keeps him round
    lows = {}
    for mat in (False, True):
        r = _room(2.4, 4.5)
        if mat:
            r.cmd("place_piece", toy="mattress", pos=[0.0, 0.0])
        r.place_boop(0.0, 2.8, vel=(0.0, -6.0, 0.0))
        low = 9.0
        for _ in range(90):
            r.step()
            low = min(low, _room_com(r)[1])
        lows[mat] = low
    assert lows[False] < 0.12 and lows[True] > 0.2, lows


# ---------------------------------------------------------------------------
# Part 3: the spring, the balloons and the rocket, on the Range and in the room
# ---------------------------------------------------------------------------


def test_part_3_toys_are_in_the_box_with_a_use_and_a_place() -> None:
    hello = tbx.hello_json()
    assert hello["order"][-3:] == ["spring", "balloons", "rocket"]
    assert hello["toys"]["spring"]["where"] == "course"
    assert hello["toys"]["balloons"]["where"] == hello["toys"]["rocket"]["where"] == "body"
    rows, _objs = tbx.range_rows("spring", 5.0, 4)
    assert rows and rows[0]["kind"] == "pad" and rows[0]["params"]["kick"] == pytest.approx(tbx.SPRING_KICK_MPS)


def test_the_room_spring_kicks_him_straight_up_higher_than_a_pad() -> None:
    peaks = {}
    for toy in ("pad", "spring"):
        r = _room(4.8, 4.5)
        r.cmd("place_piece", toy=toy, pos=[0.0, 0.0])
        r.place_boop(0.0, 1.0)
        pts = []
        for _ in range(150):
            r.step()
            pts.append(_room_com(r))
        peaks[toy] = (max(y for _x, y in pts), max(abs(x) for x, _y in pts))
    assert peaks["spring"][0] > 2.2 and peaks["spring"][0] > peaks["pad"][0], peaks
    assert peaks["spring"][1] < 0.6, "the spring kicks straight up"


def test_the_room_balloons_lift_him_then_pop_and_he_falls() -> None:
    r = _room(2.4, 4.5)
    r.place_boop(0.0, 0.3)
    r.step(30)
    res = r.cmd("toy_pack", toy="balloons", on=True)
    assert res["body"]["balloons"] == "lift"
    ys = []
    for _ in range(int(tbx.BALLOON_SECS * 60) + 120):
        r.step()
        ys.append(_room_com(r)[1])
    top = int(tbx.BALLOON_SECS * 60) - 1
    assert ys[top] > 2.5, "the bundle lifts him up"
    assert ys[-1] < 0.6, "it pops, and he falls"
    assert r.tb._range.body_toys.popped == 1 and not r.tb._range.body_toys.active


def test_the_room_rocket_fires_once_for_each_strap() -> None:
    r = _room(4.8, 4.5)
    r.place_boop(0.0, 0.3)
    r.step(30)
    assert not r.cmd("toy_fire")["fired"], "no rocket on him"
    r.cmd("toy_pack", toy="rocket", on=True)
    y0 = _room_com(r)[1]
    assert r.cmd("toy_fire")["fired"]
    assert not r.cmd("toy_fire")["fired"], "one burn for each strap"
    top = y0
    for _ in range(90):
        r.step()
        top = max(top, _room_com(r)[1])
    assert top > y0 + 1.5, "the burn throws him up along his body"


def test_on_the_range_the_rocket_clears_the_bricks_only_with_a_good_time() -> None:
    r = StageRig()
    r.stage(3, S4_KIT)
    _build(r, "s4", [])
    assert r.p.command({"cmd": "toy_pack", "toy": "rocket", "on": True})["ok"]
    out = {}
    for fire_t in (None, 0.3, 0.8):
        rw = r.rw
        if rw.phase == "tally":
            r.again()
        a = math.radians(40.0)
        r.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": 0.35, "launcher": "sling"})
        t = 0.0
        while rw.phase == "flight" and t < 12.0:
            if fire_t is not None and abs(t - fire_t) < 0.5 / 60.0:
                assert r.p.command({"cmd": "toy_fire"})["result"]["fired"]
            r.p.tick(1)
            t += 1.0 / 60.0
        out[fire_t] = (rw.last_run or {}).get("result")
    assert out[None] == "weak" and out[0.3] == "weak", out
    assert out[0.8] == "clear", out


# ---------------------------------------------------------------------------
# Part 4: the Skylight, a stage that needs a build (tests/server/toybox_skylight_proof.py: the grid)
# ---------------------------------------------------------------------------


def _skylight(items: list[tuple[str, float]]) -> StageRig:
    r = StageRig()
    assert r.p.command({"cmd": "range_level", "course": "skylight", "launcher": "sling"})["ok"]
    r.p.wait(0.1)
    for toy, x in items:
        assert r.p.command({"cmd": "toy_place", "toy": toy, "x": x})["ok"], (toy, x)
    return r


def _skylight_shot(r: StageRig, pull: float, ang: float) -> tuple[dict[str, Any], float]:
    run, _pts = _trace(r, "sling", pull, ang, max_s=30.0)
    sky = [g for g in run.get("goals") or [] if g.get("key") == "skylight"]
    return run, float(sky[0]["force_n"]) if sky else 0.0


def test_the_skylight_takes_a_build_and_toys_may_stand_under_its_roof() -> None:
    rules = tbx.build_rules("skylight", rf.LONG_COURSES["skylight"])
    assert rules["slots"] == 2
    assert tbx.fits("spring", 6.0, rules, []) and tbx.fits("spring", 12.5, rules, [])
    assert "skylight" in rf.COURSE_ORDER


def test_the_skylight_needs_a_build() -> None:
    r = _skylight([])
    run, force = _skylight_shot(r, 0.8, 25.0)
    assert run["result"] == "weak" and force == 0.0, "no pull alone reaches the skylight"
    r = _skylight([("spring", 12.5)])
    for pull, ang in ((0.7, 15.0), (0.6, 25.0)):
        run, force = _skylight_shot(r, pull, ang)
        assert run["result"] == "clear" and force >= rf.SKYLIGHT_NEED_N, (pull, ang, run["result"], force)


def test_a_range_spring_fires_once_in_a_run() -> None:
    # A spring under the roof: one kick into the concrete, then a plain plate (no throw up and down
    # between them until the run's time runs out)
    r = _skylight([("spring", 6.0)])
    run, pts = _trace(r, "sling", 0.5, 15.0, max_s=30.0)
    assert r.rw.phase == "tally" and len(pts) < 6 * 60, "the run ends soon"
    tid = r.rw.toybox.pieces("skylight")[0].tid
    assert r.rw.scene()["toybox"]["spent"] == [tid]
    r.again()
    assert r.rw.scene()["toybox"]["spent"] == [], "Again: it is ready to throw again"
