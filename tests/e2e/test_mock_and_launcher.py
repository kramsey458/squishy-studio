"""Contract tests for mock_server.py (§1.1, §1.6, §5) and launcher/SquishyStudio.bat."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import aiohttp
import pytest

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

from protocol_ref import (
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_REPLACED,
    CLOSE_VERSION,
    MSG_HELLO,
    MSG_SNAPSHOT,
    pack_header,
    unpack_header,
)


def _start_mock(port: int = 0) -> tuple[subprocess.Popen[str], int]:
    proc = subprocess.Popen(
        [
            sys.executable,
            str(E2E_DIR / "mock_server.py"),
            "--port",
            str(port),
            "--loading-ms",
            "0",
            "--no-pid-file",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    actual_port = port
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        assert proc.poll() is None, f"mock exited: {proc.stdout.read() if proc.stdout else ''}"
        line = proc.stdout.readline() if proc.stdout else ""
        if "MOCK_SERVER_READY" in line:
            marker = "http://127.0.0.1:"
            actual_port = int(line.split(marker, 1)[1].split("/", 1)[0])
            break
    assert actual_port > 0
    return proc, actual_port


def test_mock_server_security_and_close_codes() -> None:
    proc, port = _start_mock(0)
    try:
        async def run_checks() -> None:
            base = f"http://127.0.0.1:{port}"
            async with aiohttp.ClientSession() as sess:
                # 1. Bad Host -> 403
                async with sess.get(f"{base}/healthz", headers={"Host": "evil.example:80"}) as r:
                    assert r.status == 403

                # 2. Valid Host -> 200 JSON + no-cache
                async with sess.get(f"{base}/healthz") as r:
                    assert r.status == 200
                    body = await r.json()
                    assert body["protocol"] == 1
                    assert body["port"] == port

                # 3. Static file Cache-Control: no-cache + traversal blocked
                async with sess.get(f"{base}/index.html") as r:
                    assert r.status == 200
                    assert r.headers.get("Cache-Control") == "no-cache"
                async with sess.get(f"{base}/../LICENSE") as r:
                    assert r.status in (403, 404)

                # 4. Origin: null refused with 403; missing Origin refused without --allow-no-origin
                with pytest.raises(aiohttp.WSServerHandshakeError) as e_null:
                    await sess.ws_connect(f"{base}/ws", headers={"Origin": "null"})
                assert e_null.value.status == 403

                with pytest.raises(aiohttp.WSServerHandshakeError) as e_missing:
                    await sess.ws_connect(f"{base}/ws")
                assert e_missing.value.status == 403

                # 5. Valid Origin connects, receives HELLO and SNAPSHOT; 2nd client replaces 1st (4001)
                valid_hdr = {"Origin": base}
                ws1 = await sess.ws_connect(f"{base}/ws", headers=valid_hdr)
                m0 = await ws1.receive_bytes(timeout=3)
                assert unpack_header(m0)[1] == MSG_HELLO

                # Receive until first SNAPSHOT
                got_snap = False
                for _ in range(10):
                    raw = await ws1.receive_bytes(timeout=3)
                    if unpack_header(raw)[1] == MSG_SNAPSHOT:
                        got_snap = True
                        break
                assert got_snap

                # Connect second client -> ws1 closed with 4001
                ws2 = await sess.ws_connect(f"{base}/ws", headers=valid_hdr)
                close_code_1 = None
                for _ in range(10):
                    msg = await ws1.receive(timeout=3)
                    if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        close_code_1 = ws1.close_code
                        break
                assert close_code_1 == CLOSE_REPLACED

                # 6. Wrong version byte -> 4002
                await ws2.send_bytes(pack_header(0x82, 0, version=2) + b"\x00\x00\x00\x00{}")
                close_code_2 = None
                for _ in range(10):
                    msg = await ws2.receive(timeout=3)
                    if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        close_code_2 = ws2.close_code
                        break
                assert close_code_2 == CLOSE_VERSION

                # 7. Malformed short INPUT -> 4004
                ws3 = await sess.ws_connect(f"{base}/ws", headers=valid_hdr)
                await ws3.send_bytes(pack_header(0x81, 0, version=1) + b"\x00" * 10)
                close_code_3 = None
                for _ in range(10):
                    msg = await ws3.receive(timeout=3)
                    if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        close_code_3 = ws3.close_code
                        break
                assert close_code_3 == CLOSE_LIMIT_OR_MALFORMED

        asyncio.run(run_checks())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_launcher_auto_restarts_dead_server() -> None:
    """Verify SquishyStudio.bat starts the server, restarts it if killed, and exits cleanly."""
    runs_dir = REPO_ROOT / "runs"
    server_json = runs_dir / "server.json"
    launcher_log = runs_dir / "launcher.log"
    launcher_log.unlink(missing_ok=True)
    server_json.unlink(missing_ok=True)

    env = os.environ.copy()
    env["SQUISHY_SERVER_CMD"] = f"{sys.executable} tests\\e2e\\mock_server.py --loading-ms 200"
    env["SQUISHY_NO_BROWSER"] = "1"
    env["SQUISHY_HEADLESS_LAUNCHER"] = "1"
    env["SQUISHY_LAUNCHER_SYNC"] = "1"
    env["SQUISHY_LAUNCHER_TEST_SECONDS"] = "7"

    proc = subprocess.Popen(
        ["cmd.exe", "/c", str(REPO_ROOT / "launcher" / "SquishyStudio.bat")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # Wait for first server PID in runs/server.json
        pid1 = 0
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if server_json.exists():
                try:
                    info = json.loads(server_json.read_text(encoding="utf-8"))
                    pid1 = int(info.get("pid", 0))
                    if pid1 > 0:
                        break
                except Exception:
                    pass
            time.sleep(0.15)
        assert pid1 > 0, "Launcher did not start server and produce runs/server.json"

        # Kill the server process to simulate a crash
        subprocess.run(
            ["taskkill.exe", "/PID", str(pid1), "/T", "/F"],
            capture_output=True,
            check=False,
        )

        # Wait for launcher to spawn a DIFFERENT server PID
        pid2 = 0
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if server_json.exists():
                try:
                    info = json.loads(server_json.read_text(encoding="utf-8"))
                    cand = int(info.get("pid", 0))
                    if cand > 0 and cand != pid1:
                        pid2 = cand
                        break
                except Exception:
                    pass
            time.sleep(0.15)
        assert pid2 > 0 and pid2 != pid1, f"Launcher did not restart dead server (pid1={pid1}, pid2={pid2})"

        rc = proc.wait(timeout=10)
        assert rc == 0, f"Launcher exited with {rc}"
        log_text = launcher_log.read_text(encoding="utf-8")
        assert "Server exited unexpectedly" in log_text
        assert log_text.count("Server ready on 127.0.0.1:") >= 1
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
        server_json.unlink(missing_ok=True)
