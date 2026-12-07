#!/usr/bin/env python3
"""The spring gate of section 7 for the grab and the pins (M1 item C).

"Hold the spring loaded for 3 s; the one-frame error of section 11 passes;
kinetic energy does not grow; I_self = 0; the frame gate holds." The tool
finds the strongest stiffness (N/m) and the highest force cap (N) that pass.

    source scripts/env.sh
    python scripts/m1_spring.py check --kind grab --preset jelly      # every gate but the frame time
    python scripts/m1_spring.py check --kind cap --preset jelly --stiffness 3000
    python scripts/m1_spring.py time --kind grab --preset jelly --stiffness 3000 --name spring_time_grab_jelly_r1
    python scripts/m1_spring.py report

The loaded holds (Boop at the chosen setting of the preset, the room of M0):

* grab, case ``head``: Boop starts in its rest pose 0.45 m over the floor
  and hangs from a grab at the top of its head. Case ``hand``: from a grab
  at one hand (the body swings under it).
* pin, case ``hands``: it hangs from a pin at each hand. Case ``hand``: from
  one pin at one hand.
* cap, case ``tug``: Boop stands on the floor with a pin at each foot. A grab
  at the head pulls up with its target 1 m away, so its force is the cap.

Each run is 1 s of loading and then the hold of 3 s. The rules, written
before the first run (docs/worklog/fable-m1.md, D5):

* one-frame error: from 24 states of the hold, one frame at the setting of
  the game against one frame at ``K_ref``. Every state within 3 mm RMS.
  ``K_ref`` starts at 60 and doubles until one more doubling moves the
  result by less than 0.3 mm RMS (on every third state).
* kinetic energy: the largest value of the third second of the hold is at
  most 1.05 times the largest value of the second second, plus 0.5 mJ.
* ``I_self`` = 0 after every frame of the hold.
* no NaN and no step-size divergence (every test, section 10).
* the frame gate: ``sim_p99`` of the 4 s at the pace of 60 Hz is at most
  12 ms (command ``time``, on a quiet GPU, three runs).

A value is "the strongest that passes" when it passes in every case of its
kind and every weaker value of the ladder passes too.
"""
from __future__ import annotations

import argparse
import atexit
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from physics import bench, benchenv, reference  # noqa: E402
from physics import game_settings as G  # noqa: E402
from physics.paths import runs_dir  # noqa: E402

FRAME = 1.0 / 60.0
LOAD_FRAMES = 60
HOLD_FRAMES = 180
RAMP_FRAMES = 15                # the target of the tug moves for this long
HANG_HEIGHT = 0.45
TUG_REACH = 1.0
STATES = 24
ONE_FRAME_LIMIT = reference.ONE_FRAME_LIMIT
KE_FACTOR, KE_FLOOR = 1.05, 0.5e-3
K_REF_MAX = 480
LIMIT_MS = 12.0
GRAB_SLOT = 16
NOT_CLEAN = 11

STIFFNESS = (500, 1000, 2000, 3000, 5000, 8000, 12000, 20000, 30000, 50000, 80000)
CAPS = (20, 40, 60, 100, 150, 200, 300)
CASES = {"grab": ("head", "hand"), "pin": ("hands", "hand"), "cap": ("tug",)}
FREE_CAP = 1.0e4                # a cap that a hanging Boop never reaches: the ladder of the stiffness reads the spring


def out_path(name: str) -> Path:
    folder = runs_dir() / "m1"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def picks_of(mesh) -> dict:
    """The picked vertices: the top of the head, the tip of each hand, the sole of each foot."""
    rest = np.asarray(mesh.verts, dtype=np.float64)
    sets = mesh.vertex_sets
    centre = rest.mean(0)

    def best(name, score):
        ids = np.asarray(sets[name], dtype=np.int64)
        return int(ids[np.argmax(score(rest[ids]))])

    return {"head": best("head", lambda p: p[:, 1]),
            "hand_l": best("hand_l", lambda p: np.linalg.norm(p - centre, axis=1)),
            "hand_r": best("hand_r", lambda p: np.linalg.norm(p - centre, axis=1)),
            "foot_l": best("foot_l", lambda p: -p[:, 1]),
            "foot_r": best("foot_r", lambda p: -p[:, 1])}


class Rig:
    """One solver of the game for a preset, and the loaded holds on it."""

    def __init__(self, preset: str, mesh_name: str = "boop"):
        from tools.intersections import IntersectionCounter
        from tools.inverted_tets import InvertedTetCounter

        from physics.game_sim import GameSim

        self.preset = preset
        self.mesh = bench.load_mesh(mesh_name)
        self.settings = G.solver_settings(preset)
        rest = np.asarray(self.mesh.verts, dtype=np.float64)
        self.floor_start = rest + np.array([0.0, 0.003 - rest[:, 1].min(), 0.0])
        self.hang_start = self.floor_start + np.array([0.0, HANG_HEIGHT, 0.0])
        self.sim = GameSim(self.mesh, self.settings, positions=self.floor_start)
        self.substeps = self.settings.substeps()
        self.picks = picks_of(self.mesh)
        self.intersections = IntersectionCounter(self.sim.surface_faces, self.mesh.num_verts)
        self.inversions = InvertedTetCounter(self.mesh.verts, self.sim.tets)
        self.mass = float(self.sim.vertex_mass.sum())
        self.base_iterations = int(self.settings.iterations)
        self.sim.step(4 * self.substeps)                  # the graph of the solver exists

    def springs(self, kind: str, case: str, stiffness: float, cap: float) -> list:
        """Set the springs of a case on the state that is loaded. Returns [(slot, final target)]."""
        from physics.game_energy import HANDLES

        sim, picks = self.sim, self.picks
        for slot in range(HANDLES):
            sim.clear_handle(slot)
        if case == "tug":
            parts = [(0, picks["foot_l"], G.PIN["radius"], stiffness, FREE_CAP, 0.0),
                     (1, picks["foot_r"], G.PIN["radius"], stiffness, FREE_CAP, 0.0),
                     (GRAB_SLOT, picks["head"], G.GRAB["radius"], stiffness, cap, TUG_REACH)]
        else:
            slot, radius = (GRAB_SLOT, G.GRAB["radius"]) if kind == "grab" else (0, G.PIN["radius"])
            names = {"head": ["head"], "hand": ["hand_l"], "hands": ["hand_l", "hand_r"]}[case]
            parts = [(slot + index, picks[name], radius, stiffness, cap, 0.0) for index, name in enumerate(names)]
        targets = []
        for slot, vertex, radius, k, limit, reach in parts:
            sim.grab(slot, vertex, radius, (0.0, 0.0, 0.0), stiffness=k, cap=limit)
            start = sim.handle_centre(slot)
            sim.move_handle(slot, start, snap=True)
            targets.append((slot, start, start + np.array([0.0, reach, 0.0])))
        return targets

    def begin(self, kind: str, case: str, stiffness: float, cap: float) -> list:
        self.sim.set_iterations(self.base_iterations)
        start = self.floor_start if case == "tug" else self.hang_start
        self.sim.set_state(start, np.zeros_like(start), 0.0)
        return self.springs(kind, case, stiffness, cap)

    def move(self, targets, frame: int) -> None:
        share = min(1.0, (frame + 1) / RAMP_FRAMES)
        for slot, start, final in targets:
            self.sim.move_handle(slot, start + share * (final - start))

    def one_frame(self, snaps, index: int, iterations: int) -> np.ndarray:
        """One frame from the state ``index`` at ``iterations``, with the history of one frame before it."""
        sim = self.sim
        previous, state = snaps[index - 1], snaps[index]
        sim.set_iterations(iterations)
        sim.set_state(previous["positions"], previous["velocity"], previous["time"])
        sim.step(self.substeps)
        sim.set_state(state["positions"], state["velocity"], state["time"], keep_history=True)
        sim.step(self.substeps)
        if not sim.is_finite():
            return np.full(np.shape(state["positions"]), np.nan, dtype=np.float32)
        return sim.positions.cpu().numpy()


def check_case(rig: Rig, kind: str, case: str, stiffness: float, cap: float, hold_frames: int = HOLD_FRAMES) -> dict:
    sim = rig.sim
    targets = rig.begin(kind, case, stiffness, cap)
    frames = LOAD_FRAMES + int(hold_frames)
    energy, crossing, inverted, scales, force, snaps = [], [], [], [], [], {}
    finite = True
    for frame in range(frames):
        rig.move(targets, frame)
        sim.step(rig.substeps)
        if not sim.is_finite():
            finite = False
            break
        energy.append(sim.kinetic_energy())
        crossing.append(int(rig.intersections.count(sim.positions)))
        inverted.append(int(rig.inversions.count(sim.positions)))
        scales.append(sim.step_scale())
        pull = sim.handle_forces()
        force.append([float(np.linalg.norm(pull[slot])) for slot, _, _ in targets])
        if frame >= LOAD_FRAMES - 1:
            snaps[frame] = sim.snapshot()
    row = {"kind": kind, "case": case, "stiffness": float(stiffness), "cap": float(cap), "preset": rig.preset,
           "finite": finite, "frames": len(energy), "mass_kg": rig.mass}
    if not finite:
        row.update(passed=False, gates={"finite": False}, reason=f"not finite at frame {len(energy)}")
        return row
    energy, crossing, force = np.asarray(energy), np.asarray(crossing), np.asarray(force)
    hold = slice(LOAD_FRAMES, frames)
    second = energy[LOAD_FRAMES + 60:LOAD_FRAMES + 120].max()
    third = energy[LOAD_FRAMES + 120:LOAD_FRAMES + 180].max()
    stretch = [float(np.linalg.norm(final - sim.handle_centre(slot))) for slot, _, final in targets]
    volume, depth, speed = sim.volume_ratio(), sim.room_depth(), sim.max_speed()
    divergence = reference.step_scale_divergence(scales)

    # The one-frame error, on states of the hold.
    chosen = [int(v) for v in np.linspace(LOAD_FRAMES, frames - 1, STATES).round()]
    candidate = [rig.one_frame(snaps, index, rig.base_iterations) for index in chosen]
    k_ref, converged, history = reference.K_REF_START, False, []
    subset = list(range(0, STATES, 3))
    current = {i: rig.one_frame(snaps, chosen[i], k_ref) for i in subset}
    while True:
        if 2 * k_ref > K_REF_MAX:
            break
        doubled = {i: rig.one_frame(snaps, chosen[i], 2 * k_ref) for i in subset}
        change = max(reference.rms_difference(current[i], doubled[i]) for i in subset)
        history.append({"k": k_ref, "k_doubled": 2 * k_ref, "rms_max_mm": 1000.0 * change})
        if np.isfinite(change) and change < reference.K_REF_TOLERANCE:
            converged = True
            break
        k_ref, current = 2 * k_ref, doubled
    exact = [current[i] if i in current else rig.one_frame(snaps, chosen[i], k_ref) for i in range(STATES)]
    rms = np.array([reference.rms_difference(a, b) for a, b in zip(candidate, exact)])
    one_frame_ok = bool(converged and np.isfinite(rms).all() and rms.max() <= ONE_FRAME_LIMIT)
    rig.sim.set_iterations(rig.base_iterations)

    gates = {"finite": True,
             "one_frame": one_frame_ok,
             "kinetic_energy": bool(third <= KE_FACTOR * second + KE_FLOOR),
             "i_self": bool(crossing[hold].max() == 0),
             "step_scale": not divergence["diverged"]}
    row.update(
        passed=all(gates.values()), gates=gates,
        one_frame_mm={"max": 1000.0 * float(np.nanmax(rms)), "mean": 1000.0 * float(np.nanmean(rms)),
                      "k_ref": k_ref, "k_ref_converged": converged, "k_ref_history": history},
        ke_j={"load_max": float(energy[:LOAD_FRAMES].max()), "first_second_max": float(energy[hold][:60].max()),
              "second_second_max": float(second), "third_second_max": float(third), "end": float(energy[-1])},
        i_self={"hold_max": int(crossing[hold].max()), "load_max": int(crossing[:LOAD_FRAMES].max())},
        inverted={"hold_max": int(np.max(inverted[LOAD_FRAMES:])), "end": int(inverted[-1])},
        force_n={"hold_mean": [float(v) for v in force[hold].mean(0)], "hold_max": [float(v) for v in force[hold].max(0)]},
        stretch_mm=[1000.0 * v for v in stretch], volume_ratio=volume, depth_mm=1000.0 * depth, max_speed=speed,
        step_scale=divergence, ke_series_mj=[round(1000.0 * float(v), 3) for v in energy],
        hold_frames=int(hold_frames),
        ke_second_max_mj=[round(1000.0 * float(energy[start:start + 60].max()), 3)
                          for start in range(LOAD_FRAMES, frames, 60)])
    return row


def command_check(args) -> int:
    name = args.name or f"spring_{args.kind}_{args.preset}"
    path = out_path(name)
    result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"tool": "m1-spring-1", "rows": []}
    done = {(row["case"], row["stiffness"], row["cap"]) for row in result["rows"]}
    report = benchenv.wait_until_clean(timeout=args.wait, share_with_training=True,
                                       log=lambda line: print(line, flush=True))
    if not report["clean"]:
        print(f"PAUSED: needs GPU ({'; '.join(report['reasons'])}). Owed: {name}")
        return NOT_CLEAN
    untimed = benchenv.UntimedFlag(f"m1_spring {name}")
    untimed.__enter__()
    atexit.register(untimed.__exit__)
    rig = Rig(args.preset, args.mesh)
    result.update(kind=args.kind, preset=args.preset, settings=rig.settings.to_dict(), picks=rig.picks,
                  gpu=bench.gpu_line(), mass_kg=rig.mass)
    if args.kind == "cap":
        plan = [("tug", float(args.stiffness), float(cap)) for cap in (args.values or CAPS)]
    else:
        plan = [(case, float(k), FREE_CAP) for k in (args.values or STIFFNESS) for case in CASES[args.kind]
                if not args.cases or case in args.cases]
    for case, stiffness, cap in plan:
        if (case, stiffness, cap) in done:
            continue
        if benchenv.game_processes():
            print(f"PAUSED: needs GPU (a game runs). Owed: {name}")
            return NOT_CLEAN
        row = check_case(rig, args.kind, case, stiffness, cap, hold_frames=int(round(60.0 * args.hold_seconds)))
        result["rows"].append(row)
        bench._atomic_json(path, result)
        if row["finite"]:
            failed = [gate for gate, ok in row["gates"].items() if not ok]
            print(f"{args.preset} {args.kind:4s} {case:5s} k {stiffness:7.0f} cap {cap:6.0f}: "
                  f"one-frame {row['one_frame_mm']['max']:.2f} mm (K_ref {row['one_frame_mm']['k_ref']}), "
                  f"KE {1000 * row['ke_j']['second_second_max']:.2f} -> {1000 * row['ke_j']['third_second_max']:.2f} mJ, "
                  f"I_self {row['i_self']['hold_max']}, inverted {row['inverted']['hold_max']}, "
                  f"force {max(row['force_n']['hold_mean']):.1f} N, stretch {max(row['stretch_mm']):.1f} mm | "
                  f"{'PASS' if row['passed'] else 'FAIL: ' + ', '.join(failed)}", flush=True)
        else:
            print(f"{args.preset} {args.kind:4s} {case:5s} k {stiffness:7.0f} cap {cap:6.0f}: FAIL: {row['reason']}",
                  flush=True)
    print(f"wrote runs/m1/{path.name}")
    return 0


def command_time(args) -> int:
    from m1_measure import Pacer, _stats

    kind = args.kind
    case_list = CASES[kind]
    name = args.name or f"spring_time_{kind}_{args.preset}"
    benchenv.note_baseline()
    with benchenv.HostLoad() as host, benchenv.BenchFlag(f"m1_spring {name}", active=True) as flag:
        if args.leave_flag:
            flag.leave()
        time.sleep(5.0)
        report = benchenv.wait_until_clean(host=host, timeout=args.wait, flag=flag,
                                           log=lambda line: print(line, flush=True))
        if not report["clean"]:
            print(f"PAUSED: needs GPU ({'; '.join(report.get('reasons', []))}). Owed: {name}", flush=True)
            return NOT_CLEAN
        rig = Rig(args.preset, args.mesh)
        cap = float(args.cap) if kind == "cap" else FREE_CAP
        result = {"tool": "m1-spring-time-1", "kind": kind, "preset": args.preset, "stiffness": float(args.stiffness),
                  "cap": cap, "limit_ms": LIMIT_MS, "gpu_before": bench.gpu_line(), "cases": {}, "clean": True}
        pacer = Pacer("warm")
        frames = LOAD_FRAMES + HOLD_FRAMES
        for _ in range(120):                              # the pace of play before the first case
            pacer.frame(rig.sim, rig.substeps)
        for case in case_list:
            targets = rig.begin(kind, case, float(args.stiffness), cap)
            times = []
            for frame in range(frames):
                rig.move(targets, frame)
                times.append(pacer.frame(rig.sim, rig.substeps))
            stats = _stats(times[1:])                       # the first frame after a new state runs on the host
            load = benchenv.load_report(host=host)
            stats.update(clean=load["clean"], finite=rig.sim.is_finite(), passes=bool(stats["p99_ms"] <= LIMIT_MS))
            result["clean"] = result["clean"] and load["clean"]
            result["cases"][case] = stats
            print(f"{args.preset} {kind} {case} k {args.stiffness:g} cap {cap:g}: median {stats['median_ms']:.2f}, "
                  f"p99 {stats['p99_ms']:.2f}, max {stats['max_ms']:.2f} ms | clean {load['clean']} | "
                  f"{'PASS' if stats['passes'] else 'FAIL'}", flush=True)
        pacer.close()
        result["gpu_after"] = bench.gpu_line()
    path = out_path(name)
    bench._atomic_json(path, result)
    print(f"wrote runs/m1/{path.name}  clean: {result['clean']}")
    return 0


def strongest(rows, cases, key: str):
    """The strongest value of ``key`` that passes in every case, with every weaker value passing too."""
    values = sorted({row[key] for row in rows})
    best = None
    for value in values:
        mine = [row for row in rows if row[key] == value]
        if {row["case"] for row in mine} >= set(cases) and all(row["passed"] for row in mine):
            best = value
        else:
            break
    return best


def command_report(args) -> int:
    folder = runs_dir() / "m1"
    print("| Kind | Preset | Value | Case | One-frame error, mm (K_ref) | KE, 2nd to 3rd second, mJ | I_self | Inverted | "
          "Force, N | Stretch, mm | Result |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    summary = []
    for path in sorted(folder.glob("spring_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("tool") != "m1-spring-1":
            continue
        kind, key = data["kind"], "cap" if data["kind"] == "cap" else "stiffness"
        for row in sorted(data["rows"], key=lambda r: (r[key], r["case"])):
            if not row["finite"]:
                print(f"| {kind} | {row['preset']} | {row[key]:g} | {row['case']} | - | - | - | - | - | - | FAIL: {row['reason']} |")
                continue
            failed = [gate for gate, ok in row["gates"].items() if not ok]
            print(f"| {kind} | {row['preset']} | {row[key]:g} | {row['case']} | {row['one_frame_mm']['max']:.2f} "
                  f"({row['one_frame_mm']['k_ref']}) | {1000 * row['ke_j']['second_second_max']:.2f} to "
                  f"{1000 * row['ke_j']['third_second_max']:.2f} | {row['i_self']['hold_max']} | "
                  f"{row['inverted']['hold_max']} | {max(row['force_n']['hold_mean']):.1f} | "
                  f"{max(row['stretch_mm']):.1f} | {'pass' if row['passed'] else 'FAIL: ' + ', '.join(failed)} |")
        summary.append((kind, data["preset"], key, strongest(data["rows"], CASES[kind], key)))
    print()
    for kind, preset, key, value in summary:
        print(f"{kind} on {preset}: the strongest {key} that passes: {value}")
    times = sorted(folder.glob("spring_time_*.json"))
    if times:
        print()
        print("| Kind | Preset | Stiffness | Cap | Case | Median, ms | `sim_p99`, ms | Max, ms | Clean | Result |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for path in times:
            data = json.loads(path.read_text(encoding="utf-8"))
            for case, stats in data["cases"].items():
                print(f"| {data['kind']} | {data['preset']} | {data['stiffness']:g} | {data['cap']:g} | {case} | "
                      f"{stats['median_ms']:.2f} | {stats['p99_ms']:.2f} | {stats['max_ms']:.2f} | {stats['clean']} | "
                      f"{'pass' if stats['passes'] else 'FAIL'} |")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["check", "time", "report"])
    parser.add_argument("--kind", default="grab", choices=sorted(CASES))
    parser.add_argument("--preset", default="gummy", choices=list(G.VALID_PRESETS))
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--values", nargs="+", type=float, help="the ladder: stiffness in N/m, or caps in N for --kind cap")
    parser.add_argument("--stiffness", type=float, default=G.GRAB["stiffness"])
    parser.add_argument("--cap", type=float, default=G.GRAB["cap"])
    parser.add_argument("--wait", type=float, default=1800.0, help="seconds to wait for the GPU")
    parser.add_argument("--leave-flag", action="store_true")
    parser.add_argument("--name")
    parser.add_argument("--cases", nargs="+", help="check: only these cases of the kind")
    parser.add_argument("--hold-seconds", type=float, default=HOLD_FRAMES / 60.0,
                        help="check: seconds of the hold (the gate reads seconds 2 and 3; a longer hold shows "
                             "the kinetic energy of each later second)")
    args = parser.parse_args(argv)
    return {"check": command_check, "time": command_time, "report": command_report}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
