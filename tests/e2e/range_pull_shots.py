"""The room to pull and the player's zoom during the aim, as a player sees them on the real GPU.

    python tests/e2e/range_pull_shots.py [--sizes 1920x1080,1500x1190] [--material 2] [--out DIR] [--json FILE]

It starts ``python -m server``, enters the play room, picks a material (default 2, rubber), enters
the Range and, at each page size, with the look on (the page's default):

  - the start view of each of the six stages, as a new player sees it when the stage opens (no
    wheel): Boop, the launcher and the stage's first goal (``SIZE_start_sN.png``, no overlay), each
    stage with the launcher and the kit of its own clear test (server/range_levels.py);
  - a full pull back, back and down (45 deg) and straight down from Boop: the sling on stage 1 and
    the cannon on stage 3 (``SIZE_LAUNCHER_full_DIR.png``). Each picture has a test overlay (not the
    game's): the page's edges, the drag from the press to the pointer, and the pointer's margins to
    the nearest edges in px. The aim is then let go with Escape (no launch);
  - a pointer that leaves the page during a drag: the aim stays, and the pull follows the pointer
    when it comes back;
  - the aim on stage 1 at a middle pull at three zoom levels (``SIZE_zoom_1.png``, ``_2``, ``_3``):
    the stage's start zoom, two wheel notches out, and the widest view (the whole stage and air above it
    under the page's band), with
    the wheel turned while the button is held. Then a full pull at the widest view, the release, and
    the flight (``SIZE_zoom_flight.png``).

Checks: a real GPU; each stage opens at its start zoom with the near part of its first goal
(client/src/range_logic.js START.seenM) in the view under the band, and Boop and the launcher on the
page under the band; each full pull reads a full pull and ends inside the page with at least
--margin-px on each side (a full pull down: about 0.05 of the page's height over the bottom, by the
seat's height: range_logic seatUp); the aim stays when the pointer leaves the page and follows it back; the
wheel during the aim zooms out to the whole stage with air above it, and the pull and the angle do
not change with the zoom (the drag is in page px); the arrow keeps its size on the page; a full pull
is the same drag at the widest view; the release keeps the zoom (the view's width does not jump) and
no zoom goes on in the flight. Exit code 0 when every check passes. For a real GPU with no window
(the Mac lab), run it with the Playwright stand-in (tests/tools_mac/pwbridge) first on PYTHONPATH.
"""

from __future__ import annotations

import argparse
import json
import math
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from server import range_levels as rl  # noqa: E402

START_SEEN_M = 4.0  # a stage opens with this much of its first goal in view (range_logic START.seenM)
MATERIALS = {0: "jelly", 1: "gummy", 2: "rubber", 3: "dough"}
# The drag's way on the page (x right, y down) for each pull
DIRS = {"back": (-1.0, 0.0), "backdown": (-math.sqrt(0.5), math.sqrt(0.5)), "down": (0.0, 1.0)}
OVERLAY = """([x0, y0, ex, ey, lines]) => {
  const ns = 'http://www.w3.org/2000/svg';
  const W = innerWidth, H = innerHeight;
  const svg = document.createElementNS(ns, 'svg');
  svg.id = '__pullshot';
  svg.setAttribute('width', W);
  svg.setAttribute('height', H);
  svg.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none';
  const add = (tag, a) => { const e = document.createElementNS(ns, tag); for (const k in a) e.setAttribute(k, a[k]); svg.appendChild(e); return e; };
  add('rect', { x: 1.5, y: 1.5, width: W - 3, height: H - 3, fill: 'none', stroke: '#00e5ff', 'stroke-width': 3 });
  add('line', { x1: x0, y1: y0, x2: ex, y2: ey, stroke: '#ff2bd6', 'stroke-width': 3, 'stroke-dasharray': '10 6' });
  add('circle', { cx: x0, cy: y0, r: 9, fill: 'none', stroke: '#ff2bd6', 'stroke-width': 3 });
  add('circle', { cx: ex, cy: ey, r: 12, fill: 'none', stroke: '#ffe600', 'stroke-width': 3 });
  add('line', { x1: ex - 18, y1: ey, x2: ex + 18, y2: ey, stroke: '#ffe600', 'stroke-width': 2 });
  add('line', { x1: ex, y1: ey - 18, x2: ex, y2: ey + 18, stroke: '#ffe600', 'stroke-width': 2 });
  const mx = ex < W - ex ? 0 : W, my = ey < H - ey ? 0 : H;
  add('line', { x1: ex, y1: ey, x2: mx, y2: ey, stroke: '#ffe600', 'stroke-width': 2, 'stroke-dasharray': '4 4' });
  add('line', { x1: ex, y1: ey, x2: ex, y2: my, stroke: '#ffe600', 'stroke-width': 2, 'stroke-dasharray': '4 4' });
  const tag = (x, y, t) => {
    const g = add('text', { x, y, fill: '#ffe600', 'font-size': 20, 'font-family': 'monospace', 'font-weight': 'bold',
                            stroke: '#000', 'stroke-width': 4, 'paint-order': 'stroke' });
    g.textContent = t;
  };
  tag((ex + mx) / 2 - 30, ey - 10, Math.round(Math.abs(ex - mx)) + ' px');
  tag(ex + 10, (ey + my) / 2, Math.round(Math.abs(ey - my)) + ' px');
  lines.forEach((t, i) => tag(W - 16 - 12 * Math.max(...lines.map((l) => l.length)), 34 + 26 * i, t));
  document.body.appendChild(svg);
}"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_http(url: str, timeout: float = 60.0) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(url)


class Page:
    def __init__(self, pg: Any, out: Path, tag: str, res: dict[str, Any]) -> None:
        self.pg = pg
        self.out = out
        self.tag = tag
        self.res = res

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def sp(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.screenPoints()")

    def wait(self, pred: Callable[[dict[str, Any]], bool], timeout: float, what: str) -> dict[str, Any]:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            s = self.st()
            if pred(s):
                return s
            time.sleep(0.05)
        raise TimeoutError(what)

    def cmd(self, c: dict[str, Any]) -> None:
        self.pg.evaluate("(c) => window.__squishy.sendCommand(c)", c)

    def stage(self, index: int, launcher: str, kit: dict[str, int]) -> None:
        self.cmd({"cmd": "range_kit", **kit, "open": 6})
        self.cmd({"cmd": "range_level", "level": index, "launcher": launcher})
        self.wait(lambda s: s["phase"] == "room" and s["level"] == index and s["launcher"] == launcher and not s.get("card"),
                  20, f"stage {index + 1}")
        self.wait(lambda s: s.get("intro") in ("done", None, False, ""), 10, "the stage intro")
        time.sleep(1.0)

    def move(self, x0: float, y0: float, x1: float, y1: float, n: int = 15) -> None:
        for k in range(1, n + 1):
            self.pg.mouse.move(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
            time.sleep(0.016)

    def shot(self, name: str, overlay: list[Any] | None = None) -> None:
        if overlay is not None:
            self.pg.evaluate(OVERLAY, overlay)
        p = self.out / f"{self.tag}_{name}.png"
        self.pg.screenshot(path=str(p))
        if overlay is not None:
            self.pg.evaluate("() => document.getElementById('__pullshot')?.remove()")
        self.res["shots"][name] = str(p)

    def let_go(self) -> None:
        """Escape (the aim goes, no launch), then the button up."""
        self.pg.keyboard.press("Escape")
        time.sleep(0.1)
        self.pg.mouse.up()
        time.sleep(0.3)


def start_row(s: dict[str, Any], sp: dict[str, Any], w: int, h: int, index: int) -> dict[str, Any]:
    """A stage's start view: its zoom, its first goal's gaps to the view's edges under the band (px;
    its near START_SEEN_M), Boop and the launcher on the page under the band."""
    fr = (s.get("plan") or {}).get("frame") or s["frame"]
    start = s.get("start") or {}
    g = start.get("goal")
    zoom = float((s.get("plan") or {}).get("zoom") or 0)
    band = float(s.get("band") or 0)
    pm = w / float(fr["w"])
    row: dict[str, Any] = {"stage": index + 1, "level": s.get("level"), "launcher": s.get("launcher"), "zoom": round(zoom, 3),
                           "start_zoom": round(float(start.get("zoom") or 0), 3), "intro": s.get("intro"),
                           "boop_px": round(float(s.get("boopScalePx") or 0), 1)}
    ok = s.get("level") == index and abs(zoom - float(start.get("zoom") or -1)) < 1e-6
    if g:
        x0, x1 = fr["cx"] - 0.5 * fr["w"], fr["cx"] + 0.5 * fr["w"]
        y0, y1 = fr["cy"] - 0.5 * fr["h"], fr["cy"] + 0.5 * fr["h"] - float(fr.get("topM") or 0)
        gap = {"left": (g["x0"] - x0) * pm, "right": (x1 - min(g["x1"], g["x0"] + START_SEEN_M)) * pm,
               "bottom": (g["y0"] - y0) * pm, "top": (y1 - min(g["y1"], g["y0"] + START_SEEN_M)) * pm}
        row["goal_gap_px"] = {k: round(v) for k, v in gap.items()}
        ok = ok and min(gap.values()) >= 0
    else:
        row["goal_gap_px"] = None
        ok = False  # each stage has a goal
    on_page = {}
    for k in ("boop", "launcher"):
        q = sp.get(k) or {}
        x, y = float(q.get("x", -1)), float(q.get("y", -1))
        on_page[k] = [round(x), round(y)]
        ok = ok and 0 <= x <= w and band <= y <= h
    row["on_page_px"] = on_page
    row["ok"] = bool(ok)
    return row


def arrow_px(s: dict[str, Any], w: int) -> float:
    """The arrow's length on the page (px): its world length times the page's px per metre."""
    a = s.get("aimArrow") or {}
    return float(a.get("lengthM") or 0.0) * w / max(1e-6, float(s["frame"]["w"]))


def run(pw: Any, base: str, w: int, h: int, mat: int, out: Path, margin_px: float) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": MATERIALS[mat], "shots": {}, "checks": {}, "pulls": []}
    chk = res["checks"]
    P = Page(pg, out, f"{w}x{h}", res)
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=60000)
        pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
        time.sleep(1.0)
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        res["renderer"] = rend
        chk["real_gpu"] = {"ok": not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))}
        if P.st().get("on"):
            P.cmd({"cmd": "range", "on": False})
            P.wait(lambda s: not s["on"], 15, "the Room")
            time.sleep(1.0)
        pg.click(f'#preset-bar [data-preset-id="{mat}"]')
        time.sleep(1.5)
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")

        # 0. The start view of each stage: it opens at its start zoom (no wheel), its first goal shows
        res["starts"] = []
        for index, lv in enumerate(rl.LEVELS):
            t = lv["tests"]
            launcher = t["clear"][0]
            kit = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, **(t.get("kit") or {})}
            if launcher == "cannon":
                kit["cannon"] = max(1, kit["cannon"])
            P.stage(index, launcher, kit)
            s = P.st()
            sp = P.sp()
            res["starts"].append(start_row(s, sp, w, h, index))
            P.shot(f"start_s{index + 1}")
        chk["stages_open_with_their_goal"] = {"ok": len(res["starts"]) == len(rl.LEVELS) and all(r["ok"] for r in res["starts"]),
                                              "zooms": [r["zoom"] for r in res["starts"]],
                                              "boop_px": [r["boop_px"] for r in res["starts"]]}

        # 1. A full pull each way, from Boop: the sling on stage 1, the cannon on stage 3
        for launcher, index, kit in (("sling", 0, {"sling": 1, "cannon": 0}), ("cannon", 2, {"sling": 1, "cannon": 1})):
            P.stage(index, launcher, {"helmet": 0, "kneepads": 0, "chestpad": 0, **kit})
            for name, (ux, uy) in DIRS.items():
                sp = P.sp()
                x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
                full = float(sp["dragPx"])
                ex, ey = x0 + ux * full, y0 + uy * full
                pg.mouse.move(x0, y0)
                pg.mouse.down()
                P.move(x0, y0, ex, ey)
                time.sleep(0.5)
                s = P.st()
                a = s.get("aim") or {}
                m = {"left": ex, "right": w - ex, "top": ey, "bottom": h - ey}
                row = {"launcher": launcher, "stage": index + 1, "dir": name, "start_px": [round(x0, 1), round(y0, 1)],
                       "end_px": [round(ex, 1), round(ey, 1)], "full_drag_px": round(full, 1),
                       "margins_px": {k: round(v, 1) for k, v in m.items()}, "pull": a.get("pull"),
                       "angle": a.get("angleDeg"), "zoom": round(float(sp.get("zoom") or 0), 3)}
                row["ok"] = bool(a) and float(a.get("pull") or 0) >= 0.98 and min(m.values()) >= margin_px
                res["pulls"].append(row)
                lines = [f"{w}x{h} {launcher} stage {index + 1}: full pull {name}",
                         f"drag {full:.0f} px, pull {float(a.get('pull') or 0):.2f}, angle {float(a.get('angleDeg') or 0):.1f} deg",
                         f"pointer to the edges: left {m['left']:.0f}  right {m['right']:.0f}  top {m['top']:.0f}  bottom {m['bottom']:.0f} px"]
                P.shot(f"{launcher}_full_{name}", [x0, y0, ex, ey, lines])
                P.let_go()
                P.wait(lambda s: not s.get("aim") and s["phase"] == "room", 5, "the aim let go")
        chk["full_pulls_in_page"] = {"ok": all(r["ok"] for r in res["pulls"]),
                                     "min_margin_px": round(min(min(r["margins_px"].values()) for r in res["pulls"]), 1)}

        # 2. The pointer leaves the page during the drag, and comes back
        P.stage(0, "sling", {"sling": 1, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0})
        sp = P.sp()
        x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
        full = float(sp["dragPx"])
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        P.move(x0, y0, -60.0, y0 + 0.2 * full, 25)
        time.sleep(0.3)
        off = P.st().get("aim") or {}
        bx, by = x0 - 0.5 * full, y0
        P.move(-60.0, y0 + 0.2 * full, bx, by, 25)
        time.sleep(0.3)
        back = P.st().get("aim") or {}
        P.let_go()
        chk["pointer_off_page"] = {"ok": bool(off) and float(off.get("pull") or 0) >= 0.98 and bool(back)
                                   and abs(float(back.get("pull") or 0) - 0.5) <= 0.03,
                                   "off": off, "back": back}

        # 3. The aim at three zoom levels: the wheel while the button is held
        P.stage(0, "sling", {"sling": 1, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0})
        sp = P.sp()
        x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
        full = float(sp["dragPx"])
        ang = math.radians(20.0)
        ux, uy = -math.cos(ang), math.sin(ang)
        mx, my = x0 + 0.6 * ux * full, y0 + 0.6 * uy * full
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        P.move(x0, y0, mx, my)
        time.sleep(0.6)
        levels: list[dict[str, Any]] = []
        for i, notches in enumerate((0, 2, 30), start=1):
            for _ in range(notches):
                pg.mouse.wheel(0, 100)
                time.sleep(0.05)
            time.sleep(1.4)
            s = P.st()
            sp = P.sp()
            a = s.get("aim") or {}
            fr = s["frame"]
            levels.append({"zoom": round(float(sp.get("zoom") or 0), 3), "frame": fr, "pull": a.get("pull"), "angle": a.get("angleDeg"),
                           "arrow_px": round(arrow_px(s, w), 1), "boop_px": [round(sp["boop"]["x"], 1), round(sp["boop"]["y"], 1)],
                           "drag_px": round(float(sp["dragPx"]), 1), "phase": s["phase"]})
            P.shot(f"zoom_{i}")
        box = (P.st().get("frames") or {}).get("box") or {}
        far = levels[-1]["frame"]
        res["zoom_levels"] = levels
        res["stage_box"] = box
        # The play space's top is under the page's top band (topM of the frame)
        fl, fr_, ft = far["cx"] - far["w"] / 2, far["cx"] + far["w"] / 2, far["cy"] + far["h"] / 2 - far["topM"]
        air = ft - float(box.get("y1", 1e9))
        chk["zoom_out_to_whole_stage"] = {
            "ok": bool(box) and fl <= float(box["x0"]) + 1e-6 and fr_ >= float(box["x1"]) - 1e-6 and air >= 0.9,
            "frame_x": [round(fl, 2), round(fr_, 2)], "box_x": [box.get("x0"), box.get("x1")], "air_above_m": round(air, 2),
            "zoom": levels[-1]["zoom"],
        }
        p0 = float(levels[0]["pull"] or 0)
        a0 = float(levels[0]["angle"] or 0)
        chk["aim_same_at_each_zoom"] = {
            "ok": all(lv["phase"] == "room" and lv["pull"] is not None and abs(float(lv["pull"]) - p0) <= 0.01
                      and abs(float(lv["angle"]) - a0) <= 0.5 for lv in levels) and levels[1]["zoom"] > 1.5 and levels[2]["zoom"] > levels[1]["zoom"],
            "pulls": [lv["pull"] for lv in levels], "angles": [lv["angle"] for lv in levels], "zooms": [lv["zoom"] for lv in levels],
        }
        ar = [lv["arrow_px"] for lv in levels]
        chk["arrow_keeps_its_size"] = {"ok": ar[0] > 0 and all(0.75 <= v / ar[0] <= 1.34 for v in ar), "arrow_px": ar}
        # A full pull at the widest view: the same drag in page px
        ex, ey = x0 + ux * full, y0 + uy * full
        P.move(mx, my, ex, ey)
        time.sleep(0.4)
        a_full = P.st().get("aim") or {}
        chk["full_pull_same_drag_far_out"] = {"ok": float(a_full.get("pull") or 0) >= 0.98 and float(a_full.get("pull") or 0) <= 1.0,
                                              "pull": a_full.get("pull"), "drag_px": round(full, 1)}
        # The release: the view keeps his width (no jump of the scale, no zoom by itself)
        P.move(ex, ey, mx, my, 8)
        time.sleep(0.3)
        w_before = float(P.st()["frame"]["w"])
        pg.mouse.up()
        ws: list[float] = []
        t0 = time.monotonic()
        took = False
        while time.monotonic() - t0 < 2.5:
            s = P.st()
            if s["phase"] == "flight":
                ws.append(float(s["frame"]["w"]))
                if not took and time.monotonic() - t0 > 0.6:
                    P.shot("zoom_flight")
                    took = True
            time.sleep(0.05)
        jump = max((abs(v - w_before) / w_before for v in ws), default=1.0)
        chk["release_keeps_zoom"] = {"ok": len(ws) >= 5 and jump < 0.01, "w_before": round(w_before, 3),
                                     "w_flight": [round(min(ws), 3), round(max(ws), 3)] if ws else None, "samples": len(ws)}
        P.wait(lambda s: s["phase"] in ("tally", "room"), 40, "the run's end")
    except Exception as exc:  # a step that never came is a failure with its reason
        res["why"] = f"{type(exc).__name__}: {exc}"
    finally:
        res["errors"] = errs[:10]
        b.close()
    res["ok"] = "why" not in res and not errs and all(c.get("ok") for c in chk.values())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", default="1920x1080,1500x1190")
    ap.add_argument("--material", type=int, default=2)
    ap.add_argument("--margin-px", type=float, default=30.0,
                    help="the least margin of a full pull's end to each edge (down: about 0.05 of the page's height by design)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_pulls")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    sizes = [tuple(int(v) for v in s.split("x")) for s in args.sizes.split(",") if s.strip()]
    results = []
    for w, h in sizes:
        port = free_port()
        proc = subprocess.Popen([sys.executable, "-m", "server", "--port", str(port), "--no-pid-file", "--no-cmdlog"],
                                cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{port}/"
        try:
            wait_http(base)
            with sync_playwright() as pw:
                results.append(run(pw, base, w, h, args.material, args.out, args.margin_px))
        finally:
            proc.terminate()
    ok = bool(results) and all(r["ok"] for r in results)
    report = {"ok": ok, "margin_px": args.margin_px, "sizes": results}
    text = json.dumps(report, indent=1)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print("PULL SHOTS", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
