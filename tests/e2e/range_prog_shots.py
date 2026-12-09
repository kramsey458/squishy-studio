#!/usr/bin/env python3
"""Real-GPU pictures of the Range's progression at 1920x1080 (real Chrome, no software renderer).

Modes (``--mode``, one or more, comma separated):

``carry``: barriers keep their damage. On stage 1 (cardboard door) and stage 4 (brick wall) it
  launches the same weak launch again and again. After each try it saves the run's end
  (``carry_<stage>_tryN_end.png``) and the next start (``carry_<stage>_tryN_start.png``), and it
  records the barrier's damage from the page's state. It checks: each failed try adds a crack,
  the need goes down, the equal launch breaks the barrier in the end, and a clear makes it whole.

``econ``: the long courses in the economy. A new save: no long course in the Stages list, and
  the shop shows the Glide Suit locked with what opens it (``econ_new_bar.png``,
  ``econ_new_shop.png``). Then a save with stages 1 and 2 cleared and $400: the Open Field is in
  the Stages list and the wings are a buy (``econ_open_stages.png``, ``econ_open_shop.png``). A flight on the Field with the player's own
  kit ends on a card with its pay (``econ_field_card.png``), then one more with Paper Wings bought
  (``econ_field_wings_card.png``). It checks: the Field pays, the wallet grows by the card's pay,
  the wings act on the Field, and the courses are shut for a new save.

``shop``: the shop's shelves. Each item is one shelf: "Yours", "Next" with its price, and "Later"
  as a dark outline. A new save with no money (``shop_new.png``): no mark on the Shop control. A
  save in the middle with money (``shop_mid_bar.png``, ``shop_mid.png``, ``shop_mid_flight.png``):
  the Shop control has its mark, a buy from the shelf moves the item to "Yours"
  (``shop_mid_bought.png``), and an owned tier goes on again with its small button. A save with
  each top tier (``shop_top.png``): each shelf says "Top tier". It checks the shelf's places in
  the page against the server's kit. Each save has a server of its own (a server loads a save one
  time only): ``shop`` stands for ``shop_new,shop_mid,shop_top``.

``goals``: the goal ladders. A new save (``goals_new``): the Goals control has no mark, and the
  Goals page shows four ladders of four dark medals (``goals_new.png``). One launch on stage 1:
  the card shows each new medal of the run and one line for the nearest next medal
  (``goals_card.png``), the Goals control has its mark (``goals_card_bar.png``), R starts the
  next try at once, and the page marks the ladder with the new medal (``goals_after.png``). A
  save in the middle (``goals_mid``): the Stages list ends with the strip of the top medals
  (``goals_stages.png``), a press on it opens the Goals page (``goals_mid.png``), and Escape
  closes it. ``goals`` stands for ``goals_new,goals_mid``.

``payout``: the payout as motion. A clear of stage 1 on a new save (``payout_stage``): the motes
  leave the goal, the place of the hit and the landing place, larger for the larger share, and
  the pill ends on the wallet's money (``payout_stage.png``, in the middle of the motion). A key
  ends the motion at once, a click ends it at once, and R starts the next try in the same press.
  A flight on the Open Field with Paper Wings (``payout_field``): the distance pay leaves the
  landing place and the airtime pay leaves the top of the flight, from the edge of the page when
  the top is off the page (``payout_field.png``). ``payout`` stands for
  ``payout_stage,payout_field``.

``gauge``: the hurt zone on the launcher's gauge. Four kits, each with a small, a mid and a
  full pull (``gauge_<kit>_<pull>.png``, and ``..._crop.png``: the gauge and Boop at full size):
  the free Sling on stage 1 (``free``), the Heavy Coil with the Puffy Vest on stage 5 (``coil``),
  the Super Coil with the same vest (``super``: the kit of the play-through's fault), and the
  Super Coil with the Stunt Armor and the Spring Guards (``armor``). It checks: the page's zone
  is the server's zone at the aim's angle, the small pull is safe and the full pull is in the
  hurt zone, the fear on Boop's face grows with the danger, the Super Coil's zone is larger
  than the Heavy Coil's with the same vest, and the better body gear makes it smaller. After
  one launch with the Heavy Coil, the last shot's mark stands at the same speed
  on the Super Coil's scale (``gauge_super_mark.png``).

Each mode also checks: no console error, and no text over the play space.

Usage:
  python tests/e2e/range_prog_shots.py --mode carry,econ,shop,goals,payout,gauge [--out DIR]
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


def fly_spread(page: Any, pull: float, angle: float, timeout_ms: int = 400000) -> dict[str, Any]:
    """One launch with the spread held from 1.2 s to the end (a player who holds one key)."""
    page.evaluate("([p, a]) => window.__squishyRange.launch(p, a)", [pull, angle])
    time.sleep(1.2)
    page.keyboard.down("Space")
    try:
        page.wait_for_function("() => window.__squishyRange.getState().phase === 'tally'", timeout=timeout_ms, polling=80)
    finally:
        page.keyboard.up("Space")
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


def mode_econ(page: Any, out: Path, report: dict[str, Any]) -> None:
    vis = lambda sel: bool(page.evaluate("(q) => { const e = document.querySelector(q); return !!e && !e.hidden && e.offsetParent !== null; }", sel))
    rows: dict[str, Any] = {}
    # A new save: the Field is shut, the wings are locked in the shop
    st = state(page)
    assert st.get("coursesOpen") == [], st.get("coursesOpen")
    assert not vis("#btn-range-stages"), "a new save has one stage and no course: no Stages list"
    page.screenshot(path=str(out / "econ_new_bar.png"))
    page.click("#btn-range-shop")
    time.sleep(0.5)
    page.click("#shop-class-flight")  # the rail jumps to the class
    time.sleep(0.4)
    page.screenshot(path=str(out / "econ_new_shop.png"))
    assert not vis("#shop-buy-glide"), "the wings are no buy before a long course is open"
    page.click("#btn-shop-close")
    send(page, {"cmd": "range_level", "course": "field"})
    time.sleep(0.5)
    assert state(page).get("course") == "", "a shut course does not open"
    # A save with stages 1 and 2 cleared: the Field opens, the wings are a buy
    save = {"format": "squishy-range-wallet", "version": 1, "cents": 40000,
            "progress": {"kit": {"helmet": 1}, "cleared": {"s1": 1, "s2": 1}, "runs": 5}}
    send(page, {"cmd": "range_restore", "wallet": save, "best": {}, "best_goal": {}})
    page.wait_for_function("() => (window.__squishyRange.getState().coursesOpen || []).includes('field')", timeout=8000)
    time.sleep(0.8)
    st = state(page)
    assert st.get("coursesOpen") == ["field"], st.get("coursesOpen")
    page.click("#btn-range-stages")
    time.sleep(0.4)
    assert vis("#btn-range-course-field") and not vis("#btn-range-course-viaduct"), "the Field is in the Stages list, the Viaduct is not yet"
    page.screenshot(path=str(out / "econ_open_stages.png"))
    page.click("#btn-range-stages")
    time.sleep(0.3)
    page.click("#btn-range-shop")
    time.sleep(0.5)
    page.click("#shop-class-flight")  # the rail jumps to the class
    time.sleep(0.4)
    page.screenshot(path=str(out / "econ_open_shop.png"))
    assert vis("#shop-buy-glide"), "the wings are a buy when the Field is open"
    page.click("#btn-shop-close")
    # A flight on the Field with his own kit (the free Spring Cannon, a Hard Hat, no wings)
    page.click("#btn-range-stages")
    time.sleep(0.3)
    page.click("#btn-range-course-field")
    page.wait_for_function("() => { const s = window.__squishyRange.getState(); return s.course === 'field' && s.phase === 'room'; }", timeout=20000)
    time.sleep(2.0)
    st = state(page)
    assert st["launcher"] == "cannon" and int(st.get("glide") or 0) == 0, (st["launcher"], st.get("glide"))
    for name, buy in (("field", None), ("field_wings", "glide")):
        if buy:
            again(page)
            page.click("#btn-range-shop")
            time.sleep(0.5)
            page.click(f"#shop-buy-{buy}")
            time.sleep(0.6)
            page.click("#btn-shop-close")
            page.wait_for_function("() => Number(window.__squishyRange.getState().glide) === 1", timeout=8000)
            time.sleep(0.6)
        money0 = int(state(page)["money"])
        st = fly_spread(page, 0.85, 28.0)
        time.sleep(1.6)
        st = state(page)
        last = st.get("lastRun") or {}
        pay = last.get("pay") or {}
        page.screenshot(path=str(out / f"econ_{name}_card.png"))
        text = check_no_play_space_text(page)
        rows[name] = {
            "result": last.get("result"), "distance_m": (last.get("measures") or {}).get("distance_m"),
            "air_s": (last.get("measures") or {}).get("air_time_s"), "glide": st.get("glide"),
            "lines": [[x.get("kind"), x.get("cents")] for x in pay.get("lines", [])], "total_cents": pay.get("total_cents"),
            "money_before": money0, "money_after": int(st["money"]), "play_text": text,
        }
        print(f"[econ] {name}: {rows[name]}", flush=True)
        assert not text, f"text over the play space: {text}"
        assert int(pay.get("total_cents") or 0) > 0, "the Field pays"
        assert int(st["money"]) - money0 == int(pay["total_cents"]), "the wallet grows by the card's pay"
    assert rows["field_wings"]["glide"] == 1 and rows["field"]["glide"] == 0
    assert rows["field_wings"]["distance_m"] != rows["field"]["distance_m"], "the wings change the flight on the Field"
    report["econ"] = rows


SHELVES_JS = """() => [...document.querySelectorAll('#range-shop .rg-shelf')].map((sh) => {
  const slot = (n) => sh.querySelector(`[data-slot="${n}"]`);
  const lv = (e) => (e && e.dataset.level != null ? Number(e.dataset.level) : null);
  const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; };
  return { key: sh.dataset.item, own: lv(slot('own')), next: lv(slot('next')), nextState: slot('next')?.dataset.state || '',
    later: lv(slot('later')), buy: sh.querySelector('[id^="shop-buy-"]')?.textContent || '', buyOff: !!sh.querySelector('[id^="shop-buy-"]')?.disabled,
    wear: [...sh.querySelectorAll('[id^="shop-wear-"]')].map((b) => b.textContent), slots: sh.querySelectorAll('.rg-slot').length,
    size: box(sh), clipped: [...sh.querySelectorAll('.rg-slot-text b, .rg-slot-text small, .rg-shelf-head p')].filter((e) => e.scrollWidth > e.clientWidth + 1).length };
})"""


class _Shop:
    """The shop of one page: its mark, a restore of a save, and the shelves as the page has them."""

    def __init__(self, page: Any, out: Path) -> None:
        self.page, self.out = page, out

    def dot(self) -> bool:
        return bool(self.page.evaluate(
            "() => { const i = document.querySelector('#btn-range-shop i'); return !!i && !i.hidden && getComputedStyle(i).display !== 'none' && i.getBoundingClientRect().width > 0; }"))

    def restore(self, save: dict[str, Any]) -> None:
        """A server loads a save one time only (server/range_wallet.py restore): one save for each session."""
        send(self.page, {"cmd": "range_restore", "wallet": save, "best": {}, "best_goal": {}})
        self.page.wait_for_function("(c) => Number(window.__squishyRange.getState().money) === c", arg=int(save["cents"]), timeout=30000)
        time.sleep(1.0)

    def shelves(self) -> dict[str, Any]:
        return {r["key"]: r for r in self.page.evaluate(SHELVES_JS)}

    def open(self, name: str, rail: str = "") -> dict[str, Any]:
        self.page.click("#btn-range-shop")
        time.sleep(0.5)
        if rail:
            self.page.click(f"#shop-class-{rail}")
            time.sleep(0.5)
        self.page.screenshot(path=str(self.out / f"{name}.png"))
        rows = self.shelves()
        for r in rows.values():
            assert r["slots"] == (3 if r["later"] is not None else 2), f"{name}: a shelf has its places: {r}"
            assert r["clipped"] == 0, f"{name}: text is cut on the shelf: {r}"
        return rows

    def close(self) -> None:
        self.page.click("#btn-shop-close")
        time.sleep(0.3)


def mode_shop_new(page: Any, out: Path, report: dict[str, Any]) -> None:
    """A new save with no money: the Sling is his, each other shelf shows its first step. No mark."""
    shop = _Shop(page, out)
    assert not shop.dot(), "no mark on the Shop control with an empty wallet"
    sh = shop.open("shop_new")
    assert (sh["sling"]["own"], sh["sling"]["next"], sh["sling"]["later"]) == (0, 1, 2), sh["sling"]
    assert sh["cannon"]["own"] is None and sh["cannon"]["nextState"] == "free", sh["cannon"]
    assert sh["helmet"]["own"] is None and sh["helmet"]["next"] == 1 and sh["helmet"]["buyOff"], sh["helmet"]
    shop.close()
    report["shop_new"] = sh


def mode_shop_mid(page: Any, out: Path, report: dict[str, Any]) -> None:
    """In the middle, with $260: the Shop control has its mark, and the shelf sells the next tier."""
    shop = _Shop(page, out)
    shop.restore({"format": "squishy-range-wallet", "version": 1, "cents": 26000,
                  "progress": {"kit": {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1}, "cleared": {"s1": 1, "s2": 1, "s3": 1}, "runs": 9}})
    st = state(page)
    assert shop.dot(), f"the Shop control has its mark when the wallet holds a price: canBuy {((st.get('shop') or {}).get('model') or {}).get('canBuy')}"
    page.screenshot(path=str(out / "shop_mid_bar.png"))
    sh = shop.open("shop_mid")
    res = {"mid": sh}
    assert (sh["helmet"]["own"], sh["helmet"]["next"], sh["helmet"]["later"]) == (1, 2, 3), sh["helmet"]
    assert sh["helmet"]["nextState"] == "buy" and not sh["helmet"]["buyOff"], sh["helmet"]
    money0 = int(st["money"])
    page.click("#shop-buy-helmet")
    time.sleep(0.9)
    page.screenshot(path=str(out / "shop_mid_bought.png"))
    sh = shop.shelves()
    assert (sh["helmet"]["own"], sh["helmet"]["next"]) == (2, 3), f"the buy moves to Yours: {sh['helmet']}"
    assert int(state(page)["money"]) < money0, "the buy takes its price"
    assert sh["helmet"]["wear"] == ["Take off", "Hard Hat"], sh["helmet"]
    page.click("#shop-wear-helmet-1")  # the tier that he had goes on again
    time.sleep(0.7)
    sh = shop.shelves()
    assert sh["helmet"]["own"] == 1 and "Crash Helmet" in sh["helmet"]["wear"], sh["helmet"]
    res["bought"] = sh
    shop.close()
    res["flight"] = shop.open("shop_mid_flight", "flight")
    shop.close()
    report["shop_mid"] = res


def mode_shop_top(page: Any, out: Path, report: dict[str, Any]) -> None:
    """Each top tier is his: no next step on a shelf, and no mark."""
    shop = _Shop(page, out)
    model = (state(page).get("shop") or {}).get("model") or {}
    kit_top = {it["key"]: max(int(t["level"]) for t in it["tiers"]) for c in model.get("classes", []) for it in c["items"]}
    assert len(kit_top) >= 6, f"the page has the wallet's kit: {kit_top}"
    shop.restore({"format": "squishy-range-wallet", "version": 1, "cents": 123400,
                  "progress": {"kit": kit_top, "cleared": {f"s{i}": 1 for i in range(1, 7)} | {"viaduct": 1}, "runs": 90}})
    assert not shop.dot(), "no mark when all the kit is his"
    sh = shop.open("shop_top")
    for k, r in sh.items():
        assert r["nextState"] == "top" and r["later"] is None and r["own"] == kit_top[k], f"{k}: {r}"
    shop.close()
    page.screenshot(path=str(out / "shop_top_play.png"))  # the top kit on Boop and the launcher
    report["shop_top"] = sh


GOALS_JS = """() => ({
  dot: (() => { const i = document.querySelector('#btn-range-goals i'); return !!i && !i.hidden && getComputedStyle(i).display !== 'none'; })(),
  open: !document.getElementById('range-goals').hidden,
  count: document.getElementById('range-goals-count').textContent,
  rows: [...document.querySelectorAll('#range-goals .rg-ladder')].map((r) => ({
    track: r.dataset.track, fresh: r.classList.contains('fresh'),
    states: [...r.querySelectorAll('.rg-medal')].map((m) => m.dataset.state),
    line: r.querySelector('.rg-ladder-bar').textContent,
    clipped: [...r.querySelectorAll('b, small, p, .rg-ladder-bar')].filter((e) => e.scrollWidth > e.clientWidth + 1).length,
  })),
  strip: [...document.querySelectorAll('#btn-range-medals .m')].map((m) => m.dataset.medal || ''),
})"""


def mode_goals_new(page: Any, out: Path, report: dict[str, Any]) -> None:
    """A new save: 16 dark medals. One launch: the card shows the run's new medals and the next goal."""
    g = page.evaluate(GOALS_JS)
    assert not g["dot"] and not g["open"], f"no mark on the Goals control before a medal: {g}"
    page.click("#btn-range-goals")
    time.sleep(0.5)
    page.screenshot(path=str(out / "goals_new.png"))
    g = page.evaluate(GOALS_JS)
    assert g["open"] and g["count"] == "0 / 16" and [r["track"] for r in g["rows"]] == ["distance", "force", "air", "landing"], g
    for r in g["rows"]:
        assert r["states"] == ["next", "later", "later", "later"] and r["clipped"] == 0, r
    page.keyboard.press("Escape")
    time.sleep(0.3)
    assert not page.evaluate(GOALS_JS)["open"], "Escape closes the Goals page"
    st = fly(page, 0.6, 20.0)
    last = st.get("lastRun") or {}
    medals = [x for x in (last.get("pay") or {}).get("lines", []) if x.get("kind") == "medal"]
    card = st.get("card") or {}
    page.screenshot(path=str(out / "goals_card.png"))
    text = check_no_play_space_text(page)
    assert not text, f"text over the play space: {text}"
    assert medals, f"the first launch earns a medal: {last.get('measures')} {last.get('landing')}"
    assert [(m["track"], m["tier"]) for m in card.get("medals", [])] == [(x["key"], int(x["value"])) for x in medals], card
    assert card.get("goal"), f"the card names the nearest next medal: {card}"
    g = page.evaluate(GOALS_JS)
    assert g["dot"], "the Goals control has its mark after a new medal"
    assert sorted((st.get("goals") or {}).get("fresh", [])) == sorted({x["key"] for x in medals}), st.get("goals")
    page.screenshot(path=str(out / "goals_card_bar.png"), clip={"x": 0, "y": 0, "width": 1920, "height": 120})
    again(page)  # R works at once, with the card and its medals up
    page.click("#btn-range-goals")
    time.sleep(0.5)
    page.screenshot(path=str(out / "goals_after.png"))
    g = page.evaluate(GOALS_JS)
    assert g["count"] == f"{len(medals)} / 16", g
    assert sorted(r["track"] for r in g["rows"] if r["fresh"]) == sorted({x["key"] for x in medals}), g
    page.click("#btn-goals-close")
    time.sleep(0.3)
    g = page.evaluate(GOALS_JS)
    assert not g["open"] and not g["dot"], "he saw the medals: the mark goes"
    report["goals_new"] = {"measures": last.get("measures"), "landing": last.get("landing"), "medals": medals, "card": card, "page": g}


def mode_goals_mid(page: Any, out: Path, report: dict[str, Any]) -> None:
    """A save in the middle: the Stages list ends with the medal strip, and it opens the Goals page."""
    save = {"format": "squishy-range-wallet", "version": 1, "cents": 18000,
            "progress": {"kit": {"sling": 2, "cannon": 2, "helmet": 2, "kneepads": 1, "chestpad": 1, "glide": 1},
                         "cleared": {f"s{i}": 1 for i in range(1, 6)}, "runs": 21,
                         "goals": {"best": {"distance": 262.0, "force": 13150.0, "air": 26.4, "landing": 4},
                                   "medals": {"distance": 2, "force": 3, "air": 2, "landing": 2}, "streak": {"landing": 2}}}}
    _Shop(page, out).restore(save)
    page.click("#btn-range-stages")
    time.sleep(0.5)
    page.screenshot(path=str(out / "goals_stages.png"))
    g = page.evaluate(GOALS_JS)
    assert g["strip"] == ["silver", "gold", "silver", "silver"], f"the strip shows the top medal of each ladder: {g['strip']}"
    page.click("#btn-range-medals")
    time.sleep(0.5)
    page.screenshot(path=str(out / "goals_mid.png"))
    g = page.evaluate(GOALS_JS)
    assert g["open"] and g["count"] == "9 / 16", g
    want = {"distance": ["got", "got", "next", "later"], "force": ["got", "got", "got", "next"],
            "air": ["got", "got", "next", "later"], "landing": ["got", "got", "next", "later"]}
    for r in g["rows"]:
        assert r["states"] == want[r["track"]] and r["clipped"] == 0 and r["line"], r
    assert page.evaluate("() => document.getElementById('range-drawer').hidden"), "the Stages list closes under the Goals page"
    page.keyboard.press("Escape")
    time.sleep(0.3)
    assert not page.evaluate(GOALS_JS)["open"]
    text = check_no_play_space_text(page)
    assert not text, f"text over the play space: {text}"
    report["goals_mid"] = g


PAYOUT_JS = """() => {
  const s = window.__squishyRange.getState();
  const motes = [...document.querySelectorAll('.rp-mote')].filter((e) => Number(getComputedStyle(e).opacity) > 0.05)
    .map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2), Math.round(r.width)]; });
  return { payout: s.payout, pill: s.pill, money: s.money, phase: s.phase, motes };
}"""


def _money_text(cents: int) -> str:
    return f"${cents // 100:,}" if cents % 100 == 0 else f"${cents / 100:,.2f}"


def _payout_checks(page: Any, st: dict[str, Any], name: str) -> dict[str, Any]:
    """The payout of the run that just ended: its groups against the run's pay, and the pill at the end."""
    last = st.get("lastRun") or {}
    pay = last.get("pay") or {}
    total = int(pay.get("total_cents") or 0)
    assert total > 0, f"{name}: the run pays: {pay}"
    page.wait_for_function("() => !window.__squishyRange.getState().payout.pending", timeout=4000, polling=50)
    time.sleep(0.9)  # the pill's count
    p = page.evaluate(PAYOUT_JS)
    po = p["payout"].get("last") or {}
    assert p["payout"]["runs"] >= 1 and po, f"{name}: the pay flew as motes: {p['payout']}"
    groups = po["groups"]
    assert sum(int(g["cents"]) for g in groups) == total == int(po["total"]), (groups, total)
    assert po["motes"] == sum(int(g["motes"]) for g in groups) and 1 <= po["motes"] <= 16, po
    top = max(groups, key=lambda g: g["cents"])
    for g in groups:
        assert 0 <= g["from"]["x"] <= 1920 and 62 <= g["from"]["y"] <= 1080, f"{name}: a mote starts on the page: {g}"
        assert g["size"] <= top["size"] and g["motes"] <= top["motes"], f"{name}: the larger share is larger: {groups}"
    assert p["pill"] == _money_text(int(p["money"])), f"{name}: the pill ends on the wallet's money: {p['pill']} {p['money']}"
    return {"lines": [[x.get("kind"), x.get("key"), x.get("cents")] for x in pay.get("lines", [])], "total_cents": total,
            "groups": groups, "apex": p["payout"].get("apex"), "pill": p["pill"]}


def _payout_picture(page: Any, out: Path, name: str) -> list[Any]:
    """Play the payout again and take a picture in the middle of the motion."""
    n = page.evaluate("() => window.__squishyRange.showPayout()")
    assert n >= 1, f"{name}: the payout plays again: {n}"
    time.sleep(0.28)
    page.screenshot(path=str(out / f"{name}.png"))
    seen: list[Any] = []
    for _ in range(12):  # the motes stay on the page and under the bar, to the pill
        p = page.evaluate(PAYOUT_JS)
        seen.extend(p["motes"])
        if not p["payout"]["pending"]:
            break
        time.sleep(0.1)
    text = check_no_play_space_text(page)
    assert not text, f"text over the play space: {text}"
    page.wait_for_function("() => !window.__squishyRange.getState().payout.pending", timeout=4000, polling=50)
    assert seen, f"{name}: motes fly"
    for x, y, _w in seen:
        assert 0 <= x <= 1920 and 0 <= y <= 1080, f"{name}: a mote left the page: {(x, y)}"
        assert y >= 56 or x >= 1500, f"{name}: a mote went over the bar away from the pill: {(x, y)}"
    return seen[:8]


def mode_payout_stage(page: Any, out: Path, report: dict[str, Any]) -> None:
    """A clear of stage 1: motes from the goal and the medals' places. A key, a click and R end the motion at once."""
    st = fly(page, 0.6, 20.0)
    res = _payout_checks(page, st, "payout_stage")
    places = [g["place"] for g in res["groups"]]
    assert "goal" in places, f"the prize leaves the goal: {places}"
    goal = next(g for g in res["groups"] if g["place"] == "goal")
    assert goal["cents"] == max(g["cents"] for g in res["groups"]), res["groups"]
    res["motes_in_picture"] = _payout_picture(page, out, "payout_stage")
    money = _money_text(int(state(page)["money"]))
    # A key ends the motion at once: the pill shows the money with no count
    skips = page.evaluate(PAYOUT_JS)["payout"]["skips"]
    page.evaluate("() => window.__squishyRange.showPayout()")
    time.sleep(0.2)
    assert page.evaluate(PAYOUT_JS)["payout"]["active"], "the motes fly before the key"
    page.keyboard.press("KeyK")
    p = page.evaluate(PAYOUT_JS)
    assert not p["payout"]["active"] and not p["payout"]["pending"] and p["payout"]["skips"] == skips + 1, p["payout"]
    assert p["pill"] == money and not p["motes"] and p["phase"] == "tally", p
    # A click ends it at once
    page.evaluate("() => window.__squishyRange.showPayout()")
    time.sleep(0.2)
    page.mouse.click(900, 30)
    p = page.evaluate(PAYOUT_JS)
    assert not p["payout"]["active"] and not p["payout"]["pending"] and p["pill"] == money and not p["motes"], p
    # R in the middle of the motion: the next try starts in the same press
    page.evaluate("() => window.__squishyRange.showPayout()")
    time.sleep(0.2)
    t0 = time.perf_counter()
    page.keyboard.press("KeyR")
    p = page.evaluate(PAYOUT_JS)
    assert not p["payout"]["active"] and not p["payout"]["pending"] and p["pill"] == money, p
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'room'", timeout=8000, polling=30)
    res["retry_ms"] = round(1000 * (time.perf_counter() - t0))
    # The same press with no payout in the air, for the comparison
    time.sleep(0.9)
    fly(page, 0.6, 20.0)
    page.wait_for_function("() => !window.__squishyRange.getState().payout.pending", timeout=4000, polling=50)
    t0 = time.perf_counter()
    page.keyboard.press("KeyR")
    page.wait_for_function("() => window.__squishyRange.getState().phase === 'room'", timeout=8000, polling=30)
    res["retry_ms_no_payout"] = round(1000 * (time.perf_counter() - t0))
    assert res["retry_ms"] <= res["retry_ms_no_payout"] + 250, f"the payout does not slow the retry: {res}"
    report["payout_stage"] = res


def mode_payout_field(page: Any, out: Path, report: dict[str, Any]) -> None:
    """A flight on the Field with Paper Wings: the distance pay from the landing place, the airtime pay from the top."""
    save = {"format": "squishy-range-wallet", "version": 1, "cents": 4000,
            "progress": {"kit": {"helmet": 1, "glide": 1}, "cleared": {"s1": 1, "s2": 1}, "runs": 6}}
    send(page, {"cmd": "range_restore", "wallet": save, "best": {}, "best_goal": {}})
    page.wait_for_function("() => (window.__squishyRange.getState().coursesOpen || []).includes('field')", timeout=8000)
    time.sleep(0.8)
    page.click("#btn-range-stages")
    time.sleep(0.3)
    page.click("#btn-range-course-field")
    page.wait_for_function("() => { const s = window.__squishyRange.getState(); return s.course === 'field' && s.phase === 'room'; }", timeout=20000)
    time.sleep(2.0)
    st = fly_spread(page, 0.85, 28.0)
    res = _payout_checks(page, st, "payout_field")
    by = {g["place"]: g for g in res["groups"]}
    kinds = {x[0] for x in res["lines"]}
    assert {"distance", "air"} <= kinds, f"the Field pays for distance and for airtime: {res['lines']}"
    assert "landing" in by and "apex" in by, f"the pay leaves the landing place and the top of the flight: {res['groups']}"
    assert res["apex"] and res["apex"][1] > 2.0, f"the page knows the top of the flight: {res['apex']}"
    assert by["apex"]["from"] != by["landing"]["from"], res["groups"]
    res["motes_in_picture"] = _payout_picture(page, out, "payout_field")
    report["payout_field"] = res


def _zone_at(zone: dict[str, Any], angle: float) -> tuple[float, float]:
    """(risk, hurt) of a server zone at an aim angle: a straight line between its measured angles."""
    rows = sorted(zone["angles"])
    if angle <= rows[0][0]:
        return rows[0][1], rows[0][2]
    for (a0, r0, h0), (a1, r1, h1) in zip(rows, rows[1:]):
        if angle <= a1:
            t = (angle - a0) / (a1 - a0)
            return r0 + (r1 - r0) * t, h0 + (h1 - h0) * t
    return rows[-1][1], rows[-1][2]


def _aim(page: Any, angle: float, pull: float, launcher: str) -> dict[str, Any]:
    page.evaluate("([a, p, l]) => window.__squishyRange.setAimState(a, p, l)", [angle, pull, launcher])
    time.sleep(1.1)  # the seat follows the pull, and the face eases in
    return state(page)


def mode_gauge(page: Any, out: Path, report: dict[str, Any]) -> None:
    """The hurt zone on the gauge: four kits, each with a small, a mid and a full pull."""
    base = {"helmet": 1, "kneepads": 1, "sling": 1}
    cases = [
        {"name": "free", "level": 0, "kit": {}, "launcher": "sling", "angle": 20.0},
        {"name": "coil", "level": 4, "kit": {**base, "cannon": 2, "chestpad": 1}, "launcher": "cannon", "angle": -6.0},
        {"name": "super", "level": 4, "kit": {**base, "cannon": 3, "chestpad": 1}, "launcher": "cannon", "angle": -6.0},
        {"name": "armor", "level": 4, "kit": {**base, "cannon": 3, "chestpad": 2, "kneepads": 2}, "launcher": "cannon", "angle": -6.0},
    ]
    res: dict[str, Any] = {}
    for c in cases:
        wait_stage(page, c["level"], c["kit"], c["launcher"])
        if c["name"] == "super":
            # One launch with the Heavy Coil first: its mark must stand at the same speed on the new scale
            wait_stage(page, c["level"], cases[1]["kit"], c["launcher"])
            shot = fly(page, 0.8, c["angle"]).get("lastRun") or {}
            again(page)
            send(page, {"cmd": "range_kit", "sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, **c["kit"], "open": 6})
            page.wait_for_function("(h) => Math.abs(Number(window.__squishyRange.getState().zone?.hurt) - h) > 0.05",
                                   arg=float(res["coil"]["zone"]["top_hurt"]), timeout=8000)
            time.sleep(0.6)
        zone = state(page).get("zone")
        assert zone and zone.get("angles"), f"{c['name']}: the server gives the launcher's zone: {zone}"
        risk, hurt = _zone_at(zone, c["angle"])
        rows = {}
        # A small pull, a pull in the risk part (or just under the zone), and a full pull
        mid = 0.5 * (risk + hurt) if hurt - risk > 0.04 else max(0.1, hurt - 0.03)
        for label, pull in (("small", 0.3), ("mid", round(mid, 3)), ("full", 1.0)):
            st = _aim(page, c["angle"], pull, c["launcher"])
            G = st.get("gauge") or {}
            gz = G.get("zone") or {}
            name = f"gauge_{c['name']}_{label}"
            page.screenshot(path=str(out / f"{name}.png"))
            R, m = G["R"], G["meter"]
            x0 = max(0, m["x"] - 70)
            y0 = max(0, G["cy"] - 1.45 * R)
            page.screenshot(path=str(out / f"{name}_crop.png"), clip={"x": x0, "y": y0, "width": G["cx"] + 1.5 * R - x0, "height": 2.3 * R})
            text = check_no_play_space_text(page)
            assert not text, f"{name}: text over the play space: {text}"
            assert abs(gz.get("risk", -1) - risk) < 1e-3 and abs(gz.get("hurt", -1) - hurt) < 1e-3, f"{name}: the page's zone {gz} is the server's ({risk}, {hurt})"
            rows[label] = {"pull": pull, "state": gz.get("state"), "level": gz.get("level"), "brace": st.get("brace"),
                           "riskY": m.get("riskY"), "hurtY": m.get("hurtY")}
            print(f"[gauge] {name}: {rows[label]}", flush=True)
        if c["name"] == "super":
            st = state(page)
            gh = st.get("ghost") or {}
            speed = float((shot.get("launch") or {}).get("speed_mps") or 0.0)
            assert speed > 0 and abs(gh.get("pullNow", 0) - speed / 34.0) < 0.01, f"the last shot's mark is at the same speed: {gh}, {speed}"
            _aim(page, c["angle"], round(gh["pullNow"], 3), c["launcher"])
            page.screenshot(path=str(out / "gauge_super_mark.png"))
            rows["mark"] = {"speed_mps": speed, "pull_heavy": (shot.get("launch") or {}).get("pull"), "pull_super": gh.get("pullNow"),
                            "result": shot.get("result"), "state": (state(page).get("gauge") or {}).get("zone", {}).get("state")}
            print(f"[gauge] the mark: {rows['mark']}", flush=True)
        page.evaluate("() => window.__squishyRange.setAimState(0, 0)")
        time.sleep(0.3)
        assert rows["small"]["state"] == "safe", f"{c['name']}: a small pull is safe: {rows}"
        if hurt < 1.0:
            assert rows["full"]["state"] == "hurt" and rows["full"]["hurtY"] is not None, f"{c['name']}: a full pull is in the hurt zone: {rows}"
            assert rows["full"]["brace"] > rows["small"]["brace"] + 0.3, f"{c['name']}: the fear grows with the danger: {rows}"
        res[c["name"]] = {"zone": {"risk": risk, "hurt": hurt, "top_hurt": zone.get("hurt"), "part": zone.get("part"), "safe_mps": zone.get("safe_mps")},
                          "rows": rows}
    # A stronger launcher with the same vest: a larger zone. Better armor: a smaller zone
    assert res["super"]["zone"]["hurt"] < res["coil"]["zone"]["hurt"] - 0.1, res
    assert res["armor"]["zone"]["hurt"] > res["super"]["zone"]["hurt"] + 0.1, res
    report["gauge"] = res


MODES = {"carry": mode_carry, "econ": mode_econ, "shop_new": mode_shop_new, "shop_mid": mode_shop_mid, "shop_top": mode_shop_top,
         "goals_new": mode_goals_new, "goals_mid": mode_goals_mid, "payout_stage": mode_payout_stage, "payout_field": mode_payout_field,
         "gauge": mode_gauge}
GROUPS = {"shop": ("shop_new", "shop_mid", "shop_top"), "goals": ("goals_new", "goals_mid"), "payout": ("payout_stage", "payout_field")}


def run_mode(mode: str, args: Any, out: Path, report: dict[str, Any], errors: list[str]) -> None:
    """One mode in a server and a page of its own (a server loads a save one time only)."""
    proc, port = start_server(out)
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
            MODES[mode](page, out, report)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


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
    errors: list[str] = []
    try:
        for m in [x.strip() for x in args.mode.split(",") if x.strip()]:
            for one in GROUPS.get(m, (m,)):
                run_mode(one, args, out, report, errors)
    finally:
        report["errors"] = errors
        (out / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"renderer": report.get("renderer"), "errors": errors}, indent=1))
    assert not errors, f"console or page errors: {errors}"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
