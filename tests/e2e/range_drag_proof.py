#!/usr/bin/env python3
"""Proof 1 by a player's hand: every stage clears by a real pointer drag, for each material (docs/RANGE.md 9).

Proof 1 (tests/server/range_proof.py) launches by command, so it cannot see what a drag sends. The
owner's fault of 2026-12-07 ("its impossible to break the cardboard door on stage 1 now") came from
the drag: a full pull had become a drag of the sling's stroke on the screen (about 130 px at 1920
wide), so a habitual drag was a full pull, and a full pull knocks Boop out by design.

This proof plays as a person does:
  - a headed Chromium on the real GPU (it fails on a software renderer unless --allow-cpu); its window
    opens off every screen, so a person's mouse on this computer cannot reach the page;
  - the Room first, a material from the Room's bar, then the Range button;
  - on each stage, the kit that the scripted player owns there (range_levels tests.kit, set with the
    test hook range_kit) and the stage's launcher;
  - real pointer drags from the launcher, back along the stage's test angle, from a pull of 0.40 up in
    steps of 0.05 (a drag of that share of the page's full drag), each released, the run read from
    the run card, then a fresh stage (range_level).

For each material and stage it asserts:
  aim     the page sends the drag that was made (the pull within 0.03, the angle within 1.5 deg)
  clear   at least one drag clears the stage, and one such drag ends inside the page
  room    every drag that it makes ends inside the page (the launcher leaves room to pull)
  window  the drags that clear span at least --min-window-px on the screen (a band that a hand can
          hold: the clear pulls' span plus one step, times the full drag in px)
and it records the clear window in pull and in px. A stage that no drag clears with the first kit is
a design fault, and the proof says so with the numbers.

Usage:
    python tests/e2e/range_drag_proof.py [--target server|preview] [--size 1920x1080] [--materials 0,1,2,3]
                                         [--stages 1,2,3,4,5,6] [--min-window-px 30] [--json FILE]
                                         [--allow-cpu] [--window-x PX]
"""

from __future__ import annotations

import argparse
import functools
import http.server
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

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from server import range_levels as rl  # noqa: E402

MATERIALS = {0: "jelly", 1: "gummy", 2: "rubber", 3: "dough"}
KIT_KEYS = ("sling", "cannon", "helmet", "kneepads", "chestpad")
STEP = 0.05
PULL_FROM = 0.40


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


def off_screen_x() -> int:
    """An x to the right of every screen (Windows; elsewhere a large x), for the headed window."""
    try:
        import ctypes

        u = ctypes.windll.user32  # type: ignore[attr-defined]
        return int(u.GetSystemMetrics(76) + u.GetSystemMetrics(78)) + 200
    except Exception:
        return 10000


class Player:
    def __init__(self, pg: Any) -> None:
        self.pg = pg

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def wait(self, pred: Any, timeout: float, what: str) -> dict[str, Any]:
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
        """A fresh stage with the test kit (a clear pays, and the wallet then sets its own kit)."""
        self.cmd({"cmd": "range_kit", **kit, "open": 6})
        self.cmd({"cmd": "range_level", "level": index, "launcher": launcher})
        self.wait(lambda s: s["phase"] == "room" and s["level"] == index and s["launcher"] == launcher and not s.get("card"), 20, f"stage {index + 1}")
        self.wait(lambda s: s.get("intro") in ("done", None, False, ""), 10, "the stage intro")
        time.sleep(0.5)

    def full_drag_px(self) -> float:
        """The page's full drag on the screen (px): from its own read-out, or measured by a drag."""
        sp = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        if sp.get("dragPx"):
            return float(sp["dragPx"])
        x0, y0 = sp["launcher"]["x"], sp["launcher"]["y"]
        self.pg.mouse.move(x0, y0)
        self.pg.mouse.down()
        full = 0.0
        for L in range(4, 1200, 2):
            self.pg.mouse.move(x0 - L, y0)
            a = self.st().get("aim") or {}
            if float(a.get("pull") or 0) >= 0.999:
                full = float(L)
                break
        self.pg.mouse.move(x0, y0)
        time.sleep(0.05)
        self.pg.mouse.up()
        time.sleep(0.3)
        return full

    def drag(self, angle_deg: float, length_px: float) -> dict[str, Any]:
        """A real drag from the launcher, back along the aim, released. The run, read from the card."""
        sp = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        x0, y0 = sp["launcher"]["x"], sp["launcher"]["y"]
        a = math.radians(angle_deg)
        ex, ey = x0 - length_px * math.cos(a), y0 + length_px * math.sin(a)
        vw, vh = self.pg.evaluate("() => [innerWidth, innerHeight]")
        self.pg.mouse.move(x0, y0)
        self.pg.mouse.down()
        for k in range(1, 11):
            self.pg.mouse.move(x0 + (ex - x0) * k / 10, y0 + (ey - y0) * k / 10)
            time.sleep(0.02)
        time.sleep(0.15)
        aim = self.st().get("aim") or {}
        self.pg.mouse.up()
        row: dict[str, Any] = {"px": round(length_px, 1), "pull_sent": aim.get("pull"), "angle_sent": aim.get("angleDeg"),
                               "start_px": [round(x0, 1), round(y0, 1)], "end_px": [round(ex, 1), round(ey, 1)],
                               "in_page": bool(0 <= ex <= vw and 0 <= ey <= vh)}
        try:
            self.wait(lambda s: s["phase"] != "room", 3, "the launch")
            s = self.wait(lambda s: (s["phase"] == "tally" and s.get("card")) or s["phase"] == "room", 40, "the run card")
            lr = s.get("lastRun") or {}
            goals = lr.get("goals") or []
            row.update({
                "result": (lr.get("result") or "") if s["phase"] == "tally" else "void",
                "part": lr.get("part", ""),
                "goals": [[g.get("key"), round(float(g.get("force_n", 0.0))), float(g.get("need_n", 0.0)), bool(g.get("met"))] for g in goals],
            })
        except TimeoutError as exc:
            row["result"] = f"timeout: {exc}"
        return row


def run_material(pw: Any, base: str, size: tuple[int, int], mat: int, stages: list[int], allow_cpu: bool,
                 ready_s: float, window_x: int, min_window_px: float) -> dict[str, Any]:
    w, h = size
    b = pw.chromium.launch(headless=False, args=[
        "--ignore-gpu-blocklist", f"--window-position={window_x},0",
        "--disable-features=CalculateNativeWinOcclusion", "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
    ])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    res: dict[str, Any] = {"material": MATERIALS[mat], "size": f"{w}x{h}", "stages": []}
    P = Player(pg)
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=ready_s * 1000)
        pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=30000)
        time.sleep(1.0)
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        res["renderer"] = rend
        if any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software")) and not allow_cpu:
            res.update({"ok": False, "why": "a software renderer: this proof needs the real GPU"})
            return res
        # A server keeps the Range on between page loads: the Room first, as a player starts
        if P.st().get("on"):
            P.cmd({"cmd": "range", "on": False})
            P.wait(lambda s: not s["on"], 15, "the Room")
            time.sleep(1.0)
        pg.click(f'#preset-bar [data-preset-id="{mat}"]')
        time.sleep(1.5)
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")
        for si in stages:
            row = rl.LEVELS[si]
            launcher, angle, _hold = row["tests"]["band"]
            kit = {k: 0 for k in KIT_KEYS}
            kit.update(row["tests"]["kit"])
            P.stage(si, launcher, kit)
            full = P.full_drag_px()
            P.stage(si, launcher, kit)
            st: dict[str, Any] = {"stage": si + 1, "key": row["key"], "launcher": launcher, "angle": angle, "kit": kit,
                                  "full_drag_px": round(full, 1), "drags": []}
            seen_clear = False
            p = PULL_FROM
            while p <= 1.0 + 1e-9 and full > 0:
                d = P.drag(angle, p * full)
                d["pull"] = round(p, 2)
                d["aim_ok"] = (d.get("pull_sent") is not None and abs(float(d["pull_sent"]) - p) <= 0.03
                               and abs(float(d.get("angle_sent") or 999.0) - angle) <= 1.5)
                st["drags"].append(d)
                print(f"  {MATERIALS[mat]} s{si + 1} pull {p:.2f} {d['px']:6.1f}px -> {d.get('result')} {d.get('part', '')} "
                      f"{d.get('goals')} aim_ok {d['aim_ok']}", flush=True)
                P.stage(si, launcher, kit)
                if d.get("result") == "clear":
                    seen_clear = True
                elif seen_clear and d.get("result") in ("ko", "pop"):
                    break  # past the window: harder drags only hurt him more
                p += STEP
            clears = [d["pull"] for d in st["drags"] if d.get("result") == "clear"]
            clears_in_page = [d["pull"] for d in st["drags"] if d.get("result") == "clear" and d.get("in_page")]
            lo, hi = (min(clears), max(clears)) if clears else (None, None)
            win_px = ((hi - lo) + STEP) * full if clears else 0.0
            all_in_page = all(d.get("in_page") for d in st["drags"])
            best = max((g[1] for d in st["drags"] for g in d.get("goals", []) if g), default=0)
            need = max((g[2] for d in st["drags"] for g in d.get("goals", []) if g), default=0)
            st.update({
                "clear_pulls": clears,
                "clear_pulls_in_page": clears_in_page,
                "full_drag_in_page": all_in_page,
                "window_pull": None if not clears else [lo, hi],
                "window_px": round(win_px, 1),
                "best_force_n": best,
                "need_n": need,
                "aim_ok": all(d["aim_ok"] for d in st["drags"]),
                "ok": (bool(clears_in_page) and all_in_page and win_px >= min_window_px
                       and all(d["aim_ok"] for d in st["drags"])),
            })
            res["stages"].append(st)
            print(f"{MATERIALS[mat]} s{si + 1} {'ok' if st['ok'] else 'FAIL'} window {st['window_pull']} = {st['window_px']} px "
                  f"(full drag {st['full_drag_px']} px), best {best}/{need} N", flush=True)
        res["errors"] = errs[:10]
        res["ok"] = all(s["ok"] for s in res["stages"]) and not errs
        return res
    except Exception as exc:
        res.update({"ok": False, "why": f"{type(exc).__name__}: {exc}"})
        return res
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", choices=("server", "preview"), default="server")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--materials", default="0,1,2,3")
    ap.add_argument("--stages", default="1,2,3,4,5,6")
    ap.add_argument("--min-window-px", type=float, default=30.0)
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--allow-cpu", action="store_true")
    ap.add_argument("--window-x", type=int, default=None)
    ap.add_argument("--preview-dir", type=Path, default=None, help="a preview build to use as it is (default: build one)")
    args = ap.parse_args()
    w, h = (int(v) for v in args.size.split("x"))
    mats = [int(v) for v in args.materials.split(",") if v.strip()]
    stages = [int(v) - 1 for v in args.stages.split(",") if v.strip()]
    wx = off_screen_x() if args.window_x is None else args.window_x
    proc = None
    httpd = None
    if args.target == "preview":
        root = args.preview_dir or (REPO / "tests" / "e2e" / "out" / "range_drag_preview")
        if args.preview_dir is None:
            subprocess.run([sys.executable, str(REPO / "scripts" / "build_preview.py"), "--out", str(root)], check=True, cwd=REPO)
        port = free_port()
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Quiet, directory=str(root)))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}/"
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
                r = run_material(pw, base, (w, h), m, stages, args.allow_cpu, ready_s, wx, args.min_window_px)
                results.append(r)
                print(json.dumps({k: r.get(k) for k in ("material", "size", "ok", "why")}), flush=True)
    finally:
        if proc:
            proc.terminate()
        if httpd:
            httpd.shutdown()
    ok = bool(results) and all(r.get("ok") for r in results)
    report = {"target": args.target, "size": f"{w}x{h}", "min_window_px": args.min_window_px, "ok": ok, "materials": results}
    if args.json:
        args.json.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("DRAG PROOF", "PASS" if ok else "FAIL")
    for r in results:
        for s in r.get("stages", []):
            print(f"  {r['material']:7s} s{s['stage']} {s['launcher']:6s} {s['angle']:5.1f} deg  window {s['window_pull']} "
                  f"= {s['window_px']} px of a {s['full_drag_px']} px drag, clears in the page {s['clear_pulls_in_page']}  "
                  f"{'ok' if s['ok'] else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
