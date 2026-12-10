"""The compiled soft-body core (server/soft_core.py, softcore/) gives the physics of the NumPy path.

1. The page's build (client/src/softcore.wasm, committed) exports each kernel of SIGNATURES with
   its argument kinds, imports only the memory and has no data.
2. Each kernel of the native build gives the same bits as the NumPy lines that it replaces, with
   each sum in order. NumPy in Pyodide has no BLAS: its matrix products add the terms one by one.
   Native NumPy uses BLAS (another order of the sums), so the reference sums here are in order.
3. The page's build gives the same bits as the native build on the same memory (Node runs it).
4. The old step (NumPy) and the new step (the core) side by side from the same recorded states:
   the launch, the flight and the crash with torn limbs. Natively, the two paths add some sums in
   another order (BLAS), so the positions agree within a small tolerance, not to the bit. In
   Pyodide the two paths give the same bits (docs/worklog/opus-core.md).

The native checks need ``python scripts/build_softcore.py --native`` (a Rust tool chain). Without
the native build they skip. Check 3 also needs Node.
"""
from __future__ import annotations

import copy
import json
import math
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_softcore  # noqa: E402
from economy_sim import Player, make_core  # noqa: E402

from server import body2, soft_core  # noqa: E402

WASM = REPO / "client" / "src" / "softcore.wasm"
NODE_RUNNER = Path(__file__).resolve().parent / "softcore_node.mjs"
F32 = np.float32


def _native() -> soft_core.SoftCore | None:
    if soft_core.CORE is not None and soft_core.CORE.kind == "native":
        return soft_core.CORE
    try:
        return soft_core._load_native()
    except (FileNotFoundError, OSError):
        return None


NATIVE = _native()
needs_native = pytest.mark.skipif(NATIVE is None, reason="no native build (python scripts/build_softcore.py --native)")


# -- 1. the page's build ---------------------------------------------------------------------------


def test_page_build_has_each_kernel_with_its_argument_kinds() -> None:
    build_softcore.check_wasm(WASM.read_bytes(), dict(soft_core.SIGNATURES))


# -- the kernels on one block of memory ------------------------------------------------------------


@dataclass
class _Ptr:
    off: int
    dtype: np.dtype
    shape: tuple[int, ...]


@dataclass
class _Case:
    """Kernel calls on one block of memory: natively by address, in the page's build by offset."""

    name: str
    size: int = 1 << 22
    top: int = 64  # offset 0 is the null address
    calls: list[tuple[str, list[Any]]] = field(default_factory=list)
    checks: list[tuple[_Ptr, np.ndarray]] = field(default_factory=list)
    returns: list[Any] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.raw = np.zeros(self.size + 64, dtype=np.uint8)
        a = int(self.raw.__array_interface__["data"][0])
        off = (-a) % 64
        self.mem = self.raw[off : off + self.size]
        self.base = a + off

    def clone(self) -> "_Case":
        """The same calls on a copy of the memory (at another address)."""
        c = _Case(self.name, self.size, self.top, self.calls, self.checks, self.returns)
        c.mem[:] = self.mem
        return c

    def put(self, arr: np.ndarray) -> _Ptr:
        arr = np.ascontiguousarray(arr)
        off = self.top
        self.top = (off + arr.nbytes + 15) & ~15
        assert self.top <= self.size
        self.mem[off : off + arr.nbytes] = arr.reshape(-1).view(np.uint8)
        return _Ptr(off, arr.dtype, tuple(arr.shape))

    def zeros(self, shape: tuple[int, ...] | int, dtype: Any = F32) -> _Ptr:
        return self.put(np.zeros(shape, dtype=dtype))

    def get(self, p: _Ptr, mem: np.ndarray | None = None) -> np.ndarray:
        m = self.mem if mem is None else mem
        return m[p.off : p.off + int(np.prod(p.shape)) * p.dtype.itemsize].view(p.dtype).reshape(p.shape).copy()

    def call(self, name: str, *args: Any) -> None:
        self.calls.append((name, list(args)))

    def expect(self, p: _Ptr, value: np.ndarray) -> None:
        self.checks.append((p, np.asarray(value)))

    def _args(self, name: str, args: list[Any], native: bool) -> list[Any]:
        kinds = soft_core.SIGNATURES[name].partition("->")[0]
        assert len(kinds) == len(args), name
        out: list[Any] = []
        for k, a in zip(kinds, args):
            if k == "p":
                out.append(0 if a is None else (self.base + a.off if native else a.off))
            elif k == "u":
                out.append(int(a))
            elif k == "f":
                out.append(float(F32(a)))
            else:
                out.append(float(a))
        return out

    def run_native(self) -> list[Any]:
        assert NATIVE is not None
        return [NATIVE._f[name](*self._args(name, args, True)) for name, args in self.calls]

    def run_wasm(self, tmp: Path, image: np.ndarray) -> tuple[np.ndarray, list[Any]]:
        (tmp / "image.bin").write_bytes(image[: self.top].tobytes())
        calls = [[name, self._args(name, args, False)] for name, args in self.calls]
        (tmp / "calls.json").write_text(json.dumps(calls), encoding="utf-8")
        out = tmp / "out.bin"
        subprocess.run(
            ["node", str(NODE_RUNNER), str(WASM), str(tmp / "image.bin"), str(tmp / "calls.json"), str(out)],
            check=True, capture_output=True, timeout=120,
        )
        res = [math.nan if r == "nan" else r for r in json.loads(out.with_suffix(".bin.json").read_text())]
        return np.frombuffer(out.read_bytes(), dtype=np.uint8), res


def _seq_mm(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """``a @ b`` in float32 with each sum in order (NumPy with no BLAS, as in Pyodide)."""
    out = np.zeros((a.shape[0], b.shape[1]), dtype=F32)
    for k in range(a.shape[1]):
        out = out + a[:, k : k + 1] * b[k : k + 1, :]
    return out


def _limb_asset(asset: Any) -> Any:
    """The LimbAsset of one limb (range_hurt), as a torn limb uses it."""
    from server import range_hurt as rh

    limbs = rh.get_hurt_asset(asset).limbs
    return limbs[sorted(limbs)[0]]


def _cases() -> list[_Case]:
    """Each kernel on Boop's own operators and on states like those of a hard crash."""
    backend = make_core(seed=7).backend
    asset = backend._require_asset()
    base_pos = backend._bodies[0].pos.copy()
    rng = np.random.default_rng(5)
    n = int(asset.Wm_norm_T.shape[1])
    cases: list[_Case] = []

    def body_state(spread: float, far: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        pos = (base_pos + rng.normal(0, spread, (n, 3)) + F32(far) * np.array([1, 0, 0], F32)).astype(F32)
        vel = rng.normal(0, 6.0, (n, 3)).astype(F32)
        return pos, vel

    # shape_sums: in the room and far down the Range (sums relative to one vertex).
    for use_rel, far in ((False, 0.0), (True, 140.0)):
        c = _Case(f"shape_sums rel={use_rel}")
        pos, _ = body_state(0.03, far)
        wm_t, wq = asset.Wm_norm_T, asset.WQ_flat
        rc, rq = NATIVE.rows(wm_t, transpose=True), NATIVE.rows(wq)  # type: ignore[union-attr]
        n_c, n_q = int(wm_t.shape[0]), int(wq.shape[1])
        p = c.put(pos)
        cen, a_out = c.zeros((n_c, 3)), c.zeros((3, n_q))
        c.call(
            "shape_sums", p, n, 7, int(use_rel), c.put(rc.ptr), c.put(rc.idx), c.put(rc.val), n_c,
            c.put(rq.ptr), c.put(rq.idx), c.put(rq.val), n_q, c.zeros(4 * (n_c + n_q)), cen, a_out,
        )
        if use_rel:
            x_ref = pos[7].copy()
            pos_rel = pos - x_ref[None, :]
            c.expect(cen, _seq_mm(wm_t, pos_rel) + x_ref[None, :])
            c.expect(a_out, _seq_mm(pos_rel.T, wq))
        else:
            c.expect(cen, _seq_mm(wm_t, pos))
            c.expect(a_out, _seq_mm(pos.T, wq))
        cases.append(c)

    # goal_product: the goal positions of one preset.
    c = _Case("goal_product")
    w = asset.W_fused_presets[0]
    rw = NATIVE.rows(w)  # type: ignore[union-attr]
    rhs = rng.normal(0, 0.4, (w.shape[1], 3)).astype(F32)
    out = c.zeros((n, 3))
    c.call("goal_product", c.put(rw.ptr), c.put(rw.idx), c.put(rw.val), n, c.put(rhs), w.shape[1], c.zeros(4 * w.shape[1]), out)
    c.expect(out, _seq_mm(w, rhs))
    cases.append(c)

    # err_smooth: no smoothing, smoothing (fast and slow), with and without the Range shift.
    nbr = np.ascontiguousarray(asset.nbr4, dtype=np.uint32)
    for spread, has_shift, smooth_ok, fast in ((0.01, False, True, False), (0.06, False, True, True),
                                                (0.2, True, True, False), (0.2, True, False, True)):
        c = _Case(f"err_smooth spread={spread} shift={has_shift} ok={smooth_ok} fast={fast}")
        pos, _ = body_state(0.0, 90.0 if has_shift else 0.0)
        goal = (pos + rng.normal(0, spread, (n, 3)).astype(F32)).astype(F32)
        xs0 = F32(pos[3, 0]) if has_shift else F32(0.0)
        if has_shift:
            goal[:, 0] -= xs0
        pg, pp, e2 = c.put(goal), c.put(pos), c.zeros(n)
        c.call("err_smooth", pg, pp, n, xs0, int(has_shift), c.put(nbr), int(smooth_ok), int(fast), c.zeros(3 * n), e2)
        err = goal.copy()
        if has_shift:
            err -= pos - np.array([xs0, 0, 0], F32)[None, :]
        else:
            err -= pos
        err_max = max(float(err.max()), -float(err.min()))
        pos_ref = pos.copy()
        if err_max > 0.055 and smooth_ok and (err_max > 0.12 or fast):
            avg = err[nbr[:, 0]]
            avg += err[nbr[:, 1]]
            avg += err[nbr[:, 2]]
            avg += err[nbr[:, 3]]
            avg *= F32(0.25)
            d = (err - avg) * F32(0.18)
            pos_ref += d
            err -= d
        c.expect(pg, err)
        c.expect(pp, pos_ref)
        c.expect(e2, err[:, 0] * err[:, 0] + err[:, 1] * err[:, 1] + err[:, 2] * err[:, 2])
        c.returns.append(err_max)
        cases.append(c)

    # elastic: the fast path, the general push (small and large k) and the hurt state.
    dt = 1.0 / 300.0
    for mode, kb, spread in ((0, 3000.0, 0.01), (1, 3000.0, 0.05), (1, 40000.0, 0.12), (2, 9000.0, 0.15)):
        c = _Case(f"elastic mode={mode} kb={kb}")
        err = rng.normal(0, spread, (n, 3)).astype(F32)
        _, vel = body_state(0.0)
        err2 = (err[:, 0] * err[:, 0] + err[:, 1] * err[:, 1] + err[:, 2] * err[:, 2]).astype(F32)
        stiff = rng.uniform(0.2, 1.6, n).astype(F32)
        hard, inv_r2, dt32 = 0.8, 1.0 / (0.085 * 0.085), F32(dt)
        pv, pe = c.put(vel), c.put(err)
        c.call("elastic", pv, pe, c.put(err2), c.put(stiff) if mode == 2 else None, n, mode,
               kb * dt, kb, hard, inv_r2, dt32, dt * dt, dt * dt, c.zeros(n))
        v_ref, e_ref = vel.copy(), err.copy()
        if mode == 0:
            e_ref *= F32(kb * dt)
            v_ref += e_ref
        else:
            k_eff = F32(kb) * (F32(1.0) + F32(hard) * np.minimum(F32(3.5), err2 * F32(inv_r2)))
            if mode == 2:
                k_eff = k_eff * stiff
            if float(k_eff.max()) * (dt * dt) > 0.16:
                safe = F32(1.0) / (F32(1.0) + np.maximum(F32(0.0), k_eff * F32(dt * dt) - F32(0.14)))
                v_ref += e_ref * (k_eff * dt32 * safe)[:, None]
            else:
                v_ref += e_ref * (k_eff * dt32)[:, None]
        c.expect(pv, v_ref)
        c.expect(pe, e_ref)
        cases.append(c)

    # row_dot, rows_mean, collapse, part_energy.
    c = _Case("row_dot")
    _, vel = body_state(0.0)
    o = c.zeros(3)
    c.call("row_dot", c.put(asset.Wm_norm_T[asset.n_part_clusters]), c.put(vel), n, o)
    c.expect(o, _seq_mm(asset.Wm_norm_T[asset.n_part_clusters][None, :], vel)[0])
    cases.append(c)

    c = _Case("rows_mean and collapse")
    pos, vel = body_state(0.05)
    ts = np.sort(rng.choice(n, 37, replace=False)).astype(np.uint32)
    ids = np.sort(rng.choice(np.setdiff1d(np.arange(n), ts), 80, replace=False)).astype(np.uint32)
    o = c.zeros(3)
    pp, pv = c.put(pos), c.put(vel)
    c.call("rows_mean", pp, c.put(ts), len(ts), o)
    c.call("collapse", pp, pv, c.put(ts), len(ts), c.put(ids), len(ids))

    def mean_in_order(x: np.ndarray) -> np.ndarray:
        s = np.zeros(3, F32)
        for i in ts:
            s = s + x[i]
        return s / F32(len(ts))

    c.expect(o, mean_in_order(pos))
    p_ref, v_ref = pos.copy(), vel.copy()
    p_ref[ids] = mean_in_order(pos)[None, :]
    v_ref[ids] = mean_in_order(vel)[None, :]
    c.expect(pp, p_ref)
    c.expect(pv, v_ref)
    cases.append(c)

    c = _Case("part_energy")
    err2 = rng.uniform(0, 0.02, n).astype(F32)
    part = rng.integers(0, 7, n).astype(np.uint32)
    m64 = rng.uniform(0.001, 0.02, n)
    o = c.zeros(7, np.float64)
    c.call("part_energy", c.put(err2), c.put(part), c.put(m64), n, o, 7)
    c.expect(o, np.bincount(part, weights=m64 * err2.astype(np.float64), minlength=7))
    cases.append(c)

    # The cluster stage: rotations (one cluster mirrored), plastic memory, shape targets, bones, spin.
    def bmm(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return np.stack([_seq_mm(a[i], b[i]) for i in range(a.shape[0])]).astype(F32)

    def det(a: np.ndarray) -> np.ndarray:
        return (
            a[:, 0, 0] * (a[:, 1, 1] * a[:, 2, 2] - a[:, 1, 2] * a[:, 2, 1])
            - a[:, 0, 1] * (a[:, 1, 0] * a[:, 2, 2] - a[:, 1, 2] * a[:, 2, 0])
            + a[:, 0, 2] * (a[:, 1, 0] * a[:, 2, 1] - a[:, 1, 1] * a[:, 2, 0])
        )

    n_c, n_p = int(asset.eye_parts.shape[0]), int(asset.n_part_clusters)
    f_all = (np.eye(3, dtype=F32)[None] + rng.normal(0, 0.35, (n_c, 3, 3))).astype(F32)
    f_all[3] = f_all[3] @ np.diag([1.0, 1.0, -1.0]).astype(F32)
    f_all[5] *= F32(0.4)
    u0, s0, vt0 = np.linalg.svd(f_all)
    c = _Case("cluster_rot")
    pu, ps, pr = c.put(u0), c.put(s0), c.zeros((n_c, 3, 3))
    c.call("cluster_rot", pu, ps, c.put(vt0), pr, n_c, n_p)
    u1, s1 = u0.copy(), s0.copy()
    r1 = bmm(u1, vt0)
    neg = det(r1) < 0.0
    assert neg.any()
    u1[neg, :, 2] *= -1.0
    s1[neg, 2] *= -1.0
    r1[neg] = bmm(u1[neg], vt0[neg])
    c.expect(pu, u1)
    c.expect(ps, s1)
    c.expect(pr, r1)
    c.returns.append(float(s1[:n_p, 2].min()))
    cases.append(c)

    for flow, recover, creep in ((True, True, True), (False, True, False)):
        c = _Case(f"plastic flow={flow}")
        pf = (asset.eye_parts + rng.normal(0, 0.05, (n_c, 3, 3))).astype(F32)
        p_yield, s_min_p, flow_k, alpha = F32(0.45), F32(0.75), F32(0.9), F32(0.003)
        tm = F32(5.762575626373291)
        ppf = c.put(pf)
        c.call("plastic", c.put(s1), c.put(vt0), ppf, n_p, n_c, int(flow), p_yield, s_min_p, flow_k,
               c.put(asset.cluster_adj), c.put(asset.cluster_mass), tm, int(recover), alpha, c.put(asset.eye_parts),
               int(creep), c.zeros(9 * n_p))
        ref = pf.copy()
        if flow:
            excess = np.maximum(F32(0.0), p_yield - s1[:n_p, 2])
            v_p = vt0[:n_p].transpose(0, 2, 1)
            s_pl = np.clip(s1[:n_p], s_min_p, F32(1.02))
            s_sym = bmm(v_p * s_pl[:, None, :], vt0[:n_p])
            fw = np.minimum(F32(0.18), excess * flow_k)
            ref[:n_p] += (s_sym - ref[:n_p]) * fw[:, None, None]
            adj_f = _seq_mm(asset.cluster_adj, ref[:n_p].reshape(n_p, 9)).reshape(n_p, 3, 3)
            ref[:n_p] = F32(0.88) * ref[:n_p] + F32(0.12) * adj_f
            w_m = asset.cluster_mass / tm
            ref[n_p] = _seq_mm(w_m[None, :], ref[:n_p].reshape(n_p, 9)).reshape(3, 3)
        if recover:
            ref += (asset.eye_parts - ref) * alpha
        c.expect(ppf, ref)
        c.returns.append(float(np.max(np.abs(ref - asset.eye_parts))) if creep else -1.0)
        cases.append(c)

    for mode in (0, 1):
        c = _Case(f"cluster_m mode={mode}")
        pf = (asset.eye_parts + rng.normal(0, 0.05, (n_c, 3, 3))).astype(F32)
        nu_hi, nu_lo, spd, eng, pbl = F32(1.35), F32(1.1), F32(0.7), F32(0.4), F32(0.92)
        pm = c.zeros((n_c, 3, 3))
        c.call("cluster_m", c.put(u1), c.put(s1), c.put(vt0), n_c, mode, nu_hi, nu_lo, spd, eng, pbl,
               c.put(pf) if mode else None, c.put(asset.eye_parts) if mode else None, pm)
        sc = np.clip(s1, F32(0.55), F32(1.70))
        j = np.clip(sc[:, 0] * sc[:, 1] * sc[:, 2], F32(0.45), F32(2.05))
        if mode:
            fade = np.clip((j - F32(0.55)) / F32(0.25), F32(0.0), F32(1.0)) * spd * eng
            pb = pbl * fade
            fp = (F32(1.0) - pb)[:, None, None] * asset.eye_parts + pb[:, None, None] * pf
            jp = np.clip(det(fp), F32(0.55), F32(1.05))
            vol = nu_hi * (F32(1.0) - j / jp)
        else:
            vol = np.where(j > F32(0.72), nu_hi, nu_lo) * (F32(1.0) - j)
        st = np.clip(F32(1.0) + vol[:, None] / sc, F32(0.72), F32(1.36))
        m_ref = bmm(u1 * st[:, None, :], vt0)
        if mode:
            m_ref = bmm(m_ref, fp)
        c.expect(pm, m_ref)
        cases.append(c)

    cen = (asset.cluster_rest_centers[[*range(n_p), 0]] + rng.normal(0, 0.03, (n_c, 3))).astype(F32)
    bp, bc = asset.bone_p.astype(np.uint32), asset.bone_c.astype(np.uint32)
    n_b = len(bp)
    for hurt in (False, True):
        c = _Case(f"bones hurt={hurt}")
        lm = rng.uniform(0.0, 1.0, n_b).astype(F32)
        am = rng.uniform(0.0, 1.0, n_b).astype(F32)
        l_scale, jl, ja = (F32(1.0), F32(0.76), F32(0.28)) if hurt else (F32(0.94), F32(0.76), F32(0.21))
        pv, pl, pc = c.zeros((n_b, 3)), c.zeros(n_b), c.zeros((n_b, 3))
        c.call("bones", c.put(cen), c.put(r1), c.put(bp), c.put(bc), c.put(asset.bone_l_rest), c.put(asset.bone_d_rest),
               n_b, l_scale, jl, ja, c.put(lm) if hurt else None, c.put(am) if hurt else None, pv, pl, pc)
        v_cur = cen[bc] - cen[bp]
        l_cur = np.maximum(F32(1e-4), np.sqrt(v_cur[:, 0] * v_cur[:, 0] + v_cur[:, 1] * v_cur[:, 1] + v_cur[:, 2] * v_cur[:, 2]))
        r_mid = F32(0.5) * (r1[bp] + r1[bc])
        d_ang = bmm(r_mid, asset.bone_d_rest[:, :, None])[:, :, 0] - v_cur
        if hurt:
            d_len = v_cur * (asset.bone_l_rest / l_cur - F32(1.0))[:, None]
            corr = d_len * (jl * lm)[:, None] + d_ang * (ja * am)[:, None]
        else:
            d_len = v_cur * ((asset.bone_l_rest * l_scale) / l_cur - F32(1.0))[:, None]
            corr = d_len * jl + d_ang * ja
        c.expect(pv, v_cur)
        c.expect(pl, l_cur)
        c.expect(pc, corr)
        cases.append(c)

    c = _Case("spin_sums")
    prev = (cen[:n_p] + rng.normal(0, 0.01, (n_p, 3))).astype(F32)
    v_g = rng.normal(0, 3.0, 3).astype(F32)
    inv_dt = F32(300.0)
    po = c.zeros(5)
    c.call("spin_sums", c.put(cen), c.put(prev), n_p, c.put(v_g), inv_dt, c.put(asset.cluster_mass),
           c.put(asset.cluster_rest_radii), po)
    rc = cen[:n_p] - cen[n_p][None, :]
    vc = (cen[:n_p] - prev) * inv_dt - v_g[None, :]
    cm = asset.cluster_mass

    def dot(x: np.ndarray) -> F32:
        return _seq_mm(cm[None, :], x[:, None])[0, 0]

    c.expect(po, np.array([
        dot(rc[:, 1] * vc[:, 2] - rc[:, 2] * vc[:, 1]), dot(rc[:, 2] * vc[:, 0] - rc[:, 0] * vc[:, 2]),
        dot(rc[:, 0] * vc[:, 1] - rc[:, 1] * vc[:, 0]), dot(rc[:, 0] * rc[:, 0] + rc[:, 1] * rc[:, 1] + rc[:, 2] * rc[:, 2]),
        dot(asset.cluster_rest_radii * asset.cluster_rest_radii),
    ], dtype=F32))
    cases.append(c)

    # A torn limb's step (range_hurt DetachedLimb._advance_numpy, with each sum in order).
    la = _limb_asset(asset)
    nl = int(la.rest_pos.shape[0])
    for drag_on, plastic, far in ((True, True, 0.0), (False, False, 260.0)):
        c = _Case(f"limb drag={drag_on} plastic={plastic}")
        lpos = (la.rest_pos + rng.normal(0, 0.012, (nl, 3)) + np.array([far, 0.02, 0.0])).astype(F32)
        lpos[: nl // 6, 1] = -0.01  # some vertices under the floor
        lvel = rng.normal(0, 4.0, (nl, 3)).astype(F32)
        lvel[: nl // 9] *= F32(25.0)  # some over the speed cap
        g = (np.array([0.0, -9.81, 0.0], F32) * F32(1.0 / 300.0)).astype(F32)
        pv0, pp0 = c.put(lvel), c.put(lpos)
        c.call("limb_pre", pv0, nl, c.put(g), c.put(la.Wm_norm_T[2]))
        v1 = lvel + g[None, :]
        vc = _seq_mm(la.Wm_norm_T[2][None, :], v1)[0]
        c.returns.append(float(np.sqrt(_seq_mm(vc[None, :], vc[:, None])[0, 0])))
        x_ref = lpos[0].copy()
        pos_rel = lpos - x_ref[None, :]
        centers = (_seq_mm(la.Wm_norm_T, pos_rel) + x_ref[None, :]).astype(F32)
        a_all = _seq_mm(pos_rel.T, la.WQ_flat).reshape(3, 3, 3).transpose(1, 0, 2)
        f_l = bmm(np.ascontiguousarray(a_all), la.A_qq_inv)
        if plastic:
            f_l[0] = f_l[0] * F32(0.7)
        u_l, s_l, vt_l = np.linalg.svd(f_l)
        r_l = bmm(u_l, vt_l)
        prev = (centers[:2] + rng.normal(0, 0.004, (2, 3))).astype(F32)
        pf = (la.eye_clusters + rng.normal(0, 0.02, (3, 3, 3))).astype(F32)
        dt = 1.0 / 300.0
        drag_keep = F32(0.995) if drag_on else F32(1.0)
        lp = np.array([drag_keep, 1.0 if drag_on else 0.0, F32(2.5 * dt * 24.0), 1.0 if plastic else 0.0, 1.2, 0.8, 0.3,
                       la.bone_wp, la.bone_wc, F32(2500.0 * dt), 1.0 / dt, 0.99, 0.01, 60.0, 3600.0, dt, 0.8, 0.3,
                       0.0, np.percentile(lpos[:, 0], 15), np.percentile(lpos[:, 2], 10),
                       np.percentile(lpos[:, 2], 90)], dtype=F32)  # floor y, wall x, lane z0 and z1 (some hits)
        po, ppf = c.zeros(4), c.put(pf)
        c.call("limb_post", pp0, pv0, nl, c.put(u_l), c.put(s_l), c.put(vt_l), c.put(r_l), c.put(centers), c.put(prev),
               ppf, c.put(la.W_part), c.put(la.Wq_part_flat), c.put(la.q_global), c.put(la.Wm_norm_T[2]),
               c.put(la.cluster_mass), c.put(la.cluster_rest_radii), c.put(la.bone_d_rest), la.bone_l_rest, c.put(lp), po)
        v, pos_l, pf_r = v1.copy(), lpos.copy(), pf.copy()
        if drag_on:
            v *= drag_keep
        if plastic and float(s_l[:2, 2].min()) < 0.88:
            excess = np.maximum(F32(0.0), F32(0.88) - s_l[:2, 2])
            s_pl = np.clip(s_l[:2], F32(0.68), F32(1.04))
            s_sym = bmm(vt_l[:2].transpose(0, 2, 1) * s_pl[:, None, :], vt_l[:2])
            fw = np.minimum(F32(0.25), excess * lp[2])
            pf_r[:2] += (s_sym - pf_r[:2]) * fw[:, None, None]
            pf_r[2] = F32(0.5) * (pf_r[0] + pf_r[1])
        s_cl = np.clip(s_l, F32(0.55), F32(1.65))
        j_l = np.clip(s_cl[:, 0] * s_cl[:, 1] * s_cl[:, 2], F32(0.45), F32(2.0))
        s_t = np.clip(F32(1.0) + (lp[4] * (F32(1.0) - j_l))[:, None] / s_cl, F32(0.74), F32(1.34))
        m_l = bmm(u_l * s_t[:, None, :], vt_l)
        if plastic:
            m_l = bmm(m_l, pf_r)
        v_cur = centers[1] - centers[0]
        l_cur = max(1e-4, float(np.sqrt(_seq_mm(v_cur[None, :], v_cur[:, None])[0, 0])))
        d_len = v_cur * F32(la.bone_l_rest / l_cur - 1.0)
        d_ang = _seq_mm(F32(0.5) * (r_l[0] + r_l[1]), la.bone_d_rest[:, None])[:, 0] - v_cur
        corr = d_len * lp[5] + d_ang * lp[6]
        c_rel = np.stack([(centers[0] - corr * lp[7]) - x_ref, (centers[1] + corr * lp[8]) - x_ref]).astype(F32)
        cg_rel = centers[2] - x_ref
        goal_part = _seq_mm(la.W_part, c_rel) + _seq_mm(la.Wq_part_flat, m_l[:2].transpose(0, 2, 1).reshape(6, 3))
        goal_glob = cg_rel[None, :] + _seq_mm(la.q_global, m_l[2].T)
        err = (F32(0.72) * goal_part + F32(0.28) * goal_glob) - pos_rel
        v += err * lp[9]
        v_g = _seq_mm(la.Wm_norm_T[2][None, :], v)[0]
        rc = centers[:2] - centers[2][None, :]
        vcr = (centers[:2] - prev) * lp[10] - v_g[None, :]
        cm2 = la.cluster_mass

        def dot2(x: np.ndarray) -> float:
            return float(_seq_mm(cm2[None, :], x[:, None])[0, 0])

        lx = dot2(rc[:, 1] * vcr[:, 2] - rc[:, 2] * vcr[:, 1])
        ly = dot2(rc[:, 2] * vcr[:, 0] - rc[:, 0] * vcr[:, 2])
        lz = dot2(rc[:, 0] * vcr[:, 1] - rc[:, 1] * vcr[:, 0])
        i_eff = dot2((rc[:, 0] * rc[:, 0] + rc[:, 1] * rc[:, 1]) + rc[:, 2] * rc[:, 2]) + dot2(la.cluster_rest_radii * la.cluster_rest_radii) * 0.65 + 5e-4
        ox, oy, oz = lx / i_eff, ly / i_eff, lz / i_eff
        om2 = ox * ox + oy * oy + oz * oz
        if om2 > 22.0 * 22.0:
            sc = 22.0 / math.sqrt(om2)
            ox, oy, oz = ox * sc, oy * sc, oz * sc
        v *= lp[11]
        v += v_g[None, :] * lp[12]
        if om2 > 0.08:
            rx, ry, rz = (pos_rel[:, k] - cg_rel[k] for k in range(3))
            v[:, 0] += lp[12] * (F32(oy) * rz - F32(oz) * ry)
            v[:, 1] += lp[12] * (F32(oz) * rx - F32(ox) * rz)
            v[:, 2] += lp[12] * (F32(ox) * ry - F32(oy) * rx)
        sp2 = (v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1]) + v[:, 2] * v[:, 2]
        hi = sp2 > lp[14]
        v[hi] *= (lp[13] / np.sqrt(sp2[hi]))[:, None]
        pos_l += v * lp[15]
        tk, rs = lp[16], lp[17]
        below = pos_l[:, 1] < lp[18]
        bi = np.flatnonzero(below)
        pos_l[bi, 1] = lp[18]
        vn = v[bi, 1]
        ci = bi[vn < 0.0]
        rv = -v[ci, 1]
        v[ci, 1] = np.where(rv > 0.35, rv * rs, F32(0.0))
        v[bi, 0] *= tk
        v[bi, 2] *= tk
        li = np.flatnonzero(pos_l[:, 0] < lp[19])
        pos_l[li, 0] = lp[19]
        v[li, 0] = np.maximum(F32(0.0), -v[li, 0] * rs)
        v[li, 1] *= tk
        v[li, 2] *= tk
        zi = np.flatnonzero(pos_l[:, 2] < lp[20])
        pos_l[zi, 2] = lp[20]
        v[zi, 2] = np.maximum(F32(0.0), -v[zi, 2] * rs)
        v[zi, 0] *= tk
        v[zi, 1] *= tk
        zi = np.flatnonzero(pos_l[:, 2] > lp[21])
        pos_l[zi, 2] = lp[21]
        v[zi, 2] = np.minimum(F32(0.0), -v[zi, 2] * rs)
        v[zi, 0] *= tk
        v[zi, 1] *= tk
        c.expect(pv0, v)
        c.expect(pp0, pos_l)
        c.expect(ppf, pf_r)
        c.expect(po, np.array([pos_l[:, 0].min(), pos_l[:, 0].max(), pos_l[:, 1].min(), pos_l[:, 1].max()], F32))
        c.returns.append(int(below.any()))
        cases.append(c)

    # The hurt state (range_hurt BodyHurtState): the crumple of the hurt parts in the shape targets
    # (a cluster in two parts, a kinked limb, a part at its crush cap) and the pull of a tearing limb.
    from server import range_hurt as rh

    c = _Case("crumple")
    m0 = (asset.eye_parts + rng.normal(0, 0.2, (n_c, 3, 3))).astype(F32)
    s_c = s1.copy()
    s_c[[1, 3, 7], 2] = F32(0.61)
    s_c[[0, 2], 2] = F32(0.93)
    limb_p = 5
    kink_r = rh._rot_axis_angle(np.array([-0.55, 0.10, 0.85], F32), math.radians(88.0))
    d_loc = np.array([0.3, -0.9, 0.2], F32)
    plan = [  # (part slot, cluster, parent cluster of a kinked limb)
        *[(0, cl, None) for cl in (1, 0, 2, 3)],
        *[(1, cl, rh.LIMB_PARENT_CLUSTER[limb_p]) for cl in rh.PART_CLUSTERS[limb_p]],
        (2, 1, None), (2, 7, None),
    ]
    cfs = [rh._make_crumple_matrix(d_loc + F32(0.1 * k), 0.7 + 0.01 * k, 0.2) for k in range(len(plan))]
    extra0 = np.array([0.0, 0.05, 0.1599], np.float64)
    dt = 1.0 / 300.0
    pm, px = c.put(m0), c.put(extra0)
    c.call("crumple", pm, c.put(r1), c.put(s_c), len(plan), c.put(np.array([e[1] for e in plan], np.uint32)),
           c.put(np.array([e[0] for e in plan], np.uint32)),
           c.put(np.array([0xFFFFFFFF if e[2] is None else e[2] for e in plan], np.uint32)),
           c.put(np.stack(cfs)), c.put(np.stack([kink_r if e[2] is not None else np.zeros((3, 3), F32) for e in plan])),
           px, dt)
    m_ref, x_ref = m0.copy(), extra0.copy()
    for (slot, cl, pa_c), cf in zip(plan, cfs):  # range_hurt crumple, each product in order
        if float(s_c[cl, 2]) < 0.78 and x_ref[slot] < 0.16:
            x_ref[slot] = min(0.16, x_ref[slot] + (0.78 - float(s_c[cl, 2])) * dt * 2.5)
        x = float(x_ref[slot])
        cf_eff = _seq_mm(cf, np.diag([1.0 + 0.35 * x, 1.0 - x, 1.0 + 0.35 * x]).astype(F32)) if x > 1e-4 else cf
        if pa_c is not None:
            m_kink = _seq_mm(_seq_mm(r1[pa_c], kink_r), cf_eff)
            m_ref[cl] = F32(0.32) * _seq_mm(m_ref[cl], cf_eff) + F32(0.68) * m_kink
        else:
            m_ref[cl] = _seq_mm(m_ref[cl], cf_eff)
    assert x_ref[2] == 0.16 and 0.0 < x_ref[0] < 0.16
    c.expect(pm, m_ref)
    c.expect(px, x_ref)
    cases.append(c)

    hc = rh.get_hurt_asset(asset)

    def nrm(v: np.ndarray) -> float:
        return float(np.sqrt(_seq_mm(v[None, :], v[:, None])[0, 0]))

    def mean_rows(x: np.ndarray, idx: np.ndarray) -> np.ndarray:
        s = np.zeros(3, F32)
        for i in idx:
            s = s + x[i]
        return s / F32(len(idx))

    for part, shift, drive in ((3, 0.11, 400.0), (6, 0.0, 180.0)):
        c = _Case(f"tear part={part} shift={shift}")
        la = hc.limbs[part]
        pos, vel = body_state(0.004)
        pos[la.tet_ids] += np.array([shift, -0.5 * shift, 0.3 * shift], F32)
        pull = rng.normal(0, 1, 3).astype(F32)
        pull = (pull / F32(np.linalg.norm(pull))).astype(F32)
        wm = asset.Wm_norm_T
        rows = NATIVE.rows(wm)  # type: ignore[union-attr]
        pa_c, ch_c = rh.LIMB_PARENT_CLUSTER[part], rh.PART_CLUSTERS[part][-1]
        ts = la.trunk_seam_global.astype(np.uint32)
        ls = la.tet_ids[la.seam_local].astype(np.uint32)
        ids = la.tet_ids.astype(np.uint32)
        assert np.unique(ts).size == ts.size and np.unique(ids).size == ids.size
        w_n = la.neck_w
        w_drive = F32(0.55) + F32(0.45) * w_n
        den_len, den_prog, neck_k, neck_damp, neck_thin = max(1e-4, hc.limb_rest_len[part]), 1.45, 55.0, 9.0, 0.48
        m_ts = float(asset.vert_mass[ts].sum())
        ratio = float(np.dot(la.vert_mass, w_drive)) / m_ts
        thin_dt = min(1.0, dt * 28.0)
        pp, pv, ppull = c.put(pos), c.put(vel), c.put(pull)
        c.call("tear", pp, pv, c.put(rows.ptr), c.put(rows.idx), c.put(rows.val), pa_c, ch_c, c.put(ts), len(ts),
               c.put(ls), len(ls), c.put(ids), len(ids), c.put(w_drive), c.put(w_n), ppull, den_len, den_prog,
               neck_k, neck_damp, drive, dt, ratio, 1, neck_thin, thin_dt)
        sep = _seq_mm(wm[ch_c][None, :], pos)[0] - _seq_mm(wm[pa_c][None, :], pos)[0]
        sep_len = nrm(sep)
        stretch = sep_len / den_len
        u_sep = sep / F32(sep_len) if sep_len > 1e-4 else pull
        out_d = u_sep * F32(0.85) + pull * F32(0.15)
        on = nrm(out_d)
        pd = out_d / F32(on) if on > 1e-4 else pull
        trunk, limb = mean_rows(pos, ts), mean_rows(pos, ls)
        gap = limb - trunk
        gap_len = nrm(gap)
        v_rel = mean_rows(vel, ls) - mean_rows(vel, ts)
        prog = max(0.0, min(1.0, (stretch - 1.0) / den_prog))
        soften = max(0.10, 1.0 - 0.85 * prog * prog)
        f = -(gap * F32(neck_k * soften) + v_rel * F32(neck_damp)) + pd * F32(drive)
        f_mag = nrm(f)
        if f_mag > 260.0:
            f *= F32(260.0 / f_mag)
        dv = f * F32(dt)
        v_ref, p_ref = vel.copy(), pos.copy()
        v_ref[ids] += dv[None, :] * w_drive[:, None]
        v_ref[ts] -= dv[None, :] * F32(ratio)
        necking = gap_len > 0.015 and prog > 0.05
        if necking:
            u_g = gap / F32(gap_len)
            pts = p_ref[ids] - limb[None, :]
            rad = pts - _seq_mm(pts, u_g[:, None]) * u_g[None, :]
            p_ref[ids] -= rad * (w_n * F32(neck_thin * prog * thin_dt))[:, None]
        assert necking == (shift > 0.0) and (f_mag > 260.0) == (drive > 300.0), (necking, f_mag)
        c.expect(pv, v_ref)
        c.expect(pp, p_ref)
        c.expect(ppull, pd)
        c.returns.append(stretch)
        cases.append(c)

    # step_tail: damping and spin, the speed limit, the internal-force balance (all vertices and
    # the alive ones only), the advance and the velocity copy.
    for spin, wcom_kind, vscale in ((False, None, 1.0), (True, "all", 1.0), (True, "alive", 30.0)):
        c = _Case(f"step_tail spin={spin} wcom={wcom_kind} v={vscale}")
        pos, vel = body_state(0.05)
        vel = (vel * F32(vscale)).astype(F32)
        keep, vga = F32(0.9931), np.array([0.01, -0.02, 0.003], F32)
        cen = pos.mean(axis=0).astype(F32)
        skew = rng.normal(0, 0.05, (3, 3)).astype(F32)
        vlim = 60.0
        wcom = asset.Wm_norm_T[asset.n_part_clusters].astype(F32)
        vmark = rng.normal(0, 0.3, 3).astype(F32)
        alive = (rng.uniform(size=n) > 0.15) if wcom_kind == "alive" else None
        dt32 = F32(1.0 / 300.0)
        pv, pp, vc = c.put(vel), c.put(pos), c.zeros((n, 3))
        c.call(
            "step_tail", pv, pp, n, keep, c.put(vga), int(spin), c.put(cen), c.put(skew),
            vlim * 0.577, vlim * vlim, vlim, c.put(wcom) if wcom_kind else None,
            c.put(vmark) if wcom_kind else None, c.put(alive.astype(np.uint8)) if alive is not None else None,
            1, dt32, vc,
        )
        v = vel * keep
        v += vga[None, :]
        if spin:
            v += _seq_mm(pos - cen[None, :], skew)
        clamped = 0
        if float(v.max()) > vlim * 0.577 or float(v.min()) < -vlim * 0.577:
            s2 = (v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1]) + v[:, 2] * v[:, 2]
            over = s2 > F32(vlim * vlim)
            clamped = int(over.sum())
            v[over] *= (F32(vlim) / np.sqrt(s2[over]))[:, None]
        if wcom_kind:
            dv = _seq_mm(wcom[None, :], v)[0] - vmark
            if alive is not None:
                v[alive] -= dv[None, :]
            else:
                v -= dv[None, :]
        p_ref = pos + v * dt32
        c.expect(pv, v)
        c.expect(pp, p_ref)
        c.expect(vc, v)
        c.returns.append(clamped)
        cases.append(c)

    # ring_tail: v_g, the spin sums, the spin in float64 (no spin, spin, spin over its limit) and
    # the tail, as the lines of toy_backend step 6 and step_tail.
    wrow = asset.Wm_norm_T[n_p].astype(F32)
    cm, radii = asset.cluster_mass, asset.cluster_rest_radii
    cen_r = (asset.cluster_rest_centers[[*range(n_p), 0]] + rng.normal(0, 0.03, (n_p + 1, 3))).astype(F32)
    for spread_prev, vscale, spin_max, wcom_kind in ((1e-7, 0.001, 50.0, None), (0.004, 1.0, 50.0, "all"),
                                                     (0.02, 30.0, 6.0, "alive")):
        c = _Case(f"ring_tail prev={spread_prev} v={vscale} spin_max={spin_max} wcom={wcom_kind}")
        pos, vel = body_state(0.05)
        vel = (vel * F32(vscale)).astype(F32)
        prev = (cen_r[:n_p] + rng.normal(0, spread_prev, (n_p, 3))).astype(F32)
        inv_dt, keep, add_rig = F32(300.0), F32(0.9931), F32(0.0069)
        vlim, dt32 = 60.0, F32(1.0 / 300.0)
        wcom = asset.Wm_norm_T[n_p].astype(F32)
        vmark = rng.normal(0, 0.3, 3).astype(F32)
        alive = (rng.uniform(size=n) > 0.15) if wcom_kind == "alive" else None
        pv, pp, vc = c.put(vel), c.put(pos), c.zeros((n, 3))
        c.call(
            "ring_tail", pv, pp, n, c.put(wrow), c.put(cen_r), c.put(prev), n_p, inv_dt, c.put(cm), c.put(radii),
            spin_max, keep, add_rig, vlim * 0.577, vlim * vlim, vlim, c.put(wcom) if wcom_kind else None,
            c.put(vmark) if wcom_kind else None, c.put(alive.astype(np.uint8)) if alive is not None else None,
            1, dt32, vc,
        )
        v_g = _seq_mm(wrow[None, :], vel)[0]
        rc = cen_r[:n_p] - cen_r[n_p][None, :]
        vc_rel = (cen_r[:n_p] - prev) * inv_dt - v_g[None, :]
        lx, ly, lz, i_rc, i_rad = np.array([
            dot(rc[:, 1] * vc_rel[:, 2] - rc[:, 2] * vc_rel[:, 1]), dot(rc[:, 2] * vc_rel[:, 0] - rc[:, 0] * vc_rel[:, 2]),
            dot(rc[:, 0] * vc_rel[:, 1] - rc[:, 1] * vc_rel[:, 0]),
            dot(rc[:, 0] * rc[:, 0] + rc[:, 1] * rc[:, 1] + rc[:, 2] * rc[:, 2]), dot(radii * radii),
        ], dtype=F32).tolist()
        inv_i = 1.0 / (i_rc + i_rad * 0.65 + 1e-3)
        ox, oy, oz = lx * inv_i, ly * inv_i, lz * inv_i
        om2 = ox * ox + oy * oy + oz * oz
        if om2 > spin_max * spin_max:
            sc_om = spin_max / math.sqrt(om2)
            ox, oy, oz = ox * sc_om, oy * sc_om, oz * sc_om
        assert (om2 > 0.08) == (spread_prev > 1e-6) and (om2 > spin_max * spin_max) == (spin_max < 10.0), om2
        v = vel * keep
        v += (v_g * add_rig)[None, :]
        if om2 > 0.08:
            ar = float(add_rig)
            skew = np.array([[0.0, oz * ar, -oy * ar], [-oz * ar, 0.0, ox * ar], [oy * ar, -ox * ar, 0.0]], dtype=F32)
            v += _seq_mm(pos - cen_r[n_p][None, :], skew)
        clamped = 0
        if float(v.max()) > vlim * 0.577 or float(v.min()) < -vlim * 0.577:
            s2 = (v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1]) + v[:, 2] * v[:, 2]
            over = s2 > F32(vlim * vlim)
            clamped = int(over.sum())
            v[over] *= (F32(vlim) / np.sqrt(s2[over]))[:, None]
        if wcom_kind:
            dv = _seq_mm(wcom[None, :], v)[0] - vmark
            if alive is not None:
                v[alive] -= dv[None, :]
            else:
                v -= dv[None, :]
        c.expect(pv, v)
        c.expect(pp, pos + v * dt32)
        c.expect(vc, v)
        c.returns.append(clamped)
        cases.append(c)

    # ext_vel: the gravity alone, with the air, with the steering, with both (toy_backend step 1
    # and range_world apply_air).
    dt = 1.0 / 300.0
    for air_on, steer_on in ((False, False), (True, False), (False, True), (True, True)):
        c = _Case(f"ext_vel air={air_on} steer={steer_on}")
        _, vel = body_state(0.0)
        g = np.array([0.0, -9.81, 0.0], F32) * dt
        air = rng.normal(0, 40.0, (n, 3)).astype(F32)
        steer = rng.normal(0, 0.02, (n, 3)).astype(F32)
        pv = c.put(vel)
        c.call("ext_vel", pv, n, g[0], g[1], g[2], c.put(air) if air_on else None, F32(dt),
               c.put(steer) if steer_on else None, F32(dt * 300.0))
        v = vel.copy()
        v += g[None, :]
        if air_on:
            v += air * F32(dt)
        if steer_on:
            v += steer * F32(dt * 300.0)
        c.expect(pv, v)
        cases.append(c)

    # contact_sums: nothing changed, a change with no hit, a change with torn parts and hits (and
    # with a pad's kick: the check is skipped). range_world contacts_end and _note_hits.
    n_parts = 7
    part = rng.integers(0, n_parts, n).astype(np.uint32)
    m64 = rng.uniform(0.001, 0.02, n)
    part_m = np.maximum(1e-6, np.bincount(part, weights=m64, minlength=n_parts))
    for kind, need in (("same", 0), ("no hit", 0), ("hit torn", 0), ("same kick", 1)):
        c = _Case(f"contact_sums {kind} need={need}")
        pos, vb = body_state(0.05)
        vel = vb.copy()
        if kind != "same" and kind != "same kick":
            moved = rng.choice(n, 400, replace=False)
            vel[moved] += rng.normal(0, 0.8 if kind == "hit torn" else 1e-4, (400, 3)).astype(F32)
        alive = (rng.uniform(size=n) > 0.2) if kind == "hit torn" else None
        thr = 0.05 * part_m
        out = c.zeros(7 * n_parts, np.float64)
        c.call("contact_sums", c.put(vel), c.put(vb), n, c.put(part), c.put(m64),
               c.put(alive.astype(np.uint8)) if alive is not None else None, c.put(pos), c.put(thr), n_parts, need, out)
        want = np.zeros(7 * n_parts)
        if kind == "same":
            c.returns.append(1)
        else:
            dv = (vel - vb).astype(np.float64)
            if alive is not None:
                dv[~alive] = 0.0
            j = np.stack([np.bincount(part, weights=m64 * dv[:, k], minlength=n_parts) for k in range(3)], axis=1)
            w = m64 * np.sqrt((dv[:, 0] * dv[:, 0] + dv[:, 1] * dv[:, 1]) + dv[:, 2] * dv[:, 2])
            den = np.bincount(part, weights=w, minlength=n_parts)
            hit = bool(np.any(den > thr))
            assert hit == (kind == "hit torn"), (kind, den / thr)
            want[: 3 * n_parts] = j.reshape(-1)
            want[3 * n_parts : 4 * n_parts] = den
            if hit:
                p64 = pos.astype(np.float64)
                num = np.stack([np.bincount(part, weights=w * p64[:, k], minlength=n_parts) for k in range(3)], axis=1)
                want[4 * n_parts :] = num.reshape(-1)
            c.returns.append(2 if hit else 0)
        c.expect(out, want)
        cases.append(c)

    # piston_push: the plate pushes about half of the trunk's vertices, with and without the
    # momentum limit (range_world _piston_step).
    ang = math.radians(-6.0)
    d2 = np.array([math.cos(ang), math.sin(ang)])
    idx = np.sort(rng.choice(n, 900, replace=False)).astype(np.uint32)
    for room in (1e9, 0.4):
        c = _Case(f"piston_push room={room}")
        pos, vel = body_state(0.05)
        vb = (vel + rng.normal(0, 0.01, (n, 3))).astype(F32)
        proj = pos[idx, 0].astype(np.float64) * d2[0] + pos[idx, 1].astype(np.float64) * d2[1]
        plane = float(np.median(proj))
        v_pl = 7.5
        pp, pv, pvb = c.put(pos), c.put(vel), c.put(vb)
        c.call("piston_push", pp, pv, pvb, c.put(idx), len(idx), d2[0], d2[1], plane, v_pl, c.put(m64), room,
               c.zeros(len(idx), np.float64), c.zeros(len(idx), np.uint32))
        behind = proj < plane
        bi = idx[behind]
        gap = plane - proj[behind]
        p_ref, v_ref, vb_ref = pos.copy(), vel.copy(), vb.copy()
        p_ref[bi, 0] += (gap * d2[0]).astype(F32)
        p_ref[bi, 1] += (gap * d2[1]).astype(F32)
        vn = vel[bi, 0].astype(np.float64) * d2[0] + vel[bi, 1].astype(np.float64) * d2[1]
        dv = np.maximum(0.0, v_pl - vn)
        p_add = 0.0
        for x in m64[bi] * dv:
            p_add += x
        assert (p_add > room) == (room < 1e6), p_add
        if p_add > 1e-9 and p_add > room:
            dv *= max(0.0, room) / p_add
        for arr in (v_ref, vb_ref):
            arr[bi, 0] += (dv * d2[0]).astype(F32)
            arr[bi, 1] += (dv * d2[1]).astype(F32)
        c.expect(pp, p_ref)
        c.expect(pv, v_ref)
        c.expect(pvb, vb_ref)
        c.returns.append(int(behind.sum()))
        cases.append(c)

    # body_scan: the start estimated from the speed, the start kept by air_body, and a NaN
    # (room_build collide_body).
    thr2 = F32(0.02 * 0.02)
    for kind in ("estimated", "kept", "nan"):
        c = _Case(f"body_scan {kind}")
        pos, vel = body_state(0.05, 40.0)
        vel[rng.choice(n, 60, replace=False)] *= F32(3.0)
        prev = (pos - rng.normal(0, 0.01, (n, 3))).astype(F32) if kind == "kept" else None
        if kind == "nan":
            pos[17, 1] = np.nan
        dt32 = F32(1.0 / 300.0)
        f_out, o = c.zeros(n, np.uint32), c.zeros(5)
        c.call("body_scan", c.put(pos), c.put(prev) if prev is not None else None, c.put(vel), dt32, n, thr2, f_out, o)
        start = pos - vel * dt32 if prev is None else prev
        dx = pos[:, 0] - start[:, 0]
        dy = pos[:, 1] - start[:, 1]
        step2 = dx * dx + dy * dy
        fast = np.nonzero(step2 > thr2)[0]
        assert 0 < len(fast) < n
        want_f = np.zeros(n, np.uint32)
        want_f[: len(fast)] = fast
        c.expect(f_out, want_f)
        c.expect(o, np.array([pos[:, 0].min(), pos[:, 0].max(), pos[:, 1].min(), pos[:, 1].max(), step2.max()], F32))
        c.returns.append(len(fast))
        cases.append(c)

    # dense_rows: a sparse matrix with a -0.0 and a NaN, by rows and by columns (a transposed
    # view), the count pass and the fill pass (soft_core _Rows).
    base = np.where(rng.uniform(size=(11, 300)) < 0.3, rng.normal(0, 1, (11, 300)), 0.0).astype(F32)
    base[2, 5] = -0.0
    base[4, 7] = np.nan
    for trans in (False, True):
        c = _Case(f"dense_rows transposed={trans}")
        m = base.T if trans else base
        ref = soft_core._Rows(m)
        pm = c.put(base)
        rs, cs = (1, 300) if trans else (300, 1)
        nr, nc = m.shape
        pptr = c.zeros(nr + 1, np.uint32)
        pidx, pval = c.zeros(len(ref.idx), np.uint32), c.zeros(len(ref.val))
        c.call("dense_rows", pm, nr, nc, rs, cs, pptr, None, None)
        c.call("dense_rows", pm, nr, nc, rs, cs, pptr, pidx, pval)
        c.expect(pptr, ref.ptr)
        c.expect(pidx, ref.idx)
        c.expect(pval, ref.val)
        c.returns += [len(ref.idx), len(ref.idx)]
        cases.append(c)

    # Body 2 (server/body2.py): the volume in the skin and its gradient, then the skin's edges
    # (all edges, and a torn skin with some edges dead).
    a2 = body2.build_asset(asset.tet_verts, asset.vert_mass, asset.surf_vert_ids, asset.surf_tris, asset.surf_edges)
    for spread, torn in ((0.0, False), (0.012, False), (0.03, True)):
        c = _Case(f"vol_grad and edge_pass, spread {spread}, torn {torn}")
        pos, _vel = body_state(spread)
        pos[:, 1] *= F32(0.8)
        o = (pos.mean(axis=0) + F32(0.01)).astype(F32)
        rest = (a2.rest_len * F32(1.05)).astype(F32)
        alive = (rng.random(len(a2.edges)) > 0.2).astype(np.uint8) if torn else None
        pp = c.put(pos)
        p_cross = c.zeros(3 * (3 * a2.n_t + 1))
        p_grad, p_out = c.zeros((a2.n_s, 3)), c.zeros(2)
        p_sid, p_winv = c.put(a2.sid), c.put(a2.winv)
        # A nail holds some skin (zero inverse mass) in the torn case.
        w_e = (a2.winv * (rng.random(a2.n_s) > 0.1).astype(F32)).astype(F32) if torn else a2.winv
        p_we = c.put(w_e)
        c.call("vol_grad", pp, p_sid, a2.n_s, c.put(a2.tri), a2.n_t, c.put(a2.csr), a2.csr.shape[1], p_winv,
               c.put(o), p_cross, p_grad, p_out)
        v6, den, g = body2._vol_grad_numpy(a2, pos, o)
        c.expect(p_grad, g)
        c.expect(p_out, np.array([v6, den], F32))
        at_s, at_c = F32(1.2 * a2.at_unit), F32(0.3 * a2.at_unit)
        p_edges, p_rest = c.put(a2.edges), c.put(rest)
        p_alive = None if alive is None else c.put(alive)
        ref = pos.copy()
        for _ in range(2):
            c.call("edge_pass", pp, p_sid, p_edges, p_rest, p_we, len(a2.edges), p_alive, at_s, at_c)
            body2._edge_pass_numpy(a2, ref, rest, alive, at_s, at_c, w_e)
        c.expect(pp, ref)
        cases.append(c)

    # Body 2's fused substep (b2_project): the breath, two skin passes and the velocity, against the
    # NumPy lines of body2.project. A contact holds some skin; the cap of the breath's step acts in
    # some cases; a torn skin has no breath; the velocity goes to vel, or to dv (for the waves).
    for spread, torn, cap, want_dv in ((0.012, False, False, False), (0.012, False, True, True), (0.03, True, False, False)):
        c = _Case(f"b2_project, spread {spread}, torn {torn}, cap {cap}, dv {want_dv}")
        pos, vel = body_state(spread)
        pos[:, 1] *= F32(0.8)
        o = (pos.mean(axis=0) + F32(0.01)).astype(F32)
        rest = (a2.rest_len * F32(1.05)).astype(F32)
        alive = (rng.random(len(a2.edges)) > 0.2).astype(np.uint8) if torn else None
        w_e = (a2.winv * (rng.random(a2.n_s) > 0.1).astype(F32)).astype(F32)
        w_b = (w_e * (rng.random(a2.n_s) > 0.3).astype(F32)).astype(F32)
        target, soft = F32(a2.v6_rest * 1.3), F32(0.02 * a2.den_rest)
        max_step = 1.0e-5 if cap else 1.0
        inv_dt, keep = F32(300.0), F32(0.6 * 300.0)
        at_s, at_c = F32(1.2 * a2.at_unit), F32(0.3 * a2.at_unit)
        pp, pv = c.put(pos), c.put(vel)
        p_grad, p_p0, p_brs = c.zeros((a2.n_s, 3)), c.zeros((a2.n_s, 3)), c.zeros((a2.n_s, 3))
        p_dv = c.zeros((a2.n_s, 3)) if want_dv else None
        p_out = c.zeros(5)
        c.call(
            "b2_project", pp, pv, c.put(a2.sid), a2.n_s, c.put(a2.tri), a2.n_t, c.put(a2.csr), a2.csr.shape[1],
            c.put(w_b), c.put(o), c.zeros(3 * (3 * a2.n_t + 1)), p_grad, p_p0, p_brs, c.put(a2.edges), c.put(rest),
            c.put(w_e), len(a2.edges), None if alive is None else c.put(alive), at_s, at_c, 2, 0 if torn else 1,
            target, soft, max_step, inv_dt, keep, p_dv, p_out,
        )
        rp, rv = pos.copy(), vel.copy()
        sid = a2.sid_i
        p0 = rp[sid]
        v6, den, g = body2._vol_grad_numpy(a2, rp, o, w_b)
        breath = None
        lam = cc = F32(0.0)
        if not torn and float(den) > 0.0:
            cc = v6 - target
            lam = -cc / (den + soft)
            step = g * (w_b * lam)[:, None]
            m2 = float(np.max((step[:, 0] * step[:, 0] + step[:, 1] * step[:, 1]) + step[:, 2] * step[:, 2]))
            if m2 > max_step * max_step:
                step *= F32(max_step / math.sqrt(m2))
            rp[sid] = p0 + step
            breath = step
        for _ in range(2):
            body2._edge_pass_numpy(a2, rp, rest, alive, at_s, at_c, w_e)
        dv = (rp[sid] - p0) * inv_dt
        if breath is not None:
            dv -= breath * keep
        if p_dv is not None:
            c.expect(p_dv, dv)
        else:
            rv[sid] += dv
        c.expect(pp, rp)
        c.expect(pv, rv)
        c.expect(p_grad, g)
        c.expect(p_out, np.array([v6, den, lam, cc, 0.0 if breath is None else 1.0], F32))
        cases.append(c)
    return cases


@pytest.fixture(scope="module")
def cases() -> list[_Case]:
    if NATIVE is None:
        pytest.skip("no native build (python scripts/build_softcore.py --native)")
    return _cases()


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return (math.isnan(a) and math.isnan(b)) or a == b
    return a == b


# -- 2. native kernels against the NumPy lines ------------------------------------------------------


@needs_native
def test_each_kernel_gives_the_bits_of_its_numpy_lines(cases: list[_Case]) -> None:
    for c in cases:
        work = c.clone()
        res = work.run_native()
        for p, want in c.checks:
            np.testing.assert_array_equal(work.get(p), want, err_msg=c.name)
        for got, want in zip(res, c.returns):
            assert _same(got, want), (c.name, got, want)


@needs_native
def test_the_core_makes_the_operators_of_numpy() -> None:
    """The sparse rows that the core makes (dense_rows) are those of NumPy's nonzero, for Boop's
    own operators, a transposed view among them."""
    asset = make_core(seed=7).backend._require_asset()
    assert NATIVE is not None
    for m in (asset.Wm_norm_T.T, asset.Wm_norm_T, asset.WQ_flat, asset.W_fused_presets[0]):
        got, want = NATIVE._make_rows(m), soft_core._Rows(m)
        for f in ("ptr", "idx", "val"):
            g, w = getattr(got, f), getattr(want, f)
            assert g.dtype == w.dtype and g.flags.c_contiguous, f
            np.testing.assert_array_equal(g, w, err_msg=f)
        assert (got.n_rows, got.n_cols) == (want.n_rows, want.n_cols)


@needs_native
def test_a_lookup_never_frees_an_array_of_the_same_call() -> None:
    """The made operators (sparse rows, uint32 copies) are forgotten only at the start of a
    wrapper. Before, a lookup cleared them when there were many, in the middle of an argument
    list: the uint32 copy of the bone parents was freed while its address was in the list (access
    violations in the server suite with the core on, part 3)."""
    from types import SimpleNamespace

    core = soft_core._load_native()
    assert core is not None
    asset = make_core(seed=7).backend._require_asset()
    for k in range(80):
        core.u32(np.arange(k + 1, dtype=np.int64))  # copies that only the cache holds
    n = len(core._rows)
    assert n > 64
    fresh = SimpleNamespace(
        bone_p=asset.bone_p.astype(np.int64), bone_c=asset.bone_c.astype(np.int64),
        bone_l_rest=asset.bone_l_rest, bone_d_rest=asset.bone_d_rest,
    )
    n_c = int(asset.eye_parts.shape[0])
    cen = (asset.cluster_rest_centers[[*range(asset.n_part_clusters), 0]][:n_c]).astype(F32)
    r = np.ascontiguousarray(np.repeat(np.eye(3, dtype=F32)[None], n_c, axis=0))
    got = core.bones(cen, r, fresh, 1.0, F32(0.76), F32(0.28), None, None)
    assert len(core._rows) == 2, "the wrapper forgets the old entries first, then adds its own two"
    for k in range(70):
        core.u32(np.arange(k + 1, dtype=np.int64))
    assert len(core._rows) == 72, "a lookup alone never clears"
    want = soft_core._load_native().bones(cen, r, asset, 1.0, F32(0.76), F32(0.28), None, None)  # type: ignore[union-attr]
    for a, b in zip(got, want):
        np.testing.assert_array_equal(a, b)


# -- 3. the page's build against the native build -----------------------------------------------


@needs_native
@pytest.mark.skipif(shutil.which("node") is None, reason="no Node")
def test_page_build_gives_the_bits_of_the_native_build(cases: list[_Case], tmp_path: Path) -> None:
    for c in cases:
        start = c.mem.copy()
        work = c.clone()
        res_native = work.run_native()
        mem_wasm, res_wasm = c.run_wasm(tmp_path, start)
        top = c.top
        diff = np.flatnonzero(work.mem[:top] != mem_wasm[:top])
        assert diff.size == 0, f"{c.name}: {diff.size} bytes differ, first at offset {diff[:4]}"
        for a, b in zip(res_native, res_wasm):
            assert _same(a, b), (c.name, a, b)


# -- 4. the old and the new step side by side --------------------------------------------------------


LOW = {"helmet": 0, "kneepads": 0, "chestpad": 0}


def _launch(level: int, kit: dict[str, int], launcher: str, pull: float, angle: float) -> Player:
    p = Player(make_core(seed=7))
    p.command({"cmd": "set_preset", "preset": 1})
    p.command({"cmd": "range", "on": True})
    p.wait(0.2)
    p.command({"cmd": "range_kit", "sling": 0, "cannon": 0, **kit, "open": 6})
    p.command({"cmd": "range_level", "level": level})
    p.command({"cmd": "range_kit", "sling": 0, "cannon": 0, **kit, "open": 6})
    p.wait(0.3)
    a = math.radians(angle)
    p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher})
    return p


def _all_positions(p: Player) -> np.ndarray:
    """Boop's vertices and those of each torn limb."""
    body = p.core.backend._bodies[0]
    limbs = [dl.pos for _k, dl in sorted(body.hurt.detached.items())] if body.hurt is not None else []
    return np.concatenate([body.pos, *limbs])


def _ticks(p: Player, n: int, core: soft_core.SoftCore | None) -> None:
    old = soft_core.set_core(core)
    try:
        for _ in range(n):
            p.core.step_tick_bundle()
    finally:
        soft_core.set_core(old)


@needs_native
def test_old_and_new_step_side_by_side_on_recorded_states() -> None:
    """Stage 5 knock-out at the launch (cannon 3, no gear): the launch, the flight, the crash with
    torn limbs and the ground after it. From each recorded state, 3 ticks with each path. The
    vertices of Boop and of each torn limb.

    Measured: the body agrees to about one float32 step of its position (median 0.002 to 0.03 mm,
    99 % of the vertices within 0.13 mm). Sometimes one vertex on the ground differs by 1 to 6 mm:
    its contact decision (stick or slide) flips on one rounding step, and its neighbours follow.
    Body 2 with no ring-out split (2026-12-09): FAILS. At tick 42 + 3 the torn left leg takes a
    contact one rounding step apart: 281 vertices (234 of them the leg) differ by more than 0.1 mm,
    the top by 10.6 mm (11.9 mm in one run of the suite). The next state agrees again. The limits
    stay (the orchestrator, 2026-12-09)."""
    p = _launch(4, {"cannon": 3, **LOW}, "cannon", 0.9, -6.0)
    rw = p.core.backend._range
    seen_torn = False
    n_states = 0
    for t in range(130):
        if t % 6 == 0:
            hurt = p.core.backend._bodies[0].hurt
            seen_torn |= bool(hurt is not None and hurt.detached_parts)
            a = copy.deepcopy(p)
            b = copy.deepcopy(p)
            for k in range(3):
                _ticks(a, 1, None)
                _ticks(b, 1, NATIVE)
                pa, pb = _all_positions(a), _all_positions(b)
                d = np.abs(pa.astype(np.float64) - pb).max(axis=1)
                where = f"tick {t} + {k + 1} ({rw.phase})"
                assert float(np.median(d)) < 5e-5, f"{where}: median {np.median(d) * 1000:.4f} mm"
                assert float(np.percentile(d, 99)) < 3e-4, f"{where}: 99 % {np.percentile(d, 99) * 1000:.4f} mm"
                assert int((d > 1e-4).sum()) < 0.05 * len(d), f"{where}: {int((d > 1e-4).sum())} vertices > 0.1 mm"
                assert float(d.max()) < 1e-2, f"{where}: max {d.max() * 1000:.3f} mm"
            n_states += 1
        _ticks(p, 1, None)
    assert seen_torn, "the recorded states must include torn limbs"
    assert n_states >= 20


@needs_native
@pytest.mark.parametrize(
    "case",
    [
        ("stage 5 knock-out", 4, {"cannon": 3, **LOW}, "cannon", 0.9, -6.0),
        ("stage 1 sling", 0, {"sling": 1}, "sling", 0.9, 20.0),
    ],
    ids=lambda c: c[0],
)
def test_the_same_pull_gives_the_same_flight(case: tuple[Any, ...]) -> None:
    """A whole flight with each path: the same result, the same torn parts, the same distance."""
    _name, level, kit, launcher, pull, angle = case
    out = []
    for core in (None, NATIVE):
        p = _launch(level, kit, launcher, pull, angle)
        rw = p.core.backend._range
        old = soft_core.set_core(core)
        try:
            n = tail = 0
            while n < 600 and tail <= 60:
                if rw.phase != "flight":
                    tail += 1
                p.core.step_tick_bundle()
                n += 1
        finally:
            soft_core.set_core(old)
        run = rw.last_run or {}
        out.append((run.get("result"), run.get("why"), sorted(run.get("gave") or []), run.get("measures", {}).get("distance_m")))
    (r0, w0, g0, d0), (r1, w1, g1, d1) = out
    assert (r0, w0, g0) == (r1, w1, g1)
    assert abs(d0 - d1) < 0.05, (d0, d1)
