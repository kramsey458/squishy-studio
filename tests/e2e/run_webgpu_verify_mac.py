"""Mac lab / local runner: exports the WebGPU bundle with PyTorch CPU references,
then launches tests/e2e/webgpu_verify.cjs in headless Chromium with Metal WebGPU.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    out_bundle = Path("out/bundle")
    out_json = Path("out/webgpu_verify.json")
    out_bundle.mkdir(parents=True, exist_ok=True)

    print("Step 1: exporting weights, Boop mesh, and PyTorch CPU reference vectors...")
    r1 = subprocess.run(
        [sys.executable, "client/src/webgpu/export_weights.py", "--out-dir", str(out_bundle)],
        check=False,
    )
    if r1.returncode != 0:
        return r1.returncode

    print("Step 2: running headless Chromium WebGPU verification & benchmarks...")
    r2 = subprocess.run(
        ["node", "tests/e2e/webgpu_verify.cjs", "--bundle", str(out_bundle), "--out", str(out_json)],
        check=False,
    )
    return r2.returncode


if __name__ == "__main__":
    raise SystemExit(main())
