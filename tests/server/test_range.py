"""The Range (docs/RANGE.md, docs/PROTOCOL.md section 10) on the CPU stand-in: the fast checks.

The whole proof of the stages and the scripted new player is tests/server/range_proof.py (slow).
"""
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

from range_rig import StageRig  # noqa: E402
from server import range_levels as rl  # noqa: E402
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


def test_the_room_keeps_its_right_wall_when_the_range_is_off() -> None:
    r = _Rig(range_on=False)
    r.launch(15.0, 10.0)
    r.step(120)
    assert float(r.body.pos[:, 0].max()) <= float(r.tb._room_max[0]) + 1e-4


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


def test_far_from_the_origin_boop_rests_like_at_home() -> None:
    r = _Rig()
    x = r.rw.open_x + 1500.0
    assert r.cmd("test_place", {"pos": [x, 0.0, 0.0], "rest": True}).ok
    r.step(90)
    v = float(np.sqrt(np.einsum("ij,ij->i", r.body.vel, r.body.vel).max()))
    vol = float(_tet_signed_volumes(r.body.pos, r.tb._asset.tets).sum()) / float(r.tb._asset.rest_volume)
    assert v < 0.05
    assert vol > 0.98


# ---------------------------------------------------------------------------
# The stages and the wire
# ---------------------------------------------------------------------------


def test_hello_lists_six_stages_launchers_and_limits() -> None:
    r = _Rig()
    h = r.tb.range_hello()
    assert [lv["key"] for lv in h["levels"]] == [row["key"] for row in rl.LEVELS]
    assert len(h["levels"]) == 6
    assert h["launchers"] == ["sling", "cannon"]
    assert h["parts"]["limit_jkg"] == rl.PART_LIMIT_JKG
    assert len(h["parts"]["surf_part"]) == len(r.tb._asset.surf_part)
    for lv in h["levels"]:
        assert any(pc["goal"] for pc in lv["pieces"]), lv["key"]
        assert set(lv["pay"]) == {"rate", "first", "repeat"}


def test_stage_rows_are_whole() -> None:
    kit_keys = set(rp.KIT)
    for row in rl.LEVELS:
        t = row["tests"]
        assert set(t["kit"]) <= kit_keys, row["key"]
        for name in ("weak", "clear"):
            launcher, pull, ang, hold = t[name]
            assert launcher in RW.LAUNCHERS and 0.0 < pull <= 1.0 and -30.0 <= ang <= 85.0 and hold in ("", "spread")
        launcher, pull, ang, hold, change = t["hard"]
        assert launcher in RW.LAUNCHERS and set(change) <= kit_keys
        assert t["band"][0] in RW.LAUNCHERS


def test_pay_table_and_the_rule_of_no_gain_from_an_old_stage() -> None:
    table = [(10, 50, 5), (16, 80, 8), (26, 130, 14), (42, 210, 22), (66, 330, 35), (100, 500, 55)]
    assert [(r["pay"]["rate"], r["pay"]["first"], r["pay"]["repeat"]) for r in rl.LEVELS] == table
    for n in range(1, len(rl.LEVELS)):
        newest = rl.LEVELS[n]["pay"]["rate"] * rp.SHARE_MIN
        assert newest > max(r["pay"]["repeat"] for r in rl.LEVELS[:n])


def test_the_ten_buys_in_price_order() -> None:
    buys = []
    for key, row in rp.KIT.items():
        for lv, (_v, price) in enumerate(row["tiers"]):
            if lv > 0 and price:
                buys.append((price, key, lv))
    assert [(k, lv) for _p, k, lv in sorted(buys)] == [
        ("helmet", 1), ("kneepads", 1), ("sling", 1), ("chestpad", 1), ("cannon", 2),
        ("helmet", 2), ("kneepads", 2), ("sling", 2), ("chestpad", 2), ("cannon", 3),
    ]


def test_run_pay_rules() -> None:
    first = rp.run_pay({"level": "s2", "result": "clear", "share": 1.0, "measures": {"distance_m": 9.0}}, 0)
    again = rp.run_pay({"level": "s2", "result": "clear", "share": 1.0, "measures": {"distance_m": 9.0}}, 1)
    assert first.total == 80 and again.total == 8
    low = rp.run_pay({"level": "s2", "result": "weak", "share": 0.05, "measures": {"distance_m": 5.0}}, 0)
    assert low.total == round(16 * rp.SHARE_MIN)
    ko = rp.run_pay({"level": "s2", "result": "ko", "share": 1.0, "measures": {"distance_m": 5.0}}, 0)
    assert ko.total == 16  # a knock-out that met the goal still pays the whole rate, not the prize
    void = rp.run_pay({"level": "s2", "result": "weak", "share": 1.0, "measures": {"distance_m": 1.0}}, 0)
    assert void.total == 0


def test_the_card_offers_the_answer_first_and_skips_the_other_launcher() -> None:
    p = rp.RangeProgress(cleared={"s1": 1, "s2": 1})
    p.settle({"level": "s3", "result": "ko", "part": "pelvis", "share": 0.5, "launcher": "cannon", "measures": {"distance_m": 5.0}})
    offers = p.next_buys(100.0)
    assert offers[0]["key"] == "chestpad"
    p.settle({"level": "s3", "result": "weak", "share": 0.5, "launcher": "cannon", "measures": {"distance_m": 5.0}})
    offers = p.next_buys(500.0, n=5)
    assert offers[0]["key"] == "cannon"
    assert offers[-1]["key"] == "sling"  # the Sling does not help the cannon run


def test_progress_survives_a_save() -> None:
    p = rp.RangeProgress(levels={"helmet": 1, "cannon": 2}, cleared={"s1": 2, "s2": 1}, runs=9)
    q = rp.RangeProgress.from_json(p.to_json())
    assert q.levels == {"helmet": 1, "cannon": 2} and q.cleared == {"s1": 2, "s2": 1} and q.runs == 9
    assert q.walls == 2 and q.level("cannon") == 2


# ---------------------------------------------------------------------------
# Launches on the stand-in
# ---------------------------------------------------------------------------


def _key(run: dict[str, Any]) -> tuple[Any, ...]:
    g = run["goals"][0]
    return (run["result"], round(g["force_n"], 3), tuple(round(v, 3) for v in run["crush"].values()))


def test_the_same_launch_gives_the_same_run() -> None:
    rig = StageRig()
    rig.stage(0, {})
    a = rig.launch("sling", 0.6, 20.0)
    b = rig.launch("sling", 0.6, 20.0)
    assert a["result"] == "weak" and not a["gave"]
    assert _key(a) == _key(b)
    assert a["launch"]["pull"] == pytest.approx(0.6) and a["launch"]["angle_deg"] == pytest.approx(20.0)


def test_stage_one_weak_clear_and_too_hard() -> None:
    rig = StageRig()
    t = rl.LEVELS[0]["tests"]
    rig.stage(0, t["kit"])
    weak = rig.launch(*t["weak"])
    assert weak["result"] == "weak" and not weak["gave"]
    clear = rig.launch(*t["clear"])
    assert clear["result"] == "clear"
    launcher, pull, ang, hold, change = t["hard"]
    rig.stage(0, {**t["kit"], **change})
    hard = rig.launch(launcher, pull, ang, hold)
    assert hard["result"] in ("ko", "pop") and hard["gave"]
    assert rp.run_pay({**hard, "level": "s1"}, 0).total > 0


def test_stage_selection_and_the_launcher_pick() -> None:
    r = _Rig()
    assert not r.cmd("range_level", {"level": 3}).ok  # not open
    assert r.cmd("range_kit", {"open": 6, "cannon": 1}).ok
    assert r.cmd("range_level", {"level": 3, "launcher": "cannon"}).ok
    assert r.rw.level_idx == 3 and r.rw.launcher == "cannon"
    assert r.cmd("range_kit", {"cannon": 0}).ok
    assert r.rw.launcher == "sling"
    assert not r.cmd("range_level", {"launcher": "cannon"}).ok
