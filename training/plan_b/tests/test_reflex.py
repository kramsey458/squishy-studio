"""Unit tests for Plan B zero-training autograd reflex controller.

Run gently on single-threaded CPU:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m pytest training/plan_b/tests -q
"""
from __future__ import annotations

import math

import torch

from training.plan_b.energy import BoopNonlinearEnergy, solve_quasistatic
from training.plan_b.experiments import place_on_floor, rotate_x
from training.plan_b.motor import BoopMotor
from training.plan_b.muscle_map import DEFAULT_MESH_PATH, DEFAULT_OUT_PATH, load_muscle_map
from training.plan_b.reflex import (
    AdjointReflexController,
    build_modal_basis,
    goal_com_over_feet,
    goal_head_height,
    goal_shoulder_to_threat,
    step_damped_dynamics,
)

torch.set_num_threads(1)


def _setup():
    mmap = load_muscle_map(DEFAULT_OUT_PATH)
    energy = BoopNonlinearEnergy(DEFAULT_MESH_PATH, preset="rubber", device="cpu", dtype=torch.float64)
    motor = BoopMotor(mmap, energy.rest_dm_inv, max_contraction=0.30, power_budget_w=60.0)
    basis = build_modal_basis(energy, n_modes=36)
    ctrl = AdjointReflexController(
        energy, motor, n_modes=36, lookahead_tau=0.06, step_size=0.30, modal_basis=basis
    )
    return mmap, energy, motor, ctrl


def test_modal_adjoint_gradient_matches_nonlinear_fd_direction():
    """Verify co-rotated modal adjoint + autograd matches exact nonlinear FD at rest."""
    _, energy, motor, ctrl = _setup()
    x0 = energy.rest.clone()
    a0 = torch.zeros(motor.num_groups, dtype=torch.float64)
    inv_tau2 = 1.0 / (ctrl.lookahead_tau ** 2)

    goal_fn = lambda x, e: goal_shoulder_to_threat(x, e, threat_dir_xz=(0.25, 0.968), guard_arms=False)
    _, grad_a, _ = ctrl.compute_goal_gradient(x0, a0, goal_fn, use_floor=False)
    assert float(grad_a.norm().item()) > 1.0e-4

    # Check exact forward FD on the 4 trunk oblique groups and 4 leg hip groups
    eps = 1.0e-3
    idx_check = [2, 3, 4, 5, 10, 11, 12, 13]
    fd_vals = []
    g0 = float(goal_fn(x0, energy).item())
    for i in idx_check:
        ap = a0.clone(); ap[i] = eps
        xp, _ = solve_quasistatic(
            energy, x0, motor.compute_dm_inv(ap),
            use_gravity=False, use_floor=False,
            reg_anchor=x0, reg_stiffness=inv_tau2,
            max_iter=250, tol_grad=1.0e-8,
        )
        fd_vals.append((float(goal_fn(xp, energy).item()) - g0) / eps)

    adj_sub = grad_a[idx_check]
    fd_sub = torch.tensor(fd_vals, dtype=torch.float64)
    cos_sim = float((adj_sub * fd_sub).sum() / (adj_sub.norm() * fd_sub.norm()))
    assert cos_sim > 0.95, f"Adjoint vs FD cosine similarity too low: {cos_sim:.4f}"


def test_reflex_turns_shoulder_to_threat_and_respects_governor():
    """Verify zero-training reflex turns left shoulder toward front threat under governor."""
    mmap, energy, motor, ctrl = _setup()
    x0 = place_on_floor(energy.rest, floor_y=0.0, clearance=0.001)
    x, _ = solve_quasistatic(
        energy, x0, energy.rest_dm_inv,
        use_gravity=True, use_floor=True, x_anchor=x0, friction_mu=0.6,
        max_iter=150, tol_grad=1.0e-3,
    )
    v = torch.zeros_like(x)
    dt = 1.0 / 30.0
    goal_fn = lambda xt, e: goal_shoulder_to_threat(xt, e, threat_dir_xz=(0.25, 0.968), guard_arms=True)
    g_start = float(goal_fn(x, energy).item())

    for _ in range(10):
        info = ctrl.step(x, goal_fn, dt, power_budget_w=60.0, use_floor=True, floor_y=0.0, x_anchor=x, friction_mu=0.6)
        assert info.governor.injected_work_j <= info.governor.work_budget_j + 1.0e-12
        x, v, dyn = step_damped_dynamics(energy, x, v, info.governor.dm_inv, dt, max_iter=50)
        assert dyn["min_det"] > 0.5

    g_end = float(goal_fn(x, energy).item())
    sl = energy.center_of_mass(x, energy.shoulder_l_verts)
    sr = energy.center_of_mass(x, energy.shoulder_r_verts)
    sh = sl - sr
    yaw_deg = math.degrees(math.atan2(float(sh[2]), float(sh[0])))
    a = motor.current_activation
    assert g_end < g_start, f"Expected threat goal to decrease: {g_start:.4f} -> {g_end:.4f}"
    assert yaw_deg > 0.5, f"Expected left shoulder to turn toward threat, got {yaw_deg:.2f} deg"
    # Verify autograd selected the exact CW oblique pair over its CCW antagonists
    cw_mean = 0.5 * float(a[mmap.index_of("trunk_front_l")] + a[mmap.index_of("trunk_back_r")])
    ccw_mean = 0.5 * float(a[mmap.index_of("trunk_front_r")] + a[mmap.index_of("trunk_back_l")])
    assert cw_mean > ccw_mean + 0.5, f"Expected CW obliques ({cw_mean:.2f}) >> CCW ({ccw_mean:.2f})"


def test_reflex_stunned_zero_budget_injects_no_work():
    _, energy, motor, ctrl = _setup()
    x = place_on_floor(rotate_x(energy.rest, +15.0), floor_y=0.0, clearance=0.002)
    goal_fn = lambda xt, e: goal_head_height(xt, e) + 10.0 * goal_com_over_feet(xt, e)

    for _ in range(4):
        info = ctrl.step(x, goal_fn, 1.0 / 30.0, power_budget_w=0.0, use_floor=True, floor_y=0.0, x_anchor=x)
        assert info.governor.injected_work_j <= 1.0e-14
        assert float(motor.current_activation.abs().max().item()) == 0.0
