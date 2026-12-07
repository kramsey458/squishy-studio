"""The ring time as a material constant (laws/ring_time.py)."""
import numpy as np
import pytest

from laws import fem
from laws import ring_time as rt

from .helpers import rotation

# The research prototype (p03_bdf2_modal.py, BDF2): ring time of mode 1, measured as here.
PROTOTYPE_BDF2 = {("jelly", 300): 2.040, ("gummy", 300): 1.000, ("rubber", 300): 0.617, ("dough", 300): 0.213,
                  ("dough", 180): 0.217}


def measured_ring_time(basis, preset, scheme, steps_per_second):
    dt = 1.0 / steps_per_second
    omega = basis.omega_of(preset)
    target = rt.PRESET_RING_TIME[preset]
    design = rt.design_gains(scheme, omega, dt, target)
    q, v = rt.simulate_modes(scheme, omega, dt, design.gains, min(40.0, 6.0 * target + 2.0), 0.0, 1.0)
    return rt.ring_times(q, v, omega, dt), design


def test_modes_are_m_orthonormal_and_free_of_rigid_motion(basis):
    m3 = np.repeat(basis.mass, 3)
    gram = basis.modes.T @ (m3[:, None] * basis.modes)
    assert np.abs(gram - np.eye(gram.shape[0])).max() < 1e-12
    rigid = fem.rigid_modes(basis.rest, m3)
    assert np.abs(rigid.T @ (m3[:, None] * basis.modes)).max() < 1e-12
    f1 = basis.omega_of("gummy")[0] / (2 * np.pi)
    print(f"Gummy mode 1: {f1:.3f} Hz")
    assert f1 == pytest.approx(3.03, abs=0.01)  # three independent CPU results agree on 3.03 Hz


@pytest.mark.parametrize("scheme", ["bdf2", "sdirk2"])
@pytest.mark.parametrize("steps_per_second", [300, 180])
def test_ring_time_of_each_preset_within_ten_percent(basis, scheme, steps_per_second):
    for preset, target in rt.PRESET_RING_TIME.items():
        rings, design = measured_ring_time(basis, preset, scheme, steps_per_second)
        print(f"{scheme} 1/{steps_per_second} {preset}: target {target} s, mode 1 rings {rings[0]:.3f} s, "
              f"mode 24 {rings[-1]:.3f} s (design {design.ring_time()[-1]:.3f} s), "
              f"gain 1 {design.gains[0]:.5f}, gain 24 {design.gains[-1]:.4f}")
        assert abs(rings[0] / target - 1.0) < 0.10
        assert not design.limited.any()  # a second-order scheme leaves room for the design in every mode
        if scheme == "bdf2" and (preset, steps_per_second) in PROTOTYPE_BDF2:
            assert rings[0] == pytest.approx(PROTOTYPE_BDF2[(preset, steps_per_second)], abs=0.002)


def test_design_reaches_the_target_rate_exactly(basis):
    for preset, target in rt.PRESET_RING_TIME.items():
        omega = basis.omega_of(preset)
        for scheme in ("bdf2", "sdirk2"):
            d = rt.design_gains(scheme, omega, 1 / 300, target)
            assert not d.unreachable.any()
            np.testing.assert_allclose(d.achieved_rate, d.target_rate, rtol=1e-9)
            assert d.ring_time()[0] == pytest.approx(target, rel=1e-9)
        # the theta blend and a filter once a frame (5 substeps) are designed the same way, but
        # once a frame cannot reach the target in every mode of a stiff preset
        for theta in (0.0, 0.3):
            d = rt.design_gains("bdf2", omega, 1 / 300, target, theta=theta, every=5)
            ok = ~d.limited & ~d.unreachable
            np.testing.assert_allclose(d.achieved_rate[ok], d.target_rate[ok], rtol=1e-9)
            assert np.all(d.achieved_rate[d.unreachable] < d.target_rate[d.unreachable])
            print(f"{preset} bdf2 theta {theta}, filter once a frame: unreachable modes "
                  f"{(np.nonzero(d.unreachable)[0] + 1).tolist()}; limited {(np.nonzero(d.limited)[0] + 1).tolist()}")


def test_backward_euler_cannot_hold_the_high_band(basis):
    """A filter can only add damping: under backward Euler the top modes already die faster
    than the design (this is why the ring time needs a second-order scheme)."""
    d = rt.design_gains("be", basis.omega_of("gummy"), 1 / 300, 1.0)
    print(f"BE 1/300 Gummy: limited modes {np.nonzero(d.limited)[0].tolist()}; mode 24 rings "
          f"{d.ring_time()[-1]:.3f} s against the design {np.log(10) / d.target_rate[-1]:.3f} s")
    assert d.limited[-1]
    assert d.ring_time()[-1] < 0.8 * np.log(10) / d.target_rate[-1]


def test_cached_basis_is_identical(boop, tmp_path):
    a = rt.boop_modal_basis(6, mesh=boop, cache_dir=tmp_path)
    assert len(list(tmp_path.glob("boop_modes_*.npz"))) == 1
    b = rt.boop_modal_basis(6, mesh=boop, cache_dir=tmp_path)
    assert np.array_equal(a.modes, b.modes) and np.array_equal(a.omega_ref, b.omega_ref)


# ----------------------------------------------------------------------------- online filter (PyTorch)

def _moved_state(basis, torch, seed=3, angle=1.2, amplitude=0.01):
    """Boop turned by a large rotation, moved, and deformed by its modes (about 1 cm), with a
    velocity that has rigid and elastic parts."""
    rng = np.random.default_rng(seed)
    R = rotation([1.0, 2.0, 3.0], angle)
    n = len(basis.rest)
    shape = (basis.modes @ rng.normal(size=basis.modes.shape[1])).reshape(n, 3)
    shape *= amplitude / np.abs(shape).max()
    x = (basis.rest + shape) @ R.T + np.array([0.3, -0.2, 1.1])
    c = (x * basis.mass[:, None]).sum(0) / basis.mass.sum()
    v_rigid = np.array([0.5, 1.0, -2.0]) + np.cross(np.array([3.0, -1.0, 2.0]), x - c)
    v_el = (basis.modes @ rng.normal(size=basis.modes.shape[1])).reshape(n, 3) @ R.T
    t = lambda a: torch.as_tensor(a, dtype=torch.float64)  # noqa: E731
    return t(x), t(v_rigid), t(v_el), R


def _momenta(x, v, m):
    c = (m[:, None] * x).sum(0) / m.sum()
    return (m[:, None] * v).sum(0), (m[:, None] * np.cross(x - c, v)).sum(0)


def test_filter_keeps_linear_and_angular_momentum(basis):
    torch = pytest.importorskip("torch")
    gains = np.random.default_rng(5).uniform(0.2, 0.99, basis.modes.shape[1])
    for dtype, tol in ((torch.float64, 1e-12), (torch.float32, 1e-5)):
        filt = rt.ModalFilter.from_basis(basis, gains, dtype=dtype)
        x, v_rigid, v_el, _ = _moved_state(basis, torch)
        v = (v_rigid + 3.0 * v_el).to(dtype)
        out = rt.filter_velocity(filt, x.to(dtype), v)
        xn, vn, on = x.numpy(), v.double().numpy(), out.double().numpy()
        p0, l0 = _momenta(xn, vn, basis.mass)
        p1, l1 = _momenta(xn, on, basis.mass)
        scale_p = (basis.mass[:, None] * np.abs(vn)).sum()
        scale_l = (basis.mass[:, None] * np.abs(np.cross(xn - xn.mean(0), vn))).sum()
        removed = np.abs(on - vn).max() / np.abs(vn).max()
        print(f"{dtype}: |dP|/scale {np.abs(p1 - p0).max() / scale_p:.1e}, |dL|/scale "
              f"{np.abs(l1 - l0).max() / scale_l:.1e}, part of v removed {removed:.2f}")
        assert removed > 0.05  # the filter did act
        assert np.abs(p1 - p0).max() / scale_p < tol
        assert np.abs(l1 - l0).max() / scale_l < tol


def test_filter_passes_rigid_motion_unchanged(basis):
    torch = pytest.importorskip("torch")
    filt = rt.ModalFilter.from_basis(basis, np.full(basis.modes.shape[1], 0.5), dtype=torch.float64)
    x, v_rigid, _, _ = _moved_state(basis, torch, amplitude=0.0)
    out = rt.filter_velocity(filt, x, v_rigid)
    assert (out - v_rigid).abs().max() / v_rigid.abs().max() < 1e-12


def test_filter_scales_each_mode_by_its_gain_in_a_turned_body(basis):
    torch = pytest.importorskip("torch")
    k = basis.modes.shape[1]
    gains = np.linspace(0.3, 0.95, k)
    filt = rt.ModalFilter.from_basis(basis, gains, dtype=torch.float64)
    x, _, _, R = _moved_state(basis, torch, amplitude=0.0)     # turned rest shape
    a = np.random.default_rng(11).normal(size=k)
    v = (basis.modes @ a).reshape(-1, 3) @ R.T
    out = rt.filter_velocity(filt, x, torch.as_tensor(v)).numpy() @ R  # back to the rest frame
    q = basis.modes.T @ (np.repeat(basis.mass, 3) * out.ravel())
    np.testing.assert_allclose(q, gains * a, rtol=1e-10, atol=1e-12)


def test_full_space_bdf2_with_filter_rings_as_designed(basis, gummy_linear):
    """Gummy, BDF2 at 1/300 s, the full 9,012-DOF linear model, the PyTorch filter after each
    substep: modal coordinates follow the scalar design, and mode 1 rings 1.0 s."""
    torch = pytest.importorskip("torch")
    import scipy.sparse as sp
    import scipy.sparse.linalg as spla

    from laws import time_stepping as ts

    K, m3 = gummy_linear
    dt = 1 / 300
    omega = basis.omega_of("gummy")
    design = rt.design_gains("bdf2", omega, dt, 1.0)
    lu = {h: spla.splu((sp.diags(m3 / h ** 2) + K).tocsc()) for h in (dt, 2 * dt / 3)}
    solve = lambda s: lu[min(lu, key=lambda h: abs(h - s.h))].solve(m3 * s.target / s.h ** 2)  # noqa: E731
    filt = rt.ModalFilter.from_basis(basis, design.gains, dtype=torch.float64)
    rest = basis.rest.ravel()
    a0 = np.zeros(len(omega))
    a0[0] = 0.02
    a0[1:] = np.random.default_rng(2).normal(size=len(omega) - 1) * 0.005
    u, v, hist = np.zeros_like(rest), basis.modes @ a0, None
    steps = 330
    qs, vs = [], []
    for _ in range(steps):
        u, v, hist = ts.step("bdf2", solve, u, v, dt, hist)
        v = rt.filter_velocity(filt, torch.as_tensor((rest + u).reshape(-1, 3)),
                               torch.as_tensor(v.reshape(-1, 3))).numpy().ravel()
        qs.append(basis.modes.T @ (m3 * u))
        vs.append(basis.modes.T @ (m3 * v))
    q_ref, v_ref = rt.simulate_modes("bdf2", omega, dt, design.gains, steps * dt, 0.0, a0)
    qs, vs = np.array(qs), np.array(vs)
    diff = max(np.abs(qs - q_ref[1:]).max() / np.abs(q_ref).max(), np.abs(vs - v_ref[1:]).max() / np.abs(v_ref).max())
    ring = rt.ring_times(np.r_[[np.zeros_like(a0)], qs], np.r_[[a0], vs], omega, dt)[0]
    print(f"full space vs scalar design: max relative difference {diff:.1e}; mode 1 rings {ring:.3f} s")
    assert diff < 1e-6
    assert ring == pytest.approx(1.0, rel=0.05)


def test_polar_rotation_matches_svd():
    torch = pytest.importorskip("torch")
    from laws.mat3 import polar_rotation

    rng = np.random.default_rng(4)
    A = rng.normal(size=(200, 3, 3))
    A[np.linalg.det(A) < 0, :, 0] *= -1.0
    A *= np.exp(rng.uniform(-6, 2, size=(200, 1, 1)))  # any scale
    U, _, Vt = np.linalg.svd(A)
    R = polar_rotation(torch.as_tensor(A)).numpy()
    assert np.abs(R - U @ Vt).max() < 1e-12


def test_cost_statement():
    """The modal part is 6 n k multiply-adds; the products that PyTorch counts are exactly the
    matrix products of the statement."""
    torch = pytest.importorskip("torch")
    from torch.utils.flop_counter import FlopCounterMode

    count = rt.operation_count(3004, 24)
    assert count["modal"] == 432_576
    assert 0.5e6 < count["total"] < 0.7e6
    rng = np.random.default_rng(0)
    for k in (24, 48):
        n = 3004
        basis = rt.ModalBasis(rng.normal(size=(n, 3)), rng.uniform(1, 2, n), rng.normal(size=(3 * n, k)),
                              np.ones(k), 1.0)
        filt = rt.ModalFilter.from_basis(basis, np.full(k, 0.9))
        x = torch.as_tensor(basis.rest, dtype=torch.float32)
        v = torch.randn(n, 3)
        with FlopCounterMode(display=False) as counter:
            rt.filter_velocity(filt, x, v)
        counted = counter.get_total_flops()
        expected = rt.operation_count(n, k)["matmul_flops"]
        print(f"k = {k}: counted {counted} matmul flops, statement {expected}")
        assert expected <= counted <= expected + 100
