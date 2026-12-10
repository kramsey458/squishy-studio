"""Boop acts on the web preview, in real Chrome: the poses, their stages and the pictures.

    python scripts/build_preview.py --out DIR
    python tests/e2e/range_acts_shots.py --dist DIR [--size 1920x1080] [--plays NUKGLDPMHRF] [--out DIR] [--json FILE]

The script serves the built folder from a sub-path (as GitHub Pages does) and opens it in Chrome
with a window, on the computer's GPU. Each play is a new page with a fresh save, on Gummy. The
keys are real key events. No play lets a key go at a moment: a key goes down and stays down.

  N. A new save: no pose chip shows at the launcher, and the Shop's first shelf is the Spread.
  U. The Updraft. No key: no clear. Space from the launch: a clear. Space behind the fan: no clear.
  K. The Wall Kick. No key: no clear. The A key down in the pull: a clear.
  G. The Gong. No key: no clear. The S key down in the pull: a clear.
  L. The Float. No key: no clear. The D key down after the first wall: a clear.
  D. The Back Door, P. the High Pad: no key, then the A key down in the pull (a clear).
  M. The Rampart (an open stage). No key and no toy: no clear. A spring before the wall: a clear.
  H. The Long Hall (an open stage). No key and no toy: no clear. A fan, and Space from the launch
     until he is past the fan: a clear.
  R. The play room: the Hand lifts Boop, then the A key (the ball) and the S key (the brace). Then
     three throws of the Hand at the floor: no key, the A key held, the S key held. The ball must
     come back higher than the plain throw, and the brace must not.
  F. The Far Field. First a new player's kit and no key: the run must end whole. Then a weak kit
     and the ball at each touchdown (the A key down while he is low): the page must get two pops
     or more.

The launches are the picks of the measure (tests/server/range_pops_windows.json).

Pictures: each stage at the launcher, a row of pictures of the flight with the pose
(``<stage>_seq_NN``), the card of each run, and the room's poses. Exit code 0 when every check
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

PICKS = json.loads((REPO / "tests" / "server" / "range_pops_windows.json").read_text(encoding="utf-8"))["picks"]
_FAN = rf.UPDRAFT_FAN
# Each stage play: the course, the way of the measure whose pick it flies, the key of the pose, and
# when the key goes down ("pull": in the pull; a number: when his centre is this far from the
# launcher, in metres; 0.0 is the start of the flight).
# The last two values: the toys of the build (the toy and its place, m), and how long the key stays
# down (s; None: to the end of the run). They are the events of the way in the proof
# (tests/server/range_pops_proof.py STAGES).
STAGE_PLAYS: dict[str, tuple[str, str, str, Any, tuple[tuple[str, float], ...], float | None]] = {
    "U": ("updraft", "spread from the pull", "Space", "pull", (), None),
    "K": ("wallkick", "ball off the foam", "KeyA", "pull", (), None),
    "G": ("gong", "brace into the gong", "KeyS", "pull", (), None),
    "L": ("float", "balloon after the wall", "KeyD", rf.FLOAT_DIVIDER_X_M, (), None),
    "D": ("backdoor", "ball off the foam", "KeyA", "pull", (), None),
    "P": ("highpad", "ball off the pad", "KeyA", "pull", (), None),
    "M": ("rampart", "spring", "", None, (("spring", 7.5),), None),
    "H": ("longhall", "fan and spread", "Space", 0.0, (("fan", 9.0),), 1.1),
}
UPDRAFT_LATE_X_M = _FAN["x"] + _FAN["radius"] + 0.5  # Space behind the fan: too late

# The Far Field's ball player (tests/server/measure_far.py, the policy popper), with real keys: the
# A key is down while he is low and falls. It counts the pops that the page gets (the flag of the
# Far Field's extension).
FAR_BALL_JS = """(a) => {
  const R = window.__squishyRange;
  const st = (window.__farBall = { stop: false, ball: false, prev: null, vy: 0, pops: 0, wasPop: false });
  const key = (type) => document.body.dispatchEvent(new KeyboardEvent(type, { code: "KeyA", key: "a", bubbles: true }));
  const tick = (now) => {
    const s = R.getState();
    if (st.stop || s.phase !== "flight") {
      if (st.ball) key("keyup");
      st.ball = false;
      if (s.phase !== "flight") return;
    } else {
      const h = Math.max(0, (Number(s.com && s.com[1]) || 0) - (Number(s.rigY) || 0));
      const dt = st.prev ? (now - st.prev.t) / 1000 : 0;
      if (st.prev && dt >= 0.03 && dt <= 0.3) st.vy = 0.5 * st.vy + 0.5 * (h - st.prev.h) / dt;
      if (!st.prev || dt >= 0.03) st.prev = { t: now, h };
      const flags = Number(((s.far && s.far.at) || {}).flags) || 0;
      const pop = (flags & 64) !== 0;
      if (pop && !st.wasPop) st.pops += 1;
      st.wasPop = pop;
      const ball = a.ball && h < 2.2 + Math.max(0, -st.vy) * 0.22 && st.vy < 0.5;
      if (ball !== st.ball) key(ball ? "keydown" : "keyup");
      st.ball = ball;
      st.flags = flags;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""
# The key of a pose in a flight, from the page's own frames: a picture of the run takes half a
# second in this script, and a key from the script comes late by that time. ``at``: his distance
# from the launcher at which the key goes down (m). ``hold``: seconds until it comes up (null: it
# stays down to the end of the run).
POSE_KEY_JS = """(a) => {
  const R = window.__squishyRange;
  const st = (window.__poseKey = { down: false, done: false, t0: 0, tDown: 0, downX: null, upX: null });
  const key = (type) => document.body.dispatchEvent(new KeyboardEvent(type, { code: a.code, key: a.key, bubbles: true }));
  const tick = (now) => {
    const s = R.getState();
    if (s.phase === "flight") {
      const x = (Number(s.com && s.com[0]) || 0) - (Number(s.rigX) || 0);
      if (!st.t0) st.t0 = now;
      if (!st.down && !st.done && x >= a.at && now - st.t0 >= 150) {
        key("keydown");
        st.down = true;
        st.tDown = now;
        st.downX = x;
      } else if (st.down && a.hold !== null && now - st.tDown >= a.hold * 1000) {
        key("keyup");
        st.down = false;
        st.done = true;
        st.upX = x;
      }
    } else if (st.t0) {
      if (st.down) key("keyup");
      return;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""
KEY_NAMES = {"Space": " ", "KeyA": "a", "KeyS": "s", "KeyD": "d"}
FAR_NEW_KIT = {"sling": 0, "cannon": 1, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, "open": 6}  # a new player (test_range_far.FREE_KIT)
FAR_WEAK_KIT = {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0, "glide": 0, "open": 6}  # (measure_far.KITS[0])
FAR_NEW_LAUNCH = (0.9, 28.0)  # a knock-out at 23 m before the lawn (tests/server/test_range_far.py)
FAR_BALL_LAUNCH = (0.7, 28.0)  # (tests/server/test_range_far.py: the chain of pops)


def course(P: Page, pg: Any, key: str, kit: dict[str, int], what: str) -> None:
    """A course from the Stages list (the test hook range_kit opens it and gives each pose)."""
    P.cmd({"cmd": "range_kit", **kit})
    P.wait(lambda s: key in (s.get("coursesOpen") or []), 10, f"{what} open")
    pg.click("#btn-range-stages")
    pg.wait_for_function(f"() => !!document.getElementById('btn-range-course-{key}')", timeout=5000)
    pg.click(f"#btn-range-course-{key}")
    P.wait(lambda s: s.get("course") == key and s["phase"] == "room" and s.get("intro") in ("done", None, False, ""), 20, what)
    time.sleep(1.5)


def chips(pg: Any) -> dict[str, Any]:
    return pg.evaluate(
        "() => { const m = document.getElementById('range-far-moves'); if (!m) return null;"
        " return { shown: !m.hidden, chips: [...m.children].filter((c) => !c.hidden).map((c) => [c.textContent.trim(), c.classList.contains('on')]) }; }"
    )


def flight(P: Page, pg: Any, tag: str, pull: float, ang: float, key: str, at: Any, shots: bool, hold_s: float | None = None) -> dict[str, Any]:
    """One run. ``key``: the key of the pose ("" for none). ``at``: "pull" (the key goes down in
    the pull, a real key) or the distance of his centre from the launcher at which it goes down
    (m, a key from the page's frames: POSE_KEY_JS). The key stays down to the end of the run, or
    for ``hold_s`` seconds."""
    P.pull(pull, ang)
    down = False
    timed = bool(key) and at != "pull"
    if key and at == "pull":
        pg.keyboard.down(key)
        down = True
        time.sleep(0.4)
    if timed:
        pg.evaluate(POSE_KEY_JS, {"code": key, "key": KEY_NAMES[key], "at": float(at), "hold": hold_s})
    f: dict[str, Any] = {"key": key, "at": at, "in_pull": {"acts": P.st().get("acts"), "chips": chips(pg)}}
    if shots:
        P.shot(f"{tag}_pull")
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    t0 = time.monotonic()
    n = 0
    path = []
    while time.monotonic() - t0 < 20.0:
        s = P.st()
        if s["phase"] != "flight":
            break
        x = float(s["com"][0]) - float(s["rigX"])
        path.append([round(time.monotonic() - t0, 2), round(x, 2), round(float(s["com"][1]) - float(s["rigY"]), 2)])
        if shots and n < 40 and time.monotonic() - t0 < 6.0:
            P.shot(f"{tag}_seq_{n:02d}")
            n += 1
        else:
            time.sleep(0.02)
    if down:
        pg.keyboard.up(key)
    if timed:
        k = pg.evaluate("() => window.__poseKey")
        f["down_x"] = None if k["downX"] is None else round(float(k["downX"]), 2)
        f["up_x"] = None if k["upX"] is None else round(float(k["upX"]), 2)
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 30, "the card")
    time.sleep(1.2)
    if shots:
        P.shot(f"{tag}_card")
    run = s.get("lastRun") or {}
    f["result"] = run.get("result")
    f["hurt"] = run.get("part") or ""
    f["card"] = (s.get("card") or {}).get("line")
    f["path"] = path[:: max(1, len(path) // 14)]
    f["far_x"] = max((p[1] for p in path), default=0.0)
    f["top_y"] = max((p[2] for p in path), default=0.0)
    return f


def far_flight(P: Page, pg: Any, tag: str, kit: dict[str, int], launch: tuple[float, float], ball: bool) -> dict[str, Any]:
    """One flight on the Far Field with the sling or the cannon of the kit, to its card."""
    course(P, pg, "field", kit, "the Field")
    launcher = "cannon" if kit.get("cannon") else "sling"
    P.cmd({"cmd": "range_level", "launcher": launcher})
    P.wait(lambda s: s.get("launcher") == launcher, 10, "the launcher")
    time.sleep(1.0)
    P.pull(*launch)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 15, "the launch")
    pg.evaluate(FAR_BALL_JS, {"ball": ball})
    t0 = time.monotonic()
    seen = 0
    n = 0
    far_d = 0.0
    while time.monotonic() - t0 < 90.0:
        s = P.st()
        if s["phase"] != "flight":
            break
        far_d = max(far_d, float(s.get("distM") or 0.0))
        r = pg.evaluate("() => window.__farBall")
        flags = int(r.get("flags") or 0)
        if ball and flags & 64 and seen < 3:
            P.shot(f"{tag}_pop_{seen}")
            seen += 1
        elif n < 14 and time.monotonic() - t0 > 0.45 * n:
            P.shot(f"{tag}_seq_{n:02d}")
            n += 1
        else:
            time.sleep(0.01)
    r = pg.evaluate("() => { const st = window.__farBall; st.stop = true; return st; }")
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 60, "the card")
    time.sleep(1.2)
    P.shot(f"{tag}_card")
    run = s.get("lastRun") or {}
    return {"result": run.get("result"), "hurt": run.get("part") or "", "card": (s.get("card") or {}).get("line"), "far_d": round(far_d, 1),
            "pops": int(r.get("pops") or 0)}


def again(P: Page, pg: Any) -> None:
    pg.keyboard.press("KeyR")
    P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 20, "the launcher again")
    time.sleep(1.0)


def room(P: Page, pg: Any, base: str, w: int, h: int, res: dict[str, Any]) -> None:
    """The play room: the Hand lifts Boop, the A key makes him a ball, the S key braces him."""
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
    P.shot("room_ball")
    pg.keyboard.up("KeyA")
    time.sleep(0.9)
    pg.keyboard.down("KeyS")
    time.sleep(0.9)
    P.shot("room_brace")
    pg.keyboard.up("KeyS")
    time.sleep(0.5)
    pg.mouse.up()
    res["facts"]["room"] = {"settings_open": pg.evaluate("() => { const e = document.getElementById('settings-panel'); return !!e && !e.hidden && getComputedStyle(e).display !== 'none'; }")}
    # The same throw at the floor three times: no key, the A key held, the S key held. The fact
    # is the most height of his centre after the floor.
    res["facts"]["room"]["throws"] = {name: room_throw(P, pg, w, h, name, key) for name, key in (("none", ""), ("ball", "KeyA"), ("brace", "KeyS"))}


ROOM_Y_JS = """() => {
  const st = (window.__roomY = { ys: [], low: 1e9 });
  const t0 = performance.now();
  const tick = (now) => {
    const y = Number(window.__squishy.com[1]) || 0;
    st.ys.push([Math.round(now - t0), y]);
    st.low = Math.min(st.low, y);
    if (now - t0 < 1800) requestAnimationFrame(tick);
    else st.done = true;
  };
  requestAnimationFrame(tick);
}"""


def room_throw(P: Page, pg: Any, w: int, h: int, name: str, key: str) -> dict[str, Any]:
    """One throw of the Hand at the floor. ``key``: the key that is down from before the throw to
    the end ("" for none)."""
    pg.click("#btn-reset")
    time.sleep(2.0)
    x, y = 0.5 * w, 0.62 * h
    pg.mouse.move(x, y)
    pg.mouse.down()
    P.move(x, y, x, 0.22 * h, 30)
    time.sleep(0.8)
    if key:
        pg.keyboard.down(key)
        time.sleep(0.6)
    pg.evaluate(ROOM_Y_JS)
    P.move(x, 0.22 * h, x, 0.34 * h, 10)
    pg.mouse.up()
    if name == "ball":
        for n in range(7):
            P.shot(f"room_bounce_{n:02d}")
    pg.wait_for_function("() => window.__roomY && window.__roomY.done", timeout=8000)
    if key:
        pg.keyboard.up(key)
    r = pg.evaluate("() => window.__roomY")
    ys = r["ys"]
    i_low = min(range(len(ys)), key=lambda i: ys[i][1])
    v_in = min(((b[1] - a[1]) / max(1e-3, (b[0] - a[0]) / 1000.0) for a, b in zip(ys, ys[3:i_low + 1])), default=0.0)
    return {"low_m": round(ys[i_low][1], 2), "peak_after_m": round(max(v[1] for v in ys[i_low:]), 2),
            "start_m": round(ys[0][1], 2), "speed_down_mps": round(-v_in, 1)}


def new_save(P: Page, pg: Any, res: dict[str, Any], chk: dict[str, Any]) -> None:
    """A new save at the launcher of stage 1: no pose chip, and the Shop's first shelf."""
    P.shot("new_start")
    c = chips(pg)
    shown = [x[0] for x in (c or {}).get("chips", [])] if (c or {}).get("shown") else []
    chk["a_new_save_shows_no_pose_chip"] = {"ok": shown == [], "chips": c}
    pg.click("#btn-range-shop")
    time.sleep(1.2)
    P.shot("new_shop")
    first = pg.evaluate(
        "() => { const w = document.getElementById('range-shop'); if (!w) return null;"
        " const t = w.innerText || ''; return { moves: t.indexOf('Moves'), launchers: t.indexOf('Launchers'), spread: t.indexOf('Spread'), later: t.indexOf('For sale when you clear') }; }"
    )
    res["facts"]["new_shop"] = first
    chk["the_shop_starts_with_the_moves_and_the_spread"] = {
        "ok": bool(first) and 0 <= first["moves"] < first["launchers"] and first["spread"] >= 0 and first["later"] >= 0, "text_at": first}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dist", type=Path, default=REPO / "dist" / "preview")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--plays", default="NUKGLR")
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
                        chk["room_ball_comes_back_higher_and_a_brace_does_not"] = {
                            "ok": th["ball"]["peak_after_m"] > th["none"]["peak_after_m"] + 0.15 and th["brace"]["peak_after_m"] <= th["none"]["peak_after_m"] + 0.05,
                            "throws": th}
                        continue
                    enter(P, pg, base, 240.0)
                    if play == "N":
                        new_save(P, pg, res, chk)
                        continue
                    if play in STAGE_PLAYS:
                        ckey, way, code, at, toys, hold_s = STAGE_PLAYS[play]
                        row = rf.LONG_COURSES[ckey]
                        pull, ang = PICKS[ckey][way][0]
                        course(P, pg, ckey, {"sling": 1, "cannon": 0, "glide": 0, **row["tests"]["kit"], **row.get("default_kit", {}), "open": 6}, ckey)
                        P.shot(f"{ckey}_start")
                        res["facts"][f"{ckey}_chips"] = chips(pg)
                        f = flight(P, pg, f"{ckey}_none", pull, ang, "", None, False)
                        res["facts"][f"{ckey}_none"] = f
                        chk[f"{ckey}_no_key_does_not_clear"] = {"ok": f["result"] not in ("clear", None), "result": f["result"]}
                        again(P, pg)
                        for toy, x in toys:  # the build of the way (the tray's own command)
                            P.cmd({"cmd": "toy_place", "toy": toy, "x": x})
                        if toys:
                            P.wait(lambda s: len((((s.get("toybox") or {}).get("build") or {}).get("pieces")) or []) == len(toys), 10, "the build")
                            time.sleep(1.0)
                            P.shot(f"{ckey}_build")
                        f = flight(P, pg, ckey, pull, ang, code, at, True, hold_s)
                        res["facts"][ckey] = f
                        chk[f"{ckey}_the_way_clears" if toys else f"{ckey}_the_pose_clears"] = {
                            "ok": f["result"] == "clear", "result": f["result"], "hurt": f["hurt"], "down_x": f.get("down_x"), "up_x": f.get("up_x")}
                        if ckey == "updraft":
                            again(P, pg)
                            f = flight(P, pg, "updraft_late", pull, ang, code, UPDRAFT_LATE_X_M, False)
                            res["facts"]["updraft_late"] = f
                            chk["updraft_space_behind_the_fan_does_not_clear"] = {"ok": f["result"] not in ("clear", None), "result": f["result"], "down_x": f.get("down_x")}
                        continue
                    if play == "F":
                        f = far_flight(P, pg, "far_new", FAR_NEW_KIT, FAR_NEW_LAUNCH, False)
                        res["facts"]["far_new"] = f
                        chk["far_first_flight_with_no_key_ends_whole"] = {"ok": f["result"] not in ("ko", "pop", None) and not f["hurt"], **f}
                        again(P, pg)
                        f = far_flight(P, pg, "far_ball", FAR_WEAK_KIT, FAR_BALL_LAUNCH, True)
                        res["facts"]["far_ball"] = f
                        chk["far_ball_pops"] = {"ok": f["pops"] >= 2, **f}
                        continue
                    chk[f"play_{play}"] = {"ok": False, "error": "no such play"}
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
