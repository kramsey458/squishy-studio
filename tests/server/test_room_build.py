"""The room builder in the stand-in (server/room_build.py, docs/PROTOCOL.md section 11).

The player sets the room size (a long hall, a tall ceiling) and places pieces:
planks, pegs, spike boards, bouncy pads and fans. These tests check that:

- the room grows and shrinks with Boop and the props inside it,
- each piece makes Boop's soft body do something that a player sees,
- each piece acts on a prop,
- a fast ball or a fast Boop does not go through a thin piece,
- the room and the pieces survive a reset, a save and a restore,
- a command log with the builder replays bit-equal,
- 30 pieces do not make the tick much slower,
- the piece space under the room works without the room: bounds up to 40 x 16 m,
  long stage planks, a pad cap per space, params and new kinds, the swept query,
  and a Boop at 34 m/s that does not pass through a thin piece.
"""
from __future__ import annotations

import json
import math
import sys
import time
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

from server.core import ServerConfig, ServerCore, replay_cmdlog  # noqa: E402
from server.protocol import MSG_SCENE, MSG_SNAPSHOT, CommandMsg, pack_command, room_box  # noqa: E402
import server.room_build as rbm  # noqa: E402
from server.room_build import (  # noqa: E402
    KIND_IDS,
    KINDS,
    MAX_PIECES,
    SPACE_HEIGHT_MAX_M,
    SPACE_WIDTH_MAX_M,
    PieceSpace,
    register_kind,
    swept_hits,
)
from server.toy_backend import ToyBackend  # noqa: E402

START = (2.4, 1.5)


def _nobusy(*_a: Any) -> None:
    return None


def _backend(room: tuple[float, float] = START, *, seed: int = 1) -> ToyBackend:
    lo, hi = room_box(*room)
    tb = ToyBackend(repo_root=REPO_ROOT, seed=seed, room_min=lo, room_max=hi)
    tb.initialize(_nobusy)
    return tb


class _Run:
    """Step a backend and send commands to it, as the core does."""

    def __init__(self, tb: ToyBackend) -> None:
        self.tb = tb
        caps = tb.capabilities()
        self.dt = caps.dt
        self.sub = caps.substeps_per_frame
        self.frame = 0
        self.sim_t = 0.0
        self.tick_ms: list[float] = []

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            self.frame += 1
            self.sim_t += self.dt * self.sub
            t0 = time.perf_counter()
            self.tb.step(self.sub, self.dt, self.frame, self.sim_t, busy_cb=_nobusy)
            self.tick_ms.append((time.perf_counter() - t0) * 1000.0)

    def cmd(self, name: str, **args: Any) -> Any:
        out = self.tb.apply_command(name, args, frame=self.frame, busy_cb=_nobusy)
        assert out.ok, (name, args, out)
        return out.result

    def try_cmd(self, name: str, **args: Any) -> Any:
        return self.tb.apply_command(name, args, frame=self.frame, busy_cb=_nobusy)

    def place_boop(self, x: float, y: float, vel: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
        self.cmd("test_place", body=0, pos=[x, y, 0.0], vel=list(vel), rest=True)

    def ball(self, x: float, y: float, vel: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> int:
        return int(self.cmd("test_spawn", kind=0, pos=[x, y, 0.0], vel=list(vel))["prop"])


def _com(tb: ToyBackend, body: int = 0) -> np.ndarray:
    asset = tb._require_asset()
    return asset.Wm_norm_T[-1] @ tb._bodies[body].pos


def _out_of_room(tb: ToyBackend) -> float:
    """How far (m) the farthest vertex or prop is outside the live room box (0 when inside)."""
    worst = 0.0
    lo = tb._room_min
    hi = tb._room_max
    for b in tb._bodies:
        worst = max(worst, float(np.maximum(0.0, lo[None, :] - b.pos).max()), float(np.maximum(0.0, b.pos - hi[None, :]).max()))
    for ps in tb._props.values():
        worst = max(worst, float(np.maximum(0.0, lo - ps.pos).max()), float(np.maximum(0.0, ps.pos - hi).max()))
    return worst


def _lift_speed_caps(tb: ToyBackend, monkeypatch: pytest.MonkeyPatch, speed: float) -> None:
    """Let the stand-in reach ``speed`` for this test (the room has no felt caps, docs/MVP.md)."""
    import dataclasses

    if tb._caps.speed_cap < speed:
        tb._caps = dataclasses.replace(tb._caps, speed_cap=speed)
    throw = getattr(tb, "_throw", None)
    if throw is not None and hasattr(throw, "cap_for"):
        monkeypatch.setattr(throw, "cap_for", lambda ps, sp, cap: max(cap, speed * 1.5))


# ---------------------------------------------------------------------------
# The room size
# ---------------------------------------------------------------------------


def test_room_size_limits_and_bad_values() -> None:
    r = _Run(_backend())
    room = r.tb._build.room_json(r.tb)
    assert room["max_width"] == pytest.approx(19.2)
    assert room["max_height"] == pytest.approx(4.5)
    assert room["max_pieces"] == MAX_PIECES
    res = r.cmd("set_room", width=19.2, height=4.5)
    assert res["min"] == [-9.6, 0.0, -0.8] and res["max"] == [9.6, 4.5, 0.8]
    for bad in ({"width": 19.3, "height": 1.5}, {"width": 2.3, "height": 1.5}, {"width": 2.4, "height": 1.4},
                {"width": float("nan"), "height": 1.5}, {"width": True, "height": 1.5}, {"width": "4", "height": 1.5}):
        out = r.try_cmd("set_room", **bad)
        assert not out.ok and out.error == "range", bad
    # The phone room: 8 widths would be 10.4 m, 3 heights 4.5 m.
    assert set(room["kinds"]) == {"plank", "peg", "spikes", "pad", "fan"}, "SCENE gives the shapes of the room kinds"
    assert room["kinds"]["plank"] == {"r": 0.025, "lo": 0.12, "hi": 4.0, "d": 0.6}
    small = _backend((1.3, 1.5))._build.room_json(_backend((1.3, 1.5)))
    assert small["max_width"] == pytest.approx(10.4) and small["max_height"] == pytest.approx(4.5)


def test_room_grows_and_shrinks_with_boop_and_props_inside() -> None:
    r = _Run(_backend())
    r.step(10)
    r.cmd("set_room", width=19.2, height=4.5)
    r.place_boop(9.2, 0.02)
    ball = r.ball(-9.2, 4.2, (-3.0, 2.0, 0.0))
    r.step(30)
    assert _out_of_room(r.tb) < 0.002
    assert float(_com(r.tb)[0]) > 8.5, "Boop stays at the far end of the hall"
    # Shrink back to the start room: Boop and the ball move inside, no frame of either is outside.
    out = r.try_cmd("set_room", width=2.4, height=1.5)
    assert out.ok and out.discontinuity, "a shrink that moves Boop is a discontinuity"
    assert _out_of_room(r.tb) < 0.002
    for _ in range(60):
        r.step()
        assert _out_of_room(r.tb) < 0.003
    assert np.isfinite(r.tb._bodies[0].pos).all()
    assert float(r.tb._props[ball].pos[1]) < 1.5
    # Boop comes to rest on the floor in the small room again.
    r.step(90)
    assert 0.1 < float(_com(r.tb)[1]) < 0.35


def test_the_right_wall_moves_with_the_room() -> None:
    """The right wall is the door to the Range: in a long hall it is the far wall."""
    r = _Run(_backend())
    r.cmd("set_room", width=9.6, height=1.5)
    ball = r.ball(3.0, 0.3, (12.0, 0.0, 0.0))
    xs = []
    for _ in range(40):
        r.step()
        xs.append(float(r.tb._props[ball].pos[0]))
    assert max(xs) > 4.6, f"the ball reached x = {max(xs):.2f}, the right wall is at 4.8"
    assert max(xs) <= 4.8 + 1e-4
    assert xs[-1] < max(xs), "the ball bounced off the right wall"


def test_hello_keeps_the_start_room_and_scene_carries_the_live_room() -> None:
    lo, hi = room_box(*START)
    cfg = ServerConfig(pace="step", test_commands=True, seed=3, pid_file=None, sessions_dir=None, log_file=None)
    core = ServerCore(ToyBackend(repo_root=REPO_ROOT, seed=3, room_min=lo, room_max=hi), cfg)
    core.initialize()
    core.on_client_connect()
    try:
        assert core.hello_payload()["room"] == {"min": list(lo), "max": list(hi)}
        out = core.handle(pack_command(CommandMsg(seq=1, payload={"cmd": "set_room", "width": 9.6, "height": 3.0})))
        out += core.handle(pack_command(CommandMsg(seq=2, payload={"cmd": "place_piece", "kind": "peg", "pos": [4.0, 1.0]})))
        out += core.handle(pack_command(CommandMsg(seq=3, payload={"cmd": "test_step", "frames": 2})))
        scenes = [json.loads(raw[4:]) for raw in out if raw[1] == MSG_SCENE]
        assert scenes, "a room change sends SCENE"
        last = scenes[-1]
        assert last["room"]["min"] == [-4.8, 0.0, -0.8] and last["room"]["max"] == [4.8, 3.0, 0.8]
        assert [p["kind"] for p in last["pieces"]] == ["peg"]
        assert last["pieces"][0]["pos"] == [4.0, 1.0] and last["pieces"][0]["on"] is True
        assert core.hello_payload()["room"] == {"min": list(lo), "max": list(hi)}, "HELLO keeps the start room"
    finally:
        core.shutdown()


def test_u16_positions_fall_back_to_f32_outside_the_quant_box() -> None:
    lo, hi = room_box(*START)
    cfg = ServerConfig(pace="step", test_commands=True, seed=3, position_encoding="u16", pid_file=None, sessions_dir=None, log_file=None)
    core = ServerCore(ToyBackend(repo_root=REPO_ROOT, seed=3, room_min=lo, room_max=hi), cfg)
    core.initialize()
    core.on_client_connect()
    try:
        hello = core.hello_payload()
        seq = 0

        def cmd(payload: dict[str, Any]) -> list[bytes]:
            nonlocal seq
            seq += 1
            return core.handle(pack_command(CommandMsg(seq=seq, payload=payload)))

        cmd({"cmd": "set_room", "width": 19.2, "height": 1.5})
        cmd({"cmd": "test_place", "body": 0, "pos": [8.0, 0.02, 0.0], "rest": True})
        out = cmd({"cmd": "test_step", "frames": 3})
        snaps = [(raw, ref.unpack_snapshot(raw, quant=hello["quant"])) for raw in out if raw[1] == MSG_SNAPSHOT]
        assert snaps
        for raw, s in snaps:
            assert raw[2] & 1 == 0, "outside the quant box the snapshot is f32"
            assert float(np.asarray(s.pos)[:, 0].mean()) > 7.5
        cmd({"cmd": "test_place", "body": 0, "pos": [0.0, 0.02, 0.0], "rest": True})
        out = cmd({"cmd": "test_step", "frames": 3})
        flags = [raw[2] for raw in out if raw[1] == MSG_SNAPSHOT]
        assert flags and flags[-1] & 1 == 1, "inside the quant box the snapshot is u16 again"
    finally:
        core.shutdown()


# ---------------------------------------------------------------------------
# Each piece on Boop
# ---------------------------------------------------------------------------


def test_plank_carries_boop() -> None:
    r = _Run(_backend((2.4, 2.4)))
    r.cmd("place_piece", kind="plank", pos=[0.0, 1.0], angle=0.0, length=1.0)
    r.place_boop(0.0, 1.25)
    ys = []
    for _ in range(240):
        r.step()
        ys.append(float(_com(r.tb)[1]))
    assert min(ys) > 1.02, f"Boop fell through the plank (com y {min(ys):.3f})"
    assert r.tb._bodies[0].touching_support, "Boop stands on the plank"


def test_peg_holds_a_centred_boop_and_an_offset_boop_rolls_off() -> None:
    r = _Run(_backend((2.4, 2.4)))
    r.cmd("place_piece", kind="peg", pos=[0.0, 1.2], angle=0.0)
    r.place_boop(0.0, 1.45)
    ys = []
    for _ in range(300):
        r.step()
        ys.append(float(_com(r.tb)[1]))
    assert min(ys[60:]) > 1.25, f"Boop hangs on the peg (com y {min(ys[60:]):.3f})"
    b = r.tb._bodies[0]
    d = np.hypot(b.pos[:, 0] - 0.0, b.pos[:, 1] - 1.2)
    assert float(d.min()) > 0.03, "no vertex is inside the peg"

    r = _Run(_backend((2.4, 2.4)))
    r.cmd("place_piece", kind="peg", pos=[0.0, 1.2], angle=0.0)
    r.place_boop(0.2, 1.65)
    r.step(180)
    assert float(_com(r.tb)[1]) < 0.4, "an offset Boop rolls off the peg to the floor"


def test_spikes_catch_hold_and_release_boop() -> None:
    r = _Run(_backend((2.4, 2.4)))
    r.cmd("place_piece", kind="spikes", pos=[0.9, 1.0], angle=math.pi / 2, length=1.2)
    r.place_boop(0.0, 0.9, (5.0, 0.5, 0.0))
    caught_ticks = 0
    first = last = -1
    second = False  # a second catch started (Body 2 can roll into the spikes' low tip on the floor)
    low = 9.0  # the lowest centre after the first catch, before a second catch
    xs = []
    for i in range(240):
        r.step()
        held = len(r.tb._build.space._catches) > 0
        if held:
            caught_ticks += 1
            if first < 0 or (last == i - 1 and not second):  # the first catch: one run of ticks
                first = i if first < 0 else first
                last = i
                xs.append(float(_com(r.tb)[0]))
            else:
                second = True
        elif first >= 0 and not second:
            low = min(low, float(_com(r.tb)[1]))
    assert first >= 0, "the spikes caught Boop"
    hold_s = (last - first + 1) * r.dt * r.sub  # the first catch
    assert 0.5 <= hold_s <= 1.0, f"the spikes held Boop for {hold_s:.2f} s"
    assert max(xs) - min(xs) < 0.15, "Boop stays at the board while held"
    assert low < 0.4, "the first catch lets go and Boop falls to the floor"
    assert len(r.tb._build.space._catches) == 0, "the spikes let go"
    assert float(_com(r.tb)[1]) < 0.4, "then Boop falls to the floor"
    assert int(r.tb._bodies[0].vattr[:, 3].max()) > 0 or caught_ticks > 0


def test_pad_bounces_boop_higher_each_time() -> None:
    r = _Run(_backend((2.4, 2.6)))
    r.cmd("place_piece", kind="pad", pos=[0.0, 0.05], angle=0.0, length=0.6)
    r.place_boop(0.0, 0.8)
    peaks = []
    last = 0.0
    up = False
    for _ in range(400):
        r.step()
        y = float(_com(r.tb)[1])
        if y > last:
            up = True
        elif up:
            peaks.append(last)
            up = False
        last = y
    assert len(peaks) >= 3, peaks
    assert peaks[1] > peaks[0] and peaks[2] > peaks[1], f"each bounce goes higher: {peaks[:4]}"
    assert max(peaks) > 2.0, f"the chain reaches the ceiling: {max(peaks):.2f} m"


def test_fan_lifts_boop_and_keeps_him_up() -> None:
    r = _Run(_backend((2.4, 2.6)))
    r.cmd("place_piece", kind="fan", pos=[0.0, 0.08], angle=0.0)
    r.place_boop(0.0, 0.35)
    ys = []
    xs = []
    for _ in range(360):
        r.step()
        c = _com(r.tb)
        ys.append(float(c[1]))
        xs.append(float(c[0]))
    assert max(ys[:120]) > 1.5, "the fan lifts Boop within 2 s"
    assert min(ys[60:]) > 1.0, "the fan keeps Boop in the air"
    assert max(abs(x) for x in xs) < 0.4, "the jet keeps Boop over the fan"


# ---------------------------------------------------------------------------
# Each piece on a prop
# ---------------------------------------------------------------------------


def _ball_trace(kind: str) -> list[tuple[float, float]]:
    r = _Run(_backend((2.4, 2.6)))
    r.place_boop(-0.9, 0.02)
    r.cmd("place_piece", kind=kind, pos=[0.4, 0.6 if kind != "fan" else 0.08], angle=0.0, length=0.8)
    pid = r.ball(0.4, 1.4)
    out = []
    for _ in range(180):
        r.step()
        ps = r.tb._props[pid]
        out.append((float(ps.pos[0]), float(ps.pos[1])))
    return out


def test_plank_and_peg_hold_a_ball() -> None:
    for kind in ("plank", "peg"):
        tr = _ball_trace(kind)
        assert min(y for _x, y in tr[30:]) > 0.6, f"{kind}: the ball rests on it or bounces off it"


def test_pad_throws_a_ball_higher_than_it_fell() -> None:
    tr = _ball_trace("pad")
    assert max(y for _x, y in tr[30:]) > 1.45, "the pad returns more than the ball brought"


def test_spikes_hold_a_ball_still() -> None:
    tr = _ball_trace("spikes")
    hit = next(i for i, (_x, y) in enumerate(tr) if y < 0.8)
    held = tr[hit + 2: hit + 2 + 30]
    assert max(y for _x, y in held) - min(y for _x, y in held) < 0.005, "the ball stays in the spikes for 0.5 s"


def test_fan_blows_a_ball_up() -> None:
    tr = _ball_trace("fan")
    assert max(y for _x, y in tr) > 1.6, "the jet blows the ball up"
    assert min(y for _x, y in tr[60:]) > 0.5, "and keeps it in the air"


# ---------------------------------------------------------------------------
# Fast things do not go through thin pieces
# ---------------------------------------------------------------------------


def test_swept_hits_catch_a_jump_over_a_thin_piece() -> None:
    a0 = np.array([0.0, 0.0, 0.0, 0.5])
    b0 = np.array([0.5, -0.5, 0.5, 0.5])
    a1 = np.array([0.0, 0.0, 0.0, 0.5])
    b1 = np.array([-0.5, 0.5, 0.2, -0.5])
    hit, ea, eb, na, nb = swept_hits(a0, b0, a1, b1, 0.3, 0.03)
    assert hit.tolist() == [True, True, False, False]
    assert eb[0] == pytest.approx(0.03) and nb[0] == 1.0
    assert eb[1] == pytest.approx(-0.03) and nb[1] == -1.0
    # A peg (hl = 0): a path through its centre hits the near side of the circle.
    hit, ea, eb, na, nb = swept_hits(np.array([-1.0]), np.array([0.0]), np.array([1.0]), np.array([0.0]), 0.0, 0.05)
    assert hit[0] and ea[0] == pytest.approx(-0.05) and na[0] == pytest.approx(-1.0)


@pytest.mark.parametrize("speed", [100.0, 300.0, 400.0])
@pytest.mark.parametrize("kind", ["plank", "peg", "pad", "spikes"])
def test_a_fast_ball_does_not_pass_through_a_piece(kind: str, speed: float, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _Run(_backend())
    _lift_speed_caps(r.tb, monkeypatch, speed)
    r.place_boop(-0.9, 0.02)
    r.cmd("place_piece", kind=kind, pos=[0.6, 0.6], angle=math.pi / 2 if kind != "peg" else 0.0, length=1.0)
    pid = r.ball(0.1, 0.6, (speed, 0.0, 0.0))
    r.step(1)
    ps = r.tb._props[pid]
    assert float(ps.pos[0]) < 0.6, f"{kind}: the ball went through at {speed:.0f} m/s (x = {float(ps.pos[0]):.2f})"
    rb = ps.bounding_radius()
    # Until the ball leaves the line of the piece, it stays on the near side.
    for _ in range(10):
        r.step()
        x, y = float(ps.pos[0]), float(ps.pos[1])
        if abs(y - 0.6) < 0.035 + rb * 0.5:
            assert x < 0.6, f"{kind}: the ball is on the far side at {speed:.0f} m/s"


@pytest.mark.parametrize("speed", [60.0, 120.0])
def test_a_fast_boop_does_not_pass_through_a_plank(speed: float, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _Run(_backend())
    _lift_speed_caps(r.tb, monkeypatch, speed)
    r.cmd("place_piece", kind="plank", pos=[0.6, 0.25], angle=math.pi / 2, length=1.2)
    r.place_boop(-0.6, 0.02, (speed, 0.0, 0.0))
    b = r.tb._bodies[0]
    for _ in range(40):
        r.step()
        assert int((b.pos[:, 0] > 0.6 + 0.04).sum()) == 0, f"vertices went through the plank at {speed:.0f} m/s"
    assert np.isfinite(b.pos).all()


# ---------------------------------------------------------------------------
# Commands, reset, save and replay
# ---------------------------------------------------------------------------


def test_place_move_remove_clear_and_the_safety_limit() -> None:
    r = _Run(_backend())
    pid = r.cmd("place_piece", kind="plank", pos=[0.0, 0.8], angle=0.3, length=0.7)["id"]
    pc = r.tb._build.pieces[pid]
    assert (pc.kind, pc.x, pc.y, pc.angle, pc.length) == ("plank", 0.0, 0.8, 0.3, 0.7)
    r.cmd("move_piece", id=pid, pos=[0.5, 1.0])
    pc = r.tb._build.pieces[pid]
    assert (pc.x, pc.y, pc.angle, pc.length) == (0.5, 1.0, 0.3, 0.7)
    r.cmd("move_piece", id=pid, angle=-0.2, length=99.0)
    assert r.tb._build.pieces[pid].length == KINDS["plank"]["hi"], "the length clamps to the kind's range"
    # A position outside the room clamps inside it.
    r.cmd("move_piece", id=pid, pos=[50.0, -3.0])
    pc = r.tb._build.pieces[pid]
    assert pc.x < 1.2 and pc.y > 0.0
    r.cmd("remove_piece", id=pid)
    assert pid not in r.tb._build.pieces
    for bad in ({"kind": "rocket", "pos": [0.0, 0.5]}, {"kind": "peg", "pos": [float("nan"), 0.5]},
                {"kind": "peg", "pos": [0.0]}, {"kind": "peg", "pos": [0.0, 0.5], "angle": float("inf")}):
        assert not r.try_cmd("place_piece", **bad).ok, bad
    assert not r.try_cmd("remove_piece", id=pid).ok
    assert not r.try_cmd("move_piece", id=True).ok
    for i in range(MAX_PIECES):
        r.cmd("place_piece", kind="peg", pos=[-1.0 + (i % 20) * 0.1, 0.2 + (i // 20) * 0.2])
    out = r.try_cmd("place_piece", kind="peg", pos=[0.0, 1.0])
    assert not out.ok and out.result == {"reason": "max_pieces"}
    assert r.cmd("clear_pieces")["removed"] == MAX_PIECES
    assert not r.tb._build.pieces


def test_place_and_remove_send_one_tool_event_each() -> None:
    r = _Run(_backend())
    out = r.tb.apply_command("place_piece", {"kind": "pad", "pos": [0.0, 0.3]}, frame=0, busy_cb=_nobusy)
    assert len(out.events) == 1 and out.events[0].b == 1
    out = r.tb.apply_command("remove_piece", {"id": out.result["id"]}, frame=0, busy_cb=_nobusy)
    assert len(out.events) == 1 and out.events[0].b == 2


def test_reset_keeps_the_room_and_the_pieces_and_a_seed_reset_does_not() -> None:
    r = _Run(_backend())
    r.cmd("set_room", width=4.8, height=3.0)
    r.cmd("place_piece", kind="fan", pos=[1.5, 0.1])
    r.cmd("reset")
    assert float(r.tb._room_max[0]) == pytest.approx(2.4) and len(r.tb._build.pieces) == 1
    r.tb.reset_for_seed(5, busy_cb=_nobusy)
    assert float(r.tb._room_max[0]) == pytest.approx(1.2) and not r.tb._build.pieces


def _save_from_scene(tb: ToyBackend) -> dict[str, Any]:
    """What the page keeps in localStorage (client/src/room_build_logic.js buildSaveFromScene)."""
    room = tb._build.room_json(tb)
    return {
        "room": {"width": room["max"][0] - room["min"][0], "height": room["max"][1] - room["min"][1]},
        "pieces": [{k: p[k] for k in ("kind", "pos", "angle", "length")} for p in tb._build.pieces_json()],
    }


def test_save_and_restore_round_trip() -> None:
    a = _Run(_backend())
    a.cmd("set_room", width=9.6, height=3.0)
    a.cmd("place_piece", kind="plank", pos=[-3.0, 1.0], angle=0.25, length=1.5)
    a.cmd("place_piece", kind="spikes", pos=[4.2, 2.5], angle=-1.0, length=0.9)
    a.cmd("place_piece", kind="fan", pos=[0.5, 0.1], angle=0.4)
    saved = json.loads(json.dumps(_save_from_scene(a.tb)))

    b = _Run(_backend())
    res = b.cmd("restore_build", **saved)
    assert res["placed"] == 3
    assert b.tb._build.room_json(b.tb)["max"] == [4.8, 3.0, 0.8]
    got = [{k: p[k] for k in ("kind", "pos", "angle", "length")} for p in b.tb._build.pieces_json()]
    assert got == saved["pieces"]
    assert all(p["on"] for p in b.tb._build.pieces_json())

    # The same save in a smaller room: the far pieces wait, off, and come back when the room grows.
    c = _Run(_backend())
    c.cmd("restore_build", room={"width": 2.4, "height": 1.5}, pieces=saved["pieces"])
    on = {p["kind"]: p["on"] for p in c.tb._build.pieces_json()}
    assert on == {"plank": False, "spikes": False, "fan": True}
    c.cmd("set_room", width=9.6, height=3.0)
    assert all(p["on"] for p in c.tb._build.pieces_json())
    # A broken save does no harm.
    d = _Run(_backend())
    res = d.cmd("restore_build", room={"width": "x"}, pieces=[{"kind": "peg"}, 5, None, {"kind": "pad", "pos": [0, 0.2]}])
    assert res["placed"] == 1


def test_restore_moves_boop_into_a_restored_room_without_harm() -> None:
    r = _Run(_backend())
    r.cmd("restore_build", room={"width": 19.2, "height": 4.5}, pieces=[{"kind": "pad", "pos": [0.0, 0.05], "angle": 0.0, "length": 0.6}])
    r.place_boop(0.0, 0.8)
    r.step(120)
    assert np.isfinite(r.tb._bodies[0].pos).all()
    assert _out_of_room(r.tb) < 0.002


def test_cmdlog_replay_bit_equal_with_the_builder(tmp_path: Path) -> None:
    lo, hi = room_box(*START)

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

    def tick(n: int) -> None:
        for _ in range(n):
            bundle = core.step_tick_bundle()
            if bundle.snapshot is not None:
                recorded.append(bundle.snapshot)

    try:
        tick(3)
        cmd({"cmd": "set_room", "width": 7.2, "height": 3.0})
        cmd({"cmd": "place_piece", "kind": "pad", "pos": [0.0, 0.05], "angle": 0.0, "length": 0.6})
        cmd({"cmd": "place_piece", "kind": "fan", "pos": [2.0, 0.1], "angle": 0.0})
        cmd({"cmd": "place_piece", "kind": "spikes", "pos": [3.4, 1.4], "angle": 1.5708, "length": 1.0})
        cmd({"cmd": "place_piece", "kind": "peg", "pos": [-1.5, 1.0]})
        cmd({"cmd": "test_place", "body": 0, "pos": [0.0, 0.7, 0.0], "rest": True})
        tick(40)
        cmd({"cmd": "test_spawn", "kind": 0, "pos": [1.0, 1.0, 0.0], "vel": [8.0, 2.0, 0.0]})
        cmd({"cmd": "test_launch", "body": 0, "vel": [9.0, 3.0, 0.0]})
        tick(60)
        cmd({"cmd": "move_piece", "id": 2, "pos": [-2.0, 0.1]})
        cmd({"cmd": "set_room", "width": 4.8, "height": 1.5})
        tick(40)
        cmd({"cmd": "remove_piece", "id": 1})
        tick(20)
        # A replay runs to the last logged message: end with one command.
        cmd({"cmd": "clear_pieces"})
        tick(1)
    finally:
        core.shutdown()

    logs = list(sess_dir.glob("*.cmdlog"))
    assert len(logs) == 1
    rep_a = replay_cmdlog(logs[0], factory)
    rep_b = replay_cmdlog(logs[0], factory)
    assert len(rep_a) == len(rep_b) >= len(recorded) - 1 >= 150
    for i, (sa, sb) in enumerate(zip(rep_a, rep_b)):
        assert np.array_equal(sa.pos, sb.pos), f"replays differ at tick {i + 1}"
    for i, (sr, sa) in enumerate(zip(recorded, rep_a)):
        assert np.array_equal(sr.pos, sa.pos), f"replay differs from the session at tick {i + 1}"
        assert sr.props == sa.props


# ---------------------------------------------------------------------------
# Speed
# ---------------------------------------------------------------------------


def _tick_times(n_pieces: int) -> np.ndarray:
    """Tick times (ms) with Boop thrown about among ``n_pieces`` pieces packed in 4.4 m of a full hall."""
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    rng = np.random.default_rng(3)
    kinds = list(KINDS)
    for i in range(n_pieces):
        k = kinds[i % len(kinds)]
        x = float(rng.uniform(-2.2, 2.2))
        y = 0.08 if k == "fan" else float(rng.uniform(0.1, 2.3))
        r.cmd("place_piece", kind=k, pos=[x, y], angle=0.0 if k == "fan" else float(rng.uniform(-1.5, 1.5)), length=0.6)
    for j in range(4):
        r.cmd("test_spawn", kind=j % 3, pos=[-1.5 + j, 1.8, 0.0], vel=[2.0, 0.0, 0.0])
    r.place_boop(-1.8, 1.2, (6.0, 3.0, 0.0))
    r.step(20)
    r.tick_ms.clear()
    for i in range(360):
        if i % 60 == 0:
            r.place_boop(float(rng.uniform(-2, 2)), 1.5, (float(rng.uniform(-8, 8)), 4.0, 0.0))
        r.step()
    return np.asarray(r.tick_ms)


def test_thirty_pieces_around_boop_keep_the_tick_inside_the_frame() -> None:
    """One tick (5 substeps) with 30 pieces around Boop takes well under a 60 Hz frame (16.7 ms).

    The gate is 11 ms at p95: two thirds of the frame, the rest is for the server loop and the send.
    """
    ms = _tick_times(30)
    p50 = float(np.median(ms))
    p95 = float(np.percentile(ms, 95))
    assert p95 < 11.0, f"tick p50 {p50:.2f} ms, p95 {p95:.2f} ms with 30 pieces"


# ---------------------------------------------------------------------------
# The piece space under the room (a Range stage loads its rig into one, docs/RANGE.md section 4)
# ---------------------------------------------------------------------------


def test_a_space_takes_bounds_up_to_forty_by_sixteen_and_a_piece_outside_is_off() -> None:
    sp = PieceSpace((0.0, 0.0), (SPACE_WIDTH_MAX_M, SPACE_HEIGHT_MAX_M))
    ids = sp.load(
        [
            {"kind": "plank", "pos": [35.0, 12.0], "angle": 0.0, "length": 2.0},
            {"kind": "peg", "pos": [39.5, 15.5]},
            {"kind": "pad", "pos": [45.0, 1.0]},
            {"kind": "nope", "pos": [1.0, 1.0]},
            "not a piece",
        ]
    )
    assert len(ids) == 3, "a bad item is skipped"
    on = {sp.pieces[i].kind: sp.pieces[i].on for i in ids}
    assert on == {"plank": True, "peg": True, "pad": False}, "the space culls by its own bounds"
    assert [p.pid for p in sp.query(34.0, 11.0, 36.0, 13.0)] == [ids[0]]
    sp.set_bounds((10.0, 0.0), (50.0, 16.0))
    assert all(sp.pieces[i].on for i in ids), "a piece goes on when the bounds take it in"
    with pytest.raises(ValueError):
        sp.set_bounds((0.0, 0.0), (40.5, 16.0))
    with pytest.raises(ValueError):
        PieceSpace((0.0, 0.0), (10.0, 16.5))
    with pytest.raises(ValueError):
        PieceSpace((0.0, 0.0), (10.0, 5.0), pad_speed_max=0.0)


def test_a_stage_space_takes_long_planks_and_the_room_keeps_its_limit() -> None:
    stage = PieceSpace((0.0, 0.0), (36.0, 9.0), length_max=36.0)
    plank = stage.make_piece({"kind": "plank", "pos": [11.0, 4.2], "angle": 0.0, "length": 14.0})
    assert plank is not None and plank.length == 14.0, "a stage plank can be longer than 4 m"
    over = stage.make_piece({"kind": "plank", "pos": [11.0, 4.2], "length": 50.0})
    assert over is not None and over.length == 36.0
    peg = stage.make_piece({"kind": "peg", "pos": [1.0, 1.0], "length": 9.0})
    fan = stage.make_piece({"kind": "fan", "pos": [1.0, 1.0], "length": 9.0})
    assert peg is not None and peg.length == 0.0
    assert fan is not None and fan.length == pytest.approx(0.24), "a peg and a fan keep their size"
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    pid = r.cmd("place_piece", kind="plank", pos=[0.0, 1.0], length=14.0)["id"]
    assert r.tb._build.pieces[pid].length == KINDS["plank"]["hi"], "the room keeps 4 m"


def test_params_and_a_registered_kind_stay_out_of_the_room(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rbm, "KINDS", dict(rbm.KINDS))
    monkeypatch.setattr(rbm, "KIND_IDS", dict(rbm.KIND_IDS))
    kid = register_kind("barrier", r=0.05, lo=0.2, hi=6.0, d=1.0)
    assert kid == len(KIND_IDS), "a new kind gets the next id"
    assert {k: rbm.KIND_IDS[k] for k in KIND_IDS} == KIND_IDS, "the ids of the room kinds do not change"
    sp = PieceSpace((0.0, 0.0), (20.0, 6.0))
    item = {
        "kind": "barrier",
        "pos": [8.0, 1.0],
        "angle": math.pi / 2,
        "length": 2.0,
        "params": {"need_n": 1200, "material": "cardboard"},
    }
    [pid] = sp.load([item, {**item, "params": {"bad": {"nested": 1}}}, {**item, "params": {"x": math.inf}}])
    assert sp.pieces[pid].params == {"need_n": 1200.0, "material": "cardboard"}
    assert sp.pieces_json()[0]["params"] == {"need_n": 1200.0, "material": "cardboard"}
    assert "params" not in PieceSpace((0.0, 0.0), (2.0, 2.0)).make_piece({"kind": "peg", "pos": [1, 1]}).to_json()
    r = _Run(_backend())
    out = r.try_cmd("place_piece", kind="barrier", pos=[0.5, 0.5])
    assert not out.ok, "the room tray has the five room kinds only"
    out = r.try_cmd("place_piece", kind="plank", pos=[0.5, 0.5], params={"need_n": 5.0})
    assert out.ok and "params" not in r.tb._build.pieces_json()[0], "a room piece has no params"


def test_a_kind_hook_sees_the_hits_and_can_switch_its_piece_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The way the Range adds a barrier: a hook sums the impulse and switches the piece off."""
    monkeypatch.setattr(rbm, "KINDS", dict(rbm.KINDS))
    monkeypatch.setattr(rbm, "KIND_IDS", dict(rbm.KIND_IDS))
    register_kind("barrier", r=0.03, lo=0.2, hi=6.0, d=1.0)
    r = _Run(_backend())
    space = r.tb._build.space
    pc = space.make_piece({"kind": "barrier", "pos": [0.6, 0.7], "angle": math.pi / 2, "length": 1.4})
    space.put(pc)
    got: dict[str, float] = {"prop": 0.0, "body": 0.0}

    def on_prop(tb: Any, ps: Any, piece: Any, imp: float, v_close: float) -> None:
        got["prop"] += imp
        if got["prop"] > 1.0:
            space.set_enabled(piece.pid, False)

    def on_body(tb: Any, body: Any, asset: Any, piece: Any, imp: float, v_close: float, dt: float) -> None:
        got["body"] += imp

    space.prop_hooks["barrier"] = on_prop
    space.body_hooks["barrier"] = on_body
    r.place_boop(0.0, 0.02, (4.0, 0.0, 0.0))
    r.step(20)
    assert got["body"] > 0.0, "the body hook saw Boop hit"
    assert got["prop"] == 0.0 and space.pieces[pc.pid].on
    assert float(r.tb._bodies[0].pos[:, 0].max()) < 0.6, "the barrier stopped Boop"
    r.place_boop(-0.9, 0.02)
    first = r.ball(0.1, 0.5, (8.0, 0.0, 0.0))
    r.step(10)
    assert got["prop"] > 1.0 and not space.pieces[pc.pid].on, "the hook switched the barrier off"
    assert float(r.tb._props[first].pos[0]) < 0.6
    r.tb._props.pop(first)
    second = r.ball(0.1, 1.2, (8.0, 0.0, 0.0))
    r.step(10)
    assert float(r.tb._props[second].pos[0]) > 0.6, "a piece that is off stops nothing"


@pytest.mark.parametrize("cap", [15.0, 38.0])
def test_the_pad_cap_is_a_space_parameter(cap: float, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _Run(_backend())
    r.cmd("set_room", width=2.4, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, 60.0)
    r.tb._build.space.pad_speed_max = cap
    r.place_boop(-0.9, 0.02)
    r.cmd("place_piece", kind="pad", pos=[0.4, 0.3], angle=0.0, length=1.0)
    pid = r.ball(0.4, 1.2, (0.0, -30.0, 0.0))
    peak = 0.0
    for _ in range(8):
        r.step()
        peak = max(peak, float(r.tb._props[pid].vel[1]))
    assert cap - 1.0 < peak <= cap + 1e-3, f"the ball left the pad at {peak:.2f} m/s with a cap of {cap}"


@pytest.mark.parametrize("cap", [15.0, 38.0])
def test_the_pad_cap_holds_on_boop_and_stays_under_the_vertex_limit(cap: float, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _Run(_backend())
    r.cmd("set_room", width=2.4, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, 30.0)
    v_lim = r.tb._caps.speed_cap * 1.4
    r.tb._build.space.pad_speed_max = cap
    r.cmd("place_piece", kind="pad", pos=[0.0, 0.3], angle=0.0, length=1.6)
    r.place_boop(0.0, 1.4, (0.0, -25.0, 0.0))
    peak = 0.0
    asset = r.tb._require_asset()
    for _ in range(12):
        r.step()
        peak = max(peak, float((asset.Wm_norm_T[-1] @ r.tb._bodies[0].vel)[1]))
    want = min(cap, v_lim)
    assert peak <= want + 0.5, f"Boop left the pad at {peak:.2f} m/s, over the cap {want:.1f}"
    assert peak > min(want, 25.0 * 1.3) * 0.6, f"Boop left the pad at only {peak:.2f} m/s (cap {want:.1f})"


def test_query_swept_names_each_piece_on_the_path_of_a_moving_box() -> None:
    sp = PieceSpace((0.0, 0.0), (40.0, 16.0))
    [pid] = sp.load([{"kind": "plank", "pos": [10.0, 2.0], "angle": math.pi / 2, "length": 2.0}])
    lo, hi = (0.0, 1.6), (0.5, 2.4)
    assert [p.pid for p in sp.query_swept(lo, hi, (12.0, 0.0))] == [pid], "the path goes through it"
    assert sp.query_swept(lo, hi, (5.0, 0.0)) == [], "the path stops short"
    assert sp.query_swept(lo, hi, (12.0, 4.0)) == [], "the path goes over it"
    assert sp.query_swept(lo, hi, (-12.0, 0.0)) == [], "the path goes away"

    # Never a miss: a box that touches a piece anywhere on its path names it.
    rng = np.random.default_rng(7)
    items = []
    for i in range(40):
        kind = ["plank", "peg", "pad", "spikes", "fan"][i % 5]
        items.append(
            {
                "kind": kind,
                "pos": [float(rng.uniform(1, 39)), float(rng.uniform(1, 15))],
                "angle": float(rng.uniform(-3, 3)),
                "length": float(rng.uniform(0.2, 3.0)),
            }
        )
    sp.clear()
    sp.load(items)
    pieces = list(sp.pieces.values())
    ts = np.linspace(0.0, 1.0, 61)
    gx, gy = np.meshgrid(np.linspace(0.0, 1.0, 6), np.linspace(0.0, 1.0, 6))
    named_total = 0
    touched_total = 0
    for _ in range(300):
        lo = rng.uniform([0.0, 0.0], [38.0, 14.0])
        size = rng.uniform(0.05, 1.2, 2)
        d = rng.normal(0.0, 5.0, 2)
        named = {p.pid for p in sp.query_swept(lo, lo + size, d)}
        pts = (lo[None, :] + np.stack([gx.ravel(), gy.ravel()], axis=1) * size[None, :])
        pts = (pts[None, :, :] + ts[:, None, None] * d[None, None, :]).reshape(-1, 2)
        for pc in pieces:
            ax, ay, bx, by = pc.ends()
            sx, sy = bx - ax, by - ay
            L2 = max(1e-18, sx * sx + sy * sy)
            t = np.clip(((pts[:, 0] - ax) * sx + (pts[:, 1] - ay) * sy) / L2, 0.0, 1.0)
            dist = np.hypot(pts[:, 0] - ax - t * sx, pts[:, 1] - ay - t * sy)
            if float(dist.min()) < pc.r:
                touched_total += 1
                assert pc.pid in named, "the swept query missed a piece that the box touched"
        named_total += len(named)
    assert touched_total > 20, "the random paths touched pieces"
    assert named_total < touched_total * 3, "the query names few pieces that the box misses"


def test_near_body_names_the_plank_ahead_of_a_boop_at_34_m_s(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, 34.0)
    pid = r.cmd("place_piece", kind="plank", pos=[6.0, 1.0], angle=math.pi / 2, length=2.0)["id"]
    r.place_boop(0.0, 0.02, (34.0, 0.0, 0.0))
    b = r.tb._bodies[0]
    space = r.tb._build.space
    two_ticks = 2.0 * r.dt * r.sub
    assert space.near_body(b.pos, b.vel, two_ticks) == [], "6 m away: not near in two ticks"
    assert [p.pid for p in space.near_body(b.pos, b.vel, 0.2)] == [pid], "near in 0.2 s"
    assert space.near_body(b.pos, -b.vel, 0.2) == [], "not near when he flies away"


@pytest.mark.parametrize("vel", [(34.0, 0.0), (33.0, 8.0)], ids=["level", "rising"])
@pytest.mark.parametrize("kind", ["plank", "pad", "spikes"])
def test_a_boop_at_34_m_s_does_not_pass_through_a_thin_piece(
    kind: str, vel: tuple[float, float], monkeypatch: pytest.MonkeyPatch
) -> None:
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, 34.0)
    x_p = 4.0
    r.cmd("place_piece", kind=kind, pos=[x_p, 1.0], angle=math.pi / 2, length=2.0)
    r.place_boop(0.0, 0.02, (vel[0], vel[1], 0.0))
    b = r.tb._bodies[0]
    reached = 0.0
    for _ in range(40):
        r.step()
        reached = max(reached, float(b.pos[:, 0].max()))
        far = int((b.pos[:, 0] > x_p + 0.06).sum())
        assert far == 0, f"{far} vertices went through the {kind} at 34 m/s"
    assert reached > x_p - 0.1, "Boop reached the piece"
    assert np.isfinite(b.pos).all()


@pytest.mark.parametrize("speed", [100.0, 400.0])
@pytest.mark.parametrize("kind", ["plank", "pad", "spikes", "peg"])
def test_a_boop_flung_at_the_safety_limit_does_not_pass_through_a_piece(
    kind: str, speed: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The room has no felt caps (docs/MVP.md): Boop can fly at up to 400 m/s (server/limits.py)."""
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, speed)
    x_p = 5.0
    if kind == "peg":
        r.cmd("place_piece", kind="peg", pos=[x_p, 0.25])
    else:
        r.cmd("place_piece", kind=kind, pos=[x_p, 1.0], angle=math.pi / 2, length=2.0)
    r.place_boop(-5.0, 0.02, (speed, 0.0, 0.0))
    b = r.tb._bodies[0]
    reached = -1e9
    for _ in range(30):
        r.step()
        assert np.isfinite(b.pos).all()
        reached = max(reached, float(b.pos[:, 0].max()))
        if kind == "peg":
            # A peg is a small circle: Boop can wrap round it, but no point goes through its core.
            d = np.hypot(b.pos[:, 0] - x_p, b.pos[:, 1] - 0.25)
            assert float(d.min()) > 0.5 * 0.035, f"a vertex in the core of the peg at {speed} m/s: {float(d.min()):.4f} m"
        else:
            far = int((b.pos[:, 0] > x_p + 0.06).sum())
            assert far == 0, f"{far} vertices went through the {kind} at {speed} m/s"
    assert reached > x_p - 0.3, "Boop reached the piece"


def test_a_stage_space_stops_a_boop_at_34_m_s_with_a_long_plank(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Range-like space: its own bounds (wider than the room), a long plank, the Range pad cap."""
    r = _Run(_backend())
    r.cmd("set_room", width=19.2, height=4.5)
    _lift_speed_caps(r.tb, monkeypatch, 34.0)
    stage = PieceSpace((-9.6, 0.0), (30.4, 16.0), pad_speed_max=38.0, length_max=36.0)
    wall, far_away = stage.load(
        [
            {"kind": "plank", "pos": [5.0, 3.0], "angle": math.pi / 2, "length": 6.0},
            {"kind": "plank", "pos": [20.0, 1.0], "angle": 0.0, "length": 12.0},
        ]
    )
    assert stage.pieces[wall].length == 6.0
    assert stage.pieces[far_away].on, "a piece outside the room box but inside the stage is on"
    r.tb._build.space = stage
    r.place_boop(0.0, 0.02, (34.0, 0.0, 0.0))
    b = r.tb._bodies[0]
    for _ in range(40):
        r.step()
        assert int((b.pos[:, 0] > 5.0 + 0.06).sum()) == 0, "Boop went through the stage plank"
    assert np.isfinite(b.pos).all()
