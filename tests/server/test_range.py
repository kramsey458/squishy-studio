"""The Range (docs/GAME.md "The Range", docs/PROTOCOL.md section 10) on the CPU stand-in."""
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

from economy_sim import Player, make_core  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import range_world as RW  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

DT = 1.0 / 300.0


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class _Rig:
    def __init__(self, *, gravity: str = "normal", range_on: bool = True, seed: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.events: list[Any] = []
        if gravity != "normal":
            self.cmd("set_gravity", {"mode": gravity})
        if range_on:
            self.cmd("range", {"on": True})
        self.m = np.asarray(self.tb._asset.vert_mass, dtype=np.float64)

    def cmd(self, name: str, args: dict[str, Any]) -> Any:
        return self.tb.apply_command(name, args, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            out = self.tb.step(5, DT, self.frame, self.t, busy_cb=_nob)
            self.events.extend(out.events)
            self.frame += 1
            self.t += 5 * DT

    @property
    def rw(self) -> RW.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def momentum(self) -> np.ndarray:
        return self.m @ self.body.vel.astype(np.float64)

    def launch(self, speed: float, angle_deg: float) -> None:
        a = math.radians(angle_deg)
        assert self.cmd("test_place", {"pos": [0.6, 0.0, 0.0], "rest": True}).ok
        assert self.cmd("test_launch", {"vel": [speed * math.cos(a), speed * math.sin(a), 0.0]}).ok


def test_hello_reports_limits_and_the_range() -> None:
    core = make_core()
    hello = core.hello_payload()
    lim = hello["limits"]
    assert lim["range_launch_max_mps"] >= 40.0
    assert lim["prop_speed_max_mps"] > 0.0 and lim["prop_mass_max_kg"] > 0.0
    rng = hello["range"]
    assert rng["signs_m"] == [10, 25, 50, 100, 150, 250, 400, 600, 1000]
    assert set(rng["measures"]) == set(RW.MEASURES)
    assert "fan" in rng["objects"] and "bouncer" in rng["objects"]
    assert core.scene_payload()["range"]["on"] is False


def test_a_run_starts_when_boop_leaves_the_room_and_ends_with_a_tally() -> None:
    core = make_core()
    p = Player(core)
    assert p.command({"cmd": "range", "on": True}).get("ok")
    assert core.scene_payload()["range"]["phase"] == "room"
    assert p.command({"cmd": "test_place", "pos": [0.6, 0.0, 0.0], "rest": True}).get("ok")
    assert p.command({"cmd": "test_launch", "vel": [9.0, 5.0, 0.0]}).get("ok")
    p.wait(0.5)
    sc = core.scene_payload()["range"]
    assert sc["phase"] == "flight" and "run" in sc
    p.wait(30.0)
    sc = core.scene_payload()["range"]
    assert sc["phase"] == "tally"
    last = sc["last_run"]
    assert set(last["measures"]) == set(RW.MEASURES)
    assert last["measures"]["distance_m"] > 3.0
    assert last["measures"]["air_time_s"] > 0.3
    assert sc["best"]["distance_m"] == last["measures"]["distance_m"]
    # Again: Boop back in the room, the objects and the best stay
    assert p.command({"cmd": "range_place", "kind": "fan", "x": 20.0}).get("ok")
    assert p.command({"cmd": "range_again"}).get("ok")
    sc = core.scene_payload()["range"]
    assert sc["phase"] == "room" and len(sc["objects"]) == 1 and sc["best"]["distance_m"] > 3.0
    com_x = float(core.backend._bodies[0].pos[:, 0].mean())
    assert com_x < core.backend._range.open_x


def test_range_events_start_bounce_end() -> None:
    r = _Rig()
    r.launch(12.0, 30.0)
    while r.t < 40.0 and r.rw.phase != "tally":
        r.step()
    kinds = [e.a for e in r.events if e.type == RW.EV_RANGE]
    assert kinds[0] == RW.RANGE_EV_START and kinds[-1] == RW.RANGE_EV_END
    assert kinds.count(RW.RANGE_EV_BOUNCE) == r.rw.last_run["measures"]["bounces"]
    end = [e for e in r.events if e.type == RW.EV_RANGE and e.a == RW.RANGE_EV_END][0]
    assert end.b == r.rw.last_run["id"]
    assert abs(end.magnitude - r.rw.last_run["measures"]["distance_m"]) < 1e-3


def test_end_run_by_tap_and_leave() -> None:
    r = _Rig()
    r.launch(15.0, 40.0)
    r.step(30)
    assert r.rw.phase == "flight"
    assert r.cmd("range_end", {}).ok
    assert r.rw.phase == "tally" and r.rw.last_run["end"] == "tap"
    out = r.cmd("range", {"on": False})
    assert out.ok and out.discontinuity
    assert r.rw.phase == "off"
    assert float(r.body.pos[:, 0].max()) <= float(r.tb._room_max[0])


def test_the_room_keeps_its_right_wall_when_the_range_is_off() -> None:
    r = _Rig(range_on=False)
    r.launch(15.0, 10.0)
    r.step(120)
    assert float(r.body.pos[:, 0].max()) <= float(r.tb._room_max[0]) + 1e-4


def test_objects_are_checked() -> None:
    r = _Rig()
    assert not r.cmd("range_place", {"kind": "rocket", "x": 10.0}).ok
    assert not r.cmd("range_place", {"kind": "fan", "x": 0.0}).ok  # inside the room
    assert not r.cmd("range_place", {"kind": "fan", "x": float("nan")}).ok
    ok = r.cmd("range_place", {"kind": "bouncer", "x": 12.0})
    assert ok.ok and ok.result["object"]["kind"] == "bouncer"
    oid = ok.result["object"]["id"]
    assert r.cmd("range_remove", {"id": oid}).ok
    assert not r.cmd("range_remove", {"id": oid}).ok
    for i in range(RW.MAX_OBJECTS):
        assert r.cmd("range_place", {"kind": "fan", "x": 5.0 + i}).ok
    assert not r.cmd("range_place", {"kind": "fan", "x": 50.0}).ok
    assert r.cmd("range_clear", {}).ok and not r.rw.objects
    out = r.cmd("range_restore", {"objects": [{"kind": "fan", "x": 9.0}], "best": {"distance_m": 42.0, "bogus": 3}})
    assert out.ok and len(r.rw.objects) == 1 and r.rw.best["distance_m"] == 42.0 and "bogus" not in r.rw.best


def test_air_never_adds_energy_per_face() -> None:
    r = _Rig()
    rw = r.rw
    rw.bind_asset(r.tb._asset)
    rng = np.random.default_rng(3)
    spos = r.body.pos[rw._surf_ids]
    n = len(r.body.pos)
    for _ in range(5):
        vel = (rng.normal(size=(n, 3)) * 3.0 + rng.normal(size=3) * 20.0).astype(np.float32)
        f_k, rep = rw.air_forces(spos, vel)
        # the power that the cluster forces give to the body: sum_k F_k . V_k
        assert float(np.sum(f_k * rw.cluster_vel(vel))) <= 1e-6
        assert rep.drag_n > 0.0
        assert np.allclose(f_k.sum(axis=0), rep.force, atol=1e-4)


def test_a_tuck_has_less_drag_than_a_flat_face_and_shadows_count() -> None:
    r = _Rig()
    rw = r.rw
    rw.bind_asset(r.tb._asset)
    spos = r.body.pos[rw._surf_ids]
    vel = np.zeros_like(r.body.pos)
    vel[:, 2] = 20.0  # air on Boop's face
    _f, face = rw.air_forces(spos, vel)
    vel[:] = 0.0
    vel[:, 1] = -20.0  # air from below (head first upward, feet first downward)
    _f, feet = rw.air_forces(spos, vel)
    assert face.area_m2 > feet.area_m2 > 0.0
    # Each windward face that the depth buffer keeps is at most the outline of the body
    bb = spos.max(axis=0) - spos.min(axis=0)
    assert face.area_m2 <= float(bb[0] * bb[1]) * 1.05


def test_free_flight_internal_forces_sum_to_zero() -> None:
    r = _Rig(gravity="zero")
    assert r.cmd("test_place", {"pos": [3.0, 5.0, 0.0], "rest": True}).ok
    r.body.vel[:] = np.array([15.0, 0.0, 0.0], dtype=np.float32)
    r.step(1)
    assert r.rw.phase == "flight"
    assert r.cmd("range_hold", {"on": True}).ok
    for _ in range(40):
        p0 = r.momentum()
        r.step(1)
        dp = r.momentum() - p0
        f_air = (r.rw.air.force + r.rw.air.glide_force) if r.rw._air_active else np.zeros(3)
        assert np.linalg.norm(dp - f_air * (5 * DT)) < 2e-3


def test_the_pose_comes_from_the_body_and_its_work_is_bounded() -> None:
    r = _Rig(gravity="zero")
    assert r.cmd("test_place", {"pos": [3.0, 5.0, 0.0], "rest": True}).ok
    r.step(1)
    rw = r.rw
    rw._start_run(np.array([3.0, 5.0, 0.0]), np.zeros(3), 0.0)

    def side_span() -> float:  # the width across Boop's own side axis
        return float(np.ptp(r.body.pos @ r.body.core_rot[:, 0]))

    span0 = side_span()
    assert r.cmd("range_hold", {"on": True}).ok
    r.step(40)
    assert side_span() > span0 * 1.2  # spread: the arms and legs go out
    assert rw.muscle_work_j <= RW.POSE_POWER_MAX_W * r.t + 1e-6
    vols = _tet_signed_volumes(r.body.pos, r.tb._asset.tets)
    assert int(np.count_nonzero(vols <= 0.0)) == 0
    assert r.cmd("range_hold", {"on": False}).ok
    r.step(120)
    assert side_span() < span0  # tuck: the arms and legs come in
    vols = _tet_signed_volumes(r.body.pos, r.tb._asset.tets)
    assert int(np.count_nonzero(vols <= 0.0)) == 0


def test_far_from_the_origin_boop_rests_like_at_home() -> None:
    r = _Rig()
    x = r.rw.open_x + 1500.0
    assert r.cmd("test_place", {"pos": [x, 0.0, 0.0], "rest": True}).ok
    r.step(90)
    v = float(np.sqrt(np.einsum("ij,ij->i", r.body.vel, r.body.vel).max()))
    vol = float(_tet_signed_volumes(r.body.pos, r.tb._asset.tets).sum()) / float(r.tb._asset.rest_volume)
    assert v < 0.05
    assert vol > 0.98


def test_a_fan_lifts_a_spread_boop_more_than_a_tucked_one() -> None:
    top = {}
    for pose in ("tuck", "spread"):
        r = _Rig()
        assert r.cmd("range_place", {"kind": "fan", "x": r.rw.open_x + 10.0}).ok
        assert r.cmd("test_place", {"pos": [r.rw.open_x + 10.0, 1.0, 0.0], "rest": True}).ok
        r.step(1)
        assert r.rw.phase == "flight"
        assert r.cmd("range_hold", {"on": pose == "spread"}).ok
        top[pose] = 0.0
        for _ in range(120):
            r.step(1)
            top[pose] = max(top[pose], float(r.rw._com[1]))
    assert top["spread"] > top["tuck"] + 1.0


@pytest.mark.parametrize("speed", [40.0])
def test_a_landing_at_speed_keeps_boop_whole(speed: float) -> None:
    """G4: no NaN at any tick; after the run ends and Boop gets up, the volume is back and no tet is inverted."""
    r = _Rig()
    assert r.cmd("test_place", {"pos": [4.0, 2.5, 0.0], "rest": True}).ok
    r.step(1)
    a = math.radians(45.0)
    r.body.vel[:] = np.array([speed * math.cos(a), -speed * math.sin(a), 0.0], dtype=np.float32)
    rest_vol = float(r.tb._asset.rest_volume)
    whole = False
    while r.t < 40.0:
        r.step(1)
        assert np.isfinite(r.body.pos).all() and np.isfinite(r.body.vel).all()
        if r.rw.phase == "tally":
            vols = _tet_signed_volumes(r.body.pos, r.tb._asset.tets)
            if float(vols.sum()) / rest_vol >= 0.97 and int(np.count_nonzero(vols <= 0.0)) == 0:
                whole = True
                break
    assert whole


def test_slingshot_levels_give_their_exit_speed() -> None:
    r = _Rig()
    r.step(2)
    lv = r.rw.levels_json(r.rw._mass_kg)
    assert abs(lv["launch_speed_max_mps"] - RW.LAUNCH_V1_MPS) < 1e-6
    # the band that gives it: F * L / 2 = m v^2 / 2
    assert abs(lv["pull_length_m"] - RW.PULL_LENGTH_M) < 1e-6
    assert abs(lv["band_force_n"] * lv["pull_length_m"] - r.rw._mass_kg * RW.LAUNCH_V1_MPS**2) < 1.0
    out = r.cmd("range_launch", {"dir": [1.0, 1.0], "pull": 1.0})
    assert out.ok and out.result["launched"]
    assert abs(out.result["speed_mps"] - RW.LAUNCH_V1_MPS) < 0.01
    assert r.rw.phase == "flight"
    vx = float(r.m @ r.body.vel[:, 0].astype(np.float64)) / float(r.m.sum())
    assert abs(vx - RW.LAUNCH_V1_MPS * math.cos(math.radians(45.0))) < 0.3
    # the release squashes the body: the back leaves faster than the front
    u = np.array([1.0, 1.0, 0.0]) / math.sqrt(2.0)
    pos = r.body.pos.astype(np.float64)
    along = (pos - (r.m @ pos) / float(r.m.sum())) @ u
    v_along = r.body.vel.astype(np.float64) @ u
    assert float(v_along[along < 0.0].mean()) > float(v_along[along > 0.0].mean()) + 0.5
    # the top level of the Sling is the speed that HELLO reports as the limit, on the longest band
    assert r.cmd("range_levels", {"sling": 99, "skin": 3, "bounce": 2}).ok
    lv = r.rw.levels_json(r.rw._mass_kg)
    assert lv["levels"]["sling"] == rp.kit_top("sling")
    assert abs(lv["launch_speed_max_mps"] - RW.BODY_SPEED_MAX_MPS) < 1e-6
    assert abs(lv["pull_length_m"] - RW.PULL_LENGTH_MAX_M) < 1e-6
    assert lv["glide_area_m2"] > RW.GLIDE_AREA_M2 and lv["lane_spring_share"] > 0.0
    # a launch only from the room
    assert not r.cmd("range_launch", {"dir": [1.0, 0.5], "pull": 1.0}).ok


def test_a_run_under_two_metres_is_no_run() -> None:
    r = _Rig()
    r.step(2)
    best0 = dict(r.rw.best)
    assert r.cmd("range_launch", {"dir": [1.0, 0.2], "pull": 0.12}).ok  # about 1.4 m/s: it stays in the room
    for _ in range(600):
        r.step(1)
        if r.rw.phase == "room" and r.rw.run is None and r.frame > 10:
            break
    assert r.rw.phase == "room"
    assert r.rw.best == best0 and r.rw.last_run is None and r.rw.runs_done == 0
    r.step(2)
    v = (r.m @ r.body.vel.astype(np.float64)) / float(r.m.sum())
    assert float(np.linalg.norm(v)) < 1.0  # Boop is back, standing
    kinds = [e.a for e in r.events if e.type == RW.EV_RANGE]
    assert RW.RANGE_EV_VOID in kinds


def test_the_sprung_lane_only_acts_on_the_lane() -> None:
    rw = RW.RangeWorld(np.array([-1.2, 0.0, -0.8]), np.array([1.2, 1.5, 0.8]))
    rw.on = True
    assert rw.surface_params(0.5, 0.8, 5.0) == (0.5, 0.8)  # no Bounce level: a plain floor
    rw.kit["range_bounce"] = rp.kit_value("bounce", 5, 0)
    e, f = rw.surface_params(0.5, 0.8, 5.0)
    assert e > 0.5 and f < 0.8
    assert rw.surface_params(0.5, 0.8, 0.0) == (0.5, 0.8)  # in the room: no change


# ---------------------------------------------------------------------------
# The progression (docs/GAME.md §11.3): pay, walls, puff, the economy
# ---------------------------------------------------------------------------


def test_run_pay_is_meters_by_zone_wall_hits_and_firsts() -> None:
    rec = {
        "measures": {"distance_m": 30.0, "skips": 1, "glide_s": 0.0, "wall_dive_mps": 0.0},
        "walls": [{"wall": 1, "force_n": rp.WALLS[0]["need_n"] + 1.0, "broke": True}],
    }
    pay = rp.run_pay(rec, 0, set())
    kinds = [x.kind for x in pay.lines]
    assert kinds[:2] == ["zone", "zone"]
    z1 = rp.WALLS[0]["at_m"] * rp.zone_rate(1)
    z2 = (30.0 - rp.WALLS[0]["at_m"]) * rp.zone_rate(2)
    assert abs(pay.lines[0].dollars - z1) < 1e-9 and abs(pay.lines[1].dollars - z2) < 1e-9
    assert abs(rp.zone_rate(2) - 1.5 * rp.zone_rate(1)) < 1e-12
    assert "wall_hit" in kinds and "wall_break" in kinds
    assert not [x for x in pay.lines if x.kind == "feat"]  # no feats in slice 1 (docs/MVP.md)
    # the same run again: no wall prize (a wall pays once)
    prog = rp.RangeProgress()
    first = prog.settle(rec)
    again = prog.settle({**rec, "walls": []})
    assert first.total > again.total
    assert {x.kind for x in again.lines} == {"zone"}
    assert prog.walls == 1 and prog.level("bounce") == 1  # wall 1 gives the first Bounce level
    # the save keeps it, and a merge never loses a level or a wall
    back = rp.RangeProgress.from_json(prog.to_json())
    assert back.walls == 1 and back.feats == prog.feats and back.runs == 2
    merged = rp.RangeProgress.merge(back, rp.RangeProgress())
    assert merged.walls == 1 and merged.level("bounce") == 1


def test_kit_categories_are_rows_with_rising_prices() -> None:
    for key, row in rp.KIT.items():
        prices = [p for _, p in row["tiers"]]
        vals = [v for v, _ in row["tiers"]]
        assert prices[0] == 0.0 and all(b > a for a, b in zip(prices, prices[1:])), key
        assert all(b > a for a, b in zip(vals, vals[1:])), key
    assert rp.KIT["sling"]["tiers"][-1][0] == RW.BODY_SPEED_MAX_MPS  # Sling stops at the limit of HELLO
    # closed until its wall; the puff opens past the three walls of slice 1 (docs/MVP.md)
    opens = int(rp.KIT["puff_count"]["opens"])
    assert opens > rp.wall_count()
    assert not rp.kit_open("puff_count", opens - 1) and rp.kit_open("puff_count", opens)
    assert rp.kit_value("puff_count", 0, opens - 1) == 0.0 and rp.kit_value("puff_count", 0, opens) == 1.0


def _fly(r: _Rig, seconds: float) -> None:
    for _ in range(int(seconds * 60)):
        r.step(1)
        if r.rw.phase != "flight":
            break


def test_a_wall_stops_boop_and_a_hard_hit_breaks_it() -> None:
    # A soft hit: the wall stands, Boop stays before it, the hit is in the record
    r = _Rig()
    r.cmd("range_levels", {"sling": 2})
    r.step(2)
    need = rp.WALLS[0]["need_n"]
    rp.WALLS[0]["need_n"] = 1e9  # this wall cannot break
    try:
        assert r.cmd("range_launch", {"dir": [1.0, 0.35], "pull": 1.0}).ok
        _fly(r, 30.0)
    finally:
        rp.WALLS[0]["need_n"] = need
    rec = r.rw.take_run_record()
    assert rec is not None and r.rw.walls_broken == 0
    assert rec["walls"] and rec["walls"][0]["wall"] == 1 and not rec["walls"][0]["broke"]
    assert rec["walls"][0]["force_n"] > 100.0
    assert rec["measures"]["distance_m"] <= rp.WALLS[0]["at_m"] + 0.05
    assert r.rw.take_run_record() is None  # once
    # A hit at the need breaks it; Boop goes on through, and a broken wall is not in the physics
    r2 = _Rig()
    r2.cmd("range_levels", {"sling": 4})
    r2.step(2)
    rp.WALLS[0]["need_n"] = 200.0
    try:
        assert r2.cmd("range_launch", {"dir": [1.0, 0.35], "pull": 1.0}).ok
        _fly(r2, 40.0)
    finally:
        rp.WALLS[0]["need_n"] = need
    rec2 = r2.rw.take_run_record()
    assert rec2 is not None and r2.rw.walls_broken >= 1 and rec2["walls"][0]["broke"]
    assert rec2["measures"]["distance_m"] > rp.WALLS[0]["at_m"] + 1.0
    kinds = [e.a for e in r2.events if e.type == RW.EV_RANGE]
    assert RW.RANGE_EV_WALL in kinds


def test_a_puff_pushes_along_the_flight_and_counts_down() -> None:
    # The puff is closed in slice 1 (it opens past wall 3), so the kit is set in real units here
    r = _Rig()
    power = float(rp.KIT["puff_power"]["tiers"][2][0])
    r.rw.set_kit({"range_puffs": 2.0, "range_puff_mps": power})
    r.step(2)
    assert r.cmd("range_launch", {"dir": [1.0, 1.0], "pull": 0.8}).ok
    r.step(20)
    assert r.rw.puffs_left == 2
    v0 = (r.m @ r.body.vel.astype(np.float64)) / float(r.m.sum())
    out = r.cmd("range_puff", {})
    assert out.ok and out.result["puffed"] and out.result["puffs_left"] == 1
    v1 = (r.m @ r.body.vel.astype(np.float64)) / float(r.m.sum())
    dv = v1 - v0
    assert abs(float(np.linalg.norm(dv)) - power) < 0.05
    assert float(dv @ v0) > 0.0  # along the flight
    r.cmd("range_puff", {})
    assert not r.cmd("range_puff", {}).result["puffed"]  # none left
    _fly(r, 30.0)
    rec = r.rw.take_run_record()
    assert rec is not None and rec["measures"]["puffs"] == 2


def test_the_economy_pays_a_range_run_and_sells_the_kit() -> None:
    core = make_core()
    p = Player(core)
    p.command({"cmd": "range", "on": True})
    p.wait(0.3)
    eco = core.economy
    assert eco.ledger.balance_cents == 0
    price = rp.kit_price("sling", 0)
    assert price is not None
    paid = 0
    for run in range(1, 4):  # the first buy is 3 runs away or less (docs/MVP.md)
        p.command({"cmd": "range_launch", "dir": [1.0, 0.6], "pull": 1.0})
        for _ in range(40 * 20):
            p.tick(3)
            if core.backend._range.phase != "flight":
                break
        p.tick(2)
        assert eco.range.runs == run
        last = eco.range_last
        assert last and last["lines"][0]["kind"] == "zone" and last["total_cents"] > 0
        # The Range carries all pay: no room pay and no ramp prize, the wallet is the runs' pay
        assert {x["kind"] for x in last["lines"]} <= {"zone", "wall_hit", "wall_break", "skip"}
        paid += last["total_cents"]
        assert eco.ledger.balance_cents == paid
        if eco.ledger.balance_cents >= price * 100:
            break
        p.command({"cmd": "range_again"})
        p.tick(2)
    # A buy of the cheapest level, then the backend has the new Sling
    assert eco.ledger.balance_cents >= price * 100
    rep = p.command({"cmd": "buy", "range": "sling"})
    assert rep.get("ok") and eco.range.level("sling") == 1
    p.tick(2)
    assert core.backend._range.launch_speed_max() == rp.kit_value("sling", 1, 0)
    assert not p.command({"cmd": "buy", "range": "puff_count"}).get("ok")  # closed in slice 1
    save = eco.save()
    assert save["range"]["levels"]["sling"] == 1 and save["range"]["runs"] == eco.range.runs
