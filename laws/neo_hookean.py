"""The solver's elastic energy, written again from its equation (PyTorch).

The vendored tet energy is the Stable Neo-Hookean energy without its log term
(Smith, de Goes, Kim, "Stable Neo-Hookean Flesh Simulation", ACM TOG 37(2),
2018; paper card 04 of the research lab compares the two):

    Psi(F) = mu/2 (tr(F^T F) - 3) + lam/2 (J - alpha)^2 - mu^2 / (2 lam),
    alpha = 1 + mu / lam,   J = det F,   F = Ds Dm^-1,

with the Lame map of the solver's ``lame_shift``: mu = mu_L, lam = lam_L + mu_L.
First Piola-Kirchhoff stress: P = mu F + lam (J - alpha) cof F, with
cof F = dJ/dF (columns f1 x f2, f2 x f0, f0 x f1). The energy of a tet is
volume * Psi. The law kit uses this copy to test laws that change the rest
shape (``laws.rest_shape``): it reads the same buffers as the solver (Dm^-1
and the rest volume of each tet).
"""
from __future__ import annotations

import torch


def lame(young: float, poisson: float, shift: bool = True) -> tuple[float, float]:
    """(mu, lam) as the solver uses them (``TetMaterial.lame``)."""
    mu = young / (2.0 * (1.0 + poisson))
    lam = young * poisson / ((1.0 + poisson) * (1.0 - 2.0 * poisson))
    return mu, (lam + mu if shift else lam)


def deformation_gradient(x: torch.Tensor, tets: torch.Tensor, dm_inv: torch.Tensor) -> torch.Tensor:
    """F = Ds Dm^-1, (T, 3, 3)."""
    c = x[tets]
    ds = torch.stack([c[:, 1] - c[:, 0], c[:, 2] - c[:, 0], c[:, 3] - c[:, 0]], -1)
    return ds @ dm_inv


def cofactor(F: torch.Tensor) -> torch.Tensor:
    f0, f1, f2 = F[..., :, 0], F[..., :, 1], F[..., :, 2]
    return torch.stack([torch.cross(f1, f2, dim=-1), torch.cross(f2, f0, dim=-1), torch.cross(f0, f1, dim=-1)], -1)


def density(F: torch.Tensor, mu: float, lam: float) -> torch.Tensor:
    """Psi(F), (...,)."""
    J = (F[..., :, 0] * cofactor(F)[..., :, 0]).sum(-1)
    ic = (F * F).sum((-1, -2))
    return 0.5 * mu * (ic - 3.0) + 0.5 * lam * (J - 1.0 - mu / lam) ** 2 - 0.5 * mu * mu / lam


def stress(F: torch.Tensor, mu: float, lam: float) -> torch.Tensor:
    """First Piola-Kirchhoff stress P(F), (..., 3, 3)."""
    C = cofactor(F)
    J = (F[..., :, 0] * C[..., :, 0]).sum(-1)
    return mu * F + (lam * (J - 1.0 - mu / lam))[..., None, None] * C


def tet_energies(x, tets, dm_inv, volume, mu: float, lam: float) -> torch.Tensor:
    """volume * Psi for each tet, (T,)."""
    return volume * density(deformation_gradient(x, tets, dm_inv), mu, lam)


def energy(x, tets, dm_inv, volume, mu: float, lam: float) -> torch.Tensor:
    return tet_energies(x, tets, dm_inv, volume, mu, lam).sum()


def gradient(x, tets, dm_inv, volume, mu: float, lam: float) -> torch.Tensor:
    """dE/dx, (n, 3). The force on the vertices is -gradient."""
    F = deformation_gradient(x, tets, dm_inv)
    H = volume[:, None, None] * stress(F, mu, lam) @ dm_inv.transpose(-1, -2)  # columns: corners 1, 2, 3
    g = torch.zeros_like(x)
    for corner in range(3):
        g.index_add_(0, tets[:, corner + 1], H[:, :, corner])
    g.index_add_(0, tets[:, 0], -H.sum(-1))
    return g
