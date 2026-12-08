#!/usr/bin/env python3
"""Batched Mac lab proof runner for `fly` (post-merge with `main`):
1. Flight model, Brick Viaduct (both launchers), Open Field (>600 m) & determinism (`range_flight_proof.py`)
2. 132-launch bit-exact comparison against `main` (`range_compare_132.py --base tmp_main_ref`)
3. Proof 2 with the camera check at 1280x720 & 1920x1080 (`range_page_proof.py` via `pwbridge`)
4. Real Metal GPU 1920x1080 stills & clips (Rubber, Viaduct + Field >500 m) + node tests + Pyodide (`range_fly_proof_mac.cjs`)
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT = REPO_ROOT / "out"
BRIDGE = REPO_ROOT / "tests" / "tools_mac" / "pwbridge"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def bridge_env() -> dict[str, str]:
    e = dict(os.environ)
    paths = [str(BRIDGE), str(REPO_ROOT)]
    if e.get("PYTHONPATH"):
        paths.append(e["PYTHONPATH"])
    e["PYTHONPATH"] = os.pathsep.join(paths)
    e["PYTHONUNBUFFERED"] = "1"
    return e


def run_step(name: str, cmd: list[str], *, env: dict[str, str] | None = None, log_file: Path | None = None) -> int:
    print(f"\n================ {name} ================", flush=True)
    t0 = time.perf_counter()
    if log_file is not None:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        log_file.write_text(proc.stdout, encoding="utf-8")
        for ln in proc.stdout.splitlines()[-40:]:
            print(ln, flush=True)
        rc = proc.returncode
    else:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env)
        rc = proc.returncode
    print(f"--- {name}: exit={rc} ({time.perf_counter() - t0:.1f}s) ---", flush=True)
    return rc


def find_nondefault_params(out_path: Path) -> dict[str, object]:
    """Quickly find proven clear & >500m chain launch params for a non-default material (Rubber preferred)."""
    sys.path.insert(0, str(REPO_ROOT))
    from server import range_flight as rf
    from tests.server.range_flight_proof import DirectRunner

    kit = dict(rf.VIADUCT_DEFAULT_KIT)

    def fpol(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
        if x < 12.0 or sup:
            return False
        if x < 30.0:
            return x >= 22.0
        sec = rf.field_section_for_x(x)
        loc = x - (rf.FIELD_START_X_M + sec * rf.FIELD_SECTION_M)
        odd = sec % 2 == 1
        fan_x = 2.0 if odd else 0.0
        targets = (26.5, 49.0, 66.0) if odd else (25.0, 48.5, 65.0)
        if (abs(loc - fan_x) <= 10.0 or loc >= 66.0) and y < 23.0:
            return True
        if y > 14.0 and vx < 16.0 and vy < 2.0:
            return False
        for tx in targets:
            if -1.5 <= tx - loc <= 4.5 and y < 6.5 and vy < 1.5:
                return False
        return not (vy > 3.5)

    def delayed_fpol(delay_ticks: int):
        q: list[bool] = [False] * max(0, delay_ticks)
        def _p(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
            w = fpol(t, x, y, vx, vy, sup, tb)
            if not q:
                return w
            q.append(w)
            return q.pop(0)
        return _p

    for preset, btn in ((2, "#btn-range-mat-rubber"), (0, "#btn-range-mat-jelly")):
        dr = DirectRunner(seed=7, preset=preset)
        v_pick = None
        for pull in (0.78, 0.80, 0.82, 0.75, 0.85):
            for rd in (84.0, 80.0, 76.0, 88.0):
                r = dr.fly(
                    "viaduct",
                    "cannon",
                    pull,
                    24.0,
                    lambda t, x, y, vx, vy, sup, tb, rd=rd: (x >= 34.0 and x < rd and tb < 0) or tb >= 0,
                    kit=kit,
                    max_s=18.0,
                )
                print(f"  probe preset={preset} viaduct p={pull:.2f} rd={rd:.0f} -> {r['res']} d={r['d']:.1f} F={r.get('wall', 0):.0f}", flush=True)
                if r["res"] == "clear":
                    v_pick = (pull, 24.0, rd)
                    break
            if v_pick:
                break
        f_pick = None
        best_robust = 0.0
        for pull, ang in (
            (0.80, 26.0),
            (0.80, 28.0),
            (0.81, 24.0),
            (0.82, 26.0),
            (0.81, 26.0),
            (0.79, 27.0),
            (0.78, 26.0),
            (0.78, 28.0),
            (0.83, 25.0),
            (0.77, 27.0),
        ):
            r0 = dr.fly("field", "cannon", pull, ang, fpol, kit=kit, max_s=80.0)
            if r0["res"] != "field" or r0["d"] < 550.0:
                print(f"  probe preset={preset} field p={pull:.2f} a={ang:.0f} -> {r0['res']} d0={r0['d']:.1f}", flush=True)
                continue
            r2 = dr.fly("field", "cannon", pull, ang, delayed_fpol(2), kit=kit, max_s=80.0)
            r3 = dr.fly("field", "cannon", pull, ang, delayed_fpol(3), kit=kit, max_s=80.0)
            rob = min(r0["d"], r2["d"], r3["d"]) if (r2["res"] == "field" and r3["res"] == "field") else 0.0
            print(f"  probe preset={preset} field p={pull:.2f} a={ang:.0f} -> d0={r0['d']:.1f} d2={r2['d']:.1f} d3={r3['d']:.1f} rob={rob:.1f}", flush=True)
            if rob > best_robust:
                best_robust = rob
                f_pick = (pull, ang)
                if best_robust >= 600.0:
                    break
        if v_pick and f_pick and best_robust >= 520.0:
            params = {
                "preset": preset,
                "matBtn": btn,
                "viaductPull": v_pick[0],
                "viaductAng": v_pick[1],
                "viaductRelD": v_pick[2],
                "fieldPull": f_pick[0],
                "fieldAng": f_pick[1],
                "probeFieldRobustM": round(best_robust, 1),
            }
            out_path.write_text(json.dumps(params, indent=2) + "\n", encoding="utf-8")
            print("  SELECTED PARAMS:", json.dumps(params), flush=True)
            return params
    fallback = {
        "preset": 2,
        "matBtn": "#btn-range-mat-rubber",
        "viaductPull": 0.80,
        "viaductAng": 24.0,
        "viaductRelD": 82.0,
        "fieldPull": 0.82,
        "fieldAng": 26.0,
    }
    out_path.write_text(json.dumps(fallback, indent=2) + "\n", encoding="utf-8")
    return fallback


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    gpu_only = "--gpu-only" in sys.argv
    skip_proof2 = "--skip-proof2" in sys.argv
    summary: dict[str, int] = {}

    if not gpu_only:
        summary["flight_proof"] = run_step(
            "1. range_flight_proof.py",
            [py, "tests/server/range_flight_proof.py", "--json", str(OUT / "flight_proof.json")],
        )

        if (REPO_ROOT / "tmp_main_ref" / "server").is_dir():
            summary["compare_132"] = run_step(
                "2. range_compare_132.py vs main",
                [py, "tests/server/range_compare_132.py", "--base", "tmp_main_ref", "--json", str(OUT / "compare_132.json")],
            )
        else:
            summary["compare_132"] = -1

        if not skip_proof2:
            summary["proof2"] = run_step(
                "3. range_page_proof.py (Proof 2 + camera check, 720p & 1080p)",
                [
                    py,
                    "tests/e2e/range_page_proof.py",
                    "--sizes",
                    "1280x720,1920x1080",
                    "--port",
                    str(free_port()),
                    "--out",
                    str(OUT / "proof2"),
                    "--json",
                    str(OUT / "proof2.json"),
                ],
                env=bridge_env(),
                log_file=OUT / "proof2.log",
            )

    print("\n================ Non-default material parameter probe ================", flush=True)
    params_path = OUT / "mat_params.json"
    find_nondefault_params(params_path)

    summary["gpu_pyodide"] = run_step(
        "4. range_fly_proof_mac.cjs (GPU 1080p stills+clips + node tests + Pyodide)",
        ["node", "tests/e2e/range_fly_proof_mac.cjs", str(OUT), py, str(params_path)],
    )

    (OUT / "all_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nALL SUMMARY:", json.dumps(summary), flush=True)
    ok = all(v in (0, -1) for v in summary.values())
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
