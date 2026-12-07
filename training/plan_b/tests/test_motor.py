"""Unit tests for Plan B muscle map, BoopMotor, and C14 passivity governor.

Run gently on single-threaded CPU:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m pytest training/plan_b/tests -q
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch

from training.plan_b.energy import BoopNonlinearEnergy
from training.plan_b.motor import BoopMotor
from training.plan_b.muscle_map import (
    DEFAULT_MESH_PATH,
    DEFAULT_OUT_PATH,
    build_muscle_map,
    load_muscle_map,
)

torch.set_num_threads(1)


def _make_system(dtype: torch.dtype = torch.float64):
    mmap = load_muscle_map(DEFAULT_OUT_PATH)
    energy = BoopNonlinearEnergy(DEFAULT_MESH_PATH, preset="gummy", device="cpu", dtype=dtype)
    motor = BoopMotor(mmap, energy.rest_dm_inv, max_contraction=0.30, power_budget_w=25.0)
    return mmap, energy, motor


def test_muscle_map_deterministic_disjoint_and_balanced():
    rebuilt = build_muscle_map(DEFAULT_MESH_PATH)
    loaded = load_muscle_map(DEFAULT_OUT_PATH)

    assert rebuilt.num_groups == 14
    assert rebuilt.group_names == loaded.group_names
    assert np.array_equal(rebuilt.tet_group, loaded.tet_group)
    assert np.allclose(rebuilt.tet_fibre, loaded.tet_fibre, atol=0.0, rtol=0.0)
    assert np.array_equal(rebuilt.group_tet_counts, loaded.group_tet_counts)

    # All 14 groups non-empty, unit fibres, disjoint integer labels in [-1, 13]
    assert (loaded.group_tet_counts > 0).all()
    assert loaded.tet_group.min() == -1
    assert loaded.tet_group.max() == 13
    norms = np.linalg.norm(loaded.tet_fibre, axis=-1)
    assert np.allclose(norms, 1.0, atol=1.0e-6)

    # Symmetry check on mirrored pairs
    for left_name, right_name in (
        ("arm_l_upper", "arm_r_upper"),
        ("arm_l_lower", "arm_r_lower"),
        ("leg_l_front", "leg_r_front"),
        ("leg_l_back", "leg_r_back"),
    ):
        li, ri = loaded.index_of(left_name), loaded.index_of(right_name)
        assert loaded.group_tet_counts[li] == loaded.group_tet_counts[ri]
        assert np.isclose(loaded.group_volumes[li], loaded.group_volumes[ri], rtol=1.0e-5)

    # Spine fibres in torso must align with +Y (deep core exact +Y, outer obliques >= cos 40 deg;
    # never sideways PCA X!)
    torso_mask = loaded.tet_part == 1
    assert float(loaded.tet_fibre[torso_mask, 1].min()) > 0.70
    assert float(loaded.tet_fibre[torso_mask, 1].mean()) > 0.80


def test_zero_activation_changes_nothing():
    _, energy, motor = _make_system(dtype=torch.float64)
    a0 = torch.zeros(motor.num_groups, dtype=torch.float64)

    dm_eff = motor.compute_dm_inv(a0)
    assert torch.equal(dm_eff, energy.rest_dm_inv)

    e_val, grad = energy.elastic_energy_and_grad(energy.rest, dm_eff)
    e_rest, grad_rest = energy.elastic_energy_and_grad(energy.rest, energy.rest_dm_inv)
    assert torch.equal(grad, grad_rest)
    assert float(e_val.item()) == float(e_rest.item())
    assert abs(float(e_val.item())) < 1.0e-14
    assert float(grad.abs().max().item()) < 1.0e-12


def test_volume_preserved_exactly_across_all_activations():
    _, energy, motor = _make_system(dtype=torch.float64)
    gen = torch.Generator().manual_seed(2026)

    for a in (
        torch.ones(motor.num_groups, dtype=torch.float64),
        torch.rand(motor.num_groups, generator=gen, dtype=torch.float64),
        torch.tensor([1, 0, 0.8, 0.2, 0.9, 0.1, 1, 0, 0.5, 0.5, 0.7, 0.3, 0.4, 0.6], dtype=torch.float64),
    ):
        f_act_inv = motor.compute_f_act_inv(a)
        det_f = torch.linalg.det(f_act_inv)
        assert float((det_f - 1.0).abs().max().item()) < 1.0e-14

        dm_eff = motor.compute_dm_inv(a)
        det_ratio = torch.linalg.det(dm_eff) / torch.linalg.det(energy.rest_dm_inv)
        assert float((det_ratio - 1.0).abs().max().item()) < 1.0e-13


def test_net_force_and_net_torque_zero_to_roundoff_nonlinear():
    """Verify exact Newton 3rd-law & frame-invariance on nonlinear SNH energy."""
    _, energy, motor = _make_system(dtype=torch.float64)
    gen = torch.Generator().manual_seed(42)

    # Construct a strongly nonlinearly deformed Boop (3D rotation + twist + bend + squash)
    theta = 0.65
    c, s = np.cos(theta), np.sin(theta)
    rot = torch.tensor(
        [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=torch.float64
    )
    x = energy.rest.clone()
    y = x[:, 1]
    twist = 0.5 * y
    x_tw = x.clone()
    x_tw[:, 0] = x[:, 0] * torch.cos(twist) - x[:, 2] * torch.sin(twist)
    x_tw[:, 2] = x[:, 0] * torch.sin(twist) + x[:, 2] * torch.cos(twist)
    x_tw[:, 1] = y * 0.88 + 0.15 * (y * y)
    x_def = (x_tw @ rot.T) + torch.tensor([0.12, 0.05, -0.08], dtype=torch.float64)

    for label, x_test, a in (
        ("rest_back_arch", energy.rest, torch.tensor([0, 1, 0, 0, 1, 1, 0, 0, 0, 0, 0, 1, 0, 1], dtype=torch.float64)),
        ("deformed_random", x_def, torch.rand(motor.num_groups, generator=gen, dtype=torch.float64)),
        ("deformed_full", x_def, torch.ones(motor.num_groups, dtype=torch.float64)),
    ):
        dm_eff = motor.compute_dm_inv(a)
        e_ana, g_ana = energy.elastic_energy_and_grad(x_test, dm_eff)

        # Also verify autograd matches analytical gradient
        x_req = x_test.clone().requires_grad_(True)
        e_auto = energy.elastic_energy(x_req, dm_eff)
        (g_auto,) = torch.autograd.grad(e_auto, x_req)
        assert float((e_ana - e_auto).abs().item()) < 1.0e-12
        assert float((g_ana - g_auto).abs().max().item()) < 1.0e-11

        forces = -g_ana
        com = energy.center_of_mass(x_test)
        net_force = forces.sum(dim=0)
        torques = torch.linalg.cross(x_test - com[None, :], forces, dim=-1)
        net_torque = torques.sum(dim=0)

        scale_f = float(forces.abs().sum().item())
        scale_t = float(torques.norm(dim=-1).sum().item())
        assert scale_f > 10.0, f"{label}: expected non-trivial muscle forces"
        assert scale_t > 1.0, f"{label}: expected non-trivial local torques"

        rel_f = float(net_force.norm().item()) / scale_f
        rel_t = float(net_torque.norm().item()) / scale_t
        assert rel_f < 1.0e-14, f"{label}: net force rel err {rel_f:.3e}"
        assert rel_t < 1.0e-14, f"{label}: net torque rel err {rel_t:.3e}"


def test_passivity_governor_budget_and_stunned_zero_budget():
    _, energy, motor = _make_system(dtype=torch.float64)
    x = energy.rest.clone()
    dt = 1.0 / 60.0

    # 1. Fast path within budget (tiny step -> 1 eval when e_before supplied)
    motor.reset()
    a_small = torch.full((motor.num_groups,), 0.01, dtype=torch.float64)
    res_small = motor.step_governed(
        a_small, x, energy.elastic_energy, dt, power_budget_w=100.0, e_before=0.0
    )
    assert not res_small.governed
    assert res_small.step_scale == 1.0
    assert res_small.num_energy_evals == 1
    assert res_small.injected_work_j <= res_small.work_budget_j + 1.0e-15

    # 2. Large step far exceeding budget -> bisected strictly below budget
    motor.reset()
    a_full = torch.ones(motor.num_groups, dtype=torch.float64)
    res_big = motor.step_governed(
        a_full, x, energy.elastic_energy, dt, power_budget_w=20.0
    )
    assert res_big.governed
    assert 0.0 < res_big.step_scale < 1.0
    assert res_big.raw_work_j > res_big.work_budget_j
    assert res_big.injected_work_j <= res_big.work_budget_j + 1.0e-15
    assert res_big.injected_work_j >= 0.95 * res_big.work_budget_j

    # 3. Stunned Boop (power_budget_w == 0.0) cannot pump energy over 20 random steps
    gen = torch.Generator().manual_seed(99)
    # Start from a partially contracted state so both contract & relax directions exist
    motor.reset(torch.full((motor.num_groups,), 0.4, dtype=torch.float64))
    for _ in range(20):
        a_rand = torch.rand(motor.num_groups, generator=gen, dtype=torch.float64)
        res = motor.step_governed(a_rand, x, energy.elastic_energy, dt, power_budget_w=0.0)
        assert res.injected_work_j <= 1.0e-15

    # 4. Relaxation (reducing stored energy) IS still allowed even when stunned!
    motor.reset(torch.full((motor.num_groups,), 0.8, dtype=torch.float64))
    res_relax = motor.step_governed(
        torch.zeros(motor.num_groups, dtype=torch.float64),
        x,
        energy.elastic_energy,
        dt,
        power_budget_w=0.0,
    )
    assert not res_relax.governed
    assert res_relax.injected_work_j < 0.0
    assert float(motor.current_activation.abs().max().item()) == 0.0


def test_inplace_dm_inv_write_preserves_buffer_address():
    _, energy, motor = _make_system(dtype=torch.float32)
    live_buf = energy.rest_dm_inv.clone()
    ptr_before = live_buf.data_ptr()

    a = torch.linspace(0.0, 1.0, motor.num_groups, dtype=torch.float32)
    motor.write_dm_inv_inplace(a, live_buf)
    assert live_buf.data_ptr() == ptr_before
    assert torch.allclose(live_buf, motor.compute_dm_inv(a), atol=1.0e-7)

    # Also through step_governed(target_dm_inv=...)
    res = motor.step_governed(
        a, energy.rest, energy.elastic_energy, 1.0 / 60.0, power_budget_w=10.0, target_dm_inv=live_buf
    )
    assert live_buf.data_ptr() == ptr_before
    assert torch.allclose(live_buf, res.dm_inv, atol=1.0e-7)
