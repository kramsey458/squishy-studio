# SPDX-License-Identifier: Apache-2.0
"""Exact CPU audit for WebGPU Range hitch & section-6 benchmark dumps.

Checks every dumped state (.f32) for:
  - exact float64 tet orientation (inv_max == 0, min_J)
  - exact float64 surface self-intersection (I_self_f64 == 0) via SpatialHash + Moeller tri-tri
  - exact wall penetration depth (wall_pen_mm == 0.000 where applicable)
  - non-finite count == 0
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tests" / "e2e"))

from webgpu_range_audit import brute_chunked  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", default="out/mac_stage/range_stage_bench.json")
    ap.add_argument("--dump-dir", default="out/mac_stage/range_stage_dumps")
    ap.add_argument("--bundle", default="out/bundle")
    ap.add_argument("--out", default="out/mac_stage/range_stage_audit.json")
    args = ap.parse_args()

    bench = json.loads(Path(args.bench).read_text(encoding="utf-8"))
    meta = json.loads((Path(args.bundle) / "boop_mesh.json").read_text(encoding="utf-8"))
    raw = (Path(args.bundle) / "boop_mesh.bin").read_bytes()

    def load_arr(name: str):
        info = meta["arrays"][name]
        dt = np.uint32 if info["dtype"] == "uint32" else (np.uint8 if info["dtype"] == "uint8" else np.float32)
        return np.frombuffer(raw, dtype=dt, count=info["byteLength"] // np.dtype(dt).itemsize, offset=info["byteOffset"]).reshape(info["shape"])

    n_verts = int(meta["n_verts"])
    tets = load_arr("tets").astype(np.int64)
    faces = load_arr("faces").astype(np.int64)
    tet_vol = load_arr("tet_vol").astype(np.float64)
    rest = load_arr("rest").astype(np.float64)

    results = []
    tot_states = 0
    tot_inv = 0
    tot_iself = 0
    tot_nonfinite = 0
    max_wall_pen_mm = 0.0

    for run in bench.get("dumpedRuns", []):
        label = run["label"]
        fp = Path(args.dump_dir) / f"{label}.f32"
        if not fp.exists():
            print(f"[WARN] missing dump: {fp}")
            continue
        arr = np.fromfile(fp, dtype=np.float32)
        n_states = arr.size // (n_verts * 3)
        states = arr[: n_states * n_verts * 3].reshape(n_states, n_verts, 3)

        nonfinite = int((~np.isfinite(states)).sum())
        inv_max = 0
        min_j = float("inf")
        iself_max = 0
        wall_pen_mm = 0.0
        wall_x = run.get("wallX")

        for s_idx in range(n_states):
            x = states[s_idx].astype(np.float64)
            p0 = x[tets[:, 0]]
            e1 = x[tets[:, 1]] - p0
            e2 = x[tets[:, 2]] - p0
            e3 = x[tets[:, 3]] - p0
            det = np.einsum("ij,ij->i", np.cross(e1, e2), e3)
            vol_cur = det / 6.0
            j = vol_cur / tet_vol
            inv = int((det <= 0.0).sum())
            if inv > inv_max:
                inv_max = inv
            mj = float(j.min())
            if mj < min_j:
                min_j = mj
            if wall_x is not None:
                pen = float(max(0.0, (x[:, 0].max() - float(wall_x)) * 1000.0))
                if pen > wall_pen_mm:
                    wall_pen_mm = pen
            iself = int(brute_chunked(x, faces))
            if iself > iself_max:
                iself_max = iself

        tot_states += n_states
        tot_inv = max(tot_inv, inv_max)
        tot_iself = max(tot_iself, iself_max)
        tot_nonfinite += nonfinite
        max_wall_pen_mm = max(max_wall_pen_mm, wall_pen_mm)
        rec = {
            "label": label,
            "kind": run.get("kind"),
            "n_states": n_states,
            "inv_max": inv_max,
            "min_J": round(min_j, 5),
            "I_self_f64": iself_max,
            "wall_pen_mm": round(wall_pen_mm, 4),
            "non_finite": nonfinite,
        }
        results.append(rec)
        print(f"  audit {label:28s}: states={n_states:3d} inv={inv_max} minJ={min_j:.4f} I_self={iself_max} wallPen={wall_pen_mm:.4f}mm")

    summary = {
        "n_runs": len(results),
        "total_states": tot_states,
        "inv_max": tot_inv,
        "I_self_f64_max": tot_iself,
        "max_wall_pen_mm": round(max_wall_pen_mm, 4),
        "non_finite": tot_nonfinite,
        "pass": (tot_inv == 0 and tot_iself == 0 and tot_nonfinite == 0 and max_wall_pen_mm <= 0.001),
        "runs": results,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"AUDIT SUMMARY: runs={summary['n_runs']} states={tot_states} inv_max={tot_inv} I_self={tot_iself} wallPen={summary['max_wall_pen_mm']}mm pass={summary['pass']}")
    if not summary["pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
