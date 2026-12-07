"""Tests for real-time speed on slow devices (60/30/20 Hz) and prop click-to-throw aiming."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
for p in (str(REPO_ROOT), str(E2E_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import protocol_ref as ref  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    EV_IMPACT,
    MSG_SNAPSHOT,
    CommandMsg,
    InputMsg,
    pack_command,
    pack_input,
    unpack_header,
)
from server.web_entry import WebSession  # noqa: E402


def _cmd(seq: int, payload: dict) -> bytes:
    return pack_command(CommandMsg(seq=seq, payload=payload))


def _inp(
    seq: int,
    *,
    buttons: int = 0,
    tool: int = 0,
    ray_origin: tuple[float, float, float] = (0.0, 0.42, 1.32),
    ray_dir: tuple[float, float, float] = (0.0, -0.142, -0.99),
    cam_forward: tuple[float, float, float] = (0.0, -0.142, -0.99),
    pick_vertex: int = 0xFFFFFFFF,
    pick_epoch: int = 1,
) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=ray_origin,
            ray_dir=ray_dir,
            cam_forward=cam_forward,
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=0,
            pick_vertex=pick_vertex,
            pick_epoch=pick_epoch,
        )
    )


def _snapshots(frames: list[bytes]) -> list[object]:
    return [ref.unpack_snapshot(f) for f in frames if unpack_header(f)[1] == MSG_SNAPSHOT]


def _drop_distance_at_rate(hz: int, max_substeps: int, wall_seconds: float = 0.30) -> tuple[float, float, int]:
    """Place Boop high in the room and simulate `wall_seconds` at `hz` achievable ticks/s."""
    sess = WebSession(REPO_ROOT, seed=1, test_commands=True)
    sess.connect()
    sess.initialize()

    # Place Boop at y = 0.85 m (clear of floor for >0.35 s of free fall)
    sess.receive(_cmd(1, {"cmd": "test_place", "body": 0, "pos": [0.0, 0.85, 0.0], "vel": [0.0, 0.0, 0.0]}))
    init_snaps = _snapshots(sess.tick(wall_dt=1.0 / 60.0, max_substeps=5))
    assert init_snaps
    y0 = float(init_snaps[-1].pos.reshape(-1, 3)[:, 1].mean())  # type: ignore[attr-defined]
    sim_t0 = sess.sim_time

    wall_dt = 1.0 / float(hz)
    n_ticks = int(round(wall_seconds * hz))
    last_snap = init_snaps[-1]
    rollbacks = 0
    for _ in range(n_ticks):
        snaps = _snapshots(sess.tick(wall_dt=wall_dt, max_substeps=max_substeps))
        assert snaps
        last_snap = snaps[-1]
        pos = last_snap.pos.reshape(-1, 3)  # type: ignore[attr-defined]
        assert np.isfinite(pos).all()
        if int(last_snap.flags) & 4:  # type: ignore[attr-defined]
            rollbacks += 1

    y1 = float(last_snap.pos.reshape(-1, 3)[:, 1].mean())  # type: ignore[attr-defined]
    sim_elapsed = sess.sim_time - sim_t0
    return (y0 - y1), sim_elapsed, rollbacks


def test_realtime_falling_boop_at_60_30_20_hz() -> None:
    """Wall-clock motion of a falling Boop stays within 10% of real time at 60, 30, and 20 Hz."""
    wall_s = 0.30
    drop_60, sim_60, rb_60 = _drop_distance_at_rate(60, max_substeps=5, wall_seconds=wall_s)
    drop_30, sim_30, rb_30 = _drop_distance_at_rate(30, max_substeps=3, wall_seconds=wall_s)
    drop_20, sim_20, rb_20 = _drop_distance_at_rate(20, max_substeps=2, wall_seconds=wall_s)

    assert rb_60 == 0 and rb_30 == 0 and rb_20 == 0
    # Simulated clock matches wall clock closely at all three achievable tick rates
    assert sim_60 == pytest.approx(wall_s, rel=0.02)
    assert sim_30 == pytest.approx(wall_s, rel=0.02)
    assert sim_20 == pytest.approx(wall_s, rel=0.02)

    # Boop actually fell a substantial distance (~0.35-0.44 m in 0.30 s)
    assert drop_60 > 0.25, drop_60
    # Wall-clock vertical drop stays within 10% of the 60 Hz reference at 30 Hz and 20 Hz
    ratio_30 = drop_30 / drop_60
    ratio_20 = drop_20 / drop_60
    assert 0.90 <= ratio_30 <= 1.10, (drop_60, drop_30, ratio_30)
    assert 0.90 <= ratio_20 <= 1.10, (drop_60, drop_20, ratio_20)


def test_realtime_slow_motion_and_grab_throw_at_20_hz() -> None:
    """Slow-mo honors time_scale at 30 Hz, and grab+flick throw works cleanly at 20 Hz."""
    sess = WebSession(REPO_ROOT, seed=1, test_commands=True)
    sess.connect()
    sess.initialize()

    # Unlock Tier 2 slow-motion and verify 0.25x at 30 Hz over 0.40 s wall -> ~0.10 s sim time
    sess.receive(_cmd(1, {"cmd": "set_sandbox", "on": True}))
    sess.tick(wall_dt=1.0 / 30.0, max_substeps=3)
    sess.receive(_cmd(2, {"cmd": "set_time_scale", "value": 0.25}))
    sess.tick(wall_dt=1.0 / 30.0, max_substeps=3)
    t_start = sess.sim_time
    for _ in range(12):  # 12 * (1/30) = 0.40 s wall
        sess.tick(wall_dt=1.0 / 30.0, max_substeps=3)
    sim_slow = sess.sim_time - t_start
    assert 0.085 <= sim_slow <= 0.115, sim_slow

    # Restore 1.0x and grab + flick throw at 20 Hz
    sess.receive(_cmd(3, {"cmd": "set_time_scale", "value": 1.0}))
    sess.tick(wall_dt=1.0 / 20.0, max_substeps=2)

    seq = 10
    sess.receive(_inp(seq, buttons=BTN_ACT, tool=0, pick_vertex=10, pick_epoch=1))
    sess.tick(wall_dt=1.0 / 20.0, max_substeps=2)
    for k in range(1, 5):
        seq += 1
        sess.receive(
            _inp(seq, buttons=BTN_ACT, tool=0, ray_origin=(0.12 * k, 0.45 + 0.08 * k, 1.32))
        )
        sess.tick(wall_dt=1.0 / 20.0, max_substeps=2)
    seq += 1
    sess.receive(_inp(seq, buttons=0, tool=0, ray_origin=(0.62, 0.85, 1.32)))

    max_speed = 0.0
    for _ in range(12):
        snaps = _snapshots(sess.tick(wall_dt=1.0 / 20.0, max_substeps=2))
        snap = snaps[-1]
        assert np.isfinite(snap.pos).all()  # type: ignore[attr-defined]
        assert (int(snap.flags) & 4) == 0  # no rollback  # type: ignore[attr-defined]
        max_speed = max(max_speed, float(snap.bodies[0].core_speed))  # type: ignore[attr-defined]
    assert max_speed > 1.5, max_speed


@pytest.mark.parametrize("tool_id", [3, 4, 5])
def test_prop_tap_click_shoots_from_camera_and_hits_boop(tool_id: int) -> None:
    """Clicking/tapping on Boop with Ball (3), Crate (4), or Bowling (5) fires straight at Boop."""
    sess = WebSession(REPO_ROOT, seed=1, test_commands=True)
    sess.connect()
    sess.initialize()
    # Unlock all tools so Bowling (tier 2) is also allowed
    sess.receive(_cmd(1, {"cmd": "set_sandbox", "on": True}))
    for _ in range(10):
        sess.tick()

    snap0 = _snapshots(sess.tick())[-1]
    boop_com = snap0.pos.reshape(-1, 3).mean(axis=0)  # type: ignore[attr-defined]
    cam_pos = np.array([0.0, 0.42, 1.32], dtype=np.float64)
    ray_v = boop_com - cam_pos
    ray_dir = tuple((ray_v / np.linalg.norm(ray_v)).tolist())
    cam_fwd = (0.0, -0.142, -0.99)

    # Press with no drag, wait 1 tick, release
    sess.receive(_inp(2, buttons=BTN_ACT, tool=tool_id, ray_origin=tuple(cam_pos.tolist()), ray_dir=ray_dir, cam_forward=cam_fwd))
    snaps_hold = _snapshots(sess.tick())
    assert len(snaps_hold[-1].props) == 1  # type: ignore[attr-defined]
    spawn_z = float(snaps_hold[-1].props[0].pos[2])  # type: ignore[attr-defined]
    assert spawn_z > 0.35, f"prop should spawn on camera side in front of Boop, got z={spawn_z}"

    sess.receive(_inp(3, buttons=0, tool=tool_id, ray_origin=tuple(cam_pos.tolist()), ray_dir=ray_dir, cam_forward=cam_fwd))

    hit_boop = False
    max_boop_speed = 0.0
    for _ in range(30):  # 0.5 s at 60 Hz
        snaps = _snapshots(sess.tick())
        snap = snaps[-1]
        max_boop_speed = max(max_boop_speed, float(snap.bodies[0].core_speed))  # type: ignore[attr-defined]
        for ev in snap.events:  # type: ignore[attr-defined]
            # EV_IMPACT between soft body (0x3...) and prop (0x2...)
            if ev.type == EV_IMPACT and ((ev.b >> 28) & 0xF) == 2:
                hit_boop = True
    assert hit_boop, f"tool {tool_id} tap-throw should hit Boop with an EV_IMPACT"
    assert max_boop_speed > 0.25, max_boop_speed


def test_prop_drag_still_flings_in_drag_direction() -> None:
    """Dragging a spawned Ball sideways flings it along the drag velocity, not tap-throw."""
    sess = WebSession(REPO_ROOT, seed=1)
    sess.connect()
    sess.initialize()
    for _ in range(5):
        sess.tick()

    cam_fwd = (0.0, -0.14, -0.99)
    # Press at x = -0.30, drag right to x = +0.30 over 6 ticks, release
    seq = 1
    sess.receive(_inp(seq, buttons=BTN_ACT, tool=3, ray_origin=(-0.30, 0.42, 1.32), ray_dir=(0.0, -0.10, -0.995), cam_forward=cam_fwd))
    sess.tick()
    for k in range(1, 7):
        seq += 1
        x = -0.30 + 0.10 * k
        sess.receive(_inp(seq, buttons=BTN_ACT, tool=3, ray_origin=(x, 0.42, 1.32), ray_dir=(0.0, -0.10, -0.995), cam_forward=cam_fwd))
        sess.tick()
    seq += 1
    sess.receive(_inp(seq, buttons=0, tool=3, ray_origin=(0.40, 0.42, 1.32), ray_dir=(0.0, -0.10, -0.995), cam_forward=cam_fwd))
    snap_rel = _snapshots(sess.tick())[-1]
    x_rel = float(snap_rel.props[0].pos[0])  # type: ignore[attr-defined]
    snap_later = _snapshots(sess.tick())[-1]
    for _ in range(4):
        snap_later = _snapshots(sess.tick())[-1]
    x_later = float(snap_later.props[0].pos[0])  # type: ignore[attr-defined]
    assert x_later > x_rel + 0.12, (x_rel, x_later)
