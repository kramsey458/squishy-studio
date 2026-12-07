"""``NedoBackend`` through the server shell, in process: the E2E of M1 for
grab, throw, pin and preset change, the kinematic weight of T2 and the
runtime policies. It needs a CUDA GPU and is skipped where there is none.

    source scripts/env.sh && python -m pytest tests/server/test_nedo_backend.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for entry in (str(REPO_ROOT), str(REPO_ROOT / "tests" / "e2e")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

torch = pytest.importorskip("torch")
if not torch.cuda.is_available():
    pytest.skip("no CUDA device", allow_module_level=True)

import protocol_ref as ref  # noqa: E402
from server.core import ServerConfig, ServerCore  # noqa: E402
from server.nedo_backend import NedoBackend  # noqa: E402
from server.protocol import (  # noqa: E402
    BODY_FLAG_GRABBED, BTN_ACT, EV_IMPACT, EV_ROLLBACK, EV_STATE, EV_TOOL, MARKER_ANCHOR, MARKER_GRAB, MARKER_PIN,
    MOD_SHIFT, MSG_METRICS, MSG_REPLY, MSG_SCENE, MSG_SNAPSHOT, SNAP_FLAG_ROLLBACK, STATE_AIRBORNE, STATE_HELD,
    CommandMsg, InputMsg, pack_command, pack_input,
)

FORWARD = (0.0, 0.0, -1.0)


class Session:
    """One client of an in-process server: it sends, ticks and keeps what came back."""

    def __init__(self):
        self.backend = NedoBackend(repo_root=REPO_ROOT, keep_warm=False)
        config = ServerConfig(pace="free", test_commands=True, seed=7, pid_file=None, sessions_dir=None,
                              log_file=None)
        self.core = ServerCore(self.backend, config)
        self.progress = []
        self.core.initialize(progress_cb=lambda fraction, detail: self.progress.append((fraction, detail)))
        self.core.on_client_connect()
        self.seq = 0
        self.replies, self.metrics, self.scenes, self.snapshots = {}, [], [], []
        self.command({"cmd": "set_sandbox", "on": True})
        self.tick()

    def _take(self, frames) -> list:
        snapshots = []
        for raw in frames:
            kind, message = ref.unpack_any(raw)
            if kind == MSG_REPLY:
                self.replies[message["seq"]] = message
            elif kind == MSG_METRICS:
                self.metrics.append(message)
            elif kind == MSG_SCENE:
                self.scenes.append(message)
            elif kind == MSG_SNAPSHOT:
                snapshots.append(message)
        self.snapshots.extend(snapshots)
        return snapshots

    def command(self, payload: dict) -> int:
        self.seq += 1
        self._take(self.core.handle(pack_command(CommandMsg(seq=self.seq, payload=payload))))
        return self.seq

    def ask(self, payload: dict) -> dict:
        """A command and its reply (one tick passes)."""
        seq = self.command(payload)
        self.tick()
        return self.replies[seq]

    def pointer(self, origin, *, tool=0, buttons=0, modifiers=0, pick_vertex=0xFFFFFFFF) -> None:
        self.seq += 1
        message = InputMsg(seq=self.seq, client_ms=self.seq * 16, ray_origin=tuple(float(v) for v in origin),
                           ray_dir=FORWARD, cam_forward=FORWARD, depth_offset=0.0, buttons=buttons,
                           modifiers=modifiers, tool=tool, view_frame=0, pick_vertex=pick_vertex,
                           pick_epoch=self.snapshots[-1].topo_epoch if self.snapshots else 1)
        self._take(self.core.handle(pack_input(message)))

    def tick(self, count: int = 1) -> list:
        snapshots = []
        for _ in range(count):
            snapshots.extend(self._take(self.core.step_tick()))
        return snapshots

    def reset(self, settle: int = 60) -> None:
        self.pointer((0.0, 0.5, 1.2), buttons=0)          # no button is down at the start of a test
        for payload in ({"cmd": "set_gravity", "mode": "normal"}, {"cmd": "set_time_scale", "value": 1.0},
                        {"cmd": "set_preset", "preset": 1}, {"cmd": "reset"}):
            assert self.ask(payload)["ok"]
        self.tick(settle)

    def vertex(self, name: str) -> int:
        return int(self.ask({"cmd": "test_vertex_set", "set": name})["result"]["vertices"][0])

    def close(self) -> None:
        self.core.shutdown()


@pytest.fixture(scope="module")
def session():
    live = Session()
    yield live
    live.close()


def _pos(snapshot) -> np.ndarray:
    return np.asarray(snapshot.pos, dtype=np.float64).reshape(-1, 3)


def _healthy(session, since: int, *, depth_mm: float = 5.0) -> None:
    for metrics in session.metrics[since:]:
        assert not metrics["nan"]
        assert metrics["i_self"] == 0, metrics
        assert metrics["depth_mm"] < depth_mm, metrics


def test_hello_names_the_real_solver_and_start_shows_progress(session):
    hello = session.core.hello_payload()
    assert hello["backend"] == "nedo-gpu" and hello["backend_standin"] is False
    assert [preset["name"] for preset in hello["presets"]] == ["Jelly", "Gummy"]
    assert {tool["id"] for tool in hello["tools"]} == {0, 2, 7, 8, 9}
    assert hello["limits"]["max_pins"] == 16 and hello["tearing"] == "none"
    fractions = [fraction for fraction, _ in session.progress]
    assert len(fractions) >= 5 and fractions == sorted(fractions) and fractions[-1] == 1.0
    assert any("kernels" in detail for _, detail in session.progress)
    assert session.backend.start_seconds["total"] > 0.0


def test_grab_lifts_boop_and_a_release_throws(session):
    session.reset()
    session.command({"cmd": "test_metrics", "every": 1})
    since = len(session.metrics)
    vertex = session.vertex("chest")
    start = _pos(session.snapshots[-1])[vertex]
    session.pointer((start[0], start[1], 1.2), buttons=BTN_ACT, pick_vertex=vertex)
    snapshot = session.tick()[-1]
    assert snapshot.bodies[0].state == STATE_HELD and snapshot.bodies[0].flags & BODY_FLAG_GRABBED
    assert [marker.kind for marker in snapshot.markers] == [MARKER_GRAB]

    for step in range(1, 31):                             # up to 0.8 m in half a second
        height = start[1] + (0.8 - start[1]) * step / 30
        session.pointer((start[0], height, 1.2), buttons=BTN_ACT)
        session.tick()
    snapshot = session.tick(45)[-1]
    held = _pos(snapshot)[vertex]
    assert abs(held[1] - 0.8) < 0.06 and np.linalg.norm(held[[0, 2]] - start[[0, 2]]) < 0.06, held
    assert _pos(snapshot)[:, 1].min() > 0.15              # all of Boop hangs clear of the floor

    for step in range(1, 9):                              # a swing to the right, then let go
        session.pointer((start[0] + 0.07 * step, 0.8, 1.2), buttons=BTN_ACT)
        session.tick()
    session.pointer((start[0] + 0.56, 0.8, 1.2), buttons=0)
    events_from = len(session.snapshots)
    flight = session.tick(150)
    assert not flight[0].markers
    speeds = [snap.bodies[0].core_speed for snap in flight[:5]]
    cap = session.backend.capabilities().speed_cap
    assert 1.2 < max(speeds) <= cap + 0.05, speeds
    events = [event for snap in session.snapshots[events_from:] for event in snap.events]
    assert any(event.type == EV_STATE and event.a == STATE_AIRBORNE for event in events)
    assert any(event.type == EV_IMPACT and event.magnitude >= 0.02 for event in events)
    low, high = np.array(session.backend.capabilities().room_min), np.array(session.backend.capabilities().room_max)
    for snap in flight:
        points = _pos(snap)
        assert np.isfinite(points).all() and (points > low - 0.005).all() and (points < high + 0.005).all()
    session.command({"cmd": "test_metrics", "every": 0})
    _healthy(session, since)


def test_shift_release_leaves_an_anchor_and_cancel_drops_the_grab(session):
    session.reset()
    vertex = session.vertex("head")
    start = _pos(session.snapshots[-1])[vertex]
    session.pointer((start[0], start[1], 1.2), buttons=BTN_ACT, pick_vertex=vertex)
    session.tick()
    for step in range(1, 21):
        session.pointer((start[0], start[1] + 0.02 * step, 1.2), buttons=BTN_ACT)
        session.tick()
    session.pointer((start[0], start[1] + 0.4, 1.2), buttons=0, modifiers=MOD_SHIFT)
    snapshot = session.tick(60)[-1]
    assert [marker.kind for marker in snapshot.markers] == [MARKER_ANCHOR]
    assert abs(_pos(snapshot)[vertex][1] - (start[1] + 0.4)) < 0.08    # the anchor holds the head up
    assert session.ask({"cmd": "clear_pins"})["ok"]
    assert not session.tick()[-1].markers

    session.pointer((start[0], 0.2, 1.2), buttons=BTN_ACT, pick_vertex=vertex)
    assert session.tick()[-1].markers
    session.pointer((start[0], 0.2, 1.2), buttons=BTN_ACT | 2)          # the cancel button
    assert not session.tick()[-1].markers


def test_pin_holds_against_gravity_and_a_second_click_pulls_it(session):
    session.reset()
    vertex = session.vertex("head")
    point = _pos(session.snapshots[-1])[vertex]
    events_from = len(session.snapshots)
    session.pointer((point[0], point[1], 1.2), tool=2, buttons=BTN_ACT, pick_vertex=vertex)
    snapshot = session.tick()[-1]
    session.pointer((point[0], point[1], 1.2), tool=2, buttons=0)
    assert [marker.kind for marker in snapshot.markers] == [MARKER_PIN]
    target = np.array(snapshot.markers[0].target)
    assert any(event.type == EV_TOOL for snap in session.snapshots[events_from:] for event in snap.events)

    assert session.ask({"cmd": "set_gravity", "mode": "flip"})["ok"]
    snapshot = session.tick(150)[-1]
    points = _pos(snapshot)
    assert np.linalg.norm(points[vertex] - target) < 0.10, points[vertex] - target
    high = session.backend.capabilities().room_max[1]
    assert points[:, 1].max() < high - 0.3                # Boop hangs up from the pin: it did not reach the ceiling

    session.pointer((target[0], target[1], 1.2), tool=2, buttons=BTN_ACT)   # a click on the nail head
    session.tick()
    session.pointer((target[0], target[1], 1.2), tool=2, buttons=0)
    snapshot = session.tick(120)[-1]
    assert not snapshot.markers
    assert _pos(snapshot)[:, 1].max() > high - 0.05       # now it lies on the ceiling


def test_preset_change_is_live_and_a_missing_preset_is_refused(session):
    session.reset()
    heights = {}
    for preset in (1, 0):
        reply = session.ask({"cmd": "set_preset", "preset": preset})
        assert reply["ok"]
        assert session.ask({"cmd": "test_place", "pos": [0.0, 0.3, 0.0], "rest": True})["ok"]
        snapshots = session.tick(120)
        assert all(snap.bodies[0].preset == preset for snap in snapshots)
        assert max(snap.frame_ms for snap in snapshots) < 100.0        # no new graph: no long tick
        heights[preset] = min(_pos(snap)[:, 1].max() for snap in snapshots[10:60])
    assert heights[0] < heights[1] - 0.005, heights      # Jelly squashes more than Gummy in the same drop
    assert session.scenes and session.scenes[-1]["settings"]["preset"] == 0
    for missing in (2, 3):                                # Rubber and Dough are not valid at the frame budget
        assert not session.ask({"cmd": "set_preset", "preset": missing})["ok"]


def test_a_kinematic_weight_squashes_boop_and_it_recovers(session):
    session.reset(settle=120)
    session.command({"cmd": "test_metrics", "every": 1})
    since = len(session.metrics)
    top = float(_pos(session.snapshots[-1])[:, 1].max())
    reply = session.ask({"cmd": "test_spawn", "kind": 4, "shape": "box", "size": [0.5, 0.05, 0.5],
                         "pos": [0.0, top + 0.10, 0.0], "kinematic": True})
    assert reply["ok"]
    prop = reply["result"]["prop"]
    assert session.snapshots[-1].props and session.scenes[-1]["props"][0]["id"] == prop
    assert session.ask({"cmd": "test_move_prop", "prop": prop, "vel": [0.0, -0.2, 0.0]})["ok"]
    session.tick(int(round((0.05 + 0.4 * top) / 0.2 * 60)))             # down to 0.6 of the height
    assert session.ask({"cmd": "test_move_prop", "prop": prop, "vel": [0.0, 0.0, 0.0]})["ok"]
    squashed = float(_pos(session.tick(30)[-1])[:, 1].max())
    assert squashed < 0.7 * top, (squashed, top)
    assert session.ask({"cmd": "test_move_prop", "prop": prop, "vel": [0.0, 1.0, 0.0]})["ok"]
    session.tick(20)
    assert session.ask({"cmd": "clear_props"})["ok"]
    session.tick(30)                                      # 0.5 s to recover (T2)
    session.command({"cmd": "test_metrics", "every": 0})
    assert not session.tick()[-1].props
    _healthy(session, since)
    last = session.metrics[-1]
    assert last["inverted"] == 0 and abs(last["volume_ratio"][0] - 1.0) < 0.05, last
    assert float(_pos(session.snapshots[-1])[:, 1].max()) > 0.9 * top


def test_gravity_modes_and_slow_motion(session):
    session.reset()
    assert session.ask({"cmd": "set_gravity", "mode": "zero"})["ok"]
    assert session.ask({"cmd": "test_place", "pos": [0.0, 0.5, 0.0], "rest": True})["ok"]
    snapshot = session.tick(60)[-1]
    assert abs(float(_pos(snapshot)[:, 1].min()) - 0.5) < 0.02          # nothing pushes it down (item 7a)
    assert session.ask({"cmd": "set_gravity", "mode": "normal"})["ok"]
    assert session.ask({"cmd": "set_time_scale", "value": 0.2})["ok"]
    slow = session.tick(10)
    assert {snap.substeps for snap in slow} == {1}
    assert session.ask({"cmd": "set_time_scale", "value": 1.0})["ok"]


def test_rollback_restores_a_healthy_state_with_a_burst(session):
    session.reset(settle=40)
    backend = session.backend
    reply = session.ask({"cmd": "test_rollback", "cause": 2})
    assert reply["ok"] and reply["result"]["cause"] == 2
    snapshot = session.snapshots[-1]
    assert snapshot.flags & SNAP_FLAG_ROLLBACK
    assert any(event.type == EV_ROLLBACK and event.a == 2 for event in snapshot.events)
    assert backend._sim.iterations == backend._k_burst    # the burst of section 12 item 3
    session.tick(4)
    assert backend._sim.iterations == backend._k_base
    assert np.isfinite(_pos(session.snapshots[-1])).all()

    # A state that is not finite is found and restored without a command.
    before = backend._rollback_count
    for velocity in backend._sim._velocity_tensors():     # the state of the host and the state of the graph
        velocity[0, 0] = float("nan")
    snapshots = session.tick(3)
    assert backend._rollback_count == before + 1
    assert any(snap.flags & SNAP_FLAG_ROLLBACK for snap in snapshots)
    assert np.isfinite(_pos(session.tick(30)[-1])).all()


def test_unsupported_commands_answer_and_do_not_raise(session):
    session.reset(settle=5)
    assert not session.ask({"cmd": "test_spawn", "kind": 0, "pos": [0.3, 0.3, 0.0]})["ok"]   # a dynamic prop: M3
    assert not session.ask({"cmd": "second_body", "on": True})["ok"]
    assert session.ask({"cmd": "second_body", "on": False})["ok"]
    assert session.ask({"cmd": "test_pin", "slot": 3, "set": "hand_l", "target": [0.3, 0.6, 0.0], "weight": 1.0})["ok"]
    assert [marker.slot for marker in session.tick(30)[-1].markers] == [3]
    assert session.ask({"cmd": "test_pin", "slot": 3, "weight": 0.0})["ok"]
    assert not session.tick()[-1].markers
