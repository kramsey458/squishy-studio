#!/usr/bin/env python3
"""A recording of the player's size and strength in the play room, and throws that hit.

The owner (2026-12-07): "i want some ability to scale/control the size and magnitude of
forces for like fans. i now ball can control force but size would be nice. also aiming in
a 3d space is hard sometimes and it misses boop when i would expect a collision".

The script starts the server (the CPU stand-in, ``--test-commands``), opens the page in
headless Chromium at 1280x720 with a video recording, and plays as a player would, with the
real mouse:

1. Build: a room twice as wide. A fan from the TOYS tiles on the floor (a click).
2. Boop above the fan. The fan's size grip (the square) is dragged out: the fan and its air
   grow (size 3). Then its arrow tip is dragged out: a storm pins Boop to the ceiling.
3. The arrow is pulled back in: the storm stops and Boop drops. Boop then stands on the
   floor beside the fan.
4. Ball: the size slider to the far right (a boulder). A slingshot at Boop.
5. Ball at size 1: slingshots at Boop, who moves after each hit, aimed at the drawn Boop as
   a player does.

A hit is what the server says: an ``impact`` event of Boop with the prop. ffmpeg cuts the
page's load and writes an MP4. The headless browser renders with SwiftShader on the CPU: the
video's frame rate is lower than a GPU's.

``--check``: no video. At 1280x720 and at 1920x1080: 30 pieces of all sizes and powers in a
full hall, the frame rate in play, the console errors, and a drag of the size slider to its
largest while the tool bar renders again.

Usage:
    python tests/e2e/room_tune_record.py [--out tests/e2e/out/room_tune_record]
    python tests/e2e/room_tune_record.py --check
Writes room_tune.mp4 and report.json in --out (--check: check.json).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(E2E_DIR))

from aim_hits import AIM_PARTS, BALL, Page, aim_now, free_port, prop_hit, start_server  # noqa: E402

REPO_ROOT = E2E_DIR.parent.parent
FPS_JS = """() => new Promise((res) => {
    let n = 0; const t0 = performance.now();
    function f(t) { n++; if (t - t0 < 3000) requestAnimationFrame(f); else res(n * 1000 / (t - t0)); }
    requestAnimationFrame(f);
})"""
SOFT = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]


class Rec:
    def __init__(self, page: Any) -> None:
        self.page = page
        self.pg = Page(page)
        self.t0 = time.time()
        self.timeline: list[dict[str, Any]] = []

    def mark(self, what: str) -> None:
        self.timeline.append({"t": round(time.time() - self.t0, 2), "what": what})

    def st(self) -> dict[str, Any]:
        return self.page.evaluate("() => window.__squishyBuild.getState()")

    def scr(self, x: float, y: float) -> tuple[float, float]:
        s = self.page.evaluate("([x, y]) => window.__squishyBuild.screenAt(x, y)", [x, y])
        return float(s["x"]), float(s["y"])

    def handles(self, pid: int, extra: dict[str, float] | None = None) -> list[Any]:
        return self.page.evaluate("([i, e]) => window.__squishyBuild.handles(i, e)", [pid, extra])

    def drag(self, a: tuple[float, float], b: tuple[float, float], steps: int = 24, ms: int = 40) -> None:
        self.page.mouse.move(*a)
        self.page.wait_for_timeout(250)
        self.page.mouse.down()
        for i in range(1, steps + 1):
            self.page.mouse.move(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            self.page.wait_for_timeout(ms)
        self.page.mouse.up()

    def piece(self, pid: int) -> dict[str, Any]:
        return next(p for p in self.st()["pieces"] if p["id"] == pid)

    def boop_y(self) -> float:
        b = self.page.evaluate("() => window.__squishy.getBodyScreenBounds(0)")
        return float(b["cy"])


def wait_ready(page: Any) -> None:
    page.wait_for_function(
        "() => window.__squishy && window.__squishy.connectionState === 'ready' && window.__squishyBuild"
        " && window.__squishyBuild.getState().room",
        timeout=60000,
    )


def boop_centre(r: Rec) -> list[float]:
    """Boop's centre (world) from the drawn surface."""
    surf = r.pg.surface(6)
    n = max(1, len(surf))
    return [sum(p["w"][i] for p in surf) / n for i in range(3)]


def throw_at_boop(r: Rec, parts: list[str], vw: int, vh: int, part: str, pull_px: float) -> dict[str, Any]:
    """A slingshot of the active prop: a press on the drawn Boop (read at the press), a pull down."""
    page = r.page
    ap = aim_now(r.pg, part, parts, vw, vh)
    if ap is None:
        return {"part": part, "skipped": True}
    since = r.pg.frames()["last"]
    sx, sy = ap["screen"]
    page.mouse.move(sx, sy)
    page.mouse.down()
    steps = 14
    for i in range(1, steps + 1):
        page.mouse.move(sx - 0.35 * pull_px * i / steps, sy + pull_px * i / steps)
        page.wait_for_timeout(30)
    st = r.pg.ev("() => window.__squishy.getSlingshotState()") or {}
    page.wait_for_timeout(250)  # the player looks at the aim line
    page.mouse.up()
    hit, _f = prop_hit(r.pg, since, wait_ms=1800)
    return {"part": part, "pull_px": pull_px, "line_shows_hit": bool(st.get("hitBoop")), "hit": hit,
            "speed": round(float(st.get("speed") or 0.0), 1)}


def record(args: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    vid_dir = out / "video"
    shutil.rmtree(vid_dir, ignore_errors=True)
    w, h = 1280, 720
    port = free_port()
    server = start_server(port, args.python)
    rep: dict[str, Any] = {"size": f"{w}x{h}", "console_errors": [], "throws": []}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=SOFT)
            ctx = browser.new_context(viewport={"width": w, "height": h}, record_video_dir=str(vid_dir),
                                      record_video_size={"width": w, "height": h})
            page = ctx.new_page()
            errs: list[str] = rep["console_errors"]
            page.on("console", lambda m: errs.append(m.text[:300]) if m.type == "error" else None)
            page.on("pageerror", lambda e: errs.append(str(e)[:300]))
            t_open = time.time()
            page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
            wait_ready(page)
            page.wait_for_timeout(1500)
            r = Rec(page)
            rep["load_s"] = round(time.time() - t_open, 2)
            parts = list(r.pg.ev("() => (window.__squishy.hello && window.__squishy.hello.parts) || []") or []) or list(AIM_PARTS)
            r.mark("ready")

            # 1. Build: a larger room and a fan on the floor.
            page.click('.tool-btn[data-tool-name="build"]')
            page.wait_for_function("() => window.__squishyBuild.getState().building === true", timeout=5000)
            page.click('.tool-btn[data-width="2"]')
            page.wait_for_function("() => { const r = window.__squishyBuild.getState().room; return r && (r.max[0] - r.min[0]) > 4.5 }", timeout=15000)
            page.wait_for_timeout(800)
            r.pg.cmd({"cmd": "test_place", "body": 0, "pos": [0.9, 0.0, 0.0], "rest": True})
            page.click("#btn-room-toy-fan")  # the room's one fan: the toy box (2026-12-08)
            page.mouse.click(*r.scr(-0.9, 0.1))
            page.wait_for_function("() => window.__squishyBuild.getState().pieces.length === 1", timeout=10000)
            fan = r.st()["pieces"][0]
            fid = int(fan["id"])
            page.wait_for_function(f"() => window.__squishyBuild.getState().selected === {fid}", timeout=5000)
            r.mark("fan placed")
            page.wait_for_timeout(800)

            # 2. Boop above the fan; the size grip out: a fan three times as large.
            r.pg.cmd({"cmd": "test_place", "body": 0, "pos": [-0.9, 0.5, 0.0], "rest": True})
            page.wait_for_timeout(900)
            grip = r.handles(fid)[2]
            to = r.handles(fid, {"size": 3.0})[2]
            r.drag(r.scr(*grip), r.scr(*to), steps=30)
            page.wait_for_function(f"() => window.__squishyBuild.getState().pieces.find(p => p.id === {fid}).size > 2.5", timeout=10000)
            rep["fan_size"] = r.piece(fid)["size"]
            r.mark(f"fan size {rep['fan_size']}")
            page.wait_for_timeout(2500)

            # 3. The arrow tip out: a storm.
            tip = r.handles(fid)[1]
            to = r.handles(fid, {"power": 60.0})[1]
            r.drag(r.scr(*tip), r.scr(*to), steps=30)
            page.wait_for_function(f"() => window.__squishyBuild.getState().pieces.find(p => p.id === {fid}).power > 30", timeout=10000)
            rep["storm_power"] = r.piece(fid)["power"]
            r.mark(f"storm power {rep['storm_power']}")
            ys = []
            for _ in range(12):
                page.wait_for_timeout(250)
                ys.append(boop_centre(r)[1])
            rep["boop_y_in_storm"] = [round(v, 2) for v in ys]
            room_top = r.st()["room"]["max"][1]
            rep["pinned_to_ceiling"] = min(ys[4:]) > room_top - 0.6

            # 4. The arrow in: the storm stops and Boop drops (a fan of size 3 has no steady
            # float: at 0.4 the air still pins him, at 0.34 he drops onto the fan).
            tip = r.handles(fid)[1]
            to = r.handles(fid, {"power": 0.34})[1]
            r.drag(r.scr(*tip), r.scr(*to), steps=20)
            page.wait_for_function(f"() => window.__squishyBuild.getState().pieces.find(p => p.id === {fid}).power < 0.5", timeout=10000)
            ys = []
            for _ in range(10):
                page.wait_for_timeout(250)
                ys.append(boop_centre(r)[1])
            rep["breeze_power"] = r.piece(fid)["power"]
            rep["boop_y_after_storm"] = [round(v, 2) for v in ys]
            r.mark(f"breeze power {rep['breeze_power']}")
            page.keyboard.press("Escape")
            page.keyboard.press("Escape")
            page.wait_for_function("() => window.__squishyBuild.getState().building === false", timeout=5000)
            # Boop on the floor beside the fan, for the throws
            r.pg.cmd({"cmd": "test_place", "body": 0, "pos": [0.9, 0.0, 0.0], "rest": True})
            page.wait_for_timeout(2000)

            # 5. A boulder: the Ball, its size slider to the far right, a slingshot.
            r.pg.ev("(t) => window.__squishy.selectTool(t)", BALL)
            page.wait_for_timeout(500)
            sl = page.locator('.tool-bar .prop-size input[data-tool-id="3"]')
            box = sl.bounding_box()
            if box:
                y = box["y"] + box["height"] / 2
                r.drag((box["x"] + box["width"] * 0.5, y), (box["x"] + box["width"] + 30, y), steps=16, ms=30)
            page.wait_for_timeout(400)
            rep["boulder_size"] = r.pg.ev("() => window.__squishy.getPropSize().size")
            r.mark(f"ball size {rep['boulder_size']}")
            page.mouse.move(w * 0.5, h * 0.5)
            page.wait_for_timeout(600)
            t = throw_at_boop(r, parts, w, h, "torso", 160.0)
            t["size"] = rep["boulder_size"]
            rep["throws"].append(t)
            r.mark(f"boulder {'hit' if t.get('hit') else 'miss'}")
            page.wait_for_timeout(2200)
            r.pg.cmd({"cmd": "clear_props"})

            # 6. Ball size 1: throws at Boop, who moves after each hit.
            r.pg.ev("([t, s]) => window.__squishy.setPropSize(t, s)", [BALL, 1.0])
            for part, pull in (("head", 120.0), ("torso", 220.0), ("pelvis", 300.0), ("head", 260.0), ("torso", 140.0)):
                page.wait_for_timeout(700)
                t = throw_at_boop(r, parts, w, h, part, pull)
                t["size"] = 1.0
                rep["throws"].append(t)
                r.mark(f"ball at {part}: {'hit' if t.get('hit') else 'miss'}")
                page.wait_for_timeout(900)
            page.wait_for_timeout(1500)
            r.mark("end")
            rep["timeline"] = r.timeline
            video = page.video.path() if page.video else None
            ctx.close()
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(10)
        except Exception:
            server.kill()
    done = [t for t in rep["throws"] if not t.get("skipped")]
    rep["hits"] = sum(1 for t in done if t["hit"])
    rep["tries"] = len(done)
    rep["line_true"] = sum(1 for t in done if t["line_shows_hit"] == t["hit"])
    if video and shutil.which("ffmpeg"):
        mp4 = out / "room_tune.mp4"
        cut = max(0.0, float(rep.get("load_s", 0.0)) - 0.3)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{cut:.2f}", "-i", str(video), "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-crf", "24", str(mp4)],
            check=True,
        )
        rep["video"] = str(mp4)
    elif video:
        rep["video"] = str(video)
    (out / "report.json").write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("timeline",)}, indent=1))
    ok = (not rep["console_errors"]) and rep.get("pinned_to_ceiling") and rep["hits"] == rep["tries"] > 0
    return 0 if ok else 1


def check(args: argparse.Namespace) -> int:
    """30 sized pieces in a full hall at two desktop sizes: frame rate and console errors."""
    from playwright.sync_api import sync_playwright

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    port = free_port()
    server = start_server(port, args.python)
    rep: dict[str, Any] = {"sizes": []}
    try:
        with sync_playwright() as p:
            for w, h in ((1280, 720), (1920, 1080)):
                browser = p.chromium.launch(headless=True, args=SOFT)
                ctx = browser.new_context(viewport={"width": w, "height": h})
                page = ctx.new_page()
                errs: list[str] = []
                page.on("console", lambda m, e=errs: e.append(m.text[:300]) if m.type == "error" else None)
                page.on("pageerror", lambda x, e=errs: e.append(str(x)[:300]))
                page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
                wait_ready(page)
                page.wait_for_timeout(1200)
                pg = Page(page)
                pg.cmd({"cmd": "clear_pieces"})
                page.click('.tool-btn[data-tool-name="build"]')
                page.click('.tool-btn[data-width="8"]')
                page.click('.tool-btn[data-height="3"]')
                page.wait_for_function("() => { const r = window.__squishyBuild.getState().room; return r && (r.max[0] - r.min[0]) > 19 }", timeout=15000)
                page.evaluate(
                    """() => {
                        const b = window.__squishyBuild;
                        const kinds = ['plank', 'peg', 'spikes', 'pad', 'fan'];
                        for (let i = 0; i < 30; i++) {
                            const k = kinds[i % 5];
                            const x = -3.0 + (i * 0.61) % 6.0;
                            const y = k === 'fan' ? 0.4 : 0.35 + ((i * 0.37) % 3.8);
                            const size = [0.5, 1, 2, 4, 6][i % 5];
                            const power = k === 'fan' ? [0.05, 1, 10, 60, 150][(i >> 1) % 5] : (k === 'pad' ? [0.1, 1, 2, 4][i % 4] : undefined);
                            b.place({ kind: k, pos: [x, y], angle: k === 'fan' ? 0 : (i % 3) * 0.4 - 0.4,
                                      length: k === 'peg' ? 0 : (k === 'fan' ? 0.24 : 0.8), size, power });
                        }
                    }"""
                )
                page.wait_for_function("() => window.__squishyBuild.getState().pieces.length === 30", timeout=20000)
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                pg.cmd({"cmd": "test_place", "body": 0, "pos": [0.0, 1.0, 0.0], "rest": True})
                page.evaluate("() => window.__squishyBuild.follow()")
                page.wait_for_timeout(2500)
                fps = round(page.evaluate(FPS_JS), 1)
                page.wait_for_timeout(1500)  # a STATS message with the 30 pieces
                stats = pg.ev("() => window.__squishy.getMetrics().serverStats") or {}
                sizes = sorted({p_["size"] for p_ in page.evaluate("() => window.__squishyBuild.getState().pieces")})
                page.screenshot(path=str(out / f"check_{w}x{h}.png"))
                slider = slider_drag_with_render(page)
                rep["sizes"].append({
                    "size": f"{w}x{h}",
                    "fps_client": fps,
                    "server_frame_ms_p50": stats.get("frame_ms_p50"),
                    "server_frame_ms_p99": stats.get("frame_ms_p99"),
                    "piece_sizes": sizes,
                    "slider_drag_to_max": slider,
                    "console_errors": errs,
                })
                pg.cmd({"cmd": "clear_pieces"})
                ctx.close()
                browser.close()
    finally:
        server.terminate()
        try:
            server.wait(10)
        except Exception:
            server.kill()
    (out / "check.json").write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, indent=1))
    ok = all(not s["console_errors"] and s["slider_drag_to_max"]["ok"] for s in rep["sizes"])
    return 0 if ok else 1


def slider_drag_with_render(page: Any) -> dict[str, Any]:
    """Drag the Ball's size slider past its right end while the tool bar renders again in the
    middle of the drag (as a SCENE message does): the size must reach its largest."""
    page.evaluate("(t) => window.__squishy.selectTool(t)", BALL)
    page.evaluate("([t, s]) => window.__squishy.setPropSize(t, s)", [BALL, 1.0])
    page.wait_for_timeout(300)
    box = page.locator('.tool-bar .prop-size input[data-tool-id="3"]').bounding_box()
    if not box:
        return {"ok": False, "reason": "no slider"}
    y = box["y"] + box["height"] / 2
    a = (box["x"] + box["width"] * 0.5, y)
    e = (box["x"] + box["width"] + 30, y)
    page.mouse.move(*a)
    page.mouse.down()
    for i in range(1, 17):
        page.mouse.move(a[0] + (e[0] - a[0]) * i / 16, y)
        page.wait_for_timeout(30)
        if i == 5:
            page.evaluate("() => window.__squishy.setPropSize(4, 1.0)")  # renders the tool bar
    page.mouse.up()
    page.wait_for_timeout(200)
    st = page.evaluate("() => window.__squishy.getPropSize()")
    return {"ok": abs(st["size"] - st["limits"]["max"]) < 1e-6, "size": st["size"], "max": st["limits"]["max"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(E2E_DIR / "out" / "room_tune_record"))
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--check", action="store_true", help="no video: 30 pieces at two sizes, fps and console errors")
    args = ap.parse_args(argv)
    return check(args) if args.check else record(args)


if __name__ == "__main__":
    sys.exit(main())
