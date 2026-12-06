"""Body-centred cubic (BCC) lattice isosurface-stuffing tetrahedral mesher.

Pure Python + NumPy + SciPy original implementation following the algorithm of:
  Francois Labelle & Jonathan Richard Shewchuk (2007),
  "Isosurface Stuffing: Fast Tetrahedral Meshes with Good Dihedral Angles",
  ACM Transactions on Graphics (SIGGRAPH 2007).

Key properties:
- Deterministic, CPU-only, zero GPL/AGPL dependencies (original Apache-2.0 code).
- Exact mirror symmetry of the BCC lattice across x = 0.
- Conforming total-order stencil cutting with Labelle-Shewchuk vertex warping
  (alpha_long = 0.24999, alpha_short = 0.40173).
- Single face-connected component extraction and manifold boundary verification.
- Quality-preserving surface tangential equalization + interior Laplacian smoothing
  that enforces exact x-symmetry, flat foot soles on y = 0, clean dihedral angles,
  and uniform surface triangle edge lengths.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Callable
import numpy as np
from scipy.spatial import cKDTree

ALPHA_LONG = 0.24999
ALPHA_SHORT = 0.40173

# Local face vertex triples for a positively oriented tet (0, 1, 2, 3)
# such that cross(v1 - v0, v2 - v0) points OUTWARD (away from the 4th vertex).
# Verify: signed_vol = dot(cross(p1-p0, p2-p0), p3-p0) > 0:
#   face opp 3: (0, 2, 1) -> cross(p2-p0, p1-p0) = -cross(p1-p0, p2-p0), dots < 0 with (p3-p0) -> OUTWARD
#   face opp 2: (0, 1, 3) -> dot(cross(p1-p0, p3-p0), p2-p0) = -signed_vol < 0 -> OUTWARD
#   face opp 1: (0, 3, 2) -> dot(cross(p3-p0, p2-p0), p1-p0) = -signed_vol < 0 -> OUTWARD
#   face opp 0: (1, 2, 3) -> dot(cross(p2-p1, p3-p1), p0-p1) = -signed_vol < 0 -> OUTWARD
TET_OUTWARD_FACES = np.array(
    [
        [0, 2, 1],
        [0, 1, 3],
        [0, 3, 2],
        [1, 2, 3],
    ],
    dtype=np.int32,
)


def tet_signed_volumes(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Compute signed volume (1/6 * det) for each tet (M, 4)."""
    v0 = verts[tets[:, 0]]
    v1 = verts[tets[:, 1]]
    v2 = verts[tets[:, 2]]
    v3 = verts[tets[:, 3]]
    return np.einsum("ij,ij->i", np.cross(v1 - v0, v2 - v0), v3 - v0) / 6.0


def orient_tets_positive(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Ensure every tet has positive signed volume by swapping indices 2 and 3 if needed."""
    out = tets.copy()
    vols = tet_signed_volumes(verts, out)
    neg = vols < 0.0
    if np.any(neg):
        out[neg, 2], out[neg, 3] = out[neg, 3].copy(), out[neg, 2].copy()
    return out


def tet_dihedral_angles_deg(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Compute all 6 dihedral angles (in degrees) for each tet, shape (M, 6)."""
    v = verts[tets]  # (M, 4, 3)
    # Outward-pointing face normals (up to global orientation flip, angles are invariant)
    n0 = np.cross(v[:, 2] - v[:, 1], v[:, 3] - v[:, 1])  # opp v0
    n1 = np.cross(v[:, 3] - v[:, 0], v[:, 2] - v[:, 0])  # opp v1
    n2 = np.cross(v[:, 1] - v[:, 0], v[:, 3] - v[:, 0])  # opp v2
    n3 = np.cross(v[:, 2] - v[:, 0], v[:, 1] - v[:, 0])  # opp v3
    normals = np.stack([n0, n1, n2, n3], axis=1)  # (M, 4, 3)
    norms = np.linalg.norm(normals, axis=2, keepdims=True)
    normals = normals / np.maximum(norms, 1e-18)

    pairs = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    angles = np.empty((len(tets), 6), dtype=np.float64)
    for k, (i, j) in enumerate(pairs):
        # Dihedral angle between two faces with outward normals ni, nj is pi - arccos(ni . nj)
        cos_a = np.clip(-np.einsum("ij,ij->i", normals[:, i], normals[:, j]), -1.0, 1.0)
        angles[:, k] = np.degrees(np.arccos(cos_a))
    return angles


def single_tet_min_dihedral(p0: np.ndarray, p1: np.ndarray, p2: np.ndarray, p3: np.ndarray) -> float:
    """Fast minimum dihedral angle (degrees) for a single tet, or -1 if degenerate/inverted."""
    e1 = p1 - p0
    e2 = p2 - p0
    e3 = p3 - p0
    vol6 = float(np.dot(np.cross(e1, e2), e3))
    if abs(vol6) < 1e-16:
        return -1.0
    if vol6 < 0.0:
        p2, p3 = p3, p2
    n0 = np.cross(p2 - p1, p3 - p1)
    n1 = np.cross(p3 - p0, p2 - p0)
    n2 = np.cross(p1 - p0, p3 - p0)
    n3 = np.cross(p2 - p0, p1 - p0)
    ns = [n0, n1, n2, n3]
    for i in range(4):
        ln = float(np.linalg.norm(ns[i]))
        if ln < 1e-16:
            return -1.0
        ns[i] = ns[i] / ln
    min_ang = 180.0
    for i in range(4):
        for j in range(i + 1, 4):
            c = max(-1.0, min(1.0, -float(np.dot(ns[i], ns[j]))))
            ang = float(np.degrees(np.arccos(c)))
            if ang < min_ang:
                min_ang = ang
    return min_ang


def extract_surface_triangles(tets: np.ndarray) -> np.ndarray:
    """Extract outward-wound boundary faces of a positively-oriented tet mesh."""
    all_faces = tets[:, TET_OUTWARD_FACES].reshape(-1, 3)  # (4M, 3)
    sorted_faces = np.sort(all_faces, axis=1)
    # Hash sorted triples via structured view for fast exact unique counts
    view = np.ascontiguousarray(sorted_faces).view(
        np.dtype((np.void, sorted_faces.dtype.itemsize * 3))
    ).ravel()
    _, idx, counts = np.unique(view, return_index=True, return_counts=True)
    boundary_idx = idx[counts == 1]
    return np.ascontiguousarray(all_faces[boundary_idx], dtype=np.int32)


def keep_largest_face_connected_component(verts: np.ndarray, tets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Keep only the largest face-adjacent connected component of tets and compact vertices."""
    m = len(tets)
    if m == 0:
        return verts, tets
    face_map: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for ti in range(m):
        a, b, c, d = int(tets[ti, 0]), int(tets[ti, 1]), int(tets[ti, 2]), int(tets[ti, 3])
        for f in (
            tuple(sorted((a, b, c))),
            tuple(sorted((a, b, d))),
            tuple(sorted((a, c, d))),
            tuple(sorted((b, c, d))),
        ):
            face_map[f].append(ti)

    adj: list[list[int]] = [[] for _ in range(m)]
    for tris in face_map.values():
        if len(tris) == 2:
            u, v = tris
            adj[u].append(v)
            adj[v].append(u)

    visited = np.zeros(m, dtype=bool)
    best_comp: list[int] = []
    for start in range(m):
        if visited[start]:
            continue
        comp: list[int] = []
        q = deque([start])
        visited[start] = True
        while q:
            u = q.popleft()
            comp.append(u)
            for nb in adj[u]:
                if not visited[nb]:
                    visited[nb] = True
                    q.append(nb)
        if len(comp) > len(best_comp):
            best_comp = comp

    best_comp.sort()
    kept_tets = tets[np.asarray(best_comp, dtype=np.int32)]
    used_verts, inv = np.unique(kept_tets.ravel(), return_inverse=True)
    new_verts = np.ascontiguousarray(verts[used_verts], dtype=np.float64)
    new_tets = np.ascontiguousarray(inv.reshape(-1, 4), dtype=np.int32)
    return new_verts, new_tets


def peel_nonmanifold_boundary_tets(verts: np.ndarray, tets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Iteratively remove any isolated pinch tets causing non-manifold boundary edges or vertices."""
    for _ in range(16):
        surf = extract_surface_triangles(tets)
        edge_counts: dict[tuple[int, int], int] = defaultdict(int)
        v_tris: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
        for f in surf:
            a, b, c = int(f[0]), int(f[1]), int(f[2])
            for e in ((a, b), (b, c), (c, a)):
                key = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
                edge_counts[key] += 1
            v_tris[a].append((a, b, c))
            v_tris[b].append((a, b, c))
            v_tris[c].append((a, b, c))

        bad_verts: set[int] = set()
        for (u, v), cnt in edge_counts.items():
            if cnt != 2:
                bad_verts.add(u)
                bad_verts.add(v)

        for v, tris in v_tris.items():
            # Link of vertex v in the boundary surface must be a single cycle
            link_adj: dict[int, list[int]] = defaultdict(list)
            for a, b, c in tris:
                if a == v:
                    u, w = b, c
                elif b == v:
                    u, w = a, c
                else:
                    u, w = a, b
                link_adj[u].append(w)
                link_adj[w].append(u)
            if any(len(nbs) != 2 for nbs in link_adj.values()):
                bad_verts.add(v)
                continue
            start = next(iter(link_adj))
            seen = {start}
            q = deque([start])
            while q:
                cur = q.popleft()
                for nb in link_adj[cur]:
                    if nb not in seen:
                        seen.add(nb)
                        q.append(nb)
            if len(seen) != len(link_adj):
                bad_verts.add(v)

        if not bad_verts:
            return verts, tets

        # Remove tets that have 3 or 4 vertices on the boundary and touch a bad vertex
        surf_verts = set(np.unique(surf).tolist())
        keep_mask = np.ones(len(tets), dtype=bool)
        for ti, tet in enumerate(tets):
            tv = [int(x) for x in tet]
            if any(x in bad_verts for x in tv):
                if sum(1 for x in tv if x in surf_verts) >= 3:
                    keep_mask[ti] = False
        if np.all(keep_mask):
            break
        tets = tets[keep_mask]
        verts, tets = keep_largest_face_connected_component(verts, tets)
    return verts, tets


def bcc_isosurface_stuffing(
    sdf_fn: Callable[[np.ndarray], np.ndarray],
    bmin: np.ndarray,
    bmax: np.ndarray,
    spacing: float,
    y_offset_frac: float = -0.05,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate a tetrahedral mesh of {x : sdf_fn(x) <= 0} via BCC isosurface stuffing.

    Args:
        sdf_fn: Vectorized signed distance function (N, 3) -> (N,), negative inside.
        bmin, bmax: Bounding box containing the domain.
        spacing: BCC grid cube spacing s (metres).
        y_offset_frac: Vertical shift in multiples of s so y = 0 snaps cleanly to a lattice plane.

    Returns:
        (verts, tets) with verts float64 (N, 3) and positively oriented tets int32 (M, 4).
    """
    s = float(spacing)
    half = 0.5 * s
    y0 = y_offset_frac * s

    # Symmetric integer cube index bounds around x = 0, z = 0
    nx = int(np.ceil(max(abs(bmin[0]), abs(bmax[0])) / s)) + 2
    nz = int(np.ceil(max(abs(bmin[2]), abs(bmax[2])) / s)) + 2
    iy_min = int(np.floor((bmin[1] - y0) / s)) - 2
    iy_max = int(np.ceil((bmax[1] - y0) / s)) + 2

    # Build grid of cube origins (a, b, c) where black vertex is at (2a, 2b, 2c) in half-step coords
    # Black vertices cover a in [-nx..nx], b in [iy_min..iy_max], c in [-nz..nz]
    # Red vertices cover a in [-nx..nx-1], b in [iy_min..iy_max-1], c in [-nz..nz-1] at (2a+1, 2b+1, 2c+1)
    na = 2 * nx + 1
    nb = iy_max - iy_min + 1
    nc = 2 * nz + 1

    # Helper to index black and red vertices flatly
    n_black = na * nb * nc
    n_red = (na - 1) * (nb - 1) * (nc - 1)

    a_b, b_b, c_b = np.meshgrid(
        np.arange(-nx, nx + 1, dtype=np.int32),
        np.arange(iy_min, iy_max + 1, dtype=np.int32),
        np.arange(-nz, nz + 1, dtype=np.int32),
        indexing="ij",
    )
    ix_b = (2 * a_b).ravel()
    iy_b = (2 * b_b).ravel()
    iz_b = (2 * c_b).ravel()

    a_r, b_r, c_r = np.meshgrid(
        np.arange(-nx, nx, dtype=np.int32),
        np.arange(iy_min, iy_max, dtype=np.int32),
        np.arange(-nz, nz, dtype=np.int32),
        indexing="ij",
    )
    ix_r = (2 * a_r + 1).ravel()
    iy_r = (2 * b_r + 1).ravel()
    iz_r = (2 * c_r + 1).ravel()

    ix = np.concatenate([ix_b, ix_r])
    iy = np.concatenate([iy_b, iy_r])
    iz = np.concatenate([iz_b, iz_r])
    is_red = np.zeros(n_black + n_red, dtype=bool)
    is_red[n_black:] = True

    lat_pos = np.column_stack(
        [
            ix.astype(np.float64) * half,
            iy.astype(np.float64) * half + y0,
            iz.astype(np.float64) * half,
        ]
    )

    # Evaluate SDF on all lattice vertices at once
    lat_sdf = sdf_fn(lat_pos)

    def black_id(ia: np.ndarray, ib: np.ndarray, ic: np.ndarray) -> np.ndarray:
        return (ia * nb + ib) * nc + ic

    def red_id(ia: np.ndarray, ib: np.ndarray, ic: np.ndarray) -> np.ndarray:
        return n_black + (ia * (nb - 1) + ib) * (nc - 1) + ic

    # Generate all BCC tets around interior black-black edges
    tet_chunks: list[np.ndarray] = []

    # 1. X-axis black-black edges: ia in [0..na-2], ib in [1..nb-2], ic in [1..nc-2]
    ia, ib, ic = np.meshgrid(
        np.arange(0, na - 1, dtype=np.int32),
        np.arange(1, nb - 1, dtype=np.int32),
        np.arange(1, nc - 1, dtype=np.int32),
        indexing="ij",
    )
    ia, ib, ic = ia.ravel(), ib.ravel(), ic.ravel()
    b0 = black_id(ia, ib, ic)
    b1 = black_id(ia + 1, ib, ic)
    r0 = red_id(ia, ib - 1, ic - 1)
    r1 = red_id(ia, ib, ic - 1)
    r2 = red_id(ia, ib, ic)
    r3 = red_id(ia, ib - 1, ic)
    for ra, rb in ((r0, r1), (r1, r2), (r2, r3), (r3, r0)):
        tet_chunks.append(np.column_stack([b0, b1, ra, rb]))

    # 2. Y-axis black-black edges: ia in [1..na-2], ib in [0..nb-2], ic in [1..nc-2]
    ia, ib, ic = np.meshgrid(
        np.arange(1, na - 1, dtype=np.int32),
        np.arange(0, nb - 1, dtype=np.int32),
        np.arange(1, nc - 1, dtype=np.int32),
        indexing="ij",
    )
    ia, ib, ic = ia.ravel(), ib.ravel(), ic.ravel()
    b0 = black_id(ia, ib, ic)
    b1 = black_id(ia, ib + 1, ic)
    r0 = red_id(ia - 1, ib, ic - 1)
    r1 = red_id(ia, ib, ic - 1)
    r2 = red_id(ia, ib, ic)
    r3 = red_id(ia - 1, ib, ic)
    for ra, rb in ((r0, r1), (r1, r2), (r2, r3), (r3, r0)):
        tet_chunks.append(np.column_stack([b0, b1, ra, rb]))

    # 3. Z-axis black-black edges: ia in [1..na-2], ib in [1..nb-2], ic in [0..nc-2]
    ia, ib, ic = np.meshgrid(
        np.arange(1, na - 1, dtype=np.int32),
        np.arange(1, nb - 1, dtype=np.int32),
        np.arange(0, nc - 1, dtype=np.int32),
        indexing="ij",
    )
    ia, ib, ic = ia.ravel(), ib.ravel(), ic.ravel()
    b0 = black_id(ia, ib, ic)
    b1 = black_id(ia, ib, ic + 1)
    r0 = red_id(ia - 1, ib - 1, ic)
    r1 = red_id(ia, ib - 1, ic)
    r2 = red_id(ia, ib, ic)
    r3 = red_id(ia - 1, ib, ic)
    for ra, rb in ((r0, r1), (r1, r2), (r2, r3), (r3, r0)):
        tet_chunks.append(np.column_stack([b0, b1, ra, rb]))

    all_tets = np.vstack(tet_chunks)

    # Filter to tets with at least one non-positive vertex (inside or on boundary)
    tet_sdfs = lat_sdf[all_tets]
    cand_mask = np.any(tet_sdfs <= 0.0, axis=1)
    cand_tets = all_tets[cand_mask]

    # Collect unique edges of candidate tets that cross zero (strictly opposite signs)
    edge_pairs = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    e_u = np.concatenate([cand_tets[:, i] for i, _ in edge_pairs])
    e_v = np.concatenate([cand_tets[:, j] for _, j in edge_pairs])
    lo = np.minimum(e_u, e_v)
    hi = np.maximum(e_u, e_v)
    # Deduplicate edges
    edge_keys = lo.astype(np.int64) * (n_black + n_red) + hi.astype(np.int64)
    _, uniq_idx = np.unique(edge_keys, return_index=True)
    lo = lo[uniq_idx]
    hi = hi[uniq_idx]

    s_lo = lat_sdf[lo]
    s_hi = lat_sdf[hi]
    cross_mask = ((s_lo < 0.0) & (s_hi > 0.0)) | ((s_lo > 0.0) & (s_hi < 0.0))
    c_u = lo[cross_mask]
    c_v = hi[cross_mask]

    # Orient each cut edge so c_neg has sdf < 0 and c_pos has sdf > 0
    swap = lat_sdf[c_u] > 0.0
    c_neg = np.where(swap, c_v, c_u)
    c_pos = np.where(swap, c_u, c_v)

    # Vectorized bisection for exact zero-crossing t in (0, 1) along (c_neg -> c_pos)
    p_neg = lat_pos[c_neg]
    p_pos = lat_pos[c_pos]
    t_lo = np.zeros(len(c_neg), dtype=np.float64)
    t_hi = np.ones(len(c_neg), dtype=np.float64)
    for _ in range(26):
        t_mid = 0.5 * (t_lo + t_hi)
        p_mid = p_neg + t_mid[:, None] * (p_pos - p_neg)
        f_mid = sdf_fn(p_mid)
        t_lo = np.where(f_mid < 0.0, t_mid, t_lo)
        t_hi = np.where(f_mid >= 0.0, t_mid, t_hi)
    t_cut = 0.5 * (t_lo + t_hi)
    p_cut = p_neg + t_cut[:, None] * (p_pos - p_neg)

    # Labelle-Shewchuk violation test & vertex warping
    same_color = is_red[c_neg] == is_red[c_pos]
    alpha = np.where(same_color, ALPHA_LONG, ALPHA_SHORT)
    edge_len = np.linalg.norm(p_pos - p_neg, axis=1)

    warped_pos = lat_pos.copy()
    best_warp_dist: dict[int, tuple[float, tuple[int, float, float, float]]] = {}
    best_warp_pt: dict[int, np.ndarray] = {}

    # Check violations at negative endpoints (t_cut < alpha)
    viol_neg = np.nonzero(t_cut < alpha)[0]
    for idx in viol_neg:
        vid = int(c_neg[idx])
        dist = float(t_cut[idx] * edge_len[idx])
        pt = p_cut[idx]
        # Symmetric deterministic tie-breaker
        tie = (int(is_red[c_pos[idx]]), round(abs(float(pt[0])), 9), round(float(pt[1]), 9), round(float(pt[2]), 9))
        key = (round(dist, 12), tie)
        if vid not in best_warp_dist or key < best_warp_dist[vid]:
            best_warp_dist[vid] = key
            best_warp_pt[vid] = pt

    # Check violations at positive endpoints (1 - t_cut < alpha)
    viol_pos = np.nonzero((1.0 - t_cut) < alpha)[0]
    for idx in viol_pos:
        vid = int(c_pos[idx])
        dist = float((1.0 - t_cut[idx]) * edge_len[idx])
        pt = p_cut[idx]
        tie = (int(is_red[c_neg[idx]]), round(abs(float(pt[0])), 9), round(float(pt[1]), 9), round(float(pt[2]), 9))
        key = (round(dist, 12), tie)
        if vid not in best_warp_dist or key < best_warp_dist[vid]:
            best_warp_dist[vid] = key
            best_warp_pt[vid] = pt

    # Apply warps and compute vertex signs (-1 inside, 0 on surface, +1 outside)
    v_sign = np.where(lat_sdf < 0.0, -1, np.where(lat_sdf > 0.0, 1, 0)).astype(np.int8)
    for vid, pt in best_warp_pt.items():
        warped_pos[vid] = pt
        v_sign[vid] = 0

    # Build lookup for cut points on edges that are STILL (-1, +1) after warping
    verts_list: list[np.ndarray] = [warped_pos]
    next_vid = len(warped_pos)
    cut_vid_map: dict[tuple[int, int], int] = {}
    new_cut_pts: list[np.ndarray] = []

    for idx in range(len(c_neg)):
        u = int(c_neg[idx])
        v = int(c_pos[idx])
        if v_sign[u] == -1 and v_sign[v] == 1:
            ek = (u, v) if u < v else (v, u)
            cut_vid_map[ek] = next_vid
            new_cut_pts.append(p_cut[idx])
            next_vid += 1

    if new_cut_pts:
        verts_list.append(np.asarray(new_cut_pts, dtype=np.float64))
    verts = np.vstack(verts_list)

    # Symmetric total-order key for original lattice vertices (black < red, then |ix|, iy, iz, ix)
    def v_order_key(vid: int) -> tuple[int, int, int, int, int]:
        return (int(is_red[vid]), abs(int(ix[vid])), int(iy[vid]), int(iz[vid]), int(ix[vid]))

    def get_cut(u: int, v: int) -> int:
        return cut_vid_map[(u, v) if u < v else (v, u)]

    # Stencil cutting over candidate tets
    out_tets: list[tuple[int, int, int, int]] = []
    for tet in cand_tets:
        vs = [int(tet[0]), int(tet[1]), int(tet[2]), int(tet[3])]
        neg = [v for v in vs if v_sign[v] == -1]
        zero = [v for v in vs if v_sign[v] == 0]
        pos = [v for v in vs if v_sign[v] == 1]

        n_neg, n_zero, n_pos = len(neg), len(zero), len(pos)
        if n_neg == 0:
            # Keep an all-zero tet only if strictly interior and well-shaped
            if n_zero == 4:
                centroid = 0.25 * (verts[vs[0]] + verts[vs[1]] + verts[vs[2]] + verts[vs[3]])
                if float(sdf_fn(centroid[None, :])[0]) < -1e-6:
                    if single_tet_min_dihedral(verts[vs[0]], verts[vs[1]], verts[vs[2]], verts[vs[3]]) > 10.0:
                        out_tets.append((vs[0], vs[1], vs[2], vs[3]))
            continue

        if n_pos == 0:
            # Fully retained (inside + optional boundary zeros)
            out_tets.append((vs[0], vs[1], vs[2], vs[3]))
            continue

        # Sort inside vertices by symmetric total order so shared quad faces always conform
        neg.sort(key=v_order_key)

        if n_neg == 1 and n_zero == 0 and n_pos == 3:
            a = neg[0]
            out_tets.append((a, get_cut(a, pos[0]), get_cut(a, pos[1]), get_cut(a, pos[2])))
        elif n_neg == 1 and n_zero == 1 and n_pos == 2:
            a = neg[0]
            z0 = zero[0]
            out_tets.append((a, z0, get_cut(a, pos[0]), get_cut(a, pos[1])))
        elif n_neg == 1 and n_zero == 2 and n_pos == 1:
            a = neg[0]
            out_tets.append((a, zero[0], zero[1], get_cut(a, pos[0])))
        elif n_neg == 2 and n_zero == 1 and n_pos == 1:
            a, b = neg[0], neg[1]  # key(a) < key(b)
            z0 = zero[0]
            d = pos[0]
            pad = get_cut(a, d)
            pbd = get_cut(b, d)
            # Quad (a, b, pbd, pad) split along diagonal (a, pbd)
            out_tets.append((a, b, z0, pbd))
            out_tets.append((a, pad, z0, pbd))
        elif n_neg == 2 and n_zero == 0 and n_pos == 2:
            a, b = neg[0], neg[1]  # key(a) < key(b)
            c, d = pos[0], pos[1]
            pac = get_cut(a, c)
            pad = get_cut(a, d)
            pbc = get_cut(b, c)
            pbd = get_cut(b, d)
            # Both shared quads split from smaller key a -> diagonals (a, pbc) and (a, pbd)
            out_tets.append((a, b, pbc, pbd))
            # Pyramid apex a, base quad (pac, pad, pbd, pbc): choose best cut-face diagonal
            q1 = min(
                single_tet_min_dihedral(verts[a], verts[pac], verts[pad], verts[pbd]),
                single_tet_min_dihedral(verts[a], verts[pac], verts[pbd], verts[pbc]),
            )
            q2 = min(
                single_tet_min_dihedral(verts[a], verts[pac], verts[pad], verts[pbc]),
                single_tet_min_dihedral(verts[a], verts[pad], verts[pbd], verts[pbc]),
            )
            if q1 >= q2:
                out_tets.append((a, pac, pad, pbd))
                out_tets.append((a, pac, pbd, pbc))
            else:
                out_tets.append((a, pac, pad, pbc))
                out_tets.append((a, pad, pbd, pbc))
        elif n_neg == 3 and n_zero == 0 and n_pos == 1:
            a, b, e = neg[0], neg[1], neg[2]  # key(a) < key(b) < key(e)
            d = pos[0]
            pad = get_cut(a, d)
            pbd = get_cut(b, d)
            ped = get_cut(e, d)
            out_tets.append((a, b, e, ped))
            out_tets.append((a, b, pbd, ped))
            out_tets.append((a, pad, pbd, ped))

    tets_arr = np.asarray(out_tets, dtype=np.int32)
    tets_arr = orient_tets_positive(verts, tets_arr)
    verts, tets_arr = keep_largest_face_connected_component(verts, tets_arr)
    verts, tets_arr = peel_nonmanifold_boundary_tets(verts, tets_arr)
    tets_arr = orient_tets_positive(verts, tets_arr)
    return verts, tets_arr


def _local_min_max_dihedral(verts: np.ndarray, tets: np.ndarray, tet_ids: np.ndarray) -> tuple[float, float, float]:
    """Return (min_signed_vol, min_dihedral_deg, max_dihedral_deg) over a subset of tets."""
    sub = tets[tet_ids]
    vols = tet_signed_volumes(verts, sub)
    min_v = float(np.min(vols))
    if min_v <= 0.0:
        return min_v, 0.0, 180.0
    ang = tet_dihedral_angles_deg(verts, sub)
    return min_v, float(np.min(ang)), float(np.max(ang))


def smooth_tet_mesh(
    verts: np.ndarray,
    tets: np.ndarray,
    sdf_fn: Callable[[np.ndarray], np.ndarray],
    sdf_grad_fn: Callable[[np.ndarray], np.ndarray],
    n_passes: int = 8,
    min_dihedral_guard: float = 16.0,
    max_dihedral_guard: float = 154.0,
    sole_y_tol: float = 0.0025,
) -> np.ndarray:
    """Quality-preserving boundary tangential + interior Laplacian smoothing.

    - Preserves exact x = 0 symmetry by moving mirror pairs simultaneously.
    - Keeps flat sole vertices pinned to y = 0.
    - Equalizes surface edge lengths along the SDF tangent plane and re-projects to sdf = 0.
    - Rejects any move that would invert a tet or worsen dihedral quality below guard thresholds.
    """
    pts = verts.astype(np.float64).copy()
    n_v = len(pts)
    surf = extract_surface_triangles(tets)

    # Identify boundary vertices, surface neighbors, full neighbors, and incident tets
    is_surf = np.zeros(n_v, dtype=bool)
    is_surf[surf.ravel()] = True

    surf_adj: list[set[int]] = [set() for _ in range(n_v)]
    for a, b, c in surf:
        ai, bi, ci = int(a), int(b), int(c)
        surf_adj[ai].update((bi, ci))
        surf_adj[bi].update((ai, ci))
        surf_adj[ci].update((ai, bi))

    vol_adj: list[set[int]] = [set() for _ in range(n_v)]
    v_tets_list: list[list[int]] = [[] for _ in range(n_v)]
    for ti, tet in enumerate(tets):
        tv = [int(x) for x in tet]
        for x in tv:
            v_tets_list[x].append(ti)
            for y in tv:
                if x != y:
                    vol_adj[x].add(y)

    v_tets = [np.asarray(lst, dtype=np.int32) for lst in v_tets_list]
    surf_nbs = [np.asarray(sorted(s), dtype=np.int32) for s in surf_adj]
    vol_nbs = [np.asarray(sorted(s), dtype=np.int32) for s in vol_adj]

    # Identify flat-sole boundary vertices (y near 0 and downward normal)
    grads0 = sdf_grad_fn(pts)
    gnorm0 = np.maximum(np.linalg.norm(grads0, axis=1, keepdims=True), 1e-12)
    normals0 = grads0 / gnorm0
    is_sole = is_surf & (pts[:, 1] <= sole_y_tol) & (normals0[:, 1] < -0.75)

    # Identify exact x -> -x mirror vertex pairs
    mirrored = pts.copy()
    mirrored[:, 0] = -mirrored[:, 0]
    tree = cKDTree(pts)
    dists, indices = tree.query(mirrored, k=1)

    # Estimate mean surface edge length for pairing tolerance
    se = np.vstack([surf[:, [0, 1]], surf[:, [1, 2]], surf[:, [2, 0]]])
    mean_edge = float(np.mean(np.linalg.norm(pts[se[:, 0]] - pts[se[:, 1]], axis=1)))
    pair_tol = 0.25 * mean_edge

    mirror_of = np.full(n_v, -1, dtype=np.int32)
    is_sym_plane = np.zeros(n_v, dtype=bool)
    for i in range(n_v):
        j = int(indices[i])
        if j == i and abs(pts[i, 0]) < 0.15 * mean_edge:
            is_sym_plane[i] = True
            mirror_of[i] = i
        elif j != i and dists[i] < pair_tol and int(indices[j]) == i and is_surf[i] == is_surf[j]:
            mirror_of[i] = j

    # Precompute vertex groups to visit deterministically (each mirror pair visited once)
    visit_groups: list[tuple[int, ...]] = []
    seen = np.zeros(n_v, dtype=bool)
    for i in range(n_v):
        if seen[i]:
            continue
        j = int(mirror_of[i])
        if j >= 0 and j != i:
            seen[i] = True
            seen[j] = True
            visit_groups.append((i, j))
        else:
            seen[i] = True
            visit_groups.append((i,))

    def project_single_surface(p: np.ndarray, sole: bool) -> np.ndarray:
        q = p.copy()
        for _ in range(5):
            d = float(sdf_fn(q[None, :])[0])
            if abs(d) < 1e-7:
                break
            g = sdf_grad_fn(q[None, :])[0]
            g2 = float(np.dot(g, g))
            if g2 < 1e-12:
                break
            q = q - (d / g2) * g
        if sole and q[1] < 0.0012:
            # Keep truly flat sole vertices flush with y = 0 without sliding rim vertices inward
            g_chk = sdf_grad_fn(q[None, :])[0]
            gn_chk = float(np.linalg.norm(g_chk))
            if gn_chk > 1e-12 and (g_chk[1] / gn_chk) < -0.96:
                q[1] = 0.0
        if q[1] < 0.0:
            q[1] = 0.0
        return q

    def try_move(group: tuple[int, ...], proposals: list[np.ndarray], strict_improve: bool = False) -> bool:
        if len(group) == 1:
            tids = v_tets[group[0]]
        else:
            tids = np.unique(np.concatenate([v_tets[group[0]], v_tets[group[1]]]))

        old_v, old_min_a, old_max_a = _local_min_max_dihedral(pts, tets, tids)
        saved = [pts[idx].copy() for idx in group]
        for idx, prop in zip(group, proposals):
            pts[idx] = prop
        new_v, new_min_a, new_max_a = _local_min_max_dihedral(pts, tets, tids)

        # Evaluate acceptance
        accept = False
        if new_v > 1e-13:
            if strict_improve:
                # Improve worst angle margin
                old_margin = min(old_min_a, 180.0 - old_max_a)
                new_margin = min(new_min_a, 180.0 - new_max_a)
                accept = new_margin > old_margin + 0.05
            else:
                min_ok = (new_min_a >= min_dihedral_guard) or (new_min_a >= old_min_a - 0.05)
                max_ok = (new_max_a <= max_dihedral_guard) or (new_max_a <= old_max_a + 0.05)
                accept = min_ok and max_ok

        if not accept:
            for idx, orig in zip(group, saved):
                pts[idx] = orig
        return accept

    # Exact symmetry projection of initial positions for matched pairs
    for grp in visit_groups:
        if len(grp) == 2:
            i, j = grp
            avg = 0.5 * (pts[i] + np.array([-pts[j, 0], pts[j, 1], pts[j, 2]]))
            if is_surf[i]:
                avg = project_single_surface(avg, bool(is_sole[i]))
            try_move((i, j), [avg, np.array([-avg[0], avg[1], avg[2]])], strict_improve=False)
        elif is_sym_plane[grp[0]]:
            i = grp[0]
            p = pts[i].copy()
            p[0] = 0.0
            if is_surf[i]:
                p = project_single_surface(p, bool(is_sole[i]))
                p[0] = 0.0
            try_move((i,), [p], strict_improve=False)

    # Main alternating tangential-surface + interior-Laplacian smoothing passes
    for p_idx in range(n_passes):
        # 1. Surface tangential smoothing (equalize incident surface edge lengths)
        omega_s = 0.30 if p_idx < n_passes - 2 else 0.18
        for grp in visit_groups:
            i = grp[0]
            if not is_surf[i]:
                continue
            nbs = surf_nbs[i]
            if len(nbs) == 0:
                continue
            # Edge-length weighted target pulls vertex away from short edges and toward long edges
            nb_pts = pts[nbs]
            vecs = nb_pts - pts[i]
            lens = np.linalg.norm(vecs, axis=1)
            # Weight proportional to edge length (stronger pull along longer edges, gentler along short)
            w = np.maximum(lens, 1e-9) ** 1.5
            target = np.sum(nb_pts * w[:, None], axis=0) / np.sum(w)

            disp = target - pts[i]
            g = sdf_grad_fn(pts[i : i + 1])[0]
            gn = float(np.linalg.norm(g))
            if gn > 1e-12:
                n_hat = g / gn
                disp = disp - float(np.dot(disp, n_hat)) * n_hat
            prop_i = pts[i] + omega_s * disp
            if len(grp) == 1 and is_sym_plane[i]:
                prop_i[0] = 0.0
            prop_i = project_single_surface(prop_i, bool(is_sole[i]))
            if len(grp) == 1 and is_sym_plane[i]:
                prop_i[0] = 0.0

            if len(grp) == 2:
                prop_j = np.array([-prop_i[0], prop_i[1], prop_i[2]])
                try_move(grp, [prop_i, prop_j], strict_improve=False)
            else:
                try_move(grp, [prop_i], strict_improve=False)

        # 2. Interior Laplacian smoothing (equalize volume tets)
        omega_v = 0.40
        for grp in visit_groups:
            i = grp[0]
            if is_surf[i]:
                continue
            nbs = vol_nbs[i]
            if len(nbs) == 0:
                continue
            target = np.mean(pts[nbs], axis=0)
            prop_i = pts[i] + omega_v * (target - pts[i])
            if len(grp) == 1 and is_sym_plane[i]:
                prop_i[0] = 0.0
            if len(grp) == 2:
                prop_j = np.array([-prop_i[0], prop_i[1], prop_i[2]])
                try_move(grp, [prop_i, prop_j], strict_improve=False)
            else:
                try_move(grp, [prop_i], strict_improve=False)

    # 3. Targeted surface edge-length equalization pass (improves max/min edge ratio)
    surf_edges_all = np.unique(
        np.sort(np.vstack([surf[:, [0, 1]], surf[:, [1, 2]], surf[:, [2, 0]]]), axis=1),
        axis=0,
    )
    for _ in range(12):
        elens = np.linalg.norm(pts[surf_edges_all[:, 0]] - pts[surf_edges_all[:, 1]], axis=1)
        e_mean = float(np.mean(elens))
        e_ratio = float(np.max(elens) / max(np.min(elens), 1e-12))
        if e_ratio <= 2.00:
            break
        # Target vertices incident to the shortest or longest surface edges (plus 1-ring)
        short_mask = elens < 0.78 * e_mean
        long_mask = elens > 1.24 * e_mean
        extreme_v = set(np.unique(surf_edges_all[short_mask | long_mask]).tolist())
        if not extreme_v:
            break
        # Also relax interior neighbors of extreme surface vertices so dihedral guards stay happy
        interior_relax: set[int] = set()
        for v in extreme_v:
            for nb in vol_nbs[v]:
                if not is_surf[int(nb)]:
                    interior_relax.add(int(nb))

        for grp in visit_groups:
            if not any(v in extreme_v for v in grp):
                continue
            i = grp[0]
            if not is_surf[i]:
                continue
            nbs = surf_nbs[i]
            if len(nbs) == 0:
                continue
            vecs = pts[nbs] - pts[i]
            lens = np.linalg.norm(vecs, axis=1)
            dirs = vecs / np.maximum(lens[:, None], 1e-12)
            # Stronger weight on extreme edges so shortest lengthens and longest shortens
            err = lens - e_mean
            wt = np.where((lens < 0.75 * e_mean) | (lens > 1.25 * e_mean), 2.2, 1.0)
            force = np.sum(dirs * (err * wt)[:, None], axis=0) / np.sum(wt)
            g = sdf_grad_fn(pts[i : i + 1])[0]
            gn = float(np.linalg.norm(g))
            if gn > 1e-12:
                n_hat = g / gn
                force = force - float(np.dot(force, n_hat)) * n_hat
            for step in (0.50, 0.30, 0.15):
                prop_i = pts[i] + step * force
                if len(grp) == 1 and is_sym_plane[i]:
                    prop_i[0] = 0.0
                prop_i = project_single_surface(prop_i, bool(is_sole[i]))
                if len(grp) == 1 and is_sym_plane[i]:
                    prop_i[0] = 0.0
                props = [prop_i, np.array([-prop_i[0], prop_i[1], prop_i[2]])] if len(grp) == 2 else [prop_i]
                if try_move(grp, props, strict_improve=False):
                    break

        for grp in visit_groups:
            if not any(v in interior_relax for v in grp):
                continue
            i = grp[0]
            if is_surf[i]:
                continue
            nbs = vol_nbs[i]
            if len(nbs) == 0:
                continue
            target = np.mean(pts[nbs], axis=0)
            prop_i = pts[i] + 0.40 * (target - pts[i])
            if len(grp) == 1 and is_sym_plane[i]:
                prop_i[0] = 0.0
            props = [prop_i, np.array([-prop_i[0], prop_i[1], prop_i[2]])] if len(grp) == 2 else [prop_i]
            try_move(grp, props, strict_improve=False)

    # 3b. Monotonic extreme-edge polish: only accept moves that strictly improve the local
    # incident edge min/max without degrading any other incident edge past global bounds.
    grp_of_v: dict[int, tuple[int, ...]] = {}
    for grp in visit_groups:
        for v in grp:
            grp_of_v[v] = grp

    def local_edge_minmax(vid: int, pos: np.ndarray) -> tuple[float, float]:
        nbs = surf_nbs[vid]
        ls = np.linalg.norm(pts[nbs] - pos[None, :], axis=1)
        return float(np.min(ls)), float(np.max(ls))

    for _ in range(24):
        elens = np.linalg.norm(pts[surf_edges_all[:, 0]] - pts[surf_edges_all[:, 1]], axis=1)
        e_mean = float(np.mean(elens))
        e_min = float(np.min(elens))
        e_max = float(np.max(elens))
        if e_max / max(e_min, 1e-12) <= 2.05:
            break
        order = np.argsort(elens)
        cand_edges = [(int(ei), True) for ei in order[:12]] + [(int(ei), False) for ei in order[-12:]]
        moved_any = False
        for ei, is_short in cand_edges:
            u, v = int(surf_edges_all[ei, 0]), int(surf_edges_all[ei, 1])
            dvec = pts[v] - pts[u]
            elen = float(np.linalg.norm(dvec))
            if elen < 1e-12:
                continue
            uhat = dvec / elen
            delta = 0.25 * (elen - e_mean)
            for vid, sgn in ((u, 1.0), (v, -1.0)):
                grp = grp_of_v[vid]
                i = grp[0]
                old_lo, old_hi = local_edge_minmax(i, pts[i])
                push = sgn * delta * uhat
                if vid != i:
                    push = np.array([-push[0], push[1], push[2]])
                g = sdf_grad_fn(pts[i : i + 1])[0]
                gn = float(np.linalg.norm(g))
                if gn > 1e-12:
                    n_hat = g / gn
                    push = push - float(np.dot(push, n_hat)) * n_hat
                for frac in (1.0, 0.5, 0.25, 0.12):
                    prop_i = pts[i] + frac * push
                    if len(grp) == 1 and is_sym_plane[i]:
                        prop_i[0] = 0.0
                    prop_i = project_single_surface(prop_i, bool(is_sole[i]))
                    if len(grp) == 1 and is_sym_plane[i]:
                        prop_i[0] = 0.0
                    new_lo, new_hi = local_edge_minmax(i, prop_i)
                    # Strictly improve target extreme without worsening the opposite extreme
                    if is_short:
                        edge_ok = (new_lo > old_lo + 1e-5) and (new_hi <= max(old_hi, e_max * 0.99))
                    else:
                        edge_ok = (new_hi < old_hi - 1e-5) and (new_lo >= min(old_lo, e_min * 1.01))
                    if not edge_ok:
                        continue
                    props = [prop_i, np.array([-prop_i[0], prop_i[1], prop_i[2]])] if len(grp) == 2 else [prop_i]
                    if try_move(grp, props, strict_improve=False):
                        moved_any = True
                        break
        if not moved_any:
            break

    # 4. Targeted worst-dihedral polish pass (strict improvement only)
    for _ in range(3):
        angles = tet_dihedral_angles_deg(pts, tets)
        worst_mask = (np.min(angles, axis=1) < 22.0) | (np.max(angles, axis=1) > 145.0)
        if not np.any(worst_mask):
            break
        bad_v = set(np.unique(tets[worst_mask]).tolist())
        for grp in visit_groups:
            if not any(v in bad_v for v in grp):
                continue
            i = grp[0]
            if is_surf[i]:
                nbs = surf_nbs[i]
                if len(nbs) == 0:
                    continue
                target = np.mean(pts[nbs], axis=0)
                disp = target - pts[i]
                g = sdf_grad_fn(pts[i : i + 1])[0]
                gn = float(np.linalg.norm(g))
                if gn > 1e-12:
                    n_hat = g / gn
                    disp = disp - float(np.dot(disp, n_hat)) * n_hat
                for step in (0.35, 0.15):
                    prop_i = pts[i] + step * disp
                    if len(grp) == 1 and is_sym_plane[i]:
                        prop_i[0] = 0.0
                    prop_i = project_single_surface(prop_i, bool(is_sole[i]))
                    if len(grp) == 1 and is_sym_plane[i]:
                        prop_i[0] = 0.0
                    props = [prop_i, np.array([-prop_i[0], prop_i[1], prop_i[2]])] if len(grp) == 2 else [prop_i]
                    if try_move(grp, props, strict_improve=True):
                        break
            else:
                nbs = vol_nbs[i]
                if len(nbs) == 0:
                    continue
                target = np.mean(pts[nbs], axis=0)
                for step in (0.5, 0.25):
                    prop_i = pts[i] + step * (target - pts[i])
                    if len(grp) == 1 and is_sym_plane[i]:
                        prop_i[0] = 0.0
                    props = [prop_i, np.array([-prop_i[0], prop_i[1], prop_i[2]])] if len(grp) == 2 else [prop_i]
                    if try_move(grp, props, strict_improve=True):
                        break

    # Final ground alignment: ensure min(y) == 0.0 exactly
    min_y = float(np.min(pts[:, 1]))
    pts[:, 1] -= min_y
    pts[pts[:, 1] < 1e-6, 1] = 0.0
    return pts
