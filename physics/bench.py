"""The resumable settings sweep of section 11, on the passive proxies.

A *configuration* is a plain dict::

    {"test": "T1", "mesh": "placeholder:3", "settings": {"iterations": 10},
     "scene": {}, "label": "gummy"}

``run_config`` measures one configuration in three parts. The gate pass steps
the scene one substep at a time, untimed, and checks ``depth``, ``I_self`` and
the inverted tets after every substep. The timed pass then runs the scene
with the contact buffers reserved at twice the peak that the gate pass saw,
until at least 600 frames are timed, and gives ``sim_p99``. Last comes the
one-frame error against the reference, and for T1 the trajectory statistics.
``run_sweep`` runs a list of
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

from . import benchenv
from . import reference as R
from . import scenes as S
from .meshes import TetMesh, load_boop, load_tet_mesh, tet_ball
from .paths import cache_dir, repo_root, runs_dir
from .sim import FRAME_DT, SceneSpec, SimSettings, make_sim

__all__ = [
    "PRESETS", "GATES", "GRIDS", "make_config", "config_key", "settings_of", "expand_grid", "grid_configs",
    "load_mesh", "build_scene", "scene_hash", "get_reference", "run_config", "run_sweep", "sweep_status",
    "summarise", "gpu_line", "squash_recovery", "surface_contacts", "set_environment", "physics_key",
    "SPEED_TARGET", "T3_SPEED", "gate_pass", "timed_pass", "reserves_from_peaks", "grid_specs", "grid_dropped",
    "TOOL_VERSION", "STATES_MIN", "TIMED_FRAMES_MIN", "near_far_pairs",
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
    "step_scale_rule": ("median of the last 0.5 s above 2 x the median of the run, largest value of the last 0.5 s "
                        "above 10 x that median, 30 rising frames, or above 0.1 m"),
}

MODES = ("full", "gates", "timing", "physics")      # see make_config
REFERENCED = ("full", "gates")                      # the modes that measure against the reference
TIMED = ("full", "timing")                          # the modes that measure the frame time
TOOL_VERSION = "m0-5"           # m0-4 (step 2 review): the frame is chosen once a rendered frame on every path,
                                # the states hold the first contact episode, the step-scale rule has two more clauses.
                                # m0-5: the timed pass warms the GPU again after the load reading (WARM_AFTER_IDLE).
DEFAULT_STATES = 70             # per test: at least 210 states over T1, T2 and T3
STATES_MIN = 200                # section 11: at least 200 states for the one-frame error
K_REF_STATES = 16               # spread states of the K_ref search (the impact frames come on top)
K_REF_MAX = 3840
WARM_UP_FRAMES = 2
WARM_AFTER_IDLE = 60            # frames run and not timed between the load reading and the first timed frame: the
                                # GPU rests during the reading (1.1 s and more), and after the pass with the checks
                                # it then runs 1.4 x slower for its first 28 frames (measured, mode "full")
TIMED_FRAMES_MIN = 600          # timed frames per test, so p99 does not rest on one or two frames
RESERVE_FACTOR = 2.0            # section 12 item 1: reserve twice the measured peak
ENERGY_GAIN_MAX = 0.01          # T3: kinetic energy plus height energy may pass the start value by 1% (round-off)
IDLE_BEFORE_READING = 1.1       # seconds: nvidia-smi averages its load figure over about a second

# Decision of the orchestrator (docs/STATE.md, 2026-12-06): T3 launches at
# 0.85 x the speed target for every candidate, and a setting is valid only if
# its formula v_max is at least the target.
SPEED_TARGET = GATES["v_max_min"]
T3_SPEED = S.SPEED_FRACTION * SPEED_TARGET

# Settings that size buffers but do not change the physics. They are left out
# of the key of a reference, so candidates that differ only here share one.
# (The velocity that the solver's frame follows is NOT in this list: the
# reference of a candidate runs in the candidate's frame, so K_ref is verified
# with it.)
NOT_PHYSICS = ("grid_row_reserve", "graph_pair_reserve", "grid_side", "grid_sort")

# Sensors and the flag of the process that runs the sweep (set_environment).
_ENVIRONMENT = {"host": None, "flag": None}


def set_environment(*, host=None, flag=None) -> None:
    """Give ``run_config`` the host-load sensor and the BENCH_ACTIVE flag of
    this process. Without them a result still has the GPU readings."""
    _ENVIRONMENT.update(host=host, flag=flag)


def physics_key(settings: SimSettings) -> str:
    """A key of the settings that change the result of a rollout."""
    body = {k: v for k, v in settings.keyed().items() if k not in NOT_PHYSICS}
    return hashlib.sha1(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()[:12]


# --------------------------------------------------------------------------
# Configurations
# --------------------------------------------------------------------------

def make_config(test: str, mesh: str = "placeholder:3", settings: dict | None = None,
                scene: dict | None = None, label: str = "", states: int = DEFAULT_STATES,
                mode: str = "full") -> dict:
    """mode ``full``: every measurement. ``gates``: all but the frame time
    (the search on a GPU that another program loads: the frame time comes
    later from a ``timing`` run). ``physics``: no reference and no timing
    (depth, I_self, buffer peaks: a first look). ``timing``: the buffer peaks
    and the timed pass only, for a setting whose physics is already known."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    config = {"test": test.upper(), "mesh": mesh, "settings": dict(settings or {}), "scene": dict(scene or {}),
              "label": label, "states": int(states)}
    if mode != "full":
        config["mode"] = mode
    return config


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
    return SimSettings().with_(**_tupled(config.get("settings", {})))


def config_key(config: dict) -> str:
    """A stable, readable file name: test, the main settings and a hash.

    The hash covers the *full* settings, so a default written out and a
    default left out give the same key.
    """
    settings = settings_of(config)
    body = {"test": config["test"].upper(), "mesh": config["mesh"], "settings": settings.keyed(),
            "scene": config.get("scene", {}), "states": config.get("states", DEFAULT_STATES)}
    if config.get("mode", "full") != "full":
        body["mode"] = config["mode"]
    if "sim_p99_max_ms" in config:
        body["sim_p99_max_ms"] = config["sim_p99_max_ms"]
    digest = hashlib.sha1(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()[:10]
    return (f"{body['test']}-dt{round(1.0 / settings.dt)}-K{settings.iterations}"
            f"-rq{settings.query_radius * 1e3:g}-{digest}")


def setting_key(config: dict) -> str:
    """The key of the settings alone: the same for T1, T2 and T3 of one setting."""
    body = {"mesh": config["mesh"], "settings": settings_of(config).to_dict(),
            "states": config.get("states", DEFAULT_STATES)}
    return hashlib.sha1(json.dumps(_canonical(body), sort_keys=True).encode()).hexdigest()[:10]


def expand_grid(spec: dict) -> list:
    """All combinations of ``spec["axes"]`` for every test of ``spec["tests"]``.

    spec: {"tests": [...], "mesh": str, "base": {setting: value},
           "axes": {setting: [values]}, "scene": {test: {option: value}},
           "states": int, "label": str, "mode": "full" | "timing" | "physics",
           "linked": {setting: {value: {setting: value}}},
           "v_max_min": float, "sim_p99_max_ms": float}

    ``sim_p99_max_ms`` is the frame-time limit of the configurations when it
    is not the M0 limit of ``GATES`` (M1: 12 ms).

    ``linked`` adds settings that follow the value of an axis (buffer
    reserves follow the query radius). ``v_max_min`` drops a combination whose
    formula v_max is below it before it runs: it cannot be valid, and the drop
    is counted by ``grid_dropped``.
    """
    configs = []
    for settings in _grid_settings(spec):
        if "v_max_min" in spec and SimSettings().with_(**_tupled(settings)).v_max < spec["v_max_min"]:
            continue
        for test in spec["tests"]:
            configs.append(make_config(test, spec.get("mesh", "placeholder:3"), settings,
                                       spec.get("scene", {}).get(test, {}), spec.get("label", ""),
                                       spec.get("states", DEFAULT_STATES), spec.get("mode", "full")))
            if "sim_p99_max_ms" in spec:
                configs[-1]["sim_p99_max_ms"] = float(spec["sim_p99_max_ms"])
    return configs


def _tupled(settings: dict) -> dict:
    return {k: tuple(v) if isinstance(v, list) else v for k, v in settings.items()}


def _linked_value(table: dict, value):
    for key, extra in table.items():
        try:
            if abs(float(key) - float(value)) <= 1e-9 * max(1.0, abs(float(value))):
                return extra
        except (TypeError, ValueError):
            if key == value:
                return extra
    return {}


def _grid_settings(spec: dict) -> list:
    axes = spec.get("axes", {})
    names = list(axes)
    out = []
    for values in itertools.product(*(axes[name] for name in names)):
        settings = {**spec.get("base", {}), **dict(zip(names, values))}
        for name, table in spec.get("linked", {}).items():
            if name in settings:
                settings.update(_linked_value(table, settings[name]))
        out.append(settings)
    return out


def grid_dropped(spec: dict) -> int:
    """How many combinations ``v_max_min`` drops from a grid spec."""
    if "v_max_min" not in spec:
        return 0
    return sum(SimSettings().with_(**_tupled(s)).v_max < spec["v_max_min"] for s in _grid_settings(spec))


GRIDS = {
    # Two tiny configurations. For the tests of the runner itself.
    "smoke": {
        "tests": ["T0"], "mesh": "placeholder:1", "states": 4,
        "axes": {"iterations": [8, 15]},
        "scene": {"T0": {"height": 0.2, "duration": 0.5}},
    },
}


def grid_configs(name_or_path) -> list:
    """Configurations of a named grid, or of a JSON grid file (a grid spec, or
    a list of grid specs)."""
    return [c for spec in grid_specs(name_or_path) for c in expand_grid(spec)]


def grid_specs(name_or_path) -> list:
    """The grid specs of a named grid (``GRIDS`` here, then ``physics.grids``)
    or of a JSON grid file."""
    name = str(name_or_path)
    if name in GRIDS:
        data = GRIDS[name]
    else:
        from . import grids

        if name in grids.GRIDS:
            data = grids.GRIDS[name]()
        else:
            data = json.loads(Path(name_or_path).read_text(encoding="utf-8"))
    return data if isinstance(data, list) else [data]


# --------------------------------------------------------------------------
# Scenes
# --------------------------------------------------------------------------

def load_mesh(name: str) -> TetMesh:
    """``boop``, ``boop-fallback``, ``cache:<file in the cache folder meshes/>``,
    ``placeholder:<levels>`` or ``ball:<levels>``."""
    kind, _, argument = name.partition(":")
    if kind == "boop":
        return load_boop()
    if kind == "boop-fallback":
        return load_tet_mesh(repo_root() / "assets" / "boop" / "boop_fallback.npz", name="boop-fallback")
    if kind == "cache":
        return load_tet_mesh(cache_dir() / "meshes" / argument, name=Path(argument).stem)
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
                  cache: Path | None = None, log=None, k_max: int = K_REF_MAX) -> dict:
    """The reference of (scene, settings): rollout, K_ref, sampled states and
    their one-frame results. Made once, then read from the cache folder.

    K_ref (section 11): start at 60 and double until one more doubling moves a
    one-frame result by less than 0.3 mm RMS.

    1. The search runs on ``K_REF_STATES`` spread states plus the impact
       frames of the K = 60 rollout (``R.impact_frames``).
    2. The K_ref it gives is then verified on EVERY sampled state of the
       reference rollout: one frame at ``2 * K_ref`` must be within 0.3 mm of
       the reference result. If not, K_ref doubles and the reference is made
       again. ``k_ref_verified`` says how that ended. A reference that is not
       converged and verified makes its settings not valid (gate ``k_ref``).

    The sampled states are ``states`` different frames, plus the impact
    frames, plus every frame of the first contact episode
    (``R.first_contact_frames``: the wall hit of T3, the floor impact of T1,
    the touch-down of the plate in T2).
    """
    base = R.reference_settings(settings, R.K_REF_START)
    key = f"{scene.name}-{scene_hash(scene)}-{physics_key(base)}-s{states}-{R.REFERENCE_VERSION}"
    folder = (Path(cache) if cache is not None else cache_dir() / "sweeps" / "reference") / key
    info_path, rollout_path, results_path = folder / "reference.json", folder / "rollout.npz", folder / "one_frame.npz"
    if info_path.exists() and rollout_path.exists() and results_path.exists():
        info = json.loads(info_path.read_text(encoding="utf-8"))
        rollout = R.load_rollout(rollout_path)
        with np.load(results_path) as data:
            results = data["results"].copy()
        sampled = R.states_of_frames(rollout, info["sampled_frames"])
        return {**info, "rollout": rollout, "states": sampled, "results": results, "cached": True, "key": key}

    started = time.monotonic()
    say = log or (lambda _line: None)
    # 1. A first rollout at K = 60 gives states for the K_ref search.
    rollout = R.run_rollout(scene, base)
    k_ref, search = R.K_REF_START, {"k_ref": R.K_REF_START, "converged": False, "history": []}
    usable = rollout.finite and rollout.frames > 2
    if usable:
        search_states = R.sample_states(rollout, min(states, K_REF_STATES), seed=1,
                                        extra_frames=R.impact_frames(rollout, scene)
                                        + R.first_contact_frames(rollout, scene))
        search = R.find_k_ref(scene, settings, search_states, log=log, k_max=k_max)
        k_ref = search["k_ref"]
    # 2. The reference rollout at K_ref, verified at 2 * K_ref on every sampled state.
    converged, verified, checks = bool(search["converged"]), False, []
    rollout_k = R.K_REF_START
    sampled, results, impacts, episode = [], np.zeros((0, scene.mesh.num_verts, 3), np.float32), [], []
    while usable:
        reference = R.reference_settings(settings, k_ref)
        if rollout_k != k_ref:
            rollout, rollout_k = R.run_rollout(scene, reference), k_ref
        if not (rollout.finite and rollout.frames > 2):
            usable = False
            break
        impacts = R.impact_frames(rollout, scene)
        episode = R.first_contact_frames(rollout, scene)
        sampled = R.sample_states(rollout, states, seed=0, extra_frames=impacts + episode)
        results = R.one_frame_results(scene, reference, sampled)
        if 2 * k_ref > k_max:
            break
        doubled = R.one_frame_results(scene, R.reference_settings(settings, 2 * k_ref), sampled)
        change = np.array([R.rms_difference(a, b) for a, b in zip(results, doubled)])
        row = {"k": int(k_ref), "k_doubled": int(2 * k_ref), "states": int(len(change)),
               "rms_max": float(np.nanmax(change)) if np.isfinite(change).any() else float("nan"),
               "finite": bool(np.isfinite(change).all()),
               "worst_frame": int(sampled[int(np.nanargmax(change))]["frame"]) if np.isfinite(change).any() else -1}
        checks.append(row)
        say(f"K_ref check on {row['states']} states: K={k_ref} -> {2 * k_ref}: max {row['rms_max'] * 1e3:.4f} mm")
        if row["finite"] and row["rms_max"] < R.K_REF_TOLERANCE:
            verified = True
            break
        k_ref *= 2
        converged = False                                    # the search said less than the states need
    statistics = R.trajectory_statistics(rollout.positions, rollout.times) if rollout.frames > 2 else {}
    info = {"k_ref": int(k_ref), "k_ref_converged": bool(converged or verified), "k_ref_verified": bool(verified),
            "k_ref_search_converged": bool(search["converged"]), "k_ref_history": search["history"],
            "k_ref_checks": checks, "finite": bool(rollout.finite), "frames": int(rollout.frames), "seed": 0,
            "states": int(states), "sampled_frames": [int(s["frame"]) for s in sampled],
            "impact_frames": [int(f) for f in impacts], "first_contact_frames": [int(f) for f in episode],
            "settings": R.reference_settings(settings, k_ref).to_dict(), "scene": scene.name, "seconds": None,
            "statistics": statistics,
            "step_scale": R.step_scale_divergence(rollout.meta.get("step_scale", [])),
            "version": R.REFERENCE_VERSION}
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


def _idle_report() -> dict:
    """A load reading taken while this process leaves the GPU alone."""
    import torch

    torch.cuda.synchronize()
    time.sleep(IDLE_BEFORE_READING)
    return benchenv.load_report(host=_ENVIRONMENT["host"])


def _peak(track: dict, stats: dict) -> None:
    for name, value in stats.items():
        if isinstance(value, (int, float)):
            track[name] = max(track.get(name, 0), value)


def reserves_from_peaks(peaks: dict, factor: float = RESERVE_FACTOR) -> dict:
    """Buffer reserves of section 12 item 1: ``factor`` (2) times the measured
    peak of contact rows and of contact pairs. Returns the two settings."""
    rows = (int(np.ceil(factor * peaks.get("vt_max_row", 0))), int(np.ceil(factor * peaks.get("ee_max_row", 0))))
    pairs = (int(np.ceil(factor * max(peaks.get("vt_total", 0), peaks.get("graph_vt_count", 0)))),
             int(np.ceil(factor * max(peaks.get("ee_total", 0), peaks.get("graph_ee_count", 0)))))
    return {"grid_row_reserve": rows, "graph_pair_reserve": pairs}


def near_far_pairs(pairs, faces, edges, num_verts: int) -> dict:
    """Split intersecting triangle pairs by how close they are on the surface.

    ``near``: some vertex of one triangle is a surface-edge neighbour of a
    vertex of the other. The solver never tests such a pair (the static
    2-ring filter, fact 9), so DAT cannot keep it apart: it crosses only when
    the surface folds on itself. ``far``: every other pair. DAT watches those,
    so a far pair is a contact that got through.
    """
    pairs = np.asarray(pairs, dtype=np.int64).reshape(-1, 2)
    if not len(pairs):
        return {"near": 0, "far": 0}
    adjacent = np.zeros((num_verts, num_verts), dtype=bool)
    edges = np.asarray(edges, dtype=np.int64)
    adjacent[edges[:, 0], edges[:, 1]] = True
    adjacent[edges[:, 1], edges[:, 0]] = True
    faces = np.asarray(faces, dtype=np.int64)
    a, b = faces[pairs[:, 0]], faces[pairs[:, 1]]                       # (P, 3) each
    near = adjacent[a[:, :, None], b[:, None, :]].any(axis=(1, 2))
    return {"near": int(near.sum()), "far": int((~near).sum())}


def gate_pass(scene: SceneSpec, settings: SimSettings, mesh: TetMesh, *, checks: bool = True) -> dict:
    """The untimed pass that the gates read. The scene is stepped ONE SUBSTEP
    at a time and ``depth``, ``I_self`` and the inverted tets are checked after
    every substep: penetration is deepest in the substeps around an impact,
    and a check at the end of a frame sees one substep in five (or in two) and
    misses the peak. Buffer peaks, primitive extents and speed are read at the
    same moments. ``checks=False`` reads the buffer peaks only (once a frame).

    Returns ``{"rollout", "track", "buffers", "extents", "events"}``.
    """
    from tools.intersections import IntersectionCounter
    from tools.inverted_tets import InvertedTetCounter

    from .probe import SolverProbe

    owner = SolverProbe._active is None
    probe = SolverProbe().install() if owner else SolverProbe._active
    first_event = len(probe.events)
    try:
        probe.frame = 1
        sim = make_sim(scene, settings)
        intersections = IntersectionCounter(sim.surface_faces, mesh.num_verts)
        inversions = InvertedTetCounter(mesh.verts, sim.tets)
        track = {"depth": 0.0, "depth_frame": -1, "depth_substep": -1, "depth_frame_end": 0.0,
                 "i_self": 0, "i_self_substeps": 0, "i_self_frame_end": 0, "i_self_frame": -1,
                 "i_self_first_frame": -1, "i_self_last_frame": -1, "i_self_near": 0, "i_self_far": 0,
                 "i_self_far_max": 0, "inverted": 0, "inverted_substeps": 0, "inverted_first_frame": -1,
                 "speed": 0.0, "stretch": 0.0, "checks": 0, "substeps": settings.substeps()}
        surface_faces = sim.surface_faces.cpu().numpy()
        surface_edges = sim.perm[sim.model.edges].cpu().numpy()
        buffers, extents = {}, {}
        track["energy_start"] = track["energy_max"] = sim.mechanical_energy()
        last = track["substeps"] - 1

        def on_substep(sim, frame, substep):
            depth = S.collider_depth(sim.positions, scene, sim.time)
            if depth > track["depth"]:
                track["depth"], track["depth_frame"], track["depth_substep"] = depth, frame, substep
            count = int(intersections.count(sim.positions))
            if count > 0:
                track["i_self_substeps"] += 1
                track["i_self_last_frame"] = frame
                if track["i_self_first_frame"] < 0:
                    track["i_self_first_frame"] = frame
                # Which pairs cross: neighbours on the surface (a fold), or a contact that DAT let through?
                _, pairs = intersections.count(sim.positions, return_pairs=True)
                split = near_far_pairs(pairs, surface_faces, surface_edges, mesh.num_verts)
                track["i_self_far_max"] = max(track["i_self_far_max"], split["far"])
                if count > track["i_self"]:
                    track["i_self"], track["i_self_frame"] = count, frame
                    track["i_self_near"], track["i_self_far"] = split["near"], split["far"]
            inverted = int(inversions.count(sim.positions).inverted)
            track["inverted"] = max(track["inverted"], inverted)
            track["inverted_substeps"] += int(inverted > 0)
            if inverted and track["inverted_first_frame"] < 0:
                track["inverted_first_frame"] = frame
            if substep == last:                              # what a check at the end of the frame would see
                track["depth_frame_end"] = max(track["depth_frame_end"], depth)
                track["i_self_frame_end"] = max(track["i_self_frame_end"], count)
            track["checks"] += 1
            track["speed"] = max(track["speed"], sim.max_speed())
            track["energy_max"] = max(track["energy_max"], sim.mechanical_energy())
            _peak(buffers, sim.contact_stats())

        def on_frame(sim, frame):
            _peak(extents, sim.primitive_extent())
            track["stretch"] = max(track["stretch"], sim.edge_stretch())
            if not checks:
                _peak(buffers, sim.contact_stats())
                track["speed"] = max(track["speed"], sim.max_speed())
            probe.frame = frame + 1

        rollout = R.run_rollout(scene, settings, on_substep=on_substep if checks else None, on_frame=on_frame, sim=sim)
        final = inversions.count(sim.positions)
        track["inverted_at_end"], track["min_j_at_end"] = int(final.inverted), float(final.min_j)
        events = probe.events[first_event:]
        return {"rollout": rollout, "track": track, "buffers": buffers, "extents": extents,
                "events": {kind: sum(1 for e in events if e["kind"] == kind)
                           for kind in ("graph_capture", "grid_query_build", "overflow_fallback")}}
    finally:
        if owner:
            probe.uninstall()


def timed_pass(scene: SceneSpec, settings: SimSettings, *, min_frames: int = TIMED_FRAMES_MIN,
               warm_up_frames: int = WARM_UP_FRAMES) -> dict:
    """The timing of one test: the scene is run again and again until at least
    ``min_frames`` frames are timed. Nothing but ``sim.step`` is inside a
    timed frame.

    The first frame after each ``set_state`` is left out of the statistics and
    reported apart (``first_frame_ms``): a state put in from outside is not
    resident in the captured graph, so that frame runs on the host. Play has no
    such frame. Nothing else is left out. Between the load reading (the GPU
    rests for it) and the first timed frame, ``WARM_AFTER_IDLE`` frames run
    and are not timed, so that the timed frames start on a GPU at work, as
    every frame of play does. Each timed repetition holds the whole test. Every graph capture, contact-grid
    rebuild and overflow fall-back inside the timed frames is counted
    (``events``): with the buffers reserved at twice the peak there must be
    none, and one that still happens is a spike to explain, not to hide.
    """
    import torch

    from tools.frame_timer import FrameTimer

    from .probe import SolverProbe

    owner = SolverProbe._active is None
    probe = SolverProbe().install() if owner else SolverProbe._active
    first_event = len(probe.events)
    try:
        probe.frame = -1                                     # kernel load and graph capture
        sim = make_sim(scene, settings)
        substeps = settings.substeps()
        sim.step(warm_up_frames * substeps)
        per_run = int(round(scene.duration / FRAME_DT))
        repeats = max(1, int(np.ceil(min_frames / max(per_run - 1, 1))))
        timer = FrameTimer()
        first_ms, run_of_frame, frame_in_run = [], [], []
        finite = True
        capacities = sim.contact_stats()
        load_before = _idle_report()
        flag = _ENVIRONMENT["flag"]
        if flag is not None:
            flag.set(load_before["clean"])
        sim.set_state(scene.positions, scene.velocity, 0.0)
        sim.step(WARM_AFTER_IDLE * substeps)
        started = time.monotonic()
        for run in range(repeats):
            sim.set_state(scene.positions, scene.velocity, 0.0)
            for index in range(1, per_run + 1):
                first = index == 1
                probe.frame = -2 if first else len(timer) + 1    # timed frames count from 1
                torch.cuda.synchronize()
                begin = time.perf_counter()
                sim.step(substeps)
                torch.cuda.synchronize()
                elapsed = (time.perf_counter() - begin) * 1000.0
                if first:
                    first_ms.append(elapsed)
                else:
                    timer.record(elapsed)
                    run_of_frame.append(run)
                    frame_in_run.append(index)
            if not sim.is_finite():
                finite = False
                break
        probe.frame = -3
        # Read while the GPU is still warm from this process: only the host CPU counts here.
        load_after = benchenv.load_report(host=_ENVIRONMENT["host"],
                                          host_window=max(6.0, time.monotonic() - started))
        events = probe.events[first_event:]
        timed = [e for e in events if e["frame"] >= 1]
        by_frame = {}
        for event in timed:
            by_frame.setdefault(event["frame"], []).append({k: event[k] for k in ("kind", "ms")})
        summary = timer.summary()
        frames_ms = timer.frames_ms
        host_cpu = load_after["host_cpu_mean"]
        return {
            "finite": finite, "frames": int(len(frames_ms)), "runs": int(repeats), "frames_per_run": int(per_run),
            "sim_p99": summary.get("sim_p99"), "p50_ms": summary.get("p50_ms"), "p95_ms": summary.get("p95_ms"),
            "mean_ms": summary.get("mean_ms"), "max_ms": summary.get("max_ms"), "min_ms": summary.get("min_ms"),
            "hitches": summary.get("hitches"), "hitches_per_600": summary.get("hitches_per_600"),
            "first_frame_ms": [round(float(v), 3) for v in first_ms],
            "frame_ms": [round(float(v), 3) for v in frames_ms],
            "worst": [{"timed_frame": int(i) + 1, "run": int(run_of_frame[i]), "frame": int(frame_in_run[i]),
                       "ms": float(frames_ms[i]), "events": by_frame.get(int(i) + 1, [])}
                      for i in summary.get("worst_frames", [])],
            "events": {kind: sum(1 for e in timed if e["kind"] == kind)
                       for kind in ("graph_capture", "grid_query_build", "overflow_fallback", "host_detect")},
            "events_first_frames": {kind: sum(1 for e in events if e["frame"] == -2 and e["kind"] == kind)
                                    for kind in ("graph_capture", "grid_query_build", "overflow_fallback",
                                                 "host_detect")},
            "capacities": {k: capacities.get(k) for k in ("vt_row_capacity", "ee_row_capacity",
                                                          "graph_vt_capacity", "graph_ee_capacity")},
            "contact_at_end": sim.contact_stats(),
            "warm_after_idle_frames": WARM_AFTER_IDLE,
            "load_before": load_before, "load_after": load_after,
            "clean": bool(load_before["clean"] and (host_cpu is None
                                                    or host_cpu <= benchenv.CLEAN_LIMITS["host_cpu_max"])),
        }
    finally:
        if owner:
            probe.uninstall()


def run_config(config: dict, *, cache: Path | None = None, log=None) -> dict:
    """Measure one configuration. Returns a JSON-ready dict.

    ``valid`` is exactly the four conditions of section 11 on this test, plus
    "no NaN" and "no step-size divergence", which section 10 asks of every
    test (``gates``). The pass rules of the real tests that a passive proxy
    cannot stand for (T2 recovery, T3 bounce count, inverted tets, volume) are
    reported in ``test_checks`` and do not decide ``valid``.
    """
    import torch

    from tools.inverted_tets import signed_volumes

    from .probe import SolverProbe

    started = time.monotonic()
    test = config["test"].upper()
    mode = config.get("mode", "full")
    settings = settings_of(config)
    result = {"key": config_key(config), "setting_key": setting_key(config), "config": config,
              "settings": settings.to_dict(), "gpu_before": gpu_line(), "versions": _versions(),
              "limits": dict(GATES), "status": "ok", "metrics": {}, "gates": {}, "test_checks": {}, "valid": False,
              "tool_version": TOOL_VERSION}
    metrics, gates, checks = result["metrics"], result["gates"], result["test_checks"]
    result["limits"]["sim_p99_max_ms"] = float(config.get("sim_p99_max_ms", GATES["sim_p99_max_ms"]))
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
                   scene_meta={k: v for k, v in scene.meta.items() if isinstance(v, (int, float, str, list))},
                   launch_speed=float(np.linalg.norm(scene.velocity, axis=1).max()))

    reference = None
    if mode in REFERENCED:
        reference = get_reference(scene, settings, states=config.get("states", DEFAULT_STATES), cache=cache, log=log)
        metrics.update(k_ref=reference["k_ref"], k_ref_converged=reference["k_ref_converged"],
                       k_ref_verified=reference["k_ref_verified"], k_ref_checks=reference["k_ref_checks"],
                       reference_finite=reference["finite"], reference_cached=reference["cached"],
                       reference_key=reference["key"], reference_step_scale=reference["step_scale"],
                       reference_first_contact=reference.get("first_contact_frames", []),
                       reference_sampled=reference.get("sampled_frames", []))

    with SolverProbe():
        # ----- the pass the gates read: checks after every substep -----------------
        gate = gate_pass(scene, settings, mesh, checks=mode != "timing")
        rollout, track = gate["rollout"], gate["track"]
        metrics.update(
            finite=bool(rollout.finite), frames=int(rollout.frames - 1), checks_made=track["checks"],
            depth=track["depth"], depth_frame=track["depth_frame"], depth_substep=track["depth_substep"],
            depth_frame_end=track["depth_frame_end"], i_self=track["i_self"],
            i_self_substeps=track["i_self_substeps"], i_self_frame_end=track["i_self_frame_end"],
            i_self_frame=track["i_self_frame"], i_self_first_frame=track["i_self_first_frame"],
            i_self_last_frame=track["i_self_last_frame"], i_self_near=track["i_self_near"],
            i_self_far=track["i_self_far"], i_self_far_max=track["i_self_far_max"],
            inverted_max=track["inverted"], inverted_substeps=track["inverted_substeps"],
            inverted_first_frame=track["inverted_first_frame"],
            max_speed=track["speed"], edge_stretch_max=track["stretch"],
            buffers_peak=gate["buffers"], extent_peak=gate["extents"], growth_events=gate["events"],
            step_scale=R.step_scale_divergence(rollout.meta.get("step_scale", [])),
        )
        scales = rollout.meta.get("step_scale", [])
        metrics["step_scale_max"] = float(max(scales)) if scales else None
        metrics["step_scale_trace"] = [float(f"{value:.3e}") for value in scales]

        # ----- timing: buffers reserved at twice the measured peak -----------------
        timing = None
        if mode in TIMED and rollout.finite:
            reserve = reserves_from_peaks(gate["buffers"])
            given = {k: getattr(settings, k) for k in reserve if getattr(settings, k) is not None}
            timed_settings = settings.with_(**{**reserve, **given})
            timing = timed_pass(scene, timed_settings)
            metrics.update(
                sim_p99=timing["sim_p99"], frame_p50_ms=timing["p50_ms"], frame_p95_ms=timing["p95_ms"],
                frame_max_ms=timing["max_ms"], frame_mean_ms=timing["mean_ms"], hitches=timing["hitches"],
                hitches_per_600=timing["hitches_per_600"], timed_frames=timing["frames"],
                timed_events=timing["events"], first_frame_ms=timing["first_frame_ms"],
                reserves={k: list(getattr(timed_settings, k)) for k in reserve},
                reserves_given=sorted(given), timing=timing,
            )
            result["load_before"], result["load_after"] = timing["load_before"], timing["load_after"]
            result["timing_clean"] = timing["clean"]

    if not rollout.finite:
        result["status"] = "not_finite"
    else:
        metrics["inverted_at_end"] = track["inverted_at_end"]
        metrics["min_j_at_end"] = track["min_j_at_end"]
        metrics["volume_ratio"] = float(signed_volumes(rollout.positions[-1].astype(np.float64), mesh.tets).sum()
                                        / signed_volumes(mesh.verts, mesh.tets).sum())
        heights = np.ptp(rollout.positions[:, :, 1].astype(np.float64), axis=1)
        metrics["height_start"], metrics["height_end"] = float(heights[0]), float(heights[-1])
        metrics["statistics"] = R.trajectory_statistics(rollout.positions, rollout.times)
        if reference is not None:
            metrics["reference_statistics"] = reference["statistics"]
        if test == "T2":
            metrics["recovery_time"] = squash_recovery(rollout.positions, rollout.times, scene)
            hold = int(round(scene.meta["hold_end"] / FRAME_DT))
            metrics["plate_reaction_at_hold"] = S.plate_reaction(rollout.positions[hold], scene,
                                                                 float(rollout.times[hold]), settings)
        if test == "T3":
            episodes = surface_contacts(rollout.positions, rollout.times, scene)
            metrics["surface_contacts"] = episodes
            metrics["bounces"] = int(sum(episodes.values()))
            metrics["wall_bounces"] = int(sum(v for k, v in episodes.items() if k != "floor"))
            metrics["launch"] = R.launch_speed_held(rollout.positions, rollout.times, metrics["launch_speed"],
                                                    gravity=settings.gravity, damping_rate=settings.damping_rate)

    # ----- one-frame error -----------------------------------------------------
    if reference is not None and reference["states"] and reference["finite"]:
        error = R.one_frame_error(scene, settings, R.reference_settings(settings, reference["k_ref"]),
                                  reference["states"], reference_results=reference["results"])
        metrics["one_frame"] = {k: error[k] for k in ("states", "rms_max", "rms_p95", "rms_mean", "rms_pooled",
                                                      "worst_state", "finite", "passed", "passed_pooled")}
        if error["finite"]:
            metrics["one_frame"]["worst_frame"] = int(reference["states"][error["worst_state"]]["frame"])

    # ----- gates: section 11, and "no NaN, no step-size divergence" -------------
    gates["finite"] = bool(rollout.finite) and (timing is None or bool(timing["finite"]))
    gates["step_scale"] = not metrics["step_scale"]["diverged"]
    if test != "T0":                                         # T0 is informational
        gates["v_max"] = settings.v_max >= GATES["v_max_min"]
        if test == "T3":
            gates["launch_speed"] = metrics["launch_speed"] >= T3_SPEED * (1.0 - 1e-9)
            gates["speed_held"] = bool(metrics.get("launch", {}).get("held", False))
        if mode != "timing":
            gates["i_self"] = track["i_self"] == 0
            gates["depth"] = track["depth"] < GATES["depth_max"]
        if mode in REFERENCED:
            gates["k_ref"] = bool(reference["k_ref_converged"] and reference["k_ref_verified"])
            gates["one_frame"] = bool(metrics.get("one_frame", {}).get("passed", False))
            if test == "T1":                                 # statistics are those of a drop: T1 only
                compared = (R.compare_statistics(metrics["statistics"], reference["statistics"])
                            if rollout.finite else {"passed": False, "statistics": {}})
                metrics["statistics_compared"] = compared["statistics"]
                metrics["reference_settled"] = compared.get("reference_settled")
                gates["statistics"] = bool(compared["passed"])
        if mode in TIMED:
            gates["sim_p99"] = bool(timing is not None and timing["sim_p99"] is not None
                                    and timing["sim_p99"] <= result["limits"]["sim_p99_max_ms"])
        if rollout.finite and mode != "timing":
            checks["no_inverted_tets"] = track["inverted"] == 0
            checks["no_inverted_at_rest"] = track["inverted_at_end"] == 0
            checks["volume_within_5_percent"] = abs(metrics["volume_ratio"] - 1.0) <= 0.05
            if test == "T2":
                recovery = metrics["recovery_time"]
                checks["recovery"] = recovery is not None and recovery <= GATES["recovery_max"]
            if test == "T3":
                checks["bounces"] = metrics["bounces"] >= GATES["bounces_min"]
                # The throw starts at rest shape, so its kinetic energy and height hold all its energy.
                metrics["energy_gain"] = track["energy_max"] / track["energy_start"] - 1.0
                checks["no_energy_gain"] = metrics["energy_gain"] <= ENERGY_GAIN_MAX
    result["valid"] = all(gates.values())
    result["gpu_after"] = gpu_line()
    result["seconds"] = round(time.monotonic() - started, 2)

    del rollout, reference, gate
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
              log=print, name: str = "sweep", accept=None) -> dict:
    """Run every configuration that has no result file yet.

    limit: stop after this many new results (the rest waits for the next call).
    accept: optional ``callable(result) -> bool``. A result it refuses (a
    timing taken while another program loaded the GPU) is kept as
    ``<key>.rejected.json`` for the record, the configuration stays waiting,
    and the call returns so the caller can wait for a better moment.
    Returns counts: total, skipped, ran, errors, crashed, waiting, rejected.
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
    counts = {"total": len(unique), "skipped": 0, "ran": 0, "errors": 0, "crashed": 0, "waiting": 0, "rejected": 0}
    for index, (key, config) in enumerate(unique):
        if counts["rejected"]:
            counts["waiting"] += int(not (out_dir / f"{key}.json").exists())
            continue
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
        if accept is not None and result.get("status") == "ok" and not accept(result):
            _atomic_json(out_dir / f"{key}.rejected.json", result)
            if attempts:
                marker.write_text(f"{attempts}\n", encoding="utf-8", newline="\n")
            else:
                marker.unlink(missing_ok=True)
            counts["rejected"] += 1
            counts["waiting"] += 1
            reasons = "; ".join(result.get("load_before", {}).get("reasons", [])) or "not clean"
            log(f"[{index + 1}/{len(unique)}] {key}: refused ({reasons})")
            continue
        _atomic_json(result_path, result)
        marker.unlink(missing_ok=True)
        counts["ran"] += 1
        counts["errors"] += int(result.get("status") == "error")
        metrics = result.get("metrics", {})
        p99 = metrics.get("sim_p99")
        log(f"[{index + 1}/{len(unique)}] {key}: {result.get('status')} valid={result.get('valid')}"
            + (f" p99={p99:.2f} ms" if isinstance(p99, float) else "")
            + ("" if result.get("timing_clean", True) else " (timing not clean)")
            + (f" failed={[g for g, ok in result.get('gates', {}).items() if not ok]}" if result.get("gates") else ""))
    return counts


def _test_row(result: dict) -> dict:
    metrics = result.get("metrics", {})
    gates = result.get("gates", {})
    return {
        "key": result.get("key"), "status": result.get("status"), "valid": bool(result.get("valid")),
        "mode": result.get("config", {}).get("mode", "full"),
        "limits_current": result.get("status") != "ok" or result.get("limits") == GATES,
        "sim_p99": metrics.get("sim_p99"), "timing_clean": bool(result.get("timing_clean", True)),
        "failed": sorted(g for g, ok in gates.items() if not ok),
        "failed_physics": sorted(g for g, ok in gates.items() if not ok and g != "sim_p99"),
        "checks_failed": sorted(c for c, ok in result.get("test_checks", {}).items() if not ok),
        "depth": metrics.get("depth"), "i_self": metrics.get("i_self"),
        "one_frame": (metrics.get("one_frame") or {}).get("rms_max"),
        "states": (metrics.get("one_frame") or {}).get("states", 0),
        "v_max": metrics.get("v_max"), "k_ref": metrics.get("k_ref"),
        "hitches": metrics.get("hitches"), "frame_p50_ms": metrics.get("frame_p50_ms"),
        "frame_max_ms": metrics.get("frame_max_ms"), "timed_frames": metrics.get("timed_frames"),
        "timed_events": sum((metrics.get("timed_events") or {}).get(k, 0)
                            for k in ("graph_capture", "grid_query_build", "overflow_fallback")),
    }


def _read_results(out_dir: Path) -> dict:
    """{setting key: {"settings", "mesh", "tests": {test: row}}} of one folder.
    Two results for the same setting and test are an error: one of them would
    silently win (a T3 with another launch speed, for example)."""
    groups = {}
    for path in sorted(Path(out_dir).glob("*.json")):
        if path.name == "manifest.json" or path.name.endswith(".rejected.json"):
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        config = result.get("config", {})
        if not config:
            continue
        group = groups.setdefault(setting_key(config), {"settings": config.get("settings", {}),
                                                        "mesh": config.get("mesh"), "label": config.get("label", ""),
                                                        "tests": {}})
        test = config["test"].upper()
        if test in group["tests"]:
            raise ValueError(f"two results for one setting and test in {out_dir}: "
                             f"{group['tests'][test]['key']} and {result.get('key')}")
        group["tests"][test] = _test_row(result)
    return groups


def summarise(out_dir, *, timing_dir=None) -> dict:
    """Read every result of a sweep and group it by setting.

    A setting is valid when T1, T2 and T3 all ran for it and each is valid, the
    results were made with the current limits, and the one-frame gate rests on
    at least ``STATES_MIN`` states over the three tests. Its ``sim_p99`` is the
    WORST of the three tests (they are never pooled). ``ranking`` lists the
    valid settings, lowest ``sim_p99`` first (section 11). ``valid_physics``
    is the same without the frame-time gate.

    timing_dir: a second folder with ``timing`` mode results of the same
    settings (a timing taken again when no other program loaded the GPU). Its
    frame times replace those of ``out_dir``.
    """
    groups = _read_results(Path(out_dir))
    timing = _read_results(Path(timing_dir)) if timing_dir is not None else {}
    ranking = []
    for key, group in groups.items():
        gated = {t: r for t, r in group["tests"].items() if t != "T0"}
        retimed = timing.get(key, {}).get("tests", {})
        for test, row in gated.items():
            again = retimed.get(test)
            row["retimed"] = again is not None
            if again is not None and again["status"] == "ok":
                for name in ("sim_p99", "timing_clean", "hitches", "frame_p50_ms", "frame_max_ms", "timed_frames",
                             "timed_events"):
                    row[name] = again[name]
                slow = row["sim_p99"] is None or row["sim_p99"] > GATES["sim_p99_max_ms"]
                row["failed"] = sorted(set(row["failed_physics"]) | set(again["failed_physics"])
                                       | ({"sim_p99"} if slow else set()))
                row["valid"] = row["status"] == "ok" and not row["failed"]
        complete = {"T1", "T2", "T3"} <= set(gated)
        full = [r for r in gated.values() if r["mode"] in REFERENCED]
        referenced = len(full) == len(gated)                 # every test was measured against the reference
        timed = all(r["sim_p99"] is not None for r in gated.values())
        group["complete"] = complete
        group["states_total"] = int(sum(r["states"] for r in full))
        group["enough_states"] = group["states_total"] >= STATES_MIN if full else True
        current = all(r["limits_current"] for r in gated.values())
        group["valid"] = (complete and current and group["enough_states"] and referenced and timed
                          and all(r["valid"] for r in gated.values()))
        group["valid_physics"] = (complete and current and group["enough_states"] and referenced
                                  and all(r["status"] == "ok" and not r["failed_physics"] for r in gated.values()))
        p99 = [r["sim_p99"] for r in gated.values() if r["sim_p99"] is not None]
        group["sim_p99"] = max(p99) if p99 else None
        group["timing_clean"] = all(r["timing_clean"] for r in gated.values())
        group["failed"] = sorted({f"{t}:{g}" for t, r in gated.items() for g in r["failed"]}
                                 | (set() if complete else {"incomplete"})
                                 | (set() if current else {"old limits"})
                                 | (set() if group["enough_states"] else {"too few states"})
                                 | (set() if referenced else {"no reference"})
                                 | (set() if timed else {"no frame time"}))
        if group["valid"]:
            ranking.append(key)
    ranking.sort(key=lambda k: groups[k]["sim_p99"])
    return {"settings": groups, "ranking": ranking,
            "results": sum(len(g["tests"]) for g in groups.values())}
