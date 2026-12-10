#!/usr/bin/env python3
"""Screenshots of the run card's read-out and of the speed and hit meters on a real GPU, in a real
(headed) Chrome.

Runs through the Room's Range button (#btn-range): a hurt run (a broken leg), a knock-out at a wall,
a torn arm, a miss, a clear, a slow flight and a flight on the Far Field. For each: the whole page
when the card shows, the card alone, and the card's read-out state
(window.__squishyRange.getState().card.readout) with the run's record. Some runs also take the meters
(client/src/range_meters.js) during the aim, in flight and just after a hit: the whole page and the
top band (``<name>_band.png``).

  python scripts/build_preview.py --out <dir>          # the web preview
  python -m http.server 8766 --directory <dir>         # serve it
  python tests/e2e/hurt_readout_shots.py --url http://127.0.0.1:8766/ --out <folder>

It refuses a software renderer (SwiftShader, llvmpipe). Check first that no game runs (GPU use).
With ``--software`` (a game runs on the GPU: leave the GPU to it) it renders headless in SwiftShader
on the CPU, and the report says so.
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

CASES: list[dict[str, Any]] = [
    # A hurt run: a broken leg on the floor after a low cannon shot (no kneepads)
    {"name": "1_hurt_broken_leg", "level": 2, "kit": {"helmet": 2, "kneepads": 0, "sling": 1, "cannon": 2, "chestpad": 2},
     "launcher": "cannon", "pull": 0.62, "angle": -5.0, "hold": True},
    # A knock-out: head first into the bricks (the meters: a fast flight, and a hit that hurts him)
    {"name": "2_knock_out_wall", "level": 3, "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
     "launcher": "cannon", "pull": 0.9, "angle": 12.0, "hold": False,
     "shots": [("aim", "meter_0_aim_fast"), ("mid", "meter_2_fast_flight", 20.0), ("hit", "meter_4_hit_hurts", "bricks")]},
    # A torn limb: the right arm at the bricks
    {"name": "3_torn_arm", "level": 3, "kit": {"helmet": 3, "kneepads": 3, "sling": 1, "cannon": 4, "chestpad": 3},
     "launcher": "cannon", "pull": 0.8, "angle": 12.0, "hold": True},
    # A miss: he stops short of the door
    {"name": "4_miss_short", "level": 0, "kit": {}, "launcher": "sling", "pull": 0.35, "angle": 10.0, "hold": False},
    # A clear: the door breaks (the meters: a hit that breaks the goal)
    {"name": "5_clear_door", "level": 0, "kit": {}, "launcher": "sling", "pull": 0.7, "angle": 20.0, "hold": False,
     "shots": [("hit", "meter_3_hit_breaks", "door")]},
    # A slow flight: too soft for the door (the meters: the aim, a slow flight, a soft hit)
    {"name": "6_slow_soft", "level": 0, "kit": {}, "launcher": "sling", "pull": 0.45, "angle": 20.0, "hold": False,
     "shots": [("aim", "meter_0_aim_slow"), ("mid", "meter_1_slow_flight", 7.0), ("hit", "meter_5_soft_hit", "door")]},
    # The Far Field: the meters beside its distance read-out
    {"name": "7_far_field", "course": "field", "level": 0, "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1},
     "launcher": "cannon", "pull": 0.7, "angle": 30.0, "hold": False, "shots": [("mid", "meter_6_far_field", 15.0)]},
]


def gpu_args() -> list[str]:
    if platform.system() == "Darwin":
        return ["--use-angle=metal", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]
    return ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist", "--enable-gpu-rasterization"]


def to_stage(page: Any, case: dict[str, Any]) -> None:
    send = lambda c: page.evaluate("(x) => window.__squishy.sendCommand(x)", c)
    send({"cmd": "set_preset", "preset": 1})
    send({"cmd": "range_kit", "sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, **case["kit"], "open": 6, "carry": False})
    time.sleep(0.3)
    send({"cmd": "range_level", "level": case["level"], "launcher": case["launcher"]})
    page.wait_for_function("(n) => Number(window.__squishyRange.getState().level) === n", arg=case["level"], timeout=20000, polling=250)
    if case.get("course"):
        send({"cmd": "range_level", "course": case["course"], "launcher": case["launcher"]})
        page.wait_for_function("(c) => window.__squishyRange.getState().course === c", arg=case["course"], timeout=20000, polling=250)
    home = (
        "() => { const s = window.__squishyRange.getState(); "
        "return s.phase === 'room' && s.intro === 'done' && !s.overview && s.seat && s.seat.mode === 'seat'; }"
    )
    for _ in range(60):
        if page.evaluate(f"({home})()"):
            break
        page.keyboard.press("Shift")
        time.sleep(0.25)
    page.wait_for_function(home, timeout=30000, polling=250)
    time.sleep(1.0)


def band_shot(page: Any, out: Path, name: str, width: int) -> dict[str, Any]:
    """The meters' state, then the whole page, and the top band around the meters cut from the same
    picture (one moment)."""
    from PIL import Image

    st = page.evaluate("() => window.__squishyRange.getState()")
    box = page.locator("#range-meters").bounding_box()
    full = out / f"{name}.png"
    page.screenshot(path=str(full))
    if box:
        x0 = max(0, int(box["x"] - 420))
        x1 = min(width, int(box["x"] + box["width"] + 420))
        with Image.open(full) as im:
            im.crop((x0, 0, x1, int(box["y"] + box["height"] + 70))).save(out / f"{name}_band.png")
    return {"name": name, "phase": st.get("phase"), "meters": st.get("meters"), "hit": st.get("meterHit")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default="http://127.0.0.1:8766/")
    ap.add_argument("--out", default=str(REPO_ROOT / ".local" / "lab" / "hurt-readout"))
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--only", default="", help="names to run, comma separated")
    ap.add_argument("--headless", action="store_true", help="for a check of the script only: the proof is headed")
    ap.add_argument("--software", action="store_true", help="headless in SwiftShader on the CPU: no GPU use (a game runs)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = [c for c in CASES if not a.only or c["name"] in a.only.split(",")]
    if a.software:
        a.headless = True
    report: dict[str, Any] = {"url": a.url, "size": [a.width, a.height], "headless": a.headless, "software": a.software, "runs": []}
    args = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if a.software else gpu_args()
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(channel="chrome", headless=a.headless, args=args)
            report["browser"] = "chrome"
        except Exception:
            browser = pw.chromium.launch(headless=a.headless, args=args)
            report["browser"] = "chromium"
        ctx = browser.new_context(viewport={"width": a.width, "height": a.height}, device_scale_factor=1)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(a.url, wait_until="domcontentloaded")
        # The preview boots the server's Python in the page: on the CPU next to a game this takes minutes
        page.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=900000 if a.software else 180000, polling=1000)
        page.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=30000, polling=250)
        renderer = page.evaluate("() => window.__squishy.renderer")
        report["renderer"] = renderer
        r_str = f"{renderer.get('renderer', '')} {renderer.get('vendor', '')}".lower()
        if not a.software and any(tok in r_str for tok in ("swiftshader", "llvmpipe", "software")):
            raise RuntimeError(f"a software renderer: {r_str}")
        time.sleep(1.0)
        page.click("#btn-range")
        page.wait_for_function("() => window.__squishyRange.getState().on === true", timeout=20000, polling=250)
        time.sleep(1.0)
        report["meters"] = []
        for case in cases:
            to_stage(page, case)
            shots = case.get("shots", [])
            for sh in shots:
                if sh[0] == "aim":
                    page.evaluate("([a, p, l]) => window.__squishyRange.setAimState(a, p, l)", [case["angle"], case["pull"], case["launcher"]])
                    time.sleep(0.8)
                    report["meters"].append(band_shot(page, out, sh[1], a.width))
            page.evaluate("([p, a, h]) => window.__squishyRange.launch(p, a, Boolean(h))", [case["pull"], case["angle"], case["hold"]])
            for sh in shots:
                if sh[0] == "mid":
                    # In flight at about his top speed (the launch's push is over)
                    page.wait_for_function(
                        "(v) => { const s = window.__squishyRange.getState(); const m = s.meters;"
                        " return s.phase === 'flight' && m && m.speed && m.speed.fill * m.max >= v; }",
                        arg=sh[2], timeout=30000, polling=16,
                    )
                    report["meters"].append(band_shot(page, out, sh[1], a.width))
                elif sh[0] == "hit":
                    page.wait_for_function(
                        "(k) => { const s = window.__squishyRange.getState(); const h = s.meterHit;"
                        " return h && h.key === k && s.meters && s.meters.n === h.n; }",
                        arg=sh[2], timeout=60000, polling=16,
                    )
                    time.sleep(0.1)  # the hit's force can still rise for a few ticks; the bar holds it
                    report["meters"].append(band_shot(page, out, sh[1], a.width))
            # The card shows after the run's end (a hurt run: after Boop's own sign of the failure)
            page.wait_for_function(
                "() => { const s = window.__squishyRange.getState(); const c = document.querySelector('#range-card');"
                " return s.phase === 'tally' && c && !c.hidden && !c.classList.contains('rg-wait'); }",
                timeout=90000,
                polling=100,
            )
            time.sleep(1.6)  # the card's fade-in
            page.mouse.move(a.width // 2, a.height - 4)
            page.screenshot(path=str(out / f"{case['name']}.png"))
            page.locator("#range-card").screenshot(path=str(out / f"{case['name']}_card.png"))
            st = page.evaluate("() => window.__squishyRange.getState()")
            card = st.get("card") or {}
            last = st.get("lastRun") or {}
            report["runs"].append(
                {
                    "name": case["name"],
                    "case": case,
                    "result": last.get("result"),
                    "why": last.get("why"),
                    "part": last.get("part"),
                    "part_share": last.get("part_share"),
                    "card_line": card.get("line"),
                    "readout": card.get("readout"),
                    "hurt": last.get("hurt"),
                    "meters": last.get("meters"),
                    "card_meters": (card.get("readout") or {}).get("meters"),
                }
            )
            print(case["name"], last.get("result"), last.get("why"), last.get("part"), json.dumps((card.get("readout") or {}).get("rows", []))[:300], flush=True)
            page.keyboard.press("r")  # Again: the card goes
            time.sleep(1.0)
        report["errors"] = errors[:40]
        browser.close()
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
