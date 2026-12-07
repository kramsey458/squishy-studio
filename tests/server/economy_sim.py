"""A scripted player for the force economy tests and measurements.

It drives ``ServerCore`` with the same INPUT and COMMAND bytes that the browser
sends: grab and fling, poke, tap a toy at Boop, buy. Test commands are used
only to read where Boop's parts are (``test_vertex_set``), never to apply force,
except where a test says so.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.core import ServerConfig, ServerCore  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    EV_REWARD,
    EV_UNLOCK,
    MSG_REPLY,
    MSG_SCENE,
    CommandMsg,
    EventRecord,
    InputMsg,
    pack_command,
    pack_input,
    unpack_header,
)

TICK_HZ = 60


def make_core(backend: Any = None, *, seed: int = 7) -> ServerCore:
    if backend is None:
        from server.toy_backend import ToyBackend

        backend = ToyBackend(repo_root=REPO_ROOT, seed=seed)
    cfg = ServerConfig(
        pace="step",
        test_commands=True,
        seed=seed,
        pid_file=None,
        sessions_dir=None,
        log_file=None,
    )
    core = ServerCore(backend, cfg)
    core.initialize()
    core.on_client_connect()
    return core


@dataclass
class Player:
    """One scripted player. ``rewards`` holds (sim_time, EventRecord) of reward events."""

    core: ServerCore
    cam: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.62, 2.3]))
    look: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.3, 0.0]))
    seq: int = 0
    buttons: int = 0
    rewards: list[tuple[float, EventRecord]] = field(default_factory=list)
    unlocks: list[int] = field(default_factory=list)
    replies: dict[int, dict[str, Any]] = field(default_factory=dict)
    scenes: list[dict[str, Any]] = field(default_factory=list)
    last_pos: np.ndarray | None = None

    @property
    def fwd(self) -> np.ndarray:
        f = self.look - self.cam
        return f / np.linalg.norm(f)

    # -- wire -----------------------------------------------------------

    def _read_frames(self, frames: list[bytes]) -> None:
        for raw in frames:
            _, mtype, _ = unpack_header(raw)
            if mtype == MSG_REPLY:
                obj = json.loads(raw[4:].decode("utf-8"))
                self.replies[int(obj["seq"])] = obj
            elif mtype == MSG_SCENE:
                self.scenes.append(json.loads(raw[4:].decode("utf-8")))

    def tick(self, n: int = 1) -> None:
        for _ in range(n):
            bundle = self.core.step_tick_bundle()
            self._read_frames(bundle.reliable_frames)
            snap = bundle.snapshot
            if snap is not None:
                self.last_pos = np.asarray(snap.pos, dtype=np.float64).reshape(-1, 3)
                for ev in snap.events:
                    if ev.type == EV_REWARD:
                        self.rewards.append((snap.sim_time, ev))
                    elif ev.type == EV_UNLOCK:
                        self.unlocks.append(int(ev.a))

    def wait(self, seconds: float) -> None:
        self.tick(max(1, int(round(seconds * TICK_HZ))))

    def command(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.seq += 1
        s = self.seq
        # test_seed and a few others reply at once (core.handle returns the frames)
        self._read_frames(self.core.handle(pack_command(CommandMsg(seq=s, payload=payload))))
        if s not in self.replies:
            self.tick(1)
        return self.replies.get(s, {})

    def send_input(self, target: np.ndarray, *, buttons: int, tool: int, pick_vertex: int = 0xFFFFFFFF) -> None:
        self.seq += 1
        d = np.asarray(target, dtype=np.float64) - self.cam
        d = d / np.linalg.norm(d)
        f = self.fwd
        msg = InputMsg(
            seq=self.seq,
            client_ms=self.seq * 16,
            ray_origin=tuple(float(x) for x in self.cam),  # type: ignore[arg-type]
            ray_dir=tuple(float(x) for x in d),  # type: ignore[arg-type]
            cam_forward=tuple(float(x) for x in f),  # type: ignore[arg-type]
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=self.core.frame,
            pick_vertex=pick_vertex,
            pick_epoch=self.core._latest_pick.topo_epoch,
        )
        self.core.handle(pack_input(msg))
        self.buttons = buttons

    # -- Boop -----------------------------------------------------------

    def part_vertex(self, part: str) -> tuple[int, np.ndarray]:
        """A surface vertex of ``part`` near the part's centroid, and its position now."""
        rep = self.command({"cmd": "test_vertex_set", "body": 0, "set": part})
        verts = rep.get("result", {}).get("vertices", [])
        if not verts or self.last_pos is None:
            raise RuntimeError(f"no vertices for {part}: {rep}")
        pts = self.last_pos[verts]
        c = pts.mean(axis=0)
        v = int(verts[int(np.argmin(np.sum((pts - c) ** 2, axis=1)))])
        return v, self.last_pos[v].copy()

    # -- actions --------------------------------------------------------

    def grab_fling(self, part: str, delta: tuple[float, float, float], ticks: int = 6) -> None:
        """Grab ``part``, drag it by ``delta`` metres in ``ticks`` ticks, let go.

        The drag stops 0.2 m inside the walls, as a player's drag does (Boop cannot be
        dragged through a wall). In a narrow room the same gesture is shorter.
        """
        v, p = self.part_vertex(part)
        self.send_input(p, buttons=BTN_ACT, tool=0, pick_vertex=v)
        self.tick(2)
        f = self.fwd
        lo = np.asarray(self.core.caps.room_min, dtype=np.float64) + 0.2
        hi = np.asarray(self.core.caps.room_max, dtype=np.float64) - 0.2
        dl = np.clip(p + np.asarray(delta, dtype=np.float64), lo, hi) - p
        dl = dl - f * float(np.dot(dl, f))  # stay on the drag plane
        for k in range(1, ticks + 1):
            self.send_input(p + dl * (k / ticks), buttons=BTN_ACT, tool=0)
            self.tick(1)
        self.send_input(p + dl, buttons=0, tool=0)
        self.tick(1)

    def press_hold(self, part: str, delta: tuple[float, float, float], seconds: float, tool: int = 0) -> None:
        """Grab ``part`` and hold it at ``delta`` from where it was, for ``seconds``."""
        v, p = self.part_vertex(part)
        self.send_input(p, buttons=BTN_ACT, tool=tool, pick_vertex=v)
        self.tick(2)
        self.send_input(p + np.asarray(delta), buttons=BTN_ACT, tool=tool)
        self.wait(seconds)
        self.send_input(p + np.asarray(delta), buttons=0, tool=tool)
        self.tick(1)

    def poke(self, part: str) -> None:
        v, p = self.part_vertex(part)
        self.send_input(p, buttons=BTN_ACT, tool=1, pick_vertex=v)
        self.tick(1)
        self.send_input(p, buttons=0, tool=1)
        self.tick(1)

    def tap_toy(self, tool: int, part: str) -> None:
        """Tap Boop with a toy tool: the toy is thrown at that spot."""
        v, p = self.part_vertex(part)
        self.send_input(p, buttons=BTN_ACT, tool=tool, pick_vertex=v)
        self.tick(1)
        self.send_input(p, buttons=0, tool=tool)
        self.tick(1)

    def charge_toy(self, tool: int, part: str, seconds: float) -> None:
        """Press a toy tool on Boop, hold it still for ``seconds`` and let go: a charged throw."""
        v, p = self.part_vertex(part)
        self.send_input(p, buttons=BTN_ACT, tool=tool, pick_vertex=v)
        self.tick(max(1, int(round(seconds * TICK_HZ))))
        self.send_input(p, buttons=0, tool=tool)
        self.tick(1)

    def place_at(self, tool: int, point: tuple[float, float, float]) -> None:
        """Press and release a pointer tool at a point in the room (fan, vortex)."""
        self.send_input(np.asarray(point, dtype=np.float64), buttons=BTN_ACT, tool=tool)
        self.tick(1)
        self.send_input(np.asarray(point, dtype=np.float64), buttons=0, tool=tool)
        self.tick(1)

    # -- money ----------------------------------------------------------

    @property
    def money_cents(self) -> int:
        return int(self.core.economy.ledger.balance_cents)

    def earned_between(self, t0: float, t1: float) -> float:
        return sum(ev.magnitude for t, ev in self.rewards if t0 <= t < t1)
