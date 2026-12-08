"""The sim's cost in a long flight (worklog perf2): substeps that do not change the flight.

1. The floor or a side wall of the lane that Boop slides along gives no split; one that he hits does.
2. A detached limb (drawn only) splits its step for its speed about its own mean motion and near a
   surface, not for its flight speed in open air.
3. A calm detached limb steps two substeps at once (3 steps a tick, not 5), and is current at the
   end of each tick.
4. A detached limb at rest on the floor sleeps until the room's bounds change.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import range_hurt as rh  # noqa: E402
from server import range_world as RW  # noqa: E402
from server.toy_backend import ToyBackend  # noqa: E402

DT = 1.0 / 300.0
GRAV = np.array([0.0, -9.81, 0.0], dtype=np.float32)


def _nob(*_a: Any, **_k: Any) -> None:
    return None


def _backend() -> ToyBackend:
    tb = ToyBackend(repo_root=REPO_ROOT, seed=7)
    tb.initialize(_nob)
    for name, args in (("set_preset", {"preset": 1}), ("range", {"on": True}), ("range_level", {"course": "field", "launcher": "cannon"})):
        tb.apply_command(name, args, frame=0, busy_cb=_nob)
    for k in range(3):
        tb.step(5, DT, k, k * 5 * DT, busy_cb=_nob)
    return tb


def test_a_plane_that_boop_slides_along_gives_no_split_and_one_he_hits_does() -> None:
    tb = _backend()
    rw = tb._range
    body = tb._bodies[0]
    assert rw.on and rw.run is None and rw._piston is None
    # High over the lane, 3 cm from the far side wall
    lo = body.pos.min(axis=0)
    hi = body.pos.max(axis=0)
    body.pos += np.array([20.0 - lo[0], 10.0 - lo[1], float(rw.room_max[2]) - 0.03 - hi[2]], dtype=np.float32)
    assert not rw.pieces.near_body(body.pos, body.vel, 10 * DT)
    body.vel[:] = np.array([25.0, 0.0, 1.0], dtype=np.float32)
    rw._split_clear_subs = 0
    assert rw.substep_split(body, DT) == 1
    # The same wall, closed on at 8 m/s: the split of the fastest vertex
    body.vel[:, 2] = np.float32(8.0)
    rw._split_clear_subs = 0
    assert rw.substep_split(body, DT) == math.ceil(math.hypot(25.0, 8.0) * DT / RW.SPLIT_STEP_M)
    # A skid along the floor at 25 m/s, 2 m/s down: no split
    body.vel[:] = np.array([25.0, -2.0, 0.0], dtype=np.float32)
    body.pos[:, 1] -= body.pos[:, 1].min() - np.float32(0.03)
    body.pos[:, 2] -= np.float32(0.3)
    rw._split_clear_subs = 0
    assert rw.substep_split(body, DT) == 1
    # A landing at 8 m/s down: the split of the fastest vertex
    body.vel[:, 1] = np.float32(-8.0)
    rw._split_clear_subs = 0
    assert rw.substep_split(body, DT) == math.ceil(math.hypot(25.0, 8.0) * DT / RW.SPLIT_STEP_M)


def _limb(tb: ToyBackend, part: int = 5) -> rh.DetachedLimb:
    la = rh.get_hurt_asset(tb._asset).limbs[part]
    body = tb._bodies[0]
    pos = body.pos[la.tet_ids].copy()
    vel = np.zeros_like(pos)
    x0 = pos[0]
    c_init = (la.Wm_norm_T[:2] @ (pos - x0[None, :])) + x0[None, :]
    return rh.DetachedLimb(
        body_id=0, part=part, preset=1, asset=la, pos=pos, vel=vel,
        cluster_centers=c_init.astype(np.float32), plastic_F=la.eye_clusters.copy(),
    )


@pytest.fixture()
def steps(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    count = [0]
    real = rh.DetachedLimb._step_once

    def counted(self: rh.DetachedLimb, *a: Any, **k: Any) -> None:
        count[0] += 1
        real(self, *a, **k)

    monkeypatch.setattr(rh.DetachedLimb, "_step_once", counted)
    return count


def test_a_detached_limb_splits_for_its_own_motion_and_near_a_surface(steps: list[int]) -> None:
    tb = _backend()
    room_min = np.array([-50.0, 0.0, -0.8], dtype=np.float32)
    room_max = np.array([5000.0, 40.0, 0.8], dtype=np.float32)
    dl = _limb(tb)
    dl.pos += np.array([30.0, 8.0, 0.0], dtype=np.float32) - dl.pos.mean(axis=0)
    # Open air at 30 m/s: one step (the old rule took 4)
    dl.vel[:] = np.array([30.0, 0.0, 0.0], dtype=np.float32)
    dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert steps[0] == 1
    # A fast spin about its own centre splits
    steps[0] = 0
    c = dl.pos.mean(axis=0)
    r = dl.pos - c[None, :]
    w = 30.0 / float(np.sqrt((r[:, :2] ** 2).sum(axis=1)).max())
    dl.vel[:, 0] = np.float32(30.0) - np.float32(w) * r[:, 1]
    dl.vel[:, 1] = np.float32(w) * r[:, 0]
    dl.vel[:, 2] = np.float32(0.0)
    dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert steps[0] >= 3
    # Falling fast onto the floor: the speed toward it splits
    steps[0] = 0
    dl.pos[:, 1] -= dl.pos[:, 1].min() - np.float32(0.05)
    dl.vel[:] = np.array([0.0, -30.0, 0.0], dtype=np.float32)
    dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert steps[0] == math.ceil(30.0 * DT / rh.LIMB_SPLIT_STEP_M)


def test_a_detached_limb_at_rest_on_the_floor_sleeps_until_the_room_changes(steps: list[int]) -> None:
    tb = _backend()
    room_min = np.array([-50.0, 0.0, -0.8], dtype=np.float32)
    room_max = np.array([5000.0, 40.0, 0.8], dtype=np.float32)
    dl = _limb(tb)
    dl.pos += np.array([10.0, 0.0, 0.0], dtype=np.float32) - dl.pos.mean(axis=0)
    dl.pos[:, 1] -= dl.pos[:, 1].min() - np.float32(0.02)
    for _ in range(int(3.0 / DT)):
        dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert dl.touching_support and dl.rest_s >= rh.LIMB_SLEEP_S and dl.speed < 0.10
    steps[0] = 0
    pos0 = dl.pos.copy()
    age0 = dl.age
    for _ in range(25):
        dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert steps[0] == 0
    assert np.array_equal(dl.pos, pos0)
    assert abs(dl.age - (age0 + 25 * DT)) < 1e-9
    # The room's bounds change (the Field's window slides): it steps again
    room_min = room_min + np.array([1.0, 0.0, 0.0], dtype=np.float32)
    dl.step_substep(DT, GRAV, room_min, room_max, None, None)
    assert steps[0] == 1


def test_a_calm_detached_limb_takes_3_steps_a_tick_and_is_current_at_its_end(steps: list[int]) -> None:
    tb = _backend()
    room_min = np.array([-50.0, 0.0, -0.8], dtype=np.float32)
    room_max = np.array([5000.0, 40.0, 0.8], dtype=np.float32)
    dl = _limb(tb)
    dl.pos += np.array([30.0, 8.0, 0.0], dtype=np.float32) - dl.pos.mean(axis=0)
    dl.vel[:] = np.array([12.0, 3.0, 0.0], dtype=np.float32)
    for sub in range(5):
        dl.step_substep(DT, GRAV, room_min, room_max, None, None, hold_ok=sub < 4)
    assert steps[0] == 3
    assert dl._held_s == 0.0
    assert abs(dl.age - 5 * DT) < 1e-9
    # A limb that rings fast about its own centre is not calm: a step each substep
    steps[0] = 0
    c = dl.pos.mean(axis=0)
    r = dl.pos - c[None, :]
    w = 8.0 / float(np.sqrt((r[:, :2] ** 2).sum(axis=1)).max())
    dl.vel[:, 0] = np.float32(-w) * r[:, 1]
    dl.vel[:, 1] = np.float32(w) * r[:, 0]
    for sub in range(5):
        dl.step_substep(DT, GRAV, room_min, room_max, None, None, hold_ok=sub < 4)
    assert steps[0] == 5
