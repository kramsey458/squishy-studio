"""The Far Field as a player sees it on the real GPU (docs/RANGE.md "The Far Field").

    python tests/e2e/range_far_shots.py [--size 1920x1080] [--plays ABC] [--out DIR] [--json FILE]

Three plays on Gummy, each on its own fresh server, each entering the Range by its button:

  A. The Sky Rail: the launcher with its rail (``far_start``), the ride (``far_rail``), the wind
     over the field (``far_gale``), each landmark that comes into view (``far_mark_<kind>``), each
     ground band near the ground (``far_band_<kind>``), a catch (``far_catch``), the end
     (``far_end_card``) and the Band Crew's row on the Goals page (``far_goals_crew``). A rule in
     the page holds Space and S by key events, as a player.
  B. No rail, a low flight: the bands and the first stretch catcher from near (``low_band_<kind>``,
     ``low_catch``), and the TENSE key.
  C. A lost limb in the wide view: the Sky Rail, a flat aim, no wings. The arms tear at a touchdown
     at about 820 m (``tear_moment``, ``tear_after_03``, ``tear_after_08``, ``tear_after_16``,
     ``tear_end_card``).

Checks: a flight past 1 km, the origin of the solver's frame moved and Boop stayed on the page in
each sample, the view grew with his speed and came back at rest, the bar and the card tell one
distance, the TENSE key reaches the server, and the page logs no error. Exit code 0 when every
check passes. For a real GPU with no window (the Mac lab), run it with the Playwright stand-in
(tests/tools_mac/pwbridge) first on PYTHONPATH.
"""

from __future__ import annotations

import argparse
import math
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from range_pan_shots import Page  # noqa: E402
from server import range_far as rfar  # noqa: E402
from range_shop_shots import Server, dump, enter  # noqa: E402

MAT = 1  # Gummy
MARK_AT_M = {kind: float(d) for d, kind in rfar.LANDMARKS}
KIT = {"sling": 3, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2, "open": 6}

# The player's rule in the page (tests/server/measure_far.py "sailor"): spread on the way down, in an
# updraft and in the wind over the field; TENSE when low and falling. It sends real key events.
DRIVE_JS = """() => {
  const R = window.__squishyRange;
  const st = { stop: false, space: false, tense: false, prev: null, vx: 20, vy: 10, t0: performance.now(), keys: 0 };
  window.__farDrive = st;
  // (to the page's body, as a real key: the Range's own handler takes it first)
  const key = (type, code) => { st.keys += 1; document.body.dispatchEvent(new KeyboardEvent(type, { code, key: code === "Space" ? " " : "s", bubbles: true })); };
  const tick = (now) => {
    const s = R.getState();
    if (st.stop || s.phase !== "flight") {
      if (st.space) key("keyup", "Space");
      if (st.tense) key("keyup", "KeyS");
      st.space = st.tense = false;
      if (s.phase !== "flight") return;
    } else {
      const d = Number(s.distM) || 0;
      const h = Math.max(0, (Number(s.com && s.com[1]) || 0) - (Number(s.rigY) || 0));
      // (a speed from two states 30 ms or more apart: a display of 144 Hz or more gives frames of 7 ms)
      const dt = st.prev ? (now - st.prev.t) / 1000 : 0;
      if (st.prev && dt >= 0.03 && dt <= 0.3) {
        st.vx = 0.5 * st.vx + 0.5 * (d - st.prev.d) / dt;
        st.vy = 0.5 * st.vy + 0.5 * (h - st.prev.h) / dt;
      }
      if (!st.prev || dt >= 0.03) st.prev = { t: now, d, h };
      const t = (now - st.t0) / 1000;
      const at = (s.far && s.far.at) || {};
      const up = (Number(at.flags) & 8) !== 0;
      const sup = (Number(at.flags) & 1) !== 0;
      let space = false;
      let tense = false;
      if (up || h > 55) space = !sup;
      else {
        const low = h < 2.2 + Math.max(0, -st.vy) * 0.22;
        tense = low && st.vy < 0.5 && d > 100;
        space = !tense && t > 1.0 && st.vy < 2.0 && !sup;
      }
      if (space !== st.space) key(space ? "keydown" : "keyup", "Space");
      if (tense !== st.tense) key(tense ? "keydown" : "keyup", "KeyS");
      st.space = space;
      st.tense = tense;
      st.last = { t, d, h, vy: st.vy, sup, up, space, tense };
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}"""


def field(P: Page, pg: Any, rail: int, kit: dict[str, int] | None = None) -> dict[str, Any]:
    """The Far Field from the Stages list, with the flight proofs' kit and a rail (the test hook range_kit)."""
    P.cmd({"cmd": "range_kit", **(kit or KIT), "rail": rail})
    P.wait(lambda s: "field" in (s.get("coursesOpen") or []), 10, "the Field open")
    pg.click("#btn-range-stages")
    pg.wait_for_function("() => !!document.getElementById('btn-range-course-field')", timeout=5000)
    pg.click("#btn-range-course-field")
    P.wait(lambda s: s.get("course") == "field" and s["phase"] == "room" and s.get("intro") in ("done", None, False, ""), 20, "the Field")
    P.cmd({"cmd": "range_level", "launcher": "cannon"})
    P.wait(lambda s: s.get("launcher") == "cannon", 10, "the cannon")
    time.sleep(1.5)
    return P.st()


def fly(P: Page, pg: Any, pull: float, ang: float, tag: str, secs: float, w: int, h: int, want_marks: bool) -> dict[str, Any]:
    """One flight with the page's rule. Returns its facts; takes a picture of each new thing."""
    P.pull(pull, ang)
    pg.mouse.up()
    P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
    pg.evaluate(DRIVE_JS)
    f: dict[str, Any] = {"max_d": 0.0, "max_h": 0.0, "k_max": 1.0, "x0_max": 0.0, "y0_max": 0.0, "off_page": 0, "samples": 0,
                         "stretch_max": 1.0, "bands": [], "marks": [], "caught": 0, "shots": [], "rail_seen": False}
    seen: set[str] = set()

    def shot(name: str) -> None:
        if name in seen:
            return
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
        f["max_d"] = max(f["max_d"], d)
        f["max_h"] = max(f["max_h"], hgt)
        f["k_max"] = max(f["k_max"], float((far.get("cam") or {}).get("k") or 1))
        f["x0_max"] = max(f["x0_max"], float(at.get("x0") or 0))
        f["y0_max"] = max(f["y0_max"], float(at.get("y0") or 0))
        f["stretch_max"] = max(f["stretch_max"], float(body.get("s") or 1))
        f["samples"] += 1
        sp = P.sp()
        b = sp.get("boop") or {}
        if not (0 <= float(b.get("x", -1)) <= w and 0 <= float(b.get("y", -1)) <= h):
            f["off_page"] += 1
        rail = float(at.get("rail") if at.get("rail") is not None else -1)
        if 0.25 < rail < 0.9:
            f["rail_seen"] = True
            shot(f"{tag}_rail")
        if rail < 0 and hgt > 140:
            shot(f"{tag}_gale")
        band = str(at.get("band") or "")
        if band and band not in f["bands"] and d > 120:
            f["bands"].append(band)
        if band in ("pond", "meadow", "ice", "hills") and hgt < 9 and rail < 0:
            shot(f"{tag}_band_{band}")
        if float(at.get("catch") if at.get("catch") is not None else -1) >= 0:
            shot(f"{tag}_catch")
        if int(view.get("catchers") or 0) > 0 and rail < 0:
            shot(f"{tag}_catcher")
        if float(body.get("s") or 1) > 1.4 and rail < 0:
            shot(f"{tag}_stretch")
        f["big_max"] = max(float(f.get("big_max", 1.0)), float(body.get("g") or 1))
        f["caught"] = max(f["caught"], len(view.get("caught") or []))
        if want_marks:
            for kind in view.get("landmarks") or []:
                if kind not in f["marks"]:
                    f["marks"].append(kind)
                # (the picture when he is near it: a landmark stands far behind the lane)
                if d >= MARK_AT_M.get(kind, 0.0) - 70.0:
                    shot(f"{tag}_mark_{kind}")
        time.sleep(0.03)
    pg.evaluate("() => { if (window.__farDrive) window.__farDrive.stop = true; }")
    f["keys"] = int(pg.evaluate("() => (window.__farDrive ? window.__farDrive.keys : 0)"))
    f["drive_last"] = pg.evaluate("() => (window.__farDrive && window.__farDrive.last) || null")
    for k in ("max_d", "max_h", "k_max", "x0_max", "y0_max", "stretch_max"):
        f[k] = round(float(f[k]), 3)
    return f


def end_card(P: Page, pg: Any, tag: str, timeout: float) -> dict[str, Any]:
    s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), timeout, "the run's end")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 12:  # he comes to rest and the view comes back to him
        s = P.st()
        if float(((s.get("far") or {}).get("cam") or {}).get("k") or 1) < 1.03:
            break
        time.sleep(0.2)
    time.sleep(0.6)
    P.shot(f"{tag}_end_card")
    s = P.st()
    last = s.get("lastRun") or {}
    return {
        "result": last.get("result"),
        "distance_m": float((last.get("measures") or {}).get("distance_m") or 0),
        "bar": s.get("bar"),
        "card": (s.get("card") or {}).get("line") or "",
        "k_rest": round(float(((s.get("far") or {}).get("cam") or {}).get("k") or 1), 3),
        "pay_cents": int((last.get("pay") or {}).get("total_cents") or 0),
    }


def fmt_distance(m: float) -> str:
    """The page's own format (client/src/range_far.js fmtDistance)."""
    v = math.floor(max(0.0, m) + 0.5)  # whole metres, a half goes up (Math.round)
    if v < 1000:
        return f"{v} m"
    c = math.floor(v / 10 + 0.5)
    if c < 1000:
        return f"{c // 100}.{c % 100:02d} km"
    d = math.floor(v / 100 + 0.5)
    return f"{d // 10}.{d % 10} km" if d < 1000 else f"{math.floor(v / 1000 + 0.5):,} km"


def play_a(pw: Any, base: str, w: int, h: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"A page error: {e}"))
    pg.on("console", lambda m: errs.append(f"A {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, MAT)
        s = field(P, pg, 3)
        P.shot("far_start")
        v = (s.get("far") or {}).get("view") or {}
        chk["rail_at_the_launcher"] = {"ok": bool(v.get("rail")) and bool(v.get("on")), "view": v}
        f = fly(P, pg, 0.85, 40.0, "far", 330.0, w, h, True)
        fx["sky_rail_flight"] = f
        chk["past_one_kilometre"] = {"ok": f["max_d"] > 1000.0, "max_d": f["max_d"]}
        chk["origin_moved_and_boop_on_page"] = {"ok": f["x0_max"] > 0 and f["off_page"] == 0 and f["samples"] > 50,
                                              "x0_max": f["x0_max"], "y0_max": f["y0_max"], "off_page": f["off_page"], "samples": f["samples"]}
        chk["view_grows_with_speed"] = {"ok": f["k_max"] > 2.0, "k_max": f["k_max"]}
        chk["speed_stretch"] = {"ok": f["stretch_max"] > 1.08, "stretch_max": f["stretch_max"]}
        chk["rail_ride_seen"] = {"ok": f["rail_seen"]}
        chk["stretch_catcher_met"] = {"ok": f["caught"] >= 1, "caught": f["caught"]}
        chk["his_picture_grows_in_the_wide_view"] = {"ok": f["big_max"] > 1.5, "big_max": round(f["big_max"], 3)}
        chk["landmarks_seen"] = {"ok": len(f["marks"]) >= 2, "marks": f["marks"]}
        e = end_card(P, pg, "far", 200.0)
        fx["sky_rail_end"] = e
        dist = fmt_distance(e["distance_m"])
        chk["one_truth"] = {"ok": (e["bar"] or {}).get("now") == dist and dist in e["card"], "bar": e["bar"], "card": e["card"], "distance": dist}
        chk["view_back_at_rest"] = {"ok": e["k_rest"] < 1.05, "k": e["k_rest"]}
        chk["pay_by_distance"] = {"ok": e["pay_cents"] > 0, "pay_cents": e["pay_cents"]}
        # The Band Crew: the odometer's line on the card, and the crew's row on the Goals page
        crew_line = pg.evaluate("() => { const c = document.getElementById('range-card-crew'); return c && !c.hidden ? c.textContent : ''; }")
        pg.click("#btn-range-goals")
        pg.wait_for_function("() => !document.getElementById('range-goals').hidden", timeout=5000)
        time.sleep(0.5)
        row = pg.evaluate("""() => {
          const r = document.querySelector('#range-goals .rg-ladder.crew');
          if (!r) return null;
          r.scrollIntoView({ block: 'end' });
          return { odo: r.querySelector('.best') ? r.querySelector('.best').textContent : '', steps: r.querySelectorAll('.rg-medal').length, bar: r.querySelector('.rg-ladder-bar').textContent };
        }""")
        time.sleep(0.3)
        P.shot("far_goals_crew")
        chk["band_crew_on_the_card_and_the_goals_page"] = {
            "ok": "Odometer" in crew_line and bool(row) and row["steps"] == len(rfar.CREW_AT_KM) and "Band Crew" in row["bar"],
            "card": crew_line, "row": row,
        }
    except Exception:
        dump(P, "A")
        raise
    finally:
        b.close()


def play_b(pw: Any, base: str, w: int, h: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"B page error: {e}"))
    pg.on("console", lambda m: errs.append(f"B {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, MAT)
        field(P, pg, 0)
        P.shot("low_start")
        # The TENSE key: S held in the flight reaches the server, and the chip lights
        P.pull(0.85, 28.0)
        pg.mouse.up()
        P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
        time.sleep(0.5)
        pg.keyboard.down("KeyS")
        time.sleep(0.35)
        s = P.st()
        chip = pg.evaluate("() => { const m = document.getElementById('range-far-moves'); return { shown: !!m && !m.hidden, on: !!m && m.children[1].classList.contains('on') }; }")
        tense_srv = float(((s.get("far") or {}).get("at") or {}).get("tense") or 0)
        P.shot("low_tense")
        pg.keyboard.up("KeyS")
        time.sleep(0.3)
        off = bool(((P.st().get("far") or {}).get("tense")))
        chk["tense_key"] = {"ok": bool(chip["shown"] and chip["on"]) and tense_srv > 0.2 and not off, "chip": chip, "server": round(tense_srv, 3)}
        pg.keyboard.press("KeyR")
        P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 15, "Again")
        time.sleep(1.0)
        flights = []
        bands: set[str] = set()
        for ang in (28.0, 22.0, 34.0):
            f = fly(P, pg, 0.85, ang, "low", 120.0, w, h, False)
            flights.append(f)
            bands.update(f["bands"])
            e = end_card(P, pg, f"low_{int(ang)}", 60.0)
            f["end"] = e
            if len(bands & {"pond", "meadow", "ice"}) >= 3:
                break
            pg.keyboard.press("KeyR")
            P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 15, "Again")
            time.sleep(1.0)
        fx["low_flights"] = flights
        chk["three_bands_met"] = {"ok": len(bands & {"pond", "meadow", "ice", "hills"}) >= 3, "bands": sorted(bands)}
    except Exception:
        dump(P, "B")
        raise
    finally:
        b.close()


def play_c(pw: Any, base: str, w: int, h: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    """A lost limb in the wide view: the Sky Rail with a flat aim and no wings.

    He comes down on the ice at about 820 m at 60 m/s, and the arms tear (measured with this kit on
    the server). The pictures show the stumps, the strands and the lost limbs at the size and the
    stretch of his body: at the tear, and 0.3 s, 0.8 s and 1.6 s after it.
    """
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    pg.on("pageerror", lambda e: errs.append(f"C page error: {e}"))
    pg.on("console", lambda m: errs.append(f"C {m.text}") if m.type == "error" else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, MAT)
        field(P, pg, 3, {**KIT, "glide": 0})
        P.pull(0.85, 12.0)
        pg.mouse.up()
        P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
        f: dict[str, Any] = {"shots": [], "k_max": 1.0, "k_at_tear": None, "big_at_tear": None, "s_at_tear": None, "max_d": 0.0, "hurt_at_m": None}
        hurt_t = None
        t0 = time.monotonic()
        while time.monotonic() - t0 < 60.0:
            s = P.st()
            if s["phase"] != "flight":
                break
            far = s.get("far") or {}
            body = far.get("body") or {}
            d = float(s.get("distM") or 0)
            k = float((far.get("cam") or {}).get("k") or 1)
            f["k_max"] = max(f["k_max"], k)
            f["max_d"] = max(f["max_d"], d)
            now = time.monotonic()
            if s.get("runHurt") and hurt_t is None:
                hurt_t = now
                f["hurt_at_m"] = round(d, 1)
                f["k_at_tear"] = round(k, 3)
                f["big_at_tear"] = round(float(body.get("g") or 1), 3)
                f["s_at_tear"] = round(float(body.get("s") or 1), 3)
            if hurt_t is not None:
                for name, after in (("tear_moment", 0.0), ("tear_after_03", 0.3), ("tear_after_08", 0.8), ("tear_after_16", 1.6)):
                    if now - hurt_t >= after and name not in f["shots"]:
                        P.shot(name)
                        f["shots"].append(name)
                        break
            time.sleep(0.01)
        fx["tear_flight"] = f
        e = end_card(P, pg, "tear", 60.0)
        fx["tear_end"] = e
        chk["a_limb_tore_far_out"] = {"ok": e["result"] in ("pop", "ko") and (f["hurt_at_m"] or 0.0) > 300.0, "result": e["result"], "hurt_at_m": f["hurt_at_m"]}
        chk["tear_in_the_wide_view"] = {"ok": (f["k_at_tear"] or 1.0) > 1.3 and (f["big_at_tear"] or 1.0) > 1.1, "k": f["k_at_tear"], "big": f["big_at_tear"], "stretch": f["s_at_tear"]}
        chk["tear_pictures"] = {"ok": len(f["shots"]) >= 3, "shots": f["shots"]}
    except Exception:
        dump(P, "C")
        raise
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--plays", default="AB", help="which plays to run (A, B, C)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_far")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": "gummy", "shots": {}, "checks": {}, "facts": {}}
    errs: list[str] = []
    for name, play in (("A", play_a), ("B", play_b), ("C", play_c)):
        if name not in args.plays:
            continue
        srv = Server()
        try:
            with sync_playwright() as pw:
                play(pw, srv.base, w, h, args.out, res, errs)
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
    print("FAR SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
