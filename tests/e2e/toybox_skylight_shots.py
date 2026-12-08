"""The Skylight, the stage that needs a build, as a player sees it on the real GPU (docs/worklog/toybox.md, part 4).

    python tests/e2e/toybox_skylight_shots.py [--size 1920x1080] [--out DIR] [--json FILE]

It starts ``python -m server --test-commands`` and plays with the real mouse:

  1. The Stages drawer: a click on "Skylight" opens it (``sky_stage``): the low roof over the sling
     and the glass skylight beyond it.
  2. A pull with no toy: Boop flies flat under the roof (``sky_bare_flight``) and the run fails
     (``sky_bare_tally``).
  3. A spring from the tray, put under the skylight (``sky_built``). The same kind of pull: the
     spring kicks him up through the glass (``sky_break``), and the run clears (``sky_clear``).
     The spring's deck shows dark after its kick (``spent`` in the scene).

Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from toybox_shots import Page, free_port, wait_http  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def pan_to(P: Page, rig_x: float, w: int) -> None:
    """Pan the planning view (the D key, as a player) until rig x shows on the page."""
    for _ in range(40):
        x, _y = P.px(rig_x)
        if 260 < x < w - 260:
            return
        P.pg.keyboard.down("KeyD" if x >= w - 260 else "KeyA")
        time.sleep(0.12)
        P.pg.keyboard.up("KeyD" if x >= w - 260 else "KeyA")
        time.sleep(0.15)


def run(pw: Any, base: str, w: int, h: int, out: Path) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "shots": {}, "checks": {}, "facts": {}}
    chk = res["checks"]
    fx = res["facts"]
    P = Page(pg, out, f"{w}x{h}", res)
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=60000)
        pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
        time.sleep(1.0)
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        fx["renderer"] = rend
        chk["real_gpu"] = not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")
        time.sleep(1.0)
        # 1. The Stages drawer: the Skylight
        pg.click("#btn-range-stages")
        pg.wait_for_selector("#btn-range-course-skylight", timeout=5000)
        pg.click("#btn-range-course-skylight")
        P.wait(lambda s: s.get("course") == "skylight" and s["phase"] == "room", 20, "the Skylight")
        P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 15, "the intro")
        time.sleep(1.5)
        t = P.tb()
        chk["tray_shows_two_spots"] = bool(t["shown"]) and t["tray"]["slots"] == 2
        P.shot("sky_stage")
        # 2. A pull with no toy
        run1 = P.pull_fire(0.8, 25.0, mid_shot="sky_bare_flight", mid_s=0.45)
        fx["bare_run"] = {k: run1.get(k) for k in ("result", "why", "part")}
        chk["bare_fails"] = run1.get("result") == "weak"
        P.shot("sky_bare_tally")
        P.cmd({"cmd": "range_again"})
        P.wait(lambda s: s["phase"] == "room", 10, "Again")
        time.sleep(1.2)
        # 3. A spring under the skylight
        pan_to(P, 12.5, w)
        P.place("spring", 12.5)
        t = P.tb()
        got = [(p["toy"], round(p["x"], 1)) for p in (t["build"] or {}).get("pieces", [])]
        fx["build"] = got
        chk["spring_placed"] = bool(got) and got[0][0] == "spring" and abs(got[0][1] - 12.5) < 0.6
        P.shot("sky_built")
        P.pg.keyboard.press("Space")  # back to Boop (the view the pull starts from)
        time.sleep(1.2)
        run2 = P.pull_fire(0.7, 15.0, mid_shot="sky_break", mid_s=1.05)
        fx["spring_run"] = {k: run2.get(k) for k in ("result", "why", "part")}
        chk["spring_clears"] = run2.get("result") == "clear"
        spent = (P.tb()["build"] or {}).get("spent") or []
        chk["spring_shows_spent"] = len(spent) == 1
        line = str((P.wait(lambda s: bool(s.get("card")), 6, "the card").get("card") or {}).get("line", ""))
        fx["card_line"] = line
        chk["card_names_the_skylight"] = "Skylight" in line and "Viaduct" not in line
        P.shot("sky_clear")
        chk["no_console_errors"] = not errs
        fx["errors"] = errs[:8]
    except Exception as e:  # noqa: BLE001
        chk["ran_to_the_end"] = False
        fx["error"] = repr(e)
        fx["errors"] = errs[:8]
        try:
            P.shot("error")
        except Exception:  # noqa: BLE001
            pass
    finally:
        b.close()
    res["ok"] = bool(chk) and all(chk.values())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "toybox_skylight")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "server", "--port", str(port), "--no-pid-file", "--no-cmdlog", "--test-commands"],
        cwd=REPO,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}/"
    try:
        wait_http(base)
        with sync_playwright() as pw:
            res = run(pw, base, w, h, args.out)
    finally:
        proc.terminate()
    text = json.dumps(res, indent=1)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print("TOYBOX SKYLIGHT SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
