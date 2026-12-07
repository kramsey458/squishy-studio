"""The room follows the screen: the stand-in in each room shape.

A session can start with another room (server/protocol.py room_box: width
1.3-2.4 m, height 1.5-2.6 m, depth 1.6 m). The web preview picks it from the
free space of the screen (client/src/camera_fit.js pickRoom). These tests run
the stand-in in the default room, in the phone room (the room that the rule
picks at 390x844 with the HUD of today: 1.3 x 1.5 m) and in the narrowest and
tallest room (1.3 x 2.6 m): HELLO, walls and ceiling, the drag clamp, the nail
snap, sticky planes, props, the reflexes, and command-log replay (bit-equal).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
for _p in (str(REPO_ROOT), str(E2E_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import protocol_ref as ref  # noqa: E402

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.core import ServerConfig, ServerCore, replay_cmdlog  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    DEFAULT_QUANT_MAX,
    DEFAULT_QUANT_MIN,
    DEFAULT_ROOM_MAX,
    DEFAULT_ROOM_MIN,
    MSG_SNAPSHOT,
    CommandMsg,
    InputMsg,
    check_room,
    pack_command,
    pack_input,
    pack_snapshot,
    quant_for_room,
    room_box,
)
from server.toy_backend import ToyBackend  # noqa: E402
from server.web_entry import WebSession  # noqa: E402

ROOMS = {
    "default": (2.4, 1.5),
    "phone": (1.3, 1.5),
    "narrow_tall": (1.3, 2.6),
}
ROOM_IDS = list(ROOMS)


def _nobusy(*_a: Any) -> None:
    return None


def _backend(room: tuple[float, float], *, preset: int = 1, seed: int = 1, reflexes: bool = True) -> ToyBackend:
    lo, hi = room_box(*room)
    tb = ToyBackend(repo_root=REPO_ROOT, seed=seed, reflexes=reflexes, room_min=lo, room_max=hi)
    tb.initialize(_nobusy)
    tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=_nobusy)
    return tb


class _Run:
    """Step a backend and send pointer input to it, as the core does."""

    def __init__(self, tb: ToyBackend) -> None:
        self.tb = tb
        caps = tb.capabilities()
        self.dt = caps.dt
        self.sub = caps.substeps_per_frame
        self.frame = 0
        self.sim_t = 0.0
        self.seq = 0

    def step(self, n: int = 1) -> Any:
        out = None
        for _ in range(n):
            self.frame += 1
            self.sim_t += self.dt * self.sub
            out = self.tb.step(self.sub, self.dt, self.frame, self.sim_t, busy_cb=_nobusy)
        return out

    def pick_frame(self) -> PickFrame:
        asset = self.tb._require_asset()
        spos = self.tb._bodies[0].pos[asset.surf_vert_ids].copy()
        return PickFrame(frame=self.frame, topo_epoch=self.tb._topo_epoch, surf_pos=spos, props=[])

    def pointer(
        self,
        origin: tuple[float, float, float],
        direction: tuple[float, float, float],
        *,
        tool: int,
        buttons: int,
        edges: tuple[bool, bool, bool, bool],
        pick: int = 0xFFFFFFFF,
    ) -> None:
        self.seq += 1
        inp = ValidatedInput(
            self.seq, self.frame * 16, origin, direction, (0.0, 0.0, -1.0), 0.0,
            buttons, 0, tool, self.frame, pick, 1,
        )
        self.tb.apply_input(inp, ButtonEdges(*edges), self.pick_frame(), allowed_tool=True)


def _out_of_room(tb: ToyBackend) -> float:
    """How far (m) the farthest vertex of Boop is outside the room box (0 when inside)."""
    worst = 0.0
    for b in tb._bodies:
        worst = max(
            worst,
            float(np.maximum(0.0, tb._room_min[None, :] - b.pos).max()),
            float(np.maximum(0.0, b.pos - tb._room_max[None, :]).max()),
        )
    return worst


# ---------------------------------------------------------------------------
# The room box and its limits
# ---------------------------------------------------------------------------


def test_room_box_limits_and_default() -> None:
    assert room_box(2.4, 1.5) == (DEFAULT_ROOM_MIN, DEFAULT_ROOM_MAX)
    assert room_box(1.3, 2.6) == ((-0.65, 0.0, -0.8), (0.65, 2.6, 0.8))
    assert quant_for_room(DEFAULT_ROOM_MIN, DEFAULT_ROOM_MAX) == (DEFAULT_QUANT_MIN, DEFAULT_QUANT_MAX)
    assert quant_for_room(*room_box(1.3, 1.5)) == ((-0.85, -0.2, -1.0), (0.85, 1.7, 1.0))
    for w, h in ((1.2, 1.5), (2.5, 1.5), (1.3, 1.4), (1.3, 2.7), (float("nan"), 1.5)):
        with pytest.raises(ValueError):
            room_box(w, h)
    with pytest.raises(ValueError):
        check_room((-1.0, 0.0, -0.8), (1.2, 1.5, 0.8))  # not centred
    with pytest.raises(ValueError):
        check_room((-1.2, 0.1, -0.8), (1.2, 1.5, 0.8))  # floor not at y = 0
    with pytest.raises(ValueError):
        check_room((-1.2, 0.0, -0.6), (1.2, 1.5, 0.6))  # depth not 1.6 m
    # No room given = the default room, the same caps as before the room option.
    plain = ToyBackend(repo_root=REPO_ROOT)
    assert plain.capabilities().room_min == DEFAULT_ROOM_MIN
    assert plain.capabilities().quant_max == DEFAULT_QUANT_MAX


@pytest.mark.parametrize("name", ROOM_IDS)
def test_hello_room_quant_and_u16_positions(name: str) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)
    tb = ToyBackend(repo_root=REPO_ROOT, seed=3, room_min=lo, room_max=hi)
    cfg = ServerConfig(pace="step", test_commands=True, seed=3, position_encoding="u16", pid_file=None, sessions_dir=None, log_file=None)
    core = ServerCore(tb, cfg)
    core.initialize()
    core.on_client_connect()
    try:
        hello = core.hello_payload()
        assert hello["room"] == {"min": list(lo), "max": list(hi)}
        qlo, qhi = quant_for_room(lo, hi)
        assert hello["quant"] == {"min": list(qlo), "max": list(qhi)}
        # Throw Boop at the far top corner: u16 positions decode inside the room (quant box holds it).
        core.handle(pack_command(CommandMsg(seq=1, payload={"cmd": "test_place", "body": 0, "pos": [0.0, 0.5, 0.0], "vel": [6.0, 9.0, -3.0]})))
        out = core.handle(pack_command(CommandMsg(seq=2, payload={"cmd": "test_step", "frames": 40})))
        snaps = [ref.unpack_snapshot(raw, quant=hello["quant"]) for raw in out if raw[1] == MSG_SNAPSHOT]
        assert snaps
        step = (np.asarray(qhi) - np.asarray(qlo)) / 65535.0
        for s in snaps:
            pos = np.asarray(s.pos, dtype=np.float64)
            assert (pos >= np.asarray(lo) - 0.002 - step).all() and (pos <= np.asarray(hi) + 0.002 + step).all()
        top = max(float(np.asarray(s.pos)[:, 1].max()) for s in snaps)
        assert top > hi[1] - 0.05, f"Boop reached {top:.3f} m, ceiling {hi[1]} m"
    finally:
        core.shutdown()


# ---------------------------------------------------------------------------
# Walls, ceiling, props, drag clamp, nail snap, sticky planes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ROOM_IDS)
def test_hard_throws_and_props_stay_inside_and_reach_every_wall(name: str) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)
    tb = _backend(room, preset=0, seed=11)
    tb.apply_command("set_sandbox", {"on": True}, frame=0, busy_cb=_nobusy)
    run = _Run(tb)
    reached = {"x-": False, "x+": False, "y+": False, "z-": False}
    for vel in ([-12.0, 3.0, 0.0], [12.0, 3.0, 0.0], [0.0, 14.0, 0.0], [0.0, 2.0, -12.0], [9.0, 9.0, -6.0]):
        tb.apply_command("test_launch", {"body": 0, "vel": vel}, frame=run.frame, busy_cb=_nobusy)
        # A bowling ball and a ball fly the other way at the same time.
        com = tb._bodies[0].pos.mean(axis=0)
        tb.apply_command(
            "test_spawn",
            {"kind": 2, "pos": [float(com[0]), 0.3, 0.3], "vel": [-vel[0] * 0.6, 4.0, 0.0]},
            frame=run.frame,
            busy_cb=_nobusy,
        )
        tb.apply_command("test_spawn", {"kind": 0, "pos": [0.0, 0.6, 0.0], "vel": [vel[0], 10.0, vel[2]]}, frame=run.frame, busy_cb=_nobusy)
        for _ in range(45):
            run.step()
            pos = tb._bodies[0].pos
            assert np.isfinite(pos).all()
            assert _out_of_room(tb) < 0.002, f"{name}: Boop {(_out_of_room(tb) * 1000):.2f} mm outside the room"
            for ps in tb._props.values():
                assert (ps.pos >= np.asarray(lo) - 0.002).all() and (ps.pos <= np.asarray(hi) + 0.002).all(), (
                    f"{name}: prop {ps.kind} at {ps.pos} is outside the room"
                )
            reached["x-"] |= float(pos[:, 0].min()) < lo[0] + 0.01
            reached["x+"] |= float(pos[:, 0].max()) > hi[0] - 0.01
            reached["y+"] |= float(pos[:, 1].max()) > hi[1] - 0.01
            reached["z-"] |= float(pos[:, 2].min()) < lo[2] + 0.01
        if len(tb._props) > 6:
            tb.apply_command("clear_props", {}, frame=run.frame, busy_cb=_nobusy)
    assert all(reached.values()), f"{name}: walls reached {reached}"
    assert tb._rollback_count == 0


@pytest.mark.parametrize("name", ROOM_IDS)
def test_drag_beyond_the_wall_clamps_at_the_wall(name: str) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)
    tb = _backend(room)
    run = _Run(tb)
    run.step(20)
    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    v = int(np.argmax(spos[:, 1]))
    p = spos[v]
    run.pointer((float(p[0]), float(p[1]), 1.32), (0.0, 0.0, -1.0), tool=0, buttons=BTN_ACT, edges=(True, True, False, False), pick=v)
    run.step()
    max_x = -9.0
    for k in range(60):
        # The cursor goes 2.5 m past the right wall.
        run.pointer((float(p[0]) + 0.08 * k, 0.6, 1.32), (0.0, 0.0, -1.0), tool=0, buttons=BTN_ACT, edges=(False, True, False, False))
        run.step()
        assert _out_of_room(tb) < 0.002
        max_x = max(max_x, float(tb._bodies[0].pos[:, 0].max()))
    assert tb._grab is not None
    assert abs(float(tb._grab.target[0]) - (hi[0] - 0.03)) < 1e-5, "grab target clamps 3 cm inside the wall"
    assert max_x > hi[0] - 0.01, f"{name}: Boop reached x = {max_x:.3f}, wall at {hi[0]}"


@pytest.mark.parametrize("name", ROOM_IDS)
def test_nail_next_to_the_wall_seats_on_the_wall(name: str) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)
    tb = _backend(room)
    asset = tb._require_asset()
    tb.apply_command("test_place", {"body": 0, "pos": [0.0, 0.45, 0.0], "vel": [0, 0, 0], "rest": True}, frame=0, busy_cb=_nobusy)
    reach = float(tb._bodies[0].pos[asset.surf_vert_ids][:, 0].max())
    # Hand tip 3 cm from the right wall.
    tb.apply_command("test_place", {"body": 0, "pos": [hi[0] - 0.03 - reach, 0.45, 0.0], "vel": [0, 0, 0], "rest": True}, frame=0, busy_cb=_nobusy)
    run = _Run(tb)
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    v = int(np.argmax(spos[:, 0]))
    p = spos[v]
    run.pointer((float(p[0]), float(p[1]), 1.32), (0.0, 0.0, -1.0), tool=2, buttons=BTN_ACT, edges=(True, True, False, False), pick=v)
    run.step()
    targets = [pin.target for pin in tb._pins.values()]
    assert len(targets) == 1
    assert abs(float(targets[0][0]) - (hi[0] - 0.008)) < 1e-5, f"{name}: nail at x = {targets[0][0]}, wall {hi[0]}"
    # The pure snap uses the room planes too (left wall, ceiling).
    snapped = tb._snap_nail_target(np.array([lo[0] + 0.02, hi[1] - 0.03, 0.0], dtype=np.float32))
    assert abs(float(snapped[0]) - (lo[0] + 0.008)) < 1e-6
    assert abs(float(snapped[1]) - (hi[1] - 0.008)) < 1e-6


@pytest.mark.parametrize("name", ROOM_IDS)
def test_sticky_side_wall_and_ceiling_glue_boop(name: str) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)
    glue = {}
    for sticky in (False, True):
        tb = _backend(room)
        run = _Run(tb)
        run.step(5)
        if sticky:
            # Sticky tool: a ray from the middle of the room to the right wall (plane 3), then to the ceiling (plane 1).
            for direction in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
                run.pointer((0.0, 0.6, 0.0), direction, tool=14, buttons=BTN_ACT, edges=(True, True, False, False))
                run.step()
                run.pointer((0.0, 0.6, 0.0), direction, tool=14, buttons=0, edges=(False, False, True, False))
                run.step()
            assert sorted(tb._sticky_surfaces) == [1, 3]
        tb.apply_command("test_place", {"body": 0, "pos": [hi[0] - 0.35, 0.7, 0.0], "vel": [6.0, 1.0, 0.0]}, frame=run.frame, busy_cb=_nobusy)
        run.step(40)
        tb.apply_command("test_launch", {"body": 0, "vel": [0.0, 12.0, 0.0]}, frame=run.frame, busy_cb=_nobusy)
        run.step(40)
        glue[sticky] = int((tb._bodies[0].vattr[:, 2] >= 235).sum())
        assert _out_of_room(tb) < 0.002
    assert glue[False] == 0
    assert glue[True] > 0, f"{name}: no glue marks after hits on the sticky wall and ceiling"


# ---------------------------------------------------------------------------
# Reflexes
# ---------------------------------------------------------------------------


def _brace_trial(room: tuple[float, float], reflexes: bool) -> tuple[float, float, int]:
    """A crate at 5 m/s from 0.85 m away (or 0.15 m inside the left wall, if that is nearer)."""
    lo, _hi = room_box(*room)
    tb = _backend(room, reflexes=reflexes)
    run = _Run(tb)
    run.step(20)
    x0 = max(lo[0] + 0.15, -0.85)
    tb.apply_command("test_spawn", {"kind": 1, "pos": [x0, 0.24, 0.0], "vel": [5.0, 0.35, 0.0]}, frame=run.frame, busy_cb=_nobusy)
    peak = 0.0
    stun_work = 0.0
    stun_ticks = 0
    for _ in range(74):
        was_stunned = tb._bodies[0].mood.stun_timer > 0.0
        out = run.step()
        for s in tb.force_report(out, out.events).samples:
            if s.other == "crate":
                peak = max(peak, s.force)
        if was_stunned:
            stun_ticks += 1
            stun_work = max(stun_work, tb._bodies[0].mood.active_work_j)
    return peak, stun_work, stun_ticks


@pytest.mark.parametrize("name", ROOM_IDS)
def test_reflexes_brace_stun_and_scramble_in_the_room(name: str) -> None:
    room = ROOMS[name]
    f_braced, stun_work, stun_ticks = _brace_trial(room, True)
    f_plain, _, _ = _brace_trial(room, False)
    assert f_plain > 100.0
    assert 1.15 <= f_braced / f_plain <= 1.60, f"{name}: brace ratio {f_braced / f_plain:.3f}"
    assert stun_ticks >= 15
    assert stun_work == 0.0

    # From lying flat on the floor, Boop gets up (60 % of 0.40 m) in 0.8 s to 3.0 s.
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
    tb = _backend(room)
    tb.apply_command("test_place", {"body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0, 0, 0], "rest": True}, frame=0, busy_cb=_nobusy)
    run = _Run(tb)
    t60 = None
    for f in range(1, 211):
        run.step()
        b = tb._bodies[0]
        if t60 is None and f > 5 and float(b.pos[:, 1].max() - b.pos[:, 1].min()) >= 0.24:
            t60 = run.sim_t
    assert t60 is not None and 0.8 <= t60 <= 3.0, f"{name}: get-up time {t60}"


@pytest.mark.parametrize("name", ROOM_IDS)
def test_gravity_flip_lands_on_this_ceiling(name: str) -> None:
    room = ROOMS[name]
    _lo, hi = room_box(*room)
    tb = _backend(room)
    tb.apply_command("set_sandbox", {"on": True}, frame=0, busy_cb=_nobusy)
    tb.apply_command("set_gravity", {"mode": "flip"}, frame=0, busy_cb=_nobusy)
    run = _Run(tb)
    y_top = 0.0
    for _ in range(180):
        run.step()
        assert _out_of_room(tb) < 0.002
        y_top = max(y_top, float(tb._bodies[0].pos[:, 1].max()))
    assert y_top > hi[1] - 0.01, f"{name}: Boop reached y = {y_top:.3f}, ceiling {hi[1]}"


# ---------------------------------------------------------------------------
# Command-log replay is bit-equal in each room
# ---------------------------------------------------------------------------


def _wire_input(seq: int, frame: int, origin: tuple[float, float, float], direction: tuple[float, float, float], *, tool: int, buttons: int, pick: int = 0xFFFFFFFF) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=origin,
            ray_dir=direction,
            cam_forward=(0.0, 0.0, -1.0),
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=frame,
            pick_vertex=pick,
            pick_epoch=1,
        )
    )


def _normalised(s: Any) -> bytes:
    s.server_time = 0.0
    s.frame_ms = 0.0
    # The slow-tick flag (bit 1) comes from the wall clock, like the two times above: a busy host sets it.
    s.flags = int(s.flags) & ~0x02
    return pack_snapshot(s)


@pytest.mark.parametrize("name", ROOM_IDS)
def test_cmdlog_replay_bit_equal_in_the_room(name: str, tmp_path: Path) -> None:
    room = ROOMS[name]
    lo, hi = room_box(*room)

    def factory(seed: int) -> ToyBackend:
        return ToyBackend(repo_root=REPO_ROOT, seed=seed, room_min=lo, room_max=hi)

    sess_dir = tmp_path / "sessions"
    cfg = ServerConfig(pace="step", test_commands=True, seed=42, pid_file=None, sessions_dir=sess_dir, log_file=None)
    core = ServerCore(factory(42), cfg)
    core.initialize()
    core.on_client_connect()
    recorded = []
    seq = 0

    def cmd(payload: dict[str, Any]) -> None:
        nonlocal seq
        seq += 1
        core.handle(pack_command(CommandMsg(seq=seq, payload=payload)))

    def inp(origin: tuple[float, float, float], direction: tuple[float, float, float], *, tool: int, buttons: int) -> None:
        nonlocal seq
        seq += 1
        core.handle(_wire_input(seq, core.frame, origin, direction, tool=tool, buttons=buttons))

    def tick(n: int) -> None:
        for _ in range(n):
            bundle = core.step_tick_bundle()
            if bundle.snapshot is not None:
                recorded.append(bundle.snapshot)

    try:
        cmd({"cmd": "set_sandbox", "on": True})
        tick(5)
        # Hover near Boop (reflexes), sticky right wall, a crate at Boop, a hard throw at the left wall.
        for k in range(8):
            inp((hi[0] - 0.1 - 0.05 * k, 0.32, 1.32), (0.0, 0.0, -1.0), tool=0, buttons=0)
            tick(1)
        inp((0.0, 0.6, 0.0), (1.0, 0.0, 0.0), tool=14, buttons=BTN_ACT)
        tick(1)
        inp((0.0, 0.6, 0.0), (1.0, 0.0, 0.0), tool=14, buttons=0)
        tick(1)
        cmd({"cmd": "test_spawn", "kind": 1, "pos": [max(lo[0] + 0.15, -0.85), 0.24, 0.0], "vel": [5.0, 0.35, 0.0]})
        tick(30)
        cmd({"cmd": "test_launch", "body": 0, "vel": [-11.0, 6.0, 2.0]})
        tick(30)
        # Nail where the ray meets the floor near the right wall, a gravity flip to the ceiling and back.
        inp((hi[0] - 0.05, 1.0, 0.0), (0.0, -1.0, 0.0), tool=2, buttons=BTN_ACT)
        tick(1)
        inp((hi[0] - 0.05, 1.0, 0.0), (0.0, -1.0, 0.0), tool=2, buttons=0)
        tick(1)
        cmd({"cmd": "set_gravity", "mode": "flip"})
        tick(40)
        cmd({"cmd": "set_gravity", "mode": "normal"})
        tick(30)
        # Replay runs to the last logged message: end with one hover input.
        inp((0.0, 0.4, 1.32), (0.0, 0.0, -1.0), tool=0, buttons=0)
        tick(1)
    finally:
        core.shutdown()

    logs = list(sess_dir.glob("*.cmdlog"))
    assert len(logs) == 1
    header = ref_header(logs[0])
    assert header["room"] == {"min": list(lo), "max": list(hi)}

    rep_a = replay_cmdlog(logs[0], factory)
    rep_b = replay_cmdlog(logs[0], factory)
    assert len(rep_a) == len(rep_b) >= len(recorded) - 1 >= 140
    for i, (sa, sb) in enumerate(zip(rep_a, rep_b)):
        assert _normalised(sa) == _normalised(sb), f"{name}: replay bytes differ at tick {i + 1}"
    for i, (sr, sa) in enumerate(zip(recorded, rep_a)):
        assert np.array_equal(sr.pos, sa.pos), f"{name}: replay differs from the session at tick {i + 1}"
        assert sr.props == sa.props

    if room != (2.4, 1.5):
        # A backend in another room cannot replay this log.
        with pytest.raises(ValueError):
            replay_cmdlog(logs[0], lambda s: ToyBackend(repo_root=REPO_ROOT, seed=s))


def ref_header(path: Path) -> dict[str, Any]:
    from server.cmdlog import load_cmdlog

    header, _entries = load_cmdlog(path)
    return header


# ---------------------------------------------------------------------------
# The web preview session and the WebSocket server start option
# ---------------------------------------------------------------------------


def test_web_session_takes_the_room_from_the_page() -> None:
    sess = WebSession(REPO_ROOT, room_width=1.3, room_height=1.5)
    assert sess.core.hello_payload()["room"] == {"min": [-0.65, 0.0, -0.8], "max": [0.65, 1.5, 0.8]}
    plain = WebSession(REPO_ROOT)
    assert plain.core.hello_payload()["room"] == {"min": list(DEFAULT_ROOM_MIN), "max": list(DEFAULT_ROOM_MAX)}
    with pytest.raises(ValueError):
        WebSession(REPO_ROOT, room_width=3.0, room_height=1.5)


def test_server_room_start_option() -> None:
    from server.__main__ import _room_arg, parse_args

    assert parse_args([]).room is None
    assert _room_arg(None) == (None, None)
    assert _room_arg("1.3,2.6") == ((-0.65, 0.0, -0.8), (0.65, 2.6, 0.8))
    for bad in ("1.3", "3.0,1.5", "a,b"):
        with pytest.raises(SystemExit):
            _room_arg(bad)
