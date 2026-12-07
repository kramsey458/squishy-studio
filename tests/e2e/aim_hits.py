#!/usr/bin/env python3
"""Does a throw or a tool that looks on target hit Boop? A miss count by script.

The player aims at the drawn Boop. This script does the same with the real
mouse in headless Chromium (software rendering), against the real server (the
CPU stand-in, started here with ``--test-commands``):

1. A room 8 times the start width, so the side scroll moves the camera. Boop is
   put at several places along the hall, and the view follows him there. The
   start room (no scroll) is one more place.
2. At each place, for each gesture, the script takes the screen point of a
   drawn surface point of Boop (head, chest, hips, a hand, a foot) and acts on it.
   It reads the point just before each gesture, as a player sees Boop then:
   - ball, crate, bowling ball: a press on that point and a pull back (a short
     pull and a long pull past the sane speed), then the release;
   - the open-space slingshot: a press beside Boop and a pull away from him,
     only when the aim line that the page draws shows a hit on Boop;
   - Hand: a press on the point (a grab must take Boop);
   - Slap: a swipe through the point (Boop must get a hit);
   - Nail: a press on the point (a nail must go into Boop).
3. A hit is what the server says: an ``impact`` event of Boop with the prop, a
   grab marker, a nail marker, or a slap impulse on Boop.

The result is the miss rate of each gesture, written to
``tests/e2e/out/aim_hits.json``. Exit code 0 when no gesture misses more than
``--max-miss`` (default 0).

Usage:
    python tests/e2e/aim_hits.py [--size 1280x720] [--places -6,0,6] [--quick]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
OUT_DIR = E2E_DIR / "out"

PROP_PARTY = 0x20000000
SOFT_PARTY = 0x30000000
EV_IMPACT = 1
MARKER_GRAB = 1
MARKER_PIN = 0

# Tools (client/src/controls_logic.js).
HAND, SLAP, NAIL, BALL, CRATE, BOWLING = 0, 1, 2, 3, 4, 5
PROP_TOOLS = {BALL: "ball", CRATE: "crate", BOWLING: "bowling"}

# The aimed points: a part name and where on that part (its screen centre, or its top).
AIM_PARTS = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def start_server(port: int, python: str) -> subprocess.Popen[bytes]:
    cmd = [
        python,
        "-m",
        "server",
        "--port",
        str(port),
        "--test-commands",
        "--no-pid-file",
        "--no-cmdlog",
        "--client-dir",
        str(REPO_ROOT / "client"),
    ]
    env = dict(os.environ)
    env.setdefault("OMP_NUM_THREADS", "1")
    proc = subprocess.Popen(cmd, cwd=str(REPO_ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early ({proc.returncode})")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1.0) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError("server did not become healthy")


class Page:
    """The page and the helpers of one browser session."""

    def __init__(self, page: Any) -> None:
        self.page = page

    def ev(self, js: str, arg: Any = None) -> Any:
        return self.page.evaluate(js, arg) if arg is not None else self.page.evaluate(js)

    def cmd(self, payload: dict[str, Any]) -> Any:
        return self.ev("(p) => window.__squishy.sendCommand(p)", payload)

    def wait(self, ms: float) -> None:
        self.page.wait_for_timeout(ms)

    def frames(self) -> dict[str, int]:
        return self.ev("() => window.__squishy.getFrames()")

    def surface(self, stride: int = 3) -> list[dict[str, Any]]:
        return self.ev("(s) => window.__squishy.getDrawnSurface(0, s)", stride)

    def events_since(self, frame: int) -> list[dict[str, Any]]:
        return self.ev("(f) => window.__squishy.getRecentEvents(f)", frame)

    def markers(self) -> list[dict[str, Any]]:
        return self.ev(
            """() => { const m = window.__squishy.getMetrics(); return window.__squishy.getMarkers ?
            window.__squishy.getMarkers() : []; }"""
        )


# The aimed point of one part, read in the page at the moment of the press (a moving Boop
# must be aimed where he is drawn now, as a player does, not where he was a moment before).
AIM_NOW_JS = """(pid) => {
  const surf = window.__squishy.getDrawnSurface(0, 1).filter((p) => p.part === pid);
  if (!surf.length) return null;
  let cx = 0, cy = 0;
  for (const p of surf) { cx += p.s[0]; cy += p.s[1]; }
  cx /= surf.length; cy /= surf.length;
  surf.sort((a, b) => ((a.s[0] - cx) ** 2 + (a.s[1] - cy) ** 2) - ((b.s[0] - cx) ** 2 + (b.s[1] - cy) ** 2));
  const near = surf.slice(0, Math.max(3, Math.floor(surf.length / 6)));
  let best = near[0];
  for (const p of near) if (p.w[2] > best.w[2]) best = p;
  return { screen: best.s, world: best.w };
}"""


def aim_now(pg: Page, part: str, parts: list[str], vw: int, vh: int) -> dict[str, Any] | None:
    """The aimed point of a part as the page draws Boop now (see AIM_NOW_JS)."""
    if part not in parts:
        return None
    ap = pg.ev(AIM_NOW_JS, parts.index(part))
    if not ap:
        return None
    sx, sy = ap["screen"]
    if not (4 <= sx <= vw - 4 and 4 <= sy <= vh - 4):
        return None
    return {"part": part, "screen": [sx, sy], "world": ap["world"]}


def aim_points(surf: list[dict[str, Any]], parts: list[str], vw: int, vh: int) -> list[dict[str, Any]]:
    """One aimed point per part: the drawn surface point nearest the screen centre of that part.

    The point must be on the side that faces the camera (a front point of the silhouette):
    among the points of the part near its screen centre, the one nearest the camera wins
    (larger world z: the camera looks along -z).
    """
    out: list[dict[str, Any]] = []
    by_part: dict[int, list[dict[str, Any]]] = {}
    for p in surf:
        by_part.setdefault(int(p["part"]), []).append(p)
    for pid, pts in sorted(by_part.items()):
        name = parts[pid] if pid < len(parts) else f"part_{pid}"
        if name not in AIM_PARTS:
            continue
        cx = sum(p["s"][0] for p in pts) / len(pts)
        cy = sum(p["s"][1] for p in pts) / len(pts)
        near = sorted(pts, key=lambda p: (p["s"][0] - cx) ** 2 + (p["s"][1] - cy) ** 2)[: max(3, len(pts) // 6)]
        best = max(near, key=lambda p: p["w"][2])
        sx, sy = best["s"]
        if not (4 <= sx <= vw - 4 and 4 <= sy <= vh - 4):
            continue
        out.append({"part": name, "screen": [sx, sy], "world": best["w"]})
    return out


def run(args: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.lower().split("x"))
    port = free_port()
    server = start_server(port, args.python)
    report: dict[str, Any] = {"size": args.size, "places": [], "gestures": {}, "console_errors": []}
    try:
        with sync_playwright() as p:
            soft = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
            browser = p.chromium.launch(headless=True, args=soft)
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            errs: list[str] = report["console_errors"]
            page.on("console", lambda m: errs.append(m.text[:300]) if m.type == "error" else None)
            page.on("pageerror", lambda e: errs.append(str(e)[:300]))
            page.goto(f"http://127.0.0.1:{port}/", wait_until="load")
            page.wait_for_function(
                "() => window.__squishy && window.__squishy.connectionState === 'ready' && window.__squishyBuild"
                " && window.__squishyBuild.getState().room",
                timeout=60000,
            )
            pg = Page(page)
            pg.wait(1500)
            hello = pg.ev("() => window.__squishy.hello")
            parts = list(pg.ev("() => (window.__squishy.hello && window.__squishy.hello.parts) || []") or [])
            if not parts:
                parts = ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]
            report["test_commands"] = bool(hello.get("test_commands"))
            # Close the first-play guide if it shows.
            pg.ev("() => { try { window.__squishy.resetGuideForTest && 0; } catch (e) {} }")
            places = [None] + [float(v) for v in args.places.split(",") if v.strip()]
            for place in places:
                run_place(pg, place, parts, w, h, args, report)
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(10)
        except Exception:
            server.kill()
    # Summary
    worst = 0.0
    for name, g in report["gestures"].items():
        n = g["tries"]
        g["miss_rate"] = round(g["misses"] / n, 3) if n else None
        if "line_agrees" in g and n:
            g["line_true_rate"] = round(g["line_agrees"] / n, 3)
        if n:
            worst = max(worst, g["misses"] / n)
    report["worst_miss_rate"] = round(worst, 3)
    out = OUT_DIR / f"aim_hits_{args.label}.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "cases"} for k, v in report["gestures"].items()}, indent=1))
    print(f"console errors: {len(report['console_errors'])}; report: {out}")
    return 0 if worst <= args.max_miss + 1e-9 and not report["console_errors"] else 1


def settle(pg: Page, ms: float = 900) -> None:
    pg.wait(ms)


def settle_view(pg: Page, max_ms: float = 6000) -> None:
    """Wait until the side scroll of the view stops (it eases to Boop after he moved)."""
    t_end = time.monotonic() + max_ms / 1000.0
    still = 0
    while time.monotonic() < t_end:
        s = pg.ev("() => window.__squishyBuild.getState().scroll")
        still = still + 1 if abs(s["vx"]) < 1e-3 and abs(s["vy"]) < 1e-3 else 0
        if still >= 2:
            return
        pg.wait(100)


def place_boop(pg: Page, x: float | None) -> None:
    pg.cmd({"cmd": "clear_props"})
    pg.cmd({"cmd": "clear_pins"})
    if x is None:
        pg.cmd({"cmd": "set_room", "width": 2.4, "height": 1.5})
        pg.wait(300)
        pg.cmd({"cmd": "test_place", "body": 0, "pos": [0.0, 0.0, 0.0], "rest": True})
    else:
        pg.cmd({"cmd": "set_room", "width": 19.2, "height": 1.5})
        pg.wait(300)
        pg.cmd({"cmd": "test_place", "body": 0, "pos": [x, 0.0, 0.0], "rest": True})
    pg.ev("() => window.__squishyBuild.follow()")
    # The view eases to Boop (a speed and an acceleration limit): wait until it stops.
    pg.wait(150)
    settle_view(pg)
    pg.wait(1200)


def record(report: dict[str, Any], gesture: str, case: dict[str, Any], hit: bool) -> None:
    g = report["gestures"].setdefault(gesture, {"tries": 0, "misses": 0, "cases": []})
    g["tries"] += 1
    if not hit:
        g["misses"] += 1
    if "aim_shows_hit" in case:
        # Does the aim line tell the truth? Its ring on Boop and the hit must agree.
        g["line_agrees"] = g.get("line_agrees", 0) + (1 if bool(case["aim_shows_hit"]) == hit else 0)
    case["hit"] = hit
    g["cases"].append(case)


def prop_hit(pg: Page, since: int, wait_ms: float = 1500) -> tuple[bool, int]:
    """Wait for an impact of a prop on Boop after frame `since`."""
    t_end = time.monotonic() + wait_ms / 1000.0
    while time.monotonic() < t_end:
        for e in pg.events_since(since):
            if e["type"] == EV_IMPACT and (e["b"] & 0xF0000000) == PROP_PARTY and (e["a"] & 0xF0000000) == SOFT_PARTY:
                return True, int(e["frame"])
        pg.wait(60)
    return False, -1


def slingshot(
    pg: Page,
    tool: int,
    press: tuple[float, float],
    pull: tuple[float, float],
    steps: int = 8,
    aim_part: tuple[str, list[str], int, int] | None = None,
) -> dict[str, Any]:
    """Press, pull back in `steps` moves, let go. With `aim_part`, the press point is read in
    the page just before the press."""
    pg.ev("(t) => window.__squishy.selectTool(t)", tool)
    page = pg.page
    if aim_part is not None:
        ap = aim_now(pg, *aim_part)
        if ap is None:
            return {"skipped": True}
        press = (ap["screen"][0], ap["screen"][1])
    page.mouse.move(press[0], press[1])
    page.mouse.down()
    for i in range(1, steps + 1):
        page.mouse.move(press[0] + pull[0] * i / steps, press[1] + pull[1] * i / steps)
        pg.wait(16)
    st = pg.ev("() => window.__squishy.getSlingshotState()")
    page.mouse.up()
    return st


def body_flags(pg: Page) -> int:
    bodies = pg.ev("() => window.__squishy.getMetrics().bodies") or []
    return int(bodies[0].get("flags", 0)) if bodies else 0


def boop_hit_by_tool(pg: Page, since: int, wait_ms: float = 700) -> bool:
    """A hit of the Hand's slap on Boop: an impact of Boop with no other party (b = 0)."""
    t_end = time.monotonic() + wait_ms / 1000.0
    while time.monotonic() < t_end:
        for e in pg.events_since(since):
            if e["type"] == EV_IMPACT and (e["a"] & 0xF0000000) == SOFT_PARTY and e["b"] == 0:
                return True
        pg.wait(50)
    return False


def motions(args: argparse.Namespace) -> list[tuple[str, list[float] | None, float]]:
    """Boop's motion at the press: (name, launch velocity or None, height of the place)."""
    out: list[tuple[str, list[float] | None, float]] = [("still", None, 0.0)]
    if not args.quick:
        out += [("sliding", [1.6, 0.0, 0.0], 0.0), ("falling", [0.0, 0.0, 0.0], 0.9), ("hopping", [-0.8, 3.0, 0.0], 0.0)]
    return out


def start_motion(pg: Page, place: float | None, motion: tuple[str, list[float] | None, float]) -> None:
    """Put Boop back at rest at his place, then start his motion (a slide, a fall, a hop)."""
    name, vel, y = motion
    x = 0.0 if place is None else place
    pg.cmd({"cmd": "test_place", "body": 0, "pos": [x, y, 0.0], "rest": True})
    if name == "still":
        pg.wait(500)
        settle_view(pg)
        pg.wait(200)
        return
    pg.wait(120 if name != "falling" else 30)
    if vel is not None and any(abs(v) > 0 for v in vel):
        pg.cmd({"cmd": "test_launch", "body": 0, "vel": vel})
    pg.wait(90)


def run_place(pg: Page, place: float | None, parts: list[str], vw: int, vh: int, args: argparse.Namespace, report: dict[str, Any]) -> None:
    place_boop(pg, place)
    label = "start room" if place is None else f"x={place:+.1f}"
    report["places"].append(label)
    pulls = [(0.0, 60.0), (0.0, 320.0)] if not args.quick else [(0.0, 320.0)]
    tools = [BALL, CRATE, BOWLING] if not args.quick else [BALL]
    stride = 1 if not args.quick else 2

    sections = set(args.sections.split(","))
    # 1. Props: a press on the drawn Boop and a pull back (still and moving Boop).
    for motion in motions(args) if "props" in sections else []:
        for tool in tools:
            for pull in pulls:
                start_motion(pg, place, motion)
                surf = pg.surface(3)
                for k, ap in enumerate(aim_points(surf, parts, vw, vh)):
                    if motion[0] != "still" and k % 2 == 1:
                        continue  # a moving Boop: fewer parts, the motion is the test
                    if k > 0 and motion[0] != "still":
                        start_motion(pg, place, motion)
                    if k % stride:
                        continue
                    since = pg.frames()["last"]
                    moving = motion[0] != "still"
                    st = slingshot(pg, tool, tuple(ap["screen"]), pull, aim_part=(ap["part"], parts, vw, vh))
                    if st.get("skipped"):
                        continue
                    hit, _f = prop_hit(pg, since)
                    record(
                        report,
                        f"{PROP_TOOLS[tool]}_on_boop" + ("" if motion[0] == "still" else "_moving"),
                        {
                            "place": label,
                            "motion": motion[0],
                            "part": ap["part"],
                            "pull_px": pull[1],
                            "mode": st.get("mode"),
                            "speed": round(float(st.get("speed") or 0.0), 1),
                            "aim_shows_hit": bool(st.get("hitBoop")),
                            "start": [round(v, 3) for v in (st.get("startPos") or [])],
                            "vel": [round(v, 2) for v in (st.get("vel") or [])],
                            "aim_world": [round(v, 3) for v in ap["world"]],
                        },
                        hit,
                    )
                    pg.cmd({"cmd": "clear_props"})
                    if motion[0] == "still":
                        start_motion(pg, place, motion)

    # 2. The open-space slingshot: a press beside Boop, a pull straight away from him.
    for tool in tools if "open" in sections else []:
        for side in ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (-0.7, -0.7)):
            for pull_px in ((70.0, 300.0) if not args.quick else (300.0,)):
                start_motion(pg, place, ("still", None, 0.0))
                bb = pg.ev("() => window.__squishy.getBodyScreenBounds(0)")
                cx, cy = bb["cx"], bb["cy"]
                hgt = max(20.0, bb["maxY"] - bb["minY"])
                press = (cx + side[0] * hgt * 1.4, cy + side[1] * hgt * 1.4)
                press = (min(vw - 6.0, max(6.0, press[0])), min(vh - 6.0, max(6.0, press[1])))
                dx, dy = press[0] - cx, press[1] - cy
                dn = math.hypot(dx, dy) or 1.0
                pull = (dx / dn * pull_px, dy / dn * pull_px)
                since = pg.frames()["last"]
                st = slingshot(pg, tool, press, pull)
                hit, _f = prop_hit(pg, since)
                record(
                    report,
                    f"{PROP_TOOLS[tool]}_open_space",
                    {
                        "place": label,
                        "side": side,
                        "pull_px": pull_px,
                        "mode": st.get("mode"),
                        "speed": round(float(st.get("speed") or 0.0), 1),
                        "aim_shows_hit": bool(st.get("hitBoop")),
                        "start": [round(v, 3) for v in (st.get("startPos") or [])],
                        "vel": [round(v, 2) for v in (st.get("vel") or [])],
                    },
                    hit,
                )
                pg.cmd({"cmd": "clear_props"})

    # 3. Hand: a press on the drawn Boop takes him (still and moving).
    page = pg.page
    for motion in motions(args) if "hand" in sections else []:
        start_motion(pg, place, motion)
        for k, ap in enumerate(aim_points(pg.surface(3), parts, vw, vh)):
            if k > 0:
                start_motion(pg, place, motion)
            pg.ev("(t) => window.__squishy.selectTool(t)", HAND)
            ap_now = aim_now(pg, ap["part"], parts, vw, vh)
            if ap_now is None:
                continue
            ap = ap_now
            page.mouse.move(*ap["screen"])
            page.mouse.down()
            pg.wait(180)
            grabbed = (body_flags(pg) & 0x1) != 0 or bool(
                pg.ev("() => (window.__squishy.getMetrics().markersCount || 0) > 0")
            )
            page.mouse.up()
            record(report, "hand" + ("" if motion[0] == "still" else "_moving"), {"place": label, "motion": motion[0], "part": ap["part"]}, grabbed)
            pg.wait(250)

    # 4. Slap: a tap on each part, and swipes across Boop at three speeds.
    start_motion(pg, place, ("still", None, 0.0))
    for ap in aim_points(pg.surface(3), parts, vw, vh) if "slap" in sections else []:
        pg.ev("(t) => window.__squishy.selectTool(t)", SLAP)
        ap = aim_now(pg, ap["part"], parts, vw, vh)
        if ap is None:
            continue
        since = pg.frames()["last"]
        page.mouse.move(*ap["screen"])
        page.mouse.down()
        pg.wait(40)
        page.mouse.up()
        record(report, "slap_tap", {"place": label, "part": ap["part"]}, boop_hit_by_tool(pg, since))
        start_motion(pg, place, ("still", None, 0.0))
    for speed_name, span_px, n_moves, gap_ms in (("slow", 260.0, 26, 16), ("fast", 520.0, 6, 16), ("very_fast", 900.0, 3, 16)) if "slap" in sections else ():
        for ap in aim_points(pg.surface(3), parts, vw, vh):
            if ap["part"] not in ("head", "torso", "leg_l", "arm_r"):
                continue
            pg.ev("(t) => window.__squishy.selectTool(t)", SLAP)
            ap = aim_now(pg, ap["part"], parts, vw, vh)
            if ap is None:
                continue
            sx, sy = ap["screen"]
            # The swipe stays on the screen, centred on the point (a press off the page is no press)
            half = max(40.0, min(span_px * 0.5, sx - 8.0, vw - 8.0 - sx))
            a = (sx - half, sy)
            since = pg.frames()["last"]
            page.mouse.move(*a)
            page.mouse.down()
            pg.wait(30)
            for i in range(1, n_moves + 1):
                page.mouse.move(a[0] + 2.0 * half * i / n_moves, sy)
                pg.wait(gap_ms)
            page.mouse.up()
            record(
                report,
                f"slap_swipe_{speed_name}",
                {"place": label, "part": ap["part"], "span_px": round(2.0 * half, 1), "moves": n_moves, "x0": round(a[0], 1), "y": round(sy, 1)},
                boop_hit_by_tool(pg, since),
            )
            start_motion(pg, place, ("still", None, 0.0))

    # 5. Nail: a press on the drawn Boop puts a nail in him.
    start_motion(pg, place, ("still", None, 0.0))
    for ap in aim_points(pg.surface(3), parts, vw, vh) if "nail" in sections else []:
        pg.cmd({"cmd": "clear_pins"})
        pg.wait(100)
        pg.ev("(t) => window.__squishy.selectTool(t)", NAIL)
        ap = aim_now(pg, ap["part"], parts, vw, vh)
        if ap is None:
            continue
        page.mouse.move(*ap["screen"])
        page.mouse.down()
        pg.wait(60)
        page.mouse.up()
        pg.wait(250)
        pins = pg.ev("() => window.__squishy.getPinMarkers()") or []
        record(report, "nail", {"place": label, "part": ap["part"], "pins": len(pins)}, len(pins) > 0)
    pg.cmd({"cmd": "clear_pins"})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--places", default="-6,0,6", help="Boop's x places in the 8x hall (m)")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--max-miss", type=float, default=0.0)
    ap.add_argument("--label", default="run")
    ap.add_argument("--sections", default="props,open,hand,slap,nail", help="which gestures to measure")
    ap.add_argument("--python", default=sys.executable)
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
