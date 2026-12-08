"""The long courses' framing, as a player sees it on the real GPU (docs/RANGE.md section 8, "Long courses").

    python tests/e2e/range_long_shots.py [--size 1920x1080] [--material 2] [--out DIR] [--json FILE]

Three plays, each on its own fresh server, each entering the Range by its button (the Room entry):

  A. Stage 1's start (``s1_start``: Boop's size there is the reference). The Brick Viaduct's start
     (``viaduct_start``), a full pull (``viaduct_full_pull``), a run with the fan held
     (``viaduct_mid_flight`` at speed, ``viaduct_fan_glide``) and its end (``viaduct_rest_card``).
     Then runs with no armour and no wings into the course until one is hurt (``hurt_rest_card``:
     the view settled on the limp Boop, the card beside him).
  B. On Gummy: the Open Field's start (``field_start``) and runs with a swoop rule (run in the page,
     FIELD_TRIES) until one passes 500 m (``field_500m``); at the end the bar and the card tell one
     distance (``field_end_card``).
  C. Stage 5: its start (``s5_start``) and the same at stage 1's zoom by the wheel (``s5_closer``),
     for the question whether the short stages gain from the closer start too.

The player's zoom is never changed in A and B: the start zoom is the page's. Exit code 0 when every
check passes and the page logs no error. For a real GPU with no window (the Mac lab), run it with the
Playwright stand-in (tests/tools_mac/pwbridge) first on PYTHONPATH.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from range_pan_shots import MATERIALS, Page  # noqa: E402
from range_shop_shots import Server, dump, enter, visible  # noqa: E402

# The fly proof's Viaduct shot (tests/e2e/range_fly_proof_mac.cjs PARAMS): the fan held from 34 m
VIA_PULL = 0.80
VIA_ANG = 24.0
VIA_REL_D = 82.0
FIELD_ANG = 26.0
FIELD_MAT = 1  # Gummy: the server proof's material for its Field chain
# The hurt runs: full power, no armour, no wings, at these angles until one is hurt
HURT_ANGLES = (24.0, 18.0, 30.0, 12.0)
# The Field's tries until one passes 500 m: (rule, pull). "fly": the fly proof's swoop rule
# (range_fly_proof_mac.cjs, 0.82); "server": the server proof's (range_flight_proof.py field_skill,
# 0.85: 730 m there, on Gummy). The same inputs give the same flight: the rules take turns.
FIELD_TRIES = (("fly", 0.82), ("server", 0.85), ("fly", 0.80), ("server", 0.82))

# The swoop rule in the page: each frame it reads Boop's place and holds Space by key events (y under
# 0.75 m stands for his touch of the ground)
DRIVE_JS = """(rule) => {
  const R = window.__squishyRange;
  const srv = rule === "server";
  const st = { stop: false, holding: false, prev: null, vx: 20, vy: 10, t0: performance.now() };
  window.__longDrive = st;
  const send = (type) => window.dispatchEvent(new KeyboardEvent(type, { code: "Space", key: " ", bubbles: true }));
  const hold = (t, d, y, vx, vy) => {
    if (y < 0.75 || (srv && t < 0.35) || (!srv && d < 12)) return false;
    if (d < 30) return srv ? t >= 1.4 : d >= 22;
    const sec = Math.max(0, Math.floor((d - 40) / 80));
    const loc = d - (40 + sec * 80);
    const odd = sec % 2 === 1;
    const fanX = odd ? 2 : 0;
    const targets = srv ? (odd ? [25.5, 49.0, 66.0] : [25.0, 47.5, 65.0]) : odd ? [26.5, 49.0, 66.0] : [25.0, 48.5, 65.0];
    const [w0, w1] = srv ? [-1, 7] : [-1.5, 4.5];
    if ((Math.abs(loc - fanX) <= 10 || loc >= 66) && y < 23) return true;
    if (y > 14 && vx < 16 && vy < 2) return false;
    for (const tx of targets) if (tx - loc >= w0 && tx - loc <= w1 && y < 6.5 && vy < 1.5) return false;
    return !(vy > 3.5);
  };
  const tick = (now) => {
    const s = R.getState();
    if (st.stop || s.phase !== "flight") {
      if (st.holding) send("keyup");
      st.holding = false;
      if (s.phase !== "flight") return;
    } else {
      const d = Number(s.distM) || 0;
      const y = Number(s.com && s.com[1]) || 0;
      if (st.prev) {
        const dt = (now - st.prev.t) / 1000;
        if (dt >= 0.012 && dt <= 0.18) {
          st.vx = 0.65 * st.vx + 0.35 * (d - st.prev.d) / dt;
          st.vy = 0.65 * st.vy + 0.35 * (y - st.prev.y) / dt;
        }
      }
      st.prev = { t: now, d, y };
      const want = hold((now - st.t0) / 1000, d, y, st.vx, st.vy);
      if (want !== st.holding) send(want ? "keydown" : "keyup");
      st.holding = want;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


def on_page(p: dict[str, Any], w: int, h: int) -> bool:
    return 0 <= float(p["x"]) <= w and 0 <= float(p["y"]) <= h


def course(P: Page, key: str) -> dict[str, Any]:
    """A long course by its button (the Stages list for the Viaduct, the top bar for the Field)."""
    if key == "field":
        P.pg.click("#btn-range-field")
    else:
        P.pg.click("#btn-range-stages")
        P.pg.wait_for_function(f"() => !!document.getElementById('btn-range-course-{key}')", timeout=5000)
        P.pg.click(f"#btn-range-course-{key}")
    s = P.wait(lambda s: s.get("course") == key and s["phase"] == "room" and s.get("intro") in ("done", None, False, ""), 20, key)
    time.sleep(1.2)
    return P.st()


def start_facts(s: dict[str, Any], sp: dict[str, Any]) -> dict[str, Any]:
    fr = s.get("frame") or {}
    return {
        "w_m": round(float(fr.get("w", 0)), 3),
        "zoom": round(float((s.get("plan") or {}).get("zoom") or 0), 4),
        "boop_px": round(float(s.get("boopScalePx") or 0), 1),
        "boop_at": [round(float(sp["boop"]["x"])), round(float(sp["boop"]["y"]))],
        "long": bool((s.get("frames") or {}).get("long")),
    }


CARD_SHOWN_JS = "() => { const c = document.getElementById('range-card'); return !!c && !c.hidden && !c.classList.contains('rg-wait'); }"


def wait_rest_card(P: Page, timeout: float = 25.0) -> dict[str, Any]:
    """The run's end: the tally, the card, and (a long course) the view's settle done."""
    P.wait(lambda s: s["phase"] == "tally" and s.get("lastRun"), timeout, "the run's end")
    P.wait(lambda s: bool(s.get("card")), 20, "the card")
    # A hurt Boop: the card waits (class rg-wait, range_look/hurt.js) until he lies still, then fades in
    P.pg.wait_for_function(CARD_SHOWN_JS, timeout=20000)
    time.sleep(0.8)
    s = P.st()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 6 and (s.get("frames") or {}).get("long") and not (s.get("settle") or {}).get("done"):
        time.sleep(0.1)
        s = P.st()
    time.sleep(0.4)
    return P.st()


def rest_check(P: Page, s: dict[str, Any], w: int, h: int) -> dict[str, Any]:
    """Boop at rest in the middle of the width, on the page, clear of the card."""
    sp = P.sp()
    bx, by = float(sp["boop"]["x"]), float(sp["boop"]["y"])
    cr = s.get("cardRect") or {}
    under = bool(cr) and cr["left"] - 20 <= bx <= cr["right"] + 20 and cr["top"] - 20 <= by <= cr["bottom"] + 20
    return {
        "ok": 0.4 * w <= bx <= 0.6 * w and 0.15 * h <= by <= 0.85 * h and not under and bool(s.get("card")) and bool(P.pg.evaluate(CARD_SHOWN_JS)),
        "boop_at": [round(bx), round(by)],
        "x_frac": round(bx / w, 3),
        "y_frac_from_top": round(by / h, 3),
        "under_card": under,
        "boop_px": round(float(s.get("boopScalePx") or 0), 1),
        "result": (s.get("lastRun") or {}).get("result"),
        "card": (s.get("card") or {}).get("line"),
    }


def play_a(pw: Any, base: str, w: int, h: int, mat: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"A page error: {e}"))
    pg.on("console", lambda m: errs.append(f"A {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, mat)
        fx["renderer"] = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        s1 = P.st()
        P.shot("s1_start")
        ref = start_facts(s1, P.sp())
        fx["s1_start"] = ref
        # The Viaduct's start: Boop at least as large as on stage 1 (before: a 98 m wide view)
        s = course(P, "viaduct")
        P.shot("viaduct_start")
        vs = start_facts(s, P.sp())
        fx["viaduct_start"] = vs
        chk["viaduct_start"] = {"ok": vs["long"] and vs["w_m"] <= ref["w_m"] + 1e-3 and vs["boop_px"] >= 0.97 * ref["boop_px"] and on_page({"x": vs["boop_at"][0], "y": vs["boop_at"][1]}, w, h),
                                "w_m": vs["w_m"], "s1_w_m": ref["w_m"], "boop_px": vs["boop_px"], "s1_boop_px": ref["boop_px"]}
        # A full pull: the drag ends in the page and Boop keeps his place
        pu = P.pull(1.0, VIA_ANG)
        time.sleep(0.3)
        a = P.st().get("aim") or {}
        P.shot("viaduct_full_pull")
        P.let_go()
        end = {"x": pu["to_px"][0], "y": pu["to_px"][1]}
        chk["full_pull"] = {"ok": float(a.get("pull") or 0) >= 0.98 and on_page(end, w, h), "pull": a.get("pull"), "drag_end_px": pu["to_px"]}
        time.sleep(0.6)
        # A run with the fan held: mid flight at speed, the fan glide, the end with the card
        P.pull(VIA_PULL, VIA_ANG)
        pg.mouse.up()
        P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
        holding = False
        mid: dict[str, Any] | None = None
        fan = False
        t0 = time.monotonic()
        w0 = float(P.st()["frame"]["w"])
        widths: list[float] = []
        while time.monotonic() - t0 < 30:
            s = P.st()
            if s["phase"] != "flight":
                break
            d = float(s.get("distM") or 0)
            broke = int(s.get("breaks") or 0) > 0
            widths.append(float(s["frame"]["w"]))
            want = (34 <= d < VIA_REL_D and not broke) or broke
            if want != holding:
                (pg.keyboard.down if want else pg.keyboard.up)("Space")
                holding = want
            if mid is None and d >= 20:
                sp = P.sp()
                P.shot("viaduct_mid_flight")
                v = s.get("camVel") or [0, 0]
                mid = {"d": round(d, 1), "boop_at": [round(sp["boop"]["x"]), round(sp["boop"]["y"])], "x_frac": round(float(sp["boop"]["x"]) / w, 3),
                       "cam_vx": round(float(v[0]), 2), "boop_px": round(float(s.get("boopScalePx") or 0), 1)}
            if not fan and d >= 59 and holding:
                P.shot("viaduct_fan_glide")
                sp = P.sp()
                fx["fan_glide"] = {"d": round(d, 1), "boop_at": [round(sp["boop"]["x"]), round(sp["boop"]["y"])]}
                fan = True
            time.sleep(0.02)
        if holding:
            pg.keyboard.up("Space")
        fx["mid_flight"] = mid
        chk["mid_flight"] = {"ok": bool(mid) and 0.06 <= mid["x_frac"] <= 0.32 and mid["cam_vx"] > 5, "facts": mid}
        chk["no_zoom"] = {"ok": bool(widths) and max(abs(x - w0) for x in widths) < 1e-6, "w_m": round(w0, 3)}
        chk["fan_glide"] = {"ok": fan}
        s = wait_rest_card(P)
        P.shot("viaduct_rest_card")
        rc = rest_check(P, s, w, h)
        fx["viaduct_rest"] = rc
        chk["viaduct_rest"] = {"ok": rc["ok"], "x_frac": rc["x_frac"], "result": rc["result"]}
        # Hurt runs: no armour, no wings, full power, until one is hurt
        hurt: dict[str, Any] | None = None
        tries = []
        for ang in HURT_ANGLES:
            pg.keyboard.press("KeyR")
            P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 15, "Again")
            time.sleep(1.0)
            for sel in ("#btn-loadout-arm-0", "#btn-loadout-wing-0", "#btn-loadout-pow-3"):
                if visible(pg, sel):
                    pg.click(sel)
                    time.sleep(0.3)
            time.sleep(0.6)
            P.pull(1.0, ang)
            pg.mouse.up()
            P.wait(lambda s: s["phase"] in ("flight", "tally"), 10, "the launch")
            s = wait_rest_card(P, 30)
            r = (s.get("lastRun") or {}).get("result")
            tries.append([ang, r, round(float(((s.get("lastRun") or {}).get("measures") or {}).get("distance_m") or 0), 1)])
            if r in ("ko", "pop"):
                P.shot("hurt_rest_card")
                hurt = rest_check(P, s, w, h)
                break
        fx["hurt_tries"] = tries
        fx["hurt_rest"] = hurt
        chk["hurt_rest"] = {"ok": bool(hurt) and hurt["ok"], "facts": hurt}
    except Exception:
        dump(P, "A")
        raise
    finally:
        b.close()


def placed_far(P: Page, pg: Any) -> dict[str, Any] | None:
    """No try passed 500 m: a real run (the fly rule, 0.82) that the test hook ``test_place`` moves
    ahead to 470 m in its flight, with his speed. The frame then shows the camera, the course's window
    and the scenery at 500 m; ``placed`` in the facts says how he got there."""
    pg.keyboard.press("KeyR")
    P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 15, "Again")
    time.sleep(1.0)
    P.pull(0.82, FIELD_ANG)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
    pg.evaluate(DRIVE_JS, "fly")
    s0 = P.wait(lambda s: s["phase"] != "flight" or float(s.get("distM") or 0) >= 60, 30, "60 m")
    if s0["phase"] != "flight":
        return None
    t0 = time.monotonic()
    time.sleep(0.1)
    s1 = P.st()
    dt = max(1e-3, time.monotonic() - t0)
    vx = (float(s1["distM"]) - float(s0["distM"])) / dt
    vy = (float(s1["com"][1]) - float(s0["com"][1])) / dt
    rig_x = float(s1["com"][0]) - float(s1["distM"])
    P.cmd({"cmd": "test_place", "pos": [rig_x + 470.0, float(s1["com"][1]), 0.0], "vel": [vx, vy, 0.0], "rest": False})
    t1 = time.monotonic()
    while time.monotonic() - t1 < 20:
        s = P.st()
        if s["phase"] != "flight":
            return None
        d = float(s.get("distM") or 0)
        fr = s["frame"]
        inside = abs(float(fr["cx"]) - float(s["com"][0])) < 0.4 * float(fr["w"])
        if d >= 500 and inside and time.monotonic() - t1 > 2.0:
            P.shot("field_500m")
            sp = P.sp()
            pg.evaluate("() => { window.__longDrive.stop = true; }")
            return {"d": round(d, 1), "boop_at": [round(sp["boop"]["x"]), round(sp["boop"]["y"])], "w_m": round(float(fr["w"]), 3),
                    "bar": s.get("bar"), "boop_px": round(float(s.get("boopScalePx") or 0), 1), "placed": True,
                    "placed_from_m": round(float(s1["distM"]), 1), "speed_mps": [round(vx, 1), round(vy, 1)]}
        time.sleep(0.03)
    return None


def play_b(pw: Any, base: str, w: int, h: int, mat: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"B page error: {e}"))
    pg.on("console", lambda m: errs.append(f"B {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, FIELD_MAT)
        ref = start_facts(P.st(), P.sp())
        s = course(P, "field")
        P.shot("field_start")
        fs = start_facts(s, P.sp())
        fx["field_start"] = fs
        chk["field_start"] = {"ok": fs["long"] and fs["w_m"] <= ref["w_m"] + 1e-3 and fs["boop_px"] >= 0.97 * ref["boop_px"], "w_m": fs["w_m"], "boop_px": fs["boop_px"]}
        far: dict[str, Any] | None = None
        best_d = 0.0
        best0 = 0
        tries = []
        for attempt, (rule, pull) in enumerate(FIELD_TRIES):
            if attempt:
                pg.keyboard.press("KeyR")
                P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 15, "Again")
                time.sleep(1.0)
            best0 = round(float(P.st().get("fieldBestM") or 0))  # the best before this run
            P.pull(pull, FIELD_ANG)
            pg.mouse.up()
            P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
            # The hold rule runs in the page on each frame and sends Space as key events (the
            # player's own key); a hold decided here would come 30 to 50 ms late
            pg.evaluate(DRIVE_JS, rule)
            d_run = 0.0
            t0 = time.monotonic()
            while time.monotonic() - t0 < 100:
                s = P.st()
                if s["phase"] != "flight":
                    break
                d = float(s.get("distM") or 0)
                best_d = max(best_d, d)
                d_run = max(d_run, d)
                if far is None and d >= 515:
                    P.shot("field_500m")
                    sp = P.sp()
                    far = {"d": round(d, 1), "boop_at": [round(sp["boop"]["x"]), round(sp["boop"]["y"])], "w_m": round(float(s["frame"]["w"]), 3),
                           "bar": s.get("bar"), "boop_px": round(float(s.get("boopScalePx") or 0), 1)}
                    pg.evaluate("() => { window.__longDrive.stop = true; }")  # no more hold: he comes down and the run ends
                time.sleep(0.03)
            pg.evaluate("() => { if (window.__longDrive) window.__longDrive.stop = true; }")
            if far:
                tries.append([rule, pull, "500 m", round(d_run, 1)])
                break
            s = P.wait(lambda s: s["phase"] == "tally", 30, "the run's end")
            tries.append([rule, pull, (s.get("lastRun") or {}).get("result"), round(d_run, 1)])
        fx["field_tries"] = tries
        if far is None:
            far = placed_far(P, pg)
        fx["field_far"] = far
        fx["field_max_d"] = round(best_d, 1)
        chk["field_500m"] = {"ok": bool(far) and on_page({"x": far["boop_at"][0], "y": far["boop_at"][1]}, w, h) and abs(far["w_m"] - fs["w_m"]) < 1e-6,
                             "facts": far, "max_d": round(best_d, 1)}
        # The end: the bar and the card tell one distance; a hurt run sets no best
        s = wait_rest_card(P, 150)
        P.shot("field_end_card")
        last = s.get("lastRun") or {}
        dist = round(float((last.get("measures") or {}).get("distance_m") or 0))
        bar = s.get("bar") or {}
        hurt = last.get("result") in ("ko", "pop")
        best = round(float(s.get("fieldBestM") or 0))
        line = (s.get("card") or {}).get("line") or ""
        fx["field_end"] = {"result": last.get("result"), "distance_m": dist, "bar": bar, "card": line, "best_m": best, "best_before_m": best0}
        # One distance on the bar and the card; the best: unchanged by a hurt run, else the farthest
        best_ok = best == (best0 if hurt else max(best0, dist)) and bar.get("best") == f"Best {best} m"
        chk["field_one_truth"] = {"ok": bar.get("now") == f"{dist} m" and f"{dist} m" in line and best_ok,
                                  "bar": bar, "card": line, "distance_m": dist, "best_m": best, "hurt": hurt}
    except Exception:
        dump(P, "B")
        raise
    finally:
        b.close()


def play_c(pw: Any, base: str, w: int, h: int, mat: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"C page error: {e}"))
    pg.on("console", lambda m: errs.append(f"C {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    fx = res["facts"]
    try:
        enter(P, pg, base, mat)
        ref = start_facts(P.st(), P.sp())
        P.stage(4, "sling", {})
        s = P.st()
        P.shot("s5_start")
        now = start_facts(s, P.sp())
        # The wheel to stage 1's zoom (one notch, 100 px, is PLAN.wheelStep = 1.2), then Back to Boop
        steps = math.log(ref["zoom"] / max(1e-6, now["zoom"])) / math.log(1.2)
        sp = P.sp()
        pg.mouse.move(float(sp["boop"]["x"]), float(sp["boop"]["y"]) - 120)
        left = steps
        while abs(left) > 1e-6:
            k = max(-2.5, min(2.5, left))
            pg.mouse.wheel(0, 100 * k)
            left -= k
            time.sleep(0.25)
        time.sleep(0.6)
        pg.keyboard.press("Space")
        time.sleep(1.5)
        P.shot("s5_closer")
        closer = start_facts(P.st(), P.sp())
        fx["s5"] = {"start": now, "closer": closer, "s1": ref}
        res["checks"]["s5_shots"] = {"ok": closer["boop_px"] > now["boop_px"]}
    except Exception:
        dump(P, "C")
        raise
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--material", type=int, default=2)
    ap.add_argument("--plays", default="ABC", help="which plays to run (A, B, C)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_long")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": MATERIALS[args.material], "shots": {}, "checks": {}, "facts": {}}
    errs: list[str] = []
    for name, play in (("A", play_a), ("B", play_b), ("C", play_c)):
        if name not in args.plays:
            continue
        srv = Server()
        try:
            with sync_playwright() as pw:
                play(pw, srv.base, w, h, args.material, args.out, res, errs)
        except Exception as e:  # noqa: BLE001 - a failed play is a failed check, with its reason
            res["checks"][f"play_{name}"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        finally:
            srv.stop()
    res["checks"]["console"] = {"ok": not errs, "errors": errs[:10]}
    res["ok"] = all(c.get("ok") for c in res["checks"].values())
    text = json.dumps(res, indent=1)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print("LONG SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
