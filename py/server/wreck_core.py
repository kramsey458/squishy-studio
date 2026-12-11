"""The compiled block world of the wrecking courses (wreckcore/, Rust): its loader and its calls.

The block world has no NumPy path: a sequential impulse solver is a loop over contacts. Where the
core comes from:

- The page (Pyodide): client/src/preview_worker.js loads client/src/wreckcore.wasm with Pyodide's
  memory and registers it as the JS module ``wreckcore_js``.
- Native Python: the library of ``python scripts/build_wreckcore.py --native``
  (wreckcore/target/release), or the file in ``WRECKCORE_LIB``. ``WRECKCORE=off`` turns it off.

With no core the wrecking courses still build and draw, but their blocks stand still
(server/wreck.py ``WreckWorld.live`` is False).
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np

# Each kernel and the kinds of its arguments: p = address, u = uint32, f = float32.
SIGNATURES: dict[str, str] = {
    "wk_step": "pppupppupppuppppppufffuff->u",
    "wk_boop": "ppppupppuffffp->u",
}

_addressof = ctypes.addressof
_from_buffer = ctypes.c_char.from_buffer


def addr(a: np.ndarray) -> int:
    try:
        return _addressof(_from_buffer(a))
    except (TypeError, ValueError, BufferError):
        return int(a.__array_interface__["data"][0])


class WreckCore:
    def __init__(self, fns: dict[str, Any], kind: str) -> None:
        self.kind = kind
        self.f = fns


def _lib_path() -> Path:
    root = Path(__file__).resolve().parent.parent / "wreckcore" / "target" / "release"
    if sys.platform == "win32":
        return root / "wreckcore.dll"
    if sys.platform == "darwin":
        return root / "libwreckcore.dylib"
    return root / "libwreckcore.so"


def _load_native() -> WreckCore | None:
    path = Path(os.environ["WRECKCORE_LIB"]) if os.environ.get("WRECKCORE_LIB") else _lib_path()
    if not path.is_file():
        return None
    lib = ctypes.CDLL(str(path))
    kinds = {"p": ctypes.c_void_p, "u": ctypes.c_uint32, "f": ctypes.c_float, "d": ctypes.c_double}
    fns: dict[str, Any] = {}
    for name, sig in SIGNATURES.items():
        args, _, ret = sig.partition("->")
        f = getattr(lib, name)
        f.argtypes = [kinds[k] for k in args]
        f.restype = kinds[ret] if ret else None
        fns[name] = f
    return WreckCore(fns, "native")


def _load_wasm() -> WreckCore | None:
    try:
        import wreckcore_js  # type: ignore[import-not-found]  # registered by client/src/preview_worker.js
    except ImportError:
        return None
    return WreckCore({name: getattr(wreckcore_js, name) for name in SIGNATURES}, "wasm")


def load() -> WreckCore | None:
    if os.environ.get("WRECKCORE", "").strip().lower() == "off":
        return None
    if sys.platform == "emscripten":
        return _load_wasm()
    return _load_native()


_CORE: WreckCore | None = None
_TRIED = False


def core() -> WreckCore | None:
    """The core for this process (loaded on first use: the page registers the module late)."""
    global _CORE, _TRIED
    if not _TRIED or (_CORE is None and sys.platform == "emscripten"):
        _TRIED = True
        _CORE = load()
    return _CORE
