"""Seven affine bodies as the coarse space (laws/coarse_affine.py)."""
import numpy as np
import pytest
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from laws import coarse_affine as ca
from laws import fem

from .helpers import rotation

H = 1 / 300
# The research prototype p08_affine_coarse.py: iterations of the stand-in to 0.3 mm (none, start, every 5).
PROTOTYPE = {"gummy": (28, 17, 16), "rubber": (82, 41, 34), "dough": (141, 84, 51)}


@pytest.fixture(scope="module")
def space(boop):
    return ca.AffineSpace.boop(boop)


@pytest.fixture(scope="module")
def P(space):
    return space.matrix()


def test_partition_of_unity(space, P, boop):
    assert P.shape == (3 * boop.n_verts, 84)
    for k in range(3):
        const = P[k::3, [12 * p + 4 * k for p in range(7)]]
        assert np.array_equal(const.sum(1), np.ones(boop.n_verts))      # each vertex: one part, weight 1
        assert np.array_equal((const != 0).sum(1), np.ones(boop.n_verts))
    t = np.array([0.3, -1.2, 2.0])
    coeffs = np.zeros((7, 3, 4))
    coeffs[:, :, 0] = t
    assert np.allclose(ca.prolong(space, coeffs), t[None, :], rtol=0, atol=1e-15)


def test_rigid_and_affine_motions_are_inside_the_space(space, P, boop):
    X = boop.verts
    R = rotation([0.3, 1.0, -0.5], 1.1)
    for u in ((X @ R.T - X + np.array([0.1, 0.2, -0.3])).ravel(),                 # finite rigid motion
              np.cross(np.array([0.4, -2.0, 1.0]), X).ravel(),                      # linearised rotation
              (X @ np.array([[1.1, 0.2, 0.0], [0.0, 0.9, 0.1], [0.3, 0.0, 1.05]]).T - X).ravel()):  # affine
        coef, *_ = np.linalg.lstsq(P, u, rcond=None)
        assert np.abs(P @ coef - u).max() < 1e-12 * max(1.0, np.abs(u).max())


def test_restrict_and_prolong_equal_the_matrix(space, P):
    rng = np.random.default_rng(0)
    r = rng.normal(size=(len(space.part), 3))
    c = rng.normal(size=(7, 3, 4))
    np.testing.assert_allclose(ca.restrict(space, r).ravel(), P.T @ r.ravel(), rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(ca.prolong(space, c).ravel(), P @ c.ravel(), rtol=1e-12, atol=1e-14)
    torch = pytest.importorskip("torch")
    rt, ct = torch.as_tensor(r), torch.as_tensor(c)
    np.testing.assert_allclose(ca.restrict(space, rt).numpy().ravel(), P.T @ r.ravel(), rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(ca.prolong(space, ct).numpy().ravel(), P @ c.ravel(), rtol=1e-12, atol=1e-14)


def test_galerkin_step_leaves_no_coarse_residual(space, gummy_linear):
    K, m3 = gummy_linear
    A = (sp.diags(m3 / H ** 2) + K).tocsr()
    rng = np.random.default_rng(1)
    b = rng.normal(size=A.shape[0])
    u = rng.normal(size=A.shape[0]) * 1e-3
    Ac = ca.rest_coarse_matrix(space, K, m3, H)
    hvp = lambda w: (A @ w.ravel()).reshape(-1, 3)  # noqa: E731
    np.testing.assert_allclose(ca.galerkin_matrix(space, hvp), Ac, rtol=1e-10, atol=1e-8 * np.abs(Ac).max())
    g = (A @ u - b).reshape(-1, 3)
    u2 = u + ca.coarse_step(space, g, Ac).ravel()
    before = np.abs(ca.restrict(space, g)).max()
    after = np.abs(ca.restrict(space, (A @ u2 - b).reshape(-1, 3))).max()
    print(f"coarse residual before {before:.2e}, after {after:.2e}")
    assert after < 1e-10 * before
    energy = lambda w: 0.5 * w @ (A @ w) - b @ w  # noqa: E731
    assert energy(u2) < energy(u)


def test_corotated_coarse_matrix_is_exact_for_a_global_rotation(space, gummy_linear):
    K, m3 = gummy_linear
    Ac = ca.rest_coarse_matrix(space, K, m3, H)
    R = rotation([1.0, -2.0, 0.5], 0.9)
    A = (sp.diags(m3 / H ** 2) + K).tocsr()

    def rotated_hvp(w):  # (I (x) R) A (I (x) R^T) w
        return (A @ (w @ R).ravel()).reshape(-1, 3) @ R.T

    exact = ca.galerkin_matrix(space, rotated_hvp)
    co = ca.corotate(Ac, np.stack([R] * 7))
    err = np.abs(co - exact).max() / np.abs(exact).max()
    print(f"co-rotated coarse matrix vs exact: {err:.1e}")
    assert err < 1e-12
    # T is orthogonal, so the inverse co-rotates too: invert A_c,rest once, then only products
    Ti = ca.corotate(np.linalg.inv(Ac), np.stack([R] * 7))
    assert np.abs(Ti - np.linalg.inv(co)).max() / np.abs(Ti).max() < 1e-12
    g = np.random.default_rng(5).normal(size=(len(space.part), 3))
    np.testing.assert_allclose(ca.coarse_step(space, g, Ti, inverse=True), ca.coarse_step(space, g, co),
                               rtol=1e-9, atol=1e-12 * np.abs(ca.coarse_step(space, g, co)).max())
    torch = pytest.importorskip("torch")
    rots = np.stack([rotation([1.0, p, -0.5], 0.3 * p) for p in range(7)])  # one rotation for each part
    blocks = [np.kron(r.T, np.eye(4)) for r in rots]
    T = np.zeros_like(Ac)
    for p, b in enumerate(blocks):
        T[12 * p:12 * p + 12, 12 * p:12 * p + 12] = b
    want = T.T @ Ac @ T
    for got in (ca.corotate(Ac, rots), ca.corotate(torch.as_tensor(Ac), torch.as_tensor(rots)).numpy()):
        assert np.abs(got - want).max() / np.abs(want).max() < 1e-14


def test_part_fit_recovers_rotation_and_affine_maps(space, boop):
    torch = pytest.importorskip("torch")
    mass = torch.as_tensor(fem.assemble(boop.verts, boop.tets)[1][0::3])
    R = rotation([0.2, 0.7, 1.0], 2.0)
    x = torch.as_tensor(boop.verts @ R.T + np.array([1.0, 2.0, 3.0]))
    rots = ca.part_rotations(space, x, mass).numpy()
    assert np.abs(rots - R[None]).max() < 1e-12
    A = np.random.default_rng(3).normal(size=(7, 3, 3)) * 0.1 + np.eye(3)
    t = np.random.default_rng(4).normal(size=(7, 3))
    xs = t[space.part] + np.einsum("vij,vj->vi", A[space.part], space.rest_offset)
    tf, Af = ca.part_affine_fit(space, torch.as_tensor(xs), mass)
    assert np.abs(Af.numpy() - A).max() < 1e-12 and np.abs(tf.numpy() - t).max() < 1e-12


def _stand_in(K, m3, space, mode, coarse_matrix=None, hvp_scale=False):
    """STAND-IN, NOT NeDO: damped Jacobi on one BE step at 1/300 s of the linear model (head
    slapped sideways at 2 m/s), as in the research prototype. Returns iterations to 0.3 mm."""
    A = (sp.diags(m3 / H ** 2) + K).tocsr()
    Di = 1.0 / A.diagonal()
    S = sp.diags(np.sqrt(Di)) @ A @ sp.diags(np.sqrt(Di))
    om = 1.0 / spla.eigsh(S, k=1, which="LA", return_eigenvectors=False, v0=np.ones(A.shape[0]))[0]
    verts = space.rest_offset + space.center[space.part]
    y = verts[:, 1]
    v0 = np.zeros(A.shape[0])
    v0[3 * np.nonzero(y > y.max() - 0.15 * np.ptp(y))[0]] = 2.0
    ut = H * v0
    b = m3 * ut / H ** 2
    ustar = spla.spsolve(A.tocsc(), b)
    rms = lambda w: np.sqrt(np.mean(np.sum((w - ustar).reshape(-1, 3) ** 2, 1)))  # noqa: E731
    Ac = ca.rest_coarse_matrix(space, K, m3, H) if coarse_matrix is None else coarse_matrix
    hvp = lambda w: (A @ w.ravel()).reshape(-1, 3)  # noqa: E731
    u = ut.copy()
    for it in range(1, 3001):
        if (mode == "start" and it == 1) or (mode == "every 5" and it % 5 == 1):
            g = (A @ u - b).reshape(-1, 3)
            d = ca.coarse_step(space, g, Ac)
            if hvp_scale:
                d = d * ca.exact_step_length(g, d, hvp)
            u = u + d.ravel()
        u -= om * Di * (A @ u - b)
        if rms(u) < 3e-4:
            return it
    return 3001


def test_iteration_cut_with_damped_jacobi_stand_in_not_nedo(boop, space):
    """The prototype's numbers with the law's code. The smoother is a STAND-IN (damped Jacobi),
    not the learned optimizer: this says the coarse space helps a local smoother, nothing more."""
    for preset, expected in PROTOTYPE.items():
        K, m3 = fem.assemble(boop.verts, boop.tets, fem.PRESET_YOUNG[preset])
        got = tuple(_stand_in(K, m3, space, mode) for mode in ("none", "start", "every 5"))
        diag = ca.diagonal_coarse_matrix(space, (m3 / H ** 2 + K.diagonal()).reshape(-1, 3))
        cheap = _stand_in(K, m3, space, "every 5", coarse_matrix=diag, hvp_scale=True)
        print(f"{preset}: none {got[0]}, affine at start {got[1]}, every 5 {got[2]} (prototype {expected}); "
              f"diagonal model with exact step length, every 5: {cheap}")
        assert all(abs(g - e) <= 1 for g, e in zip(got, expected))
        assert got[2] <= 0.66 * got[0]
        assert cheap <= got[2] + 2  # measured: 16, 33, 50 against 16, 34, 51
