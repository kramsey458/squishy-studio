#!/usr/bin/env python
"""Run the golden rollout (the released squishy-ball example) and print or
store its metrics.

    python scripts/golden_rollout.py --source released --repeat 3
    python scripts/golden_rollout.py --source all --write

Sources:
  infer       the unmodified vendored infer.py on the authors' ball
  released    the same scene through physics.sim.Sim
  procedural  a ball built by this project (needs no downloaded data)
  all         the three of them

Rollouts are saved in the cache folder ($SQUISHY_CACHE/golden). With --write
the small metric files go to tests/physics/golden/.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

from physics import golden, paths  # noqa: E402
from tools.intersections import IntersectionCounter  # noqa: E402
from tools.inverted_tets import InvertedTetCounter  # noqa: E402


def gpu_line() -> str:
    try:
        return subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=20, check=True,
        ).stdout.strip()
    except Exception as error:  # nvidia-smi is a convenience here
        return f"nvidia-smi failed: {error}"


def run_once(source: str) -> dict:
    started = time.monotonic()
    extra = {}
    if source == "infer":
        run = golden.run_released_example()
    else:
        scene = golden.squishy_ball_scene(source)
        out = paths.cache_dir() / "golden" / f"{scene.name}.npz"
        run = golden.run_scene(scene, out=out)
        sim = run["sim"]
        final = sim.positions
        extra["intersections_final"] = IntersectionCounter(sim.surface_faces, sim.num_verts).count(final)
        extra["inverted_tets_final"] = InvertedTetCounter(scene.mesh.verts, sim.tets).count(final).inverted
        extra["tets"] = int(len(sim.tets))
        extra["surface_faces"] = int(len(sim.surface_faces))
    metrics = golden.trajectory_metrics(run["positions"], run["times"])
    metrics.update(extra)
    metrics["wall_seconds"] = round(time.monotonic() - started, 2)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default="all", choices=("infer", "released", "procedural", "all"))
    parser.add_argument("--repeat", type=int, default=1, help="runs per source, to measure the spread")
    parser.add_argument("--write", action="store_true", help="store metrics in tests/physics/golden/")
    args = parser.parse_args()

    sources = ("infer", "released", "procedural") if args.source == "all" else (args.source,)
    print("gpu before:", gpu_line(), flush=True)
    for source in sources:
        if source in ("infer", "released") and not golden.released_ball_path().exists():
            print(f"[{source}] skipped: the authors' example data is not in the cache folder")
            continue
        runs = [run_once(source) for _ in range(max(args.repeat, 1))]
        first = runs[0]
        spread = {}
        for key in golden.TOLERANCES:
            values = [r[key] for r in runs]
            spread[key] = float(max(values) - min(values))
        summary = {k: v for k, v in first.items() if k != "centroid_y_curve"}
        print(f"[{source}] {json.dumps(summary)}")
        print(f"[{source}] spread over {len(runs)} runs: {json.dumps(spread)}", flush=True)
        if args.write:
            record = dict(first)
            record.pop("wall_seconds", None)
            record["source"] = source
            record["settings"] = golden.SQUISHY_BALL_SETTINGS.to_dict()
            record["scene"] = dict(golden.SQUISHY_BALL, tilt_degrees=list(golden.SQUISHY_BALL["tilt_degrees"]))
            record["spread"] = {"runs": len(runs), **spread}
            if source != "procedural":
                record["mesh_sha256"] = golden.file_sha256(golden.released_ball_path())
            target = golden.golden_dir() / f"squishy_ball_{source}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
            print(f"[{source}] wrote {target.relative_to(paths.repo_root())}")
    print("gpu after:", gpu_line())


if __name__ == "__main__":
    main()
