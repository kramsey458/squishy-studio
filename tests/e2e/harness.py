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


def start_custom_server(cmd_str: str, fallback_port: int = 8765) -> tuple[subprocess.Popen[str], int]:
    """Start server via SQUISHY_SERVER_CMD and wait for /healthz via runs/server.json or fallback port."""
    server_json = REPO_ROOT / "runs" / "server.json"
    t0 = time.time() - 0.5
    proc = subprocess.Popen(
        cmd_str,
        cwd=str(REPO_ROOT),
        shell=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    candidate_port = fallback_port if fallback_port > 0 else 8765
    deadline = time.monotonic() + 20.0
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"SQUISHY_SERVER_CMD exited early ({proc.returncode})")
        if server_json.exists() and server_json.stat().st_mtime >= t0:
            try:
                info = json.loads(server_json.read_text(encoding="utf-8"))
                p = int(info.get("port", 0))
                if p > 0:
                    candidate_port = p
            except Exception:
                pass
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{candidate_port}/healthz", timeout=1.0) as resp:
                if resp.status == 200:
                    return proc, candidate_port
        except Exception as exc:
            last_err = exc
        time.sleep(0.15)
    proc.terminate()
    raise RuntimeError(f"SQUISHY_SERVER_CMD did not become healthy on port {candidate_port}: {last_err}")


def run_harness(args: argparse.Namespace) -> int:
    check_bench_active()

    browsers_dir = REPO_ROOT / ".cache" / "ms-playwright"
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers_dir))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    frames_dir = OUT_DIR / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    server_proc: subprocess.Popen[str] | None = None
    url = args.url
    if not url:
        env_cmd = os.environ.get("SQUISHY_SERVER_CMD", "").strip()
        if env_cmd:
            server_proc, port = start_custom_server(env_cmd, args.port)
        else:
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
    welded_tear_frames: list[tuple[str, Path]] = []
    vattr_world_frames: list[tuple[str, Path]] = []
    toy_frames: list[tuple[str, Path]] = []
    ui_prog_frames: list[tuple[str, Path]] = []
    feel_reel_on_frames: list[tuple[str, Path]] = []
    feel_reel_off_frames: list[tuple[str, Path]] = []
    feel_closeup_frames: list[tuple[str, Path]] = []
    feel_render_stats: dict[str, Any] = {}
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

            def wait_raf(n: int = 1) -> None:
                page.evaluate(
                    "(count) => new Promise(resolve => { let k = 0; const f = () => { if (++k >= count) resolve(); else requestAnimationFrame(f); }; requestAnimationFrame(f); })",
                    n,
                )

            def measure_clipped_white_pct(img_path: Path, bounds: dict[str, Any] | None) -> float:
                if not bounds:
                    return 0.0
                with Image.open(img_path) as im:
                    rgb = im.convert("RGB")
                    w, h = rgb.size
                    x0 = max(0, min(w - 1, int(bounds["minX"])))
                    y0 = max(0, min(h - 1, int(bounds["minY"])))
                    x1 = max(x0 + 1, min(w, int(bounds["maxX"])))
                    y1 = max(y0 + 1, min(h, int(bounds["maxY"])))
                    crop = rgb.crop((x0, y0, x1, y1))
                    px = list(crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata())
                    if not px:
                        return 0.0
                    clipped = sum(1 for (r, g, b) in px if r >= 248 and g >= 248 and b >= 248)
                    return round(100.0 * clipped / len(px), 2)

            def capture_wall_hit_closeup() -> list[dict[str, Any]]:
                """Capture 6 consecutive frames (t-2..t+3) around one hard wall hit, close on Boop, Feel ON vs Feel OFF.

                Blits each rAF to an offscreen 2D canvas (< 1 ms) so PNG encoding never stalls the
                clock across the 20-42 ms hit-stop window.
                """
                page.evaluate("() => window.__squishy.setUiVisible(false)")
                page.evaluate("() => window.__squishy.setDebugVisible(false)")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_pause', on: true})")
                metrics_out: list[dict[str, Any]] = []
                cam_pos = [0.46, 0.54, 1.02]
                cam_tgt = [0.98, 0.52, 0.0]
                for feel_on, tag_id, row_lbl in [
                    (True, "on", "Wall hit ON"),
                    (False, "off", "Wall hit OFF"),
                ]:
                    row_recs = page.evaluate(
                        """async ([on, cPos, cTgt]) => {
                            const waitRaf = (n = 1) => new Promise(resolve => {
                                let k = 0;
                                const f = () => { if (++k >= n) resolve(); else requestAnimationFrame(f); };
                                requestAnimationFrame(f);
                            });
                            const glCanvas = document.querySelector('canvas');
                            const w = glCanvas.width, h = glCanvas.height;
                            window.__squishy.setFeelSettings({ intensity: on ? 1.0 : 0.0, cameraShake: on, reducedMotion: false });
                            window.__squishy.setCamera(cPos, cTgt);
                            await window.__squishy.sendCommand({ cmd: 'test_feel_reel', moment: 'wall_hit' });
                            await window.__squishy.sendCommand({ cmd: 'test_step', frames: 1 });
                            await waitRaf(2);
                            for (let k = 0; k < 4; k++) {
                                await window.__squishy.sendCommand({ cmd: 'test_step', frames: 2 });
                                await waitRaf(1);
                            }
                            await window.__squishy.sendCommand({ cmd: 'test_step', frames: 1 });
                            await waitRaf(1);
                            const rels = ['t-2', 't-1', 't=0 impact', 't+1', 't+2', 't+3'];
                            const bufs = rels.map(() => {
                                const c = document.createElement('canvas');
                                c.width = w; c.height = h;
                                return c;
                            });
                            const recs = [];
                            for (let i = 0; i < rels.length; i++) {
                                await window.__squishy.sendCommand({ cmd: 'test_step', frames: 1 });
                                await waitRaf(1);
                                window.__squishy.render();
                                bufs[i].getContext('2d').drawImage(glCanvas, 0, 0);
                                recs.push({
                                    rel: rels[i],
                                    al: window.__squishy.getFaceHeadAlignment(0),
                                    bb: window.__squishy.getBodyScreenBounds(0),
                                });
                            }
                            for (let i = 0; i < recs.length; i++) {
                                recs[i].pngB64 = bufs[i].toDataURL('image/png').replace(/^data:image\\/png;base64,/, '');
                            }
                            return recs;
                        }""",
                        [feel_on, cam_pos, cam_tgt],
                    )
                    for rel_idx, rec in enumerate(row_recs):
                        al = rec["al"]
                        bb = rec["bb"]
                        rel_name = rec["rel"]
                        hold_tag = " [HOLD]" if (al and al.get("holdActive")) else ""
                        w_str = f" w={al['drawnBodyWidth']:.2f}m" if al else ""
                        p_cl = frames_dir / f"closeup_wall_{tag_id}_{rel_idx}.png"
                        p_cl.write_bytes(base64.b64decode(rec["pngB64"]))
                        feel_closeup_frames.append((f"{row_lbl} {rel_name}{hold_tag}{w_str}", p_cl))
                        clip_p = measure_clipped_white_pct(p_cl, bb)
                        metrics_out.append({
                            "moment": "wall_hit",
                            "feelOn": feel_on,
                            "rel": rel_name,
                            "holdActive": bool(al and al.get("holdActive")),
                            "sameSnapshot": bool(al and al.get("sameSnapshot", True)),
                            "drawnBodyWidth": al["drawnBodyWidth"] if al else 0.0,
                            "drawnBodyHeight": al["drawnBodyHeight"] if al else 0.0,
                            "headCenterDeltaMm": al["headCenterDeltaMm"] if al else 999.0,
                            "maxFeatureSurfaceDistMm": al["maxFeatureSurfaceDistMm"] if al else 999.0,
                            "clippedWhitePct": clip_p,
                        })
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_pause', on: false})")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_feel_reel', action: 'stop'})")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                return metrics_out

            m_final = page.evaluate("() => window.__squishy.getMetrics()")

            if args.feel_closeup_only:
                closeup_metrics = capture_wall_hit_closeup()
                max_cl_white = max(m["clippedWhitePct"] for m in closeup_metrics)
                max_cl_face_delta = max(m["headCenterDeltaMm"] for m in closeup_metrics)
                max_cl_face_surf = max(m["maxFeatureSurfaceDistMm"] for m in closeup_metrics)
                all_same_snap = all(m["sameSnapshot"] for m in closeup_metrics)
                on_t0 = next(m for m in closeup_metrics if m["feelOn"] and m["rel"] == "t=0 impact")
                on_t1 = next(m for m in closeup_metrics if m["feelOn"] and m["rel"] == "t+1")
                off_t1 = next(m for m in closeup_metrics if not m["feelOn"] and m["rel"] == "t+1")
                feel_render_stats = {
                    "impact_closeup": closeup_metrics,
                    "max_clipped_white_pct": max_cl_white,
                    "max_face_head_delta_mm": max_cl_face_delta,
                    "max_face_surface_dist_mm": max_cl_face_surf,
                    "all_same_snapshot": all_same_snap,
                }
                checks["feel_impact_no_white_clip"] = max_cl_white < 5.0
                checks["feel_face_glued_to_head"] = (
                    all_same_snap and max_cl_face_delta <= 25.0 and max_cl_face_surf <= 22.0
                )
                checks["feel_closeup_wall_hit_held_deepest"] = (
                    on_t1["holdActive"]
                    and (not off_t1["holdActive"])
                    and on_t1["drawnBodyWidth"] <= on_t0["drawnBodyWidth"] + 0.005
                )
                m_final = page.evaluate("() => window.__squishy.getMetrics()")
                hook_errors = page.evaluate("() => window.__squishy.consoleErrors")
                browser.close()
                make_contact_sheet(
                    feel_closeup_frames,
                    OUT_DIR / "filmstrip_feel_impact_closeup.png",
                    cols=6,
                    tile_w=380,
                    tile_h=270,
                )
                all_console_errors = console_errors + page_errors + [e["message"] for e in hook_errors]
                checks["zero_console_errors"] = len(all_console_errors) == 0
                all_ok = all(checks.values())
                report = {
                    "status": "pass" if all_ok else "fail",
                    "mode": f"{mode_label} (feel-closeup-only)",
                    "valid_for_gate": False,
                    "position_encoding": args.position_encoding,
                    "renderer": renderer_info,
                    "checks": checks,
                    "feel_render_stats": feel_render_stats,
                    "console_errors": all_console_errors,
                    "filmstrips": ["tests/e2e/out/filmstrip_feel_impact_closeup.png"],
                }
                (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(report, indent=2))
                return EXIT_PASS if all_ok else EXIT_FAIL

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
            try:
                page.wait_for_function(
                    "() => window.__squishy.getMetrics().markersCount >= 1",
                    timeout=1500,
                )
            except Exception:
                pass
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

            # 6. Fake tear + interior material check (gated on HELLO.tearing != 'none' so non-tearing servers pass)
            page.click("#btn-reset")
            time.sleep(0.2)
            hello_tearing = str(page.evaluate("() => window.__squishy.hello?.tearing || ''"))
            if hello_tearing != "none":
                tear_reply = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_fake_tear'})")
                if tear_reply.get("ok"):
                    time.sleep(0.3)
                    m_tear = page.evaluate("() => window.__squishy.getMetrics()")
                    checks["fake_tear_interior_tris"] = m_tear["nInteriorTris"] > 0
                    page.evaluate("() => window.__squishy.setCameraPreset('tear')")
                    time.sleep(0.18)
                    snap_frame("07_fake_tear", tear_ui_frames, "Fake tear closeup (interior material)")
                elif str(tear_reply.get("error", "")) != "unknown_cmd":
                    checks["fake_tear_interior_tris"] = False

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
            saved_muted = page.evaluate("() => JSON.parse(localStorage.getItem('squishy_studio_audio_v2') || '{}')")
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
            checks["audio_offline_loudness_rises_with_impulse"] = bool(
                audio_offline_report.get("loudnessRisesWithImpulse")
            )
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

            # 12. M2-M4 Comprehensive client verification: welded seams, tears, slivers, heal,
            #     all 19 toys, all 4 VERTEX_ATTR channels, world state, progression & settings UI
            probe_m2 = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_reset_unlocks'})")
            if probe_m2.get("ok"):
                used_tools: set[int] = {0, 2}  # grab & pin already exercised above

                # --- A. Progression UI, locked REPLY error, unlock toast & highlight, Settings, Help, Busy ---
                page.evaluate("() => { window.__squishy.setUiVisible(true); window.__squishy.setCameraPreset('default'); window.__squishy.setDebugVisible(false); }")
                time.sleep(0.12)
                # Click locked command toy (gravity_flip) -> server returns REPLY error: "locked"
                page.click("button[data-tool-name='gravity_flip']")
                time.sleep(0.14)
                hud_locked = page.evaluate("() => window.__squishy.getHudState()")
                snap_frame("ui_01_locked_1280", ui_prog_frames, "Locked toys + REPLY error (1280x720)")

                # Unlock bowling_ball (tool 5) -> unlock toast + glowing highlight + localStorage saved
                unl_reply = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_unlock', tool: 5})")
                time.sleep(0.18)
                hud_unl = page.evaluate("() => window.__squishy.getHudState()")
                saved_unlocks = page.evaluate("() => JSON.parse(localStorage.getItem('squishy_unlocked_tools') || '[]')")
                checks["locked_toy_reply_and_unlock_event"] = (
                    "locked" in hud_locked["toastText"].lower()
                    and bool(unl_reply.get("ok"))
                    and 5 in hud_unl["unlockedTools"]
                    and 5 in saved_unlocks
                )
                snap_frame("ui_02_unlock_1280", ui_prog_frames, "Unlock toast + highlight (1280x720)")

                # Enable Sandbox & open Settings panel; test toughness slider
                page.click("#btn-sandbox")
                time.sleep(0.14)
                page.click("#btn-settings")
                time.sleep(0.1)
                page.evaluate("""() => {
                    const el = document.getElementById('set-toughness');
                    el.value = '0.85';
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }""")
                time.sleep(0.14)
                hud_set = page.evaluate("() => window.__squishy.getHudState()")
                snap_frame("ui_03_settings_1280", ui_prog_frames, "Sandbox + Settings panel (1280x720)")

                # Open Help shortcuts overlay
                page.click("#btn-settings")
                page.click("#btn-help")
                time.sleep(0.1)
                hud_help = page.evaluate("() => window.__squishy.getHudState()")
                checks["settings_toughness_and_help_overlay"] = (
                    bool(hud_set["sandboxOn"])
                    and bool(hud_set["settingsOpen"])
                    and abs(hud_set["toughness"] - 0.85) < 0.02
                    and bool(hud_help["helpOpen"])
                )
                snap_frame("ui_04_help_1280", ui_prog_frames, "Shortcuts Help overlay (1280x720)")
                page.click("#btn-help-close")
                time.sleep(0.08)

                # STATUS busy pause transition banner + shimmer
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_busy', ms: 420, detail: 'Rebuilding CUDA graph'})")
                time.sleep(0.14)
                busy_vis = page.is_visible("#busy-banner")
                snap_frame("ui_05_busy_1280", ui_prog_frames, "STATUS busy banner + shimmer")
                time.sleep(0.42)
                ready_after_busy = (not page.is_visible("#busy-banner")) and page.evaluate("() => window.__squishy.connectionState === 'ready'")
                checks["status_busy_transition_handled"] = bool(busy_vis and ready_after_busy)

                # Verify legibility at 1920x1080 as well
                page.set_viewport_size({"width": 1920, "height": 1080})
                page.click("#btn-settings")
                time.sleep(0.16)
                snap_frame("ui_06_full_1920", ui_prog_frames, "Tiered palette + Settings (1920x1080)")
                page.click("#btn-settings")
                page.set_viewport_size({"width": 1280, "height": 720})
                time.sleep(0.14)

                # --- B. Welded intact seams, seam break, tear-anywhere interior, sliver, head face, heal ---
                page.evaluate("() => { window.__squishy.setUiVisible(false); window.__squishy.setCamera([0.28, 0.30, 0.62], [0.02, 0.22, 0.0]); }")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.18)
                snap_frame("wt_01_uncut", welded_tear_frames, "1. Intact uncut Boop (ref)")

                pre_res = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_welded_precut'})")
                time.sleep(0.22)
                m_pre = page.evaluate("() => window.__squishy.getMetrics()")
                checks["welded_precut_loaded"] = bool(pre_res.get("ok")) and m_pre["nInteriorTris"] == 0
                snap_frame("wt_02_welded_precut", welded_tear_frames, "2. Intact welded pre-cut (no seam)")

                brk_res = page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_seam_break'})")
                time.sleep(0.12)
                m_brk = page.evaluate("() => window.__squishy.getMetrics()")
                vfx_brk = page.evaluate("() => window.__squishy.getVfxStats()")
                checks["seam_break_zero_new_verts_interior"] = (
                    bool(brk_res.get("ok"))
                    and brk_res["result"].get("n_new_verts") == 0
                    and m_brk["nInteriorTris"] > 0
                    and vfx_brk["totalSpawnedParticles"] > 0
                )
                snap_frame("wt_03_seam_break", welded_tear_frames, "3. Seam break (Gummy core + particles)")

                # Tear-anywhere with Dough preset to inspect porous dough crumb interior
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'set_preset', preset: 3})")
                time.sleep(0.14)
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_fake_tear'})")
                time.sleep(0.16)
                snap_frame("wt_04_dough_interior", welded_tear_frames, "4. Tear-anywhere (Dough foam core)")

                # Sliver puff on arm_l
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'set_preset', preset: 1})")
                slv_before = page.evaluate("() => window.__squishy.getVfxStats().totalSpawnedParticles")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_sliver', part: 'arm_l'})")
                time.sleep(0.1)
                slv_after = page.evaluate("() => window.__squishy.getVfxStats().totalSpawnedParticles")
                checks["sliver_parks_and_spawns_particles"] = slv_after > slv_before
                snap_frame("wt_05_sliver", welded_tear_frames, "5. Sliver puff (arm parked)")

                # Torn-off active head keeps face; parked head hides face
                page.evaluate("() => window.__squishy.setCamera([0.08, 0.34, 0.72], [0.06, 0.26, 0.0])")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_head_tear'})")
                time.sleep(0.16)
                fs_head_torn = page.evaluate("() => window.__squishy.getFaceState(0)")
                snap_frame("wt_06_head_torn", welded_tear_frames, "6. Torn-off head (face stays)")

                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_sliver', part: 'head'})")
                time.sleep(0.14)
                fs_head_parked = page.evaluate("() => window.__squishy.getFaceState(0)")
                checks["torn_head_keeps_face_parked_head_hides_face"] = (
                    fs_head_torn is not None
                    and bool(fs_head_torn["visible"])
                    and fs_head_parked is not None
                    and (not bool(fs_head_parked["visible"]))
                    and bool(fs_head_parked["headParked"])
                )
                snap_frame("wt_07_head_parked", welded_tear_frames, "7. Parked head (face hidden)")

                # Heal transition sweep
                page.evaluate("() => window.__squishy.setCameraPreset('default')")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'heal'})")
                used_tools.add(17)
                time.sleep(0.18)
                vfx_heal = page.evaluate("() => window.__squishy.getVfxStats()")
                checks["heal_transition_triggers"] = bool(vfx_heal["healActive"])
                snap_frame("wt_08_heal", welded_tear_frames, "8. Heal reassembly sweep")
                time.sleep(0.45)

                # --- C. VERTEX_ATTR channels & World State Indicators ---
                page.evaluate("() => { window.__squishy.setUiVisible(false); window.__squishy.setCamera([0.0, 0.30, 0.72], [0.0, 0.22, 0.0]); }")
                for idx_va, (ch, lbl) in enumerate([
                    ("frost", "1. VERTEX_ATTR: Frost (icy + sparkle)"),
                    ("soften", "2. VERTEX_ATTR: Soften (droopy + glossy)"),
                    ("glue", "3. VERTEX_ATTR: Glue + sticky floor sheen"),
                    ("damage", "4. VERTEX_ATTR: Damage (stress whitening)"),
                ]):
                    page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                    page.evaluate("(c) => window.__squishy.sendCommand({cmd: 'test_vattr_scenario', channel: c, strength: 245, region: 'all'})", ch)
                    time.sleep(0.16)
                    snap_frame(f"va_{idx_va+1}_{ch}", vattr_world_frames, lbl)

                # World state: Gravity flip & Zero-G + Slow-Mo (UI visible so badges + 3D cues both read)
                page.evaluate("() => { window.__squishy.sendCommand({cmd: 'reset'}); window.__squishy.setUiVisible(true); window.__squishy.setCameraPreset('default'); }")
                time.sleep(0.14)
                page.click("button[data-tool-name='gravity_flip']")
                used_tools.add(7)
                time.sleep(0.24)
                snap_frame("va_5_grav_flip", vattr_world_frames, "5. World: Gravity Flipped (chevrons + pill)")

                # Center Boop floating in mid-air before Zero-G + Slow-Mo capture
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'set_gravity', mode: 'normal'})")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_place', pos: [0.0, 0.22, 0.0], vel: [0.0, 0.0, 0.0]})")
                page.click("button[data-tool-name='zero_g']")
                used_tools.add(8)
                page.click("button[data-tool-name='slow_motion']")
                used_tools.add(9)
                time.sleep(0.22)
                snap_frame("va_6_zerog_slowmo", vattr_world_frames, "6. World: Zero-G + Slow-Mo (motes + pills)")

                # Restore normal gravity & speed
                page.click("button[data-tool-name='zero_g']")
                page.click("button[data-tool-name='slow_motion']")
                time.sleep(0.12)

                # --- D. Exercise EVERY remaining toy across all 4 tiers & capture toy VFX filmstrip ---
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.18)
                b_toy = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                t_c = b_toy["parts"].get("torso", {"x": 640, "y": 360})

                # Poke (tool 1)
                page.click("button[data-tool-name='poke']")
                page.mouse.click(t_c["x"], t_c["y"])
                used_tools.add(1)
                time.sleep(0.1)

                # Props: Ball (3), Crate (4), Bowling Ball (5)
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                for tname, tid, px, py in [("ball", 3, 450, 320), ("crate", 4, 830, 340), ("bowling_ball", 5, 520, 260)]:
                    page.click(f"button[data-tool-name='{tname}']")
                    page.mouse.move(px, py)
                    page.mouse.down(button="left")
                    time.sleep(0.08)
                    page.mouse.up(button="left")
                    used_tools.add(tid)
                    time.sleep(0.08)
                snap_frame("toy_01_props", toy_frames, "1. Props: Ball, Crate, Bowling Ball")

                # Bat (6) held kinematic with highlight aura
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'clear_props'})")
                page.click("button[data-tool-name='bat']")
                page.mouse.move(740, 340)
                page.mouse.down(button="left")
                used_tools.add(6)
                time.sleep(0.14)
                snap_frame("toy_02_bat_held", toy_frames, "2. Bat (kinematic held highlight)")
                page.mouse.up(button="left")
                time.sleep(0.08)

                # Fan (10) & Vortex (11) emitters with wind lines & swirl
                page.click("button[data-tool-name='fan']")
                page.mouse.move(360, 360)
                page.mouse.down(button="left")
                page.mouse.move(480, 355, steps=3)
                page.mouse.up(button="left")
                used_tools.add(10)
                page.click("button[data-tool-name='vortex']")
                page.mouse.move(900, 350)
                page.mouse.down(button="left")
                page.mouse.move(900, 300, steps=2)
                page.mouse.up(button="left")
                used_tools.add(11)
                time.sleep(0.18)
                snap_frame("toy_03_fan_vortex", toy_frames, "3. Fan (wind lines) + Vortex (swirl)")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'clear_tools'})")

                # Freeze Ray (12) active beam + frost
                page.click("button[data-tool-name='freeze_ray']")
                page.mouse.move(t_c["x"], t_c["y"])
                page.mouse.down(button="left")
                used_tools.add(12)
                time.sleep(0.16)
                snap_frame("toy_04_freeze_ray", toy_frames, "4. Freeze Ray (beam + frost)")
                page.mouse.up(button="left")

                # Soften Ray (13) active beam + soften
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                page.click("button[data-tool-name='soften_ray']")
                page.mouse.move(t_c["x"], t_c["y"])
                page.mouse.down(button="left")
                used_tools.add(13)
                time.sleep(0.16)
                snap_frame("toy_05_soften_ray", toy_frames, "5. Soften Ray (beam + glossy soften)")
                page.mouse.up(button="left")

                # Sticky Surface (14) floor sheen + goo
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                page.click("button[data-tool-name='sticky']")
                page.mouse.click(640, 560)
                used_tools.add(14)
                time.sleep(0.18)
                snap_frame("toy_06_sticky", toy_frames, "6. Sticky floor sheen + goo on feet")

                # Blade (15) slash trail + tear
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                page.click("button[data-tool-name='blade']")
                page.mouse.move(540, 290)
                page.mouse.down(button="left")
                for step_k in range(1, 7):
                    page.mouse.move(540 + step_k * 36, 290 + step_k * 22)
                    time.sleep(0.025)
                used_tools.add(15)
                snap_frame("toy_07_blade", toy_frames, "7. Blade slash trail + tear")
                page.mouse.up(button="left")

                # Shockwave (16) expanding ring & dome
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.12)
                page.click("button[data-tool-name='shockwave']")
                page.mouse.click(640, 380)
                used_tools.add(16)
                time.sleep(0.09)
                snap_frame("toy_08_shockwave", toy_frames, "8. Shockwave ring + dome")

                # Second Boop (18) via palette button
                page.click("button[data-tool-name='second_body']")
                used_tools.add(18)
                time.sleep(0.16)
                checks["all_19_tools_used"] = used_tools == set(range(19))

                # Clean up
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.1)

            # 13. Impact Feel Layer Reel (Feel ON vs Feel OFF filmstrips + draw call / particle telemetry)
            probe_feel = page.evaluate(
                "() => window.__squishy.sendCommand({cmd: 'test_feel_reel', moment: 'light_tap'})"
            )
            if probe_feel.get("ok"):
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_feel_reel', action: 'stop'})")
                page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                time.sleep(0.08)

                def capture_feel_reel(feel_on: bool, bucket: list[tuple[str, Path]], prefix: str) -> dict[str, Any]:
                    page.evaluate("() => window.__squishy.setUiVisible(false)")
                    page.evaluate("() => window.__squishy.setDebugVisible(false)")
                    page.evaluate(
                        "(on) => window.__squishy.setFeelSettings({ intensity: on ? 1.0 : 0.0, cameraShake: on, reducedMotion: false })",
                        feel_on,
                    )
                    page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_pause', on: true})")

                    moments_spec = [
                        ("light_tap", "Light tap (0.24 N*s)", [0.0, 0.34, 1.06], [0.0, 0.21, 0.0]),
                        ("drop_slam", "1 m drop slam (4.6 N*s)", [0.0, 0.42, 1.24], [0.0, 0.24, 0.0]),
                        ("hard_slam", "Hard slam (11.8 N*s)", [0.0, 0.44, 1.30], [0.0, 0.24, 0.0]),
                        ("wall_hit", "Throw -> wall hit (9.4 N*s)", [0.18, 0.44, 1.36], [0.58, 0.34, 0.0]),
                        ("prop_hit", "Bowling ball hit (3.4 N*s)", [0.08, 0.38, 1.18], [0.02, 0.22, 0.0]),
                    ]
                    stats_summary: dict[str, Any] = {
                        "max_draw_calls": 0,
                        "max_active_particles": 0,
                        "max_camera_kick": 0.0,
                        "max_decals": 0,
                        "max_clipped_white_pct": 0.0,
                        "max_face_head_delta_mm": 0.0,
                        "max_face_surface_dist_mm": 0.0,
                        "heaviest_moment": "",
                        "heaviest_render_stats": {},
                    }

                    for m_id, m_lbl, cam_pos, cam_tgt in moments_spec:
                        page.evaluate("([p, t]) => window.__squishy.setCamera(p, t)", [cam_pos, cam_tgt])
                        page.evaluate(
                            "(m) => window.__squishy.sendCommand({cmd: 'test_feel_reel', moment: m})",
                            m_id,
                        )
                        # Tick 0 (discontinuity start)
                        page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 1})")
                        wait_raf(2)
                        # Approach ticks 1..6 (2 ticks per rAF)
                        for _ in range(3):
                            page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 2})")
                            wait_raf(1)
                        # Final approach ticks 7..10 (1 tick per rAF for accurate COM velocity, motion trail & anticipation)
                        for _ in range(4):
                            page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 1})")
                            wait_raf(1)
                        snap_frame(f"{prefix}_{m_id}_before", bucket, f"{m_lbl} - before")

                        # Tick 11 -> Tick 12 (wait_raf(2) so alpha reaches 1.0 and peak squash renders fully!)
                        page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 1})")
                        wait_raf(1)
                        page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 1})")
                        wait_raf(2)
                        rs = page.evaluate("() => window.__squishy.getRenderStats()")
                        fs = page.evaluate("() => window.__squishy.getFeelState()")
                        align = page.evaluate("() => window.__squishy.getFaceHeadAlignment(0)")
                        b_at = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                        p_at = snap_frame(f"{prefix}_{m_id}_at", bucket, f"{m_lbl} - at impact")

                        clip_pct = measure_clipped_white_pct(p_at, b_at)
                        if clip_pct > stats_summary["max_clipped_white_pct"]:
                            stats_summary["max_clipped_white_pct"] = clip_pct
                        if align:
                            if align["headCenterDeltaMm"] > stats_summary["max_face_head_delta_mm"]:
                                stats_summary["max_face_head_delta_mm"] = align["headCenterDeltaMm"]
                            if align["maxFeatureSurfaceDistMm"] > stats_summary["max_face_surface_dist_mm"]:
                                stats_summary["max_face_surface_dist_mm"] = align["maxFeatureSurfaceDistMm"]

                        if rs["drawCalls"] >= stats_summary["max_draw_calls"]:
                            stats_summary["max_draw_calls"] = rs["drawCalls"]
                        if rs["activeParticles"] >= stats_summary["max_active_particles"]:
                            stats_summary["max_active_particles"] = rs["activeParticles"]
                            stats_summary["heaviest_moment"] = m_id
                            stats_summary["heaviest_render_stats"] = rs
                        cam_off = fs["cameraOffset"]
                        kick_mag = (cam_off[0] ** 2 + cam_off[1] ** 2 + cam_off[2] ** 2) ** 0.5
                        if kick_mag > stats_summary["max_camera_kick"]:
                            stats_summary["max_camera_kick"] = round(kick_mag, 5)
                        if rs["activeDecals"] > stats_summary["max_decals"]:
                            stats_summary["max_decals"] = rs["activeDecals"]

                        # Post-impact rebound & recovery ticks 13..22
                        for _ in range(5):
                            page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_step', frames: 2})")
                            wait_raf(1)
                        snap_frame(f"{prefix}_{m_id}_after", bucket, f"{m_lbl} - after")

                    page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_pause', on: false})")
                    page.evaluate("() => window.__squishy.sendCommand({cmd: 'test_feel_reel', action: 'stop'})")
                    page.evaluate("() => window.__squishy.sendCommand({cmd: 'reset'})")
                    return stats_summary

                on_stats = capture_feel_reel(True, feel_reel_on_frames, "feel_on")
                off_stats = capture_feel_reel(False, feel_reel_off_frames, "feel_off")

                # 14. Tight 6-consecutive-frame impact closeup filmstrip (t-2 .. t+3) for Wall Hit: Feel ON vs Feel OFF
                closeup_metrics = capture_wall_hit_closeup()

                # Restore default feel settings & UI
                page.evaluate(
                    "() => { window.__squishy.setFeelSettings({ intensity: 1.0, cameraShake: true, reducedMotion: false }); window.__squishy.setUiVisible(true); window.__squishy.setCameraPreset('default'); }"
                )
                time.sleep(0.1)

                max_cl_white = max([m["clippedWhitePct"] for m in closeup_metrics] + [on_stats["max_clipped_white_pct"]])
                max_cl_face_delta = max([m["headCenterDeltaMm"] for m in closeup_metrics] + [on_stats["max_face_head_delta_mm"]])
                max_cl_face_surf = max([m["maxFeatureSurfaceDistMm"] for m in closeup_metrics] + [on_stats["max_face_surface_dist_mm"]])
                all_same_snap = all(m["sameSnapshot"] for m in closeup_metrics)
                on_t0 = next(m for m in closeup_metrics if m["feelOn"] and m["rel"] == "t=0 impact")
                on_t1 = next(m for m in closeup_metrics if m["feelOn"] and m["rel"] == "t+1")
                off_t1 = next(m for m in closeup_metrics if not m["feelOn"] and m["rel"] == "t+1")

                feel_render_stats = {
                    "feel_on": on_stats,
                    "feel_off": off_stats,
                    "impact_closeup": closeup_metrics,
                    "max_clipped_white_pct": max_cl_white,
                    "max_face_head_delta_mm": max_cl_face_delta,
                    "max_face_surface_dist_mm": max_cl_face_surf,
                    "all_same_snapshot": all_same_snap,
                }
                checks["feel_reel_on_responded"] = (
                    on_stats["max_active_particles"] >= 15
                    and on_stats["max_camera_kick"] > 0.002
                    and on_stats["max_decals"] >= 1
                )
                checks["feel_reel_off_silent"] = (
                    off_stats["max_active_particles"] == 0
                    and off_stats["max_camera_kick"] == 0.0
                    and off_stats["max_decals"] == 0
                )
                checks["feel_impact_no_white_clip"] = max_cl_white < 5.0
                checks["feel_face_glued_to_head"] = (
                    all_same_snap and max_cl_face_delta <= 25.0 and max_cl_face_surf <= 22.0
                )
                checks["feel_closeup_wall_hit_held_deepest"] = (
                    on_t1["holdActive"]
                    and (not off_t1["holdActive"])
                    and on_t1["drawnBodyWidth"] <= on_t0["drawnBodyWidth"] + 0.005
                )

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
        if welded_tear_frames:
            make_contact_sheet(welded_tear_frames, OUT_DIR / "filmstrip_welded_and_tears.png", cols=4, tile_w=420, tile_h=240)
        if vattr_world_frames:
            make_contact_sheet(vattr_world_frames, OUT_DIR / "filmstrip_vattr_and_world.png", cols=3, tile_w=480, tile_h=270)
        if toy_frames:
            make_contact_sheet(toy_frames, OUT_DIR / "filmstrip_toys.png", cols=4, tile_w=420, tile_h=240)
        if ui_prog_frames:
            make_contact_sheet(ui_prog_frames, OUT_DIR / "filmstrip_ui_and_progression.png", cols=3, tile_w=480, tile_h=270)
        if feel_reel_on_frames:
            make_contact_sheet(feel_reel_on_frames, OUT_DIR / "filmstrip_feel_reel.png", cols=3, tile_w=480, tile_h=270)
        if feel_reel_off_frames:
            make_contact_sheet(feel_reel_off_frames, OUT_DIR / "filmstrip_feel_reel_off.png", cols=3, tile_w=480, tile_h=270)
        if feel_closeup_frames:
            make_contact_sheet(feel_closeup_frames, OUT_DIR / "filmstrip_feel_impact_closeup.png", cols=6, tile_w=380, tile_h=270)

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
            "feel_render_stats": feel_render_stats,
            "filmstrips": [
                "tests/e2e/out/filmstrip_angles.png",
                "tests/e2e/out/filmstrip_session.png",
                "tests/e2e/out/filmstrip_tear_and_ui.png",
                *(["tests/e2e/out/filmstrip_expressions.png"] if expression_frames else []),
                *(["tests/e2e/out/filmstrip_face_deform.png"] if deform_frames else []),
                *(["tests/e2e/out/filmstrip_welded_and_tears.png"] if welded_tear_frames else []),
                *(["tests/e2e/out/filmstrip_vattr_and_world.png"] if vattr_world_frames else []),
                *(["tests/e2e/out/filmstrip_toys.png"] if toy_frames else []),
                *(["tests/e2e/out/filmstrip_ui_and_progression.png"] if ui_prog_frames else []),
                *(["tests/e2e/out/filmstrip_feel_reel.png"] if feel_reel_on_frames else []),
                *(["tests/e2e/out/filmstrip_feel_reel_off.png"] if feel_reel_off_frames else []),
                *(["tests/e2e/out/filmstrip_feel_impact_closeup.png"] if feel_closeup_frames else []),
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
    ap.add_argument(
        "--feel-closeup-only",
        action="store_true",
        help="Capture only filmstrip_feel_impact_closeup.png (Feel ON vs Feel OFF wall-hit closeup)",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return run_harness(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
