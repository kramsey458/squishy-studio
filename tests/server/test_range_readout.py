"""The record of a run's hurts (server/range_readout.py, SCENE.range.last_run.hurt) agrees with the
run's own numbers.

The run card's read-out (client/src/hurt_readout.js) shows only numbers of this record. These tests
launch Boop for real (tests/server/range_rig.py) and check the record against the numbers that the
Range itself keeps in last_run: the share at which a part gave out, the largest loads, the gear's
limits, the launch's speed and the distance. tests/e2e/test_hurt_readout.mjs checks the panel
against the record.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from range_rig import StageRig
from server import range_levels as rl
from server import range_progress as rp
from server import range_readout as rro

# (stage index, kit, launcher, pull, angle in degrees, held pose): tests/server/record_hurt_readout.py
# (KO_WALL and TORN_ARM have new launches from the join of 2026-12-09: on the joined body the launches
# of before hurt nothing. The torn arm is the left one now.)
KO_LAUNCH = (0, {"helmet": 1}, "sling", 1.0, 20.0, "")
KO_WALL = (3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.95, 12.0, "")
TORN_ARM = (3, {"helmet": 3, "kneepads": 3, "sling": 1, "cannon": 4, "chestpad": 3}, "cannon", 0.86, 20.0, "spread")
TORN_LEGS = (2, {"helmet": 3, "kneepads": 0, "sling": 1, "cannon": 3, "chestpad": 2}, "cannon", 0.8, -5.0, "")
SHORT = (0, {}, "sling", 0.35, 10.0, "")
CLEAR = (0, {}, "sling", 0.7, 20.0, "")

_RUNS: dict[tuple, dict] = {}


def _run(case: tuple) -> dict:
    """One real launch (each case once per test session)."""
    key = (case[0], tuple(sorted(case[1].items())), *case[2:])
    if key not in _RUNS:
        lv, kit, launcher, pull, ang, hold = case
        rig = StageRig(seed=7, preset=1)
        rig.stage(lv, kit)
        _RUNS[key] = rig.launch(launcher, pull, ang, hold)
    return _RUNS[key]


def _peak(run: dict, part: str) -> float:
    """The run's own largest share of the part's limit: crush or tear."""
    return max(float(run["crush_share"].get(part, 0.0)), float(run.get("tear_share", {}).get(part, 0.0)))


# ---------------------------------------------------------------------------
# describe_party: what a contact party is
# ---------------------------------------------------------------------------


def test_describe_party_room_planes() -> None:
    tag = rro.PARTY_PLANE_TAG
    assert rro.describe_party(tag | 0) == {"kind": "floor"}
    assert rro.describe_party(tag | 1) == {"kind": "ceiling"}
    assert rro.describe_party(tag | 2) == {"kind": "wall"}
    assert rro.describe_party(tag | 4) == {"kind": "side"}
    # The Far Field: the floor names its ground band at the contact's x
    assert rro.describe_party(tag | 0, far_band=lambda x: "pond" if x > 50 else "meadow", point_x=80.0) == {"kind": "floor", "band": "pond"}
    # Not a plane (another body, a prop): no surface of the Range
    assert rro.describe_party(3) is None
    assert rro.describe_party(0) is None


def test_describe_party_pieces_and_debris() -> None:
    tag = rro.PARTY_PLANE_TAG
    space = SimpleNamespace(
        pieces={
            0: SimpleNamespace(kind="barrier", params={"mat": "brick"}),
            1: SimpleNamespace(kind="plank", params={"mat": "concrete"}),
            2: SimpleNamespace(kind="pad", params={"toy": "mattress", "mat": "foam"}),
        }
    )
    rig = SimpleNamespace(space=space, keys={0: "bricks", 1: "lintel", 2: "toy_3"})
    base = rro.PIECE_PLANE_BASE
    assert rro.describe_party(tag | (base + 0), rig) == {"kind": "piece", "key": "bricks", "piece": "barrier", "mat": "brick", "toy": "", "goal": True}
    assert rro.describe_party(tag | (base + 1), rig)["goal"] is False
    assert rro.describe_party(tag | (base + 2), rig)["toy"] == "mattress"
    # A piece that is gone: still a piece
    assert rro.describe_party(tag | (base + 9), rig) == {"kind": "piece"}
    # The chunks of a broken barrier
    assert rro.describe_party(tag | (rro.SLAB_PARTY_BASE + 5), rig) == {"kind": "debris"}


# ---------------------------------------------------------------------------
# Real runs
# ---------------------------------------------------------------------------


def test_record_shape() -> None:
    run = _run(CLEAR)
    h = run["hurt"]
    assert set(h) == {"parts", "hits", "cover", "path", "stop", "front_x"}
    assert set(h["parts"]) == set(rl.PARTS)
    assert len(h["hits"]) <= rro.HITS_MAX
    for x in h["hits"]:
        assert set(x) == {"part", "share", "how", "state", "t", "when", "by", "at", "n", "speed_mps", "pose"}
        assert x["when"] in ("launch", "flight")


def test_knock_out_at_launch_names_the_launcher() -> None:
    run = _run(KO_LAUNCH)
    h = run["hurt"]
    assert run["result"] == "ko" and run["part"] == "torso"
    # The part that gave out: its state and its share are the run's own
    assert h["parts"]["torso"]["state"] == "ko"
    assert h["parts"]["torso"]["share"] == pytest.approx(run["part_share"], abs=1e-3)
    hit = h["hits"][0]
    assert hit["part"] == "torso" and hit["state"] == "ko" and hit["when"] == "launch"
    assert hit["share"] == pytest.approx(run["part_share"], abs=1e-3)
    # The cause is the sling's push, at the launch's speed
    assert hit["by"] == {"kind": "launcher", "key": "sling"}
    assert hit["speed_mps"] == pytest.approx(run["launch"]["speed_mps"], abs=0.01)


def test_knock_out_at_a_wall_names_the_wall() -> None:
    run = _run(KO_WALL)
    h = run["hurt"]
    assert run["result"] == "ko" and run["part"] == "head"
    hit = h["hits"][0]
    assert hit["part"] == "head" and hit["state"] == "ko" and hit["when"] == "flight"
    assert hit["share"] == pytest.approx(run["part_share"], abs=1e-3)
    # The bricks (the stage's goal), met from the left: the wall pushes him back along -x
    assert hit["by"]["kind"] == "piece" and hit["by"]["key"] == "bricks" and hit["by"]["goal"] is True
    assert hit["by"]["mat"] == "brick"
    assert hit["n"][0] < -0.9
    # The place is at the bricks
    bricks = next(p for p in rl.LEVELS[3]["pieces"] if p.get("key") == "bricks")
    assert abs(hit["at"][0] - float(bricks["pos"][0])) < 0.6
    # His speed into the wall: under the launch's speed, and near it (a short flight)
    launch = run["launch"]["speed_mps"]
    assert 0.7 * launch < hit["speed_mps"] <= launch + 0.5


def test_torn_limb_is_torn_with_its_share() -> None:
    run = _run(TORN_ARM)
    h = run["hurt"]
    assert run["result"] == "pop" and run["part"] == "arm_l" and run["why"] == "tear"
    assert h["parts"]["arm_l"]["state"] == "torn"
    hit = h["hits"][0]
    assert hit["part"] == "arm_l" and hit["state"] == "torn" and hit["how"] == "tear"
    assert hit["share"] == pytest.approx(run["part_share"], abs=1e-3)
    assert hit["pose"] == "spread"
    assert hit["by"]["kind"] == "piece" and hit["by"]["key"] == "bricks"


def test_legs_torn_at_launch_name_the_cannon() -> None:
    run = _run(TORN_LEGS)
    h = run["hurt"]
    assert run["result"] == "pop"
    torn = [x for x in h["hits"] if x["state"]]
    assert {x["part"] for x in torn} == set(run["gave"])
    for x in torn:
        assert x["state"] == "torn" and x["when"] == "launch"
        assert x["by"] == {"kind": "launcher", "key": "cannon"}
    # The first part that gave out comes first, with the run's own share
    assert h["hits"][0]["part"] == run["part"]
    assert h["hits"][0]["share"] == pytest.approx(run["part_share"], abs=1e-3)


@pytest.mark.parametrize("case", [KO_LAUNCH, KO_WALL, TORN_ARM, TORN_LEGS, SHORT, CLEAR], ids=["ko_launch", "ko_wall", "torn_arm", "torn_legs", "short", "clear"])
def test_whole_part_shares_are_the_runs_own(case: tuple) -> None:
    run = _run(case)
    h = run["hurt"]
    for p in rl.PARTS:
        rec = h["parts"][p]
        if rec["state"]:
            assert p in run["gave"]
            continue
        peak = _peak(run, p)
        # The record keeps the loads while he was whole: never more than the run's largest
        assert rec["share"] <= peak + 1e-3
        if not run["gave"]:
            # Nothing gave out: the record holds the run's largest load (to its step), from FROM_SHARE
            if peak >= rro.FROM_SHARE + rro.STEP_SHARE:
                assert rec["share"] == pytest.approx(peak, abs=rro.STEP_SHARE + 1e-3)
            elif peak < rro.FROM_SHARE:
                assert rec["share"] == 0.0
    # Each hit is a part of the record, with the same share and state
    for x in h["hits"]:
        assert x["share"] == h["parts"][x["part"]]["share"]
        assert x["state"] == h["parts"][x["part"]]["state"]


@pytest.mark.parametrize("case", [KO_LAUNCH, KO_WALL, TORN_ARM, TORN_LEGS, SHORT, CLEAR], ids=["ko_launch", "ko_wall", "torn_arm", "torn_legs", "short", "clear"])
def test_cover_is_the_kit(case: tuple) -> None:
    run = _run(case)
    kit = case[1]
    cover = run["hurt"]["cover"]
    for p in rl.PARTS:
        c = cover[p]
        if p.startswith("arm"):
            assert c is None  # no gear covers the arms
            continue
        row = {"head": "helmet", "torso": "chestpad", "pelvis": "chestpad", "leg_l": "kneepads", "leg_r": "kneepads"}[p]
        tier = int(kit.get(row, 0))
        assert c["row"] == row and c["tier"] == tier and c["name"] == rp.tier_name(row, tier)
        # The factor is the one of the run's limits
        assert c["factor"] * float(rl.PART_LIMIT_JKG[p]) == pytest.approx(run["limits"][p], abs=0.2)


def test_short_miss_place_and_reach() -> None:
    run = _run(SHORT)
    h = run["hurt"]
    assert run["result"] == "weak" and run["why"] == "short"
    # He came to rest at his farthest point: the stop is the run's distance (launch x = 0 here)
    assert h["stop"][0] == pytest.approx(run["measures"]["distance_m"], abs=0.01)
    assert h["path"][-1] == pytest.approx([round(h["stop"][0], 2), round(h["stop"][1], 2)], abs=1e-6)
    # The front of his body is ahead of his centre, and short of the door
    door = next(p for p in rl.LEVELS[0]["pieces"] if p.get("key") == "door")
    assert h["stop"][0] < h["front_x"] < float(door["pos"][0])
    assert h["front_x"] - run["measures"]["distance_m"] < 0.5
    assert not h["hits"] or all(x["share"] < 0.75 for x in h["hits"])


@pytest.mark.parametrize("case", [KO_LAUNCH, KO_WALL, TORN_ARM, SHORT, CLEAR], ids=["ko_launch", "ko_wall", "torn_arm", "short", "clear"])
def test_path_reaches_the_runs_distance(case: tuple) -> None:
    run = _run(case)
    h = run["hurt"]
    far = max(p[0] for p in h["path"])
    dist = run["measures"]["distance_m"]
    # The path is a point each 3 ticks: its farthest point is the run's distance, to one step of the flight
    assert far <= dist + 0.02
    assert dist - far < 3 * run["launch"]["speed_mps"] / 60.0 + 0.02
