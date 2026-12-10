"""The air key in flight on the Range and the Far Field (server/body2_air.py, Body 2): a fresh lung at
each launch, a balloon that floats and bounces, a pancake that skims the pond, slides, and slides
under a low gap, and a blow-out that reads no crush."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import test_body2_air as room  # noqa: E402
from range_flight_proof import TICK_S, DirectRunner  # noqa: E402
from test_range_far import _airborne, _place  # noqa: E402

from server import body2_air  # noqa: E402
from server import range_far as rfar  # noqa: E402

pytestmark = pytest.mark.body2_fit  # the air is Body 2's (no effect with Body 1)


def _puff(dr: DirectRunner, on: bool) -> None:
    assert dr.cmd("air_puff", {"on": on}).ok


def _air_state(dr: DirectRunner, mode: str) -> None:
    """In flight: his own size, a full puff (D held), or a pancake (a full puff, then a release)."""
    if mode in ("balloon", "pancake"):
        _puff(dr, True)
        dr.step(36)  # 0.6 s: the full puff
        if mode == "pancake":
            _puff(dr, False)
            dr.step(8)  # the blow-out


def _touchdown(mode: str, kind: str, vx: float, vy: float) -> dict[str, Any]:
    """Put him over a band of the Far Field's first lap in an air state, and follow the touchdown."""
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    far = rw.far
    band = next(b for b in rfar.lap_bands(1) if b["kind"] == kind)
    _airborne(dr)
    _air_state(dr, mode)
    _place(dr, band["x0"] + 12.0, 2.5, vx, vy)
    touched = False
    top = 0.0
    water = False
    crush = 0.0
    vx_late = 0.0
    for i in range(150):
        dr.step(1)
        if rw.phase != "flight":
            break
        crush = max(crush, float(rw.run.crush_share.max()))
        water = water or far.water
        if far.touching:
            touched = True
        elif touched:
            top = max(top, far.height(rw._com[1]))
        if i == 40:
            vx_late = float(rw._vcom[0])
    return {"touched": touched, "top": top, "water": water, "skips": far.best_skips, "crush": crush, "vx": vx_late}


def test_each_launch_starts_with_a_full_lung_and_his_own_size() -> None:
    dr = DirectRunner(seed=7, preset=1)
    _airborne(dr)
    _puff(dr, True)
    dr.step(30)
    assert dr.body.b2 is not None and dr.body.b2.air > 1.3, "the D key puffs him up in flight"
    assert dr.tb._air_play.lung < 0.9
    assert dr.cmd("range_again", {}).ok
    dr.step(2)
    ap = dr.tb._air_play
    assert ap.lung == 1.0 and not ap.puffing and not ap.want and ap.flat_t == 0.0
    # (a new body builds its Body 2 state at its first step, at his own air)
    assert dr.body.b2 is None or dr.body.b2.air == pytest.approx(1.0)


def test_a_balloon_stays_longer_in_the_air_and_the_lung_is_the_limit() -> None:
    def fall(puff: bool) -> tuple[float, float]:
        dr = DirectRunner(seed=7, preset=1)
        rw = dr.rw
        _airborne(dr)
        _place(dr, 60.0, 12.0, 15.0, 0.0)
        if puff:
            _puff(dr, True)
        t = 0.0
        while rw.phase == "flight" and t < 6.0:
            dr.step(1)
            t += TICK_S
            if rw.far.touching or rw.far.height(rw._com[1]) < 0.6:
                break
        return t, dr.tb._air_play.lung

    t_own, _ = fall(False)
    t_puff, lung = fall(True)
    assert t_puff > 1.3 * t_own, (t_own, t_puff)
    assert lung < 0.2, "the float used the lung"
    assert t_puff < body2_air.LUNG_S + 0.5, "an empty lung blows him out: he comes down"


def test_a_balloon_bounces_high_and_a_pancake_slides_on_the_turf() -> None:
    own = _touchdown("own", "turf", 18.0, -6.0)
    balloon = _touchdown("balloon", "turf", 18.0, -6.0)
    pancake = _touchdown("pancake", "turf", 18.0, -6.0)
    assert own["touched"] and balloon["touched"] and pancake["touched"]
    assert balloon["top"] > 3.0 * max(0.3, own["top"]), (own["top"], balloon["top"])
    assert pancake["top"] < own["top"], "a pancake splats"
    assert pancake["vx"] > 1.2 * own["vx"], (own["vx"], pancake["vx"])


def test_a_pancake_skims_the_pond_and_his_own_size_sinks() -> None:
    own = _touchdown("own", "pond", 22.0, -5.0)
    pancake = _touchdown("pancake", "pond", 22.0, -5.0)
    assert own["water"] and own["skips"] == 0
    assert pancake["skips"] >= 1 and pancake["top"] > 0.3, pancake


def test_a_blow_out_in_flight_reads_no_crush() -> None:
    own = _touchdown("own", "pond", 22.0, -5.0)
    pancake = _touchdown("pancake", "pond", 22.0, -5.0)
    # The blow-out itself reads 0.8 to 1.9 J/kg on each part. The top of a pancake's run comes before it:
    # the puff starts at 0.07 s, while the push still rings in him. Measured (2026-12-09): with the
    # ring-out split 0.298 and 0.296; with no ring-out split 0.321 and 0.350 (the arms at 0.13 to 0.18 s)
    assert pancake["crush"] <= own["crush"] + 0.04, (own["crush"], pancake["crush"])


def test_a_pancake_slides_under_a_low_plank_that_stops_his_own_size() -> None:
    def slide(flat: bool) -> float:
        tb = room._backend()
        room._run(tb, 60)
        b = tb._bodies[0]
        floor = float(b.pos[:, 1].min())
        x0 = float(room._com(tb)[0])
        if flat:
            room._cmd(tb, "air_puff", on=True)
            room._run(tb, 60)
            room._cmd(tb, "air_puff", on=False)
            room._run(tb, 10)
        # A plank across the floor, its lower side 0.24 m over it (his own height is 0.39 m)
        assert room._cmd(tb, "place_piece", kind="plank", pos=[x0 + 0.7, floor + 0.24 + 0.025], angle=0.0, length=0.6).ok
        b.vel[:, 0] += np.float32(3.0)
        room._run(tb, 45)
        return float(room._com(tb)[0]) - x0

    assert slide(False) < 0.7, "his own size stops at the plank"
    assert slide(True) > 1.0, "the pancake passes under it"
