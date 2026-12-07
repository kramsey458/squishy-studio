"""No felt caps in the play room: the one safety limit holds, and the stand-in survives it.

The owner (2026-12-07): "defy the limits the absurdity is the fun". These are
the fast checks. The full grid is tests/server/measure_absurd.py.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from measure_absurd import EDGE_STRETCH_MAX, STUCK_S, Rig, fling_boop, sling, volume_back_max_s  # noqa: E402
from server.limits import (  # noqa: E402
    BODY_SHAPE_LOSS_MS,
    BODY_SHAPE_SPEED_MS,
    NAIL_STRETCH_GAIN,
    nail_stretch_gain,
    SAFETY_SPEED_MS,
    SANE_SPEED_MS,
    boost_past_sane,
    clamp_speed,
    nail_rip_cord_m,
)
from server.prop_throw import CHARGED_THROW  # noqa: E402
from server.toy_backend import (  # noqa: E402
    HEAL_AFTER_S,
    HEAL_CHECK_S,
    HEAL_INVERTED_REL,
    _clamp_shape_speed,
    _tet_signed_volumes,
)


def test_the_safety_limit_is_far_past_normal_play() -> None:
    # The old caps were 15 to 32 m/s. The one safety limit is far past them.
    assert SAFETY_SPEED_MS >= 10 * SANE_SPEED_MS
    assert CHARGED_THROW["speed_cap"] == SAFETY_SPEED_MS
    assert CHARGED_THROW["sane_speed"] == SANE_SPEED_MS


def test_clamp_speed_never_gives_nan_or_more_than_the_limit() -> None:
    assert clamp_speed(float("nan")) == 0.0
    assert clamp_speed(-5.0) == 0.0
    assert clamp_speed(float("inf")) == SAFETY_SPEED_MS
    assert clamp_speed(1e9) == SAFETY_SPEED_MS
    assert clamp_speed(50.0) == 50.0


def test_hand_boost_is_unchanged_when_slow_and_has_no_felt_ceiling() -> None:
    sane, gain = 12.0, 4.0
    for s in (0.0, 3.0, 11.9, 12.0):
        assert boost_past_sane(s, sane, gain) == pytest.approx(s)
    prev = 0.0
    for s in np.linspace(0.0, 80.0, 161):
        v = boost_past_sane(float(s), sane, gain)
        assert v >= prev - 1e-9 and v <= SAFETY_SPEED_MS and math.isfinite(v)
        prev = v
    # A fast swipe goes far past the old 15 m/s cap.
    assert boost_past_sane(30.0, sane, gain) > 100.0
    assert boost_past_sane(1e6, sane, gain) == SAFETY_SPEED_MS


def test_nail_hold_grows_with_the_room_width() -> None:
    assert nail_rip_cord_m(1.0) == pytest.approx(0.136)
    assert nail_stretch_gain(1.3) == pytest.approx(1.0)  # the phone room keeps the old hold
    assert nail_stretch_gain(2.4) == pytest.approx(NAIL_STRETCH_GAIN)
    assert nail_stretch_gain(1.0) == pytest.approx(1.0)
    assert nail_stretch_gain(6.0) > NAIL_STRETCH_GAIN  # a wide built room stretches more
    assert math.isfinite(nail_stretch_gain(float("nan")))


def test_shape_speed_clamp_keeps_the_bound_and_adds_no_momentum() -> None:
    rng = np.random.default_rng(3)
    m = rng.uniform(0.5, 1.5, 3004).astype(np.float32)
    M = float(m.sum())

    def mean_v(v: np.ndarray) -> np.ndarray:
        return (m[:, None] * v).sum(axis=0) / M

    def rel_max(v: np.ndarray, vm: np.ndarray) -> float:
        return float(np.linalg.norm(v - vm[None, :], axis=1).max())

    # A hit: a 400 m/s ball makes a few vertices fast. The clamp takes some momentum
    # away (BODY_SHAPE_LOSS_MS of the mean velocity at most), and never adds any.
    v = rng.normal(0.0, 3.0, (3004, 3)).astype(np.float32)
    v[:60] += np.array([380.0, -20.0, 5.0], dtype=np.float32)
    p0 = (m[:, None] * v).sum(axis=0)
    assert _clamp_shape_speed(v, m, M, BODY_SHAPE_SPEED_MS)
    p1 = (m[:, None] * v).sum(axis=0)
    assert float(np.linalg.norm(p1)) <= float(np.linalg.norm(p0))
    assert float(np.linalg.norm(p0 - p1)) / M <= BODY_SHAPE_LOSS_MS * 1.001
    # The mean moved by the kept loss, so the bound is the shape speed plus that loss.
    assert rel_max(v, mean_v(v)) <= (BODY_SHAPE_SPEED_MS + BODY_SHAPE_LOSS_MS) * 1.001
    # A wall: Boop flies at 350 m/s and the wall stopped his front. The clamp gives
    # those vertices speed back, and the same momentum comes off the whole body.
    w = np.tile(np.array([[350.0, 0.0, 0.0]], dtype=np.float32), (3004, 1))
    w[:200] = 0.0
    q0 = (m[:, None] * w).sum(axis=0)
    assert _clamp_shape_speed(w, m, M, BODY_SHAPE_SPEED_MS)
    q1 = (m[:, None] * w).sum(axis=0)
    np.testing.assert_allclose(q1, q0, rtol=1e-4, atol=1.0)
    assert rel_max(w, mean_v(w)) <= BODY_SHAPE_SPEED_MS * 1.01
    # A whole body that flies fast but keeps its shape is not touched.
    v2 = np.tile(np.array([[350.0, 0.0, 0.0]], dtype=np.float32), (3004, 1))
    v2 += rng.normal(0.0, 1.0, v2.shape).astype(np.float32)
    before = v2.copy()
    assert not _clamp_shape_speed(v2, m, M, BODY_SHAPE_SPEED_MS)
    np.testing.assert_array_equal(v2, before)


@pytest.mark.parametrize("preset", [2, 0])
def test_a_bowling_ball_at_the_safety_limit_into_boop(preset: int) -> None:
    """Rubber and Jelly: no NaN, no pass-through, no spikes, the body recovers."""
    rig = Rig("default", preset=preset)
    rig.step(20)
    res = sling(rig, 2, SAFETY_SPEED_MS, "boop", volume_back_max_s(preset) + 0.5, preset)
    assert res["ok"], res
    assert res["launch_ms"] == pytest.approx(SAFETY_SPEED_MS, rel=1e-3), res
    assert not res["nan"] and not res["prop_nan"], res
    assert not res["tunnel"], res
    assert res["rollbacks"] == 0, res
    assert res["edge_stretch_max"] <= EDGE_STRETCH_MAX, res
    assert res["inverted_longest_s"] <= STUCK_S, res
    assert res["vol_back_s"] is not None and res["vol_back_s"] <= volume_back_max_s(preset), res


def test_boop_flung_at_the_safety_limit_into_a_wall() -> None:
    rig = Rig("default", preset=2)
    rig.step(20)
    res = fling_boop(rig, SAFETY_SPEED_MS, volume_back_max_s(2) + 0.5, 2)
    assert res["ok"], res
    assert not res["nan"] and not res["tunnel"] and res["rollbacks"] == 0, res
    assert res["edge_stretch_max"] <= EDGE_STRETCH_MAX, res
    assert res["inverted_longest_s"] <= STUCK_S, res
    assert res["vol_back_s"] is not None and res["vol_back_s"] <= volume_back_max_s(2), res


def _mirrored_rig() -> tuple[Rig, int]:
    """Jelly at rest, with one corner of its largest tet mirrored through the opposite face."""
    rig = Rig("default", preset=0, hook=False)
    rig.step(30)
    b = rig.tb._bodies[0]
    a = rig.asset
    rv = _tet_signed_volumes(a.tet_verts, a.tets)
    k = int(np.argmax(np.abs(rv)))
    t = a.tets[k]
    p0, p1, p2, p3 = b.pos[t].astype(np.float64)
    n = np.cross(p1 - p0, p2 - p0)
    n /= np.linalg.norm(n)
    b.pos[t[3]] = (p3 - 2.0 * np.dot(p3 - p0, n) * n).astype(np.float32)
    return rig, k


def _inverted(rig: Rig) -> np.ndarray:
    a = rig.asset
    rel = _tet_signed_volumes(rig.tb._bodies[0].pos, a.tets) / _tet_signed_volumes(a.tet_verts, a.tets)
    return rel < HEAL_INVERTED_REL


def test_last_resort_heal_turns_stuck_tets_right_side_out() -> None:
    """With the solver stopped, the heal alone turns the tets right side out, and no neighbour flips."""
    rig, k = _mirrored_rig()
    tb = rig.tb
    b = tb._bodies[0]
    assert _inverted(rig)[k]
    assert tb._heal_stuck_tets(b, rig.asset, HEAL_CHECK_S) == 0  # not stuck yet
    assert tb._heal_stuck_tets(b, rig.asset, HEAL_AFTER_S) >= 1
    for _ in range(10):
        tb._heal_stuck_tets(b, rig.asset, HEAL_CHECK_S)
    assert int(_inverted(rig).sum()) == 0
    assert np.isfinite(b.pos).all()


def test_heal_waits_for_a_nail_and_leaves_a_healthy_body_alone() -> None:
    rig, k = _mirrored_rig()
    tb = rig.tb
    b = tb._bodies[0]
    corners = rig.asset.tets[k].astype(np.int64)
    tb._pins = {0: SimpleNamespace(body_id=b.body_id, tet_verts=corners)}
    before = b.pos[corners].copy()
    tb._heal_stuck_tets(b, rig.asset, HEAL_AFTER_S)
    np.testing.assert_array_equal(b.pos[corners], before)
    # Its region waits while the nail holds it, and heals when the nail goes.
    tb._heal_stuck_tets(b, rig.asset, HEAL_CHECK_S)
    assert _inverted(rig)[k]
    tb._pins = {}
    for _ in range(10):
        tb._heal_stuck_tets(b, rig.asset, HEAL_CHECK_S)
    assert int(_inverted(rig).sum()) == 0
    # A body with no tet inside out is never moved.
    calm = Rig("default", preset=2, hook=False)
    calm.step(30)
    cb = calm.tb._bodies[0]
    pos0 = cb.pos.copy()
    assert calm.tb._heal_stuck_tets(cb, calm.asset, 100.0) == 0
    np.testing.assert_array_equal(cb.pos, pos0)
