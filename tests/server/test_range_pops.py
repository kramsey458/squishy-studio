"""The pose stages (server/range_flight.py: Updraft, Wall Kick, Gong, Float, Back Door, High Pad).

The owner's rules (2026-12-09): no timed windows, the skill is the choice, and each pose has a
price. The first four stages teach one pose each, with a lent kit. The Back Door and the High Pad
are ball stages of the track's economy.

The data of the chain, then the real sim: the launches of each stage with each kind of player. A
body with no key clears no stage. A held key clears it: no player lets a key go at a moment.

The launches are measured data, not numbers of this file: tests/server/range_pops_windows.json has
the result of each launch of each grid, and its ``picks`` are the launches that these tests fly.
After a change of his body or of a stage, measure again and commit the file:

    python tests/server/range_pops_proof.py --windows

A pick that the new measure does not find is a failed test: the stage lost that property.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import range_pops_proof as proof  # noqa: E402

from server import range_flight as rf  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_pieces as rpc  # noqa: E402
from server import range_progress as rp  # noqa: E402

TEACHERS = ("updraft", "wallkick", "gong", "float")
CHAIN = (*TEACHERS, "backdoor", "highpad")
WINDOWS = json.loads(proof.WINDOWS_FILE.read_text(encoding="utf-8"))
PICKS = WINDOWS["picks"]
FAIR = 0.3  # a way clears "a fair share" of a stage's launches: this share or more
# Each stage and each of its ways (the first way is the way that the stage teaches)
WAYS = [(stage, way) for stage in CHAIN for way in proof.STAGES[stage]["ways"]]


def _need(stage: str) -> float:
    return proof._need(stage)


def _pick(name: str) -> tuple[float, float]:
    assert PICKS.get(name), f"the windows file has no launch for '{name}': the stage lost this property"
    return float(PICKS[name][0]), float(PICKS[name][1])


def _best(r: dict) -> float:
    return max(r["goals"].values())


def test_the_windows_file_is_the_measure_of_these_stages() -> None:
    """The file has each set and each grid of the proof and the needs of the stages of now. (It
    does not fly the grids again: the tests below fly the picks.)"""
    assert set(proof.STAGES) == {*CHAIN, "rampart", "longhall"}  # (the two: tests/server/test_range_open.py)
    assert set(WINDOWS["sets"]) == {s[0] for s in proof.WINDOW_SETS}
    assert WINDOWS["late_share"] == proof.LATE_SHARE
    for name, stage, players, kit, preset in proof.WINDOW_SETS:
        s = WINDOWS["sets"][name]
        assert (s["stage"], s["preset"], s["kit"], s["need_n"]) == (stage, preset, kit or {}, _need(stage)), name
        assert [(r["pull"], r["ang"]) for r in s["rows"]] == list(proof.STAGES[stage]["grid"]), name
        assert all(set(players or proof.players_of(stage)) <= set(r) for r in s["rows"]), name


def test_no_key_clears_no_stage_and_the_pose_of_the_stage_clears_a_fair_share() -> None:
    for stage in CHAIN:
        s = WINDOWS["sets"][stage]
        spec = proof.STAGES[stage]
        first = next(iter(spec["ways"]))
        assert s["clears"]["none"] == 0, stage
        assert s["clears"][first] >= FAIR * s["n"], (stage, s["clears"])
        # No hidden window: the key down late in the approach flight clears as well
        if proof.has_late(stage):
            assert s["clears"]["late:" + first] >= FAIR * s["n"], (stage, s["clears"])
        # A play that the stage answers with a clear failure
        for name in spec.get("fails", {}):
            assert s["clears"][name] == 0, (stage, name)
        for way in spec["ways"]:
            assert len(PICKS[stage][way]) >= 1, (stage, way)


def test_no_pose_held_for_the_whole_flight_is_the_answer_to_most_stages() -> None:
    """The price of each pose, on these six stages: a pose that the player holds from the launch
    clears a fair share of the launches on half of the stages at the most."""
    held = {"ball": proof.plan("wallkick", "ball"), "brace": proof.plan("gong", "brace"),
            "spread": proof.plan("updraft", "spread"), "puff": proof.plan("float", "puff")}
    for pose, events in held.items():
        good = []
        for stage in CHAIN:
            s = WINDOWS["sets"][stage]
            col = next(p for p in proof.players_of(stage) if proof.plan(stage, p) == events)
            if s["clears"][col] >= FAIR * s["n"]:
                good.append(stage)
        assert 1 <= len(good) <= len(CHAIN) // 2, (pose, good)


def test_the_stages_are_a_chain_and_each_teacher_needs_its_pose() -> None:
    order = list(rf.COURSE_ORDER)
    assert [k for k in order if k in CHAIN] == list(CHAIN)
    for key in CHAIN:
        row = rf.LONG_COURSES[key]
        assert row["goal_card"] and not row["no_pay"] and not row["endless"], key
        assert row["pay"]["first"] > row["pay"]["rate"] > row["pay"]["repeat"] > 0.0, key
        goals = [pc for pc in row["pieces"] if pc["kind"] in rpc.GOAL_KINDS]
        assert len(goals) == 1 and goals[0]["params"]["need_n"] == _need(key) > 0.0, key
        assert row["needs"] in rp.POSES, key
    # A teacher lends its kit and opens after the first wall. Each clear opens the next one
    for prior, key in zip(("", *TEACHERS), TEACHERS):
        row = rf.LONG_COURSES[key]
        assert (row["opens_after"], row["opens_with"], row["free_kit"]) == (1, prior, True), key
    # The two ball stages use the player's own kit and open after stage 4
    for prior, key in (("wallkick", "backdoor"), ("backdoor", "highpad")):
        row = rf.LONG_COURSES[key]
        assert (row["opens_after"], row["opens_with"], row["free_kit"], row["needs"]) == (4, prior, False, "pose_ball"), key
    # The Updraft has a fan that lifts a flat body
    fans = [o for o in rf.LONG_COURSES["updraft"]["objects"] if o["kind"] == "fan"]
    assert len(fans) == 1 and fans[0]["flat"] == 1.0
    # The progress: a player with each pose. Stage 1 opens the Updraft only
    prog = rp.RangeProgress()
    for k in rp.POSES:
        prog.levels[k] = 1
    assert not any(prog.course_open(k) for k in CHAIN)
    prog.cleared[rl.LEVELS[0]["key"]] = 1
    for i, key in enumerate(TEACHERS):
        assert [prog.course_open(k) for k in CHAIN] == [j <= i for j in range(len(CHAIN))], key
        prog.cleared[key] = 1
    for row in rl.LEVELS[:4]:
        prog.cleared[row["key"]] = 1
    assert prog.course_open("backdoor") and not prog.course_open("highpad")
    prog.cleared["backdoor"] = 1
    assert prog.course_open("highpad")
    # The wallet's rows tell the page which course opens each one, and the pose that it needs
    rows = {r["key"]: r for r in prog.payload(0.0)["courses"]}
    assert [rows[k].get("opens_with") or "" for k in CHAIN] == ["", "updraft", "wallkick", "gong", "wallkick", "backdoor"]
    assert [rows[k].get("needs") or "" for k in CHAIN] == [rf.LONG_COURSES[k]["needs"] for k in CHAIN]


@pytest.mark.parametrize("stage,way", WAYS)
def test_the_held_pose_clears_the_stage_and_no_key_does_not(stage: str, way: str) -> None:
    need = _need(stage)
    for pull, ang in PICKS[stage][way]:
        r = proof.fly(stage, pull, ang, "none")
        assert r["result"] == "weak" and r["pops"] == 0 and _best(r) < need, r
        r = proof.fly(stage, pull, ang, way)
        assert r["result"] == "clear" and _best(r) >= need and r["keys_left"] == 0, r


@pytest.mark.parametrize("stage", tuple(s for s in CHAIN if proof.has_late(s)))
def test_the_pose_has_no_moment_to_hit(stage: str) -> None:
    """The key down from the start, and the key down at 80 percent of the approach flight: the
    stage clears both times."""
    assert PICKS[stage].get("late"), f"{stage}: no launch clears with the key down late"
    pull, ang = PICKS[stage]["late"]
    first = next(iter(proof.STAGES[stage]["ways"]))
    for player in (first, "late:" + first):
        r = proof.fly(stage, pull, ang, player)
        assert r["result"] == "clear" and r["keys_left"] == 0, (player, r)


def test_the_updraft_answers_a_spread_that_comes_too_late() -> None:
    """When he spreads changes the flight. Over the fan the air lifts him. Behind the fan there is
    no air to ride: he hits the wall as a body with no key does."""
    pull, ang = PICKS["updraft"]["spread from the launch"][0]
    late = proof.fly("updraft", pull, ang, "spread after the fan")
    assert late["result"] == "weak" and _best(late) < 0.2 * rf.UPDRAFT_NEED_N and late["keys_left"] == 0, late
    assert late["rest_x"] < rf.UPDRAFT_WALL_X_M  # he did not pass the wall


def test_the_gong_shows_the_price_of_the_brace() -> None:
    """The brace rings the gong, and his head takes the hit. The lent Dome Helmet keeps him awake
    at this pull. The helmet below it does not."""
    pull, ang = _pick("gong_helmet_2")
    safe = proof.fly("gong", pull, ang, "brace")
    assert safe["result"] == "clear" and safe["pops"] == 0 and safe["worst"].get("head", 0.0) < 1.0, safe
    bare = proof.fly("gong", pull, ang, "brace", kit={"helmet": 2})
    assert (bare["result"], bare["part"]) == ("ko", "head"), bare
    # A soft body and a ball do not ring it
    for player in ("none", "ball"):
        r = proof.fly("gong", pull, ang, player)
        assert r["result"] != "clear" and _best(r) < rf.GONG_NEED_N, (player, r)


def test_each_material_answers_the_ball_in_its_own_way() -> None:
    """Jelly (0) and Dough (3) on the stages of Gummy, with the same launches and the same key
    (the grids: range_pops_proof.py --preset)."""
    pull, ang = _pick("jelly_wallkick")
    assert proof.fly("wallkick", pull, ang, "none", preset=0)["result"] == "weak"
    jelly = proof.fly("wallkick", pull, ang, "ball", preset=0)
    assert jelly["result"] == "clear" and jelly["pops"] >= 1, jelly
    # Dough is a dead body: the ball's kick is all the spring that he has
    pull, ang = _pick("dough_backdoor")
    flat = proof.fly("backdoor", pull, ang, "none", preset=3)
    assert flat["result"] == "weak" and _best(flat) < rf.BACKDOOR_NEED_N, flat
    dough = proof.fly("backdoor", pull, ang, "ball", preset=3)
    assert dough["result"] == "clear" and dough["pops"] >= 1, dough
