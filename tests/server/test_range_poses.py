"""The poses are unlocks (the owner, 2026-12-09).

A new player has the pull and the aim, and nothing else. The poses come from the shop one at a
time: the Spread, the Ball, the Brace, the Balloon. The stage after each buy teaches the pose,
with a lent kit. The play room has each pose from the start.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from range_flight_proof import DirectRunner  # noqa: E402

from server import range_flight as rf  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server.range_wallet import RangeWallet  # noqa: E402

ORDER = ("pose_spread", "pose_ball", "pose_brace", "pose_air")
TEACHERS = ("updraft", "wallkick", "gong", "float")
NO_POSE = {k: 0 for k in ORDER}


def test_the_kit_has_four_poses_in_one_order_and_each_costs_more_than_the_one_before() -> None:
    assert rp.POSES == ORDER
    rows = [rp.KIT[k] for k in ORDER]
    assert [r["hold"] for r in rows] == ["Space", "A", "S", "D"]
    assert [r["boost"] for r in rows] == ["range_pose_spread", "range_pose_ball", "range_pose_brace", "range_pose_air"]
    prices = [rp.kit_price(k, 0) for k in ORDER]
    assert all(b >= 2.0 * a for a, b in zip(prices, prices[1:])), prices
    for k in ORDER:
        assert rp.kit_top(k) == 1 and rp.kit_price(k, 1) is None  # one buy
        assert rp.wear_min(k) == 1  # a pose that he owns stays his
    # Each pose is for sale after the stage that teaches the pose before it
    assert [r["after"] for r in rows] == ["", *TEACHERS[:-1]]
    # The stage that teaches a pose needs the pose, lends its kit, and pays
    for pose, stage in zip(ORDER, TEACHERS):
        row = rf.LONG_COURSES[stage]
        assert row["needs"] == pose and row["free_kit"] and row["default_kit"]["helmet"] == 3, stage
        assert row["pay"]["first"] > row["pay"]["rate"] > row["pay"]["repeat"] > 0.0 and not row["no_pay"], stage
    assert [rf.LONG_COURSES[k]["pay"]["first"] for k in TEACHERS] == sorted(rf.LONG_COURSES[k]["pay"]["first"] for k in TEACHERS)


def test_a_new_player_has_no_pose_and_the_poses_come_one_at_a_time() -> None:
    wal = RangeWallet()
    prog = wal.progress
    assert all(prog.level(k) == 0 for k in ORDER)
    assert all(wal.boosts()[rp.KIT[k]["boost"]] == 0.0 for k in ORDER)
    prog.cleared[rl.LEVELS[0]["key"]] = 1  # the first wall: the long courses can open
    wal.cents = 100_000
    for i, (pose, stage) in enumerate(zip(ORDER, TEACHERS)):
        # Only this pose is for sale, and its stage is shut
        assert [prog.can_buy(k) for k in ORDER[i:]] == [True, *[False] * (len(ORDER) - i - 1)], pose
        assert not prog.course_open(stage)
        later = ORDER[i + 1] if i + 1 < len(ORDER) else None
        if later is not None:
            ok, _err, _res = wal.buy(later)
            assert not ok and prog.level(later) == 0
        offers = [o["key"] for o in prog.next_buys(wal.cents / 100.0, n=20)]
        assert pose in offers and not any(k in offers for k in ORDER[i + 1:]), offers
        ok, _err, _res = wal.buy(pose)
        assert ok and prog.level(pose) == 1 and wal.boosts()[rp.KIT[pose]["boost"]] == 1.0
        assert prog.course_open(stage)
        # The shop's rows tell the page the key of the pose and what is for sale
        kit = {r["key"]: r for r in prog.payload(0.0)["kit"]}
        assert kit[pose]["hold"] == rp.KIT[pose]["hold"] and kit[pose]["level"] == 1
        if later is not None:
            assert kit[later]["for_sale"] is False and kit[later]["after"] == stage
            assert not prog.can_buy(later)
        prog.cleared[stage] = 1  # he clears the stage that teaches it: the next pose is for sale
    assert not any(prog.can_buy(k) for k in ORDER)  # he owns each one


def test_wings_are_for_sale_after_the_spread() -> None:
    """Wings act in a spread only. The card does not offer them to a player with no Spread."""
    wal = RangeWallet()
    prog = wal.progress
    for row in rl.LEVELS[:4]:
        prog.cleared[row["key"]] = 1
    wal.cents = 100_000
    assert not prog.can_buy("glide")
    assert "glide" not in [o["key"] for o in prog.next_buys(wal.cents / 100.0, n=20)]
    assert wal.buy("pose_spread")[0]
    assert prog.can_buy("glide")


def _in_flight(dr: DirectRunner, course: str = "") -> None:
    if course:
        assert dr.cmd("range_level", {"course": course, "launcher": "sling"}).ok
        dr.step(2)
    a = math.radians(40.0)
    assert dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.5, "launcher": "sling"}).ok
    for _ in range(200):
        dr.step(1)
        if dr.rw._piston is None and dr.rw.phase == "flight":
            return
    raise AssertionError("no flight")


def test_on_the_range_a_key_does_nothing_for_a_pose_that_he_does_not_own() -> None:
    dr = DirectRunner()
    assert dr.cmd("range_kit", dict(NO_POSE)).ok
    rw = dr.rw
    assert not any(rw.pose_ok(p) for p in ("spread", "ball", "brace", "air"))
    _in_flight(dr)
    out = dr.cmd("range_hold", {"on": True})
    assert out.ok and out.result["hold"] is False and not rw.hold
    for act in ("curl", "brace"):
        out = dr.cmd("range_act", {"act": act, "on": True})
        assert out.ok and out.result["on"] is False and not rw.acts.want[act]
    assert dr.cmd("air_puff", {"on": True}).ok
    assert not dr.tb._air_play.want
    dr.step(20)
    assert rw.acts.idle and not rw.hold


def test_on_the_range_each_key_acts_when_he_owns_its_pose() -> None:
    for pose, cmd, args, read in (
        ("pose_spread", "range_hold", {"on": True}, lambda dr: dr.rw.hold),
        ("pose_ball", "range_act", {"act": "curl", "on": True}, lambda dr: dr.rw.acts.want["curl"]),
        ("pose_brace", "range_act", {"act": "brace", "on": True}, lambda dr: dr.rw.acts.want["brace"]),
        ("pose_air", "air_puff", {"on": True}, lambda dr: dr.tb._air_play.want),
    ):
        dr = DirectRunner()
        assert dr.cmd("range_kit", {**NO_POSE, pose: 1}).ok
        _in_flight(dr)
        assert dr.cmd(cmd, args).ok
        assert read(dr), pose
        # The keys of the other poses stay dead
        others = [k for k in ORDER if k != pose]
        assert not any(dr.rw.pose_ok(k[5:]) for k in others)


def test_the_play_room_has_each_pose_with_a_new_save() -> None:
    dr = DirectRunner()
    assert dr.cmd("range_kit", dict(NO_POSE)).ok
    assert dr.cmd("range", {"on": False}).ok
    rw = dr.rw
    assert all(rw.pose_ok(p) for p in ("spread", "ball", "brace", "air"))
    assert dr.cmd("range_act", {"act": "curl", "on": True}).ok and rw.acts.want["curl"]
    assert dr.cmd("air_puff", {"on": True}).ok and dr.tb._air_play.want


def test_a_buy_on_a_teaching_stage_keeps_the_lent_kit_and_gives_the_pose() -> None:
    """He clears the Updraft and buys the Ball from its card: the lent gear stays on him."""
    dr = DirectRunner()
    rw = dr.rw
    rw.test_open = False
    rw.kit_levels.clear()
    rw.wallet.progress.cleared[rl.LEVELS[0]["key"]] = 1
    rw.wallet.cents = 100_000
    rw.sync_kit()
    out = dr.cmd("range_level", {"course": "updraft", "launcher": "sling"})
    assert not out.ok  # no Spread yet: the stage is shut
    assert dr.cmd("range_buy", {"key": "pose_spread"}).ok
    assert dr.cmd("range_level", {"course": "updraft", "launcher": "sling"}).ok
    lent = rf.LONG_COURSES["updraft"]["default_kit"]
    helmet = rp.kit_value("helmet", lent["helmet"])
    assert rw.free_kit and rw.kit[rp.KIT["helmet"]["boost"]] == helmet and rw.pose_ok("spread") and not rw.pose_ok("ball")
    rw.wallet.progress.cleared["updraft"] = 1
    assert dr.cmd("range_buy", {"key": "pose_ball"}).ok
    assert rw.pose_ok("ball") and rw.kit[rp.KIT["helmet"]["boost"]] == helmet  # the lent helmet stays
    # The next stage lends its own kit. The track gives his own kit back
    assert dr.cmd("range_level", {"course": "wallkick", "launcher": "sling"}).ok
    assert rw.free_kit and rw.kit[rp.KIT["helmet"]["boost"]] == helmet
    assert dr.cmd("range_level", {"level": 0}).ok
    assert not rw.free_kit and rw.kit[rp.KIT["helmet"]["boost"]] == rp.kit_value("helmet", 0) and rw.pose_ok("ball")


def test_the_meters_mark_of_the_goal_follows_the_brace() -> None:
    # (the join with the meters of main, 2026-12-09) A braced hit counts BRACE_SMASH times on a goal.
    # While the S key is down, the mark "this speed breaks the goal" is the speed of a braced hit:
    # the player sees what the pose does. The goal's need does not change.
    from server import range_acts as ract
    from server import range_meters as rmet

    dr = DirectRunner()
    assert dr.cmd("range_kit", {**NO_POSE, "pose_spread": 1, "pose_ball": 1, "pose_brace": 1, "open": 6}).ok
    assert dr.cmd("range_level", {"course": "gong", "launcher": "sling"}).ok
    dr.step(2)
    rw = dr.rw
    plain = rw.scene()["meters"]["marks"]
    need = float(rw.goal_next().need_n)
    assert plain["goal"] == "gong" and math.isclose(plain["break_mps"], rmet.speed_for_force(need, 1), abs_tol=0.01)
    assert dr.cmd("range_act", {"act": "brace", "on": True}).ok
    held = rw.scene()["meters"]["marks"]
    assert math.isclose(held["need_n"], plain["need_n"], abs_tol=0.1)
    assert math.isclose(held["break_mps"], rmet.speed_for_force(need / ract.BRACE_SMASH, 1), abs_tol=0.01)
    assert held["break_mps"] < plain["break_mps"] - 0.5
    assert dr.cmd("range_act", {"act": "brace", "on": False}).ok
    assert math.isclose(rw.scene()["meters"]["marks"]["break_mps"], plain["break_mps"], abs_tol=0.01)
