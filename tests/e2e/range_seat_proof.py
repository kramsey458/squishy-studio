#!/usr/bin/env python3
"""Proof of Boop's seat in the launcher, by the page's pixels on a real GPU (docs/RANGE.md section 5).

The owner's fault of 2026-12-07: on the web preview Boop stood on the floor beside the sling while
the aim showed, and the pouch did not move. Proof 2 passed all the same: it read the page's own
state, in a headless browser on the CPU, connected to a server that had loaded Boop before the page
came. This proof reads what is drawn, the way a player meets it:

  - a headed Chromium on the real GPU (it fails on a software renderer unless --allow-cpu). Its
    window opens off every screen (--window-x), so a person's mouse on this computer cannot send
    the page a pointer move during a drag (a headed window takes the system mouse: one run lost
    its drag that way), with Chrome's throttle of hidden windows turned off;
  - the web preview by default (built fresh: its server runs in the page's worker, and the page
    connects before that server has loaded Boop), or the Python server (--target server);
  - the Room first, each of the four materials, then the Range button, then real pointer drags;
  - Boop's drawn pixels: two screenshots, one with his body drawn and one with it on a render
    layer that the camera does not draw (the test hook drawBoop).

Each launcher is measured at the play view (zoom 1): a stage opens at its start zoom (wider, so
that its first goal shows: client/src/range_logic.js startZoom), and the proof turns the wheel up to
the play view and presses Space (back to Boop) first, as a player can. Its pixel floors are the play
view's, and main measures there too (a stage opened at zoom 1 before), so the two compare. On
2026-12-08 the sling's band check failed at both zooms and on main (docs/worklog/opus-range.md
section 24.5), with the picture showing both bands from the fork tips to the pouch. The start
views have their own proof (tests/e2e/range_pull_shots.py).

For the sling (stage 1) and the Spring Cannon (stage 3, opened with the test hook range_kit) it
asserts:
  rest    his drawn body sits on the pouch (on the cannon's plate), not beside the launcher
  drag    at a light, a middle and a full drag (the pull times the page's full drag) he moves back
          with the pointer, along its line, by the pull times the pouch's whole travel on the screen,
          within 0.15 of that travel plus 6 px, and the page's aim is that drag (the pull within
          0.03, the angle within 1.5 deg)
  bands   the sling's bands run from the fork tips to the pouch, and they stretch with the drag
  plate   the cannon's plate moves back with the charge, 1 to 1
  release he leaves from the seat (in flight within 5 s, his drawn body's first place in flight,
          measured from the launcher, not behind the full draw)

The web preview loads Pyodide from its pinned CDN version (client/src/preview_worker.js), as the
published page does. Screenshots of each step go to --out.

Usage:
    python tests/e2e/range_seat_proof.py [--target preview|server] [--size 1920x1080] [--out DIR]
                                         [--json FILE] [--materials 0,1,2,3] [--allow-cpu]
                                         [--window-x PX]
"""

from __future__ import annotations

import argparse
import functools
import http.server
import io
import json
import math
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
MATERIALS = {0: "jelly", 1: "gummy", 2: "rubber", 3: "dough"}
PULLS = (("light", 0.3), ("middle", 0.6), ("full", 1.0))
ANGLE = {"sling": 30.0, "cannon": 10.0}  # each launcher's rest angle on a fresh save (REST_DEG): the seat at rest is the drag's start
DIFF_MIN = 90  # the sum of |RGB| change of a pixel that Boop's body covers (his skin on the pale stage)
MIN_PIXELS = 400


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


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass


def serve_dir(root: Path) -> tuple[str, Any]:
    port = free_port()
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}/", httpd


def grab(pg: Any) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(pg.screenshot())).convert("RGB"), dtype=np.int16)


class Seat:
    def __init__(self, pg: Any, out: Path, tag: str) -> None:
        self.pg = pg
        self.out = out
        self.tag = tag
        self.rows: list[dict[str, Any]] = []
        self.shots: list[str] = []

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def wait(self, pred: Any, timeout: float, what: str) -> dict[str, Any]:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            s = self.st()
            if pred(s):
                return s
            time.sleep(0.1)
        raise TimeoutError(f"{self.tag}: {what}")

    def to_play_view(self) -> float:
        """The wheel up (closer) over Boop to the play view, then Space (back to Boop): the zoom."""
        sp = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        self.pg.mouse.move(float(sp["boop"]["x"]), float(sp["boop"]["y"]))
        for _ in range(8):
            self.pg.mouse.wheel(0, -100)
            time.sleep(0.06)
        time.sleep(1.0)
        self.pg.keyboard.press("Space")
        s = self.wait(lambda s: not (s.get("plan") or {}).get("away"), 5, "the play view")
        time.sleep(0.8)
        return float((s.get("plan") or {}).get("zoom") or 0)

    def measure(self, name: str, window: tuple[float, float, float]) -> dict[str, Any]:
        """Boop's drawn pixels near the launcher: their box and centre (CSS px), and the picture without him."""
        a = grab(self.pg)
        self.pg.evaluate("() => window.__squishyRange.drawBoop(false)")
        self.pg.wait_for_timeout(150)
        b = grab(self.pg)
        self.pg.evaluate("() => window.__squishyRange.drawBoop(true)")
        self.pg.wait_for_timeout(100)
        p = self.out / f"{self.tag}_{name}.png"
        Image.fromarray(a.astype(np.uint8)).save(p)
        self.shots.append(str(p))
        # His pixels: a change of colour, not only of light (his cast shadow on the barrel or the ground
        # darkens what is under it without a change of hue), or a very large change (his dark eyes)
        diff = np.abs(a - b).sum(axis=2)
        ca = a / (a.sum(axis=2, keepdims=True) + 1.0)
        cb = b / (b.sum(axis=2, keepdims=True) + 1.0)
        hue = np.abs(ca - cb).sum(axis=2)
        d = ((diff > DIFF_MIN) & (hue > 0.06)) | (diff > 360)
        # Near the launcher only (a far cloud or a hill that moves between the two pictures is no part of him)
        cx, cy, r = window
        h, w = d.shape
        x0, x1 = max(0, int(cx - r)), min(w, int(cx + r))
        y0, y1 = max(0, int(cy - r)), min(h, int(cy + r))
        win = np.zeros_like(d)
        win[y0:y1, x0:x1] = True
        d &= win
        # Reject scattered 1-2 px swaying grass/foliage diffs (range_look wind) so only Boop's solid body remains.
        # Our 3D near sling band passes in front of Boop's torso, splitting his head and lower body into two
        # nearby solid blobs (~6 px apart), so keep the largest blob plus any solid >=60 px blob within 24 px.
        if d.any():
            p = np.pad(d.astype(np.uint8), 1)
            nbr = (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
                   + p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
                   + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:])
            solid = d & (nbr >= 5)
            if int(solid.sum()) >= MIN_PIXELS:
                sy, sx = np.nonzero(solid)
                pts = set(zip(sy.tolist(), sx.tolist()))
                comps: list[list[tuple[int, int]]] = []
                while pts:
                    seed = pts.pop()
                    comp = [seed]
                    stack = [seed]
                    while stack:
                        cy0, cx0 = stack.pop()
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                nb = (cy0 + dy, cx0 + dx)
                                if nb in pts:
                                    pts.remove(nb)
                                    comp.append(nb)
                                    stack.append(nb)
                    comps.append(comp)
                comps.sort(key=len, reverse=True)
                main = comps[0]
                my0 = min(q[0] for q in main)
                my1 = max(q[0] for q in main)
                mx0 = min(q[1] for q in main)
                mx1 = max(q[1] for q in main)
                kept = list(main)
                pad_px = 24
                for comp in comps[1:]:
                    if len(comp) < 60:
                        continue
                    cy0 = min(q[0] for q in comp)
                    cy1 = max(q[0] for q in comp)
                    cx0 = min(q[1] for q in comp)
                    cx1 = max(q[1] for q in comp)
                    if cx1 >= mx0 - pad_px and cx0 <= mx1 + pad_px and cy1 >= my0 - pad_px and cy0 <= my1 + pad_px:
                        kept.extend(comp)
                        my0, my1 = min(my0, cy0), max(my1, cy1)
                        mx0, mx1 = min(mx0, cx0), max(mx1, cx1)
                if len(kept) >= MIN_PIXELS:
                    d = np.zeros_like(d)
                    by, bx = zip(*kept)
                    d[np.array(by), np.array(bx)] = True
        ys, xs = np.nonzero(d)
        n = int(len(xs))
        if n < MIN_PIXELS:
            return {"n": n, "found": False, "nobody": b}
        # The rows and columns that hold most of him (a few stray pixels at the edges do not count)
        lo_x, hi_x = np.percentile(xs, [1, 99])
        lo_y, hi_y = np.percentile(ys, [1, 99])
        return {
            "n": n,
            "found": True,
            "cx": float(xs.mean()),
            "cy": float(ys.mean()),
            "x0": float(lo_x),
            "x1": float(hi_x),
            "y0": float(lo_y),
            "y1": float(hi_y),
            "nobody": b,
        }

    @staticmethod
    def band_share(img: np.ndarray, a: dict[str, float], b: dict[str, float]) -> float:
        """The share of a 3D band's unoccluded drawn line (from fork tip to pouch lug) that is band-coloured (red, tier 0)."""
        h, w, _ = img.shape
        hits = 0
        seen = 0
        for k in range(12, 89):
            t = k / 100.0
            x = int(round(a["x"] + (b["x"] - a["x"]) * t))
            y = int(round(a["y"] + (b["y"] - a["y"]) * t))
            if not (0 <= x < w and 0 <= y < h):
                continue
            hit = False
            occluded = False
            for dy in (-2, -1, 0, 1, 2):
                for dx in (-2, -1, 0, 1, 2):
                    yy, xx = min(h - 1, max(0, y + dy)), min(w - 1, max(0, x + dx))
                    r, g, bl = (int(v) for v in img[yy, xx])
                    if r - max(g, bl) > 38:
                        hit = True
                        break
                    if min(r, g, bl) > 200 or max(r, g, bl) < 70:
                        occluded = True  # the aim's solid white arrow or its dark rim over the band
                if hit:
                    break
            if not hit and occluded:
                continue
            seen += 1
            hits += 1 if hit else 0
        return hits / seen if seen >= 10 else 0.0

    def run_launcher(self, launcher: str) -> dict[str, Any]:
        s = self.st()
        sp = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        full = float(sp["fullPx"])  # the pouch's (the plate's) whole travel on the screen
        drag_full = float(sp.get("dragPx") or full)  # the drag of a full pull
        ls = self.pg.evaluate("() => window.__squishyRange.launcherScreen()")
        seat_px = sp["boop"]  # where the page's logic puts him (a cross-check only: the pixels decide)
        anchor = ls["pouch"] if launcher == "sling" else ls["plate"]
        window = (float(anchor["x"]), float(anchor["y"]), 3.5 * full + 220.0)
        row: dict[str, Any] = {"launcher": launcher, "full_px": round(full, 1), "drag_px": round(drag_full, 1), "checks": {}}
        rest = self.measure(f"{launcher}_rest", window)
        ok_found = rest["found"]
        row["checks"]["found"] = {"ok": ok_found, "pixels": rest["n"]}
        if not ok_found:
            row["ok"] = False
            return row
        H = rest["y1"] - rest["y0"]
        W = rest["x1"] - rest["x0"]
        if launcher == "sling":
            P = ls["pouch"]
            # The 3D curved leather cradle cups behind Boop's spine/pelvis (x0) and under his lower torso/seat
            on = rest["x0"] - 0.25 * W <= P["x"] <= rest["x1"] + 0.1 * W and rest["y0"] + 0.35 * H <= P["y"] <= rest["y1"] + 0.25 * H
        else:
            P = ls["plate"]
            g = 0.35 * max(W, H)
            on = rest["x0"] - g <= P["x"] <= rest["x1"] + g and rest["y0"] - g <= P["y"] <= rest["y1"] + g
        row["checks"]["rest"] = {
            "ok": bool(on),
            "boop_box": [round(rest["x0"]), round(rest["y0"]), round(rest["x1"]), round(rest["y1"])],
            "boop_centre": [round(rest["cx"]), round(rest["cy"])],
            "seat_point": [round(P["x"]), round(P["y"])],
            "logic_seat": [round(seat_px["x"]), round(seat_px["y"])],
        }
        # A real drag from where he is drawn, back against the aim (a sling's pull, a cannon's charge)
        a = math.radians(ANGLE[launcher])
        x, y = rest["cx"], rest["cy"]
        self.pg.mouse.move(x, y)
        self.pg.mouse.down()
        done = 0.0
        drags = []
        rest_len = [math.hypot(e[1]["x"] - e[0]["x"], e[1]["y"] - e[0]["y"]) for e in ls["straps"]]
        plate0 = ls["plate"]
        last = None
        for name, pull in PULLS:
            for k in range(1, 7):
                f = done + (pull - done) * k / 6
                self.pg.mouse.move(x - f * drag_full * math.cos(a), y + f * drag_full * math.sin(a))
                time.sleep(0.03)
            done = pull
            time.sleep(0.5)
            m = self.measure(f"{launcher}_{name}", window)
            lsk = self.pg.evaluate("() => window.__squishyRange.launcherScreen()")
            aim = self.st().get("aim") or {}
            want = (-pull * full * math.cos(a), pull * full * math.sin(a))
            tol = 0.15 * full + 6.0
            dr: dict[str, Any] = {"drag": name, "pull_sent": aim.get("pull"), "angle_sent": aim.get("angleDeg")}
            if not m["found"]:
                dr.update({"ok": False, "why": "Boop not found"})
            else:
                got = (m["cx"] - rest["cx"], m["cy"] - rest["cy"])
                err = math.hypot(got[0] - want[0], got[1] - want[1])
                # The page's own aim is the drag that was made (a stray pointer move would change it)
                sent_ok = (aim.get("pull") is not None and abs(float(aim["pull"]) - pull) <= 0.03
                           and abs(float(aim.get("angleDeg", 999.0)) - ANGLE[launcher]) <= 1.5)
                dr.update({"moved_px": [round(got[0], 1), round(got[1], 1)], "want_px": [round(want[0], 1), round(want[1], 1)],
                           "err_px": round(err, 1), "tol_px": round(tol, 1), "aim_ok": bool(sent_ok), "ok": err <= tol and sent_ok})
            if launcher == "sling":
                shares = [self.band_share(m["nobody"], e[0], e[1]) for e in lsk["straps"]]
                lens = [math.hypot(e[1]["x"] - e[0]["x"], e[1]["y"] - e[0]["y"]) for e in lsk["straps"]]
                stretch = max(l1 - l0 for l0, l1 in zip(rest_len, lens))
                # The straps start at the fork tips (the bands hang from the fork, not from the air)
                tip_gap = max(min(math.hypot(e[0]["x"] - t["x"], e[0]["y"] - t["y"]), math.hypot(e[1]["x"] - t["x"], e[1]["y"] - t["y"]))
                              for e, t in zip(lsk["straps"], lsk["tips"]))
                dr["bands"] = {"share": [round(v, 2) for v in shares], "stretch_px": round(stretch, 1), "tip_gap_px": round(tip_gap, 1)}
                ok_b = min(shares) >= 0.5 and stretch >= 0.45 * pull * full and tip_gap <= 6.0
                dr["bands"]["ok"] = ok_b
                dr["ok"] = dr["ok"] and ok_b
            else:
                pm = (lsk["plate"]["x"] - plate0["x"], lsk["plate"]["y"] - plate0["y"])
                perr = math.hypot(pm[0] - want[0], pm[1] - want[1])
                dr["plate"] = {"moved_px": [round(pm[0], 1), round(pm[1], 1)], "err_px": round(perr, 1), "ok": perr <= tol}
                dr["ok"] = dr["ok"] and dr["plate"]["ok"]
            drags.append(dr)
            last = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        row["checks"]["drags"] = drags
        # The release: he leaves from the seat. The camera starts to follow him at the launch, so the
        # two-picture mask does not hold here: his drawn body's place (its matrix) against the
        # launcher's, both read in one call, is not behind the full draw
        self.pg.mouse.up()
        t0 = time.monotonic()
        first = None
        while time.monotonic() - t0 < 5.0:
            s = self.st()
            if s["phase"] == "flight":
                first = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
                p = self.out / f"{self.tag}_{launcher}_released.png"
                self.pg.screenshot(path=str(p))
                self.shots.append(str(p))
                break
            time.sleep(0.02)

        def rel(sp: dict[str, Any]) -> tuple[float, float]:
            return (sp["boop"]["x"] - sp["launcher"]["x"], sp["boop"]["y"] - sp["launcher"]["y"])

        rel_ok = first is not None and last is not None and rel(first)[0] >= rel(last)[0] - 0.3 * full
        row["checks"]["release"] = {"ok": bool(rel_ok), "flight": first is not None,
                                    "full_draw_from_launcher_px": None if last is None else [round(v, 1) for v in rel(last)],
                                    "first_flight_from_launcher_px": None if first is None else [round(v, 1) for v in rel(first)]}
        row["ok"] = all(v.get("ok", True) for k, v in row["checks"].items() if isinstance(v, dict)) and all(d["ok"] for d in drags)
        return row


def off_screen_x() -> int:
    """An x to the right of every screen (Windows; elsewhere a large x), for the headed window."""
    try:
        import ctypes

        u = ctypes.windll.user32  # type: ignore[attr-defined]
        return int(u.GetSystemMetrics(76) + u.GetSystemMetrics(78)) + 200  # the virtual screen's left + width
    except Exception:
        return 10000


def run_material(pw: Any, base: str, size: tuple[int, int], mat: int, out: Path, allow_cpu: bool, ready_s: float,
                 window_x: int) -> dict[str, Any]:
    w, h = size
    tag = f"{w}x{h}_{MATERIALS[mat]}"
    b = pw.chromium.launch(headless=False, args=[
        "--ignore-gpu-blocklist", f"--window-position={window_x},0",
        # A window off the screens is "occluded": keep its frames and timers at full rate
        "--disable-features=CalculateNativeWinOcclusion", "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
    ])
    ctx = b.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    res: dict[str, Any] = {"material": MATERIALS[mat], "size": f"{w}x{h}", "rows": []}
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=ready_s * 1000)
        pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
        time.sleep(1.0)
        rend = pg.evaluate("() => window.__squishy.renderer") or {}
        res["renderer"] = rend.get("renderer")
        cpu = any(k in str(rend.get("renderer", "")).lower() for k in ("swiftshader", "llvmpipe", "software"))
        res["real_gpu"] = not cpu
        if cpu and not allow_cpu:
            res["ok"] = False
            res["why"] = "a software renderer: this proof needs the real GPU"
            return res
        res["hello_surf_part"] = pg.evaluate("() => ((window.__squishy.hello || {}).range?.parts?.surf_part || '').length")
        # The Python server keeps the Range (on, its stage and launcher) between page loads: the Room
        # and stage 1 with the sling first, as a new player starts (a preview page starts so)
        if pg.evaluate("() => window.__squishyRange.getState().on"):
            pg.evaluate("(c) => window.__squishy.sendCommand(c)", {"cmd": "range", "on": False})
            t0 = time.monotonic()
            while pg.evaluate("() => window.__squishyRange.getState().on"):
                if time.monotonic() - t0 > 15:
                    raise TimeoutError("the Room")
                time.sleep(0.1)
            time.sleep(1.0)
        pg.evaluate("(c) => window.__squishy.sendCommand(c)", {"cmd": "range_level", "level": 0, "launcher": "sling"})
        time.sleep(0.3)
        # As a player: the material in the Room, then the Range
        pg.click(f'#preset-bar [data-preset-id="{mat}"]')
        time.sleep(1.5)
        pg.click("#btn-range")
        P = Seat(pg, out, tag)
        P.wait(lambda s: s["on"] and s["phase"] == "room" and s["intro"] == "done", 15, "the stage intro")
        time.sleep(0.8)
        zoom = P.to_play_view()
        res["rows"].append(P.run_launcher("sling"))
        res["rows"][-1]["zoom"] = round(zoom, 3)
        res["rows"][-1]["ok"] = res["rows"][-1]["ok"] and abs(zoom - 1.0) < 1e-6
        P.wait(lambda s: s["phase"] == "tally" and s["card"], 60, "the run card")
        # The Spring Cannon on stage 3 (the first stage where a player picks the launcher)
        pg.evaluate("(c) => window.__squishy.sendCommand(c)", {"cmd": "range_kit", "cannon": 1, "open": 6})
        time.sleep(0.5)
        pg.click("#btn-range-stages")
        pg.click("#btn-range-stage-3")
        P.wait(lambda s: s["phase"] == "room" and s["level"] == 2 and s["intro"] == "done", 20, "stage 3")
        # Key 2 picks the cannon. The page drops a key that comes before the kit or while the
        # launcher picks are hidden (range_mode pickLauncher): up to three presses, the tries kept
        for tries in range(1, 4):
            pg.keyboard.press("Digit2")
            try:
                P.wait(lambda s: s["launcher"] == "cannon", 4, "the cannon")
                break
            except TimeoutError:
                if tries == 3:
                    raise
        res["cannon_key_presses"] = tries
        time.sleep(1.0)
        zoom = P.to_play_view()
        res["rows"].append(P.run_launcher("cannon"))
        res["rows"][-1]["zoom"] = round(zoom, 3)
        res["rows"][-1]["ok"] = res["rows"][-1]["ok"] and abs(zoom - 1.0) < 1e-6
        res["shots"] = P.shots
        res["errors"] = errs[:10]
        res["ok"] = bool(res["rows"]) and all(r["ok"] for r in res["rows"]) and not errs
        return res
    except Exception as exc:  # a step that never came is a failure with its reason
        res["ok"] = False
        res["why"] = f"{type(exc).__name__}: {exc}"
        return res
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=("preview", "server"), default="preview")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_seat")
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--materials", default="0,1,2,3")
    ap.add_argument("--allow-cpu", action="store_true")
    ap.add_argument("--window-x", type=int, default=None, help="the headed window's x (default: right of every screen)")
    ap.add_argument("--preview-dir", type=Path, default=None, help="a preview build to use as it is (default: build one)")
    args = ap.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    mats = [int(v) for v in args.materials.split(",") if v.strip()]
    proc = None
    httpd = None
    if args.target == "preview":
        root = args.preview_dir
        if root is None:
            root = out / "preview"
            subprocess.run([sys.executable, str(REPO / "scripts" / "build_preview.py"), "--out", str(root)], check=True, cwd=REPO)
        base, httpd = serve_dir(root)
        ready_s = 240.0
    else:
        port = free_port()
        proc = subprocess.Popen([sys.executable, "-m", "server", "--port", str(port), "--no-pid-file", "--no-cmdlog"],
                                cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        base = f"http://127.0.0.1:{port}/"
        wait_http(base)
        ready_s = 60.0
    results = []
    try:
        with sync_playwright() as pw:
            for m in mats:
                wx = off_screen_x() if args.window_x is None else args.window_x
                r = run_material(pw, base, (w, h), m, out, args.allow_cpu, ready_s, wx)
                results.append(r)
                print(json.dumps({k: r.get(k) for k in ("material", "ok", "why", "real_gpu", "hello_surf_part")}), flush=True)
                for row in r.get("rows", []):
                    print("   ", row["launcher"], "ok" if row["ok"] else "FAIL", json.dumps(row["checks"].get("rest")),
                          [(d["drag"], d.get("err_px"), (d.get("bands") or d.get("plate") or {}).get("ok")) for d in row["checks"].get("drags", [])], flush=True)
    finally:
        if proc:
            proc.terminate()
        if httpd:
            httpd.shutdown()
    ok = bool(results) and all(r.get("ok") for r in results)
    report = {"target": args.target, "size": f"{w}x{h}", "ok": ok, "materials": results}
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print("SEAT PROOF", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
