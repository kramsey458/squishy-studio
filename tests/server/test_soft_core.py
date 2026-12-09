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

from server import soft_core  # noqa: E402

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
    torn limbs and the ground after it. From each recorded state, 3 ticks with each path.

    Measured: the body agrees to about one float32 step of its position (median 0.002 to 0.03 mm,
    99 % of the vertices within 0.13 mm). Sometimes one vertex on the ground differs by 1 to 6 mm:
    its contact decision (stick or slide) flips on one rounding step, and its neighbours follow."""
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
                pa, pb = a.core.backend._bodies[0].pos, b.core.backend._bodies[0].pos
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
