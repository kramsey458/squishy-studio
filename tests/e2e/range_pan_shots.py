"""The pan left and right and the aim gauge, as a player sees them on the real GPU (docs/RANGE.md section 8).

    python tests/e2e/range_pan_shots.py [--size 1920x1080] [--material 2] [--out DIR] [--json FILE] [--baseline]

It starts ``python -m server``, enters the play room, picks a material (default 2, rubber) and
enters the Range by its button (the Room entry), then, on stage 1 with the sling:

  1. before the aim: holds D (then A), drags in open space, holds the right edge tab, and uses "Back
     to Boop" (``room_start``, ``room_keys_right``, ``room_drag``);
  2. during the aim: pulls Boop back (0.8 at 35 deg), holds D, lets D go and fires
     (``aim_pan``): the pull and the angle must not change, and the server launches them;
  3. after the run (Boop has stopped, the run card shows): holds a key toward the side with more
     stage and the other back, drags in open space, holds an edge tab, and uses "Back to Boop"
     (``tally_start``, ``tally_look``, ``tally_panned``, ``tally_home``); then looks away again and
     presses Space: the view comes back and the card stays (``tally_space_before``,
     ``tally_space_home``; the card's keys read R and Enter while the look is away);
  4. in flight: holds D: no look (the camera follows Boop);
  5. stage 6 (36 m): the edge tab at its start view, and both tabs half way (``s6_start``,
     ``s6_tab_right``);
  6. the aim gauge: a last shot, Again, then three pulls at three angles with the sling (stage 1) and
     the cannon (stage 3), at the start zoom and at the widest zoom (``gauge_LAUNCHER_ZOOM_N``).

Each move is sampled (the camera's place, distance, fov and roll): a pan moves only the centre, one
way while it is held, and settles with no turn back. ``--baseline`` measures steps 1 to 3 only and
passes on any result: for a page before the pan (the "why" of 2026-12-08). Exit code 0 when every
check passes. For a real GPU with no window (the Mac lab), run it with the Playwright stand-in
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
sys.path.insert(0, str(REPO))

from server import range_levels as rl  # noqa: E402

MATERIALS = {0: "jelly", 1: "gummy", 2: "rubber", 3: "dough"}
SLING_KIT = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0}
CANNON_KIT = {"sling": 1, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0}
# The gauge's pulls: (pull, angle deg) for each launcher, in its own aim range
GAUGE_AIMS = {"sling": [(0.35, 15.0), (0.7, 45.0), (1.0, 75.0)], "cannon": [(0.35, -15.0), (0.7, 15.0), (1.0, 40.0)]}
GHOST_SHOT = {"sling": (0.7, 35.0), "cannon": (0.7, 20.0)}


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


def smooth(samples: list[dict[str, Any]], way: int) -> dict[str, Any]:
    """A pan's samples: it moves only the centre (no zoom, fov or roll), one way (``way``: -1 left,
    1 right, 0 any), with no turn back.

    After the run only the look's own samples count (``look``): when the look is back home, the
    follow goes on after Boop, and Boop can still move under the card (a bounce off the door, his
    reflexes). That move is the follow's, not a turn of the look (the playtest of 2026-12-08)."""
    samples = [q for q in samples if q.get("phase") != "tally" or q.get("look", True)]
    xs = [float(q["x"]) for q in samples]
    zs = [float(q["z"]) for q in samples]
    fovs = [float(q["fov"]) for q in samples]
    rolls = [abs(float(q["roll"])) for q in samples]
    steps = [b - a for a, b in zip(xs, xs[1:])]
    if way == 0 and steps:
        big = max(steps, key=abs)
        way = 1 if big > 0 else -1
    back = sum(1 for d in steps if d * way < -1e-4)
    out = {
        "n": len(samples),
        "dx": round(xs[-1] - xs[0], 3) if xs else 0.0,
        "z_span": round(max(zs) - min(zs), 6) if zs else 0.0,
        "fov_span": round(max(fovs) - min(fovs), 6) if fovs else 0.0,
        "roll_max": round(max(rolls), 6) if rolls else 0.0,
        "turn_backs": back,
    }
    out["ok"] = len(samples) >= 5 and out["z_span"] < 1e-4 and out["fov_span"] < 1e-6 and out["roll_max"] < 1e-6 and back == 0
    return out


class Page:
    def __init__(self, pg: Any, out: Path, tag: str, res: dict[str, Any]) -> None:
        self.pg = pg
        self.out = out
        self.tag = tag
        self.res = res

    def st(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.getState()")

    def sp(self) -> dict[str, Any]:
        return self.pg.evaluate("() => window.__squishyRange.screenPoints()")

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
        self.wait(lambda s: s["phase"] == "room" and s["level"] == index and s["launcher"] == launcher and not s.get("card"),
                  20, f"stage {index + 1}")
        self.wait(lambda s: s.get("intro") in ("done", None, False, ""), 10, "the stage intro")
        time.sleep(1.0)

    def move(self, x0: float, y0: float, x1: float, y1: float, n: int = 15) -> None:
        for k in range(1, n + 1):
            self.pg.mouse.move(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
            time.sleep(0.016)

    def shot(self, name: str) -> None:
        p = self.out / f"{self.tag}_{name}.png"
        self.pg.screenshot(path=str(p))
        self.res["shots"][name] = str(p)

    def sampling(self, on: bool) -> list[dict[str, Any]]:
        if on:
            self.pg.evaluate("() => window.__squishyRange.startSampling()")
            return []
        return self.pg.evaluate("() => window.__squishyRange.stopSampling()") or []

    def cx(self) -> float:
        return float(self.st()["frame"]["cx"])

    def settle(self, timeout: float = 4.0) -> None:
        """Wait until the view stands still (its centre moves under 1 mm in 0.3 s)."""
        t0 = time.monotonic()
        last = self.cx()
        while time.monotonic() - t0 < timeout:
            time.sleep(0.3)
            now = self.cx()
            if abs(now - last) < 1e-3:
                return
            last = now

    def hold_key(self, key: str, secs: float, after: float = 1.0) -> dict[str, Any]:
        """Hold a key; the view's move while held and as it settles."""
        x0 = self.cx()
        self.sampling(True)
        self.pg.keyboard.down(key)
        time.sleep(secs)
        self.pg.keyboard.up(key)
        time.sleep(after)
        sm = smooth(self.sampling(False), 1 if key in ("KeyD", "ArrowRight") else -1)
        return {"key": key, "secs": secs, "dcx": round(self.cx() - x0, 3), "smooth": sm}

    def open_point(self, avoid: list[tuple[float, float]], w: int, h: int) -> tuple[float, float]:
        """A point of open space on the canvas (no card, button or tab; 180 px or more from ``avoid``)."""
        for fx, fy in ((0.5, 0.32), (0.4, 0.3), (0.62, 0.36), (0.3, 0.45), (0.7, 0.5), (0.5, 0.55)):
            x, y = fx * w, fy * h
            on = self.pg.evaluate("([x, y]) => { const e = document.elementFromPoint(x, y); return !!e && e.tagName === 'CANVAS'; }", [x, y])
            if on and all(math.hypot(x - ax, y - ay) >= 180 for ax, ay in avoid):
                return x, y
        return 0.5 * w, 0.3 * h

    def drag_open(self, dx: float, w: int, h: int) -> dict[str, Any]:
        sp = self.sp()
        x, y = self.open_point([(sp["boop"]["x"], sp["boop"]["y"]), (sp["launcher"]["x"], sp["launcher"]["y"])], w, h)
        x0 = self.cx()
        self.sampling(True)
        self.pg.mouse.move(x, y)
        self.pg.mouse.down()
        self.move(x, y, x + dx, y, 20)
        self.pg.mouse.up()
        time.sleep(0.8)
        sm = smooth(self.sampling(False), -1 if dx > 0 else 1)
        return {"from_px": [round(x), round(y)], "drag_px": dx, "dcx": round(self.cx() - x0, 3), "smooth": sm}

    def tabs(self) -> dict[str, Any]:
        t = self.st().get("tabs")
        if t is not None:
            return t
        return {"none": True, "dom": self.pg.evaluate("() => !!document.getElementById('range-pan-left')")}

    def hold_tab(self, side: str, secs: float) -> dict[str, Any]:
        r = self.pg.evaluate(f"() => {{ const e = document.getElementById('range-pan-{side}'); if (!e) return null; "
                             "const b = e.getBoundingClientRect(); return [b.left + b.width / 2, b.top + b.height / 2, getComputedStyle(e).opacity]; }")
        if not r:
            return {"side": side, "ok": False, "why": "no tab"}
        x0 = self.cx()
        self.sampling(True)
        self.pg.mouse.move(r[0], r[1])
        self.pg.mouse.down()
        time.sleep(secs)
        self.pg.mouse.up()
        time.sleep(1.0)
        sm = smooth(self.sampling(False), -1 if side == "left" else 1)
        return {"side": side, "at_px": [round(r[0]), round(r[1])], "opacity": r[2], "dcx": round(self.cx() - x0, 3), "smooth": sm}

    def home(self) -> dict[str, Any]:
        vis = self.pg.evaluate("() => { const b = document.getElementById('btn-range-home'); return !!b && !b.hidden; }")
        if vis:
            self.pg.click("#btn-range-home")
        time.sleep(1.5)
        s = self.st()
        return {"button_shown": bool(vis), "plan_away": (s.get("plan") or {}).get("away"), "look": s.get("look")}

    def pull(self, pull: float, angle: float) -> dict[str, Any]:
        """Press on Boop and drag back to ``pull`` at ``angle`` deg; the button stays down."""
        sp = self.sp()
        x0, y0 = float(sp["boop"]["x"]), float(sp["boop"]["y"])
        L = pull * float(sp["dragPx"])
        a = math.radians(angle)
        ex, ey = x0 - math.cos(a) * L, y0 + math.sin(a) * L
        self.pg.mouse.move(x0, y0)
        self.pg.mouse.down()
        self.move(x0, y0, ex, ey)
        time.sleep(0.5)
        return {"from_px": [round(x0, 1), round(y0, 1)], "to_px": [round(ex, 1), round(ey, 1)]}

    def let_go(self) -> None:
        self.pg.keyboard.press("Escape")
        time.sleep(0.1)
        self.pg.mouse.up()
        time.sleep(0.3)

    def fire(self, pull: float, angle: float) -> dict[str, Any]:
        """A real shot: the drag, the release, the run to its end. Returns the aim at the release and the server's launch."""
        self.pull(pull, angle)
        a = self.st().get("aim") or {}
        self.pg.mouse.up()
        self.wait(lambda s: s["phase"] in ("flight", "tally"), 10, "the launch")
        s = self.wait(lambda s: s["phase"] == "tally" and s.get("lastRun"), 60, "the run's end")
        launch = (s.get("lastRun") or {}).get("launch") or {}
        return {"aim": a, "launch": {"angle_deg": launch.get("angle_deg"), "pull": launch.get("pull")}}


def run(pw: Any, base: str, w: int, h: int, mat: int, out: Path, baseline: bool) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": MATERIALS[mat], "baseline": baseline, "shots": {}, "checks": {}, "facts": {}}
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
        if P.st().get("on"):
            P.cmd({"cmd": "range", "on": False})
            P.wait(lambda s: not s["on"], 15, "the Room")
            time.sleep(1.0)
        pg.click(f'#preset-bar [data-preset-id="{mat}"]')
        time.sleep(1.5)
        pg.click("#btn-range")
        P.wait(lambda s: s["on"] and s["phase"] == "room", 20, "the Range")

        # 1. Before the aim: stage 1, the sling, at its start view
        P.stage(0, "sling", SLING_KIT)
        r1: dict[str, Any] = {"tabs_start": P.tabs(), "frame": P.st()["frame"]}
        P.shot("room_start")
        r1["key_right"] = P.hold_key("KeyD", 1.0)
        r1["tabs_after_right"] = P.tabs()
        P.shot("room_keys_right")
        r1["key_left"] = P.hold_key("KeyA", 1.5)
        r1["tabs_after_left"] = P.tabs()
        r1["drag"] = P.drag_open(-300.0, w, h)
        P.shot("room_drag")
        r1["home_text"] = pg.evaluate("() => document.getElementById('btn-range-home')?.innerText || ''")
        r1["home"] = P.home()
        if not baseline:
            r1["tab_right"] = P.hold_tab("right", 0.8)
            r1["home_after_tab"] = P.home()
        fx["room"] = r1

        # 2. During the aim: keys pan, the pull stays; then the launch
        P.stage(0, "sling", SLING_KIT)
        P.pull(0.8, 35.0)
        a0 = P.st().get("aim") or {}
        r2: dict[str, Any] = {"aim_before": a0}
        r2["key_right"] = P.hold_key("KeyD", 1.0, 0.8)
        s = P.st()
        a1 = s.get("aim") or {}
        r2["aim_after"] = a1
        r2["tabs"] = P.tabs()
        r2["gauge"] = s.get("gauge")
        P.shot("aim_pan")
        P.pg.mouse.up()
        P.wait(lambda s: s["phase"] in ("flight", "tally"), 10, "the launch")
        st = P.wait(lambda s: s["phase"] == "tally" and s.get("lastRun"), 60, "the run's end")
        ln = (st.get("lastRun") or {}).get("launch") or {}
        r2["launch"] = {"angle_deg": ln.get("angle_deg"), "pull": ln.get("pull")}
        fx["aim"] = r2

        # 3. After the run: Boop has stopped and the run card shows
        P.settle()
        r3: dict[str, Any] = {"tabs_start": P.tabs(), "card": bool(P.st().get("card"))}
        P.shot("tally_start")
        # Toward the side with more stage (a tab shows there; on the baseline: right), then back
        ts = r3["tabs_start"]
        first, second = ("KeyA", "KeyD") if ts.get("left") and not ts.get("right") else ("KeyD", "KeyA")
        r3["key_first"] = P.hold_key(first, 1.0)
        P.shot("tally_look")
        r3["key_back"] = P.hold_key(second, 1.5)
        r3["drag"] = P.drag_open(300.0 if first == "KeyA" else -300.0, w, h)
        r3["tabs_panned"] = P.tabs()
        r3["home_text"] = pg.evaluate("() => document.getElementById('btn-range-home')?.innerText || ''")
        P.shot("tally_panned")
        r3["home"] = P.home()
        P.shot("tally_home")
        if not baseline:
            tb = P.tabs()
            side = "left" if tb.get("left") else "right" if tb.get("right") else None
            r3["tab"] = P.hold_tab(side, 0.8) if side else {"ok": False, "why": "no tab shown after the run"}
            r3["home_after_tab"] = P.home()
            # Space after a look away brings the view back and keeps the card: one key, one meaning
            # (the playtest of 2026-12-08: Space under a panned card started the next stage)
            s0 = P.st()
            r3["space_look"] = P.hold_key(first, 1.0)
            keys = pg.evaluate("() => [...document.querySelectorAll('#range-card kbd')].filter((k) => k.offsetParent).map((k) => k.innerText)")
            away = P.st()
            P.shot("tally_space_before")
            pg.keyboard.press("Space")
            time.sleep(1.5)
            s1 = P.st()
            P.shot("tally_space_home")
            r3["space"] = {"away_before": (away.get("tabs") or {}).get("lookAway"), "home_key": (away.get("tabs") or {}).get("homeKey"),
                           "card_keys_away": keys, "phase": s1["phase"], "level": [s0.get("level"), s1.get("level")],
                           "look_active": (s1.get("look") or {}).get("active"), "card": bool(s1.get("card"))}
        r3["card_after"] = bool(P.st().get("card"))
        fx["tally"] = r3

        if not baseline:
            # 4. In flight: the camera follows Boop, the keys do not look
            pg.keyboard.press("KeyR")
            P.wait(lambda s: s["phase"] == "room", 10, "Again")
            time.sleep(1.0)
            P.pull(0.6, 30.0)
            pg.mouse.up()
            P.wait(lambda s: s["phase"] == "flight", 10, "the launch")
            pg.keyboard.down("KeyD")
            looks = []
            t0 = time.monotonic()
            while time.monotonic() - t0 < 0.8:
                q = P.st()
                if q["phase"] == "flight":
                    looks.append(bool((q.get("look") or {}).get("active")))
                time.sleep(0.05)
            pg.keyboard.up("KeyD")
            fx["flight"] = {"samples": len(looks), "look_active": any(looks)}
            P.wait(lambda s: s["phase"] == "tally", 60, "the run's end")

            # 5. Stage 6: the edge tabs at its start view and half way
            lv6 = rl.LEVELS[5]
            kit6 = {**SLING_KIT, **(lv6["tests"].get("kit") or {})}
            P.stage(5, lv6["tests"]["clear"][0], kit6)
            r5: dict[str, Any] = {"tabs_start": P.tabs()}
            P.shot("s6_start")
            r5["tab_right"] = P.hold_tab("right", 0.9)
            r5["tabs_half"] = P.tabs()
            P.shot("s6_tab_right")
            r5["home"] = P.home()
            fx["s6"] = r5

            # 6. The aim gauge: a last shot (its ghost), Again, three pulls at the start zoom and the widest
            rows = []
            for launcher, index, kit in (("sling", 0, SLING_KIT), ("cannon", 2, CANNON_KIT)):
                P.stage(index, launcher, kit)
                shot = P.fire(*GHOST_SHOT[launcher])
                pg.keyboard.press("KeyR")
                P.wait(lambda s: s["phase"] == "room" and not s.get("card"), 10, "Again")
                time.sleep(1.2)
                ghost = P.st().get("ghost") or {}
                for zoom in ("start", "wide"):
                    if zoom == "wide":
                        sp = P.sp()
                        pg.mouse.move(float(sp["boop"]["x"]), float(sp["boop"]["y"]))
                        for _ in range(30):
                            pg.mouse.wheel(0, 100)
                            time.sleep(0.03)
                        time.sleep(1.6)
                    for i, (pull, ang) in enumerate(GAUGE_AIMS[launcher], start=1):
                        P.pull(pull, ang)
                        s = P.st()
                        sp = P.sp()
                        a = s.get("aim") or {}
                        g = s.get("gauge") or {}
                        gh = g.get("ghost") or {}
                        row = {"launcher": launcher, "zoom": zoom, "n": i, "want": [pull, ang], "aim": a,
                               "view_zoom": round(float(sp.get("zoom") or 0), 3),
                               "gauge": {"R": g.get("R"), "angleDeg": g.get("angleDeg"), "pull": g.get("pull"), "ok": g.get("ok"),
                                         "c": [g.get("cx"), g.get("cy")], "ghost": [gh.get("angleDeg"), gh.get("pull")] if gh else None},
                               "ghost": [ghost.get("angleDeg"), ghost.get("pull"), ghost.get("launcher")],
                               "shot": shot, "read": pg.evaluate("() => { const e = document.getElementById('range-aim-read'); return e && !e.hidden ? e.textContent : null; }")}
                        row["ok"] = (bool(g) and bool(a) and abs(float(g["angleDeg"]) - float(a["angleDeg"])) < 1e-6
                                     and abs(float(g["pull"]) - float(a["pull"])) < 1e-6 and bool(gh)
                                     and abs(float(gh["angleDeg"]) - float(ghost.get("angleDeg") or -999)) < 1e-6
                                     and abs(float(gh["pull"]) - float(ghost.get("pull") or -999)) < 1e-6
                                     and abs(float(a["pull"]) - pull) <= 0.03 and abs(float(a["angleDeg"]) - ang) <= 1.5
                                     and bool(row["read"]))
                        rows.append(row)
                        P.shot(f"gauge_{launcher}_{zoom}_{i}")
                        P.let_go()
                        P.wait(lambda s: not s.get("aim") and s["phase"] == "room", 5, "the aim let go")
            fx["gauge"] = rows

        # Checks (none in the baseline: its facts are the "why")
        if not baseline:
            r1, r2, r3 = fx["room"], fx["aim"], fx["tally"]
            chk["room_keys_pan"] = {"ok": r1["key_right"]["dcx"] > 0.5 and r1["key_right"]["smooth"]["ok"] and r1["key_left"]["dcx"] < -0.5
                                    and r1["key_left"]["smooth"]["ok"], "right": r1["key_right"]["dcx"], "left": r1["key_left"]["dcx"]}
            chk["room_drag_pans"] = {"ok": r1["drag"]["dcx"] > 0.5 and r1["drag"]["smooth"]["ok"], "dcx": r1["drag"]["dcx"]}
            chk["room_tab_pans"] = {"ok": r1["tabs_start"].get("right") is True and r1["tab_right"].get("dcx", 0) > 0.3
                                    and r1["tab_right"]["smooth"]["ok"], "tabs": r1["tabs_start"], "dcx": r1["tab_right"].get("dcx")}
            chk["room_back_to_boop"] = {"ok": r1["home"]["button_shown"] and "Space" in r1["home_text"] and r1["home"]["plan_away"] is False
                                        and r1["home_after_tab"]["plan_away"] is False}
            pa, pb = r2["aim_before"], r2["aim_after"]
            chk["aim_keys_pan_pull_stays"] = {
                "ok": r2["key_right"]["dcx"] > 0.5 and r2["key_right"]["smooth"]["ok"] and bool(pb)
                and abs(float(pb.get("pull", -1)) - float(pa.get("pull", -2))) < 1e-9 and abs(float(pb.get("angleDeg", -1)) - float(pa.get("angleDeg", -2))) < 1e-9
                and r2["tabs"].get("home") is True,
                "dcx": r2["key_right"]["dcx"], "pull": [pa.get("pull"), pb.get("pull")], "angle": [pa.get("angleDeg"), pb.get("angleDeg")]}
            ln = r2["launch"]
            chk["server_launches_the_aim"] = {"ok": ln["pull"] is not None and abs(float(ln["pull"]) - float(pb.get("pull", -1))) < 1e-3
                                              and abs(float(ln["angle_deg"]) - float(pb.get("angleDeg", -1))) < 0.05, "launch": ln}
            way = 1 if r3["key_first"]["key"] == "KeyD" else -1
            chk["tally_keys_look"] = {"ok": r3["key_first"]["dcx"] * way > 0.5 and r3["key_first"]["smooth"]["ok"]
                                      and r3["key_back"]["dcx"] * way < -0.5 and r3["key_back"]["smooth"]["ok"] and r3["card"],
                                      "first": [r3["key_first"]["key"], r3["key_first"]["dcx"]], "back": [r3["key_back"]["key"], r3["key_back"]["dcx"]],
                                      "tabs": r3["tabs_start"]}
            chk["tally_drag_looks"] = {"ok": r3["drag"]["dcx"] * way > 0.5 and r3["drag"]["smooth"]["ok"], "dcx": r3["drag"]["dcx"]}
            chk["tally_tab_looks"] = {"ok": abs(float(r3["tab"].get("dcx", 0))) > 0.3 and (r3["tab"].get("smooth") or {}).get("ok", False),
                                      "tab": {k: r3["tab"].get(k) for k in ("side", "dcx")}}
            chk["tally_back_to_boop"] = {"ok": r3["home"]["button_shown"] and "Space" in r3["home_text"] and not (r3["home"]["look"] or {}).get("active")
                                         and not (r3["home_after_tab"]["look"] or {}).get("active") and r3["card_after"]}
            sp3 = r3["space"]
            chk["tally_space_home"] = {"ok": sp3["away_before"] is True and sp3["home_key"] is True and "Space" not in sp3["card_keys_away"]
                                       and sp3["phase"] == "tally" and sp3["level"][0] == sp3["level"][1] and not sp3["look_active"] and sp3["card"], **sp3}
            chk["no_look_in_flight"] = {"ok": fx["flight"]["samples"] >= 5 and not fx["flight"]["look_active"], **fx["flight"]}
            r5 = fx["s6"]
            chk["s6_tabs"] = {"ok": r5["tabs_start"].get("right") is True and r5["tab_right"].get("dcx", 0) > 1.0
                              and r5["tabs_half"].get("left") is True and r5["tabs_half"].get("right") is True,
                              "start": r5["tabs_start"], "half": r5["tabs_half"], "dcx": r5["tab_right"].get("dcx")}
            rows = fx["gauge"]
            radii = {round(float(r["gauge"]["R"] or 0), 3) for r in rows}
            chk["gauge_reads_the_aim"] = {"ok": len(rows) == 12 and all(r["ok"] for r in rows), "bad": [(r["launcher"], r["zoom"], r["n"]) for r in rows if not r["ok"]]}
            chk["gauge_same_size_at_each_zoom"] = {"ok": len(radii) == 1 and all(r["view_zoom"] > 2.0 for r in rows if r["zoom"] == "wide"),
                                                   "R": sorted(radii), "zooms": sorted({r["view_zoom"] for r in rows})}
            chk["ghost_is_the_server_launch"] = {
                "ok": all(r["shot"]["launch"]["pull"] is not None and abs(float(r["ghost"][1]) - float(r["shot"]["launch"]["pull"])) < 1e-9
                          and abs(float(r["ghost"][1]) - float(r["shot"]["aim"].get("pull", -1))) < 1e-3 for r in rows),
            }
    except Exception as exc:  # a step that never came is a failure with its reason
        res["why"] = f"{type(exc).__name__}: {exc}"
    finally:
        res["errors"] = errs[:10]
        b.close()
    res["ok"] = "why" not in res and not errs and all(c.get("ok") for c in chk.values())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--material", type=int, default=2)
    ap.add_argument("--baseline", action="store_true", help="measure steps 1 to 3 only (a page before the pan)")
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_pan")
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
            res = run(pw, base, w, h, args.material, args.out, args.baseline)
    finally:
        proc.terminate()
    text = json.dumps(res, indent=1)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print("PAN SHOTS", "PASS" if res["ok"] else "FAIL")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
