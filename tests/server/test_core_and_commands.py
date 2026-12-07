"""Tests for ServerCore, ToyBackend, commands, pace modes, mailbox, latency, and cmdlog replay."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
for p in (str(REPO_ROOT), str(E2E_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import protocol_ref as ref
from server.core import ServerConfig, ServerCore, replay_cmdlog
from server.protocol import (
    BTN_ACT,
    BTN_CANCEL,
    EV_IMPACT,
    EV_ROLLBACK,
    MARKER_ANCHOR,
    MARKER_FAN,
    MARKER_GRAB,
    MARKER_PIN,
    MARKER_RAY_HIT,
    MARKER_VORTEX,
    MOD_SHIFT,
    MSG_METRICS,
    MSG_REPLY,
    MSG_SCENE,
    MSG_SNAPSHOT,
    MSG_STATS,
    MSG_TOPOLOGY,
    MSG_VERTEX_ATTR,
    SNAP_FLAG_DISCONTINUITY,
    SNAP_FLAG_DROPPED_EVENTS,
    SNAP_FLAG_ROLLBACK,
    BodyRecord,
    CommandMsg,
    EventRecord,
    InputMsg,
    SnapshotMsg,
    pack_command,
    pack_input,
)
from server.runtime import OutboundMailbox
from server.toy_backend import ToyBackend


def _make_core(
    *,
    pace: str = "step",
    test_commands: bool = True,
    seed: int = 7,
    sessions_dir: Path | None = None,
    encoding: str = "f32",
) -> ServerCore:
    backend = ToyBackend(repo_root=REPO_ROOT, seed=seed)
    cfg = ServerConfig(
        pace=pace,
        test_commands=test_commands,
        seed=seed,
        position_encoding=encoding,
        pid_file=None,
        sessions_dir=sessions_dir,
        log_file=None,
    )
    core = ServerCore(backend, cfg)
    core.initialize()
    core.on_client_connect()
    return core


def _decode_frames(frames: list[bytes]) -> dict[int, list[Any]]:
    out: dict[int, list[Any]] = {}
    for raw in frames:
        mtype, obj = ref.unpack_any(raw)
        out.setdefault(mtype, []).append(obj)
    return out


def _cmd(seq: int, payload: dict[str, Any]) -> bytes:
    return pack_command(CommandMsg(seq=seq, payload=payload))


def _inp(
    seq: int,
    *,
    tool: int = 0,
    buttons: int = 0,
    modifiers: int = 0,
    ray_origin: tuple[float, float, float] = (0.0, 0.35, 1.2),
    ray_dir: tuple[float, float, float] = (0.0, -0.08, -1.0),
    cam_forward: tuple[float, float, float] = (0.0, -0.08, -1.0),
    depth_offset: float = 0.0,
    view_frame: int = 0,
    pick_vertex: int = 0xFFFFFFFF,
    pick_epoch: int = 0,
) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=ray_origin,
            ray_dir=ray_dir,
            cam_forward=cam_forward,
            depth_offset=depth_offset,
            buttons=buttons,
            modifiers=modifiers,
            tool=tool,
            view_frame=view_frame,
            pick_vertex=pick_vertex,
            pick_epoch=pick_epoch,
        )
    )


def test_hello_labels_toy_backend_as_standin_and_omits_unsupported_tear_tools() -> None:
    core = _make_core(test_commands=False)
    try:
        hello = core.hello_payload()
        assert hello["protocol"] == 1
        assert hello["backend"] == "toy-cpu"
        assert hello["backend_standin"] is True
        assert hello["tearing"] == "none"
        assert hello["test_commands"] is False
        tool_ids = {t["id"] for t in hello["tools"]}
        assert 15 not in tool_ids  # blade omitted when tearing=="none"
        assert 17 not in tool_ids  # heal omitted when tearing=="none"
        assert {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18}.issubset(tool_ids)
    finally:
        core.shutdown()


def test_all_normal_commands_every_tool_open_and_ranges() -> None:
    core = _make_core(pace="free", test_commands=False)
    try:
        # The play room locks nothing (docs/MVP.md): every tool of the backend is open from the start
        assert core.unlocked_tools == sorted(core.caps.tool_ids)
        # Tier 2 to 4 commands work at once. Heal is refused only because this backend has no heal tool.
        core.handle(_cmd(1, {"cmd": "set_gravity", "mode": "flip"}))
        core.handle(_cmd(2, {"cmd": "set_gravity", "mode": "zero"}))
        core.handle(_cmd(3, {"cmd": "set_time_scale", "value": 0.25}))
        core.handle(_cmd(4, {"cmd": "second_body", "on": True}))
        core.handle(_cmd(5, {"cmd": "heal"}))
        # Test command rejected when --test-commands is off
        core.handle(_cmd(6, {"cmd": "test_place", "pos": [0, 0.5, 0]}))
        # Out of range values rejected
        core.handle(_cmd(7, {"cmd": "set_preset", "preset": 99}))
        core.handle(_cmd(8, {"cmd": "set_toughness", "value": 2.0}))
        core.handle(_cmd(9, {"cmd": "set_gravity", "mode": "sideways"}))
        core.handle(_cmd(10, {"cmd": "unknown_cmd"}))
        # Non-finite JSON value rejected
        core.handle(_cmd(11, {"cmd": "set_toughness", "value": float("nan")}))

        dec = _decode_frames(core.step_tick())
        replies = {r["seq"]: r for r in dec[MSG_REPLY]}
        assert replies[1]["ok"] is True
        assert replies[2]["ok"] is True
        assert replies[3]["ok"] is True
        assert replies[4]["ok"] is True
        assert replies[5]["error"] == "locked"  # no heal tool in this backend (tearing == "none")
        assert replies[6]["error"] == "test_off"
        assert replies[7]["error"] == "range"
        assert replies[8]["error"] == "range"
        assert replies[9]["error"] == "range"
        assert replies[10]["error"] == "unknown"
        assert replies[11]["error"] == "range"

        # restore_unlocks and set_sandbox (older clients, the WebGPU hub) are accepted and change nothing
        before = list(core.unlocked_tools)
        core.handle(_cmd(12, {"cmd": "restore_unlocks", "tools": [7, 8, 9, 15, 17]}))
        core.handle(_cmd(13, {"cmd": "set_sandbox", "on": False}))
        dec = _decode_frames(core.step_tick())
        assert all(r["ok"] for r in dec[MSG_REPLY])
        assert core.unlocked_tools == before
        assert 15 not in core.unlocked_tools and 17 not in core.unlocked_tools

        # Gravity flip, zero-g and slow-mo work with no unlock
        core.handle(_cmd(14, {"cmd": "set_preset", "preset": 2}))
        core.handle(_cmd(15, {"cmd": "set_toughness", "value": 0.9}))
        core.handle(_cmd(16, {"cmd": "set_gravity", "mode": "flip"}))
        core.handle(_cmd(17, {"cmd": "set_time_scale", "value": 0.5}))
        core.handle(_cmd(18, {"cmd": "set_debug", "on": True}))
        core.handle(_cmd(19, {"cmd": "client_stats", "frame_ms_p95": 12.1, "latency_ms_p50": 18.0, "latency_ms_p95": 30.0}))
        core.handle(_cmd(20, {"cmd": "resync"}))
        dec = _decode_frames(core.step_tick())
        assert all(r["ok"] for r in dec[MSG_REPLY])
        assert MSG_SCENE in dec and MSG_TOPOLOGY in dec and MSG_VERTEX_ATTR in dec
        assert MSG_STATS in dec
        snap = dec[MSG_SNAPSHOT][0]
        assert snap.gravity == pytest.approx((0.0, 9.81, 0.0))
        assert snap.time_scale == pytest.approx(0.5)
        assert snap.bodies[0].preset == 2
        assert snap.last_input_seq == 20

        # second_body, clear_props, clear_pins, clear_tools, reset
        core.handle(_cmd(21, {"cmd": "second_body", "on": False}))
        core.handle(_cmd(22, {"cmd": "second_body", "on": True}))
        dec = _decode_frames(core.step_tick())
        assert all(r["ok"] for r in dec[MSG_REPLY])
        assert len(dec[MSG_SNAPSHOT][0].bodies) == 2
        assert dec[MSG_SNAPSHOT][0].anchors.shape == (20, 3)

        core.handle(_cmd(23, {"cmd": "clear_props"}))
        core.handle(_cmd(24, {"cmd": "clear_pins"}))
        core.handle(_cmd(25, {"cmd": "clear_tools"}))
        core.handle(_cmd(26, {"cmd": "reset"}))
        dec = _decode_frames(core.step_tick())
        assert all(r["ok"] for r in dec[MSG_REPLY])
        snap_r = dec[MSG_SNAPSHOT][0]
        assert len(snap_r.bodies) == 1
        assert snap_r.flags & SNAP_FLAG_DISCONTINUITY
    finally:
        core.shutdown()


def test_all_test_commands_and_slow_motion_zero_substeps() -> None:
    core = _make_core(pace="step", test_commands=True, seed=123)
    try:
        # test_seed starts clean segment
        out = core.handle(_cmd(1, {"cmd": "test_seed", "seed": 42}))
        dec = _decode_frames(out)
        assert dec[MSG_REPLY][0]["ok"] is True

        # Queue test_place, test_launch, test_spawn, test_pin, test_vertex_set, test_pose, test_metrics
        core.handle(_cmd(2, {"cmd": "test_place", "body": 0, "pos": [0.0, 0.4, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True}))
        core.handle(_cmd(3, {"cmd": "test_launch", "body": 0, "vel": [12.0, 0.0, 0.0]}))  # capped at 8.5
        core.handle(_cmd(4, {"cmd": "test_spawn", "kind": 0, "pos": [0.3, 0.3, 0.0], "vel": [-0.5, 0.0, 0.0]}))
        core.handle(_cmd(5, {"cmd": "test_vertex_set", "body": 0, "set": "head"}))
        core.handle(_cmd(6, {"cmd": "test_pose", "on": False}))
        core.handle(_cmd(7, {"cmd": "test_metrics", "every": 1}))
        # test_step executes queued commands before frame 1 and replies AFTER frame 3
        stepped = core.handle(_cmd(8, {"cmd": "test_step", "frames": 3}))
        dec = _decode_frames(stepped)

        replies = {r["seq"]: r for r in dec[MSG_REPLY]}
        assert all(replies[s]["ok"] for s in (2, 3, 4, 5, 6, 8))
        prop_id = replies[4]["result"]["prop"]
        assert prop_id >= 1
        assert len(replies[5]["result"]["vertices"]) > 20
        assert len(replies[5]["result"]["centroid"]) == 3
        assert len(dec[MSG_SNAPSHOT]) == 3
        assert dec[MSG_SNAPSHOT][0].flags & SNAP_FLAG_DISCONTINUITY
        assert dec[MSG_SNAPSHOT][-1].frame == 3
        assert replies[8]["frame"] == 3
        # Verify test_step REPLY comes AFTER the last SNAPSHOT in wire order (§3.2)
        last_snap_idx = max(i for i, raw in enumerate(stepped) if raw[1] == MSG_SNAPSHOT)
        step_reply_idx = max(
            i
            for i, raw in enumerate(stepped)
            if raw[1] == MSG_REPLY and ref.unpack_json(raw)[2]["seq"] == 8
        )
        assert step_reply_idx > last_snap_idx
        assert len(dec[MSG_METRICS]) == 3
        assert "metrics_ms" in dec[MSG_METRICS][0] and "volume_ratio" in dec[MSG_METRICS][0]

        # test_move_prop, test_pin (by set & weight=0 free), test_rollback
        core.handle(_cmd(9, {"cmd": "test_move_prop", "prop": prop_id, "pos": [0.1, 0.25, 0.0]}))
        core.handle(_cmd(10, {"cmd": "test_pin", "slot": 0, "body": 0, "set": "head", "target": [0.0, 0.45, 0.0], "weight": 1.0}))
        core.handle(_cmd(11, {"cmd": "test_rollback", "cause": 1}))
        dec2 = _decode_frames(core.handle(_cmd(12, {"cmd": "test_step", "frames": 1})))
        snap_rb = dec2[MSG_SNAPSHOT][0]
        assert snap_rb.flags & SNAP_FLAG_ROLLBACK
        assert snap_rb.flags & SNAP_FLAG_DISCONTINUITY
        assert any(e.type == EV_ROLLBACK and e.a == 1 for e in snap_rb.events)
        assert any(m.kind == MARKER_PIN and m.slot == 0 for m in snap_rb.markers)

        # Free pin with weight=0
        core.handle(_cmd(13, {"cmd": "test_pin", "slot": 0, "body": 0, "weight": 0.0}))
        dec3 = _decode_frames(core.handle(_cmd(14, {"cmd": "test_step", "frames": 1})))
        assert not any(m.kind == MARKER_PIN and m.slot == 0 for m in dec3[MSG_SNAPSHOT][0].markers)

        # Deep slow motion (time_scale = 0.1 -> 0.5 substeps/tick -> alternating 0 and 1 substeps)
        core.handle(_cmd(15, {"cmd": "set_sandbox", "on": True}))
        core.handle(_cmd(16, {"cmd": "set_time_scale", "value": 0.1}))
        dec4 = _decode_frames(core.handle(_cmd(17, {"cmd": "test_step", "frames": 4})))
        sub_counts = [s.substeps for s in dec4[MSG_SNAPSHOT]]
        assert 0 in sub_counts and 1 in sub_counts

        # test_pause(on=False) & test_shutdown
        dec5 = _decode_frames(core.handle(_cmd(18, {"cmd": "test_pause", "on": False})))
        assert dec5[MSG_REPLY][0]["ok"] is True
        assert core.paused is False
        core.handle(_cmd(19, {"cmd": "test_shutdown"}))
        core.step_tick()
        assert core.shutdown_requested is True
    finally:
        core.shutdown()


def test_pointer_tools_cancel_and_disconnect_cleanup() -> None:
    core = _make_core(pace="free", test_commands=True)
    try:
        core.handle(_cmd(1, {"cmd": "set_sandbox", "on": True}))
        core.step_tick()

        # Grab vertex 10 directly via pick_vertex, drag, and shift-release -> anchor stays
        core.handle(_inp(2, tool=0, buttons=BTN_ACT, pick_vertex=10, pick_epoch=1))
        dec = _decode_frames(core.step_tick())
        assert any(m.kind == MARKER_GRAB for m in dec[MSG_SNAPSHOT][0].markers)

        core.handle(_inp(3, tool=0, buttons=0, modifiers=MOD_SHIFT, pick_vertex=10, pick_epoch=1))
        dec = _decode_frames(core.step_tick())
        assert any(m.kind == MARKER_ANCHOR for m in dec[MSG_SNAPSHOT][0].markers)

        # Exercise poke, pin, ball, bat, fan, vortex, freeze_ray, soften_ray, sticky, shockwave
        seq = 10
        for tid in (1, 2, 3, 6, 10, 11, 12, 13, 14, 16):
            seq += 1
            core.handle(_inp(seq, tool=tid, buttons=BTN_ACT, pick_vertex=15, pick_epoch=1))
            dec_p = _decode_frames(core.step_tick())
            snap_p = dec_p[MSG_SNAPSHOT][0]
            if tid == 6:
                assert any(p.kind == 3 for p in snap_p.props)
            elif tid == 10:
                assert any(m.kind == MARKER_FAN for m in snap_p.markers)
            elif tid == 11:
                assert any(m.kind == MARKER_VORTEX for m in snap_p.markers)
            elif tid in (12, 13):
                assert any(m.kind == MARKER_RAY_HIT for m in snap_p.markers)
            seq += 1
            core.handle(_inp(seq, tool=tid, buttons=0, pick_vertex=15, pick_epoch=1))
            core.step_tick()

        # Unsupported tool (blade=15) press is ignored cleanly without crash
        seq += 1
        core.handle(_inp(seq, tool=15, buttons=BTN_ACT, pick_vertex=15, pick_epoch=1))
        core.step_tick()

        # Hold grab + bat, then disconnect -> grab & bat cleared, pins/anchors/emitters stay (§1.6)
        seq += 1
        core.handle(_inp(seq, tool=0, buttons=BTN_ACT, pick_vertex=10, pick_epoch=1))
        core.step_tick()
        core.on_client_disconnect()
        dec_after = _decode_frames(core.step_tick())
        markers_after = dec_after[MSG_SNAPSHOT][0].markers
        assert not any(m.kind == MARKER_GRAB for m in markers_after)
        assert any(m.kind == MARKER_ANCHOR for m in markers_after)
        assert any(m.kind == MARKER_FAN for m in markers_after)
    finally:
        core.shutdown()


def test_step_mode_determinism_and_cmdlog_replay(tmp_path: Path) -> None:
    def run_scripted(sessions_dir: Path | None) -> list[SnapshotMsg]:
        core = _make_core(pace="step", test_commands=True, seed=999, sessions_dir=sessions_dir)
        snaps: list[SnapshotMsg] = []
        try:
            core.handle(_cmd(1, {"cmd": "set_sandbox", "on": True}))
            core.handle(_cmd(2, {"cmd": "test_place", "body": 0, "pos": [0.0, 0.35, 0.0], "vel": [1.8, 0.6, -0.4]}))
            core.handle(_cmd(3, {"cmd": "test_spawn", "kind": 0, "pos": [-0.25, 0.3, 0.0], "vel": [1.2, 0.0, 0.0]}))
            out1 = core.handle(_cmd(4, {"cmd": "test_step", "frames": 10}))
            for raw in out1:
                if raw[1] == MSG_SNAPSHOT:
                    snaps.append(ref.unpack_snapshot(raw))
            core.handle(_inp(5, tool=1, buttons=BTN_ACT, pick_vertex=20, pick_epoch=1))
            core.handle(_inp(6, tool=1, buttons=0, pick_vertex=20, pick_epoch=1))
            out2 = core.handle(_cmd(7, {"cmd": "test_step", "frames": 10}))
            for raw in out2:
                if raw[1] == MSG_SNAPSHOT:
                    snaps.append(ref.unpack_snapshot(raw))
        finally:
            core.shutdown()
        return snaps

    sess_dir = tmp_path / "sessions"
    run1 = run_scripted(sess_dir)
    run2 = run_scripted(None)
    assert len(run1) == 20 and len(run2) == 20
    for s1, s2 in zip(run1, run2):
        assert s1.frame == s2.frame
        assert s1.sim_time == s2.sim_time
        assert np.array_equal(s1.pos, s2.pos)
        assert np.array_equal(s1.anchors, s2.anchors)
        assert s1.props == s2.props
        assert s1.events == s2.events

    # Replay the written .cmdlog and verify bit-identical positions & props (§4)
    cmdlogs = list(sess_dir.glob("*.cmdlog"))
    assert len(cmdlogs) == 1
    replayed = replay_cmdlog(cmdlogs[0], lambda s: ToyBackend(repo_root=REPO_ROOT, seed=s))
    assert len(replayed) >= 11
    for i in range(min(len(run1), len(replayed))):
        assert np.array_equal(replayed[i].pos, run1[i].pos), f"Mismatch at tick {i + 1}"
        assert np.array_equal(replayed[i].anchors, run1[i].anchors)
        p_rep = [(p.prop, p.kind, p.flags, p.pos, p.quat) for p in replayed[i].props]
        p_run = [(p.prop, p.kind, p.flags, p.pos, p.quat) for p in run1[i].props]
        assert p_rep == p_run


def test_outbound_mailbox_preserves_events_and_discontinuity_on_drop() -> None:
    mb = OutboundMailbox(max_reliable=64)
    pos = np.zeros((4, 3), dtype=np.float32)
    anc = np.zeros((1, 3), dtype=np.float32)
    ev1 = EventRecord(EV_IMPACT, 0, 1, 2, (0, 0, 0), (0, 1, 0), 0.5, 1.0)
    ev2 = EventRecord(EV_IMPACT, 0, 1, 3, (0, 0, 0), (0, 1, 0), 0.8, 2.0)
    ev3 = EventRecord(EV_ROLLBACK, 0, 1, 1, (0, 0, 0), (0, 1, 0), 0.0, 0.0)

    s1 = SnapshotMsg(1, 1, 1, 0.01, 0.01, 1.0, 1.0, (0, -9.81, 0), 5, [BodyRecord(0, 0, 1, 0, 0, 0, 1, 0)], pos, anc, events=[ev1], flags=SNAP_FLAG_DISCONTINUITY)
    s2 = SnapshotMsg(2, 1, 2, 0.02, 0.02, 1.0, 1.0, (0, -9.81, 0), 5, [BodyRecord(0, 0, 1, 0, 0, 0, 1, 0)], pos, anc, events=[ev2], flags=SNAP_FLAG_ROLLBACK)
    s3 = SnapshotMsg(3, 1, 3, 0.03, 0.03, 1.0, 1.0, (0, -9.81, 0), 5, [BodyRecord(0, 0, 1, 0, 0, 0, 1, 0)], pos, anc, events=[ev3], flags=0)

    mb.push_tick([b"rel1"], s1)
    mb.push_tick([b"rel2"], s2)
    mb.push_tick([b"rel3"], s3)

    rel, snap, overflow = mb.drain_batch()
    assert not overflow
    assert rel == [b"rel1", b"rel2", b"rel3"]
    assert mb.dropped_snapshots == 2
    assert snap is not None
    assert snap.frame == 3
    assert snap.events == [ev1, ev2, ev3]
    assert snap.flags & SNAP_FLAG_DROPPED_EVENTS
    assert snap.flags & SNAP_FLAG_DISCONTINUITY
    assert snap.flags & SNAP_FLAG_ROLLBACK


def test_input_latency_bookkeeping_and_vattr_rate_limit() -> None:
    core = _make_core(pace="free", test_commands=True)
    try:
        t_in = time.monotonic() - 0.005
        core.enqueue_raw(_inp(1, tool=0, buttons=0), recv_mono=t_in)
        frames = core.step_tick()
        dec = _decode_frames(frames)
        assert dec[MSG_SNAPSHOT][0].last_input_seq == 1
        stats = core.get_input_latency_stats()
        assert stats["count"] == 1
        assert stats["p50_ms"] >= 4.0

        # VERTEX_ATTR rate limit <= 10 Hz (§1.3): rapid freeze ray ticks only send once per 100 ms
        core.handle(_cmd(2, {"cmd": "set_sandbox", "on": True}))
        core.step_tick()
        vattr_sent = 0
        for i in range(6):
            core.handle(_inp(10 + i, tool=12, buttons=BTN_ACT, pick_vertex=10, pick_epoch=1))
            dec_i = _decode_frames(core.step_tick())
            if MSG_VERTEX_ATTR in dec_i:
                vattr_sent += 1
        assert vattr_sent <= 2
    finally:
        core.shutdown()
