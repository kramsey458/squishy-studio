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

import ctypes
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
    "ring_tail": "ppupppufppdffdffpppufp->u",
    "ext_vel": "pufffpfpf",
    "contact_sums": "ppupppppuup->u",
    "piston_push": "ppppuddddpdpp->u",
    "body_scan": "pppfufpp->u",
    "dense_rows": "puuuuppp->u",
    "rows_mean": "ppup",
    "collapse": "pppupu",
    "part_energy": "pppupu",
    "cluster_rot": "ppppuu->d",
    "plastic": "pppuuufffppfufpup->d",
    "cluster_m": "pppuufffffppp",
    "bones": "ppppppufffppppp",
    "spin_sums": "ppupfppp",
    "limb_pre": "pupp->d",
    "limb_post": "ppu" + "p" * 14 + "dpp->u",
    "crumple": "pppuppppppd",
    "tear": "pppppuupupupupppdddddddudd->d",
    "vol_grad": "ppupupuppppp",
    "edge_pass": "pppppupff",
    "b2_project": "pppupupu" + "p" * 9 + "upffuuffdffpp",
}


_addressof = ctypes.addressof
_from_buffer = ctypes.c_char.from_buffer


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
        """The address of the first value of ``a``. A writable C-contiguous array goes through
        ctypes (about a third of the time of ``__array_interface__``, which makes a dict)."""
        try:
            return _addressof(_from_buffer(a))
        except (TypeError, ValueError, BufferError):  # read-only, not contiguous, or empty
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

    def _trim(self) -> None:
        """Forget the made operators when there are many. Only at the start of a kernel's wrapper:
        a clear in the middle of an argument list frees an array whose address is already in it."""
        if len(self._rows) > 64:
            self._rows.clear()

    def rows(self, m: np.ndarray, transpose: bool = False) -> _Rows:
        """The sparse rows of ``m`` (or of ``m.T``), made once for each matrix object."""
        key = (id(m), transpose)
        r = self._rows.get(key)
        if r is not None and r.src is m:
            return r
        r = self._make_rows(m.T if transpose else m)
        r.src = m
        self._rows[key] = r
        return r

    def _make_rows(self, m: np.ndarray) -> _Rows:
        """``_Rows(m)``: by the core for a float32 matrix (dense_rows: the same entries in the same
        order, a transposed view too), else by NumPy. A torn limb makes three new operators."""
        st = m.strides
        if m.dtype != np.float32 or m.ndim != 2 or m.size == 0 or min(st) < 0 or st[0] % 4 or st[1] % 4:
            return _Rows(m)
        r = _Rows.__new__(_Rows)
        r.n_rows, r.n_cols = int(m.shape[0]), int(m.shape[1])
        r.ptr = np.empty(r.n_rows + 1, dtype=np.uint32)
        args = (self.addr(m), r.n_rows, r.n_cols, st[0] // 4, st[1] // 4, self.addr(r.ptr))
        nnz = int(self._f["dense_rows"](*args, 0, 0))
        r.idx = np.empty(nnz, dtype=np.uint32)
        r.val = np.empty(nnz, dtype=np.float32)
        if nnz:
            self._f["dense_rows"](*args, self.addr(r.idx), self.addr(r.val))
        r.src = m
        return r

    def _rp(self, r: _Rows) -> tuple[int, int, int]:
        return self.ptr(r.ptr), self.ptr(r.idx), self.ptr(r.val)

    def u32(self, a: np.ndarray) -> np.ndarray:
        """A uint32 copy of an index array, made once for each array object."""
        key = (id(a), "u32")
        e = self._rows.get(key)  # type: ignore[arg-type]
        if e is not None and e.src is a:
            return e.idx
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
        self._trim()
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
        self._trim()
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
        self._trim()
        n = int(pos.shape[0])
        _t, p_t = self.buf(3 * n)
        nbr32 = self.u32(nbr)
        return float(self._f["err_smooth"](
            self.ptr(goal), self.ptr(pos), n, float(xs0), 1 if has_shift else 0,
            self.ptr(nbr32), 1 if smooth_ok else 0, 1 if fast else 0, p_t, self.ptr(err2),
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

    def ring_tail(
        self, vel: np.ndarray, pos: np.ndarray, w_addr: int, centers: np.ndarray, prev: np.ndarray, n_p: int,
        inv_dt: float, cm: np.ndarray, radii: np.ndarray, spin_max: float, keep: float, add_rig: float,
        vlim_axis: float, vlim2: float, vlim: float, wcom_addr: int, vmark: np.ndarray | None,
        alive: np.ndarray | None, adv: bool, dt32: float, vcopy: np.ndarray | None,
    ) -> int:
        """``row_dot``, ``spin_sums``, the spin lines of toy_backend and ``step_tail`` in one call."""
        if prev.shape[0] < n_p or centers.shape[0] <= n_p:
            raise ValueError("soft_core: ring_tail needs n_p + 1 centres and n_p old centres")
        return int(self._f["ring_tail"](
            self.ptr(vel), self.ptr(pos), int(vel.shape[0]), int(w_addr), self.addr(centers), self.addr(prev),
            int(n_p), float(inv_dt), self.ptr(cm), self.ptr(radii), float(spin_max), float(keep),
            float(add_rig), float(vlim_axis), float(vlim2), float(vlim), int(wcom_addr),
            0 if vmark is None else self.addr(vmark), 0 if alive is None else self.ptr(alive),
            1 if adv else 0, float(dt32), 0 if vcopy is None else self.ptr(vcopy),
        ))

    def ext_vel(
        self, vel: np.ndarray, g: np.ndarray, air: np.ndarray | None, k_air: float,
        steer: np.ndarray | None, k_st: float,
    ) -> None:
        """``vel += g``, then ``vel += air * k_air`` and ``vel += steer * k_st`` (None: no term)."""
        for t in (air, steer):
            if t is not None and (t.shape != vel.shape or t.dtype != np.float32 or not t.flags.c_contiguous):
                raise ValueError("soft_core: ext_vel needs float32 terms of the shape of vel")
        self._f["ext_vel"](
            self.ptr(vel), int(vel.shape[0]), float(g[0]), float(g[1]), float(g[2]),
            0 if air is None else self.ptr(air), float(k_air), 0 if steer is None else self.addr(steer), float(k_st),
        )

    def contact_sums(
        self, vel: np.ndarray, vb: np.ndarray, part: np.ndarray, m: np.ndarray, alive: np.ndarray | None,
        pos: np.ndarray, thr: np.ndarray, n_p: int, need: bool,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray | None] | None:
        """range_world contacts_end: None when ``need`` is False and nothing changed, else ``j``
        (n_p, 3, a new array), ``den`` and ``num`` (None when no part has a hit). See the kernel."""
        self._trim()
        p32 = self.u32(part)
        out = np.empty(7 * int(n_p))
        r = int(self._f["contact_sums"](
            self.ptr(vel), self.ptr(vb), int(vel.shape[0]), self.ptr(p32), self.ptr(m),
            0 if alive is None else self.ptr(alive), self.ptr(pos), self.addr(thr), int(n_p),
            1 if need else 0, self.addr(out),
        ))
        if r == 1:
            return None
        n3 = 3 * int(n_p)
        return out[:n3].reshape(-1, 3), out[n3 : n3 + n_p], out[n3 + n_p :].reshape(-1, 3) if r == 2 else None

    def body_scan(
        self, pos: np.ndarray, prev: np.ndarray | None, vel: np.ndarray, dt32: float, thr2: float
    ) -> tuple[np.ndarray, np.ndarray]:
        """room_build collide_body: the fast vertices (int indices, a new array) and
        [x min, x max, y min, y max, max step2] (float32; see the kernel)."""
        n = int(pos.shape[0])
        if vel.shape != pos.shape or (prev is not None and prev.shape != pos.shape):
            raise ValueError("soft_core: body_scan needs pos, prev and vel of one shape")
        f, p_f = self.buf(n, np.uint32)
        out = np.empty(5, dtype=np.float32)
        nf = int(self._f["body_scan"](
            self.ptr(pos), 0 if prev is None else self.ptr(prev), self.ptr(vel), float(dt32), n, float(thr2),
            p_f, self.addr(out),
        ))
        return f[:nf].astype(np.intp), out

    def piston_push(
        self, pos: np.ndarray, vel: np.ndarray, vb: np.ndarray | None, idx: np.ndarray, d: Any, plane: float,
        v_pl: float, m: np.ndarray | None, room: float,
    ) -> int:
        """range_world _piston_step: the plate's push on the vertices ``idx`` (see the kernel)."""
        self._trim()
        i32 = self.u32(idx)
        k = len(i32)
        _t, p_t = self.buf(k, np.float64)
        _b, p_b = self.buf(k, np.uint32)
        return int(self._f["piston_push"](
            self.ptr(pos), self.ptr(vel), 0 if vb is None else self.ptr(vb), self.ptr(i32), k,
            float(d[0]), float(d[1]), float(plane), float(v_pl), 0 if m is None else self.ptr(m), float(room), p_t, p_b,
        ))

    def collapse(self, pos: np.ndarray, vel: np.ndarray, ts: np.ndarray, ids: np.ndarray) -> None:
        self._trim()
        ts32 = self.u32(ts)
        ids32 = self.u32(ids)
        self._f["collapse"](self.ptr(pos), self.ptr(vel), self.ptr(ts32), len(ts32), self.ptr(ids32), len(ids32))

    def part_energy(self, err2: np.ndarray, part: np.ndarray, m64: np.ndarray, n_parts: int) -> np.ndarray:
        """``np.bincount(part, weights=m64 * err2.astype(float64), minlength=n_parts)``."""
        self._trim()
        out = np.empty(n_parts, dtype=np.float64)
        p32 = self.u32(part)
        self._f["part_energy"](self.ptr(err2), self.ptr(p32), self.ptr(m64), len(p32), self.addr(out), int(n_parts))
        return out

    # -- the cluster stage (11 clusters, 9 bones) ---------------------------------------------

    def cluster_rot(self, u: np.ndarray, s: np.ndarray, vt: np.ndarray, n_p: int) -> tuple[np.ndarray, float]:
        """``R = U @ Vt`` with the sign fix of U, S and R where ``det(R) < 0`` (U and S in place),
        and ``S[:n_p, 2].min()`` after the fix."""
        r = np.empty_like(u)
        s_min = float(self._f["cluster_rot"](self.addr(u), self.addr(s), self.addr(vt), self.addr(r), int(u.shape[0]), int(n_p)))
        return r, s_min

    def plastic(
        self, s: np.ndarray, vt: np.ndarray, pf: np.ndarray, n_p: int, flow: bool, p_yield: float,
        s_min_p: float, flow_k: float, adj: np.ndarray, cm: np.ndarray, total_mass: float,
        recover: bool, rec_alpha: float, eye: np.ndarray, creep: bool,
    ) -> float:
        """The plastic flow and recovery of ``pf`` in place; ``max(abs(pf - eye))`` when ``creep``."""
        _t, p_t = self.buf(9 * int(n_p))
        return float(self._f["plastic"](
            self.addr(s), self.addr(vt), self.addr(pf), int(n_p), int(pf.shape[0]), 1 if flow else 0,
            float(p_yield), float(s_min_p), float(flow_k), self.ptr(adj), self.ptr(cm), float(total_mass),
            1 if recover else 0, float(rec_alpha), self.ptr(eye), 1 if creep else 0, p_t,
        ))

    def cluster_m(
        self, u: np.ndarray, s: np.ndarray, vt: np.ndarray, mode: int, nu_hi: float, nu_lo: float,
        spd_fade: float, eng_w: float, p_blend: float, pf: np.ndarray | None, eye: np.ndarray | None,
    ) -> np.ndarray:
        """The shape target M of each cluster (a new array)."""
        m = np.empty_like(u)
        self._f["cluster_m"](
            self.addr(u), self.addr(s), self.addr(vt), int(u.shape[0]), int(mode), float(nu_hi), float(nu_lo),
            float(spd_fade), float(eng_w), float(p_blend), 0 if pf is None else self.addr(pf),
            0 if eye is None else self.ptr(eye), self.addr(m),
        )
        return m

    def bones(
        self, centers: np.ndarray, r: np.ndarray, asset: Any, l_scale: float, jl: float, ja: float,
        len_mul: np.ndarray | None, ang_mul: np.ndarray | None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``v_cur``, ``l_cur`` and ``corr`` of the bone links (new arrays)."""
        n_b = len(asset.bone_p)
        v_cur = np.empty((n_b, 3), dtype=np.float32)
        l_cur = np.empty(n_b, dtype=np.float32)
        corr = np.empty((n_b, 3), dtype=np.float32)
        self._trim()
        bp32, bc32 = self.u32(asset.bone_p), self.u32(asset.bone_c)
        self._f["bones"](
            self.addr(centers), self.addr(r), self.ptr(bp32), self.ptr(bc32),
            self.ptr(asset.bone_l_rest), self.ptr(asset.bone_d_rest), n_b, float(l_scale), float(jl), float(ja),
            0 if len_mul is None else self.addr(len_mul), 0 if ang_mul is None else self.addr(ang_mul),
            self.addr(v_cur), self.addr(l_cur), self.addr(corr),
        )
        return v_cur, l_cur, corr

    def spin_sums(
        self, centers: np.ndarray, prev: np.ndarray, n_p: int, v_g: np.ndarray, inv_dt: float,
        cm: np.ndarray, radii: np.ndarray,
    ) -> list[float]:
        """The five dot products of the ring-time damping's spin (see the kernel)."""
        out, p_out = self.buf(8)
        self._f["spin_sums"](
            self.addr(centers), self.addr(prev), int(n_p), self.addr(v_g), float(inv_dt),
            self.ptr(cm), self.ptr(radii), p_out,
        )
        return out[:5].tolist()


    # -- a torn limb (range_hurt DetachedLimb) --------------------------------------------------

    def limb_pre(self, vel: np.ndarray, g: np.ndarray, wm_t: np.ndarray) -> float:
        """``vel += g``; the norm of ``wm_t[2] @ vel``."""
        return float(self._f["limb_pre"](self.ptr(vel), int(vel.shape[0]), self.addr(g), self.row(wm_t, 2)))

    def limb_post(
        self, pos: np.ndarray, vel: np.ndarray, u: np.ndarray, s: np.ndarray, vt: np.ndarray, r: np.ndarray,
        centers: np.ndarray, prev: np.ndarray, pf: np.ndarray, la: Any, p: np.ndarray,
    ) -> tuple[bool, list[float]]:
        """The limb's step after the SVD up to the pieces (see the kernel): the support, and the x
        and y bounds of the positions."""
        out, p_out = self.buf(4)
        sup = self._f["limb_post"](
            self.ptr(pos), self.ptr(vel), int(pos.shape[0]), self.addr(u), self.addr(s), self.addr(vt),
            self.addr(r), self.addr(centers), self.addr(prev), self.addr(pf), self.ptr(la.W_part),
            self.ptr(la.Wq_part_flat), self.ptr(la.q_global), self.row(la.Wm_norm_T, 2), self.ptr(la.cluster_mass),
            self.ptr(la.cluster_rest_radii), self.ptr(la.bone_d_rest), float(la.bone_l_rest), self.addr(p), p_out,
        )
        return bool(sup), out[:4].tolist()

    # -- the hurt state (range_hurt BodyHurtState) ---------------------------------------------

    def crumple(self, m: np.ndarray, r: np.ndarray, s: np.ndarray, pack: tuple[np.ndarray, ...], extra: np.ndarray, dt: float) -> None:
        """The crumple of the hurt parts in ``m`` in place. ``pack``: the entries (cluster, part
        slot, parent cluster or 0xFFFFFFFF, crumple matrix, kink matrix); ``extra``: float64, one
        value a part slot, read and written."""
        cid, slot, pa, cf, kink = pack
        self._f["crumple"](
            self.addr(m), self.addr(r), self.addr(s), len(cid), self.ptr(cid), self.ptr(slot), self.ptr(pa),
            self.ptr(cf), self.ptr(kink), self.ptr(extra), float(dt),
        )

    def tear(
        self, pos: np.ndarray, vel: np.ndarray, wm_t: np.ndarray, pa: int, ch: int, ts: np.ndarray,
        ls: np.ndarray, ids: np.ndarray, w_drive: np.ndarray, w_n: np.ndarray, pull: np.ndarray,
        den_len: float, den_prog: float, neck_k: float, neck_damp: float, pull_drive: float, dt: float,
        ratio: float, has_ts: bool, neck_thin: float, thin_dt: float,
    ) -> float:
        """The pull of one tearing limb (see the kernel); ``pull`` in place. Returns the stretch.
        ``ts``, ``ls`` and ``ids`` are uint32 arrays that live as long as the limb's entry."""
        self._trim()
        rws = self.rows(wm_t)
        rp, ri, rv = self._rp(rws)
        return float(self._f["tear"](
            self.ptr(pos), self.ptr(vel), rp, ri, rv, int(pa), int(ch), self.ptr(ts), len(ts), self.ptr(ls), len(ls),
            self.ptr(ids), len(ids), self.ptr(w_drive), self.ptr(w_n), self.addr(pull), float(den_len),
            float(den_prog), float(neck_k), float(neck_damp), float(pull_drive), float(dt), float(ratio),
            1 if has_ts else 0, float(neck_thin), float(thin_dt),
        ))

    # -- Body 2 (server/body2.py) -----------------------------------------------------------------

    def vol_grad(
        self, pos: np.ndarray, sid: np.ndarray, tri: np.ndarray, csr: np.ndarray, winv: np.ndarray, o: np.ndarray,
    ) -> tuple[np.float32, np.float32, np.ndarray]:
        """Six times the volume in the skin, the sum of winv |grad|^2 and the gradient (S, 3)."""
        self._trim()
        n_s = int(sid.shape[0])
        n_t = int(tri.shape[0])
        _c, p_c = self.buf(3 * (3 * n_t + 1))
        grad = np.empty((n_s, 3), dtype=np.float32)
        out = np.empty(2, dtype=np.float32)
        self._f["vol_grad"](
            self.ptr(pos), self.ptr(sid), n_s, self.ptr(tri), n_t, self.ptr(csr), int(csr.shape[1]),
            self.ptr(winv), self.addr(o), p_c, self.addr(grad), self.addr(out),
        )
        return out[0], out[1], grad

    def edge_pass(
        self, pos: np.ndarray, sid: np.ndarray, edges: np.ndarray, rest: np.ndarray, winv: np.ndarray,
        alive: np.ndarray | None, at_s: float, at_c: float,
    ) -> None:
        """One pass of the skin's edge constraints, in the order of ``edges`` (in place in ``pos``)."""
        self._f["edge_pass"](
            self.ptr(pos), self.ptr(sid), self.ptr(edges), self.ptr(rest), self.ptr(winv), int(edges.shape[0]),
            0 if alive is None else self.ptr(alive), float(at_s), float(at_c),
        )

    def b2_project(
        self, pos: np.ndarray, vel: np.ndarray, sid: np.ndarray, tri: np.ndarray, csr: np.ndarray,
        winv_b: np.ndarray, o: np.ndarray, edges: np.ndarray, rest: np.ndarray, winv_e: np.ndarray,
        alive: np.ndarray | None, at_s: float, at_c: float, passes: int, breathe: bool, target: float,
        soft: float, max_step: float, inv_dt: float, keep: float, want_dv: bool,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
        """One substep of Body 2's breath and skin (see the kernel). Returns ``out`` (v6, den, lam, c,
        moved), the gradient (S, 3) and, with ``want_dv``, the skin's change of velocity (S, 3), not
        yet added to ``vel``."""
        self._trim()
        n_s = int(sid.shape[0])
        n_t = int(tri.shape[0])
        _c, p_c = self.buf(3 * (3 * n_t + 1))
        blk = np.empty((4 if want_dv else 3, n_s, 3), dtype=np.float32)  # the gradient, p0, the breath, dv
        grad = blk[0]
        dv = blk[3] if want_dv else None
        a_blk = self.addr(blk)
        n_b = 12 * n_s  # the bytes of one (S, 3) block
        out = np.empty(5, dtype=np.float32)
        self._f["b2_project"](
            self.ptr(pos), self.ptr(vel), self.ptr(sid), n_s, self.ptr(tri), n_t, self.ptr(csr), int(csr.shape[1]),
            self.ptr(winv_b), self.addr(o), p_c, a_blk, a_blk + n_b, a_blk + 2 * n_b, self.ptr(edges),
            self.ptr(rest), self.ptr(winv_e), int(edges.shape[0]), 0 if alive is None else self.ptr(alive),
            float(at_s), float(at_c), int(passes), 1 if breathe else 0, float(target), float(soft), float(max_step),
            float(inv_dt), float(keep), 0 if dv is None else a_blk + 3 * n_b, self.addr(out),
        )
        return out, grad, dv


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
