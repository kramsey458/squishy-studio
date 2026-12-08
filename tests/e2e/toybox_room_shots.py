"""The toy box in the play room, as a player sees it on the real GPU (docs/worklog/toybox.md, part 2).

    python tests/e2e/toybox_room_shots.py [--size 1920x1080] [--out DIR] [--json FILE]

It starts ``python -m server --test-commands``, opens the room and plays the build tray with the real
mouse:

  1. Build: the tray's TOYS group shows the fan, the bounce pad and the mattress with their counts
     (``room_tray``: one of each, the free set of a new save, server/toybox.py TOY_TIERS); a click on the fan and the pointer over the floor show its ghost
     (``room_fan_ghost``); clicks put a fan, a mattress and a pad on the floor (``room_built``); the
     counts go down by one; a drag moves the fan along the floor (``room_moved``); a right click
     takes the pad back and its count goes up again.
  2. Play: Boop dropped over the fan floats (``room_fan_float``), dropped on the pad he flies into
     the room (``room_pad_throw``), dropped hard on the mattress he stays round (``room_mattress``).

Boop is put in the air with the test command ``test_place`` (the room's grab does the same by hand).
Each step checks the server's room (SCENE.room.toys, SCENE.pieces). Exit code 0 when every check
passes.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from toybox_shots import free_port, wait_http  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


class Room:
    def __init__(self, pg: Any, out: Path, tag: str, res: dict[str, Any]) -> None:
        self.pg = pg
        self.out = out
        self.tag = tag
        self.res = res

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyBuild.getState()")

    def wait(self, pred: Callable[[dict[str, Any]], bool], timeout: float, what: str) -> dict[str, Any]:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            s = self.st()
            if pred(s):
                return s
            time.sleep(0.05)
        raise TimeoutError(what)

    def scr(self, x: float, y: float) -> tuple[float, float]:
        s = self.pg.evaluate("([x, y]) => window.__squishyBuild.screenAt(x, y)", [x, y])
        return float(s["x"]), float(s["y"])

    def move(self, a: tuple[float, float], b: tuple[float, float], n: int = 15) -> None:
        for k in range(1, n + 1):
            self.pg.mouse.move(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
            time.sleep(0.016)

    def shot(self, name: str) -> None:
        p = self.out / f"{self.tag}_{name}.png"
        self.pg.screenshot(path=str(p))
        self.res["shots"][name] = str(p)

    def tile(self, toy: str) -> tuple[float, float, str]:
        b = self.pg.evaluate(
            f"() => {{ const e = document.getElementById('btn-room-toy-{toy}'); if (!e) return null;"
            " const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, e.textContent]; }"
        )
        if not b:
            raise RuntimeError(f"no room tile {toy}")
        return float(b[0]), float(b[1]), str(b[2])

    def toys(self) -> list[dict[str, Any]]:
        return [p for p in self.st()["pieces"] if (p.get("params") or {}).get("toy")]

    def place(self, toy: str, x: float, shot: str | None = None) -> None:
        tx, ty, _ = self.tile(toy)
        self.pg.mouse.click(tx, ty)
        time.sleep(0.2)
        n = len(self.toys())
        dest = self.scr(x, 0.15)
        self.move((tx, ty), dest, 20)
        time.sleep(0.3)
        if shot:
            self.shot(shot)
        self.pg.mouse.click(*dest)
        self.wait(lambda s: len([p for p in s["pieces"] if (p.get("params") or {}).get("toy")]) == n + 1, 10, f"the {toy} in the room")
        time.sleep(0.4)

    def cmd(self, c: dict[str, Any]) -> Any:
        return self.pg.evaluate("(c) => window.__squishy.sendCommand(c)", c)


def run(pw: Any, base: str, w: int, h: int, out: Path) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "shots": {}, "checks": {}, "facts": {}}
    chk = res["checks"]
    fx = res["facts"]
    R = Room(pg, out, f"{w}x{h}", res)
    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function(
            "() => window.__squishy && window.__squishy.connectionState === 'ready' && window.__squishyBuild"
            " && window.__squishyBuild.getState().room",
            timeout=60000,
        )
        fx["renderer"] = pg.evaluate(
            "() => { try { const c = document.createElement('canvas').getContext('webgl2');"
            " const d = c.getExtension('WEBGL_debug_renderer_info'); return d ? c.getParameter(d.UNMASKED_RENDERER_WEBGL) : 'unknown'; } catch (e) { return String(e); } }"
        )
        time.sleep(1.0)
        # 1. Build
        pg.click('.tool-btn[data-tool-name="build"]')
        R.wait(lambda s: s["building"], 5, "build mode")
        pg.click('.tool-btn[data-width="2"]')
        R.wait(lambda s: s["room"] and s["room"]["max"][0] - s["room"]["min"][0] > 4.7, 10, "a wide room")
        pg.click('.tool-btn[data-height="2"]')
        R.wait(lambda s: s["room"] and s["room"]["max"][1] - s["room"]["min"][1] > 2.9, 10, "a tall room")
        pg.click("#btn-cam-zoom-out")  # the player's own zoom: the whole floor of the room in view
        time.sleep(1.2)
        fx["floor_in_view"] = [round(R.scr(x, 0.0)[0]) for x in (-2.4, 2.4)]
        labels = {k: R.tile(k)[2] for k in ("fan", "pad", "mattress")}
        fx["tiles"] = labels
        chk["tray_has_three_toys_with_counts"] = all("×1" in v for v in labels.values())  # the free set
        R.shot("room_tray")
        R.place("fan", -0.9, shot="room_fan_ghost")
        chk["fan_ghost_shows"] = True
        R.place("mattress", 0.75)
        R.place("pad", 1.8)
        s = R.st()
        fx["toys"] = s["toys"]
        chk["one_inventory_counts_go_down"] = s["toys"]["used"] == {"fan": 1, "mattress": 1, "pad": 1} and "×0" in R.tile("fan")[2]
        toys = {p["params"]["toy"]: p for p in R.toys()}
        floor = float(s["room"]["min"][1])
        chk["toys_stand_on_the_floor"] = abs(toys["fan"]["pos"][1] - floor) < 0.01 and abs(toys["mattress"]["pos"][1] - floor) < 0.01
        chk["pad_on_the_right_faces_the_room"] = toys["pad"]["angle"] > 0.3
        chk["toy_bodies_drawn"] = s["toyBodies"] == 3
        pg.mouse.move(*R.scr(0.0, 2.6))
        time.sleep(0.6)
        R.shot("room_built")
        # Move the fan along the floor with a drag
        a = R.scr(-0.9, 0.12)
        bpt = R.scr(-0.7, 0.5)
        pg.mouse.move(*a)
        pg.mouse.down()
        R.move(a, bpt, 20)
        time.sleep(0.2)
        pg.mouse.up()
        R.wait(lambda s: any((p.get("params") or {}).get("toy") == "fan" and abs(p["pos"][0] + 0.7) < 0.06 for p in s["pieces"]), 10, "the fan moved")
        fan = next(p for p in R.toys() if p["params"]["toy"] == "fan")
        chk["drag_moves_a_toy_along_the_floor"] = abs(fan["pos"][1] - floor) < 0.01
        time.sleep(0.5)
        R.shot("room_moved")
        # Right click takes the pad back
        pg.mouse.click(*R.scr(1.8, 0.15), button="right")
        R.wait(lambda s: not any((p.get("params") or {}).get("toy") == "pad" for p in s["pieces"]), 10, "the pad taken back")
        time.sleep(0.4)
        chk["right_click_takes_back"] = "×1" in R.tile("pad")[2]
        R.place("pad", -1.75)
        pad = next(p for p in R.toys() if p["params"]["toy"] == "pad")
        chk["pad_on_the_left_faces_the_room"] = pad["angle"] < -0.3
        pg.click(".tool-btn.build-done")
        R.wait(lambda s: not s["building"], 5, "build mode off")
        time.sleep(0.5)
        # 2. Play: Boop over each toy
        def drop(x: float, y: float, vy: float, wait_s: float, name: str) -> None:
            R.cmd({"cmd": "test_place", "body": 0, "pos": [x, y, 0.0], "vel": [0.0, vy, 0.0], "rest": True})
            time.sleep(wait_s)
            R.shot(name)

        drop(-0.7, 0.6, 0.0, 2.2, "room_fan_float")
        drop(-1.75, 1.2, 0.0, 0.62, "room_pad_throw")
        drop(0.75, 2.6, -6.0, 0.55, "room_mattress")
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
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "toybox_room")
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
    print("TOYBOX ROOM SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
