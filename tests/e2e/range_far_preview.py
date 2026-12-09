"""The Far Field on the web preview: the Pyodide worker with the compiled core, in real Chrome.

    python scripts/build_preview.py --out DIR
    python tests/e2e/range_far_preview.py --dist DIR [--size 1920x1080] [--flights HSCL] [--out DIR] [--json FILE]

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
real time, Boop's motion had few stalls, and the page logged no error. Exit code 0 when every
check passes. Run it on a quiet computer: the tick cost is a timing.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from perf_check import motion_stats  # noqa: E402
from preview_smoke import serve  # noqa: E402
from range_far_shots import DRIVE_JS, KIT, MARK_AT_M, MAT, end_card, field, fmt_distance  # noqa: E402
from range_pan_shots import Page  # noqa: E402

PREFIX = "/squishy-studio/"
REALTIME_MIN = 0.95  # the solver's seconds over the clock's seconds, over a whole flight
STALL_PCT_MAX = 10.0  # as tests/e2e/perf_check.py GATES["stall_pct"]
# For each flight: the rail's tier, the name in the facts and the pictures, the aim, the Band Crew's level
RAILS = {"H": (1, "hop", 40.0, 0), "S": (3, "sky", 40.0, 0), "C": (3, "crew", 40.0, 2), "L": (0, "low", 26.0, 0)}

# Each perf message of the worker (about one a second), with the page's clock
PERF_JS = """() => {
  const P = window.__squishyPreview;
  if (!P || P.__all) return;
  P.__all = [];
  const push = P.perfHistory.push.bind(P.perfHistory);
  P.perfHistory.push = (x) => { P.__all.push({ ...x, wall_ms: performance.now() }); return push(x); };
}"""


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


def fly(P: Page, pg: Any, tag: str, ang: float, secs: float) -> dict[str, Any]:
    """One flight with the page's rule, to its end. Returns its facts and takes the pictures."""
    P.pull(0.85, ang)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    pg.evaluate(DRIVE_JS)
    P.sampling(True)
    wall0 = float(pg.evaluate("() => performance.now()"))
    f: dict[str, Any] = {"max_d": 0.0, "max_h": 0.0, "k_max": 1.0, "caught": 0, "marks": [], "shots": [], "bands": []}
    seen: set[str] = set()

    def shot(name: str) -> None:
        if name not in seen:
            seen.add(name)
            P.shot(name)
            f["shots"].append(name)

    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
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
        f["caught"] = max(f["caught"], len(view.get("caught") or []))
        if band and band not in f["bands"] and d > 120:
            f["bands"].append(band)
        if 0.25 < rail < 0.9:
            shot(f"{tag}_rail_launch")
        if float(at.get("catch") if at.get("catch") is not None else -1) >= 0 and float(body.get("s") or 1) > 1.5:
            shot(f"{tag}_catcher_stretch")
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


def one_flight(pw: Any, base: str, key: str, w: int, h: int, out: Path, res: dict[str, Any], errs: list[str], ready_s: float) -> None:
    rail, tag, ang, crew = RAILS[key]
    try:
        b = pw.chromium.launch(channel="chrome", headless=False, args=["--ignore-gpu-blocklist"])
    except Exception:  # noqa: BLE001 - no Chrome on this computer: the Chromium of Playwright, with a window
        b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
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
        f = fly(P, pg, tag, ang, 420.0)
        f["ready_s"] = round(ready, 1)
        f["crew"] = crew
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
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO / "dist" / "preview")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--flights", default="HSL", help="which flights to run (H, S, C, L)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_far_preview")
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--ready-timeout-s", type=float, default=240.0)
    args = ap.parse_args()
    if not (args.dist / "index.html").is_file():
        print(f"no preview build in {args.dist}: run scripts/build_preview.py --out {args.dist}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": "gummy", "shots": {}, "checks": {}, "facts": {}}
    errs: list[str] = []
    httpd, port = serve(args.dist.resolve(), PREFIX)
    base = f"http://127.0.0.1:{port}{PREFIX}"
    try:
        for key in args.flights:
            try:
                with sync_playwright() as pw:
                    one_flight(pw, base, key, w, h, args.out, res, errs, args.ready_timeout_s)
            except Exception as e:  # noqa: BLE001 - a failed flight is a failed check, with its reason
                res["checks"][f"flight_{key}"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        httpd.shutdown()
    res["checks"]["console"] = {"ok": not errs, "errors": errs[:10]}
    res["ok"] = all(c.get("ok") for c in res["checks"].values())
    text = json.dumps(res, indent=1)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print("FAR PREVIEW", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
