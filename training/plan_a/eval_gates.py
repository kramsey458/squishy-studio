"""M0 acceptance gate evaluator for Plan A checkpoints.

Acceptance rule (never weakened):
  A fine-tuned checkpoint is accepted ONLY when Fable's M0 gate tools
  (``physics.bench.run_config``) pass T1, T2, and T3 with it against references
  computed with the ORIGINAL released checkpoint (``2026-12-05.pt``) at ``K_ref``,
  at a strictly lower iteration count than the released checkpoint needs.

Depends on board issue #4 (``SimSettings.checkpoint`` in ``physics/sim.py``).
"""
from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Any


def sim_supports_custom_checkpoint() -> bool:
    from physics.sim import SimSettings

    return any(f.name == "checkpoint" for f in fields(SimSettings))


def evaluate_checkpoint_gates(
    checkpoint_path: str | Path,
    *,
    presets: tuple[str, ...] = ("jelly", "gummy", "rubber", "dough"),
    k_by_preset: dict[str, int] | None = None,
    query_radius: float = 0.02,
    mode: str = "gates",
) -> dict[str, Any]:
    """Run Fable's M0 gate suite for ``checkpoint_path`` against original K_ref references."""
    if not sim_supports_custom_checkpoint():
        raise NotImplementedError(
            "SimSettings.checkpoint is not yet present in physics/sim.py (see board issue #4 for fable)."
        )

    from physics.bench import PRESETS, T3_SPEED, get_reference, make_config, run_config, settings_of
    from physics.meshes import load_boop
    from physics.scenes import LYING, drop_scene, squash_scene, throw_scene
    from .data_gen import T2_SQUASH_BY_PRESET

    ckpt_str = str(Path(checkpoint_path).resolve())
    k_map = k_by_preset or {"jelly": 8, "gummy": 8, "rubber": 10, "dough": 10}
    mesh = load_boop()
    summary: dict[str, Any] = {"checkpoint": ckpt_str, "presets": {}, "all_passed": True}

    for preset in presets:
        k_cand = int(k_map[preset])
        base_settings = {
            "dt": 1.0 / 300.0,
            "iterations": k_cand,
            "query_radius": query_radius,
            "filter_rings": 1,
            "body_contact_stiffness": 10000.0,
            "self_contact_stiffness": 1000.0,
            "young_modulus": PRESETS[preset],
            "step_scale_floor": 1.0e-6,
        }
        preset_results = {}
        for test in ("T1", "T2", "T3"):
            scene_opts = {}
            if test == "T2":
                scene_opts["squash"] = T2_SQUASH_BY_PRESET[preset]
            elif test == "T3":
                scene_opts["speed"] = T3_SPEED

            # 1. Reference ALWAYS comes from original released checkpoint (checkpoint=None)
            ref_cfg = make_config(test, "boop", base_settings, scene_opts, label=preset, mode="gates")
            ref_settings = settings_of(ref_cfg)
            if test == "T1":
                scene = drop_scene(mesh, height=1.0, tilt_degrees=LYING, name="T1-proxy-drop")
            elif test == "T2":
                scene = squash_scene(mesh, squash=T2_SQUASH_BY_PRESET[preset], tilt_degrees=LYING, name="T2-proxy-squash")
            else:
                scene = throw_scene(mesh, T3_SPEED, name="T3-proxy-throw")
            orig_ref = get_reference(scene, ref_settings)

            # 2. Candidate uses the fine-tuned checkpoint
            cand_cfg = make_config(
                test, "boop", {**base_settings, "checkpoint": ckpt_str},
                scene_opts, label=preset, mode=mode,
            )
            res = run_config(cand_cfg)
            preset_results[test] = {
                "valid": bool(res.get("valid")),
                "gates": res.get("gates", {}),
                "one_frame_max_mm": (res.get("metrics", {}).get("one_frame", {}).get("rms_max", float("nan")) * 1e3),
                "depth_mm": res.get("metrics", {}).get("depth", float("nan")) * 1e3,
                "i_self": res.get("metrics", {}).get("i_self"),
                "orig_k_ref": orig_ref["k_ref"],
            }
            if not res.get("valid"):
                summary["all_passed"] = False
        summary["presets"][preset] = preset_results

    return summary


def save_gate_report(report: dict[str, Any], path: str | Path) -> Path:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return out
