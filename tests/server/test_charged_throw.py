"""The charged throw of a prop tool (docs/PROTOCOL.md §8, server/prop_throw.py).

Press a prop tool on Boop and hold the pointer still: the charge rises after
the tap window. Let go: the prop flies at the aimed point at the charged speed.
A short tap and a press that moves stay as before. The tool measures the gates
in full: tests/server/measure_charged_throw.py. These tests are a fast subset.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
for _p in (str(REPO_ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from measure_charged_throw import (  # noqa: E402
    CAMS,
    ROOMS,
    Rig,
    _peak_force_on_boop,
    gate_t2,
    gate_t7,
    hold_ticks_for,
)

from server.core import ServerConfig, ServerCore, replay_cmdlog  # noqa: E402
from server.prop_throw import (  # noqa: E402
    CHARGED_SPEED_CAP,
    CHARGED_THROW,
    HOLD_RADIUS_M,
    TAP_S,
    charge_of,
    launch_speed,
)
from server.protocol import (  # noqa: E402
    BTN_ACT,
    MARKER_CHARGE,
    PROTOCOL_VERSION,
    CommandMsg,
    InputMsg,
    pack_command,
    pack_input,
    pack_snapshot,
    room_box,
)
from server.toy_backend import ToyBackend  # noqa: E402

BOWLING = 2
BOWLING_TOOL = 5


def _charge_markers(out: Any, pid: int) -> list[tuple[float, float, float]]:
    return [tuple(m.target) for m in out.markers if m.kind == MARKER_CHARGE and m.slot == pid]


# ---------------------------------------------------------------------------
# Constants and HELLO
# ---------------------------------------------------------------------------


def test_hello_sends_the_charged_throw_constants_and_protocol_stays_1() -> None:
    cfg = ServerConfig(pace="step", test_commands=True, seed=3, pid_file=None, sessions_dir=None, log_file=None)
    core = ServerCore(ToyBackend(repo_root=REPO_ROOT, seed=3), cfg)
    core.initialize()
    try:
        hello = core.hello_payload()
    finally:
        core.shutdown()
    assert PROTOCOL_VERSION == 1 and hello["protocol"] == 1
    ct = hello["charged_throw"]
    assert ct == CHARGED_THROW
    assert ct["marker_kind"] == MARKER_CHARGE == 6
    assert ct["tap_s"] == pytest.approx(0.15)
    assert ct["full_s"] == pytest.approx(ct["tap_s"] + ct["ramp_s"])
    assert ct["hold_radius_m"] == HOLD_RADIUS_M
    assert {p["kind"] for p in ct["props"]} == {0, 1, 2}
    for p in ct["props"]:
        assert p["at_zero"] < p["at_full"] <= ct["speed_cap"] == CHARGED_SPEED_CAP


def test_charge_curve() -> None:
    assert charge_of(0.0) is None
    assert charge_of(TAP_S - 1e-6) is None
    assert charge_of(TAP_S) == 0.0
    assert charge_of(CHARGED_THROW["full_s"]) == pytest.approx(1.0)
    assert charge_of(5.0) == 1.0
    assert launch_speed(BOWLING, 1.0) == pytest.approx(32.0)
    assert launch_speed(BOWLING, 0.0) == pytest.approx(5.8)


# ---------------------------------------------------------------------------
# The gesture: tap, charge, drag
# ---------------------------------------------------------------------------


def test_charge_marker_rises_after_the_tap_window_and_full_charge_gives_32_m_s() -> None:
    rig = Rig("default")
    rig.step(20)
    rig.reset()
    tgt = rig.front_points(1)[0]
    d = rig.ray_to(tgt)
    rig.pointer(d, tool=BOWLING_TOOL, buttons=BTN_ACT, edges=(True, True, False, False))
    pid = rig.tb._held_prop_id
    assert pid is not None
    seen: list[float] = []
    for k in range(hold_ticks_for(1.0)):
        out = rig.step(1)
        m = _charge_markers(out, pid)
        if (k + 1) / 60.0 < TAP_S - 1e-6:
            assert m == [], f"no charge marker inside the tap window (tick {k + 1})"
        if m:
            seen.append(m[0][0])
    assert seen, "the held prop sends a charge marker"
    assert all(b >= a for a, b in zip(seen, seen[1:])), "the charge only rises"
    assert seen[0] < 0.05 and seen[-1] == pytest.approx(1.0, abs=0.02)
    rig.pointer(d, tool=BOWLING_TOOL, buttons=0, edges=(False, False, True, False))
    sp = float(np.linalg.norm(rig.tb._props[pid].vel))
    assert sp == pytest.approx(32.0, abs=0.05)
    assert sp > rig.tb._caps.speed_cap
    out = rig.step(1)
    assert _charge_markers(out, pid) == [], "the marker ends at the release"


def test_short_tap_stays_the_tap_throw() -> None:
    rig = Rig("default")
    rig.step(20)
    for ticks in (1, int(TAP_S * 60) - 1):
        rig.reset()
        tgt = rig.front_points(1)[0]
        d = rig.ray_to(tgt)
        rig.pointer(d, tool=BOWLING_TOOL, buttons=BTN_ACT, edges=(True, True, False, False))
        pid = rig.tb._held_prop_id
        ps = rig.tb._props[pid]
        rig.step(ticks)
        expect = rig.tb._compute_tap_throw_vel(ps.pos.copy(), rig.tb._held_prop_aim_pt.copy(), ps.kind)
        rig.tb._throw.last_throw = None
        rig.pointer(d, tool=BOWLING_TOOL, buttons=0, edges=(False, False, True, False))
        assert np.array_equal(ps.vel, expect), f"a {ticks}-tick tap is today's tap throw"
        assert rig.tb._throw.last_throw is None
        assert not rig.tb._throw.fast_caps


def test_press_that_moves_beyond_the_hold_radius_is_the_drag_of_before() -> None:
    res = gate_t7()
    assert res["hold_radius_m"] == HOLD_RADIUS_M == pytest.approx(0.06)
    assert res["still"]["charged"] and res["still"]["charge_markers"]
    assert res["inside_radius"]["charged"]
    beyond = res["beyond_radius"]
    assert beyond["moved_m"] > HOLD_RADIUS_M
    assert not beyond["charged"] and not beyond["charge_markers"]
    assert beyond["release_speed"] <= 15.0


# ---------------------------------------------------------------------------
# Aim, tunnelling and force
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("room", list(ROOMS))
@pytest.mark.parametrize("charge", [0.5, 1.0])
def test_charged_throw_first_touches_boop_near_the_aimed_point(room: str, charge: float) -> None:
    rig = Rig(room)
    rig.step(20)
    rig.reset()
    pts = rig.front_points(8)
    for i, tgt in enumerate(pts):
        rig.reset()
        r = rig.throw(BOWLING, tgt, charge, follow=20)
        f = r["first"]
        assert f is not None and f["with"] == "boop", f"{room} c{charge} point {i}: first touch {f}"
        assert r["miss_m"] <= 0.08, f"{room} c{charge} point {i}: {r['miss_m'] * 100:.1f} cm from the aim"


def test_fast_props_do_not_tunnel_leave_the_room_or_go_non_finite() -> None:
    res = gate_t2(n_throws=60, seed=11)
    assert res["throws"] == 60
    assert res["tunnel"] == 0
    assert res["outside"] == 0
    assert res["nonfinite"] == 0
    assert res["rollbacks"] == 0


def test_full_charge_bowling_hits_at_least_three_times_harder_than_the_tap() -> None:
    rig = Rig("default")
    rig.step(20)
    rig.reset()
    tgt = rig.front_points(1)[0]
    peaks = {}
    for label, charge in (("tap", None), ("full", 1.0)):
        rig.reset()
        d = rig.ray_to(tgt)
        rig.pointer(d, tool=BOWLING_TOOL, buttons=BTN_ACT, edges=(True, True, False, False))
        pid = rig.tb._held_prop_id
        rig.step(hold_ticks_for(charge))
        rig.pointer(d, tool=BOWLING_TOOL, buttons=0, edges=(False, False, True, False))
        peaks[label], _j = _peak_force_on_boop(rig, pid, 30)
        rig.step(90)
        b = rig.tb._bodies[0]
        assert np.isfinite(b.pos).all() and np.isfinite(b.vel).all()
    assert peaks["full"] >= 3.0 * peaks["tap"] > 0.0
    assert rig.tb._rollback_count == 0


# ---------------------------------------------------------------------------
# Through the core: slow motion and command-log replay
# ---------------------------------------------------------------------------


def _wire_input(seq: int, frame: int, origin: tuple[float, ...], direction: tuple[float, ...], *, tool: int, buttons: int) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=origin,  # type: ignore[arg-type]
            ray_dir=direction,  # type: ignore[arg-type]
            cam_forward=(0.0, 0.0, -1.0),
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=frame,
            pick_vertex=0xFFFFFFFF,
            pick_epoch=1,
        )
    )


def _normalised(s: Any) -> bytes:
    s.server_time = 0.0
    s.frame_ms = 0.0
    # The slow-tick flag (bit 1) comes from the wall clock, like the two times above: a busy host sets it.
    s.flags = int(s.flags) & ~0x02
    return pack_snapshot(s)


class _Session:
    def __init__(self, room: tuple[float, float], sessions_dir: Path | None, cam: tuple[float, float, float]) -> None:
        lo, hi = room_box(*room)
        self.lo, self.hi = lo, hi
        self.factory = lambda seed: ToyBackend(repo_root=REPO_ROOT, seed=seed, room_min=lo, room_max=hi)
        cfg = ServerConfig(pace="step", test_commands=True, seed=42, pid_file=None, sessions_dir=sessions_dir, log_file=None)
        self.core = ServerCore(self.factory(42), cfg)
        self.core.initialize()
        self.core.on_client_connect()
        self.cam = cam
        self.seq = 0
        self.recorded: list[Any] = []

    def cmd(self, payload: dict[str, Any]) -> None:
        self.seq += 1
        self.core.handle(pack_command(CommandMsg(seq=self.seq, payload=payload)))

    def ray(self, point: tuple[float, float, float]) -> tuple[float, float, float]:
        d = np.asarray(point, dtype=np.float64) - np.asarray(self.cam, dtype=np.float64)
        d /= np.linalg.norm(d)
        return (float(d[0]), float(d[1]), float(d[2]))

    def inp(self, point: tuple[float, float, float], *, tool: int, buttons: int) -> None:
        self.seq += 1
        self.core.handle(_wire_input(self.seq, self.core.frame, self.cam, self.ray(point), tool=tool, buttons=buttons))

    def tick(self, n: int) -> list[Any]:
        out = []
        for _ in range(n):
            bundle = self.core.step_tick_bundle()
            if bundle.snapshot is not None:
                self.recorded.append(bundle.snapshot)
                out.append(bundle.snapshot)
        return out

    def charged(self, tool: int, point: tuple[float, float, float], ticks: int) -> list[float]:
        """Press, hold still ``ticks`` ticks, let go. Returns the charge values seen."""
        self.inp(point, tool=tool, buttons=BTN_ACT)
        seen: list[float] = []
        for snap in self.tick(ticks):
            seen += [m.target[0] for m in snap.markers if m.kind == MARKER_CHARGE]
        self.inp(point, tool=tool, buttons=0)
        return seen


def test_slow_motion_does_not_slow_the_charge() -> None:
    s = _Session(ROOMS["default"], None, CAMS["default"])
    try:
        s.cmd({"cmd": "set_sandbox", "on": True})  # every tool unlocked
        s.tick(20)
        s.cmd({"cmd": "set_time_scale", "value": 0.5})
        s.tick(2)
        seen = s.charged(BOWLING_TOOL, (0.0, 0.25, 0.06), hold_ticks_for(1.0) + 1)
    finally:
        s.core.shutdown()
    assert seen and seen[-1] == pytest.approx(1.0, abs=0.03), "the charge counts real seconds"


@pytest.mark.parametrize("name", ["default", "phone", "narrow_tall"])
def test_cmdlog_replay_bit_equal_with_charged_throws(name: str, tmp_path: Path) -> None:
    room = {"default": (2.4, 1.5), "phone": (1.3, 1.5), "narrow_tall": (1.3, 2.6)}[name]
    cam = CAMS["default"] if name == "default" else CAMS["phone"]
    sess_dir = tmp_path / "sessions"
    s = _Session(room, sess_dir, cam)
    try:
        s.cmd({"cmd": "set_sandbox", "on": True})
        s.tick(10)
        full = s.charged(BOWLING_TOOL, (0.0, 0.25, 0.06), hold_ticks_for(1.0) + 2)
        s.tick(50)
        s.cmd({"cmd": "reset"})
        s.tick(20)
        half = s.charged(4, (0.06, 0.30, 0.06), hold_ticks_for(0.5))
        s.tick(30)
        s.charged(3, (-0.05, 0.33, 0.06), 1)  # a tap
        s.tick(30)
        # Replay runs to the last logged message: end with one hover input.
        s.inp((0.0, 0.4, 0.0), tool=0, buttons=0)
        s.tick(1)
    finally:
        s.core.shutdown()
    assert full and full[-1] == pytest.approx(1.0, abs=0.02)
    assert half and half[-1] == pytest.approx(0.5, abs=0.03)
    assert any(math.isfinite(v) for v in full)

    logs = list(sess_dir.glob("*.cmdlog"))
    assert len(logs) == 1
    rep_a = replay_cmdlog(logs[0], s.factory)
    rep_b = replay_cmdlog(logs[0], s.factory)
    assert len(rep_a) == len(rep_b) >= len(s.recorded) - 1 >= 200
    for i, (sa, sb) in enumerate(zip(rep_a, rep_b)):
        assert _normalised(sa) == _normalised(sb), f"{name}: replay bytes differ at tick {i + 1}"
    for i, (sr, sa) in enumerate(zip(s.recorded, rep_a)):
        assert np.array_equal(sr.pos, sa.pos), f"{name}: replay differs from the session at tick {i + 1}"
        assert sr.props == sa.props
        assert sr.markers == sa.markers
