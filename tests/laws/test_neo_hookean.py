"""The solver's elastic energy, written from its equation (laws/neo_hookean.py)."""
import numpy as np
import pytest

from laws import fem

torch = pytest.importorskip("torch")
from laws import neo_hookean as nh  # noqa: E402


@pytest.fixture(scope="module")
def tensors(boop):
    x = torch.as_tensor(boop.verts)
    tets = torch.as_tensor(boop.tets)
    dm_inv = torch.as_tensor(np.linalg.inv(fem.edge_matrices(boop.verts, boop.tets)))
    vol = torch.as_tensor(np.abs(np.linalg.det(fem.edge_matrices(boop.verts, boop.tets))) / 6.0)
    return x, tets, dm_inv, vol


def test_zero_at_rest_and_lame_map():
    mu, lam = nh.lame(80e3, 0.4)
    assert mu == pytest.approx(80e3 / 2.8) and lam == pytest.approx(80e3 * 0.4 / (1.4 * 0.2) + mu)
    eye = torch.eye(3, dtype=torch.float64)[None]
    assert abs(float(nh.density(eye, mu, lam))) < 1e-9 * mu
    assert float(nh.stress(eye, mu, lam).abs().max()) < 1e-9 * mu


def test_gradient_against_finite_differences(tensors):
    x, tets, dm_inv, vol = tensors
    mu, lam = nh.lame(80e3, 0.4)
    rng = np.random.default_rng(0)
    y = x + torch.as_tensor(rng.normal(size=x.shape)) * 2e-3
    g = nh.gradient(y, tets, dm_inv, vol, mu, lam)
    d = torch.as_tensor(rng.normal(size=x.shape))
    eps = 1e-7
    fd = (nh.energy(y + eps * d, tets, dm_inv, vol, mu, lam) - nh.energy(y - eps * d, tets, dm_inv, vol, mu, lam)) / (2 * eps)
    assert abs(float(fd - (g * d).sum())) < 1e-6 * abs(float(fd))


def test_small_strain_is_linear_elasticity(tensors, gummy_linear):
    """With the solver's Lame shift the small-strain response equals linear elasticity at the
    same Young's modulus and Poisson ratio (the research lab measured 4e-11 on one tet)."""
    x, tets, dm_inv, vol = tensors
    K, _ = gummy_linear
    mu, lam = nh.lame(80e3, 0.4)
    u = torch.as_tensor(np.random.default_rng(1).normal(size=x.shape))
    eps = 1e-6
    hv = (nh.gradient(x + eps * u, tets, dm_inv, vol, mu, lam) - nh.gradient(x - eps * u, tets, dm_inv, vol, mu, lam)) / (2 * eps)
    ku = K @ u.numpy().ravel()
    err = np.abs(hv.numpy().ravel() - ku).max() / np.abs(ku).max()
    print(f"tangent of the solver's energy vs linear stiffness: {err:.1e}")
    assert err < 1e-6
