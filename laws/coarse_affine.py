"""Boop's body plan as the coarse grid of the learned solver: seven parts, seven affine bodies.

Each vertex belongs to one body part (head, torso, pelvis, two arms, two legs).
The coarse space holds every field that moves each part by an affine map:

    u_v = t_p + A_p (X_v - c_p)      for each vertex v of part p             (1)

with X the rest positions and c_p the rest centre of mass of part p. That is
12 unknowns per part, 84 in all. P is the (3n x 84) matrix of (1). Column
order: part p, then component k, then function j: column 12 p + 4 k + j with
functions (1, X - c_p) (j = 0, then j = 1, 2, 3).

Galerkin coarse correction for an objective with gradient g and Hessian H:

    A_c = P^T H P,   delta = -A_c^-1 P^T g,   x <- x + P delta               (2)

After (2) on a quadratic objective, P^T g = 0: the residual has no part that
the coarse space can see. The learned optimizer (a local graph network)
removes the fine residual; (2) moves the head, the torso, the pelvis and the
limbs as wholes, which is what a local method does slowly.

Co-rotation. For a global rotation R of the configuration, the Hessian of a
linear elastic model turns as (I (x) R) H (I (x) R^T), and the mass term does
not change. The affine space is closed under that rotation, so

    A_c(R) = T^T A_c,rest T,   T = blockdiag over parts of (R_p^T (x) I_4)   (3)

holds exactly for one R for all parts. With a rotation R_p for each part
(``part_rotations``) it is the co-rotated model of the card. (3) needs no
Hessian product on the GPU: A_c,rest is computed once for each preset and step.

Papers (ideas and equations only): piecewise-constant skinning weights as the
coarse space of a Galerkin multigrid (Xian, Tong, Liu, "A Scalable Galerkin
Multigrid Method for Real-time Simulation of Deformable Objects", ACM TOG
38(6), 2019, read at abstract level); affine bodies with 12 unknowns (Lan,
Kaufman, Li, Jiang, Yang, "Affine Body Dynamics", ACM TOG 41(4), 2022). The
body plan as the coarse grid under a learned solver is our construction
(paper card 08 of the research lab).

NumPy: ``AffineSpace.matrix``, ``rest_coarse_matrix``. NumPy or PyTorch (same
code path chooses by input type): ``restrict``, ``prolong``, ``coarse_step``,
``corotate``. PyTorch: ``part_rotations``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from . import fem

N_PARTS = 7
PER_PART = 12


def _is_torch(a) -> bool:
    return type(a).__module__.startswith("torch")


@dataclass(frozen=True)
class AffineSpace:
    part: np.ndarray         # (n,) part of each vertex
    center: np.ndarray       # (N_PARTS, 3) rest centre of mass of each part
    rest_offset: np.ndarray  # (n, 3) X_v - c_p
    n_parts: int = N_PARTS

    @property
    def size(self) -> int:
        return PER_PART * self.n_parts

    @classmethod
    def build(cls, rest: np.ndarray, vertex_part: np.ndarray, mass: np.ndarray | None = None,
              n_parts: int = N_PARTS) -> "AffineSpace":
        w = np.ones(len(rest)) if mass is None else np.asarray(mass, np.float64)
        center = np.zeros((n_parts, 3))
        for p in range(n_parts):
            sel = vertex_part == p
            center[p] = (rest[sel] * w[sel, None]).sum(0) / w[sel].sum()
        return cls(np.asarray(vertex_part), center, rest - center[vertex_part], n_parts)

    @classmethod
    def boop(cls, mesh: fem.Mesh | None = None, mass: np.ndarray | None = None) -> "AffineSpace":
        mesh = mesh or fem.load_boop()
        return cls.build(mesh.verts, fem.vertex_parts(mesh.tets, mesh.tet_part, mesh.n_verts), mass)

    def functions(self) -> np.ndarray:
        """(n, 4): the functions (1, X - c_p) of each vertex."""
        return np.concatenate([np.ones((len(self.part), 1)), self.rest_offset], 1)

    def matrix(self) -> np.ndarray:
        """Dense P, (3n, 84). For tests and the offline coarse matrix; the GPU never forms it."""
        n = len(self.part)
        P = np.zeros((n, 3, self.n_parts, 3, 4))
        phi = self.functions()
        for k in range(3):
            P[np.arange(n), k, self.part, k, :] = phi
        return P.reshape(3 * n, self.size)

    def to_torch(self, device=None, dtype=None):
        """(part (n,) long, functions (n, 4)) on a device, for ``restrict`` and ``prolong``."""
        import torch

        return (torch.as_tensor(self.part, dtype=torch.long, device=device),
                torch.as_tensor(self.functions(), dtype=dtype or torch.float32, device=device))


def restrict(space: AffineSpace, r, torch_buffers=None):
    """P^T r for a vertex field r (n, 3): (n_parts, 3, 4). Sums over the vertices of each part."""
    if _is_torch(r):
        part, phi = torch_buffers if torch_buffers is not None else space.to_torch(r.device, r.dtype)
        out = r.new_zeros((space.n_parts, 3, 4))
        return out.index_add_(0, part, r[:, :, None] * phi[:, None, :])
    out = np.zeros((space.n_parts, 3, 4))
    np.add.at(out, space.part, r[:, :, None] * space.functions()[:, None, :])
    return out


def prolong(space: AffineSpace, coeffs, torch_buffers=None):
    """P coeffs for coefficients (n_parts, 3, 4): the vertex field (n, 3) of (1)."""
    if _is_torch(coeffs):
        part, phi = torch_buffers if torch_buffers is not None else space.to_torch(coeffs.device, coeffs.dtype)
        return (coeffs[part] * phi[:, None, :]).sum(-1)
    return np.einsum("vkj,vj->vk", coeffs[space.part], space.functions())


def galerkin_matrix(space: AffineSpace, apply_hessian: Callable) -> np.ndarray:
    """A_c = P^T H P from 84 Hessian-vector products. ``apply_hessian`` maps (n, 3) to (n, 3)."""
    Ac = np.zeros((space.size, space.size))
    for j in range(space.size):
        e = np.zeros(space.size)
        e[j] = 1.0
        Ac[:, j] = restrict(space, apply_hessian(prolong(space, e.reshape(space.n_parts, 3, 4)))).ravel()
    return 0.5 * (Ac + Ac.T)


def rest_coarse_matrix(space: AffineSpace, K, mass3: np.ndarray, h: float) -> np.ndarray:
    """P^T (M / h^2 + K) P for a linear stiffness K (sparse, 3n x 3n) and a lumped mass (3n,):
    the coarse matrix of one backward-Euler-type solve with step h at the rest shape."""
    P = space.matrix()
    Ac = P.T @ ((mass3 / h ** 2)[:, None] * P + K @ P)
    return 0.5 * (Ac + Ac.T)


def diagonal_coarse_matrix(space: AffineSpace, diagonal) -> np.ndarray:
    """P^T D P for a diagonal model D given as (n, 3) or (n,): block diagonal, one 12 x 12 block
    for each part. It keeps no coupling between parts: use it with ``exact_step_length``."""
    d = np.asarray(diagonal, np.float64)
    d = np.repeat(d[:, None], 3, 1) if d.ndim == 1 else d
    Ac = np.zeros((space.size, space.size))
    phi = space.functions()
    for p in range(space.n_parts):
        sel = space.part == p
        for k in range(3):
            block = (phi[sel] * d[sel, k:k + 1]).T @ phi[sel]
            i = PER_PART * p + 4 * k
            Ac[i:i + 4, i:i + 4] = block
    return Ac


def corotate(Ac_rest, rotations):
    """Eq. (3): T^T A_c,rest T with T = blockdiag(R_p^T (x) I_4). ``rotations`` (n_parts, 3, 3).

    T is orthogonal, so the same call turns an inverse: corotate(A_c,rest^-1, R) is
    (T^T A_c,rest T)^-1. Invert A_c,rest once for each preset and step; on the GPU a step is
    then one einsum and one product, with no factorization. NumPy or PyTorch (one einsum)."""
    n = len(rotations)
    a = Ac_rest.reshape(n, 3, 4, n, 3, 4)
    einsum = __import__("torch").einsum if _is_torch(Ac_rest) else np.einsum
    return einsum("pac,pcjqdi,qbd->pajqbi", rotations, a, rotations).reshape(Ac_rest.shape)


def coarse_step(space: AffineSpace, gradient, matrix, torch_buffers=None, *, inverse: bool = False):
    """Eq. (2): the vertex step -P A_c^-1 P^T g for a gradient (n, 3) and a coarse matrix (84, 84)
    (from ``galerkin_matrix``, ``rest_coarse_matrix`` with ``corotate``, or
    ``diagonal_coarse_matrix``). With ``inverse=True``, ``matrix`` is A_c^-1 (for example
    ``corotate(inv(A_c,rest), R)``): a product, no solve, no host sync, so it can be captured
    in a CUDA graph."""
    rhs = restrict(space, gradient, torch_buffers).reshape(-1)
    if inverse:
        delta = -(matrix @ rhs)
    elif _is_torch(gradient):
        import torch

        delta = -torch.linalg.solve(matrix, rhs)
    else:
        delta = -np.linalg.solve(matrix, rhs)
    return prolong(space, delta.reshape(space.n_parts, 3, 4), torch_buffers)


def exact_step_length(gradient, direction, apply_hessian: Callable) -> float:
    """alpha = -(g . d) / (d . H d): the exact minimiser along d of a quadratic model (one
    Hessian-vector product). Use it with a diagonal coarse model, whose step has no scale."""
    hd = apply_hessian(direction)
    return float(-(gradient * direction).sum() / (direction * hd).sum())


def part_affine_fit(space: AffineSpace, positions, mass):
    """Mass-weighted least-squares (t_p, A_p) with x_v ~ t_p + A_p (X_v - c_p). PyTorch tensors:
    positions (n, 3), mass (n,). Returns t (n_parts, 3), A (n_parts, 3, 3).
    det A_p is the volume ratio of part p to first order; the polar part of A_p is its rotation."""
    import torch

    from .mat3 import inv3

    part = torch.as_tensor(space.part, dtype=torch.long, device=positions.device)
    off = torch.as_tensor(space.rest_offset, dtype=positions.dtype, device=positions.device)
    m = mass[:, None]
    zeros = lambda *s: positions.new_zeros(s)  # noqa: E731
    msum = zeros(space.n_parts).index_add_(0, part, mass)[:, None]
    xbar = zeros(space.n_parts, 3).index_add_(0, part, m * positions) / msum
    obar = zeros(space.n_parts, 3).index_add_(0, part, m * off) / msum
    dx, do = positions - xbar[part], off - obar[part]
    xo = zeros(space.n_parts, 3, 3).index_add_(0, part, (m * dx)[:, :, None] * do[:, None, :])
    oo = zeros(space.n_parts, 3, 3).index_add_(0, part, (m * do)[:, :, None] * do[:, None, :])
    A = xo @ inv3(oo)
    return xbar - (A @ obar[:, :, None])[:, :, 0], A


def part_rotations(space: AffineSpace, positions, mass):
    """The rotation of each part: the polar part of A_p, (n_parts, 3, 3)."""
    from .mat3 import polar_rotation

    return polar_rotation(part_affine_fit(space, positions, mass)[1])
