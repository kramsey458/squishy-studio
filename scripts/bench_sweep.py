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

Timing and other programs. The GPU is shared with the desktop. Each result
records the load of the GPU and of the host CPU just before its timed rollout
and is marked ``timing_clean`` or not. ``--require-clean`` keeps a timing only
when the moment was clean: the process first waits (``--wait-clean`` seconds)
for a quiet GPU, and a result that was polluted all the same is kept apart and
measured again. While a clean timing runs, ``runs/BENCH_ACTIVE`` is present and
fresh, so other work on this PC starts no heavy job.

``--yield-gpu`` is for the sweeps that measure no frame time: the process
waits for a quiet GPU before it starts a chunk, and keeps every result (the
physics does not depend on the load). With a small ``--chunk`` the sweep
gives the GPU back within minutes when another program starts to use it.

Exit codes: 0 all done, 10 more work is left (``--limit`` was reached),
11 the GPU never became quiet, 1 no progress or a usage error.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import bench, benchenv  # noqa: E402
from physics.paths import repo_root, runs_dir  # noqa: E402

MORE_WORK = 10
NOT_CLEAN = 11


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--grid", required=True, help="a named grid (physics/grids.py) or a JSON grid file")
    parser.add_argument("--name", help="folder name under runs/sweeps/ (default: the grid name)")
    parser.add_argument("--out", help="result folder (default: runs/sweeps/<name>)")
    parser.add_argument("--limit", type=int, help="stop after this many new results")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--status", action="store_true", help="print the counts and stop")
    parser.add_argument("--summary", action="store_true", help="print the valid settings and stop")
    parser.add_argument("--supervise", action="store_true", help="run in child processes that are restarted")
    parser.add_argument("--chunk", type=int, default=25, help="configurations per child process")
    parser.add_argument("--require-clean", action="store_true",
                        help="keep a result only when no other program loaded the GPU or the CPU")
    parser.add_argument("--yield-gpu", action="store_true",
                        help="start a chunk only on a quiet GPU, and keep every result (no frame time is at stake)")
    parser.add_argument("--wait-clean", type=float, default=0.0,
                        help="seconds to wait for a quiet GPU before the work starts (--require-clean, --yield-gpu)")
    parser.add_argument("--give-up-after", type=float, default=12.0,
                        help="hours after which --supervise stops waiting for a quiet GPU")
    args = parser.parse_args(argv)

    configs = bench.grid_configs(args.grid)
    name = args.name or Path(args.grid).stem
    out_dir = Path(args.out) if args.out else runs_dir() / "sweeps" / name

    if args.status:
        print(json.dumps(bench.sweep_status(configs, out_dir)))
        return 0
    if args.summary:
        summary = bench.summarise(out_dir)
        physics = [k for k, g in summary["settings"].items() if g.get("valid_physics")]
        print(f"{summary['results']} results, {len(summary['settings'])} settings, "
              f"{len(summary['ranking'])} valid, {len(physics)} valid apart from the frame time")
        for key in summary["ranking"]:
            group = summary["settings"][key]
            print(f"  {key}  sim_p99 {group['sim_p99']:.2f} ms{'' if group['timing_clean'] else ' (not clean)'}"
                  f"  {json.dumps(group['settings'], sort_keys=True)}")
        return 0

    if args.supervise:
        return supervise(args, configs, out_dir)

    def log(line):
        print(line, flush=True)

    if bench.sweep_status(configs, out_dir)["waiting"] == 0:
        print(json.dumps({"total": len(configs), "skipped": len(configs), "ran": 0, "waiting": 0}))
        return 0
    benchenv.note_baseline()                      # before this process makes its CUDA context
    log(f"gpu before: {bench.gpu_line()}")
    # A timed sweep holds runs/BENCH_ACTIVE from its first moment, also while it waits: the trainer
    # yields to that file. A sweep that measures no frame time may run beside the trainer.
    with benchenv.HostLoad() as host, benchenv.BenchFlag(f"sweep {name}", active=args.require_clean) as flag,             benchenv.UntimedFlag(f"sweep {name}", active=not args.require_clean):
        time.sleep(5.0)                           # the first readings of the host CPU
        if args.require_clean or args.yield_gpu:
            report = benchenv.wait_until_clean(host=host, timeout=args.wait_clean, log=log,
                                               share_with_training=not args.require_clean,
                                               flag=flag if args.require_clean else None)
            if not report["clean"]:
                log(f"not clean after {report['waited']} s: {'; '.join(report['reasons'])}")
                return NOT_CLEAN
            benchenv.note_baseline(force=True)
        bench.set_environment(host=host, flag=flag)
        counts = bench.run_sweep(configs, out_dir, max_attempts=args.max_attempts, limit=args.limit, log=log,
                                 name=name,
                                 accept=(lambda result: result.get("timing_clean", False)) if args.require_clean
                                 else None)
    log(f"gpu after: {bench.gpu_line()}")
    print(json.dumps(counts))
    return MORE_WORK if counts["waiting"] else 0


def supervise(args, configs, out_dir: Path) -> int:
    """Run chunks in child processes until nothing is left."""
    command = [sys.executable, str(Path(__file__).resolve()), "--grid", args.grid, "--out", str(out_dir),
               "--max-attempts", str(args.max_attempts), "--limit", str(args.chunk)]
    if args.name:
        command += ["--name", args.name]
    if args.require_clean:
        command += ["--require-clean", "--wait-clean", str(args.wait_clean or 900.0)]
    elif args.yield_gpu:
        command += ["--yield-gpu", "--wait-clean", str(args.wait_clean or 900.0)]
    stalled = 0
    deadline = time.monotonic() + args.give_up_after * 3600.0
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
        waiting_for_quiet = (args.require_clean or args.yield_gpu) and code in (NOT_CLEAN, MORE_WORK)
        stalled = 0 if after["done"] > before["done"] or waiting_for_quiet else stalled + 1
        print(f"child exit code {code}: {after['done']}/{after['total']} done", flush=True)
        if stalled > args.max_attempts:
            print("no progress: stopping", flush=True)
            return 1
        if waiting_for_quiet and time.monotonic() > deadline:
            print("the GPU never became quiet: stopping", flush=True)
            return NOT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
