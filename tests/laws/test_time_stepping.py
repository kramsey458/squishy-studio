"""Second-order time stepping as backward-Euler-type solves (laws/time_stepping.py)."""
import numpy as np
import pytest

from laws import time_stepping as ts
from laws.ring_time import step_matrix

from .helpers import LinearModel


def run(model, scheme, dt, t_end, theta=0.0):
    x, v, hist = model.x0.copy(), model.v0.copy(), None
    for _ in range(int(round(t_end / dt))):
        x, v, hist = ts.step(scheme, model.solve, x, v, dt, hist, theta=theta)
    return x, v


def measured_orders(scheme, theta=0.0):
    model = LinearModel()
    xe, ve = model.exact(1.0)
    errors = []
    for dt in (1 / 25, 1 / 50, 1 / 100, 1 / 200, 1 / 400):
        x, v = run(model, scheme, dt, 1.0, theta)
        errors.append(max(np.abs(x - xe).max(), np.abs(v - ve).max()))
    errors = np.array(errors)
    return np.log2(errors[:-1] / errors[1:]), errors


@pytest.mark.parametrize("scheme, theta, order", [
    ("be", 0.0, 1.0),
    ("bdf2", 0.0, 2.0),
    ("sdirk2", 0.0, 2.0),
    ("bdf2+sdirk2", 0.0, 2.0),
    ("bdf2", 0.5, 1.0),
])
def test_measured_order_of_convergence(scheme, theta, order):
    orders, errors = measured_orders(scheme, theta)
    print(f"{scheme} theta {theta}: errors {errors}, orders {orders}")
    assert abs(orders[-1] - order) < 0.1, (orders, errors)


def test_bdf2_mapping_equals_direct_bdf2_solve():
    """The target, the step 2 dt / 3 and the velocity rule give the BDF2 step of the coupled
    system (x, v) to round-off."""
    model = LinearModel()
    n = len(model.x0)
    dt = 1 / 300
    I = np.eye(n)
    Minv_K = model.K / model.m[:, None]
    a = model.f / model.m
    # direct: first step backward Euler, then BDF2 on (x, v) as one linear system
    x, v = model.x0.copy(), model.v0.copy()
    A_be = np.block([[I / dt, -I], [Minv_K, I / dt]])
    y = np.linalg.solve(A_be, np.r_[x / dt, v / dt + a])
    xm, vm, x, v = x, v, y[:n], y[n:]
    A2 = np.block([[1.5 / dt * I, -I], [Minv_K, 1.5 / dt * I]])
    direct = []
    for _ in range(299):
        y = np.linalg.solve(A2, np.r_[(4 * x - xm) / (2 * dt), (4 * v - vm) / (2 * dt) + a])
        xm, vm, x, v = x, v, y[:n], y[n:]
        direct.append(np.r_[x, v])
    # the law: one solve of eq. (1) per step
    x, v, hist = model.x0.copy(), model.v0.copy(), None
    mapped = []
    for i in range(300):
        x, v, hist = ts.step("bdf2", model.solve, x, v, dt, hist)
        if i > 0:
            mapped.append(np.r_[x, v])
    direct, mapped = np.array(direct), np.array(mapped)
    rel = np.abs(direct - mapped).max() / np.abs(direct).max()
    print(f"BDF2 mapping vs direct solve: max relative difference {rel:.1e}")
    assert rel < 1e-10


def test_bdf2_target_and_weight_have_the_closed_form():
    rng = np.random.default_rng(1)
    x, v, xm, vm = (rng.normal(size=6) for _ in range(4))
    dt = 1 / 180
    s = ts.bdf2(x, v, xm, vm, dt)
    assert s.h == pytest.approx(2 * dt / 3, rel=1e-15)
    np.testing.assert_allclose(s.target, (4 * x - xm) / 3 + (2 * dt / 9) * (4 * v - vm), rtol=1e-14, atol=1e-15)
    x1 = rng.normal(size=6)
    np.testing.assert_allclose(ts.velocity_after(x1, s), (3 * x1 - 4 * x + xm) / (2 * dt), rtol=1e-12)


def test_sdirk2_as_two_solves_equals_the_butcher_form():
    """Alexander's SDIRK2 on the first-order system y' = A y + b, against the two solves."""
    model = LinearModel()
    n = len(model.x0)
    dt = 1 / 120
    g = ts.SDIRK2_GAMMA
    A = np.block([[np.zeros((n, n)), np.eye(n)], [-model.K / model.m[:, None], np.zeros((n, n))]])
    b = np.r_[np.zeros(n), model.f / model.m]
    L = np.linalg.inv(np.eye(2 * n) - g * dt * A)
    y = np.r_[model.x0, model.v0]
    x, v = model.x0.copy(), model.v0.copy()
    worst = 0.0
    for _ in range(200):
        k1 = L @ (A @ y + b)
        k2 = L @ (A @ (y + (1 - g) * dt * k1) + b)
        y = y + dt * ((1 - g) * k1 + g * k2)
        x, v, _ = ts.step("sdirk2", model.solve, x, v, dt)
        worst = max(worst, np.abs(np.r_[x, v] - y).max() / np.abs(y).max())
    print(f"SDIRK2 two solves vs Butcher form: max relative difference {worst:.1e}")
    assert worst < 1e-10


def test_theta_one_is_backward_euler_and_blend_damps_monotonically():
    assert ts.blend_coefficients(1.0) == (1.0, 0.0, 1.0)
    a1, a0, beta = ts.blend_coefficients(0.0)
    assert (a1, a0, beta) == pytest.approx((4 / 3, -1 / 3, 2 / 3), rel=1e-15)
    model = LinearModel()
    xb, vb = run(model, "be", 1 / 100, 0.5)
    xt, vt = run(model, "bdf2", 1 / 100, 0.5, theta=1.0)
    assert np.array_equal(xb, xt) and np.array_equal(vb, vt)
    # numerical damping: spectral radius of the step map falls as theta grows; never above 1
    hw = np.logspace(-3, 3, 61)
    radii = []
    for theta in (0.0, 0.25, 0.5, 0.75, 1.0):
        S = step_matrix("bdf2", hw, 1.0, theta)
        radii.append(np.abs(np.linalg.eigvals(S)).max(-1))
    radii = np.array(radii)
    assert np.all(radii <= 1.0 + 1e-12)
    assert np.all(np.diff(radii, axis=0) <= 1e-12)


def test_every_scheme_is_stable_for_stiff_modes():
    hw = np.logspace(-3, 4, 71)
    for scheme in ts.SCHEMES:
        rho = np.abs(np.linalg.eigvals(step_matrix(scheme, hw, 1.0))).max(-1)
        assert np.all(rho <= 1.0 + 1e-12), scheme


def test_event_rule():
    assert ts.choose_theta(0.0) == 0.0
    assert ts.choose_theta(0.3, new_contact=True) == 1.0
    assert ts.choose_theta(0.3, after_reset=True) == 1.0
    assert ts.choose_theta(0.3, has_history=False) == 1.0
    model = LinearModel()
    x, v, dt = model.x0, model.v0, 1 / 300
    hist = (x - dt * v, v)
    # BDF2 with an event takes a backward-Euler substep
    xe, ve, _ = ts.step("bdf2", model.solve, x, v, dt, hist, event=True)
    xb, vb, _ = ts.step("be", model.solve, x, v, dt)
    assert np.array_equal(xe, xb) and np.array_equal(ve, vb)
    # "bdf2+sdirk2" with an event takes an SDIRK2 substep
    xe, ve, _ = ts.step("bdf2+sdirk2", model.solve, x, v, dt, hist, event=True)
    xs, vs, _ = ts.step("sdirk2", model.solve, x, v, dt)
    assert np.array_equal(xe, xs) and np.array_equal(ve, vs)


def test_windows_match_the_steps():
    z = np.zeros(3)
    dt = 0.01
    for s in (ts.backward_euler(z, z, dt), ts.bdf2(z, z, z, z, dt), ts.two_step(z, z, z, z, dt, 0.4),
              ts.sdirk2_stage1(z, z, dt), ts.sdirk2_stage2(z, z, z, dt)):
        begin, end = s.window
        assert 0.0 <= begin < end <= 1.0 + 1e-15
        assert (end - begin) * dt == pytest.approx(s.h, rel=1e-12)


def test_history_shift_keeps_the_motion_in_a_changing_moving_frame():
    """BDF2 in a frame whose velocity changes mid-run (as physics/sim.py's co-moving frame does)
    gives the world-frame motion to round-off when the history is shifted."""
    model = LinearModel(anchored=False)  # springs only: translation invariant, plus gravity
    dt = 1 / 300
    x, v, hist = model.x0.copy(), model.v0.copy(), None
    w = np.tile([1.5, -0.4, 0.8], len(model.x0) // 3)
    xf, vf, hf, offset = model.x0.copy(), model.v0 - w, None, np.zeros_like(model.x0)
    worst = 0.0
    for i in range(200):
        if i in (50, 120):
            change = np.tile([-0.7, 2.0, 0.3] if i == 50 else [0.2, 0.1, -1.1], len(model.x0) // 3)
            w = w + change
            vf = vf - change
            hf = ts.shift_history(hf[0], hf[1], change, dt)
        x, v, hist = ts.step("bdf2", model.solve, x, v, dt, hist)
        xf, vf, hf = ts.step("bdf2", model.solve, xf, vf, dt, hf)
        offset = offset + dt * w
        worst = max(worst, np.abs(xf + offset - x).max(), np.abs(vf + w - v).max())
    print(f"moving frame vs world: max difference {worst:.1e}")
    assert worst < 1e-11


def test_runs_on_torch_tensors():
    torch = pytest.importorskip("torch")
    model = LinearModel()
    dt = 1 / 180
    K = torch.as_tensor(model.K)
    m = torch.as_tensor(model.m)
    f = torch.as_tensor(model.f)

    def solve(s):
        return torch.linalg.solve(torch.diag(m / s.h ** 2) + K, m * s.target / s.h ** 2 + f)

    xt, vt, ht = torch.as_tensor(model.x0), torch.as_tensor(model.v0), None
    xn, vn, hn = model.x0.copy(), model.v0.copy(), None
    for scheme in ("bdf2", "sdirk2"):
        for _ in range(20):
            xt, vt, ht = ts.step(scheme, solve, xt, vt, dt, ht)
            xn, vn, hn = ts.step(scheme, model.solve, xn, vn, dt, hn)
    assert torch.is_tensor(xt)
    np.testing.assert_allclose(xt.numpy(), xn, rtol=1e-10, atol=1e-12)
    np.testing.assert_allclose(vt.numpy(), vn, rtol=1e-10, atol=1e-12)
