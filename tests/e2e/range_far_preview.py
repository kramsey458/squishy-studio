"""The Far Field on the web preview: the Pyodide worker with the compiled core, in real Chrome.

    python scripts/build_preview.py --out DIR
    python tests/e2e/range_far_preview.py --dist DIR [--size 1920x1080] [--flights HSCL] [--out DIR] [--json FILE] [--rounds N]

The script serves the built folder from a sub-path (as GitHub Pages does) and opens it in Chrome
with a window, on the computer's GPU. Each flight is a new page with a fresh save, on Gummy, and
a rule in the page holds Space and S by key events (tests/e2e/range_far_shots.py):

  H. The Hop Rail, to the end of the run.
  S. The Sky Rail, to the end of the run.
  C. The Sky Rail with the Band Crew at level 2 (the test hook range_kit crew): a flight past 10 km.
  L. No rail, a low launch: the pond and the meadow from near.

For each flight it measures the worker's tick cost, the share of real time that the solver holds
(seconds of the solver over seconds of the clock), the page's frames and the stall check
(tests/e2e/perf_check.py motion_stats: a frame with no motion of Boop between two frames that
move him). Pictures: the launch on the rail, a stretch catcher with him in it, a skim on the
pond, a TENSE bounce, and the view near each landmark.

Checks: each rail flight ends with a run card, the worker ran the compiled core, the solver held
real time, Boop's motion had few stalls, his body shows (150 px or more at a catch, a skim and a
TENSE bounce on a page 1920 px wide, and 100 px or more at each moment in the air), and the page
logged no error. Exit code 0 when every
check passes. Run it on a quiet computer: the tick cost is a timing.

A flight is a timing only on a free computer. So the script records for each flight the GPU's
load before it, a game, the owner's file, the least free memory in it, the load of the computer's
CPUs in it and the time that the page was hidden (the page stops the solver then:
client/src/preview_boot.js). A flight with a busy GPU before it, a game, the owner's file, a
hidden page or almost no free memory is "not valid": it is not a pass and not a fail of the page.
The CPUs' load is a record only: a flight with each CPU busy held real time (--busy-s).

  --rounds N   the flights N times. Each round keeps its pictures and its res.json in a folder.
  --busy-s A,B other programs use each CPU from second A to second B of each flight (to show
               what a busy computer does to a flight).
  --min-s A,B  the page's window is minimised from second A to second B of each flight (to show
               what a hidden page does to a flight).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from perf_check import motion_stats  # noqa: E402
from physics import benchenv  # noqa: E402
from preview_smoke import serve  # noqa: E402
from range_far_shots import DRIVE_JS, KIT, MARK_AT_M, MAT, end_card, field, fmt_distance  # noqa: E402
from range_pan_shots import Page  # noqa: E402

PREFIX = "/squishy-studio/"
REALTIME_MIN = 0.95  # the solver's seconds over the clock's seconds, over a whole flight
STALL_PCT_MAX = 10.0  # as tests/e2e/perf_check.py GATES["stall_pct"]
# For each flight: the rail's tier, the name in the facts and the pictures, the aim, the Band Crew's level
RAILS = {"H": (1, "hop", 40.0, 0), "S": (3, "sky", 40.0, 0), "C": (3, "crew", 40.0, 2), "L": (0, "low", 26.0, 0)}

GPU_BEFORE_MAX = 20.0  # percent: the GPU's load before a flight, from other programs
BOOP_PX_MIN = 150.0  # his size on a page 1920 px wide at a catch, a skim and a TENSE bounce (px)
BOOP_PX_AIR_MIN = 100.0  # and his least size in the air, while the frame is wider than AIR_FROM_K play views
AIR_FROM_K = 1.25
MEM_FREE_MIN_GB = 4.0  # less free memory than this in a flight: the computer swaps

# Each perf message of the worker (about one a second), with the page's clock. And each time that
# the page was hidden: [from, to] on the page's clock
PERF_JS = """() => {
  const P = window.__squishyPreview;
  if (!P || P.__all) return;
  P.__all = [];
  const push = P.perfHistory.push.bind(P.perfHistory);
  P.perfHistory.push = (x) => { P.__all.push({ ...x, wall_ms: performance.now() }); return push(x); };
  P.__hidden = [];
  const note = () => {
    const t = performance.now();
    if (document.hidden) P.__hidden.push([t, null]);
    else if (P.__hidden.length && P.__hidden[P.__hidden.length - 1][1] === null) P.__hidden[P.__hidden.length - 1][1] = t;
  };
  document.addEventListener("visibilitychange", note);
  note();
}"""


def cpu_times() -> tuple[float, float]:
    """The computer's CPUs: (busy seconds, all seconds) since the start, summed over each CPU. (0, 0) when not on Windows."""
    try:
        idle, kern, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):  # type: ignore[attr-defined]
            return 0.0, 0.0
        total = (kern.value + user.value) / 1e7  # the kernel's time has the idle time in it
        return total - idle.value / 1e7, total
    except (AttributeError, OSError):
        return 0.0, 0.0


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def mem_free_gb() -> float | None:
    """The computer's free memory (GB). None when not on Windows."""
    try:
        m = _MemStatus()
        m.dwLength = ctypes.sizeof(_MemStatus)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):  # type: ignore[attr-defined]
            return None
        return round(m.ullAvailPhys / 2**30, 1)
    except (AttributeError, OSError):
        return None


def owner_file() -> Path:
    """runs/OWNER_ACTIVE of the main checkout (a worktree has no runs folder of its own)."""
    try:
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=REPO, capture_output=True, text=True, timeout=10).stdout.strip()
        root = (REPO / common).resolve().parent if common else REPO
    except (OSError, subprocess.SubprocessError):
        root = REPO
    return root / "runs" / benchenv.OWNER_FLAG


def pc_before() -> dict[str, Any]:
    """The computer before a flight: the GPU's load from other programs (the mean of three readings), a game, the owner's file."""
    v = []
    for _ in range(3):
        u = (benchenv.gpu_sample() or {}).get("utilization")
        if u is not None:
            v.append(float(u))
        time.sleep(0.5)
    games = [g for g in benchenv.game_processes() if g != benchenv.OWNER_NAME]
    return {"gpu_pct": round(mean(v), 1) if v else None, "games": games, "owner_file": owner_file().exists()}


def mean(v: list[float]) -> float:
    return sum(v) / len(v) if v else 0.0


def enter(P: Page, pg: Any, base: str, ready_s: float) -> float:
    """The preview page, the material, the Range by its button. Returns the seconds to "ready"."""
    t0 = time.monotonic()
    pg.goto(base, wait_until="domcontentloaded")
    pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=int(ready_s * 1000))
    ready = time.monotonic() - t0
    pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
    pg.evaluate(PERF_JS)
    time.sleep(1.0)
    pg.click(f'#preset-bar [data-preset-id="{MAT}"]')
    time.sleep(1.5)
    pg.click("#btn-range")
    P.wait(lambda s: s["on"] and s["phase"] == "room", 30, "the Range")
    P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 20, "the stage intro")
    time.sleep(1.0)
    return ready


def fly(P: Page, pg: Any, tag: str, ang: float, secs: float, busy: Any = None) -> dict[str, Any]:
    """One flight with the page's rule, to its end. Returns its facts and takes the pictures.
    ``busy(t)``: called on each look with the flight's seconds (the busy-computer test)."""
    P.pull(0.85, ang)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    pg.evaluate(DRIVE_JS)
    P.sampling(True)
    wall0 = float(pg.evaluate("() => performance.now()"))
    cpu0 = cpu_times()
    f: dict[str, Any] = {"max_d": 0.0, "max_h": 0.0, "k_max": 1.0, "caught": 0, "marks": [], "shots": [], "bands": [], "px": {}, "px_min_air": None}
    seen: set[str] = set()
    now: dict[str, Any] = {}

    def shot(name: str) -> None:
        if name not in seen:
            seen.add(name)
            P.shot(name)
            f["shots"].append(name)
            # His size on the page in this picture (the page's own measure: the larger side of his drawn body, CSS px)
            f["px"][name] = {"px": round(float(now.get("boopPx") or 0)), "k": round(float(now.get("k") or 1), 2), "g": round(float(now.get("g") or 1), 2), "s": round(float(now.get("s") or 1), 2)}

    t0 = time.monotonic()
    win_t, win_cpu, cpu_max = t0, cpu0, 0.0
    mem_min = mem_free_gb()
    while time.monotonic() - t0 < secs:
        if busy:
            busy(time.monotonic() - t0)
        if time.monotonic() - win_t >= 10.0:  # the CPUs' load in each 10 s of the flight
            cpu = cpu_times()
            if cpu[1] > win_cpu[1]:
                cpu_max = max(cpu_max, 100.0 * (cpu[0] - win_cpu[0]) / (cpu[1] - win_cpu[1]))
            win_t, win_cpu = time.monotonic(), cpu
            m = mem_free_gb()
            mem_min = m if mem_min is None or (m is not None and m < mem_min) else mem_min
        s = P.st()
        if s["phase"] != "flight":
            break
        far = s.get("far") or {}
        at = far.get("at") or {}
        body = far.get("body") or {}
        view = far.get("view") or {}
        d = float(s.get("distM") or 0)
        hgt = float((s.get("com") or [0, 0])[1]) - float(s.get("rigY") or 0)
        flags = int(at.get("flags") or 0)
        band = str(at.get("band") or "")
        rail = float(at.get("rail") if at.get("rail") is not None else -1)
        tense = float(at.get("tense") or 0)
        f["max_d"] = max(f["max_d"], d)
        f["max_h"] = max(f["max_h"], hgt)
        f["k_max"] = max(f["k_max"], float((far.get("cam") or {}).get("k") or 1))
        now.update(boopPx=s.get("boopPx"), k=(far.get("cam") or {}).get("k"), g=body.get("g"), s=body.get("s"))
        if time.monotonic() - t0 > 3.0 and float(s.get("boopPx") or 0) > 0 and float(now.get("k") or 1) >= AIR_FROM_K:  # in flight, after the launch: his least size
            f["px_min_air"] = round(min(float(s["boopPx"]), f["px_min_air"] if f["px_min_air"] is not None else 1e9))
        f["caught"] = max(f["caught"], len(view.get("caught") or []))
        if band and band not in f["bands"] and d > 120:
            f["bands"].append(band)
        if 0.25 < rail < 0.9:
            shot(f"{tag}_rail_launch")
        # A catch: the picture at the top of his stretch (the drawn stretch swings a little after the server's)
        ph = float(at.get("catch") if at.get("catch") is not None else -1)
        sd = float(body.get("s") or 1)
        if (ph >= 0.5 and sd > 1.5) or (ph >= 0.8 and sd > 1.25):
            shot(f"{tag}_catcher_stretch")
        # The glide: high in the air, the stretch of his speed alone
        if ph < 0 and rail < 0 and not (flags & 1) and hgt > 15.0 and sd >= 1.3 and tense < 0.5:
            shot(f"{tag}_glide_stretch")
        touch = bool(flags & 1)
        if band == "pond" and touch and not (flags & 2) and rail < 0:
            shot(f"{tag}_pond_skim")
        if band in ("meadow", "turf", "ice") and touch and tense > 0.5 and rail < 0:
            shot(f"{tag}_tense_bounce")
        for kind in view.get("landmarks") or []:
            if kind not in f["marks"]:
                f["marks"].append(kind)
            if d >= MARK_AT_M.get(kind, 0.0) - 70.0:
                shot(f"{tag}_mark_{kind}")
        time.sleep(0.02)
    wall1 = float(pg.evaluate("() => performance.now()"))
    cpu1 = cpu_times()
    hidden = pg.evaluate("() => window.__squishyPreview.__hidden || []")
    f["hidden_s"] = round(sum(max(0.0, min(wall1, float(b if b is not None else wall1)) - max(wall0, float(a))) for a, b in hidden) / 1000.0, 2)
    f["host_cpu_pct"] = round(100.0 * (cpu1[0] - cpu0[0]) / (cpu1[1] - cpu0[1]), 1) if cpu1[1] > cpu0[1] else None
    f["host_cpu_pct_max_10s"] = round(max(cpu_max, f["host_cpu_pct"] or 0.0), 1)
    f["mem_free_gb_min"] = mem_min
    pg.evaluate("() => { if (window.__farDrive) window.__farDrive.stop = true; }")
    frames = P.sampling(False)
    f["ended"] = P.st()["phase"] != "flight"
    perf = [p for p in pg.evaluate("() => window.__squishyPreview.__all") if wall0 <= float(p["wall_ms"]) <= wall1]
    f["perf"] = perf_facts(perf)
    f["frames"] = frame_facts([fr for fr in frames if fr.get("phase") == "flight"])
    for k in ("max_d", "max_h", "k_max"):
        f[k] = round(float(f[k]), 3)
    return f


def perf_facts(perf: list[dict[str, Any]]) -> dict[str, Any]:
    """The worker over the flight: the tick cost and the share of real time."""
    if len(perf) < 2:
        return {"windows": len(perf)}
    wall = (float(perf[-1]["wall_ms"]) - float(perf[0]["wall_ms"])) / 1000.0
    sim = float(perf[-1]["sim_time"]) - float(perf[0]["sim_time"])
    ratios = [float(p["realtime_ratio"]) for p in perf[1:]]
    return {
        "windows": len(perf),
        "flight_wall_s": round(wall, 1),
        "flight_sim_s": round(sim, 1),
        "realtime": round(sim / wall, 3) if wall > 0 else 0.0,
        "realtime_min_window": round(min(ratios), 3),
        "windows_under_0_9": sum(1 for r in ratios if r < 0.9),
        "tick_ms_mean": round(mean([float(p["tick_ms_mean"]) for p in perf]), 2),
        "tick_ms_p95_mean": round(mean([float(p["tick_ms_p95"]) for p in perf]), 2),
        "tick_ms_p95_max": round(max(float(p["tick_ms_p95"]) for p in perf), 2),
        "py_tick_ms_mean": round(mean([float(p["py_tick_ms_mean"]) for p in perf]), 2),
        "ticks_per_s": round(mean([float(p["ticks_per_s"]) for p in perf]), 1),
        "substeps_mean": round(mean([float(p["substeps_mean"]) for p in perf]), 2),
        "soft_core": all(bool(p.get("soft_core")) for p in perf),
    }


def frame_facts(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """The page's frames in the flight and the stall check of Boop's drawn motion."""
    if len(frames) < 10:
        return {"frames": len(frames)}
    ts = [float(fr["t"]) * 1000.0 for fr in frames]
    iv = sorted(b - a for a, b in zip(ts, ts[1:]))
    track = [[t, float(fr["com"][0]), float(fr["com"][1]), 0.0] for t, fr in zip(ts, frames)]
    m = motion_stats(track) or {}
    return {
        "frames": len(frames),
        "fps": round(1000.0 * (len(ts) - 1) / (ts[-1] - ts[0]), 1),
        "frame_ms_p50": round(iv[len(iv) // 2], 2),
        "frame_ms_p99": round(iv[min(len(iv) - 1, int(len(iv) * 0.99))], 2),
        "frame_ms_max": round(iv[-1], 1),
        "frames_over_50_ms": sum(1 for x in iv if x > 50.0),
        **m,
    }


class Busy:
    """Other programs that use each CPU from second A to second B of a flight (--busy-s). It shows
    what a busy computer does to a flight: it is not a part of a proof."""

    def __init__(self, span: tuple[float, float]) -> None:
        self.span, self.procs = span, []

    def __call__(self, t: float) -> None:
        a, z = self.span
        if not self.procs and a <= t < z:
            self.procs = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(os.cpu_count() or 8)]
        elif self.procs and t >= z:
            self.close()
            self.span = (1e9, 1e9)

    def close(self) -> None:
        for p in self.procs:
            p.kill()
        self.procs = []


class Minimise:
    """The page's window is minimised from second A to second B of a flight (--min-s), for the same purpose."""

    def __init__(self, pg: Any, span: tuple[float, float]) -> None:
        self.span, self.on = span, False
        self.cdp = pg.context.new_cdp_session(pg)
        self.wid = self.cdp.send("Browser.getWindowForTarget")["windowId"]

    def _state(self, state: str) -> None:
        self.cdp.send("Browser.setWindowBounds", {"windowId": self.wid, "bounds": {"windowState": state}})

    def __call__(self, t: float) -> None:
        a, z = self.span
        if not self.on and a <= t < z:
            self.on = True
            self._state("minimized")
        elif self.on and t >= z:
            self.close()
            self.span = (1e9, 1e9)

    def close(self) -> None:
        if self.on:
            self.on = False
            self._state("normal")


def one_flight(pw: Any, base: str, key: str, w: int, h: int, out: Path, res: dict[str, Any], errs: list[str], args: argparse.Namespace) -> None:
    rail, tag, ang, crew = RAILS[key]
    ready_s = args.ready_timeout_s
    before = pc_before()
    try:
        b = pw.chromium.launch(channel="chrome", headless=False, args=["--ignore-gpu-blocklist"])
    except Exception:  # noqa: BLE001 - no Chrome on this computer: the Chromium of Playwright, with a window
        b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    busy: Any = Busy(args.busy_s) if args.busy_s else None
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"{key} page error: {e}"))
    pg.on("console", lambda m: errs.append(f"{key} {m.text}") if m.type == "error" else None)
    P = Page(pg, out, "web", res)
    chk = res["checks"]
    try:
        ready = enter(P, pg, base, ready_s)
        res["browser"] = {
            "version": b.version,
            "gpu": pg.evaluate("() => { const g = document.createElement('canvas').getContext('webgl'); const e = g && g.getExtension('WEBGL_debug_renderer_info'); return e ? g.getParameter(e.UNMASKED_RENDERER_WEBGL) : ''; }"),
        }
        field(P, pg, rail, {**KIT, "crew": crew} if crew else None)
        if args.min_s:
            busy = Minimise(pg, args.min_s)
        f = fly(P, pg, tag, ang, 420.0, busy)
        f["ready_s"] = round(ready, 1)
        f["crew"] = crew
        f["pc_before"] = before
        # Not valid: the page did not draw for a time, or the computer was not free before the flight
        why = []
        if f["hidden_s"] > 0.1:
            why.append(f"the page was hidden for {f['hidden_s']} s")
        if f["mem_free_gb_min"] is not None and f["mem_free_gb_min"] < MEM_FREE_MIN_GB:
            why.append(f"the computer had {f['mem_free_gb_min']} GB of free memory in the flight")
        if before["gpu_pct"] is not None and before["gpu_pct"] > GPU_BEFORE_MAX:
            why.append(f"the GPU was at {before['gpu_pct']} % before the flight")
        if before["games"]:
            why.append(f"a game ran: {', '.join(before['games'])}")
        if before["owner_file"]:
            why.append("the owner's file was there")
        f["valid"] = not why
        f["not_valid_why"] = why
        res["facts"][tag] = f
        if key == "L":
            return
        e = end_card(P, pg, tag, 120.0)
        f["end"] = e
        dist = fmt_distance(e["distance_m"])
        pf, fr = f["perf"], f["frames"]
        chk[f"{tag}_run_ends_with_one_distance"] = {"ok": f["ended"] and (e["bar"] or {}).get("now") == dist and dist in e["card"], "card": e["card"]}
        chk[f"{tag}_compiled_core"] = {"ok": bool(pf.get("soft_core"))}
        chk[f"{tag}_real_time"] = {"ok": float(pf.get("realtime", 0)) >= REALTIME_MIN, "realtime": pf.get("realtime"), "tick_ms_mean": pf.get("tick_ms_mean"), "tick_ms_p95_max": pf.get("tick_ms_p95_max")}
        chk[f"{tag}_stalls"] = {"ok": float(fr.get("stall_pct", 100.0)) <= STALL_PCT_MAX, "stall_pct": fr.get("stall_pct"), "moving": fr.get("moving")}
        # His body shows: 150 px or more (of a page 1920 px wide) at a catch, a skim and a TENSE bounce, and never small in the air
        unit = w / 1920.0
        moments = {n: v["px"] for n, v in f["px"].items() if n.endswith(("_catcher_stretch", "_pond_skim", "_tense_bounce"))}
        chk[f"{tag}_boop_shows"] = {"ok": all(v >= BOOP_PX_MIN * unit for v in moments.values()) and float(f["px_min_air"] or 0) >= BOOP_PX_AIR_MIN * unit, "moments": moments, "least_in_the_air": f["px_min_air"]}
    finally:
        if busy:
            busy.close()
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO / "dist" / "preview")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--flights", default="HSL", help="which flights to run (H, S, C, L)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_far_preview")
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--ready-timeout-s", type=float, default=240.0)
    ap.add_argument("--rounds", type=int, default=1, help="fly the flights this many times: each round keeps its pictures and its res.json in a folder of its own")
    ap.add_argument("--busy-s", default="", help="A,B: other programs use each CPU from second A to second B of each flight")
    ap.add_argument("--min-s", default="", help="A,B: the page's window is minimised from second A to second B of each flight")
    args = ap.parse_args()
    if not (args.dist / "index.html").is_file():
        print(f"no preview build in {args.dist}: run scripts/build_preview.py --out {args.dist}", file=sys.stderr)
        return 2
    w, h = (int(v) for v in args.size.split("x"))
    args.busy_s = tuple(float(v) for v in args.busy_s.split(",")) if args.busy_s else None
    args.min_s = tuple(float(v) for v in args.min_s.split(",")) if args.min_s else None
    httpd, port = serve(args.dist.resolve(), PREFIX)
    base = f"http://127.0.0.1:{port}{PREFIX}"
    passed = failed = 0
    try:
        for n in range(1, args.rounds + 1):
            # Each round keeps its own pictures and its own result file: a failed round stays on the disk
            out = args.out / f"round_{n:02d}" if args.rounds > 1 else args.out
            out.mkdir(parents=True, exist_ok=True)
            res = one_round(args, base, w, h, out)
            text = json.dumps(res, indent=1)
            (out / "res.json").write_text(text, encoding="utf-8")
            if args.json and n == args.rounds:
                args.json.write_text(text, encoding="utf-8")
            if args.rounds == 1:
                print(text, flush=True)
            bad = {k: c for k, c in res["checks"].items() if not c.get("ok")}
            word = "NOT VALID" if not res["valid"] else "PASS" if res["ok"] else "FAIL"
            passed += 1 if word == "PASS" else 0
            failed += 1 if word == "FAIL" else 0
            print(f"round {n}: {word} {json.dumps(summary(res))} {json.dumps(bad) if bad else ''}", flush=True)
    finally:
        httpd.shutdown()
    void = args.rounds - passed - failed
    if args.rounds > 1:
        print(f"FAR PREVIEW ROUNDS: {passed} pass, {failed} fail, {void} not valid, of {args.rounds}", flush=True)
    # A round that is not valid is not a proof: the exit code is 3 (0: each round passed, 1: a round failed)
    print("FAR PREVIEW", "FAIL" if failed else "NOT VALID" if void else "PASS")
    return 1 if failed else 3 if void else 0


def one_round(args: argparse.Namespace, base: str, w: int, h: int, out: Path) -> dict[str, Any]:
    """Each flight of --flights one time. A flight that raises is a failed check with its reason."""
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": "gummy", "shots": {}, "checks": {}, "facts": {}}
    errs: list[str] = []
    for key in args.flights:
        try:
            with sync_playwright() as pw:
                one_flight(pw, base, key, w, h, out, res, errs, args)
        except Exception as e:  # noqa: BLE001 - a failed flight is a failed check, with its reason
            res["checks"][f"flight_{key}"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    res["checks"]["console"] = {"ok": not errs, "errors": errs[:10]}
    res["ok"] = all(c.get("ok") for c in res["checks"].values())
    res["valid"] = all(f.get("valid", True) for f in res["facts"].values())
    return res


def summary(res: dict[str, Any]) -> dict[str, Any]:
    """One line for each flight of a round: the distance, the real time, the stalls."""
    out: dict[str, Any] = {}
    for tag, f in res["facts"].items():
        pf, fr = f.get("perf") or {}, f.get("frames") or {}
        out[tag] = {"km": round(float(f.get("max_d", 0)) / 1000.0, 2), "s": pf.get("flight_sim_s"), "realtime": pf.get("realtime"), "tick_ms": pf.get("tick_ms_mean"), "stall_pct": fr.get("stall_pct"), "ended": f.get("ended"), "hidden_s": f.get("hidden_s"), "host_cpu_pct": f.get("host_cpu_pct"), "host_cpu_max_10s": f.get("host_cpu_pct_max_10s"), "mem_free_gb_min": f.get("mem_free_gb_min"), "gpu_before": (f.get("pc_before") or {}).get("gpu_pct"), **({"not_valid": f["not_valid_why"]} if f.get("not_valid_why") else {})}
    return out


if __name__ == "__main__":
    sys.exit(main())
