#!/usr/bin/env python3
"""The price of the guards of the game's truncation in frame time, side by side.

    source scripts/env.sh
    python scripts/m1_guard_cost.py --preset jelly              # T3 at 8.5 m/s
    python scripts/m1_guard_cost.py --preset gummy --test T2

The variants (``physics/grids.py``, ``GUARDS``: no guard, the hard room, the
room and the tets) run the same proxy test in turns, ``--rounds`` times, in
one process. Each frame is ``sim.step`` of one rendered frame between two
synchronisations of the GPU. The first frame of a run (the capture of the
graph) is left out.

By default this is an UNTIMED tool: it may run beside the training or
another job, and it does not hold ``runs/BENCH_ACTIVE``. With ``--quiet`` it
holds that flag and waits for a quiet GPU, as a timed benchmark does: the
other jobs yield. Its absolute times are not gate readings in either mode.
The differences between the variants are the information. The gate readings
come from the sweep ``m1guardtimes`` on a quiet GPU.

Result: ``runs/m1/guard_cost_<preset>_<test>.json``.
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench, benchenv  # noqa: E402
from physics import game_settings as G  # noqa: E402
from physics import grids  # noqa: E402
from physics.paths import runs_dir  # noqa: E402

NOT_CLEAN = 11


def one_run(mesh, preset: str, test: str, speed: float, changes: dict) -> dict:
    import torch

    from physics import scenes as S
    from physics.sim import make_sim

    settings = G.solver_settings(preset, **changes)
    options = {"speed": speed} if test == "T3" else {}
    scene = S.proxy_scene(test, mesh, settings, analytic=True, **options)
    sim = make_sim(scene, settings)
    substeps = settings.substeps()
    frames = int(round(scene.duration * 60.0))
    times = []
    for _ in range(frames):
        torch.cuda.synchronize(sim.device)
        start = time.perf_counter()
        sim.step(substeps)
        torch.cuda.synchronize(sim.device)
        times.append(1000.0 * (time.perf_counter() - start))
    values = np.asarray(times[1:])
    return {"frames": len(values), "median_ms": float(np.median(values)), "p99_ms": float(np.percentile(values, 99)),
            "max_ms": float(values.max()), "mean_ms": float(values.mean()),
            "slowest10_ms": float(np.sort(values)[-10:].mean()), "finite": bool(sim.is_finite()),
            "depth_mm": 1000.0 * sim.room_depth(), "frame_ms": [round(v, 3) for v in times]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--preset", default="jelly", choices=list(G.VALID_PRESETS))
    parser.add_argument("--test", default="T3", choices=["T1", "T2", "T3"])
    parser.add_argument("--speed", type=float, default=8.5, help="T3: the launch speed, m/s")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--wait", type=float, default=1800.0, help="seconds to wait for a game or a timed job to end")
    parser.add_argument("--quiet", action="store_true", help="hold runs/BENCH_ACTIVE and wait for a quiet GPU")
    parser.add_argument("--name")
    args = parser.parse_args(argv)

    name = args.name or f"guard_cost_{args.preset}_{args.test}"
    folder = runs_dir() / "m1"
    folder.mkdir(parents=True, exist_ok=True)
    with benchenv.BenchFlag(f"m1_guard_cost {name}", active=args.quiet) as flag,             benchenv.UntimedFlag(f"m1_guard_cost {name}", active=not args.quiet):
        report = benchenv.wait_until_clean(timeout=args.wait, share_with_training=not args.quiet,
                                           flag=flag if args.quiet else None,
                                           log=lambda line: print(line, flush=True))
        if not report["clean"]:
            print(f"PAUSED: needs GPU ({'; '.join(report.get('reasons', []))}). Owed: {name}", flush=True)
            return NOT_CLEAN
        mesh = bench.load_mesh(args.mesh)
        variants = {**grids.GUARDS,
                    "guard-scatter32": {**grids.GUARDS["guard"], **grids.GRID_BUILDS["scatter32"]}}
        runs = {variant: [] for variant in variants}
        for _ in range(args.rounds):
            for variant, changes in variants.items():
                runs[variant].append(one_run(mesh, args.preset, args.test, args.speed, changes))
        rows = {}
        for variant, done in runs.items():
            rows[variant] = {key: statistics.median(run[key] for run in done)
                             for key in ("median_ms", "p99_ms", "max_ms", "mean_ms", "slowest10_ms", "depth_mm")}
            rows[variant]["finite"] = all(run["finite"] for run in done)
        result = {"tool": "m1-guard-cost-1", "preset": args.preset, "test": args.test, "speed": args.speed,
                  "rounds": args.rounds, "quiet": bool(args.quiet), "gpu": bench.gpu_line(), "shared_with": report.get("shared_with_other_load")
                  or ("training" if report.get("shared_with_training") else None), "rows": rows, "runs": runs}
        bench._atomic_json(folder / f"{name}.json", result)
    base = rows["none"]
    how = "quiet GPU" if args.quiet else "untimed"
    print(f"{args.preset} {args.test}: frame time in ms, median of {args.rounds} rounds ({how}, side by side)")
    for variant, row in rows.items():
        print(f"  {variant:16s} mean {row['mean_ms']:6.2f} ({row['mean_ms'] - base['mean_ms']:+.2f})  median "
              f"{row['median_ms']:6.2f} ({row['median_ms'] - base['median_ms']:+.2f})  p99 {row['p99_ms']:6.2f} "
              f"({row['p99_ms'] - base['p99_ms']:+.2f})  slowest 10 {row['slowest10_ms']:6.2f} "
              f"({row['slowest10_ms'] - base['slowest10_ms']:+.2f})  depth {row['depth_mm']:.3f} mm")
    print(f"wrote runs/m1/{name}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
