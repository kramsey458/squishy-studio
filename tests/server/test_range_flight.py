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
    def __init__(self, seed: int = 7, preset: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.cmd("set_preset", {"preset": preset})
        self.cmd("range", {"on": True})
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
    assert keys == ["viaduct", "field"]
    assert len(h["glide_tiers"]) == 3
    v = h["courses"][0]
    assert v["free_kit"] is True and v["no_pay"] is True and v["endless"] is False
    assert any(o["kind"] == "fan" for o in v["objects"])
    f = h["courses"][1]
    assert f["endless"] is True and f["no_pay"] is True and f["field_section_m"] == rf.FIELD_SECTION_M


def test_free_course_loadout_does_not_leak_into_paid_stages() -> None:
    r = _Rig()
    assert r.rw.kit_json()["tiers"] == {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}
    assert r.cmd("range_level", {"course": "viaduct"}).ok
    assert r.rw.free_kit is True and r.rw.glide_tier == 2
    assert r.rw.kit_json()["tiers"]["cannon"] == 3
    assert r.rw.kit_json()["sling_level"] == 3
    assert r.rw.pull_length_m() == pytest.approx(rf.SLING_LONG_STROKE_M)
    # Returning to Stage 1 restores the wallet's real kit and clears glide_tier
    assert r.cmd("range_level", {"level": 0}).ok
    assert r.rw.course == "" and r.rw.free_kit is False and r.rw.glide_tier == 0
    assert r.rw.kit_json()["tiers"] == {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}
    assert r.rw.wallet.cents == 0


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
