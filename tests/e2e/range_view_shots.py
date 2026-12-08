"""Screenshots of the Range's views as a player sees them, on the real GPU (docs/RANGE.md section 8).

    python tests/e2e/range_view_shots.py [--size 1920x1080] [--material 2] [--out DIR] [--json FILE]

It starts ``python -m server``, enters the play room, picks a material (default 2, rubber: not the
default), enters the Range (stage 1) and takes these screenshots:

  - ``wide_launcher.png``: the wide view at the launcher, after the stage intro;
  - ``plan_panned.png``: the planning view after a drag in open space (a pan);
  - ``plan_zoomed_out.png``: the same after three wheel notches down (wider);
  - ``plan_home.png``: after Space ("Back to Boop").

Checks: a real GPU (no software renderer), the pan moves the view and does not aim, the wheel makes
the view wider, "Back to Boop" shows only while the view is away, and Space brings the view back to
Boop at the zoom the player chose.
Exit code 0 when every check passes. For a real GPU with no window (the Mac lab), run it with the
Playwright stand-in (tests/tools_mac/pwbridge) first on PYTHONPATH.
"""

from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]
MATERIALS = {0: "jelly", 1: "gummy", 2: "rubber", 3: "dough"}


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


def wait_state(pg: Any, ok: Callable[[dict[str, Any]], bool], secs: float, what: str) -> dict[str, Any]:
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        s = pg.evaluate("() => window.__squishyRange.getState()")
        if ok(s):
            return s
        time.sleep(0.1)
    raise TimeoutError(what)


def home_shown(pg: Any) -> bool:
    return bool(pg.evaluate("() => { const b = document.getElementById('btn-range-home'); return !!b && !b.hidden; }"))


def run(pw: Any, base: str, w: int, h: int, mat: int, out: Path) -> dict[str, Any]:
    b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
    pg = b.new_context(viewport={"width": w, "height": h}).new_page()
    errs: list[str] = []
    pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
    res: dict[str, Any] = {"size": f"{w}x{h}", "material": MATERIALS[mat], "shots": {}, "checks": {}}
    chk = res["checks"]

    def shot(name: str) -> None:
        p = out / f"{name}.png"
        pg.screenshot(path=str(p))
        res["shots"][name] = str(p)

    try:
        pg.goto(base, wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__squishy && window.__squishy.connectionState === 'ready'", timeout=60000)
        pg.wait_for_function("() => window.__squishyRange && document.getElementById('btn-range')", timeout=20000)
        time.sleep(1.0)
        rend = str((pg.evaluate("() => window.__squishy.renderer") or {}).get("renderer", ""))
        res["renderer"] = rend
        chk["real_gpu"] = {"ok": not any(k in rend.lower() for k in ("swiftshader", "llvmpipe", "software"))}
        # As a player: the material in the play room, then the Range
        pg.click(f'#preset-bar [data-preset-id="{mat}"]')
        time.sleep(1.5)
        pg.click("#btn-range")
        wait_state(pg, lambda s: s["on"] and s["phase"] == "room" and s["intro"] == "done", 20, "the stage intro")
        time.sleep(1.5)
        s0 = pg.evaluate("() => window.__squishyRange.getState()")
        seen = pg.evaluate("() => document.querySelector('#preset-bar .preset-btn.active')?.dataset.presetId ?? null")
        res["material_seen"] = seen
        chk["material"] = {"ok": str(seen) == str(mat), "seen": seen}
        chk["home_hidden_at_start"] = {"ok": not home_shown(pg) and not s0["plan"]["away"]}
        shot("wide_launcher")
        sp = pg.evaluate("() => window.__squishyRange.screenPoints()")
        res["launcher_px"] = [round(sp["launcher"]["x"], 1), round(sp["launcher"]["y"], 1)]
        res["boop_px"] = [round(sp["boop"]["x"], 1), round(sp["boop"]["y"], 1)]

        # A drag in open space (well right of Boop and the launcher): the stage follows the pointer
        x0, y0 = 0.62 * w, 0.42 * h
        x1, y1 = 0.22 * w, 0.47 * h
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        for k in range(1, 21):
            pg.mouse.move(x0 + (x1 - x0) * k / 20, y0 + (y1 - y0) * k / 20)
            time.sleep(0.02)
        mid = pg.evaluate("() => window.__squishyRange.getState()")
        pg.mouse.up()
        time.sleep(1.0)
        s1 = pg.evaluate("() => window.__squishyRange.getState()")
        f1 = s1["frame"]
        chk["pan"] = {
            "ok": bool(s1["plan"]["away"]) and not mid.get("aim") and s1["phase"] == "room" and home_shown(pg),
            "frame_before": s0["frame"], "frame": f1, "aimed": bool(mid.get("aim")), "home_shown": home_shown(pg),
        }
        shot("plan_panned")

        # Three wheel notches down (100 px each): the view goes wider round the pointer
        pg.mouse.move(0.5 * w, 0.5 * h)
        for _ in range(3):
            pg.mouse.wheel(0, 100)
            time.sleep(0.15)
        time.sleep(1.0)
        s2 = pg.evaluate("() => window.__squishyRange.getState()")
        f2 = s2["frame"]
        # Away from Boop's view, unless the view now holds the whole stage across (its ends and
        # PLAN.edgeM past them): then the planning view's limits put it on Boop's view at that width
        # (range_logic PlanView.limits). Stage 1 opens at its start zoom, 1.27: three notches out
        # make it 22 m wide, and the stage with its edges is 15.4 m.
        box = (s2.get("frames") or {}).get("box") or {}
        fits = bool(box) and f2["w"] >= float(box["x1"]) - float(box["x0"]) + 2 * 0.5
        chk["zoom_out"] = {"ok": f2["w"] > 1.3 * f1["w"] and (bool(s2["plan"]["away"]) or fits),
                           "w_before": f1.get("w"), "w_after": f2.get("w"), "away": s2["plan"]["away"], "stage_fits": fits}
        shot("plan_zoomed_out")

        # Space: back to Boop
        pg.keyboard.press("Space")
        time.sleep(1.2)
        s3 = pg.evaluate("() => window.__squishyRange.getState()")
        # The play view again, at the zoom he chose (the wheel's width stays: it is his own hand)
        hm = s3.get("home") or {}
        chk["home"] = {"ok": not s3["plan"]["away"] and not home_shown(pg) and s3["phase"] == "room"
                       and abs(s3["frame"]["w"] - f2["w"]) < 0.05 and abs(s3["frame"]["w"] - float(hm.get("w", -1))) < 0.05
                       and abs(s3["frame"]["cx"] - float(hm.get("cx", -1e9))) < 0.05
                       and abs(s3["frame"]["cy"] - float(hm.get("cy", -1e9))) < 0.05,
                       "away": s3["plan"]["away"], "frame": s3["frame"], "home": hm}
        shot("plan_home")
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
    ap.add_argument("--out", type=Path, default=REPO / "tests" / "e2e" / "out" / "range_views")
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
            res = run(pw, base, w, h, args.material, args.out)
    finally:
        proc.terminate()
    text = json.dumps(res, indent=2)
    print(text, flush=True)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
