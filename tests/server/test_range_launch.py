"""The hurt zone of the launchers (server/range_launch.py) against the real sim.

The zone is the part of the pull where the launch itself hurts Boop with the gear that he wears.
The page draws it on the launcher's gauge, and the card's offers read it. It joins a measured load
table (server/range_launch_load.json, made by tests/server/measure_launch_load.py) with the sim's
own limits. These tests hold it to the sim: they launch the real sim at both sides of the zone's
edge. They fail when the solver, a launcher's speed or a limit changes and the file is old: run the
measure tool again.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import measure_launch_load as mll  # noqa: E402
from range_rig import StageRig  # noqa: E402

from server import range_launch as rlaunch  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import range_world as rwm  # noqa: E402
from server import room_build  # noqa: E402

GEAR_KEYS = ("helmet", "kneepads", "chestpad")


def factors(kit: dict[str, int]) -> dict[str, float]:
    return rp.gear_factors({k: kit.get(k, 0) for k in GEAR_KEYS})


def speed(launcher: str, kit: dict[str, int]) -> float:
    return rp.kit_value(launcher, kit.get(launcher, 0))


@pytest.fixture(scope="module", autouse=True)
def _the_range_kinds_leave_with_this_file() -> Iterator[None]:
    """The rigs of this file live for the whole file, so they register the Range's piece kinds
    before the clean-up of conftest.py takes its picture of the kinds. This puts the kinds back at
    the end of the file: the room builder's tests then see the room's kinds only."""
    kinds = {k: dict(v) for k, v in room_build.KINDS.items()}
    ids = dict(room_build.KIND_IDS)
    yield
    room_build.KINDS.clear()
    room_build.KINDS.update(kinds)
    room_build.KIND_IDS.clear()
    room_build.KIND_IDS.update(ids)


@pytest.fixture(scope="module")
def rig() -> StageRig:
    return StageRig()


def test_the_file_covers_each_launcher_tier_each_material_and_the_aim_range() -> None:
    data = rlaunch._data()
    assert data["parts"] == list(rl.PARTS)
    assert data["pull"][-1] == 1.0 and data["pull"][0] <= 0.3
    for launcher, (lo, hi) in (("sling", (0.0, 85.0)), ("cannon", (-30.0, 45.0))):
        for value, _price in rp.KIT[launcher]["tiers"]:
            if float(value) <= 0.0:
                continue
            for preset in (0, 1, 2, 3):
                rows = rlaunch.load_rows(launcher, float(value), preset)
                angles = [r["angle_deg"] for r in rows]
                assert len(rows) >= 3 and angles[0] <= lo and angles[-1] >= hi, f"{launcher} {value} preset {preset}: {angles}"
                for r in rows:
                    assert len(r["crush"]) == len(r["tear"]) == len(data["pull"])
    # A launcher speed that the file does not hold has no zone (the page then shows no zone)
    assert rlaunch.launch_zone("sling", 19.3) is None
    assert rlaunch.safe_speed("cannon", 99.0) is None


def test_the_risk_part_starts_at_a_load_step_of_the_sim() -> None:
    # The gear sparks from this share of a limit (range_world.LOAD_STEPS): the gauge warns from the same share
    assert rlaunch.RISK_SHARE in rwm.LOAD_STEPS
    assert 0.9 < rlaunch.MARGIN <= 1.0


@pytest.mark.parametrize("kit", [{}, {"helmet": 1}, {"helmet": 2, "kneepads": 1, "chestpad": 1}, {"helmet": 3, "kneepads": 3, "chestpad": 3}])
def test_the_limits_of_a_kit_are_the_worlds_own(rig: StageRig, kit: dict[str, int]) -> None:
    """``limits_of`` and ``tear_limits_of`` serve a kit that he does not wear yet (the card's
    offers). They must give what the world gives for the kit that he wears."""
    rig.stage(0, kit)
    rw = rig.rw
    assert np.allclose(rw.limits(), rlaunch.limits_of(factors(kit)))
    for preset in (0, 1, 2, 3):
        mine = np.array(rlaunch.tear_limits_of(factors(kit), preset))
        world = np.array(rw.tear_limits(preset), dtype=float)
        fin = np.isfinite(world)
        assert np.array_equal(fin, np.isfinite(mine)) and np.allclose(world[fin], mine[fin]), preset
    # The world sends the zone of the kit that he wears, for the material now
    sent = rw.kit_json()["launch_zone"]
    assert sent["sling"] == rlaunch.launch_zone("sling", rw.power_mps("sling"), factors(kit), rw._preset)
    assert set(sent["sling"]) == {"risk", "hurt", "part", "safe_mps", "whole", "angles"}


def test_body_gear_shrinks_the_zone_and_a_stronger_launcher_grows_it() -> None:
    for launcher in ("sling", "cannon"):
        tiers = [float(v) for v, _p in rp.KIT[launcher]["tiers"] if float(v) > 0.0]
        for g in range(4):
            gear = factors({"helmet": g, "kneepads": g, "chestpad": g})
            hurts = [rlaunch.launch_zone(launcher, v, gear)["hurt"] for v in tiers]
            assert all(b <= a + 1e-9 for a, b in zip(hurts, hurts[1:])), f"{launcher} gear {g}: a stronger tier has a larger zone: {hurts}"
        for v in tiers:
            hurts = [rlaunch.launch_zone(launcher, v, factors({"helmet": g, "kneepads": g, "chestpad": g}))["hurt"] for g in range(4)]
            assert all(b >= a - 1e-9 for a, b in zip(hurts, hurts[1:])), f"{launcher} {v}: more gear has a smaller zone: {hurts}"
            z = rlaunch.launch_zone(launcher, v)
            assert 0.0 < z["risk"] <= z["hurt"] <= 1.0 and z["safe_mps"] == pytest.approx(z["hurt"] * v, abs=0.01)
    # The free kit: the launch of a new player hurts him near the top of the pull, not in its middle
    free = rlaunch.launch_zone("sling", 18.0)
    assert 0.7 < free["hurt"] < 0.95 and not free["whole"] and free["part"] == "torso"
    # The zone of an aim is a straight line between the measured angles next to it
    z = rlaunch.launch_zone("cannon", 34.0, factors({"chestpad": 1}))
    (a0, _r0, h0), (a1, _r1, h1) = z["angles"][0], z["angles"][1]
    mid = rlaunch.launch_zone("cannon", 34.0, factors({"chestpad": 1}), angle_deg=0.5 * (a0 + a1))
    assert mid["hurt"] == pytest.approx(0.5 * (h0 + h1), abs=1e-3)
    assert z["hurt"] == pytest.approx(min(a[2] for a in z["angles"]), abs=1e-4)


# launcher, kit, the aim's angle (between the measured angles), material
EDGE_CASES = [
    ("sling", {}, 20.0, 1),  # a new player on stage 1
    ("sling", {"sling": 1, "helmet": 1}, 65.0, 1),
    ("sling", {"sling": 2, "helmet": 1, "kneepads": 1, "chestpad": 1}, 30.0, 1),
    # The cannon's zones since the hurt window (range_levels.LAUNCH_HOLD): a strong coil with light gear
    ("cannon", {"cannon": 2}, 20.0, 1),  # the Heavy Coil with no body gear
    ("cannon", {"cannon": 2, "helmet": 1, "chestpad": 1}, -6.0, 1),  # bare legs
    ("cannon", {"cannon": 3, "helmet": 2, "kneepads": 1, "chestpad": 1}, -6.0, 1),  # the play-through's kit: its 0.8 is under the zone now
    ("cannon", {"cannon": 4, "helmet": 2, "kneepads": 1, "chestpad": 2}, 5.0, 1),
    ("cannon", {"cannon": 4, "helmet": 2, "kneepads": 1, "chestpad": 1}, 28.0, 1),
    ("cannon", {"cannon": 3, "helmet": 1, "kneepads": 1, "chestpad": 1}, 20.0, 3),  # another material
    ("sling", {"sling": 1}, 45.0, 0),
]
STEP = 0.04  # a pull this far under the zone's edge leaves him whole
DEEP = 0.12  # a pull this far in the zone hurts him (the zone starts with a reserve: range_launch.MARGIN)


@pytest.fixture(scope="module")
def rigs() -> dict[int, StageRig]:
    return {}


@pytest.mark.parametrize("launcher,kit,angle,preset", EDGE_CASES)
def test_a_launch_under_the_zone_leaves_him_whole_and_a_launch_in_it_hurts_him(
    rigs: dict[int, StageRig], launcher: str, kit: dict[str, int], angle: float, preset: int
) -> None:
    if preset not in rigs:
        rigs[preset] = StageRig()
        mll.set_preset(rigs[preset], preset)
    rig = rigs[preset]
    zone = rlaunch.launch_zone(launcher, speed(launcher, kit), factors(kit), preset, angle_deg=angle)
    assert zone is not None and zone["hurt"] < 1.0, f"the case has a zone: {zone}"
    under = mll.launch_load(rig, launcher, zone["hurt"] - STEP, angle, kit)
    assert under["gave"] == [], f"a pull of {zone['hurt'] - STEP:.3f} is under the zone ({zone['hurt']:.3f}) and hurt him: {under['gave']}"
    deep = min(1.0, zone["hurt"] + DEEP)
    inside = mll.launch_load(rig, launcher, deep, angle, kit)
    assert inside["gave"], f"a pull of {deep:.3f} is in the zone ({zone['hurt']:.3f}) and left him whole"
    # The risk part is under the zone, and a launch at its start leaves him whole
    assert zone["risk"] <= zone["hurt"]


def test_a_launcher_with_no_zone_leaves_him_whole_at_a_full_pull(rigs: dict[int, StageRig]) -> None:
    if 1 not in rigs:
        rigs[1] = StageRig()
        mll.set_preset(rigs[1], 1)
    kit = {"cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 1}
    zone = rlaunch.launch_zone("cannon", 18.0, factors(kit))
    assert zone["whole"] and zone["hurt"] == 1.0
    for angle in (-20.0, 10.0, 40.0):
        assert mll.launch_load(rigs[1], "cannon", 1.0, angle, kit)["gave"] == []


UNDER = 0.04  # a clear pull this far under the red part is easy to find on the gauge


def test_each_stage_clears_with_a_pull_under_the_red_part_of_its_own_kit() -> None:
    """The gauge must leave a way to win. With the kit that a stage was built for, the stage clears
    with a pull under the red part, and the launch leaves him whole (the real sim). The pull is the
    stage's clear launch, or a pull under the red part when that launch is at its edge."""
    rig = StageRig()
    for index, row in enumerate(rl.LEVELS):
        t = row["tests"]
        launcher, pull, angle, hold = t["clear"][:4]
        kit = dict(t.get("kit", {}))
        zone = rlaunch.launch_zone(launcher, speed(launcher, kit), factors(kit), angle_deg=float(angle))
        assert zone is not None, row["key"]
        low = min(float(pull), round(zone["hurt"] - UNDER, 3))
        rig.stage(index, kit)
        run = rig.launch(launcher, low, float(angle), hold)
        assert run.get("result") == "clear" and not run.get("gave"), (
            f"{row['key']}: a pull of {low} (red from {zone['hurt']:.3f}) clears the stage: {run.get('result')} {run.get('gave')}"
        )


def test_a_launcher_that_makes_his_pull_a_knock_out_goes_after_the_gear() -> None:
    """The play-through of 2026-12-08: the card offered the Super Coil to a player with the Puffy
    Vest. After the buy, the pull that worked (0.8) knocked him out at the launch. Since the hurt
    window (range_levels.LAUNCH_HOLD) the Super Coil leaves that pull whole and the card offers it.
    The next coil (the Comet Coil) still puts that pull in the red zone of his legs."""
    lv = {"sling": 1, "cannon": 2, "helmet": 2, "kneepads": 1, "chestpad": 1}
    last = {"pull": 0.8, "angle_deg": -6.0}
    coil = rp.launcher_use(lv, "cannon", last)
    assert coil["use"] and coil["grows"] and not coil["pull_hurt"] and coil["held"] == ""
    # With the Super Coil: the Comet Coil gives no more whole speed, and his pull is a knock-out with it
    lv3 = {**lv, "cannon": 3}
    use = rp.launcher_use(lv3, "cannon", last)
    assert use == {**use, "use": False, "grows": False, "pull_hurt": True, "held": "kneepads"}
    assert use["safe_next"] < rp.USE_GAIN * use["safe_now"]
    # A soft pull stays whole with the tier: the launcher gives him more speed at his own pull
    soft = rp.launcher_use(lv3, "cannon", {"pull": 0.5, "angle_deg": -6.0})
    assert soft["use"] and not soft["pull_hurt"] and soft["held"] == ""
    # No pull known: the rule takes a pull at the edge of his zone
    assert rp.launcher_use(lv3, "cannon")["use"] is False
    # With the Spring Guards his body is the limit: the chest pad holds the tier back
    guards = rp.launcher_use({**lv3, "kneepads": 2}, "cannon", last)
    assert not guards["use"] and guards["held"] == "chestpad"
    # With the Spring Guards and the Stunt Armor the fastest whole launch grows: the tier is of use
    both = rp.launcher_use({**lv3, "kneepads": 2, "chestpad": 2}, "cannon", last)
    assert both["use"] and both["grows"] and not both["pull_hurt"] and both["safe_next"] > both["safe_now"]
    assert rp.launcher_use(lv, "helmet") is None and rp.launcher_use({**lv, "cannon": 4}, "cannon") is None

    # The card and the shop: the kneepads come before the coil, and the coil's row says what holds it
    p = rp.RangeProgress(cleared={f"s{i}": 1 for i in range(1, 6)})
    p.levels.update(lv3)
    p.settle({"level": "s6", "result": "weak", "share": 0.6, "launcher": "cannon", "measures": {"distance_m": 20.0},
              "launch": {"pull": 0.8, "angle_deg": -6.0}})
    offers = p.next_buys(9999.0, n=9)
    keys = [o["key"] for o in offers]
    assert keys.index("kneepads") < keys.index("cannon"), keys
    comet = next(o for o in offers if o["key"] == "cannon")
    assert comet["use"] is False and comet["held"] == "kneepads"
    row = next(r for r in p.payload(9999.0)["kit"] if r["key"] == "cannon")
    assert row["use"]["use"] is False and row["use"]["held"] == "kneepads"
    assert next(r for r in p.payload(9999.0)["kit"] if r["key"] == "helmet")["use"] is None
    # With the armor and the guards the coil is of use
    p.levels.update({"chestpad": 2, "kneepads": 2})
    assert next(o for o in p.next_buys(9999.0, n=9) if o["key"] == "cannon")["use"] is True


def test_the_run_says_if_he_passed_the_goal_over_it_or_under_it(rig: StageRig) -> None:
    """The card said "flew past the glass" for a flight under it (the play-through of 2026-12-08)."""
    rig.stage(1, {"helmet": 1})
    rw = rig.rw
    glass = next(g for g in rw.pieces.goals() if g.key == "glass")
    assert glass.y0 < glass.y1 and glass.y0 > 1.0, "the skylight's glass is up in the air"
    mid = 0.5 * (glass.y0 + glass.y1)
    run = SimpleNamespace(cross_y={"glass": mid - 1.0})
    assert rw._passed(run, "over", "glass") == "under"
    run.cross_y["glass"] = mid + 1.0
    assert rw._passed(run, "over", "glass") == "over"
    assert rw._passed(run, "short", "glass") == "" and rw._passed(SimpleNamespace(cross_y={}), "over", "glass") == ""
    # A real flight past the glass: the run has the side, and ``why`` stays "over" (the scripted players read it)
    rig.stage(1, {"helmet": 3, "sling": 2, "chestpad": 3, "kneepads": 3})
    last = rig.launch("sling", 0.9, 55.0)
    assert (last["result"], last["why"], last["piece"]) == ("weak", "over", "glass"), last
    assert last["passed"] == "over"


def test_the_run_says_too_high_when_he_hits_the_wall_over_the_door(rig: StageRig) -> None:
    """A harder pull on stage 1 hit the concrete over the door, and the card said "Short: Boop did
    not reach the door" (the play-through of 2026-12-09). The run keeps his height where he came to
    the goal: over its top, the run says "high". ``why`` stays "short"."""
    rig.stage(0, {"helmet": 1})
    rw = rig.rw
    door = next(g for g in rw.pieces.goals() if g.key == "door")
    run = SimpleNamespace(cross_y={}, near_y={"door": door.y1 + 0.4})
    assert rw._passed(run, "short", "door") == "high"
    run.near_y["door"] = door.y1 - 0.4
    assert rw._passed(run, "short", "door") == ""
    assert rw._passed(SimpleNamespace(cross_y={}, near_y={}), "short", "door") == ""
    # A real flight into the wall over the door, and a low one that lands short of it
    rig.stage(0, {"helmet": 3, "chestpad": 3, "kneepads": 3})
    hit = None
    for angle in (35.0, 40.0, 45.0):
        last = rig.launch("sling", 0.75, angle)
        if last["result"] == "weak" and last["why"] == "short" and last["passed"] == "high":
            hit = last
            break
    assert hit is not None, "no launch hit the wall over the door"
    low = rig.launch("sling", 0.2, 10.0)
    assert (low["why"], low["passed"]) == ("short", ""), low
