"""Crash-resumable 60 Hz Boop episode bank generator for Plan B & Senses.

Produces full-trajectory 60 Hz episodes (surface vertex positions/velocities,
anatomical part centers of mass/velocities, contact/impact indicators) across
all four Boop material presets using the existing ``physics.sim.Sim`` solver.
Stored privately under ``$SQUISHY_CACHE/datasets/<name>/`` (never tracked).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import time
from typing import Any

import numpy as np
import torch

from ..core.config import PlanAConfig
from ..core.device import empty_cache, synchronize
from ..core.neighbor import GoodNeighborWatchdog
from .data_gen import T2_SQUASH_BY_PRESET

EPISODE_SCHEMA_VERSION = 1


def _build_episode_specs(mesh, preset_name: str, speed: float, *, count_per_preset: int = 12) -> list[dict[str, Any]]:
    from physics.scenes import LYING, drop_scene, squash_scene, throw_scene

    squash = T2_SQUASH_BY_PRESET.get(preset_name, 0.35)
    rng = np.random.default_rng(abs(hash(f"boop-ep-{preset_name}")) % (2**32))
    specs: list[dict[str, Any]] = []

    for i in range(max(1, int(count_per_preset))):
        kind = i % 3
        if kind == 0:
            spd = float(speed * rng.uniform(0.55, 1.05))
            d = rng.normal(size=3)
            d[0] = abs(d[0]) + 0.4
            d /= max(float(np.linalg.norm(d)), 1e-6)
            spin = tuple(float(x) for x in rng.uniform(-10.0, 10.0, size=3))
            scene = throw_scene(
                mesh, spd, direction=tuple(float(x) for x in d),
                start=(float(rng.uniform(-0.35, 0.25)), float(rng.uniform(0.35, 0.85)), float(rng.uniform(-0.25, 0.25))),
                spin=spin, name=f"ep-{preset_name}-throw-{i:02d}",
            )
            regime = "impact_wall"
        elif kind == 1:
            height = float(rng.uniform(0.45, 1.45))
            tilt = tuple(float(x) for x in rng.uniform(-90.0, 90.0, size=3)) if i > 1 else LYING
            scene = drop_scene(mesh, height=height, tilt_degrees=tilt, name=f"ep-{preset_name}-drop-{i:02d}")
            regime = "impact_floor"
        else:
            sq = float(min(0.62, squash * rng.uniform(0.75, 1.15)))
            tilt = LYING if (i % 2 == 0) else (0.0, 0.0, 0.0)
            scene = squash_scene(mesh, squash=sq, tilt_degrees=tilt, name=f"ep-{preset_name}-squash-{i:02d}")
            regime = "squash_heavy"
        specs.append({
            "key": f"{preset_name}:ep_{i:03d}_{regime}",
            "preset": preset_name,
            "regime": regime,
            "scene": scene,
        })
    return specs


def _extract_part_indices(mesh) -> tuple[list[str], list[np.ndarray]]:
    vsets = getattr(mesh, "vertex_sets", None) or {}
    preferred = ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]
    names, arrays = [], []
    for pname in preferred:
        if pname in vsets and len(vsets[pname]) > 0:
            names.append(pname)
            arrays.append(np.asarray(vsets[pname], dtype=np.int64))
    if not names:
        names = ["body"]
        arrays = [np.arange(mesh.num_verts, dtype=np.int64)]
    return names, arrays


def _write_manifest(root: Path, manifest: dict[str, Any]) -> Path:
    path = root / "manifest.json"
    tmp = root / "manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return path


def generate_boop_episode_bank(
    cfg: PlanAConfig,
    output_dir: str | Path,
    *,
    watchdog: GoodNeighborWatchdog | None = None,
    episodes_per_preset: int = 12,
    frames_per_episode: int = 120,
    max_wall_seconds: float | None = None,
    log_fn=lambda msg: print(msg, flush=True),
) -> Path:
    """Generate (or resume) a 60 Hz Boop episode bank for Plan B & Senses on CUDA."""
    if watchdog is not None:
        watchdog.assert_can_start()
        watchdog.note_pre_cuda_baseline()
    if not torch.cuda.is_available():
        raise RuntimeError("Boop episode generation uses physics.sim.Sim and requires a CUDA GPU.")

    from physics.bench import T3_SPEED
    from physics.meshes import load_boop
    from physics.sim import Sim, SimSettings

    t0 = time.monotonic()
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    mesh = load_boop()
    surf_faces = mesh.faces()
    surf_verts = np.unique(surf_faces.reshape(-1)).astype(np.int64)
    part_names, part_indices = _extract_part_indices(mesh)

    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        completed = set(manifest.get("completed_keys", []))
        episodes_meta = list(manifest.get("episodes", []))
    else:
        completed = set()
        episodes_meta = []
        manifest = {
            "schema_version": EPISODE_SCHEMA_VERSION,
            "num_verts": int(mesh.num_verts),
            "num_surface_verts": int(len(surf_verts)),
            "part_names": part_names,
            "fps": 60,
            "completed_keys": [],
            "episodes": [],
            "total_episodes": 0,
            "total_frames": 0,
        }
        _write_manifest(root, manifest)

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
        for mat_idx, name in enumerate(cfg.materials.keys()):
            if budget_hit:
                break
            ms = cfg.materials[name]
            k_iters = 10 if ms.young_modulus <= 80000.0 else 18
            settings = SimSettings(
                dt=float(cfg.mesh.get("dt", 1.0 / 300.0)),
                iterations=k_iters,
                query_radius=float(cfg.mesh.get("query_radius", 0.02)),
                filter_rings=int(cfg.mesh.get("filter_rings", 1)),
                body_contact_stiffness=float(cfg.mesh.get("body_contact_stiffness", 10000.0)),
                self_contact_stiffness=float(cfg.mesh.get("self_contact_stiffness", 1000.0)),
                young_modulus=ms.young_modulus,
                poisson_ratio=ms.poisson_ratio,
                density=ms.density,
                step_scale_floor=float(cfg.mesh.get("step_scale_floor", 1.0e-6)),
            )
            substeps_per_frame = settings.substeps()
            specs = _build_episode_specs(mesh, name, T3_SPEED, count_per_preset=episodes_per_preset)

            for spec in specs:
                if max_wall_seconds is not None and (time.monotonic() - t0) >= float(max_wall_seconds):
                    log_fn(f"[episode_gen] stage time budget reached ({max_wall_seconds:.0f}s); stopping cleanly")
                    budget_hit = True
                    break
                key = spec["key"]
                if key in completed:
                    log_fn(f"[episode_gen] skip completed {key}")
                    continue

                if watchdog is not None:
                    watchdog.check_and_yield_if_needed(
                        on_before_yield=lambda: (synchronize(device), empty_cache(device)),
                    )

                sim = Sim(spec["scene"], settings)
                if watchdog is not None and not calibrated:
                    watchdog.calibrate_self_overhead()
                    calibrated = True

                n_frames = min(int(frames_per_episode), max(1, int(math.ceil(spec["scene"].duration * 60.0))))
                surf_pos = np.zeros((n_frames, len(surf_verts), 3), dtype=np.float32)
                surf_vel = np.zeros((n_frames, len(surf_verts), 3), dtype=np.float16)
                part_com = np.zeros((n_frames, len(part_indices), 3), dtype=np.float32)
                part_vel = np.zeros((n_frames, len(part_indices), 3), dtype=np.float32)
                floor_contact_frac = np.zeros((n_frames,), dtype=np.float32)
                max_speed = np.zeros((n_frames,), dtype=np.float32)
                times = np.zeros((n_frames,), dtype=np.float32)

                valid_frames = 0
                for f in range(n_frames):
                    if watchdog is not None and f % 20 == 0:
                        watchdog.check_and_yield_if_needed(
                            on_before_yield=lambda: (synchronize(device), empty_cache(device)),
                        )
                    sim.step(substeps_per_frame)
                    if not sim.is_finite():
                        break
                    pos = sim.positions.detach().cpu().numpy()
                    vel = sim.velocity.detach().cpu().numpy()
                    surf_pos[f] = pos[surf_verts]
                    surf_vel[f] = vel[surf_verts].astype(np.float16)
                    for p_i, idxs in enumerate(part_indices):
                        part_com[f, p_i] = pos[idxs].mean(axis=0)
                        part_vel[f, p_i] = vel[idxs].mean(axis=0)
                    floor_contact_frac[f] = float((pos[:, 1] <= 0.004).mean())
                    max_speed[f] = float(np.linalg.norm(vel, axis=-1).max())
                    times[f] = float((f + 1) / 60.0)
                    valid_frames = f + 1

                del sim
                synchronize(device)
                empty_cache(device)

                if valid_frames == 0:
                    continue

                ep_file = f"ep_{len(episodes_meta):04d}.npz"
                tmp_path = root / f"{ep_file}.tmp.npz"
                final_path = root / ep_file
                np.savez_compressed(
                    tmp_path,
                    surf_pos=surf_pos[:valid_frames],
                    surf_vel=surf_vel[:valid_frames],
                    part_com=part_com[:valid_frames],
                    part_vel=part_vel[:valid_frames],
                    floor_contact_frac=floor_contact_frac[:valid_frames],
                    max_speed=max_speed[:valid_frames],
                    time=times[:valid_frames],
                    material_id=np.array(mat_idx, dtype=np.int32),
                )
                os.replace(tmp_path, final_path)

                completed.add(key)
                episodes_meta.append({
                    "file": ep_file,
                    "key": key,
                    "preset": name,
                    "regime": spec["regime"],
                    "frames": int(valid_frames),
                })
                manifest["completed_keys"] = sorted(completed)
                manifest["episodes"] = episodes_meta
                manifest["total_episodes"] = len(episodes_meta)
                manifest["total_frames"] = int(sum(e["frames"] for e in episodes_meta))
                _write_manifest(root, manifest)
                log_fn(f"[episode_gen] saved {key} ({valid_frames} frames; total_ep={len(episodes_meta)})")

    return manifest_path
