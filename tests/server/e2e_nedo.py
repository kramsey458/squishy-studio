"""E2E of the M1 gate against NedoBackend: grab, throw, pin and preset change
in a real browser, on the real GPU solver.

Run on Windows with the project environment (Playwright lives there):

    .venv\\Scripts\\python.exe tests/server/e2e_nedo.py                # starts the server in WSL
    .venv\\Scripts\\python.exe tests/server/e2e_nedo.py --url http://127.0.0.1:47800/

It is the M1 part of ``tests/e2e/harness.py`` (which plays every tool of M1
to M4 and needs the stand-in for most of them). The gates are those of
section 10, E2E: no console error, input latency median at most 60 ms and
95th percentile at most 90 ms, client frame time 95th percentile at most
16.7 ms. The frames for the filmstrip checklist go to ``runs/e2e_nedo/``.

It drives the page through real mouse events and the test hooks of
``window.__squishy``. It needs a free GPU: it does not start while
``runs/BENCH_ACTIVE`` is fresh, and a result with a game running is not a
gate result.

When it starts the server itself it also records what ``/healthz`` says
while the solver starts (the progress that the launcher shows) and how long
the start takes. ``--cold`` starts the server with empty kernel caches, so
that the time is the kernel compile time of a first start.

Exit codes: 0 pass, 1 fail, 2 invalid (no NVIDIA renderer in the browser).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
OUT_DIR = REPO_ROOT / "runs" / "e2e_nedo"
sys.path.insert(0, str(REPO_ROOT / "tests" / "e2e"))

LATENCY_P50_MAX, LATENCY_P95_MAX, FRAME_P95_MAX = 60.0, 90.0, 16.7
# The clock of the page has steps of 0.1 ms, and a frame time is a difference of two large time stamps. A frame
# of 16.7 ms then reads 16.700000000004. The comparison allows this rounding of the float, nothing more.
CLOCK_ROUNDING = 1.0e-6
TOOL_GRAB, TOOL_PIN = 0, 2
STATE_HELD = 7              # server/protocol.py


def wsl_path(path: Path) -> str:
    drive, rest = path.drive.rstrip(":").lower(), path.as_posix().split(":", 1)[1]
    return f"/mnt/{drive}{rest}"


def health(port: int):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1.5) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def start_server(port: int, cold: bool, timeout: float) -> tuple:
    """Start ``python -m server --backend nedo`` in WSL. Returns the process
    and the record of the start: each change of ``/healthz`` with its time."""
    distro = os.environ.get("SQUISHY_WSL_DISTRO", "Ubuntu")
    prefix = ""
    if cold:                                              # empty caches of the two kernel compilers, for this start only
        # wsl.exe gives the command to a Linux shell inside double quotes, so that shell would expand a plain "$"
        # before bash runs. Each "$" is escaped: bash itself expands them.
        prefix = ("COLD=\\${SQUISHY_CACHE:-\\$HOME/squishy-studio-cache}/cold_start; "
                  "case \\$COLD in */cold_start) rm -rf \\$COLD;; *) exit 3;; esac; "
                  "export WARP_CACHE_PATH=\\$COLD/warp; export TRITON_CACHE_DIR=\\$COLD/triton; ")
    command = (f"{prefix}source scripts/env.sh >/dev/null 2>&1; "
               f"exec python -m server --backend nedo --port {port} --test-commands")
    process = subprocess.Popen(["wsl.exe", "-d", distro, "--cd", wsl_path(REPO_ROOT), "--", "bash", "-c", command],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = time.monotonic()
    record, last = [], None
    while time.monotonic() - started < timeout:
        if process.poll() is not None:
            raise RuntimeError(f"the server stopped with exit code {process.returncode}")
        state = health(port)
        if state is not None:
            seen = (state.get("phase"), round(float(state.get("progress") or 0.0), 2), state.get("detail"))
            if seen != last:
                record.append({"t": round(time.monotonic() - started, 2), "phase": seen[0], "progress": seen[1],
                               "detail": seen[2]})
                last = seen
            if state.get("phase") == "ready":
                return process, {"seconds_to_ready": round(time.monotonic() - started, 2), "cold": cold,
                                 "first_answer_s": record[0]["t"], "backend": state.get("backend"), "steps": record}
            if state.get("phase") == "error":
                raise RuntimeError(f"the server reports an error: {state.get('detail')}")
        time.sleep(0.1)
    process.terminate()
    raise RuntimeError("the server was not ready in time")


def run(args) -> int:
    from harness import check_bench_active, make_contact_sheet

    check_bench_active()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(REPO_ROOT / ".cache" / "ms-playwright"))
    frames_dir = OUT_DIR / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright

    server, start, url = None, None, args.url
    if not url:
        server, start = start_server(args.port, args.cold, args.start_timeout)
        url = f"http://127.0.0.1:{args.port}/"
        print(f"[e2e] server ready after {start['seconds_to_ready']} s ({'cold' if args.cold else 'warm'} caches), "
              f"{len(start['steps'])} progress steps, backend {start['backend']}")
    checks, frames, console_errors, page_errors, notes = {}, [], [], [], {}
    status = 1
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not args.headed,
                                        args=["--use-gl=angle", "--use-angle=d3d11", "--ignore-gpu-blocklist"])
            page = browser.new_context(viewport={"width": 1280, "height": 720}).new_page()
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_function("() => Boolean(window.__squishy)", timeout=15000)
            renderer = str(page.evaluate("() => window.__squishy.renderer").get("renderer", ""))
            print(f"[e2e] WebGL renderer: {renderer}")
            if "nvidia" not in renderer.lower():
                print("[e2e] INVALID RUN (not failed): the browser does not render on the NVIDIA GPU")
                browser.close()
                return 2
            page.wait_for_function("() => window.__squishy.connectionState === 'ready' && "
                                   "window.__squishy.getMetrics().snapshotsReceived >= 5", timeout=30000)

            def metrics() -> dict:
                return page.evaluate("() => window.__squishy.getMetrics()")

            def command(payload: dict) -> dict:
                return page.evaluate("(payload) => window.__squishy.sendCommand(payload)", payload)

            def bounds() -> dict:
                found = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                assert found is not None, "Boop is not on the screen"
                return found

            def part(found: dict, name: str) -> dict:
                return found["parts"].get(name, {"x": found["cx"], "y": found["cy"]})

            def shot(name: str, label: str) -> None:
                path = frames_dir / f"{name}.png"
                page.screenshot(path=str(path))
                frames.append((label, path))

            def settle(seconds: float) -> None:
                time.sleep(seconds)

            health_now = health(int(url.rstrip("/").rsplit(":", 1)[1]))
            checks["backend_is_nedo"] = bool(health_now and health_now.get("backend") == "nedo-gpu")
            checks["sandbox_on"] = bool(command({"cmd": "set_sandbox", "on": True}).get("ok"))
            checks["reset_ok"] = bool(command({"cmd": "reset"}).get("ok"))
            settle(1.0)
            shot("01_start", "1. Boop at the start")

            # ---- grab, drag and throw, with real mouse events ---------------------------------
            page.evaluate(f"() => window.__squishy.selectTool({TOOL_GRAB})")
            before = bounds()
            torso = part(before, "torso")
            page.mouse.move(torso["x"], torso["y"])
            page.mouse.down(button="left")
            settle(0.15)
            for step in range(1, 9):
                page.mouse.move(torso["x"] + step * 14, torso["y"] - step * 22)
                settle(0.04)
            held = metrics()
            checks["grab_marker"] = held["markersCount"] >= 1
            checks["grab_state_held"] = bool(held["bodies"]) and held["bodies"][0].get("state") == STATE_HELD
            lifted = bounds()
            checks["grab_lifts_boop"] = lifted["cy"] < before["cy"] - 60
            shot("02_grab", "2. Grab and lift")
            events_before = held["eventsCount"]
            for step in range(1, 7):                             # the fling: fast to the right, then let go
                page.mouse.move(torso["x"] + 112 + step * 60, torso["y"] - 176 - step * 6)
                settle(0.016)
            page.mouse.up(button="left")
            settle(0.12)
            shot("03_throw", "3. In the air after the throw")
            flying = bounds()
            checks["throw_moves_boop"] = flying["cx"] > lifted["cx"] + 60
            settle(1.6)
            landed = metrics()
            checks["throw_released"] = landed["markersCount"] == 0
            checks["throw_hit_events"] = landed["eventsCount"] > events_before
            shot("04_after_throw", "4. After the wall")

            # ---- pin: place, hold against flipped gravity, remove -----------------------------
            checks["reset_2_ok"] = bool(command({"cmd": "reset"}).get("ok"))
            settle(1.0)
            page.evaluate(f"() => window.__squishy.selectTool({TOOL_PIN})")
            head = part(bounds(), "head")
            page.mouse.click(head["x"], head["y"])
            try:
                page.wait_for_function("() => window.__squishy.getMetrics().markersCount >= 1", timeout=1500)
            except Exception:
                pass
            checks["pin_placed"] = metrics()["markersCount"] == 1
            checks["gravity_flip_ok"] = bool(command({"cmd": "set_gravity", "mode": "flip"}).get("ok"))
            settle(2.0)
            hung = bounds()
            head_now = part(hung, "head")
            checks["pin_holds"] = abs(head_now["y"] - head["y"]) < 70 and abs(head_now["x"] - head["x"]) < 70
            shot("05_pin_flip", "5. Pinned by the head, gravity up")
            page.mouse.click(head["x"], head["y"])                # a click on the nail removes it
            settle(1.5)
            checks["pin_removed"] = metrics()["markersCount"] == 0
            checks["falls_up_when_free"] = bounds()["cy"] < hung["cy"] - 40
            shot("06_pin_removed", "6. Nail out: Boop on the ceiling")
            checks["gravity_normal_ok"] = bool(command({"cmd": "set_gravity", "mode": "normal"}).get("ok"))
            settle(1.2)

            # ---- preset change, live --------------------------------------------------------------
            checks["reset_3_ok"] = bool(command({"cmd": "reset"}).get("ok"))
            settle(0.8)
            reply = command({"cmd": "set_preset", "preset": 0})
            settle(0.4)
            bodies = metrics()["bodies"]
            checks["preset_jelly"] = bool(reply.get("ok")) and bool(bodies) and bodies[0].get("preset") == 0
            page.evaluate(f"() => window.__squishy.selectTool({TOOL_GRAB})")
            torso = part(bounds(), "torso")
            page.mouse.move(torso["x"], torso["y"])
            page.mouse.down(button="left")
            for step in range(1, 9):
                page.mouse.move(torso["x"] - step * 10, torso["y"] - step * 20)
                settle(0.04)
            shot("07_jelly_grab", "7. Jelly, held")
            page.mouse.up(button="left")
            settle(1.0)
            refused = command({"cmd": "set_preset", "preset": 2})   # Rubber is not valid at the frame budget
            checks["preset_rubber_refused"] = not refused.get("ok")
            reply = command({"cmd": "set_preset", "preset": 1})
            settle(0.4)
            bodies = metrics()["bodies"]
            checks["preset_gummy"] = bool(reply.get("ok")) and bool(bodies) and bodies[0].get("preset") == 1
            shot("08_gummy", "8. Gummy again")

            # ---- a play session for the latency and the frame time ---------------------------
            for round_index in range(args.rounds):
                command({"cmd": "reset"})
                settle(0.6)
                torso = part(bounds(), "torso")
                page.mouse.move(torso["x"], torso["y"])
                page.mouse.down(button="left")
                side = 1 if round_index % 2 == 0 else -1
                for step in range(1, 31):
                    page.mouse.move(torso["x"] + side * step * 9, torso["y"] - min(step, 12) * 16)
                    settle(0.016)
                page.mouse.up(button="left")
                settle(1.2)
            shot("09_end", "9. End of the session")
            final = metrics()
            notes.update(latency_ms_p50=final["latencyMsP50"], latency_ms_p95=final["latencyMsP95"],
                         latency_samples=final["latencySamples"], frame_ms_p50=final["frameMsP50"],
                         frame_ms_p95=final["frameMsP95"], frame_samples=final["frameMsSamples"],
                         server_stats=final.get("serverStats"), renderer=renderer)
            checks["latency_p50"] = final["latencySamples"] > 0 and final["latencyMsP50"] <= LATENCY_P50_MAX
            checks["latency_p95"] = final["latencySamples"] > 0 and final["latencyMsP95"] <= LATENCY_P95_MAX
            checks["frame_p95"] = final["frameMsSamples"] > 0 and final["frameMsP95"] <= FRAME_P95_MAX + CLOCK_ROUNDING
            hook_errors = page.evaluate("() => window.__squishy.consoleErrors")
            checks["no_console_error"] = not console_errors and not page_errors and not hook_errors
            notes.update(console_errors=console_errors[:10], page_errors=page_errors[:10], hook_errors=hook_errors[:10])
            browser.close()
        make_contact_sheet(frames, OUT_DIR / "filmstrip_m1_nedo.png", cols=3)
        status = 0 if all(checks.values()) else 1
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except Exception:
                server.kill()
        report = {"tool": "e2e-nedo-1", "status": "pass" if status == 0 else "fail", "checks": checks, "notes": notes,
                  "server_start": start, "url_given": bool(args.url)}
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / (args.name + ".json")).write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    for name, ok in checks.items():
        print(f"[e2e] {'ok  ' if ok else 'FAIL'} {name}")
    print(f"[e2e] latency p50 {notes.get('latency_ms_p50')} ms, p95 {notes.get('latency_ms_p95')} ms "
          f"({notes.get('latency_samples')} samples); frame p95 {notes.get('frame_ms_p95')} ms")
    print(f"[e2e] {'PASS' if status == 0 else 'FAIL'}: runs/e2e_nedo/{args.name}.json")
    return status


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--url", default="", help="a server that runs already")
    parser.add_argument("--port", type=int, default=47811)
    parser.add_argument("--headed", action="store_true", help="a visible window (the gate mode on Windows)")
    parser.add_argument("--cold", action="store_true", help="start the server with empty kernel caches")
    parser.add_argument("--start-timeout", type=float, default=900.0)
    parser.add_argument("--rounds", type=int, default=8, help="grab-and-throw rounds for the latency and the frame time")
    parser.add_argument("--name", default="e2e_nedo")
    parser.add_argument("--start-only", action="store_true", help="measure the start of the server and stop")
    args = parser.parse_args(argv)
    if args.start_only:
        server, start = start_server(args.port, args.cold, args.start_timeout)
        server.terminate()
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / (args.name + "_start.json")).write_text(json.dumps(start, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(start, indent=1))
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
