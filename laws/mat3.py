"""Batched 3 x 3 algebra with plain PyTorch tensor operations.

No call here uses a solver library (no ``torch.linalg``), so every function
runs unchanged on a CUDA tensor and inside a captured CUDA graph. The leading
dimensions are batch dimensions: a (..., 3, 3) input gives a (..., 3, 3) or a
(...,) output.
"""
from __future__ import annotations

import torch


def det3(a: torch.Tensor) -> torch.Tensor:
    """Determinant, (...,)."""
    c0, c1, c2 = a[..., :, 0], a[..., :, 1], a[..., :, 2]
    return (c0 * torch.cross(c1, c2, dim=-1)).sum(-1)


def inv3(a: torch.Tensor) -> torch.Tensor:
    """Inverse by the adjugate: the rows of inv(A) are (a1 x a2, a2 x a0, a0 x a1) / det(A)."""
    c0, c1, c2 = a[..., :, 0], a[..., :, 1], a[..., :, 2]
    rows = torch.stack([torch.cross(c1, c2, dim=-1), torch.cross(c2, c0, dim=-1), torch.cross(c0, c1, dim=-1)], -2)
    return rows / det3(a)[..., None, None]


def polar_rotation(a: torch.Tensor, iterations: int = 10) -> torch.Tensor:
    """The rotation R of the polar decomposition A = R S (S symmetric positive definite).

    Newton's iteration X <- (g X + X^-T / g) / 2 with the determinant scaling
    g = |det X|^(-1/3) (Higham). It converges quadratically. Ten steps reach
    round-off for a condition number of A up to about 1e6. Requires det A > 0
    (a body that is not inside out); with det A < 0 the result is a reflection.
    """
    x = a
    for _ in range(iterations):
        g = det3(x).abs().clamp_min(torch.finfo(x.dtype).tiny).pow(-1.0 / 3.0)[..., None, None]
        x = 0.5 * (g * x + inv3(x).transpose(-1, -2) / g)
    return x


def cross_matrix(w: torch.Tensor) -> torch.Tensor:
    """[w]_x with [w]_x v = w x v, (..., 3, 3)."""
    z = torch.zeros_like(w[..., 0])
    return torch.stack([
        torch.stack([z, -w[..., 2], w[..., 1]], -1),
        torch.stack([w[..., 2], z, -w[..., 0]], -1),
        torch.stack([-w[..., 1], w[..., 0], z], -1),
    ], -2)


def rigid_part(u: torch.Tensor, x: torch.Tensor, mass: torch.Tensor) -> torch.Tensor:
    """The rigid velocity field (translation plus rotation about the centre of mass of ``x``)
    that has the same linear and angular momentum as the field ``u``. Shapes: u, x (n, 3),
    mass (n,). Subtract it from ``u`` to make a field with zero linear and angular momentum."""
    m = mass[:, None]
    total = mass.sum()
    c = (m * x).sum(0) / total
    r = x - c
    p = (m * u).sum(0)
    ang = (m * torch.cross(r, u, dim=-1)).sum(0)
    rr = (m * r).T @ r
    inertia = torch.eye(3, dtype=x.dtype, device=x.device) * torch.diagonal(rr).sum() - rr
    omega = inv3(inertia) @ ang
    return p / total + torch.cross(omega.expand_as(r), r, dim=-1)
