"""Seven part-volume terms: flesh-like volume keeping without stiff tets.

Flesh keeps its volume (Poisson ratio about 0.45 to 0.48). Raising the
Poisson ratio in every tet makes the stiffest mode of the body twice as fast
(975 Hz at nu 0.40, 1,976 Hz at nu 0.48 on Boop) and costs solver iterations.
Instead, keep nu = 0.40 in the tets and add one volume term for each body part:

    E = sum_p kappa_p / 2 * (V_p(x) - V_p0)^2 / V_p0                         (1)
    V_p(x) = sum over the tets t of part p of det(Ds_t) / 6     (signed)

Exact gradient: dE/dx = sum_p kappa_p s_p / V_p0 * g_p, with s_p = V_p - V_p0
and g_p = dV_p/dx. For one tet with edges e1, e2, e3 from corner 0:
dV/dx1 = (e2 x e3)/6, dV/dx2 = (e3 x e1)/6, dV/dx3 = (e1 x e2)/6,
dV/dx0 = -(sum of the three).

Hessian: sum_p kappa_p / V_p0 * (g_p g_p^T + s_p d^2 V_p / dx^2). The first
part (Gauss-Newton, positive semidefinite, rank 7) is what a preconditioner
needs: ``gauss_newton_blocks`` gives its 3 x 3 vertex blocks and
``gauss_newton_diagonal`` its diagonal. ``hessian_vector`` is the exact
product with the full Hessian.

The coupling. Each term couples a whole part, so a local network converges
slowly on these 7 "breathing" directions. Two exact remedies, measured on the
linear model in tests/laws/test_part_volume.py:

* ``coarse_term``: add the law's rank-7 term to the 84 x 84 matrix of the
  affine coarse space (``laws.coarse_affine``). The best of the remedies
  measured; and with this law on, the affine coarse step is wrong without it.
* ``subspace_newton_step``: one Newton step in the 7-dimensional span of
  M^-1 g_p (paper card 04 of the research lab). It needs Hessian products
  (seven, or one with ``exact=False``): the inertia-only model overshoots.

kappa for "flesh at nu 0.48 with tets at nu 0.40" is the gap of the bulk
moduli at the same shear modulus: ``kappa_for``.

Papers: the energy and the Lame map that this law complements are from Smith,
de Goes, Kim, "Stable Neo-Hookean Flesh Simulation", ACM TOG 37(2), 2018.
The part-volume terms are our construction (no paper).

PyTorch tensor operations only (index_add_ for the sums over parts).
"""
from __future__ import annotations

import torch


def kappa_for(young: float, poisson_tets: float = 0.40, poisson_flesh: float = 0.48) -> float:
    """K_bulk(nu_flesh) - K_bulk(nu_tets) at the shear modulus of (young, poisson_tets).
    Gummy (80 kPa): 571 kPa."""
    mu = young / (2.0 * (1.0 + poisson_tets))
    bulk = lambda nu: 2.0 * mu * nu / (1.0 - 2.0 * nu) + 2.0 * mu / 3.0  # noqa: E731
    return bulk(poisson_flesh) - bulk(poisson_tets)


def _edges(x, tets):
    c = x[tets]
    return c[:, 1] - c[:, 0], c[:, 2] - c[:, 0], c[:, 3] - c[:, 0]


def tet_volumes(x: torch.Tensor, tets: torch.Tensor) -> torch.Tensor:
    """Signed volume of each tet, (T,)."""
    e1, e2, e3 = _edges(x, tets)
    return (e1 * torch.cross(e2, e3, dim=-1)).sum(-1) / 6.0


def tet_volume_gradients(x: torch.Tensor, tets: torch.Tensor) -> torch.Tensor:
    """dV_t / dx of the four corners, (T, 4, 3)."""
    e1, e2, e3 = _edges(x, tets)
    g1, g2, g3 = torch.cross(e2, e3, dim=-1), torch.cross(e3, e1, dim=-1), torch.cross(e1, e2, dim=-1)
    return torch.stack([-(g1 + g2 + g3), g1, g2, g3], 1) / 6.0


def tet_volume_gradient_derivative(x, tets, u) -> torch.Tensor:
    """Directional derivative of ``tet_volume_gradients`` along the field u, (T, 4, 3)."""
    e1, e2, e3 = _edges(x, tets)
    d1, d2, d3 = _edges(u, tets)
    cr = lambda a, b: torch.cross(a, b, dim=-1)  # noqa: E731
    g1 = cr(d2, e3) + cr(e2, d3)
    g2 = cr(d3, e1) + cr(e3, d1)
    g3 = cr(d1, e2) + cr(e1, d2)
    return torch.stack([-(g1 + g2 + g3), g1, g2, g3], 1) / 6.0


class PartVolume:
    """The law (1). ``tets`` (T, 4) and ``tet_part`` (T,) are long tensors in the solver's order."""

    def __init__(self, rest: torch.Tensor, tets: torch.Tensor, tet_part: torch.Tensor, kappa, n_parts: int = 7):
        self.tets = tets
        self.tet_part = tet_part
        self.n_parts = n_parts
        self.n_verts = rest.shape[0]
        self.rest_volume = self.volumes(rest)
        self.kappa = torch.as_tensor(kappa, dtype=rest.dtype, device=rest.device).expand(n_parts).clone()

    def volumes(self, x: torch.Tensor) -> torch.Tensor:
        """V_p, (n_parts,)."""
        return x.new_zeros(self.n_parts).index_add_(0, self.tet_part, tet_volumes(x, self.tets))

    @property
    def weight(self) -> torch.Tensor:
        """kappa_p / V_p0, (n_parts,)."""
        return self.kappa / self.rest_volume

    def energy(self, x: torch.Tensor) -> torch.Tensor:
        s = self.volumes(x) - self.rest_volume
        return 0.5 * (self.weight * s * s).sum()

    def _scatter(self, per_tet: torch.Tensor, scale_per_tet: torch.Tensor) -> torch.Tensor:
        out = per_tet.new_zeros((self.n_verts, 3))
        w = scale_per_tet[:, None, None] * per_tet
        for corner in range(4):
            out.index_add_(0, self.tets[:, corner], w[:, corner])
        return out

    def gradient(self, x: torch.Tensor) -> torch.Tensor:
        """dE/dx, (n, 3)."""
        coef = self.weight * (self.volumes(x) - self.rest_volume)
        return self._scatter(tet_volume_gradients(x, self.tets), coef[self.tet_part])

    def part_gradients(self, x: torch.Tensor) -> torch.Tensor:
        """g_p = dV_p / dx for each part, (n_parts, n, 3)."""
        gt = tet_volume_gradients(x, self.tets)
        out = x.new_zeros((self.n_parts * self.n_verts, 3))
        base = self.tet_part * self.n_verts
        for corner in range(4):
            out.index_add_(0, base + self.tets[:, corner], gt[:, corner])
        return out.reshape(self.n_parts, self.n_verts, 3)

    def gauss_newton_blocks(self, x: torch.Tensor) -> torch.Tensor:
        """Vertex blocks of sum_p kappa_p / V_p0 g_p g_p^T, (n, 3, 3)."""
        g = self.part_gradients(x)
        return torch.einsum("p,pvi,pvj->vij", self.weight, g, g)

    def gauss_newton_diagonal(self, x: torch.Tensor) -> torch.Tensor:
        """Diagonal of the Gauss-Newton Hessian, (n, 3)."""
        g = self.part_gradients(x)
        return torch.einsum("p,pvi->vi", self.weight, g * g)

    def hessian_vector(self, x: torch.Tensor, u: torch.Tensor) -> torch.Tensor:
        """Exact Hessian of (1) times the field u, (n, 3)."""
        g = self.part_gradients(x)
        w = self.weight
        gn = torch.einsum("p,pvi,p->vi", w, g, (g * u[None]).sum((1, 2)))
        s = self.volumes(x) - self.rest_volume
        curv = self._scatter(tet_volume_gradient_derivative(x, self.tets, u), (w * s)[self.tet_part])
        return gn + curv

    def subspace_newton_step(self, x: torch.Tensor, total_gradient: torch.Tensor, mass: torch.Tensor,
                             h: float, apply_hessian, exact: bool = True) -> torch.Tensor:
        """One Newton step in the span of b_p = M^-1 g_p (seven directions), (n, 3).

        ``total_gradient``: gradient of the whole objective of the solve (inertia, elasticity,
        contact and this law). ``apply_hessian``: the product of its Hessian with a field (on
        the GPU: a finite difference of two gradient evaluations).

        exact = True: the 7 x 7 matrix B^T H B from seven products (Newton in the subspace).
        exact = False: the direction from the model W / h^2 + W D W (W = G M^-1 G^T,
        D = diag(kappa / V0): inertia and this law only), then the exact step length along it
        from one product. The model alone is NOT safe: g_p sits on the surface (87% of its size
        on Boop), where the elastic stiffness is high, and the model's step was 2.3 times the
        Newton step and raised the energy (Gummy, 3% squash; tests/laws/test_part_volume.py)."""
        g = self.part_gradients(x)                                   # (P, n, 3)
        b = g / mass[None, :, None]                                  # M^-1 g_p
        rhs = (b * total_gradient[None]).sum((1, 2))                 # B^T grad
        if exact:
            hb = torch.stack([apply_hessian(b[p]) for p in range(self.n_parts)])
            H = torch.einsum("pvi,qvi->pq", b, hb)
            H = 0.5 * (H + H.T)
            return torch.einsum("p,pvi->vi", -torch.linalg.solve(H, rhs), b)
        W = torch.einsum("pvi,qvi->pq", g, b)
        d = torch.einsum("p,pvi->vi", -torch.linalg.solve(W / h ** 2 + W @ torch.diag(self.weight) @ W, rhs), b)
        return d * (-(total_gradient * d).sum() / (d * apply_hessian(d)).sum())

    def coarse_term(self, space, x: torch.Tensor) -> torch.Tensor:
        """The Gauss-Newton part of this law in the affine coarse space of ``laws.coarse_affine``:
        sum_p kappa_p / V_p0 (P^T g_p)(P^T g_p)^T, (84, 84), rank 7. Add it to the coarse matrix
        whenever both laws are on. Without it the affine step does not see the volume stiffness
        and raised the energy (5.25 J to 8.47 J on the test above); with it the affine step
        removed most of the part-volume error (1.5% to 0.1%) and beat the 7-direction Newton step."""
        from .coarse_affine import restrict

        g = self.part_gradients(x)
        pg = torch.stack([restrict(space, g[p]).reshape(-1) for p in range(self.n_parts)], 1)  # (84, P)
        return pg @ torch.diag(self.weight) @ pg.T
