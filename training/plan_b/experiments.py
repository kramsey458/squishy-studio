"""Nonlinear quasi-static preset experiments for Boop Plan B (CPU, single-threaded).

Experiments (all on the real 3,004-vertex / 12,660-tet Stable Neo-Hookean model):
  Q0: Free-body back-arch bend (nonlinear comparison against P4 linear 41.9 deg)
      and pelvis oblique shoulder yaw.
  Q1: Lying down on simple penalty floor (r_body=2 mm, k_body=10,000 N/m, mu=0.6):
      (a) Prone free floor + back muscles fire (captures the big-head seesaw:
          head is 2.19 kg vs pelvis+legs 1.38 kg, so free feet lift more than head),
      (b) Prone free floor + back muscles + arm push-down,
      (c) Prone with feet anchored on floor + back muscles (pure head lift vs gravity),
      (d) Supine with feet anchored on floor + front sit-up muscles (pure sit-up curl).
  Q2: Holdable lean angle against gravity:
      - Fresh-start bisection on gravity tilt theta in [0, 90] deg with soles anchored
        to find the exact nonlinear angle theta_hold where full back muscles balance
        gravity upright (forward spine lean = 0 deg), avoiding inverted-pendulum
        branch jumping.
      - Free-floor standing balance limit (unpinned soles on penalty floor, mu=0.6).
      - Direct upper-body pitch torque ratio (muscle torque at rest / 90 deg gravity torque).
  Q3: Preset classification table (static torque sit-up vs dynamic swing needed).

Run gently on one CPU thread:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.experiments
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Sequence

import torch

from .energy import BoopNonlinearEnergy, PRESETS_PA, solve_quasistatic
from .motor import BoopMotor
from .muscle_map import DEFAULT_MESH_PATH, DEFAULT_OUT_PATH, load_muscle_map

torch.set_num_threads(1)


def kabsch_rotation(p_ref: torch.Tensor, p_cur: torch.Tensor, weights: torch.Tensor) -> torch.Tensor:
    """Weighted Kabsch best-fit proper rotation R in SO(3) mapping (p_ref - c_ref) -> (p_cur - c_cur)."""
    w = weights / weights.sum()
    c_ref = (w[:, None] * p_ref).sum(dim=0)
    c_cur = (w[:, None] * p_cur).sum(dim=0)
    a = p_ref - c_ref[None, :]
    b = p_cur - c_cur[None, :]
    cov = (b * w[:, None]).T @ a
    u, _, vh = torch.linalg.svd(cov)
    d = torch.sign(torch.linalg.det(u @ vh))
    s = torch.diag(torch.tensor([1.0, 1.0, float(d.item())], dtype=p_ref.dtype, device=p_ref.device))
    return u @ s @ vh


def rotation_angle_deg(rot: torch.Tensor) -> float:
    """Principal rotation angle (degrees) of R in SO(3)."""
    tr = float(torch.trace(rot).item())
    c = max(-1.0, min(1.0, 0.5 * (tr - 1.0)))
    return float(math.degrees(math.acos(c)))


def rotate_x(x: torch.Tensor, angle_deg: float) -> torch.Tensor:
    """Rotate vertex cloud about +X axis by ``angle_deg`` (right-hand rule)."""
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    rot = torch.tensor(
        [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]],
        dtype=x.dtype,
        device=x.device,
    )
    return x @ rot.T


def place_on_floor(x: torch.Tensor, floor_y: float = 0.0, clearance: float = 0.002) -> torch.Tensor:
    """Translate mesh vertically so its lowest vertex sits at ``floor_y + clearance``."""
    out = x.clone()
    out[:, 1] = out[:, 1] - out[:, 1].min() + (floor_y + clearance)
    return out


def spine_vector(energy: BoopNonlinearEnergy, x: torch.Tensor) -> torch.Tensor:
    """Unit vector from pelvis COM to head COM."""
    p_pel = energy.center_of_mass(x, energy.pelvis_verts)
    p_head = energy.center_of_mass(x, energy.head_verts)
    v = p_head - p_pel
    return v / v.norm().clamp_min(1.0e-12)


def make_activation(motor: BoopMotor, active_names: Sequence[str], level: float = 1.0) -> torch.Tensor:
    a = torch.zeros(motor.num_groups, device=motor.device, dtype=motor.dtype)
    for name in active_names:
        a[motor.muscle_map.index_of(name)] = level
    return a


def _signed_forward_lean_deg(energy: BoopNonlinearEnergy, x: torch.Tensor) -> float:
    """Forward lean angle of spine (pelvis->head) relative to +Y in YZ plane (+ = forward +Z)."""
    sv = spine_vector(energy, x)
    return float(math.degrees(math.atan2(float(sv[2].item()), float(sv[1].item()))))


def run_q0_free_body_bend(
    energy: BoopNonlinearEnergy,
    motor: BoopMotor,
) -> dict[str, Any]:
    """Q0: Nonlinear free-body back arch (compare against P4 linear 41.9 deg)."""
    results: dict[str, Any] = {}
    foot_mask = torch.zeros(len(energy.rest), dtype=torch.bool, device=energy.device)
    foot_mask[energy.foot_verts] = True

    # (a) Exact P4 region: torso-only back half (part == 1 and z < z_torso_c), spine +Y
    t_centers = energy.rest[energy.tets].mean(dim=1)
    torso_mask = energy.tet_part == 1
    zc = (t_centers[torso_mask, 2] * energy.tet_volume[torso_mask]).sum() / energy.tet_volume[torso_mask].sum()
    p4_back = torso_mask & (t_centers[:, 2] < zc)
    lam = 0.70
    dm_p4 = energy.rest_dm_inv.clone()
    f_inv = torch.diag(torch.tensor([math.sqrt(lam), 1.0 / lam, math.sqrt(lam)], dtype=energy.dtype))
    dm_p4[p4_back] = energy.rest_dm_inv[p4_back] @ f_inv

    x_p4, info_p4 = solve_quasistatic(
        energy, energy.rest, dm_p4,
        use_gravity=False, use_floor=False, fixed_mask=foot_mask,
        max_iter=1000, tol_grad=1.0e-4,
    )
    rh = kabsch_rotation(energy.rest[energy.head_verts], x_p4[energy.head_verts], energy.vertex_mass[energy.head_verts])
    rf = kabsch_rotation(energy.rest[energy.foot_verts], x_p4[energy.foot_verts], energy.vertex_mass[energy.foot_verts])
    bend_p4 = rotation_angle_deg(rh @ rf.T)
    disp_p4 = float((energy.center_of_mass(x_p4, energy.head_verts) - energy.center_of_mass(energy.rest, energy.head_verts)).norm().item() * 1e3)
    results["torso_back_only_p4_match"] = {
        "n_active_tets": int(p4_back.sum().item()),
        "bend_deg": round(bend_p4, 2),
        "head_disp_mm": round(disp_p4, 1),
        "min_det": round(info_p4["min_det"], 4),
        "grad_norm": round(info_p4["grad_norm"], 5),
    }

    # (b) Full Plan B back chain: neck_back + trunk_back_l + trunk_back_r
    a_back = make_activation(motor, ("neck_back", "trunk_back_l", "trunk_back_r"), 1.0)
    x_back, info_back = solve_quasistatic(
        energy, energy.rest, motor.compute_dm_inv(a_back),
        use_gravity=False, use_floor=False, fixed_mask=foot_mask,
        max_iter=1000, tol_grad=1.0e-4,
    )
    rh2 = kabsch_rotation(energy.rest[energy.head_verts], x_back[energy.head_verts], energy.vertex_mass[energy.head_verts])
    rf2 = kabsch_rotation(energy.rest[energy.foot_verts], x_back[energy.foot_verts], energy.vertex_mass[energy.foot_verts])
    bend_b = rotation_angle_deg(rh2 @ rf2.T)
    disp_b = float((energy.center_of_mass(x_back, energy.head_verts) - energy.center_of_mass(energy.rest, energy.head_verts)).norm().item() * 1e3)
    results["full_back_chain"] = {
        "groups": ["neck_back", "trunk_back_l", "trunk_back_r"],
        "bend_deg": round(bend_b, 2),
        "head_disp_mm": round(disp_b, 1),
        "min_det": round(info_back["min_det"], 4),
        "grad_norm": round(info_back["grad_norm"], 5),
    }

    # (c) Pelvis oblique shoulder yaw: trunk_front_l + trunk_back_r
    a_yaw = make_activation(motor, ("trunk_front_l", "trunk_back_r"), 1.0)
    x_yaw, info_yaw = solve_quasistatic(
        energy, energy.rest, motor.compute_dm_inv(a_yaw),
        use_gravity=False, use_floor=False, fixed_mask=foot_mask,
        max_iter=1000, tol_grad=1.0e-4,
    )
    sl0, sr0 = energy.center_of_mass(energy.rest, energy.shoulder_l_verts), energy.center_of_mass(energy.rest, energy.shoulder_r_verts)
    sl1, sr1 = energy.center_of_mass(x_yaw, energy.shoulder_l_verts), energy.center_of_mass(x_yaw, energy.shoulder_r_verts)
    v0, v1 = sl0 - sr0, sl1 - sr1
    yaw_rad = math.atan2(float(v1[2].item()), float(v1[0].item())) - math.atan2(float(v0[2].item()), float(v0[0].item()))
    results["oblique_shoulder_yaw"] = {
        "groups": ["trunk_front_l", "trunk_back_r"],
        "shoulder_yaw_deg": round(math.degrees(yaw_rad), 2),
        "min_det": round(info_yaw["min_det"], 4),
        "grad_norm": round(info_yaw["grad_norm"], 5),
    }
    return results


def run_q1_lying_head_rise(
    energy: BoopNonlinearEnergy,
    motor: BoopMotor,
) -> dict[str, Any]:
    """Q1: Head & feet rise from lying prone (back muscles) and supine (front sit-up muscles)."""
    # --- Prone (face-down: +Y spine -> +Z horizontal, -Z back -> +Y up) ---
    x_prone0 = place_on_floor(rotate_x(energy.rest, +90.0), floor_y=0.0, clearance=0.002)
    x_pp, _ = solve_quasistatic(
        energy, x_prone0, energy.rest_dm_inv,
        use_gravity=True, use_floor=True, x_anchor=x_prone0, friction_mu=0.6,
        max_iter=350, tol_grad=1.0e-3,
    )
    y_head_pp = float(energy.center_of_mass(x_pp, energy.head_verts)[1].item())
    y_feet_pp = float(energy.center_of_mass(x_pp, energy.foot_verts)[1].item())

    # (a) Free floor, back muscles fire
    a_back = make_activation(motor, ("neck_back", "trunk_back_l", "trunk_back_r", "leg_l_back", "leg_r_back"), 1.0)
    dm_back = motor.compute_dm_inv(a_back)
    x_pa_free, info_pa = solve_quasistatic(
        energy, x_pp, dm_back,
        use_gravity=True, use_floor=True, x_anchor=x_pp, friction_mu=0.6,
        max_iter=450, tol_grad=1.0e-3,
    )
    y_head_pa_free = float(energy.center_of_mass(x_pa_free, energy.head_verts)[1].item())
    y_feet_pa_free = float(energy.center_of_mass(x_pa_free, energy.foot_verts)[1].item())

    # (b) Prone with feet anchored on floor (isolates head-lift torque against gravity)
    foot_mask = torch.zeros(len(energy.rest), dtype=torch.bool, device=energy.device)
    foot_mask[energy.foot_verts] = True
    x_pa_anch, info_pa_anch = solve_quasistatic(
        energy, x_pp, dm_back,
        use_gravity=True, use_floor=True, x_anchor=x_pp, friction_mu=0.6,
        fixed_mask=foot_mask, max_iter=500, tol_grad=1.0e-3,
    )
    y_head_pa_anch = float(energy.center_of_mass(x_pa_anch, energy.head_verts)[1].item())
    sv_pa = spine_vector(energy, x_pa_anch)
    pitch_prone_anch = float(math.degrees(math.asin(max(-1.0, min(1.0, float(sv_pa[1].item()))))))

    # --- Supine (lying on back: +Y spine -> -Z horizontal, +Z belly -> +Y up) ---
    x_sup0 = place_on_floor(rotate_x(energy.rest, -90.0), floor_y=0.0, clearance=0.002)
    x_sp, _ = solve_quasistatic(
        energy, x_sup0, energy.rest_dm_inv,
        use_gravity=True, use_floor=True, x_anchor=x_sup0, friction_mu=0.6,
        max_iter=350, tol_grad=1.0e-3,
    )
    y_head_sp = float(energy.center_of_mass(x_sp, energy.head_verts)[1].item())
    y_feet_sp = float(energy.center_of_mass(x_sp, energy.foot_verts)[1].item())

    a_front = make_activation(motor, ("neck_front", "trunk_front_l", "trunk_front_r", "leg_l_front", "leg_r_front"), 1.0)
    dm_front = motor.compute_dm_inv(a_front)

    # (c) Supine free floor
    x_sa_free, _ = solve_quasistatic(
        energy, x_sp, dm_front,
        use_gravity=True, use_floor=True, x_anchor=x_sp, friction_mu=0.6,
        max_iter=450, tol_grad=1.0e-3,
    )
    y_head_sa_free = float(energy.center_of_mass(x_sa_free, energy.head_verts)[1].item())
    y_feet_sa_free = float(energy.center_of_mass(x_sa_free, energy.foot_verts)[1].item())

    # (d) Supine with feet anchored (sit-up curl against gravity)
    x_sa_anch, info_sa_anch = solve_quasistatic(
        energy, x_sp, dm_front,
        use_gravity=True, use_floor=True, x_anchor=x_sp, friction_mu=0.6,
        fixed_mask=foot_mask, max_iter=500, tol_grad=1.0e-3,
    )
    y_head_sa_anch = float(energy.center_of_mass(x_sa_anch, energy.head_verts)[1].item())
    sv_sa = spine_vector(energy, x_sa_anch)
    pitch_sup_anch = float(math.degrees(math.asin(max(-1.0, min(1.0, float(sv_sa[1].item()))))))

    return {
        "prone_free_floor": {
            "head_passive_mm": round(y_head_pp * 1e3, 1),
            "head_active_mm": round(y_head_pa_free * 1e3, 1),
            "head_rise_mm": round((y_head_pa_free - y_head_pp) * 1e3, 1),
            "feet_rise_mm": round((y_feet_pa_free - y_feet_pp) * 1e3, 1),
            "min_det": round(info_pa["min_det"], 4),
        },
        "prone_feet_anchored": {
            "head_passive_mm": round(y_head_pp * 1e3, 1),
            "head_active_mm": round(y_head_pa_anch * 1e3, 1),
            "head_rise_mm": round((y_head_pa_anch - y_head_pp) * 1e3, 1),
            "spine_pitch_deg": round(pitch_prone_anch, 1),
            "min_det": round(info_pa_anch["min_det"], 4),
        },
        "supine_free_floor": {
            "head_rise_mm": round((y_head_sa_free - y_head_sp) * 1e3, 1),
            "feet_rise_mm": round((y_feet_sa_free - y_feet_sp) * 1e3, 1),
        },
        "supine_feet_anchored": {
            "head_passive_mm": round(y_head_sp * 1e3, 1),
            "head_active_mm": round(y_head_sa_anch * 1e3, 1),
            "head_rise_mm": round((y_head_sa_anch - y_head_sp) * 1e3, 1),
            "spine_pitch_deg": round(pitch_sup_anch, 1),
            "min_det": round(info_sa_anch["min_det"], 4),
        },
    }


def _eval_anchored_lean(
    energy: BoopNonlinearEnergy,
    dm_inv: torch.Tensor,
    foot_mask: torch.Tensor,
    theta_deg: float,
    max_iter: int = 350,
) -> float:
    """Solve nonlinear upright equilibrium starting FRESH from rest under gravity tilted by theta_deg."""
    rad = math.radians(theta_deg)
    g_vec = torch.tensor(
        [0.0, -energy.gravity * math.cos(rad), energy.gravity * math.sin(rad)],
        dtype=energy.dtype,
        device=energy.device,
    )
    # Include penalty floor below soles so collapsed poses rest on the floor instead of hanging under y=0.
    x_eq, _ = solve_quasistatic(
        energy, energy.rest, dm_inv,
        use_gravity=True, gravity_vec=g_vec,
        use_floor=True, floor_y=0.0,
        fixed_mask=foot_mask,
        max_iter=max_iter, tol_grad=1.0e-3,
    )
    return _signed_forward_lean_deg(energy, x_eq)


def run_q2_holdable_lean_angle(
    energy: BoopNonlinearEnergy,
    motor: BoopMotor,
) -> dict[str, Any]:
    """Q2: Exact nonlinear holdable lean angle against gravity + static torque ratio.

    1. Direct static torque ratio at rest: internal pitch torque of full back muscles
       on upper body (head+torso) about the pelvis pivot, divided by the horizontal
       (90 deg) gravity overturning torque on the same upper body.
    2. Nonlinear anchored-sole bisection: finds the exact gravity tilt angle
       ``theta_hold_deg`` where full back muscles hold Boop's spine vertical
       (``lean(theta) <= 0 deg``, starting every solve fresh from rest with a floor).
    3. Free-floor standing balance limit (unpinned soles on penalty floor, mu=0.6).
    """
    foot_mask = torch.zeros(len(energy.rest), dtype=torch.bool, device=energy.device)
    foot_mask[energy.foot_verts] = True
    a_back = make_activation(motor, ("neck_back", "trunk_back_l", "trunk_back_r", "leg_l_back", "leg_r_back"), 1.0)
    dm_back = motor.compute_dm_inv(a_back)

    # 1. Exact static muscle torque vs 90 deg gravity torque about the pelvis pivot
    with torch.no_grad():
        _, g_el = energy.elastic_energy_and_grad(energy.rest, dm_back)
        f_el = -g_el
        pivot = energy.center_of_mass(energy.rest, energy.pelvis_verts)
        upper_mask = (energy.vertex_part == 0) | (energy.vertex_part == 1)
        r_up = energy.rest[upper_mask] - pivot[None, :]
        # Pitch torque about +X: (r x f)_x = r_y f_z - r_z f_y (negative = backward extension!)
        tau_muscle_x = float((r_up[:, 1] * f_el[upper_mask, 2] - r_up[:, 2] * f_el[upper_mask, 1]).sum().item())
        tau_muscle_nm = abs(tau_muscle_x)
        # Gravity torque at 90 deg horizontal (gravity along +Z on upper body)
        tau_grav90_nm = float((energy.vertex_mass[upper_mask] * energy.gravity * r_up[:, 1]).sum().item())
        torque_ratio_90 = tau_muscle_nm / max(tau_grav90_nm, 1.0e-9)
        torque_ratio_30 = torque_ratio_90 / 0.5  # sin(30 deg) = 0.5

    # 2. Nonlinear anchored-sole bisection for exact holdable lean angle (lean <= 0 deg)
    lean_0 = _eval_anchored_lean(energy, dm_back, foot_mask, 0.0, max_iter=300)
    lean_90 = _eval_anchored_lean(energy, dm_back, foot_mask, 90.0, max_iter=350)
    if lean_0 > 0.0:
        theta_hold = 0.0
    elif lean_90 <= 0.0:
        theta_hold = 90.0
    else:
        lo, hi = 0.0, 90.0
        for _ in range(7):  # 90 / 128 = 0.7 deg resolution
            mid = 0.5 * (lo + hi)
            l_mid = _eval_anchored_lean(energy, dm_back, foot_mask, mid, max_iter=320)
            if l_mid <= 0.0:
                lo = mid
            else:
                hi = mid
        theta_hold = 0.5 * (lo + hi)

    lean_active_30 = _eval_anchored_lean(energy, dm_back, foot_mask, 30.0, max_iter=350)
    lean_passive_30 = _eval_anchored_lean(energy, energy.rest_dm_inv, foot_mask, 30.0, max_iter=350)

    # 3. Unpinned free-floor balance limit (penalty floor, mu=0.6)
    x_stand0 = place_on_floor(energy.rest, floor_y=0.0, clearance=0.002)
    free_floor_max = 0.0
    for th in (5.0, 10.0, 15.0, 20.0, 25.0):
        rad = math.radians(th)
        g_vec = torch.tensor(
            [0.0, -energy.gravity * math.cos(rad), energy.gravity * math.sin(rad)],
            dtype=energy.dtype,
            device=energy.device,
        )
        x_f, _ = solve_quasistatic(
            energy, x_stand0, dm_back,
            use_gravity=True, gravity_vec=g_vec, use_floor=True,
            x_anchor=x_stand0, friction_mu=0.6,
            max_iter=250, tol_grad=1.0e-3,
        )
        y_head = float(energy.center_of_mass(x_f, energy.head_verts)[1].item())
        lf = _signed_forward_lean_deg(energy, x_f)
        if y_head > 0.25 and abs(lf) < 35.0:
            free_floor_max = th
        else:
            break

    return {
        "theta_hold_upright_deg": round(theta_hold, 1),
        "free_floor_stand_max_deg": round(free_floor_max, 1),
        "lean_at_0deg_active": round(lean_0, 1),
        "lean_at_30deg_passive": round(lean_passive_30, 1),
        "lean_at_30deg_active": round(lean_active_30, 1),
        "lean_at_90deg_active": round(lean_90, 1),
        "upper_muscle_torque_nm": round(tau_muscle_nm, 2),
        "upper_grav90_torque_nm": round(tau_grav90_nm, 2),
        "torque_ratio_at_30deg": round(torque_ratio_30, 2),
        "torque_ratio_at_90deg": round(torque_ratio_90, 2),
    }


def classify_situp(q1: dict[str, Any], q2: dict[str, Any]) -> str:
    """Classify preset: static torque sit-up vs dynamic swing needed."""
    hold_deg = q2["theta_hold_upright_deg"]
    sup_pitch = q1["supine_feet_anchored"]["spine_pitch_deg"]
    if hold_deg >= 60.0 and sup_pitch >= 25.0:
        return "Static torque (can lift & sit up statically)"
    if hold_deg >= 35.0 and sup_pitch >= 15.0:
        return "Marginal static / needs small swing or arm push"
    return "Needs dynamic swing (static torque < gravity)"


def run_all_presets(
    presets: Sequence[str] = ("jelly", "gummy", "rubber", "dough"),
    *,
    dtype: torch.dtype = torch.float64,
    include_q0: bool = True,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    mmap = load_muscle_map(DEFAULT_OUT_PATH)
    base_energy = BoopNonlinearEnergy(DEFAULT_MESH_PATH, preset="gummy", device="cpu", dtype=dtype)
    motor = BoopMotor(mmap, base_energy.rest_dm_inv, max_contraction=0.30, power_budget_w=50.0)

    q0 = run_q0_free_body_bend(base_energy, motor) if include_q0 else {}
    per_preset: dict[str, Any] = {}
    for preset in presets:
        tp = time.perf_counter()
        en = base_energy.with_preset(preset)
        q1 = run_q1_lying_head_rise(en, motor)
        q2 = run_q2_holdable_lean_angle(en, motor)
        verdict = classify_situp(q1, q2)
        per_preset[preset] = {
            "young_modulus_kpa": round(PRESETS_PA[preset] / 1e3, 1),
            "q1_lying": q1,
            "q2_lean": q2,
            "situp_verdict": verdict,
            "elapsed_s": round(time.perf_counter() - tp, 2),
        }

    return {
        "model": {
            "mesh": str(DEFAULT_MESH_PATH),
            "dtype": str(dtype),
            "n_verts": int(len(base_energy.rest)),
            "n_tets": int(len(base_energy.tets)),
            "mass_kg": round(base_energy.total_mass, 3),
            "max_contraction": motor.max_contraction,
            "floor_model": "cubic penalty (r_body=2 mm, k_body=10,000 N/m) + smooth Coulomb friction (mu=0.6)",
        },
        "q0_free_body": q0,
        "presets": per_preset,
        "total_elapsed_s": round(time.perf_counter() - t0, 2),
    }


def format_preset_table(results: dict[str, Any]) -> str:
    lines = [
        "| Preset | E (kPa) | Prone Free Head / Feet Rise (mm) | Prone Anchored Head Rise (mm, deg) | Supine Anchored Head Rise (mm, deg) | Holdable Lean (deg) | Free-Floor Lean (deg) | Passive vs Active @ 30 deg | Static Torque Ratio (30 / 90 deg) | Sit-Up Verdict |",
        "|---|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for name, r in results["presets"].items():
        pf = r["q1_lying"]["prone_free_floor"]
        pa = r["q1_lying"]["prone_feet_anchored"]
        sa = r["q1_lying"]["supine_feet_anchored"]
        q2 = r["q2_lean"]
        lines.append(
            f"| **{name.capitalize()}** | {r['young_modulus_kpa']:.0f} | "
            f"{pf['head_rise_mm']:+.1f} / {pf['feet_rise_mm']:+.1f} | "
            f"{pa['head_rise_mm']:+.1f} ({pa['spine_pitch_deg']:.1f} deg) | "
            f"{sa['head_rise_mm']:+.1f} ({sa['spine_pitch_deg']:.1f} deg) | "
            f"**{q2['theta_hold_upright_deg']:.1f}** | {q2['free_floor_stand_max_deg']:.0f} | "
            f"{q2['lean_at_30deg_passive']:+.1f} vs {q2['lean_at_30deg_active']:+.1f} | "
            f"{q2['torque_ratio_at_30deg']:.2f}x / {q2['torque_ratio_at_90deg']:.2f}x | "
            f"{r['situp_verdict']} |"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Plan B nonlinear quasi-static preset experiments.")
    ap.add_argument("--out", type=Path, default=Path(".local/training/plan_b/quasistatic_results.json"))
    ap.add_argument("--presets", nargs="+", default=["jelly", "gummy", "rubber", "dough"])
    ap.add_argument("--merge", action="store_true", help="Merge into existing JSON file if present.")
    ap.add_argument("--skip-q0", action="store_true")
    args = ap.parse_args(argv)

    res = run_all_presets(args.presets, dtype=torch.float64, include_q0=not args.skip_q0)
    if args.merge and args.out.exists():
        prev = json.loads(args.out.read_text(encoding="utf-8"))
        if not res["q0_free_body"] and prev.get("q0_free_body"):
            res["q0_free_body"] = prev["q0_free_body"]
        merged_presets = dict(prev.get("presets", {}))
        merged_presets.update(res["presets"])
        order = [p for p in ("jelly", "gummy", "rubber", "dough") if p in merged_presets]
        res["presets"] = {p: merged_presets[p] for p in order}

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=2), encoding="utf-8")

    print(f"Finished in {res['total_elapsed_s']:.1f} s -> {args.out}\n")
    if res["q0_free_body"]:
        print("Q0 Free-body nonlinear benchmarks (vs P4 linear 41.9 deg):")
        for k, v in res["q0_free_body"].items():
            print(f"  {k}: {v}")
    print("\nQuasi-static nonlinear preset table:")
    print(format_preset_table(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
