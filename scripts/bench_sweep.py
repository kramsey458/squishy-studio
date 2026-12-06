#!/usr/bin/env python3
"""Run a settings sweep (section 11) that can stop and resume at any moment.

    source scripts/env.sh
    python scripts/bench_sweep.py --grid smoke                 # run or resume
    python scripts/bench_sweep.py --grid smoke --status        # what is left
    python scripts/bench_sweep.py --grid smoke --summary       # valid settings
    python scripts/bench_sweep.py --grid my_grid.json --supervise

One result file per configuration goes to ``runs/sweeps/<name>/``. A finished
configuration is never run again. ``--supervise`` runs the work in child
processes: when a child dies (a CUDA fault, a segfault) the parent starts the
next one, and a configuration that kills its process ``--max-attempts`` times
is recorded as ``crashed``. Run a long sweep through the detached job wrapper:

    powershell -File scripts/run_detached.ps1 -Name sweep \
        -Command "python scripts/bench_sweep.py --grid coarse-gummy --supervise"

Exit codes: 0 all done, 10 more work is left (``--limit`` was reached),
1 no progress or a usage error.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench  # noqa: E402
from physics.paths import repo_root, runs_dir  # noqa: E402

MORE_WORK = 10


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--grid", required=True, help=f"one of {sorted(bench.GRIDS)} or a JSON grid file")
    parser.add_argument("--name", help="folder name under runs/sweeps/ (default: the grid name)")
    parser.add_argument("--out", help="result folder (default: runs/sweeps/<name>)")
    parser.add_argument("--limit", type=int, help="stop after this many new results")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--status", action="store_true", help="print the counts and stop")
    parser.add_argument("--summary", action="store_true", help="print the valid settings and stop")
    parser.add_argument("--supervise", action="store_true", help="run in child processes that are restarted")
    parser.add_argument("--chunk", type=int, default=25, help="configurations per child process")
    args = parser.parse_args(argv)

    configs = bench.grid_configs(args.grid)
    name = args.name or Path(args.grid).stem
    out_dir = Path(args.out) if args.out else runs_dir() / "sweeps" / name

    if args.status:
        print(json.dumps(bench.sweep_status(configs, out_dir)))
        return 0
    if args.summary:
        summary = bench.summarise(out_dir)
        print(f"{summary['results']} results, {len(summary['settings'])} settings, "
              f"{len(summary['ranking'])} valid")
        for key in summary["ranking"]:
            group = summary["settings"][key]
            print(f"  {key}  sim_p99 {group['sim_p99']:.2f} ms  {json.dumps(group['settings'], sort_keys=True)}")
        return 0

    if args.supervise:
        return supervise(args, configs, out_dir)

    print(f"gpu before: {bench.gpu_line()}", flush=True)
    counts = bench.run_sweep(configs, out_dir, max_attempts=args.max_attempts, limit=args.limit,
                             log=lambda line: print(line, flush=True), name=name)
    print(f"gpu after: {bench.gpu_line()}")
    print(json.dumps(counts))
    return MORE_WORK if counts["waiting"] else 0


def supervise(args, configs, out_dir: Path) -> int:
    """Run chunks in child processes until nothing is left."""
    command = [sys.executable, str(Path(__file__).resolve()), "--grid", args.grid, "--out", str(out_dir),
               "--max-attempts", str(args.max_attempts), "--limit", str(args.chunk)]
    if args.name:
        command += ["--name", args.name]
    stalled = 0
    while True:
        before = bench.sweep_status(configs, out_dir)
        if before["waiting"] == 0:
            print(json.dumps(before))
            return 0
        code = subprocess.run(command, cwd=repo_root()).returncode
        after = bench.sweep_status(configs, out_dir)
        if after["waiting"] == 0:
            print(json.dumps(after))
            return 0
        # A child that died still used up one attempt of its configuration, so
        # the sweep moves on. Stop only when several children in a row did nothing.
        stalled = 0 if after["done"] > before["done"] else stalled + 1
        print(f"child exit code {code}: {after['done']}/{after['total']} done", flush=True)
        if stalled > args.max_attempts:
            print("no progress: stopping", flush=True)
            return 1


if __name__ == "__main__":
    sys.exit(main())
