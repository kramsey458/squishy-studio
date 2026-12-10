#!/usr/bin/env python3
"""Build the compiled block world of the wrecking courses (wreckcore/, Rust).

    python scripts/build_wreckcore.py            # client/src/wreckcore.wasm (the page's build)
    python scripts/build_wreckcore.py --native   # also the native library for the tests

The page's build is committed, as client/src/softcore.wasm is: the preview build copies client/
as it is. Run this script after each change in wreckcore/src and commit the new wasm with it.

The tool chain and its checks are the ones of scripts/build_softcore.py (SOFTCORE_TOOLCHAIN picks
a tool chain when there is no default one). The module imports only Pyodide's memory, has no data
section, and exports each kernel of server/wreck_core.py and its stack pointer.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT))

import build_softcore  # noqa: E402

CRATE = REPO_ROOT / "wreckcore"
WASM_OUT = REPO_ROOT / "client" / "src" / "wreckcore.wasm"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--native", action="store_true", help="also build the native library for the tests")
    a = ap.parse_args(argv)
    from server import wreck_core

    env = dict(os.environ)
    env["CARGO_TARGET_WASM32_UNKNOWN_UNKNOWN_RUSTFLAGS"] = " ".join(build_softcore.WASM_FLAGS)
    subprocess.run(build_softcore._cargo() + ["build", "--release", "--target", "wasm32-unknown-unknown"], cwd=CRATE, env=env, check=True)
    built = CRATE / "target" / "wasm32-unknown-unknown" / "release" / "wreckcore.wasm"
    build_softcore.check_wasm(built.read_bytes(), dict(wreck_core.SIGNATURES))
    shutil.copyfile(built, WASM_OUT)
    print(f"wrote {WASM_OUT.relative_to(REPO_ROOT)} ({WASM_OUT.stat().st_size} bytes)")
    if a.native:
        subprocess.run(build_softcore._cargo() + ["build", "--release"], cwd=CRATE, check=True)
        print("built the native library in wreckcore/target/release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
