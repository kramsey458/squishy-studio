"""The rules of the co-moving frame (physics/frame.py). No GPU."""
from __future__ import annotations

import numpy as np
import pytest

from physics.frame import COLLIDER_CULL_RADIUS, MovingFrame
from physics.sim import SimSettings


def wall_hit(step_index: int) -> np.ndarray:
    """World velocity of a body that flies at 8.5 m/s and stops at a wall
    between substeps 12 and 22 (the velocity that ``Sim.frame_target`` reads)."""
    slow = np.clip((step_index - 12) / 10.0, 0.0, 1.0)
    return np.array([8.5 * (1.0 - slow), 1.0 - 2.0 * slow, 0.0])


def drive(frame: MovingFrame, calls, start: int = 0):
    """What ``Sim.step`` does with the frame, for a list of ``step(count)``
    calls. Returns the frame velocity after each substep and the offsets."""
    index, velocities, offsets = start, [], []
    for count in calls:
        for choose, substeps in frame.schedule(index, count):
            if choose:
                frame.velocity = frame.choose(wall_hit(index))
            rows = frame.advance(substeps)
            for row in rows[1:]:
                offsets.append(row.copy())
            velocities += [frame.velocity.copy()] * substeps      # no damping here: constant inside a part
            index += substeps
    return np.array(velocities), np.array(offsets)


@pytest.mark.parametrize("calls", [[1] * 40, [5] * 8, [2, 3] * 8, [10] * 4, [40], [3, 7, 1, 4, 5, 20], [7] * 5 + [5]])
def test_every_way_to_step_moves_the_frame_at_the_same_moments(calls):
    """Review M1: the pass with a check after every substep calls ``step(1)``
    five times a frame, play calls ``step(5)``. Both must choose the frame at
    the same substeps and get the same frame velocity and offset."""
    def new():
        return MovingFrame(dt=1.0 / 300.0, refresh_speed=2.55, period=5)

    reference_velocity, reference_offset = drive(new(), [5] * 8)
    velocity, offset = drive(new(), calls)
    assert np.array_equal(velocity, reference_velocity)
    assert np.array_equal(offset, reference_offset)
    # The frame velocity changes only at the start of a rendered frame.
    changed = np.flatnonzero(np.abs(np.diff(velocity, axis=0)).sum(1) > 0) + 1
    assert len(changed) and (changed % 5 == 0).all()


def test_schedule_cuts_at_frame_starts():
    frame = MovingFrame(dt=1.0 / 300.0, period=5)
    assert frame.schedule(0, 5) == [(True, 5)]
    assert frame.schedule(0, 1) == [(True, 1)]
    assert frame.schedule(3, 1) == [(False, 1)]
    assert frame.schedule(3, 9) == [(False, 2), (True, 5), (True, 2)]
    assert frame.schedule(10, 10) == [(True, 5), (True, 5)]
    assert frame.schedule(4, 0) == []
    assert sum(n for _, n in frame.schedule(7, 123)) == 123
    every = MovingFrame(dt=0.007, period=1)                       # dt does not divide the frame: every substep
    assert every.schedule(2, 3) == [(True, 1)] * 3


def test_slow_bodies_get_no_frame_and_fast_frames_are_capped():
    frame = MovingFrame(dt=1.0 / 300.0, refresh_speed=2.55, period=5, speed_cap=14.4)
    assert not frame.choose([1.2, 0.0, 0.0]).any()                # below half the refresh speed
    assert np.allclose(frame.choose([1.3, 0.0, 0.0]), [1.3, 0.0, 0.0])
    assert np.allclose(frame.choose([6.0, 2.0, -3.0]), [6.0, 2.0, -3.0])
    capped = frame.choose([30.0, 0.0, 40.0])
    assert np.linalg.norm(capped) == pytest.approx(14.4) and np.allclose(capped / 14.4, [0.6, 0.0, 0.8])
    assert not frame.choose([np.nan, 0.0, 0.0]).any()


def test_the_cap_keeps_a_touching_vertex_inside_the_cull_radius():
    """Review S1: the collider query culls beyond 5 cm. The frame may not
    move farther than that, less the contact radius, in one substep."""
    for settings in (SimSettings(), SimSettings(query_radius=0.02), SimSettings(dt=1.0 / 120.0, query_radius=0.02),
                     SimSettings(query_radius=0.06, body_contact_radius=0.004)):
        frame = MovingFrame.for_settings(settings)
        cull = max(COLLIDER_CULL_RADIUS, settings.body_contact_radius + settings.query_radius)
        assert frame.speed_cap * settings.dt == pytest.approx(cull - settings.body_contact_radius)
        frame.velocity = frame.choose([0.0, 0.0, 1000.0])
        moved = np.linalg.norm(np.diff(frame.advance(3), axis=0), axis=1)
        assert (moved <= cull - settings.body_contact_radius + 1e-12).all()
    assert MovingFrame.for_settings(SimSettings(query_radius=0.02)).speed_cap == pytest.approx(14.4)
    assert MovingFrame.for_settings(SimSettings()).period == 5
    assert MovingFrame.for_settings(SimSettings(dt=1.0 / 120.0)).period == 2
    assert MovingFrame.for_settings(SimSettings(dt=0.007)).period == 1


def test_the_frame_slows_down_with_the_damping():
    """inertial = x + dt * d * v with d = exp(-rate * dt): a body in free
    flight and its frame lose speed by the same factor, so the body stays at
    rest in the frame."""
    rate, dt = 2.0, 1.0 / 300.0
    frame = MovingFrame(dt=dt, damping_rate=rate, period=5)
    frame.velocity = np.array([6.0, 0.0, 0.0])
    offsets = frame.advance(300)
    d = np.exp(-rate * dt)
    assert frame.velocity[0] == pytest.approx(6.0 * d**300)
    assert offsets[-1, 0] == pytest.approx(6.0 * dt * d * (1 - d**300) / (1 - d))
    assert offsets.shape == (301, 3) and not offsets[0].any()
    frame.reset()
    assert not frame.moving and not frame.offset.any()
