#!/usr/bin/env python3
"""Desktop browser check of the room builder on the static web preview.

For each desktop size (1280x720 and 1920x1080), in headless Chromium:

1. Open the preview and wait for "ready".
2. Click Build. Click the 8x width and the 3x ceiling.
3. With the mouse: draw a plank, click a peg, draw a spike board (PIECES, keys 1 to
   3). Put a bounce pad and a fan from the TOYS tiles on the floor. Drag the plank to
   move it. Right-click the peg to remove it.
4. Scroll along the hall with the mouse wheel. Record the highest view speed.
5. Put more pieces (the test hook) to 30 and measure the frame rate.
6. Reload the page: the room size and the 30 pieces come back.

Fails on a console error (page or worker), a failed request, or a wrong count.
Results: tests/e2e/out/room_build_desktop.json and screenshots in tests/e2e/out/.
Needs internet access: the page loads Pyodide from cdn.jsdelivr.net.
The frame rate under software rendering (SwiftShader, the default) is not the
frame rate on a GPU. --gpu uses hardware rendering. The JSON names the renderer.

Usage:
    python scripts/build_preview.py --out dist/preview_build
    python tests/e2e/room_build_desktop.py --dist dist/preview_build
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview_smoke import OUT_DIR, REPO_ROOT, bench_is_fresh, serve  # noqa: E402

SIZES = ((1280, 720), (1920, 1080))
FPS_JS = """() => new Promise((res) => {
    let n = 0; const t0 = performance.now();
    function f(t) { n++; if (t - t0 < 3000) requestAnimationFrame(f); else res(n * 1000 / (t - t0)); }
    requestAnimationFrame(f);
})"""


def run_size(p: Any, url: str, w: int, h: int, timeout_s: float, headed: bool, gpu: bool) -> dict[str, Any]:
    rep: dict[str, Any] = {"size": f"{w}x{h}", "checks": {}}
    console: list[dict[str, str]] = []
    failed: list[str] = []

    def on_console(source: str):
        def _h(msg: Any) -> None:
            console.append({"source": source, "type": msg.type, "text": msg.text[:400]})

        return _h

    soft = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    hard = ["--use-gl=angle", "--use-angle=d3d11", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]
    browser = p.chromium.launch(headless=not headed, args=hard if gpu else soft)
    context = browser.new_context(viewport={"width": w, "height": h})
    page = context.new_page()
    page.on("console", on_console("page"))
    page.on("pageerror", lambda e: console.append({"source": "page", "type": "pageerror", "text": str(e)[:400]}))
    page.on("worker", lambda wk: wk.on("console", on_console("worker")))
    page.on("requestfailed", lambda r: failed.append(f"{r.url} {r.failure}"))
    page.on("response", lambda r: failed.append(f"{r.url} HTTP {r.status}") if r.status >= 400 else None)

    def ready() -> None:
        page.wait_for_function(
            "() => window.__squishy && window.__squishy.connectionState === 'ready' && window.__squishyBuild"
            " && window.__squishyBuild.getState().room",
            timeout=int(timeout_s * 1000),
            polling=200,
        )

    def st() -> dict[str, Any]:
        return page.evaluate("() => window.__squishyBuild.getState()")

    def scr(x: float, y: float) -> tuple[float, float]:
        s = page.evaluate("([x, y]) => window.__squishyBuild.screenAt(x, y)", [x, y])
        return float(s["x"]), float(s["y"])

    def wait_pieces(n: int) -> None:
        page.wait_for_function(f"() => window.__squishyBuild.getState().pieces.length === {n}", timeout=15000)

    def drag(a: tuple[float, float], b: tuple[float, float], steps: int = 8) -> None:
        page.mouse.move(*a)
        page.mouse.down()
        for i in range(1, steps + 1):
            page.mouse.move(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            page.wait_for_timeout(25)
        page.mouse.up()

    def click(a: tuple[float, float], button: str = "left") -> None:
        page.mouse.click(a[0], a[1], button=button)

    t0 = time.perf_counter()
    page.goto(url, wait_until="load")
    ready()
    rep["time_to_ready_s"] = round(time.perf_counter() - t0, 1)
    rep["renderer"] = page.evaluate(
        """() => { try { const c = document.createElement('canvas').getContext('webgl2');
        const d = c.getExtension('WEBGL_debug_renderer_info');
        return d ? c.getParameter(d.UNMASKED_RENDERER_WEBGL) : 'unknown'; } catch (e) { return 'unknown'; } }"""
    )
    page.wait_for_timeout(1500)

    # 1. Build mode and the room size.
    page.click('.tool-btn[data-tool-name="build"]')
    page.wait_for_function("() => window.__squishyBuild.getState().building === true", timeout=5000)
    page.click('.tool-btn[data-width="8"]')
    page.wait_for_function(
        "() => { const r = window.__squishyBuild.getState().room; return r && (r.max[0] - r.min[0]) > 19 }",
        timeout=15000,
    )
    page.click('.tool-btn[data-height="3"]')
    page.wait_for_function(
        "() => { const r = window.__squishyBuild.getState().room; return r && (r.max[1] - r.min[1]) > 4.4 }",
        timeout=15000,
    )
    s = st()
    rep["room_after_size"] = s["room"]
    rep["view_window"] = s["view"]
    rep["checks"]["room_8x_3x"] = True

    # 2. Pieces with the mouse (keys 1 to 3 choose the kind). The pad and the fan come from
    # the toy box (the TOYS tiles): the room has one of each (2026-12-08).
    page.keyboard.press("1")
    drag(scr(-0.9, 0.55), scr(0.1, 0.75))  # plank
    wait_pieces(1)
    page.keyboard.press("2")
    click(scr(0.55, 1.0))  # peg
    wait_pieces(2)
    page.keyboard.press("3")
    drag(scr(-1.0, 1.25), scr(-0.3, 1.25))  # spike board
    wait_pieces(3)
    page.click("#btn-room-toy-pad")
    click(scr(0.6, 0.15))  # the bounce pad, on the floor
    wait_pieces(4)
    page.click("#btn-room-toy-fan")
    click(scr(-0.6, 0.15))  # the fan, on the floor, blowing up
    wait_pieces(5)
    kinds = sorted(p_["kind"] for p_ in st()["pieces"])
    rep["kinds_placed"] = kinds
    rep["checks"]["five_kinds_by_mouse"] = kinds == sorted(["plank", "peg", "spikes", "pad", "fan"])
    page.mouse.move(w * 0.5, h * 0.2)
    page.wait_for_timeout(800)
    page.screenshot(path=str(OUT_DIR / f"room_build_{w}x{h}_pieces.png"))

    # Move the plank: drag its middle up by 0.3 m.
    plank = next(p_ for p_ in st()["pieces"] if p_["kind"] == "plank")
    y0 = plank["pos"][1]
    drag(scr(plank["pos"][0], plank["pos"][1]), scr(plank["pos"][0], plank["pos"][1] + 0.3), steps=10)
    page.wait_for_timeout(600)
    plank2 = next(p_ for p_ in st()["pieces"] if p_["id"] == plank["id"])
    rep["plank_moved_m"] = round(plank2["pos"][1] - y0, 3)
    rep["checks"]["drag_moves_a_piece"] = abs(plank2["pos"][1] - y0 - 0.3) < 0.05

    # Remove the peg with a right-click.
    peg = next(p_ for p_ in st()["pieces"] if p_["kind"] == "peg")
    click(scr(peg["pos"][0], peg["pos"][1]), button="right")
    wait_pieces(4)
    rep["checks"]["right_click_removes"] = all(p_["kind"] != "peg" for p_ in st()["pieces"])

    # 3. The wheel moves the view along the hall.
    page.mouse.move(w * 0.5, h * 0.45)
    x_before = st()["scroll"]["x"]
    for _ in range(6):
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(60)
    page.wait_for_timeout(2500)
    sc = st()["scroll"]
    rep["scroll_after_wheel"] = {k: round(v, 3) if isinstance(v, float) else v for k, v in sc.items()}
    view_w = st()["view"]["w"]
    rep["checks"]["wheel_scrolls"] = sc["x"] > x_before + 1.0
    # The manual speed limit: 3 view widths per second (client/src/side_scroll_logic.js).
    rep["checks"]["scroll_speed_in_limit"] = sc["peakSpeed"] <= 3.0 * view_w + 1e-6
    page.screenshot(path=str(OUT_DIR / f"room_build_{w}x{h}_scrolled.png"))

    # 4. Thirty pieces in the full hall, then the frame rate in play mode (the view follows Boop).
    page.evaluate(
        """() => {
            const b = window.__squishyBuild;
            const kinds = ['plank', 'peg', 'spikes', 'pad', 'fan'];
            const have = b.getState().pieces.length;
            for (let i = have; i < 30; i++) {
                const k = kinds[i % 5];
                const x = -9.0 + (i * 0.61) % 18.0;
                const y = 0.35 + ((i * 0.37) % 3.8);
                b.place({ kind: k, pos: [x, y], angle: (i % 3) * 0.4 - 0.4, length: k === 'peg' ? 0 : (k === 'fan' ? 0.24 : 0.8) });
            }
        }"""
    )
    wait_pieces(30)
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_function("() => window.__squishyBuild.getState().building === false", timeout=5000)
    page.evaluate("() => window.__squishyBuild.follow()")
    page.wait_for_timeout(2500)
    rep["fps_30_pieces_full_hall"] = round(page.evaluate(FPS_JS), 1)
    page.screenshot(path=str(OUT_DIR / f"room_build_{w}x{h}_30.png"))
    perf = page.evaluate("() => (window.__squishyPreview && window.__squishyPreview.perfHistory) || []")
    if perf:
        rep["worker_perf_last"] = perf[-3:]

    # 5. A reload restores the room and the pieces.
    saved = st()["saved"]
    rep["save_bytes"] = len(saved or "")
    page.reload(wait_until="load")
    ready()
    page.wait_for_function("() => window.__squishyBuild.getState().pieces.length === 30", timeout=30000)
    s = st()
    rep["after_reload"] = {"room": s["room"], "pieces": len(s["pieces"])}
    rep["checks"]["reload_restores"] = (s["room"]["max"][0] - s["room"]["min"][0]) > 19 and len(s["pieces"]) == 30

    # Clear all (two clicks) empties the room and the save.
    page.click('.tool-btn[data-tool-name="build"]')
    page.wait_for_timeout(300)
    page.click("text=Clear all")
    page.click("text=Click again to clear")
    wait_pieces(0)
    rep["checks"]["clear_all"] = True

    errors = [c for c in console if c["type"] in ("error", "pageerror")]
    rep["console_errors"] = errors
    rep["failed_requests"] = failed
    rep["checks"]["no_console_errors"] = not errors
    rep["checks"]["no_failed_requests"] = not failed
    context.close()
    browser.close()
    return rep


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO_ROOT / "dist" / "preview_build")
    ap.add_argument("--prefix", default="/squishy-studio/")
    ap.add_argument("--ready-timeout-s", type=float, default=240.0)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--gpu", action="store_true", help="hardware rendering (Windows: ANGLE on D3D11) for the frame rate")
    ap.add_argument("--out-name", default="room_build_desktop.json")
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
    reports: list[dict[str, Any]] = []
    ok = True
    try:
        with sync_playwright() as p:
            for w, h in SIZES:
                try:
                    rep = run_size(p, url, w, h, args.ready_timeout_s, args.headed, args.gpu)
                except Exception as exc:  # report the step that failed
                    rep = {"size": f"{w}x{h}", "error": f"{type(exc).__name__}: {str(exc)[:600]}"}
                reports.append(rep)
                ok = ok and "error" not in rep and all(rep.get("checks", {}).values())
    finally:
        httpd.shutdown()
    out = {"ok": ok, "sizes": reports}
    (OUT_DIR / args.out_name).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
