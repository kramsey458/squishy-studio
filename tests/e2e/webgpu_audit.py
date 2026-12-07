# SPDX-License-Identifier: Apache-2.0
"""CPU substep-by-substep I_self, inverted-tet, penetration, NaN, and determinism audit.

Reuses the reviewer's audit method (.local/lab/opus/webgpu/audit_drop.py) with the
project's own tools/intersections.py (IntersectionCounter on Warp CPU),
tools/inverted_tets.py (signed_volumes), and float64 brute-force cross-checks.

Usage:
    python tests/e2e/webgpu_audit.py --bundle <bundle_dir> --dumps <dump_dir> --report <verify_json> --out <audit_json>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.intersections import IntersectionCounter, _segments_hit_triangles  # noqa: E402
from tools.inverted_tets import signed_volumes  # noqa: E402


def load_bundle(d: Path):
    meta = json.loads((d / "boop_mesh.json").read_text(encoding="utf-8"))
    raw = (d / "boop_mesh.bin").read_bytes()

    def arr(name):
        info = meta["arrays"][name]
        dtype_map = {"uint32": np.uint32, "float32": np.float32, "uint8": np.uint8}
        dt = dtype_map[info["dtype"]]
        itemsize = np.dtype(dt).itemsize
        return np.frombuffer(raw, dtype=dt, count=info["byteLength"] // itemsize, offset=info["byteOffset"]).reshape(info["shape"])

    return meta, {k: arr(k) for k in meta["arrays"]}


def brute_chunked(vertices, faces, block=256):
    """Float64 brute-force cross-check (same test as tools.intersections.count_brute_force)."""
    v = np.asarray(vertices, np.float64)
    f = np.asarray(faces, np.int64)
    tri = v[f]
    lo, hi = tri.min(1), tri.max(1)
    n = len(f)
    total = 0
    for s in range(0, n, block):
        i = np.arange(s, min(n, s + block))
        ii, jj = np.meshgrid(i, np.arange(n), indexing="ij")
        keep = jj > ii
        a, b = ii[keep], jj[keep]
        near = ((lo[a] <= hi[b]) & (lo[b] <= hi[a])).all(1)
        a, b = a[near], b[near]
        shared = (f[a][:, :, None] == f[b][:, None, :]).any(axis=(1, 2))
        a, b = a[~shared], b[~shared]
        ta, tb = tri[a], tri[b]
        hit = np.zeros(len(a), bool)
        for e in range(3):
            nx = (e + 1) % 3
            hit |= _segments_hit_triangles(ta[:, e], ta[:, nx], tb[:, 0], tb[:, 1], tb[:, 2])
            hit |= _segments_hit_triangles(tb[:, e], tb[:, nx], ta[:, 0], ta[:, 1], ta[:, 2])
        total += int(hit.sum())
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--dumps", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    meta, m = load_bundle(args.bundle)
    n = int(meta["n_verts"])
    faces = m["faces"].astype(np.int64)
    tets = m["tets"].astype(np.int64)
    rest_vol = m["tet_vol"].astype(np.float64)

    verify = json.loads(args.report.read_text(encoding="utf-8"))
    room = verify.get("room", {"floorY": 0.0, "ceilY": 1.5, "roomHx": 1.2, "roomHz": 0.8})
    counter = IntersectionCounter(faces, n, device="cpu", max_pairs=100000)

    out_runs = {}
    brute_checks = []
    any_fail = False

    for run in verify["dumpedRuns"]:
        label = run["label"]
        fpath = args.dumps / f"{label}.f32"
        if not fpath.is_file():
            print(f"MISSING dump {fpath}", flush=True)
            any_fail = True
            continue
        X = np.fromfile(fpath, dtype=np.float32).reshape(-1, n, 3)
        t0 = time.time()

        non_finite_states = 0
        first_nonfinite = None
        i_self_max = 0
        i_self_nonzero = 0
        i_self_first_nonzero = None
        warp_nonzero_ks = []
        inverted_max = 0
        j_min = float("inf")
        floor_pen_max = 0.0
        wall_ceil_pen_max = 0.0
        peak_i_state = 0

        for k in range(len(X)):
            x = X[k]
            if not np.isfinite(x).all():
                non_finite_states += 1
                if first_nonfinite is None:
                    first_nonfinite = k
                continue
            ic = int(counter.count(x))
            if ic > i_self_max:
                i_self_max = ic
                peak_i_state = k
            if ic > 0:
                i_self_nonzero += 1
                if i_self_first_nonzero is None:
                    i_self_first_nonzero = k
                if len(warp_nonzero_ks) < 25:
                    warp_nonzero_ks.append(k)
            vol = signed_volumes(x, tets)
            j_ratios = vol / rest_vol
            inv_n = int((j_ratios <= 0.0).sum())
            if inv_n > inverted_max:
                inverted_max = inv_n
            jm = float(j_ratios.min())
            if jm < j_min:
                j_min = jm
            fp = float(max(0.0, room["floorY"] - x[:, 1].min()) * 1e3)
            wp = float(max(
                0.0,
                np.abs(x[:, 0]).max() - room["roomHx"],
                np.abs(x[:, 2]).max() - room["roomHz"],
                x[:, 1].max() - room["ceilY"],
            ) * 1e3)
            if fp > floor_pen_max:
                floor_pen_max = fp
            if wp > wall_ceil_pen_max:
                wall_ceil_pen_max = wp

        # Cross-check every Warp-flagged state (up to 25) with exact float64 brute force
        i_self_f64_max = 0
        i_self_f64_nonzero = 0
        for wk in warp_nonzero_ks:
            b_val = brute_chunked(X[wk], faces)
            if b_val > i_self_f64_max:
                i_self_f64_max = b_val
            if b_val > 0:
                i_self_f64_nonzero += 1

        summ = {
            "states": int(len(X)),
            "non_finite_states": non_finite_states,
            "first_nonfinite": first_nonfinite,
            "I_self_max": i_self_max,
            "I_self_states_nonzero": i_self_nonzero,
            "I_self_first_nonzero": i_self_first_nonzero,
            "I_self_f64_max": i_self_f64_max,
            "I_self_f64_states_nonzero": i_self_f64_nonzero,
            "inverted_max": inverted_max,
            "J_min": round(j_min, 6),
            "floor_pen_mm_max": round(floor_pen_max, 4),
            "wall_ceil_pen_mm_max": round(wall_ceil_pen_max, 4),
            "sec": round(time.time() - t0, 2),
        }
        out_runs[label] = summ
        print(f"AUDIT {label}: {json.dumps(summ)}", flush=True)
        if non_finite_states > 0 or i_self_f64_max > 0:
            any_fail = True

        # Cross-check with float64 brute force on peak state + key impact substeps
        pick_ks = sorted(set(k for k in (0, peak_i_state, 110, 125) if 0 <= k < len(X)))[:4]
        for k in pick_ks:
            if np.isfinite(X[k]).all():
                c_val = int(counter.count(X[k]))
                b_val = brute_chunked(X[k], faces)
                brute_checks.append({"run": label, "k": k, "counter": c_val, "brute": b_val})
                if b_val > 0:
                    any_fail = True

    # Run-to-run determinism check (F7)
    run_diff = {}
    p1 = args.dumps / "drop_fp16_sub_run1.f32"
    p2 = args.dumps / "drop_fp16_sub_run2.f32"
    if p1.is_file() and p2.is_file():
        A = np.fromfile(p1, dtype=np.float32).reshape(-1, n, 3)
        B = np.fromfile(p2, dtype=np.float32).reshape(-1, n, 3)
        d = np.linalg.norm(A.astype(np.float64) - B.astype(np.float64), axis=2).max(1) * 1e3
        run_diff = {
            "states_compared": int(len(d)),
            "first_nonzero_substep": int(np.argmax(d > 0)) if (d > 0).any() else None,
            "max_mm": float(d.max()),
            "bit_identical": bool(np.array_equal(A, B)),
        }
        print(f"DETERMINISM run1 vs run2: {json.dumps(run_diff)}", flush=True)

    result = {
        "runs": out_runs,
        "brute_checks": brute_checks,
        "run_diff": run_diff,
        "all_zero_i_self_warp": all(r["I_self_max"] == 0 and r["non_finite_states"] == 0 for r in out_runs.values()),
        "all_zero_i_self_f64": all(r["I_self_f64_max"] == 0 and r["non_finite_states"] == 0 for r in out_runs.values()),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 1 if any_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
