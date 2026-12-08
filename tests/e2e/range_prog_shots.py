#!/usr/bin/env python3
"""Real-GPU pictures of the Range's progression at 1920x1080 (real Chrome, no software renderer).

Modes (``--mode``, one or more, comma separated):

``carry``: barriers keep their damage. On stage 1 (cardboard door) and stage 4 (brick wall) it
  launches the same weak launch again and again. After each try it saves the run's end
  (``carry_<stage>_tryN_end.png``) and the next start (``carry_<stage>_tryN_start.png``), and it
  records the barrier's damage from the page's state. It checks: each failed try adds a crack,
  the need goes down, the equal launch breaks the barrier in the end, and a clear makes it whole.

Each mode also checks: no console error, and no text over the play space.

Usage:
  python tests/e2e/range_prog_shots.py --mode carry [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from range_hit_shots import REPO_ROOT, check_no_play_space_text, gpu_launch_args, start_server, wait_stage  # noqa: E402


def state(page: Any) -> dict[str, Any]:
    return page.evaluate("() => window.__squishyRange.getState()")


def send(page: Any, cmd: dict[str, Any]) -> None:
    page.evaluate("(x) => window.__squishy.sendCommand(x)", cmd)


def fly(page: Any, pull: float, angle: float, timeout_ms: int = 20000) -> dict[str, Any]:
    """One launch, to the run card. Returns the page's state at the card."""
    page.evaluate("([p, a]) => window.__squishyRange.launch(p, a)", [pull, angle])
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'tally'", timeout=timeout_ms, polling=80)
    time.sleep(0.9)
    return state(page)


def again(page: Any) -> dict[str, Any]:
    page.keyboard.press("KeyR")
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'room'", timeout=8000, polling=80)
    time.sleep(0.9)
    return state(page)


def mode_carry(page: Any, out: Path, report: dict[str, Any]) -> None:
    cases = [
        {"name": "s1", "level": 0, "kit": {}, "launcher": "sling", "pull": 0.44, "angle": 20.0, "piece": "door"},
        {"name": "s4", "level": 3, "kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "launcher": "cannon", "pull": 0.6, "angle": 12.0, "piece": "bricks"},
    ]
    for c in cases:
        wait_stage(page, c["level"], c["kit"], c["launcher"])
        page.screenshot(path=str(out / f"carry_{c['name']}_try0_start.png"))
        rows = []
        cleared_at = 0
        for n in range(1, 8):
            st = fly(page, c["pull"], c["angle"])
            last = st.get("lastRun") or {}
            page.screenshot(path=str(out / f"carry_{c['name']}_try{n}_end.png"))
            text = check_no_play_space_text(page)
            goal = next((g for g in last.get("goals", []) if g.get("key") == c["piece"]), {})
            st2 = again(page)
            page.screenshot(path=str(out / f"carry_{c['name']}_try{n}_start.png"))
            dmg = (st2.get("damage") or {}).get(c["piece"]) or {}
            row = {
                "try": n, "result": last.get("result"), "force_n": goal.get("force_n"), "need_n": goal.get("need_n"),
                "carry_after": dmg.get("carry", 0.0), "marks_after": len(dmg.get("marks") or []),
                "cracks_drawn": st2.get("crackMarks"), "need_after": dmg.get("need_n"), "play_text": text,
            }
            rows.append(row)
            print(f"[carry] {c['name']} try {n}: {row}", flush=True)
            assert not text, f"text over the play space: {text}"
            if last.get("result") == "clear":
                cleared_at = n
                break
            assert row["marks_after"] == min(n, 6) and row["cracks_drawn"] == row["marks_after"], row
        assert cleared_at >= 2, f"{c['name']}: the equal launch must fail first and break the barrier later: {rows}"
        assert rows[-1]["carry_after"] == 0.0 and rows[-1]["cracks_drawn"] == 0, "a clear makes the barrier whole"
        needs = [r["need_n"] for r in rows]
        assert all(b < a for a, b in zip(needs, needs[1:])), f"the need goes down with each failed try: {needs}"
        report["carry_" + c["name"]] = {"cleared_at_try": cleared_at, "rows": rows}


MODES = {"carry": mode_carry}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="carry")
    ap.add_argument("--out", default=str(REPO_ROOT / "tests" / "e2e" / "out" / "prog_shots"))
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"size": f"{args.width}x{args.height}"}
    proc, port = start_server(out)
    errors: list[str] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=gpu_launch_args())
            ctx = browser.new_context(viewport={"width": args.width, "height": args.height}, device_scale_factor=1)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=30000)
            page.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=10000)
            renderer = page.evaluate("() => window.__squishy.renderer")
            report["renderer"] = renderer
            r_str = f"{renderer.get('renderer', '')} {renderer.get('vendor', '')}".lower()
            if any(tok in r_str for tok in ("swiftshader", "llvmpipe", "software")):
                raise RuntimeError(f"Refusing a software renderer: {r_str}")
            time.sleep(0.8)
            page.click("#btn-range")
            page.wait_for_function("() => window.__squishyRange.getState().on === true", timeout=10000)
            time.sleep(0.6)
            for m in [x.strip() for x in args.mode.split(",") if x.strip()]:
                MODES[m](page, out, report)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
    report["errors"] = errors
    (out / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"renderer": report.get("renderer"), "errors": errors}, indent=1))
    assert not errors, f"console or page errors: {errors}"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
