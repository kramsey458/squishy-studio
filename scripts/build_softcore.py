#!/usr/bin/env python3
"""Build the compiled soft-body core (softcore/, Rust) and check it.

    python scripts/build_softcore.py            # client/src/softcore.wasm (the page's build)
    python scripts/build_softcore.py --native   # also the native library for the tests

The page's build is committed: the preview build (scripts/build_preview.py) copies client/ as it
is, so the Pages deploy needs no tool chain. Run this script after each change in softcore/src and
commit the new client/src/softcore.wasm with it (tests/server/test_soft_core.py checks that the
committed build and the native build give the same bits).

Needs a Rust tool chain with the wasm32-unknown-unknown target (rustup). With no default tool
chain, set SOFTCORE_TOOLCHAIN (for example 1.90.0-x86_64-pc-windows-gnu). The check: the module
imports only Pyodide's memory, has no data section (it must write only where a kernel is told
to), and exports each kernel of server/soft_core.py and its stack pointer.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CRATE = REPO_ROOT / "softcore"
WASM_OUT = REPO_ROOT / "client" / "src" / "softcore.wasm"
WASM_FLAGS = [
    "-C", "target-feature=+simd128",
    "-C", "link-arg=--import-memory",
    "-C", "link-arg=--export=__stack_pointer",
    "-C", "link-arg=-zstack-size=65536",
]


def _cargo() -> list[str]:
    tc = os.environ.get("SOFTCORE_TOOLCHAIN", "").strip()
    if tc:
        return ["rustup", "run", tc, "cargo"]
    return ["cargo"]


def _leb(b: bytes, i: int) -> tuple[int, int]:
    r = s = 0
    while True:
        x = b[i]
        i += 1
        r |= (x & 0x7F) << s
        s += 7
        if x < 0x80:
            return r, i


def _name(b: bytes, i: int) -> tuple[str, int]:
    n, i = _leb(b, i)
    return b[i : i + n].decode(), i + n


_WASM_KIND = {"p": 0x7F, "u": 0x7F, "f": 0x7D, "d": 0x7C}  # address and uint32: i32


def check_wasm(data: bytes, signatures: dict[str, str]) -> None:
    """Fails unless the module imports only env.memory, has no data, and exports each kernel with
    the argument kinds of ``signatures`` (server/soft_core.py SIGNATURES) and its stack pointer."""
    if data[:4] != b"\0asm":
        raise SystemExit("softcore.wasm: not a WebAssembly module")
    i = 8
    imports: list[tuple[str, str, int]] = []
    types: list[tuple[bytes, bytes]] = []
    func_types: list[int] = []
    exports: dict[str, tuple[int, int]] = {}
    while i < len(data):
        sid = data[i]
        i += 1
        size, i = _leb(data, i)
        end = i + size
        if sid == 1:
            n, j = _leb(data, i)
            for _ in range(n):
                if data[j] != 0x60:
                    raise SystemExit("softcore.wasm: a type is not a function type")
                n_p, j = _leb(data, j + 1)
                params = data[j : j + n_p]
                n_r, j = _leb(data, j + n_p)
                types.append((params, data[j : j + n_r]))
                j += n_r
        elif sid == 2:
            n, j = _leb(data, i)
            for _ in range(n):
                m, j = _name(data, j)
                f, j = _name(data, j)
                kind = data[j]
                imports.append((m, f, kind))
                j += 1
                if kind != 2:
                    break
                flags = data[j]
                j += 1
                _mn, j = _leb(data, j)
                if flags & 1:
                    _mx, j = _leb(data, j)
        elif sid == 3:
            n, j = _leb(data, i)
            for _ in range(n):
                t, j = _leb(data, j)
                func_types.append(t)
        elif sid == 7:
            n, j = _leb(data, i)
            for _ in range(n):
                f, j = _name(data, j)
                kind = data[j]
                idx, j = _leb(data, j + 1)
                exports[f] = (kind, idx)
        elif sid == 11:
            n, _j = _leb(data, i)
            if n:
                raise SystemExit(f"softcore.wasm: {n} data segment(s); a kernel must use no static data")
        i = end
    if imports != [("env", "memory", 2)]:
        raise SystemExit(f"softcore.wasm: imports {imports}, expected only env.memory")
    missing = [k for k in list(signatures) + ["__stack_pointer"] if k not in exports]
    if missing:
        raise SystemExit(f"softcore.wasm: missing exports {missing}")
    for name, sig in signatures.items():
        kind, idx = exports[name]
        if kind != 0 or idx >= len(func_types):
            raise SystemExit(f"softcore.wasm: {name} is not a function of the module")
        args, _, ret = sig.partition("->")
        want = (bytes(_WASM_KIND[k] for k in args), bytes(_WASM_KIND[k] for k in ret))
        if types[func_types[idx]] != want:
            raise SystemExit(f"softcore.wasm: {name} has other argument kinds than {sig!r}")


def kernel_signatures() -> dict[str, str]:
    sys.path.insert(0, str(REPO_ROOT))
    from server import soft_core

    return dict(soft_core.SIGNATURES)


def build_wasm() -> Path:
    env = dict(os.environ)
    env["CARGO_TARGET_WASM32_UNKNOWN_UNKNOWN_RUSTFLAGS"] = " ".join(WASM_FLAGS)
    subprocess.run(
        _cargo() + ["build", "--release", "--target", "wasm32-unknown-unknown"],
        cwd=CRATE, env=env, check=True,
    )
    built = CRATE / "target" / "wasm32-unknown-unknown" / "release" / "softcore.wasm"
    check_wasm(built.read_bytes(), kernel_signatures())
    shutil.copyfile(built, WASM_OUT)
    return WASM_OUT


def build_native() -> None:
    subprocess.run(_cargo() + ["build", "--release"], cwd=CRATE, check=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--native", action="store_true", help="also build the native library for the tests")
    a = ap.parse_args(argv)
    out = build_wasm()
    print(f"wrote {out.relative_to(REPO_ROOT)} ({out.stat().st_size} bytes)")
    if a.native:
        build_native()
        print("built the native library in softcore/target/release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
