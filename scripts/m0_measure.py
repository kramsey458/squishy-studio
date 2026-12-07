#!/usr/bin/env python3
"""The single measurements of M0 step 2 that are not part of the settings sweep.

    source scripts/env.sh
    python scripts/m0_measure.py squash            # T2 proxy: the squash that carries 10 buddy masses
    python scripts/m0_measure.py recapture         # time of one graph recapture and of one grid rebuild
    python scripts/m0_measure.py profile           # frame time by stage: dense contact and fast flight
    python scripts/m0_measure.py iself             # time of one live I_self check on Boop's surface
    python scripts/m0_measure.py chaos             # is the upright passive drop repeatable?
    python scripts/m0_measure.py floor             # does the step-scale floor of 1e-6 m change a converged result?
    python scripts/m0_measure.py paced             # a frame every 16.67 ms (as in play) against back to back

Each writes ``runs/m0/<name>.json`` (small numbers only) and prints a summary.
Common options: ``--preset``, ``--set key=value`` (solver settings), ``--mesh``.
Timings here are marked clean or not, as in the sweep (physics/benchenv.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench, benchenv, grids  # noqa: E402
from physics import reference as R  # noqa: E402
from physics import scenes as S  # noqa: E402
from physics.paths import runs_dir  # noqa: E402
from physics.sim import FRAME_DT, Sim, SimSettings  # noqa: E402


def out_path(name: str) -> Path:
    folder = runs_dir() / "m0"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def parse_settings(pairs, preset: str) -> SimSettings:
    changes = dict(grids.base_settings(preset))
    for pair in pairs or []:
        key, _, value = pair.partition("=")
        try:
            changes[key] = json.loads(value)
        except json.JSONDecodeError:
            changes[key] = value                                 # a bare word, as in frame_velocity=midrange
    return SimSettings().with_(**bench._tupled(changes))


def body_mass(mesh, density: float) -> float:
    from tools.inverted_tets import signed_volumes

    return float(signed_volumes(mesh.verts, mesh.tets).sum() * density)


# --------------------------------------------------------------------------
# T2 proxy: the squash that gives the load of the real test
# --------------------------------------------------------------------------

def measure_squash(args) -> dict:
    """Lower the plate slowly on the lying body and read the force on it
    (``scenes.plate_reaction``). The squash of the T2 proxy is the first one
    at which the plate carries ``T2_LOAD_MASSES`` buddy masses, capped at 0.85.
    Solver at reference quality (dt 1/300 s, K 60) so the answer is physics."""
    mesh = bench.load_mesh(args.mesh)
    result = {"mesh": args.mesh, "load_masses": S.T2_LOAD_MASSES, "cap": 0.85, "lower_seconds": args.lower,
              "presets": {}, "gpu_before": bench.gpu_line()}
    for preset in args.presets:
        settings = parse_settings(args.set, preset).with_(dt=1 / 300, iterations=60)
        mass = body_mass(mesh, settings.density)
        target = S.T2_LOAD_MASSES * mass * settings.gravity
        scene = S.squash_scene(mesh, squash=0.85, lower=args.lower, hold=0.1, lift=0.25, recover=0.1,
                               tilt_degrees=S.LYING)
        sim = Sim(scene, settings)
        meta = scene.meta
        frames = int(round(meta["hold_start"] / FRAME_DT))
        rows, found = [], None
        for frame in range(1, frames + 1):
            sim.advance_frame()
            if not sim.is_finite():
                break
            t = sim.time
            travel = -float(next(p for p in scene.colliders if p.name == "plate").offset_at(t)[1])
            squash = max(travel - 0.05, 0.0) / meta["body_height"]        # the plate starts 0.05 m above the body
            force = S.plate_reaction(sim.positions, scene, t, settings)
            rows.append({"time": round(t, 4), "squash": squash, "force": force})
            if found is None and force >= target:
                found = squash
            if force >= 1.5 * target:
                break
        entry = {"mass_kg": mass, "target_force_n": target, "body_height_m": meta["body_height"],
                 "squash_at_load": None if found is None else round(float(found), 3),
                 "squash_used": round(float(min(found if found is not None else 0.85, 0.85)), 2),
                 "largest_force_n": max((r["force"] for r in rows), default=0.0), "finite": sim.is_finite(),
                 "curve": [rows[i] for i in range(0, len(rows), max(len(rows) // 24, 1))]}
        result["presets"][preset] = entry
        print(f"{preset}: mass {mass:.2f} kg, load {target:.0f} N, squash at load {entry['squash_at_load']}, "
              f"used {entry['squash_used']}", flush=True)
        del sim
    return result


# --------------------------------------------------------------------------
# Graph recapture
# --------------------------------------------------------------------------

def measure_recapture(args) -> dict:
    """Time of one recapture of the iteration graph and of one rebuild of the
    contact grid query, in the middle of a contact scene. The probe times the
    two constructors; the frame time around a forced recapture is also given."""
    import torch

    from physics.probe import SolverProbe

    mesh = bench.load_mesh(args.mesh)
    settings = parse_settings(args.set, args.preset)
    scene = S.proxy_scene("T2", mesh, settings, squash=grids.T2_SQUASH[args.preset])
    hold = int(round((scene.meta["hold_start"] + 0.2) / FRAME_DT))
    result = {"mesh": args.mesh, "preset": args.preset, "settings": settings.to_dict(), "gpu_before": bench.gpu_line()}
    with SolverProbe() as probe:
        probe.frame = 0
        sim = Sim(scene, settings)
        for _ in range(hold):                                           # into dense contact
            sim.advance_frame()
        result["first_capture"] = [e for e in probe.events if e["kind"] in ("graph_capture", "grid_query_build")]
        normal, forced, rebuilt = [], [], []

        def frame_ms():
            torch.cuda.synchronize()
            start = time.perf_counter()
            sim.advance_frame()
            torch.cuda.synchronize()
            return (time.perf_counter() - start) * 1000.0

        load = benchenv.load_report()
        for repeat in range(args.repeats):
            for _ in range(3):
                normal.append(frame_ms())
            probe.clear()
            probe.frame = 1
            sim.solver.iteration_graph = None                           # the next step must capture again
            total = frame_ms()
            forced.append({"frame_ms": total,
                           "graph_capture_ms": [e["ms"] for e in probe.events if e["kind"] == "graph_capture"],
                           "grid_query_build_ms": [e["ms"] for e in probe.events if e["kind"] == "grid_query_build"]})
            for _ in range(3):
                normal.append(frame_ms())
            probe.clear()
            sim.solver.detector.query_key = None                        # the next host detection builds a new grid query
            sim.solver.iteration_graph = None
            total = frame_ms()
            rebuilt.append({"frame_ms": total,
                            "graph_capture_ms": [e["ms"] for e in probe.events if e["kind"] == "graph_capture"],
                            "grid_query_build_ms": [e["ms"] for e in probe.events if e["kind"] == "grid_query_build"]})
    captures = [ms for row in forced + rebuilt for ms in row["graph_capture_ms"]]
    builds = [ms for row in rebuilt for ms in row["grid_query_build_ms"]]
    result.update(
        normal_frame_ms={"median": float(np.median(normal)), "max": float(np.max(normal))},
        recapture_frames=forced, rebuild_frames=rebuilt, load=load, clean=load["clean"],
        graph_capture_ms={"count": len(captures), "median": float(np.median(captures)) if captures else None,
                          "min": float(np.min(captures)) if captures else None,
                          "max": float(np.max(captures)) if captures else None},
        grid_query_build_ms={"count": len(builds), "median": float(np.median(builds)) if builds else None,
                             "max": float(np.max(builds)) if builds else None},
        recapture_frame_ms={"median": float(np.median([r["frame_ms"] for r in forced])),
                            "max": float(np.max([r["frame_ms"] for r in forced]))},
        rebuild_frame_ms={"median": float(np.median([r["frame_ms"] for r in rebuilt])),
                          "max": float(np.max([r["frame_ms"] for r in rebuilt]))},
    )
    print(json.dumps({k: result[k] for k in ("normal_frame_ms", "graph_capture_ms", "grid_query_build_ms",
                                             "recapture_frame_ms", "rebuild_frame_ms", "clean")}, indent=1))
    return result


# --------------------------------------------------------------------------
# Profile by stage
# --------------------------------------------------------------------------

class StageClock:
    """Wall time per stage with a device synchronisation at both ends of each
    call. Nested stages are taken off their parent, so the stages add up."""

    def __init__(self):
        self.total = {}
        self.calls = {}
        self._stack = []

    def wrap(self, name, function):
        import torch

        clock = self

        def timed(*args, **kwargs):
            torch.cuda.synchronize()
            start = time.perf_counter()
            clock._stack.append(0.0)
            try:
                return function(*args, **kwargs)
            finally:
                torch.cuda.synchronize()
                elapsed = time.perf_counter() - start
                inner = clock._stack.pop()
                clock.total[name] = clock.total.get(name, 0.0) + elapsed - inner
                clock.calls[name] = clock.calls.get(name, 0) + 1
                if clock._stack:
                    clock._stack[-1] += elapsed

        return timed

    def clear(self):
        self.total.clear()
        self.calls.clear()


def profile_scene(test: str, args, window, label: str) -> dict:
    """Frame time by stage over ``window`` (first frame, last frame) of a proxy.

    The stages cannot be timed inside the captured CUDA graph. So the same
    frames run twice from the same state: once in the captured graph (the
    frame time that counts) and once on the host path (``cuda_graph`` off),
    where every stage is a call that can be timed. The host path costs more in
    total (a launch and a read-back per call); its SHARES are the profile.
    """
    import torch

    mesh = bench.load_mesh(args.mesh)
    settings = parse_settings(args.set, args.preset)
    options = grids.scenes_for(args.preset)[test]
    scene = S.proxy_scene(test, mesh, settings, **options)
    first, last = (int(round(t / FRAME_DT)) for t in window)
    # 1. The state at the start of the window, and the buffer peaks, from a graph run.
    sim = Sim(scene, settings)
    for _ in range(first):
        sim.advance_frame()
    start = sim.snapshot()
    peaks, extents, graph_ms = {}, {}, []
    for _ in range(first, last):
        torch.cuda.synchronize()
        begin = time.perf_counter()
        sim.advance_frame()
        torch.cuda.synchronize()
        graph_ms.append((time.perf_counter() - begin) * 1000.0)
        bench._peak(peaks, sim.contact_stats())
        bench._peak(extents, sim.primitive_extent())
    del sim
    # 2. The same frames on the host path, stage by stage.
    eager = Sim(scene, settings.with_(cuda_graph=False))
    eager.step(settings.substeps())                                     # kernels and buffers
    eager.set_state(start["positions"], start["velocity"], start["time"])
    solver, clock = eager.solver, StageClock()
    if solver.body_query is not None:
        solver.body_query.query = clock.wrap("collider query", solver.body_query.query)
    solver.detect = clock.wrap("self-contact detection", solver.detect)
    solver.dat.project = clock.wrap("DAT truncation", solver.dat.project)
    solver.energy.gradient = clock.wrap("energy gradient", solver.energy.gradient)
    solver.network_update = clock.wrap("network", solver.network_update)
    solver.prepare = clock.wrap("prepare (rest)", solver.prepare)
    solver.evaluate_update = clock.wrap("accept and bookkeeping", solver.evaluate_update)
    eager_ms = []
    for _ in range(first, last):
        torch.cuda.synchronize()
        begin = time.perf_counter()
        eager.advance_frame()
        torch.cuda.synchronize()
        eager_ms.append((time.perf_counter() - begin) * 1000.0)
    frames = last - first
    staged = sum(clock.total.values()) * 1000.0
    total = float(np.sum(eager_ms))
    stages = {name: {"ms_per_frame": seconds * 1000.0 / frames, "share": seconds * 1000.0 / total,
                     "calls_per_frame": clock.calls[name] / frames}
              for name, seconds in sorted(clock.total.items(), key=lambda item: -item[1])}
    stages["other (Python, finish)"] = {"ms_per_frame": (total - staged) / frames, "share": (total - staged) / total,
                                         "calls_per_frame": None}
    substeps = settings.substeps()
    report = {
        "label": label, "test": test, "window_s": list(window), "frames": frames,
        "graph_frame_ms": {"median": float(np.median(graph_ms)), "p99": float(np.percentile(graph_ms, 99)),
                           "max": float(np.max(graph_ms))},
        "host_path_frame_ms": {"median": float(np.median(eager_ms)), "max": float(np.max(eager_ms))},
        "stages": stages,
        "detections_per_substep": clock.calls.get("self-contact detection", 0) / (frames * substeps),
        "truncations_per_substep": clock.calls.get("DAT truncation", 0) / (frames * substeps),
        "buffers_peak": peaks, "extent_peak": extents,
    }
    del eager
    return report


def measure_profile(args) -> dict:
    load = benchenv.load_report()
    settings = parse_settings(args.set, args.preset)
    mesh = bench.load_mesh(args.mesh)
    squash = S.proxy_scene("T2", mesh, settings, squash=grids.T2_SQUASH[args.preset])
    dense = (squash.meta["hold_start"] - 0.25, squash.meta["hold_end"])       # the last of the descent and the hold
    result = {"mesh": args.mesh, "preset": args.preset, "settings": settings.to_dict(), "gpu_before": bench.gpu_line(),
              "load": load, "clean": load["clean"],
              "dense_contact": profile_scene("T2", args, dense, "dense contact: T2 proxy, end of descent and hold"),
              "fast_flight": profile_scene("T3", args, (0.0, 0.75), "fast flight: T3 proxy, launch and first wall hits"),
              # The frames that set p99 (docs/M0_BENCHMARKS.md, section 8): the first wall hit alone.
              "wall_hit": profile_scene("T3", args, (0.2, 0.35), "wall hit: T3 proxy, the first wall hit")}
    for name in ("dense_contact", "fast_flight", "wall_hit"):
        part = result[name]
        print(f"{part['label']}: graph frame median {part['graph_frame_ms']['median']:.2f} ms, "
              f"host path {part['host_path_frame_ms']['median']:.2f} ms, "
              f"{part['detections_per_substep']:.2f} detections a substep")
        for stage, row in part["stages"].items():
            print(f"   {stage:28s} {row['ms_per_frame']:7.2f} ms  {100 * row['share']:5.1f}%")
    return result


# --------------------------------------------------------------------------
# One live I_self check
# --------------------------------------------------------------------------

def measure_iself(args) -> dict:
    """Wall time of one intersection count on Boop's surface (BVH refit, query,
    read-back), in rest shape and in the squashed shape of the T2 proxy. The
    game runs it every 15 frames (section 12 item 2)."""
    import torch

    from tools.intersections import IntersectionCounter

    mesh = bench.load_mesh(args.mesh)
    settings = parse_settings(args.set, args.preset)
    scene = S.proxy_scene("T2", mesh, settings, squash=grids.T2_SQUASH[args.preset])
    sim = Sim(scene, settings)
    counter = IntersectionCounter(sim.surface_faces, mesh.num_verts)
    result = {"mesh": args.mesh, "surface_triangles": int(len(sim.surface_faces)), "gpu_before": bench.gpu_line()}
    load = benchenv.load_report()

    def timed(label):
        counter.count(sim.positions)                                    # first call: kernel load
        times = []
        for _ in range(args.repeats * 40):
            positions = sim.positions
            torch.cuda.synchronize()
            begin = time.perf_counter()
            count = int(counter.count(positions))
            torch.cuda.synchronize()
            times.append((time.perf_counter() - begin) * 1000.0)
        result[label] = {"count": count, "median_ms": float(np.median(times)), "p99_ms": float(np.percentile(times, 99)),
                         "max_ms": float(np.max(times)), "calls": len(times)}

    timed("rest_shape")
    for _ in range(int(round((scene.meta["hold_start"] + 0.2) / FRAME_DT))):
        sim.advance_frame()
    timed("squashed_shape")
    result.update(load=load, clean=load["clean"])
    print(json.dumps({k: result[k] for k in ("surface_triangles", "rest_shape", "squashed_shape", "clean")}, indent=1))
    return result


# --------------------------------------------------------------------------
# Is a drop repeatable?
# --------------------------------------------------------------------------

def measure_chaos(args) -> dict:
    """Run the same drop at K and at 2 K (reference quality) and compare the
    trajectory statistics. A pose whose outcome differs between two converged
    runs cannot carry the statistics gate. Upright (T0 pose) against lying."""
    mesh = bench.load_mesh(args.mesh)
    base = parse_settings(args.set, args.preset).with_(dt=1 / 300)
    result = {"mesh": args.mesh, "preset": args.preset, "poses": {}, "gpu_before": bench.gpu_line()}
    for pose, tilt in (("upright", (0.0, 0.0, 0.0)), ("lying", S.LYING)):
        scene = S.drop_scene(mesh, height=1.0, duration=args.duration, tilt_degrees=tilt)
        rows = {}
        for k in (60, 120):
            rollout = R.run_rollout(scene, base.with_(iterations=k))
            stats = R.trajectory_statistics(rollout.positions, rollout.times)
            rows[k] = {**stats, "finite": rollout.finite,
                       "step_scale": R.step_scale_divergence(rollout.meta["step_scale"])}
        compared = R.compare_statistics(rows[120], rows[60])
        result["poses"][pose] = {"k60": rows[60], "k120": rows[120], "agree_within_20_percent": compared["passed"],
                                 "compared": compared["statistics"]}
        print(f"{pose}: K=60 {rows[60]}\n{' ' * len(pose)}  K=120 {rows[120]}\n   agree: {compared['passed']}", flush=True)
    return result


# --------------------------------------------------------------------------
# Frame-time spikes (section 12 item 4)
# --------------------------------------------------------------------------

def measure_spikes(args) -> dict:
    """The T3 proxy from a new ``Sim``, frame by frame, with the solver events
    of each frame: first with the default buffers, then with the buffers
    reserved at twice the peak of the first run. Every frame over the hitch
    limit (16.67 ms) is listed with its cause. The first frame of a run holds
    the first graph capture: it is the load, not play."""
    import torch

    from physics.probe import SolverProbe

    mesh = bench.load_mesh(args.mesh)
    base = parse_settings(args.set, args.preset)
    load = benchenv.load_report()
    result = {"mesh": args.mesh, "preset": args.preset, "settings": base.to_dict(), "gpu_before": bench.gpu_line(),
              "load": load, "clean": load["clean"], "hitch_ms": 1000.0 / 60.0, "runs": {}}
    peaks = {}
    for label in ("default buffers", "reserved buffers"):
        settings = base if label == "default buffers" else base.with_(**bench.reserves_from_peaks(peaks))
        scene = S.proxy_scene("T3", mesh, settings, **grids.scenes_for(args.preset)["T3"])
        frames = int(round(scene.duration / FRAME_DT))
        with SolverProbe() as probe:
            probe.frame = 0
            sim = Sim(scene, settings)
            times = []
            for frame in range(frames):
                probe.frame = frame
                torch.cuda.synchronize()
                start = time.perf_counter()
                sim.advance_frame()
                torch.cuda.synchronize()
                times.append((time.perf_counter() - start) * 1000.0)
                if label == "default buffers":
                    bench._peak(peaks, sim.contact_stats())
            events = probe.by_frame()
        spikes = [{"frame": frame, "ms": round(ms, 2),
                   "events": [{"kind": e["kind"], "ms": None if e["ms"] is None else round(e["ms"], 2)}
                              for e in events.get(frame, [])]}
                  for frame, ms in enumerate(times) if ms > 1000.0 / 60.0]
        kinds = {}
        for frame_events in events.values():
            for e in frame_events:
                kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
        result["runs"][label] = {
            "frames": frames, "median_ms": float(np.median(times)), "p99_ms": float(np.percentile(times, 99)),
            "max_ms": float(np.max(times)), "spikes": spikes, "events": kinds,
            "reserves": {k: list(v) for k, v in bench.reserves_from_peaks(peaks).items()} if label != "default buffers" else None,
            "capacities": {k: v for k, v in sim.contact_stats().items() if "capacity" in k},
        }
        print(f"{label}: median {np.median(times):.2f} ms, {len(spikes)} frames over 16.67 ms, events {kinds}")
        for spike in spikes[:8]:
            print(f"   frame {spike['frame']:3d}: {spike['ms']:8.2f} ms  {spike['events']}")
        del sim
    result["peaks"] = peaks
    return result


def measure_floor(args) -> dict:
    """Step 2 review S4. The step-scale floor of 1e-6 m binds in every T1 and
    T3 run, and the reference has the same floor, so the convergence gate
    cannot see a bias from it. Two checks:

    1. One frame at K_ref from each sampled state of T1 and T3, with the floor
       at 1e-6 m and with the upstream floor (None). The results must agree
       within the K_ref tolerance (0.3 mm RMS) on every state.
    2. T1 at the candidate's K: the kinetic energy at rest must not grow over
       the last 0.5 s (a floor that kept the optimizer stepping would pump
       energy into a body at rest).
    """
    mesh = bench.load_mesh(args.mesh)
    settings = parse_settings(args.set, args.preset)
    if settings.step_scale_floor is None:
        raise SystemExit("give the settings with their floor: the upstream floor is the other side of the check")
    result = {"mesh": args.mesh, "preset": args.preset, "settings": settings.to_dict(), "gpu_before": bench.gpu_line(),
              "tolerance": R.K_REF_TOLERANCE, "tests": {}}
    passed = True
    for test in ("T1", "T3"):
        scene = S.proxy_scene(test, mesh, settings, **grids.scenes_for(args.preset)[test])
        reference = bench.get_reference(scene, settings, log=print)
        upstream = R.reference_settings(settings.with_(step_scale_floor=None), reference["k_ref"])
        other = R.one_frame_results(scene, upstream, reference["states"])
        rms = np.array([R.rms_difference(a, b) for a, b in zip(reference["results"], other)])
        finite = bool(np.isfinite(rms).all())
        worst = int(np.nanargmax(rms)) if np.isfinite(rms).any() else -1
        row = {"k_ref": int(reference["k_ref"]), "states": int(len(rms)), "finite": finite,
               "rms_max": float(np.nanmax(rms)) if np.isfinite(rms).any() else float("nan"),
               "rms_mean": float(np.nanmean(rms)) if np.isfinite(rms).any() else float("nan"),
               "worst_frame": int(reference["states"][worst]["frame"]) if worst >= 0 else -1,
               "passed": bool(finite and rms.max() < R.K_REF_TOLERANCE)}
        result["tests"][test] = row
        passed = passed and row["passed"]
        print(f"{test}: floor {settings.step_scale_floor:g} m against upstream at K = {row['k_ref']} on {row['states']} "
              f"states: max {row['rms_max'] * 1e3:.4f} mm (frame {row['worst_frame']}), passed {row['passed']}")
        over = [i for i, value in enumerate(rms) if not value < R.K_REF_TOLERANCE]
        if over:
            # Which side moves? The same states with four floors and three iteration counts, each against
            # the game's floor at 4 x K_ref. A side that still changes with K is not converged there.
            states = [reference["states"][i] for i in over]
            k_ref = int(reference["k_ref"])
            anchor = R.one_frame_results(scene, R.reference_settings(settings, 4 * k_ref), states)
            row["over"] = {"frames": [int(s["frame"]) for s in states], "anchor": f"floor {settings.step_scale_floor:g} m, K = {4 * k_ref}",
                           "rms_to_anchor_mm": {}}
            for floor in (None, 1.0e-7, 1.0e-6, 1.0e-5):
                for k in (k_ref, 2 * k_ref, 4 * k_ref):
                    other = R.one_frame_results(scene, R.reference_settings(settings.with_(step_scale_floor=floor), k), states)
                    value = [float(R.rms_difference(x, y)) * 1e3 for x, y in zip(anchor, other)]
                    name = f"floor {'upstream' if floor is None else format(floor, 'g')}, K = {k}"
                    row["over"]["rms_to_anchor_mm"][name] = [round(v, 4) for v in value]
                    print(f"   frames {row['over']['frames']}: {name}: {', '.join(f'{v:.4f}' for v in value)} mm from {row['over']['anchor']}")

    scene = S.proxy_scene("T1", mesh, settings, **grids.scenes_for(args.preset)["T1"])
    energy = []
    rollout = R.run_rollout(scene, settings, on_frame=lambda sim, frame: energy.append(sim.kinetic_energy()))
    energy = np.asarray(energy, dtype=np.float64)
    half = int(round(0.25 / FRAME_DT))
    earlier, last = energy[-2 * half:-half], energy[-half:]
    slope = float(np.polyfit(np.arange(2 * half) * FRAME_DT, energy[-2 * half:], 1)[0]) if len(energy) >= 2 * half else 0.0
    rest = {"iterations": settings.iterations, "finite": bool(rollout.finite), "frames": int(len(energy)),
            "kinetic_energy_peak_j": float(energy.max()) if len(energy) else None,
            "mean_earlier_j": float(earlier.mean()) if len(earlier) else None,
            "mean_last_j": float(last.mean()) if len(last) else None,
            "slope_j_per_s": slope,
            # "does not grow": the last quarter second holds no more energy than the one before it
            # (5% and 1e-6 J of slack for the noise of a body at rest).
            "passed": bool(rollout.finite and len(last) and last.mean() <= 1.05 * earlier.mean() + 1.0e-6)}
    result["rest_energy"] = rest
    result["passed"] = bool(passed and rest["passed"])
    print(f"T1 at K = {settings.iterations}: kinetic energy of the last 0.5 s: {rest['mean_earlier_j']:.3e} J then "
          f"{rest['mean_last_j']:.3e} J, slope {slope:.3e} J/s, passed {rest['passed']}")
    return result


def measure_paced(args) -> dict:
    """Does a frame cost the same in play as in the timed pass of the bench?
    The bench runs its frames back to back: the GPU never rests. Play runs
    one frame every 16.67 ms and the GPU rests in between, and a GPU that
    rests can lower its clocks. The same test (``--test``, T3 by default)
    with reserved buffers, ``--repeats`` times in each of two ways, in turn:
    back to back, and one frame every 16.67 ms (the process sleeps for the
    rest of the frame). Information for M1, not a gate of M0."""
    import torch

    mesh = bench.load_mesh(args.mesh)
    base = parse_settings(args.set, args.preset)
    scene = S.proxy_scene(args.test, mesh, base, **grids.scenes_for(args.preset)[args.test])
    gate = bench.gate_pass(scene, base, mesh, checks=False)
    settings = base.with_(**bench.reserves_from_peaks(gate["buffers"]))
    frames = int(round(scene.duration / FRAME_DT))
    substeps = settings.substeps()
    load = benchenv.load_report()
    sim = Sim(scene, settings)
    sim.step(30 * substeps)
    period = 1.0 / 60.0
    runs = {"back to back": [], "paced at 60 Hz": []}
    for _ in range(args.repeats):
        for label, times in runs.items():
            sim.set_state(scene.positions, scene.velocity, 0.0)
            run = []
            for frame in range(frames):
                torch.cuda.synchronize()
                start = time.perf_counter()
                sim.step(substeps)
                torch.cuda.synchronize()
                elapsed = time.perf_counter() - start
                if frame:                                    # the first frame after set_state runs on the host
                    run.append(elapsed * 1000.0)
                if label != "back to back" and elapsed < period:
                    time.sleep(period - elapsed)
            times.append(run)
    result = {"mesh": args.mesh, "preset": args.preset, "test": args.test, "settings": settings.to_dict(),
              "gpu_before": bench.gpu_line(), "load": load, "clean": load["clean"], "repeats": args.repeats,
              "frames_per_run": frames - 1, "ways": {}}
    for label, times in runs.items():
        every = np.concatenate([np.asarray(run) for run in times])
        by_frame = np.median(np.asarray(times), axis=0)      # the same frame in every repetition
        result["ways"][label] = {
            "median_ms": float(np.median(every)), "p95_ms": float(np.percentile(every, 95)),
            "p99_ms": float(np.percentile(every, 99)), "max_ms": float(every.max()),
            "over_10_ms": int((every > 10.0).sum()), "over_hitch": int((every > 1000.0 / 60.0).sum()),
            "frames": int(len(every)), "slowest_frame_median_ms": float(by_frame.max()),
            "slowest_frame": int(by_frame.argmax()) + 1, "frame_median_ms": [round(float(v), 3) for v in by_frame],
        }
        row = result["ways"][label]
        print(f"{label}: median {row['median_ms']:.2f} ms, p95 {row['p95_ms']:.2f}, p99 {row['p99_ms']:.2f}, "
              f"max {row['max_ms']:.2f}, slowest frame (median of the repetitions) {row['slowest_frame_median_ms']:.2f} ms "
              f"at frame {row['slowest_frame']}, {row['over_10_ms']} of {row['frames']} frames over 10 ms")
    a, b = result["ways"]["back to back"], result["ways"]["paced at 60 Hz"]
    result["paced_over_back_to_back"] = {"median": b["median_ms"] / a["median_ms"], "p99": b["p99_ms"] / a["p99_ms"]}
    print(f"paced / back to back: median x {b['median_ms'] / a['median_ms']:.2f}, p99 x {b['p99_ms'] / a['p99_ms']:.2f}")
    return result


COMMANDS = {"floor": measure_floor, "spikes": measure_spikes, "squash": measure_squash, "recapture": measure_recapture, "profile": measure_profile,
            "iself": measure_iself, "chaos": measure_chaos, "paced": measure_paced}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--preset", default="gummy", choices=sorted(bench.PRESETS))
    parser.add_argument("--presets", nargs="*", default=list(bench.PRESETS))
    parser.add_argument("--set", action="append", help="a solver setting, as key=json")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--lower", type=float, default=2.0, help="seconds of the slow plate descent (squash)")
    parser.add_argument("--duration", type=float, default=4.0)
    parser.add_argument("--name", help="name of the result file (default: the command)")
    parser.add_argument("--test", default="T3", choices=["T1", "T2", "T3"], help="the test of command paced")
    args = parser.parse_args(argv)

    benchenv.note_baseline()
    timing = args.command in ("recapture", "profile", "iself", "spikes", "paced")
    with benchenv.BenchFlag(f"m0_measure {args.command}", active=timing):
        result = COMMANDS[args.command](args)
    result["gpu_after"] = bench.gpu_line()
    path = out_path(args.name or args.command)
    bench._atomic_json(path, result)
    print(f"wrote runs/m0/{path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
