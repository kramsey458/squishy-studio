"""The web page's speed as a player sees it: real Chrome on this computer's real GPU, at the
screen's own size and refresh rate (the window maximized on the main screen).

    python tests/e2e/perf_check.py [--out DIR] [--url URL | --dist DIR] [--delay-ms 250] [--size WxH] [--room-only] [--toys] [--strict]

It builds the web preview (scripts/build_preview.py) into OUT/dist and serves it over HTTP/2 like
GitHub Pages (tests/e2e/perf_server.mjs: a delay before each response, gzip, max-age 600), or opens
``--url`` (the live page, for example). Chrome runs with a window (no headless software renderer);
a software renderer makes the run not valid. Then:

  1. a cold load (a new profile): the time to the first drawn frame, the downloads by kind;
  2. the Room at rest, a throw in the Room;
  3. the Range: the time to open it, at rest, a cannon pull on stage 1, the flight with the door's
     break, the card, the replay (V), the Shop open (a save with the cannon goes in first), then two
     long flights with the cannon: the Viaduct (0.85 of the pull, 24 degrees) and the Open Field
     (0.95 of the pull, 30 degrees), then the stage 5 knock-out: the cannon at full power with no
     armour (0.9 of the pull, 6 degrees down), the crash at the launch that tears each limb off;
  4. a warm load (the same profile again) and a rest.

For each window: frame intervals (p50, p95, p99, max, over 33 ms), Boop's drawn motion (a "stall" is
a frame in which he does not move while the frames on both sides move him: a held pose between sim
ticks), the worker's ticks a second and real-time ratio, the hand-off's message gaps, long tasks.
Writes OUT/perf.json and prints a table.

Exit 0: every gate passes. 1: a gate fails (the table names it). 2: not valid (no real GPU, no
Chrome, Node or openssl). 3: held: runs/OWNER_ACTIVE exists (the owner plays; no timed run beside
him). The gates (GATES) hold on the PC of 2026-12-08 (3440x1440, 164 Hz, RTX 4080 SUPER) after the
perf branch; the build before it fails them (a cold load of 10.4 s, Boop held still in 56% of a
throw's frames, the page stopped 3.6 s when the Range opened).
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[2]
OWNER_FLAG = REPO / "runs" / "OWNER_ACTIVE"
DEFAULT_OUT = REPO / "tests" / "e2e" / "out" / "perf"

# A save with every stage open and the cannon (the door of stage 1 breaks into pieces with it)
SAVE = {
    "squishy_range_v1": json.dumps({
        "wallet": {
            "format": "squishy-range-wallet", "version": 1, "cents": 78200, "earned_cents": 187200, "spent_cents": 109000,
            "progress": {"kit": {"cannon": 3, "chestpad": 2, "helmet": 2, "kneepads": 2},
                         "cleared": {"s1": 1, "s2": 2, "s3": 1, "s4": 1, "s5": 1, "s6": 3}, "runs": 34},
        },
        "best": {"distance_m": 416.8, "max_height_m": 27.6, "top_speed_mps": 34.0, "air_time_s": 32.3, "bounces": 5, "peak_force_n": 40864.9},
        "best_goal": {"s1/door": 1204.1, "s2/glass": 912.3, "s3/bell": 421.6, "s4/bricks": 3143.5, "s5/shutter": 1951.1,
                      "s6/glass": 985.9, "s6/timber": 2155.3, "s6/bricks": 1920.1},
        "field_best_m": 416.8,
    }, separators=(",", ":")),
}

# The gates. Frame gates are in screen frames (1000 / measured Hz ms). A "hitch" (a frame over
# 100 ms) is listed, and fails only with --strict: the first break of a material compiles its
# shaders (2026-12-08: the look's pieces, about 110 ms on this PC).
GATES = {
    "load_cold_s": 9.0,  # navigation to the first drawn frame, a new profile, 250 ms a request
    "load_warm_s": 5.0,  # the same, the second visit (3.4 to 4.1 s in 3 runs of the perf branch)
    "range_open_s": 4.5,  # the Range button to the stage at rest
    "p95_frames": 1.5,  # p95 interval, in screen frames, in each window
    "over33": 3,  # frames over 33 ms in each window
    "stall_pct": 10.0,  # Boop's drawn motion: held frames while he moves (throw, flight, replay)
    "realtime": 0.95,  # the worker's sim time over wall time, mean, at rest
    # A flight after the launch: each 1 s report of the worker. A lower one is slow motion. On
    # 2026-12-08 on this PC with other programs on 3 cores: Field 0.94 to 1.01 (main 0.70 to 1.01),
    # Viaduct 0.87 to 1.00 (main 0.86 to 1.00, the low second is the hit on the slabs).
    "flight_cruise_rt": 0.85,
    # The launch: the first LAUNCH_REPORTS reports of a flight. The launch's ring-out (about 30
    # soft-body steps a tick for 0.33 s) is the most work of a flight. Clean on this PC on
    # 2026-12-08, 5 turns each: with the compiled core (server/soft_core.py) 0.88 to 1.0, the stage 5
    # knock-out 0.88 to 1.0; main without the core 0.42 to 0.95, the knock-out 0.42 to 0.69. The gate
    # is a margin under the core's lowest: a page that loses the core fails it on the knock-out.
    # See docs/worklog/opus-core.md (it was 0.35 before the core).
    "flight_launch_rt": 0.75,
    "freeze_ms": 1000.0,  # the longest frame in each window (the Range's first open held the page 2.9 s)
}
MOTION_WINDOWS = ("room_throw", "st1_flight", "viaduct_flight", "field_flight", "s5_ko_flight", "replay")
# The sim must keep up in a flight too: a tick slower than 16.7 ms shows as slow motion
FLIGHT_WINDOWS = ("st1_flight", "viaduct_flight", "field_flight", "s5_ko_flight")
# A flight window starts when the mouse lets go. The worker reports each 1 s on its own clock, so
# the launch (0.33 s of sim, about 0.6 s on the wall) falls in the first 2 reports.
LAUNCH_REPORTS = 2
REST_WINDOWS = ("room_rest", "range_rest", "warm_rest")
# A change of scene: its longest frame judges it (freeze_ms), not its count of frames over 33 ms
CHANGE_WINDOWS = ("range_open",)

INIT_JS = r"""
(() => {
  if (window.__perfProbe) return;
  const P = { frames: [], cbms: [], loafs: [], longtasks: [], stages: [], paints: [], msgs: [], track: [],
    firstDrawn: null, overlayHidden: null, rec: false, tracking: false };
  window.__perfProbe = P;
  const nativeRAF = window.requestAnimationFrame.bind(window);
  // The script time of the page's own animation callbacks, summed for each frame
  let curTs = -1, curMs = 0;
  window.requestAnimationFrame = function (cb) {
    return nativeRAF((ts) => {
      const a = performance.now();
      try { cb(ts); } finally {
        const d = performance.now() - a;
        if (ts !== curTs) { if (P.rec && curTs >= 0) P.cbms.push(curMs); curTs = ts; curMs = 0; }
        curMs += d;
      }
    });
  };
  // The frame clock, the first drawn frame, the end of the loading screen, Boop's drawn motion
  const loop = (ts) => {
    if (P.rec) P.frames.push(ts);
    const S = window.__squishy;
    if (P.firstDrawn === null && S && S.connectionState === "ready") {
      try { const f = S.getFrames(); if (f && f.drawn > 0) P.firstDrawn = performance.now(); } catch (e) {}
    }
    if (P.overlayHidden === null) {
      const el = document.getElementById("loading-overlay");
      if (el && (el.classList.contains("hidden") || getComputedStyle(el).display === "none" || Number(getComputedStyle(el).opacity) === 0)) P.overlayHidden = performance.now();
    }
    if (P.tracking && S) {
      try { const p = S.getDrawnSurface(0, 400); if (p && p.length) P.track.push([ts, p[0].w[0], p[0].w[1], p[0].w[2]]); } catch (e) {}
    }
    nativeRAF(loop);
  };
  nativeRAF(loop);
  const watchStages = () => {
    const el = document.getElementById("loading-detail");
    if (!el) return;
    const add = () => { const tx = el.textContent || ""; const last = P.stages[P.stages.length - 1]; if (!last || last.text !== tx) P.stages.push({ t: performance.now(), text: tx }); };
    add();
    new MutationObserver(add).observe(el, { childList: true, characterData: true, subtree: true });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watchStages); else watchStages();
  const obs = (type, fn) => { try { new PerformanceObserver((l) => { for (const e of l.getEntries()) fn(e); }).observe({ type, buffered: true }); } catch (e) {} };
  obs("longtask", (e) => P.longtasks.push({ s: e.startTime, d: e.duration }));
  obs("paint", (e) => P.paints.push({ name: e.name, t: e.startTime }));
  obs("long-animation-frame", (e) => P.loafs.push({ s: e.startTime, d: e.duration,
    scripts: (e.scripts || []).slice(0, 3).map((s) => ({ inv: s.invoker, src: (s.sourceURL || "").split("/").pop(), d: Math.round(s.duration) })) }));
  // Programs linked and the time the page waits on shader compile (three.js reads the status at once)
  P.gl = { links: 0, compileWaitMs: 0 };
  const wrapGl = (proto) => {
    if (!proto) return;
    const lp = proto.linkProgram;
    proto.linkProgram = function (...a) { P.gl.links++; return lp.apply(this, a); };
    for (const name of ["getProgramParameter", "getShaderParameter", "getProgramInfoLog", "getShaderInfoLog"]) {
      const f = proto[name];
      proto[name] = function (...a) { const t = performance.now(); try { return f.apply(this, a); } finally { P.gl.compileWaitMs += performance.now() - t; } };
    }
  };
  wrapGl(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);
  wrapGl(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
  // The worker hand-off: the arrival time of each frames message
  const NW = window.Worker;
  function ProbeWorker(url, opts) {
    const w = new NW(url, opts);
    w.addEventListener("message", (ev) => { const m = ev.data; if (P.rec && m && m.t === "frames") P.msgs.push(performance.now()); });
    return w;
  }
  ProbeWorker.prototype = NW.prototype;
  window.Worker = ProbeWorker;
  P.start = (track) => {
    P.frames.length = 0; P.cbms.length = 0; P.msgs.length = 0; P.track.length = 0;
    P.rec = true; P.tracking = Boolean(track); P.t0 = performance.now();
    P.loaf0 = P.loafs.length; P.lt0 = P.longtasks.length; P.gl0 = Object.assign({}, P.gl);
    const ph = window.__squishyPreview?.perfHistory || [];
    P.ph0 = ph.length ? ph[ph.length - 1].total_ticks : 0;
    return true;
  };
  P.stop = () => {
    P.rec = false; P.tracking = false;
    return { t0: P.t0, t1: performance.now(), frames: P.frames.slice(), cbms: P.cbms.slice(), msgs: P.msgs.slice(),
      track: P.track.slice(), loafs: P.loafs.slice(P.loaf0), longtasks: P.longtasks.slice(P.lt0),
      worker: (window.__squishyPreview?.perfHistory || []).filter((p) => p.total_ticks > P.ph0),
      gl: { links: P.gl.links - P.gl0.links, compileWaitMs: P.gl.compileWaitMs - P.gl0.compileWaitMs } };
  };
})();
"""

ENV_JS = r"""
() => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const ext = gl && gl.getExtension("WEBGL_debug_renderer_info");
  return { dpr: window.devicePixelRatio, inner: [innerWidth, innerHeight], screen: [screen.width, screen.height],
    renderer: gl ? String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)) : null };
}
"""

RAF_JS = r"""
(ms) => new Promise((res) => { const t = []; const t0 = performance.now();
  const f = (now) => { t.push(now); if (now - t0 < ms) requestAnimationFrame(f); else res(t); }; requestAnimationFrame(f); })
"""

LOAD_JS = r"""
() => {
  const P = window.__perfProbe;
  const res = performance.getEntriesByType("resource").map((e) => [e.name, e.transferSize, e.decodedBodySize, e.startTime, e.responseEnd]);
  return { stages: P.stages, paints: P.paints, firstDrawn: P.firstDrawn, overlayHidden: P.overlayHidden,
    bootStartMs: window.__squishyPreview?.bootStartMs ?? null, readyMs: window.__squishyPreview?.readyMs ?? null,
    longtasks: P.longtasks.slice(), gl: Object.assign({}, P.gl), resources: res };
}
"""

# The worker's downloads, on the page's clock (``t0``: the page's time origin)
RES_JS = """(t0) => { const d = performance.timeOrigin - t0;
  return performance.getEntriesByType("resource").map((e) => [e.name, e.transferSize, e.decodedBodySize, e.startTime + d, e.responseEnd + d]); }"""

SOFTWARE = ("swiftshader", "llvmpipe", "softpipe", "software", "basic render")


def pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def r1(x: float | None) -> float | None:
    return None if x is None else round(float(x), 1)


def frame_stats(frames: list[float], vsync_ms: float) -> dict[str, Any]:
    iv = [b - a for a, b in zip(frames, frames[1:])]
    if not iv:
        return {"n": 0}
    span = (frames[-1] - frames[0]) / 1000.0
    return {"n": len(iv), "fps": r1(len(iv) / span if span > 0 else 0), "p50": r1(pct(iv, 0.5)), "p95": r1(pct(iv, 0.95)),
            "p99": r1(pct(iv, 0.99)), "max": r1(max(iv)), "over33": sum(1 for x in iv if x > 33.4),
            "hitches": sum(1 for x in iv if x > 100), "p95_frames": round(pct(iv, 0.95) / vsync_ms, 2)}


def motion_stats(track: list[list[float]]) -> dict[str, Any] | None:
    """Boop's drawn motion: a stall is a frame with no motion while the frames on both sides move
    him faster than 0.3 m/s (a pose held between two sim ticks)."""
    if len(track) < 5:
        return None
    d = [(max(1e-3, (b[0] - a[0]) / 1000.0), math.dist(a[1:4], b[1:4])) for a, b in zip(track, track[1:])]
    moving = stalls = 0
    for k in range(1, len(d) - 1):
        nb = 0.5 * (d[k - 1][1] / d[k - 1][0] + d[k + 1][1] / d[k + 1][0])
        if nb < 0.3:
            continue
        moving += 1
        if d[k][1] / d[k][0] < 0.15 * nb:
            stalls += 1
    return {"moving": moving, "stalls": stalls, "stall_pct": r1(100.0 * stalls / moving) if moving else 0.0}


def summarize(win: dict[str, Any], vsync_ms: float) -> dict[str, Any]:
    secs = max(0.001, (win["t1"] - win["t0"]) / 1000.0)
    gaps = [b - a for a, b in zip(win["msgs"], win["msgs"][1:])]
    w = win["worker"]
    loafs = sorted(win["loafs"], key=lambda e: -e["d"])[:2]
    return {
        "secs": r1(secs), "frames": frame_stats(win["frames"], vsync_ms), "motion": motion_stats(win["track"]),
        "script_ms_p95": r1(pct(win["cbms"], 0.95)),
        "handoff": {"per_s": r1(len(win["msgs"]) / secs), "gap_p95": r1(pct(gaps, 0.95)), "gaps_over25": sum(1 for g in gaps if g > 25)},
        "worker": {"ticks_per_s": r1(sum(x["ticks_per_s"] for x in w) / len(w)), "realtime": round(sum(x["realtime_ratio"] for x in w) / len(w), 3),
                   "realtime_min": round(min(x["realtime_ratio"] for x in w), 3), "tick_ms_p95": r1(max(x["tick_ms_p95"] for x in w)),
                   "launch_min": round(min(x["realtime_ratio"] for x in w[:LAUNCH_REPORTS]), 3),
                   "cruise_min": round(min(x["realtime_ratio"] for x in w[LAUNCH_REPORTS:]), 3) if w[LAUNCH_REPORTS:] else None,
                   "per_s": [round(x["realtime_ratio"], 3) for x in w],
                   "soft_core": any(x.get("soft_core") for x in w)} if w else None,
        "longtasks": len(win["longtasks"]), "programs_linked": win["gl"]["links"], "compile_wait_ms": r1(win["gl"]["compileWaitMs"]),
        "top_frames": [{"ms": r1(e["d"]), "scripts": e["scripts"]} for e in loafs],
    }


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Page:
    def __init__(self, pw: Any, profile: Path, size: str):
        if size:
            w, h = (int(x) for x in size.split("x"))
            launch: dict[str, Any] = {"viewport": {"width": w, "height": h}}
        else:
            launch = {"no_viewport": True}
        # The window keeps drawing when another window covers it; the local server's certificate is self-signed
        flags = ["--window-position=0,0", "--disable-features=CalculateNativeWinOcclusion", "--ignore-certificate-errors"]
        self.ctx = pw.chromium.launch_persistent_context(str(profile), channel="chrome", headless=False, args=flags, **launch)
        self.ctx.add_init_script(INIT_JS)
        self.ctx.add_init_script("((s) => { try { for (const k of Object.keys(s)) if (localStorage.getItem(k) === null) localStorage.setItem(k, s[k]); } catch (e) {} })(" + json.dumps(SAVE) + ");")
        self.pg = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        cdp = self.ctx.new_cdp_session(self.pg)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        if size:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal", "left": 0, "top": 0, "width": w + 16, "height": h + 140}})
        else:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal", "left": 0, "top": 0, "width": 1600, "height": 900}})
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "maximized"}})
        self.pg.bring_to_front()
        self.errors: list[str] = []
        self.pg.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        self.pg.on("console", lambda m: self.errors.append(f"console: {m.text[:300]}") if m.type == "error" else None)
        self.vsync_ms = 1000.0 / 60.0
        self.windows: dict[str, Any] = {}

    def ev(self, js: str, arg: Any = None) -> Any:
        return self.pg.evaluate(js, arg) if arg is not None else self.pg.evaluate(js)

    def st(self) -> dict[str, Any]:
        return self.ev("() => { const s = window.__squishyRange.getState(); return { on: s.on, phase: s.phase, level: s.level, course: s.course, breaks: s.breaks }; }")

    def load(self, url: str) -> dict[str, Any]:
        t0 = time.monotonic()
        self.pg.goto(url, wait_until="commit")
        self.pg.wait_for_function("() => window.__perfProbe && window.__perfProbe.firstDrawn !== null && window.__perfProbe.overlayHidden !== null", timeout=240000, polling=100)
        out = self.ev(LOAD_JS)
        out["wall_s"] = round(time.monotonic() - t0, 2)
        res = out.pop("resources")
        origin = self.ev("() => performance.timeOrigin")
        for w in self.pg.workers:  # the runtime and the server's files come in the worker
            try:
                res += w.evaluate(RES_JS, origin)
            except Exception:  # noqa: BLE001
                pass
        groups: dict[str, list[float]] = {}
        for name, transfer, dec, start, end in res:
            key = ("python runtime" if "pyodide" in name or name.endswith((".whl", ".zip")) else "server code" if "/py/" in name
                   else "three.js" if "/vendor/" in name else "our modules" if "/src/" in name
                   else "assets" if "/assets/" in name else "other")
            g = groups.setdefault(key, [0, 0, 0.0, 1e18, 0.0])
            g[0] += 1
            g[1] += transfer or 0
            g[2] += dec or 0
            g[3] = min(g[3], start)
            g[4] = max(g[4], end)
        out["downloads"] = {k: {"n": g[0], "transfer_mb": round(g[1] / 1e6, 2), "mb": round(g[2] / 1e6, 2), "from_ms": round(g[3]), "to_ms": round(g[4])} for k, g in groups.items()}
        return out

    def start(self, track: bool) -> None:
        self.ev("(t) => window.__perfProbe.start(t)", bool(track))

    def stop(self, name: str) -> dict[str, Any]:
        win = self.ev("() => window.__perfProbe.stop()")
        self.windows[name] = win
        return summarize(win, self.vsync_ms)

    def record(self, name: str, secs: float, track: bool = False, until: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any]:
        self.start(track)
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            time.sleep(0.15)
            if until is not None and until(self.st()):
                break
        return self.stop(name)

    def wait_state(self, pred: Callable[[dict[str, Any]], bool], timeout: float) -> bool:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if pred(self.st()):
                return True
            time.sleep(0.1)
        return False

    def show(self, sel: str, panel: str = "#btn-range-loadout") -> bool:
        loc = self.pg.locator(sel)
        if loc.count() and loc.first.is_visible():
            return True
        pb = self.pg.locator(panel)
        if pb.count() and pb.first.is_visible():
            pb.first.click()
            time.sleep(0.5)
        return bool(loc.count() and loc.first.is_visible())


def scenarios(P: Page, res: dict[str, Any], room_only: bool, toys: bool = False) -> None:
    pg = P.pg
    if toys:
        # The toy box in the room (part 2): a fan and a mattress on the floor, under the throw
        P.start(True)
        for c in ({"cmd": "place_piece", "toy": "fan", "pos": [-0.6, 0.0]}, {"cmd": "place_piece", "toy": "mattress", "pos": [0.6, 0.0]}):
            P.ev("(c) => window.__squishy.sendCommand(c)", c)
            time.sleep(1.0)
        res["room_toy_place"] = P.stop("room_toy_place")
        res["room_toys_placed"] = P.ev("() => (window.__squishyBuild?.getState().toys || {}).used || null")
    res["room_rest"] = P.record("room_rest", 5.0, track=True)
    b = P.ev("() => window.__squishy.getBodyScreenBounds(0)")
    if b:
        t = (b.get("parts") or {}).get("torso") or {"x": b["cx"], "y": b["cy"]}
        x, y = float(t["x"]), float(t["y"])
        P.start(True)
        pg.mouse.move(x, y)
        pg.mouse.down()
        for k in range(1, 9):
            pg.mouse.move(x + 45 * k, y - 35 * k)
            time.sleep(0.012)
        pg.mouse.up()
        time.sleep(5.0)
        res["room_throw"] = P.stop("room_throw")
    if room_only:
        return
    P.start(False)
    t0 = time.monotonic()
    pg.click("#btn-range")
    pg.wait_for_function("() => { const s = window.__squishyRange.getState(); return s.on && s.phase === 'room'; }", timeout=60000, polling=50)
    res["range_open_s"] = round(time.monotonic() - t0, 2)
    time.sleep(2.5)
    res["range_open"] = P.stop("range_open")
    res["range_rest"] = P.record("range_rest", 4.0, track=True)
    if P.st()["level"] != 0:
        pg.click("#btn-range-stages")
        time.sleep(0.5)
        pg.click("#btn-range-stage-1")
        P.wait_state(lambda s: s["level"] == 0 and s["phase"] == "room", 15)
        time.sleep(2.0)
    if P.show("#btn-range-cannon"):
        pg.click("#btn-range-cannon")
        P.wait_state(lambda s: s["phase"] == "room", 10)
        pg.keyboard.press("Escape")
        time.sleep(1.5)
    if toys:
        # The toy box (server/toybox.py): a fan on the way and a mattress behind the door, put down
        # as the tray puts them. Each one builds the stage's space again: no freeze may come of it
        P.start(True)
        for c in ({"cmd": "toy_place", "toy": "fan", "x": 3.5}, {"cmd": "toy_place", "toy": "mattress", "x": 10.0}):
            P.ev("(c) => window.__squishy.sendCommand(c)", c)
            time.sleep(1.0)
        res["toy_place"] = P.stop("toy_place")
        res["toys_placed"] = len(((P.st().get("toybox") or {}).get("build") or {}).get("pieces") or [])
    P.start(True)
    pull(P, 0.95, 12.0)
    res["st1_pull"] = P.stop("st1_pull")
    pg.mouse.up()
    res["st1_flight"] = P.record("st1_flight", 20.0, track=True, until=lambda s: s["phase"] == "tally")
    res["breaks"] = P.st()["breaks"]
    time.sleep(0.3)
    res["card"] = P.record("card", 3.0, track=True)
    pg.keyboard.press("KeyV")
    time.sleep(0.1)
    res["replay"] = P.record("replay", 8.0, track=True)
    pg.keyboard.press("Escape")
    time.sleep(0.8)
    try:
        if not pg.locator("#btn-range-shop").is_visible():
            pg.keyboard.press("KeyR")
            time.sleep(1.5)
        pg.click("#btn-range-shop", timeout=5000)
        time.sleep(0.3)
        res["shop_open"] = P.record("shop_open", 4.0)
        pg.keyboard.press("Escape")
    except Exception as e:  # noqa: BLE001
        res["shop_open"] = {"error": str(e)[:200]}
    # Two long flights with the cannon: the Viaduct and the Open Field (the launch's ring-out, the
    # lane's side wall, the landing and the roll)
    course_flight(P, res, "viaduct", 0.85, 24.0)
    course_flight(P, res, "field", 0.95, 30.0)
    ko_flight(P, res)


ARMOUR = ("helmet", "kneepads", "chestpad")


def ko_flight(P: Page, res: dict[str, Any]) -> None:
    """Stage 5 with the cannon at full power and no armour, 0.9 of the pull, 6 degrees down: the
    crash at the launch tears each limb off (the slowest case of the soft-body step). Records
    ``s5_ko_flight`` until the card, then puts the armour back on."""
    pg = P.pg
    name = "s5_ko_flight"
    try:
        time.sleep(0.5)
        if P.st()["phase"] != "room":
            pg.keyboard.press("KeyR")
            P.wait_state(lambda s: s["phase"] == "room", 10)
        pg.click("#btn-range-stages", timeout=5000)
        time.sleep(0.5)
        pg.click("#btn-range-stage-5", timeout=5000)
        P.wait_state(lambda s: s["level"] == 4 and s["phase"] == "room", 15)
        time.sleep(1.5)
        if P.show("#btn-range-cannon"):
            pg.click("#btn-range-cannon")
            P.wait_state(lambda s: s["phase"] == "room", 10)
            pg.keyboard.press("Escape")
            time.sleep(1.0)
        for key in ARMOUR:
            P.ev("(c) => window.__squishy.sendCommand(c)", {"cmd": "range_equip", "key": key, "level": 0})
        time.sleep(1.0)
        pull(P, 0.9, -6.0, hold_s=0.5)
        pg.mouse.up()
        res[name] = P.record(name, 25.0, track=True, until=lambda s: s["phase"] == "tally")
        last = P.ev("() => { const r = window.__squishyRange.getState().lastRun; return r ? { result: r.result, why: r.why, gave: r.gave } : null; }")
        res["s5_ko_result"] = last
    except Exception as e:  # noqa: BLE001
        res[name] = {"error": str(e)[:200]}
    finally:
        for key in ARMOUR:
            try:
                P.ev("(c) => window.__squishy.sendCommand(c)", {"cmd": "range_equip", "key": key, "level": 2})
            except Exception:  # noqa: BLE001
                pass


def course_flight(P: Page, res: dict[str, Any], course: str, frac: float, deg: float) -> None:
    """Open ``course`` from the Stages drawer, take the cannon, shoot, and record ``<course>_flight``
    until the card."""
    pg = P.pg
    name = f"{course}_flight"
    try:
        time.sleep(0.5)
        if P.st()["phase"] != "room":
            pg.keyboard.press("KeyR")
            P.wait_state(lambda s: s["phase"] == "room", 10)
        pg.click("#btn-range-stages", timeout=5000)
        time.sleep(0.5)
        pg.click(f"#btn-range-course-{course}", timeout=5000)
        P.wait_state(lambda s: s["course"] == course and s["phase"] == "room", 15)
        time.sleep(1.5)
        if P.show("#btn-range-cannon"):
            pg.click("#btn-range-cannon")
            P.wait_state(lambda s: s["phase"] == "room", 10)
            pg.keyboard.press("Escape")
            time.sleep(1.5)
        pull(P, frac, deg, hold_s=0.5)
        pg.mouse.up()
        res[name] = P.record(name, 25.0, track=True, until=lambda s: s["phase"] == "tally")
    except Exception as e:  # noqa: BLE001
        res[name] = {"error": str(e)[:200]}


def pull(P: Page, frac: float, deg: float, hold_s: float = 2.0) -> None:
    """Press on Boop in the launcher and drag back to ``frac`` of the full pull at ``deg`` above the
    ground (the mouse stays down: the caller lets go)."""
    pg = P.pg
    sp = P.ev("() => window.__squishyRange.screenPoints()")
    x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
    L = frac * float(sp.get("dragPx") or sp.get("fullPx") or 300)
    a = math.radians(deg)
    ex, ey = x0 - math.cos(a) * L, y0 + math.sin(a) * L
    pg.mouse.move(x0, y0)
    pg.mouse.down()
    for k in range(1, 19):
        pg.mouse.move(x0 + (ex - x0) * k / 18, y0 + (ey - y0) * k / 18)
        time.sleep(0.016)
    time.sleep(hold_s)


def judge(res: dict[str, Any], strict: bool) -> list[str]:
    fails: list[str] = []
    for key, gate in (("load_cold", "load_cold_s"), ("load_warm", "load_warm_s")):
        ld = res.get(key) or {}
        s = (ld.get("firstDrawn") or 1e9) / 1000.0
        if s > GATES[gate]:
            fails.append(f"{key}: first frame at {s:.1f} s (gate {GATES[gate]} s)")
    if "range_open_s" in res and res["range_open_s"] > GATES["range_open_s"]:
        fails.append(f"range_open: {res['range_open_s']} s (gate {GATES['range_open_s']} s)")
    for name, w in res.items():
        if not isinstance(w, dict) or "frames" not in w or not w["frames"].get("n"):
            continue
        f = w["frames"]
        if f["p95_frames"] > GATES["p95_frames"]:
            fails.append(f"{name}: p95 frame {f['p95']} ms = {f['p95_frames']} screen frames (gate {GATES['p95_frames']})")
        if name not in CHANGE_WINDOWS and f["over33"] > GATES["over33"]:
            fails.append(f"{name}: {f['over33']} frames over 33 ms (gate {GATES['over33']})")
        if f["max"] > GATES["freeze_ms"]:
            fails.append(f"{name}: the page stopped for {f['max']} ms (gate {GATES['freeze_ms']:.0f} ms)")
        if strict and f["hitches"]:
            fails.append(f"{name}: {f['hitches']} frames over 100 ms (max {f['max']} ms)")
        m = w.get("motion")
        if name in MOTION_WINDOWS and m and m["moving"] >= 20 and m["stall_pct"] > GATES["stall_pct"]:
            fails.append(f"{name}: Boop held still in {m['stall_pct']}% of the frames in which he moves (gate {GATES['stall_pct']}%)")
        wk = w.get("worker")
        if name in REST_WINDOWS and wk and wk["realtime"] < GATES["realtime"]:
            fails.append(f"{name}: the sim ran at {wk['realtime']} of real time (gate {GATES['realtime']})")
        if name in FLIGHT_WINDOWS and wk:
            if wk["cruise_min"] is not None and wk["cruise_min"] < GATES["flight_cruise_rt"]:
                fails.append(f"{name}: after the launch the sim ran at {wk['cruise_min']} of real time in its slowest second "
                             f"(gate {GATES['flight_cruise_rt']})")
            if wk["launch_min"] < GATES["flight_launch_rt"]:
                fails.append(f"{name}: in the launch the sim ran at {wk['launch_min']} of real time (gate {GATES['flight_launch_rt']})")
    for name in FLIGHT_WINDOWS:
        w = res.get(name)
        if isinstance(w, dict) and "error" in w:
            fails.append(f"{name}: the flight did not run ({w['error'][:120]})")
    return fails


def table(res: dict[str, Any]) -> str:
    rows = ["window          fps    p50   p95   p99    max  >33  stall%  ticks/s  realtime  rt min  launch  cruise  long tasks"]
    for name, w in res.items():
        if not isinstance(w, dict) or "frames" not in w or not w["frames"].get("n"):
            continue
        f, m, wk = w["frames"], w.get("motion") or {}, w.get("worker") or {}
        fl = wk if name in FLIGHT_WINDOWS else {}
        rows.append(f"{name:14s} {f['fps']:5.1f} {f['p50']:5.1f} {f['p95']:5.1f} {f['p99']:5.1f} {f['max']:6.1f} {f['over33']:4d}  "
                    f"{str(m.get('stall_pct', '-')):>6s}  {str(wk.get('ticks_per_s', '-')):>7s}  {str(wk.get('realtime', '-')):>8s}  "
                    f"{str(wk.get('realtime_min', '-')):>6s}  {str(fl.get('launch_min', '-')):>6s}  {str(fl.get('cruise_min', '-')):>6s}  "
                    f"{w['longtasks']:4d}")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--url", default="", help="a page to check (the live page); no build, no local server")
    ap.add_argument("--dist", type=Path, default=None, help="serve this built preview (an older build) in place of a new build")
    ap.add_argument("--delay-ms", type=int, default=250, help="the local server's delay before each response")
    ap.add_argument("--size", default="", help="WxH page size; default: the window maximized on the main screen")
    ap.add_argument("--room-only", action="store_true")
    ap.add_argument("--toys", action="store_true", help="put two toys of the toy box in the room and on stage 1 before the throw and the pull")
    ap.add_argument("--strict", action="store_true", help="a frame over 100 ms also fails")
    args = ap.parse_args(argv)
    if OWNER_FLAG.exists():
        print("held: runs/OWNER_ACTIVE exists (no timed run beside the owner's play)")
        return 3
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("not valid: no playwright")
        return 2
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    server = None
    url = args.url
    try:
        if not url:
            if not shutil.which("node") or not shutil.which("openssl"):
                print("not valid: the local HTTP/2 server needs node and openssl (or give --url)")
                return 2
            sys.path.insert(0, str(REPO / "scripts"))
            import build_preview  # noqa: PLC0415

            dist = args.dist.resolve() if args.dist else out / "dist"
            info = {"build": dist.name} if args.dist else build_preview.build(dist)
            cert, key = out / "cert.pem", out / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                            "-keyout", str(key), "-out", str(cert), "-days", "2", "-subj", "/CN=127.0.0.1",
                            "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
            port = free_port()
            server = subprocess.Popen(["node", str(REPO / "tests" / "e2e" / "perf_server.mjs"), str(dist), str(port),
                                       str(cert), str(key), str(args.delay_ms)], stdout=subprocess.PIPE, text=True)
            if (server.stdout.readline() or "").strip() != "ready":
                print("not valid: the local server did not start")
                return 2
            url = f"https://127.0.0.1:{port}/"
            print(f"build {info['build']} at {url} ({args.delay_ms} ms a request)", flush=True)
        profile = out / "profile"
        if profile.exists():
            shutil.rmtree(profile)
        res: dict[str, Any] = {"url": url, "gates": GATES}
        with sync_playwright() as pw:
            P = Page(pw, profile, args.size)
            try:
                res["load_cold"] = P.load(url)
                env = P.ev(ENV_JS)
                ts = P.ev(RAF_JS, 1500)
                iv = [b - a for a, b in zip(ts, ts[1:])]
                P.vsync_ms = pct(iv, 0.5) or P.vsync_ms
                env["refresh_hz"] = r1(1000.0 / P.vsync_ms)
                res["env"] = env
                if not env["renderer"] or any(s in env["renderer"].lower() for s in SOFTWARE):
                    print(f"not valid: the page draws on the CPU ({env['renderer']})")
                    return 2
                print(f"{env['renderer']} | page {env['inner'][0]}x{env['inner'][1]} at DPR {env['dpr']} | {env['refresh_hz']} Hz", flush=True)
                scenarios(P, res, args.room_only, args.toys)
                res["load_warm"] = P.load(url)
                res["warm_rest"] = P.record("warm_rest", 3.0)
            finally:
                res["errors"] = P.errors[:20]
                raw = P.windows
                P.ctx.close()
        fails = judge(res, args.strict)
        res["fails"] = fails
        (out / "perf.json").write_text(json.dumps({"summary": res, "raw": raw}, indent=1), encoding="utf-8", newline="\n")
        lc, lw = res["load_cold"], res["load_warm"]
        print(f"load: cold first frame {lc['firstDrawn'] / 1000:.2f} s, warm {lw['firstDrawn'] / 1000:.2f} s; Range opens in {res.get('range_open_s', '-')} s")
        for k, v in sorted(lc["downloads"].items(), key=lambda kv: kv[1]["from_ms"]):
            print(f"  {k:12s} {v['n']:3d} files {v['transfer_mb']:6.2f} MB  {v['from_ms']:6d} -> {v['to_ms']:6d} ms")
        print(table(res))
        if res["errors"]:
            print(f"page errors: {len(res['errors'])} (first: {res['errors'][0]})")
        print("PASS" if not fails else "FAIL\n  " + "\n  ".join(fails))
        return 0 if not fails else 1
    finally:
        if server is not None:
            server.terminate()


if __name__ == "__main__":
    sys.exit(main())
