"""Tool 4: the reference rollout and the convergence gate (section 11).

Reference: a rollout at ``dt`` = 1/300 s and ``K_ref`` iterations. ``K_ref``
starts at 60 and doubles until one more doubling changes a one-frame result by
less than 0.3 mm RMS (``find_k_ref``).

Convergence gate, part 1, the one-frame error: take states along reference
rollouts. From each state advance one 1/60 s frame with the candidate settings
and with the reference settings. The RMS vertex difference must be at most
3 mm (``one_frame_error``). Two free rollouts of a contact scene diverge
whatever the solver quality, so trajectories are never compared point by
point.

Convergence gate, part 2, trajectory statistics: first bounce height, time for
the wobble to decay to 10%, and resting height, each within 20% of the
reference (``trajectory_statistics``, ``compare_statistics``).

Optimizer history. The solver carries a step scale and the last gradient and
update from one substep to the next. A state taken from a rollout has none.
``warm_frames`` (default 1) first runs that many frames from the state, keeps
the history, restores the state and only then measures. That is how the game
runs (always warm). ``warm_frames=0`` measures a cold start.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

from .sim import FRAME_DT, SceneSpec, Sim, SimSettings

__all__ = [
    "REFERENCE_DT", "K_REF_START", "K_REF_TOLERANCE", "ONE_FRAME_LIMIT", "STATISTICS_TOLERANCE",
    "Rollout", "run_rollout", "save_rollout", "load_rollout", "sample_states", "rms_difference",
    "one_frame_results", "find_k_ref", "one_frame_error", "reference_settings",
    "trajectory_statistics", "compare_statistics",
]

REFERENCE_DT = 1.0 / 300.0
K_REF_START = 60
K_REF_TOLERANCE = 0.3e-3      # metres RMS between K and 2K
ONE_FRAME_LIMIT = 3.0e-3      # metres RMS, candidate against reference
STATISTICS_TOLERANCE = 0.20


@dataclass
class Rollout:
    scene: str
    settings: dict
    times: np.ndarray                 # (F,) seconds, frame 0 is the start state
    positions: np.ndarray             # (F, N, 3) float32, original vertex order
    velocity: np.ndarray              # (F, N, 3) float32
    frame_dt: float = FRAME_DT
    finite: bool = True
    meta: dict = field(default_factory=dict)

    @property
    def frames(self) -> int:
        return len(self.times)


def reference_settings(base: SimSettings, iterations: int) -> SimSettings:
    """The reference version of ``base``: same physics, dt 1/300 s, K_ref iterations."""
    return base.with_(dt=REFERENCE_DT, iterations=int(iterations))


def run_rollout(scene: SceneSpec, settings: SimSettings, *, frames=None, frame_dt=FRAME_DT,
                timer=None, on_frame=None, sim=None) -> Rollout:
    """Simulate ``scene`` and record every frame.

    timer: an optional ``tools.frame_timer.FrameTimer``. Each frame is timed.
    on_frame: optional ``callable(sim, frame_index)`` after each frame (checks).
    Stops early when the state is no longer finite.
    """
    import torch

    sim = Sim(scene, settings) if sim is None else sim
    count = int(round(scene.duration / frame_dt)) if frames is None else int(frames)
    substeps = settings.substeps(frame_dt)
    positions = [sim.positions.clone()]
    velocity = [sim.velocity.clone()]
    finite = True
    for index in range(1, count + 1):
        if timer is not None:
            with timer.frame():
                sim.step(substeps)
        else:
            sim.step(substeps)
        positions.append(sim.positions.clone())
        velocity.append(sim.velocity.clone())
        if not sim.is_finite():
            finite = False
            break
        if on_frame is not None:
            on_frame(sim, index)
    torch.cuda.synchronize()
    return Rollout(
        scene=scene.name,
        settings=settings.to_dict(),
        times=np.arange(len(positions)) * frame_dt,
        positions=torch.stack(positions).cpu().numpy(),
        velocity=torch.stack(velocity).cpu().numpy(),
        frame_dt=frame_dt,
        finite=finite,
        meta={"contact": sim.contact_stats()},
    )


def save_rollout(rollout: Rollout, path) -> Path:
    """Write a rollout to the cache folder (bulk data: never in the repo)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.npz")
    np.savez(temporary, times=rollout.times, positions=rollout.positions, velocity=rollout.velocity,
             header=json.dumps({"scene": rollout.scene, "settings": rollout.settings,
                                "frame_dt": rollout.frame_dt, "finite": rollout.finite,
                                "meta": rollout.meta}))
    temporary.replace(path)
    return path


def load_rollout(path) -> Rollout:
    with np.load(Path(path)) as data:
        header = json.loads(str(data["header"]))
        return Rollout(header["scene"], header["settings"], data["times"].copy(), data["positions"].copy(),
                       data["velocity"].copy(), header["frame_dt"], header["finite"], header.get("meta", {}))


def sample_states(rollout: Rollout, count: int, *, seed: int = 0, first_frame: int = 0) -> list:
    """Pick ``count`` states (positions, velocity, time) from a rollout.

    Frames are spread evenly over the rollout with a seeded jitter, so impacts
    and rests are both sampled. The last frame is left out: nothing follows it.
    """
    last = rollout.frames - 1
    available = np.arange(first_frame, last)
    if not len(available):
        raise ValueError("rollout too short to sample")
    if count >= len(available):
        chosen = available
    else:
        rng = np.random.default_rng(seed)
        edges = np.linspace(first_frame, last, count + 1)
        chosen = np.unique(np.clip(np.floor(edges[:-1] + rng.random(count) * np.diff(edges)).astype(int),
                                   first_frame, last - 1))
    return [{"positions": rollout.positions[i], "velocity": rollout.velocity[i],
             "time": float(rollout.times[i]), "frame": int(i), "scene": rollout.scene} for i in chosen]


def rms_difference(a, b) -> float:
    """RMS over vertices of the distance between two (N, 3) position arrays."""
    delta = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    return float(np.sqrt((delta**2).sum(-1).mean()))


def _advance_one_frame(sim: Sim, state: dict, warm_frames: int, frame_dt: float):
    sim.set_state(state["positions"], state["velocity"], state["time"])
    for _ in range(int(warm_frames)):
        sim.step(sim.settings.substeps(frame_dt))
        sim.set_state(state["positions"], state["velocity"], state["time"], keep_history=True)
    sim.step(sim.settings.substeps(frame_dt))
    if not sim.is_finite():
        return np.full(np.shape(state["positions"]), np.nan, dtype=np.float32)
    return sim.positions.cpu().numpy()


def one_frame_results(scene: SceneSpec, settings: SimSettings, states, *, warm_frames: int = 1,
                      frame_dt: float = FRAME_DT, sim=None) -> np.ndarray:
    """Advance one frame from each state. Returns (S, N, 3) positions."""
    sim = Sim(scene, settings) if sim is None else sim
    return np.stack([_advance_one_frame(sim, state, warm_frames, frame_dt) for state in states])


def find_k_ref(scene: SceneSpec, base: SimSettings, states, *, k_start: int = K_REF_START,
               tolerance: float = K_REF_TOLERANCE, k_max: int = 3840, warm_frames: int = 1,
               frame_dt: float = FRAME_DT, log=None) -> dict:
    """Double K from ``k_start`` until one more doubling moves the one-frame
    result by less than ``tolerance`` RMS on every state.

    Returns ``{"k_ref", "converged", "history"}``. ``history`` has one row per
    comparison: K, 2K, and the max and mean RMS change in metres.
    """
    history = []
    k = int(k_start)
    current = one_frame_results(scene, reference_settings(base, k), states, warm_frames=warm_frames,
                                frame_dt=frame_dt)
    while True:
        doubled = one_frame_results(scene, reference_settings(base, 2 * k), states, warm_frames=warm_frames,
                                    frame_dt=frame_dt)
        rms = np.array([rms_difference(a, b) for a, b in zip(current, doubled)])
        row = {"k": k, "k_doubled": 2 * k, "rms_max": float(np.nanmax(rms)) if np.isfinite(rms).any() else float("nan"),
               "rms_mean": float(np.nanmean(rms)) if np.isfinite(rms).any() else float("nan"),
               "finite": bool(np.isfinite(rms).all())}
        history.append(row)
        if log is not None:
            log(f"K_ref search: K={k} -> {2 * k}: max {row['rms_max'] * 1e3:.4f} mm, "
                f"mean {row['rms_mean'] * 1e3:.4f} mm")
        if row["finite"] and row["rms_max"] < tolerance:
            return {"k_ref": k, "converged": True, "history": history}
        if 2 * k > k_max:
            return {"k_ref": 2 * k, "converged": False, "history": history}
        k, current = 2 * k, doubled


def one_frame_error(scene: SceneSpec, candidate: SimSettings, reference: SimSettings, states, *,
                    warm_frames: int = 1, frame_dt: float = FRAME_DT, reference_results=None,
                    limit: float = ONE_FRAME_LIMIT) -> dict:
    """The one-frame error of ``candidate`` against ``reference`` on ``states``.

    ``rms`` has one value per state. ``rms_pooled`` is the RMS over all
    vertices of all states. ``passed`` is the strict reading of the gate:
    every state is within ``limit``. Pass ``reference_results`` (from
    ``one_frame_results``) to reuse them for many candidates.
    """
    if reference_results is None:
        reference_results = one_frame_results(scene, reference, states, warm_frames=warm_frames,
                                              frame_dt=frame_dt)
    results = one_frame_results(scene, candidate, states, warm_frames=warm_frames, frame_dt=frame_dt)
    rms = np.array([rms_difference(a, b) for a, b in zip(results, reference_results)])
    finite = bool(np.isfinite(rms).all())
    pooled = float(np.sqrt(np.mean(rms**2))) if finite else float("nan")
    return {
        "states": int(len(rms)),
        "rms": [float(v) for v in rms],
        "rms_max": float(rms.max()) if finite else float("nan"),
        "rms_p95": float(np.percentile(rms, 95)) if finite else float("nan"),
        "rms_mean": float(rms.mean()) if finite else float("nan"),
        "rms_pooled": pooled,
        "worst_state": int(np.argmax(rms)) if finite else -1,
        "finite": finite,
        "limit": limit,
        "passed": bool(finite and rms.max() <= limit),
        "passed_pooled": bool(finite and pooled <= limit),
    }


# --------------------------------------------------------------------------
# Trajectory statistics
# --------------------------------------------------------------------------

def trajectory_statistics(positions, times, *, up_axis: int = 1, floor: float = 0.0,
                          contact_gap: float = 0.004, rest_window: float = 0.25) -> dict:
    """First bounce height, wobble decay time and resting height of a drop.

    All from the mean vertex height ("centroid") and the bounding height.

    * ``resting_height``: bounding height (top minus bottom), mean over the
      last ``rest_window`` seconds. ``resting_centroid`` likewise.
    * ``first_bounce_height``: rise of the centroid from its lowest point (the
      deepest squash after the first floor contact) to its next peak.
    * ``wobble_decay_time``: time from the first contact until the deviation
      of the centroid from its resting value stays below 10% of the largest
      deviation seen after the first contact.
    """
    positions = np.asarray(positions, dtype=np.float64)
    times = np.asarray(times, dtype=np.float64)
    height = positions[:, :, up_axis]
    centroid = height.mean(1)
    low = height.min(1)
    extent = height.max(1) - low

    window = times >= times[-1] - rest_window
    resting_centroid = float(centroid[window].mean())
    resting_height = float(extent[window].mean())
    stats = {"resting_height": resting_height, "resting_centroid": resting_centroid,
             "first_contact_time": None, "first_bounce_height": None, "wobble_decay_time": None,
             "settled": bool(centroid[window].std() < 1e-3)}

    touching = np.flatnonzero(low < floor + contact_gap)
    if not len(touching):
        return stats
    contact = int(touching[0])
    stats["first_contact_time"] = float(times[contact])
    squash = contact + int(np.argmin(centroid[contact:]))
    rising = np.flatnonzero(np.diff(centroid[squash:]) < 0)
    peak = squash + (int(rising[0]) if len(rising) else len(centroid) - 1 - squash)
    stats["first_bounce_height"] = float(centroid[peak] - centroid[squash])

    deviation = np.abs(centroid[contact:] - resting_centroid)
    largest = float(deviation.max())
    if largest > 0.0:
        above = np.flatnonzero(deviation > 0.1 * largest)
        last = int(above[-1]) if len(above) else 0
        if contact + last + 1 < len(times):
            stats["wobble_decay_time"] = float(times[contact + last + 1] - times[contact])
    return stats


def compare_statistics(candidate: dict, reference: dict, *, tolerance: float = STATISTICS_TOLERANCE,
                       keys=("first_bounce_height", "wobble_decay_time", "resting_height"),
                       floors=None) -> dict:
    """Each statistic within ``tolerance`` (relative) of the reference.

    The default is the strict reading of the gate: relative difference only.
    ``floors`` may give an absolute slack per key (metres or seconds). It is
    off unless a caller passes it, and a caller that does must say so in its
    report, because it changes the gate.
    """
    floors = dict(floors or {})
    rows = {}
    passed = True
    for key in keys:
        a, b = candidate.get(key), reference.get(key)
        if a is None or b is None:
            ok = a is None and b is None
            rows[key] = {"candidate": a, "reference": b, "relative": None, "passed": ok}
        else:
            delta = abs(a - b)
            relative = delta / abs(b) if b else float("inf") if delta else 0.0
            ok = delta <= max(tolerance * abs(b), floors.get(key, 0.0))
            rows[key] = {"candidate": a, "reference": b, "relative": relative, "passed": bool(ok)}
        passed = passed and rows[key]["passed"]
    return {"passed": bool(passed), "tolerance": tolerance, "statistics": rows}
