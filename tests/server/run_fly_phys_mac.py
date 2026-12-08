#!/usr/bin/env python3
"""Batched Mac lab physics & regression job runner for branch `fly` (`fly-phys*`).

Runs in one Mac job:
1. Flight model, Brick Viaduct (both launchers), Open Field & determinism proof (`range_flight_proof.py`)
2. 132-launch comparison against main (`range_compare_132.py --base tmp_main_ref`)
3. Six short stages proof (`range_proof.py`)
4. Server pytest suite (`python -m pytest tests/server -q`)

Writes structured reports into `out/` and prints a crisp summary.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT = REPO_ROOT / "out"


def run_step(name: str, cmd: list[str], log_file: Path | None = None) -> int:
    print(f"\n================ {name} ================", flush=True)
    t0 = time.perf_counter()
    if log_file is not None:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        log_file.write_text(proc.stdout, encoding="utf-8")
        # Print tail so Mac job log stays readable
        lines = proc.stdout.splitlines()
        for ln in lines[-45:]:
            print(ln, flush=True)
        rc = proc.returncode
    else:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT))
        rc = proc.returncode
    print(f"--- {name}: exit={rc} ({time.perf_counter() - t0:.1f}s) ---", flush=True)
    return rc


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    skip_base = "--skip-base" in sys.argv
    summary: dict[str, int] = {}

    summary["flight_proof"] = run_step(
        "1. range_flight_proof.py",
        [py, "tests/server/range_flight_proof.py", "--json", str(OUT / "flight_proof.json")],
    )
    if not skip_base and (REPO_ROOT / "tmp_main_ref" / "server").is_dir():
        summary["compare_132"] = run_step(
            "2. range_compare_132.py",
            [py, "tests/server/range_compare_132.py", "--base", "tmp_main_ref", "--json", str(OUT / "compare_132.json")],
        )
    else:
        summary["compare_132"] = -1

    if not skip_base:
        summary["range_proof"] = run_step(
            "3. range_proof.py",
            [py, "tests/server/range_proof.py", "--json", str(OUT / "range_proof.json")],
            log_file=OUT / "range_proof.txt",
        )
    else:
        summary["range_proof"] = -1
    summary["pytest_server"] = run_step(
        "4. pytest tests/server",
        [
            "sh",
            "-c",
            'V="${TMPDIR:-.}/fly_tv"; LAB=$(python3 -c "import site; print(site.getsitepackages()[0])"); '
            'python3 -m venv "$V" && "$V/bin/python" -m pip install -q --disable-pip-version-check pytest websockets psutil pillow trimesh '
            '&& PYTHONPATH="$LAB" PYTHONDONTWRITEBYTECODE=1 "$V/bin/python" -m pytest tests/server -q --tb=short',
        ],
        log_file=OUT / "pytest_server.txt",
    )

    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nSUMMARY:", json.dumps(summary), flush=True)
    # Return 0 if core flight + 132 comparison succeeded so mac_job fetches cleanly; inspect summary for pytest/range_proof details
    return 0 if (summary["flight_proof"] == 0 and summary["compare_132"] in (0, -1)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
