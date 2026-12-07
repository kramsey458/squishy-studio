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


def test_mock_sim_face_scenarios_events_and_second_body() -> None:
    """Verify MockSim supports every buddy state, deformation mode, event emission, and second_body."""
    from mock_server import MockSim

    sim = MockSim(seed=7, test_commands=True)

    # Walk through all 11 buddy states (0..10) + tear_progress ramp + deform modes
    for st in range(11):
        reply = sim.apply_command(st + 1, {"cmd": "test_face_scenario", "state": st, "tear_progress": st * 0.1})
        assert reply["ok"] is True
        snap = sim.step_tick()
        assert snap.bodies[0].state == st
        assert abs(snap.bodies[0].tear_progress - st * 0.1) < 1e-4

    # Head deformation modes move anchors smoothly and stay finite
    rest_snap = sim.apply_command(20, {"cmd": "test_face_scenario", "clear": True})
    assert rest_snap["ok"] is True
    s_rest = sim.step_tick()
    eye_h_rest = float(abs(s_rest.anchors[3][1] - s_rest.anchors[1][1]))

    sim.apply_command(21, {"cmd": "test_face_scenario", "deform": "squash", "discontinuity": True})
    s_sq = sim.step_tick()
    eye_h_sq = float(abs(s_sq.anchors[3][1] - s_sq.anchors[1][1]))
    assert eye_h_sq < eye_h_rest * 0.72, f"Expected squash compression: {eye_h_sq} vs {eye_h_rest}"

    # Emit every event type 1..11
    for ev_t in range(1, 12):
        r = sim.apply_command(30 + ev_t, {"cmd": "test_emit_event", "type": ev_t, "magnitude": 0.5, "param": 1.2})
        assert r["ok"] is True
    s_ev = sim.step_tick()
    assert {e.type for e in s_ev.events} >= set(range(1, 12))

    # Enable second buddy -> 2 buddies in SCENE, 20 anchors, independent states
    r2 = sim.apply_command(50, {"cmd": "second_body", "on": True})
    assert r2["ok"] is True
    scene_msg = sim.scene_payload()
    assert len(scene_msg["bodies"]) == 2
    assert scene_msg["bodies"][0]["anchor_first"] == 0
    assert scene_msg["bodies"][1]["anchor_first"] == 10
    sim.apply_command(51, {"cmd": "test_face_scenario", "body": 0, "state": 4})
    sim.apply_command(52, {"cmd": "test_face_scenario", "body": 1, "state": 10})
    s2 = sim.step_tick()
    assert len(s2.bodies) == 2
    assert s2.anchors.shape == (20, 3)
    assert s2.bodies[0].state == 4
    assert s2.bodies[1].state == 10


def test_mock_sim_m2_m4_scenarios_and_all_toys() -> None:
    """Verify welded precut, seam break, sliver, head tear, vattr, unlocks, busy, and all pointer tools."""
    from mock_server import MockSim
    from protocol_ref import BTN_ACT, InputMsg

    sim = MockSim(seed=11, test_commands=True)

    # 1. Welded pre-cut Boop: duplicated seam verts welded to reps + buried tris (mat=2)
    r_pre = sim.apply_command(1, {"cmd": "test_welded_precut"})
    assert r_pre["ok"] is True
    assert r_pre["result"]["n_welded_dups"] > 5
    assert r_pre["result"]["n_buried_tris"] > 5
    assert int((sim.tri_material == 2).sum()) == r_pre["result"]["n_buried_tris"]
    # Verify weld idempotence: weld[weld[i]] == weld[i]
    assert (sim.weld[sim.weld] == sim.weld).all()
    sim.step_tick()

    # 2. Seam break via TOPO_DIFF with n_new_verts == 0, revealing interior tris (mat=1)
    r_brk = sim.apply_command(2, {"cmd": "test_seam_break"})
    assert r_brk["ok"] is True
    assert r_brk["result"]["n_new_verts"] == 0
    assert sim.topo_diff_pending is not None
    assert len(sim.topo_diff_pending.rest_pos) == 0
    assert int((sim.tri_material == 1).sum()) == r_brk["result"]["revealed_tris"]
    s_brk = sim.step_tick()
    assert any(ev.type == 2 for ev in s_brk.events)  # TEAR event

    # 3. Sliver parks piece (0xFFFF) and hides tris (mat=2) + emits SLIVER event (type 10)
    r_slv = sim.apply_command(3, {"cmd": "test_sliver", "part": "arm_l"})
    assert r_slv["ok"] is True
    assert r_slv["result"]["parked"] > 0
    assert int((sim.piece == 0xFFFF).sum()) == r_slv["result"]["parked"]
    s_slv = sim.step_tick()
    assert any(ev.type == 10 for ev in s_slv.events)

    # 4. Head tear detaches head into active piece 2; parking head sets all head verts to 0xFFFF
    r_ht = sim.apply_command(4, {"cmd": "test_head_tear"})
    assert r_ht["ok"] is True
    assert r_ht["result"]["detached_head_verts"] > 10
    sim.step_tick()
    r_ph = sim.apply_command(5, {"cmd": "test_sliver", "part": "head"})
    assert r_ph["ok"] is True
    head_idx = sim.asset["part_names"].index("head")
    assert (sim.piece[sim.part_arr == head_idx] == 0xFFFF).all()

    # 5. Heal restores intact topology and emits HEAL event (type 5)
    r_heal = sim.apply_command(6, {"cmd": "heal"})
    assert r_heal["ok"] is True
    assert int((sim.piece == 0xFFFF).sum()) == 0
    s_heal = sim.step_tick()
    assert any(ev.type == 5 for ev in s_heal.events)

    # 6. Locked-toy REPLY errors, unlock event, and out-of-range check
    assert sim.apply_command(7, {"cmd": "set_gravity", "mode": "flip"})["error"] == "locked"
    assert sim.apply_command(8, {"cmd": "set_gravity", "mode": "zero"})["error"] == "locked"
    assert sim.apply_command(9, {"cmd": "set_time_scale", "value": 0.25})["error"] == "locked"
    assert sim.apply_command(10, {"cmd": "set_toughness", "value": 2.5})["error"] == "range"
    assert sim.apply_command(11, {"cmd": "set_toughness", "value": 0.85})["ok"] is True

    r_unl = sim.apply_command(12, {"cmd": "test_unlock", "tool": 7})
    assert r_unl["ok"] is True
    s_unl = sim.step_tick()
    assert any(ev.type == 7 and ev.a == 7 for ev in s_unl.events)
    assert sim.apply_command(13, {"cmd": "set_gravity", "mode": "flip"})["ok"] is True

    # 7. VERTEX_ATTR channels (frost, soften, glue, damage)
    for ch_idx, ch_name in enumerate(("frost", "soften", "glue", "damage")):
        r_va = sim.apply_command(20 + ch_idx, {"cmd": "test_vattr_scenario", "channel": ch_name, "strength": 240})
        assert r_va["ok"] is True
        assert int(sim.vattr[:, ch_idx].max()) == 240

    # 8. Enable sandbox and exercise every pointer tool (bat, fan, vortex, rays, sticky, shockwave)
    assert sim.apply_command(30, {"cmd": "set_sandbox", "on": True})["ok"] is True
    seq = 40
    for tid in (6, 10, 11, 12, 13, 14, 16):
        seq += 1
        sim.apply_input(
            InputMsg(
                seq=seq,
                client_ms=seq * 16,
                ray_origin=(0.0, 0.42, 1.32),
                ray_dir=(0.0, -0.14, -0.99),
                cam_forward=(0.0, -0.14, -0.99),
                depth_offset=0.0,
                buttons=BTN_ACT,
                modifiers=0,
                tool=tid,
                view_frame=sim.frame,
            )
        )
        snap = sim.step_tick()
        if tid == 6:
            assert any(p.kind == 3 for p in snap.props)
        elif tid == 10:
            assert any(m.kind == 3 for m in snap.markers)
        elif tid == 11:
            assert any(m.kind == 4 for m in snap.markers)
        elif tid in (12, 13):
            assert any(m.kind == 5 for m in snap.markers)
        seq += 1
        sim.apply_input(
            InputMsg(
                seq=seq,
                client_ms=seq * 16,
                ray_origin=(0.0, 0.42, 1.32),
                ray_dir=(0.0, -0.14, -0.99),
                cam_forward=(0.0, -0.14, -0.99),
                depth_offset=0.0,
                buttons=0,
                modifiers=0,
                tool=tid,
                view_frame=sim.frame,
            )
        )
        sim.step_tick()

    assert sim.apply_command(100, {"cmd": "clear_tools"})["ok"] is True
    assert len(sim.emitters) == 0 and len(sim.sticky_surfaces) == 0

    # 9. STATUS busy simulation returns error="busy" for normal commands while busy
    assert sim.apply_command(101, {"cmd": "test_busy", "ms": 300})["ok"] is True
    assert sim.apply_command(102, {"cmd": "set_preset", "preset": 2})["error"] == "busy"
    sim.busy_until = 0.0


def test_mock_feel_reel_moments() -> None:
    from mock_server import MockSim

    sim = MockSim(seed=7, test_commands=True)
    # Invalid moment rejected with range error
    assert sim.apply_command(1, {"cmd": "test_feel_reel", "moment": "nope"})["error"] == "range"

    impulses: dict[str, float] = {}
    seq = 10
    for moment in ("light_tap", "drop_slam", "hard_slam", "wall_hit", "prop_hit"):
        seq += 1
        r = sim.apply_command(seq, {"cmd": "test_feel_reel", "moment": moment})
        assert r["ok"] is True
        imp_tick = int(r["result"]["impact_tick"])
        events_at_impact = []
        for t in range(imp_tick + 12):
            snap = sim.step_tick()
            # Every vertex stays inside the room (no penetration)
            assert float(snap.pos[:, 1].min()) >= -1e-4
            assert float(snap.pos[:, 0].max()) <= 1.2005
            assert float(snap.pos[:, 0].min()) >= -1.2005
            if t == imp_tick:
                events_at_impact = list(snap.events)
        impact_evs = [e for e in events_at_impact if e.type == 1]
        assert len(impact_evs) == 1, f"{moment} must emit an impact event at tick {imp_tick}"
        ev = impact_evs[0]
        # Unit normal check
        n_len = (ev.vec[0] ** 2 + ev.vec[1] ** 2 + ev.vec[2] ** 2) ** 0.5
        assert abs(n_len - 1.0) < 1e-3
        assert ev.magnitude > 0.1
        assert ev.param > 0.5
        impulses[moment] = ev.magnitude
        if moment == "prop_hit":
            assert any(e.type == 11 for e in events_at_impact), "prop_hit must also emit prop_impact"

    # Realistic impulse ordering: light_tap < prop_hit < drop_slam < wall_hit < hard_slam
    assert impulses["light_tap"] < impulses["prop_hit"] < impulses["drop_slam"] < impulses["wall_hit"] < impulses["hard_slam"]



