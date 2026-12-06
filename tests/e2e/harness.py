"""Playwright E2E browser harness for Squishy Studio (§10 tool 5).

Two modes:
- Gate mode (default): real GPU via ANGLE/D3D11. Reads WEBGL_debug_renderer_info
  first and exits with code 2 (INVALID, not failed) if the renderer is not an
  NVIDIA GPU. Checks E2E latency and frame-time gates.
- Smoke mode (--smoke): software-rendered headless Chromium (SwiftShader).
  Explicitly labelled as NOT valid for any gate. Verifies end-to-end protocol,
  interactions, zero console errors, and captures filmstrips for visual inspection.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
OUT_DIR = E2E_DIR / "out"
BENCH_FLAG = REPO_ROOT / "runs" / "BENCH_ACTIVE"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_INVALID = 2


def check_bench_active() -> None:
    if not BENCH_FLAG.exists():
        return
    age = time.time() - BENCH_FLAG.stat().st_mtime
    if age < 300.0:
        raise RuntimeError(
            f"runs/BENCH_ACTIVE is fresh ({age:.0f}s old). Refusing to launch browser during benchmark."
        )


def wait_for_healthz(port: int, timeout_s: float = 15.0) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}/healthz"
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
        time.sleep(0.1)
    raise RuntimeError(f"Server did not become healthy at {url}: {last_err}")


def make_contact_sheet(
    items: list[tuple[str, Path]],
    dest: Path,
    cols: int = 2,
    tile_w: int = 640,
    tile_h: int = 360,
) -> None:
    if not items:
        return
    rows = (len(items) + cols - 1) // cols
    pad = 12
    label_h = 26
    sheet_w = cols * (tile_w + pad) + pad
    sheet_h = rows * (tile_h + label_h + pad) + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 30, 42))
    draw = ImageDraw.Draw(sheet)

    for idx, (label, path) in enumerate(items):
        r = idx // cols
        c = idx % cols
        x = pad + c * (tile_w + pad)
        y = pad + r * (tile_h + label_h + pad)
        with Image.open(path) as im:
            resized = im.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            sheet.paste(resized, (x, y + label_h))
        draw.rectangle([x, y, x + tile_w, y + label_h], fill=(38, 47, 66))
        draw.text((x + 8, y + 6), label, fill=(241, 245, 249))

    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest)


def start_mock_server(port: int, position_encoding: str) -> tuple[subprocess.Popen[str], int]:
    py = sys.executable
    cmd = [
        py,
        str(E2E_DIR / "mock_server.py"),
        "--port",
        str(port),
        "--test-commands",
        "--loading-ms",
        "250",
        "--position-encoding",
        position_encoding,
        "--no-pid-file",
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    actual_port = port
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"mock_server exited early ({proc.returncode}): {out}")
        line = proc.stdout.readline() if proc.stdout else ""
        if "MOCK_SERVER_READY" in line:
            # Parse http://127.0.0.1:<port>/
            marker = "http://127.0.0.1:"
            i = line.find(marker)
            if i >= 0:
                rest = line[i + len(marker) :]
                actual_port = int(rest.split("/", 1)[0])
            break
    wait_for_healthz(actual_port)
    return proc, actual_port


def run_harness(args: argparse.Namespace) -> int:
    check_bench_active()

    browsers_dir = REPO_ROOT / ".cache" / "ms-playwright"
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers_dir)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    frames_dir = OUT_DIR / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    server_proc: subprocess.Popen[str] | None = None
    url = args.url
    if not url:
        server_proc, port = start_mock_server(args.port, args.position_encoding)
        url = f"http://127.0.0.1:{port}/"

    mode_label = "smoke (software-rendered, NOT valid for gate)" if args.smoke else "gate (NVIDIA GPU required)"
    console_errors: list[str] = []
    page_errors: list[str] = []
    checks: dict[str, bool] = {}
    angle_frames: list[tuple[str, Path]] = []
    session_frames: list[tuple[str, Path]] = []
    tear_ui_frames: list[tuple[str, Path]] = []
    expression_frames: list[tuple[str, Path]] = []
    deform_frames: list[tuple[str, Path]] = []
    audio_offline_report: dict[str, Any] = {}

    try:
        with sync_playwright() as p:
            if args.smoke:
                launch_args = [
                    "--use-gl=angle",
                    "--use-angle=swiftshader",
                    "--enable-unsafe-swiftshader",
                    "--ignore-gpu-blocklist",
                    "--disable-gpu-sandbox",
                ]
                headless = True
            else:
                launch_args = [
                    "--use-gl=angle",
                    "--use-angle=d3d11",
                    "--ignore-gpu-blocklist",
                ]
                headless = not args.headed

            browser = p.chromium.launch(headless=headless, args=launch_args)
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_function("() => Boolean(window.__squishy)", timeout=15000)

            renderer_info = page.evaluate("() => window.__squishy.renderer")
            renderer_str = str(renderer_info.get("renderer", ""))
            print(f"[harness] Mode: {mode_label}")
            print(f"[harness] WebGL renderer: {renderer_str}")

            # §10 tool 5: Gate mode must run on NVIDIA GPU; else INVALID (exit 2), not failed.
            if not args.smoke and "nvidia" not in renderer_str.lower():
                report = {
                    "status": "invalid",
                    "valid_for_gate": False,
                    "reason": f"Non-NVIDIA WebGL renderer in gate mode: {renderer_str}",
                    "renderer": renderer_info,
                }
                (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(f"[harness] INVALID RUN (not failed): {report['reason']}")
                browser.close()
                return EXIT_INVALID

            # Wait for server ready + at least 5 snapshots rendered
            page.wait_for_function(
                "() => window.__squishy.connectionState === 'ready' && window.__squishy.getMetrics().snapshotsReceived >= 5",
                timeout=20000,
            )
            time.sleep(0.35)

            def snap_frame(name: str, bucket: list[tuple[str, Path]], label: str) -> Path:
                p_out = frames_dir / f"{name}.png"
                page.screenshot(path=str(p_out))
                bucket.append((label, p_out))
                return p_out

            # 0. Verify autoplay hint is visible before any user gesture (§M4)
            audio_before = page.evaluate("() => window.__squishy.getAudioStatus()")
            hint_visible_before = page.is_visible("#audio-unlock-hint")
            checks["audio_autoplay_locked_before_gesture"] = (
                (not audio_before["unlocked"]) and hint_visible_before
            )

            # 1. Fixed camera angles filmstrip (UI hidden for clean framing)
            page.evaluate("() => window.__squishy.setUiVisible(false)")
            for cam in ("front", "three_quarter", "side", "top"):
                page.evaluate("(c) => window.__squishy.setCameraPreset(c)", cam)
                time.sleep(0.15)
                snap_frame(f"cam_{cam}", angle_frames, f"Camera: {cam}")

            # Consecutive frames check (flicker inspection)
            page.evaluate("() => window.__squishy.setCameraPreset('front')")
            time.sleep(0.12)
            p_c0 = snap_frame("consec_0", tear_ui_frames, "Consecutive frame t0 (front)")
            time.sleep(0.05)
            p_c1 = snap_frame("consec_1", tear_ui_frames, "Consecutive frame t1 (front)")
            _ = (p_c0, p_c1)

            # Restore UI & default camera for interactive scripted session
            page.evaluate("() => { window.__squishy.setUiVisible(true); window.__squishy.setCameraPreset('default'); }")
            time.sleep(0.15)
            snap_frame("01_standing_ui", session_frames, "1. Standing idle + UI")

            # Locate Boop on screen via test hook, then drive REAL mouse events
            bounds = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
            assert bounds is not None, "Boop screen bounds unavailable"
            torso = bounds["parts"].get("torso", {"x": bounds["cx"], "y": bounds["cy"]})
            head = bounds["parts"].get("head", {"x": bounds["cx"], "y": bounds["minY"] + 40})
            arm_l = bounds["parts"].get("arm_l", {"x": bounds["maxX"] - 20, "y": bounds["cy"]})

            # 2. Grab, drag, and throw with real mouse events
            page.mouse.move(torso["x"], torso["y"])
            page.mouse.down(button="left")
            time.sleep(0.12)
            for step in range(1, 7):
                nx = torso["x"] + step * 28
                ny = torso["y"] - step * 16
                page.mouse.move(nx, ny)
                time.sleep(0.04)
            m_grab = page.evaluate("() => window.__squishy.getMetrics()")
            checks["grab_marker_active"] = m_grab["markersCount"] >= 1
            snap_frame("02_grab_drag", session_frames, "2. Grab + drag")
            # Throw release
            page.mouse.move(torso["x"] + 210, torso["y"] - 115)
            page.mouse.up(button="left")
            time.sleep(0.2)
            snap_frame("03_after_throw", session_frames, "3. After throw")

            # Reset before pin test so coordinates are known
            page.click("#btn-reset")
            time.sleep(0.25)
            bounds = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
            head = bounds["parts"].get("head", {"x": bounds["cx"], "y": bounds["minY"] + 40})
            arm_l = bounds["parts"].get("arm_l", {"x": bounds["maxX"] - 20, "y": bounds["cy"]})

            # 3. Pin tool (click UI button, then click Boop's head)
            page.click("button[data-tool-name='pin']")
            time.sleep(0.08)
            page.mouse.click(head["x"], head["y"])
            time.sleep(0.2)
            m_pin = page.evaluate("() => window.__squishy.getMetrics()")
            checks["pin_placed"] = m_pin["markersCount"] >= 1
            snap_frame("04_pin_placed", session_frames, "4. Pin placed")

            # 4. Shift-anchor grab & release
            page.click("button[data-tool-name='grab']")
            time.sleep(0.08)
            page.mouse.move(arm_l["x"], arm_l["y"])
            page.keyboard.down("Shift")
            page.mouse.down(button="left")
            time.sleep(0.1)
            page.mouse.move(arm_l["x"] + 90, arm_l["y"] - 40, steps=5)
            time.sleep(0.1)
            page.mouse.up(button="left")
            page.keyboard.up("Shift")
            time.sleep(0.2)
            m_anc = page.evaluate("() => window.__squishy.getMetrics()")
            checks["shift_anchor_placed"] = m_anc["markersCount"] >= 2
            snap_frame("05_shift_anchor", session_frames, "5. Shift-anchor + pin")

            # 5. Preset change (Jelly -> Rubber -> Dough -> Gummy)
            preset_ids_seen = []
            for pid in (0, 2, 3, 1):
                page.click(f"button[data-preset-id='{pid}']")
                time.sleep(0.18)
                mb = page.evaluate("() => window.__squishy.getMetrics().bodies")
                if mb:
                    preset_ids_seen.append(mb[0]["preset"])
                if pid == 0:
                    snap_frame("06_preset_jelly", session_frames, "6. Preset: Jelly")
            checks["presets_switched"] = preset_ids_seen == [0, 2, 3, 1]

            # 6. Fake tear + interior material check (via test_fake_tear + tear closeup camera)
            page.click("#btn-reset")
            time.sleep(0.2)
            tear_reply = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_fake_tear'})")
            time.sleep(0.3)
            m_tear = page.evaluate("() => window.__squishy.getMetrics()")
            checks["fake_tear_interior_tris"] = bool(tear_reply.get("ok")) and m_tear["nInteriorTris"] > 0
            page.evaluate("() => window.__squishy.setCameraPreset('tear')")
            time.sleep(0.18)
            snap_frame("07_fake_tear", tear_ui_frames, "Fake tear closeup (interior material)")

            # 7. Fake props + fake rollback + Debug HUD
            page.evaluate("() => window.__squishy.setCameraPreset('default')")
            page.evaluate(
                "() => window.__squishy.sendCommand({cmd: 'test_spawn', kind: 0, pos: [-0.36, 0.35, 0.05], vel: [0.3, 0.0, 0.0]})"
            )
            page.evaluate(
                "() => window.__squishy.sendCommand({cmd: 'test_spawn', kind: 1, pos: [0.42, 0.25, -0.05], vel: [-0.2, 0.0, 0.0]})"
            )
            rb_reply = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_rollback', cause: 1})")
            page.click("#btn-debug")
            time.sleep(0.35)
            m_prop = page.evaluate("() => window.__squishy.getMetrics()")
            checks["props_and_rollback"] = bool(rb_reply.get("ok")) and m_prop["propsCount"] >= 2
            snap_frame("08_props_debug_hud", tear_ui_frames, "Props + Debug HUD legible")

            # 8. Reset clears tear, props, pins cleanly
            page.click("#btn-reset")
            time.sleep(0.25)
            m_final = page.evaluate("() => window.__squishy.getMetrics()")
            checks["reset_restored"] = (
                m_final["nInteriorTris"] == 0
                and m_final["propsCount"] == 0
                and m_final["markersCount"] == 0
            )
            snap_frame("09_after_reset", session_frames, "7. After reset")

            # 9. Verify audio unlocked after user gestures, plus mute & volume persistence
            audio_after = page.evaluate("() => window.__squishy.getAudioStatus()")
            hint_hidden_after = not page.is_visible("#audio-unlock-hint")
            page.click("#btn-audio-mute")
            time.sleep(0.06)
            saved_muted = page.evaluate("() => JSON.parse(localStorage.getItem('squishy_studio_audio_v1') || '{}')")
            page.click("#btn-audio-mute")
            time.sleep(0.06)
            checks["audio_unlock_and_hud_persist"] = (
                bool(audio_after["unlocked"])
                and hint_hidden_after
                and bool(saved_muted.get("muted"))
            )

            # 10. M4 OfflineAudioContext render test (runs in BOTH smoke and gate mode)
            audio_offline_raw = page.evaluate(
                "() => window.__squishy.runOfflineAudioTest({ includeWavBase64: true })"
            )
            wav_b64 = audio_offline_raw.pop("wavBase64", "")
            wav_path = OUT_DIR / "audio_offline_render.wav"
            if wav_b64:
                wav_path.write_bytes(base64.b64decode(wav_b64))
            audio_offline_report = audio_offline_raw
            audio_offline_report["wav_path"] = "tests/e2e/out/audio_offline_render.wav"
            checks["audio_offline_no_clipping"] = bool(audio_offline_report.get("noClipping"))
            checks["audio_offline_no_nan"] = bool(audio_offline_report.get("noNan"))
            checks["audio_offline_all_events_fired"] = bool(audio_offline_report.get("allWindowsNonSilent"))
            checks["audio_offline_passed"] = bool(audio_offline_report.get("passed"))

            # 11. M3 Reactive face expressions, cursor gaze, deformation, and second buddy (when mock scenarios available)
            probe_face = page.evaluate(
                "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 0, discontinuity: true})"
            )
            if probe_face.get("ok"):
                page.evaluate("() => { window.__squishy.setUiVisible(false); window.__squishy.setCameraPreset('face_closeup'); }")
                state_labels = [
                    (0, "0: idle"),
                    (1, "1: look"),
                    (2, "2: lean"),
                    (3, "3: flinch"),
                    (4, "4: dazed"),
                    (5, "5: get_up"),
                    (6, "6: limp"),
                    (7, "7: held"),
                    (8, "8: airborne"),
                    (9, "9: frozen"),
                    (10, "10: happy"),
                ]
                for st_id, st_label in state_labels:
                    page.evaluate(
                        "([s]) => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: s, tear_progress: 0.0, deform: 'normal', discontinuity: true})",
                        [st_id],
                    )
                    # Let a few frames render so spirals/blends/animations settle visibly
                    time.sleep(0.14)
                    snap_frame(f"expr_{st_id:02d}", expression_frames, st_label)

                # 12th tile: high tear_progress strain overlay
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 7, tear_progress: 0.94, deform: 'normal', discontinuity: true})"
                )
                time.sleep(0.14)
                snap_frame("expr_11_strain", expression_frames, "Strain: tear=0.94")

                # Cursor gaze tracking left vs right (local, no server round-trip)
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 1, tear_progress: 0.0, deform: 'normal', discontinuity: true})"
                )
                page.mouse.move(140, 300)
                time.sleep(0.22)
                fs_left = page.evaluate("() => window.__squishy.getFaceState(0)")
                snap_frame("deform_01_gaze_left", deform_frames, "Gaze: cursor left")

                page.mouse.move(1140, 300)
                time.sleep(0.22)
                fs_right = page.evaluate("() => window.__squishy.getFaceState(0)")
                snap_frame("deform_02_gaze_right", deform_frames, "Gaze: cursor right")

                checks["face_cursor_gaze_tracks"] = (
                    fs_left is not None
                    and fs_right is not None
                    and fs_left["gazeL"][0] < -0.15
                    and fs_right["gazeL"][0] > 0.15
                )

                # Strong head deformations (squash, stretch, shear) framed to show whole head + attached face
                page.mouse.move(640, 360)
                page.evaluate("() => window.__squishy.setCamera([0.0, 0.25, 0.68], [0.0, 0.21, 0.02])")
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 7, tear_progress: 0.3, deform: 'squash', discontinuity: true})"
                )
                time.sleep(0.16)
                snap_frame("deform_03_squash", deform_frames, "Squashed (0.56Y / 1.34XZ)")

                page.evaluate("() => window.__squishy.setCamera([0.0, 0.44, 0.72], [0.0, 0.40, 0.02])")
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 8, tear_progress: 0.5, deform: 'stretch', discontinuity: true})"
                )
                time.sleep(0.16)
                snap_frame("deform_04_stretch", deform_frames, "Stretched (1.48Y / 0.82XZ)")

                page.evaluate("() => window.__squishy.setCamera([0.12, 0.34, 0.66], [0.12, 0.30, 0.02])")
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', state: 2, tear_progress: 0.2, deform: 'shear', discontinuity: true})"
                )
                time.sleep(0.16)
                snap_frame("deform_05_shear", deform_frames, "Sheared head")

                # Second buddy with independent expression (body 0 dazed, body 1 happy)
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'second_body', on: true})")
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', body: 0, state: 4, discontinuity: true})"
                )
                page.evaluate(
                    "() => window.__squishy.sendCommand({cmd: 'test_face_scenario', body: 1, state: 10, discontinuity: true})"
                )
                page.evaluate("() => window.__squishy.setCamera([0.02, 0.34, 0.86], [0.02, 0.25, 0.02])")
                time.sleep(0.22)
                fs_b0 = page.evaluate("() => window.__squishy.getFaceState(0)")
                fs_b1 = page.evaluate("() => window.__squishy.getFaceState(1)")
                snap_frame("deform_06_second_buddy", deform_frames, "Two buddies (dazed + happy)")
                checks["second_buddy_independent_face"] = (
                    fs_b0 is not None
                    and fs_b1 is not None
                    and bool(fs_b0["visible"])
                    and bool(fs_b1["visible"])
                    and fs_b0["state"] == 4
                    and fs_b1["state"] == 10
                )

                # Clean up back to single idle buddy
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.1)

            hook_errors = page.evaluate("() => window.__squishy.consoleErrors")
            browser.close()

        # Compose contact sheets
        make_contact_sheet(angle_frames, OUT_DIR / "filmstrip_angles.png", cols=2)
        make_contact_sheet(session_frames, OUT_DIR / "filmstrip_session.png", cols=2)
        make_contact_sheet(tear_ui_frames, OUT_DIR / "filmstrip_tear_and_ui.png", cols=2)
        if expression_frames:
            make_contact_sheet(expression_frames, OUT_DIR / "filmstrip_expressions.png", cols=4, tile_w=420, tile_h=240)
        if deform_frames:
            make_contact_sheet(deform_frames, OUT_DIR / "filmstrip_face_deform.png", cols=3, tile_w=480, tile_h=270)

        all_console_errors = console_errors + page_errors + [e["message"] for e in hook_errors]
        checks["zero_console_errors"] = len(all_console_errors) == 0
        checks["latency_samples_recorded"] = m_final["latencySamples"] > 0

        gate_checks: dict[str, bool] = {}
        if not args.smoke:
            gate_checks["latency_p50_le_60ms"] = m_final["latencyMsP50"] <= 60.0
            gate_checks["latency_p95_le_90ms"] = m_final["latencyMsP95"] <= 90.0
            gate_checks["frame_p95_le_16_7ms"] = m_final["frameMsP95"] <= 16.7

        all_ok = all(checks.values()) and all(gate_checks.values())
        report = {
            "status": "pass" if all_ok else "fail",
            "mode": mode_label,
            "valid_for_gate": not args.smoke,
            "position_encoding": args.position_encoding,
            "renderer": renderer_info,
            "checks": checks,
            "gate_checks": gate_checks,
            "metrics": {
                "frame_ms_p50": round(m_final["frameMsP50"], 2),
                "frame_ms_p95": round(m_final["frameMsP95"], 2),
                "latency_ms_p50": round(m_final["latencyMsP50"], 2),
                "latency_ms_p95": round(m_final["latencyMsP95"], 2),
                "latency_samples": m_final["latencySamples"],
                "snapshots_received": m_final["snapshotsReceived"],
                "console_error_count": len(all_console_errors),
            },
            "console_errors": all_console_errors,
            "audio_offline": audio_offline_report,
            "filmstrips": [
                "tests/e2e/out/filmstrip_angles.png",
                "tests/e2e/out/filmstrip_session.png",
                "tests/e2e/out/filmstrip_tear_and_ui.png",
                *(["tests/e2e/out/filmstrip_expressions.png"] if expression_frames else []),
                *(["tests/e2e/out/filmstrip_face_deform.png"] if deform_frames else []),
            ],
        }
        (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return EXIT_PASS if all_ok else EXIT_FAIL
    finally:
        if server_proc is not None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                server_proc.kill()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Squishy Studio Playwright E2E harness")
    ap.add_argument(
        "--smoke",
        action="store_true",
        help="Run with SwiftShader software rendering (CPU-only; NOT valid for any gate)",
    )
    ap.add_argument(
        "--headed",
        action="store_true",
        help="Run gate mode in a visible window (recommended for D3D11 GPU on Windows)",
    )
    ap.add_argument("--url", default="", help="Connect to an already-running server URL")
    ap.add_argument("--port", type=int, default=0, help="Mock server port (0 = auto free port)")
    ap.add_argument("--position-encoding", choices=("f32", "u16"), default="f32")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return run_harness(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
