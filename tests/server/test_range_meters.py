"""The marks and the hits of the Range's meters (server/range_meters.py) agree with the game's own numbers.

The page's speed and force meters (client/src/range_meters.js) show only numbers that the server
sends: SCENE.range.meters (the marks, the newest hit) and last_run.meters (the run's top speed and
hardest hit). These tests check them against the numbers that decide the game:

- the marks against the measured table (server/range_impact_load.json) and the kit's limits;
- the table against the real sim (a probe hit on a wall, as tests/server/measure_impact_load.py
  measured it): a change of the body or the solver that makes the table wrong fails here;
- each hit's force against the goal's own force (the number that breaks it), and each hit's part
  against the run's hurt: the fill passes the part's mark exactly when the hit hurt him.

tests/e2e/test_range_meters.mjs checks the page's meters against these numbers.
"""
from __future__ import annotations

import math

import pytest

import measure_impact_load as mil
from range_rig import StageRig
from server import range_levels as rl
from server import range_meters as rmet

# (stage index, kit, launcher, pull, angle in degrees, held pose): as tests/server/test_range_readout.py
KO_WALL = (3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.95, 12.0, "")
TORN_ARM = (3, {"helmet": 3, "kneepads": 3, "sling": 1, "cannon": 4, "chestpad": 3}, "cannon", 0.86, 20.0, "spread")
SOFT_BRICKS = (3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.5, 12.0, "")
CLEAR = (0, {}, "sling", 0.7, 20.0, "")

_RUNS: dict[tuple, tuple[dict, list[dict]]] = {}


def _run(case: tuple) -> tuple[dict, list[dict]]:
    """One real launch (each case once per test session): last_run, and each hit as the page last saw it."""
    key = (case[0], tuple(sorted(case[1].items())), *case[2:])
    if key not in _RUNS:
        lv, kit, launcher, pull, ang, hold = case
        rig = StageRig(seed=7, preset=1)
        rig.stage(lv, kit)
        hm = rig.rw.hit_meter
        seen: dict[int, dict] = {}
        take = hm.take_changed

        def watch() -> bool:
            ch = take()
            if ch and hm.last:
                seen[hm.last["n"]] = dict(hm.last)
            return ch

        hm.take_changed = watch
        run = rig.launch(launcher, pull, ang, hold)
        _RUNS[key] = (run, sorted(seen.values(), key=lambda h: h["n"]))
    return _RUNS[key]


def _goal_hit(hits: list[dict], key: str) -> dict:
    found = [h for h in hits if h["kind"] == "piece" and h["key"] == key]
    assert len(found) == 1, hits
    return found[0]


# ---------------------------------------------------------------------------
# The table's functions
# ---------------------------------------------------------------------------


def test_envelope_and_interp() -> None:
    assert rmet._envelope([1.0, 3.0, 2.0, 5.0]) == [1.0, 3.0, 3.0, 5.0]
    assert rmet._interp(1.5, [1.0, 2.0, 4.0], [10.0, 20.0, 40.0]) == pytest.approx(15.0)
    assert rmet._interp(3.0, [1.0, 2.0, 4.0], [10.0, 20.0, 40.0]) == pytest.approx(30.0)
    # Past the ends: the line of the two end rows
    assert rmet._interp(0.0, [1.0, 2.0, 4.0], [10.0, 20.0, 40.0]) == pytest.approx(0.0)
    assert rmet._interp(5.0, [1.0, 2.0, 4.0], [10.0, 20.0, 40.0]) == pytest.approx(50.0)


@pytest.mark.parametrize("preset", [0, 1, 2, 3])
def test_force_and_speed_are_inverse(preset: int) -> None:
    rows = rmet._rows(preset)
    env = rmet._envelope(rows["force_n"])
    for v, f in zip(rows["v"], env):
        assert rmet.force_at(v, preset) == pytest.approx(f, abs=0.5)
    # Between the rows where the force grows, the speed of a force is the inverse
    for k in range(1, len(env)):
        if env[k] > env[k - 1] + 1.0:
            mid = 0.5 * (rows["v"][k - 1] + rows["v"][k])
            assert rmet.speed_for_force(rmet.force_at(mid, preset), preset) == pytest.approx(mid, abs=0.01)


def test_hurt_speed_reads_the_table() -> None:
    rows = rmet._rows(1)
    inf = [math.inf] * len(rl.PARTS)
    assert rmet.hurt_speed(inf, inf, 1) == (None, "")
    head = rl.PARTS.index("head")
    env = rmet._envelope(rows["crush"]["head"])
    k = 5
    lims = list(inf)
    lims[head] = env[k]
    v, part = rmet.hurt_speed(lims, inf, 1)
    assert part == "head"
    assert v <= rows["v"][k] + 0.01
    assert v > rows["v"][k - 1] - 0.01 or env[k - 1] >= env[k]


def test_lim_force_crosses_at_the_limit() -> None:
    assert rmet.lim_force(2000.0, 1.0) == pytest.approx(2000.0)
    assert rmet.lim_force(2000.0, 0.01) is None
    for share in (0.3, 0.7, 0.99, 1.0, 1.01, 1.4):
        lim = rmet.lim_force(2000.0, share)
        assert (2000.0 >= lim - 1e-9) == (share >= 1.0)
    assert 0.8 <= rmet.load_exp() <= 2.5


# ---------------------------------------------------------------------------
# The marks on a stage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("stage,kit", [(0, {}), (3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1})])
def test_scene_marks_are_the_kit_and_the_goal(stage: int, kit: dict) -> None:
    rig = StageRig(seed=7, preset=1)
    rig.stage(stage, kit)
    rw = rig.rw
    marks = rw.scene()["meters"]["marks"]
    hurt, part = rmet.hurt_speed(rw.limits(), rw.tear_limits(1), 1)
    assert (marks["hurt_mps"], marks["hurt_part"]) == (hurt, part)
    bare = [float(rl.PART_LIMIT_JKG[p]) for p in rl.PARTS]
    bare_t = [float(rl.TEAR_LIMIT[p]) * float(rl.TEAR_MAT_MUL.get(1, 1.0)) if p in rl.TEAR_LIMIT else math.inf for p in rl.PARTS]
    assert (marks["bare_mps"], marks["bare_part"]) == rmet.hurt_speed(bare, bare_t, 1)
    if not kit:
        # No gear: the gear's mark is the bare mark
        assert marks["hurt_mps"] == marks["bare_mps"]
    else:
        assert marks["hurt_mps"] > marks["bare_mps"]
    goal = rw.goal_next()
    assert marks["goal"] == goal.key
    assert marks["need_n"] == pytest.approx(goal.need_n, abs=0.1)
    assert marks["break_mps"] == pytest.approx(rmet.speed_for_force(goal.need_n, 1), abs=0.01)
    assert marks["v"] == rmet._rows(1)["v"]


# ---------------------------------------------------------------------------
# The table against the real sim
# ---------------------------------------------------------------------------


def test_table_force_agrees_with_a_probe_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rl, "LEVELS", rl.LEVELS)  # the probe changes the stages: put them back after
    hit = mil.one(1, 14.0, 1.0, 4.0)
    assert hit is not None
    assert hit["force_n"] == pytest.approx(rmet.force_at(hit["v"], 1), rel=0.10)


def test_a_bare_hit_under_the_mark_does_not_hurt_and_one_over_it_does(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rl, "LEVELS", rl.LEVELS)
    rig = StageRig(seed=7, preset=1)
    rig.stage(0, {})
    marks = rig.rw.meter_marks()
    bare_mps, part = marks["bare_mps"], marks["bare_part"]
    assert part == "head"
    lim = float(rl.PART_LIMIT_JKG["head"])
    under = mil.one(1, 0.8 * bare_mps, 1.0, 4.0)
    over = mil.one(1, 1.2 * bare_mps, 1.0, 10.0)
    assert under is not None and over is not None
    assert under["crush"]["head"] < lim
    assert over["crush"]["head"] >= lim


# ---------------------------------------------------------------------------
# The hits of real runs
# ---------------------------------------------------------------------------


def test_the_card_shows_the_goal_hit_and_not_a_harder_landing() -> None:
    # The clear: the landing after the door (1.2 kN) is about as hard as the door's hit
    run, hits = _run(CLEAR)
    assert run["meters"]["hit"]["key"] == "door"
    assert run["meters"]["hit"]["broke"] is True
    run, hits = _run(SOFT_BRICKS)
    assert run["meters"]["hit"]["key"] == "bricks"


@pytest.mark.parametrize("case,goal,breaks", [(KO_WALL, "bricks", True), (SOFT_BRICKS, "bricks", False), (CLEAR, "door", True)])
def test_a_goal_hit_shows_the_goals_own_force(case: tuple, goal: str, breaks: bool) -> None:
    run, hits = _run(case)
    g = next(x for x in run["goals"] if x["key"] == goal)
    h = _goal_hit(hits, goal)
    assert h["force_n"] == pytest.approx(g["force_n"], abs=0.1)
    assert h["need_n"] == pytest.approx(g["need_n"], abs=0.1)
    assert h["broke"] is bool(g["met"]) is breaks
    assert (h["force_n"] >= h["need_n"]) is breaks


@pytest.mark.parametrize("case", [KO_WALL, TORN_ARM])
def test_a_hit_that_hurt_him_passes_his_mark(case: tuple) -> None:
    run, hits = _run(case)
    h = _goal_hit(hits, "bricks")
    assert run["result"] in ("ko", "pop")
    # The struck part is the part that gave out, at the share at which it gave
    assert h["part"] == run["part"]
    assert h["share"] == pytest.approx(run["part_share"], abs=0.002)
    assert h["force_n"] >= h["lim_n"]


def test_a_hit_that_did_not_hurt_him_stays_under_his_mark() -> None:
    run, hits = _run(SOFT_BRICKS)
    assert run["result"] not in ("ko", "pop")
    for h in hits:
        assert h["share"] < 1.0
        assert h["lim_n"] is None or h["force_n"] < h["lim_n"]


@pytest.mark.parametrize("case", [KO_WALL, TORN_ARM, SOFT_BRICKS, CLEAR])
def test_the_runs_meters_are_its_top_speed_and_the_hit_that_decided_it(case: tuple) -> None:
    run, hits = _run(case)
    m = run["meters"]
    assert m["top_speed_mps"] == pytest.approx(run["measures"]["top_speed_mps"], abs=0.01)
    assert hits
    # The hardest hit that hurt him, else the hardest hit on a goal, else the hardest hit
    hurt = [h for h in hits if h["share"] >= 1.0]
    on_goal = [h for h in hits if h["need_n"] > 0.0]
    want = max(hurt or on_goal or hits, key=lambda h: h["force_n"])
    assert m["hit"] == want
    assert m["marks"]["hurt_mps"] is not None
    for h in hits:
        # Each hit of the meter: enough force, a goal hit, or a part near its limit
        assert h["force_n"] >= rmet.HIT_MIN_N or h["share"] >= rmet.HIT_MIN_SHARE or h["kind"] == "piece"


# ---------------------------------------------------------------------------
# The marks of each pose (ship-3-ui, 2026-12-09: the marks follow the pose that the player holds)
# ---------------------------------------------------------------------------


def test_each_pose_has_a_table_and_its_own_hurt_mark() -> None:
    assert set(rmet.poses_known()) == set(rmet.POSES)
    inf = [math.inf] * len(rl.PARTS)
    lims = [float(rl.PART_LIMIT_JKG[p]) for p in rl.PARTS]
    tears = [float(rl.TEAR_LIMIT[p]) if p in rl.TEAR_LIMIT else math.inf for p in rl.PARTS]
    plain = rmet.hurt_speed(lims, tears, 1)
    braced = rmet.hurt_speed(lims, tears, 1, "brace")
    # A stiff body takes a hit in his own parts: the brace hurts him at a lower speed
    assert braced[0] is not None and plain[0] is not None and braced[0] < plain[0] - 2.0
    for pose in rmet.POSES:
        rows = rmet._rows(1, pose)  # the measured speeds of the hits (each launch speed less the air)
        assert len(rows["v"]) == len(rmet._rows(1)["v"]) and all(b > a for a, b in zip(rows["v"], rows["v"][1:])), pose
        assert rmet.hurt_speed(inf, inf, 1, pose) == (None, "")


def test_the_marks_of_a_pose_take_its_hurt_and_its_gain_on_a_goal() -> None:
    class Goal:
        key = "gong"
        need_n = 5200.0

    lims = [float(rl.PART_LIMIT_JKG[p]) for p in rl.PARTS]
    tears = [float(rl.TEAR_LIMIT[p]) if p in rl.TEAR_LIMIT else math.inf for p in rl.PARTS]
    m = rmet.marks(lims, tears, lims, tears, 1, Goal(), 1.0, ("spread", "brace", "nothing"), {"brace": 2.0})
    assert set(m["poses"]) == {"spread", "brace"}  # a pose with no table has no marks
    b = m["poses"]["brace"]
    assert (b["hurt_mps"], b["hurt_part"]) == rmet.hurt_speed(lims, tears, 1, "brace")
    # Its goal: the hit counts 2 times, on the table with no pose (the goal's measure: an impulse)
    assert b["break_mps"] == pytest.approx(rmet.speed_for_force(5200.0 / 2.0, 1), abs=0.01)
    assert b["force_n"] == [pytest.approx(2.0 * f, abs=0.1) for f in m["force_n"]] and b["v"] == m["v"]
    # (With no gear a braced hit hurts him long before it rings a gong: the Gong lends its kit.
    # tests/server/test_range_poses.py checks the window there.)
    assert b["hurt_mps"] < m["hurt_mps"]
    s = m["poses"]["spread"]
    assert s["break_mps"] == m["break_mps"] and s["force_n"] == m["force_n"]
    assert (s["hurt_mps"], s["hurt_part"]) == rmet.hurt_speed(lims, tears, 1, "spread")
    # No pose asked: no pose marks (the page then keeps the marks with no pose)
    assert "poses" not in rmet.marks(lims, tears, lims, tears, 1, Goal())
