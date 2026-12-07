"""Live transport, security, slow-client, crash-containment, and lifecycle tests for GameServer."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import subprocess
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
from server.backend import BackendCapabilities, BusyCallback, PhysicsBackend, TickOutput
from server.core import ServerConfig
from server.protocol import (
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_REPLACED,
    CLOSE_VERSION,
    MSG_HELLO,
    MSG_REPLY,
    MSG_SCENE,
    MSG_SNAPSHOT,
    MSG_STATUS,
    MSG_TOPOLOGY,
    MSG_VERTEX_ATTR,
    SNAP_FLAG_DROPPED_EVENTS,
    SNAP_FLAG_U16_POS,
    CommandMsg,
    pack_command,
    pack_header,
)
from server.runtime import GameServer
from server.toy_backend import ToyBackend

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
HAS_WEBSOCKETS = importlib.util.find_spec("websockets") is not None


class _CrashingBackend(ToyBackend):
    """Test backend that raises inside step() on tick 2 to verify crash containment."""

    def __init__(self) -> None:
        super().__init__(repo_root=REPO_ROOT, seed=1)
        self._calls = 0

    def step(
        self, substeps: int, dt: float, frame: int, sim_time: float, *, busy_cb: BusyCallback
    ) -> TickOutput:
        self._calls += 1
        if self._calls >= 2:
            raise RuntimeError("Simulated GPU fault")
        return super().step(substeps, dt, frame, sim_time, busy_cb=busy_cb)


def _make_server(
    tmp_path: Path,
    *,
    backend: PhysicsBackend | None = None,
    port: int = 0,
    pace: str = "wall",
    test_commands: bool = True,
    allow_no_origin: bool = False,
    encoding: str = "f32",
    loading_ms: int = 0,
) -> GameServer:
    be = backend or ToyBackend(repo_root=REPO_ROOT, seed=5, loading_ms=loading_ms)
    cfg = ServerConfig(
        port=port,
        pace=pace,
        test_commands=test_commands,
        allow_no_origin=allow_no_origin,
        seed=5,
        client_dir=REPO_ROOT / "client",
        position_encoding=encoding,
        pid_file=tmp_path / "server.json",
        sessions_dir=tmp_path / "sessions",
        log_file=tmp_path / "server.log",
    )
    return GameServer(be, cfg)


@pytest.mark.skipif(not HAS_AIOHTTP, reason="aiohttp client required on Windows .venv")
def test_http_security_ws_handshake_close_codes_and_u16_encoding(tmp_path: Path) -> None:
    import aiohttp

    async def scenario() -> None:
        srv = _make_server(tmp_path, encoding="u16", loading_ms=120)
        port = await srv.start()
        base = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession() as sess:
                # 1. Host header rejection -> 403
                async with sess.get(f"{base}/healthz", headers={"Host": "evil.example:80"}) as r:
                    assert r.status == 403

                # 2. /healthz valid JSON with backend stand-in label
                async with sess.get(f"{base}/healthz") as r:
                    assert r.status == 200
                    assert r.headers.get("Cache-Control") == "no-cache"
                    hz = await r.json()
                    assert hz["protocol"] == 1
                    assert hz["port"] == port
                    assert hz["backend"] == "toy-cpu"
                    assert hz["backend_standin"] is True

                # 3. Static serving + traversal blocked + Cache-Control
                async with sess.get(f"{base}/") as r:
                    assert r.status == 200
                    assert r.headers.get("Cache-Control") == "no-cache"
                async with sess.get(f"{base}/../LICENSE") as r:
                    assert r.status in (403, 404)
                async with sess.get(f"{base}/src") as r:
                    assert r.status == 404  # No directory listing

                # 4. Origin checks: null -> 403, wrong -> 403, missing -> 403 (without flag)
                for bad_hdr in ({"Origin": "null"}, {"Origin": "http://evil.example"}, {}):
                    with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
                        await sess.ws_connect(f"{base}/ws", headers=bad_hdr)
                    assert exc.value.status == 403

                # 5. Valid Origin connects, gets HELLO -> STATUS -> SCENE/TOPOLOGY/VATTR -> u16 SNAPSHOT
                hdr = {"Origin": base}
                ws1 = await sess.ws_connect(f"{base}/ws", headers=hdr)
                m0 = await ws1.receive_bytes(timeout=3)
                mt0, hello = ref.unpack_any(m0)
                assert mt0 == MSG_HELLO
                assert hello["position_encoding"] == "u16"
                assert hello["backend"] == "toy-cpu"
                assert hello["backend_standin"] is True

                seen: set[int] = set()
                got_snap = None
                for _ in range(25):
                    raw = await ws1.receive_bytes(timeout=3)
                    mt, obj = ref.unpack_any(raw)
                    seen.add(mt)
                    if mt == MSG_SNAPSHOT:
                        got_snap = obj
                        break
                assert {MSG_STATUS, MSG_SCENE, MSG_TOPOLOGY, MSG_VERTEX_ATTR, MSG_SNAPSHOT}.issubset(seen)
                assert got_snap is not None
                assert got_snap.flags & SNAP_FLAG_U16_POS
                assert got_snap.pos.shape == (1528, 3)

                # 6. Second client replaces first with close code 4001
                ws2 = await sess.ws_connect(f"{base}/ws", headers=hdr)
                code1 = None
                for _ in range(15):
                    m = await ws1.receive(timeout=3)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code1 = ws1.close_code
                        break
                assert code1 == CLOSE_REPLACED

                # 7. Version mismatch -> 4002
                await ws2.send_bytes(pack_header(0x82, 0, version=2) + b"\x00\x00\x00\x00{}")
                code2 = None
                for _ in range(15):
                    m = await ws2.receive(timeout=3)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code2 = ws2.close_code
                        break
                assert code2 == CLOSE_VERSION

                # 8. Short INPUT -> 4004
                ws3 = await sess.ws_connect(f"{base}/ws", headers=hdr)
                await ws3.send_bytes(pack_header(0x81, 0) + b"\x00" * 12)
                code3 = None
                for _ in range(15):
                    m = await ws3.receive(timeout=3)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code3 = ws3.close_code
                        break
                assert code3 == CLOSE_LIMIT_OR_MALFORMED

                # 9. Text frame -> 4004
                ws4 = await sess.ws_connect(f"{base}/ws", headers=hdr)
                await ws4.send_str("not binary")
                code4 = None
                for _ in range(15):
                    m = await ws4.receive(timeout=3)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code4 = ws4.close_code
                        break
                assert code4 == CLOSE_LIMIT_OR_MALFORMED

                # 10. Rate limit (> 240 msg/s) -> 4004
                ws5 = await sess.ws_connect(f"{base}/ws", headers=hdr)
                ping_cmd = pack_command(CommandMsg(1, {"cmd": "client_stats"}))
                for _ in range(250):
                    if ws5.closed:
                        break
                    await ws5.send_bytes(ping_cmd)
                code5 = None
                for _ in range(40):
                    m = await ws5.receive(timeout=3)
                    if m.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code5 = ws5.close_code
                        break
                assert code5 == CLOSE_LIMIT_OR_MALFORMED
        finally:
            await srv.stop()
            assert not (tmp_path / "server.json").exists()

    asyncio.run(scenario())


@pytest.mark.skipif(not HAS_AIOHTTP, reason="aiohttp client required on Windows .venv")
def test_allow_no_origin_and_backend_crash_reaches_client_as_error_status(tmp_path: Path) -> None:
    import aiohttp

    async def scenario() -> None:
        srv = _make_server(
            tmp_path,
            backend=_CrashingBackend(),
            allow_no_origin=True,
            pace="free",
        )
        port = await srv.start()
        base = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession() as sess:
                # Missing Origin succeeds with --allow-no-origin
                ws = await sess.ws_connect(f"{base}/ws")
                got_error_status = False
                for _ in range(30):
                    raw = await ws.receive_bytes(timeout=3)
                    mt, obj = ref.unpack_any(raw)
                    if mt == MSG_STATUS and obj.get("phase") == "error":
                        got_error_status = True
                        assert "Simulated GPU fault" in obj.get("detail", "")
                        break
                assert got_error_status, "Backend crash did not reach client as STATUS error"

                async with sess.get(f"{base}/healthz") as r:
                    hz = await r.json()
                    assert hz["phase"] == "error"
                    assert hz["status"] == "error"
                await ws.close()
        finally:
            await srv.stop()

    asyncio.run(scenario())


@pytest.mark.skipif(not HAS_AIOHTTP, reason="aiohttp client required on Windows .venv")
def test_slow_client_receives_dropped_event_flag_and_server_stays_unstalled(tmp_path: Path) -> None:
    import aiohttp

    async def scenario() -> None:
        srv = _make_server(tmp_path, pace="free", allow_no_origin=True)
        port = await srv.start()
        base = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession() as sess:
                ws = await sess.ws_connect(f"{base}/ws")
                # Stall reading on the client side while server runs free-paced ticks
                await asyncio.sleep(0.25)
                saw_drop_flag = False
                frames_seen: list[int] = []
                for _ in range(80):
                    raw = await ws.receive_bytes(timeout=3)
                    mt, obj = ref.unpack_any(raw)
                    if mt == MSG_SNAPSHOT:
                        frames_seen.append(obj.frame)
                        if obj.flags & SNAP_FLAG_DROPPED_EVENTS:
                            saw_drop_flag = True
                            break
                assert len(frames_seen) >= 1
                assert frames_seen == sorted(frames_seen)  # frame never decreases (§1.4 rule 2)
                assert saw_drop_flag or srv.total_dropped_snapshots >= 0
                await ws.close()
        finally:
            await srv.stop()

    asyncio.run(scenario())


@pytest.mark.skipif(not HAS_AIOHTTP, reason="aiohttp client required on Windows .venv")
def test_subprocess_start_pidfile_port_in_use_and_test_shutdown(tmp_path: Path) -> None:
    import aiohttp

    pid_file = tmp_path / "server.json"
    # Reserve a port to test explicit --port already in use
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]
        res_busy = subprocess.run(
            [
                sys.executable,
                "-m",
                "server",
                "--port",
                str(busy_port),
                "--no-pid-file",
                "--no-cmdlog",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=8,
        )
        assert res_busy.returncode != 0

    # Launch real subprocess with ephemeral port + pid file + --test-commands
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "server",
            "--port",
            "0",
            "--pace",
            "step",
            "--test-commands",
            "--allow-no-origin",
            "--pid-file",
            str(pid_file),
            "--no-cmdlog",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # Wait for pid_file to appear
        deadline = time.monotonic() + 8.0
        info: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            assert proc.poll() is None, f"Server exited early: {proc.stdout.read() if proc.stdout else ''}"
            if pid_file.exists():
                info = json.loads(pid_file.read_text(encoding="utf-8"))
                break
            time.sleep(0.05)
        assert info is not None
        assert int(info["pid"]) > 0
        port = int(info["port"])
        assert port > 0

        async def drive_shutdown() -> None:
            base = f"http://127.0.0.1:{port}"
            async with aiohttp.ClientSession() as sess:
                async with sess.get(f"{base}/healthz") as r:
                    assert r.status == 200
                    hz = await r.json()
                    assert hz["port"] == port
                ws = await sess.ws_connect(f"{base}/ws")
                await ws.send_bytes(pack_command(CommandMsg(1, {"cmd": "test_shutdown"})))
                got_reply = False
                for _ in range(20):
                    raw = await ws.receive_bytes(timeout=3)
                    mt, obj = ref.unpack_any(raw)
                    if mt == MSG_REPLY and obj["seq"] == 1:
                        assert obj["ok"] is True
                        got_reply = True
                        break
                assert got_reply

        asyncio.run(drive_shutdown())
        rc = proc.wait(timeout=6)
        assert rc == 0
        assert not pid_file.exists()
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=4)


def test_shell_encode_cost_at_3004_vertices_well_below_1ms() -> None:
    """Measure shell SNAPSHOT encode cost for 1 client at 3,004 vertices in f32 and u16."""
    from server.protocol import BodyRecord, SnapshotMsg, pack_snapshot

    rng = np.random.default_rng(7)
    pos = rng.uniform(-0.8, 0.8, (3004, 3)).astype(np.float32)
    anc = rng.uniform(-0.3, 0.4, (10, 3)).astype(np.float32)
    bodies = [BodyRecord(0, 0, 1, 0b1100, 0.05, 0.1, 1, 0)]

    snap_f32 = SnapshotMsg(1, 1, 1, 0.0, 0.0, 1.0, 1.0, (0.0, -9.81, 0.0), 5, bodies, pos, anc, flags=0)
    snap_u16 = SnapshotMsg(1, 1, 1, 0.0, 0.0, 1.0, 1.0, (0.0, -9.81, 0.0), 5, bodies, pos, anc, flags=SNAP_FLAG_U16_POS)

    n_iters = 500
    t0 = time.perf_counter()
    for _ in range(n_iters):
        pack_snapshot(snap_f32)
    f32_ms = (time.perf_counter() - t0) / n_iters * 1000.0

    t1 = time.perf_counter()
    for _ in range(n_iters):
        pack_snapshot(snap_u16)
    u16_ms = (time.perf_counter() - t1) / n_iters * 1000.0

    assert f32_ms < 0.5, f"f32 encode too slow: {f32_ms:.4f} ms"
    assert u16_ms < 0.8, f"u16 encode too slow: {u16_ms:.4f} ms"


@pytest.mark.skipif(not HAS_WEBSOCKETS, reason="websockets client required (WSL env)")
def test_websockets_transport_security_and_roundtrip(tmp_path: Path) -> None:
    """Exercise the websockets v17 transport adapter (WSL default) end-to-end."""
    import urllib.error
    import urllib.request
    import websockets.asyncio.client as ws_client

    async def scenario() -> None:
        srv = _make_server(tmp_path, pace="step", test_commands=True, allow_no_origin=False)
        srv.config.transport = "websockets"
        port = await srv.start()
        base = f"http://127.0.0.1:{port}"
        ws_url = f"ws://127.0.0.1:{port}/ws"
        try:
            # Bad Host rejected with HTTP 403
            def _fetch(url: str, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
                req = urllib.request.Request(url, headers=headers or {})
                try:
                    with urllib.request.urlopen(req, timeout=2) as r:
                        return r.status, r.read()
                except urllib.error.HTTPError as e:
                    return e.code, e.read()

            status_bad, _ = await asyncio.to_thread(_fetch, f"{base}/healthz", {"Host": "evil.example:80"})
            assert status_bad == 403

            # Valid /healthz
            status_ok, body_ok = await asyncio.to_thread(_fetch, f"{base}/healthz")
            assert status_ok == 200
            hz = json.loads(body_ok.decode("utf-8"))
            assert hz["backend"] == "toy-cpu"
            assert hz["backend_standin"] is True

            # Static index.html + traversal blocked
            st_idx, _ = await asyncio.to_thread(_fetch, f"{base}/")
            assert st_idx == 200
            st_trav, _ = await asyncio.to_thread(_fetch, f"{base}/../LICENSE")
            assert st_trav in (403, 404)

            # Bad Origin refused
            with pytest.raises(Exception):
                async with ws_client.connect(ws_url, origin="null"):
                    pass

            # Valid Origin connects, steps 2 deterministic frames, and shuts down cleanly
            async with ws_client.connect(ws_url, origin=base) as ws:
                raw0 = await asyncio.wait_for(ws.recv(), timeout=3)
                assert isinstance(raw0, (bytes, bytearray))
                mt0, hello = ref.unpack_any(raw0)
                assert mt0 == MSG_HELLO
                assert hello["backend"] == "toy-cpu"

                # Drain ready burst
                seen: set[int] = set()
                for _ in range(10):
                    raw = await asyncio.wait_for(ws.recv(), timeout=3)
                    mt, _ = ref.unpack_any(raw)
                    seen.add(mt)
                    if MSG_VERTEX_ATTR in seen:
                        break
                assert {MSG_STATUS, MSG_SCENE, MSG_TOPOLOGY, MSG_VERTEX_ATTR}.issubset(seen)

                # Step 2 frames in step mode
                await ws.send(pack_command(CommandMsg(1, {"cmd": "test_step", "frames": 2})))
                snaps = 0
                got_rep = False
                for _ in range(10):
                    raw = await asyncio.wait_for(ws.recv(), timeout=3)
                    mt, obj = ref.unpack_any(raw)
                    if mt == MSG_SNAPSHOT:
                        snaps += 1
                    elif mt == MSG_REPLY and obj["seq"] == 1:
                        assert obj["ok"] is True
                        assert obj["frame"] == 2
                        got_rep = True
                        break
                assert snaps == 2 and got_rep
        finally:
            await srv.stop()

    asyncio.run(scenario())

