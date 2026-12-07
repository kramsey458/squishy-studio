"""The room builder in the stand-in (server/room_build.py, docs/PROTOCOL.md section 11).

The player sets the room size (a long hall, a tall ceiling) and places pieces:
planks, pegs, spike boards, bouncy pads and fans. These tests check that:

- the room grows and shrinks with Boop and the props inside it,
- each piece makes Boop's soft body do something that a player sees,
- each piece acts on a prop,
- a fast ball or a fast Boop does not go through a thin piece,
- the room and the pieces survive a reset, a save and a restore,
- a command log with the builder replays bit-equal,
- 30 pieces do not make the tick much slower.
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
from server.room_build import KINDS, MAX_PIECES, swept_hits  # noqa: E402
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
    xs = []
    for i in range(150):
        r.step()
        held = len(r.tb._build._catches) > 0
        if held:
            caught_ticks += 1
            first = i if first < 0 else first
            last = i
            xs.append(float(_com(r.tb)[0]))
    assert first >= 0, "the spikes caught Boop"
    hold_s = (last - first + 1) * r.dt * r.sub
    assert 0.5 <= hold_s <= 1.0, f"the spikes held Boop for {hold_s:.2f} s"
    assert max(xs) - min(xs) < 0.15, "Boop stays at the board while held"
    assert len(r.tb._build._catches) == 0, "the spikes let go"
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


@pytest.mark.parametrize("speed", [100.0, 300.0])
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
