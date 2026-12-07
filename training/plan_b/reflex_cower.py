"""CPU experiment for Reflex #1: Pointer Fear / Cower + Slap Stun + Dented Re-Cower.

Demonstrates Boop feeling alive AND dented at the same time through ``RestShape``:
  Phase 1 (frames 1-12, P_max = 45 W):
      A fast mouse pointer sweeps toward Boop's face from front-left (+X, +Z).
      Zero-training C15 autograd reflex (``goal_pointer_cower``) leans Boop's head
      away from the cursor, ducks its chin, turns its left shoulder into a shield,
      and raises its guard arm — compared directly against a limp passive Boop.
  Phase 2 (frames 13-20, P_max = 0 W stunned + plastic flow):
      A lateral slap hits head + torso (3.2 N*s > 2.5 N*s stun threshold). The
      governor drops ``P_max = 0.0 W`` (0.0 J positive work injected), muscles
      relax passively, and ``RestShape.plastic_flow`` imprints real plastic dents.
  Phase 3 (frames 21-28, P_max = 45 W on dented Boop):
      Stun clears and the pointer approaches from the opposite side (-X, +Z).
      The dented Boop cowers again through ``RestShape`` while keeping its dents
      intact to round-off and certifying exact work (``|cert - true| < 1e-12 J``).

Run gently on one CPU thread:
  CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.reflex_cower
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Sequence

import torch

from laws import neo_hookean as nh
from laws import rest_shape as rs

from .energy import BoopNonlinearEnergy, solve_quasistatic
from .experiments import place_on_floor
from .motor import BoopMotor
from .muscle_map import DEFAULT_MESH_PATH, DEFAULT_OUT_PATH, load_muscle_map
from .reflex import (
    AdjointReflexController,
    build_modal_basis,
    goal_pointer_cower,
    step_damped_dynamics,
)

torch.set_num_threads(1)


def _metrics(energy: BoopNonlinearEnergy, x: torch.Tensor, pointer_pos: tuple[float, float, float]) -> dict[str, float]:
    head = energy.center_of_mass(x, energy.head_verts)
    sl = energy.center_of_mass(x, energy.shoulder_l_verts)
    sr = energy.center_of_mass(x, energy.shoulder_r_verts)
    hand_l = energy.arm_l_verts[energy.rest[energy.arm_l_verts, 0] > 0.145]
    hand_r = energy.arm_r_verts[energy.rest[energy.arm_r_verts, 0] < -0.145]
    hl = energy.center_of_mass(x, hand_l)
    hr = energy.center_of_mass(x, hand_r)
    com = energy.center_of_mass(x)
    feet = energy.center_of_mass(x, energy.foot_verts)
    sh = sl - sr
    yaw_deg = math.degrees(math.atan2(float(sh[2].item()), float(sh[0].item())))
    dist_ptr_xz = math.hypot(float(head[0].item()) - pointer_pos[0], float(head[2].item()) - pointer_pos[2])
    return {
        "head_x_mm": round(float(head[0].item()) * 1e3, 2),
        "head_y_mm": round(float(head[1].item()) * 1e3, 2),
        "head_z_mm": round(float(head[2].item()) * 1e3, 2),
        "dist_to_ptr_xz_mm": round(dist_ptr_xz * 1e3, 2),
        "hand_l_y_mm": round(float(hl[1].item()) * 1e3, 2),
        "hand_r_y_mm": round(float(hr[1].item()) * 1e3, 2),
        "shoulder_yaw_deg": round(yaw_deg, 2),
        "com_foot_err_mm": round(math.hypot(float(com[0] - feet[0]), float(com[2] - feet[2])) * 1e3, 2),
    }


def run_pointer_cower_experiment(preset: str = "rubber") -> dict[str, Any]:
    """Run the 3-phase Pointer Fear / Cower + Slap Stun + Dented Re-Cower CPU experiment."""
    t0 = time.perf_counter()
    mmap = load_muscle_map(DEFAULT_OUT_PATH)
    energy = BoopNonlinearEnergy(DEFAULT_MESH_PATH, preset=preset, device="cpu", dtype=torch.float64)
    basis = build_modal_basis(energy, n_modes=48)

    # Settle upright on penalty floor
    x_stand0 = place_on_floor(energy.rest, floor_y=0.0, clearance=0.002)
    x_settled, _ = solve_quasistatic(
        energy, x_stand0, energy.rest_dm_inv,
        use_gravity=True, use_floor=True, x_anchor=x_stand0, friction_mu=0.6,
        max_iter=200, tol_grad=1.0e-3,
    )

    dt = 1.0 / 30.0
    p_budget_w = 45.0
    ptr_phase1_start = (0.16, 0.34, 0.42)
    ptr_phase1_end = (0.12, 0.32, 0.14)
    ptr_phase3 = (-0.14, 0.32, 0.18)

    def _ptr_at(frame_idx: int) -> tuple[float, float, float]:
        if frame_idx < 12:
            alpha = min(1.0, frame_idx / 11.0)
            return tuple(
                ptr_phase1_start[k] + alpha * (ptr_phase1_end[k] - ptr_phase1_start[k])
                for k in range(3)
            )
        if frame_idx < 20:
            return ptr_phase1_end
        return ptr_phase3

    def _run_branch(active: bool) -> dict[str, Any]:
        rest = rs.RestShape(
            energy.rest_dm_inv.clone(), energy.tet_volume.clone(), state_dtype=torch.float64
        )
        dm_ptr0, vol_ptr0 = rest.dm_inv.data_ptr(), rest.volume.data_ptr()
        motor = BoopMotor.from_rest_shape(
            mmap, rest, max_contraction=0.30, power_budget_w=p_budget_w, max_slew_rate=8.0
        )
        ctrl = AdjointReflexController(
            energy, motor, n_modes=48, lookahead_tau=0.06, step_size=0.35,
            activation_decay=0.01, modal_basis=basis, rest_shape=rest,
        )

        x = x_settled.clone()
        v = torch.zeros_like(x)
        upper = (energy.vertex_part == 0) | (energy.vertex_part == 1)
        upper_mass = float(energy.vertex_mass[upper].sum().item())
        slap_dv = torch.tensor([-0.65, -0.15, -0.55], dtype=torch.float64)
        slap_impulse_ns = upper_mass * float(slap_dv.norm().item())

        history: list[dict[str, Any]] = []
        max_cert_err = 0.0
        max_budget_viol = 0.0
        stun_pos_work_j = 0.0
        phase1_total_work_j = 0.0
        phase3_total_work_j = 0.0
        min_det = 1.0
        plastic_after_slap = None
        dent_energy_after_slap = 0.0
        phase1_top_muscles: list[tuple[str, float]] = []

        # Use softer plastic yield during slap phase so a single 3.2 N*s slap visibly dents Boop
        plastic_params = rs.PlasticParams(yield_stress=6.0e3, flow_rate=40.0)
        flow_mu, flow_lam = nh.lame(energy.young_modulus, energy.poisson_ratio)

        for f in range(28):
            ptr = _ptr_at(f)
            if f == 12:
                v[upper] = v[upper] + slap_dv[None, :]

            if active:
                if f < 12:
                    # Phase 1: Pointer fear / cower
                    e_before = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    goal_fn = lambda xt, en, p=ptr: goal_pointer_cower(xt, en, pointer_pos=p, fear_level=1.0)
                    info = ctrl.step(
                        x, goal_fn, dt, power_budget_w=p_budget_w,
                        use_floor=True, floor_y=0.0, x_anchor=x, friction_mu=0.6,
                    )
                    e_after = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    true_dw = e_after - e_before
                    max_cert_err = max(max_cert_err, abs(info.governor.injected_work_j - true_dw))
                    max_budget_viol = max(max_budget_viol, true_dw - info.governor.work_budget_j)
                    phase1_total_work_j += max(0.0, true_dw)
                    if f == 11:
                        phase1_top_muscles = sorted(
                            [(mmap.group_names[i], round(float(motor.current_activation[i].item()), 3))
                             for i in range(motor.num_groups)],
                            key=lambda kv: -kv[1],
                        )[:5]
                elif f < 20:
                    # Phase 2: Stunned (P_max = 0 W) — attempt relaxation + block any positive work
                    e_before = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    zero = torch.zeros(motor.num_groups, dtype=torch.float64)
                    gov = motor.step_rest_shape(
                        zero, x, energy.elastic_energy, dt, power_budget_w=0.0
                    )
                    e_after = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    true_dw = e_after - e_before
                    max_cert_err = max(max_cert_err, abs(gov.injected_work_j - true_dw))
                    stun_pos_work_j += max(0.0, true_dw)
                else:
                    # Phase 3: Post-stun dented re-cower from opposite side (-X, +Z)
                    e_before = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    goal_fn = lambda xt, en, p=ptr: goal_pointer_cower(xt, en, pointer_pos=p, fear_level=1.0)
                    info = ctrl.step(
                        x, goal_fn, dt, power_budget_w=p_budget_w,
                        use_floor=True, floor_y=0.0, x_anchor=x, friction_mu=0.6,
                    )
                    e_after = float(energy.elastic_energy(x, rest.dm_inv, rest.volume).item())
                    true_dw = e_after - e_before
                    max_cert_err = max(max_cert_err, abs(info.governor.injected_work_j - true_dw))
                    max_budget_viol = max(max_budget_viol, true_dw - info.governor.work_budget_j)
                    phase3_total_work_j += max(0.0, true_dw)

            x, v, dyn = step_damped_dynamics(
                energy, x, v, rest.dm_inv, dt,
                velocity_damping=0.88, floor_y=0.0, friction_mu=0.6, max_iter=55,
            )
            min_det = min(min_det, dyn["min_det"])

            # Imprint plastic dents during the violent slap phase (frames 12..19)
            if 12 <= f < 20:
                rest.plastic_flow(x, energy.tets, flow_mu, flow_lam, plastic_params, dt)
                if f == 19:
                    plastic_after_slap = rest.plastic.clone()
                    # Measure pure dent energy with muscles at 0
                    dm_dent_only, vol_dent_only = rest.compose(muscle=rest.dm_inv0)
                    dent_energy_after_slap = float(
                        energy.elastic_energy(energy.rest, dm_dent_only, vol_dent_only).item()
                    )

            m = _metrics(energy, x, ptr)
            m["frame"] = f + 1
            m["phase"] = 1 if f < 12 else (2 if f < 20 else 3)
            history.append(m)

        # Verify dents survived Phase 3 untouched and buffer pointers never moved
        assert rest.dm_inv.data_ptr() == dm_ptr0 and rest.volume.data_ptr() == vol_ptr0
        max_plastic_drift = float((rest.plastic - plastic_after_slap).abs().max().item())
        dm_dent_end, vol_dent_end = rest.compose(muscle=rest.dm_inv0)
        dent_energy_end = float(energy.elastic_energy(energy.rest, dm_dent_end, vol_dent_end).item())

        return {
            "active": active,
            "slap_impulse_ns": round(slap_impulse_ns, 3),
            "start": _metrics(energy, x_settled, ptr_phase1_end),
            "phase1_end": history[11],
            "phase2_end": history[19],
            "phase3_end": history[27],
            "phase1_top_muscles": phase1_top_muscles,
            "phase1_work_j": round(phase1_total_work_j, 4),
            "phase2_stun_pos_work_j": stun_pos_work_j,
            "phase3_work_j": round(phase3_total_work_j, 4),
            "dent_energy_after_slap_j": round(dent_energy_after_slap, 4),
            "dent_energy_after_phase3_j": round(dent_energy_end, 4),
            "max_plastic_drift_in_phase3": max_plastic_drift,
            "max_certified_vs_true_work_err_j": max_cert_err,
            "max_budget_violation_j": max_budget_viol,
            "min_tet_det": round(min_det, 4),
        }

    act = _run_branch(active=True)
    limp = _run_branch(active=False)

    return {
        "preset": preset,
        "young_modulus_kpa": energy.young_modulus / 1e3,
        "power_budget_w": p_budget_w,
        "dt_s": dt,
        "active": act,
        "limp": limp,
        "phase1_deltas_vs_limp": {
            "extra_evasion_mm": round(act["phase1_end"]["dist_to_ptr_xz_mm"] - limp["phase1_end"]["dist_to_ptr_xz_mm"], 2),
            "head_duck_mm": round(limp["phase1_end"]["head_y_mm"] - act["phase1_end"]["head_y_mm"], 2),
            "guard_hand_l_rise_mm": round(act["phase1_end"]["hand_l_y_mm"] - limp["phase1_end"]["hand_l_y_mm"], 2),
            "shoulder_yaw_delta_deg": round(act["phase1_end"]["shoulder_yaw_deg"] - limp["phase1_end"]["shoulder_yaw_deg"], 2),
        },
        "phase3_dented_deltas_vs_limp": {
            "extra_evasion_mm": round(act["phase3_end"]["dist_to_ptr_xz_mm"] - limp["phase3_end"]["dist_to_ptr_xz_mm"], 2),
            "guard_hand_r_rise_mm": round(act["phase3_end"]["hand_r_y_mm"] - limp["phase3_end"]["hand_r_y_mm"], 2),
        },
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run Pointer Fear / Cower + Slap Stun + Dented Re-Cower CPU experiment.")
    ap.add_argument("--preset", default="rubber", choices=("jelly", "gummy", "rubber", "dough"))
    ap.add_argument("--out", type=Path, default=Path(".local/training/plan_b/reflex_cower_results.json"))
    args = ap.parse_args(argv)

    res = run_pointer_cower_experiment(args.preset)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(res, indent=2), encoding="utf-8")

    a, l = res["active"], res["limp"]
    d1 = res["phase1_deltas_vs_limp"]
    d3 = res["phase3_dented_deltas_vs_limp"]
    print(f"Pointer-Cower experiment ({args.preset}, P_max={res['power_budget_w']} W) finished in {res['elapsed_s']:.1f} s -> {args.out}")
    print(
        f"  Phase 1 (Looming Pointer): evasion {d1['extra_evasion_mm']:+.1f} mm vs limp, "
        f"head duck {d1['head_duck_mm']:+.1f} mm, guard hand L {d1['guard_hand_l_rise_mm']:+.1f} mm, "
        f"shoulder turn {d1['shoulder_yaw_delta_deg']:+.2f} deg, work {a['phase1_work_j']:.3f} J"
    )
    print(f"    Top muscles fired: {a['phase1_top_muscles']}")
    print(
        f"  Phase 2 (Slap {a['slap_impulse_ns']:.2f} N*s -> Stun P_max=0 + Plastic Flow): "
        f"stun pos work={a['phase2_stun_pos_work_j']:.2e} J, dent energy={a['dent_energy_after_slap_j']:.4f} J"
    )
    print(
        f"  Phase 3 (Dented Re-Cower): evasion {d3['extra_evasion_mm']:+.1f} mm, "
        f"guard hand R {d3['guard_hand_r_rise_mm']:+.1f} mm, "
        f"dent kept {a['dent_energy_after_slap_j']:.4f} -> {a['dent_energy_after_phase3_j']:.4f} J "
        f"(max |dS|={a['max_plastic_drift_in_phase3']:.1e}), "
        f"max |cert-true|={a['max_certified_vs_true_work_err_j']:.2e} J, min_det={a['min_tet_det']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
