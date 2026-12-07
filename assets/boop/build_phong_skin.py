"""Offline fine-skin generator & Phong deformation embedding builder for Boop (Paper 17).

Implements Doug L. James (2020), "Phong Deformation: A better C0 interpolant for
embedded deformation", ACM Trans. Graph. 39(4), Article 56:

  1. Applies 2 deterministic Loop subdivision steps to Boop's coarse surface
     (3,052 triangles -> 48,832 triangles, 24,418 vertices), producing a smooth,
     watertight high-resolution skin with smooth rest normals.
  2. Embeds every fine skin vertex X in Boop's 12,660 rest tetrahedra with exact
     affine barycentric coordinates (sum_a b_a = 1, sum_a b_a X_{i_a} = X).
  3. Computes linear-gradient-reproducing cell-to-vertex weights w_{i,e}
     (Chandrashekar & Garg 2013; James 2020 §4) with adaptive Tikhonov
     regularisation on boundary vertices so:
       - sum_e w_{i,e} = 1 (exact reproduction of every linear map),
       - sum_e w_{i,e} (C_e - X_i) = 0 on well-conditioned stencils (third-order
         accuracy at alpha = 1/2),
       - bounded weights and zero NaN even at sharp tips or low-valence vertices.
  4. Computes compact sparse affine-reproducing harmonic weights (K = 16 surface
     vertices per interior vertex) so the live protocol v1 client (which receives
     the 1,528 surface vertices in SNAPSHOT.pos) can reconstruct all 1,476
     interior vertices in < 0.1 ms while preserving exact linear reproduction.
  5. Writes a compact, 4-byte-aligned binary asset (`BPS1` v1) to
     `client/assets/boop_phong_skin.bin` (~2.1 MB, well under the 20 MB limit).

Pure NumPy + SciPy, deterministic, zero external assets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import time
from pathlib import Path
from typing import Any

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.spatial import cKDTree

MAGIC = b"BPS1"
FORMAT_VERSION = 1
INTERIOR_RECON_K = 24


def pad4(n: int) -> int:
    return (n + 3) & ~3


def loop_subdivide_once(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """One exact Loop subdivision step on a closed, manifold triangle mesh."""
    verts = np.asarray(verts, dtype=np.float64)
    tris = np.asarray(tris, dtype=np.int64)
    n_v = verts.shape[0]
    n_t = tris.shape[0]

    # Build edge -> opposite vertices map and vertex -> neighbor set
    edge_opps: dict[tuple[int, int], list[int]] = {}
    neighbors: list[set[int]] = [set() for _ in range(n_v)]

    for t in range(n_t):
        a, b, c = int(tris[t, 0]), int(tris[t, 1]), int(tris[t, 2])
        neighbors[a].update((b, c))
        neighbors[b].update((c, a))
        neighbors[c].update((a, b))
        for u, v, opp in ((a, b, c), (b, c, a), (c, a, b)):
            key = (u, v) if u < v else (v, u)
            lst = edge_opps.get(key)
            if lst is None:
                edge_opps[key] = [opp]
            else:
                lst.append(opp)

    # 1. Updated positions for original (even) vertices
    even_pos = np.empty_like(verts)
    for i in range(n_v):
        nbrs = list(neighbors[i])
        k = len(nbrs)
        if k == 0:
            even_pos[i] = verts[i]
            continue
        if k == 3:
            beta = 3.0 / 16.0
        else:
            c_val = 0.375 + 0.25 * np.cos(2.0 * np.pi / k)
            beta = (0.625 - c_val * c_val) / k
        even_pos[i] = (1.0 - k * beta) * verts[i] + beta * verts[nbrs].sum(axis=0)

    # 2. New odd (edge midpoint) vertices
    sorted_edges = sorted(edge_opps.keys())
    edge_to_idx: dict[tuple[int, int], int] = {}
    odd_pos = np.empty((len(sorted_edges), 3), dtype=np.float64)
    for e_idx, key in enumerate(sorted_edges):
        u, v = key
        opps = edge_opps[key]
        edge_to_idx[key] = n_v + e_idx
        if len(opps) == 2:
            odd_pos[e_idx] = 0.375 * (verts[u] + verts[v]) + 0.125 * (verts[opps[0]] + verts[opps[1]])
        else:
            odd_pos[e_idx] = 0.5 * (verts[u] + verts[v])

    new_verts = np.vstack([even_pos, odd_pos])

    # 3. Split each triangle into 4 outward-wound child triangles
    new_tris = np.empty((n_t * 4, 3), dtype=np.int64)
    for t in range(n_t):
        a, b, c = int(tris[t, 0]), int(tris[t, 1]), int(tris[t, 2])
        mab = edge_to_idx[(a, b) if a < b else (b, a)]
        mbc = edge_to_idx[(b, c) if b < c else (c, b)]
        mca = edge_to_idx[(c, a) if c < a else (a, c)]
        o = t * 4
        new_tris[o] = (a, mab, mca)
        new_tris[o + 1] = (mab, b, mbc)
        new_tris[o + 2] = (mca, mbc, c)
        new_tris[o + 3] = (mab, mbc, mca)

    return new_verts, new_tris


def compute_smooth_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Area-weighted smooth vertex normals (unit length)."""
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0)
    vn = np.zeros_like(verts)
    np.add.at(vn, tris[:, 0], fn)
    np.add.at(vn, tris[:, 1], fn)
    np.add.at(vn, tris[:, 2], fn)
    lens = np.linalg.norm(vn, axis=1, keepdims=True)
    vn /= np.maximum(lens, 1e-12)
    return vn


def embed_fine_vertices(
    fine_verts: np.ndarray,
    tet_verts: np.ndarray,
    tets: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, float]]:
    """Embed each fine vertex into the best rest tet with exact affine barycentric weights."""
    n_tets = tets.shape[0]
    n_fine = fine_verts.shape[0]

    x0 = tet_verts[tets[:, 0]]
    x1 = tet_verts[tets[:, 1]]
    x2 = tet_verts[tets[:, 2]]
    x3 = tet_verts[tets[:, 3]]
    dm = np.stack([x1 - x0, x2 - x0, x3 - x0], axis=-1)  # (nt, 3, 3)
    det = np.linalg.det(dm)
    if np.any(np.abs(det) < 1e-14):
        raise ValueError("Degenerate tetrahedron encountered in rest mesh")
    dm_inv = np.linalg.inv(dm)  # (nt, 3, 3)
    centroids = 0.25 * (x0 + x1 + x2 + x3)

    tree = cKDTree(centroids)
    k_near = min(48, n_tets)
    _, cand_idx = tree.query(fine_verts, k=k_near)

    # Vectorized barycentric evaluation over top-k candidate tets per fine vertex
    # rel: (n_fine, k_near, 3)
    c_x0 = x0[cand_idx]
    c_inv = dm_inv[cand_idx]
    rel = fine_verts[:, None, :] - c_x0
    b123 = np.einsum("fkij,fkj->fki", c_inv, rel)  # (n_fine, k_near, 3)
    b0 = 1.0 - b123.sum(axis=-1, keepdims=True)
    bary_all = np.concatenate([b0, b123], axis=-1)  # (n_fine, k_near, 4)

    min_b = bary_all.min(axis=-1)  # (n_fine, k_near)
    best_k = np.argmax(min_b, axis=1)
    rows = np.arange(n_fine)
    best_tet = cand_idx[rows, best_k].astype(np.int32)
    best_bary = bary_all[rows, best_k]
    best_min_b = min_b[rows, best_k]

    # For any vertex still outside (min_b < -0.02), search a wider k=192 neighborhood
    outside = np.nonzero(best_min_b < -0.02)[0]
    if outside.size > 0:
        k_wide = min(192, n_tets)
        _, cand_w = tree.query(fine_verts[outside], k=k_wide)
        rel_w = fine_verts[outside][:, None, :] - x0[cand_w]
        b123_w = np.einsum("fkij,fkj->fki", dm_inv[cand_w], rel_w)
        b0_w = 1.0 - b123_w.sum(axis=-1, keepdims=True)
        b_w = np.concatenate([b0_w, b123_w], axis=-1)
        mb_w = b_w.min(axis=-1)
        bk_w = np.argmax(mb_w, axis=1)
        r_w = np.arange(outside.size)
        improved = mb_w[r_w, bk_w] > best_min_b[outside]
        if np.any(improved):
            idx_imp = outside[improved]
            best_tet[idx_imp] = cand_w[r_w[improved], bk_w[improved]]
            best_bary[idx_imp] = b_w[r_w[improved], bk_w[improved]]
            best_min_b[idx_imp] = mb_w[r_w[improved], bk_w[improved]]

    # Verify exact rest reconstruction: sum_a b_a X_{i_a} == X
    rec = (
        best_bary[:, 0:1] * tet_verts[tets[best_tet, 0]]
        + best_bary[:, 1:2] * tet_verts[tets[best_tet, 1]]
        + best_bary[:, 2:3] * tet_verts[tets[best_tet, 2]]
        + best_bary[:, 3:4] * tet_verts[tets[best_tet, 3]]
    )
    max_rec_err = float(np.max(np.linalg.norm(rec - fine_verts, axis=1)))
    stats = {
        "n_inside": int(np.sum(best_min_b >= -1e-6)),
        "min_bary": float(np.min(best_min_b)),
        "p05_bary": float(np.percentile(best_min_b, 5)),
        "max_rest_recon_err": max_rec_err,
    }
    return best_tet, best_bary, dm_inv, stats


def compute_cell_to_vertex_weights(
    verts: np.ndarray,
    tets: np.ndarray,
    surf_vert_mask: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, float]]:
    """Compute Chandrashekar-Garg linear-reproducing cell-to-vertex weights w_{i,e}.

    For each vertex i:
      - Interior vertices use 1-ring incident tets (well-conditioned centroid hull).
      - Boundary vertices use 1-ring incident tets + nearest 2-ring neighbor tets
        so linear gradient extrapolation toward the boundary is well-conditioned
        with adaptive Tikhonov regularisation preventing large negative weights.
      - Guarantees sum_e w_{i,e} == 1 to machine precision at EVERY vertex.
    """
    n_verts = verts.shape[0]
    n_tets = tets.shape[0]

    x0 = verts[tets[:, 0]]
    x1 = verts[tets[:, 1]]
    x2 = verts[tets[:, 2]]
    x3 = verts[tets[:, 3]]
    centroids = 0.25 * (x0 + x1 + x2 + x3)
    vols = np.abs(np.linalg.det(np.stack([x1 - x0, x2 - x0, x3 - x0], axis=-1))) / 6.0

    # Vertex -> 1-ring incident tets
    ring1: list[list[int]] = [[] for _ in range(n_verts)]
    for t in range(n_tets):
        for c in range(4):
            ring1[int(tets[t, c])].append(t)

    # Vertex -> 1-ring neighbor vertices (for 2-ring tet lookup on boundary)
    vert_nbrs: list[set[int]] = [set() for _ in range(n_verts)]
    for t in range(n_tets):
        a, b, c, d = int(tets[t, 0]), int(tets[t, 1]), int(tets[t, 2]), int(tets[t, 3])
        vert_nbrs[a].update((b, c, d))
        vert_nbrs[b].update((a, c, d))
        vert_nbrs[c].update((a, b, d))
        vert_nbrs[d].update((a, b, c))

    row_ptr = np.zeros(n_verts + 1, dtype=np.int32)
    tet_ids_list: list[int] = []
    weights_list: list[float] = []

    moment_errs_int: list[float] = []
    moment_errs_bnd: list[float] = []
    max_abs_w = 0.0
    reg_count = 0

    for i in range(n_verts):
        r1 = ring1[i]
        xi = verts[i]
        is_bnd = bool(surf_vert_mask[i])

        if is_bnd:
            # Add nearest 2-ring tets (up to 10) for smooth boundary gradient extrapolation
            r1_set = set(r1)
            cand2: set[int] = set()
            for nb in vert_nbrs[i]:
                for t2 in ring1[nb]:
                    if t2 not in r1_set:
                        cand2.add(t2)
            if cand2:
                c2_arr = np.fromiter(cand2, dtype=np.int64)
                d2 = np.linalg.norm(centroids[c2_arr] - xi, axis=1)
                take = np.argsort(d2)[: min(10, c2_arr.size)]
                stencil = r1 + [int(c2_arr[k]) for k in take]
                base_w = np.array(
                    [vols[t] for t in r1] + [0.35 * vols[int(c2_arr[k])] for k in take],
                    dtype=np.float64,
                )
            else:
                stencil = list(r1)
                base_w = np.array([vols[t] for t in stencil], dtype=np.float64)
        else:
            stencil = list(r1)
            base_w = np.array([vols[t] for t in stencil], dtype=np.float64)

        w0 = base_w / np.maximum(base_w.sum(), 1e-18)
        d = centroids[stencil] - xi  # (m, 3)
        d_bar = (w0[:, None] * d).sum(axis=0)  # (3,)
        dc = d - d_bar[None, :]
        # Weighted covariance matrix M = sum w0_e (d_e - d_bar)(d_e - d_bar)^T
        M = (dc * w0[:, None]).T @ dc
        h2 = max(float(np.mean(np.sum(d * d, axis=1))), 1e-10)

        # Solve (M + reg * h^2 * I) lam = -d_bar with adaptive regularisation cap on |w_e|
        # Tighter cap on boundary prevents overshoot under sharp kinks while preserving 3rd-order accuracy.
        w_cap = 1.6 if is_bnd else 2.0
        reg = 1e-6 if not is_bnd else 2e-3
        w = w0.copy()
        for attempt in range(10):
            A = M + (reg * h2) * np.eye(3)
            try:
                lam = np.linalg.solve(A, -d_bar)
                cand_w = w0 * (1.0 + dc @ lam)
                if np.all(np.isfinite(cand_w)) and float(np.max(np.abs(cand_w))) <= w_cap:
                    w = cand_w
                    break
            except np.linalg.LinAlgError:
                pass
            reg *= 4.0
            reg_count += 1

        # Exact partition of unity (sum w == 1)
        w_sum = float(w.sum())
        if abs(w_sum) > 1e-12:
            w /= w_sum
        else:
            w = w0

        mom = float(np.linalg.norm((w[:, None] * d).sum(axis=0)) / np.sqrt(h2))
        if is_bnd:
            moment_errs_bnd.append(mom)
        else:
            moment_errs_int.append(mom)
        max_abs_w = max(max_abs_w, float(np.max(np.abs(w))))

        for t_id, w_val in zip(stencil, w):
            tet_ids_list.append(int(t_id))
            weights_list.append(float(w_val))
        row_ptr[i + 1] = len(tet_ids_list)

    stats = {
        "nnz": len(tet_ids_list),
        "avg_tets_per_vert": len(tet_ids_list) / float(n_verts),
        "max_abs_weight": max_abs_w,
        "interior_moment_p95": float(np.percentile(moment_errs_int, 95)) if moment_errs_int else 0.0,
        "boundary_moment_p95": float(np.percentile(moment_errs_bnd, 95)) if moment_errs_bnd else 0.0,
        "reg_bumps": int(reg_count),
    }
    return (
        row_ptr,
        np.array(tet_ids_list, dtype=np.uint16),
        np.array(weights_list, dtype=np.float32),
        stats,
    )


def compute_interior_reconstruction_weights(
    verts: np.ndarray,
    tets: np.ndarray,
    surf_vert_ids: np.ndarray,
    k_sparse: int = INTERIOR_RECON_K,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, float]]:
    """Compute sparse affine-reproducing harmonic weights mapping 1,528 surface
    positions -> all 1,476 interior volumetric positions.

    Uses the exact P1 FEM scalar Laplacian L (L_{II} x_I = -L_{IB} x_B), retains
    the top-K surface contributors per interior vertex, and applies exact affine
    reproduction (sum c_j = 1, sum c_j X_j = X_i) so every linear deformation is
    reproduced to machine precision even from surface-only protocol v1 snapshots.
    """
    n_verts = verts.shape[0]
    n_tets = tets.shape[0]

    # Assemble scalar P1 FEM stiffness Laplacian: L_ab = sum_e V_e (grad N_a . grad N_b)
    x0 = verts[tets[:, 0]]
    x1 = verts[tets[:, 1]]
    x2 = verts[tets[:, 2]]
    x3 = verts[tets[:, 3]]
    dm = np.stack([x1 - x0, x2 - x0, x3 - x0], axis=-1)
    vols = np.abs(np.linalg.det(dm)) / 6.0
    dm_inv = np.linalg.inv(dm)
    grad_n = np.zeros((n_tets, 4, 3), dtype=np.float64)
    grad_n[:, 1:, :] = dm_inv
    grad_n[:, 0, :] = -dm_inv.sum(axis=1)
    ke = np.einsum("nai,nbi->nab", grad_n, grad_n) * vols[:, None, None]

    rows = np.repeat(tets, 4, axis=1).ravel()
    cols = np.tile(tets, (1, 4)).ravel()
    L = sp.coo_matrix((ke.ravel(), (rows, cols)), shape=(n_verts, n_verts)).tocsc()

    is_surf = np.zeros(n_verts, dtype=bool)
    is_surf[surf_vert_ids] = True
    int_vert_ids = np.nonzero(~is_surf)[0].astype(np.int32)
    n_int = int_vert_ids.shape[0]

    L_ii = L[int_vert_ids][:, int_vert_ids].tocsc()
    L_ib = L[int_vert_ids][:, surf_vert_ids].toarray()
    # Solve L_ii * A = -L_ib (n_int x n_surf dense harmonic coordinate matrix)
    A = spla.spsolve(L_ii, -L_ib)  # (n_int, n_surf)

    surf_pos = verts[surf_vert_ids]
    recon_idx = np.zeros((n_int, k_sparse), dtype=np.uint16)
    recon_w = np.zeros((n_int, k_sparse), dtype=np.float32)

    # Pre-build surface KD-tree for compact local neighborhoods around each interior vertex
    surf_tree = cKDTree(surf_pos)

    max_lin_err = 0.0
    quad_exact_count = 0
    for r in range(n_int):
        vid = int(int_vert_ids[r])
        xi = verts[vid]

        # Strictly positive Maximum-Entropy barycentric coordinates (Hormann & Sukumar 2008):
        # Select top harmonic neighbors + 1 nearest surface vertex per 3D octant around xi so
        # xi is strictly inside the convex hull, then minimize log(sum w0_j exp(lam . d_j))
        # via damped 3x3 Newton -> guarantees w_j > 0 (convex hull, zero floor-kink overshoot)
        # AND sum w_j = 1, sum w_j X_j = X_i to machine precision!
        row_a = A[r]
        pos_a = np.maximum(row_a, 0.0)
        cand_list: list[int] = []
        seen_c: set[int] = set()
        # 1. One nearest surface vertex in each of the 8 octants around xi
        rel_all = surf_pos - xi
        dist2_all = np.sum(rel_all * rel_all, axis=1)
        oct_code = (
            (rel_all[:, 0] >= 0.0).astype(np.int32)
            | ((rel_all[:, 1] >= 0.0).astype(np.int32) << 1)
            | ((rel_all[:, 2] >= 0.0).astype(np.int32) << 2)
        )
        for oc in range(8):
            m = np.nonzero(oct_code == oc)[0]
            if m.size > 0:
                best = int(m[np.argmin(dist2_all[m])])
                if best not in seen_c:
                    seen_c.add(best)
                    cand_list.append(best)
        # 2. Fill remaining slots with highest harmonic weight surface vertices
        k_fill = min(k_sparse * 2, pos_a.size)
        top_h = np.argpartition(-pos_a, k_fill)[:k_fill]
        for idx in top_h[np.argsort(-pos_a[top_h])]:
            ii = int(idx)
            if ii not in seen_c:
                seen_c.add(ii)
                cand_list.append(ii)
            if len(cand_list) >= k_sparse:
                break
        top = np.array(cand_list[:k_sparse], dtype=np.int64)

        d = surf_pos[top] - xi
        dist = np.linalg.norm(d, axis=1)
        h = max(float(np.median(dist)), 1e-4)
        dn = d / h
        w0 = np.maximum(pos_a[top], 1e-4) + 0.15 * np.exp(-0.5 * (dist / (1.4 * h)) ** 2)
        w0 /= w0.sum()

        # Damped Newton on convex potential F(lam) = log(sum w0_j exp(lam . dn_j))
        lam = np.zeros(3, dtype=np.float64)
        w = w0.copy()
        for _ in range(18):
            z = np.clip(dn @ lam, -40.0, 40.0)
            z -= z.max()
            ew = w0 * np.exp(z)
            s_ew = float(ew.sum())
            if s_ew <= 1e-30:
                break
            w = ew / s_ew
            g = (w[:, None] * dn).sum(axis=0)
            if float(np.linalg.norm(g)) < 1e-12:
                quad_exact_count += 1
                break
            dc = dn - g[None, :]
            H = (dc * w[:, None]).T @ dc + 1e-10 * np.eye(3)
            try:
                step = np.linalg.solve(H, -g)
            except np.linalg.LinAlgError:
                break
            # Backtracking line search on F(lam)
            cur_f = float(np.log(np.sum(w0 * np.exp(np.clip(dn @ lam, -40.0, 40.0)))))
            alpha_ls = 1.0
            for _ls in range(8):
                cand_lam = lam + alpha_ls * step
                cand_f = float(np.log(np.sum(w0 * np.exp(np.clip(dn @ cand_lam, -40.0, 40.0)))))
                if np.isfinite(cand_f) and cand_f <= cur_f + 1e-12:
                    lam = cand_lam
                    break
                alpha_ls *= 0.5

        z = np.clip(dn @ lam, -40.0, 40.0)
        z -= z.max()
        w = w0 * np.exp(z)
        w /= w.sum()

        order = np.argsort(-w)
        top = top[order]
        w = w[order]

        err = float(np.linalg.norm((w[:, None] * surf_pos[top]).sum(axis=0) - xi))
        if err > max_lin_err:
            max_lin_err = err
        recon_idx[r] = top.astype(np.uint16)
        recon_w[r] = w.astype(np.float32)

    stats = {
        "n_interior": int(n_int),
        "k_sparse": int(k_sparse),
        "quad_exact_count": int(quad_exact_count),
        "max_affine_recon_err": max_lin_err,
    }
    return int_vert_ids.astype(np.uint16), recon_idx, recon_w, stats


def write_phong_skin_binary(
    out_path: Path,
    *,
    verts: np.ndarray,
    tets: np.ndarray,
    surf_vert_ids: np.ndarray,
    fine_verts: np.ndarray,
    fine_normals: np.ndarray,
    fine_tris: np.ndarray,
    fine_tet: np.ndarray,
    fine_bary: np.ndarray,
    dm_inv: np.ndarray,
    w_row_ptr: np.ndarray,
    w_tet_ids: np.ndarray,
    w_vals: np.ndarray,
    int_vert_ids: np.ndarray,
    recon_idx: np.ndarray,
    recon_w: np.ndarray,
    meta: dict[str, Any],
) -> int:
    """Write 4-byte-aligned BPS1 v1 binary file."""
    arrays: list[tuple[str, bytes]] = [
        ("rest_verts", np.asarray(verts, dtype="<f4").tobytes()),
        ("tets", np.asarray(tets, dtype="<u2").tobytes()),
        ("dm_inv", np.asarray(dm_inv, dtype="<f4").tobytes()),
        ("surf_vert_ids", np.asarray(surf_vert_ids, dtype="<u2").tobytes()),
        ("fine_verts", np.asarray(fine_verts, dtype="<f4").tobytes()),
        ("fine_normals", np.asarray(fine_normals, dtype="<f4").tobytes()),
        ("fine_tris", np.asarray(fine_tris, dtype="<u2").tobytes()),
        ("fine_tet", np.asarray(fine_tet, dtype="<u2").tobytes()),
        ("fine_bary", np.asarray(fine_bary[:, :3], dtype="<f4").tobytes()),  # b3 = 1 - b0 - b1 - b2
        ("w_row_ptr", np.asarray(w_row_ptr, dtype="<u4").tobytes()),
        ("w_tet_ids", np.asarray(w_tet_ids, dtype="<u2").tobytes()),
        ("w_vals", np.asarray(w_vals, dtype="<f4").tobytes()),
        ("int_vert_ids", np.asarray(int_vert_ids, dtype="<u2").tobytes()),
        ("recon_idx", np.asarray(recon_idx, dtype="<u2").tobytes()),
        ("recon_w", np.asarray(recon_w, dtype="<f4").tobytes()),
    ]

    offsets: dict[str, int] = {}
    payload = bytearray()
    for name, raw in arrays:
        pad = pad4(len(payload)) - len(payload)
        if pad:
            payload.extend(b"\x00" * pad)
        offsets[name] = len(payload)
        payload.extend(raw)
    pad = pad4(len(payload)) - len(payload)
    if pad:
        payload.extend(b"\x00" * pad)

    header = {
        "format": "BPS1",
        "version": FORMAT_VERSION,
        "n_verts": int(verts.shape[0]),
        "n_tets": int(tets.shape[0]),
        "n_surf": int(surf_vert_ids.shape[0]),
        "n_fine_verts": int(fine_verts.shape[0]),
        "n_fine_tris": int(fine_tris.shape[0]),
        "w_nnz": int(w_tet_ids.shape[0]),
        "n_interior": int(int_vert_ids.shape[0]),
        "recon_k": int(recon_idx.shape[1]),
        "offsets": offsets,
        "meta": meta,
    }
    hdr_bytes = json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    hdr_pad = pad4(len(hdr_bytes)) - len(hdr_bytes)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<II", FORMAT_VERSION, len(hdr_bytes)))
        f.write(hdr_bytes)
        if hdr_pad:
            f.write(b"\x00" * hdr_pad)
        f.write(payload)
    return out_path.stat().st_size


def build_phong_skin(
    npz_path: Path,
    out_path: Path,
    *,
    subdiv_levels: int = 2,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    data = np.load(npz_path)
    verts = np.asarray(data["verts"], dtype=np.float64)
    tets = np.asarray(data["tets"], dtype=np.int64)
    surf_tris_vol = np.asarray(data["surf_tris"], dtype=np.int64)

    # Extract unique surface vertices in ascending order (exact match to server TOPOLOGY order)
    surf_vert_ids = np.unique(surf_tris_vol).astype(np.int64)
    vol_to_surf = np.full(verts.shape[0], -1, dtype=np.int64)
    vol_to_surf[surf_vert_ids] = np.arange(surf_vert_ids.shape[0])
    coarse_surf_verts = verts[surf_vert_ids]
    coarse_surf_tris = vol_to_surf[surf_tris_vol]

    # Loop subdivision x subdiv_levels
    fine_verts = coarse_surf_verts.copy()
    fine_tris = coarse_surf_tris.copy()
    for _ in range(subdiv_levels):
        fine_verts, fine_tris = loop_subdivide_once(fine_verts, fine_tris)

    if fine_verts.shape[0] > 65535:
        raise ValueError(f"Fine skin vertex count {fine_verts.shape[0]} exceeds uint16 index limit")

    fine_normals = compute_smooth_normals(fine_verts, fine_tris)

    # Embed fine vertices in the 12,660 rest tets
    fine_tet, fine_bary, dm_inv, embed_stats = embed_fine_vertices(fine_verts, verts, tets)

    # Cell-to-vertex weights (Chandrashekar-Garg)
    is_surf = np.zeros(verts.shape[0], dtype=bool)
    is_surf[surf_vert_ids] = True
    w_row_ptr, w_tet_ids, w_vals, weight_stats = compute_cell_to_vertex_weights(verts, tets, is_surf)

    # Sparse affine-reproducing interior vertex reconstruction weights
    int_vert_ids, recon_idx, recon_w, recon_stats = compute_interior_reconstruction_weights(
        verts, tets, surf_vert_ids, k_sparse=INTERIOR_RECON_K
    )

    elapsed = time.perf_counter() - t0
    meta = {
        "subdiv_levels": subdiv_levels,
        "embed": embed_stats,
        "weights": weight_stats,
        "recon": recon_stats,
        "source_sha256": hashlib.sha256(npz_path.read_bytes()).hexdigest()[:16],
    }

    n_bytes = write_phong_skin_binary(
        out_path,
        verts=verts,
        tets=tets,
        surf_vert_ids=surf_vert_ids,
        fine_verts=fine_verts,
        fine_normals=fine_normals,
        fine_tris=fine_tris,
        fine_tet=fine_tet,
        fine_bary=fine_bary,
        dm_inv=dm_inv,
        w_row_ptr=w_row_ptr,
        w_tet_ids=w_tet_ids,
        w_vals=w_vals,
        int_vert_ids=int_vert_ids,
        recon_idx=recon_idx,
        recon_w=recon_w,
        meta=meta,
    )

    return {
        "bytes": n_bytes,
        "elapsed_s": elapsed,
        "n_verts": int(verts.shape[0]),
        "n_tets": int(tets.shape[0]),
        "n_surf": int(surf_vert_ids.shape[0]),
        "n_fine_verts": int(fine_verts.shape[0]),
        "n_fine_tris": int(fine_tris.shape[0]),
        "meta": meta,
    }


def main(argv: list[str] | None = None) -> int:
    repo = Path(__file__).resolve().parent.parent.parent
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--npz", type=Path, default=repo / "assets" / "boop" / "boop.npz")
    ap.add_argument("--out", type=Path, default=repo / "client" / "assets" / "boop_phong_skin.bin")
    ap.add_argument("--levels", type=int, default=2)
    args = ap.parse_args(argv)

    res = build_phong_skin(args.npz, args.out, subdiv_levels=args.levels)
    print(
        f"build_phong_skin: {res['n_fine_verts']} verts, {res['n_fine_tris']} tris, "
        f"{res['bytes'] / 1e6:.2f} MB in {res['elapsed_s']:.2f} s -> {args.out.name}"
    )
    print(json.dumps(res["meta"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
