#!/usr/bin/env python3
"""Real-GPU 1920x1080 capture & proof of the visceral hurt scenarios through Room entry (#btn-range).

Captures 6 full 1920x1080 frames (01..06, from hit/tear onset to rest before the card) + a 30 fps
H.264 MP4 clip for each scenario (``--only a,b`` picks some):
  1. leg_tear_launcher  -- bare legs tearing in the Super Coil's red zone (pre-snap stretch -> snap -> detached soft-body legs)
  2. arm_tear_barrier   -- one arm alone tearing at the Brick Wall in flight (single-limb shear -> detached soft-body arm)
  3. torso_ko_limp      -- knocked-out torso crumpling & landing completely limp
  4. broken_leg_roll    -- single broken bare leg bending the wrong way & dragging across an 8+ m landing roll
  5. wall_ko            -- a too-hard pull knocks him out at the Brick Wall (the hurt window: the stop
                           at the wall hurts him, the launch does not; docs/worklog/opus-hurt-window.md)

Refuses software renderers (SwiftShader / llvmpipe). Must enter through the Room (#btn-range).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

SCENARIOS: list[dict[str, Any]] = [
    {
        "name": "leg_tear_launcher",
        "level": 2,
        "kit": {"helmet": 3, "kneepads": 0, "sling": 1, "cannon": 3, "chestpad": 2},
        "launcher": "cannon",
        "pull": 0.80,
        "angle": -5.0,
        "hold": False,
        "material": 1,
        "offsets_ms": [0, 80, 180, 420, 950],
    },
    {
        "name": "arm_tear_barrier",
        "level": 3,
        "kit": {"helmet": 3, "kneepads": 3, "sling": 1, "cannon": 4, "chestpad": 3},
        "launcher": "cannon",
        "pull": 0.80,
        "angle": 12.0,
        "hold": True,
        "material": 1,
        "offsets_ms": [0, 90, 220, 480, 950],
    },
    {
        "name": "torso_ko_limp",
        "level": 0,
        "kit": {"helmet": 1},
        "launcher": "sling",
        "pull": 1.0,
        "angle": 20.0,
        "hold": False,
        "material": 1,
        "offsets_ms": [0, 260, 520, 860, 1450],
    },
    {
        "name": "broken_leg_roll",
        "level": 2,
        "kit": {"helmet": 2, "kneepads": 0, "sling": 1, "cannon": 2, "chestpad": 2},
        "launcher": "cannon",
        "pull": 0.62,
        "angle": -5.0,
        "hold": True,
        "material": 1,
        "offsets_ms": [0, 160, 360, 680, 1150],
    },
    {
        "name": "wall_ko",
        "level": 3,
        "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
        "launcher": "cannon",
        "pull": 0.90,
        "angle": 12.0,
        "hold": False,
        "material": 1,
        "offsets_ms": [0, 90, 220, 480, 950],
    },
]


def start_server(out_dir: Path) -> tuple[subprocess.Popen[str], int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    pid_path = out_dir / "hurt_server.json"
    if pid_path.exists():
        pid_path.unlink()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "server",
            "--port",
            "0",
            "--allow-no-origin",
            "--client-dir",
            "client",
            "--pid-file",
            str(pid_path),
            "--no-cmdlog",
            "--transport",
            "aiohttp",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.time() + 30.0
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"server exited early ({proc.returncode}): {out[-1500:]}")
        if pid_path.exists():
            try:
                port = int(json.loads(pid_path.read_text(encoding="utf-8")).get("port", 0))
                if port > 0:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2.0) as r:
                        if r.status == 200:
                            return proc, port
            except Exception:
                pass
        time.sleep(0.15)
    proc.terminate()
    raise RuntimeError("server did not become healthy within 30s")


def encode_mp4(frames_bytes: list[bytes], out_path: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not frames_bytes:
        return False
    cmd = [
        ffmpeg,
        "-loglevel",
        "error",
        "-f",
        "image2pipe",
        "-framerate",
        "30",
        "-c:v",
        "mjpeg",
        "-i",
        "pipe:0",
        "-y",
        "-an",
        "-r",
        "30",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "20",
        "-preset",
        "fast",
        "-vf",
        "scale=1280:-2",
        str(out_path),
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert p.stdin is not None
    try:
        for b in frames_bytes:
            p.stdin.write(b)
        p.stdin.close()
    except BrokenPipeError:
        pass
    p.wait(timeout=60)
    return p.returncode == 0 and out_path.exists() and out_path.stat().st_size > 2000


def gpu_launch_args() -> list[str]:
    if platform.system() == "Darwin":
        return ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]
    return ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]


def wait_stage(page: Any, level: int, kit: dict[str, int], launcher: str, material: int) -> None:
    send = lambda c: page.evaluate("(x) => window.__squishy.sendCommand(x)", c)
    send({"cmd": "set_preset", "preset": material})
    send({"cmd": "range_kit", "sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, **kit, "open": 6})
    time.sleep(0.25)
    send({"cmd": "range_level", "level": level, "launcher": launcher})
    page.wait_for_function("(n) => Number(window.__squishyRange.getState().level) === n", arg=level, timeout=8000)
    home_js = (
        "() => { const s = window.__squishyRange.getState(); "
        "return s.phase === 'room' && s.intro === 'done' && !s.overview && s.seat && s.seat.mode === 'seat'; }"
    )
    for _ in range(30):
        if page.evaluate(f"({home_js})()"):
            break
        page.keyboard.press("Shift")
        time.sleep(0.25)
    page.wait_for_function(home_js, timeout=12000)
    # Wait for any stage overview/return camera pan to settle completely on Boop
    prev_cx = None
    for _ in range(15):
        cx = float(page.evaluate("() => window.__squishyRange.getState().frame.cx"))
        if prev_cx is not None and abs(cx - prev_cx) < 0.03:
            break
        prev_cx = cx
        time.sleep(0.12)
    # Real player wheel-in to nominal 10 m play view so Boop & detached limbs read crisply at 1920x1080
    page.mouse.move(960, 540)
    for _ in range(12):
        w_now = page.evaluate("() => window.__squishyRange.getState().frame.w")
        if w_now <= 10.3:
            break
        page.mouse.wheel(0, -140)
        time.sleep(0.06)
    time.sleep(0.55)


def run_capture(out_dir: Path, width: int, height: int, scenarios: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    scenarios = SCENARIOS if scenarios is None else scenarios
    proc, port = start_server(out_dir)
    report: dict[str, Any] = {"size": f"{width}x{height}", "runs": [], "errors": []}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=gpu_launch_args())
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=30000)
            page.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=10000)
            renderer = page.evaluate("() => window.__squishy.renderer")
            report["renderer"] = renderer
            r_str = f"{renderer.get('renderer', '')} {renderer.get('vendor', '')}"
            if any(tok in r_str.lower() for tok in ("swiftshader", "llvmpipe", "software")):
                raise RuntimeError(f"Refusing software renderer: {r_str}")

            time.sleep(0.9)
            # 1. Room entry screenshot + real click on #btn-range
            page.screenshot(path=str(out_dir / "room_entry.png"))
            page.click("#btn-range")
            page.wait_for_function("() => window.__squishyRange.getState().on === true", timeout=10000)
            time.sleep(0.7)
            report["look"] = page.evaluate("() => window.__squishyLook ? window.__squishyLook.stats().quality : null")

            cdp = ctx.new_cdp_session(page)

            for sc in scenarios:
                name = sc["name"]
                wait_stage(page, sc["level"], sc["kit"], sc["launcher"], sc["material"])

                page.evaluate(
                    """() => {
                        const w = (window.__hurtCap = { t: 0, cardT: 0, launchT: Date.now(), stop: false, cam: [] });
                        const step = () => {
                            if (w.stop || window.__hurtCap !== w) return;
                            const st = window.__squishyRange.getState();
                            const h = window.__squishyLook ? window.__squishyLook.stats().hurt : null;
                            const now = Date.now();
                            if (st.frame) w.cam.push([now, st.frame.cx, st.frame.cy]);
                            if (h && h.kind && !w.t) w.t = now;
                            const card = document.querySelector('.rg-card');
                            if (w.t && !w.cardT && card && !card.hidden && !card.classList.contains('rg-wait')) w.cardT = now;
                            requestAnimationFrame(step);
                        };
                        requestAnimationFrame(step);
                    }"""
                )

                frames: list[dict[str, Any]] = []
                # Measure exact browser Date.now() vs Python wall-clock bias (<2 ms on same host)
                clock_bias = float(page.evaluate("() => Date.now()")) - time.time() * 1000.0

                def on_frame(ev: dict[str, Any]) -> None:
                    now_py = time.time() * 1000.0
                    frames.append({"t": now_py, "data": base64.b64decode(ev["data"])})
                    try:
                        cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
                    except Exception:
                        pass

                cdp.on("Page.screencastFrame", on_frame)
                cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 96, "everyNthFrame": 1})
                time.sleep(0.30)

                page.evaluate(
                    "([p, a, h]) => window.__squishyRange.launch(p, a, Boolean(h))",
                    [sc["pull"], sc["angle"], bool(sc["hold"])],
                )

                try:
                    page.wait_for_function(
                        "() => { const s = window.__squishyRange.getState(); const w = window.__hurtCap; return s.phase === 'tally' && (!w.t || w.cardT); }",
                        timeout=16000,
                        polling=100,
                    )
                except Exception:
                    pass
                time.sleep(0.8)
                try:
                    cdp.send("Page.stopScreencast")
                except Exception:
                    pass
                cdp.remove_listener("Page.screencastFrame", on_frame)

                watch = page.evaluate("() => { const w = window.__hurtCap; w.stop = true; return { t: w.t, cardT: w.cardT, launchT: w.launchT, nCam: w.cam.length }; }")
                st = page.evaluate("() => window.__squishyRange.getState()")
                hurt_stats = page.evaluate("() => window.__squishyLook ? window.__squishyLook.stats().hurt : null")
                last = st.get("lastRun") or {}

                # Align browser watch timestamps directly to Python frame-arrival wall clock (drift-free even when static)
                if frames and watch["t"]:
                    t0_sc = float(watch["t"]) - clock_bias
                    t_card_sc = (float(watch["cardT"]) - clock_bias) if watch["cardT"] else frames[-1]["t"]
                elif frames:
                    t0_sc = frames[0]["t"] + 300.0
                    t_card_sc = frames[-1]["t"]
                else:
                    t0_sc = 0.0
                    t_card_sc = 0.0

                def pick_frame(t_ms: float) -> bytes:
                    best = frames[0]
                    best_d = abs(best["t"] - t_ms)
                    for fr in frames[1:]:
                        d = abs(fr["t"] - t_ms)
                        if d < best_d:
                            best = fr
                            best_d = d
                    return best["data"]

                saved_files: list[str] = []
                if frames:
                    times = [t0_sc + float(ms) for ms in sc["offsets_ms"]]
                    # Frame 6: at rest right before card shows (or final frame)
                    times.append(max(times[-1] + 250.0, t_card_sc - 80.0))
                    for k, tm in enumerate(times, start=1):
                        fname = f"{name}_{k:02d}.jpg"
                        (out_dir / fname).write_bytes(pick_frame(tm))
                        saved_files.append(fname)
                    # Build 30 fps MP4 clip from t0 - 450 ms through rest
                    seq: list[bytes] = []
                    t_start = max(frames[0]["t"], t0_sc - 450.0)
                    t_end = min(frames[-1]["t"], max(t_card_sc + 350.0, t0_sc + 4200.0))
                    idx_f = 0
                    cur_t = t_start
                    while cur_t <= t_end:
                        while idx_f + 1 < len(frames) and frames[idx_f + 1]["t"] <= cur_t:
                            idx_f += 1
                        seq.append(frames[idx_f]["data"])
                        cur_t += 1000.0 / 30.0
                    clip_name = f"{name}.mp4"
                    clip_ok = encode_mp4(seq, out_dir / clip_name)
                else:
                    clip_name = ""
                    clip_ok = False

                row = {
                    "name": name,
                    "result": last.get("result"),
                    "part": last.get("part"),
                    "why": last.get("why"),
                    "gave": last.get("gave"),
                    "hurt": hurt_stats,
                    "n_frames": len(frames),
                    "saved": saved_files,
                    "clip": clip_name if clip_ok else "",
                }
                report["runs"].append(row)
                print(
                    f"[SHOT] {name:20s} res={row['result']} part={row['part']} why={row['why']} "
                    f"gave={row['gave']} simLimbs={(hurt_stats or {}).get('simLimbs', 0)} frames={len(frames)} clip={row['clip']}",
                    flush=True,
                )

                if sc["hold"]:
                    page.evaluate("() => window.__squishy.sendCommand({ cmd: 'range_hold', on: false })")
                page.keyboard.press("KeyR")
                time.sleep(0.6)

            report["errors"] = errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        (out_dir / "hurt_shots_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO_ROOT / "tests" / "e2e" / "out" / "hurt_proof"))
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--only", default="", help="comma-separated scenario names (default: all)")
    args = ap.parse_args()
    w, h = [int(x) for x in args.size.split("x")]
    names = [n for n in args.only.split(",") if n]
    scenarios = [sc for sc in SCENARIOS if not names or sc["name"] in names]
    rep = run_capture(Path(args.out), w, h, scenarios)
    ok = (
        len(rep["errors"]) == 0
        and len(rep["runs"]) == len(scenarios)
        and all(len(r["saved"]) == 6 and bool(r["clip"]) for r in rep["runs"])
    )
    print(f"HURT SHOTS VERDICT: {'PASS' if ok else 'FAIL'} (errors={len(rep['errors'])})", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
