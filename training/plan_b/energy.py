"""Pure-PyTorch differentiable Stable Neo-Hookean energy for Boop (Plan B).

Matches ``third_party/nedo/nedo/energy/tet.py`` and
``training/plan_a/run.py::BoopTorchOracle`` exactly, with two additions needed
for Plan B experiments on CPU:
  1. Accepts an arbitrary per-tet inverse rest matrix ``dm_inv`` (``(T, 3, 3)``)
     with full PyTorch autograd support through both ``x`` and ``dm_inv``.
  2. Supports ``float64`` (for machine-precision round-off invariance tests) as
     well as ``float32`` (for fast CPU quasi-static solves and rollouts).
  3. Includes optional gravity (arbitrary direction vector) and a simple cubic
     penalty floor (matching NeDO's ``r_body = 2 mm, k_body = 10,000 N/m``) plus
     optional smooth Coulomb-bounded tangential friction penalty.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np
from scipy.optimize import minimize as scipy_minimize
import torch

# Design presets from physics/bench.py (Young's modulus in Pa, nu=0.4, rho=1000 kg/m^3).
PRESETS_PA: dict[str, float] = {
    "jelly": 25.0e3,
    "gummy": 80.0e3,
    "rubber": 200.0e3,
    "dough": 400.0e3,
}

DEFAULT_POISSON = 0.4
DEFAULT_DENSITY = 1000.0
DEFAULT_GRAVITY = 9.81
DEFAULT_R_BODY = 0.002
DEFAULT_K_BODY = 10000.0
DEFAULT_FRICTION_MU = 0.6


def lame_params(
    young_modulus: float,
    poisson_ratio: float = DEFAULT_POISSON,
    *,
    lame_shift: bool = True,
) -> tuple[float, float]:
    """Stable Neo-Hookean Lame parameters matching ``nedo.config.TetMaterial.lame``."""
    mu = young_modulus / (2.0 * (1.0 + poisson_ratio))
    lam = young_modulus * poisson_ratio / ((1.0 + poisson_ratio) * (1.0 - 2.0 * poisson_ratio))
    return mu, (lam + mu if lame_shift else lam)


class BoopNonlinearEnergy:
    """Differentiable Stable Neo-Hookean tetrahedral model of Boop on CPU/GPU."""

    def __init__(
        self,
        mesh_path: str | Path = Path("assets/boop/boop.npz"),
        *,
        preset: str = "gummy",
        young_modulus: float | None = None,
        poisson_ratio: float = DEFAULT_POISSON,
        density: float = DEFAULT_DENSITY,
        gravity: float = DEFAULT_GRAVITY,
        r_body: float = DEFAULT_R_BODY,
        k_body: float = DEFAULT_K_BODY,
        device: torch.device | str = "cpu",
        dtype: torch.dtype = torch.float64,
    ) -> None:
        self.device = torch.device(device)
        self.dtype = dtype
        self.preset = preset.lower()
        self.young_modulus = float(
            PRESETS_PA[self.preset] if young_modulus is None else young_modulus
        )
        self.poisson_ratio = float(poisson_ratio)
        self.density = float(density)
        self.gravity = float(gravity)
        self.r_body = float(r_body)
        self.k_body = float(k_body)
        self.mu, self.lam = lame_params(self.young_modulus, self.poisson_ratio, lame_shift=True)

        data = np.load(mesh_path)
        verts_np = np.asarray(data["verts"], dtype=np.float64)
        tets_np = np.asarray(data["tets"], dtype=np.int64)
        tet_part_np = np.asarray(data["tet_part"], dtype=np.int64)

        self.rest = torch.tensor(verts_np, device=self.device, dtype=self.dtype)
        self.tets = torch.tensor(tets_np, device=self.device, dtype=torch.long)
        self.tet_part = torch.tensor(tet_part_np, device=self.device, dtype=torch.long)

        # Compute exact rest Dm_inv and volume in float64 before casting.
        v64 = torch.tensor(verts_np, dtype=torch.float64)
        t_l = torch.tensor(tets_np, dtype=torch.long)
        corners = v64[t_l]
        dm = (corners[:, 1:] - corners[:, :1]).transpose(1, 2)  # (T, 3, 3)
        det = torch.linalg.det(dm)
        if (det <= 0.0).any():
            raise ValueError("Boop rest mesh contains inverted or degenerate tets.")
        vol64 = det / 6.0
        dm_inv64 = torch.linalg.inv(dm)

        self.tet_volume = vol64.to(device=self.device, dtype=self.dtype)
        self.rest_dm_inv = dm_inv64.to(device=self.device, dtype=self.dtype)

        vmass64 = torch.zeros(len(verts_np), dtype=torch.float64)
        for c in range(4):
            vmass64.index_add_(0, t_l[:, c], vol64 * (self.density / 4.0))
        self.vertex_mass = vmass64.to(device=self.device, dtype=self.dtype)
        self.total_mass = float(vmass64.sum().item())

        # Per-vertex dominant part ID (for head/feet/shoulder metrics).
        part_mass = np.zeros((len(verts_np), 7), dtype=np.float64)
        v_np = vol64.numpy()
        for c in range(4):
            np.add.at(part_mass, (tets_np[:, c], tet_part_np), v_np * 0.25)
        self.vertex_part = torch.tensor(part_mass.argmax(axis=1), device=self.device, dtype=torch.long)

        # Convenient anatomical vertex index masks (rest pose).
        self.head_verts = torch.where(self.vertex_part == 0)[0]
        self.torso_verts = torch.where(self.vertex_part == 1)[0]
        self.pelvis_verts = torch.where(self.vertex_part == 2)[0]
        self.arm_l_verts = torch.where(self.vertex_part == 3)[0]
        self.arm_r_verts = torch.where(self.vertex_part == 4)[0]
        self.foot_verts = torch.where(
            ((self.vertex_part == 5) | (self.vertex_part == 6)) & (self.rest[:, 1] < 0.025)
        )[0]
        self.shoulder_l_verts = torch.where(
            (self.vertex_part == 3) & (self.rest[:, 0] < 0.115)
        )[0]
        self.shoulder_r_verts = torch.where(
            (self.vertex_part == 4) & (self.rest[:, 0] > -0.115)
        )[0]

    def with_preset(self, preset: str) -> "BoopNonlinearEnergy":
        """Create a lightweight clone with a different Young's modulus preset."""
        clone = object.__new__(BoopNonlinearEnergy)
        clone.__dict__.update(self.__dict__)
        clone.preset = preset.lower()
        clone.young_modulus = float(PRESETS_PA[clone.preset])
        clone.mu, clone.lam = lame_params(clone.young_modulus, clone.poisson_ratio, lame_shift=True)
        return clone

    def elastic_energy(
        self,
        x: torch.Tensor,
        dm_inv: torch.Tensor | None = None,
        tet_volume: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Stable Neo-Hookean elastic potential E_el(x, dm_inv) (scalar tensor)."""
        dm = self.rest_dm_inv if dm_inv is None else dm_inv
        vol = self.tet_volume if tet_volume is None else tet_volume
        t0, t1, t2, t3 = self.tets[:, 0], self.tets[:, 1], self.tets[:, 2], self.tets[:, 3]
        p0 = x[t0]
        ds = torch.stack((x[t1] - p0, x[t2] - p0, x[t3] - p0), dim=-1)
        f_mat = ds @ dm
        f0, f1, f2 = f_mat[:, :, 0], f_mat[:, :, 1], f_mat[:, :, 2]
        c0 = torch.linalg.cross(f1, f2, dim=-1)
        j_det = (f0 * c0).sum(dim=-1)
        i2 = (f_mat * f_mat).sum(dim=(1, 2))
        ratio = self.mu / self.lam
        stretch = j_det - 1.0 - ratio
        psi = 0.5 * self.mu * (i2 - 3.0) + 0.5 * self.lam * (stretch * stretch) - 0.5 * self.mu * ratio
        return (vol * psi).sum()

    def elastic_energy_and_grad(
        self,
        x: torch.Tensor,
        dm_inv: torch.Tensor | None = None,
        tet_volume: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Exact analytical elastic energy and nodal gradient dE_el/dx (no autograd overhead)."""
        dm = self.rest_dm_inv if dm_inv is None else dm_inv
        vol = self.tet_volume if tet_volume is None else tet_volume
        t0, t1, t2, t3 = self.tets[:, 0], self.tets[:, 1], self.tets[:, 2], self.tets[:, 3]
        p0 = x[t0]
        ds = torch.stack((x[t1] - p0, x[t2] - p0, x[t3] - p0), dim=-1)
        f_mat = ds @ dm
        f0, f1, f2 = f_mat[:, :, 0], f_mat[:, :, 1], f_mat[:, :, 2]
        c0 = torch.linalg.cross(f1, f2, dim=-1)
        c1 = torch.linalg.cross(f2, f0, dim=-1)
        c2 = torch.linalg.cross(f0, f1, dim=-1)
        j_det = (f0 * c0).sum(dim=-1)
        i2 = (f_mat * f_mat).sum(dim=(1, 2))
        ratio = self.mu / self.lam
        stretch = j_det - 1.0 - ratio
        psi = 0.5 * self.mu * (i2 - 3.0) + 0.5 * self.lam * (stretch * stretch) - 0.5 * self.mu * ratio
        energy = (vol * psi).sum()

        pressure = self.lam * stretch
        p_mat = torch.stack(
            (
                self.mu * f0 + pressure[:, None] * c0,
                self.mu * f1 + pressure[:, None] * c1,
                self.mu * f2 + pressure[:, None] * c2,
            ),
            dim=-1,
        )
        h_mat = vol[:, None, None] * (p_mat @ dm.transpose(1, 2))
        gj, gk, gl = h_mat[:, :, 0], h_mat[:, :, 1], h_mat[:, :, 2]
        grad = torch.zeros_like(x)
        grad.index_add_(0, t0, -gj - gk - gl)
        grad.index_add_(0, t1, gj)
        grad.index_add_(0, t2, gk)
        grad.index_add_(0, t3, gl)
        return energy, grad

    def gravity_energy(
        self,
        x: torch.Tensor,
        gravity_vec: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Gravitational potential ``-sum_v m_v (g_vec . x_v)`` (default g_vec = (0, -g, 0))."""
        if gravity_vec is None:
            return (self.gravity * self.vertex_mass * x[:, 1]).sum()
        return -(self.vertex_mass * (x * gravity_vec[None, :]).sum(dim=-1)).sum()

    def floor_penalty_energy(
        self,
        x: torch.Tensor,
        *,
        floor_y: float = 0.0,
        x_anchor: torch.Tensor | None = None,
        friction_mu: float = 0.0,
        friction_eps: float = 2.0e-3,
        contact_normal_load: torch.Tensor | None = None,
    ) -> torch.Tensor:
        """Simple cubic penalty floor at ``y = floor_y`` plus optional smooth Coulomb friction.

        Normal term matches ``BoopTorchOracle`` (``r_body = 2 mm, k_body = 10,000 N/m``):
          ``pen = max(0, r_body - (y - floor_y))``, ``E_n = sum (k_body / (3 r_body)) pen^3``.
        Optional tangential friction (when ``x_anchor`` is given and ``friction_mu > 0``):
          ``E_f = sum mu * f_n * (sqrt(||dx_xz||^2 + eps^2) - eps)``
          whose gradient has magnitude strictly <= ``mu * f_n`` (lagged ``f_n`` if provided,
          else detached current normal load so friction never adds normal suction).
        """
        gap = x[:, 1] - floor_y
        pen = (self.r_body - gap).clamp_min(0.0)
        load = self.k_body * (pen / self.r_body) * pen
        e_floor = (load * pen / 3.0).sum()

        if x_anchor is not None and friction_mu > 0.0:
            fn = load.detach() if contact_normal_load is None else contact_normal_load.detach()
            dx_x = x[:, 0] - x_anchor[:, 0]
            dx_z = x[:, 2] - x_anchor[:, 2]
            slip = torch.sqrt(dx_x * dx_x + dx_z * dx_z + friction_eps * friction_eps) - friction_eps
            e_floor = e_floor + (friction_mu * fn * slip).sum()
        return e_floor

    def total_potential(
        self,
        x: torch.Tensor,
        dm_inv: torch.Tensor | None = None,
        *,
        use_gravity: bool = True,
        gravity_vec: torch.Tensor | None = None,
        use_floor: bool = True,
        floor_y: float = 0.0,
        x_anchor: torch.Tensor | None = None,
        friction_mu: float = 0.0,
        friction_eps: float = 2.0e-3,
        contact_normal_load: torch.Tensor | None = None,
        x_tilde: torch.Tensor | None = None,
        dt: float | None = None,
    ) -> torch.Tensor:
        """Full incremental or quasi-static potential energy."""
        e = self.elastic_energy(x, dm_inv)
        if use_gravity:
            e = e + self.gravity_energy(x, gravity_vec=gravity_vec)
        if use_floor:
            e = e + self.floor_penalty_energy(
                x,
                floor_y=floor_y,
                x_anchor=x_anchor,
                friction_mu=friction_mu,
                friction_eps=friction_eps,
                contact_normal_load=contact_normal_load,
            )
        if x_tilde is not None and dt is not None:
            dx = x - x_tilde
            e = e + 0.5 * (self.vertex_mass[:, None] * (dx * dx)).sum() / (dt * dt)
        return e

    def center_of_mass(self, x: torch.Tensor, verts: torch.Tensor | None = None) -> torch.Tensor:
        """Mass-weighted center of mass over all vertices or a subset ``verts``."""
        if verts is None:
            w = self.vertex_mass
            pts = x
        else:
            w = self.vertex_mass[verts]
            pts = x[verts]
        return (w[:, None] * pts).sum(dim=0) / w.sum()

    def min_tet_det(self, x: torch.Tensor, dm_inv: torch.Tensor | None = None) -> float:
        """Minimum deformation gradient determinant across all tets (<=0 means inverted)."""
        dm = self.rest_dm_inv if dm_inv is None else dm_inv
        t0, t1, t2, t3 = self.tets[:, 0], self.tets[:, 1], self.tets[:, 2], self.tets[:, 3]
        p0 = x[t0]
        ds = torch.stack((x[t1] - p0, x[t2] - p0, x[t3] - p0), dim=-1)
        f_mat = ds @ dm
        f0, f1, f2 = f_mat[:, :, 0], f_mat[:, :, 1], f_mat[:, :, 2]
        j_det = (f0 * torch.linalg.cross(f1, f2, dim=-1)).sum(dim=-1)
        return float(j_det.min().item())


def _analytical_total_energy_and_grad(
    energy: BoopNonlinearEnergy,
    x: torch.Tensor,
    dm_inv: torch.Tensor,
    *,
    use_gravity: bool,
    gravity_vec: torch.Tensor | None,
    use_floor: bool,
    floor_y: float,
    x_anchor: torch.Tensor | None,
    friction_mu: float,
    friction_eps: float,
    fn_lagged: torch.Tensor | None,
    reg_anchor: torch.Tensor | None,
    reg_stiffness: float,
) -> tuple[float, torch.Tensor]:
    """Fast exact analytical total potential and gradient (zero autograd overhead)."""
    e_el, grad = energy.elastic_energy_and_grad(x, dm_inv)
    e_val = e_el

    if use_gravity:
        if gravity_vec is None:
            e_val = e_val + (energy.gravity * energy.vertex_mass * x[:, 1]).sum()
            grad[:, 1] = grad[:, 1] + energy.gravity * energy.vertex_mass
        else:
            e_val = e_val - (energy.vertex_mass * (x * gravity_vec[None, :]).sum(dim=-1)).sum()
            grad = grad - energy.vertex_mass[:, None] * gravity_vec[None, :]

    if use_floor:
        gap = x[:, 1] - floor_y
        pen = (energy.r_body - gap).clamp_min(0.0)
        load = energy.k_body * (pen / energy.r_body) * pen
        e_val = e_val + (load * pen / 3.0).sum()
        grad[:, 1] = grad[:, 1] - load

        if x_anchor is not None and friction_mu > 0.0:
            fn = load.detach() if fn_lagged is None else fn_lagged
            dx_x = x[:, 0] - x_anchor[:, 0]
            dx_z = x[:, 2] - x_anchor[:, 2]
            hyp = torch.sqrt(dx_x * dx_x + dx_z * dx_z + friction_eps * friction_eps)
            e_val = e_val + (friction_mu * fn * (hyp - friction_eps)).sum()
            coeff = friction_mu * fn / hyp
            grad[:, 0] = grad[:, 0] + coeff * dx_x
            grad[:, 2] = grad[:, 2] + coeff * dx_z

    if reg_anchor is not None and reg_stiffness > 0.0:
        diff = x - reg_anchor
        e_val = e_val + 0.5 * reg_stiffness * (energy.vertex_mass[:, None] * (diff * diff)).sum()
        grad = grad + reg_stiffness * energy.vertex_mass[:, None] * diff

    return float(e_val.item()), grad


def solve_quasistatic(
    energy: BoopNonlinearEnergy,
    x_init: torch.Tensor,
    dm_inv: torch.Tensor,
    *,
    use_gravity: bool = True,
    gravity_vec: torch.Tensor | None = None,
    use_floor: bool = True,
    floor_y: float = 0.0,
    x_anchor: torch.Tensor | None = None,
    friction_mu: float = 0.0,
    friction_eps: float = 2.0e-3,
    fixed_mask: torch.Tensor | None = None,
    reg_anchor: torch.Tensor | None = None,
    reg_stiffness: float = 0.0,
    max_iter: int = 350,
    tol_grad: float = 1.0e-3,
) -> tuple[torch.Tensor, dict[str, float]]:
    """Find nonlinear equilibrium ``min_x E(x, dm_inv)`` using SciPy L-BFGS-B in float64.

    Runs exact analytical energy + gradient evaluations in float64 so line search
    converges cleanly to true nonlinear equilibrium without float32 stalling.
    For frictioned floor contact, runs 2 outer iterations updating the lagged
    normal load ``f_n`` so friction forces stay strictly bounded by ``mu * f_n``.
    """
    # Promote to float64 CPU views if needed so L-BFGS-B gets exact 64-bit gradients.
    if energy.dtype != torch.float64:
        e64 = object.__new__(BoopNonlinearEnergy)
        e64.__dict__.update(energy.__dict__)
        e64.dtype = torch.float64
        e64.rest = energy.rest.detach().cpu().double()
        e64.tet_volume = energy.tet_volume.detach().cpu().double()
        e64.rest_dm_inv = energy.rest_dm_inv.detach().cpu().double()
        e64.vertex_mass = energy.vertex_mass.detach().cpu().double()
    else:
        e64 = energy

    x_cur = x_init.detach().cpu().double().clone()
    dm64 = dm_inv.detach().cpu().double()
    g64 = None if gravity_vec is None else gravity_vec.detach().cpu().double()
    anc64 = None if x_anchor is None else x_anchor.detach().cpu().double()
    reg64 = None if reg_anchor is None else reg_anchor.detach().cpu().double()
    fmask = None if fixed_mask is None else fixed_mask.detach().cpu().bool()
    free_idx = None if fmask is None else torch.where(~fmask)[0]

    n_outer = 2 if (use_floor and friction_mu > 0.0 and anc64 is not None) else 1
    info: dict[str, float] = {}
    x_fixed_base = x_init.detach().cpu().double()

    for outer in range(n_outer):
        fn_lagged = None
        if use_floor and friction_mu > 0.0 and anc64 is not None:
            gap = x_cur[:, 1] - floor_y
            pen = (e64.r_body - gap).clamp_min(0.0)
            fn_lagged = (e64.k_body * (pen / e64.r_body) * pen).detach()

        n_evals = [0]

        def fun_and_grad(flat_np: np.ndarray) -> tuple[float, np.ndarray]:
            n_evals[0] += 1
            if free_idx is None:
                xt = torch.from_numpy(flat_np.reshape(-1, 3))
            else:
                xt = x_fixed_base.clone()
                xt[free_idx] = torch.from_numpy(flat_np.reshape(-1, 3))
            with torch.no_grad():
                val, grad = _analytical_total_energy_and_grad(
                    e64, xt, dm64,
                    use_gravity=use_gravity,
                    gravity_vec=g64,
                    use_floor=use_floor,
                    floor_y=floor_y,
                    x_anchor=anc64,
                    friction_mu=friction_mu,
                    friction_eps=friction_eps,
                    fn_lagged=fn_lagged,
                    reg_anchor=reg64,
                    reg_stiffness=reg_stiffness,
                )
            if free_idx is None:
                return val, grad.numpy().ravel().copy()
            return val, grad[free_idx].numpy().ravel().copy()

        x0_np = (x_cur if free_idx is None else x_cur[free_idx]).numpy().ravel().copy()
        res = scipy_minimize(
            fun_and_grad,
            x0_np,
            method="L-BFGS-B",
            jac=True,
            options={"maxiter": max_iter, "gtol": tol_grad, "ftol": 1.0e-12, "maxcor": 20},
        )
        if free_idx is None:
            x_cur = torch.from_numpy(res.x.reshape(-1, 3)).clone()
        else:
            x_cur = x_fixed_base.clone()
            x_cur[free_idx] = torch.from_numpy(res.x.reshape(-1, 3))

        grad_norm = float(np.linalg.norm(res.jac))
        info = {
            "energy": float(res.fun),
            "grad_norm": grad_norm,
            "evals": float(n_evals[0]),
            "nit": float(res.nit),
            "min_det": e64.min_tet_det(x_cur, dm64),
            "outer_iters": float(outer + 1),
        }

    return x_cur.to(device=energy.device, dtype=energy.dtype), info
