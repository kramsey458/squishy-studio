"""Boop acts on the web preview, in real Chrome: the keys, the pictures and the release window.

    python scripts/build_preview.py --out DIR
    python tests/e2e/range_acts_shots.py --dist DIR [--size 1920x1080] [--plays KHNBRDPSJF] [--out DIR] [--json FILE]

The script serves the built folder from a sub-path (as GitHub Pages does) and opens it in Chrome
with a window, on the computer's GPU. Each play is a new page with a fresh save, on Gummy. The
keys are real key events.

  K. The Wall Kick: the A key down in the pull, and up when the drawn Boop is --rel metres from
     the foam (a rule in the page, as a player who looks at him). The run must clear.
     With --scan, the same play for a row of distances: the release window as the player sees it.
  H. The Wall Kick with the A key down to the end. The run must not clear.
  N. The Wall Kick with no key. The run must not clear.
  B. Stage 4 with the S key down from the pull: the brace (its look, its chip and the run's end).
  R. The play room: the Hand lifts Boop, then the A key (curl) and the S key (brace). Then three
     throws of the Hand at the floor: no key, the A key held, and the A key up just before the
     floor. The pop must send his centre higher than the two other throws.
  D. The Back Door, P. the High Pad, J. the Kick Hop: the A key down in the pull, and up a short
     time before each surface of the stage (a rule in the page: the time that the drawn Boop needs
     to reach it). The run must clear.
  S. The Steel Wall with the S key down to the end (the brace, with the Dome Helmet). It must clear.
  F. The Far Field. First a new player's kit and no key: the run must end whole. Then a weak kit
     and a pop at each touchdown (the S key down when he is low and falls, and up just before the
     ground): the page must get two pops or more.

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


# The pop stages: the course, the key, the launch (tests/server/test_range_pops.py LAUNCHES) and the
# surfaces at which the key goes up, in their order (["x", the face's x] or ["floor"]). No surface:
# the key stays down to the end of the run.
POP_PLAYS: dict[str, tuple[str, str, float, float, list[list[Any]]]] = {
    "D": ("backdoor", "KeyA", 0.70, 32.0, [["x", rf.BACKDOOR_WALL_X_M]]),
    "P": ("highpad", "KeyA", 0.70, 29.0, [["x", rf.HIGHPAD_PAD_X_M]]),
    "S": ("steel", "KeyS", 0.65, 33.0, []),
    "J": ("kickhop", "KeyA", 0.70, 31.0, [["x", rf.KICKHOP_WALL_X_M], ["floor"]]),
}
POP_LEAD_S = 0.10  # the key goes up this long before the contact
BODY_R_M = 0.40  # (tests/server/range_pops_proof.py)

# The player's rule for a chain of pops: the key goes up ``lead`` seconds before each surface, by
# the speed of the drawn Boop, and down again ``again`` seconds later. Real key events.
STEPS_JS = """(a) => {
  const R = window.__squishyRange;
  const st = (window.__actRule = { done: false, stop: false, i: 0, down: true, ups: [], prev: null, vx: 0, vy: 0, upAt: 0 });
  const key = (type) => window.dispatchEvent(new KeyboardEvent(type, { code: a.code, key: a.code === "KeyA" ? "a" : "s", bubbles: true }));
  const tick = (now) => {
    if (st.stop || st.done) return;
    const s = R.getState();
    if (s.phase === "flight") {
      const x = (Number(s.com[0]) || 0) - (Number(s.rigX) || 0);
      const y = (Number(s.com[1]) || 0) - a.floor;
      const dt = st.prev ? (now - st.prev.t) / 1000 : 0;
      if (st.prev && dt >= 0.012 && dt <= 0.3) {
        st.vx = 0.4 * st.vx + 0.6 * (x - st.prev.x) / dt;
        st.vy = 0.4 * st.vy + 0.6 * (y - st.prev.y) / dt;
      }
      if (!st.prev || dt >= 0.012) st.prev = { t: now, x, y };
      if (st.down && st.i < a.steps.length) {
        const step = a.steps[st.i];
        const ttc = step[0] === "x" ? (st.vx > 1 ? (step[1] - a.r - x) / st.vx : 1e9) : st.vy < -1 ? (y - a.r) / -st.vy : 1e9;
        if (ttc <= a.lead) {
          key("keyup");
          st.down = false;
          st.upAt = now;
          st.ups.push({ x, y, vx: st.vx, vy: st.vy });
          st.i += 1;
          if (st.i >= a.steps.length) st.done = true;
        }
      } else if (!st.down && st.i < a.steps.length && now - st.upAt >= 1000 * a.again) {
        key("keydown");
        st.down = true;
      }
    } else if (s.phase === "tally") return;
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""

# The Far Field's pop player (tests/server/measure_far.py, the policy popper), with real keys: the S
# key down when he is low and falls, and up ``lead`` seconds before the ground. It counts the pops
# that the page gets (the flag of the Far Field's extension).
FAR_POP_JS = """(a) => {
  const R = window.__squishyRange;
  const st = (window.__farPop = { stop: false, tense: false, prev: null, vy: 0, pops: 0, armed: 0, wasPop: false, wasArmed: false, ups: 0 });
  const key = (type) => document.body.dispatchEvent(new KeyboardEvent(type, { code: "KeyS", key: "s", bubbles: true }));
  const tick = (now) => {
    const s = R.getState();
    if (st.stop || s.phase !== "flight") {
      if (st.tense) key("keyup");
      st.tense = false;
      if (s.phase !== "flight") return;
    } else {
      const h = Math.max(0, (Number(s.com && s.com[1]) || 0) - (Number(s.rigY) || 0));
      const dt = st.prev ? (now - st.prev.t) / 1000 : 0;
      if (st.prev && dt >= 0.03 && dt <= 0.3) st.vy = 0.5 * st.vy + 0.5 * (h - st.prev.h) / dt;
      if (!st.prev || dt >= 0.03) st.prev = { t: now, h };
      const flags = Number(((s.far && s.far.at) || {}).flags) || 0;
      const pop = (flags & 64) !== 0;
      const armed = (flags & 32) !== 0;
      if (pop && !st.wasPop) st.pops += 1;
      if (armed && !st.wasArmed) st.armed += 1;
      st.wasPop = pop;
      st.wasArmed = armed;
      const low = h < 2.2 + Math.max(0, -st.vy) * 0.22;
      const tense = a.pops && low && st.vy < 0.5 && (h - 0.45) / Math.max(-st.vy, 0.1) > a.lead;
      if (tense !== st.tense) {
        key(tense ? "keydown" : "keyup");
        if (!tense) st.ups += 1;
      }
      st.tense = tense;
      st.flags = flags;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""
FAR_NEW_KIT = {"sling": 0, "cannon": 1, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, "open": 6}  # a new player (test_range_far.FREE_KIT)
FAR_WEAK_KIT = {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 0, "open": 6}  # (measure_far.KITS[0])
FAR_NEW_LAUNCH = (0.9, 28.0)  # a knock-out at 23 m before the lawn (tests/server/test_range_far.py)
FAR_POP_LAUNCH = (0.7, 28.0)  # (tests/server/test_range_far.py: the chain of pops)


def course(P: Page, pg: Any, key: str, kit: dict[str, int], what: str) -> None:
    """A course from the Stages list (the test hook range_kit opens it)."""
    P.cmd({"cmd": "range_kit", **kit})
    P.wait(lambda s: key in (s.get("coursesOpen") or []), 10, f"{what} open")
    pg.click("#btn-range-stages")
    pg.wait_for_function(f"() => !!document.getElementById('btn-range-course-{key}')", timeout=5000)
    pg.click(f"#btn-range-course-{key}")
    P.wait(lambda s: s.get("course") == key and s["phase"] == "room" and s.get("intro") in ("done", None, False, ""), 20, what)
    time.sleep(1.5)


def wall_kick(P: Page, pg: Any) -> None:
    """The Wall Kick from the Stages list."""
    course(P, pg, "wallkick", KIT, "the Wall Kick")


def chips(pg: Any) -> dict[str, Any]:
    return pg.evaluate(
        "() => { const m = document.getElementById('range-far-moves'); if (!m) return null;"
        " return { shown: !m.hidden, chips: [...m.children].filter((c) => !c.hidden).map((c) => [c.textContent.trim(), c.classList.contains('on')]) }; }"
    )


def flight(P: Page, pg: Any, tag: str, pull: float, ang: float, key: str, rel_m: float | None, shots: bool,
           steps: list[list[Any]] | None = None) -> dict[str, Any]:
    """One run. ``key``: the key that goes down in the pull ("" for none). ``rel_m``: the A key goes
    up at this distance from the foam (None: it stays down to the end of the run). ``steps``: the
    key goes up before each of these surfaces in place of that (STEPS_JS)."""
    P.pull(pull, ang)
    if key:
        pg.keyboard.down(key)
        time.sleep(0.4)
    f: dict[str, Any] = {"key": key, "rel_m": rel_m, "in_pull": {"acts": P.st().get("acts"), "chips": chips(pg)}}
    if shots:
        P.shot(f"{tag}_pull")
    if steps:
        s0 = P.st()
        floor = float(s0["rigY"])
        pg.evaluate(STEPS_JS, {"code": key, "steps": steps, "lead": POP_LEAD_S, "again": 0.3, "r": BODY_R_M, "floor": floor})
    elif rel_m is not None:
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
    if key and not steps:
        pg.keyboard.up(key)
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 30, "the card")
    time.sleep(1.2)
    if shots:
        P.shot(f"{tag}_card")
    run = s.get("lastRun") or {}
    f["rule"] = pg.evaluate("() => window.__actRule || null") if rel_m is not None or steps else None
    f["result"] = run.get("result")
    f["hurt"] = run.get("part") or ""
    f["card"] = (s.get("card") or {}).get("line")
    f["path"] = path[:: max(1, len(path) // 14)]
    f["far_x"] = max((p[1] for p in path), default=0.0)
    return f


def far_flight(P: Page, pg: Any, tag: str, kit: dict[str, int], launch: tuple[float, float], pops: bool) -> dict[str, Any]:
    """One flight on the Far Field with the sling or the cannon of the kit, to its card."""
    course(P, pg, "field", kit, "the Field")
    launcher = "cannon" if kit.get("cannon") else "sling"
    P.cmd({"cmd": "range_level", "launcher": launcher})
    P.wait(lambda s: s.get("launcher") == launcher, 10, "the launcher")
    time.sleep(1.0)
    P.pull(*launch)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    pg.evaluate(FAR_POP_JS, {"pops": pops, "lead": POP_LEAD_S})
    t0 = time.monotonic()
    seen = {"armed": 0, "pop": 0}
    n = 0
    far_d = 0.0
    while time.monotonic() - t0 < 90.0:
        s = P.st()
        if s["phase"] != "flight":
            break
        far_d = max(far_d, float(s.get("distM") or 0.0))
        r = pg.evaluate("() => window.__farPop")
        flags = int(r.get("flags") or 0)
        if pops and flags & 32 and seen["armed"] < 3:
            P.shot(f"{tag}_armed_{seen['armed']}")
            seen["armed"] += 1
        elif pops and flags & 64 and seen["pop"] < 3:
            P.shot(f"{tag}_pop_{seen['pop']}")
            seen["pop"] += 1
        elif n < 14 and time.monotonic() - t0 > 0.45 * n:
            P.shot(f"{tag}_seq_{n:02d}")
            n += 1
        else:
            time.sleep(0.01)
    r = pg.evaluate("() => { const st = window.__farPop; st.stop = true; return st; }")
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 60, "the card")
    time.sleep(1.2)
    P.shot(f"{tag}_card")
    run = s.get("lastRun") or {}
    return {"result": run.get("result"), "hurt": run.get("part") or "", "card": (s.get("card") or {}).get("line"), "far_d": round(far_d, 1),
            "pops": int(r.get("pops") or 0), "armed": int(r.get("armed") or 0), "releases": int(r.get("ups") or 0)}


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
    # The same throw at the floor three times, with no pictures: no key, the A key held, and the A
    # key up just before the floor. The fact is the most height of his centre after the floor.
    res["facts"]["room"]["throws"] = {name: room_throw(P, pg, w, h, name) for name in ("none", "held", "pop")}


ROOM_Y_JS = """(a) => {
  const st = (window.__roomY = { ys: [], up: null, low: 1e9, prev: null, vy: 0 });
  const t0 = performance.now();
  const tick = (now) => {
    const y = Number(window.__squishy.com[1]) || 0;
    const dt = st.prev ? (now - st.prev.t) / 1000 : 0;
    if (st.prev && dt >= 0.012) st.vy = (y - st.prev.y) / dt;
    if (!st.prev || dt >= 0.012) st.prev = { t: now, y };
    st.ys.push([Math.round(now - t0), y]);
    st.low = Math.min(st.low, y);
    // (the player's rule: the key goes up when the floor is a.lead seconds away)
    if (a.pop && st.up === null && st.vy < -1 && (y - a.r) / -st.vy <= a.lead) {
      window.dispatchEvent(new KeyboardEvent("keyup", { code: "KeyA", key: "a", bubbles: true }));
      st.up = y;
    }
    if (now - t0 < 1800) requestAnimationFrame(tick);
    else st.done = true;
  };
  requestAnimationFrame(tick);
}"""


def room_throw(P: Page, pg: Any, w: int, h: int, name: str) -> dict[str, Any]:
    """One throw of the Hand at the floor. ``name``: none (no key), held (the A key down to the
    end) or pop (the A key up just before the floor)."""
    pg.click("#btn-reset")
    time.sleep(2.0)
    x, y = 0.5 * w, 0.62 * h
    pg.mouse.move(x, y)
    pg.mouse.down()
    P.move(x, y, x, 0.22 * h, 30)
    time.sleep(0.8)
    if name != "none":
        pg.keyboard.down("KeyA")
        time.sleep(0.6)
    pg.evaluate(ROOM_Y_JS, {"pop": name == "pop", "lead": POP_LEAD_S, "r": 0.30})
    P.move(x, 0.22 * h, x, 0.34 * h, 10)
    pg.mouse.up()
    if name == "pop":
        for n in range(7):
            P.shot(f"room_kick_{n:02d}")
    pg.wait_for_function("() => window.__roomY && window.__roomY.done", timeout=8000)
    if name != "none":
        pg.keyboard.up("KeyA")
    r = pg.evaluate("() => window.__roomY")
    ys = r["ys"]
    i_low = min(range(len(ys)), key=lambda i: ys[i][1])
    v_in = min(((b[1] - a[1]) / max(1e-3, (b[0] - a[0]) / 1000.0) for a, b in zip(ys, ys[3:i_low + 1])), default=0.0)
    return {"low_m": round(ys[i_low][1], 2), "peak_after_m": round(max(v[1] for v in ys[i_low:]), 2), "released_at_m": r.get("up"),
            "start_m": round(ys[0][1], 2), "speed_down_mps": round(-v_in, 1)}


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
                        th = res["facts"]["room"]["throws"]
                        chk["room_pop_goes_higher_than_a_plain_bounce"] = {
                            "ok": th["pop"]["peak_after_m"] > th["none"]["peak_after_m"] + 0.15 and th["pop"]["peak_after_m"] > th["held"]["peak_after_m"] + 0.15,
                            "throws": th}
                        continue
                    enter(P, pg, base, 240.0)
                    if play in POP_PLAYS:
                        ckey, code, pull, ang, steps = POP_PLAYS[play]
                        course(P, pg, ckey, {"sling": 1, "cannon": 0, "glide": 0, **rf.LONG_COURSES[ckey]["tests"]["kit"], "open": 6}, ckey)
                        P.shot(f"{ckey}_start")
                        f = flight(P, pg, ckey, pull, ang, code, None, True, steps)
                        res["facts"][ckey] = f
                        chk[f"{ckey}_clears"] = {"ok": f["result"] == "clear", "result": f["result"], "hurt": f["hurt"], "rule": f["rule"]}
                        continue
                    if play == "F":
                        f = far_flight(P, pg, "far_new", FAR_NEW_KIT, FAR_NEW_LAUNCH, False)
                        res["facts"]["far_new"] = f
                        chk["far_first_flight_with_no_key_ends_whole"] = {"ok": f["result"] not in ("ko", "pop", None) and not f["hurt"], **f}
                        again(P, pg)
                        f = far_flight(P, pg, "far_pop", FAR_WEAK_KIT, FAR_POP_LAUNCH, True)
                        res["facts"]["far_pop"] = f
                        chk["far_pops"] = {"ok": f["pops"] >= 2, **f}
                        continue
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
