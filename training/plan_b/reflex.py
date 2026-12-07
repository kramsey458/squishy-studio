"""Zero-training autograd adjoint reflex controller for Boop (Plan B / C15).

Turns any differentiable posture goal ``G(x)`` into 14-group muscle activations
using a co-rotated modal + contact implicit adjoint with PyTorch autograd:

  1. ``g_goal = dG/dx`` by PyTorch autograd at current pose ``x``.
  2. Co-rotate Boop's ``M``-orthonormal lowest ``M_modes`` modes (6 rigid + 42
     elastic, built once from Boop's rest mesh) by the best-fit Kabsch rotation
     ``R(x)``: ``U = R(x) Phi``.
  3. Assemble the exact reduced ``48 x 48`` SPD Hessian in modal coordinates:
       ``H_r = diag(omega^2 + 1 / tau^2) + U^T H_floor(x) U``
     including the exact cubic normal penalty curvature and smooth Coulomb
     friction curvature on all floor-contacting vertices, and solve
     ``H_r lambda_r = U^T g_goal`` (exact dense Cholesky, < 0.1 ms GPU / ~15 ms CPU).
  4. Lift ``lambda = U lambda_r`` and compute the exact nonlinear sensitivity of
     the goal to ALL 14 muscle activations in ONE PyTorch autograd backward pass
     through ``BoopMotor.compute_dm_inv(a)``:
       ``dG/da = -d/da <detach(lambda), dE_el/dx(x, Dm_inv(a))>``.
  5. Propose a normalized descent step and execute ONE passivity-governed update
     via ``BoopMotor.step_governed``.

Goals supported out of the box (freely composable):
  - ``goal_head_height``: raise Boop's head COM (righting / standing tall).
  - ``goal_com_over_feet``: align horizontal COM ``(x, z)`` over the foot support
    center (balance / push recovery).
  - ``goal_shoulder_to_threat``: turn a shoulder toward an incoming horizontal
    threat direction (bracing / shielding the face) + optional arm guard.
  - ``goal_upright_brace``: combined upright + COM-over-feet + threat brace.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
import torch

from laws.rest_shape import RestShape

from .energy import BoopNonlinearEnergy, solve_quasistatic
from .motor import BoopMotor, GovernorResult


GoalFn = Callable[[torch.Tensor, BoopNonlinearEnergy], torch.Tensor]


# ---------------------------------------------------------------------------
# Differentiable posture goals (lower value = better; controller minimizes G)
# ---------------------------------------------------------------------------

def goal_head_height(
    x: torch.Tensor,
    energy: BoopNonlinearEnergy,
    *,
    target_y: float = 0.34,
) -> torch.Tensor:
    """Encourage raising the head COM toward ``target_y`` (metres)."""
    head_com = energy.center_of_mass(x, energy.head_verts)
    return 0.5 * (head_com[1] - target_y).pow(2) - 0.15 * head_com[1]


def goal_com_over_feet(
    x: torch.Tensor,
    energy: BoopNonlinearEnergy,
) -> torch.Tensor:
    """Horizontal distance squared from whole-body COM to foot support center."""
    com = energy.center_of_mass(x)
    feet = energy.center_of_mass(x, energy.foot_verts)
    dx = com[0] - feet[0]
    dz = com[2] - feet[2]
    return 0.5 * (dx * dx + dz * dz)


def goal_shoulder_to_threat(
    x: torch.Tensor,
    energy: BoopNonlinearEnergy,
    *,
    threat_dir_xz: tuple[float, float] = (0.0, 1.0),
    lead_side: str = "left",
    guard_arms: bool = True,
) -> torch.Tensor:
    """Turn Boop's shoulder axis toward a horizontal threat direction ``(tx, tz)``.

    At rest Boop faces ``+Z`` with left shoulder at ``+X`` and right shoulder at
    ``-X``. Aligning ``shoulder_r -> shoulder_l`` (for ``lead_side='left'``)
    with ``threat_dir_xz`` turns the left shoulder into the threat and presents
    a braced profile, while optionally lifting both arms to shield the head.
    """
    tx, tz = float(threat_dir_xz[0]), float(threat_dir_xz[1])
    tnorm = max((tx * tx + tz * tz) ** 0.5, 1.0e-8)
    t_vec = torch.tensor([tx / tnorm, tz / tnorm], device=x.device, dtype=x.dtype)

    sl = energy.center_of_mass(x, energy.shoulder_l_verts)
    sr = energy.center_of_mass(x, energy.shoulder_r_verts)
    sh = (sl - sr) if lead_side == "left" else (sr - sl)
    sh_xz = torch.stack((sh[0], sh[2]))
    sh_unit = sh_xz / sh_xz.norm().clamp_min(1.0e-6)
    loss = 1.0 - (sh_unit * t_vec).sum()

    if guard_arms:
        # Pull hand tips upward (detaching shoulder reference so autograd activates
        # arm_upper muscles without pulling the shoulders or neck downward).
        hand_l = energy.arm_l_verts[energy.rest[energy.arm_l_verts, 0] > 0.145]
        hand_r = energy.arm_r_verts[energy.rest[energy.arm_r_verts, 0] < -0.145]
        hl_y = energy.center_of_mass(x, hand_l)[1]
        hr_y = energy.center_of_mass(x, hand_r)[1]
        loss = loss - 0.15 * ((hl_y - sl[1].detach()) + (hr_y - sr[1].detach()))
    return loss


def goal_upright_brace(
    x: torch.Tensor,
    energy: BoopNonlinearEnergy,
    *,
    threat_dir_xz: tuple[float, float] | None = None,
    w_head: float = 1.0,
    w_com: float = 4.0,
    w_threat: float = 0.5,
) -> torch.Tensor:
    """Composite reflex goal: head up + COM over feet + optional shoulder turn to threat."""
    loss = w_head * goal_head_height(x, energy) + w_com * goal_com_over_feet(x, energy)
    if threat_dir_xz is not None:
        loss = loss + w_threat * goal_shoulder_to_threat(x, energy, threat_dir_xz=threat_dir_xz)
    return loss


def goal_pointer_cower(
    x: torch.Tensor,
    energy: BoopNonlinearEnergy,
    *,
    pointer_pos: tuple[float, float, float] = (0.14, 0.33, 0.28),
    fear_level: float = 1.0,
    target_duck_y: float = 0.275,
    w_evade: float = 1.8,
    w_duck: float = 10.0,
    w_shield: float = 2.0,
    w_turn: float = 1.2,
    w_com: float = 14.0,
) -> torch.Tensor:
    """Pointer-fear reflex goal: lean head away, duck chin, turn shoulder, raise near hand to shield face.

    Designed for the first minute of play when the player sweeps the mouse pointer
    or a held prop toward Boop. All reference offsets for arm shielding are detached
    so autograd activates the arm muscles rather than shrinking the neck/torso.
    """
    fear = max(0.0, min(1.0, float(fear_level)))
    if fear <= 0.0:
        return goal_com_over_feet(x, energy)

    p_cur = torch.tensor(pointer_pos, device=x.device, dtype=x.dtype)
    head_com = energy.center_of_mass(x, energy.head_verts)
    sl = energy.center_of_mass(x, energy.shoulder_l_verts)
    sr = energy.center_of_mass(x, energy.shoulder_r_verts)

    # 1. Lean head horizontally away from the approaching pointer (projected onto away ray)
    diff_xz = head_com[[0, 2]] - p_cur[[0, 2]]
    dist_xz = diff_xz.norm().clamp_min(1.0e-4)
    away_xz_dir = (diff_xz / dist_xz).detach()
    evade_loss = -(head_com[[0, 2]] * away_xz_dir).sum()

    # 2. Duck head toward crouch height
    duck_loss = 0.5 * (head_com[1] - target_duck_y).pow(2)

    # 3. Turn nearer shoulder toward the pointer to present a defensive side profile
    to_ptr_xz = (-away_xz_dir).tolist()
    lead_side = "left" if float((p_cur[0] - head_com[0]).item()) >= 0.0 else "right"
    turn_loss = goal_shoulder_to_threat(
        x, energy, threat_dir_xz=(to_ptr_xz[0], to_ptr_xz[1]), lead_side=lead_side, guard_arms=False
    )

    # 4. Raise both arms (strongly weighting the near side) to shield the face
    hand_l = energy.arm_l_verts[energy.rest[energy.arm_l_verts, 0] > 0.145]
    hand_r = energy.arm_r_verts[energy.rest[energy.arm_r_verts, 0] < -0.145]
    hl = energy.center_of_mass(x, hand_l)
    hr = energy.center_of_mass(x, hand_r)
    w_l = 1.0 if lead_side == "left" else 0.45
    w_r = 1.0 if lead_side == "right" else 0.45
    shield_loss = -(w_l * (hl[1] - sl[1].detach()) + w_r * (hr[1] - sr[1].detach()))

    # 5. Keep whole-body COM balanced over feet so Boop cowers without tipping over
    com_loss = goal_com_over_feet(x, energy)

    return (
        fear * (w_evade * evade_loss + w_duck * duck_loss + w_shield * shield_loss + w_turn * turn_loss)
        + w_com * com_loss
    )


# ---------------------------------------------------------------------------
# Rest-state Linear FEM Modal Basis (cached per mesh & material)
# ---------------------------------------------------------------------------

def _kabsch_rot(p_ref: torch.Tensor, p_cur: torch.Tensor, weights: torch.Tensor) -> torch.Tensor:
    w = weights / weights.sum()
    c_ref = (w[:, None] * p_ref).sum(dim=0)
    c_cur = (w[:, None] * p_cur).sum(dim=0)
    cov = ((p_cur - c_cur[None, :]) * w[:, None]).T @ (p_ref - c_ref[None, :])
    u, _, vh = torch.linalg.svd(cov)
    d = torch.sign(torch.linalg.det(u @ vh))
    s = torch.diag(torch.tensor([1.0, 1.0, float(d.item())], dtype=p_ref.dtype, device=p_ref.device))
    return u @ s @ vh


def build_modal_basis(
    energy: BoopNonlinearEnergy,
    *,
    n_modes: int = 48,
    seed: int = 20261206,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Compute Boop's ``M``-orthonormal lowest ``n_modes`` rest modes (6 rigid + elastic).

    Uses exact P1 linear elasticity matching Stable Neo-Hookean's rest tangent
    stiffness (``mu``, classical ``lam = lam_shifted - mu``).
    Returns ``(phi, omega2)`` with ``phi`` shape ``(N, 3, n_modes)`` and
    ``omega2`` shape ``(n_modes,)`` in ``rad^2/s^2``.
    """
    verts = energy.rest.detach().cpu().double().numpy()
    tets = energy.tets.detach().cpu().long().numpy()
    n_verts = len(verts)
    n_tets = len(tets)

    mu = energy.mu
    lam_lin = energy.lam - energy.mu  # exact SNH rest tangent Lame lambda

    x0, x1, x2, x3 = verts[tets[:, 0]], verts[tets[:, 1]], verts[tets[:, 2]], verts[tets[:, 3]]
    dm = np.stack([x1 - x0, x2 - x0, x3 - x0], axis=-1)
    tet_vol = np.abs(np.linalg.det(dm)) / 6.0
    dm_inv = np.linalg.inv(dm)

    grad_n = np.zeros((n_tets, 4, 3), dtype=np.float64)
    grad_n[:, 1:, :] = dm_inv
    grad_n[:, 0, :] = -np.sum(dm_inv, axis=1)

    g_dot = np.einsum("nai,nbi->nab", grad_n, grad_n)
    eye3 = np.eye(3, dtype=np.float64)[None, None, :, None, :]
    ke = (
        mu * g_dot[:, :, None, :, None] * eye3
        + mu * np.einsum("naj,nbi->naibj", grad_n, grad_n)
        + lam_lin * np.einsum("nai,nbj->naibj", grad_n, grad_n)
    ) * tet_vol[:, None, None, None, None]
    ke = ke.reshape(n_tets, 12, 12)

    dofs = np.stack([3 * tets, 3 * tets + 1, 3 * tets + 2], axis=-1).reshape(n_tets, 12)
    rows = np.repeat(dofs, 12, axis=1).ravel()
    cols = np.tile(dofs, (1, 12)).ravel()
    n_dof = 3 * n_verts
    k_mat = sp.coo_matrix((ke.ravel(), (rows, cols)), shape=(n_dof, n_dof)).tocsc()
    k_mat = (0.5 * (k_mat + k_mat.T)).tocsc()

    nodal_mass = np.zeros(n_verts, dtype=np.float64)
    np.add.at(nodal_mass, tets.ravel(), np.repeat(energy.density * tet_vol / 4.0, 4))
    m_mat = sp.diags(np.repeat(nodal_mass, 3), format="csc")

    rng = np.random.default_rng(seed)
    v0 = rng.standard_normal(n_dof)
    evals, evecs = spla.eigsh(k_mat, k=n_modes, M=m_mat, sigma=-1.0, which="LM", v0=v0)
    order = np.argsort(evals)
    evals = np.maximum(evals[order], 0.0)
    evecs = evecs[:, order]

    phi = torch.tensor(evecs.reshape(n_verts, 3, n_modes), device=energy.device, dtype=energy.dtype)
    omega2 = torch.tensor(evals, device=energy.device, dtype=energy.dtype)
    return phi, omega2


# ---------------------------------------------------------------------------
# Co-Rotated Modal Adjoint Reflex Controller (C15)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ReflexStepInfo:
    """Per-frame diagnostics for ``AdjointReflexController.step``."""

    goal_value: float
    grad_activation: torch.Tensor
    proposed_activation: torch.Tensor
    governor: GovernorResult
    n_contact_verts: int


class AdjointReflexController:
    """Zero-training controller turning posture goals into governed activations."""

    def __init__(
        self,
        energy: BoopNonlinearEnergy,
        motor: BoopMotor,
        *,
        n_modes: int = 48,
        lookahead_tau: float = 0.06,
        step_size: float = 0.30,
        activation_decay: float = 0.02,
        modal_basis: tuple[torch.Tensor, torch.Tensor] | None = None,
        rest_shape: RestShape | None = None,
    ) -> None:
        self.energy = energy
        self.motor = motor
        self.rest_shape = motor.rest_shape if rest_shape is None else rest_shape
        self.n_modes = int(n_modes)
        self.lookahead_tau = float(lookahead_tau)
        self.step_size = float(step_size)
        self.activation_decay = float(activation_decay)

        if modal_basis is None:
            self.phi, self.omega2 = build_modal_basis(energy, n_modes=self.n_modes)
        else:
            self.phi, self.omega2 = modal_basis

    def compute_goal_gradient(
        self,
        x: torch.Tensor,
        activation: torch.Tensor,
        goal_fn: GoalFn,
        *,
        use_floor: bool = True,
        floor_y: float = 0.0,
        x_anchor: torch.Tensor | None = None,
        friction_mu: float = 0.6,
        friction_eps: float = 2.0e-3,
        fixed_mask: torch.Tensor | None = None,
    ) -> tuple[float, torch.Tensor, int]:
        """Compute ``(G(x), dG/da, n_contact_verts)`` via co-rotated modal adjoint + autograd."""
        # 1. Exact dG/dx by PyTorch autograd
        x_req = x.detach().clone().requires_grad_(True)
        g_val = goal_fn(x_req, self.energy)
        (g_x,) = torch.autograd.grad(g_val, x_req)

        # 2. Co-rotate rest modal basis and assemble exact reduced (M x M) Hessian
        with torch.no_grad():
            x_d = x.detach()
            rot = _kabsch_rot(self.energy.rest, x_d, self.energy.vertex_mass)
            u_modes = torch.einsum("ab,nbm->nam", rot, self.phi)  # (N, 3, M)

            inv_tau2 = 1.0 / (self.lookahead_tau * self.lookahead_tau)
            h_r = torch.diag(self.omega2 + inv_tau2)
            n_contact = 0

            if use_floor:
                gap = x_d[:, 1] - floor_y
                pen = (self.energy.r_body - gap).clamp_min(0.0)
                c_idx = torch.where(pen > 0.0)[0]
                n_contact = int(len(c_idx))
                if n_contact > 0:
                    pen_c = pen[c_idx]
                    # Normal penalty curvature: d^2/dy^2 (k/(3 r) pen^3) = 2 k pen / r
                    h_ny = 2.0 * self.energy.k_body * (pen_c / self.energy.r_body)
                    u_cy = u_modes[c_idx, 1, :]  # (C, M)
                    h_r = h_r + (u_cy * h_ny[:, None]).T @ u_cy

                    # Smooth Coulomb friction tangential curvature on contacting vertices
                    if x_anchor is not None and friction_mu > 0.0:
                        fn_c = self.energy.k_body * (pen_c / self.energy.r_body) * pen_c
                        dx_x = x_d[c_idx, 0] - x_anchor[c_idx, 0]
                        dx_z = x_d[c_idx, 2] - x_anchor[c_idx, 2]
                        hyp = torch.sqrt(dx_x * dx_x + dx_z * dx_z + friction_eps * friction_eps)
                        h_t = friction_mu * fn_c / hyp
                        u_cx = u_modes[c_idx, 0, :]
                        u_cz = u_modes[c_idx, 2, :]
                        h_r = h_r + (u_cx * h_t[:, None]).T @ u_cx + (u_cz * h_t[:, None]).T @ u_cz

            if fixed_mask is not None and fixed_mask.any():
                f_idx = torch.where(fixed_mask)[0]
                u_f = u_modes[f_idx].reshape(-1, self.n_modes)
                h_r = h_r + (1.0e7) * (u_f.T @ u_f)

            b_r = torch.einsum("nam,na->m", u_modes, g_x.detach())
            lam_r = torch.linalg.solve(h_r, b_r)
            lam = torch.einsum("nam,m->na", u_modes, lam_r)
            if fixed_mask is not None:
                lam.masked_fill_(fixed_mask[:, None], 0.0)

        # 3. Exact nonlinear muscle sensitivity via ONE PyTorch autograd backward pass!
        a_req = activation.detach().clone().requires_grad_(True)
        if self.rest_shape is not None:
            dm_a, vol_a = self.motor.compose_with_rest_shape(a_req, self.rest_shape)
            _, grad_x_el = self.energy.elastic_energy_and_grad(
                x.detach(),
                dm_a.to(device=x.device, dtype=x.dtype),
                vol_a.to(device=x.device, dtype=x.dtype),
            )
        else:
            dm_a = self.motor.compute_dm_inv(a_req)
            _, grad_x_el = self.energy.elastic_energy_and_grad(x.detach(), dm_a)
        adj_inner = (lam.detach() * grad_x_el).sum()
        (d_inner_da,) = torch.autograd.grad(adj_inner, a_req)
        grad_a = -d_inner_da.detach()

        return float(g_val.item()), grad_a, n_contact

    def step(
        self,
        x: torch.Tensor,
        goal_fn: GoalFn,
        dt: float,
        *,
        power_budget_w: float | None = None,
        use_floor: bool = True,
        floor_y: float = 0.0,
        x_anchor: torch.Tensor | None = None,
        friction_mu: float = 0.6,
        friction_eps: float = 2.0e-3,
        fixed_mask: torch.Tensor | None = None,
    ) -> ReflexStepInfo:
        """Compute autograd reflex gradient and execute ONE passivity-governed motor step."""
        a_cur = self.motor.current_activation.detach()
        g_val, grad_a, n_contact = self.compute_goal_gradient(
            x, a_cur, goal_fn,
            use_floor=use_floor, floor_y=floor_y,
            x_anchor=x_anchor, friction_mu=friction_mu,
            friction_eps=friction_eps, fixed_mask=fixed_mask,
        )

        # Projected gradient for box constraints a in [min_activation, max_activation]:
        # floor the scale at 25% of full |grad_a|_inf so once primary muscles saturate
        # at 1.0, tiny secondary/noise gradients are never amplified to full activation.
        blocked_lo = (a_cur <= self.motor.min_activation + 1.0e-9) & (grad_a > 0.0)
        blocked_hi = (a_cur >= self.motor.max_activation - 1.0e-9) & (grad_a < 0.0)
        proj_grad = torch.where(blocked_lo | blocked_hi, torch.zeros_like(grad_a), grad_a)
        g_proj_max = float(proj_grad.abs().max().item())
        g_full_max = float(grad_a.abs().max().item())
        g_scale = max(g_proj_max, 0.25 * g_full_max)
        if g_scale > 1.0e-12 and g_proj_max > 1.0e-12:
            step_vec = -self.step_size * (proj_grad / g_scale)
        else:
            step_vec = torch.zeros_like(grad_a)
        a_prop = (a_cur * (1.0 - self.activation_decay) + step_vec).clamp(
            self.motor.min_activation, self.motor.max_activation
        )

        if self.rest_shape is not None:
            gov = self.motor.step_rest_shape(
                a_prop,
                x.detach(),
                self.energy.elastic_energy,
                dt,
                rest_shape=self.rest_shape,
                power_budget_w=power_budget_w,
            )
        else:
            gov = self.motor.step_governed(
                a_prop,
                x.detach(),
                self.energy.elastic_energy,
                dt,
                power_budget_w=power_budget_w,
            )
        return ReflexStepInfo(
            goal_value=g_val,
            grad_activation=grad_a,
            proposed_activation=a_prop,
            governor=gov,
            n_contact_verts=n_contact,
        )


# ---------------------------------------------------------------------------
# Simple Damped-Dynamics CPU Rollout (Implicit Backward Euler via L-BFGS-B)
# ---------------------------------------------------------------------------

def step_damped_dynamics(
    energy: BoopNonlinearEnergy,
    x: torch.Tensor,
    v: torch.Tensor,
    dm_inv: torch.Tensor,
    dt: float,
    *,
    velocity_damping: float = 0.85,
    floor_y: float = 0.0,
    friction_mu: float = 0.6,
    max_iter: int = 80,
) -> tuple[torch.Tensor, torch.Tensor, dict[str, float]]:
    """One implicit backward-Euler step with velocity damping on the CPU penalty floor.

    Uses SciPy L-BFGS-B in float64 with exact analytical energy and gradient.

    What this CPU rollout IS:
      - Exact nonlinear Stable Neo-Hookean elasticity on Boop's real 3,004-vert mesh
      - Implicit backward Euler inertia ``m/(2 dt^2) ||x - (x_n + dt * damp * v_n)||^2``
      - Gravity + cubic penalty floor (r_body=2 mm, k_body=10,000 N/m) + smooth Coulomb friction
    What this CPU rollout IS NOT:
      - Not NeDO's GPU learned optimizer, not DAT self-collision truncation, not 300 Hz substeps.
    """
    x_tilde = x + dt * (velocity_damping * v)
    inv_dt2 = 1.0 / (dt * dt)
    x_next, info = solve_quasistatic(
        energy,
        x_tilde,
        dm_inv,
        use_gravity=True,
        use_floor=True,
        floor_y=floor_y,
        x_anchor=x.detach(),
        friction_mu=friction_mu,
        friction_eps=2.0e-3,
        reg_anchor=x_tilde.detach(),
        reg_stiffness=inv_dt2,
        max_iter=max_iter,
        tol_grad=1.0e-3,
    )
    v_next = (x_next - x) / dt
    return x_next, v_next, {
        "inc_potential": info["energy"],
        "grad_norm": info["grad_norm"],
        "min_det": info["min_det"],
    }
