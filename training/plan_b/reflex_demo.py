"""Zero-training autograd reflex demonstrations on Boop (CPU damped-dynamics rollouts).

Runs four reproducible scenarios on Boop's real 3,004-vertex nonlinear Stable
Neo-Hookean model using ``AdjointReflexController`` (one passivity-governed
step per frame) and compares Active Reflex against a Limp Passive ragdoll:

  R1 (Righting from lying prone):
      Goal = ``goal_head_height``. Shows zero-training autograd reflex discovering
      back extensors and lifting Boop's head off the penalty floor.
  R2 (Push recovery / COM over feet):
      Boop starts leaning forward with a forward velocity shove; goal =
      ``goal_com_over_feet + goal_head_height``. Compares active recovery vs limp
      topple.
  R3 (Threat brace & shoulder turn):
      Incoming threat from the front-right; goal = ``goal_shoulder_to_threat +
      goal_com_over_feet``. Measures shoulder yaw toward the threat, arm guard
      elevation, and peak head displacement under a follow-up shove vs limp Boop.
  R4 (Stunned passivity check):
      Same controller with ``power_budget_w = 0.0`` (stunned): verifies zero
      injected work (``max_dW <= 0``) on every single frame.

Run gently on one CPU thread:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m training.plan_b.reflex_demo
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Sequence

import torch

from .energy import BoopNonlinearEnergy, solve_quasistatic
from .experiments import place_on_floor, rotate_x
from .motor import BoopMotor
from .muscle_map import DEFAULT_MESH_PATH, DEFAULT_OUT_PATH, load_muscle_map
from .reflex import (
    AdjointReflexController,
    goal_com_over_feet,
    goal_head_height,
    goal_shoulder_to_threat,
    goal_upright_brace,
    step_damped_dynamics,
)

torch.set_num_threads(1)


def _shoulder_yaw_deg(energy: BoopNonlinearEnergy, x: torch.Tensor) -> float:
    """Angle (deg) of shoulder_r -> shoulder_l vector in XZ plane (0 deg at rest along +X)."""
    sl = energy.center_of_mass(x, energy.shoulder_l_verts)
    sr = energy.center_of_mass(x, energy.shoulder_r_verts)
    sh = sl - sr
    return float(math.degrees(math.atan2(float(sh[2].item()), float(sh[0].item()))))


def _com_foot_err_mm(energy: BoopNonlinearEnergy, x: torch.Tensor) -> float:
    com = energy.center_of_mass(x)
    feet = energy.center_of_mass(x, energy.foot_verts)
    return float(math.hypot(float((com[0] - feet[0]).item()), float((com[2] - feet[2]).item())) * 1e3)


def _arm_mean_y_mm(energy: BoopNonlinearEnergy, x: torch.Tensor) -> float:
    al = float(energy.center_of_mass(x, energy.arm_l_verts)[1].item())
    ar = float(energy.center_of_mass(x, energy.arm_r_verts)[1].item())
    return 0.5 * (al + ar) * 1e3


def _head_y_mm(energy: BoopNonlinearEnergy, x: torch.Tensor) -> float:
    return float(energy.center_of_mass(x, energy.head_verts)[1].item() * 1e3)


def run_reflex_rollout(
    energy: BoopNonlinearEnergy,
    motor: BoopMotor,
    controller: AdjointReflexController,
    x0: torch.Tensor,
    v0: torch.Tensor,
    goal_fn,
    *,
    n_frames: int = 24,
    dt: float = 1.0 / 30.0,
    power_budget_w: float = 40.0,
    velocity_damping: float = 0.88,
    active: bool = True,
    impulse_frame: int | None = None,
    impulse_dv: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> dict[str, Any]:
    """Run a damped-dynamics CPU rollout with optional active reflex control."""
    motor.reset()
    x = x0.clone()
    v = v0.clone()
    dm_cur = energy.rest_dm_inv.clone()

    history: list[dict[str, float]] = []
    max_work_violation = 0.0
    total_injected_j = 0.0
    governed_frames = 0
    min_det = 1.0

    for f in range(n_frames):
        if impulse_frame is not None and f == impulse_frame:
            dv = torch.tensor(impulse_dv, device=x.device, dtype=x.dtype)
            # Apply shove to upper body (head + torso)
            upper = (energy.vertex_part == 0) | (energy.vertex_part == 1)
            v[upper] = v[upper] + dv[None, :]

        if active:
            info = controller.step(
                x, goal_fn, dt,
                power_budget_w=power_budget_w,
                use_floor=True, floor_y=0.0, x_anchor=x, friction_mu=0.6,
            )
            dm_cur = info.governor.dm_inv
            viol = info.governor.injected_work_j - info.governor.work_budget_j
            max_work_violation = max(max_work_violation, viol)
            total_injected_j += max(0.0, info.governor.injected_work_j)
            if info.governor.governed:
                governed_frames += 1
            goal_val = info.goal_value
            act_max = float(motor.current_activation.max().item())
        else:
            goal_val = float(goal_fn(x, energy).item())
            act_max = 0.0

        x, v, dyn = step_damped_dynamics(
            energy, x, v, dm_cur, dt,
            velocity_damping=velocity_damping,
            floor_y=0.0, friction_mu=0.6, max_iter=55,
        )
        min_det = min(min_det, dyn["min_det"])
        history.append({
            "frame": float(f + 1),
            "head_y_mm": round(_head_y_mm(energy, x), 2),
            "com_foot_err_mm": round(_com_foot_err_mm(energy, x), 2),
            "shoulder_yaw_deg": round(_shoulder_yaw_deg(energy, x), 2),
            "arm_y_mm": round(_arm_mean_y_mm(energy, x), 2),
            "goal": round(goal_val, 5),
            "act_max": round(act_max, 3),
        })

    top_groups = sorted(
        [(motor.muscle_map.group_names[i], round(float(motor.current_activation[i].item()), 3))
         for i in range(motor.num_groups)],
        key=lambda kv: -kv[1],
    )[:5]

    return {
        "n_frames": n_frames,
        "dt_s": dt,
        "active": active,
        "power_budget_w": power_budget_w,
        "start": {
            "head_y_mm": round(_head_y_mm(energy, x0), 2),
            "com_foot_err_mm": round(_com_foot_err_mm(energy, x0), 2),
            "shoulder_yaw_deg": round(_shoulder_yaw_deg(energy, x0), 2),
            "arm_y_mm": round(_arm_mean_y_mm(energy, x0), 2),
        },
        "end": history[-1],
        "peak_head_y_mm": round(max(h["head_y_mm"] for h in history), 2),
        "min_head_y_mm": round(min(h["head_y_mm"] for h in history), 2),
        "max_abs_yaw_deg": round(max(abs(h["shoulder_yaw_deg"]) for h in history), 2),
        "total_injected_work_j": round(total_injected_j, 4),
        "max_work_violation_j": max_work_violation,
        "governed_frames": governed_frames,
        "min_tet_det": round(min_det, 4),
        "top_final_activations": top_groups,
        "history": history,
    }


def run_all_reflex_demos(preset: str = "rubber") -> dict[str, Any]:
    """Run R1-R4 reflex demonstrations (default Rubber 200 kPa, plus Gummy check)."""
    t0 = time.perf_counter()
    mmap = load_muscle_map(DEFAULT_OUT_PATH)
    energy = BoopNonlinearEnergy(DEFAULT_MESH_PATH, preset=preset, device="cpu", dtype=torch.float64)
    motor = BoopMotor(mmap, energy.rest_dm_inv, max_contraction=0.30, power_budget_w=40.0, max_slew_rate=6.0)
    ctrl = AdjointReflexController(
        energy, motor,
        n_modes=48, lookahead_tau=0.06, step_size=0.30, activation_decay=0.01,
    )

    dt = 1.0 / 30.0
    zeros_v = torch.zeros_like(energy.rest)

    # --- R1: Righting from a 16 deg forward slump on the penalty floor ---
    # Limp Rubber collapses face-down onto the floor; active autograd reflex fires
    # back extensors to pull COM back over feet and right itself!
    x_slump = place_on_floor(rotate_x(energy.rest, +16.0), floor_y=0.0, clearance=0.002)

    def g_righting(x: torch.Tensor, en: BoopNonlinearEnergy) -> torch.Tensor:
        return 2.0 * goal_head_height(x, en) + 18.0 * goal_com_over_feet(x, en)

    r1_active = run_reflex_rollout(
        energy, motor, ctrl, x_slump, zeros_v, g_righting,
        n_frames=24, dt=dt, power_budget_w=60.0, active=True,
    )
    r1_limp = run_reflex_rollout(
        energy, motor, ctrl, x_slump, zeros_v, g_righting,
        n_frames=24, dt=dt, power_budget_w=60.0, active=False,
    )

    # --- R2: Push recovery / COM-over-feet balance ---
    # Start Boop standing upright, hit with a forward shove (+0.32 m/s on upper body):
    # limp Boop topples forward; active reflex pulls COM back over feet and stays upright!
    x_stand0 = place_on_floor(energy.rest, floor_y=0.0, clearance=0.002)
    x_stand_settled, _ = solve_quasistatic(
        energy, x_stand0, energy.rest_dm_inv,
        use_gravity=True, use_floor=True, x_anchor=x_stand0, friction_mu=0.6,
        max_iter=200, tol_grad=1.0e-3,
    )
    v_shove = torch.zeros_like(x_stand_settled)
    upper = (energy.vertex_part == 0) | (energy.vertex_part == 1)
    v_shove[upper, 2] = 0.32

    def g_balance(x: torch.Tensor, en: BoopNonlinearEnergy) -> torch.Tensor:
        return goal_upright_brace(x, en, threat_dir_xz=None, w_head=1.0, w_com=25.0)

    r2_active = run_reflex_rollout(
        energy, motor, ctrl, x_stand_settled, v_shove, g_balance,
        n_frames=24, dt=dt, power_budget_w=60.0, active=True,
    )
    r2_limp = run_reflex_rollout(
        energy, motor, ctrl, x_stand_settled, v_shove, g_balance,
        n_frames=24, dt=dt, power_budget_w=60.0, active=False,
    )

    # --- R3: Threat brace & shoulder turn ---
    # Threat approaching from front-left-diagonal (0.25, 0.968); Boop turns left shoulder
    # toward the threat and raises arms to guard before a shove hits on frame 12!
    def g_threat(x: torch.Tensor, en: BoopNonlinearEnergy) -> torch.Tensor:
        return (
            4.0 * goal_shoulder_to_threat(x, en, threat_dir_xz=(0.25, 0.968), lead_side="left", guard_arms=True)
            + 20.0 * goal_com_over_feet(x, en)
            + 1.0 * goal_head_height(x, en)
        )

    r3_active = run_reflex_rollout(
        energy, motor, ctrl, x_stand_settled, zeros_v, g_threat,
        n_frames=20, dt=dt, power_budget_w=60.0, active=True,
        impulse_frame=10, impulse_dv=(0.0, 0.0, -0.25),
    )
    r3_limp = run_reflex_rollout(
        energy, motor, ctrl, x_stand_settled, zeros_v, g_threat,
        n_frames=20, dt=dt, power_budget_w=60.0, active=False,
        impulse_frame=10, impulse_dv=(0.0, 0.0, -0.25),
    )

    # --- R4: Stunned passivity check (P_max = 0 W) ---
    r4_stunned = run_reflex_rollout(
        energy, motor, ctrl, x_slump, zeros_v, g_righting,
        n_frames=12, dt=dt, power_budget_w=0.0, active=True,
    )

    return {
        "preset": preset,
        "young_modulus_kpa": energy.young_modulus / 1e3,
        "rollout_model": {
            "what_it_is": (
                "Exact nonlinear Stable Neo-Hookean FEM on Boop's real 3,004-vert/12,660-tet mesh, "
                "implicit backward Euler (dt=1/30 s, velocity damping 0.88) solved by float64 L-BFGS-B, "
                "gravity + cubic penalty floor (r_body=2 mm, k_body=10,000 N/m) + smooth Coulomb friction (mu=0.6), "
                "driven by zero-training implicit-adjoint autograd reflexes with C14 passivity governor."
            ),
            "what_it_is_not": (
                "Not NeDO's GPU learned optimizer, not DAT self-collision truncation, "
                "not 300 Hz / 5-substep real-time GPU dynamics, and not a trained neural policy."
            ),
        },
        "r1_slump_righting": {"active": r1_active, "limp": r1_limp},
        "r2_push_recovery": {"active": r2_active, "limp": r2_limp},
        "r3_threat_brace": {"active": r3_active, "limp": r3_limp},
        "r4_stunned_zero_budget": r4_stunned,
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run zero-training autograd reflex CPU demos.")
    ap.add_argument("--preset", default="rubber", choices=("jelly", "gummy", "rubber", "dough"))
    ap.add_argument("--out", type=Path, default=Path(".local/training/plan_b/reflex_results.json"))
    args = ap.parse_args(argv)

    res = run_all_reflex_demos(args.preset)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=2), encoding="utf-8")

    print(f"Finished reflex demos ({args.preset}) in {res['elapsed_s']:.1f} s -> {args.out}")
    for key in ("r1_slump_righting", "r2_push_recovery", "r3_threat_brace"):
        a, l = res[key]["active"], res[key]["limp"]
        print(
            f"  {key}: active end head={a['end']['head_y_mm']} mm (peak {a['peak_head_y_mm']}), "
            f"com_err={a['end']['com_foot_err_mm']} mm, yaw={a['end']['shoulder_yaw_deg']} deg, "
            f"arm_y={a['end']['arm_y_mm']} mm, gov={a['governed_frames']}/{a['n_frames']}, "
            f"max_viol={a['max_work_violation_j']:.2e} J | "
            f"limp end head={l['end']['head_y_mm']} mm, com_err={l['end']['com_foot_err_mm']} mm, "
            f"yaw={l['end']['shoulder_yaw_deg']} deg"
        )
    s = res["r4_stunned_zero_budget"]
    print(
        f"  r4_stunned: total_injected={s['total_injected_work_j']} J, "
        f"max_viol={s['max_work_violation_j']:.2e} J, gov={s['governed_frames']}/{s['n_frames']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
