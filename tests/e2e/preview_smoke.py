#!/usr/bin/env python3
"""Headless proof run of the static web preview (dist/preview/).

Serves the built folder from a sub-path with a plain static file server (as
GitHub Pages does), opens it in headless Chromium (SwiftShader software
rendering), waits for "ready", grabs and throws Boop with the mouse, pulls
the bowling ball slingshot far past the sane speed with the mouse (the absurd
aim must show no number and no money), then drags Boop with one finger on a
touch screen (--no-touch skips that part). Records the time to ready, the
tick cost in the worker, the frames per second and the console errors of the
page and of its workers.

Results: tests/e2e/out/preview_smoke.json and screenshots in tests/e2e/out/.
Needs internet access: the page loads Pyodide from cdn.jsdelivr.net.

Usage:
    python scripts/build_preview.py
    python tests/e2e/preview_smoke.py [--dist dist/preview] [--prefix /squishy-studio/] [--no-touch]
Exit code 0 when every check passes.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT_DIR = REPO_ROOT / "tests" / "e2e" / "out"
BENCH_FLAG = REPO_ROOT / "runs" / "BENCH_ACTIVE"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".py": "text/plain; charset=utf-8",
    ".npz": "application/octet-stream",
    ".bin": "application/octet-stream",
    ".wasm": "application/wasm",
}


def bench_is_fresh() -> bool:
    try:
        return (time.time() - BENCH_FLAG.stat().st_mtime) < 300
    except FileNotFoundError:
        return False


class SubPathHandler(http.server.SimpleHTTPRequestHandler):
    """Serves `directory` under `prefix` only; every other path is 404."""

    prefix = "/"

    def __init__(self, *args: Any, directory: str, **kwargs: Any) -> None:
        super().__init__(*args, directory=directory, **kwargs)

    def translate_path(self, path: str) -> str:
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if not clean.startswith(self.prefix):
            return str(Path(self.directory) / "__outside_prefix__")
        return super().translate_path("/" + clean[len(self.prefix):])

    def guess_type(self, path: Any) -> str:
        return MIME.get(Path(str(path)).suffix.lower(), "application/octet-stream")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


def serve(dist: Path, prefix: str) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(SubPathHandler, directory=str(dist))
    SubPathHandler.prefix = prefix
    http.server.ThreadingHTTPServer.request_queue_size = 64
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO_ROOT / "dist" / "preview")
    ap.add_argument("--prefix", default="/squishy-studio/")
    ap.add_argument("--ready-timeout-s", type=float, default=240.0)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--no-touch", action="store_true", help="desktop only: skip the phone-sized touch page")
    args = ap.parse_args(argv)

    if bench_is_fresh():
        print("runs/BENCH_ACTIVE is fresh: no browser on this PC now.", file=sys.stderr)
        return 2
    dist = args.dist.resolve()
    if not (dist / "index.html").is_file():
        print(f"{dist} has no index.html: run scripts/build_preview.py first.", file=sys.stderr)
        return 2
    prefix = "/" + args.prefix.strip("/") + "/"
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    httpd, port = serve(dist, prefix)
    url = f"http://127.0.0.1:{port}{prefix}"
    report: dict[str, Any] = {"url_path": prefix, "checks": {}}
    console: list[dict[str, str]] = []
    failed_requests: list[str] = []

    def on_console(source: str):
        def _h(msg: Any) -> None:
            console.append({"source": source, "type": msg.type, "text": msg.text[:500]})

        return _h

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=not args.headed,
                args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
            )
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            page = context.new_page()
            page.on("console", on_console("page"))
            page.on("pageerror", lambda e: console.append({"source": "page", "type": "pageerror", "text": str(e)[:500]}))
            page.on("worker", lambda w: w.on("console", on_console("worker")))
            page.on(
                "requestfailed",
                lambda r: failed_requests.append(f"{r.url} {r.failure}"),
            )
            page.on(
                "response",
                lambda r: failed_requests.append(f"{r.url} HTTP {r.status}") if r.status >= 400 else None,
            )

            t0 = time.perf_counter()
            page.goto(url, wait_until="load")
            try:
                page.wait_for_function(
                    "() => window.__squishy && window.__squishy.connectionState === 'ready'",
                    timeout=int(args.ready_timeout_s * 1000),
                    polling=100,
                )
            except Exception:
                diag: dict[str, Any] = {"console": console[-40:], "failed_requests": failed_requests}
                for key, fn in (
                    ("loading_detail", lambda: page.inner_text("#loading-detail", timeout=3000)),
                    ("loading_pct", lambda: page.inner_text("#loading-pct", timeout=3000)),
                    ("screenshot", lambda: page.screenshot(path=str(OUT_DIR / "preview_not_ready.png"), timeout=5000) and "saved"),
                ):
                    try:
                        diag[key] = fn()
                    except Exception as exc:  # the page may be stuck
                        diag[key] = f"unavailable: {type(exc).__name__}"
                (OUT_DIR / "preview_smoke.json").write_text(json.dumps(diag, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(diag, indent=2))
                return 1
            report["time_to_ready_s_wall"] = round(time.perf_counter() - t0, 2)
            page.wait_for_function("() => window.__squishyPreview.readyMs !== null", timeout=20000)
            pv = page.evaluate(
                "() => ({open: window.__squishyPreview.socketOpenMs, ready: window.__squishyPreview.readyMs})"
            )
            report["page_socket_open_s"] = round(pv["open"] / 1000, 2)
            report["page_time_to_ready_s"] = round(pv["ready"] / 1000, 2)
            report["label_text"] = page.inner_text("#preview-standin")
            report["label_visible"] = page.is_visible("#preview-standin")
            hello = page.evaluate("() => window.__squishy.getMetrics()")
            report["n_verts"] = hello["nVerts"]

            # Let it settle, then screenshot.
            page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT_DIR / "preview_ready.png"))

            # Frames per second of the page (rAF) over 3 s.
            fps = page.evaluate(
                """() => new Promise((res) => {
                    let n = 0; const t0 = performance.now();
                    function f(t) { n++; if (t - t0 < 3000) requestAnimationFrame(f); else res(n * 1000 / (t - t0)); }
                    requestAnimationFrame(f);
                })"""
            )
            report["page_fps_idle"] = round(fps, 1)

            # Grab Boop by the torso and throw it up and to the right.
            bounds = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
            torso = bounds["parts"].get("torso") or {"x": bounds["cx"], "y": bounds["cy"]}
            start_cy = bounds["cy"]
            start_cx = bounds["cx"]
            snaps_before = page.evaluate("() => window.__squishy.getMetrics().snapshotsReceived")
            page.mouse.move(torso["x"], torso["y"])
            page.mouse.down()
            page.wait_for_timeout(150)
            markers_during = 0
            min_cy_during = start_cy
            for i in range(1, 21):
                page.mouse.move(torso["x"] + 6 * i, torso["y"] - 9 * i)
                page.wait_for_timeout(30)
                m = page.evaluate("() => window.__squishy.getMetrics()")
                markers_during = max(markers_during, m["markersCount"])
                b = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                if b:
                    min_cy_during = min(min_cy_during, b["cy"])
            page.screenshot(path=str(OUT_DIR / "preview_grab.png"))
            # Fast flick, then release (throw).
            for i in range(1, 6):
                page.mouse.move(torso["x"] + 120 + 40 * i, torso["y"] - 180 - 30 * i)
                page.wait_for_timeout(12)
            page.mouse.up()
            peak_dx = 0.0
            t_throw = time.perf_counter()
            fps_samples = page.evaluate(
                """() => new Promise((res) => {
                    let n = 0; const t0 = performance.now();
                    function f(t) { n++; if (t - t0 < 2000) requestAnimationFrame(f); else res(n * 1000 / (t - t0)); }
                    requestAnimationFrame(f);
                })"""
            )
            report["page_fps_during_throw"] = round(fps_samples, 1)
            b_after = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
            if b_after:
                peak_dx = b_after["cx"] - start_cx
            page.screenshot(path=str(OUT_DIR / "preview_thrown.png"))
            report["throw_wait_s"] = round(time.perf_counter() - t_throw, 2)
            snaps_after = page.evaluate("() => window.__squishy.getMetrics().snapshotsReceived")

            report["grab_markers_seen"] = markers_during
            report["boop_lift_px_during_grab"] = round(start_cy - min_cy_during, 1)
            report["boop_dx_px_after_throw"] = round(peak_dx, 1)
            report["snapshots_during_test"] = snaps_after - snaps_before

            # Worker tick cost (last few one-second windows).
            page.wait_for_timeout(1500)
            perf = page.evaluate("() => window.__squishyPreview.perfHistory")
            report["worker_perf_windows"] = len(perf)
            if perf:
                last = perf[-5:]
                report["worker_tick_ms_mean"] = round(sum(w["tick_ms_mean"] for w in last) / len(last), 2)
                report["worker_tick_ms_p95"] = round(max(w["tick_ms_p95"] for w in last), 2)
                report["worker_py_tick_ms_mean"] = round(sum(w["py_tick_ms_mean"] for w in last) / len(last), 2)
                report["worker_ticks_per_s"] = round(sum(w["ticks_per_s"] for w in last) / len(last), 1)
                report["worker_tick_hz"] = last[-1]["tick_hz"]
            # The bowling ball slingshot, pulled 500 px with the mouse: far past the sane
            # speed (docs/MVP.md, no felt caps). The aim shows the danger, with no number.
            page.wait_for_timeout(2500)
            page.evaluate("() => window.__squishy.selectTool(5)")
            sb = page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
            st = sb["parts"].get("torso") or {"x": sb["cx"], "y": sb["cy"]}
            page.mouse.move(st["x"], st["y"])
            page.mouse.down()
            for i in range(1, 26):
                page.mouse.move(st["x"] - 20 * i, st["y"] + 2 * i)
                page.wait_for_timeout(16)
            page.wait_for_timeout(300)
            page.screenshot(path=str(OUT_DIR / "preview_sling_pull.png"))
            report["sling_pull_text"] = page.evaluate(
                r"""() => Array.from(document.querySelectorAll('body *'))
                    .filter((el) => el.offsetParent !== null && el.children.length === 0)
                    .map((el) => el.textContent.trim())
                    .filter((t) => /\d+(\.\d+)?\s*m\/s/.test(t))"""
            )
            page.mouse.up()
            page.wait_for_timeout(1200)
            page.screenshot(path=str(OUT_DIR / "preview_sling_hit.png"))
            page.wait_for_timeout(4000)
            page.screenshot(path=str(OUT_DIR / "preview_sling_after.png"))
            report["money_text_on_page"] = page.evaluate(
                r"() => (document.body.innerText.match(/[$\u00a2\u20ac]\s*\d|\d\s*\u00a2|\bcoins?\b|\bmoney\b/gi) || [])"
            )
            page.evaluate("() => window.__squishy.selectTool(0)")
            client_errors = page.evaluate("() => window.__squishy.consoleErrors")
            report["client_console_errors"] = client_errors
            page.close()

            if not args.no_touch:
                # Touch: a phone-sized page, one finger drags Boop.
                touch_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, device_scale_factor=2
                )
                tpage = touch_ctx.new_page()
                tpage.on("console", on_console("touch-page"))
                tpage.on("pageerror", lambda e: console.append({"source": "touch-page", "type": "pageerror", "text": str(e)[:500]}))
                tpage.on("worker", lambda w: w.on("console", on_console("touch-worker")))
                tpage.goto(url, wait_until="load")
                tpage.wait_for_function(
                    "() => window.__squishy && window.__squishy.connectionState === 'ready'",
                    timeout=int(args.ready_timeout_s * 1000),
                    polling=100,
                )
                tpage.wait_for_timeout(2000)
                tb = tpage.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                tt = tb["parts"].get("torso") or {"x": tb["cx"], "y": tb["cy"]}
                cdp = touch_ctx.new_cdp_session(tpage)

                def touch(kind: str, x: float, y: float) -> None:
                    pts = [] if kind == "touchEnd" else [{"x": x, "y": y, "id": 1}]
                    cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": pts})

                touch("touchStart", tt["x"], tt["y"])
                tpage.wait_for_timeout(120)
                t_markers = 0
                t_min_cy = tb["cy"]
                for i in range(1, 16):
                    touch("touchMove", tt["x"] + 4 * i, tt["y"] - 10 * i)
                    tpage.wait_for_timeout(30)
                    t_markers = max(t_markers, tpage.evaluate("() => window.__squishy.getMetrics().markersCount"))
                    b = tpage.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
                    if b:
                        t_min_cy = min(t_min_cy, b["cy"])
                tpage.screenshot(path=str(OUT_DIR / "preview_touch_drag.png"))
                touch("touchEnd", 0, 0)
                tpage.wait_for_timeout(1500)
                tpage.screenshot(path=str(OUT_DIR / "preview_touch_after.png"))
                report["touch_grab_markers_seen"] = t_markers
                report["touch_boop_lift_px"] = round(tb["cy"] - t_min_cy, 1)
                report["touch_label_visible"] = tpage.is_visible("#preview-standin")
                report["touch_client_console_errors"] = tpage.evaluate("() => window.__squishy.consoleErrors")
                touch_ctx.close()
            browser.close()
    finally:
        httpd.shutdown()

    errors = [c for c in console if c["type"] in ("error", "pageerror")]
    report["console_errors"] = errors
    report["console_error_count"] = len(errors)
    report["console_warnings"] = [c for c in console if c["type"] == "warning"][:20]
    report["failed_requests"] = failed_requests
    checks = {
        "ready": True,
        "label_visible": bool(report.get("label_visible")) and "stand-in" in report.get("label_text", ""),
        "grab_marker_seen": report.get("grab_markers_seen", 0) > 0,
        "boop_lifted_by_mouse": report.get("boop_lift_px_during_grab", 0) > 20,
        "worker_ticking": report.get("worker_ticks_per_s", 0) > 30,
        "zero_console_errors": report["console_error_count"] == 0
        and not report.get("client_console_errors")
        and not report.get("touch_client_console_errors"),
        "no_failed_requests": not failed_requests,
        "no_speed_number_on_the_aim": report.get("sling_pull_text") == [],
        "no_money_on_the_page": report.get("money_text_on_page") == [],
    }
    if not args.no_touch:
        checks["touch_grab_marker_seen"] = report.get("touch_grab_markers_seen", 0) > 0
        checks["boop_lifted_by_touch"] = report.get("touch_boop_lift_px", 0) > 20
    report["checks"] = checks
    (OUT_DIR / "preview_smoke.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("console_warnings",)}, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
