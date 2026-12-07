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
With ``warm_frames`` >= 1 (the default) the measurement first runs one frame
from the reference state of the frame BEFORE, keeps the history that this
gives, puts the sampled state in and only then measures. That is what play
does: the history comes from the motion before the frame, never from the
frame that is measured. Frame 0 has no frame before it and starts cold.
``warm_frames=0`` measures every state cold.

``K_ref`` is found on states that always include the impact frames
(``impact_frames``), and ``physics.bench`` then verifies it at ``2 * K_ref``
on every sampled state.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

from .sim import FRAME_DT, SceneSpec, Sim, SimSettings, make_sim

__all__ = [
    "REFERENCE_DT", "K_REF_START", "K_REF_TOLERANCE", "ONE_FRAME_LIMIT", "STATISTICS_TOLERANCE",
    "Rollout", "run_rollout", "save_rollout", "load_rollout", "sample_states", "rms_difference",
    "one_frame_results", "find_k_ref", "one_frame_error", "reference_settings",
    "trajectory_statistics", "compare_statistics", "impact_frames", "states_of_frames",
    "step_scale_divergence", "launch_speed_held", "REFERENCE_VERSION", "first_contact_frames",
]

# Part of the cache key of a reference: change it when the way a reference is
# made changes, so no stale reference is read.
REFERENCE_VERSION = "r3"            # r3: the states hold the whole first contact episode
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
                timer=None, on_frame=None, on_substep=None, sim=None) -> Rollout:
    """Simulate ``scene`` and record every frame.

    timer: an optional ``tools.frame_timer.FrameTimer``. Each frame is timed.
    on_frame: optional ``callable(sim, frame_index)`` after each frame (checks).
    on_substep: optional ``callable(sim, frame_index, substep_index)``. When it
    is given the frame is advanced one substep at a time and the hook runs
    after every substep, so a check sees the peak of an impact and not only
    the state at the end of the frame. Not allowed together with ``timer``.
    Stops early when the state is no longer finite.
    ``meta["step_scale"]`` has the optimizer's step scale after each frame.
    """
    import torch

    if timer is not None and on_substep is not None:
        raise ValueError("a timed frame cannot be stepped one substep at a time")
    sim = make_sim(scene, settings) if sim is None else sim
    count = int(round(scene.duration / frame_dt)) if frames is None else int(frames)
    substeps = settings.substeps(frame_dt)
    positions = [sim.positions.clone()]
    velocity = [sim.velocity.clone()]
    scales = []
    finite = True
    for index in range(1, count + 1):
        if timer is not None:
            with timer.frame():
                sim.step(substeps)
        elif on_substep is not None:
            for substep in range(substeps):
                sim.step(1)
                on_substep(sim, index, substep)
        else:
            sim.step(substeps)
        positions.append(sim.positions.clone())
        velocity.append(sim.velocity.clone())
        if not sim.is_finite():
            finite = False
            break
        scales.append(sim.step_scale())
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
        meta={"contact": sim.contact_stats(), "step_scale": [float(v) for v in scales]},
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


def states_of_frames(rollout: Rollout, frames) -> list:
    """The states (positions, velocity, time) of the given frames. Each state
    carries the state of the frame before it (``previous``), which the
    one-frame measurement uses to build the optimizer history. Frame 0 has
    none."""
    states = []
    for i in frames:
        i = int(i)
        state = {"positions": rollout.positions[i], "velocity": rollout.velocity[i],
                 "time": float(rollout.times[i]), "frame": i, "scene": rollout.scene, "previous": None}
        if i > 0:
            state["previous"] = {"positions": rollout.positions[i - 1], "velocity": rollout.velocity[i - 1],
                                 "time": float(rollout.times[i - 1])}
        states.append(state)
    return states


def sample_states(rollout: Rollout, count: int, *, seed: int = 0, first_frame: int = 0, extra_frames=()) -> list:
    """Pick ``count`` states from a rollout, all of different frames.

    Frames are spread evenly over the rollout with a seeded jitter, so impacts
    and rests are both sampled. Two bins that fall on the same frame are topped
    up from the unused frames, so the result has exactly ``count`` states (or
    every frame, when the rollout is shorter). The last frame is left out:
    nothing follows it. ``extra_frames`` are always part of the result, in
    addition to ``count``.
    """
    last = rollout.frames - 1
    available = np.arange(first_frame, last)
    if not len(available):
        raise ValueError("rollout too short to sample")
    rng = np.random.default_rng(seed)
    if count >= len(available):
        chosen = available
    else:
        edges = np.linspace(first_frame, last, count + 1)
        chosen = np.unique(np.clip(np.floor(edges[:-1] + rng.random(count) * np.diff(edges)).astype(int),
                                   first_frame, last - 1))
        if len(chosen) < count:
            unused = np.setdiff1d(available, chosen)
            chosen = np.sort(np.concatenate((chosen, rng.choice(unused, count - len(chosen), replace=False))))
    extra = [int(f) for f in extra_frames if first_frame <= int(f) < last]
    chosen = np.unique(np.concatenate((chosen, np.asarray(extra, dtype=chosen.dtype)))) if extra else chosen
    return states_of_frames(rollout, chosen)


def impact_frames(rollout: Rollout, scene: SceneSpec | None = None, *, count: int = 4) -> list:
    """The frames where the solver has the most to do: the ``count`` frames
    with the largest mean change of vertex velocity over the frame that
    follows, and the frame before and the frame of the deepest collider
    penetration. The K_ref search always includes them."""
    frames = set()
    if rollout.frames > 2:
        change = np.linalg.norm(np.diff(rollout.velocity.astype(np.float64), axis=0), axis=2).mean(1)
        change = change[:rollout.frames - 1]                 # change[i]: over the frame that starts at i
        for i in np.argsort(change)[::-1][:count]:
            if np.isfinite(change[i]):
                frames.add(int(i))
    if scene is not None and scene.colliders:
        from .scenes import collider_depth

        depth = [collider_depth(rollout.positions[i], scene, float(rollout.times[i])) for i in range(rollout.frames)]
        deepest = int(np.argmax(depth))
        if depth[deepest] > 0.0:
            frames.update((max(deepest - 1, 0), deepest))
    return sorted(f for f in frames if f < rollout.frames - 1)


def first_contact_frames(rollout: Rollout, scene: SceneSpec | None, *, gap: float = 0.004, after: int = 10) -> list:
    """The frames of the first contact episode: the first time that the body
    comes within ``gap`` of a collider part that it did not touch at the start
    (the wall of a throw, the floor of a drop, the plate of a squash). The
    list runs from the frame BEFORE the first frame in contact (the contact
    begins inside the frame that starts there) to ``after`` frames after it.

    The spread sample of ``sample_states`` can miss the middle of an impact,
    and the impact is where the one-frame error is largest. The states of a
    reference always hold these frames.
    """
    if scene is None or not scene.colliders or rollout.frames < 3:
        return []
    from .scenes import collider_gaps

    touching_at_start = {name for name, value in collider_gaps(rollout.positions[0], scene,
                                                                float(rollout.times[0])).items() if value < gap}
    for i in range(1, rollout.frames):
        gaps = collider_gaps(rollout.positions[i], scene, float(rollout.times[i]))
        if any(value < gap for name, value in gaps.items() if name not in touching_at_start):
            return [f for f in range(max(i - 1, 0), i + after + 1) if f < rollout.frames - 1]
        touching_at_start = {name for name in touching_at_start if gaps[name] < gap}   # it left: a new contact counts
    return []


def rms_difference(a, b) -> float:
    """RMS over vertices of the distance between two (N, 3) position arrays."""
    delta = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    return float(np.sqrt((delta**2).sum(-1).mean()))


def _advance_one_frame(sim: Sim, state: dict, warm_frames: int, frame_dt: float):
    previous = state.get("previous")
    if int(warm_frames) > 0 and previous is not None:
        # The history of play: one frame from the reference state before, then the state itself.
        sim.set_state(previous["positions"], previous["velocity"], previous["time"])
        sim.step(sim.settings.substeps(frame_dt))
        sim.set_state(state["positions"], state["velocity"], state["time"], keep_history=True)
    else:
        sim.set_state(state["positions"], state["velocity"], state["time"])
    sim.step(sim.settings.substeps(frame_dt))
    if not sim.is_finite():
        return np.full(np.shape(state["positions"]), np.nan, dtype=np.float32)
    return sim.positions.cpu().numpy()


def one_frame_results(scene: SceneSpec, settings: SimSettings, states, *, warm_frames: int = 1,
                      frame_dt: float = FRAME_DT, sim=None) -> np.ndarray:
    """Advance one frame from each state. Returns (S, N, 3) positions."""
    sim = make_sim(scene, settings) if sim is None else sim
    return np.stack([_advance_one_frame(sim, state, warm_frames, frame_dt) for state in states])


def find_k_ref(scene: SceneSpec, base: SimSettings, states, *, k_start: int = K_REF_START,
               tolerance: float = K_REF_TOLERANCE, k_max: int = 3840, warm_frames: int = 1,
               frame_dt: float = FRAME_DT, log=None) -> dict:
    """Double K from ``k_start`` until one more doubling moves the one-frame
    result by less than ``tolerance`` RMS on every state.

    Returns ``{"k_ref", "converged", "history"}``. ``history`` has one row per
    comparison: K, 2K, and the max and mean RMS change in metres. No run is
    made above ``k_max``: when ``2 * K`` would pass it, the search stops with
    ``converged`` False and the last K that ran.
    """
    history = []
    k = int(k_start)
    current = one_frame_results(scene, reference_settings(base, k), states, warm_frames=warm_frames,
                                frame_dt=frame_dt)
    while True:
        if 2 * k > k_max:                                    # no run past k_max
            return {"k_ref": k, "converged": False, "history": history}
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
    * ``first_bounce_height``: rise of the centroid from its first squash (the
      first local minimum after the first floor contact) to the next local
      maximum. Not the lowest point of the rest of the run: a body that comes
      to rest lower than its first squash would give a value near zero.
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
    turning = np.flatnonzero(np.diff(centroid[contact:]) > 0)            # first frame the centroid rises again
    if len(turning):
        squash = contact + int(turning[0])
        falling = np.flatnonzero(np.diff(centroid[squash:]) < 0)
        peak = squash + (int(falling[0]) if len(falling) else len(centroid) - 1 - squash)
        stats["first_squash_time"] = float(times[squash])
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
                       floors=None, require_settled: bool = True) -> dict:
    """Each statistic within ``tolerance`` (relative) of the reference.

    The default is the strict reading of the gate: relative difference only.
    A statistic that is missing on either side fails: nothing was compared.
    With ``require_settled`` the reference must have come to rest inside the
    run (``settled``), or the resting values mean nothing and the gate fails.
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
            rows[key] = {"candidate": a, "reference": b, "relative": None, "passed": False}
        else:
            delta = abs(a - b)
            relative = delta / abs(b) if b else float("inf") if delta else 0.0
            ok = delta <= max(tolerance * abs(b), floors.get(key, 0.0))
            rows[key] = {"candidate": a, "reference": b, "relative": relative, "passed": bool(ok)}
        passed = passed and rows[key]["passed"]
    settled = bool(reference.get("settled", False))
    if require_settled and not settled:
        passed = False
    return {"passed": bool(passed), "tolerance": tolerance, "statistics": rows, "reference_settled": settled}


def step_scale_divergence(scales, *, frame_dt: float = FRAME_DT, window: float = 0.5, factor: float = 2.0,
                          rising_frames: int = 30, limit: float = 0.1, peak_factor: float = 10.0) -> dict:
    """"No step-size divergence" (section 10, every test), as a rule on the
    optimizer's step scale after each frame. It diverges when

    * the median of the last ``window`` seconds is more than ``factor`` times
      the median of the run, or
    * the largest value of the last ``window`` seconds is more than
      ``peak_factor`` times the median of the run (a rise that begins in the
      last frames of a run, which the median of the window does not see), or
    * the scale rises on ``rising_frames`` frames in a row, or
    * a value is above ``limit`` metres, or
    * a value is not finite.

    The rule of the tools review was "the largest value of the last window
    above 2 x the median of the run". On the 198 healthy runs of the search
    (step-scale floor 1e-6 m, every physics gate passed) that ratio has a
    median of 1.45 and reaches 4.46: the rule fails 37 of them, and it gives
    2.03 and 1.47 for two runs of one setting. It passes the two runs that
    blew up (ratios 0.7 and 0.5). The ratio of the medians reaches 1.49 at
    most in the healthy runs. The largest value of a healthy run is 0.0114 m
    (docs/M0_BENCHMARKS.md, section 4.2). The answer of the review's rule is
    still reported, as ``last_max_rule``.
    """
    scales = np.asarray(scales, dtype=np.float64)
    if not len(scales):
        return {"diverged": False, "reason": None, "median": None, "last_max": None, "last_median": None,
                "longest_rise": 0, "last_max_rule": False}
    if not np.isfinite(scales).all():
        return {"diverged": True, "reason": "not finite", "median": None, "last_max": None, "last_median": None,
                "longest_rise": 0, "last_max_rule": True}
    median = float(np.median(scales))
    tail = scales[-max(int(round(window / frame_dt)), 1):]
    last_max, last_median = float(tail.max()), float(np.median(tail))
    longest = run = 0
    for rising in np.diff(scales) > 0:
        run = run + 1 if rising else 0
        longest = max(longest, run)
    reason = None
    if last_median > factor * median:
        reason = f"the median of the last {window} s is {last_median / median:.2f} x the median of the run"
    elif last_max > peak_factor * median:
        reason = f"the largest value of the last {window} s is {last_max / median:.2f} x the median of the run"
    elif longest >= rising_frames:
        reason = f"the scale rose on {longest} frames in a row"
    elif scales.max() > limit:
        reason = f"the scale reached {scales.max():.3g} m"
    return {"diverged": reason is not None, "reason": reason, "median": median, "last_max": last_max,
            "last_median": last_median, "longest_rise": int(longest), "max": float(scales.max()),
            "last_max_rule": bool(last_max > factor * median)}


def launch_speed_held(positions, times, launch_speed: float, *, gravity: float = 9.81, fraction: float = 0.97,
                      damping_rate: float = 0.0) -> dict:
    """"T3 confirms it": the mean vertex position must move over the first
    frame at ``fraction`` of the launch speed or more. A solver whose speed
    bound is below the launch speed cannot do that. Gravity over one frame
    changes the speed by ``g / 60`` at most, and the damping of the settings
    (``exp(-rate * t)``) is taken off the expectation, because both are the
    physics and not a fault of the solver."""
    positions = np.asarray(positions, dtype=np.float64)
    elapsed = float(times[1] - times[0])
    speed = float(np.linalg.norm(positions[1].mean(0) - positions[0].mean(0)) / elapsed)
    expected = launch_speed * float(np.exp(-damping_rate * elapsed)) - gravity * elapsed
    return {"speed_first_frame": speed, "launch_speed": float(launch_speed), "needed": fraction * expected,
            "held": bool(speed >= fraction * expected)}
