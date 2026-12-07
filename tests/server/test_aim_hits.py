"""Hits that the player sees must be hits (docs/worklog/room-tune.md, part 2).

The owner (2026-12-07): "aiming in a 3d space is hard sometimes and it misses boop when i
would expect a collision". These tests hold the causes that the browser measurement
(tests/e2e/aim_hits.py) found:

- A fast swipe of the Slap crossed Boop between two ticks and missed him: the server
  tested only the pointer point of each tick, not its path.
- A slow page sends the events of a fast swipe in a batch: the press, the moves and the
  release reach the server in one tick, or the release comes with no held move before it.
  The server kept one pointer point per tick, so the swipe had no speed and no path.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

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

TOOL_SLAP = 1


def _cmd(seq: int, payload: dict) -> bytes:
    return pack_command(CommandMsg(seq=seq, payload=payload))


def _snapshots(frames: list[bytes]) -> list[object]:
    return [ref.unpack_snapshot(f) for f in frames if unpack_header(f)[1] == MSG_SNAPSHOT]


class _View:
    """A camera in front of Boop, and pointer points on the plane through his centre."""

    def __init__(self, centre: np.ndarray) -> None:
        self.centre = centre.astype(np.float64)
        self.cam = self.centre + np.array([0.0, 0.12, 1.45])
        fwd = self.centre - self.cam
        self.fwd = fwd / np.linalg.norm(fwd)
        self.seq = 0

    def input(self, dx: float, dy: float, buttons: int) -> bytes:
        self.seq += 1
        pt = self.centre + np.array([dx, dy, 0.0])
        d = pt - self.cam
        d = d / np.linalg.norm(d)
        return pack_input(
            InputMsg(
                seq=self.seq,
                client_ms=self.seq * 16,
                ray_origin=tuple(float(v) for v in self.cam),
                ray_dir=tuple(float(v) for v in d),
                cam_forward=tuple(float(v) for v in self.fwd),
                depth_offset=0.0,
                buttons=buttons,
                modifiers=0,
                tool=TOOL_SLAP,
                view_frame=0,
                pick_vertex=0xFFFFFFFF,
                pick_epoch=1,
            )
        )


def _settled_session() -> tuple[WebSession, _View]:
    sess = WebSession(REPO_ROOT, seed=1, test_commands=True)
    sess.connect()
    sess.initialize()
    snaps: list[object] = []
    for _ in range(40):
        snaps += _snapshots(sess.tick(wall_dt=1.0 / 60.0, max_substeps=5))
    centre = snaps[-1].pos.reshape(-1, 3).mean(axis=0)  # type: ignore[attr-defined]
    return sess, _View(np.asarray(centre))


def _swipe_slaps(sess: WebSession, view: _View, path: list[tuple[float, float]]) -> int:
    """Hover at the first point, press there, follow the path one point per tick, let go.

    Returns the number of slap impacts on Boop (an impact of a soft body with no other party).
    """
    frames: list[bytes] = []
    x0, y0 = path[0]
    sess.receive(view.input(x0, y0, 0))
    frames += sess.tick(wall_dt=1.0 / 60.0, max_substeps=5)
    for x, y in path:
        sess.receive(view.input(x, y, BTN_ACT))
        frames += sess.tick(wall_dt=1.0 / 60.0, max_substeps=5)
    xl, yl = path[-1]
    sess.receive(view.input(xl, yl, 0))
    for _ in range(6):
        frames += sess.tick(wall_dt=1.0 / 60.0, max_substeps=5)
    hits = 0
    for snap in _snapshots(frames):
        for ev in snap.events:  # type: ignore[attr-defined]
            if ev.type == EV_IMPACT and ((ev.a >> 28) & 0xF) == 3 and ev.b == 0:
                hits += 1
    return hits


def test_fast_slap_swipe_that_crosses_boop_between_two_ticks_hits_him() -> None:
    sess, view = _settled_session()
    # 0.9 m in one tick (54 m/s): no pointer point of a tick is on Boop.
    assert _swipe_slaps(sess, view, [(-0.45, 0.0), (0.45, 0.0)]) >= 1


def test_very_fast_slap_swipe_hits_boop_in_three_ticks() -> None:
    sess, view = _settled_session()
    assert _swipe_slaps(sess, view, [(-0.9, 0.02), (-0.3, 0.02), (0.3, 0.02), (0.9, 0.02)]) >= 1


def test_slow_slap_swipe_still_hits_boop() -> None:
    sess, view = _settled_session()
    path = [(-0.3 + 0.03 * k, 0.0) for k in range(21)]
    assert _swipe_slaps(sess, view, path) >= 1


def test_fast_slap_swipe_well_above_boop_does_not_hit_him() -> None:
    sess, view = _settled_session()
    assert _swipe_slaps(sess, view, [(-0.45, 0.42), (0.45, 0.42)]) == 0


def _ticks_slaps(sess: WebSession, view: _View, ticks: list[list[tuple[float, float, int]]]) -> int:
    """Send each tick's inputs (x, y, buttons) in that tick, then count the slap impacts."""
    frames: list[bytes] = []
    for tick in ticks:
        for x, y, b in tick:
            sess.receive(view.input(x, y, b))
        frames += sess.tick(wall_dt=1.0 / 60.0, max_substeps=5)
    for _ in range(6):
        frames += sess.tick(wall_dt=1.0 / 60.0, max_substeps=5)
    hits = 0
    for snap in _snapshots(frames):
        for ev in snap.events:  # type: ignore[attr-defined]
            if ev.type == EV_IMPACT and ((ev.a >> 28) & 0xF) == 3 and ev.b == 0:
                hits += 1
    return hits


def _idle(n: int) -> list[list[tuple[float, float, int]]]:
    return [[] for _ in range(n)]


def test_a_swipe_whose_inputs_come_in_one_tick_hits_boop() -> None:
    sess, view = _settled_session()
    # The last pointer point is 0.5 s old; the hover, the press, three moves and the release
    # of a swipe all reach the server in one tick.
    ticks = [[(-0.9, 0.0, 0)]] + _idle(30) + [
        [(-0.45, 0.0, 0), (-0.45, 0.0, BTN_ACT), (-0.15, 0.0, BTN_ACT), (0.15, 0.0, BTN_ACT), (0.45, 0.0, BTN_ACT), (0.45, 0.0, 0)]
    ]
    assert _ticks_slaps(sess, view, ticks) >= 1


def test_a_release_far_from_the_press_ends_a_swipe_that_crossed_boop() -> None:
    sess, view = _settled_session()
    # The press, then the release on the far side: the client sent no held move between them.
    ticks = [[(-0.45, 0.0, 0)], [(-0.45, 0.0, BTN_ACT)], [(0.45, 0.0, 0)]]
    assert _ticks_slaps(sess, view, ticks) >= 1


def test_a_press_and_release_beside_boop_with_no_swipe_does_not_hit_him() -> None:
    sess, view = _settled_session()
    ticks = [[(-0.45, 0.0, 0)], [(-0.45, 0.0, BTN_ACT)], [(-0.45, 0.0, 0)]]
    assert _ticks_slaps(sess, view, ticks) == 0
    ticks = [[(-0.45, 0.42, 0)], [(-0.45, 0.42, BTN_ACT), (0.45, 0.42, BTN_ACT), (0.45, 0.42, 0)]]
    assert _ticks_slaps(sess, view, ticks) == 0, "a batched swipe well above Boop"
