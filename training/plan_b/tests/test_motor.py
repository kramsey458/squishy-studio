"""Unit tests for Plan B muscle map, BoopMotor, and C14 passivity governor.

Run gently on single-threaded CPU:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m pytest training/plan_b/tests -q
"""
from __future__ import annotations

import math

import numpy as np
import pytest
import torch

from laws import neo_hookean as nh
from laws import rest_shape as rs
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


def test_no_direct_dm_inv_write_and_rest_shape_preserves_buffer_address():
    """BoopMotor exposes no direct buffer write; RestShape writes in place (float32 buffer, float64 state)."""
    mmap, energy, _ = _make_system(dtype=torch.float64)
    live_dm_inv = energy.rest_dm_inv.float().clone()
    live_volume = energy.tet_volume.float().clone()
    dm_ptr = live_dm_inv.data_ptr()
    vol_ptr = live_volume.data_ptr()

    rest = rs.RestShape(live_dm_inv, live_volume, state_dtype=torch.float64)
    motor = BoopMotor.from_rest_shape(mmap, rest, max_contraction=0.30, power_budget_w=10.0)

    # No direct buffer-write path remains on BoopMotor.
    assert not hasattr(motor, "write_dm_inv_inplace")
    a = torch.linspace(0.0, 1.0, motor.num_groups, dtype=torch.float64)
    with pytest.raises(TypeError):
        motor.step_governed(
            a, energy.rest, energy.elastic_energy, 1.0 / 60.0, target_dm_inv=live_dm_inv
        )

    # Zero activation through RestShape is bit-exact on float32 buffers too.
    dm_before = live_dm_inv.clone()
    vol_before = live_volume.clone()
    motor.apply_to_rest_shape(torch.zeros(motor.num_groups, dtype=torch.float64))
    assert live_dm_inv.data_ptr() == dm_ptr and live_volume.data_ptr() == vol_ptr
    assert torch.equal(live_dm_inv, dm_before) and torch.equal(live_volume, vol_before)

    # Active write through RestShape preserves addresses and matches composed float64 -> float32.
    motor.apply_to_rest_shape(a)
    assert live_dm_inv.data_ptr() == dm_ptr and live_volume.data_ptr() == vol_ptr
    dm_comp, _ = motor.compose_with_rest_shape(a)
    assert torch.equal(live_dm_inv, dm_comp.float())

    # Governed write through motor.step_rest_shape preserves addresses.
    motor.reset()
    res = motor.step_rest_shape(
        a, energy.rest, energy.elastic_energy, 1.0 / 60.0, power_budget_w=10.0
    )
    assert live_dm_inv.data_ptr() == dm_ptr and live_volume.data_ptr() == vol_ptr
    assert torch.equal(live_dm_inv, rest.compose()[0].float())
    assert res.injected_work_j <= res.work_budget_j + 1.0e-12

    # Governed write through RestShape.drive preserves addresses.
    motor.reset()
    res_drive = rest.drive(
        motor, a, energy.rest, energy.tets, energy.mu, energy.lam, 1.0 / 60.0, power_budget_w=10.0
    )
    assert live_dm_inv.data_ptr() == dm_ptr and live_volume.data_ptr() == vol_ptr
    assert res_drive.injected_work_j <= res_drive.work_budget_j + 1.0e-12


def _make_dented_boop(buffer_dtype: torch.dtype = torch.float64):
    """Squash Boop to 75% height and apply 30 plastic flow writes (matches docs/LAWS.md §7)."""
    mmap, energy, _ = _make_system(dtype=torch.float64)
    dm_buf = energy.rest_dm_inv.to(buffer_dtype).clone()
    vol_buf = energy.tet_volume.to(buffer_dtype).clone()
    rest = rs.RestShape(dm_buf, vol_buf, state_dtype=torch.float64)
    motor = BoopMotor.from_rest_shape(mmap, rest, max_contraction=0.30, power_budget_w=1.0)

    x_squashed = energy.rest.clone()
    x_squashed[:, 1] *= 0.75
    x_squashed[:, [0, 2]] *= 0.75 ** -0.5

    dough_mu, dough_lam = nh.lame(400.0e3, 0.4)
    params = rs.PlasticParams(5.0e3, 50.0)
    for _ in range(30):
        rest.plastic_flow(x_squashed, energy.tets, dough_mu, dough_lam, params, 1.0 / 300.0)
    return mmap, energy, rest, motor, x_squashed


def test_dented_boop_keeps_dents_through_contraction_and_relaxation():
    """A dented Boop that contracts and relaxes through RestShape keeps its dents to round-off."""
    mmap, energy, rest, motor, x_squashed = _make_dented_boop(torch.float64)
    dm_dented_before = rest.dm_inv.clone()
    plastic_before = rest.plastic.clone()
    dent_energy_before = float(
        energy.elastic_energy(energy.rest, rest.dm_inv, rest.volume).item()
    )
    assert dent_energy_before > 10.0  # ~20.3 J of plastic dent stored at rest shape

    goal = torch.zeros(motor.num_groups, dtype=torch.float64)
    goal[mmap.index_of("trunk_back_l")] = 1.0
    goal[mmap.index_of("trunk_back_r")] = 1.0
    zero = torch.zeros(motor.num_groups, dtype=torch.float64)

    # Contract through step_rest_shape (governed) and through RestShape.drive, then relax.
    motor.step_rest_shape(goal, x_squashed, energy.elastic_energy, 1.0 / 60.0, power_budget_w=1.0)
    motor.step_rest_shape(zero, x_squashed, energy.elastic_energy, 1.0 / 60.0, power_budget_w=math.inf)

    dent_energy_after_step = float(
        energy.elastic_energy(energy.rest, rest.dm_inv, rest.volume).item()
    )
    rel_dent_err = abs(dent_energy_after_step - dent_energy_before) / dent_energy_before
    max_s_diff = float((rest.plastic - plastic_before).abs().max().item())
    assert max_s_diff == 0.0
    assert rel_dent_err < 1.0e-13
    assert torch.equal(rest.dm_inv, dm_dented_before)

    # Also verify via RestShape.drive directly.
    rest.drive(motor, goal, x_squashed, energy.tets, energy.mu, energy.lam, 1.0 / 60.0, power_budget_w=1.0)
    rest.drive(motor, zero, x_squashed, energy.tets, energy.mu, energy.lam, 1.0 / 60.0, power_budget_w=math.inf)
    dent_energy_after_drive = float(
        energy.elastic_energy(energy.rest, rest.dm_inv, rest.volume).item()
    )
    assert abs(dent_energy_after_drive - dent_energy_before) / dent_energy_before < 1.0e-13
    assert torch.equal(rest.dm_inv, dm_dented_before)


def test_governor_certified_work_matches_real_energy_change_on_dented_boop():
    """Certified work equals the real solver-buffer energy change on a dented Boop."""
    mmap, energy, rest, motor, x_squashed = _make_dented_boop(torch.float64)
    goal = torch.zeros(motor.num_groups, dtype=torch.float64)
    goal[mmap.index_of("trunk_back_l")] = 1.0
    goal[mmap.index_of("trunk_back_r")] = 1.0
    dt = 1.0 / 60.0
    budget = 1.0 * dt  # 0.016667 J

    # Path 1: motor.step_rest_shape
    e_before = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
    res = motor.step_rest_shape(goal, x_squashed, energy.elastic_energy, dt, power_budget_w=1.0)
    e_after = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
    true_dw = e_after - e_before

    assert res.governed
    assert 0.0 < res.step_scale < 1.0
    assert true_dw <= budget + 1.0e-12
    assert abs(res.injected_work_j - true_dw) < 1.0e-12

    # Path 2: RestShape.drive on a fresh dented Boop
    _, energy2, rest2, motor2, x_sq2 = _make_dented_boop(torch.float64)
    e_before2 = float(energy2.elastic_energy(x_sq2, rest2.dm_inv, rest2.volume).item())
    res2 = rest2.drive(motor2, goal, x_sq2, energy2.tets, energy2.mu, energy2.lam, dt, power_budget_w=1.0)
    e_after2 = float(energy2.elastic_energy(x_sq2, rest2.dm_inv, rest2.volume).item())
    true_dw2 = e_after2 - e_before2

    assert res2.governed
    assert true_dw2 <= budget + 1.0e-12
    assert abs(res2.injected_work_j - true_dw2) < 1.0e-12
    assert abs(res2.injected_work_j - res.injected_work_j) < 1.0e-12


def test_stunned_zero_budget_injects_zero_work_on_dented_boop():
    """Stunned (P_max = 0) injects 0.0 J on a dented Boop while still permitting passive energy release."""
    mmap, energy, rest, motor, x_squashed = _make_dented_boop(torch.float64)
    dm_dented_before = rest.dm_inv.clone()
    dt = 1.0 / 60.0

    goal = torch.zeros(motor.num_groups, dtype=torch.float64)
    goal[mmap.index_of("trunk_back_l")] = 1.0
    goal[mmap.index_of("trunk_back_r")] = 1.0

    # 1. At the original upright pose (taller than the squashed dent), contracting strictly raises
    #    energy, so stunned P_max = 0 blocks the step completely (0.0 J certified, 0.0 J real).
    e_before = float(energy.elastic_energy(energy.rest, rest.dm_inv, rest.volume).item())
    res_stun = motor.step_rest_shape(goal, energy.rest, energy.elastic_energy, dt, power_budget_w=0.0)
    e_after = float(energy.elastic_energy(energy.rest, rest.dm_inv, rest.volume).item())
    true_dw = e_after - e_before

    assert res_stun.injected_work_j == 0.0
    assert true_dw == 0.0
    assert res_stun.step_scale == 0.0
    assert float(motor.current_activation.abs().max().item()) == 0.0
    assert torch.equal(rest.dm_inv, dm_dented_before)

    # 2. At the held squashed pose (residual vertical compression), P_max = 0 still injects
    #    0.0 J positive work (any tiny accepted step strictly reduces elastic energy, dW <= 0).
    e_sq0 = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
    res_sq = motor.step_rest_shape(goal, x_squashed, energy.elastic_energy, dt, power_budget_w=0.0)
    e_sq1 = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
    assert max(0.0, res_sq.injected_work_j) == 0.0
    assert (e_sq1 - e_sq0) <= 1.0e-15
    assert abs(res_sq.injected_work_j - (e_sq1 - e_sq0)) < 1.0e-12

    # 3. Over 10 random commands from a contracted dented state: never injects > 0 J.
    motor.step_rest_shape(
        torch.full((motor.num_groups,), 0.5, dtype=torch.float64),
        x_squashed,
        energy.elastic_energy,
        dt,
        power_budget_w=math.inf,
    )
    gen = torch.Generator().manual_seed(17)
    for _ in range(10):
        a_rand = torch.rand(motor.num_groups, generator=gen, dtype=torch.float64)
        eb = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
        r = motor.step_rest_shape(a_rand, x_squashed, energy.elastic_energy, dt, power_budget_w=0.0)
        ea = float(energy.elastic_energy(x_squashed, rest.dm_inv, rest.volume).item())
        assert r.injected_work_j <= 1.0e-15
        assert (ea - eb) <= 1.0e-15

    # 4. Pure relaxation back to a = 0 when stunned IS allowed (dW <= 0) and restores exact dent.
    zero = torch.zeros(motor.num_groups, dtype=torch.float64)
    r_rel = motor.step_rest_shape(zero, x_squashed, energy.elastic_energy, dt, power_budget_w=0.0)
    assert r_rel.injected_work_j <= 0.0
    assert torch.equal(rest.dm_inv, dm_dented_before)
