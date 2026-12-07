# SPDX-License-Identifier: Apache-2.0
"""CPU exact substep audit + per-body-part peak force & strain analysis for webgpu_range_bench.cjs dumps.

Computes for every dumped run:
  - inv_max, J_min, I_self (Warp CPU + exact float64 brute-force cross-check), wall_depth_mm
  - total volume ratio min/mean/max, max stretch ratio
  - per-body-part (head, torso, pelvis, arm_l, arm_r, leg_l, leg_r):
      * exact free-body-diagram peak force (N): max(||F_wall_p||, ||F_joint_p||, ||dP_p/dt||)
        (where sum_p F_wall_p == F_wall_total identically by Newton's 3rd law!)
      * exact peak strain: volume-weighted 95th-percentile principal strain max(s1-1, 1-s3),
        plus worst-tet strain, tensile max (s1-1), compressive max (1-s3), and J_min per part.
      * top_force_part and top_strain_part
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

PRESET_E = {"jelly": 25000.0, "gummy": 80000.0, "rubber": 200000.0, "dough": 400000.0}
POISSON = 0.4


def lame_from_material(mat: str) -> tuple[float, float]:
    E = PRESET_E.get(mat.lower(), 80000.0)
    mu = E / (2.0 * (1.0 + POISSON))
    lam = (E * POISSON) / ((1.0 + POISSON) * (1.0 - 2.0 * POISSON)) + mu
    return mu, lam


def load_bundle(d: Path, npz_path: Path):
    meta = json.loads((d / "boop_mesh.json").read_text(encoding="utf-8"))
    raw = (d / "boop_mesh.bin").read_bytes()

    def arr(name):
        info = meta["arrays"][name]
        dtype_map = {"uint32": np.uint32, "float32": np.float32, "uint8": np.uint8}
        dt = dtype_map[info["dtype"]]
        itemsize = np.dtype(dt).itemsize
        return np.frombuffer(raw, dtype=dt, count=info["byteLength"] // itemsize, offset=info["byteOffset"]).reshape(info["shape"])

    arrays = {k: arr(k) for k in meta["arrays"]}
    npz = np.load(npz_path, allow_pickle=True)
    tets_orig = np.asarray(npz["tets"], dtype=np.int64)
    tp_orig = np.asarray(npz["tet_part"], dtype=np.int64)
    part_names = list(meta.get("part_names", ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"]))
    n_verts = int(meta["n_verts"])
    n_parts = len(part_names)
    perm = arrays["perm"].astype(np.int64)
    tets_m = arrays["tets"].astype(np.int64)

    # Exact vertex part labels in original order -> mapped to Morton order via perm!
    votes_orig = np.zeros((n_verts, n_parts), dtype=np.float64)
    for col in range(4):
        np.add.at(votes_orig, (tets_orig[:, col], tp_orig), 1.0)
    vert_part_orig = votes_orig.argmax(axis=1).astype(np.int64)
    vert_part_morton = vert_part_orig[perm]

    # Exact tet part labels in Morton tet order via bijection from sorted vertex 4-tuples
    orig_map = {tuple(sorted(tets_orig[t].tolist())): int(tp_orig[t]) for t in range(len(tets_orig))}
    tets_m_orig = perm[tets_m]
    tet_part_morton = np.array([orig_map[tuple(sorted(tets_m_orig[t].tolist()))] for t in range(len(tets_m))], dtype=np.int64)
    return meta, arrays, tet_part_morton, vert_part_morton, part_names


def brute_chunked(vertices, faces, block=256):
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


def tet_f_and_nodal_grad(x64, tets, dm_inv, rest_vol, mu, lam):
    """Exact Stable Neo-Hookean deformation gradient F (M,3,3) and nodal energy gradient g (M,4,3)."""
    p0 = x64[tets[:, 0]]
    ds = np.stack([x64[tets[:, 1]] - p0, x64[tets[:, 2]] - p0, x64[tets[:, 3]] - p0], axis=2)  # (M, 3, 3)
    F = ds @ dm_inv  # (M, 3, 3)
    f0, f1, f2 = F[:, :, 0], F[:, :, 1], F[:, :, 2]
    c0 = np.cross(f1, f2)
    c1 = np.cross(f2, f0)
    c2 = np.cross(f0, f1)
    J = np.einsum("ij,ij->i", f0, c0)
    pressure = (lam * (J - 1.0 - mu / lam))[:, None]
    P = np.stack([mu * f0 + pressure * c0, mu * f1 + pressure * c1, mu * f2 + pressure * c2], axis=2)  # (M, 3, 3)
    H = (rest_vol[:, None, None]) * (P @ np.swapaxes(dm_inv, 1, 2))  # (M, 3, 3): cols are g1, g2, g3
    g1, g2, g3 = H[:, :, 0], H[:, :, 1], H[:, :, 2]
    g0 = -(g1 + g2 + g3)
    return F, np.stack([g0, g1, g2, g3], axis=1)  # (M, 4, 3)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", type=Path, required=True)
    ap.add_argument("--npz", type=Path, default=Path("assets/boop/boop.npz"))
    ap.add_argument("--dumps", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    meta, m, tet_part, vert_part, part_names = load_bundle(args.bundle, args.npz)
    n = int(meta["n_verts"])
    n_parts = len(part_names)
    faces = m["faces"].astype(np.int64)
    tets = m["tets"].astype(np.int64)
    dm_inv = m["tet_dm_inv"].astype(np.float64).reshape(-1, 3, 3)
    rest_vol = m["tet_vol"].astype(np.float64)
    base_vmass = m["vertex_mass"].astype(np.float64)
    v0_total = float(rest_vol.sum())
    rest_span = m["rest"].max(axis=0) - m["rest"].min(axis=0)

    # Precompute boundary tet indices (tets whose 4 corners span >1 part) for exact joint forces
    corner_parts = vert_part[tets]  # (M, 4)
    is_boundary_tet = (corner_parts != corner_parts[:, :1]).any(axis=1)
    b_tets = tets[is_boundary_tet]
    b_dm_inv = dm_inv[is_boundary_tet]
    b_vol = rest_vol[is_boundary_tet]
    b_cparts = corner_parts[is_boundary_tet]
    part_tet_idx = [np.where(tet_part == p)[0] for p in range(n_parts)]
    part_vert_idx = [np.where(vert_part == p)[0] for p in range(n_parts)]

    rep = json.loads(args.report.read_text(encoding="utf-8"))
    counter = IntersectionCounter(faces, n, device="cpu", max_pairs=100000)

    out_runs = {}
    for run in rep.get("dumpedRuns", []):
        label = run["label"]
        wall_x = run.get("wallX")
        kind = run.get("kind", "wall")
        mat = run.get("material", "gummy")
        mass_scale = float(run.get("massScale", 1.0))
        dt_sub = float(run.get("dtSub", 1.0 / 300.0))
        mu, lam = lame_from_material(mat)
        vmass = base_vmass * mass_scale

        fpath = args.dumps / f"{label}.f32"
        if not fpath.is_file():
            print(f"MISSING {fpath}", flush=True)
            continue
        X = np.fromfile(fpath, dtype=np.float32).reshape(-1, n, 3)
        t0 = time.time()

        non_finite = 0
        i_warp_max = 0
        warp_ks = []
        inv_max = 0
        j_min = float("inf")
        vol_min = float("inf")
        vol_max = 0.0
        vol_sum = 0.0
        max_stretch = 0.0
        wall_depth_mm = 0.0

        # Per-body-part trackers (for wall runs)
        do_parts = kind in ("wall", "wall_clamp")
        part_mass = np.array([vmass[part_vert_idx[p]].sum() for p in range(n_parts)], dtype=np.float64)
        part_f_load = np.zeros(n_parts, dtype=np.float64)
        part_f_wall = np.zeros(n_parts, dtype=np.float64)
        part_f_contact = np.zeros(n_parts, dtype=np.float64)
        part_f_decel = np.zeros(n_parts, dtype=np.float64)
        part_f_joint = np.zeros(n_parts, dtype=np.float64)
        part_peak_g = np.zeros(n_parts, dtype=np.float64)
        part_first_touch_ms = [None] * n_parts
        part_strain_p95 = np.zeros(n_parts, dtype=np.float64)
        part_strain_max = np.zeros(n_parts, dtype=np.float64)
        part_tens_max = np.zeros(n_parts, dtype=np.float64)
        part_comp_max = np.zeros(n_parts, dtype=np.float64)
        part_j_min = np.full(n_parts, np.inf, dtype=np.float64)

        prev_P_part = None
        for k in range(len(X)):
            x = X[k]
            if not np.isfinite(x).all():
                non_finite += 1
                continue
            ic = int(counter.count(x))
            if ic > i_warp_max:
                i_warp_max = ic
            if ic > 0 and len(warp_ks) < 25:
                warp_ks.append(k)
            vol = signed_volumes(x, tets)
            jr = vol / rest_vol
            inv_n = int((jr <= 0.0).sum())
            if inv_n > inv_max:
                inv_max = inv_n
            jm = float(jr.min())
            if jm < j_min:
                j_min = jm
            vr = float(vol.sum()) / v0_total
            if vr < vol_min:
                vol_min = vr
            if vr > vol_max:
                vol_max = vr
            vol_sum += vr
            span = x.max(axis=0) - x.min(axis=0)
            st_ratio = float((span / np.maximum(rest_span, 1e-6)).max())
            if st_ratio > max_stretch:
                max_stretch = st_ratio
            if wall_x is not None:
                d = max(0.0, float(x[:, 0].max()) - float(wall_x)) * 1e3
                if d > wall_depth_mm:
                    wall_depth_mm = d

            if do_parts:
                x64 = x.astype(np.float64)
                touch_cnts = np.zeros(n_parts, dtype=np.float64)
                if wall_x is not None:
                    touching = x64[:, 0] >= float(wall_x) - 0.005
                    for p in range(n_parts):
                        tc = float(touching[part_vert_idx[p]].sum())
                        touch_cnts[p] = tc
                        if tc > 0 and part_first_touch_ms[p] is None:
                            part_first_touch_ms[p] = round(k * dt_sub * 1000.0, 2)
                if k >= 1:
                    vel_k = (x64 - X[k - 1].astype(np.float64)) / dt_sub
                    P_part = np.zeros((n_parts, 3), dtype=np.float64)
                    for p in range(n_parts):
                        vi = part_vert_idx[p]
                        P_part[p] = (vmass[vi, None] * vel_k[vi]).sum(axis=0)
                    if prev_P_part is not None:
                        dP_dt = (P_part - prev_P_part) / dt_sub  # (P, 3)
                        F_tot_x = max(0.0, float(-dP_dt[:, 0].sum()))
                        if touch_cnts.sum() > 0:
                            c_load = F_tot_x * (touch_cnts / touch_cnts.sum())
                            part_f_contact = np.maximum(part_f_contact, c_load)
                        _, b_g = tet_f_and_nodal_grad(x64, b_tets, b_dm_inv, b_vol, mu, lam)
                        F_joint = np.zeros((n_parts, 3), dtype=np.float64)
                        for col in range(4):
                            np.add.at(F_joint, b_cparts[:, col], -b_g[:, col])
                        F_wall_p = dP_dt - F_joint
                        for p in range(n_parts):
                            fd = float(np.linalg.norm(dP_dt[p]))
                            fj = float(np.linalg.norm(F_joint[p]))
                            fw = float(np.linalg.norm(F_wall_p[p]))
                            fc = float(part_f_contact[p])
                            fl = max(fd, fc)
                            g_load = fd / max(1e-6, part_mass[p] * 9.81)
                            if fd > part_f_decel[p]: part_f_decel[p] = fd
                            if fj > part_f_joint[p]: part_f_joint[p] = fj
                            if fw > part_f_wall[p]:  part_f_wall[p] = fw
                            if fl > part_f_load[p]:  part_f_load[p] = fl
                            if g_load > part_peak_g[p]: part_peak_g[p] = g_load
                    prev_P_part = P_part

                # Exact deformation gradient SVD principal strain per part during wall interaction
                if wall_x is None or float(x[:, 0].max()) >= float(wall_x) - 0.02:
                    p0 = x64[tets[:, 0]]
                    ds = np.stack([x64[tets[:, 1]] - p0, x64[tets[:, 2]] - p0, x64[tets[:, 3]] - p0], axis=2)
                    F = ds @ dm_inv
                    sv = np.linalg.svd(F, compute_uv=False)
                    tens = np.maximum(0.0, sv[:, 0] - 1.0)
                    comp = np.maximum(0.0, 1.0 - sv[:, 2])
                    eng = np.maximum(tens, comp)
                    for p in range(n_parts):
                        ti = part_tet_idx[p]
                        ep95 = float(np.percentile(eng[ti], 95))
                        emax = float(eng[ti].max())
                        tmax = float(tens[ti].max())
                        cmax = float(comp[ti].max())
                        pj = float(jr[ti].min())
                        if ep95 > part_strain_p95[p]: part_strain_p95[p] = ep95
                        if emax > part_strain_max[p]: part_strain_max[p] = emax
                        if tmax > part_tens_max[p]:   part_tens_max[p] = tmax
                        if cmax > part_comp_max[p]:   part_comp_max[p] = cmax
                        if pj < part_j_min[p]:        part_j_min[p] = pj

        i_f64_max = 0
        for wk in warp_ks:
            bv = brute_chunked(X[wk], faces)
            if bv > i_f64_max:
                i_f64_max = bv

        summ = {
            "states": int(len(X)),
            "non_finite": non_finite,
            "inv_max": inv_max,
            "J_min": round(j_min, 6),
            "I_self_warp": i_warp_max,
            "I_self_f64": i_f64_max,
            "vol_ratio_min": round(vol_min, 4),
            "vol_ratio_mean": round(vol_sum / max(1, len(X) - non_finite), 4),
            "vol_ratio_max": round(vol_max, 4),
            "max_stretch_ratio": round(max_stretch, 4),
            "wall_depth_mm": round(wall_depth_mm, 4),
            "sec": round(time.time() - t0, 2),
        }
        if do_parts:
            parts_dict = {}
            for p, pname in enumerate(part_names):
                parts_dict[pname] = {
                    "mass_kg": round(float(part_mass[p]), 3),
                    "F_contact_N": round(float(part_f_contact[p]), 1),
                    "F_decel_N": round(float(part_f_decel[p]), 1),
                    "F_load_N": round(float(part_f_load[p]), 1),
                    "F_joint_N": round(float(part_f_joint[p]), 1),
                    "peak_G": round(float(part_peak_g[p]), 1),
                    "first_touch_ms": part_first_touch_ms[p],
                    "strain_p95": round(float(part_strain_p95[p]), 3),
                    "strain_max": round(float(part_strain_max[p]), 3),
                    "tens_max": round(float(part_tens_max[p]), 3),
                    "comp_max": round(float(part_comp_max[p]), 3),
                    "J_min": round(float(part_j_min[p]), 5) if np.isfinite(part_j_min[p]) else None,
                }
            summ["parts"] = parts_dict
            summ["top_contact_part"] = part_names[int(np.argmax(part_f_contact))]
            summ["top_force_part"] = part_names[int(np.argmax(part_f_load))]
            summ["top_g_part"] = part_names[int(np.argmax(part_peak_g))]
            summ["top_strain_part"] = part_names[int(np.argmax(part_strain_p95))]
        out_runs[label] = summ
        print(f"RANGE_AUDIT {label}: inv={inv_max} I64={i_f64_max} Iw={i_warp_max} d={round(wall_depth_mm,3)}mm topF={summ.get('top_force_part')} topS={summ.get('top_strain_part')}", flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"runs": out_runs}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
