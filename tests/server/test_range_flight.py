"""Fast unit tests for Step 1b flight model, Brick Viaduct, Open Field, and 1 km soundness."""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from server import range_flight as rf  # noqa: E402
from server import range_world as RW  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

DT = 1.0 / 300.0


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class _Rig:
    def __init__(self, seed: int = 7, preset: int = 1, full_kit: bool = True) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.cmd("set_preset", {"preset": preset})
        self.cmd("range", {"on": True})
        if full_kit:
            # The kit of the flight proofs, and each course open (a player's courses open by his clears)
            self.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, "open": 6})
        self.step(1)

    def cmd(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.tb.apply_command(name, args or {}, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            self.tb.step(5, DT, self.frame, self.t, busy_cb=_nob)
            self.frame += 1
            self.t += 5 * DT

    @property
    def rw(self) -> RW.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]


def test_hello_exposes_courses_and_glide_tiers_without_changing_six_stages() -> None:
    r = _Rig()
    h = r.tb.range_hello()
    assert len(h["levels"]) == 6
    keys = [c["key"] for c in h["courses"]]
    # (the stages of the poses come after the Greenhouse: tests/server/test_range_pops.py)
    # (and the two open stages after them: tests/server/test_range_open.py)
    # (and the six wrecking courses after them: server/wreck_courses.py, tests/server/test_wreck.py)
    assert keys == ["viaduct", "field", "greenhouse", "updraft", "wallkick", "gong", "float", "backdoor", "highpad", "rampart", "longhall",
                    "w1", "w2", "w3", "w4", "w5", "w6"]
    assert [g["name"] for g in h["glide_tiers"]] == ["Bare", "Paper Wings", "Stunt Glider", "Comet Wing"]
    v = h["courses"][0]
    # The courses use the player's own kit and pay (2026-12-08): no free loadout
    assert v["free_kit"] is False and v["no_pay"] is False and v["endless"] is False
    assert v["opens_after"] == 6
    assert any(o["kind"] == "fan" for o in v["objects"])
    f = h["courses"][1]
    assert f["endless"] is True and f["no_pay"] is False and f["field_section_m"] == rf.FIELD_SECTION_M
    # The field is Your Track (2026-12-10, server/machine.py): open from the start
    assert f["opens_after"] == 0


def test_your_track_opens_at_once_a_course_waits_for_its_stages_and_each_uses_the_players_kit() -> None:
    r = _Rig(full_kit=False)
    # (a new player has no gear and no pose: the poses are rows of the kit, 2026-12-09)
    bare = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, "rail": 0,
            "booster": 0, "pose_spread": 0, "pose_ball": 0, "pose_brace": 0, "pose_air": 0}
    assert r.rw.kit_json()["tiers"] == bare
    # Your Track (the field) opens at once for a new player (2026-12-10, server/machine.py)
    assert r.cmd("range_level", {"course": "field"}).ok and r.rw.course == "field"
    assert r.rw.free_kit is False and r.rw.kit_json()["tiers"] == bare
    assert r.cmd("range_level", {"course": ""}).ok
    prog = r.rw.wallet.progress
    prog.cleared.update({"s1": 1, "s2": 1})
    prog.levels["glide"] = 1
    r.rw.sync_kit()
    assert not r.cmd("range_level", {"course": "viaduct"}).ok  # stage 7: it needs all six
    assert r.cmd("range_level", {"course": "field"}).ok
    # The player's kit: the free Spring Cannon of stage 2, and the wings that he bought
    assert r.rw.free_kit is False and r.rw.launcher == "cannon"
    assert r.rw.kit_json()["tiers"] == {**bare, "cannon": 1, "glide": 1}
    assert r.rw.glide_tier == 1
    # The wings act on the long courses only: a short stage keeps the flight of its windows
    assert r.cmd("range_level", {"level": 0}).ok
    assert r.rw.course == "" and r.rw.glide_tier == 0
    assert r.rw.kit_json()["tiers"]["glide"] == 1


def test_the_long_band_is_the_slings_top_tier() -> None:
    r = _Rig()
    assert r.rw.kit_json()["sling_level"] == 3
    assert r.cmd("range_level", {"course": "viaduct", "launcher": "sling"}).ok
    assert r.rw.pull_length_m() == pytest.approx(rf.SLING_LONG_STROKE_M)


def test_tuck_and_spread_diverge_within_first_second() -> None:
    r = _Rig()
    assert r.cmd("range_level", {"course": "viaduct", "launcher": "cannon"}).ok
    a = math.radians(10.0)

    assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.85, "launcher": "cannon"}).ok
    r.step(60)
    y_tuck = float(r.rw._com[1])
    v_tuck = float(np.linalg.norm(r.rw._vcom))

    assert r.cmd("range_again", {}).ok
    assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.85, "launcher": "cannon"}).ok
    r.step(9)
    assert r.cmd("range_hold", {"on": True}).ok
    r.step(51)
    y_spread = float(r.rw._com[1])
    v_spread = float(np.linalg.norm(r.rw._vcom))
    lift_spread = float(r.rw.air.glide_n)

    assert y_spread - y_tuck > 0.6, (y_tuck, y_spread)
    assert abs(v_spread - v_tuck) > 2.0, (v_tuck, v_spread)
    assert lift_spread > 20.0, lift_spread


def test_viaduct_mid_flight_again_is_bit_equal() -> None:
    r = _Rig()
    assert r.cmd("range_level", {"course": "viaduct", "launcher": "cannon"}).ok
    a = math.radians(24.0)

    def fly_80() -> tuple[np.ndarray, np.ndarray]:
        assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.85, "launcher": "cannon"}).ok
        r.step(40)
        assert r.cmd("range_hold", {"on": True}).ok
        r.step(40)
        return r.body.pos.copy(), r.body.vel.copy()

    p0, v0 = fly_80()
    assert r.cmd("range_again", {}).ok
    p1, v1 = fly_80()
    assert np.array_equal(p0, p1) and np.array_equal(v0, v1)


def test_open_field_streams_sections_and_stays_sound_at_1km() -> None:
    r = _Rig()
    assert r.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
    assert r.rw._field_sec == 0
    # Place Boop at 1 km and verify sound rest + volume + zero inverted tets
    wx = r.rw.open_x + 1000.0
    assert r.cmd("test_place", {"pos": [wx, 0.0, 0.0], "rest": True}).ok
    r.step(90)
    vmax = float(np.sqrt(np.einsum("ij,ij->i", r.body.vel, r.body.vel).max()))
    vols = _tet_signed_volumes(r.body.pos, r.tb._asset.tets)
    vol_ratio = float(vols.sum()) / float(r.tb._asset.rest_volume)
    assert vmax < 0.05, vmax
    assert vol_ratio > 0.98, vol_ratio
    assert int(np.count_nonzero(vols < 0.0)) == 0


def test_open_field_hurt_run_ends_at_rest_sets_no_best_and_the_ground_holds_in_the_tally() -> None:
    """2026-12-08: a knocked-out run ended 1 s after the break (28 m) while the limp body flew on to
    88 m and the bar counted on; it also set "Best 28 m". Now the run ends where he rests (one
    distance for the bar and the card), sets no best, and the Field's window slides after the run."""
    r = _Rig()
    assert r.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
    rw = r.rw
    a = math.radians(26.0)
    assert r.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.9, "launcher": "cannon"}).ok
    r.step(45)
    assert rw.phase == "flight" and rw.run is not None
    # A knock-out in the air (the head gives out), as _body_tick sets it
    run = rw.run
    run.gave.append(0)
    run.gave_how[0] = "crush"
    run.gave_share[0] = 1.2
    run.gave_when[0] = "flight"
    run.fail_s = 0.0
    run.ko = True
    rw.limp = True
    t_break = run.time_s
    assert rw.scene()["run"]["hurt"] is True
    x0 = float(rw.launch_point()[0])
    for _ in range(int(16.0 * 60)):
        r.step(1)
        if rw.phase != "flight":
            break
    assert rw.phase == "tally"
    last = rw.last_run
    assert last["result"] in ("ko", "pop"), last["result"]
    dist = float(last["measures"]["distance_m"])
    # The run went on past the old end (1 s after the break) unless he rested sooner, and it ended
    # at rest or at the cap
    held = float(last["time_s"]) - t_break
    assert held <= rf.LONG_FAIL_END_S + 0.05, held
    # One truth: he lies near the run's distance and stays there
    x_end = float(rw._com[0]) - x0
    assert dist >= x_end - 2e-3 and dist - x_end < 3.0, (dist, x_end)
    r.step(60)
    assert abs((float(rw._com[0]) - x0) - x_end) < 2.0
    # A hurt run sets no best
    assert rw.field_best_m == 0.0
    assert rw.scene()["field_best_m"] == 0.0
    # A body that moves on in the tally never leaves the ground. The Far Field (2026-12-09): past the
    # yard the ground is the Far Field's bands at each distance (server/range_far.py), so the window
    # of the yard's pieces stays where it is. (Before, the window of sections moved with him.)
    floor_y = float(rw.room_min[1])
    r.body.pos[:, 0] += 250.0
    r.step(90)
    # (Your Track, 2026-12-10: the yard has no sections now, and the window stays at the pier's one)
    assert rf.FIELD_YARD_SECTIONS == 0 and rw._field_sec <= 1, rw._field_sec
    assert float(r.body.pos[:, 1].min()) > floor_y - 0.05 and float(rw._com[1]) - floor_y < 1.5
    # A whole run sets the best when it ends: its own distance, the card's
    assert r.cmd("range_again", {}).ok
    r.step(10)
    b = math.radians(30.0)
    assert r.cmd("range_launch", {"dir": [math.cos(b), math.sin(b)], "pull": 0.35, "launcher": "cannon"}).ok
    for _ in range(int(40.0 * 60)):
        r.step(1)
        if rw.phase == "tally":
            break
    last = rw.last_run
    assert last["result"] == "field", last["result"]
    assert abs(rw.field_best_m - float(last["measures"]["distance_m"])) < 2e-3


def test_brick_viaduct_full_proof_both_launchers() -> None:
    """Job 1: Run the Brick Viaduct proof inside pytest for both launchers (cannon & sling) plus Rubber recipe."""
    import range_flight_proof as rfp  # noqa: E402

    rep = rfp.prove_viaduct_full(fast=True)
    assert rep["viaduct_cannon"]["ok"], rep["viaduct_cannon"]
    assert rep["viaduct_sling_long"]["ok"], rep["viaduct_sling_long"]
    assert rep["viaduct_rubber_recipe"]["ok"], rep["viaduct_rubber_recipe"]
    assert rep["ok"]
