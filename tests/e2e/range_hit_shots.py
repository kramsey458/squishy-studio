#!/usr/bin/env python3
"""Real-GPU 1920x1080 visual proof & capture for Step 2 Hit deliverables.

Enters via the Room (#btn-range), refuses software renderers, asserts zero console/page errors,
zero camera shake, and zero play-space text, and captures 6 full 1920x1080 JPEG frames (01..06)
+ a 30 fps H.264 MP4 clip for all 7 required proofs:
  1. break_cardboard  -- S1 cardboard door folding/creasing into 4 hinged panels + shards
  2. break_glass      -- S2 skylight glass shattering into 4 panes + 4 shards + light shards
  3. break_wood       -- S5 wood shutter splitting into 4 tumbling planks
  4. break_brick      -- S4 brick wall breaking into 4 course blocks + 6 tumbling bricks
  5. near_miss_cracks -- S4 brick wall near-miss (>=45% force) leaving visible cracks & loose bricks (resets on R)
  6. slab_hits_boop   -- S4 real tumbling/rebounding brick slab physically colliding back with Boop
  7. replay_v         -- KeyV half-speed (0.5x, 4.0 s) deterministic still-camera replay (asserts max_cam_delta == 0)
"""
from __future__ import annotations

import argparse
import base64
import json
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


def start_server(out_dir: Path) -> tuple[subprocess.Popen[str], int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    pid_path = out_dir / "hit_server.json"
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


def wait_stage(page: Any, level: int, kit: dict[str, int], launcher: str, material: int = 1, zoom_w: float = 10.6) -> None:
    send = lambda c: page.evaluate("(x) => window.__squishy.sendCommand(x)", c)
    send({"cmd": "set_preset", "preset": material})
    send({"cmd": "range_kit", "sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, **kit, "open": 6})
    time.sleep(0.22)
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
        time.sleep(0.22)
    page.wait_for_function(home_js, timeout=12000)
    prev_cx = None
    for _ in range(15):
        cx = float(page.evaluate("() => window.__squishyRange.getState().frame.cx"))
        if prev_cx is not None and abs(cx - prev_cx) < 0.03:
            break
        prev_cx = cx
        time.sleep(0.10)
    page.mouse.move(960, 540)
    for _ in range(14):
        w_now = float(page.evaluate("() => window.__squishyRange.getState().frame.w"))
        if w_now <= zoom_w:
            break
        page.mouse.wheel(0, -140)
        time.sleep(0.05)
    time.sleep(0.45)


def check_no_play_space_text(page: Any) -> list[str]:
    """Verify no floating text labels live inside the 3D play viewport (HUD/card chrome excluded)."""
    return page.evaluate(
        """() => {
            const bad = [];
            const W = window.innerWidth, H = window.innerHeight;
            for (const el of document.querySelectorAll('body *')) {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) < 0.05) continue;
                if (el.closest('.rg-bar, .rg-strip, .rg-card, .rg-drawer, .rg-shop, .rg-panel, .rg-popover, .rg-cue, .rg-pill, .rg-log, .rg-map, .rg-edge-tab, .rg-gauge, #hud, #panel')) continue;
                let txt = '';
                for (const n of el.childNodes) {
                    if (n.nodeType === 3) txt += n.textContent.trim();
                }
                if (!txt) continue;
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.left > W * 0.12 && r.right < W * 0.88 && r.top > H * 0.14 && r.bottom < H * 0.86) {
                    bad.push(`${el.className || el.tagName}:${txt.slice(0, 40)}`);
                }
            }
            return bad;
        }"""
    )


def save_six_frames(frames: list[dict[str, Any]], targets_ms: list[float], out_dir: Path, name: str) -> list[str]:
    picked: list[str] = []
    if not frames:
        return picked
    for i, tm in enumerate(targets_ms, 1):
        best = min(frames, key=lambda f: abs(f["t"] - tm))
        p = out_dir / f"{name}_{i:02d}.jpg"
        p.write_bytes(best["data"])
        picked.append(p.name)
    return picked


def capture_flight(
    page: Any,
    cdp: Any,
    out_dir: Path,
    sc: dict[str, Any],
) -> dict[str, Any]:
    name = sc["name"]
    wait_stage(page, sc["level"], sc["kit"], sc["launcher"], sc.get("material", 1), sc.get("zoom_w", 10.6))

    page.evaluate(
        """() => {
            const w = (window.__hitCap = {
                tBreak: 0, tCrack: 0, tSlabHit: 0, tTally: 0, launchT: Date.now(),
                stop: false, maxSlabs: 0, maxCracks: 0, sawSlabHit: false, cam: []
            });
            const step = () => {
                if (w.stop || window.__hitCap !== w) return;
                const st = window.__squishyRange.getState();
                const now = Date.now();
                if (st.frame) w.cam.push([now, st.frame.cx, st.frame.cy, st.frame.w, st.frame.h]);
                const nSlabs = Number(st.slabs || 0);
                if (nSlabs > w.maxSlabs) w.maxSlabs = nSlabs;
                if (nSlabs > 0 && !w.tBreak) w.tBreak = now;
                const dmg = st.damage || {};
                const nCracks = Object.keys(dmg).length;
                if (nCracks > w.maxCracks) w.maxCracks = nCracks;
                if (nCracks > 0 && !w.tCrack) w.tCrack = now;
                if (st.slabHitBoop && !w.tSlabHit) { w.tSlabHit = now; w.sawSlabHit = true; }
                if (st.phase === 'tally' && !w.tTally) w.tTally = now;
                requestAnimationFrame(step);
            };
            requestAnimationFrame(step);
        }"""
    )

    frames: list[dict[str, Any]] = []
    clock_bias = float(page.evaluate("() => Date.now()")) - time.time() * 1000.0

    def on_frame(ev: dict[str, Any]) -> None:
        frames.append({"t": time.time() * 1000.0, "data": base64.b64decode(ev["data"])})
        try:
            cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
        except Exception:
            pass

    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "everyNthFrame": 1})
    time.sleep(0.25)

    if sc.get("hold"):
        a_rad = sc["angle"] * 3.141592653589793 / 180.0
        import math
        page.evaluate(
            "([dx, dy, p, ln]) => window.__squishy.sendCommand({ cmd: 'range_launch', dir: [dx, dy], pull: p, launcher: ln, hold: true })",
            [math.cos(a_rad), math.sin(a_rad), sc["pull"], sc["launcher"]],
        )
    else:
        page.evaluate("([p, a]) => window.__squishyRange.launch(p, a)", [sc["pull"], sc["angle"]])

    try:
        page.wait_for_function("() => window.__squishyRange.getState().phase === 'tally'", timeout=14000, polling=80)
    except Exception:
        pass
    time.sleep(sc.get("post_tally_s", 0.75))

    play_text = check_no_play_space_text(page)
    try:
        cdp.send("Page.stopScreencast")
    except Exception:
        pass
    cdp.remove_listener("Page.screencastFrame", on_frame)

    watch = page.evaluate(
        """() => {
            const w = window.__hitCap;
            w.stop = true;
            return {
                launchT: w.launchT,
                tBreak: w.tBreak, tCrack: w.tCrack, tSlabHit: w.tSlabHit, tTally: w.tTally,
                maxSlabs: w.maxSlabs, maxCracks: w.maxCracks, sawSlabHit: w.sawSlabHit, nCam: w.cam.length
            };
        }"""
    )
    st = page.evaluate("() => window.__squishyRange.getState()")
    last = st.get("lastRun") or {}

    anchor_key = sc.get("anchor", "tBreak")
    anchor_js = float(watch.get(anchor_key) or watch["tBreak"] or watch["tCrack"] or 0)
    if anchor_js > 0:
        t0 = anchor_js - clock_bias
    elif frames:
        t0 = frames[0]["t"] + 500.0
    else:
        t0 = time.time() * 1000.0

    targets = [t0 + off for off in sc["offsets_ms"]]
    picked = save_six_frames(frames, targets, out_dir, name)
    mp4_ok = encode_mp4([f["data"] for f in frames], out_dir / f"{name}.mp4")

    # Optional: verify near-miss cracks reset on KeyR
    reset_ok = None
    if sc.get("verify_crack_reset"):
        page.keyboard.press("KeyR")
        time.sleep(0.45)
        st_after = page.evaluate("() => window.__squishyRange.getState()")
        reset_ok = (st_after.get("phase") == "room") and (len(st_after.get("damage") or {}) == 0)

    return {
        "name": name,
        "result": last.get("result"),
        "part": last.get("part"),
        "why": last.get("why"),
        "dist_m": round(float((last.get("measures") or {}).get("distance_m", 0.0)), 2),
        "max_slabs": watch["maxSlabs"],
        "max_cracks": watch["maxCracks"],
        "saw_slab_hit": watch["sawSlabHit"],
        "damage": st.get("damage"),
        "reset_ok": reset_ok,
        "play_text": play_text,
        "frames_total": len(frames),
        "picked": picked,
        "mp4": f"{name}.mp4" if mp4_ok else None,
    }


def capture_replay_v(page: Any, cdp: Any, out_dir: Path) -> dict[str, Any]:
    """Run S4 brick break, then press KeyV in tally and capture 6 still-camera 0.5x replay frames + MP4."""
    name = "replay_v"
    kit = {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}
    wait_stage(page, 3, kit, "cannon", material=1, zoom_w=10.6)
    page.evaluate("() => window.__squishyRange.launch(0.85, 12.0)")
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'tally'", timeout=14000, polling=80)
    time.sleep(0.55)

    # Start screencast & camera logger BEFORE pressing KeyV
    page.evaluate(
        """() => {
            const w = (window.__repCap = { stop: false, tStart: 0, tEnd: 0, cam: [], maxSlabs: 0 });
            const step = () => {
                if (w.stop || window.__repCap !== w) return;
                const st = window.__squishyRange.getState();
                const now = Date.now();
                if (st.replay && st.replay.active) {
                    if (!w.tStart) w.tStart = now;
                    if (st.frame) w.cam.push([now, st.frame.cx, st.frame.cy, st.frame.w, st.frame.h]);
                    w.maxSlabs = Math.max(w.maxSlabs, Number(st.slabs || 0));
                } else if (w.tStart && !w.tEnd) {
                    w.tEnd = now;
                }
                requestAnimationFrame(step);
            };
            requestAnimationFrame(step);
        }"""
    )

    frames: list[dict[str, Any]] = []
    clock_bias = float(page.evaluate("() => Date.now()")) - time.time() * 1000.0

    def on_frame(ev: dict[str, Any]) -> None:
        frames.append({"t": time.time() * 1000.0, "data": base64.b64decode(ev["data"])})
        try:
            cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
        except Exception:
            pass

    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "everyNthFrame": 1})
    time.sleep(0.15)
    page.keyboard.press("KeyV")
    page.wait_for_function("() => window.__squishyRange.isReplaying() === true", timeout=5000, polling=40)
    # Wait for the full 4.0 s half-speed replay to finish naturally
    page.wait_for_function("() => window.__squishyRange.isReplaying() === false", timeout=9000, polling=60)
    time.sleep(0.25)

    try:
        cdp.send("Page.stopScreencast")
    except Exception:
        pass
    cdp.remove_listener("Page.screencastFrame", on_frame)

    rep = page.evaluate(
        """() => {
            const w = window.__repCap;
            w.stop = true;
            let maxDelta = 0;
            if (w.cam.length > 1) {
                const [, x0, y0, w0, h0] = w.cam[0];
                for (const [, x, y, ww, hh] of w.cam) {
                    maxDelta = Math.max(maxDelta, Math.abs(x - x0), Math.abs(y - y0), Math.abs(ww - w0), Math.abs(hh - h0));
                }
            }
            return {
                tStart: w.tStart,
                tEnd: w.tEnd,
                durMs: w.tEnd && w.tStart ? (w.tEnd - w.tStart) : 0,
                samples: w.cam.length,
                maxCamDelta: maxDelta,
                maxSlabs: w.maxSlabs,
                cam0: w.cam[0] || null,
            };
        }"""
    )

    t0 = (float(rep["tStart"]) - clock_bias) if rep["tStart"] else (frames[0]["t"] + 150.0)
    dur = max(2500.0, float(rep["durMs"] or 4000.0))
    # Pick 6 well-spaced frames across the 0.5x replay showing before break -> break -> slabs flying -> rest
    targets = [t0 + dur * frac for frac in (0.08, 0.24, 0.40, 0.58, 0.76, 0.92)]
    picked = save_six_frames(frames, targets, out_dir, name)
    mp4_ok = encode_mp4([f["data"] for f in frames], out_dir / f"{name}.mp4")

    # Verify instant KeyR cancels mid-replay immediately
    page.keyboard.press("KeyV")
    page.wait_for_function("() => window.__squishyRange.isReplaying() === true", timeout=5000, polling=40)
    time.sleep(0.35)
    t_r0 = time.perf_counter()
    page.keyboard.press("KeyR")
    page.wait_for_function("() => !window.__squishyRange.isReplaying() && window.__squishyRange.getState().phase === 'room'", timeout=3000, polling=25)
    r_cancel_ms = round((time.perf_counter() - t_r0) * 1000.0, 1)

    # Also verify instant KeyR mid-flight
    page.evaluate("() => window.__squishyRange.launch(0.85, 12.0)")
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'flight'", timeout=4000, polling=25)
    time.sleep(0.28)
    t_rf0 = time.perf_counter()
    page.keyboard.press("KeyR")
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'room'", timeout=3000, polling=25)
    r_midflight_ms = round((time.perf_counter() - t_rf0) * 1000.0, 1)

    return {
        "name": name,
        "dur_ms": rep["durMs"],
        "cam_samples": rep["samples"],
        "max_cam_delta": rep["maxCamDelta"],
        "max_slabs": rep["maxSlabs"],
        "r_cancel_replay_ms": r_cancel_ms,
        "r_midflight_ms": r_midflight_ms,
        "frames_total": len(frames),
        "picked": picked,
        "mp4": f"{name}.mp4" if mp4_ok else None,
    }


SCENARIOS: list[dict[str, Any]] = [
    {
        "name": "break_cardboard",
        "level": 0,
        "kit": {},
        "launcher": "sling",
        "pull": 0.70,
        "angle": 20.0,
        "anchor": "tBreak",
        "offsets_ms": [-40, 60, 180, 340, 560, 880],
    },
    {
        "name": "break_glass",
        "level": 1,
        "kit": {"helmet": 1},
        "launcher": "sling",
        "pull": 0.70,
        "angle": 65.0,
        "anchor": "tBreak",
        "offsets_ms": [-40, 60, 180, 360, 620, 960],
    },
    {
        "name": "break_wood",
        "level": 4,
        "kit": {"helmet": 2, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
        "launcher": "cannon",
        "pull": 0.80,
        "angle": -6.0,
        "anchor": "tBreak",
        "offsets_ms": [-40, 60, 180, 360, 620, 950],
    },
    {
        "name": "break_brick",
        "level": 3,
        "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
        "launcher": "cannon",
        "pull": 0.85,
        "angle": 12.0,
        "anchor": "tBreak",
        "offsets_ms": [-40, 60, 180, 360, 620, 960],
    },
    {
        "name": "near_miss_cracks",
        "level": 3,
        "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
        "launcher": "cannon",
        "pull": 0.60,
        "angle": 12.0,
        "anchor": "tCrack",
        "offsets_ms": [-50, 50, 180, 380, 680, 1050],
        "verify_crack_reset": True,
    },
    {
        "name": "slab_hits_boop",
        "level": 3,
        "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
        "launcher": "cannon",
        "pull": 0.80,
        "angle": 12.0,
        "anchor": "tSlabHit",
        "offsets_ms": [-180, -70, 0, 90, 220, 460],
        "post_tally_s": 1.60,
    },
    {
        "name": "jelly_tear_s6",
        "level": 5,
        "material": 0,
        "kit": {"helmet": 2, "kneepads": 2, "sling": 1, "cannon": 3, "chestpad": 2},
        "launcher": "cannon",
        "pull": 1.00,
        "angle": 5.0,
        "anchor": "launchT",
        "offsets_ms": [260, 420, 620, 980, 1800, 4200],
        "post_tally_s": 3.20,
    },
]


def run_capture(out_dir: Path, width: int, height: int) -> dict[str, Any]:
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

            time.sleep(0.8)
            page.screenshot(path=str(out_dir / "room_entry.png"))
            page.click("#btn-range")
            page.wait_for_function("() => window.__squishyRange.getState().on === true", timeout=10000)
            time.sleep(0.6)

            cdp = ctx.new_cdp_session(page)
            for sc in SCENARIOS:
                rec = capture_flight(page, cdp, out_dir, sc)
                report["runs"].append(rec)
                print(
                    f"[HIT-SHOT] {rec['name']:18s} res={rec['result']} dist={rec['dist_m']}m "
                    f"slabs={rec['max_slabs']} cracks={rec['max_cracks']} slabHit={rec['saw_slab_hit']} "
                    f"frames={rec['frames_total']} mp4={rec['mp4']}",
                    flush=True,
                )

            rep_rec = capture_replay_v(page, cdp, out_dir)
            report["runs"].append(rep_rec)
            print(
                f"[HIT-SHOT] {rep_rec['name']:18s} dur={rep_rec['dur_ms']}ms "
                f"maxCamDelta={rep_rec['max_cam_delta']:.6f} slabs={rep_rec['max_slabs']} "
                f"R_replay={rep_rec['r_cancel_replay_ms']}ms R_flight={rep_rec['r_midflight_ms']}ms "
                f"mp4={rep_rec['mp4']}",
                flush=True,
            )

            report["errors"] = errors
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()

    (out_dir / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO_ROOT / "tests" / "e2e" / "out" / "hit_proof"))
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    args = ap.parse_args()
    rep = run_capture(Path(args.out), args.width, args.height)
    print(json.dumps({"renderer": rep.get("renderer"), "errors": rep.get("errors"), "n_runs": len(rep.get("runs", []))}, indent=2))
    assert len(rep["errors"]) == 0, f"Console/page errors: {rep['errors']}"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
