"""The compiled soft-body core: the hot loops of one soft-body step in Rust (softcore/).

The physics stays in server/toy_backend.py. A kernel of the core does the work of one block of
NumPy lines there, with the same float32 operations in the same order. In Pyodide (NumPy with no
BLAS: a matrix product adds its terms one by one) the result is the same to the last bit. The
NumPy lines stay as they are: they are the path when the core is not there, and the reference of
the tests (tests/server/test_soft_core.py).

Where the core comes from:

- The page (Pyodide): client/src/preview_worker.js loads client/src/softcore.wasm with Pyodide's
  own memory and registers it as the JS module ``softcore_js``. A kernel then reads and writes the
  NumPy arrays where they are, with no copy.
- Native Python (the tests and the tools): only when the environment variable ``SOFTCORE`` is
  ``native``. The library comes from ``python scripts/build_softcore.py --native`` (the same Rust
  source, built for this machine). The native build has no SIMD, and each SIMD lane of the page's
  build is its own float32 value, so both give the same bits.

``SOFTCORE=off`` turns the core off everywhere. The matrices given to a kernel are the solver's
fixed operators: they are never changed in place (a new matrix is a new object).
"""
from __future__ import annotations

import os
import sys
import weakref
from pathlib import Path
from typing import Any

import numpy as np

# Each kernel and the kinds of its arguments: p = address of an array (0 = none), u = uint32,
# f = float32, d = float64. After "->": the kind of the value it returns (none when absent).
SIGNATURES: dict[str, str] = {
    "shape_sums": "puuupppupppuppp",
    "goal_product": "pppupupp",
    "err_smooth": "ppufupuupp->d",
    "elastic": "ppppuufffffdfp",
    "row_dot": "ppup",
    "step_tail": "ppufpuppdffpppufp->u",
    "rows_mean": "ppup",
    "collapse": "pppupu",
    "part_energy": "pppupu",
}


class _Rows:
    """The non-zero entries of a dense matrix, one row after the other (NumPy's nonzero order)."""

    __slots__ = ("ptr", "idx", "val", "n_rows", "n_cols", "src")

    def __init__(self, m: np.ndarray) -> None:
        r, c = np.nonzero(m)
        self.n_rows, self.n_cols = int(m.shape[0]), int(m.shape[1])
        self.ptr = np.zeros(self.n_rows + 1, dtype=np.uint32)
        np.cumsum(np.bincount(r, minlength=self.n_rows), out=self.ptr[1:])
        self.idx = np.ascontiguousarray(c, dtype=np.uint32)
        self.val = np.ascontiguousarray(m[r, c], dtype=np.float32)
        self.src = m  # keeps the id of the source matrix unique while this entry lives


class SoftCore:
    """One loaded build of the core (``kind`` is "wasm" or "native")."""

    def __init__(self, fns: dict[str, Any], kind: str) -> None:
        self.kind = kind
        self._f = fns
        self._ptrs: dict[int, tuple[Any, int]] = {}
        self._rows: dict[tuple[int, Any], _Rows] = {}
        self._bufs: dict[tuple[int, str], tuple[np.ndarray, int]] = {}

    # -- addresses and operators ------------------------------------------------------------

    @staticmethod
    def addr(a: np.ndarray) -> int:
        return int(a.__array_interface__["data"][0])

    def ptr(self, a: np.ndarray) -> int:
        """The address of a long-lived array (cached: the cache holds a weak reference)."""
        e = self._ptrs.get(id(a))
        if e is not None and e[0]() is a:
            return e[1]
        if not a.flags.c_contiguous:
            raise ValueError("soft_core: an array must be C-contiguous")
        if len(self._ptrs) > 256:
            self._ptrs = {k: v for k, v in self._ptrs.items() if v[0]() is not None}
        p = self.addr(a)
        self._ptrs[id(a)] = (weakref.ref(a), p)
        return p

    def rows(self, m: np.ndarray, transpose: bool = False) -> _Rows:
        """The sparse rows of ``m`` (or of ``m.T``), made once for each matrix object."""
        key = (id(m), transpose)
        r = self._rows.get(key)
        if r is not None and r.src is m:
            return r
        if len(self._rows) > 64:
            self._rows.clear()
        r = _Rows(m.T if transpose else m)
        r.src = m
        self._rows[key] = r
        return r

    def _rp(self, r: _Rows) -> tuple[int, int, int]:
        return self.ptr(r.ptr), self.ptr(r.idx), self.ptr(r.val)

    def u32(self, a: np.ndarray) -> np.ndarray:
        """A uint32 copy of an index array, made once for each array object."""
        key = (id(a), "u32")
        e = self._rows.get(key)  # type: ignore[arg-type]
        if e is not None and e.src is a:
            return e.idx
        if len(self._rows) > 64:
            self._rows.clear()
        e = _Rows.__new__(_Rows)
        e.idx = np.ascontiguousarray(a, dtype=np.uint32)
        e.src = a
        self._rows[key] = e  # type: ignore[index]
        return e.idx

    def row(self, m: np.ndarray, r: int) -> int:
        """The address of row ``r`` of a C-contiguous matrix."""
        return self.ptr(m) + int(r) * int(m.strides[0])

    def buf(self, n: int, dtype: Any = np.float32) -> tuple[np.ndarray, int]:
        """A scratch block of ``n`` values (its contents are free after each kernel)."""
        key = (n, np.dtype(dtype).str)
        b = self._bufs.get(key)
        if b is None:
            a = np.zeros(n, dtype=dtype)
            b = (a, self.ptr(a))
            self._bufs[key] = b
        return b

    # -- kernels ------------------------------------------------------------------------------

    def shape_sums(
        self, pos: np.ndarray, ref_idx: int, use_rel: bool, wm_t: np.ndarray, wq: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        """``centers`` (n_c, 3) and ``pos_rel.T @ wq`` (3, n_q), as in toy_backend step 4."""
        n_c = int(wm_t.shape[0])
        n_q = int(wq.shape[1])
        rc = self.rows(wm_t, transpose=True)
        rq = self.rows(wq)
        _acc, p_acc = self.buf(4 * (n_c + n_q))
        out = np.empty(3 * n_c + 3 * n_q, dtype=np.float32)
        p_out = self.addr(out)
        cp, ci, cv = self._rp(rc)
        qp, qi, qv = self._rp(rq)
        self._f["shape_sums"](
            self.ptr(pos), int(pos.shape[0]), int(ref_idx), 1 if use_rel else 0,
            cp, ci, cv, n_c, qp, qi, qv, n_q,
            p_acc, p_out, p_out + 12 * n_c,
        )
        return out[: 3 * n_c].reshape(n_c, 3), out[3 * n_c :].reshape(3, n_q)

    def goal_product(self, w: np.ndarray, rhs: np.ndarray, out: np.ndarray) -> None:
        """``out[:] = w @ rhs`` (the goal positions, toy_backend step 4)."""
        r = self.rows(w)
        k = int(rhs.shape[0])
        _s, p_s = self.buf(4 * k)
        wp, wi, wv = self._rp(r)
        self._f["goal_product"](wp, wi, wv, int(w.shape[0]), self.ptr(rhs), k, p_s, self.ptr(out))

    def err_smooth(
        self, goal: np.ndarray, pos: np.ndarray, xs0: float, has_shift: bool, nbr: np.ndarray,
        smooth_ok: bool, fast: bool, err2: np.ndarray,
    ) -> float:
        """The shape error in place in ``goal``, the smoothing pass and ``err2`` (see the kernel)."""
        n = int(pos.shape[0])
        _t, p_t = self.buf(3 * n)
        return float(self._f["err_smooth"](
            self.ptr(goal), self.ptr(pos), n, float(xs0), 1 if has_shift else 0,
            self.ptr(self.u32(nbr)), 1 if smooth_ok else 0, 1 if fast else 0, p_t, self.ptr(err2),
        ))

    def elastic(
        self, vel: np.ndarray, err: np.ndarray, err2: np.ndarray | None, stiff: np.ndarray | None,
        mode: int, c0: float, kb: float, hard: float, inv_r2: float, dt32: float, dt2: float, dt2f: float,
    ) -> None:
        n = int(vel.shape[0])
        _k, p_k = self.buf(n)
        self._f["elastic"](
            self.ptr(vel), self.ptr(err), 0 if err2 is None else self.ptr(err2),
            0 if stiff is None else self.ptr(stiff), n, int(mode),
            float(c0), float(kb), float(hard), float(inv_r2), float(dt32), float(dt2), float(dt2f), p_k,
        )

    def row_dot(self, w_addr: int, x: np.ndarray) -> np.ndarray:
        """``w @ x`` for a dense row (its address) and ``x`` (n, 3): a new (3,) array."""
        out = np.empty(3, dtype=np.float32)
        self._f["row_dot"](int(w_addr), self.ptr(x), int(x.shape[0]), self.addr(out))
        return out

    def step_tail(
        self, vel: np.ndarray, pos: np.ndarray, keep: float, vga: np.ndarray, spin: bool,
        cen: np.ndarray | None, skew: np.ndarray | None, vlim_axis: float, vlim2: float, vlim: float,
        wcom_addr: int, vmark: np.ndarray | None, alive: np.ndarray | None, adv: bool, dt32: float,
        vcopy: np.ndarray | None,
    ) -> int:
        return int(self._f["step_tail"](
            self.ptr(vel), self.ptr(pos), int(vel.shape[0]), float(keep), self.addr(vga), 1 if spin else 0,
            0 if cen is None else self.addr(cen), 0 if skew is None else self.addr(skew),
            float(vlim_axis), float(vlim2), float(vlim), int(wcom_addr),
            0 if vmark is None else self.addr(vmark), 0 if alive is None else self.ptr(alive),
            1 if adv else 0, float(dt32), 0 if vcopy is None else self.ptr(vcopy),
        ))

    def collapse(self, pos: np.ndarray, vel: np.ndarray, ts: np.ndarray, ids: np.ndarray) -> None:
        ts32 = self.u32(ts)
        ids32 = self.u32(ids)
        self._f["collapse"](self.ptr(pos), self.ptr(vel), self.ptr(ts32), len(ts32), self.ptr(ids32), len(ids32))

    def part_energy(self, err2: np.ndarray, part: np.ndarray, m64: np.ndarray, n_parts: int) -> np.ndarray:
        """``np.bincount(part, weights=m64 * err2.astype(float64), minlength=n_parts)``."""
        out = np.empty(n_parts, dtype=np.float64)
        p32 = self.u32(part)
        self._f["part_energy"](self.ptr(err2), self.ptr(p32), self.ptr(m64), len(p32), self.addr(out), int(n_parts))
        return out

def _native_lib_path() -> Path:
    root = Path(__file__).resolve().parent.parent / "softcore" / "target" / "release"
    if sys.platform == "win32":
        return root / "softcore.dll"
    if sys.platform == "darwin":
        return root / "libsoftcore.dylib"
    return root / "libsoftcore.so"


def _load_native() -> SoftCore | None:
    import ctypes

    path = Path(os.environ.get("SOFTCORE_LIB", "")) if os.environ.get("SOFTCORE_LIB") else _native_lib_path()
    if not path.is_file():
        raise FileNotFoundError(f"soft_core: no native build at {path} (python scripts/build_softcore.py --native)")
    lib = ctypes.CDLL(str(path))
    kinds = {"p": ctypes.c_void_p, "u": ctypes.c_uint32, "f": ctypes.c_float, "d": ctypes.c_double}
    fns: dict[str, Any] = {}
    for name, sig in SIGNATURES.items():
        args, _, ret = sig.partition("->")
        f = getattr(lib, name)
        f.argtypes = [kinds[k] for k in args]
        f.restype = kinds[ret] if ret else None
        fns[name] = f
    return SoftCore(fns, "native")


def _load_wasm() -> SoftCore | None:
    try:
        import softcore_js  # type: ignore[import-not-found]  # registered by client/src/preview_worker.js
    except ImportError:
        return None
    fns = {name: getattr(softcore_js, name) for name in SIGNATURES}
    return SoftCore(fns, "wasm")


def load() -> SoftCore | None:
    """The core for this process, or None (the NumPy path)."""
    mode = os.environ.get("SOFTCORE", "").strip().lower()
    if mode == "off":
        return None
    if sys.platform == "emscripten":
        return _load_wasm()
    if mode == "native":
        return _load_native()
    return None


CORE: SoftCore | None = load()


def set_core(core: SoftCore | None) -> SoftCore | None:
    """Swap the core (tests: the old and the new step side by side). Returns the one before."""
    global CORE
    old = CORE
    CORE = core
    return old
