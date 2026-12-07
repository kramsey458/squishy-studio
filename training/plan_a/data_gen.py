"""Crash-resumable Boop K_ref state bank generator (GPU, good-neighbour aware).

Generates world-frame, original-vertex-order states across all four Boop presets
and diverse impact/drop/squash regimes, labeled with converged targets from the
original released NeDO checkpoint at K_ref (via ``physics.bench.get_reference``).
"""
from __future__ import annotations

import math
from pathlib import Path
import time
from typing import Any

import numpy as np
import torch

from ..core.config import PlanAConfig
from ..core.device import empty_cache, synchronize
from ..core.neighbor import GoodNeighborWatchdog
from .dataset import BoopStateBankWriter

# M0 measured 10-buddy-mass squash depths per preset (docs/M0_BENCHMARKS.md §2)
T2_SQUASH_BY_PRESET = {
    "jelly": 0.59,
    "gummy": 0.43,
    "rubber": 0.30,
    "dough": 0.23,
}

# Plate lower-face Y coordinate when no plate exists in a scene
NO_PLATE_Y = 1.0e6


def _plate_lower_y(scene, t: float) -> float:
    for part in scene.colliders:
        if part.name == "plate":
            verts = np.asarray(part.vertices, dtype=np.float64)
            if part.offset_at is not None:
                verts = verts + np.asarray(part.offset_at(t), dtype=np.float64)
            return float(verts[:, 1].min())
    return NO_PLATE_Y


def _build_scenario_list(mesh, preset_name: str, speed: float, *, full: bool = False) -> list[dict[str, Any]]:
    from physics.scenes import LYING, drop_scene, squash_scene, throw_scene

    squash = T2_SQUASH_BY_PRESET.get(preset_name, 0.35)
    scenarios: list[dict[str, Any]] = [
        {"key": f"{preset_name}:t3_main", "regime": "impact_wall", "collider_id": 0,
         "scene": throw_scene(mesh, speed, name=f"T3-{preset_name}-main")},
        {"key": f"{preset_name}:t1_lying", "regime": "impact_floor", "collider_id": 1,
         "scene": drop_scene(mesh, height=1.0, tilt_degrees=LYING, name=f"T1-{preset_name}-lying")},
        {"key": f"{preset_name}:t2_squash", "regime": "squash_heavy", "collider_id": 2,
         "scene": squash_scene(mesh, squash=squash, tilt_degrees=LYING, name=f"T2-{preset_name}-squash")},
    ]
    if full:
        scenarios.extend([
            {"key": f"{preset_name}:t3_corner", "regime": "impact_wall", "collider_id": 0,
             "scene": throw_scene(mesh, 0.9 * speed, direction=(-0.70, -0.25, 0.66), start=(0.45, 0.75, -0.15),
                                  spin=(0.0, 8.0, 4.0), name=f"T3-{preset_name}-corner")},
            {"key": f"{preset_name}:t3_headfirst", "regime": "impact_wall", "collider_id": 0,
             "scene": throw_scene(mesh, speed, direction=(0.15, 0.85, -0.50), start=(-0.2, 0.35, 0.2),
                                  spin=(6.0, 0.0, -5.0), name=f"T3-{preset_name}-headfirst")},
            {"key": f"{preset_name}:t1_upright", "regime": "impact_floor", "collider_id": 1,
             "scene": drop_scene(mesh, height=0.8, tilt_degrees=(0.0, 0.0, 0.0), name=f"T1-{preset_name}-upright")},
            {"key": f"{preset_name}:t1_high", "regime": "impact_floor", "collider_id": 1,
             "scene": drop_scene(mesh, height=1.3, tilt_degrees=(45.0, 0.0, 30.0), name=f"T1-{preset_name}-high")},
            {"key": f"{preset_name}:t2_deep", "regime": "squash_heavy", "collider_id": 2,
             "scene": squash_scene(mesh, squash=min(0.62, squash * 1.15), tilt_degrees=(0.0, 0.0, 0.0),
                                   name=f"T2-{preset_name}-upright")},
        ])
    return scenarios


def generate_boop_state_bank(
    cfg: PlanAConfig,
    output_dir: str | Path,
    *,
    watchdog: GoodNeighborWatchdog | None = None,
    states_per_preset: int | None = None,
    full_scenarios: bool = False,
    max_wall_seconds: float | None = None,
    log_fn=lambda msg: print(msg, flush=True),
) -> Path:
    """Generate (or resume generating) a sharded Boop K_ref state bank on CUDA."""
    if watchdog is not None:
        watchdog.assert_can_start()
        watchdog.note_pre_cuda_baseline()
    if not torch.cuda.is_available():
        raise RuntimeError("Boop data generation uses physics.sim.Sim and requires a CUDA GPU.")

    from physics.bench import T3_SPEED, get_reference
    from physics.meshes import load_boop
    from physics.sim import Sim, SimSettings

    t0 = time.monotonic()
    mesh = load_boop()
    mat_names = list(cfg.materials.keys())
    regimes = ["impact_wall", "impact_floor", "squash_heavy", "rest_flight"]
    target_per_preset = int(states_per_preset or cfg.data.states_per_preset)

    writer = BoopStateBankWriter(
        output_dir,
        num_verts=mesh.num_verts,
        materials=mat_names,
        regimes=regimes,
        shard_size=cfg.data.shard_size,
        meta={
            "experiment_name": cfg.experiment_name,
            "dt": float(cfg.mesh.get("dt", 1.0 / 300.0)),
            "query_radius": float(cfg.mesh.get("query_radius", 0.02)),
            "body_contact_stiffness": float(cfg.mesh.get("body_contact_stiffness", 10000.0)),
            "filter_rings": int(cfg.mesh.get("filter_rings", 1)),
            "step_scale_floor": float(cfg.mesh.get("step_scale_floor", 1.0e-6)),
        },
        resume=True,
    )

    class _NullCtx:
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    ctx = watchdog.flag if watchdog is not None else _NullCtx()
    device = torch.device("cuda", torch.cuda.current_device())
    calibrated = False
    budget_hit = False

    with ctx:
        for mat_idx, name in enumerate(mat_names):
            if budget_hit:
                break
            ms = cfg.materials[name]
            settings = SimSettings(
                dt=float(cfg.mesh.get("dt", 1.0 / 300.0)),
                iterations=60,
                query_radius=float(cfg.mesh.get("query_radius", 0.02)),
                filter_rings=int(cfg.mesh.get("filter_rings", 1)),
                body_contact_stiffness=float(cfg.mesh.get("body_contact_stiffness", 10000.0)),
                self_contact_stiffness=float(cfg.mesh.get("self_contact_stiffness", 1000.0)),
                young_modulus=ms.young_modulus,
                poisson_ratio=ms.poisson_ratio,
                density=ms.density,
                step_scale_floor=float(cfg.mesh.get("step_scale_floor", 1.0e-6)),
            )
            scenarios = _build_scenario_list(mesh, name, T3_SPEED, full=full_scenarios)
            per_scene = max(20, target_per_preset // len(scenarios))

            for spec in scenarios:
                if max_wall_seconds is not None and (time.monotonic() - t0) >= float(max_wall_seconds):
                    log_fn(f"[data_gen] stage time budget reached ({max_wall_seconds:.0f}s); flushing cleanly")
                    budget_hit = True
                    break
                key = spec["key"]
                if writer.is_completed(key):
                    log_fn(f"[data_gen] skip completed {key}")
                    continue

                if watchdog is not None:
                    watchdog.check_and_yield_if_needed(
                        on_before_yield=lambda: (writer.flush(), synchronize(device), empty_cache(device)),
                    )

                log_fn(f"[data_gen] running reference for {key} ({per_scene} states)...")
                scene = spec["scene"]
                ref = get_reference(scene, settings, states=per_scene, log=log_fn)
                k_ref = max(60, int(ref["k_ref"]))
                sim_ref = Sim(scene, settings.with_(iterations=k_ref))
                if watchdog is not None and not calibrated:
                    watchdog.calibrate_self_overhead()
                    calibrated = True
                inv_perm = sim_ref.inv_perm
                reg_id = regimes.index(spec["regime"])
                dt = settings.dt
                damping = math.exp(-settings.damping_rate * dt) if settings.damping_rate else 1.0

                for idx, st in enumerate(ref["states"]):
                    if max_wall_seconds is not None and (time.monotonic() - t0) >= float(max_wall_seconds):
                        log_fn(f"[data_gen] stage time budget reached mid-{key}; flushing partial progress")
                        writer.flush()
                        budget_hit = True
                        break
                    if watchdog is not None and idx % 10 == 0:
                        watchdog.check_and_yield_if_needed(
                            on_before_yield=lambda: (writer.flush(), synchronize(device), empty_cache(device)),
                        )

                    # Warm optimizer history from previous frame (matches physics/reference.py)
                    prev = st.get("previous")
                    if prev is not None:
                        sim_ref.set_state(prev["positions"], prev["velocity"], prev["time"])
                        sim_ref.step(sim_ref.settings.substeps())
                        sim_ref.set_state(st["positions"], st["velocity"], st["time"], keep_history=True)
                    else:
                        sim_ref.set_state(st["positions"], st["velocity"], st["time"])

                    # World-frame, original-vertex-order tensors
                    x0 = np.asarray(st["positions"], dtype=np.float32)
                    v0 = np.asarray(st["velocity"], dtype=np.float32)
                    x_tilde = x0 + (dt * damping) * v0
                    x_init = x_tilde.copy()
                    x_init[:, 1] -= settings.gravity * dt * dt

                    hist = sim_ref.state.history
                    if hist is not None:
                        lg = hist.last_gradient[0][inv_perm].detach().cpu().numpy().copy()
                        lu = hist.last_update[0][inv_perm].detach().cpu().numpy().copy()
                        ls = hist.log_scale[0, 0].detach().cpu().numpy().copy()
                    else:
                        lg = np.zeros_like(x0)
                        lu = np.zeros_like(x0)
                        ls = np.full((3,), math.log(1.0e-4), dtype=np.float32)

                    terms = sim_ref.step(1, energy=True)
                    if not sim_ref.is_finite():
                        continue
                    x_ref = sim_ref.positions.detach().cpu().numpy().copy()
                    e_ref = float(sum(terms.values())) if terms else 0.0
                    plate_y = _plate_lower_y(scene, float(st["time"]) + dt)

                    writer.add({
                        "x0": x0,
                        "v0": v0,
                        "x_tilde": x_tilde,
                        "x_init": x_init,
                        "last_grad": lg,
                        "last_update": lu,
                        "log_scale": ls,
                        "x_ref": x_ref,
                        "e_ref": np.array(e_ref, dtype=np.float32),
                        "plate_y": np.array(plate_y, dtype=np.float32),
                        "material_id": np.array(mat_idx, dtype=np.int32),
                        "regime_id": np.array(reg_id, dtype=np.int32),
                        "collider_id": np.array(spec["collider_id"], dtype=np.int32),
                        "time": np.array(st["time"], dtype=np.float32),
                    })

                if not budget_hit:
                    writer.mark_completed(key)
                del sim_ref
                synchronize(device)
                empty_cache(device)
                log_fn(f"[data_gen] finished {key} (total states={sum(s['count'] for s in writer._shards)})")
                if budget_hit:
                    break

    return writer.close()
