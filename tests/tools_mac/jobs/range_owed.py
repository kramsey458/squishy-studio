"""The Range's browser proofs and tests on a Mac of the lab (the real GPU: Metal), in one job.

    python tests/tools_mac/jobs/range_owed.py STEP [STEP ...]

Steps, in the order given:
  selftest     the Playwright stand-in (tests/tools_mac/pwbridge) against a small page: calls, events,
               the screenshot decode (the bridge's against a decode in Python), and the GPU's name
  shots        tests/e2e/range_view_shots.py at 1920x1080, material 2 (rubber)
  pulls        tests/e2e/range_pull_shots.py at 1920x1080 and 1500x1190: the six stages' start views, full pulls with their margins,
               the pointer off the page, the aim at three zoom levels, the release at the widest view
  pan          tests/e2e/range_pan_shots.py at 1920x1080: the pan left and right before the aim, during it,
               after the run and in flight, the edge tabs, "Back to Boop", and the aim gauge (out/pan/)
  panbase      the same with --baseline: the measures only (a page before the pan; out/panbase/)
  shop         tests/e2e/range_shop_shots.py at 1920x1080: the shop with nothing owned, the run card's offer, a buy,
               take off and wear, then a save with some owned: Use and Fit (out/shop/)
  long         tests/e2e/range_long_shots.py at 1920x1080: the long courses' starts, a full pull, mid flight, the fan
               glide, a hurt Boop at rest with the card, a 500 m Field frame, and stage 5 both ways (out/long/)
  seat         tests/e2e/range_seat_proof.py, server target, 1920x1080, the four materials
  seatpreview  the same on the web preview (the owner's page: Pyodide in the page; it loads Pyodide
               from its CDN, as the published page does)
  drag         tests/e2e/range_drag_proof.py, stage 1, the four materials, at 1920x1080 and 1500x1190
  proof2       tests/e2e/range_page_proof.py (proof 2 with the camera check), 720p and 1080p, three runs
  logic        node tests/e2e/test_range_logic.mjs
  servertests  pytest tests/server/test_range.py tests/server/test_web_entry.py (pytest from
               tests/tools_mac/_vendor when the Mac's venv has none: copy it there before the push,
               and do not commit it)
  serversuite  pytest tests/server, all of it but the free-mode memory soak (a long soak)
  clienttests  node --test tests/e2e/*.mjs (the job has no shell: the list is made here, sorted)
  seatmid      the seat proof on the web preview, rubber only (its sling at a middle pull is the
               picture to read)

Each step writes its log to out/<step>.log; out/summary.json has each step's exit code and time, and
is written again after each step. out/pick/ gets the pictures to read first (the view shots, and the
seat proof's rubber pictures: the preview's when there are any, else the server's). The job's command
runs with no shell, from the pushed tree.
"""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "out"
BRIDGE = ROOT / "tests" / "tools_mac" / "pwbridge"
VENDOR = ROOT / "tests" / "tools_mac" / "_vendor"
PY = sys.executable


def env() -> dict[str, str]:
    e = dict(os.environ)
    paths = [str(BRIDGE)]
    if VENDOR.is_dir():
        paths.append(str(VENDOR))
    paths.append(str(ROOT))
    e["PYTHONPATH"] = os.pathsep.join(paths + ([e["PYTHONPATH"]] if e.get("PYTHONPATH") else []))
    e["PYTHONUNBUFFERED"] = "1"
    return e


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run(name: str, cmd: list[str], minutes: float) -> dict[str, Any]:
    t0 = time.time()
    with open(OUT / f"{name}.log", "w", encoding="utf-8") as log:
        log.write("$ " + " ".join(cmd) + "\n")
        log.flush()
        try:
            rc = subprocess.run(cmd, cwd=ROOT, env=env(), stdout=log, stderr=subprocess.STDOUT, timeout=minutes * 60).returncode
        except subprocess.TimeoutExpired:
            rc = 124
            log.write(f"\n(timed out after {minutes} min)\n")
    return {"step": name, "rc": rc, "s": round(time.time() - t0, 1)}


def selftest() -> dict[str, Any]:
    """The stand-in's calls against a small page, in this process."""
    sys.path[:0] = [str(BRIDGE), str(ROOT)]
    import numpy as np
    from PIL import Image
    from PIL.Image import _decode_png  # type: ignore[attr-defined]
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    page = """<!doctype html><body style="margin:0;background:#202830">
<canvas id="c" width="160" height="100"></canvas><button id="b" data-key="k1" disabled>Buy
one</button>
<script>
const g = document.getElementById('c').getContext('2d');
for (let x = 0; x < 160; x++) { g.fillStyle = `rgb(${x},${(x * 7) % 256},${255 - x})`; g.fillRect(x, 0, 1, 100); }
g.fillStyle = '#e04020'; g.beginPath(); g.arc(80, 50, 30, 0, 7); g.fill();
window.seen = [];
addEventListener('wheel', (e) => seen.push(['wheel', e.deltaY]));
addEventListener('keydown', (e) => seen.push(['key', e.code]));
addEventListener('pointerdown', (e) => seen.push(['down', e.clientX, e.clientY]));
console.error('selftest console');
setTimeout(() => { window.ready = 1; throw new Error('selftest pageerror'); }, 50);
</script></body>"""
    res: dict[str, Any] = {"checks": {}}
    c = res["checks"]
    errs: list[str] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=False, args=["--ignore-gpu-blocklist"])
        pg = b.new_context(viewport={"width": 320, "height": 200}).new_page()
        pg.on("console", lambda m: errs.append(f"console {m.type}: {m.text}"))
        pg.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
        pg.goto("data:text/html," + urllib.parse.quote(page), wait_until="domcontentloaded")
        pg.wait_for_function("() => window.ready === 1", timeout=5000)
        c["evaluate_arg"] = pg.evaluate("([a, b]) => a + b", [2, 3]) == 5
        c["evaluate_expr"] = pg.evaluate("1 + 2") == 3
        try:
            pg.wait_for_function("() => false", timeout=300)
            c["timeout"] = False
        except PWTimeout:
            c["timeout"] = True
        loc = pg.locator("#b")
        c["locator"] = (loc.count() == 1 and loc.is_disabled() and loc.inner_text().split("\n")[0].startswith("Buy")
                        and loc.get_attribute("data-key") == "k1" and pg.locator("#none").count() == 0)
        pg.mouse.move(40, 30)
        pg.mouse.down()
        pg.mouse.up()
        pg.mouse.wheel(0, 100)
        pg.keyboard.press("Space")
        pg.wait_for_timeout(200)
        seen = pg.evaluate("() => window.seen")
        c["input"] = ["down", 40, 30] in seen and ["wheel", 100] in seen and ["key", "Space"] in seen
        res["renderer"] = pg.evaluate("""() => {
            const gl = document.createElement('canvas').getContext('webgl2');
            const e = gl && gl.getExtension('WEBGL_debug_renderer_info');
            return e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : (gl ? gl.getParameter(gl.RENDERER) : 'no webgl2');
        }""")
        c["real_gpu"] = not any(k in str(res["renderer"]).lower() for k in ("swiftshader", "llvmpipe", "software"))
        png = pg.screenshot()
        a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.int16)
        ref = _decode_png(png)[:, :, :3].astype(np.int16)
        c["decode"] = a.shape == (200, 320, 3) and bool(np.array_equal(a, ref)) and int(a[50, 80, 0]) > 180
        p = OUT / "selftest.png"
        pg.screenshot(path=str(p))
        Image.fromarray(a.astype(np.uint8)).save(OUT / "selftest_resaved.png")
        c["saved"] = p.stat().st_size > 1000 and np.array_equal(np.asarray(Image.open(OUT / "selftest_resaved.png")), a)
        b.close()
    c["events"] = any("selftest console" in e for e in errs) and any("selftest pageerror" in e for e in errs)
    res["events"] = errs
    res["ok"] = all(c.values())
    return res


def pick() -> None:
    d = OUT / "pick"
    d.mkdir(exist_ok=True)
    seat = sorted((OUT / "seat_preview").glob("1920x1080_rubber_*.png"))
    pre = "preview_"
    if not seat:
        seat, pre = sorted((OUT / "seat").glob("1920x1080_rubber_*.png")), "server_"
    for src in sorted((OUT / "views").glob("*.png")):
        shutil.copy2(src, d / src.name)
    for src in seat:
        shutil.copy2(src, d / (pre + src.name))


def main() -> int:
    steps = sys.argv[1:] or ["selftest", "shots", "seat", "drag", "proof2", "logic", "servertests"]
    OUT.mkdir(exist_ok=True)
    summary: dict[str, Any] = {"machine": platform.platform(), "python": platform.python_version(), "steps": []}

    def save() -> None:
        (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

    e2e = ROOT / "tests" / "e2e"
    for step in steps:
        t0 = time.time()
        if step == "selftest":
            try:
                r = selftest()
            except Exception as exc:  # noqa: BLE001 - a broken stand-in is this step's failure
                r = {"ok": False, "why": f"{type(exc).__name__}: {exc}"}
            (OUT / "selftest.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
            row = {"step": step, "rc": 0 if r.get("ok") else 1, "s": round(time.time() - t0, 1), "renderer": r.get("renderer")}
            summary["steps"].append(row)
            save()
            if not r.get("ok"):
                summary["stopped"] = "the stand-in's self-test failed"
                save()
                return 1
            continue
        if step == "shots":
            rows = [run("shots", [PY, str(e2e / "range_view_shots.py"), "--size", "1920x1080", "--material", "2",
                                  "--out", str(OUT / "views"), "--json", str(OUT / "views.json")], 15)]
            pick()
        elif step == "pulls":
            rows = [run("pulls", [PY, str(e2e / "range_pull_shots.py"), "--sizes", "1920x1080,1500x1190",
                                  "--out", str(OUT / "pulls"), "--json", str(OUT / "pulls.json")], 20)]
        elif step in ("pan", "panbase"):
            rows = [run(step, [PY, str(e2e / "range_pan_shots.py"), "--size", "1920x1080", "--material", "2",
                               *(["--baseline"] if step == "panbase" else []),
                               "--out", str(OUT / step), "--json", str(OUT / f"{step}.json")], 20)]
        elif step == "shop":
            rows = [run("shop", [PY, str(e2e / "range_shop_shots.py"), "--size", "1920x1080", "--material", "2",
                                 "--out", str(OUT / "shop"), "--json", str(OUT / "shop.json")], 20)]
        elif step == "long":
            rows = [run("long", [PY, str(e2e / "range_long_shots.py"), "--size", "1920x1080", "--material", "2",
                                 "--out", str(OUT / "long"), "--json", str(OUT / "long.json")], 25)]
        elif step == "seat":
            rows = [run("seat", [PY, str(e2e / "range_seat_proof.py"), "--target", "server", "--size", "1920x1080",
                                 "--out", str(OUT / "seat"), "--json", str(OUT / "seat.json")], 45)]
            pick()
        elif step == "seatpreview":
            rows = [run("seatpreview", [PY, str(e2e / "range_seat_proof.py"), "--target", "preview", "--size", "1920x1080",
                                        "--out", str(OUT / "seat_preview"), "--json", str(OUT / "seat_preview.json")], 60)]
            pick()
        elif step == "drag":
            rows = [run(f"drag_{size}", [PY, str(e2e / "range_drag_proof.py"), "--target", "server", "--size", size,
                                         "--stages", "1", "--json", str(OUT / f"drag_{size}.json")], 60)
                    for size in ("1920x1080", "1500x1190")]
        elif step == "proof2":
            rows = []
            for i in (1, 2, 3):
                rows.append(run(f"proof2_run{i}", [PY, str(e2e / "range_page_proof.py"), "--sizes", "1280x720,1920x1080",
                                                   "--port", str(free_port()), "--out", str(OUT / f"proof2_run{i}"),
                                                   "--json", str(OUT / f"proof2_run{i}.json")], 40))
        elif step == "logic":
            rows = [run("logic", ["node", str(e2e / "test_range_logic.mjs")], 5)]
        elif step == "servertests":
            rows = [run("servertests", [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                        "tests/server/test_range.py", "tests/server/test_web_entry.py"], 30)]
        elif step == "serversuite":
            rows = [run("serversuite", [PY, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", "tests/server",
                                        "--deselect", "tests/server/test_soak.py::test_free_mode_memory_soak"], 150)]
        elif step == "clienttests":
            files = sorted(str(f.relative_to(ROOT)) for f in e2e.glob("*.mjs"))
            rows = [run("clienttests", ["node", "--test", *files], 20)]
        elif step == "seatmid":
            rows = [run("seatmid", [PY, str(e2e / "range_seat_proof.py"), "--target", "preview", "--size", "1920x1080",
                                    "--materials", "2", "--out", str(OUT / "seat_preview"),
                                    "--json", str(OUT / "seat_preview.json")], 20)]
            pick()
        else:
            rows = [{"step": step, "rc": 2, "why": "unknown step"}]
        summary["steps"].extend(rows)
        save()
    summary["ok"] = all(r.get("rc") == 0 for r in summary["steps"])
    save()
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
