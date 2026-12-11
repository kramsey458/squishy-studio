"""Synchronous in-browser driver for ``ServerCore`` + ``ToyBackend`` (web preview).

The static web preview runs this module in Pyodide (CPython in WebAssembly)
inside a Web Worker. The worker owns the clock and the message port. This
module owns the protocol state, and it does the same calls on ``ServerCore``
that ``server/runtime.py`` does for one WebSocket client:

- connect:     HELLO, then STATUS (current phase) while not ready, or the
               ready burst (STATUS ready, SCENE, TOPOLOGY, VERTEX_ATTR) at once.
- initialize:  STATUS "loading" frames with progress, then the ready burst.
- receive:     the wire checks of the transport (size, header) and
               ``ServerCore.enqueue_raw``.
- tick:        ``ServerCore.step_tick_bundle`` and the encoded SNAPSHOT.

No asyncio, no threads, no sockets, no files written. The worker must import
this module without ``server/__init__.py`` (that file imports the socket
runtime): it registers ``server`` as a bare namespace first. See
``client/src/preview_worker.js``.

The packed helpers join frames as ``[u32 little-endian length][frame bytes]``
so that one buffer crosses the Python/JavaScript boundary per call.
"""
from __future__ import annotations

import struct
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .core import ServerConfig, ServerCore
from .protocol import (
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_VERSION,
    DEFAULT_ROOM_MAX,
    MAX_CLIENT_MSG_BYTES,
    MSG_HELLO,
    MSG_STATUS,
    ProtocolError,
    VersionMismatchError,
    pack_json,
    room_box,
    unpack_header,
)
from .toy_backend import ToyBackend

STANDIN_NOTICE = (
    "Web preview (stand-in physics — full physics runs in the desktop app)."
)

FrameSink = Callable[[bytes], None]


def pack_frames(frames: list[bytes]) -> bytes:
    """Join wire frames as ``[u32 LE length][bytes]`` records."""
    parts: list[bytes] = []
    for f in frames:
        parts.append(struct.pack("<I", len(f)))
        parts.append(bytes(f))
    return b"".join(parts)


def unpack_frames(blob: bytes) -> list[bytes]:
    """Inverse of ``pack_frames``."""
    out: list[bytes] = []
    off = 0
    n = len(blob)
    while off < n:
        if off + 4 > n:
            raise ValueError("truncated frame length")
        (ln,) = struct.unpack_from("<I", blob, off)
        off += 4
        if off + ln > n:
            raise ValueError("truncated frame body")
        out.append(bytes(blob[off : off + ln]))
        off += ln
    return out


class WebSession:
    """One simulated server with at most one client, driven message by message.

    ``load_offset`` lets the page report its own download stage first: backend
    progress ``p`` is sent as ``load_offset + (1 - load_offset) * p``. With the
    default ``0.0`` the STATUS bytes are the same as those of the live server.
    """

    def __init__(
        self,
        repo_root: str | Path,
        *,
        seed: int = 1,
        position_encoding: str = "f32",
        build: str = "web-preview",
        load_offset: float = 0.0,
        test_commands: bool = False,
        room_width: float | None = None,
        room_height: float | None = None,
    ) -> None:
        # The page picks the room from the free space of the screen before the
        # worker starts (client/src/camera_fit.js pickRoom). None = default room.
        room_min = room_max = None
        if room_width is not None or room_height is not None:
            room_min, room_max = room_box(
                DEFAULT_ROOM_MAX[0] * 2.0 if room_width is None else float(room_width),
                DEFAULT_ROOM_MAX[1] if room_height is None else float(room_height),
            )
        # Body 2 (server/body2.py) is the room's body on the page; the Range keeps Body 1.
        backend = ToyBackend(
            repo_root=Path(repo_root), seed=seed, build=build, room_min=room_min, room_max=room_max, body2=True
        )
        config = ServerConfig(
            pace="wall",
            test_commands=test_commands,
            seed=seed,
            position_encoding=position_encoding,
            pid_file=None,
            sessions_dir=None,
            log_file=None,
        )
        self.core = ServerCore(backend, config)
        self.caps = self.core.caps
        self.load_offset = max(0.0, min(0.95, float(load_offset)))
        self.phase = "loading"
        self.progress = self.load_offset
        self.detail = f"Starting {self.caps.backend_label}"
        self.connected = False
        self._ready_sent = False
        self.last_tick_ms = 0.0
        self.last_substeps = 0
        self.ticks = 0

    # ------------------------------------------------------------------
    # Status helpers (same payload shape as GameServer._set_status)
    # ------------------------------------------------------------------

    def _status_frame(self) -> bytes:
        return pack_json(
            MSG_STATUS,
            {"phase": self.phase, "progress": round(self.progress, 3), "detail": self.detail},
        )

    def _ready_detail(self) -> str:
        return "Ready (ToyBackend CPU stand-in)" if self.caps.is_standin else "Ready"

    def _send_ready_burst(self) -> list[bytes]:
        self._ready_sent = True
        self.core.on_client_connect()
        return self.core.build_ready_burst()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> list[bytes]:
        """A client opened the socket. Returns HELLO and what follows it."""
        self.connected = True
        self._ready_sent = False
        frames = [pack_json(MSG_HELLO, self.core.hello_payload())]
        if self.phase == "ready":
            frames.extend(self._send_ready_burst())
        else:
            frames.append(self._status_frame())
        return frames

    def disconnect(self, reason: str = "closed") -> None:
        if not self.connected:
            return
        self.connected = False
        if self._ready_sent:
            self.core.on_client_disconnect(reason=reason)
        self._ready_sent = False

    def initialize(self, emit: FrameSink | None = None) -> list[bytes]:
        """Load the backend. Each STATUS frame goes to ``emit`` at once when given.

        Returns the frames that were not emitted (all of them when ``emit`` is
        None), ending with the ready burst when a client is connected.
        """
        held: list[bytes] = []

        def _out(frame: bytes) -> None:
            if emit is not None:
                emit(frame)
            else:
                held.append(frame)

        def _progress(fraction: float, detail: str) -> None:
            clamped = max(0.0, min(0.99, float(fraction)))
            self.phase = "loading"
            self.progress = self.load_offset + (1.0 - self.load_offset) * clamped
            self.detail = detail
            if self.connected:
                _out(self._status_frame())

        try:
            self.core.initialize(progress_cb=_progress)
        except Exception as exc:  # crash containment, as GameServer._handle_backend_crash
            self.phase = "error"
            self.progress = 0.0
            self.detail = f"Backend error in initialize: {type(exc).__name__}: {exc}"
            if self.connected:
                _out(self._status_frame())
            return held

        self.phase = "ready"
        self.progress = 1.0
        self.detail = self._ready_detail()
        if self.connected and not self._ready_sent:
            for f in self._send_ready_burst():
                _out(f)
        return held

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def receive(self, raw: bytes) -> tuple[list[bytes], int | None]:
        """One client frame. Returns ``(immediate frames, close code or None)``."""
        if not self.connected:
            return [], None
        if len(raw) > MAX_CLIENT_MSG_BYTES:
            return [], CLOSE_LIMIT_OR_MALFORMED
        try:
            unpack_header(raw)
        except VersionMismatchError:
            return [], CLOSE_VERSION
        except ProtocolError:
            return [], CLOSE_LIMIT_OR_MALFORMED
        if not self._ready_sent:
            # GameServer queues messages that arrive before the ready burst;
            # the client sends none before HELLO + ready, so drop them here.
            return [], None
        try:
            immediate = self.core.enqueue_raw(bytes(raw), recv_mono=time.monotonic())
        except VersionMismatchError:
            return [], CLOSE_VERSION
        except ProtocolError:
            return [], CLOSE_LIMIT_OR_MALFORMED
        return immediate, None

    def can_tick(self) -> bool:
        """True when a tick would run: a client got the ready burst and the core is not paused."""
        return self.connected and self._ready_sent and self.phase == "ready" and not self.core.paused

    @property
    def sim_time(self) -> float:
        return float(self.core.sim_time)

    @property
    def range_active(self) -> bool:
        return bool(getattr(self.core.backend, "range_active", False))

    def tick(
        self,
        wall_dt: float | None = None,
        max_substeps: int | None = None,
    ) -> list[bytes]:
        """Advance one tick when a client is ready. Returns its frames in wire order."""
        if not self.can_tick():
            return []
        # Pyodide FFI maps JS `null` to a `JsNull` proxy (not Python `None`); treat any
        # non-numeric value as None so leaving Range never fails float()/int() conversion.
        if wall_dt is not None and (isinstance(wall_dt, bool) or not isinstance(wall_dt, (int, float))):
            wall_dt = None
        if max_substeps is not None and (isinstance(max_substeps, bool) or not isinstance(max_substeps, (int, float))):
            max_substeps = None
        t0 = time.perf_counter()
        try:
            bundle = self.core.step_tick_bundle(wall_dt=wall_dt, max_substeps=max_substeps)
        except Exception as exc:  # crash containment
            self.phase = "error"
            self.progress = 0.0
            self.detail = f"Backend error in step: {type(exc).__name__}: {exc}"
            return [self._status_frame()]
        frames = list(bundle.reliable_frames)
        if bundle.snapshot is not None:
            self.last_substeps = int(bundle.snapshot.substeps)
            frames.append(self.core.encode_snapshot(bundle.snapshot))
        self.last_tick_ms = (time.perf_counter() - t0) * 1000.0
        self.ticks += 1
        return frames

    # ------------------------------------------------------------------
    # Packed variants for the worker (one buffer per call)
    # ------------------------------------------------------------------

    def connect_packed(self) -> bytes:
        return pack_frames(self.connect())

    def receive_packed(self, raw: Any) -> tuple[bytes, int]:
        """``raw`` is bytes, or a Pyodide proxy of a JavaScript Uint8Array."""
        data = raw.to_bytes() if hasattr(raw, "to_bytes") else bytes(raw)
        frames, code = self.receive(data)
        return pack_frames(frames), (0 if code is None else int(code))

    def tick_packed(
        self,
        wall_dt: float | None = None,
        max_substeps: int | None = None,
    ) -> bytes:
        return pack_frames(self.tick(wall_dt=wall_dt, max_substeps=max_substeps))

    def stats(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "ticks": self.ticks,
            "frame": self.core.frame,
            "sim_time": round(self.core.sim_time, 4),
            "last_tick_ms": round(self.last_tick_ms, 3),
            "last_substeps": self.last_substeps,
            "tick_hz": self.caps.tick_hz,
            "substeps_per_frame": self.caps.substeps_per_frame,
        }
