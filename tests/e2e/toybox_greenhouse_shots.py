"""The Greenhouse, the stage that needs a build, as a player sees it on the real GPU (docs/worklog/toybox.md, part 4).

    python tests/e2e/toybox_greenhouse_shots.py [--size 1920x1080] [--out DIR] [--json FILE]

It starts ``python -m server --test-commands`` and plays with the real mouse. The Greenhouse opens
with the clear of stage 3 (server/range_flight.py): the tool opens it with the test hook range_kit
and gives the kit of a player at that point (GREENHOUSE_KIT, as in
tests/server/toybox_greenhouse_proof.py). The player has the free set of toys of a new save.

  1. The Stages drawer: a click on "Greenhouse" opens it (``gh_stage``): the low roof over the
     sling and the glass roof beyond it.
  2. The tray's balloons tile (no balloons in the free set) opens the Shop at the Toys shelves
     (``gh_shop_toys``).
  3. A pull with no toy: Boop flies flat under the roof (``gh_bare_flight``) and the run fails
     (``gh_bare_tally``). The R key starts the next try.
  4. A spring from the tray, put under the glass (``gh_built``). The same kind of pull: the
     spring kicks him up through the glass (``gh_break``), and the run clears (``gh_clear``).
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
# The kit of a player who has cleared stage 3 (tests/server/toybox_greenhouse_proof.py, the stage kit)
GREENHOUSE_KIT = {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0}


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
        P.cmd({"cmd": "range_kit", **GREENHOUSE_KIT, "open": 6})
        time.sleep(0.8)
        # 1. The Stages drawer: the Greenhouse
        pg.click("#btn-range-stages")
        pg.wait_for_selector("#btn-range-course-greenhouse", timeout=5000)
        pg.click("#btn-range-course-greenhouse")
        P.wait(lambda s: s.get("course") == "greenhouse" and s["phase"] == "room", 20, "the Greenhouse")
        P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 15, "the intro")
        time.sleep(1.5)
        t = P.tb()
        chk["tray_shows_two_spots"] = bool(t["shown"]) and t["tray"]["slots"] == 2
        P.shot("gh_stage")
        # 2. The tray's balloons tile: none in the free set, so it opens the Shop at the Toys shelves
        tiles = {k: pg.evaluate(f"() => {{ const e = document.getElementById('btn-toy-{k}'); return e ? [e.classList.contains('shop'), e.disabled, e.textContent] : null; }}") for k in ("spring", "balloons")}
        fx["tiles"] = tiles
        chk["balloons_tile_is_a_shop_tile"] = bool(tiles["balloons"]) and tiles["balloons"][0] and not tiles["balloons"][1]
        chk["spring_in_the_free_set"] = bool(tiles["spring"]) and not tiles["spring"][0] and not tiles["spring"][1]
        pg.click("#btn-toy-balloons")
        sm = P.wait(lambda s: bool((s.get("shop") or {}).get("open")), 5, "the Shop")["shop"]["model"] or {}
        toys = next((c for c in sm.get("classes", []) if c.get("key") == "toys"), {})
        rows = {it.get("key"): it for it in toys.get("items", [])}
        fx["toys_shelf"] = {k: {"owned": r.get("owned"), "next": ((r.get("shelf") or {}).get("next") or {}).get("price")} for k, r in rows.items()}
        chk["shop_has_the_toys_shelves"] = list(rows) == ["fan", "pad", "mattress", "spring", "balloons", "rocket"]
        time.sleep(0.8)
        P.shot("gh_shop_toys")
        pg.click("#btn-shop-close")
        P.wait(lambda s: not (s.get("shop") or {}).get("open"), 5, "the Shop closes")
        time.sleep(0.6)
        # 3. A pull with no toy
        run1 = P.pull_fire(0.8, 25.0, mid_shot="gh_bare_flight", mid_s=0.45)
        fx["bare_run"] = {k: run1.get(k) for k in ("result", "why", "part")}
        chk["bare_fails"] = run1.get("result") == "weak"
        P.shot("gh_bare_tally")
        k1 = P.key_to_room("KeyR")
        fx["r_key"] = k1
        chk["r_starts_the_next_try"] = k1["s"] <= 0.6
        time.sleep(1.2)
        # 4. A spring under the glass
        pan_to(P, 12.5, w)
        P.place("spring", 12.5)
        t = P.tb()
        got = [(p["toy"], round(p["x"], 1)) for p in (t["build"] or {}).get("pieces", [])]
        fx["build"] = got
        chk["spring_placed"] = bool(got) and got[0][0] == "spring" and abs(got[0][1] - 12.5) < 0.6
        P.shot("gh_built")
        P.pg.keyboard.press("Space")  # back to Boop (the view the pull starts from)
        time.sleep(1.2)
        b0 = int(P.st().get("breaks") or 0)  # the glass's break: the picture follows it
        run2 = P.pull_fire(0.7, 15.0, mid_shot="gh_break", mid_s=0.1, mid_until=lambda s: int(s.get("breaks") or 0) > b0)
        fx["spring_run"] = {k: run2.get(k) for k in ("result", "why", "part")}
        chk["spring_clears"] = run2.get("result") == "clear"
        spent = (P.tb()["build"] or {}).get("spent") or []
        chk["spring_shows_spent"] = len(spent) == 1
        line = str((P.wait(lambda s: bool(s.get("card")), 6, "the card").get("card") or {}).get("line", ""))
        fx["card_line"] = line
        chk["card_names_the_greenhouse"] = "Greenhouse" in line and "Viaduct" not in line
        P.shot("gh_clear")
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
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "toybox_greenhouse")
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
    print("TOYBOX GREENHOUSE SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
