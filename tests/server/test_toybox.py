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


CLEAR_OF_LAUNCH_S = 0.25  # the landing's load counts from his first touch this long after the launcher let him go


def _trace(r: StageRig, launcher: str, pull: float, ang: float, max_s: float = 12.0) -> tuple[dict[str, Any], list[tuple[float, float]]]:
    """One launch; the run record and the path of Boop's centre (rig x, y) at each tick. The record
    gets "legs_after": the peak share of his legs' crush limit from his landing (his first touch
    after the launch's own load and the whip of his limbs in the air)."""
    rw = r.rw
    if rw.phase == "tally":
        r.again()
    a = math.radians(ang)
    r.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    ox, oy = rw.rig_origin()
    pts: list[tuple[float, float]] = []
    legs_after = 0.0
    landed = False
    legs = [rl.PARTS.index("leg_l"), rl.PARTS.index("leg_r")]
    t = 0.0
    while rw.phase == "flight" and t < max_s:
        r.p.tick(1)
        t += 1.0 / 60.0
        pts.append((float(rw._com[0] - ox), float(rw._com[1] - oy)))
        run = rw.run
        if run is not None and run.launch_end_s >= 0.0 and run.time_s - run.launch_end_s >= CLEAR_OF_LAUNCH_S:
            landed = landed or bool(rw._touch_prev)
        if landed:
            share = rw.part_crush / rw.limits()
            legs_after = max(legs_after, float(share[legs].max()))
    return {**(rw.last_run or {}), "legs_after": legs_after}, pts


def _own(rw: Any, **levels: int) -> None:
    """The player's Toys shelves at these levels (as a buy does: the save, then the counts)."""
    rw.wallet.progress.toys.update(levels)
    rw._sync_toys()  # the toys only: a test's kit (range_kit) stays


# Two of each course toy and the body toys: the counts of the toy box before the Toys shelf
TWO_EACH = {"fan": 1, "pad": 1, "mattress": 1, "spring": 1, "balloons": 1, "rocket": 1}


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
    box.set_owned(tbx.owned_counts(TWO_EACH))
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
    # The fan under the way down: he rises again and goes on to the wall. Body 2 (2026-12-09): the fan
    # at 5.5 m lifts him 0.6 m over the top of the bare lob, at 5.0 m 1.5 m (Body 1 at 5.5 m: 2.0 m)
    _build(r, "s4", [("fan", 5.0)])
    fan, p1 = _trace(r, "sling", 0.35, 40.0)
    assert max(y for x, y in p1 if x > 5.0) > top0 + 1.0
    assert max(x for x, _ in p1) > 10.5
    # The pad at the landing throws him up and on, never back to the launcher
    _build(r, "s4", [("pad", 6.3)])
    pad, p2 = _trace(r, "sling", 0.35, 40.0)
    k = next(i for i, (x, _) in enumerate(p2) if x > 5.5)
    assert max(x for x, _ in p2) > 10.5
    assert min(x for x, _ in p2[k:]) > 4.5
    # The mattress at the landing: he stays on it, and the landing loads his body less. The load of the
    # landing alone: on Body 2 the sling's own push loads his legs more than this landing (0.166 of
    # the limit), so the peak of the whole run is the same with and with no mattress (2026-12-09)
    _build(r, "s4", [("mattress", 6.5)])
    mat, p3 = _trace(r, "sling", 0.35, 40.0)
    assert abs(p3[-1][0] - 6.5) < 1.3
    assert mat["legs_after"] < bare["legs_after"], (mat["legs_after"], bare["legs_after"])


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
    _own(r.tb._range, **TWO_EACH)
    if (width, height) != (2.4, 1.5):
        r.cmd("set_room", width=width, height=height)
    return r


def _room_com(r: Any) -> tuple[float, float]:
    from test_room_build import _com

    c = _com(r.tb)
    return float(c[0]), float(c[1])


def test_the_room_has_no_count_for_a_toy_that_the_player_owns() -> None:
    # Decided 2026-12-08 (docs/worklog/toybox.md): a toy that the player owns goes in the room
    # as many times as the player likes. Only MAX_PIECES limits it. The Range keeps its count.
    r = _room(4.8, 1.5)
    owned = r.tb._range.toybox.owned
    assert r.tb._build.room_json(r.tb)["toys"]["owned"] == owned, "one inventory: the room reads the Range's counts"
    n = owned["fan"] + 3
    ids = [r.cmd("place_piece", toy="fan", pos=[-1.8 + 0.6 * i, 0.9])["id"] for i in range(n)]
    assert r.tb._build.room_json(r.tb)["toys"]["used"] == {"fan": n}, "more fans than the count"
    r.cmd("remove_piece", id=ids[0])
    # The room's toys do not use up the stage's
    assert r.tb._range.toybox.left("s1", "fan") == owned["fan"]
    # A toy that the player does not own stays out of the room
    _own(r.tb._range, rocket=0)
    assert r.tb._range.toybox.owned.get("rocket", 0) == 0
    out = r.try_cmd("place_piece", toy="rocket", pos=[0.0, 0.0])
    assert not out.ok and out.result == {"reason": "no_toys"}
    assert not r.try_cmd("place_piece", toy="anvil", pos=[0.0, 0.0]).ok


def test_a_room_fan_and_pad_take_the_size_and_the_strength_and_the_fan_aims() -> None:
    from server import toybox as tbx

    r = _room(4.8, 1.5)
    floor = float(r.tb._room_min[1])
    sp = r.tb._build.space.pieces
    fid = r.cmd("place_piece", toy="fan", pos=[-1.0, 0.0], size=2.0, power=0.9, angle=0.4)["id"]
    f = sp[fid]
    assert (f.size, f.power, f.angle) == (2.0, 0.9, pytest.approx(0.4)) and f.y == pytest.approx(floor)
    # The arrow aims the fan up to 60 degrees from straight up, no lower
    r.cmd("move_piece", id=fid, angle=3.0)
    assert sp[fid].angle == pytest.approx(tbx.ROOM_FAN_TILT_RAD, abs=1e-4) and sp[fid].size == 2.0, "a move keeps the size"
    assert sp[fid].params["toy"] == "fan"
    # The size of a pad scales the whole toy; its arrow sets the kick
    p1 = sp[r.cmd("place_piece", toy="pad", pos=[1.0, 0.0])["id"]]
    p2 = sp[r.cmd("place_piece", toy="pad", pos=[1.8, 0.0], size=2.0, power=3.0)["id"]]
    assert p2.length == pytest.approx(2.0 * p1.length, rel=1e-3) and p2.power == 3.0
    assert min(p2.y0, p2.y1) >= floor - 0.02, "a big pad also stands on the floor"
    # The room's limits hold, and a bad number is refused
    big = sp[r.cmd("place_piece", toy="fan", pos=[0.5, 0.0], size=99.0, power=1e6)["id"]]
    assert big.power <= 150.0 and 2.0 * tbx.room_half_x("fan", big.size) <= 4.8, "a big fan stops at the walls"
    assert not r.try_cmd("place_piece", toy="fan", pos=[0.0, 0.0], size=-1.0).ok
    # The spring and the mattress have no tune: the numbers do not change them
    m = sp[r.cmd("place_piece", toy="mattress", pos=[-2.0, 0.0], size=5.0)["id"]]
    m0 = sp[r.cmd("place_piece", toy="mattress", pos=[2.0, 0.0])["id"]]
    assert m.length == pytest.approx(m0.length)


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


def test_a_saved_room_build_restores_all_its_toys_with_their_tune() -> None:
    r = _room(4.8, 1.5)
    r.cmd("place_piece", toy="pad", pos=[-1.0, 0.0], size=1.5, power=2.5)
    r.cmd("place_piece", toy="fan", pos=[0.5, 0.0], angle=-0.3, size=1.8)
    r.cmd("place_piece", kind="plank", pos=[0.0, 0.8], angle=0.0, length=0.6)
    saved = r.tb._build.pieces_json()
    extra = dict(saved[0], pos=[1.0, 0.0])
    r2 = _room()
    res = r2.cmd("restore_build", room={"width": 4.8, "height": 1.5}, pieces=[*saved, extra, dict(extra, pos=[1.5, 0.0])])
    assert res["placed"] == 5, "no count in the room: each pad comes back"
    assert r2.tb._build.room_json(r2.tb)["toys"]["used"] == {"pad": 3, "fan": 1}
    by_toy = {pc.params["toy"]: pc for pc in r2.tb._build.space.pieces.values() if pc.params and "toy" in pc.params}
    assert (by_toy["pad"].size, by_toy["pad"].power) == (1.5, 2.5)
    assert by_toy["fan"].angle == pytest.approx(-0.3) and by_toy["fan"].size == 1.8
    # A toy that the player does not own now stays out
    r3 = _room()
    _own(r3.tb._range, pad=0)
    if r3.tb._range.toybox.owned.get("pad", 0) == 0:
        res3 = r3.cmd("restore_build", room={"width": 4.8, "height": 1.5}, pieces=saved)
        assert res3["placed"] == 2


def test_a_builder_fan_and_pad_of_an_old_save_load_as_they_were() -> None:
    # The room of before had a fan and a pad in PIECES (no toy name). They load with no loss.
    r = _room(4.8, 1.5)
    old = [
        {"kind": "fan", "pos": [-1.0, 0.4], "angle": 0.7, "length": 0.3, "size": 2.0, "power": 3.0},
        {"kind": "pad", "pos": [1.0, 0.3], "angle": -0.2, "length": 0.4, "size": 1.2, "power": 2.0},
    ]
    res = r.cmd("restore_build", room={"width": 4.8, "height": 1.5}, pieces=old)
    assert res["placed"] == 2
    got = {pc.kind: pc for pc in r.tb._build.space.pieces.values()}
    for item in old:
        pc = got[item["kind"]]
        assert not (pc.params or {}).get("toy"), "it stays a builder piece"
        assert (pc.x, pc.y) == (pytest.approx(item["pos"][0]), pytest.approx(item["pos"][1]))
        assert pc.angle == pytest.approx(item["angle"])
        assert (pc.size, pc.power) == (item["size"], item["power"])
    assert r.tb._build.room_json(r.tb)["toys"]["used"] == {}
    # Its handles still move it, and a save of it loads again the same
    again = r.tb._build.pieces_json()
    r2 = _room(4.8, 1.5)
    assert r2.cmd("restore_build", room={"width": 4.8, "height": 1.5}, pieces=again)["placed"] == 2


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


def test_the_rooms_pieces_stay_in_the_room_when_the_range_is_on() -> None:
    # The play-through of 2026-12-08: a fan and a pad of the room stood beside the Range's launcher,
    # with the fan's air on. On the Range the room's pieces do not act (and the page does not show them).
    r = _room(2.4, 3.0)
    r.cmd("place_piece", toy="fan", pos=[0.0, 0.0])
    r.cmd("place_piece", kind="plank", pos=[0.6, 0.8], angle=0.0, length=0.6)
    sp = r.tb._build.space
    calls = {"air": 0, "hit": 0}
    air, hit = sp.air_body, sp.collide_body

    def _air(*a: Any, **k: Any) -> Any:
        calls["air"] += 1
        return air(*a, **k)

    def _hit(*a: Any, **k: Any) -> Any:
        calls["hit"] += 1
        return hit(*a, **k)

    sp.air_body, sp.collide_body = _air, _hit
    for _ in range(5):
        r.step()
    assert calls["air"] > 0 and calls["hit"] > 0, "in the room the pieces act"
    r.cmd("range", on=True)
    calls.update(air=0, hit=0)
    for _ in range(20):
        r.step()
    assert calls == {"air": 0, "hit": 0}, "on the Range the room's pieces do not act"
    assert len(r.tb._build.pieces_json()) == 2, "and the room keeps them"
    r.cmd("range", on=False)
    for _ in range(5):
        r.step()
    assert calls["air"] > 0 and calls["hit"] > 0, "back in the room they act again"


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
    # The Hard Hat (stage 4's own kit has it): since the hurt window (docs/worklog/opus-hurt-window.md)
    # a bare head that breaks the bricks is knocked out
    r.stage(3, {**S4_KIT, "helmet": 1})
    _own(r.rw, rocket=1)
    _build(r, "s4", [])
    assert r.p.command({"cmd": "toy_pack", "toy": "rocket", "on": True})["ok"]
    out = {}
    # The good time: 0.8 s for Body 1, 0.6 s for Body 2 (2026-12-09; 0.5 s knocks his head on the
    # bricks, 0.7 s and later is weak)
    for fire_t in (None, 0.3, 0.6, 0.8):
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
    assert out[None] == "weak" and out[0.3] == "weak" and out[0.8] == "weak", out
    assert out[0.6] == "clear", out


# ---------------------------------------------------------------------------
# Part 4: the Greenhouse, a stage that needs a build (tests/server/toybox_greenhouse_proof.py: the grid)
# ---------------------------------------------------------------------------


# The kit that the Greenhouse was built for: its tests["kit"] with the plain Sling and the free cannon
GREENHOUSE_KIT = {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0}


def _greenhouse(items: list[tuple[str, float]]) -> StageRig:
    r = StageRig()
    r.p.command({"cmd": "range_kit", **GREENHOUSE_KIT, "open": 6})
    assert r.p.command({"cmd": "range_level", "course": "greenhouse", "launcher": "sling"})["ok"]
    r.p.wait(0.1)
    for toy, x in items:
        assert r.p.command({"cmd": "toy_place", "toy": toy, "x": x})["ok"], (toy, x)
    return r


def _greenhouse_shot(r: StageRig, pull: float, ang: float) -> tuple[dict[str, Any], float]:
    run, _pts = _trace(r, "sling", pull, ang, max_s=30.0)
    sky = [g for g in run.get("goals") or [] if g.get("key") == "glass"]
    return run, float(sky[0]["force_n"]) if sky else 0.0


def test_the_greenhouse_takes_a_build_and_toys_may_stand_under_its_roof() -> None:
    rules = tbx.build_rules("greenhouse", rf.LONG_COURSES["greenhouse"])
    assert rules["slots"] == 2
    assert tbx.fits("spring", 6.0, rules, []) and tbx.fits("spring", 12.5, rules, [])
    assert "greenhouse" in rf.COURSE_ORDER


def test_the_greenhouse_needs_a_build() -> None:
    r = _greenhouse([])
    run, force = _greenhouse_shot(r, 0.8, 25.0)
    assert run["result"] == "weak" and force == 0.0, "no pull alone reaches the glass"
    r = _greenhouse([("spring", 12.5)])
    # Body 2 (2026-12-09): 0.7 at 15 to 25 deg clears (Body 1: 0.7 at 15, 0.6 at 25). Body 2 with no
    # ring-out split: 0.8 at 15 and 20 deg clears with the core and with NumPy (1150 N); a weaker
    # shot clears with one path and not with the other (the glass needs 1100 N, the hits give 1104
    # to 1156 N)
    for pull, ang in ((0.8, 15.0), (0.8, 20.0)):
        run, force = _greenhouse_shot(r, pull, ang)
        assert run["result"] == "clear" and force >= rf.GREENHOUSE_NEED_N, (pull, ang, run["result"], force)


def test_a_range_spring_fires_once_in_a_run() -> None:
    # A spring under the roof: one kick into the concrete, then a plain plate (no throw up and down
    # between them until the run's time runs out)
    r = _greenhouse([("spring", 6.0)])
    run, pts = _trace(r, "sling", 0.5, 15.0, max_s=30.0)
    assert r.rw.phase == "tally" and len(pts) < 6 * 60, "the run ends soon"
    tid = r.rw.toybox.pieces("greenhouse")[0].tid
    assert r.rw.scene()["toybox"]["spent"] == [tid]
    r.again()
    assert r.rw.scene()["toybox"]["spent"] == [], "Again: it is ready to throw again"


def test_the_greenhouse_is_a_stage_of_the_economy() -> None:
    # The player's own kit and a stage's pay; it opens with the clear of stage 3 (the Field with stage 2)
    row = rf.LONG_COURSES["greenhouse"]
    assert row["free_kit"] is False and row["no_pay"] is False and row["opens_after"] == 3
    assert row["pay"]["first"] > 0 and row["pay"]["rate"] > 0
    assert rf.LONG_COURSES["field"]["opens_after"] != row["opens_after"], "each clear names one new course"
    from server import range_progress as rp
    from server import range_levels as rl

    p = rp.RangeProgress()
    for lv in rl.LEVELS[:2]:
        p.cleared[lv["key"]] = 1
    assert not p.course_open("greenhouse")
    p.cleared[rl.LEVELS[2]["key"]] = 1
    assert p.course_open("greenhouse")
    # Its clear pays the first prize once, and it does not count as a stage of the six
    pay = p.settle({"level": "greenhouse", "result": "clear", "share": 1.0, "launcher": "sling", "measures": {"distance_m": 14.0}})
    assert any(x.kind == "first" for x in pay.lines) and p.walls == 3
    # The free set has a spring: the stage needs no buy
    assert p.toy_counts()["spring"] >= 1


# ---------------------------------------------------------------------------
# The Toys shelf of the Shop (the merge with the progression)
# ---------------------------------------------------------------------------


def test_the_free_set_is_one_of_each_course_toy_and_the_body_toys_are_bought() -> None:
    from server import range_progress as rp

    counts = rp.RangeProgress().toy_counts()
    assert counts == {"fan": 1, "pad": 1, "mattress": 1, "spring": 1, "balloons": 0, "rocket": 0}
    rows = {r["key"]: r for r in tbx.shelf_rows({})}
    assert [r["key"] for r in tbx.shelf_rows({})] == list(tbx.TOY_ORDER)
    assert rows["fan"]["tier"] == "1 fan" and rows["fan"]["price"] == 60.0 and rows["fan"]["kind"] == "toy"
    assert rows["rocket"]["value"] == 0.0 and rows["rocket"]["tiers"][1]["name"] == "Rocket"
    for key, steps in tbx.TOY_TIERS.items():
        counts_up = [n for n, _p, _s in steps]
        prices = [p for _n, p, _s in steps[1:]]
        assert counts_up == sorted(set(counts_up)), key
        assert prices == sorted(prices) and all(p > 0 for p in prices), key
    from server.range_progress import KIT

    assert not set(tbx.TOYS) & set(KIT), "a toy key is never a kit key (one buy command for both)"


def test_a_toy_buy_adds_one_to_the_box_and_the_save_keeps_it() -> None:
    from server.range_wallet import RangeWallet

    w = RangeWallet()
    ok, err, _res = w.buy("fan")
    assert not ok and err == "funds"
    w.cents = 10_000
    ok, _err, res = w.buy("fan")
    assert ok and res["level"] == 1 and w.cents == 10_000 - 6_000
    assert w.progress.toy_counts()["fan"] == 2
    w2 = RangeWallet()
    assert w2.restore(w.to_json())
    assert w2.progress.toy_counts()["fan"] == 2 and w2.progress.toys == {"fan": 1}
    payload = w2.payload()
    assert next(r for r in payload["toys"] if r["key"] == "fan")["tier"] == "2 fans"
    # The card does not offer toys: it names the next step of the track
    assert all(o["key"] not in tbx.TOYS for o in w2.progress.next_buys(9999.0, n=20))


def test_the_range_buys_a_toy_and_the_build_can_use_it() -> None:
    r = StageRig()
    r.stage(0)
    rw = r.rw
    assert r.p.command({"cmd": "toy_place", "toy": "fan", "x": 3.0})["ok"]
    assert not r.p.command({"cmd": "toy_place", "toy": "fan", "x": 6.0})["ok"], "one fan in the free set"
    rw.wallet.cents = 10_000
    assert r.p.command({"cmd": "range_buy", "key": "fan"})["ok"]
    assert rw.scene()["toybox"]["owned"]["fan"] == 2
    assert r.p.command({"cmd": "toy_place", "toy": "fan", "x": 6.0})["ok"]
    # A restore joins the saves (nothing bought is lost): both fans stay
    from server.range_wallet import RangeWallet

    assert r.p.command({"cmd": "range_restore", "best": {}, "best_goal": {}, "wallet": RangeWallet().to_json()})["ok"]
    assert [p.x for p in rw.toybox.pieces("s1")] == [3.0, 6.0]
    # Fewer toys than a build (a count can go down only in a new box): the newest go back
    box = tbx.ToyBox()
    box.set_owned(tbx.owned_counts({"fan": 1, "balloons": 1}))
    rules = {"slots": 5, "no_place": [], "x_min": 1.6, "x_max": 40.0}
    assert box.place("s1", "fan", 3.0, rules) and box.place("s1", "fan", 7.0, rules)
    assert box.set_pack("s1", "balloons", True, rules)
    assert box.set_owned(tbx.owned_counts({})) is True
    assert [q.x for q in box.pieces("s1")] == [3.0] and box.pack("s1") == []


def test_toys_cost_each_toy_takes_spots_of_the_build_and_a_toy_on_boop_too() -> None:
    """The owner, 2026-12-09: "toys cost". The spots of a stage's build are the budget."""
    assert set(tbx.TOY_SPOTS) == set(tbx.TOYS) and all(n >= 1 for n in tbx.TOY_SPOTS.values())
    assert tbx.TOY_SPOTS["rocket"] == 2
    assert all(tbx.hello_json()["toys"][k]["spots"] == n for k, n in tbx.TOY_SPOTS.items())
    box = tbx.ToyBox()
    box.set_owned({k: 3 for k in tbx.TOYS})
    rules = {"slots": 2, "no_place": [], "x_min": 1.6, "x_max": 40.0}
    # The rocket takes both spots of a build of two
    assert box.set_pack("s1", "rocket", True, rules) and box.used("s1") == 2
    assert box.place("s1", "fan", 5.0, rules) is None
    assert not box.set_pack("s1", "balloons", True, rules)
    assert box.set_pack("s1", "rocket", True, rules)  # (on again: no change, no new cost)
    assert box.set_pack("s1", "rocket", False, rules) and box.used("s1") == 0
    # One toy on the course and one on Boop fill the build. The rocket does not fit after a fan
    assert box.place("s1", "fan", 5.0, rules) is not None
    assert not box.set_pack("s1", "rocket", True, rules)
    assert box.set_pack("s1", "balloons", True, rules) and box.used("s1") == 2
    assert box.place("s1", "pad", 9.0, rules) is None
    assert box.stage_json("s1", rules)["used"] == 2
    # A stage that teaches one pose takes no toy: it shows that pose and nothing else
    for key, row in rf.LONG_COURSES.items():
        if row.get("needs") and row.get("free_kit"):
            assert tbx.build_rules(key, row)["slots"] == 0, key
    r = StageRig()
    r.stage(0, {})
    r.rw.toybox.set_owned({k: 3 for k in tbx.TOYS})
    assert r.p.command({"cmd": "toy_pack", "toy": "rocket", "on": True})["ok"]
    assert not r.p.command({"cmd": "toy_place", "toy": "fan", "x": 3.0})["ok"]  # stage 1: two spots
    assert r.rw.scene()["toybox"]["used"] == 2


def _stage_run_pay() -> dict[str, list[float]]:
    """The mean pay of a run on each stage of the track, for each persona of the simulated player."""
    import sys
    from pathlib import Path

    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import range_economy as eco

    out: dict[str, list[float]] = {}
    for name in eco.PERSONAS:
        j = eco.play(name)
        by: dict[str, list[float]] = {}
        for row in j.rows:
            if not j.track_runs or row.run <= j.track_runs:
                by.setdefault(row.where, []).append(row.pay)
        for k, v in by.items():
            out.setdefault(k, []).append(sum(v) / len(v))
    return out


def test_an_average_run_pays_35_to_60_percent_of_each_toy_step() -> None:
    # The rule of the simulated player: on the stage where a toy step helps first, a run (the mean of
    # each persona's runs there) pays 35 % to 60 % of its price
    pays = _stage_run_pay()
    for key, steps in tbx.TOY_TIERS.items():
        for n, price, stage in steps[1:]:
            for pay in pays[f"s{stage}"]:
                share = pay / price
                assert 0.35 <= share <= 0.60, f"{key} x{n} (${price:g}, stage {stage}): a run pays {share:.0%}"
