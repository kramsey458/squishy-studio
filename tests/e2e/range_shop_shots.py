"""The Range's shop, as a player sees it on the real GPU (docs/RANGE.md section 7, "The shop").

    python tests/e2e/range_shop_shots.py [--size 1920x1080] [--material 2] [--out DIR] [--json FILE]

Two plays, each on its own fresh server, each entering the Range by its button (the Room entry):

  A. A new player (no save): stage 1 with nothing owned. The Shop button in the top bar opens the
     shop (``shop_empty``: every class, the Spring Cannon locked with what opens it, the prices out
     of reach); Escape closes it. The stage's clear by a real drag; the run card offers the shop
     (``card_offer``: Again, Next and Shop, no buy buttons). The offer opens the shop on its item
     (``shop_offer``); the Hard Hat is bought (``shop_bought``: worn, "None" to take it off), taken
     off and worn again; Escape, Next: Boop wears it on stage 2 (``s2_hat``).
  B. A player with a save (two stages cleared, the Thick Band and the Hard Hat, $70): the Range opens
     on stage 3, the newest open stage (``resume_s3``). The
     shop (``shop_some``: the cannon is his, "Use" on it, the Sling's tiers to fit); "Use" picks the
     other launcher (``shop_use``), "Fit" on the Sling fits its first tier and then the Thick Band
     again (the launcher's tier marks follow).

Exit code 0 when every check passes and the page logs no error. For a real GPU with no window (the
Mac lab), run it with the Playwright stand-in (tests/tools_mac/pwbridge) first on PYTHONPATH.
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

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from range_pan_shots import MATERIALS, Page, free_port, wait_http  # noqa: E402
from server import range_levels as rl  # noqa: E402

# Play B's save: two stages cleared (the Spring Cannon comes with the second), the Thick Band, the Hard Hat, $70
SAVE_B = {
    "wallet": {
        "format": "squishy-range-wallet",
        "version": 1,
        "cents": 7000,
        "earned_cents": 14500,
        "spent_cents": 7500,
        "progress": {"kit": {"sling": 1, "helmet": 1}, "cleared": {rl.LEVELS[0]["key"]: 1, rl.LEVELS[1]["key"]: 1}, "runs": 9},
    },
    "best": {},
    "best_goal": {},
}


def shop(s: dict[str, Any]) -> dict[str, Any]:
    return s.get("shop") or {}


def item(s: dict[str, Any], key: str) -> dict[str, Any]:
    for c in (shop(s).get("model") or {}).get("classes") or []:
        for it in c.get("items") or []:
            if it.get("key") == key:
                return it
    return {}


def states(it: dict[str, Any]) -> list[list[Any]]:
    return [[t.get("level"), t.get("state")] for t in it.get("tiers") or []]


class Server:
    def __init__(self, test_commands: bool = False) -> None:
        """``test_commands``: the server takes the test hooks (test_place and others); a script that
        sends one needs it, else the server refuses the command and the page logs nothing."""
        self.port = free_port()
        argv = [sys.executable, "-m", "server", "--port", str(self.port), "--no-pid-file", "--no-cmdlog"]
        if test_commands:
            argv.append("--test-commands")
        self.proc = subprocess.Popen(argv, cwd=REPO, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        self.base = f"http://127.0.0.1:{self.port}/"
        wait_http(self.base)

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def enter(P: Page, pg: Any, base: str, mat: int, save: dict[str, Any] | None = None, seeding: list[bool] | None = None) -> None:
    """The page, a material, the Range by its button (the Room entry). ``save``: the browser's save
    first (set on a page of the same origin that does not run the game, so nothing writes over it)."""
    if save is not None:
        pg.goto(base + "src/range_shop.js", wait_until="domcontentloaded")
        pg.evaluate("(v) => localStorage.setItem('squishy_range_v1', v)", json.dumps(save))
    pg.goto(base, wait_until="domcontentloaded")
    if seeding:
        seeding[0] = False
    pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=60000)
    pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
    time.sleep(1.0)
    if P.st().get("on"):
        P.cmd({"cmd": "range", "on": False})
        P.wait(lambda s: not s["on"], 15, "the Room")
        time.sleep(1.0)
    pg.click(f'#preset-bar [data-preset-id="{mat}"]')
    time.sleep(1.5)
    pg.click("#btn-range")
    P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")
    P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 15, "the stage intro")
    time.sleep(1.0)


def open_shop(P: Page, how: str) -> dict[str, Any]:
    P.pg.click(how)
    return P.wait(lambda s: shop(s).get("open"), 5, "the shop to open")


def close_shop(P: Page) -> dict[str, Any]:
    P.pg.keyboard.press("Escape")
    return P.wait(lambda s: not shop(s).get("open"), 5, "the shop to close")


# Page reads by evaluate only: the Mac lab's Playwright stand-in (tests/tools_mac/pwbridge) has these
VISIBLE_JS = """(sel) => { const e = document.querySelector(sel); if (!e) return false;
  const r = e.getBoundingClientRect(); const c = getComputedStyle(e);
  return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; }"""


def visible(pg: Any, sel: str) -> bool:
    return bool(pg.evaluate(VISIBLE_JS, sel))


def text(pg: Any, sel: str) -> str:
    return str(pg.evaluate("(sel) => document.querySelector(sel)?.innerText || ''", sel))


def enabled(pg: Any, sel: str) -> bool:
    return bool(pg.evaluate("(sel) => { const e = document.querySelector(sel); return !!e && !e.disabled; }", sel))


def dump(P: Page, name: str) -> None:
    """A failed play: its picture and the page's state, for the reason."""
    try:
        P.shot(f"fail_{name}")
        s = P.st()
        P.res["facts"][f"fail_{name}"] = {k: s.get(k) for k in ("phase", "level", "launcher", "intro", "aim", "card", "money", "frame")} | {"shop_open": shop(s).get("open")}
    except Exception as e:  # noqa: BLE001 - the dump is best effort
        P.res["facts"][f"fail_{name}"] = {"dump_error": str(e)}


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
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        res["renderer"] = rend
        chk["real_gpu"] = {"ok": not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))}

        # Nothing owned: the shop from the top bar
        s = P.st()
        fx["start"] = {"money": s["money"], "button": shop(s).get("button"), "level": s["level"]}
        s = open_shop(P, "#btn-range-shop")
        time.sleep(0.5)
        P.shot("shop_empty")
        m = shop(s).get("model") or {}
        cannon, helmet, sling = item(s, "cannon"), item(s, "helmet"), item(s, "sling")
        fx["empty"] = {
            "classes": [[c["title"], [i["key"] for i in c["items"]], c.get("empty", "")] for c in m.get("classes") or []],
            "cannon": {"locked": cannon.get("locked"), "lock": cannon.get("lock"), "tiers": states(cannon)},
            "sling": states(sling),
            "helmet": states(helmet),
            "money_pill": text(pg, "#range-shop-money"),
            "card_dom": visible(pg, "#range-card"),
        }
        chk["empty"] = {
            "ok": [c[0] for c in fx["empty"]["classes"]] == ["Launchers", "Body gear", "Flight gear", "Toys"]
            and cannon.get("locked") is True and "stage 2" in str(cannon.get("lock"))
            and states(sling)[0] == [0, "on"] and all(st != "on" for _lv, st in states(helmet))
            and visible(pg, "#range-shop .rg-shelf.locked") and visible(pg, "#range-shop .rg-badge.lock")
            and fx["empty"]["money_pill"] == "$0",
        }
        s = close_shop(P)
        chk["escape_closes"] = {"ok": not shop(s).get("open") and s["phase"] == "room"}

        # The clear of stage 1 by a real drag, then the run card
        _l, pull, ang, _hold = rl.LEVELS[0]["tests"]["clear"]
        fl = P.fire(float(pull), float(ang))
        s = P.wait(lambda s: s["phase"] == "tally" and s.get("card"), 30, "the run card")
        P.settle()
        time.sleep(0.8)
        P.shot("card_offer")
        s = P.st()
        fx["card"] = {
            "result": (s.get("lastRun") or {}).get("result"),
            "launch": fl.get("launch"),
            "card": s.get("card"),
            "money": s["money"],
            "buy_buttons": pg.evaluate("() => document.querySelectorAll('#range-card #btn-range-buy-0, #range-card .rg-buy').length"),
            "again": visible(pg, "#btn-range-again"),
            "next": visible(pg, "#btn-range-next"),
            "offer": visible(pg, "#btn-range-shop-offer"),
            "shop_button": visible(pg, "#btn-range-shop"),
        }
        chk["card"] = {"ok": fx["card"]["buy_buttons"] == 0 and fx["card"]["again"] and fx["card"]["offer"] and fx["card"]["shop_button"]}

        # The offer opens the shop on its item; buy it there
        offer = (shop(s).get("model") or {}).get("offer") or {}
        s = open_shop(P, "#btn-range-shop-offer")
        time.sleep(0.4)
        focus = pg.evaluate("() => document.querySelector('#range-shop .rg-shelf.focus')?.dataset.item || ''")
        P.shot("shop_offer")
        fx["offer"] = {"offer": offer, "focus": focus}
        chk["offer_focus"] = {"ok": bool(offer) and focus == offer.get("key")}
        money0 = s["money"]
        key = offer.get("key") if offer.get("ok") else "helmet"
        bought = False
        if visible(pg, f"#shop-buy-{key}") and enabled(pg, f"#shop-buy-{key}"):
            pg.click(f"#shop-buy-{key}")
            s = P.wait(lambda s: item(s, key).get("owned", 0) >= 1 and s["money"] < money0, 5, "the buy")
            bought = True
        time.sleep(0.5)
        P.shot("shop_bought")
        it = item(s, key)
        fx["bought"] = {"key": key, "bought": bought, "money": [money0, s["money"]], "tiers": states(it)}
        chk["buy"] = {"ok": bought and it.get("worn") == 1 and states(it)[:2] == [[0, "owned"], [1, "on"]] if it.get("kind") == "gear" else bought}

        # Take it off ("None") and wear it again: the kit follows (the server's tiers)
        wear: dict[str, Any] = {}
        if bought and it.get("kind") == "gear":
            pg.click(f"#shop-wear-{key}-0")
            s = P.wait(lambda s: item(s, key).get("worn") == 0, 5, "take it off")
            wear["off"] = {"worn": item(s, key).get("worn"), "kit_tier": (s.get("gear") or {}).get(key)}
            pg.click(f"#shop-wear-{key}-1")
            s = P.wait(lambda s: item(s, key).get("worn") == 1, 5, "wear it again")
            wear["on"] = {"worn": item(s, key).get("worn"), "kit_tier": (s.get("gear") or {}).get(key)}
        fx["wear"] = wear
        chk["wear"] = {"ok": wear.get("off", {}).get("kit_tier") == 0 and wear.get("on", {}).get("kit_tier") == 1}
        s = close_shop(P)
        chk["card_stays"] = {"ok": s["phase"] == "tally" and bool(s.get("card"))}

        # Next: Boop wears it on stage 2
        if visible(pg, "#btn-range-next"):
            pg.click("#btn-range-next")
        else:
            pg.click("#btn-range-again")
        s = P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 20, "the next stage")
        P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 15, "the stage intro")
        time.sleep(1.2)
        P.shot("s2_hat")
        s = P.st()
        fx["s2"] = {"level": s["level"], "gear": s.get("gear"), "shown": s.get("gearShown")}
        chk["s2_hat"] = {"ok": key != "helmet" or bool((s.get("gearShown") or {}).get("helmet"))}
    except Exception:
        dump(P, "A")
        raise
    finally:
        b.close()


def play_b(pw: Any, base: str, w: int, h: int, mat: int, out: Path, res: dict[str, Any], errs: list[str]) -> None:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    # The save is set on a static page first (enter): its own errors (the browser's favicon request
    # there is a 404) are not the game's
    seeding = [True]
    pg.on("pageerror", lambda e: errs.append(f"B page error: {e}"))
    pg.on("console", lambda m: errs.append(f"B {m.text}") if m.type == "error" and not seeding[0] else None)
    P = Page(pg, out, f"{w}x{h}", res)
    chk = res["checks"]
    fx = res["facts"]
    try:
        enter(P, pg, base, mat, SAVE_B, seeding)
        P.wait(lambda s: s["levelsOpen"] >= 3 and s["money"] >= 7000, 10, "the save")
        # A page load with a save opens the newest open stage (stage 3), not stage 1 (the playtest of
        # 2026-12-08: a reload put the player back on stage 1)
        try:
            s = P.wait(lambda s: s["level"] == 2 and s["phase"] == "room", 10, "the newest open stage")
        except TimeoutError:
            s = P.st()
        fx["resume"] = {"level": s.get("level"), "levels_open": s.get("levelsOpen"), "phase": s.get("phase")}
        chk["resume"] = {"ok": s.get("level") == 2 and s.get("phase") == "room", **fx["resume"]}
        P.shot("resume_s3")
        P.cmd({"cmd": "range_level", "level": 2})
        P.wait(lambda s: s["phase"] == "room" and s["level"] == 2, 20, "stage 3")
        P.wait(lambda s: s.get("intro") in ("done", None, False, ""), 15, "the stage intro")
        time.sleep(1.0)
        s = open_shop(P, "#btn-range-shop")
        time.sleep(0.4)
        P.shot("shop_some")
        sl, cn, hm = item(s, "sling"), item(s, "cannon"), item(s, "helmet")
        now = s["launcher"]
        other = "cannon" if now == "sling" else "sling"
        fx["some"] = {"launcher": now, "sling": states(sl), "cannon": states(cn), "helmet": states(hm), "use": item(s, other).get("canUse"), "money_pill": text(pg, "#range-shop-money")}
        chk["some"] = {
            "ok": states(sl)[:2] == [[0, "owned"], [1, "on"]] and cn.get("locked") is False and states(cn)[0] == [1, "on"]
            and item(s, other).get("canUse") is True and item(s, now).get("inUse") is True and fx["some"]["money_pill"] == "$70",
        }
        # Use the other launcher
        pg.click(f"#shop-use-{other}")
        s = P.wait(lambda s: s["launcher"] == other and item(s, other).get("inUse"), 10, "the other launcher")
        time.sleep(0.6)
        P.shot("shop_use")
        chk["use"] = {"ok": s["launcher"] == other}
        # Fit the Sling's first tier, then the Thick Band again: the tier marks follow
        pg.click("#shop-wear-sling-0")
        s = P.wait(lambda s: item(s, "sling").get("worn") == 0, 5, "fit the Sling")
        time.sleep(0.4)
        t0 = (s.get("launcherTier") or {}).get("sling")
        pg.click("#shop-wear-sling-1")
        s = P.wait(lambda s: item(s, "sling").get("worn") == 1, 5, "fit the Thick Band")
        time.sleep(0.4)
        t1 = (s.get("launcherTier") or {}).get("sling")
        fx["fit"] = {"tier_marks": [t0, t1]}
        chk["fit"] = {"ok": t0 == 0 and t1 == 1}
        s = close_shop(P)
        chk["b_escape"] = {"ok": not shop(s).get("open")}
    except Exception:
        dump(P, "B")
        raise
    finally:
        b.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--material", type=int, default=2)
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_shop")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.split("x"))
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": MATERIALS[args.material], "shots": {}, "checks": {}, "facts": {}}
    errs: list[str] = []
    for name, play in (("A", play_a), ("B", play_b)):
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
    print("SHOP SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
