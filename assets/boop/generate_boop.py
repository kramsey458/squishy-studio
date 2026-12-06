#!/usr/bin/env python3
"""Procedural deterministic tetrahedral mesh generator for Boop.

Usage:
  python assets/boop/generate_boop.py --target-verts 3000 --output assets/boop/boop.npz
  python assets/boop/generate_boop.py --target-verts 2200 --output assets/boop/boop_fallback.npz
  python assets/boop/generate_boop.py --all --preview-dir assets/boop/preview

Outputs:
- <output>.npz: verts (float32 Nx3), tets (int32 Mx4), surf_tris (int32 Fx3), tet_part (int8 M)
- <output>.json: part_names, vertex_sets, face_anchors, stats, convention

Runtime dependencies for mesh generation: NumPy and SciPy only (Pillow is
imported lazily only when --preview-dir is requested).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any
import numpy as np
from scipy.spatial import cKDTree

# Support invocation both as `python assets/boop/generate_boop.py` and `import assets.boop.generate_boop`
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from assets.boop.mesher import (
    TET_OUTWARD_FACES,
    bcc_isosurface_stuffing,
    extract_surface_triangles,
    orient_tets_positive,
    smooth_tet_mesh,
    tet_dihedral_angles_deg,
    tet_signed_volumes,
)
from assets.boop.sdf import (
    ADJACENT_PART_PAIRS,
    DEFAULT_PARAMS,
    PART_INDEX,
    PART_NAMES,
    BoopParams,
    boop_bounds,
    boop_sdf,
    boop_sdf_grad,
    classify_points_part,
)


def _point_to_tris_min_dist(points: np.ndarray, tri_v0: np.ndarray, tri_v1: np.ndarray, tri_v2: np.ndarray) -> float:
    """Exact minimum Euclidean distance between a set of 3D points and a set of triangles."""
    if len(points) == 0 or len(tri_v0) == 0:
        return float("inf")
    # Vectorized Eberly / Real-Time Collision Detection closest-point-on-triangle
    # Process in chunks of points to stay fast and low-memory
    ab = tri_v1 - tri_v0  # (T, 3)
    ac = tri_v2 - tri_v0  # (T, 3)
    d00 = np.einsum("ij,ij->i", ab, ab)
    d01 = np.einsum("ij,ij->i", ab, ac)
    d11 = np.einsum("ij,ij->i", ac, ac)

    best_d2 = float("inf")
    chunk = 64
    for start in range(0, len(points), chunk):
        p = points[start : start + chunk]  # (P, 3)
        ap = p[:, None, :] - tri_v0[None, :, :]  # (P, T, 3)
        d1 = np.einsum("pti,ti->pt", ap, ab)
        d2 = np.einsum("pti,ti->pt", ap, ac)

        # Region A (vertex 0)
        bp = p[:, None, :] - tri_v1[None, :, :]
        d3 = np.einsum("pti,ti->pt", bp, ab)
        d4 = np.einsum("pti,ti->pt", bp, ac)

        cp = p[:, None, :] - tri_v2[None, :, :]
        d5 = np.einsum("pti,ti->pt", cp, ab)
        d6 = np.einsum("pti,ti->pt", cp, ac)

        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4

        # Start with interior projection (clamped fallback)
        denom = np.maximum(va + vb + vc, 1e-18)
        v_in = vb / denom
        w_in = vc / denom
        q = tri_v0[None, :, :] + v_in[:, :, None] * ab[None, :, :] + w_in[:, :, None] * ac[None, :, :]

        # Override Voronoi regions
        # Edge BC
        m_bc = (va <= 0.0) & ((d4 - d3) >= 0.0) & ((d5 - d6) >= 0.0)
        w_bc = np.clip((d4 - d3) / np.maximum((d4 - d3) + (d5 - d6), 1e-18), 0.0, 1.0)
        q_bc = tri_v1[None, :, :] + w_bc[:, :, None] * (tri_v2 - tri_v1)[None, :, :]
        q = np.where(m_bc[:, :, None], q_bc, q)

        # Edge AC
        m_ac = (vb <= 0.0) & (d2 >= 0.0) & (d6 <= 0.0)
        w_ac = np.clip(d2 / np.maximum(d2 - d6, 1e-18), 0.0, 1.0)
        q_ac = tri_v0[None, :, :] + w_ac[:, :, None] * ac[None, :, :]
        q = np.where(m_ac[:, :, None], q_ac, q)

        # Edge AB
        m_ab = (vc <= 0.0) & (d1 >= 0.0) & (d3 <= 0.0)
        v_ab = np.clip(d1 / np.maximum(d1 - d3, 1e-18), 0.0, 1.0)
        q_ab = tri_v0[None, :, :] + v_ab[:, :, None] * ab[None, :, :]
        q = np.where(m_ab[:, :, None], q_ab, q)

        # Vertex C
        m_c = (d6 >= 0.0) & (d5 <= d6)
        q = np.where(m_c[:, :, None], tri_v2[None, :, :], q)

        # Vertex B
        m_b = (d3 >= 0.0) & (d4 <= d3)
        q = np.where(m_b[:, :, None], tri_v1[None, :, :], q)

        # Vertex A
        m_a = (d1 <= 0.0) & (d2 <= 0.0)
        q = np.where(m_a[:, :, None], tri_v0[None, :, :], q)

        diff = p[:, None, :] - q
        d2_mat = np.einsum("pti,pti->pt", diff, diff)
        cmin = float(np.min(d2_mat))
        if cmin < best_d2:
            best_d2 = cmin
    return float(np.sqrt(max(best_d2, 0.0)))


def compute_barycentric_in_tet(verts: np.ndarray, tet: np.ndarray, point: np.ndarray) -> np.ndarray:
    """Compute barycentric coordinates [w0, w1, w2, w3] of point in tet."""
    p0 = verts[tet[0]]
    p1 = verts[tet[1]]
    p2 = verts[tet[2]]
    p3 = verts[tet[3]]
    mat = np.column_stack([p1 - p0, p2 - p0, p3 - p0])
    w123 = np.linalg.solve(mat, point - p0)
    w0 = 1.0 - float(np.sum(w123))
    return np.array([w0, float(w123[0]), float(w123[1]), float(w123[2])], dtype=np.float64)


def locate_head_tet_anchor(
    verts: np.ndarray,
    tets: np.ndarray,
    tet_part: np.ndarray,
    target_pt: np.ndarray,
) -> dict[str, Any]:
    """Find a head tet containing target_pt (or nearest point inside a head tet) with weights in [0, 1]."""
    head_tets = np.nonzero(tet_part == PART_INDEX["head"])[0]
    centroids = np.mean(verts[tets[head_tets]], axis=1)
    dists = np.linalg.norm(centroids - target_pt[None, :], axis=1)
    order = np.argsort(dists)

    # First try exact containment among nearest 48 head tets
    for idx in order[:48]:
        ti = int(head_tets[idx])
        w = compute_barycentric_in_tet(verts, tets[ti], target_pt)
        if np.all(w >= -1e-6):
            w = np.clip(w, 0.0, 1.0)
            w = w / np.sum(w)
            pos = w @ verts[tets[ti]]
            return {
                "tet": ti,
                "bary": [float(x) for x in w],
                "rest_pos": [float(x) for x in pos],
            }

    # Fallback: closest point on the nearest head tet (clamped barycentrics, re-checked for min dist)
    best_dist = float("inf")
    best_res: dict[str, Any] | None = None
    for idx in order[:48]:
        ti = int(head_tets[idx])
        w = compute_barycentric_in_tet(verts, tets[ti], target_pt)
        w = np.clip(w, 0.0, 1.0)
        s = float(np.sum(w))
        if s <= 1e-12:
            w = np.array([0.25, 0.25, 0.25, 0.25])
        else:
            w = w / s
        pos = w @ verts[tets[ti]]
        d = float(np.linalg.norm(pos - target_pt))
        if d < best_dist:
            best_dist = d
            best_res = {
                "tet": ti,
                "bary": [float(x) for x in w],
                "rest_pos": [float(x) for x in pos],
            }
    assert best_res is not None
    return best_res


def _raycast_head_surface(
    verts: np.ndarray,
    surf_tris: np.ndarray,
    tri_part: np.ndarray,
    origin: np.ndarray,
    direction: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Intersect ray (origin + t * direction, t > 0) with head surface triangles.

    Returns (hit_point, outward_unit_normal).
    """
    d = direction / np.linalg.norm(direction)
    head_mask = tri_part == PART_INDEX["head"]
    tris = surf_tris[head_mask]
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]

    # Moller-Trumbore vectorized
    e1 = v1 - v0
    e2 = v2 - v0
    h = np.cross(d[None, :], e2)
    a = np.einsum("ij,ij->i", e1, h)
    valid = np.abs(a) > 1e-10
    f = np.where(valid, 1.0 / np.where(valid, a, 1.0), 0.0)
    s = origin[None, :] - v0
    u = f * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, e1)
    v = f * np.einsum("ij,j->i", q, d)
    t = f * np.einsum("ij,ij->i", e2, q)

    hit = valid & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1.0 + 1e-6) & (t > 1e-6)
    if not np.any(hit):
        raise RuntimeError("Face anchor ray missed head surface")
    hit_idx = np.nonzero(hit)[0]
    best = hit_idx[int(np.argmax(t[hit_idx]))]  # outermost surface along ray
    pt = origin + float(t[best]) * d
    n = np.cross(e1[best], e2[best])
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    return pt, n


def build_face_anchors(
    verts: np.ndarray,
    tets: np.ndarray,
    surf_tris: np.ndarray,
    tri_part: np.ndarray,
    tet_part: np.ndarray,
    params: BoopParams = DEFAULT_PARAMS,
) -> dict[str, Any]:
    """Construct head_centre, eye_l, eye_r, mouth and local-frame tangent anchors on head tets."""
    hc = np.asarray(params.head_center, dtype=np.float64)
    # Center slightly aligned to actual mesh head centroid
    head_tets = tets[tet_part == PART_INDEX["head"]]
    head_v = verts[np.unique(head_tets)]
    hc_actual = np.array([0.0, float(np.mean(head_v[:, 1])), float(np.mean(head_v[:, 2]))], dtype=np.float64)

    anchors: dict[str, Any] = {}
    anchors["head_centre"] = locate_head_tet_anchor(verts, tets, tet_part, hc_actual)

    # Feature ray directions from head_centre toward Boop's front (+Z) face:
    # Character's left eye is +X, character's right eye is -X.
    feature_specs = {
        "eye_l": np.array([0.36, 0.14, 0.92], dtype=np.float64),
        "eye_r": np.array([-0.36, 0.14, 0.92], dtype=np.float64),
        "mouth": np.array([0.00, -0.24, 0.97], dtype=np.float64),
    }

    delta = 0.012  # 12 mm local frame basis offset for stable deformation tracking
    inward_eps = 0.0005  # 0.5 mm inside surface so anchor sits cleanly inside head tet

    for name, ray_dir in feature_specs.items():
        pt, n_out = _raycast_head_surface(verts, surf_tris, tri_part, hc_actual, ray_dir)
        # Local orthonormal tangent basis on the face:
        # right points toward +X (viewer's right when facing Boop), up points toward +Y,
        # so cross(right, up) points outward along +Z!
        world_up = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        u_tan = world_up - float(np.dot(world_up, n_out)) * n_out
        u_tan /= np.linalg.norm(u_tan)
        r_tan = np.cross(u_tan, n_out)
        r_tan /= np.linalg.norm(r_tan)

        # Base anchor slightly recessed inside head tet
        p_base = pt - inward_eps * n_out
        # Offset tangent points and re-raycast onto head surface so they stay strictly on/inside head
        p_r_raw, n_r = _raycast_head_surface(verts, surf_tris, tri_part, hc_actual, (pt + delta * r_tan) - hc_actual)
        p_u_raw, n_u = _raycast_head_surface(verts, surf_tris, tri_part, hc_actual, (pt + delta * u_tan) - hc_actual)

        anchors[name] = locate_head_tet_anchor(verts, tets, tet_part, p_base)
        anchors[f"{name}_right"] = locate_head_tet_anchor(verts, tets, tet_part, p_r_raw - inward_eps * n_r)
        anchors[f"{name}_up"] = locate_head_tet_anchor(verts, tets, tet_part, p_u_raw - inward_eps * n_u)

    return anchors


def map_surface_tris_to_parts(tets: np.ndarray, surf_tris: np.ndarray, tet_part: np.ndarray) -> np.ndarray:
    """Return the part index of the unique tet owning each surface triangle."""
    all_faces = tets[:, TET_OUTWARD_FACES].reshape(-1, 3)
    sorted_all = np.sort(all_faces, axis=1)
    tet_of_face = np.repeat(np.arange(len(tets), dtype=np.int32), 4)

    face_to_part: dict[tuple[int, int, int], int] = {}
    for fi in range(len(sorted_all)):
        key = (int(sorted_all[fi, 0]), int(sorted_all[fi, 1]), int(sorted_all[fi, 2]))
        face_to_part[key] = int(tet_part[tet_of_face[fi]])

    sorted_surf = np.sort(surf_tris, axis=1)
    tri_part = np.empty(len(surf_tris), dtype=np.int8)
    for si in range(len(sorted_surf)):
        key = (int(sorted_surf[si, 0]), int(sorted_surf[si, 1]), int(sorted_surf[si, 2]))
        tri_part[si] = face_to_part[key]
    return tri_part


def build_vertex_sets(verts: np.ndarray, tets: np.ndarray, tet_part: np.ndarray) -> dict[str, list[int]]:
    """Build named vertex-index sets for the pose rig."""
    def part_verts(name: str) -> np.ndarray:
        idx = PART_INDEX[name]
        return np.unique(tets[tet_part == idx].ravel())

    v_head = part_verts("head")
    v_torso = part_verts("torso")
    v_pelvis = part_verts("pelvis")
    v_core = np.unique(np.concatenate([v_pelvis, v_torso]))

    # Chest: upper half of torso (excluding neck above shoulders)
    torso_y = verts[v_torso, 1]
    y_chest_lo = float(np.percentile(torso_y, 35.0))
    y_chest_hi = float(np.percentile(torso_y, 85.0))
    v_chest = v_torso[(torso_y >= y_chest_lo) & (torso_y <= y_chest_hi)]
    if len(v_chest) == 0:
        v_chest = v_torso

    # Hands: distal 35% of each arm by |x|
    v_arm_l = part_verts("arm_l")
    v_arm_r = part_verts("arm_r")
    hand_x_thresh = float(np.percentile(np.abs(verts[v_arm_l, 0]), 65.0))
    v_hand_l = v_arm_l[verts[v_arm_l, 0] >= hand_x_thresh]
    v_hand_r = v_arm_r[verts[v_arm_r, 0] <= -hand_x_thresh]

    # Feet: bottom 0.032 m of each leg (includes flat sole and ankle base)
    v_leg_l = part_verts("leg_l")
    v_leg_r = part_verts("leg_r")
    v_foot_l = v_leg_l[verts[v_leg_l, 1] <= 0.032]
    v_foot_r = v_leg_r[verts[v_leg_r, 1] <= 0.032]

    return {
        "core": [int(i) for i in sorted(v_core.tolist())],
        "pelvis": [int(i) for i in sorted(v_pelvis.tolist())],
        "chest": [int(i) for i in sorted(v_chest.tolist())],
        "head": [int(i) for i in sorted(v_head.tolist())],
        "hand_l": [int(i) for i in sorted(v_hand_l.tolist())],
        "hand_r": [int(i) for i in sorted(v_hand_r.tolist())],
        "foot_l": [int(i) for i in sorted(v_foot_l.tolist())],
        "foot_r": [int(i) for i in sorted(v_foot_r.tolist())],
    }


def compute_limb_thicknesses(
    verts: np.ndarray,
    surf_tris: np.ndarray,
    tets: np.ndarray,
    tet_part: np.ndarray,
    params: BoopParams = DEFAULT_PARAMS,
) -> dict[str, Any]:
    """Measure cross-sectional thickness of every limb and neck on the actual mesh surface."""
    surf_v_set = set(np.unique(surf_tris).tolist())
    surf_pts = verts[np.unique(surf_tris)]

    # Medial segments for arms, legs, neck
    sx, sy, sz = params.arm_shoulder
    hx, hy, hz = params.arm_hand
    lx0, ly0, lz0 = params.leg_hip
    lx1, ly1, lz1 = params.leg_ankle

    segments = {
        "arm_l": (np.array([sx, sy, sz]), np.array([hx, hy, hz]), PART_INDEX["arm_l"]),
        "arm_r": (np.array([-sx, sy, sz]), np.array([-hx, hy, hz]), PART_INDEX["arm_r"]),
        "leg_l": (np.array([lx0, ly0, lz0]), np.array([lx1, ly1, lz1]), PART_INDEX["leg_l"]),
        "leg_r": (np.array([-lx0, ly0, lz0]), np.array([-lx1, ly1, lz1]), PART_INDEX["leg_r"]),
        "neck": (np.array(params.neck_a), np.array(params.neck_b), PART_INDEX["torso"]),
    }

    tree = cKDTree(surf_pts)
    results: dict[str, Any] = {}
    min_all_m = float("inf")

    for name, (a, b, pid) in segments.items():
        # Sample 7 interior points along axis (t in [0.15, 0.85])
        ts = np.linspace(0.15, 0.85, 7)
        axis_pts = a[None, :] + ts[:, None] * (b - a)[None, :]
        # Exact shortest distance from axis to nearest surface vertex is the local radius
        radii, _ = tree.query(axis_pts, k=1)
        min_diam = float(2.0 * np.min(radii))
        min_all_m = min(min_all_m, min_diam)

        # Count interior vertices belonging to this part's tets
        part_v = set(np.unique(tets[tet_part == pid]).tolist())
        interior_v = part_v - surf_v_set
        results[name] = {
            "min_diameter_m": min_diam,
            "interior_vertex_count": len(interior_v),
        }

    return {"per_limb": results, "min_limb_thickness_m": min_all_m}


def compute_rest_gaps(
    verts: np.ndarray,
    surf_tris: np.ndarray,
    tri_part: np.ndarray,
) -> dict[str, Any]:
    """Compute exact surface-to-surface rest gaps between every pair of non-adjacent body parts."""
    part_tris: dict[int, np.ndarray] = {}
    part_surf_verts: dict[int, np.ndarray] = {}
    for pid in range(len(PART_NAMES)):
        t = surf_tris[tri_part == pid]
        part_tris[pid] = t
        part_surf_verts[pid] = verts[np.unique(t)] if len(t) > 0 else np.empty((0, 3))

    pair_gaps: dict[str, float] = {}
    min_gap = float("inf")
    min_pair = ""

    for i in range(len(PART_NAMES)):
        for j in range(i + 1, len(PART_NAMES)):
            if (i, j) in ADJACENT_PART_PAIRS:
                continue
            ti = part_tris[i]
            tj = part_tris[j]
            if len(ti) == 0 or len(tj) == 0:
                continue
            d_ij = _point_to_tris_min_dist(part_surf_verts[i], verts[tj[:, 0]], verts[tj[:, 1]], verts[tj[:, 2]])
            d_ji = _point_to_tris_min_dist(part_surf_verts[j], verts[ti[:, 0]], verts[ti[:, 1]], verts[ti[:, 2]])
            gap = min(d_ij, d_ji)
            label = f"{PART_NAMES[i]}__{PART_NAMES[j]}"
            pair_gaps[label] = gap
            if gap < min_gap:
                min_gap = gap
                min_pair = label

    return {
        "min_non_adjacent_gap_m": min_gap,
        "closest_non_adjacent_pair": min_pair,
        "pair_gaps_m": pair_gaps,
    }


def compute_stats(
    verts: np.ndarray,
    tets: np.ndarray,
    surf_tris: np.ndarray,
    tet_part: np.ndarray,
    tri_part: np.ndarray,
    params: BoopParams = DEFAULT_PARAMS,
) -> dict[str, Any]:
    """Compute comprehensive rest statistics and quality metrics."""
    vols = tet_signed_volumes(verts, tets)
    total_vol = float(np.sum(vols))
    min_tet_vol = float(np.min(vols))
    dihedrals = tet_dihedral_angles_deg(verts, tets)

    # Surface edges (unique undirected)
    e01 = surf_tris[:, [0, 1]]
    e12 = surf_tris[:, [1, 2]]
    e20 = surf_tris[:, [2, 0]]
    all_e = np.vstack([e01, e12, e20])
    all_e = np.sort(all_e, axis=1)
    uniq_e = np.unique(all_e, axis=0)
    surf_edge_lens = np.linalg.norm(verts[uniq_e[:, 0]] - verts[uniq_e[:, 1]], axis=1)
    edge_mean = float(np.mean(surf_edge_lens))
    edge_min = float(np.min(surf_edge_lens))
    edge_max = float(np.max(surf_edge_lens))

    # Largest surface triangle AABB extent (broad-phase cell sizing, Fact 10)
    tri_pts = verts[surf_tris]  # (F, 3, 3)
    tri_extents = np.max(tri_pts, axis=1) - np.min(tri_pts, axis=1)
    max_tri_aabb_extent = float(np.max(tri_extents))

    # Symmetry error on surface vertices under x -> -x
    surf_v = verts[np.unique(surf_tris)]
    surf_mir = surf_v.copy()
    surf_mir[:, 0] = -surf_mir[:, 0]
    tree = cKDTree(surf_v)
    sym_d, _ = tree.query(surf_mir, k=1)

    # Sole flatness check
    sole_v = surf_v[surf_v[:, 1] <= 0.002]
    sole_l = sole_v[sole_v[:, 0] > 0.0]
    sole_r = sole_v[sole_v[:, 0] < 0.0]

    gaps = compute_rest_gaps(verts, surf_tris, tri_part)
    limbs = compute_limb_thicknesses(verts, surf_tris, tets, tet_part, params)

    bmin = np.min(verts, axis=0)
    bmax = np.max(verts, axis=0)

    return {
        "height_m": float(bmax[1] - bmin[1]),
        "bbox_min_m": [float(x) for x in bmin],
        "bbox_max_m": [float(x) for x in bmax],
        "volume_m3": total_vol,
        "mass_kg": total_vol * 1000.0,
        "num_verts": int(len(verts)),
        "num_tets": int(len(tets)),
        "num_surf_tris": int(len(surf_tris)),
        "min_tet_signed_volume_m3": min_tet_vol,
        "surf_edge_mean_m": edge_mean,
        "surf_edge_min_m": edge_min,
        "surf_edge_max_m": edge_max,
        "surf_edge_ratio": edge_max / max(edge_min, 1e-12),
        "dihedral_min_deg": float(np.min(dihedrals)),
        "dihedral_max_deg": float(np.max(dihedrals)),
        "max_surf_tri_extent_m": max_tri_aabb_extent,
        "min_non_adjacent_gap_m": gaps["min_non_adjacent_gap_m"],
        "closest_non_adjacent_pair": gaps["closest_non_adjacent_pair"],
        "non_adjacent_gaps_m": gaps["pair_gaps_m"],
        "min_limb_thickness_m": limbs["min_limb_thickness_m"],
        "min_limb_thickness_edges": limbs["min_limb_thickness_m"] / max(edge_mean, 1e-12),
        "limb_thickness": limbs["per_limb"],
        "symmetry_max_error_m": float(np.max(sym_d)),
        "symmetry_rms_error_m": float(np.sqrt(np.mean(sym_d * sym_d))),
        "sole_vertex_count_l": int(len(sole_l)),
        "sole_vertex_count_r": int(len(sole_r)),
    }


def calibrate_spacing(target_verts: int, params: BoopParams = DEFAULT_PARAMS) -> float:
    """Deterministically find BCC spacing s that hits target_verts cleanly."""
    bmin, bmax = boop_bounds(params)
    sdf_fn = lambda p: boop_sdf(p, params)

    # Analytic initial guess based on Boop's volume (~5.6e-3 m^3) and BCC density (~2/s^3)
    s_guess = (0.0138 / max(target_verts, 200)) ** (1.0 / 3.0)

    # Bracket and binary search (fast: ~5-6 raw stuffing evaluations without smoothing)
    cache: dict[float, int] = {}

    def eval_n(s: float) -> int:
        s_r = round(s, 7)
        if s_r not in cache:
            v, _ = bcc_isosurface_stuffing(sdf_fn, bmin, bmax, s_r)
            cache[s_r] = len(v)
        return cache[s_r]

    n0 = eval_n(s_guess)
    # Use cubic scaling N ~ C / s^3 to jump straight near target
    s_est = s_guess * (n0 / float(target_verts)) ** (1.0 / 3.0)
    n1 = eval_n(s_est)

    # Establish tight bracket [s_lo, s_hi] where eval_n(s_lo) >= target >= eval_n(s_hi)
    s_lo = s_est
    s_hi = s_est
    if n1 > target_verts:
        while eval_n(s_hi) > target_verts:
            s_hi *= 1.04
    else:
        while eval_n(s_lo) < target_verts:
            s_lo *= 0.96

    best_s = s_est
    best_err = abs(n1 - target_verts)
    for _ in range(10):
        s_mid = 0.5 * (s_lo + s_hi)
        n_mid = eval_n(s_mid)
        err = abs(n_mid - target_verts)
        if err < best_err:
            best_err = err
            best_s = s_mid
        if err <= max(10, int(0.005 * target_verts)):
            break
        if n_mid > target_verts:
            s_lo = s_mid
        else:
            s_hi = s_mid

    return round(best_s, 7)


def generate_boop(
    target_verts: int,
    output_path: str | Path,
    params: BoopParams = DEFAULT_PARAMS,
    spacing: float | None = None,
    preview_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate Boop's tetrahedral mesh (.npz) and metadata (.json) deterministically."""
    out_npz = Path(output_path)
    if out_npz.suffix != ".npz":
        out_npz = out_npz.with_suffix(".npz")
    out_json = out_npz.with_suffix(".json")
    out_npz.parent.mkdir(parents=True, exist_ok=True)

    bmin, bmax = boop_bounds(params)
    sdf_fn = lambda p: boop_sdf(p, params)
    sdf_grad_fn = lambda p: boop_sdf_grad(p, params)

    s = calibrate_spacing(target_verts, params) if spacing is None else float(spacing)
    verts64, tets = bcc_isosurface_stuffing(sdf_fn, bmin, bmax, s)
    verts64 = smooth_tet_mesh(verts64, tets, sdf_fn, sdf_grad_fn, n_passes=8)
    tets = orient_tets_positive(verts64, tets)

    # Center cleanly on x = 0, z = 0 (feet strictly on y = 0)
    verts64[:, 0] -= 0.5 * (float(np.min(verts64[:, 0])) + float(np.max(verts64[:, 0])))
    verts64[:, 1] -= float(np.min(verts64[:, 1]))
    verts64[verts64[:, 1] < 1e-6, 1] = 0.0
    # Slight z centering using bounding-box midpoint (keep head/torso aligned)
    z_shift = 0.5 * (float(np.min(verts64[:, 2])) + float(np.max(verts64[:, 2])))
    verts64[:, 2] -= z_shift

    # Convert to float32 for final saved mesh and re-verify positive orientation on float32 verts
    verts32 = np.ascontiguousarray(verts64, dtype=np.float32)
    tets = orient_tets_positive(verts32.astype(np.float64), tets)
    surf_tris = extract_surface_triangles(tets)

    # Classify tets into body parts (account for z_shift when querying SDF params)
    tet_centroids = np.mean(verts32.astype(np.float64)[tets], axis=1)
    tet_centroids_sdf = tet_centroids.copy()
    tet_centroids_sdf[:, 2] += z_shift
    tet_part = classify_points_part(tet_centroids_sdf, params)

    # Re-evaluate surface triangle parts, vertex sets, face anchors, and rest stats on exact saved float32 verts
    verts_eval = verts32.astype(np.float64)
    tri_part = map_surface_tris_to_parts(tets, surf_tris, tet_part)
    vertex_sets = build_vertex_sets(verts_eval, tets, tet_part)
    face_anchors = build_face_anchors(verts_eval, tets, surf_tris, tri_part, tet_part, params)
    stats = compute_stats(verts_eval, tets, surf_tris, tet_part, tri_part, params)

    metadata: dict[str, Any] = {
        "schema_version": 1,
        "character": "Boop",
        "target_verts": int(target_verts),
        "bcc_spacing_m": float(s),
        "mesher": {
            "name": "Internal BCC Isosurface Stuffing (Labelle-Shewchuk 2007 algorithm)",
            "licence": "Apache-2.0 (original implementation, NumPy/SciPy only)",
        },
        "convention": {
            "units": "metres",
            "up_axis": "+Y",
            "facing_axis": "+Z",
            "left_axis": "+X",
            "right_axis": "-X",
            "floor_plane": "y = 0",
            "tet_orientation": "dot(cross(b - a, c - a), d - a) > 0",
            "surf_winding": "outward (CCW from outside)",
        },
        "part_names": list(PART_NAMES),
        "adjacent_part_pairs": [[PART_NAMES[a], PART_NAMES[b]] for a, b in sorted(ADJACENT_PART_PAIRS)],
        "vertex_sets": vertex_sets,
        "face_anchors": face_anchors,
        "stats": stats,
    }

    np.savez(
        out_npz,
        verts=verts32,
        tets=tets.astype(np.int32),
        surf_tris=surf_tris.astype(np.int32),
        tet_part=tet_part.astype(np.int8),
    )
    out_json.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8", newline="\n")

    if preview_dir is not None:
        from assets.boop.preview import render_boop_previews

        render_boop_previews(
            verts=verts_eval,
            surf_tris=surf_tris,
            tri_part=tri_part,
            part_names=list(PART_NAMES),
            face_anchors=face_anchors,
            out_dir=preview_dir,
        )

    return metadata


def _print_summary(label: str, meta: dict[str, Any]) -> None:
    st = meta["stats"]
    print(f"=== {label} ===")
    print(f"  verts={st['num_verts']}, tets={st['num_tets']}, surf_tris={st['num_surf_tris']}, spacing={meta['bcc_spacing_m']*1000:.2f} mm")
    print(f"  height={st['height_m']*1000:.1f} mm, volume={st['volume_m3']*1e3:.3f} L, mass={st['mass_kg']:.3f} kg")
    print(f"  min_tet_vol={st['min_tet_signed_volume_m3']:.3e} m^3")
    print(f"  dihedrals=[{st['dihedral_min_deg']:.2f} deg, {st['dihedral_max_deg']:.2f} deg]")
    print(
        f"  surf_edges: min={st['surf_edge_min_m']*1000:.2f} mm, mean={st['surf_edge_mean_m']*1000:.2f} mm, "
        f"max={st['surf_edge_max_m']*1000:.2f} mm, ratio={st['surf_edge_ratio']:.3f}"
    )
    print(f"  max_surf_tri_extent={st['max_surf_tri_extent_m']*1000:.2f} mm")
    print(
        f"  min_non_adjacent_gap={st['min_non_adjacent_gap_m']*1000:.2f} mm "
        f"({st['closest_non_adjacent_pair']})"
    )
    print(
        f"  min_limb_thickness={st['min_limb_thickness_m']*1000:.2f} mm "
        f"({st['min_limb_thickness_edges']:.2f}x mean edge)"
    )
    print(
        f"  symmetry: max={st['symmetry_max_error_m']*1000:.4f} mm, "
        f"rms={st['symmetry_rms_error_m']*1000:.4f} mm"
    )
    print(f"  sole verts: L={st['sole_vertex_count_l']}, R={st['sole_vertex_count_r']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate Boop tetrahedral mesh and metadata.")
    ap.add_argument("--target-verts", type=int, default=3000, help="Target vertex count (default: 3000)")
    ap.add_argument("--output", "-o", type=Path, default=None, help="Output .npz path")
    ap.add_argument("--spacing", type=float, default=None, help="Optional fixed BCC spacing in metres")
    ap.add_argument("--preview-dir", type=Path, default=None, help="Optional directory to render preview PNGs")
    ap.add_argument(
        "--all",
        action="store_true",
        help="Generate both boop.npz (3000 verts) and boop_fallback.npz (2200 verts)",
    )
    args = ap.parse_args(argv)

    base_dir = Path(__file__).resolve().parent
    if args.all:
        m_main = generate_boop(
            target_verts=3000,
            output_path=base_dir / "boop.npz",
            preview_dir=args.preview_dir or (base_dir / "preview"),
        )
        _print_summary("boop (main)", m_main)
        m_fb = generate_boop(
            target_verts=2200,
            output_path=base_dir / "boop_fallback.npz",
            preview_dir=None,
        )
        _print_summary("boop_fallback", m_fb)
    else:
        out = args.output if args.output is not None else (base_dir / "boop.npz")
        meta = generate_boop(
            target_verts=args.target_verts,
            output_path=out,
            spacing=args.spacing,
            preview_dir=args.preview_dir,
        )
        _print_summary(str(out.name), meta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
