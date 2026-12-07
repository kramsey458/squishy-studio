"""One rest-shape buffer, many laws (laws/rest_shape.py)."""
import math

import numpy as np
import pytest
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.optimize import minimize

from laws import fem

torch = pytest.importorskip("torch")
from laws import neo_hookean as nh  # noqa: E402
from laws import rest_shape as rs  # noqa: E402
from laws.mat3 import det3  # noqa: E402

from .helpers import block_mesh, rotation  # noqa: E402

DOUGH = nh.lame(400e3, 0.4)
GUMMY = nh.lame(80e3, 0.4)


def T(a, dtype=None):
    a = np.asarray(a)
    return torch.as_tensor(a, dtype=dtype or (torch.long if a.dtype.kind == "i" else torch.float64))


def buffers(verts, tets):
    dm = fem.edge_matrices(verts, tets)
    return T(np.linalg.inv(dm)), T(np.abs(np.linalg.det(dm)) / 6.0)


@pytest.fixture
def boop_rest(boop):
    return rs.RestShape(*buffers(boop.verts, boop.tets))


def make_motor(muscle_map, rest, **kwargs):
    """Plan B's motor (the home of the muscle law), built on the original rest shape."""
    motor = pytest.importorskip("training.plan_b.motor")
    return motor.BoopMotor(muscle_map, rest.dm_inv0, **{"max_contraction": 0.30, **kwargs})


def activation(muscle_map, **levels):
    a = torch.zeros(muscle_map.num_groups, dtype=torch.float64)
    for name, value in levels.items():
        a[muscle_map.index_of(name)] = value
    return a


def squashed(boop, s):
    x = boop.verts.copy()
    x[:, 1] *= s
    x[:, [0, 2]] *= s ** -0.5
    return T(x)


def test_writes_are_in_place(boop, boop_rest, muscle_map):
    rest = boop_rest
    buffer, volume = rest.dm_inv, rest.volume
    pointers = (buffer.data_ptr(), volume.data_ptr())
    motor = make_motor(muscle_map, rest)
    rest.set_muscle_part(motor.compute_dm_inv(torch.full((muscle_map.num_groups,), 0.6, dtype=torch.float64)))
    rest.plastic_flow(squashed(boop, 0.75), T(boop.tets), *DOUGH, rs.PlasticParams(2e3, 50.0), 1 / 300)
    rest.heal(1 / 300, 0.1)
    assert rest.dm_inv is buffer and rest.volume is volume
    assert (buffer.data_ptr(), volume.data_ptr()) == pointers
    d, v = rest.compose()
    assert torch.equal(d, buffer) and torch.equal(v, volume)


def test_rest_volume_does_not_drift(boop, boop_rest, muscle_map):
    rest = boop_rest
    tets = T(boop.tets)
    v0 = float(rest.rest_volume())
    x = squashed(boop, 0.75)
    flowing = 0
    for _ in range(60):
        flowing = max(flowing, rest.plastic_flow(x, tets, *DOUGH, rs.PlasticParams(2e3, 50.0), 1 / 300)["flowing"])
    motor = make_motor(muscle_map, rest)                                # all muscles at full: lambda = 0.7
    rest.set_muscle_part(motor.compute_dm_inv(torch.ones(muscle_map.num_groups, dtype=torch.float64)))
    drift = abs(float(rest.rest_volume()) / v0 - 1.0)
    det_err = float((det3(rest.plastic) - 1.0).abs().max())
    print(f"60 plastic writes and all muscles at full (lambda 0.7): rest volume drift {drift:.1e}, max |det S - 1| {det_err:.1e}, "
          f"tets flowing {flowing} of {len(tets)}")
    assert flowing > len(tets) // 2
    assert drift < 1e-13 and det_err < 1e-13
    # growth (det != 1) scales the volume buffer, and the buffer agrees with |det Dm| / 6
    rest.growth = torch.where(T(boop.tet_part) == 0, 1.2, 1.0).to(torch.float64)
    rest.write()
    torch.testing.assert_close(rest.volume, 1.0 / (6.0 * det3(rest.dm_inv).abs()), rtol=1e-12, atol=0.0)


def test_float64_state_keeps_a_float32_buffer_from_drifting(boop):
    """The solver's buffers are float32. Float32 state adds a rounding at each plastic write.
    Float64 state rounds once, at the write into the buffer."""
    dm_inv, vol = buffers(boop.verts, boop.tets)
    tets = T(boop.tets)
    x = squashed(boop, 0.75).float()
    v0 = float(rs.RestShape(dm_inv, vol).rest_volume())
    result = {}
    for name, state in (("float32", None), ("float64", torch.float64)):
        rest = rs.RestShape(dm_inv.float(), vol.float(), state_dtype=state)
        for _ in range(60):
            rest.plastic_flow(x, tets, *DOUGH, rs.PlasticParams(2e3, 50.0), 1 / 300)
        det_buffer = (det3(rest.dm_inv.double()) * det3(rest.dm_inv0.double()).reciprocal() - 1.0).abs().max()
        result[name] = (abs(float(rest.rest_volume()) / v0 - 1.0), float(det_buffer),
                        float((det3(rest.plastic.double()) - 1.0).abs().max()))
    for name, (drift, det_b, det_s) in result.items():
        print(f"60 plastic writes, {name} state, float32 buffer: rest volume drift {drift:.1e}, "
              f"max |det(Dm0 Dm^-1) - 1| {det_b:.1e}, max |det S - 1| {det_s:.1e}")
    assert result["float64"][2] < 1e-13
    assert result["float64"][1] < 1e-5 and result["float64"][0] < 1e-6
    assert result["float64"][2] < result["float32"][2]


def test_energy_falls_at_each_plastic_write(boop, boop_rest):
    rest = boop_rest
    tets = T(boop.tets)
    x = squashed(boop, 0.7)
    before = nh.tet_energies(x, tets, rest.dm_inv, rest.volume, *DOUGH)
    start = float(before.sum())
    for _ in range(30):
        rest.plastic_flow(x, tets, *DOUGH, rs.PlasticParams(5e3, 50.0), 1 / 300)
        after = nh.tet_energies(x, tets, rest.dm_inv, rest.volume, *DOUGH)
        assert bool((after - before <= 1e-12 * before.abs().max()).all())   # every tet
        assert float(after.sum()) < float(before.sum())
        before = after
    print(f"Boop held at 70% height, 30 writes: elastic energy {start:.3f} J -> {float(before.sum()):.3f} J")


def _quasi_static(x, free, tets_t, rest, mu, lam):
    def fun(z):
        y = x.copy()
        y.ravel()[free] = z
        yt = T(y)
        return (float(nh.energy(yt, tets_t, rest.dm_inv, rest.volume, mu, lam)),
                nh.gradient(yt, tets_t, rest.dm_inv, rest.volume, mu, lam).numpy().ravel()[free])
    r = minimize(fun, x.ravel()[free], jac=True, method="L-BFGS-B",
                 options={"gtol": 1e-10, "ftol": 1e-15, "maxiter": 5000})
    y = x.copy()
    y.ravel()[free] = r.x
    return y


def test_dent_of_the_research_block():
    """The research prototype p13: an 8 x 4 x 4 cm Dough block squashed 30% between frictionless
    plates, held 60 substeps of 1/300 s with a plastic write after each, then released. The
    prototype measured a height of 74.6% after release and held energy 2.228 J -> 0.101 J."""
    verts, tets = block_mesh()
    tets_t = T(tets)
    rest = rs.RestShape(*buffers(verts, tets))
    mu, lam = DOUGH
    params = rs.PlasticParams(20e3, 50.0)
    H0 = np.ptp(verts[:, 1])
    bot, top = verts[:, 1] < 1e-9, verts[:, 1] > H0 - 1e-9
    fixed = np.zeros(verts.size, bool)
    fixed[3 * np.nonzero(bot | top)[0] + 1] = True
    b = np.nonzero(bot)[0]
    fixed[[3 * b[0], 3 * b[0] + 2, 3 * b[-1] + 2]] = True
    free = np.nonzero(~fixed)[0]
    v0 = float(rest.rest_volume())
    x = verts.copy()
    x[top, 1] = 0.7 * H0
    x = _quasi_static(x, free, tets_t, rest, mu, lam)
    held = []
    for _ in range(60):
        e0 = float(nh.energy(T(x), tets_t, rest.dm_inv, rest.volume, mu, lam))
        rest.plastic_flow(T(x), tets_t, mu, lam, params, 1 / 300)
        e1 = float(nh.energy(T(x), tets_t, rest.dm_inv, rest.volume, mu, lam))
        assert e1 <= e0 * (1 + 1e-12)
        x = _quasi_static(x, free, tets_t, rest, mu, lam)
        held.append(float(nh.energy(T(x), tets_t, rest.dm_inv, rest.volume, mu, lam)))
    fixed_r = fixed.copy()
    fixed_r[3 * np.nonzero(top)[0] + 1] = False
    xr = _quasi_static(x, np.nonzero(~fixed_r)[0], tets_t, rest, mu, lam)
    height = xr[top, 1].mean() / H0
    drift = abs(float(rest.rest_volume()) / v0 - 1.0)
    print(f"held energy {held[0]:.4f} J -> {held[-1]:.4f} J; height after release {100 * height:.1f}%; "
          f"rest volume drift {drift:.1e}")
    assert np.all(np.diff(held) <= 1e-12 * held[0])
    assert held[0] == pytest.approx(2.2282, abs=2e-3) and held[-1] == pytest.approx(0.1013, abs=2e-3)
    assert 100 * height == pytest.approx(74.6, abs=0.2)
    assert drift < 1e-13


def test_cap_bounds_the_plastic_stretch(boop, boop_rest):
    rest = boop_rest
    tets = T(boop.tets)
    x = squashed(boop, 0.35)                                  # isochoric stretch 0.35: beyond the cap
    params = rs.PlasticParams(0.0, 1e6, cap=(0.5, 2.0))       # gamma = 1: full flow at each write
    capped = 0
    for _ in range(8):
        capped += rest.plastic_flow(x, tets, *DOUGH, params, 1 / 300)["capped"]
        eig = torch.linalg.eigvalsh(rest.plastic)
        assert float(eig.min()) >= 0.5 - 1e-12 and float(eig.max()) <= 2.0 + 1e-12
    assert capped > 0


def test_healing_returns_to_the_start_shape(boop, boop_rest):
    rest = boop_rest
    tets = T(boop.tets)
    x = squashed(boop, 0.7)
    for _ in range(30):
        rest.plastic_flow(x, tets, *DOUGH, rs.PlasticParams(5e3, 50.0), 1 / 300)
    X = T(boop.verts)
    dent = float(nh.energy(X, tets, rest.dm_inv, rest.volume, *DOUGH))   # energy of the original shape
    previous = math.inf
    for _ in range(80):                                         # 80 frames of 1/60 s, tau 0.05 s
        rest.heal(1 / 60, 0.05)
        dist = float(torch.linalg.eigvalsh(rest.plastic).log().abs().max())
        assert dist <= previous
        previous = dist
    end = float(nh.energy(X, tets, rest.dm_inv, rest.volume, *DOUGH))
    rel = float((rest.dm_inv - rest.dm_inv0).abs().max() / rest.dm_inv0.abs().max())
    print(f"dent energy at the start shape {dent:.3f} J; after 1.33 s of healing {end:.1e} J; "
          f"|log S| {dist:.1e}; |Dm^-1 - Dm0^-1| / |Dm0^-1| {rel:.1e}")
    assert dent > 0.1
    assert dist < 1e-10 and rel < 1e-10 and end < 1e-10 * dent


def test_muscle_forces_have_zero_sum_and_zero_torque(boop, boop_rest, muscle_map):
    """Plan B's muscles through the one writer, on a dented body: zero net force and torque."""
    rest = boop_rest
    tets = T(boop.tets)
    for _ in range(10):
        rest.plastic_flow(squashed(boop, 0.8), tets, *DOUGH, rs.PlasticParams(5e3, 50.0), 1 / 300)
    motor = make_motor(muscle_map, rest)
    rest.set_muscle_part(motor.compute_dm_inv(activation(muscle_map, trunk_back_l=1.0, trunk_back_r=1.0,
                                                         arm_l_upper=0.67, leg_r_front=0.83)))
    R = rotation([1.0, 0.3, -0.2], 0.8)
    moved = T((boop.verts + 2e-3 * np.sin(40 * boop.verts)) @ R.T + 0.5)
    for x in (T(boop.verts), moved):
        g = nh.gradient(x, tets, rest.dm_inv, rest.volume, *GUMMY)
        r = x - x.mean(0)
        net = float(g.sum(0).norm() / g.norm(dim=1).sum())
        torque = float(torch.cross(r, g, dim=-1).sum(0).norm() / torch.cross(r, g, dim=-1).norm(dim=1).sum())
        print(f"muscle and dent load: sum |f| {float(g.norm(dim=1).sum()):.1f} N, net force / sum {net:.1e}, "
              f"net torque / sum {torque:.1e}")
        assert float(g.norm(dim=1).sum()) > 1.0
        assert net < 1e-14 and torque < 1e-14


def _linear_load(boop, muscle_map, groups, contraction):
    """f = sum_e V_e sigma* grad N_a with sigma* = 2 mu eps*, eps* = log F_a (traceless)."""
    dm = fem.edge_matrices(boop.verts, boop.tets)
    vol = np.abs(np.linalg.det(dm)) / 6.0
    g = fem.shape_gradients(np.linalg.inv(dm))
    sel = np.isin(muscle_map.tet_group, muscle_map.indices(groups))
    d = muscle_map.tet_fibre[sel].astype(np.float64)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    e = math.log(1.0 - contraction)
    dd = d[:, :, None] * d[:, None, :]
    eps = e * dd - 0.5 * e * (np.eye(3) - dd)
    lam_l, mu_l = fem.lame(80e3, 0.4)
    sig = 2 * mu_l * eps
    fa = np.einsum("nij,naj->nai", sig, g[sel]) * vol[sel, None, None]
    f = np.zeros_like(boop.verts)
    np.add.at(f, boop.tets[sel].ravel(), fa.reshape(-1, 3))
    return f


def test_small_activation_gives_the_linear_active_strain_load(boop, boop_rest, muscle_map):
    """An independent check of plan B's active-strain matrix: at a small contraction its load
    equals the linear active-strain load of the same fibres."""
    rest = boop_rest
    groups = ("trunk_back_l", "trunk_back_r")
    contraction = 1e-4
    motor = make_motor(muscle_map, rest)
    rest.set_muscle_part(motor.compute_dm_inv(activation(muscle_map, **{n: contraction / 0.30 for n in groups})))
    g = nh.gradient(T(boop.verts), T(boop.tets), rest.dm_inv, rest.volume, *GUMMY).numpy()
    f = _linear_load(boop, muscle_map, groups, contraction)
    rel = np.abs(g + f).max() / np.abs(f).max()
    print(f"contraction 1e-4: nonlinear load vs linear active-strain load, relative difference {rel:.1e}")
    assert rel < 1e-3


def _small_rotation(x, u):
    c = x.mean(0)
    r = x - c
    n = len(x)
    A = np.zeros((3 * n, 6))
    for i in range(3):
        A[i::3, i] = 1
    A[0::3, 4], A[0::3, 5] = r[:, 2], -r[:, 1]
    A[1::3, 3], A[1::3, 5] = -r[:, 2], r[:, 0]
    A[2::3, 3], A[2::3, 4] = r[:, 1], -r[:, 0]
    return np.linalg.lstsq(A, u.ravel(), rcond=None)[0][3:]


def test_plan_b_back_muscles_bend_the_torso_backwards(boop, muscle_map):
    """The research lab's bend test (p4_muscle_bend.py, linear model, Gummy, free body) with plan
    B's map: the two back trunk groups contract to 0.7 along their fibres. The lab's own back
    muscle (the torso behind its centre, fibres on the spine) bent head against feet by 41.85
    degrees about -x. Plan B's back groups also hold the pelvis and oblique flank fibres."""
    K, m3 = fem.assemble(boop.verts, boop.tets, 80e3)
    MR = fem.rigid_modes(boop.verts, m3) * m3[:, None]
    lu = spla.splu(sp.bmat([[K, sp.csc_matrix(MR)], [sp.csc_matrix(MR.T), None]], format="csc"))
    f = _linear_load(boop, muscle_map, ("trunk_back_l", "trunk_back_r"), 0.3)
    u = lu.solve(np.r_[f.ravel(), np.zeros(6)])[:3 * boop.n_verts].reshape(-1, 3)
    vp = fem.vertex_parts(boop.tets, boop.tet_part, boop.n_verts)
    head = vp == 0
    feet = ((vp == 5) | (vp == 6)) & (boop.verts[:, 1] < 0.025)
    dw = _small_rotation(boop.verts[head], u[head]) - _small_rotation(boop.verts[feet], u[feet])
    bend = math.degrees(np.linalg.norm(dw))
    axis = dw / np.linalg.norm(dw)
    print(f"plan B back groups: bend head against feet {bend:.2f} degrees about {np.round(axis, 3)}")
    assert axis[0] < -0.95 and bend > 20.0


def test_governor_bounds_the_work_of_a_driven_muscle():
    """A free 8 x 4 x 4 cm Gummy block (no gravity, no contact), backward Euler at 1/300 s, a
    muscle in its lower half along x (contraction 0.4 at full activation), driven bang-bang
    between activation 0 and 1 at each frame (5 substeps). Plan B's governor through
    RestShape.drive, budget P_max = 1 W. With the governor: the work of each write stays within
    the budget, and kinetic plus elastic energy never rises above the budget line. Without it
    the same drive crosses the line (so the test drives hard enough)."""
    motor_mod = pytest.importorskip("training.plan_b.motor")
    from training.plan_b.muscle_map import MuscleMap

    verts, tets = block_mesh()
    tets_t = T(tets)
    mu, lam = GUMMY
    dm = fem.edge_matrices(verts, tets)
    vol = np.abs(np.linalg.det(dm)) / 6.0
    m = np.zeros(len(verts))
    np.add.at(m, tets.ravel(), np.repeat(1000.0 * vol / 4.0, 4))
    group = np.where(verts[tets].mean(1)[:, 1] < verts[:, 1].mean(), 0, -1).astype(np.int32)
    fibre = np.tile(np.array([1.0, 0.0, 0.0], np.float32), (len(tets), 1))
    block_map = MuscleMap(("lower",), ("test",), group, fibre, np.zeros(len(tets), np.int8),
                          vol.astype(np.float32), np.array([(group == 0).sum()], np.int32),
                          np.array([vol[group == 0].sum()], np.float32), np.array([[1.0, 0.0, 0.0]], np.float32))
    dt, frame, p_max = 1 / 300, 5, 1.0
    budget = p_max * frame * dt

    def be_step(rest, x, v):
        target = x + dt * v

        def fun(z):
            y = T(z.reshape(-1, 3))
            e = 0.5 * (m[:, None] * (z.reshape(-1, 3) - target) ** 2).sum() / dt ** 2
            g = m[:, None] * (z.reshape(-1, 3) - target) / dt ** 2
            e += float(nh.energy(y, tets_t, rest.dm_inv, rest.volume, mu, lam))
            g = g + nh.gradient(y, tets_t, rest.dm_inv, rest.volume, mu, lam).numpy()
            return e, g.ravel()
        r = minimize(fun, target.ravel(), jac=True, method="L-BFGS-B",
                     options={"gtol": 1e-12, "ftol": 1e-16, "maxiter": 5000})
        xn = r.x.reshape(-1, 3)
        return xn, (xn - x) / dt

    results = {}
    for governed in (True, False):
        rest = rs.RestShape(*buffers(verts, tets))
        motor = motor_mod.BoopMotor(block_map, rest.dm_inv0, max_contraction=0.4)
        x, v = verts.copy(), np.zeros_like(verts)
        line, excess, works, momentum, scale, peak = 0.0, -math.inf, [], 0.0, 0.0, 0.0
        for f in range(30):
            goal = torch.full((1,), 1.0 if f % 2 == 0 else 0.0, dtype=torch.float64)
            result = rest.drive(motor, goal, T(x), tets_t, mu, lam, frame * dt,
                                power_budget_w=p_max if governed else math.inf)
            peak = max(peak, float(motor.current_activation[0]))
            works.append(result.injected_work_j)
            line += budget
            for _ in range(frame):
                x, v = be_step(rest, x, v)
                energy = 0.5 * (m[:, None] * v * v).sum() + float(nh.energy(T(x), tets_t, rest.dm_inv, rest.volume, mu, lam))
                excess = max(excess, energy - line)
                momentum = max(momentum, np.abs((m[:, None] * v).sum(0)).max())
                scale = max(scale, (m[:, None] * np.abs(v)).sum())
        results[governed] = (max(works), excess, peak, momentum / scale)
        print(f"governor {governed}: largest work of a write {max(works):.4f} J (budget {budget:.4f} J), "
              f"energy above the budget line at most {excess:+.4f} J, highest activation {peak:.3f}, "
              f"largest |momentum| / sum m|v| {momentum / scale:.1e} (solver tolerance)")
    w, excess, _, momentum = results[True]
    assert w <= budget + 1e-12
    assert excess <= 1e-9
    assert momentum < 1e-4
    assert results[False][0] > 10 * budget and results[False][1] > 0.0


def test_the_motor_alone_erases_dents_and_misses_their_work(boop, boop_rest, muscle_map):
    """A write of the motor's own result (Dm0^-1 F_a^-1 alone) into the buffer erases the dents,
    and a governor that does not know them measures the work on a rest shape without them. Through
    RestShape.drive (one writer) the work it certifies is the true change of the solver's energy.
    BoopMotor has no write of its own any more: the test does the naive write by hand."""
    rest = boop_rest
    tets, X = T(boop.tets), T(boop.verts)
    x = squashed(boop, 0.75)                                            # held shape, frozen
    for _ in range(30):
        rest.plastic_flow(x, tets, *DOUGH, rs.PlasticParams(5e3, 50.0), 1 / 300)
    dent = float(nh.energy(X, tets, rest.dm_inv, rest.volume, *GUMMY))
    goal = activation(muscle_map, trunk_back_l=1.0, trunk_back_r=1.0)
    frame, p_max = 1 / 60, 1.0
    budget = p_max * frame
    # the motor alone, on a copy of the buffer, with the energy that it knows (no dents)
    buffer, volume = rest.dm_inv.clone(), rest.volume.clone()
    before = float(nh.energy(x, tets, buffer, volume, *GUMMY))
    alone = make_motor(muscle_map, rest, power_budget_w=p_max)
    no_dents = lambda y, d: nh.energy(y, tets, d, rest.volume0, *GUMMY)  # noqa: E731
    r_alone = alone.step_governed(goal, x, no_dents, frame)
    buffer.copy_(r_alone.dm_inv)                                       # the naive direct write
    with pytest.raises(TypeError):                                     # the motor takes no buffer
        alone.step_governed(goal, x, no_dents, frame, target_dm_inv=buffer)
    true_alone = float(nh.energy(x, tets, buffer, volume, *GUMMY)) - before
    # the one writer
    before = float(nh.energy(x, tets, rest.dm_inv, rest.volume, *GUMMY))
    one = make_motor(muscle_map, rest, power_budget_w=p_max)
    r_one = rest.drive(one, goal, x, tets, *GUMMY, frame)
    true_one = float(nh.energy(x, tets, rest.dm_inv, rest.volume, *GUMMY)) - before
    # relax both and look at the start shape
    zero = torch.zeros(muscle_map.num_groups, dtype=torch.float64)
    buffer.copy_(alone.step_governed(zero, x, no_dents, frame, power_budget_w=math.inf).dm_inv)
    rest.drive(one, zero, x, tets, *GUMMY, frame, power_budget_w=math.inf)
    left_alone = float(nh.energy(X, tets, buffer, volume, *GUMMY))
    left_one = float(nh.energy(X, tets, rest.dm_inv, rest.volume, *GUMMY))
    with pytest.raises(ValueError):
        rest.drive(one, goal, x, tets, *GUMMY, frame, target_dm_inv=rest.dm_inv)
    # the caller's own energy of the whole rest shape gives the same certified step
    # (the muscles are relaxed again and the dents are the same, so the step must repeat)
    calls = []

    def solver_energy(y, d, v):
        calls.append(1)
        return nh.energy(y.to(d.dtype), tets, d, v, *GUMMY)

    r_own = rest.drive(one, goal, x, tets, *GUMMY, frame, energy_fn=solver_energy)
    assert calls
    assert r_own.step_scale == pytest.approx(r_one.step_scale, rel=1e-9)
    assert r_own.injected_work_j == pytest.approx(r_one.injected_work_j, rel=1e-9)
    print(f"budget {budget:.4f} J. motor alone: step {r_alone.step_scale:.3f}, certified {r_alone.injected_work_j:+.4f} J, "
          f"true change of the solver's energy {true_alone:+.4f} J. One writer: step {r_one.step_scale:.3f}, "
          f"certified {r_one.injected_work_j:+.4f} J, true {true_one:+.4f} J. Dent energy at the start shape "
          f"{dent:.3f} J; after the muscles relax: motor alone {left_alone:.1e} J, one writer {left_one:.3f} J")
    assert abs(r_one.injected_work_j - true_one) < 1e-9 * max(1.0, abs(true_one)) and true_one <= budget + 1e-12
    assert true_alone > 100 * budget                                  # the dents' energy comes back at once
    assert left_alone < 1e-3 * dent and abs(left_one - dent) < 1e-9 * dent
