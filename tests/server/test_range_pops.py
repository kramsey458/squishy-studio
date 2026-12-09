"""The pop stages (server/range_flight.py: Back Door, High Pad, Steel Wall, Kick Hop).

The data of the chain, then the real sim: two launches of each stage with each kind of player.
Only a pop clears a stage. A body with no key, and a body that holds the curl key, touch no goal.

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

CHAIN = ("wallkick", "backdoor", "highpad", "steel", "kickhop")
WINDOWS = json.loads(proof.WINDOWS_FILE.read_text(encoding="utf-8"))
PICKS = WINDOWS["picks"]
SOFT = float(WINDOWS["soft_share"])
# Two launches of each stage that only the pop clears (pull, angle in degrees)
LAUNCHES: dict[str, list[list[float]]] = {k: PICKS[k] for k in ("backdoor", "highpad", "steel", "kickhop")}


def _need(stage: str) -> float:
    return proof._need(stage)


def _pick(name: str) -> tuple[float, float]:
    assert PICKS.get(name), f"the windows file has no launch for '{name}': the stage lost this property"
    return float(PICKS[name][0]), float(PICKS[name][1])


def test_the_windows_file_is_the_measure_of_these_stages() -> None:
    """The file has each set and each grid of the proof, the needs of the stages of now, and two
    launches for each stage. (It does not fly the grids again: the tests below fly the picks.)"""
    assert set(WINDOWS["sets"]) == {s[0] for s in proof.WINDOW_SETS}
    for name, stage, players, lead, kit, preset in proof.WINDOW_SETS:
        s = WINDOWS["sets"][name]
        assert (s["stage"], s["preset"], s["lead_s"], s["kit"], s["need_n"]) == (stage, preset, lead, kit or {}, _need(stage)), name
        assert [(r["pull"], r["ang"]) for r in s["rows"]] == list(proof.STAGES[stage]["grid"]), name
        assert all(set(players) <= set(r) for r in s["rows"]), name
    for stage, launches in LAUNCHES.items():
        assert len(launches) == 2, stage
    # The pop clears a fair share of each grid, and no key and a held key clear nothing on Gummy
    for stage in CHAIN:
        s = WINDOWS["sets"][stage]
        assert s["clears"]["none"] == 0 and s["clears"]["held"] == 0, stage
        assert s["clears"]["pop"] >= 0.3 * s["n"], stage


def test_the_pop_stages_are_a_chain_that_pays_and_each_clear_opens_the_next() -> None:
    order = list(rf.COURSE_ORDER)
    assert [k for k in order if k in CHAIN] == list(CHAIN)
    for prior, key in zip(CHAIN, CHAIN[1:]):
        row = rf.LONG_COURSES[key]
        assert row["opens_after"] == 4 and row["opens_with"] == prior and row["goal_card"]
        assert not row["free_kit"] and not row["no_pay"] and not row["endless"]
        assert row["pay"]["first"] > row["pay"]["rate"] > row["pay"]["repeat"] > 0.0
        goals = [pc for pc in row["pieces"] if pc["kind"] in rpc.GOAL_KINDS]
        assert len(goals) == 1 and goals[0]["params"]["need_n"] == _need(key) > 0.0
        assert proof.STAGES[key]["pops"]
    # The steel plate is a hard, dead face, and it is no goal
    assert "plate" in rpc.RANGE_KINDS and "plate" not in rpc.GOAL_KINDS
    assert any(pc["kind"] == "plate" for pc in rf.LONG_COURSES["steel"]["pieces"])
    # The progress: stage 4 opens the Wall Kick only, and each clear opens one stage more
    prog = rp.RangeProgress()
    assert not any(prog.course_open(k) for k in CHAIN)
    for row in rl.LEVELS[:4]:
        prog.cleared[row["key"]] = 1
    for i, key in enumerate(CHAIN):
        assert [prog.course_open(k) for k in CHAIN] == [j <= i for j in range(len(CHAIN))], key
        prog.cleared[key] = 1
    # The wallet's rows tell the page which course opens each one
    rows = {r["key"]: r for r in prog.payload(0.0)["courses"]}
    assert [rows[k].get("opens_with") or "" for k in CHAIN] == ["", *CHAIN[:-1]]


@pytest.mark.parametrize("stage", tuple(LAUNCHES))
def test_only_the_pop_clears_the_stage(stage: str) -> None:
    need = _need(stage)
    pops = len(proof.STAGES[stage]["pops"])
    for pull, ang in LAUNCHES[stage]:
        for player in ("none", "held"):
            r = proof.fly(stage, pull, ang, player)
            assert r["result"] == "weak" and r["pops"] == 0, r
            assert max(r["goals"].values()) < SOFT * need, r
        r = proof.fly(stage, pull, ang, "pop")
        assert r["result"] == "clear" and r["pops"] == pops, r
        assert max(r["goals"].values()) >= need, r


def test_the_release_has_a_window_that_a_person_can_hit() -> None:
    """He may let go from 0.20 s to 0.03 s before the foam: the pop waits for the stop."""
    pull, ang = _pick("lead")
    got = [proof.fly("backdoor", pull, ang, "pop", lead_s=lead) for lead in (0.20, 0.10, 0.03)]
    assert [r["result"] for r in got] == ["clear"] * 3
    assert len({max(r["goals"].values()) for r in got}) == 1  # the same pop each time
    # Too early is no pop: the arm runs out before the foam
    early = proof.fly("backdoor", pull, ang, "pop", lead_s=0.45)
    assert early["result"] == "weak" and max(early["goals"].values()) < SOFT * _need("backdoor")


def test_the_kick_hop_is_a_chain_of_two_pops() -> None:
    """The kick off the foam alone does not reach the glass at these launches: the hop does."""
    for pull, ang in LAUNCHES["kickhop"]:
        one = proof.fly("kickhop", pull, ang, "pop1")
        assert one["result"] == "weak" and one["pops"] == 1 and max(one["goals"].values()) < SOFT * rf.KICKHOP_NEED_N, one
        two = proof.fly("kickhop", pull, ang, "pop")
        assert two["result"] == "clear" and two["pops"] == 2, two


def test_the_steel_wall_is_a_choice_between_timing_and_the_helmet() -> None:
    """Brace is the risk pose. A braced body comes back off the steel with no timing, and his head
    takes the hit: the Dome Helmet makes it safe. The timed curl pop needs no helmet."""
    assert rf.LONG_COURSES["steel"]["tests"]["kit"]["helmet"] == 3
    for pull, ang in LAUNCHES["steel"]:
        safe = proof.fly("steel", pull, ang, "brace")  # the stage's kit: the Dome Helmet
        assert safe["result"] == "clear" and safe["pops"] == 0, safe
        assert safe["worst"].get("head", 0.0) < 1.0
    pull, ang = _pick("steel_helmet_2")
    bare = proof.fly("steel", pull, ang, "brace", kit={"helmet": 2})
    assert (bare["result"], bare["part"]) == ("ko", "head"), bare
    timed = proof.fly("steel", pull, ang, "pop", kit={"helmet": 2})
    assert timed["result"] == "clear" and timed["pops"] == 1, timed
    # The curl with no release is the soft body: it stops on the steel
    held = proof.fly("steel", pull, ang, "held", kit={"helmet": 2})
    assert held["result"] == "weak" and max(held["goals"].values()) < SOFT * rf.STEEL_NEED_N


def test_each_material_answers_the_pop_in_its_own_way() -> None:
    """Jelly (0), Rubber (2) and Dough (3) on the stages of Gummy, with the same launches and the
    same release (the grids: range_pops_proof.py --preset). The pop is one move with one store of
    energy. The material decides what it does."""
    # Jelly: the pop decides, as on Gummy
    pull, ang = _pick("jelly_highpad")
    assert proof.fly("highpad", pull, ang, "none", preset=0)["result"] == "weak"
    jelly = proof.fly("highpad", pull, ang, "pop", preset=0)
    assert jelly["result"] == "clear" and jelly["pops"] == 1, jelly
    # Dough is a dead body: the pop is all the spring that he has
    pull, ang = _pick("dough_backdoor")
    flat = proof.fly("backdoor", pull, ang, "none", preset=3)
    assert flat["result"] == "weak" and max(flat["goals"].values()) < SOFT * rf.BACKDOOR_NEED_N, flat
    dough = proof.fly("backdoor", pull, ang, "pop", preset=3)
    assert dough["result"] == "clear" and dough["pops"] == 1, dough
    # Rubber bounces by its own body: it clears the High Pad with no key, and a pop on top of
    # that bounce is too much for his head
    pull, ang = _pick("rubber_highpad")
    rubber = proof.fly("highpad", pull, ang, "none", preset=2)
    assert rubber["result"] == "clear" and rubber["pops"] == 0, rubber
    over = proof.fly("highpad", pull, ang, "pop", preset=2)
    assert (over["result"], over["part"]) == ("ko", "head"), over
    # Rubber braced on the steel: the Dome Helmet does not keep him awake
    pull, ang = _pick("rubber_steel_brace")
    ring = proof.fly("steel", pull, ang, "brace", preset=2)
    assert (ring["result"], ring["part"]) == ("ko", "head"), ring
