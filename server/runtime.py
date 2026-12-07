"""Multi-threaded live game server runtime: dedicated sim thread + asyncio network loop.

Architecture
------------
- **Main asyncio thread**: runs HTTP (static client + ``/healthz``) and WebSocket
  (``/ws``). Starts listening IMMEDIATELY (< 1 s, well under §5's 5 s rule),
  before ``backend.initialize()`` finishes compiling kernels.
- **One dedicated simulation thread** (``squishy-sim``): owns every call to
  ``PhysicsBackend`` (``initialize``, ``apply_input``, ``apply_command``,
  ``step``, ``shutdown``). Never touches asyncio sockets directly.
- **Inbound bridge**: lock-protected ``deque`` + ``threading.Event`` carrying
  ``(raw_bytes, recv_mono)`` and session lifecycle events (connect, disconnect)
  from the network loop to the sim thread.
- **Outbound bridge** (``OutboundMailbox``): lock-protected two-channel buffer
  per active client generation:
  1. ``reliable`` FIFO queue — ``HELLO``, ``STATUS``, ``REPLY``, ``SCENE``,
     ``TOPOLOGY``, ``TOPO_DIFF``, ``VERTEX_ATTR``, ``STATS``, ``METRICS``.
     **Never dropped** (§1.4 rule 3), capped at ``max_reliable_queue`` as a
     safety fuse against a dead socket.
  2. One-slot ``snapshot`` mailbox — if a previous ``SNAPSHOT`` is still unsent
     when a newer tick finishes, the older snapshot is dropped, its ``events``
     are prepended ahead of the new snapshot's events, and
     ``SNAP_FLAG_DROPPED_EVENTS`` (bit 4) is set (§1.4 rule 3). Discontinuity
     and rollback flags are also preserved across drops so the client never
     interpolates across a reset or rollback.
  The asyncio sender drains ALL reliable messages BEFORE popping the snapshot
  slot, guaranteeing §1.4 rule 1 ordering (``SCENE -> TOPOLOGY/TOPO_DIFF ->
  VERTEX_ATTR -> SNAPSHOT``).
- **Crash containment**: any uncaught backend exception is caught on the sim
  thread, logged with traceback, reflected in ``/healthz`` (``phase: "error"``),
  and sent to the client as ``STATUS {"phase": "error", "detail": ...}`` rather
  than silently killing the socket.
"""
from __future__ import annotations

import asyncio
import collections
import json
import os
import signal
import socket
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .backend import PhysicsBackend
from .cmdlog import StructuredLogger
from .core import ServerConfig, ServerCore
from .protocol import (
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_REPLACED,
    DEFAULT_PORT,
    MSG_HELLO,
    MSG_STATUS,
    SNAP_FLAG_DISCONTINUITY,
    SNAP_FLAG_DROPPED_EVENTS,
    SNAP_FLAG_ROLLBACK,
    ProtocolError,
    SnapshotMsg,
    VersionMismatchError,
    pack_json,
)
from .transport import (
    BaseTransportServer,
    ClientConn,
    HttpSecurityPolicy,
    InboundRateLimiter,
    create_transport,
    prevalidate_ws_frame,
)


# ---------------------------------------------------------------------------
# PID file & port selection (§1.1, §5)
# ---------------------------------------------------------------------------

def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _try_stop_stale_server(pid: int) -> bool:
    """Stop a stale Squishy Studio server named by runs/server.json (§5).

    Only sends SIGTERM if we can confirm (via psutil when present) that the PID
    belongs to a Python server process — never terminates an unrelated PID.
    """
    if pid <= 0 or pid == os.getpid() or not _pid_alive(pid):
        return False
    try:
        import psutil  # type: ignore[import-not-found]

        proc = psutil.Process(pid)
        cmdline = " ".join(proc.cmdline()).lower()
        if "server" not in cmdline or "python" not in cmdline:
            return False
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass
        return True
    except Exception:
        return False


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def choose_bind_port(requested: int | None, pid_file: Path | None) -> int:
    """Select bind port per §1.1 & §5.

    - If ``requested`` is explicitly > 0, return it directly (fail if in use).
    - If ``requested == 0``, let the OS assign an ephemeral free port.
    - If ``requested is None`` (default):
      1. Check ``pid_file``: stop stale Squishy server if alive, try its port if free.
      2. Try default port 47800.
      3. Fall back to an ephemeral free port (0).
    """
    if requested is not None:
        return int(requested)

    if pid_file is not None and pid_file.exists():
        try:
            info = json.loads(pid_file.read_text(encoding="utf-8"))
            old_pid = int(info.get("pid", 0))
            old_port = int(info.get("port", 0))
            if old_pid > 0 and _pid_alive(old_pid):
                _try_stop_stale_server(old_pid)
            if old_port > 0 and not _pid_alive(old_pid) and _port_available(old_port):
                return old_port
        except Exception:
            pass

    if _port_available(DEFAULT_PORT):
        return DEFAULT_PORT
    return 0


# ---------------------------------------------------------------------------
# Thread-safe two-channel OutboundMailbox (§1.4 rule 1 & rule 3)
# ---------------------------------------------------------------------------

class OutboundMailbox:
    """Lock-protected two-channel bridge: reliable FIFO + 1-slot snapshot mailbox."""

    def __init__(self, *, max_reliable: int = 2048) -> None:
        self._lock = threading.Lock()
        self._reliable: collections.deque[bytes] = collections.deque()
        self._snapshot: SnapshotMsg | None = None
        self._max_reliable = max(64, max_reliable)
        self.dropped_snapshots: int = 0
        self.reliable_overflow: bool = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake_event: asyncio.Event | None = None

    def bind_asyncio(self, loop: asyncio.AbstractEventLoop, wake_event: asyncio.Event) -> None:
        with self._lock:
            self._loop = loop
            self._wake_event = wake_event
            if self._reliable or self._snapshot is not None:
                loop.call_soon_threadsafe(wake_event.set)

    def clear(self) -> None:
        with self._lock:
            self._reliable.clear()
            self._snapshot = None
            self.reliable_overflow = False

    def _notify_locked(self) -> None:
        if self._loop is not None and self._wake_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._wake_event.set)
            except RuntimeError:
                pass

    def push_reliable(self, frames: list[bytes]) -> bool:
        if not frames:
            return True
        with self._lock:
            if len(self._reliable) + len(frames) > self._max_reliable:
                self.reliable_overflow = True
                self._notify_locked()
                return False
            self._reliable.extend(frames)
            self._notify_locked()
            return True

    def push_tick(self, reliable_frames: list[bytes], snapshot: SnapshotMsg | None) -> bool:
        """Atomically enqueue reliable tick frames BEFORE placing the snapshot in the 1-slot mailbox."""
        with self._lock:
            if reliable_frames:
                if len(self._reliable) + len(reliable_frames) > self._max_reliable:
                    self.reliable_overflow = True
                    self._notify_locked()
                    return False
                self._reliable.extend(reliable_frames)
            if snapshot is not None:
                if self._snapshot is not None:
                    # §1.4 rule 3: drop older unsent snapshot, prepend its events, set bit 4
                    old = self._snapshot
                    merged_events = list(old.events) + list(snapshot.events)
                    carried_flags = SNAP_FLAG_DROPPED_EVENTS | (
                        old.flags & (SNAP_FLAG_DISCONTINUITY | SNAP_FLAG_ROLLBACK)
                    )
                    snapshot = SnapshotMsg(
                        frame=snapshot.frame,
                        topo_epoch=snapshot.topo_epoch,
                        last_input_seq=snapshot.last_input_seq,
                        sim_time=snapshot.sim_time,
                        server_time=snapshot.server_time,
                        time_scale=snapshot.time_scale,
                        frame_ms=snapshot.frame_ms,
                        gravity=snapshot.gravity,
                        substeps=snapshot.substeps,
                        bodies=snapshot.bodies,
                        pos=snapshot.pos,
                        anchors=snapshot.anchors,
                        props=snapshot.props,
                        markers=snapshot.markers,
                        events=merged_events,
                        flags=snapshot.flags | carried_flags,
                        extensions=snapshot.extensions,
                    )
                    self.dropped_snapshots += 1
                self._snapshot = snapshot
            self._notify_locked()
            return True

    def drain_batch(self) -> tuple[list[bytes], SnapshotMsg | None, bool]:
        """Drain all queued reliable frames and pop the single snapshot slot (if any)."""
        with self._lock:
            rel = list(self._reliable)
            self._reliable.clear()
            snap = self._snapshot
            self._snapshot = None
            overflow = self.reliable_overflow
            return rel, snap, overflow


# ---------------------------------------------------------------------------
# Inbound events from network loop -> dedicated sim thread
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class _InboundEvent:
    kind: str  # "connect" | "disconnect" | "msg"
    client_gen: int
    raw: bytes = b""
    recv_mono: float = 0.0
    reason: str = ""


class GameServer:
    """Full protocol v1 live server: HTTP + WebSocket + dedicated simulation thread."""

    def __init__(self, backend: PhysicsBackend, config: ServerConfig | None = None) -> None:
        self.config = config or ServerConfig()
        self.backend = backend
        self.caps = backend.capabilities()
        self.logger = StructuredLogger(self.config.log_file)
        self.core = ServerCore(
            backend,
            self.config,
            logger=self.logger,
            busy_hook=self._on_backend_busy,
        )

        # Shared lifecycle status (guarded by _state_lock for /healthz reads from network thread)
        self._state_lock = threading.Lock()
        self._phase: str = "loading"
        self._progress: float = 0.0
        self._detail: str = f"Starting {self.caps.backend_label}"
        self._bound_port: int = 0

        # Active client coordination
        self._client_gen: int = 0
        self._ready_sent_gen: int = 0
        self._active_conn: ClientConn | None = None
        self._active_mailbox: OutboundMailbox | None = None
        self._active_sender_task: asyncio.Task[None] | None = None
        self._client_connected_flag = threading.Event()

        # Network -> Sim thread queue
        self._in_lock = threading.Lock()
        self._in_queue: collections.deque[_InboundEvent] = collections.deque()
        self._sim_wake = threading.Event()
        self._stop_event = threading.Event()
        self._sim_thread: threading.Thread | None = None

        # Asyncio loop references
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_stop: asyncio.Event | None = None
        self._transport: BaseTransportServer | None = None
        self._pid_written: bool = False

        # Observability counters
        self.total_dropped_snapshots: int = 0

    @property
    def port(self) -> int:
        return self._bound_port

    @property
    def phase(self) -> str:
        with self._state_lock:
            return self._phase

    def healthz_payload(self) -> dict[str, Any]:
        with self._state_lock:
            phase = self._phase
            progress = round(self._progress, 3)
            detail = self._detail
        return {
            "status": "error" if phase == "error" else "ok",
            "phase": phase,
            "progress": progress,
            "detail": detail,
            "pid": os.getpid(),
            "port": self._bound_port,
            "protocol": 1,
            "build": self.caps.build,
            "backend": self.caps.backend_name,
            "backend_standin": self.caps.is_standin,
        }

    def _set_status(
        self,
        phase: str,
        progress: float,
        detail: str,
        *,
        expected_ms: int = 0,
        broadcast: bool = True,
    ) -> None:
        with self._state_lock:
            self._phase = phase
            self._progress = progress
            self._detail = detail
        if broadcast:
            payload: dict[str, Any] = {
                "phase": phase,
                "progress": round(progress, 3),
                "detail": detail,
            }
            if expected_ms > 0:
                payload["expected_ms"] = int(expected_ms)
            frame = pack_json(MSG_STATUS, payload)
            mb = self._active_mailbox
            if mb is not None:
                mb.push_reliable([frame])

    def _on_backend_busy(self, busy: bool, detail: str, expected_ms: int) -> None:
        if busy:
            self._set_status("busy", 1.0, detail, expected_ms=expected_ms, broadcast=True)
            self.logger.log("backend_busy", detail=detail, expected_ms=expected_ms)
        else:
            ready_detail = (
                "Ready (ToyBackend CPU stand-in)" if self.caps.is_standin else "Ready"
            )
            self._set_status("ready", 1.0, ready_detail, broadcast=True)
            self.logger.log("backend_ready_after_busy")

    # ------------------------------------------------------------------
    # Start / stop lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> int:
        """Start HTTP/WS listener immediately, then launch the dedicated sim thread."""
        self._loop = asyncio.get_running_loop()
        self._async_stop = asyncio.Event()
        self._stop_event.clear()

        requested_port = choose_bind_port(self.config.port, self.config.pid_file)
        self._transport = create_transport(
            self.config.transport,
            port=requested_port,
            policy_factory=lambda actual_port: HttpSecurityPolicy(
                port=actual_port,
                client_dir=self.config.client_dir,
                allow_no_origin=self.config.allow_no_origin,
                healthz_fn=self.healthz_payload,
            ),
            on_ws_connect=self._handle_ws_connection,
        )
        self._bound_port = await self._transport.start()
        self._write_pid_file()

        self.logger.log(
            "server_started",
            port=self._bound_port,
            pace=self.config.pace,
            backend=self.caps.backend_name,
            standin=self.caps.is_standin,
            position_encoding=self.config.position_encoding,
            test_commands=self.config.test_commands,
        )

        # Start ONE dedicated simulation thread (owns initialize + step + shutdown)
        self._sim_thread = threading.Thread(
            target=self._sim_thread_main,
            name="squishy-sim",
            daemon=False,
        )
        self._sim_thread.start()
        return self._bound_port

    def request_shutdown(self) -> None:
        """Thread-safe trigger for clean server shutdown."""
        self._stop_event.set()
        self._sim_wake.set()
        if self._loop is not None and self._async_stop is not None:
            try:
                self._loop.call_soon_threadsafe(self._async_stop.set)
            except RuntimeError:
                pass

    async def wait_stopped(self) -> None:
        if self._async_stop is not None:
            await self._async_stop.wait()

    async def stop(self) -> None:
        """Stop sim thread, close active WS, stop HTTP listener, remove runs/server.json."""
        self._stop_event.set()
        self._sim_wake.set()
        if self._async_stop is not None:
            self._async_stop.set()

        if self._active_sender_task is not None:
            self._active_sender_task.cancel()
            try:
                await self._active_sender_task
            except (asyncio.CancelledError, Exception):
                pass
            self._active_sender_task = None

        if self._active_conn is not None and not self._active_conn.closed:
            await self._active_conn.close(code=1001, reason="Server shutting down")
            self._active_conn = None

        if self._transport is not None:
            await self._transport.stop()
            self._transport = None

        if self._sim_thread is not None:
            await asyncio.to_thread(self._sim_thread.join, 5.0)
            self._sim_thread = None

        self._remove_pid_file()
        self.logger.log("server_stopped", port=self._bound_port, frame=self.core.frame)
        self.logger.close()

    async def run_forever(self) -> None:
        await self.start()
        print(
            f"SQUISHY_SERVER_READY http://127.0.0.1:{self._bound_port}/ "
            f"pid={os.getpid()} backend={self.caps.backend_name}",
            flush=True,
        )
        try:
            await self.wait_stopped()
        finally:
            await self.stop()

    # ------------------------------------------------------------------
    # PID file (§1.1, §5)
    # ------------------------------------------------------------------

    def _write_pid_file(self) -> None:
        if self.config.pid_file is None:
            return
        self.config.pid_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": os.getpid(),
            "port": self._bound_port,
            "started": datetime.now(timezone.utc).isoformat(),
            "backend": self.caps.backend_name,
        }
        tmp = self.config.pid_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.config.pid_file)
        self._pid_written = True

    def _remove_pid_file(self) -> None:
        if not self._pid_written or self.config.pid_file is None:
            return
        try:
            if self.config.pid_file.exists():
                info = json.loads(self.config.pid_file.read_text(encoding="utf-8"))
                if int(info.get("pid", 0)) == os.getpid():
                    self.config.pid_file.unlink(missing_ok=True)
        except Exception:
            pass
        self._pid_written = False

    # ------------------------------------------------------------------
    # WebSocket connection & sender loop (network asyncio thread)
    # ------------------------------------------------------------------

    def _push_inbound(self, ev: _InboundEvent) -> None:
        with self._in_lock:
            self._in_queue.append(ev)
        self._sim_wake.set()

    async def _handle_ws_connection(self, conn: ClientConn, recv_iter: Any) -> None:
        # Replace previous controlling client with close code 4001 (§1.1, §1.6)
        old_conn = self._active_conn
        old_task = self._active_sender_task
        if old_task is not None:
            old_task.cancel()
        if old_conn is not None and not old_conn.closed:
            await old_conn.close(code=CLOSE_REPLACED, reason="Replaced by newer connection")
        if old_task is not None:
            try:
                await old_task
            except (asyncio.CancelledError, Exception):
                pass

        self._client_gen += 1
        my_gen = self._client_gen
        mailbox = OutboundMailbox(max_reliable=self.config.max_reliable_queue)
        wake = asyncio.Event()
        assert self._loop is not None
        mailbox.bind_asyncio(self._loop, wake)

        self._active_conn = conn
        self._active_mailbox = mailbox
        self._client_connected_flag.set()

        # Connect sequence (§1.6): HELLO is always the first message
        mailbox.push_reliable([pack_json(MSG_HELLO, self.core.hello_payload())])
        with self._state_lock:
            cur_phase = self._phase
            cur_prog = self._progress
            cur_detail = self._detail
        if cur_phase != "ready":
            mailbox.push_reliable([
                pack_json(
                    MSG_STATUS,
                    {"phase": cur_phase, "progress": round(cur_prog, 3), "detail": cur_detail},
                )
            ])

        # Tell sim thread that a new client connected (so it emits ready burst if ready)
        self._push_inbound(_InboundEvent(kind="connect", client_gen=my_gen))

        sender_task = asyncio.create_task(
            self._sender_loop(conn, mailbox, wake, my_gen),
            name=f"ws-sender-{my_gen}",
        )
        self._active_sender_task = sender_task

        rate_limiter = InboundRateLimiter()
        close_reason = "closed"
        try:
            async for is_binary, raw in recv_iter:
                if self._active_conn is not conn:
                    close_reason = "replaced"
                    break
                if not is_binary or raw is None:
                    close_reason = "non_binary"
                    await conn.close(code=CLOSE_LIMIT_OR_MALFORMED, reason="Binary frames only")
                    break
                now = time.monotonic()
                if not rate_limiter.allow(now):
                    close_reason = "rate_limit"
                    self.logger.log("client_rate_limited", gen=my_gen)
                    await conn.close(code=CLOSE_LIMIT_OR_MALFORMED, reason="Rate limit exceeded")
                    break
                err_code = prevalidate_ws_frame(raw)
                if err_code is not None:
                    close_reason = f"protocol_{err_code}"
                    await conn.close(code=err_code, reason="Protocol violation")
                    break
                self._push_inbound(
                    _InboundEvent(kind="msg", client_gen=my_gen, raw=raw, recv_mono=now)
                )
        except asyncio.CancelledError:
            close_reason = "cancelled"
        except Exception as exc:
            close_reason = f"error:{type(exc).__name__}"
        finally:
            self.total_dropped_snapshots += mailbox.dropped_snapshots
            sender_task.cancel()
            try:
                await sender_task
            except (asyncio.CancelledError, Exception):
                pass
            if self._active_conn is conn:
                self._active_conn = None
                self._active_mailbox = None
                self._active_sender_task = None
                self._client_connected_flag.clear()
                self._push_inbound(
                    _InboundEvent(kind="disconnect", client_gen=my_gen, reason=close_reason)
                )

    async def _sender_loop(
        self,
        conn: ClientConn,
        mailbox: OutboundMailbox,
        wake: asyncio.Event,
        gen: int,
    ) -> None:
        timeout = self.config.send_timeout_s
        try:
            while not self._stop_event.is_set() and not conn.closed:
                await wake.wait()
                wake.clear()
                while not conn.closed:
                    reliable, snap, overflow = mailbox.drain_batch()
                    if overflow:
                        self.logger.log("slow_client_reliable_overflow", gen=gen)
                        await conn.close(code=1008, reason="Slow client overflow")
                        return
                    if not reliable and snap is None:
                        break
                    # §1.4 rule 1: send ALL reliable frames BEFORE the snapshot
                    for frame in reliable:
                        await conn.send_bytes(frame, timeout=timeout)
                    if snap is not None:
                        raw_snap = self.core.encode_snapshot(snap)
                        await conn.send_bytes(raw_snap, timeout=timeout)
        except asyncio.TimeoutError:
            self.logger.log("slow_client_send_timeout", gen=gen, timeout_s=timeout)
            await conn.close(code=1008, reason="Send timeout")
        except asyncio.CancelledError:
            raise
        except Exception:
            await conn.close(code=1011, reason="Send failed")

    # ------------------------------------------------------------------
    # Dedicated Simulation Thread (owns ALL backend calls)
    # ------------------------------------------------------------------

    def _sim_thread_main(self) -> None:
        try:
            self._run_initialize_phase()
            if self._stop_event.is_set() or self.phase == "error":
                return
            self._run_simulation_loop()
        except Exception as exc:
            self._handle_backend_crash("sim_thread", exc)
        finally:
            try:
                self.core.shutdown()
            except Exception:
                pass

    def _handle_backend_crash(self, stage: str, exc: Exception) -> None:
        tb = traceback.format_exc()
        detail = f"Backend error in {stage}: {type(exc).__name__}: {exc}"
        self.logger.log("backend_crash", stage=stage, error=str(exc), traceback=tb)
        self._set_status("error", 0.0, detail, broadcast=True)

    def _run_initialize_phase(self) -> None:
        def _progress(fraction: float, detail: str) -> None:
            clamped = max(0.0, min(0.99, float(fraction)))
            self._set_status("loading", clamped, detail, broadcast=True)

        try:
            self.core.initialize(progress_cb=_progress)
        except Exception as exc:
            self._handle_backend_crash("initialize", exc)
            return

        ready_detail = (
            "Ready (ToyBackend CPU stand-in)" if self.caps.is_standin else "Ready"
        )
        self._set_status("ready", 1.0, ready_detail, broadcast=False)
        # If a client connected during loading, send the ready burst now (§1.6 step 3)
        mb = self._active_mailbox
        gen = self._client_gen
        if mb is not None and gen > 0 and self._ready_sent_gen != gen:
            self._ready_sent_gen = gen
            self.core.on_client_connect()
            mb.push_reliable(self.core.build_ready_burst())

    def _drain_inbound_events(self) -> None:
        events: list[_InboundEvent] = []
        with self._in_lock:
            while self._in_queue:
                events.append(self._in_queue.popleft())

        for ev in events:
            if ev.kind == "connect":
                if ev.client_gen != self._client_gen:
                    continue
                if self._ready_sent_gen == ev.client_gen:
                    continue
                self.core.on_client_connect()
                mb = self._active_mailbox
                if mb is not None and self.phase == "ready":
                    self._ready_sent_gen = ev.client_gen
                    mb.push_reliable(self.core.build_ready_burst())
            elif ev.kind == "disconnect":
                if ev.client_gen == self._client_gen:
                    self.core.on_client_disconnect(reason=ev.reason)
            elif ev.kind == "msg":
                if ev.client_gen != self._client_gen:
                    continue
                try:
                    immediate = self.core.enqueue_raw(ev.raw, recv_mono=ev.recv_mono)
                except VersionMismatchError:
                    self._close_active_from_sim(4002, "Version mismatch")
                    continue
                except ProtocolError:
                    self._close_active_from_sim(CLOSE_LIMIT_OR_MALFORMED, "Malformed message")
                    continue
                if immediate:
                    mb = self._active_mailbox
                    if mb is not None:
                        mb.push_reliable(immediate)
                if self.core.shutdown_requested:
                    time.sleep(0.06)
                    self.request_shutdown()

    def _close_active_from_sim(self, code: int, reason: str) -> None:
        conn = self._active_conn
        if conn is not None and self._loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(conn.close(code=code, reason=reason), self._loop)
            except RuntimeError:
                pass

    def _run_simulation_loop(self) -> None:
        tick_period = 1.0 / float(self.caps.tick_hz)
        pace = self.config.pace
        was_idle = True
        next_deadline = time.perf_counter()

        while not self._stop_event.is_set():
            self._drain_inbound_events()
            if self._stop_event.is_set() or self.core.shutdown_requested:
                self.request_shutdown()
                break

            has_client = self._client_connected_flag.is_set()
            if not has_client:
                if not was_idle:
                    was_idle = True
                    self.logger.log("sim_idle_paused", frame=self.core.frame)
                self._sim_wake.wait(timeout=0.05)
                self._sim_wake.clear()
                next_deadline = time.perf_counter()
                continue

            if was_idle:
                was_idle = False
                self.logger.log("sim_idle_resumed", frame=self.core.frame)
                next_deadline = time.perf_counter()

            if self.core.paused:
                # Wait for inbound test_step / test_pause / test_shutdown
                self._sim_wake.wait(timeout=0.02)
                self._sim_wake.clear()
                next_deadline = time.perf_counter()
                continue

            # Step one tick inside crash containment
            try:
                bundle = self.core.step_tick_bundle()
            except Exception as exc:
                self._handle_backend_crash("step", exc)
                # Stay alive in error state so client receives STATUS error & /healthz reports it
                while not self._stop_event.is_set():
                    self._sim_wake.wait(timeout=0.1)
                    self._sim_wake.clear()
                break

            mb = self._active_mailbox
            if mb is not None:
                mb.push_tick(bundle.reliable_frames, bundle.snapshot)

            if self.core.shutdown_requested:
                # Give sender a brief moment to flush the test_shutdown REPLY before closing
                time.sleep(0.05)
                self.request_shutdown()
                break

            if pace == "free":
                continue

            # Wall-clock pacing (§1.4): if tick overran, next starts at once (never catches up)
            now = time.perf_counter()
            next_deadline += tick_period
            if now >= next_deadline:
                next_deadline = now
            else:
                remaining = next_deadline - now
                # Sleep in short slice or wake early on stop
                if remaining > 0.0015:
                    self._stop_event.wait(timeout=remaining - 0.0008)
                while not self._stop_event.is_set() and time.perf_counter() < next_deadline:
                    pass
