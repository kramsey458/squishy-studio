"""The resumable settings sweep of section 11, on the passive proxies.

A *configuration* is a plain dict::

    {"test": "T1", "mesh": "placeholder:3", "settings": {"iterations": 10},
     "scene": {}, "label": "gummy"}

``run_config`` measures one configuration: finite, ``sim_p99``, hitches,
``I_self``, ``depth``, inverted tets, the one-frame error against the
reference, and the trajectory statistics. ``run_sweep`` runs a list of
configurations and can stop at any moment:

* one result file per configuration (``<key>.json``), written atomically;
* a finished configuration is skipped on restart;
* a ``<key>.started`` marker counts the runs that died without a result (a
  crash or a restart of the PC). After ``max_attempts`` of those the
  configuration gets the status ``crashed`` and the sweep moves on.

Results are small and go under ``runs/sweeps/`` in the project. Reference
rollouts are bulk data and go in the cache folder on the WSL disk.

The reference of a configuration has the same settings with ``dt`` = 1/300 s
and ``K_ref`` iterations (section 11). Its speed bound is therefore never
below the candidate's.
"""
from __future__ import annotations

import gc
import hashlib
import itertools
import json
import os
import subprocess
import time
import traceback
from pathlib import Path

import numpy as np

from . import reference as R
from . import scenes as S
from .meshes import TetMesh, load_boop, tet_ball
from .paths import cache_dir, runs_dir
from .sim import FRAME_DT, SceneSpec, Sim, SimSettings

__all__ = [
    "PRESETS", "GATES", "GRIDS", "make_config", "config_key", "settings_of", "expand_grid", "grid_configs",
    "load_mesh", "build_scene", "scene_hash", "get_reference", "run_config", "run_sweep", "sweep_status",
    "summarise", "gpu_line", "squash_recovery", "surface_contacts",
]

# Design values of section 9 (Young's modulus, Pa). Fixed before tuning.
PRESETS = {"jelly": 25.0e3, "gummy": 80.0e3, "rubber": 200.0e3, "dough": 400.0e3}

# Limits of sections 10 and 11. Never tuned.
GATES = {
    "v_max_min": 10.0,          # m/s, by the formula
    "depth_max": 5.0e-3,        # m
    "one_frame_max": R.ONE_FRAME_LIMIT,
    "statistics_tolerance": R.STATISTICS_TOLERANCE,
    "sim_p99_max_ms": 10.0,     # the M0 limit (12 ms later)
    "recovery_max": 0.5,        # s, T2
    "bounces_min": 3,           # T3
}

DEFAULT_STATES = 70             # per test: 210 states over T1, T2 and T3
K_REF_STATES = 16
WARM_UP_FRAMES = 2


# --------------------------------------------------------------------------
# Configurations
# --------------------------------------------------------------------------

def make_config(test: str, mesh: str = "placeholder:3", settings: dict | None = None,
                scene: dict | None = None, label: str = "", states: int = DEFAULT_STATES) -> dict:
    return {"test": test.upper(), "mesh": mesh, "settings": dict(settings or {}), "scene": dict(scene or {}),
            "label": label, "states": int(states)}


def _canonical(value):
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonical(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return float(repr(float(value)))
    if isinstance(value, np.integer):
        return int(value)
    return value


def settings_of(config: dict) -> SimSettings:
    """The full settings of a configuration (overrides on the defaults)."""
    changes = {k: tuple(v) if isinstance(v, list) else v for k, v in config.get("settings", {}).items()}
    return SimSettings().with_(**changes)


def config_key(config: dict) -> str:
    """A stable, readable file name: test, the main settings and a hash.

    The hash covers the *full* settings, so a default written out and a
    default left out give the same key.
    """
    settings = settings_of(config)
    body = {"test": config["test"].upper(), "mesh": config["mesh"], "settings": settings.to_dict(),
            "scene": config.get("scene", {}), "states": config.get("states", DEFAULT_STATES)}
    digest = hashlib.sha1(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()[:10]
    return (f"{body['test']}-dt{round(1.0 / settings.dt)}-K{settings.iterations}"
            f"-rq{settings.query_radius * 1e3:g}-{digest}")


def setting_key(config: dict) -> str:
    """The key of the settings alone: the same for T1, T2 and T3 of one setting."""
    body = {"mesh": config["mesh"], "settings": settings_of(config).to_dict()}
    return hashlib.sha1(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()[:10]


def expand_grid(spec: dict) -> list:
    """All combinations of ``spec["axes"]`` for every test of ``spec["tests"]``.

    spec: {"tests": [...], "mesh": str, "base": {setting: value},
           "axes": {setting: [values]}, "scene": {test: {option: value}},
           "states": int, "label": str}
    """
    axes = spec.get("axes", {})
    names = list(axes)
    configs = []
    for values in itertools.product(*(axes[name] for name in names)):
        settings = {**spec.get("base", {}), **dict(zip(names, values))}
        for test in spec["tests"]:
            configs.append(make_config(test, spec.get("mesh", "placeholder:3"), settings,
                                       spec.get("scene", {}).get(test, {}), spec.get("label", ""),
                                       spec.get("states", DEFAULT_STATES)))
    return configs


GRIDS = {
    # Two tiny configurations. For the tests of the runner itself.
    "smoke": {
        "tests": ["T0"], "mesh": "placeholder:1", "states": 4,
        "axes": {"iterations": [8, 15]},
        "scene": {"T0": {"height": 0.2, "duration": 0.5}},
    },
    # Section 11: the coarse grid on Gummy. A draft for M0 step 2, which owns
    # the final choice of axes. 3 tests x 3 dt x 4 r_q x 4 K = 144.
    "coarse-gummy": {
        "tests": ["T1", "T2", "T3"], "mesh": "boop", "label": "gummy",
        "base": {"young_modulus": PRESETS["gummy"]},
        "axes": {"dt": [1 / 300, 1 / 180, 1 / 120], "query_radius": [0.005, 0.010, 0.015, 0.020],
                 "iterations": [5, 10, 15, 20]},
    },
}


def grid_configs(name_or_path) -> list:
    """Configurations of a named grid, or of a JSON grid file (a grid spec, or
    a list of grid specs)."""
    if str(name_or_path) in GRIDS:
        return expand_grid(GRIDS[str(name_or_path)])
    data = json.loads(Path(name_or_path).read_text(encoding="utf-8"))
    return [c for spec in (data if isinstance(data, list) else [data]) for c in expand_grid(spec)]


# --------------------------------------------------------------------------
# Scenes
# --------------------------------------------------------------------------

def load_mesh(name: str) -> TetMesh:
    """``boop``, ``placeholder:<levels>`` or ``ball:<levels>``."""
    kind, _, argument = name.partition(":")
    if kind == "boop":
        return load_boop()
    if kind == "placeholder":
        return S.placeholder_buddy(int(argument or 3))
    if kind == "ball":
        mesh = tet_ball(levels=int(argument or 3))
        return mesh.transformed(translation=(0.0, -float(mesh.verts[:, 1].min()), 0.0))
    raise ValueError(f"unknown mesh {name!r}")


def build_scene(config: dict, settings: SimSettings | None = None, mesh: TetMesh | None = None) -> SceneSpec:
    settings = settings_of(config) if settings is None else settings
    mesh = load_mesh(config["mesh"]) if mesh is None else mesh
    return S.proxy_scene(config["test"], mesh, settings, **dict(config.get("scene", {})))


def scene_hash(scene: SceneSpec) -> str:
    digest = hashlib.sha1()
    for array in (scene.mesh.verts, scene.mesh.tets, scene.positions, scene.velocity):
        digest.update(np.ascontiguousarray(array).tobytes())
    for part in scene.colliders:
        digest.update(np.ascontiguousarray(part.vertices).tobytes())
        if part.offset_at is not None:          # sample the motion
            for t in np.linspace(0.0, scene.duration, 17):
                digest.update(np.asarray(part.offset_at(float(t)), dtype=np.float64).tobytes())
    digest.update(f"{scene.name}|{scene.duration!r}".encode())
    return digest.hexdigest()[:12]


def _box_bounds(part, time):
    verts = np.asarray(part.vertices, dtype=np.float64)
    if part.offset_at is not None:
        verts = verts + np.asarray(part.offset_at(time), dtype=np.float64)
    return verts.min(0), verts.max(0)


def surface_contacts(positions, times, scene: SceneSpec, gap: float = 0.004) -> dict:
    """Contact episodes per box collider: how many separate times some vertex
    came within ``gap`` of it. A bounce off a wall is one episode."""
    episodes = {}
    for part in scene.colliders:
        touching = np.zeros(len(times), dtype=bool)
        for i, t in enumerate(times):
            lo, hi = _box_bounds(part, float(t))
            p = np.asarray(positions[i], dtype=np.float64)
            distance = np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0.0), axis=1)
            touching[i] = bool((distance < gap).any())
        episodes[part.name] = int(touching[0]) + int((touching[1:] & ~touching[:-1]).sum())
    return episodes


def squash_recovery(positions, times, scene: SceneSpec, fraction: float = 0.95):
    """Seconds after the plate is back up until the body has ``fraction`` of
    the height it had before the plate came down. None: it never did."""
    meta = scene.meta
    height = np.ptp(np.asarray(positions)[:, :, 1], axis=1)
    before = height[int(np.searchsorted(times, meta["lower_start"] - 1e-9))]
    after = np.flatnonzero((times >= meta["lift_end"] - 1e-9) & (height >= fraction * before))
    return None if not len(after) else float(times[after[0]] - meta["lift_end"])


# --------------------------------------------------------------------------
# Reference
# --------------------------------------------------------------------------

def _atomic_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=1, sort_keys=True, default=_json_default) + "\n",
                         encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return value.name
    return str(value)


def get_reference(scene: SceneSpec, settings: SimSettings, *, states: int = DEFAULT_STATES,
                  cache: Path | None = None, log=None) -> dict:
    """The reference of (scene, settings): rollout, K_ref, sampled states and
    their one-frame results. Made once, then read from the cache folder."""
    base = R.reference_settings(settings, R.K_REF_START)
    key = f"{scene.name}-{scene_hash(scene)}-{base.key()}-s{states}"
    folder = (Path(cache) if cache is not None else cache_dir() / "sweeps" / "reference") / key
    info_path, rollout_path, results_path = folder / "reference.json", folder / "rollout.npz", folder / "one_frame.npz"
    if info_path.exists() and rollout_path.exists() and results_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8"))
        rollout = R.load_rollout(rollout_path)
        with np.load(results_path) as data:
            results = data["results"].copy()
        sampled = R.sample_states(rollout, states, seed=info["seed"])
        return {**info, "rollout": rollout, "states": sampled, "results": results, "cached": True, "key": key}

    started = time.monotonic()
    # 1. A first rollout at K = 60 gives states for the K_ref search.
    rollout = R.run_rollout(scene, base)
    k_ref, search = R.K_REF_START, {"k_ref": R.K_REF_START, "converged": False, "history": []}
    if rollout.finite and rollout.frames > 2:
        search = R.find_k_ref(scene, settings, R.sample_states(rollout, min(states, K_REF_STATES), seed=1), log=log)
        k_ref = search["k_ref"]
    # 2. The reference rollout itself, at K_ref.
    reference = R.reference_settings(settings, k_ref)
    if k_ref != R.K_REF_START:
        rollout = R.run_rollout(scene, reference)
    seed = 0
    info = {"k_ref": int(k_ref), "k_ref_converged": bool(search["converged"]), "k_ref_history": search["history"],
            "finite": bool(rollout.finite), "frames": int(rollout.frames), "seed": seed, "states": int(states),
            "settings": reference.to_dict(), "scene": scene.name, "seconds": None,
            "statistics": R.trajectory_statistics(rollout.positions, rollout.times) if rollout.frames > 2 else {}}
    sampled = R.sample_states(rollout, states, seed=seed) if rollout.frames > 2 else []
    results = (R.one_frame_results(scene, reference, sampled) if sampled
               else np.zeros((0, scene.mesh.num_verts, 3), np.float32))
    info["seconds"] = round(time.monotonic() - started, 2)
    R.save_rollout(rollout, rollout_path)
    temporary = folder / "one_frame.tmp.npz"
    np.savez(temporary, results=results)
    os.replace(temporary, results_path)
    _atomic_json(info_path, info)               # written last: its presence means "complete"
    return {**info, "rollout": rollout, "states": sampled, "results": results, "cached": False, "key": key}


# --------------------------------------------------------------------------
# One configuration
# --------------------------------------------------------------------------

def gpu_line() -> str:
    """Name, memory used, memory total and load of the GPU, from nvidia-smi."""
    try:
        return subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=20, check=True,
        ).stdout.strip()
    except Exception as error:
        return f"nvidia-smi failed: {type(error).__name__}"


def _versions() -> dict:
    import platform

    import torch
    import warp

    return {"python": platform.python_version(), "torch": torch.__version__, "numpy": np.__version__,
            "warp": warp.__version__}


def run_config(config: dict, *, cache: Path | None = None, log=None, check_every: int = 1) -> dict:
    """Measure one configuration. Returns a JSON-ready dict."""
    import torch

    from tools.frame_timer import FrameTimer
    from tools.intersections import IntersectionCounter
    from tools.inverted_tets import InvertedTetCounter, signed_volumes

    started = time.monotonic()
    test = config["test"].upper()
    settings = settings_of(config)
    result = {"key": config_key(config), "setting_key": setting_key(config), "config": config,
              "settings": settings.to_dict(), "gpu_before": gpu_line(), "versions": _versions(),
              "limits": dict(GATES), "status": "ok", "metrics": {}, "gates": {}, "valid": False}
    metrics, gates = result["metrics"], result["gates"]
    metrics["v_max"] = settings.v_max
    metrics["refresh_speed"] = settings.refresh_speed
    try:
        metrics["substeps"] = settings.substeps()
    except ValueError as error:
        result.update(status="invalid", error=str(error))
        return result

    mesh = load_mesh(config["mesh"])
    scene = build_scene(config, settings, mesh)
    metrics.update(vertices=int(mesh.num_verts), tets=int(len(mesh.tets)), scene=scene.name,
                   launch_speed=float(np.linalg.norm(scene.velocity, axis=1).max()))

    reference = get_reference(scene, settings, states=config.get("states", DEFAULT_STATES), cache=cache, log=log)
    metrics.update(k_ref=reference["k_ref"], k_ref_converged=reference["k_ref_converged"],
                   reference_finite=reference["finite"], reference_cached=reference["cached"],
                   reference_key=reference["key"])

    # ----- candidate rollout, timed ------------------------------------------
    sim = Sim(scene, settings)
    sim.step(WARM_UP_FRAMES * metrics["substeps"])          # kernel load and graph capture
    sim.set_state(scene.positions, scene.velocity, 0.0)
    intersections = IntersectionCounter(sim.surface_faces, mesh.num_verts)
    inversions = InvertedTetCounter(mesh.verts, sim.tets)
    timer = FrameTimer()
    track = {"depth": 0.0, "depth_frame": -1, "i_self": 0, "i_self_frames": 0, "inverted": 0,
             "speed": 0.0, "step_scale": 0.0, "step_scale_finite": True}

    def on_frame(sim, index):
        depth = S.collider_depth(sim.positions, scene, sim.time)
        if depth > track["depth"]:
            track["depth"], track["depth_frame"] = depth, index
        track["speed"] = max(track["speed"], sim.max_speed())
        scale = sim.step_scale()
        track["step_scale_finite"] &= bool(np.isfinite(scale))
        track["step_scale"] = max(track["step_scale"], scale if np.isfinite(scale) else 0.0)
        if index % check_every == 0:
            count = int(intersections.count(sim.positions))
            track["i_self"] = max(track["i_self"], count)
            track["i_self_frames"] += int(count > 0)
            track["inverted"] = max(track["inverted"], int(inversions.count(sim.positions).inverted))

    rollout = R.run_rollout(scene, settings, timer=timer, on_frame=on_frame, sim=sim)
    timing = timer.summary()
    metrics.update(
        finite=bool(rollout.finite), frames=int(rollout.frames - 1),
        sim_p99=timing.get("sim_p99"), frame_p50_ms=timing.get("p50_ms"), frame_max_ms=timing.get("max_ms"),
        hitches=timing.get("hitches"), hitches_per_600=timing.get("hitches_per_600"),
        worst_frames=timing.get("worst_frames"), worst_ms=timing.get("worst_ms"),
        depth=track["depth"], depth_frame=track["depth_frame"],
        i_self=track["i_self"], i_self_frames=track["i_self_frames"], inverted_max=track["inverted"],
        max_speed=track["speed"], step_scale_max=track["step_scale"], contact=rollout.meta.get("contact", {}),
    )
    if not rollout.finite:
        result["status"] = "not_finite"
    else:
        final = inversions.count(sim.positions)
        metrics["inverted_at_end"] = int(final.inverted)
        metrics["min_j_at_end"] = float(final.min_j)
        metrics["volume_ratio"] = float(signed_volumes(rollout.positions[-1].astype(np.float64), mesh.tets).sum()
                                        / signed_volumes(mesh.verts, mesh.tets).sum())
        statistics = R.trajectory_statistics(rollout.positions, rollout.times)
        metrics["statistics"] = statistics
        metrics["reference_statistics"] = reference["statistics"]
        if test == "T2":
            metrics["recovery_time"] = squash_recovery(rollout.positions, rollout.times, scene)
        if test == "T3":
            episodes = surface_contacts(rollout.positions, rollout.times, scene)
            metrics["surface_contacts"] = episodes
            metrics["bounces"] = int(sum(episodes.values()))

    # ----- one-frame error -----------------------------------------------------
    if reference["states"] and reference["finite"]:
        error = R.one_frame_error(scene, settings, R.reference_settings(settings, reference["k_ref"]),
                                  reference["states"], reference_results=reference["results"])
        metrics["one_frame"] = {k: error[k] for k in ("states", "rms_max", "rms_p95", "rms_mean", "rms_pooled",
                                                      "worst_state", "finite", "passed", "passed_pooled")}

    # ----- gates ---------------------------------------------------------------
    gates["finite"] = bool(rollout.finite) and track["step_scale_finite"]
    if test != "T0":                                         # T0 is informational
        gates["v_max"] = settings.v_max >= GATES["v_max_min"]
        gates["i_self"] = track["i_self"] == 0
        gates["depth"] = track["depth"] < GATES["depth_max"]
        gates["one_frame"] = bool(metrics.get("one_frame", {}).get("passed", False))
        gates["sim_p99"] = timing.get("sim_p99") is not None and timing["sim_p99"] <= GATES["sim_p99_max_ms"]
        if rollout.finite and test == "T1":
            compared = R.compare_statistics(metrics["statistics"], reference["statistics"])
            metrics["statistics_compared"] = compared["statistics"]
            gates["statistics"] = bool(compared["passed"])
            gates["no_inverted_at_rest"] = metrics["inverted_at_end"] == 0
        if rollout.finite and test == "T2":
            recovery = metrics["recovery_time"]
            gates["recovery"] = recovery is not None and recovery <= GATES["recovery_max"]
        if rollout.finite and test == "T3":
            gates["bounces"] = metrics["bounces"] >= GATES["bounces_min"]
    result["valid"] = all(gates.values())
    result["gpu_after"] = gpu_line()
    result["seconds"] = round(time.monotonic() - started, 2)

    del sim, intersections, inversions, rollout, reference
    gc.collect()
    torch.cuda.empty_cache()
    return result


# --------------------------------------------------------------------------
# The sweep
# --------------------------------------------------------------------------

def _attempts(marker: Path) -> int:
    try:
        return int(marker.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def sweep_status(configs, out_dir) -> dict:
    """Counts of finished, started-and-died and waiting configurations."""
    out_dir = Path(out_dir)
    keys = [config_key(c) for c in configs]
    done = [k for k in keys if (out_dir / f"{k}.json").exists()]
    started = [k for k in keys if k not in done and (out_dir / f"{k}.started").exists()]
    return {"total": len(keys), "done": len(done), "interrupted": len(started),
            "waiting": len(keys) - len(done)}


def run_sweep(configs, out_dir=None, *, runner=run_config, max_attempts: int = 3, limit: int | None = None,
              log=print, name: str = "sweep") -> dict:
    """Run every configuration that has no result file yet.

    limit: stop after this many new results (the rest waits for the next call).
    Returns counts: total, skipped, ran, errors, crashed, waiting.
    """
    out_dir = Path(out_dir) if out_dir is not None else runs_dir() / "sweeps" / name
    out_dir.mkdir(parents=True, exist_ok=True)
    seen, unique = set(), []
    for config in configs:                                   # the same configuration twice runs once
        key = config_key(config)
        if key not in seen:
            seen.add(key)
            unique.append((key, config))
    _atomic_json(out_dir / "manifest.json", {"name": name, "keys": [k for k, _ in unique],
                                             "configs": {k: c for k, c in unique}})
    counts = {"total": len(unique), "skipped": 0, "ran": 0, "errors": 0, "crashed": 0, "waiting": 0}
    for index, (key, config) in enumerate(unique):
        result_path, marker = out_dir / f"{key}.json", out_dir / f"{key}.started"
        if result_path.exists():
            counts["skipped"] += 1
            continue
        if limit is not None and counts["ran"] + counts["crashed"] >= limit:
            counts["waiting"] += 1
            continue
        attempts = _attempts(marker)
        if attempts >= max_attempts:
            # It took the process down every time. Record that and move on.
            _atomic_json(result_path, {"key": key, "config": config, "status": "crashed", "valid": False,
                                       "attempts": attempts, "gates": {}, "metrics": {}})
            marker.unlink(missing_ok=True)
            counts["crashed"] += 1
            log(f"[{index + 1}/{len(unique)}] {key}: crashed {attempts} times, recorded")
            continue
        marker.write_text(f"{attempts + 1}\n", encoding="utf-8", newline="\n")
        try:
            result = runner(config)
        except KeyboardInterrupt:
            # A stop asked for by a person is not a crash of this configuration.
            if attempts:
                marker.write_text(f"{attempts}\n", encoding="utf-8", newline="\n")
            else:
                marker.unlink(missing_ok=True)
            raise
        except Exception as error:
            result = {"key": key, "config": config, "status": "error", "valid": False, "gates": {}, "metrics": {},
                      "error": f"{type(error).__name__}: {error}",
                      "traceback": traceback.format_exc().splitlines()[-12:]}
        result.setdefault("key", key)
        _atomic_json(result_path, result)
        marker.unlink(missing_ok=True)
        counts["ran"] += 1
        counts["errors"] += int(result.get("status") == "error")
        metrics = result.get("metrics", {})
        p99 = metrics.get("sim_p99")
        log(f"[{index + 1}/{len(unique)}] {key}: {result.get('status')} valid={result.get('valid')}"
            + (f" p99={p99:.2f} ms" if isinstance(p99, float) else "")
            + (f" failed={[g for g, ok in result.get('gates', {}).items() if not ok]}" if result.get("gates") else ""))
    return counts


def summarise(out_dir) -> dict:
    """Read every result of a sweep and group it by setting.

    A setting is valid when every test that ran for it (T0 apart) is valid,
    and T1, T2 and T3 all ran. ``ranking`` lists the valid settings, lowest
    worst-case ``sim_p99`` first (section 11).
    """
    out_dir = Path(out_dir)
    groups = {}
    for path in sorted(out_dir.glob("*.json")):
        if path.name == "manifest.json":
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        config = result.get("config", {})
        if not config:
            continue
        group = groups.setdefault(setting_key(config), {"settings": config.get("settings", {}),
                                                        "mesh": config.get("mesh"), "tests": {}})
        group["tests"][config["test"].upper()] = {
            "status": result.get("status"), "valid": bool(result.get("valid")),
            "sim_p99": result.get("metrics", {}).get("sim_p99"),
            "failed": sorted(g for g, ok in result.get("gates", {}).items() if not ok),
        }
    ranking = []
    for key, group in groups.items():
        gated = {t: r for t, r in group["tests"].items() if t != "T0"}
        complete = {"T1", "T2", "T3"} <= set(gated)
        group["complete"] = complete
        group["valid"] = complete and all(r["valid"] for r in gated.values())
        p99 = [r["sim_p99"] for r in gated.values() if r["sim_p99"] is not None]
        group["sim_p99"] = max(p99) if p99 else None
        if group["valid"]:
            ranking.append(key)
    ranking.sort(key=lambda k: groups[k]["sim_p99"])
    return {"settings": groups, "ranking": ranking,
            "results": sum(len(g["tests"]) for g in groups.values())}
