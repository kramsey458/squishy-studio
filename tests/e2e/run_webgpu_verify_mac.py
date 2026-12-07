# SPDX-License-Identifier: Apache-2.0
"""Mac lab runner: builds the static web preview (with WebGPU assets), exports the
PyTorch CPU reference bundle, and runs tests/e2e/webgpu_verify.cjs on Metal WebGPU.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> int:
    out_bundle = Path("out/bundle")
    out_preview = Path("out/preview")
    out_dumps = Path("out/dumps")
    out_json = Path("out/webgpu_verify.json")
    out_bundle.mkdir(parents=True, exist_ok=True)
    out_dumps.mkdir(parents=True, exist_ok=True)

    print("Step 1: exporting weights, Boop mesh, and PyTorch CPU reference vectors...", flush=True)
    r1 = subprocess.run(
        [sys.executable, "client/src/webgpu/export_weights.py", "--out-dir", str(out_bundle)],
        check=False,
    )
    if r1.returncode != 0:
        return r1.returncode

    print("Step 2: building static web preview (including webgpu.html + webgpu/ assets)...", flush=True)
    r2 = subprocess.run(
        [sys.executable, "scripts/build_preview.py", "--out", str(out_preview)],
        check=False,
    )
    if r2.returncode != 0:
        return r2.returncode

    print("Step 3: running headless Chromium WebGPU Rung 7 verification, dumps & E2E...", flush=True)
    r3 = subprocess.run(
        [
            "node",
            "tests/e2e/webgpu_verify.cjs",
            "--bundle", str(out_bundle),
            "--preview", str(out_preview),
            "--out", str(out_json),
            "--dump-dir", str(out_dumps),
        ],
        check=False,
    )
    if r3.returncode != 0:
        return r3.returncode

    # If warp is available on this host, run the CPU I_self audit here too!
    try:
        import warp  # noqa: F401
        has_warp = True
    except Exception:
        has_warp = False

    if has_warp:
        print("Step 4: running Warp CPU substep I_self audit on host...", flush=True)
        r4 = subprocess.run(
            [
                sys.executable,
                "tests/e2e/webgpu_audit.py",
                "--bundle", str(out_bundle),
                "--dumps", str(out_dumps),
                "--report", str(out_json),
                "--out", "out/webgpu_audit.json",
            ],
            check=False,
        )
        return r4.returncode
    else:
        print("Step 4: warp not installed on Mac host; dumps saved in out/dumps for WSL CPU audit.", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
