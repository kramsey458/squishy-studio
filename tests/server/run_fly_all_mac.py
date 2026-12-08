#!/usr/bin/env python3
"""Batched Mac lab final proof runner: physics flight proof + 1920x1080 Metal GPU captures + Pyodide proof."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
OUT = REPO_ROOT / "out"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    summary: dict[str, int] = {}

    t0 = time.perf_counter()
    print("================ 1. range_flight_proof.py ================", flush=True)
    r1 = subprocess.run(
        [py, "tests/server/range_flight_proof.py", "--json", str(OUT / "flight_proof.json")],
        cwd=str(REPO_ROOT),
    )
    summary["flight_proof"] = r1.returncode
    print(f"--- range_flight_proof: exit={r1.returncode} ({time.perf_counter() - t0:.1f}s) ---", flush=True)

    t1 = time.perf_counter()
    print("\n================ 2. range_fly_proof_mac.cjs (GPU + Pyodide + node tests) ================", flush=True)
    r2 = subprocess.run(
        ["node", "tests/e2e/range_fly_proof_mac.cjs", str(OUT), py],
        cwd=str(REPO_ROOT),
    )
    summary["gpu_pyodide"] = r2.returncode
    print(f"--- range_fly_proof_mac: exit={r2.returncode} ({time.perf_counter() - t1:.1f}s) ---", flush=True)

    (OUT / "all_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\nALL SUMMARY:", json.dumps(summary), flush=True)
    return 0 if (r1.returncode == 0 and r2.returncode == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
