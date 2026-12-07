#!/usr/bin/env python3
"""Wait for a quiet GPU before a job that cannot wait by itself.

    source scripts/env.sh
    python scripts/gpu_quiet.py --wait 900 && python -m pytest tests/physics -q

The GPU is shared with the desktop, and the owner's rule is: yield the GPU
when another program loads it. ``bench_sweep.py --require-clean`` does that
for a sweep. This script does it for the jobs that have no such switch
(pytest, ``m0_measure.py``): it exits 0 when the GPU and the host CPU are
quiet (the limits of ``physics/benchenv.py``) on three readings in a row, and
11 when they were not within ``--wait`` seconds. It makes no CUDA context.

``--timed`` is for a job that measures a frame time: the script holds
``runs/BENCH_ACTIVE`` while it waits (the trainer yields to that file) and
leaves it in place when the GPU is quiet, for the job that follows (the file
stays fresh for 5 minutes; the job keeps it fresh by itself). Without
``--timed`` the job may run beside a training run: only a game makes it wait.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics import benchenv  # noqa: E402

NOT_CLEAN = 11


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--wait", type=float, default=0.0, help="seconds to wait for a quiet GPU (default: one look)")
    parser.add_argument("--timed", action="store_true", help="the job that follows measures a frame time")
    args = parser.parse_args(argv)
    benchenv.note_baseline()
    with benchenv.HostLoad() as host, benchenv.BenchFlag("gpu_quiet --timed", active=args.timed) as flag:
        report = benchenv.wait_until_clean(host=host, timeout=args.wait, log=lambda line: print(line, flush=True),
                                           share_with_training=not args.timed, flag=flag if args.timed else None)
        if args.timed and report["clean"]:
            flag.leave()                           # fresh for the job that follows
    print(f"gpu: {report.get('gpu')}  clean: {report['clean']}"
          + ("" if report["clean"] else f"  ({'; '.join(report.get('reasons', []))})"), flush=True)
    return 0 if report["clean"] else NOT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
