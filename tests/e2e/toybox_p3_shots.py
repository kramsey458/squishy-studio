"""The spring, the balloons and the rocket, as a player sees them on the real GPU (docs/worklog/toybox.md, part 3).

    python tests/e2e/toybox_p3_shots.py [--size 1920x1080] [--out DIR] [--json FILE]

It starts ``python -m server --test-commands`` and plays with the real mouse and keys. The free set
of a new save has no balloons and no rocket (server/toybox.py TOY_TIERS): the page starts with a
save of $400 and no toys, and the player buys them first.

  0. The Range's Shop: the Toys shelves; a click buys the balloons, a click buys the rocket
     (``p3_shop_bought``). "‹ Room" goes back to the room.
  1. The room: the tray's TOYS group shows the spring, the balloons and the rocket (``p3_room_tray``);
     a click puts a spring on the floor; Boop dropped on it goes straight up (``p3_room_spring``).
     A click on the balloons ties them to his hand: he floats (``p3_room_balloons``), then they pop
     and he falls (``p3_room_pop``). A click on the rocket straps it on his back
     (``p3_room_rocket``); the F key starts its burn (``p3_room_burn``).
  2. The Range, stage 4: the tray has six toys (``p3_s4_tray``); a click on the rocket puts it in the
     pack, and it shows on Boop before the pull (``p3_s4_packed``); in the air the F key starts the
     burn (``p3_s4_burn``), and the run ends (``p3_s4_tally``). The balloons in the pack
     (``p3_s4_balloons``) show in the air (``p3_s4_float``).

Boop is put in the air in the room with the test command ``test_place`` (the room's grab does the
same by hand). Exit code 0 when every check passes.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from toybox_room_shots import Room  # noqa: E402
from toybox_shots import S4_KIT, Page, free_port, wait_http  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
# A save with money and no toys (client/src/range_mode.js SAVE_KEY, server/range_wallet.py to_json)
SAVE = {
    "wallet": {
        "format": "squishy-range-wallet", "version": 1, "cents": 40000, "earned_cents": 40000, "spent_cents": 0,
        "progress": {"kit": {}, "cleared": {}, "runs": 0},
    },
}
SEED_JS = "(v) => { try { if (!localStorage.getItem('squishy_range_v1')) localStorage.setItem('squishy_range_v1', v); } catch (e) {} }"


def toy_level(s: dict[str, Any], key: str) -> int:
    for c in ((s.get("shop") or {}).get("model") or {}).get("classes") or []:
        for it in c.get("items") or []:
            if it.get("key") == key:
                return int(it.get("owned") or 0)
    return -1


def run(pw: Any, base: str, w: int, h: int, out: Path) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    ctx = b.new_context(viewport={"width": w, "height": h})
    ctx.add_init_script(f"({SEED_JS})({json.dumps(json.dumps(SAVE))})")
    pg = ctx.new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "shots": {}, "checks": {}, "facts": {}}
    chk = res["checks"]
    fx = res["facts"]
    tag = f"{w}x{h}"
    R = Room(pg, out, tag, res)
    P = Page(pg, out, tag, res)
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function(
            "() => window.__squishy && window.__squishy.connectionState === 'ready' && window.__squishyBuild"
            " && window.__squishyBuild.getState().room",
            timeout=60000,
        )
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        fx["renderer"] = rend
        chk["real_gpu"] = not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))
        time.sleep(1.0)
        # 0. The Shop: buy the balloons and the rocket
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")
        time.sleep(1.0)
        pg.click("#btn-range-shop")
        s0 = P.wait(lambda s: bool((s.get("shop") or {}).get("open")), 5, "the Shop")
        fx["shop_start"] = {"money": s0.get("money"), "balloons": toy_level(s0, "balloons"), "rocket": toy_level(s0, "rocket")}
        pg.click("#shop-buy-balloons")
        P.wait(lambda s: toy_level(s, "balloons") == 1, 5, "the balloons bought")
        pg.click("#shop-buy-rocket")
        s1 = P.wait(lambda s: toy_level(s, "rocket") == 1, 5, "the rocket bought")
        time.sleep(0.8)
        P.shot("p3_shop_bought")
        fx["shop_end"] = {"money": s1.get("money"), "pill": s1.get("pill")}
        chk["shop_buys_the_toys"] = s0.get("money") == 40000 and s1.get("money") == 40000 - 9000 - 23000
        pg.keyboard.press("Escape")
        P.wait(lambda s: not (s.get("shop") or {}).get("open"), 5, "the Shop closes")
        pg.click("#btn-range-back")
        P.wait(lambda s: not s["on"], 10, "the room")
        time.sleep(1.5)
        # 1. The room
        pg.click('.tool-btn[data-tool-name="build"]')
        R.wait(lambda s: s["building"], 5, "build mode")
        pg.click('.tool-btn[data-width="2"]')
        R.wait(lambda s: s["room"] and s["room"]["max"][0] - s["room"]["min"][0] > 4.7, 10, "a wide room")
        pg.click('.tool-btn[data-height="2"]')
        R.wait(lambda s: s["room"] and s["room"]["max"][1] - s["room"]["min"][1] > 2.9, 10, "a tall room")
        pg.click("#btn-cam-zoom-out")
        time.sleep(1.2)
        fx["tiles"] = {k: R.tile(k)[2] for k in ("spring", "balloons", "rocket")}
        chk["room_tray_has_part_3_toys"] = "Spring" in fx["tiles"]["spring"] and "×" not in fx["tiles"]["spring"]
        R.shot("p3_room_tray")
        R.place("spring", 0.6)
        sp = next(p for p in R.toys() if p["params"]["toy"] == "spring")
        chk["room_spring_flat_on_the_floor"] = sp["kind"] == "pad" and abs(sp["angle"]) < 1e-6
        # Out of the build: Boop dropped on the spring goes straight up
        pg.click(".tool-btn.build-done")
        R.wait(lambda s: not s["building"], 5, "build mode off")
        R.cmd({"cmd": "test_place", "body": 0, "pos": [0.6, 1.6, 0.0], "vel": [0.0, -2.0, 0.0], "rest": True})
        time.sleep(0.75)
        R.shot("p3_room_spring")
        time.sleep(1.5)
        # Balloons: a click on the tile ties them to his hand (out of the build, he floats)
        pg.click('.tool-btn[data-tool-name="build"]')
        R.wait(lambda s: s["building"], 5, "build mode")
        tx, ty, _ = R.tile("balloons")
        R.cmd({"cmd": "test_place", "body": 0, "pos": [-1.2, 0.3, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True})
        time.sleep(0.8)
        pg.mouse.click(tx, ty)
        s = R.wait(lambda s: (s.get("toys") or {}).get("body", {}).get("balloons") == "lift", 5, "the balloons on him")
        pg.click(".tool-btn.build-done")
        R.wait(lambda s: not s["building"], 5, "build mode off")
        time.sleep(1.4)
        chk["room_balloons_drawn"] = bool(R.st()["bodyToys"]["balloons"])
        R.shot("p3_room_balloons")
        R.wait(lambda s: (s.get("toys") or {}).get("body", {}).get("balloons") == "", 6, "the pop")
        time.sleep(0.12)
        chk["room_pop_shreds"] = bool(R.st()["bodyToys"]["shreds"])
        R.shot("p3_room_pop")
        time.sleep(1.6)
        # Rocket: strap it on, then F
        pg.click('.tool-btn[data-tool-name="build"]')
        R.wait(lambda s: s["building"], 5, "build mode")
        R.cmd({"cmd": "test_place", "body": 0, "pos": [-1.4, 0.3, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True})
        tx, ty, _ = R.tile("rocket")
        pg.mouse.click(tx, ty)
        R.wait(lambda s: (s.get("toys") or {}).get("body", {}).get("rocket") == "ready", 5, "the rocket on him")
        pg.click(".tool-btn.build-done")
        R.wait(lambda s: not s["building"], 5, "build mode off")
        time.sleep(1.0)
        chk["room_rocket_drawn"] = bool(R.st()["bodyToys"]["rocket"])
        R.shot("p3_room_rocket")
        pg.mouse.move(w * 0.5, h * 0.3)
        pg.keyboard.press("f")
        R.wait(lambda s: (s.get("toys") or {}).get("body", {}).get("rocket") == "burn", 3, "the burn")
        time.sleep(0.2)
        chk["room_burn_flame"] = bool(R.st()["bodyToys"]["flame"])
        R.shot("p3_room_burn")
        time.sleep(1.5)

        # 2. The Range, stage 4
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")
        P.stage(3, "sling", S4_KIT)
        t = P.tb()
        keys = [q["key"] for q in t["tray"]["tiles"]]
        chk["range_tray_six_toys"] = keys == ["fan", "pad", "mattress", "spring", "balloons", "rocket"]
        P.shot("p3_s4_tray")
        tx, ty = P.tile("rocket")
        pg.mouse.click(tx, ty)
        P.wait(lambda s: "rocket" in ((s["toybox"]["build"] or {}).get("pack") or []), 5, "the rocket in the pack")
        time.sleep(0.8)
        chk["range_rocket_shows_before_the_pull"] = bool(P.st()["bodyToys"]["rocket"])
        P.shot("p3_s4_packed")
        # The pull, then F at 0.8 s in the air
        sp_ = P.sp()
        x0, y0 = float(sp_["boop"]["x"]), float(sp_["boop"]["y"])
        L = 0.35 * float(sp_["dragPx"])
        a = math.radians(40.0)
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        P.move(x0, y0, x0 - math.cos(a) * L, y0 + math.sin(a) * L)
        time.sleep(0.4)
        pg.mouse.up()
        P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
        time.sleep(0.75)
        pg.keyboard.press("f")
        time.sleep(0.18)
        chk["range_burn_flame"] = bool(P.st()["bodyToys"]["flame"])
        P.shot("p3_s4_burn")
        s = P.wait(lambda s: s["phase"] == "tally" and s.get("lastRun"), 60, "the run's end")
        fx["s4_rocket_run"] = {k: (s.get("lastRun") or {}).get(k) for k in ("result", "why", "part")}
        time.sleep(0.8)
        P.shot("p3_s4_tally")
        P.cmd({"cmd": "range_again"})
        P.wait(lambda s: s["phase"] == "room", 10, "Again")
        time.sleep(1.0)
        # The balloons in the pack instead of the rocket
        tx, ty = P.tile("rocket")
        pg.mouse.click(tx, ty)
        tx, ty = P.tile("balloons")
        pg.mouse.click(tx, ty)
        P.wait(lambda s: ((s["toybox"]["build"] or {}).get("pack") or []) == ["balloons"], 5, "the balloons in the pack")
        time.sleep(0.8)
        chk["range_balloons_show_before_the_pull"] = bool(P.st()["bodyToys"]["balloons"])
        P.shot("p3_s4_balloons")
        run = P.pull_fire(0.35, 40.0, mid_shot="p3_s4_float", mid_s=1.6)
        fx["s4_balloon_run"] = {k: run.get(k) for k in ("result", "why", "part")}
        chk["no_console_errors"] = not errs
        fx["errors"] = errs[:8]
    except Exception as e:  # noqa: BLE001
        chk["ran_to_the_end"] = False
        fx["error"] = repr(e)
        fx["errors"] = errs[:8]
        try:
            R.shot("error")
        except Exception:  # noqa: BLE001
            pass
    finally:
        b.close()
    res["ok"] = bool(chk) and all(chk.values())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "toybox_p3")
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
    print("TOYBOX PART 3 SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
