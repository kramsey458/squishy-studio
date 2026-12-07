#!/usr/bin/env python3
"""The single measurements of M1 that are not part of a settings sweep.

    source scripts/env.sh
    python scripts/m1_measure.py pace --preset gummy --test T3 --rules none fill:1.0

``pace``: the frame time in play. The bench of M0 runs its frames back to
back, so the GPU never rests. Play runs one frame every 16.67 ms, and a GPU
that rests lowers its clocks. For each rule of ``--rules``, in the order
given and never in turn with another rule:

1. the process leaves the GPU alone for ``--idle`` seconds (a load reading is
   taken there);
2. ``--rest`` seconds of rest at 60 Hz: Boop lies settled on the floor and
   the solver steps one frame every 16.67 ms, with the rule applied;
3. the test starts (the throw of T3, the squash of T2) and runs at 60 Hz with
   the rule applied: "the first run after the rest";
4. the test repeats at 60 Hz with the rule applied until ``--frames`` timed
   frames are taken: "continuous play".

Rules (what the server does between two frames):

    none        it sleeps
    warm        the keep-warm thread of the game (physics/keepwarm.py): small
                pieces of GPU work in the free time, from a thread of its own
    warm:N      the same with pieces of 2^N floats (warm is warm:18)
    pause:B     as warm, but the rest is a true pause (no frame at all, as
                when no player is connected); then GPU work for B seconds
                (``KeepWarm.burst``) and the test starts
    fill:F      steady GPU work for the last fraction F of the free time,
                in the loop itself (fill:1.0 is all of it)
    b2b         no pace: the next frame starts at once (the M0 way)

"The first hit" of T3 is the wall hit of the first run after the rest: the
frames from the first frame whose time is 1.25 times the time of free
flight (frames 2 to 8, medians of continuous play) to 12 frames later.

One result file for each call: ``runs/m1/<name>.json``. The first frame
after a new state is not timed (it is reported), as in the bench.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench, benchenv, grids  # noqa: E402
from physics import scenes as S  # noqa: E402
from physics.paths import runs_dir  # noqa: E402
from physics.keepwarm import KeepWarm  # noqa: E402
from physics.sim import SimSettings, make_sim  # noqa: E402

PERIOD = 1.0 / 60.0
LIMIT_MS = 12.0                 # section 13: sim_p99 of M1
NOT_CLEAN = 11
FILL_MARGIN = 0.0003            # seconds before the next frame at which the steady work stops
FILL_ELEMENTS = 1 << 18


def out_path(name: str) -> Path:
    folder = runs_dir() / "m1"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def chosen_settings(preset: str, pairs=None) -> SimSettings:
    """The M0 setting of a preset, with ``key=json`` changes."""
    import json

    changes = grids.base_settings(preset, **grids._base(preset), dt=1.0 / 300.0, iterations=grids.CHOSEN_K[preset],
                                  query_radius=grids.CHOSEN_RADIUS)
    for pair in pairs or []:
        key, _, value = pair.partition("=")
        try:
            changes[key] = json.loads(value)
        except json.JSONDecodeError:
            changes[key] = value
    return SimSettings().with_(**bench._tupled(changes))


class ClockLog:
    """The clock, the power state and the power of the GPU, one reading every
    ``period`` seconds from ``nvidia-smi`` (a host program: it takes no GPU
    time). Each reading carries the label that was current."""

    def __init__(self, period: float = 1.0):
        self.period = period
        self.label = "start"
        self.rows = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="clock-log", daemon=True)

    def _run(self):
        while not self._stop.wait(self.period):
            label = self.label
            try:
                line = subprocess.run(["nvidia-smi", "--query-gpu=clocks.gr,pstate,power.draw,utilization.gpu",
                                       "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                                      check=True).stdout.strip().splitlines()[0]
                clock, pstate, power, load = (part.strip() for part in line.split(","))
                self.rows.append({"label": label, "clock_mhz": float(clock), "pstate": pstate, "power_w": float(power),
                                  "load": float(load)})
            except Exception:
                pass

    def __enter__(self):
        if self.period > 0.0:
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self.period > 0.0:
            self._thread.join(timeout=12.0)
        return False

    def summary(self, label: str) -> dict:
        rows = [row for row in self.rows if row["label"] == label]
        if not rows:
            return {"readings": 0}
        return {"readings": len(rows), "clock_mhz_min": min(r["clock_mhz"] for r in rows),
                "clock_mhz_median": float(np.median([r["clock_mhz"] for r in rows])),
                "power_w_median": float(np.median([r["power_w"] for r in rows])),
                "load_median": float(np.median([r["load"] for r in rows])),
                "pstates": sorted({r["pstate"] for r in rows})}


class Pacer:
    """Runs frames by one rule and times each of them."""

    def __init__(self, rule: str):
        import torch

        self.torch = torch
        self.rule = rule
        self.fraction = float(rule.split(":", 1)[1]) if rule.startswith("fill:") else 0.0
        self.burst = float(rule.split(":", 1)[1]) if rule.startswith("pause:") else None
        warm = rule.split(":")[0] == "warm"
        size = int(rule.split(":", 1)[1]) if warm and ":" in rule else 18
        self.warm = KeepWarm(enabled=warm or self.burst is not None, piece_elements=1 << size)
        self.filler = torch.zeros(FILL_ELEMENTS, dtype=torch.float32, device="cuda") if self.fraction > 0.0 else None
        self.next_tick = None
        self.fill_seconds = 0.0
        self.free_seconds = 0.0

    def restart(self):
        self.next_tick = None

    def _between(self, now: float):
        """What the server does from the end of a frame to the next tick."""
        free = self.next_tick - now
        if free <= 0.0:
            self.next_tick = now                               # the frame overran: the next one starts at once
            return
        self.free_seconds += free
        if self.fraction > 0.0:
            fill_from = self.next_tick - self.fraction * free
            if fill_from > now:
                time.sleep(fill_from - now)
            started = time.perf_counter()
            while time.perf_counter() < self.next_tick - FILL_MARGIN:
                self.filler.add_(1.0)
                self.filler.mul_(0.5)
                self.torch.cuda.synchronize()
            self.fill_seconds += time.perf_counter() - started
        remaining = self.next_tick - time.perf_counter()
        if remaining > 0.0:
            time.sleep(remaining)

    def frame(self, sim, substeps: int) -> float:
        """One frame at its tick. Returns its time in milliseconds."""
        torch = self.torch
        if self.rule != "b2b":
            now = time.perf_counter()
            if self.next_tick is None:
                self.next_tick = now
            else:
                self._between(now)
            self.next_tick += PERIOD
        with self.warm.frame():
            torch.cuda.synchronize()
            start = time.perf_counter()
            sim.step(substeps)
            torch.cuda.synchronize()
            return (time.perf_counter() - start) * 1000.0

    def close(self):
        self.warm.close()


def _stats(values) -> dict:
    values = np.asarray(values, dtype=np.float64)
    return {"frames": int(len(values)), "median_ms": float(np.median(values)), "p95_ms": float(np.percentile(values, 95)),
            "p99_ms": float(np.percentile(values, 99)), "max_ms": float(values.max()),
            "over_limit": int((values > LIMIT_MS).sum()), "over_hitch": int((values > 1000.0 * PERIOD).sum())}


def measure_pace(args, host, clocks) -> dict:
    mesh = bench.load_mesh(args.mesh)
    base = chosen_settings(args.preset, args.set)
    scene = S.proxy_scene(args.test, mesh, base, analytic=args.analytic,
                          **grids.scenes_for(args.preset)[args.test])
    gate = bench.gate_pass(scene, base, mesh, checks=False)
    settings = base.with_(**bench.reserves_from_peaks(gate["buffers"]))
    substeps = settings.substeps()
    frames = int(round(scene.duration / (substeps * settings.dt)))

    rest_scene = S.proxy_scene("T0", mesh, base, analytic=args.analytic)
    rest = make_sim(rest_scene, base)
    rest.step(int(round(args.settle / settings.dt)))            # Boop falls and lies still on the floor
    sim = make_sim(scene, settings)
    sim.step(30 * substeps)

    result = {"tool": "m1-pace-4", "analytic": bool(args.analytic), "mesh": args.mesh, "preset": args.preset, "test": args.test,
              "settings": settings.to_dict(), "limit_ms": LIMIT_MS, "rest_seconds": args.rest, "idle_seconds": args.idle,
              "frames_per_run": frames - 1, "gpu_before": bench.gpu_line(), "rules": {}, "order": list(args.rules),
              "clock_period": args.clock_period}
    clean = True
    for rule in args.rules:
        pacer = Pacer(rule)
        clocks.label = f"{rule} idle"
        import torch

        torch.cuda.synchronize()
        time.sleep(max(args.idle, bench.IDLE_BEFORE_READING))
        load = benchenv.load_report(host=host)
        clean = clean and load["clean"]

        clocks.label = f"{rule} rest"
        if pacer.burst is None:
            rest_times = [pacer.frame(rest, substeps) for _ in range(int(round(args.rest / PERIOD)))]
        else:                                                   # a true pause, then the warm-up of the game
            pacer.frame(rest, substeps)
            time.sleep(args.rest)
            pacer.warm.burst(pacer.burst)
            pacer.restart()
            rest_times = [0.0, 0.0]

        clocks.label = f"{rule} first"
        sim.set_state(scene.positions, scene.velocity, 0.0)
        first = [pacer.frame(sim, substeps) for _ in range(frames)]
        # A reading of the load right after the first run: work of another program during the run makes it
        # not clean (the reading before the run cannot see that). The keep-warm work goes on meanwhile.
        time.sleep(bench.IDLE_BEFORE_READING)
        load_first = benchenv.load_report(host=host)
        clean = clean and load_first["clean"]
        pacer.restart()

        clocks.label = f"{rule} play"
        play, by_run = [], []
        while len(play) < args.frames:
            sim.set_state(scene.positions, scene.velocity, 0.0)
            run = [pacer.frame(sim, substeps) for _ in range(frames)]
            by_run.append(run)
            play.extend(run[1:])                                # the first frame after a new state runs on the host
        clocks.label = f"{rule} end"
        pacer.close()
        time.sleep(0.2)
        profile = np.median(np.asarray(by_run), axis=0)
        flight = float(np.median(profile[2:9]))
        over = np.nonzero(profile[2:] > 1.25 * flight)[0]
        hit = None
        if args.test == "T3" and len(over):
            begin = int(over[0]) + 2
            window = first[begin:begin + 13]
            hit = {"from_frame": begin, "frames": len(window), "max_ms": float(max(window)),
                   "flight_median_ms": flight}
        row = {
            "load": load, "load_after_first": load_first, "clean": bool(load["clean"] and load_first["clean"]),
            "rest": _stats(rest_times[1:]),
            "first": {**_stats(first[1:]), "state_frame_ms": first[0], "slowest_frame": int(np.argmax(first[1:])) + 1,
                      "frame_ms": [round(v, 3) for v in first], "hit": hit},
            "play": {**_stats(play), "runs": len(by_run), "state_frame_ms_max": max(run[0] for run in by_run),
                     "run_p99_ms": [float(np.percentile(run[1:], 99)) for run in by_run],
                     "run_max_ms": [float(max(run[1:])) for run in by_run],
                     "frame_median_ms": [round(float(v), 3) for v in profile]},
            "fill_share_of_free_time": (pacer.fill_seconds / pacer.free_seconds) if pacer.free_seconds else 0.0,
            "clock": {phase: clocks.summary(f"{rule} {phase}") for phase in ("idle", "rest", "first", "play")},
        }
        first_ms = hit["max_ms"] if hit is not None else row["first"]["p99_ms"]
        row["first_gate_ms"] = first_ms                     # T3: the first hit. T2: p99 of the first run.
        row["passes"] = bool(row["play"]["p99_ms"] <= LIMIT_MS and first_ms <= LIMIT_MS)
        result["rules"][rule] = row
        print(f"{args.preset} {args.test} {rule:9s} rest median {row['rest']['median_ms']:.2f} | first run: "
              f"{'hit' if hit else 'p99'} {first_ms:.2f} ms, max "
              f"{row['first']['max_ms']:.2f} ms at frame {row['first']['slowest_frame']}, p99 {row['first']['p99_ms']:.2f} | "
              f"play: median {row['play']['median_ms']:.2f}, p99 {row['play']['p99_ms']:.2f}, max {row['play']['max_ms']:.2f}, "
              f"{row['play']['over_limit']} of {row['play']['frames']} over {LIMIT_MS:g} ms | clock "
              f"{row['clock']['play'].get('clock_mhz_median')} MHz | clean {row['clean']} | "
              f"{'PASS' if row['passes'] else 'FAIL'}", flush=True)
    result["clean"] = clean
    result["finite"] = bool(sim.is_finite() and rest.is_finite())
    return result


COMMANDS = {"pace": measure_pace}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--preset", default="gummy", choices=sorted(bench.PRESETS))
    parser.add_argument("--test", default="T3", choices=["T1", "T2", "T3"])
    parser.add_argument("--set", action="append", help="a solver setting, as key=json")
    parser.add_argument("--rules", nargs="+", default=["none"])
    parser.add_argument("--analytic", action="store_true",
                        help="the solver of the game: analytic room and kinematic box (physics/game_sim.py)")
    parser.add_argument("--rest", type=float, default=5.0, help="seconds of rest at 60 Hz before the first run")
    parser.add_argument("--idle", type=float, default=3.0, help="seconds with no GPU work before each rule")
    parser.add_argument("--settle", type=float, default=3.0, help="seconds that Boop falls and settles, not timed")
    parser.add_argument("--frames", type=int, default=bench.TIMED_FRAMES_MIN, help="timed frames of continuous play")
    parser.add_argument("--wait-clean", type=float, default=0.0, help="seconds to wait for a quiet GPU at the start")
    parser.add_argument("--clock-period", type=float, default=0.0,
                        help="seconds between readings of the GPU clock (0: none; a reading can disturb a frame)")
    parser.add_argument("--name", help="name of the result file")
    parser.add_argument("--leave-flag", action="store_true",
                        help="leave runs/BENCH_ACTIVE fresh at the end: the caller runs the next timed job at once "
                             "and removes the file after the last one")
    args = parser.parse_args(argv)

    benchenv.note_baseline()
    name = args.name or f"{args.command}_{args.preset}_{args.test}"
    with benchenv.HostLoad() as host, benchenv.BenchFlag(f"m1_measure {name}", active=True) as flag,             ClockLog(args.clock_period) as clocks:
        if args.leave_flag:                              # a series of timed runs: the next one finds the flag fresh
            flag.leave()
        time.sleep(5.0)                                          # the first readings of the host CPU
        report = benchenv.wait_until_clean(host=host, timeout=args.wait_clean, flag=flag,
                                           log=lambda line: print(line, flush=True))
        if not report["clean"]:
            print(f"PAUSED: needs GPU ({'; '.join(report.get('reasons', []))}). Owed: {name}", flush=True)
            return NOT_CLEAN
        result = COMMANDS[args.command](args, host, clocks)
    result["gpu_after"] = bench.gpu_line()
    path = out_path(name)
    bench._atomic_json(path, result)
    print(f"wrote runs/m1/{path.name}  clean: {result['clean']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
