"""Seven part-volume terms (laws/part_volume.py)."""
import numpy as np
import pytest
import scipy.sparse.linalg as spla

from laws import fem

torch = pytest.importorskip("torch")
from laws import part_volume as pv  # noqa: E402

KAPPA = pv.kappa_for(fem.PRESET_YOUNG["gummy"])


@pytest.fixture(scope="module")
def law(boop):
    t = lambda a, d=torch.float64: torch.as_tensor(a, dtype=d)  # noqa: E731
    return pv.PartVolume(t(boop.verts), t(boop.tets, torch.long), t(boop.tet_part, torch.long), KAPPA)


def deformed(boop, seed=0, squash=0.9):
    rng = np.random.default_rng(seed)
    x = boop.verts.copy()
    x[:, 1] *= squash
    x[:, 0] *= 1.0 + 0.5 * (1.0 - squash)
    x += rng.normal(size=x.shape) * 5e-4
    return torch.as_tensor(x)


def test_kappa_and_rest_part_volumes(law):
    assert KAPPA == pytest.approx(571.4e3, rel=1e-3)
    litres = law.rest_volume.numpy() * 1e3
    np.testing.assert_allclose(litres, [2.19, 1.431, 0.597, 0.381, 0.381, 0.391, 0.391], atol=6e-3)


def test_gradient_against_finite_differences(boop, law):
    x = deformed(boop)
    g = law.gradient(x)
    rng = np.random.default_rng(1)
    worst = 0.0
    for _ in range(5):
        d = torch.as_tensor(rng.normal(size=x.shape))
        eps = 1e-6
        fd = (law.energy(x + eps * d) - law.energy(x - eps * d)) / (2 * eps)
        worst = max(worst, abs(float(fd - (g * d).sum())) / abs(float(fd)))
    print(f"gradient vs central differences: worst relative error {worst:.1e}")
    assert worst < 1e-7


def test_hessian_vector_against_finite_differences(boop, law):
    x = deformed(boop, seed=2)
    u = torch.as_tensor(np.random.default_rng(3).normal(size=x.shape))
    eps = 1e-6
    fd = (law.gradient(x + eps * u) - law.gradient(x - eps * u)) / (2 * eps)
    hv = law.hessian_vector(x, u)
    err = float((fd - hv).abs().max() / hv.abs().max())
    print(f"Hessian-vector product vs central differences: {err:.1e}")
    assert err < 1e-6


def test_gauss_newton_blocks_are_the_exact_hessian_at_rest(boop, law):
    x = torch.as_tensor(boop.verts)
    blocks = law.gauss_newton_blocks(x)
    assert torch.allclose(torch.diagonal(blocks, dim1=1, dim2=2), law.gauss_newton_diagonal(x), rtol=1e-12, atol=0)
    for v in (0, 1500, 3003):
        for k in range(3):
            u = torch.zeros_like(x)
            u[v, k] = 1.0
            hv = law.hessian_vector(x, u)[v]
            assert torch.allclose(hv, blocks[v, :, k], rtol=1e-10, atol=1e-6 * float(blocks[v].abs().max()))


def test_zero_net_force_and_torque(boop, law):
    x = deformed(boop, seed=4)
    g = law.gradient(x)
    c = x.mean(0)
    net = g.sum(0).abs().max() / g.abs().sum()
    torque = torch.cross(x - c, g, dim=-1).sum(0).abs().max() / torch.cross(x - c, g, dim=-1).norm(dim=1).sum()
    print(f"net force / sum |f| {float(net):.1e}, net torque / sum |r x f| {float(torque):.1e}")
    assert float(net) < 1e-14 and float(torque) < 1e-14
    assert float(law.energy(x)) > 0.0


def _squash(K, verts, G=None):
    """The research prototype's 20 mm plate squash (static, linear): (volume change %, torso bulge mm)."""
    y = verts[:, 1]
    n = len(verts)
    top, bot = y > y.max() - 0.01, y < y.min() + 0.01
    fixed = np.zeros(3 * n, bool)
    fixed[3 * np.nonzero(top | bot)[0] + 1] = True
    b = np.nonzero(bot)[0]
    fixed[[3 * b[0], 3 * b[0] + 2, 3 * b[-1] + 2]] = True
    u = np.zeros(3 * n)
    u[3 * np.nonzero(top)[0] + 1] = -0.02
    fr = ~fixed
    rhs = -K[fr][:, fixed] @ u[fixed]
    lu = spla.splu(K[fr][:, fr].tocsc())
    if G is None:
        u[fr] = lu.solve(rhs)
    else:  # Woodbury for K + G^T D G (rank 7)
        Gf, Gd = G[0][:, fr], G[1]
        rhs = rhs - Gf.T @ (Gd * (G[0][:, fixed] @ u[fixed]))
        z = lu.solve(rhs)
        Y = np.column_stack([lu.solve(Gf[i]) for i in range(Gf.shape[0])])
        S = np.diag(1 / Gd) + Gf @ Y
        u[fr] = z - Y @ np.linalg.solve(S, Gf @ z)
    x = verts + u.reshape(-1, 3)
    tets = _squash.tets
    vol = lambda p: np.abs(np.linalg.det(fem.edge_matrices(p, tets))).sum() / 6  # noqa: E731
    r0 = np.hypot(verts[:, 0] - verts[:, 0].mean(), verts[:, 2] - verts[:, 2].mean())
    r1 = np.hypot(x[:, 0] - verts[:, 0].mean(), x[:, 2] - verts[:, 2].mean())
    band = (y > y.min() + 0.35 * np.ptp(y)) & (y < y.min() + 0.65 * np.ptp(y)) & (r0 < 0.3 * np.ptp(verts[:, 0]))
    return 100 * (vol(x) / vol(verts) - 1), np.mean((r1 - r0)[band]) * 1e3


def _top_frequency(K, md, G=None):
    s = 1 / np.sqrt(md)
    if G is None:
        op = lambda v: s * (K @ (s * v))  # noqa: E731
    else:
        op = lambda v: s * (K @ (s * v) + G[0].T @ (G[1] * (G[0] @ (s * v))))  # noqa: E731
    L = spla.LinearOperator(K.shape, matvec=op, dtype=float)
    w2 = spla.eigsh(L, k=1, which="LA", return_eigenvectors=False, v0=np.ones(K.shape[0]))[0]
    return np.sqrt(w2) / (2 * np.pi)


def test_volume_result_of_the_prototype(boop, law):
    """p04b: nu 0.40 plus 7 part terms keeps the volume of nu 0.48 at the top frequency of nu 0.40.
    The Hessian of the law at rest (its Gauss-Newton part) is the linear model's extra term."""
    _squash.tets = boop.tets
    mu = fem.PRESET_YOUNG["gummy"] / 2.8
    g = law.part_gradients(torch.as_tensor(boop.verts)).numpy().reshape(7, -1)
    G7 = (g, law.weight.numpy())
    one = pv.PartVolume(torch.as_tensor(boop.verts), law.tets, torch.zeros_like(law.tet_part), KAPPA, n_parts=1)
    G1 = (one.part_gradients(torch.as_tensor(boop.verts)).numpy().reshape(1, -1), one.weight.numpy())
    expected = {"nu 0.40": (-0.441, 1.195), "nu 0.48": (-0.070, 1.380), "global term": (-0.031, 1.334),
                "7 part terms": (-0.032, 1.385)}
    results = {}
    for name, nu, G in (("nu 0.40", 0.40, None), ("nu 0.48", 0.48, None), ("global term", 0.40, G1),
                        ("7 part terms", 0.40, G7)):
        K, md = fem.assemble(boop.verts, boop.tets, 2 * mu * (1 + nu), nu)
        results[name] = _squash(K, boop.verts, G)
        print(f"{name:14s}: volume {results[name][0]:+.3f} %, torso bulge {results[name][1]:.3f} mm")
        assert results[name][0] == pytest.approx(expected[name][0], abs=1.5e-3)
        assert results[name][1] == pytest.approx(expected[name][1], abs=1.5e-3)
    K, md = fem.assemble(boop.verts, boop.tets, 2 * mu * 1.4, 0.40)
    f40, f7 = _top_frequency(K, md), _top_frequency(K, md, G7)
    print(f"top frequency: nu 0.40 {f40:.0f} Hz, with the 7 part terms {f7:.0f} Hz (nu 0.48: 1,976 Hz)")
    assert f40 == pytest.approx(974, abs=2) and f7 == pytest.approx(975, abs=2)


def test_coupling_remedies(boop, law, gummy_linear):
    """One solve of (inertia + linear elasticity + this law) from a 3% squash, Gummy, 1/300 s.
    The 7-direction Newton step with exact Hessian products lowers the energy and cuts the
    reduced gradient by more than 100 times (second order). Its inertia-only model overshoots
    (measured 2.3 times) and raises the energy; one exact step length repairs it. The affine
    coarse step needs the law's coarse term: without it the energy rises, with it the step
    beats the Newton step."""
    from laws import coarse_affine as ca

    K, m3 = gummy_linear
    h = 1 / 300
    Kt = K  # scipy sparse
    rest = torch.as_tensor(boop.verts)
    mass = torch.as_tensor(m3[0::3])
    x = deformed(boop, seed=5, squash=0.97)
    target = x.clone()

    def grad_total(y):
        u = (y - rest).reshape(-1).numpy()
        el = torch.as_tensor(Kt @ u).reshape(-1, 3)
        return mass[:, None] * (y - target) / h ** 2 + el + law.gradient(y)

    def hvp(w):
        el = torch.as_tensor(Kt @ w.reshape(-1).numpy()).reshape(-1, 3)
        return mass[:, None] * w / h ** 2 + el + law.hessian_vector(x, w)

    def energy(y):
        u = (y - rest).reshape(-1).numpy()
        return float((mass[:, None] * (y - target) ** 2).sum() / (2 * h ** 2) + 0.5 * u @ (Kt @ u) + law.energy(y))

    b = law.part_gradients(x) / mass[None, :, None]
    reduced = lambda y: (b * grad_total(y)[None]).sum((1, 2))  # noqa: E731
    r0 = reduced(x).abs().max()
    g0 = grad_total(x)
    exact = law.subspace_newton_step(x, g0, mass, h, hvp)
    one_product = law.subspace_newton_step(x, g0, mass, h, hvp, exact=False)
    W = torch.einsum("pvi,qvi->pq", law.part_gradients(x), b)
    model = torch.einsum("p,pvi->vi", -torch.linalg.solve(W / h ** 2 + W @ torch.diag(law.weight) @ W,
                                                          (b * g0[None]).sum((1, 2))), b)
    ratio = float((model * exact).sum() / (exact * exact).sum())
    space = ca.AffineSpace.boop(boop)
    Ac = ca.rest_coarse_matrix(space, K, m3, h)
    plain = torch.as_tensor(ca.coarse_step(space, g0.numpy(), Ac))
    with_term = torch.as_tensor(ca.coarse_step(space, g0.numpy(), Ac + law.coarse_term(space, x).numpy()))
    frozen = torch.as_tensor(ca.coarse_step(space, g0.numpy(), Ac + law.coarse_term(space, rest).numpy()))
    e = {name: energy(x + d) for name, d in (("start", 0 * x), ("newton 7", exact), ("one product", one_product),
                                             ("model only", model), ("affine", plain), ("affine + term", with_term),
                                             ("affine + term at rest", frozen))}
    r_exact = reduced(x + exact).abs().max()
    err = lambda y: float((100 * (law.volumes(y) - law.rest_volume) / law.rest_volume).abs().max())  # noqa: E731
    print(f"reduced gradient {float(r0):.2e} -> {float(r_exact):.2e}; model step / Newton step {ratio:.2f}")
    print("energy (J): " + ", ".join(f"{k} {v:.4f}" for k, v in e.items()))
    print(f"largest part volume error: start {err(x):.2f} %, Newton 7 {err(x + exact):.2f} %, "
          f"affine + term {err(x + with_term):.2f} %")
    assert float(r_exact) < 1e-2 * float(r0)
    assert e["newton 7"] < e["start"] and e["one product"] < e["start"]
    assert e["one product"] - e["start"] < 0.95 * (e["newton 7"] - e["start"])
    assert ratio > 1.5 and e["model only"] > e["start"]        # the stated hazard of the model alone
    assert e["affine"] > e["start"]                             # the coarse step is wrong without the term
    assert e["affine + term"] < e["newton 7"]
    assert err(x + with_term) < 0.5 * err(x + exact)
    # the term frozen at the rest shape (a constant coarse matrix) does almost as well
    assert e["affine + term at rest"] - e["start"] < 0.99 * (e["affine + term"] - e["start"])
