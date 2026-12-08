"""The toy box on the Range, as a player sees it on the real GPU (docs/worklog/toybox.md).

    python tests/e2e/toybox_shots.py [--size 1920x1080] [--out DIR] [--json FILE] [--part N]

It starts ``python -m server``, enters the Range by its button and plays the Build step with the
real mouse:

  1. stage 1: the tray shows (``s1_tray``); a click on the fan, the pointer over the course
     (``fan_ghost_ok``) and over the door (``fan_ghost_bad``: red, and the red strips show where no
     toy may stand); a click puts the fan down; the pad goes down too (``s1_built``); a drag moves
     the fan (``s1_moved``); a real pull and release: Boop rides the fan (``s1_flight``) to the run
     card (``s1_tally``); the R key: the next try starts at once and the build is still there
     (``s1_again``); a drag of the pad to the tray takes it back (``s1_taken``); a soft run and the
     R key while the payout's motes fly (``s1_r_pay``): the fan stays and the door keeps its cracks
     (``s1_cracks``); a short run and Space while the motes fly (``s1_space_pay``): the same
     stage at once, with the fan and the cracks (``s1_space_room``);
  2. the bar: at 1920x1080 and at 1366x768, in the Build step and at the run card of stage 1 and
     of stage 4 (two launchers), no control of the top bar overlaps another one, the money log, the
     tray or the card, and each one is in the page (``bar_room_1366``, ``bar_tally_1366``,
     ``bar_s4room_1366``, ``bar_s4tally_1366``);
  3. stage 4: a mattress at the landing of a soft lob (``s4_mattress``, ``s4_landing``).

Each step checks the server's build (SCENE.range.toybox) and the tray. The player has the free set
of toys of a new save (server/toybox.py TOY_TIERS). Exit code 0 when every check passes. For a real GPU with no window (the Mac lab), run it with the Playwright stand-in
(tests/tools_mac/pwbridge) first on PYTHONPATH.
"""

from __future__ import annotations

import argparse
import json
import math
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
SLING_KIT = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}
S4_KIT = {"sling": 1, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0}
AT_ONCE_S = 0.6  # R or Space at the card: the room shows again in this time (a server round trip)
SMALL = (1366, 768)

# The boxes of the top bar's controls, the Room's top cards, the money log, the tray and the card
BAR_JS = """() => {
  const box = (e) => {
    if (!e || e.closest('[hidden]')) return null;
    const cs = getComputedStyle(e);
    if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) === 0) return null;
    const r = e.getBoundingClientRect();
    return r.width >= 1 && r.height >= 1 ? [r.left, r.top, r.right, r.bottom] : null;
  };
  const items = [];
  const seen = new Set();
  const add = (e, bar) => {
    if (!e || seen.has(e)) return;
    seen.add(e);
    const b = box(e);
    if (b) items.push({ name: e.id || e.className, box: b, bar });
  };
  const strip = document.querySelector('.rg-strip');
  if (strip) for (const c of strip.children) if (!c.classList.contains('rg-spacer')) add(c, true);
  for (const c of document.querySelectorAll('.hud-top > *')) add(c, false);
  for (const sel of ['.rm-log', '#range-toybox', '#range-card']) add(document.querySelector(sel), false);
  return { w: innerWidth, h: innerHeight, items };
}"""


def bar_fit(m: dict[str, Any]) -> dict[str, Any]:
    """Overlaps (more than 1 px each way) and boxes out of the page, from BAR_JS."""
    items = m["items"]
    over = []
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            ax0, ay0, ax1, ay1 = a["box"]
            bx0, by0, bx1, by1 = b["box"]
            if min(ax1, bx1) - max(ax0, bx0) > 1.0 and min(ay1, by1) - max(ay0, by0) > 1.0:
                over.append([a["name"], b["name"]])
    out = [it["name"] for it in items if it["box"][0] < -0.5 or it["box"][2] > m["w"] + 0.5 or it["box"][1] < -0.5]
    bar = [it for it in items if it["bar"]]
    mids = [0.5 * (it["box"][1] + it["box"][3]) for it in bar]
    one_row = bool(mids) and max(mids) - min(mids) < 14.0
    names = [it["name"] for it in bar]
    return {"ok": not over and not out and one_row, "overlaps": over, "out": out, "one_row": one_row, "bar": names,
            "bar_right": round(max((it["box"][2] for it in bar), default=0.0), 1), "w": m["w"]}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_http(url: str, timeout: float = 60.0) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(url)


class Page:
    def __init__(self, pg: Any, out: Path, tag: str, res: dict[str, Any]) -> None:
        self.pg = pg
        self.out = out
        self.tag = tag
        self.res = res

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def tb(self) -> dict[str, Any]:
        return self.st()["toybox"]

    def wait(self, pred: Callable[[dict[str, Any]], bool], timeout: float, what: str) -> dict[str, Any]:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            s = self.st()
            if pred(s):
                return s
            time.sleep(0.05)
        raise TimeoutError(what)

    def cmd(self, c: dict[str, Any]) -> None:
        self.pg.evaluate("(c) => window.__squishy.sendCommand(c)", c)

    def stage(self, index: int, launcher: str, kit: dict[str, int]) -> None:
        self.cmd({"cmd": "range_kit", **kit, "open": 6})
        self.cmd({"cmd": "range_level", "level": index, "launcher": launcher})
        self.wait(lambda s: s["phase"] == "room" and s["level"] == index and s["launcher"] == launcher, 20, f"stage {index + 1}")
        self.wait(lambda s: s.get("intro") in ("done", None, False, ""), 10, "the stage intro")
        time.sleep(1.2)

    def move(self, x0: float, y0: float, x1: float, y1: float, n: int = 15) -> None:
        for k in range(1, n + 1):
            self.pg.mouse.move(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
            time.sleep(0.016)

    def shot(self, name: str) -> None:
        p = self.out / f"{self.tag}_{name}.png"
        self.pg.screenshot(path=str(p))
        self.res["shots"][name] = str(p)

    def px(self, rig_x: float, rig_y: float = 0.3) -> tuple[float, float]:
        """The page pixel of a rig point in the view that shows now."""
        s = self.st()
        f = s["frame"]
        r = self.pg.evaluate("() => { const c = document.querySelector('canvas'); const b = c.getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; }")
        wx = float(s.get("rigX", 0.0)) + rig_x
        wy = float(s.get("rigY", 0.0)) + rig_y
        u = (wx - float(f["cx"])) / float(f["w"]) + 0.5
        v = 0.5 - (wy - float(f["cy"])) / float(f["h"])
        return r[0] + u * r[2], r[1] + v * r[3]

    def tile(self, toy: str) -> tuple[float, float]:
        b = self.pg.evaluate(f"() => {{ const e = document.getElementById('btn-toy-{toy}'); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, e.disabled]; }}")
        if not b:
            raise RuntimeError(f"no tile {toy}")
        return b[0], b[1]

    def place(self, toy: str, rig_x: float, glide_from: tuple[float, float] | None = None) -> None:
        tx, ty = self.tile(toy)
        self.pg.mouse.move(tx, ty)
        self.pg.mouse.down()
        self.pg.mouse.up()
        time.sleep(0.2)
        x, y = self.px(rig_x)
        self.move(tx, ty, x, y, 20)
        time.sleep(0.3)
        self.pg.mouse.down()
        self.pg.mouse.up()
        time.sleep(0.6)

    def drag_toy(self, from_x: float, to_px: tuple[float, float]) -> None:
        x, y = self.px(from_x, 0.25)
        self.pg.mouse.move(x, y)
        self.pg.mouse.down()
        self.move(x, y, to_px[0], to_px[1], 24)
        time.sleep(0.2)
        self.pg.mouse.up()
        time.sleep(0.7)

    def sp(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.screenPoints()")

    def bar(self, name: str, big: tuple[int, int]) -> dict[str, Any]:
        """The bar's fit at the page's own size and at 1366x768 (a picture at the small size)."""
        res = {}
        for size in (big, SMALL):
            if size != big:
                self.pg.set_viewport_size({"width": size[0], "height": size[1]})
                time.sleep(0.9)
            res[f"{size[0]}"] = bar_fit(self.pg.evaluate(BAR_JS))
            if size != big:
                p = self.out / f"bar_{name}_{size[0]}.png"
                self.pg.screenshot(path=str(p))
                self.res["shots"][f"bar_{name}_{size[0]}"] = str(p)
        self.pg.set_viewport_size({"width": big[0], "height": big[1]})
        time.sleep(0.9)
        return {"ok": all(r["ok"] for r in res.values()), **res}

    def key_to_room(self, code: str) -> dict[str, Any]:
        """A real key at the run card: the time until the page shows the room again."""
        s0 = self.st()
        pay = dict(s0.get("payout") or {})
        t0 = time.monotonic()
        self.pg.keyboard.press(code)
        s = self.wait(lambda s: s["phase"] == "room", 5, f"{code} at the card")
        return {"s": round(time.monotonic() - t0, 3), "pay_flying": bool(pay.get("pending")), "level": s["level"],
                "card_next": bool((s0.get("card") or {}).get("next"))}

    def door(self) -> dict[str, Any]:
        s = self.st()
        d = (s.get("damage") or {}).get("door") or {}
        return {"carry": float(d.get("carry", 0.0) or 0.0), "marks": len(d.get("marks") or []), "drawn": s.get("crackMarks"), "need_n": d.get("need_n")}

    def pull_fire(
        self,
        pull: float,
        angle: float,
        mid_shot: str | None = None,
        mid_s: float = 0.6,
        settle: float = 0.8,
        mid_until: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any]:
        """A real pull and release. ``mid_shot``: a picture ``mid_s`` s after the launch, or after
        ``mid_until`` is true of the page's state (then ``mid_s`` after that)."""
        sp = self.sp()
        x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
        L = pull * float(sp["dragPx"])
        a = math.radians(angle)
        ex, ey = x0 - math.cos(a) * L, y0 + math.sin(a) * L
        self.pg.mouse.move(x0, y0)
        self.pg.mouse.down()
        self.move(x0, y0, ex, ey)
        time.sleep(0.4)
        self.pg.mouse.up()
        self.wait(lambda s: s["phase"] in ("flight", "tally"), 10, "the launch")
        if mid_shot:
            if mid_until is not None:
                self.wait(lambda s: mid_until(s) or s["phase"] == "tally", 15, "the moment of the picture")
            time.sleep(mid_s)
            self.shot(mid_shot)
        s = self.wait(lambda s: s["phase"] == "tally" and s.get("lastRun"), 60, "the run's end")
        time.sleep(settle)
        return s.get("lastRun") or {}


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
        res["renderer"] = rend
        chk["real_gpu"] = {"ok": not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))}
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")

        # 1. Stage 1: the tray, the ghost, two toys, a move, a run, Again, a take back
        P.stage(0, "sling", SLING_KIT)
        t = P.tb()
        chk["tray_shows"] = {"ok": bool(t["shown"]) and t["tray"]["slots"] == 2, "tray": t["tray"]}
        P.shot("s1_tray")
        tx, ty = P.tile("fan")
        pg.mouse.move(tx, ty)
        pg.mouse.down()
        pg.mouse.up()
        x, y = P.px(4.0)
        P.move(tx, ty, x, y, 20)
        time.sleep(0.4)
        t = P.tb()
        chk["ghost_ok"] = {"ok": bool(t["held"]) and bool(t["spot"] and t["spot"]["ok"]), "spot": t["spot"]}
        P.shot("fan_ghost_ok")
        x2, y2 = P.px(8.0)
        P.move(x, y, x2, y2, 12)
        time.sleep(0.4)
        t = P.tb()
        chk["ghost_bad"] = {"ok": bool(t["spot"]) and not t["spot"]["ok"] and t["view"]["zones"] > 0, "spot": t["spot"], "zones": t["view"]["zones"]}
        P.shot("fan_ghost_bad")
        P.move(x2, y2, x, y, 12)
        time.sleep(0.3)
        pg.mouse.down()
        pg.mouse.up()
        time.sleep(0.8)
        P.place("pad", 6.3)
        t = P.tb()
        got = sorted((p["toy"], round(p["x"], 1)) for p in (t["build"] or {}).get("pieces", []))
        chk["placed_two"] = {"ok": [k for k, _ in got] == ["fan", "pad"], "pieces": got}
        P.shot("s1_built")
        P.drag_toy(4.0, P.px(3.4))
        t = P.tb()
        fan = [p for p in (t["build"] or {}).get("pieces", []) if p["toy"] == "fan"]
        chk["moved"] = {"ok": bool(fan) and abs(fan[0]["x"] - 3.4) < 0.25, "fan": fan}
        P.shot("s1_moved")
        chk["bar_room"] = P.bar("room", (w, h))
        run1 = P.pull_fire(0.45, 25.0, mid_shot="s1_flight", mid_s=0.55)
        fx["s1_run"] = {k: run1.get(k) for k in ("result", "why", "share")} | {"measures": run1.get("measures")}
        P.shot("s1_tally")
        chk["bar_tally"] = P.bar("tally", (w, h))
        k1 = P.key_to_room("KeyR")
        time.sleep(1.2)
        t = P.tb()
        chk["r_at_once"] = {"ok": k1["s"] <= AT_ONCE_S and k1["level"] == 0, **k1}
        chk["kept_for_again"] = {"ok": len((t["build"] or {}).get("pieces", [])) == 2 and t["view"]["placed"] == 2, "view": t["view"]}
        fx["door_after_run1"] = P.door()
        P.shot("s1_again")
        tray = pg.evaluate("() => { const r = document.getElementById('range-toybox').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }")
        P.drag_toy(6.3, (tray[0], tray[1]))
        t = P.tb()
        chk["taken_back"] = {"ok": [p["toy"] for p in (t["build"] or {}).get("pieces", [])] == ["fan"], "pieces": (t["build"] or {}).get("pieces")}
        P.shot("s1_taken")
        # A soft run with the fan (tests/server sweep: 0.38 at 18 degrees hits the door at about
        # 1070 N of 1200 N): the R key while the payout's motes fly. The next try starts at once,
        # the fan stays and the door keeps its cracks.
        run2 = P.pull_fire(0.38, 18.0, settle=0.15)
        door_card = P.door()
        P.shot("s1_r_pay")
        k2 = P.key_to_room("KeyR")
        time.sleep(1.2)
        t = P.tb()
        door2 = P.door()
        fx["s1_run2"] = {k: run2.get(k) for k in ("result", "why")} | {"goals": run2.get("goals")}
        chk["r_while_paid"] = {"ok": k2["s"] <= AT_ONCE_S and k2["level"] == 0, **k2, "result": run2.get("result")}
        chk["cracks_kept_for_again"] = {
            "ok": run2.get("result") != "clear" and door2["carry"] > 0.0 and door2["marks"] >= 1 and door2["drawn"] == door2["marks"]
            and [p["toy"] for p in (t["build"] or {}).get("pieces", [])] == ["fan"],
            "at_card": door_card, "after_r": door2, "pieces": (t["build"] or {}).get("pieces"),
        }
        P.shot("s1_cracks")
        money_r = P.st().get("money")
        # A short run (0.44 at 25 degrees: the fan lifts him and he lands before the door): Space
        # while the motes fly. The card's first button is Again: the same stage at once, the fan
        # and the cracks stay.
        run3 = P.pull_fire(0.44, 25.0, settle=0.15)
        P.shot("s1_space_pay")
        k3 = P.key_to_room("Space")
        time.sleep(1.2)
        st3 = P.st()
        t = st3["toybox"]
        fail3 = run3.get("result") != "clear"
        door3 = P.door()
        fx["s1_run3"] = {k: run3.get(k) for k in ("result", "why")}
        chk["space_at_once"] = {"ok": k3["s"] <= AT_ONCE_S and k3["level"] == (0 if fail3 else 1), **k3, "result": run3.get("result")}
        chk["space_keeps_build_and_cracks"] = {
            "ok": (not fail3) or ([p["toy"] for p in (t["build"] or {}).get("pieces", [])] == ["fan"] and door3["marks"] >= door2["marks"] and door3["carry"] > 0.0),
            "pieces": (t["build"] or {}).get("pieces"), "door": door3,
        }
        fx["money"] = {"after_r": money_r, "after_space": st3.get("money"), "pill": st3.get("pill")}
        P.shot("s1_space_room")

        # 3. Stage 4: a mattress at the landing of a soft lob
        P.stage(3, "sling", S4_KIT)
        P.place("mattress", 6.4)
        t = P.tb()
        chk["s4_mattress"] = {"ok": [p["toy"] for p in (t["build"] or {}).get("pieces", [])] == ["mattress"], "pieces": (t["build"] or {}).get("pieces")}
        P.shot("s4_mattress")
        chk["bar_s4room"] = P.bar("s4room", (w, h))
        run4 = P.pull_fire(0.35, 40.0, mid_shot="s4_landing", mid_s=1.05)
        fx["s4_run"] = {k: run4.get(k) for k in ("result", "why")} | {"measures": run4.get("measures")}
        chk["bar_s4tally"] = P.bar("s4tally", (w, h))
    except Exception as e:  # noqa: BLE001
        res["error"] = repr(e)
        try:
            P.shot("error")
        except Exception:  # noqa: BLE001
            pass
    finally:
        b.close()
    res["console_errors"] = errs
    res["ok"] = "error" not in res and not errs and all(c.get("ok") for c in chk.values())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "toybox")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "server", "--port", str(port), "--no-pid-file", "--no-cmdlog"],
                            cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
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
    print("TOYBOX SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
