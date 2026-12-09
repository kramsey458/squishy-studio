"""Boop acts on the web preview, in real Chrome: the keys, the pictures and the release window.

    python scripts/build_preview.py --out DIR
    python tests/e2e/range_acts_shots.py --dist DIR [--size 1920x1080] [--plays KHNBR] [--out DIR] [--json FILE]

The script serves the built folder from a sub-path (as GitHub Pages does) and opens it in Chrome
with a window, on the computer's GPU. Each play is a new page with a fresh save, on Gummy. The
keys are real key events.

  K. The Wall Kick: the A key down in the pull, and up when the drawn Boop is --rel metres from
     the foam (a rule in the page, as a player who looks at him). The run must clear.
     With --scan, the same play for a row of distances: the release window as the player sees it.
  H. The Wall Kick with the A key down to the end. The run must not clear.
  N. The Wall Kick with no key. The run must not clear.
  B. Stage 4 with the S key down from the pull: the brace (its look, its chip and the run's end).
  R. The play room: the Hand lifts Boop, then the A key (curl) and the S key (brace).

Pictures: the stage at the launcher with the three chips, a row of pictures of each flight
(``<play>_seq_NN``), the card of each run, and the room's poses. Exit code 0 when every check
passes.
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

from preview_smoke import serve  # noqa: E402
from range_far_preview import PREFIX, enter, pc_before  # noqa: E402
from range_pan_shots import Page  # noqa: E402
from server import range_flight as rf  # noqa: E402

KIT = {"sling": 1, "cannon": 2, "helmet": 3, "kneepads": 3, "chestpad": 3, "open": 6}
KICK_PULL, KICK_ANG = 0.7, 29.0
BRACE_PULL, BRACE_ANG = 1.0, 28.0
SCAN_M = (2.2, 1.8, 1.4, 1.0, 0.7, 0.45, 0.3, 0.2)  # --scan: the release at each distance of his centre from the foam (m)

# The player's rule in the page: the A key goes up when the drawn Boop is ``rel`` metres from the
# foam (his centre). It sends a real key event.
RULE_JS = """(a) => {
  const R = window.__squishyRange;
  const st = (window.__actRule = { done: false, x: null, stop: false });
  const tick = () => {
    if (st.stop || st.done) return;
    const s = R.getState();
    const x = (Number(s.com[0]) || 0) - (Number(s.rigX) || 0);
    if (s.phase === "flight" && x >= a.wall - a.rel) {
      window.dispatchEvent(new KeyboardEvent("keyup", { code: "KeyA", key: "a", bubbles: true }));
      st.done = true;
      st.x = x;
      return;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


def wall_kick(P: Page, pg: Any) -> None:
    """The Wall Kick from the Stages list (the test hook range_kit opens it)."""
    P.cmd({"cmd": "range_kit", **KIT})
    P.wait(lambda s: "wallkick" in (s.get("coursesOpen") or []), 10, "the Wall Kick open")
    pg.click("#btn-range-stages")
    pg.wait_for_function("() => !!document.getElementById('btn-range-course-wallkick')", timeout=5000)
    pg.click("#btn-range-course-wallkick")
    P.wait(lambda s: s.get("course") == "wallkick" and s["phase"] == "room" and s.get("intro") in ("done", None, False, ""), 20, "the Wall Kick")
    time.sleep(1.5)


def chips(pg: Any) -> dict[str, Any]:
    return pg.evaluate(
        "() => { const m = document.getElementById('range-far-moves'); if (!m) return null;"
        " return { shown: !m.hidden, chips: [...m.children].filter((c) => !c.hidden).map((c) => [c.textContent.trim(), c.classList.contains('on')]) }; }"
    )


def flight(P: Page, pg: Any, tag: str, pull: float, ang: float, key: str, rel_m: float | None, shots: bool) -> dict[str, Any]:
    """One run. ``key``: the key that goes down in the pull ("" for none). ``rel_m``: the A key goes
    up at this distance from the foam (None: it stays down to the end of the run)."""
    P.pull(pull, ang)
    if key:
        pg.keyboard.down(key)
        time.sleep(0.4)
    f: dict[str, Any] = {"key": key, "rel_m": rel_m, "in_pull": {"acts": P.st().get("acts"), "chips": chips(pg)}}
    if shots:
        P.shot(f"{tag}_pull")
    if rel_m is not None:
        pg.evaluate(RULE_JS, {"wall": rf.WALLKICK_WALL_X_M, "rel": rel_m})
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    t0 = time.monotonic()
    n = 0
    path = []
    while time.monotonic() - t0 < 12.0:
        s = P.st()
        if s["phase"] != "flight":
            break
        x = float(s["com"][0]) - float(s["rigX"])
        path.append([round(time.monotonic() - t0, 2), round(x, 2), round(float(s["com"][1]) - float(s["rigY"]), 2)])
        if shots and n < 40 and time.monotonic() - t0 < 4.0:
            P.shot(f"{tag}_seq_{n:02d}")
            n += 1
        else:
            time.sleep(0.02)
    if key:
        pg.keyboard.up(key)
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 30, "the card")
    time.sleep(1.2)
    if shots:
        P.shot(f"{tag}_card")
    run = s.get("lastRun") or {}
    f["rule"] = pg.evaluate("() => window.__actRule || null") if rel_m is not None else None
    f["result"] = run.get("result")
    f["hurt"] = run.get("part") or ""
    f["card"] = (s.get("card") or {}).get("line")
    f["path"] = path[:: max(1, len(path) // 14)]
    f["far_x"] = max((p[1] for p in path), default=0.0)
    return f


def again(P: Page, pg: Any) -> None:
    pg.keyboard.press("KeyR")
    P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 20, "the launcher again")
    time.sleep(1.0)


def room(P: Page, pg: Any, base: str, w: int, h: int, res: dict[str, Any]) -> None:
    """The play room: the Hand lifts Boop, the A key curls him, the S key braces him."""
    pg.goto(base, wait_until="domcontentloaded")
    pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=240000)
    time.sleep(2.0)
    pg.click('#preset-bar [data-preset-id="1"]')
    time.sleep(2.0)
    pg.evaluate("() => window.__squishy.selectTool(0)")
    P.shot("room_start")
    x, y = 0.5 * w, 0.62 * h
    pg.mouse.move(x, y)
    pg.mouse.down()
    P.move(x, y, x, 0.36 * h, 30)
    time.sleep(0.8)
    P.shot("room_hand")
    pg.keyboard.down("KeyA")
    time.sleep(0.9)
    P.shot("room_curl")
    pg.keyboard.up("KeyA")
    time.sleep(0.9)
    pg.keyboard.down("KeyS")
    time.sleep(0.9)
    P.shot("room_brace")
    pg.keyboard.up("KeyS")
    time.sleep(0.5)
    # A throw at the floor as a ball, and the release near the floor
    pg.keyboard.down("KeyA")
    time.sleep(0.6)
    P.move(x, 0.36 * h, x, 0.60 * h, 5)
    pg.mouse.up()
    time.sleep(0.10)
    pg.keyboard.up("KeyA")
    for n in range(8):
        P.shot(f"room_pop_{n:02d}")
    res["facts"]["room"] = {"settings_open": pg.evaluate("() => { const e = document.getElementById('settings-panel'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; }")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO / "dist" / "preview")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--plays", default="KHNBR")
    ap.add_argument("--rel", type=float, default=1.0, help="play K: the A key goes up at this distance from the foam (m)")
    ap.add_argument("--scan", action="store_true", help="play K for each distance of SCAN_M, with no pictures")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_acts")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    if not (args.dist / "index.html").is_file():
        print(f"no preview build in {args.dist}: run scripts/build_preview.py --out {args.dist}", file=sys.stderr)
        return 2
    w, h = (int(v) for v in args.size.split("x"))
    args.out.mkdir(parents=True, exist_ok=True)
    httpd, port = serve(args.dist.resolve(), PREFIX)
    base = f"http://127.0.0.1:{port}{PREFIX}"
    res: dict[str, Any] = {"size": args.size, "shots": {}, "checks": {}, "facts": {}, "pc_before": pc_before()}
    errs: list[str] = []
    chk = res["checks"]
    try:
        for play in args.plays:
            with sync_playwright() as pw:
                try:
                    b = pw.chromium.launch(channel="chrome", headless=False, args=["--ignore-gpu-blocklist"])
                except Exception:  # noqa: BLE001 - no Chrome on this computer: the Chromium of Playwright, with a window
                    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
                pg = b.new_context(viewport={"width": w, "height": h}).new_page()
                pg.on("pageerror", lambda e, k=play: errs.append(f"{k} page error: {e}"))
                pg.on("console", lambda m, k=play: errs.append(f"{k} {m.text}") if m.type == "error" else None)
                P = Page(pg, args.out, "acts", res)
                try:
                    if play == "R":
                        room(P, pg, base, w, h, res)
                        continue
                    enter(P, pg, base, 240.0)
                    if play == "B":
                        P.stage(3, "sling", KIT)
                        f = flight(P, pg, "brace", BRACE_PULL, BRACE_ANG, "KeyS", None, True)
                        res["facts"]["brace"] = f
                        chk["brace_run_ends"] = {"ok": f["result"] in ("clear", "weak", "ko", "pop"), "result": f["result"], "hurt": f["hurt"]}
                        chk["brace_chip"] = {"ok": ["SBrace", True] in [[c[0].replace(" ", ""), c[1]] for c in (f["in_pull"]["chips"] or {}).get("chips", [])], "chips": f["in_pull"]["chips"]}
                        continue
                    wall_kick(P, pg)
                    if play == "K":
                        P.shot("kick_start")
                        res["facts"]["start"] = {"chips": chips(pg)}
                        chk["three_chips_at_the_launcher"] = {"ok": [c[0].replace(" ", "") for c in (chips(pg) or {}).get("chips", [])] == ["SpaceSpread", "ACurl", "SBrace"], "chips": chips(pg)}
                        if args.scan:
                            rows = []
                            for rel in SCAN_M:
                                f = flight(P, pg, "scan", KICK_PULL, KICK_ANG, "KeyA", rel, False)
                                rows.append({"rel_m": rel, "result": f["result"], "released_at_x": (f["rule"] or {}).get("x")})
                                print(json.dumps(rows[-1]), flush=True)
                                again(P, pg)
                            res["facts"]["scan"] = rows
                            ok_rows = [r["rel_m"] for r in rows if r["result"] == "clear"]
                            chk["kick_window"] = {"ok": len(ok_rows) >= 3, "clear_at_m": ok_rows}
                        else:
                            f = flight(P, pg, "kick", KICK_PULL, KICK_ANG, "KeyA", args.rel, True)
                            res["facts"]["kick"] = f
                            chk["kick_clears"] = {"ok": f["result"] == "clear", "result": f["result"], "rule": f["rule"]}
                            chk["curl_key_in_the_pull"] = {"ok": bool((f["in_pull"]["acts"] or {}).get("curl")), "acts": f["in_pull"]["acts"]}
                    elif play == "H":
                        f = flight(P, pg, "held", KICK_PULL, KICK_ANG, "KeyA", None, True)
                        res["facts"]["held"] = f
                        chk["held_key_does_not_clear"] = {"ok": f["result"] not in ("clear", None), "result": f["result"]}
                    elif play == "N":
                        f = flight(P, pg, "nokey", KICK_PULL, KICK_ANG, "", None, True)
                        res["facts"]["nokey"] = f
                        chk["no_key_does_not_clear"] = {"ok": f["result"] not in ("clear", None), "result": f["result"]}
                except Exception as e:  # noqa: BLE001 - a failed play is a failed check, with its reason
                    chk[f"play_{play}"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                    try:
                        P.shot(f"fail_{play}")
                    except Exception:  # noqa: BLE001
                        pass
                finally:
                    b.close()
    finally:
        httpd.shutdown()
    chk["console"] = {"ok": not errs, "errors": errs[:10]}
    res["ok"] = all(c.get("ok") for c in chk.values())
    text = json.dumps(res, indent=1)
    (args.out / "res.json").write_text(text, encoding="utf-8")
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print(json.dumps({"checks": chk, "pc_before": res["pc_before"]}, indent=1))
    print("ACTS SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
