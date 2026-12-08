#!/usr/bin/env python3
"""Proof 2 of docs/RANGE.md section 9: the Range page, readability and comfort, automated.

The script starts the server, opens the page in headless Chromium at each size, and plays the
Range as a new player would (a fresh save: $0):

  stage 1: a real mouse drag that is too soft, Again (the ghost), two real drags that point
           forward (flat, and up), the clear launch, a buy
  stage 2: the clear launch, a buy        stage 3: the Cannon (key 2), the clear launch, buys
  then each tier that is left is set with the test hook `range_kit` (no money), and Again
  a too hard launch (a knock-out), Again (the red ghost); a lob far over stage 2's top;
  the clear of stage 6

Checks (each one PASS or FAIL in the report):
  errors      0 console errors and 0 page errors in the whole session
  frames      the page's frame rate in flight, and the stand-in's snapshot rate (60 a second)
  boop_size   Boop 0.9 of his play-view height or more in flight, at the camera's scale (his
              standing height times the screen's pixels per metre at his place) over the view's
              zoom (a stage opens at its start zoom: wider than the play view; the smallest
              size in px is reported), and his centre on the screen,
              under the top bar and the strip, in every flight sample; the smallest box of his surface in flight is reported
              too (he curls up)
  no_text     no visible text over the play space (below the top bar and the Range strip)
              while Boop stands at the launcher, in the intro and in flight
  camera      the field of view never changes (no zoom), no roll, the camera's distance never
              changes within a launch (from the aim to the card: each stage opens at its own
              start zoom, so two stages' distances differ), no pan while Boop stands at the launcher or in the intro's still frame,
              no shake in the follow (no two turns of direction on one axis in 0.4 s with a
              move of 2 cm or more between them; speeds under 0.05 m/s do not count), and the
              follow's acceleration stays under FOLLOW.accelMax (600 m/s^2)
  seat        Boop sits in the launcher before each launch: after his hop his drawn centre is at
              the seat of the current aim (the pouch, or the cannon's trough), where the server
              starts the launch
  buys_show   each buy shows at the next launch: gear on Boop, a launcher's tier marks
  ghost       the ghost of the last pull shows on a retry, in the colour of the last result
  drags       each real mouse drag (from Boop: back as a sling, or pointed forward) sends the
              angle and the pull that the drag means (client/src/range_logic.js aimFromDrag), with
              Boop seated at the release, the aim's arrow shown along that angle, and Boop goes
              forward (he lands past the launcher)
  debris      each barrier break throws debris (18 to 24 chunks a break, seen live in flight)
  frame       the grin check: the controls sit on the solid top band, the launcher and Boop under
              it, the Spring Cannon's breech inside the left edge, Boop 0.95 to 1.16 of his
              standing height at the play view's scale over the view's zoom (75 px at 1080p, 50 px
              at 720p with the 10 m view, at zoom 1), at a stage's open its first goal in the view
              under the band (the start zoom), and the run card never over Boop

The headless browser renders with SwiftShader on the CPU: its frame rate is not the frame rate
on a GPU. The report says so. Run on a quiet machine.

Usage:
    python tests/e2e/range_page_proof.py [--sizes 1280x720,1920x1080] [--port 8791]
        [--out tests/e2e/out/range_proof2] [--json PATH]
Exit code 0 when every check passes, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server import range_levels as rl  # noqa: E402

BOOP_M = 0.39  # Boop's standing height (m)
# His size as a share of his standing height at the play view's scale (boop_px_at). With the 6.8 m
# view these were 66 px in flight and 70 to 85 px standing at 720p. The owner asked for a wider view
# (2026-12-07: "camera needs zooming out"): 10 m, so the same shares are 45 px and 48 to 58 px at
# 720p, and 67 px and 71 to 87 px at 1080p
MIN_BOOP_FRAC = 0.9  # in flight, at the camera's scale
BOOP_STAND_FRAC = (0.95, 1.16)  # standing at the launcher (the grin check)


def boop_px_at(w_px: float) -> float:
    """Boop's standing height in CSS px at the play view's scale in a window ``w_px`` wide (the play
    view has a fixed width: client/src/range_logic.js stageFrames)."""
    return float(w_px) * BOOP_M / float(rl.VIEW_M[0])


# The leftmost thing behind the launcher: Boop standing at -0.80 m before his hop (0.15 m round); the
# cannon's breech with its recoil ends about 0.87 m back
BREECH_BACK_M = -rl.STAND_X_M + 0.15
START_SEEN_M = 4.0  # a stage opens with this much of its first goal in view (client/src/range_logic.js START.seenM)
SHAKE_WINDOW_S = 0.4  # as tests/e2e/test_range_logic.mjs: two turns in this time
SAMPLE_GAP_S = 0.5  # s: a longer pause between samples is a pause of the sampling (a cut can hide in it)
SHAKE_MIN_MPS = 0.05  # a slower drift is no turn
SHAKE_AMP_M = 0.02  # and the view moves this much between the two turns
ACCEL_MAX = 600.0  # FOLLOW.accelMax (client/src/range_logic.js)
SEAT_TOL_M = 0.06  # the sling's bob is 0.02 m
FPS_TARGET = 60.0

# Visible text nodes over the play space: below the top bar and the Range strip.
TEXT_CHECK_JS = r"""
() => {
  const W = innerWidth, H = innerHeight;
  const tops = [document.querySelector("header.hud-top"), document.querySelector(".rg-strip"), document.querySelector(".rg-band")]
    .filter((e) => e && e.getClientRects().length)
    .map((e) => e.getBoundingClientRect().bottom);
  const top = tops.length ? Math.max(...tops) : 0;
  const hidden = (el) => {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) return true;
      if (e.hidden) return true;
    }
    return false;
  };
  const out = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const t = walker.currentNode;
    const text = t.textContent.trim();
    if (!text) continue;
    const el = t.parentElement;
    if (!el || el.closest("script,style,noscript,title")) continue;
    if (hidden(el)) continue;
    const r = document.createRange();
    r.selectNodeContents(t);
    for (const b of r.getClientRects()) {
      if (b.width < 1 || b.height < 1) continue;
      if (b.bottom > top + 1 && b.top < H && b.right > 0 && b.left < W) {
        out.push({ text: text.slice(0, 40), id: el.id || "", cls: String(el.className || ""), rect: [b.left, b.top, b.right, b.bottom].map(Math.round) });
        break;
      }
    }
  }
  // The phase in the same read: the run card shows only in the tally, where it is allowed
  return { top, out, phase: window.__squishyRange.getState().phase };
}
"""

# Boop's centre on the screen, the canvas size, and the bottom of the top bar and the strip.
IN_VIEW_JS = r"""
() => {
  const tops = [document.querySelector("header.hud-top"), document.querySelector(".rg-strip"), document.querySelector(".rg-band")]
    .filter((e) => e && e.getClientRects().length)
    .map((e) => e.getBoundingClientRect().bottom);
  return [window.__squishyRange.screenPoints().boop, innerWidth, innerHeight, tops.length ? Math.max(...tops) : 0];
}
"""

# The page's frame intervals over ``ms`` milliseconds (requestAnimationFrame).
FRAMES_JS = r"""
(ms) => new Promise((done) => {
  const t = [];
  const t0 = performance.now();
  const step = (now) => {
    t.push(now);
    if (now - t0 < ms) requestAnimationFrame(step);
    else done(t);
  };
  requestAnimationFrame(step);
})
"""


class Proof:
    def __init__(self, page: Any, out: Path, tag: str) -> None:
        self.pg = page
        self.out = out
        self.tag = tag
        self.view_w = 1280  # the window's width (run_size sets it)
        self.notes: list[str] = []
        self.text_hits: list[dict[str, Any]] = []
        self.text_checks = 0
        self.samples: list[dict[str, Any]] = []
        self.flight_scale_px: list[float] = []
        self.flight_zoom: list[float] = []  # the view's zoom at each flight sample (its width over the play view's)
        self.flight_box_px: list[float] = []
        self.out_of_view: list[dict[str, Any]] = []
        self.in_view_checks = 0
        self.fps_flight: list[float] = []
        self.fps_room: list[float] = []
        self.snap_rates: list[float] = []
        self.buys: list[dict[str, Any]] = []
        self.shops: list[dict[str, Any]] = []  # each shop visit from the run card
        self.ghosts: list[dict[str, Any]] = []
        self.shots: list[str] = []
        self.debris_rows: list[dict[str, Any]] = []
        self.frame_rows: list[dict[str, Any]] = []
        self.seat_rows: list[dict[str, Any]] = []
        self.drag_rows: list[dict[str, Any]] = []

    # ---- page helpers ---------------------------------------------------------------
    def add_samples(self, batch: list[dict[str, Any]]) -> None:
        """One sampled stretch (the intro, or one launch from the aim to the card): its samples
        carry its number, so the camera check holds the distance within it (camera_check)."""
        n = 1 + max((int(x.get("batch", 0)) for x in self.samples), default=0)
        for x in batch:
            x["batch"] = n
        self.samples.extend(batch)

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def cmd(self, c: dict[str, Any]) -> None:
        self.pg.evaluate("(c) => window.__squishy.sendCommand(c)", c)

    def shot(self, name: str) -> None:
        p = self.out / f"{self.tag}_{name}.png"
        self.pg.screenshot(path=str(p))
        self.shots.append(p.name)

    def wait(self, pred: Any, timeout: float, what: str) -> dict[str, Any]:
        t0 = time.monotonic()
        while True:
            s = self.st()
            if pred(s):
                return s
            if time.monotonic() - t0 > timeout:
                raise TimeoutError(f"{self.tag}: timed out waiting for {what} (phase {s.get('phase')})")
            time.sleep(0.05)

    def text_check(self, where: str) -> None:
        r = self.pg.evaluate(TEXT_CHECK_JS)
        if r["phase"] == "tally":
            return  # the run ended between two reads: the card is the tally's own
        self.text_checks += 1
        for hit in r["out"]:
            self.text_hits.append({"where": where, **hit})

    def snap_rate(self, seconds: float) -> float:
        m0 = self.pg.evaluate("() => window.__squishy.getMetrics().snapshotsReceived")
        t0 = time.monotonic()
        time.sleep(seconds)
        m1 = self.pg.evaluate("() => window.__squishy.getMetrics().snapshotsReceived")
        return (m1 - m0) / (time.monotonic() - t0)

    def fps(self, ms: float) -> float:
        t = self.pg.evaluate(FRAMES_JS, ms)
        if len(t) < 2:
            return 0.0
        return (len(t) - 1) / ((t[-1] - t[0]) / 1000.0)

    def at_launcher(self, where: str, opened: bool = False) -> dict[str, Any]:
        """Wait until Boop stands at the launcher with the intro done; the text check there.
        ``opened``: a stage has just opened (its start view: frame_at_launcher)."""
        s = self.wait(lambda s: s["phase"] == "room", 20, "the launcher")
        if s["intro"] != "done":
            self.pg.keyboard.press("Shift")  # a key skips the intro
            s = self.wait(lambda s: s["intro"] == "done", 5, "the intro's end")
        time.sleep(0.5)
        self.text_check(where)
        s = self.st()
        self.frame_at_launcher(where, s, opened)
        self.seat_check(where)
        return self.st()

    def seat_check(self, where: str) -> None:
        """Boop's hop ends in the launcher: his drawn centre sits at the seat of the current aim."""
        try:
            s = self.wait(lambda s: (s.get("seat") or {}).get("mode") == "seat", 6, "the seat")
        except Exception:  # noqa: BLE001
            s = self.st()
        seat = s.get("seat") or {}
        dc, want = seat.get("drawnCom"), seat.get("want")
        d = math.hypot(dc[0] - want[0], dc[1] - want[1]) if dc and want else float("inf")
        self.seat_rows.append({
            "where": where,
            "launcher": seat.get("launcher"),
            "mode": seat.get("mode"),
            "off_m": round(d, 4),
            "ok": seat.get("mode") == "seat" and d <= SEAT_TOL_M,
        })

    def frame_at_launcher(self, where: str, s: dict[str, Any], opened: bool = False) -> None:
        """The grin check's frame: band, launcher and Boop under it, the breech inside, his size at
        the view's zoom. ``opened``: the stage has just opened (no wheel since): the view is at the
        stage's start zoom, and its first goal shows under the band. A start capped short of the goal
        (range_logic START.capZoom, ``start.hidden``): the goal is past the right edge, and the goal
        sign, the right edge tab (it pulsed once) and the top bar's map show the way to it."""
        pts = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
        W, H = self.pg.evaluate("() => [innerWidth, innerHeight]")
        band = float(s.get("band") or 0)
        fr = (s.get("plan") or {}).get("frame") or s["frame"]
        pxm = W / float(fr["w"])
        zoom = float((s.get("plan") or {}).get("zoom") or 1.0)
        lx = float(pts["launcher"]["x"])
        row = {
            "where": where,
            "band_px": round(band),
            "zoom": round(zoom, 3),
            "launcher": [round(lx), round(float(pts["launcher"]["y"]))],
            "breech_x_px": round(lx - BREECH_BACK_M * pxm),
            "boop_y_px": round(float(pts["boop"]["y"])),
            "standing_px": round(float(s.get("boopScalePx") or 0), 1),
        }
        ok = band > 0 and row["breech_x_px"] >= 0 and row["boop_y_px"] > band and float(pts["launcher"]["y"]) > band
        lo, hi = (f * boop_px_at(W) / zoom for f in BOOP_STAND_FRAC)
        row["standing_band_px"] = [round(lo, 1), round(hi, 1)]
        ok = ok and lo <= row["standing_px"] <= hi
        start = s.get("start") or {}
        g = start.get("goal")
        if opened and g:
            # The first goal's box in the view under the band (in px: its edges from the page's)
            x0, x1 = fr["cx"] - 0.5 * fr["w"], fr["cx"] + 0.5 * fr["w"]
            y0, y1 = fr["cy"] - 0.5 * fr["h"], fr["cy"] + 0.5 * fr["h"] - float(fr.get("topM") or 0)
            pm = W / float(fr["w"])
            # Its first START_SEEN_M (a long goal: its near part)
            gap = {
                "left": (g["x0"] - x0) * pm,
                "right": (x1 - min(g["x1"], g["x0"] + START_SEEN_M)) * pm,
                "bottom": (g["y0"] - y0) * pm,
                "top": (y1 - min(g["y1"], g["y0"] + START_SEEN_M)) * pm,
            }
            row["start_zoom"] = round(float(start.get("zoom") or 0), 3)
            row["goal_gap_px"] = {k: round(v) for k, v in gap.items()}
            ok = ok and abs(zoom - float(start.get("zoom") or 0)) < 1e-6
            if start.get("hidden"):
                tabs = s.get("tabs") or {}
                way = {
                    "fit": round(float(start.get("fit") or 0), 3),
                    "goal_past_right": gap["right"] < 0,
                    "sign": bool(s.get("goalSign")),
                    "tab_right": bool(tabs.get("right")),
                    "pulses": int(tabs.get("pulses") or 0),
                    "map": bool(self.pg.evaluate("() => { const m = document.querySelector('.rg-map-wrap'); return !!m && !m.hidden && m.getBoundingClientRect().width > 0; }")),
                }
                row["way_to_goal"] = way
                ok = ok and way["goal_past_right"] and way["sign"] and way["tab_right"] and way["pulses"] >= 1 and way["map"]
            else:
                ok = ok and min(gap.values()) >= 0
        elif opened:
            row["goal_gap_px"] = None  # a stage with no goal (the play room's): nothing to show
        row["ok"] = ok
        self.frame_rows.append(row)

    def fly(self, where: str, pull: float | None = None, angle: float | None = None, drag: str | None = None) -> dict[str, Any]:
        """One launch (the test hook, or a real mouse drag), the follow until the card shows.

        ``drag``: "back" (against the aim, as a sling) or "point" (along it), from Boop, of
        ``pull`` times the page's full drag (screenPoints dragPx; the pouch travels with it)."""
        self.pg.evaluate("() => window.__squishyRange.startSampling()")
        row = None
        if drag is not None:
            pts = self.pg.evaluate("() => window.__squishyRange.screenPoints()")
            x, y = pts["boop"]["x"], pts["boop"]["y"]
            full = float(pts.get("dragPx") or pts["fullPx"])
            sg = -1.0 if drag == "back" else 1.0
            dx = sg * pull * full * math.cos(math.radians(angle))
            dy = -sg * pull * full * math.sin(math.radians(angle))
            self.pg.mouse.move(x, y)
            self.pg.mouse.down()
            for k in range(1, 9):
                self.pg.mouse.move(x + dx * k / 8, y + dy * k / 8)
                time.sleep(0.02)
            s_aim = self.st()
            aim = s_aim["aim"]
            if not aim:
                self.notes.append(f"{where}: no aim showed during the drag")
            arrow = s_aim.get("aimArrow") or {}
            pts = arrow.get("pts") or []
            want = (s_aim.get("seat") or {}).get("want") or [0.0, 0.0]
            dot_dir = None
            if len(pts) >= 6:
                q = pts[5]  # 0.55 m along the arrow from the seat: its shaft runs along the aim
                dot_dir = math.degrees(math.atan2(q[1] - want[1], q[0] - want[0]))
            row = {"where": where, "style": drag, "want_deg": angle, "want_pull": pull, "seat_mode": (s_aim.get("seat") or {}).get("mode"),
                   "dots": len(pts), "dot_dir": None if dot_dir is None else round(dot_dir, 1), "launch_x": round(float(want[0]), 2)}
            self.pg.mouse.up()
        else:
            self.pg.evaluate("([p, a]) => window.__squishyRange.launch(p, a)", [pull, angle])
        self.wait(lambda s: s["phase"] == "flight", 5, "the flight")
        t0 = time.monotonic()
        fps_done = False
        shots = 0
        b0 = int(self.st().get("breaks") or 0)
        debris_most = 0
        while True:
            s = self.st()
            debris_most = max(debris_most, int(s.get("debris") or 0))
            if s["phase"] == "flight":
                self.flight_scale_px.append(s["boopScalePx"])
                self.flight_zoom.append(float((s.get("plan") or {}).get("zoom") or 1.0))
                self.flight_box_px.append(s["boopPx"])
                b = self.pg.evaluate(IN_VIEW_JS)
                self.in_view_checks += 1
                if not (0 <= b[0]["x"] <= b[1] and b[3] <= b[0]["y"] <= b[2]):
                    self.out_of_view.append({"where": where, "x": round(b[0]["x"]), "y": round(b[0]["y"])})
                self.text_check(f"{where} flight")
                if shots < 2 and time.monotonic() - t0 > 0.3 + 0.6 * shots:
                    self.shot(f"{where}_flight{shots}")
                    shots += 1
                if not fps_done:
                    self.fps_flight.append(self.fps(700))
                    fps_done = True
            if s["phase"] == "tally" and s["card"]:
                break
            if time.monotonic() - t0 > 60:  # a slow CPU renderer under load runs the stand-in slower than real time
                raise TimeoutError(f"{self.tag}: {where}: the run did not end")
            time.sleep(0.08)
        flown = self.pg.evaluate("() => window.__squishyRange.stopSampling()")
        self.add_samples(flown)
        time.sleep(0.3)
        self.shot(f"{where}_card")
        s = self.st()
        if row is not None:
            lr = (s.get("lastRun") or {}).get("launch") or {}
            row["sent_deg"] = lr.get("angle_deg")
            row["sent_pull"] = lr.get("pull")
            xs = [float(c["com"][0]) for c in flown if c.get("phase") == "flight" and c.get("com")]
            row["x_max"] = round(max(xs), 2) if xs else None
            ok = row["sent_deg"] is not None and abs(float(row["sent_deg"]) - angle) <= 1.0
            ok = ok and row["sent_pull"] is not None and abs(float(row["sent_pull"]) - pull) <= 0.04
            ok = ok and row["seat_mode"] == "seat" and row["dots"] >= 6
            # The arrow starts along the aim (a slow pull sags a little: within 12 deg at 0.55 m)
            ok = ok and row["dot_dir"] is not None and abs(row["dot_dir"] - angle) <= 12.0
            ok = ok and row["x_max"] is not None and row["x_max"] > row["launch_x"] + 1.0
            row["ok"] = ok
            self.drag_rows.append(row)
        broke = int(s.get("breaks") or 0) - b0
        if broke > 0:
            ok = debris_most >= 18
            self.debris_rows.append({"where": where, "breaks": broke, "debris_live_most": debris_most, "ok": ok})
        # The card never covers Boop
        cr = s.get("cardRect")
        if cr:
            bp = self.pg.evaluate("() => window.__squishyRange.screenPoints().boop")
            over = cr["left"] - 10 <= bp["x"] <= cr["right"] + 10 and cr["top"] - 10 <= bp["y"] <= cr["bottom"] + 10
            self.frame_rows.append({"where": f"{where} card", "card": [round(cr["left"]), round(cr["right"])], "boop": [round(bp["x"]), round(bp["y"])], "ok": not over})
        return s

    def again(self, where: str, expect_ghost: str) -> None:
        self.pg.click("#btn-range-again")
        s = self.at_launcher(f"{where} retry")
        g = s.get("ghost") or {}
        ok = bool(g.get("visible")) and g.get("kind") == expect_ghost
        self.ghosts.append({"where": where, "expect": expect_ghost, "visible": bool(g.get("visible")), "kind": g.get("kind"), "ok": ok})
        self.shot(f"{where}_retry_ghost")

    def buy_from_card(self, where: str) -> list[str]:
        """Open the shop from the run card's offer, and buy what the wallet pays for. Returns the
        bought keys.

        The card has no buy buttons (2026-12-08: one shop screen). The shop buys in the order of the
        wallet's next buys (the answer to the last run first, then the cheapest), as the card did:
        after each buy the order is read again, and the first one that the wallet pays for is bought
        (3 at most). Escape closes the shop; the card stays.
        """
        bought: list[str] = []
        s = self.st()
        offer = self.pg.locator("#btn-range-shop-offer")
        self.shops.append({"where": where, "card_buys": self.pg.locator("#range-card #btn-range-buy-0").count(), "offer": (s.get("card") or {}).get("offer", ""), "offer_shown": offer.count() > 0 and offer.is_visible()})
        if not (offer.count() and offer.is_visible()):
            self.notes.append(f"{where}: no shop offer on the card")
            return bought
        offer.click(timeout=3000)
        self.wait(lambda s: (s.get("shop") or {}).get("open"), 3, "the shop to open")
        for _ in range(3):
            m = (self.st().get("shop") or {}).get("model") or {}
            pick = next((o for o in m.get("offers") or [] if o.get("ok")), None)
            if pick is None:
                break
            b = self.pg.locator(f"#shop-buy-{pick['key']}")
            try:
                b.click(timeout=3000)
            except Exception:  # noqa: BLE001 - the shop drew again under the tap: read it again
                time.sleep(0.4)
                continue
            time.sleep(0.6)
            bought.append(pick["key"])
            self.notes.append(f"{where}: bought {pick['label']} in the shop")
        self.pg.keyboard.press("Escape")
        s = self.wait(lambda s: not (s.get("shop") or {}).get("open"), 3, "the shop to close")
        self.shops[-1].update({"bought": bought, "closed": not (s.get("shop") or {}).get("open"), "card_after": bool(s.get("card"))})
        return bought

    def check_kit_shows(self, where: str, want_gear: dict[str, int], want_launcher: dict[str, int], how: str) -> None:
        s = self.st()
        gear = s["gear"]
        shown = s["gearShown"]
        lt = s.get("launcherTier") or {}
        for k, lv in want_gear.items():
            ok = gear.get(k) == lv and bool(shown.get(k)) == (lv > 0)
            self.buys.append({"where": where, "how": how, "item": f"{k} {lv}", "kit": gear.get(k), "shown": shown.get(k), "ok": ok})
        for k, lv in want_launcher.items():
            ok = lt.get(k) == lv
            self.buys.append({"where": where, "how": how, "item": f"{k} {lv}", "kit": lt.get(k), "shown": lt.get(k), "ok": ok})


def run_size(pw: Any, base: str, size: tuple[int, int], out: Path) -> dict[str, Any]:
    w, h = size
    tag = f"{w}x{h}"
    errs: list[str] = []
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": w, "height": h})
    pg = ctx.new_page()
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.goto(base, wait_until="domcontentloaded")
    pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=30000)
    pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=10000)
    time.sleep(0.8)
    P = Proof(pg, out, tag)
    P.view_w = w
    renderer = pg.evaluate("() => window.__squishy.renderer")

    # The intro: still overview, cross-fade, still launcher view (sampled from the click)
    pg.evaluate("() => window.__squishyRange.startSampling()")
    pg.click("#btn-range")
    time.sleep(0.4)
    P.text_check("intro still")
    P.shot("s1_intro_still")
    time.sleep(1.4)
    intro_samples = pg.evaluate("() => window.__squishyRange.stopSampling()")
    P.add_samples(intro_samples)
    s = P.at_launcher("s1 launcher", opened=True)
    P.shot("s1_launcher")
    P.fps_room.append(P.fps(1500))
    P.snap_rates.append(P.snap_rate(2.0))
    standing_px = s["boopPx"]

    # Tab: the still overview, then back
    pg.keyboard.down("Tab")
    time.sleep(0.3)
    over = P.st()["overview"]
    P.shot("s1_tab_overview")
    pg.keyboard.up("Tab")
    time.sleep(0.3)
    if not over:
        P.notes.append("Tab did not show the overview")

    # Stage 1: a real drag that is too soft (pull 0.45, back and down as a sling: a 20 deg lob)
    kind = lambda r: "soft" if r == "weak" else ("hurt" if r in ("ko", "pop") else "clear")  # noqa: E731
    s = P.fly("s1_weak", 0.45, 20.0, drag="back")
    P.again("s1_weak", kind((s.get("lastRun") or {}).get("result")))
    # Two real drags that point where he should go: flat forward, and forward and up (the owner's
    # fault of 2026-12-07: a drag toward the target sent him straight up, a weak one came back)
    s = P.fly("s1_point_flat", 0.5, 0.0, drag="point")
    P.again("s1_point_flat", kind((s.get("lastRun") or {}).get("result")))
    s = P.fly("s1_point_up", 0.5, 40.0, drag="point")
    P.again("s1_point_up", kind((s.get("lastRun") or {}).get("result")))
    t = rl.LEVELS[0]["tests"]
    _l, pull, ang, _hold = t["clear"]
    s = P.fly("s1_clear", pull, ang)
    P.buy_from_card("s1 card")
    pg.click("#btn-range-next")
    P.at_launcher("s2 launcher", opened=True)
    P.check_kit_shows("s2 launcher", {"helmet": 1}, {}, "bought")
    P.shot("s2_launcher")

    # Stage 2
    t = rl.LEVELS[1]["tests"]
    _l, pull, ang, _hold = t["clear"]
    P.fly("s2_clear", pull, ang)
    b2 = P.buy_from_card("s2 card")
    pg.click("#btn-range-next")
    s = P.at_launcher("s3 launcher", opened=True)
    P.shot("s3_launcher")
    gear_now = dict(s["gear"])
    P.check_kit_shows("s3 launcher", {k: gear_now[k] for k in ("helmet", "kneepads", "chestpad")}, {}, "bought")
    if not any(gear_now[k] > 0 for k in ("kneepads", "chestpad")) and b2:
        P.notes.append("s3: a buy on the s2 card did not show")

    # Stage 3: the Cannon by key 2
    pg.keyboard.press("Digit2")
    time.sleep(0.4)
    if P.st()["launcher"] != "cannon":
        P.notes.append("s3: key 2 did not pick the Cannon")
    t = rl.LEVELS[2]["tests"]
    _l, pull, ang, _hold = t["clear"]
    s3 = P.fly("s3_clear", pull, ang, drag="back")  # the clear by a real drag on the Cannon
    if (s3.get("lastRun") or {}).get("result") != "clear":
        P.notes.append(f"s3: the clear launch gave {(s3.get('lastRun') or {}).get('result')}")
    P.buy_from_card("s3 card")
    pg.click("#btn-range-next")
    s = P.at_launcher("s4 launcher", opened=True)
    P.shot("s4_launcher")
    P.check_kit_shows("s4 launcher", {k: s["gear"][k] for k in ("helmet", "kneepads", "chestpad")}, {"sling": s["launcherTier"]["sling"], "cannon": s["launcherTier"]["cannon"]}, "bought")

    # The tiers that are left, in the order of the ten buys: set with the test hook (no money),
    # each one shown at the next launch. Kit levels: sling 0..2 (Sling 1..3), cannon 0..3 (none,
    # Cannon 1..3); the page's launcher tiers are 0..2 (cannon: its level - 1).
    kit = {
        "sling": s["launcherTier"]["sling"],
        "cannon": s["launcherTier"]["cannon"] + 1,
        **{k: s["gear"][k] for k in ("helmet", "kneepads", "chestpad")},
    }
    ladder = [("helmet", 1), ("kneepads", 1), ("sling", 1), ("chestpad", 1), ("cannon", 2),
              ("helmet", 2), ("kneepads", 2), ("sling", 2), ("chestpad", 2), ("cannon", 3)]
    for key, lv in ladder:
        if kit[key] >= lv:
            continue
        kit[key] = lv
        P.cmd({"cmd": "range_kit", **kit, "open": 6})
        time.sleep(0.3)
        P.cmd({"cmd": "range_again"})
        P.at_launcher(f"kit {key} {lv}")
        gear = {k: kit[k] for k in ("helmet", "kneepads", "chestpad")}
        P.check_kit_shows(f"kit {key} {lv}", gear, {"sling": kit["sling"], "cannon": kit["cannon"] - 1}, "test kit")
    P.shot("kit_all")

    # A too hard launch on stage 4 (no Chest Pad): a knock-out, then the red ghost on Again
    t = rl.LEVELS[3]["tests"]
    hl, hpull, hang, _hh, change = t["hard"]
    hard_kit = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, **t["kit"], **change}
    P.cmd({"cmd": "range_kit", **hard_kit, "open": 6})
    time.sleep(0.3)
    P.cmd({"cmd": "range_level", "level": 3, "launcher": hl})
    P.at_launcher("s4 hard launcher")
    s = P.fly("s4_hard", hpull, hang)
    res = (s.get("lastRun") or {}).get("result")
    P.again("s4_hard", "hurt" if res in ("ko", "pop") else ("soft" if res == "weak" else "clear"))
    if res not in ("ko", "pop"):
        P.notes.append(f"s4 hard launch gave {res}, not a knock-out or a pop")

    # Stage 2 too hard (Sling 3 at 82 deg, no helmet): a lob far over the rig's top
    t = rl.LEVELS[1]["tests"]
    hl, hpull, hang, _hh, change = t["hard"]
    P.cmd({"cmd": "range_kit", **{"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, **t["kit"], **change}, "open": 6})
    time.sleep(0.3)
    P.cmd({"cmd": "range_level", "level": 1, "launcher": hl})
    P.at_launcher("s2 hard launcher", opened=True)
    s = P.fly("s2_hard", hpull, hang)
    P.notes.append(f"s2 hard launch: {(s.get('lastRun') or {}).get('result')}")

    # Stage 6 with its test kit: the long follow over three barriers
    t = rl.LEVELS[5]["tests"]
    P.cmd({"cmd": "range_kit", **{"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, **t["kit"]}, "open": 6})
    time.sleep(0.3)
    cl, cpull, cang, _ch = t["clear"]
    P.cmd({"cmd": "range_level", "level": 5, "launcher": cl})
    P.at_launcher("s6 launcher", opened=True)
    P.shot("s6_launcher")
    s = P.fly("s6_clear", cpull, cang)
    P.notes.append(f"s6 clear launch: {(s.get('lastRun') or {}).get('result')}")

    ctx.close()
    browser.close()
    return judge(P, errs, renderer, standing_px)


def judge(P: Proof, errs: list[str], renderer: Any, standing_px: float) -> dict[str, Any]:
    checks: dict[str, dict[str, Any]] = {}
    checks["errors"] = {"ok": not errs, "count": len(errs), "first": errs[:5]}

    fps_f = min(P.fps_flight) if P.fps_flight else 0.0
    fps_r = min(P.fps_room) if P.fps_room else 0.0
    snap = min(P.snap_rates) if P.snap_rates else 0.0
    name = str((renderer or {}).get("renderer", ""))
    cpu = "SwiftShader" in name or "llvmpipe" in name
    page_ok = fps_f >= FPS_TARGET - 3
    snap_ok = snap >= FPS_TARGET - 3
    checks["frames"] = {
        # On a GPU both rates count. A CPU renderer takes the CPU from the stand-in too, so with
        # one both numbers are reported as "not valid" and do not fail the proof: the frame rate
        # on a GPU is tests/e2e/range_fps_mac.cjs (the Mac lab).
        "ok": (page_ok and snap_ok) or cpu,
        "stand_in_snapshots_per_s": round(snap, 1),
        "page_fps_flight_min": round(fps_f, 1),
        "page_fps_launcher": round(fps_r, 1),
        "valid": "no: CPU renderer (" + name[:60] + "); see range_fps_mac.cjs" if cpu else "yes",
    }

    sc = [x for x in P.flight_scale_px if x > 0]
    bx = [x for x in P.flight_box_px if x > 0]
    min_px = MIN_BOOP_FRAC * boop_px_at(P.view_w)
    # At the view's zoom: the floor over the zoom (a stage's start zoom is wider than the play view)
    short = [
        {"scale_px": round(x, 1), "zoom": round(z, 3), "floor_px": round(min_px / z, 1)}
        for x, z in zip(P.flight_scale_px, P.flight_zoom)
        if x > 0 and x < min_px / max(z, 1e-6)
    ]
    zs = sorted({round(z, 3) for z in P.flight_zoom})
    checks["boop_size"] = {
        "ok": bool(sc) and not short,
        "scale_px_floor_at_zoom_1": round(min_px, 1),
        "zooms": zs,
        "short": short[:5],
        "scale_px_min": round(min(sc), 1) if sc else None,
        "scale_px_max": round(max(sc), 1) if sc else None,
        "standing_box_px": round(standing_px, 1),
        "flight_box_px_min": round(min(bx), 1) if bx else None,
        "samples": len(sc),
        "in_view_checks": P.in_view_checks,
        "out_of_view": len(P.out_of_view),
        "first_out": P.out_of_view[:3],
    }
    checks["boop_size"]["ok"] = checks["boop_size"]["ok"] and not P.out_of_view and P.in_view_checks > 0

    checks["no_text"] = {"ok": not P.text_hits and P.text_checks > 0, "checks": P.text_checks, "hits": P.text_hits[:10]}

    checks["camera"] = camera_check(P.samples)

    checks["buys_show"] = {"ok": bool(P.buys) and all(b["ok"] for b in P.buys), "rows": P.buys}
    # The shop: the card offers it (no buy buttons on the card), it opens, it buys, Escape closes it, the card stays
    checks["shop"] = {"ok": bool(P.shops) and all(r["card_buys"] == 0 and r["offer_shown"] and r.get("closed") and r.get("card_after") for r in P.shops), "rows": P.shops}
    checks["ghost"] = {"ok": bool(P.ghosts) and all(g["ok"] for g in P.ghosts), "rows": P.ghosts}
    checks["debris"] = {"ok": bool(P.debris_rows) and all(r["ok"] for r in P.debris_rows), "rows": P.debris_rows}
    checks["frame"] = {"ok": bool(P.frame_rows) and all(r["ok"] for r in P.frame_rows), "rows": P.frame_rows}
    checks["seat"] = {"ok": bool(P.seat_rows) and all(r["ok"] for r in P.seat_rows), "rows": P.seat_rows}
    checks["drags"] = {"ok": len(P.drag_rows) >= 4 and all(r["ok"] for r in P.drag_rows), "count": len(P.drag_rows), "rows": P.drag_rows}
    ok = all(c["ok"] for c in checks.values())
    return {"ok": ok, "checks": checks, "notes": P.notes, "shots": P.shots, "renderer": renderer, "camera_samples": P.samples}


def camera_check(samples: list[dict[str, Any]]) -> dict[str, Any]:
    fovs = {round(s["fov"], 6) for s in samples}
    roll = max((abs(s["roll"]) for s in samples), default=0.0)
    # The play views (the launcher view and the follow): one distance in each sampled stretch (one
    # launch from the aim to the card): the release and the flight never zoom. A stage opens at its
    # own start zoom (range_logic startZoom), so two stages' distances differ. The overview (the
    # intro's still and Tab) is a still frame of its own.
    follow = [s for s in samples if not s["overview"] and s["intro"] == "done"]
    by: dict[int, list[float]] = {}
    for s in follow:
        by.setdefault(int(s.get("batch", 0)), []).append(s["z"])
    z_span = max((max(v) - min(v) for v in by.values()), default=0.0)
    distances = sorted({round(min(v), 2) for v in by.values()})
    # No pan: the camera stands still while Boop stands at the launcher, and in the intro's still
    pan = 0.0
    for a, b in zip(samples, samples[1:]):
        if a["phase"] == b["phase"] == "room" and a["intro"] == b["intro"] and a["intro"] in ("still", "done") and a["overview"] == b["overview"]:
            pan = max(pan, abs(b["x"] - a["x"]), abs(b["y"] - a["y"]))
    # No shake: two turns of direction on one axis within SHAKE_WINDOW_S in the follow. Only
    # samples of one unbroken follow count together: the cut back to the launcher between two runs
    # is a cut, not a turn.
    # A new launch right after a run's card (tally, then flight) or after a pause in the sampling
    # (SAMPLE_GAP_S with no sample: the proof set up the next run, and the view cut back to the
    # launcher) also starts a new follow, as a room sample between them does.
    runs: list[list[dict[str, Any]]] = [[]]
    for s in samples:
        if s["phase"] in ("flight", "tally") and not s["overview"]:
            prev = runs[-1][-1] if runs[-1] else None
            if prev and ((prev["phase"] == "tally" and s["phase"] == "flight") or s["t"] - prev["t"] > SAMPLE_GAP_S):
                runs.append([])
            runs[-1].append(s)
        elif runs[-1]:
            runs.append([])
    shakes = 0
    worst = None
    for axis in ("x", "y"):
        for fl in runs:
            # A turn: the view's speed on the axis changes sign (speeds under SHAKE_MIN_MPS do not
            # count); a shake: two turns within SHAKE_WINDOW_S with a move of SHAKE_AMP_M between them
            # The move between turns is measured between the turning points (the place where the
            # view's speed changed sign: the start of the step that turned)
            sign = 0
            last: tuple[float, float] | None = None
            for a, b in zip(fl, fl[1:]):
                dt = b["t"] - a["t"]
                if dt <= 0:
                    continue
                v = (b[axis] - a[axis]) / dt
                if abs(v) < SHAKE_MIN_MPS:
                    continue
                sg = 1 if v > 0 else -1
                if sign and sg != sign:
                    if last and b["t"] - last[0] < SHAKE_WINDOW_S and abs(a[axis] - last[1]) >= SHAKE_AMP_M:
                        shakes += 1
                        worst = worst or {"axis": axis, "t0": round(last[0], 3), "t1": round(b["t"], 3)}
                    last = (b["t"], a[axis])
                sign = sg
    acc = max((math.hypot(s.get("ax", 0.0), s.get("ay", 0.0)) for fl in runs for s in fl), default=0.0)
    ok = len(fovs) == 1 and roll < 1e-6 and z_span < 1e-6 and pan < 1e-6 and shakes == 0 and acc <= ACCEL_MAX + 1e-3
    return {
        "ok": ok,
        "fov": sorted(fovs),
        "roll_max": roll,
        "distance_span_m": z_span,
        "distances_m": distances,
        "pan_max_m": pan,
        "shakes": shakes,
        "first_shake": worst,
        "accel_max": round(acc, 1),
        "samples": len(samples),
    }


def wait_healthy(base: str, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            with urllib.request.urlopen(base + "healthz", timeout=1) as r:
                if r.status == 200:
                    return
        except Exception:
            if time.monotonic() > deadline:
                raise RuntimeError("the server did not start") from None
            time.sleep(0.2)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", default="1280x720,1920x1080")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--out", default=str(E2E_DIR / "out" / "range_proof2"))
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sizes = [tuple(int(v) for v in s.split("x")) for s in args.sizes.split(",") if s]

    from playwright.sync_api import sync_playwright

    report: dict[str, Any] = {"sizes": {}}
    with sync_playwright() as pw:
        for size in sizes:
            tag = f"{size[0]}x{size[1]}"
            # A fresh server for each size: the Range's state lives in the server
            log = open(out / f"server_{tag}.log", "w", encoding="utf-8")
            proc = subprocess.Popen(
                [sys.executable, "-m", "server", "--port", str(args.port), "--no-pid-file", "--no-cmdlog"],
                cwd=str(REPO_ROOT),
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                base = f"http://127.0.0.1:{args.port}/"
                wait_healthy(base)
                report["sizes"][tag] = run_size(pw, base, size, out)
            except Exception as exc:  # a step that cannot finish is a failure, not a crash
                report["sizes"][tag] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()
                log.close()

    ok = all(r.get("ok") for r in report["sizes"].values())
    report["ok"] = ok
    for tag, r in report["sizes"].items():
        print(f"== {tag}: {'PASS' if r.get('ok') else 'FAIL'}")
        if "error" in r:
            print("   error:", r["error"])
            continue
        for name, c in r["checks"].items():
            extra = {k: v for k, v in c.items() if k not in ("ok", "rows", "hits", "first")}
            print(f"   {name:10s} {'PASS' if c['ok'] else 'FAIL'} {json.dumps(extra)}")
            for row in c.get("rows", []) or []:
                if not row.get("ok"):
                    print("      not ok:", row)
            for row in c.get("hits", []) or []:
                print("      text:", row)
            for row in c.get("first", []) or []:
                print("      error:", row)
        for n in r["notes"]:
            print("   note:", n)
    print("PROOF 2:", "ok" if ok else "FAILED")
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
