"""The golden rollout: the released squishy-ball example (fact 17).

Three ways to run it, all at the released settings (100 kPa, nu 0.4,
dt 1/300 s, 15 iterations, DAT on, r_q 5 mm, predictor gravity on,
CUDA graph on):

* ``run_released_example``: the unmodified ``infer.py`` of the vendored
  release on the authors' ball mesh. This is the reference reproduction.
* ``run_scene`` on ``squishy_ball_scene("released")``: the same scene through
  this project's ``Sim`` wrapper. It must agree with the first.
* ``run_scene`` on ``squishy_ball_scene("procedural")``: a ball this project
  builds itself, so the check also runs where the authors' data is absent.

Bulk output goes to the cache folder. Only small metrics go in the repo
(``tests/physics/golden/``).
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import shutil

import numpy as np

from . import paths
from .meshes import TetMesh, load_tet_mesh, tet_ball
from .sim import ColliderPart, SceneSpec, Sim, SimSettings, box_part

__all__ = [
    "SQUISHY_BALL", "SQUISHY_BALL_SETTINGS", "released_ball_path", "squishy_ball_scene",
    "run_released_example", "run_scene", "trajectory_metrics", "compare_metrics",
    "golden_dir", "load_golden", "TOLERANCES",
]

# examples/configs/squishy-ball.yaml, scene section.
SQUISHY_BALL = {
    "diameter": 0.3,
    "drop_height": 0.5,
    "tilt_degrees": (20.0, 0.0, 35.0),
    "ground_side": 3.0,
    "ground_thickness": 0.5,
    "duration": 4.0,
    "save_stride": 10,
}

# examples/configs/squishy-ball.yaml over config.yaml. These are the defaults
# of SimSettings. They are spelled out so a change of a default cannot move
# the golden scene.
SQUISHY_BALL_SETTINGS = SimSettings(
    dt=1.0 / 300.0, iterations=15, dat=True, query_radius=0.005, dat_gamma=0.85,
    rest_exclusion_radius=0.0025, filter_rings=2, predictor_gravity=True, cuda_graph=True,
    reuse_contacts=True, gravity=9.81, damping_rate=0.0, body_contact_radius=0.002,
    body_contact_stiffness=1000.0, self_contact_radius=0.002, self_contact_stiffness=1000.0,
    friction_eps=0.01, young_modulus=100000.0, poisson_ratio=0.4, density=1000.0, friction=0.6,
    lame_shift=True, step_scale_floor=None, comoving=False,
)

# Allowed difference between a new run and the stored golden metrics.
# Free fall is deterministic. After the impact, GPU scatter order makes runs
# differ a little, so those limits are wider (measured spread is in the
# golden file under "spread").
TOLERANCES = {
    "freefall_rms_error": 2.0e-4,      # metres, absolute limit (not a difference)
    "first_contact_time": 0.034,       # one saved frame
    "min_centroid_y": 0.003,
    "rebound_apex_y": 0.006,
    "final_centroid_y": 0.002,
    "final_height": 0.004,
    "lowest_point": 0.003,
}


def released_ball_path() -> Path:
    return paths.examples_dir() / "squishy-ball" / "ball_e10.npz"


def _rotation(axis: int, degrees: float) -> np.ndarray:
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)
    i, j = [(1, 2), (2, 0), (0, 1)][axis]
    matrix = np.eye(3)
    matrix[i, i], matrix[i, j], matrix[j, i], matrix[j, j] = c, -s, s, c
    return matrix


def _ground(side: float, thickness: float) -> ColliderPart:
    # As the release: a box whose top face is the plane y = 0.
    return box_part((0.0, -thickness / 2.0, 0.0), (side, thickness, side), name="ground")


def squishy_ball_scene(source: str = "procedural", *, levels: int = 3) -> SceneSpec:
    """The squishy-ball drop. ``source``: "released" (authors' mesh, needs the
    example data) or "procedural" (a ball of this project, ``levels`` refinements)."""
    cfg = SQUISHY_BALL
    if source == "released":
        mesh = load_tet_mesh(released_ball_path(), name="released-ball", check=False)
        verts = mesh.verts
    elif source == "procedural":
        mesh = tet_ball(radius=cfg["diameter"] / 2.0, levels=levels, name="procedural-ball")
        verts = mesh.verts
    else:
        raise ValueError(f"unknown source {source!r}")

    # Same placement as examples/scenes.py::_squishy_ball_scene.
    center = (verts.min(0) + verts.max(0)) / 2.0
    verts = (verts - center) * (cfg["diameter"] / np.ptp(verts, axis=0).max())
    for axis, degrees in enumerate(cfg["tilt_degrees"]):
        verts = verts @ _rotation(axis, degrees).T
    verts = verts.copy()
    verts[:, 1] += cfg["drop_height"] - verts[:, 1].min()

    placed = TetMesh(verts, mesh.tets, mesh.name, meta=dict(mesh.meta))
    return SceneSpec(
        name=f"squishy-ball-{source}",
        mesh=placed,
        positions=verts.copy(),
        velocity=np.zeros_like(verts),
        colliders=[_ground(cfg["ground_side"], cfg["ground_thickness"])],
        duration=cfg["duration"],
        meta={"source": source, "levels": levels if source == "procedural" else None},
    )


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------

def run_released_example(out_dir=None, *, overwrite=True) -> dict:
    """Run the vendored ``infer.py`` on ``examples/configs/squishy-ball.yaml``.

    ``infer.py`` finds the data relative to the config file, so the two
    config files are copied, unchanged, to a staging folder in the cache
    beside a link to the example data. Returns positions, times and the
    result record.
    """
    import infer  # the vendored entry point (third_party/nedo is on sys.path)

    nedo = paths.nedo_root()
    data = paths.examples_dir()
    if not released_ball_path().exists():
        raise FileNotFoundError("the authors' example data is not in the cache folder")
    stage = paths.cache_dir() / "golden" / "ws"
    config_dir = stage / "nedo" / "examples" / "configs"
    config_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(nedo / "config.yaml", stage / "nedo" / "config.yaml")
    shutil.copyfile(nedo / "examples" / "configs" / "squishy-ball.yaml", config_dir / "squishy-ball.yaml")
    link = stage / "nedo-examples"
    if not link.exists():
        link.symlink_to(data, target_is_directory=True)

    out = Path(out_dir) if out_dir is not None else paths.cache_dir() / "golden" / "released-infer"
    if out.exists():
        if not overwrite:
            raise FileExistsError(str(out))
        shutil.rmtree(out)
    infer.run_rollout(config_dir / "squishy-ball.yaml", paths.checkpoint_path(), out)
    with np.load(out / "rollout.npz") as data_file:
        positions = data_file["positions"].astype(np.float32)
        times = data_file["times"].astype(np.float64)
    result = json.loads((out / "result.json").read_text())
    return {"positions": positions, "times": times, "result": result, "out": out}


def run_scene(scene: SceneSpec, settings: SimSettings | None = None, *, save_stride=None, out=None) -> dict:
    """Run a scene through ``Sim`` for its duration. Returns positions per saved
    frame (original vertex order), times, and the ``Sim`` (for more checks)."""
    import torch

    settings = settings or SQUISHY_BALL_SETTINGS
    stride = SQUISHY_BALL["save_stride"] if save_stride is None else int(save_stride)
    sim = Sim(scene, settings)
    steps = int(math.floor(scene.duration / settings.dt + 1e-7))
    frames = [sim.positions.clone()]
    saved = [0]
    done = 0
    while done < steps:
        count = min(stride, steps - done)
        sim.step(count)
        done += count
        frames.append(sim.positions.clone())
        saved.append(done)
    torch.cuda.synchronize()
    positions = torch.stack(frames).cpu().numpy()
    times = np.array(saved) * settings.dt
    if out is not None:
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        np.savez(out, positions=positions, times=times, faces=sim.surface_faces.cpu().numpy(),
                 tets=sim.tets.cpu().numpy(), settings_json=json.dumps(settings.to_dict()))
    return {"positions": positions, "times": times, "sim": sim}


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def trajectory_metrics(positions, times, *, gravity=9.81, dt=1.0 / 300.0, contact_gap=0.004) -> dict:
    """Small, robust numbers that describe a drop-and-settle rollout."""
    positions = np.asarray(positions, dtype=np.float64)
    times = np.asarray(times, dtype=np.float64)
    if not np.isfinite(positions).all():
        return {"finite": False}
    centroid_y = positions[:, :, 1].mean(1)
    low = positions[:, :, 1].min(1)
    high = positions[:, :, 1].max(1)

    touching = np.flatnonzero(low < contact_gap)
    contact = int(touching[0]) if len(touching) else len(times) - 1
    # Free fall before the first contact. The solver is implicit Euler: after
    # n steps of dt the drop is g * dt^2 * n * (n + 1) / 2 = g * t * (t + dt) / 2.
    free = slice(0, max(contact, 1))
    analytic = centroid_y[0] - 0.5 * gravity * times[free] * (times[free] + dt)
    step = (times[1] - times[0]) if len(times) > 1 else 0.0
    freefall_rms = float(np.sqrt(np.mean((centroid_y[free] - analytic) ** 2)))

    squash = int(np.argmin(centroid_y))
    apex = squash + int(np.argmax(centroid_y[squash:]))
    tail = times >= times[-1] - 0.5
    drift = np.linalg.norm(positions[-1, :, [0, 2]].mean(1) - positions[0, :, [0, 2]].mean(1))
    return {
        "finite": True,
        "frames": int(len(times)),
        "verts": int(positions.shape[1]),
        "saved_dt": float(step),
        "start_centroid_y": float(centroid_y[0]),
        "freefall_rms_error": freefall_rms,
        "first_contact_time": float(times[contact]),
        "min_centroid_y": float(centroid_y[squash]),
        "min_centroid_time": float(times[squash]),
        "rebound_apex_y": float(centroid_y[apex]),
        "rebound_apex_time": float(times[apex]),
        "final_centroid_y": float(centroid_y[tail].mean()),
        "final_height": float((high[tail] - low[tail]).mean()),
        "final_wobble": float(centroid_y[tail].std()),
        "lowest_point": float(low.min()),
        "lateral_drift": float(drift),
        "centroid_y_curve": [round(float(v), 5) for v in centroid_y],
    }


def compare_metrics(new: dict, golden: dict, tolerances=None) -> list:
    """Return a list of failures (empty when ``new`` matches ``golden``)."""
    tolerances = TOLERANCES if tolerances is None else tolerances
    failures = []
    if not new.get("finite", False):
        return ["rollout is not finite"]
    for key in ("frames", "verts"):
        if new[key] != golden[key]:
            failures.append(f"{key}: {new[key]} != {golden[key]}")
    for key, limit in tolerances.items():
        if key == "freefall_rms_error":
            if new[key] > limit:
                failures.append(f"{key}: {new[key]:.3e} > {limit:.1e}")
            continue
        delta = abs(new[key] - golden[key])
        if delta > limit:
            failures.append(f"{key}: {new[key]:.5f} vs golden {golden[key]:.5f} (|d|={delta:.5f} > {limit})")
    return failures


def golden_dir() -> Path:
    return paths.repo_root() / "tests" / "physics" / "golden"


def load_golden(name: str) -> dict:
    return json.loads((golden_dir() / f"{name}.json").read_text(encoding="utf-8"))


def file_sha256(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
