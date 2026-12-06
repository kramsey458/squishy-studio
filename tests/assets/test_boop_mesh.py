"""Quality-gate and reproducibility tests for Boop's tetrahedral meshes.

Pure CPU, NumPy + stdlib + pytest only. Enforces every M0 mesh quality gate on
both assets/boop/boop.npz (main, ~3,000 verts) and assets/boop/boop_fallback.npz
(fallback, ~2,200 verts), plus bit-for-bit generator reproducibility.
"""
from __future__ import annotations

from collections import defaultdict, deque
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
BOOP_DIR = REPO_ROOT / "assets" / "boop"
GENERATOR = BOOP_DIR / "generate_boop.py"

MESH_SPECS = [
    pytest.param("boop", 3000, 2700, 3300, id="main"),
    pytest.param("boop_fallback", 2200, 2000, 2400, id="fallback"),
]

REQUIRED_PARTS = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")
REQUIRED_VERTEX_SETS = ("core", "pelvis", "chest", "head", "hand_l", "hand_r", "foot_l", "foot_r")
REQUIRED_FACE_ANCHORS = (
    "head_centre",
    "eye_l",
    "eye_l_right",
    "eye_l_up",
    "eye_r",
    "eye_r_right",
    "eye_r_up",
    "mouth",
    "mouth_right",
    "mouth_up",
)

# Local outward face triples for positively oriented tet (0, 1, 2, 3)
TET_OUTWARD_FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int32)


def _load_mesh(stem: str) -> tuple[dict[str, np.ndarray], dict]:
    npz_path = BOOP_DIR / f"{stem}.npz"
    json_path = BOOP_DIR / f"{stem}.json"
    assert npz_path.is_file(), f"Missing mesh file: {npz_path}"
    assert json_path.is_file(), f"Missing metadata file: {json_path}"
    with np.load(npz_path) as data:
        arrays = {k: data[k] for k in data.files}
    meta = json.loads(json_path.read_text(encoding="utf-8"))
    return arrays, meta


def _tet_signed_volumes(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    v0 = verts[tets[:, 0]]
    v1 = verts[tets[:, 1]]
    v2 = verts[tets[:, 2]]
    v3 = verts[tets[:, 3]]
    return np.einsum("ij,ij->i", np.cross(v1 - v0, v2 - v0), v3 - v0) / 6.0


def _tet_dihedrals_deg(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    v = verts[tets]
    n0 = np.cross(v[:, 2] - v[:, 1], v[:, 3] - v[:, 1])
    n1 = np.cross(v[:, 3] - v[:, 0], v[:, 2] - v[:, 0])
    n2 = np.cross(v[:, 1] - v[:, 0], v[:, 3] - v[:, 0])
    n3 = np.cross(v[:, 2] - v[:, 0], v[:, 1] - v[:, 0])
    normals = np.stack([n0, n1, n2, n3], axis=1)
    norms = np.linalg.norm(normals, axis=2, keepdims=True)
    normals = normals / np.maximum(norms, 1e-18)
    pairs = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
    angles = np.empty((len(tets), 6), dtype=np.float64)
    for k, (i, j) in enumerate(pairs):
        c = np.clip(-np.einsum("ij,ij->i", normals[:, i], normals[:, j]), -1.0, 1.0)
        angles[:, k] = np.degrees(np.arccos(c))
    return angles


def _point_to_tris_min_dist(points: np.ndarray, v0: np.ndarray, v1: np.ndarray, v2: np.ndarray) -> float:
    """Pure-NumPy exact minimum point-to-triangle distance."""
    ab = v1 - v0
    ac = v2 - v0
    best_d2 = float("inf")
    for start in range(0, len(points), 64):
        p = points[start : start + 64]
        ap = p[:, None, :] - v0[None, :, :]
        d1 = np.einsum("pti,ti->pt", ap, ab)
        d2 = np.einsum("pti,ti->pt", ap, ac)

        bp = p[:, None, :] - v1[None, :, :]
        d3 = np.einsum("pti,ti->pt", bp, ab)
        d4 = np.einsum("pti,ti->pt", bp, ac)

        cp = p[:, None, :] - v2[None, :, :]
        d5 = np.einsum("pti,ti->pt", cp, ab)
        d6 = np.einsum("pti,ti->pt", cp, ac)

        vc = d1 * d4 - d3 * d2
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4

        denom = np.maximum(va + vb + vc, 1e-18)
        q = v0[None, :, :] + (vb / denom)[:, :, None] * ab[None, :, :] + (vc / denom)[:, :, None] * ac[None, :, :]

        m_bc = (va <= 0.0) & ((d4 - d3) >= 0.0) & ((d5 - d6) >= 0.0)
        w_bc = np.clip((d4 - d3) / np.maximum((d4 - d3) + (d5 - d6), 1e-18), 0.0, 1.0)
        q = np.where(m_bc[:, :, None], v1[None, :, :] + w_bc[:, :, None] * (v2 - v1)[None, :, :], q)

        m_ac = (vb <= 0.0) & (d2 >= 0.0) & (d6 <= 0.0)
        w_ac = np.clip(d2 / np.maximum(d2 - d6, 1e-18), 0.0, 1.0)
        q = np.where(m_ac[:, :, None], v0[None, :, :] + w_ac[:, :, None] * ac[None, :, :], q)

        m_ab = (vc <= 0.0) & (d1 >= 0.0) & (d3 <= 0.0)
        v_ab = np.clip(d1 / np.maximum(d1 - d3, 1e-18), 0.0, 1.0)
        q = np.where(m_ab[:, :, None], v0[None, :, :] + v_ab[:, :, None] * ab[None, :, :], q)

        q = np.where(((d6 >= 0.0) & (d5 <= d6))[:, :, None], v2[None, :, :], q)
        q = np.where(((d3 >= 0.0) & (d4 <= d3))[:, :, None], v1[None, :, :], q)
        q = np.where(((d1 <= 0.0) & (d2 <= 0.0))[:, :, None], v0[None, :, :], q)

        diff = p[:, None, :] - q
        d2_min = float(np.min(np.einsum("pti,pti->pt", diff, diff)))
        if d2_min < best_d2:
            best_d2 = d2_min
    return float(np.sqrt(max(best_d2, 0.0)))


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_arrays_schema_and_counts(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, meta = _load_mesh(stem)
    for key in ("verts", "tets", "surf_tris", "tet_part"):
        assert key in arrays, f"Missing array {key} in {stem}.npz"

    verts = arrays["verts"]
    tets = arrays["tets"]
    surf_tris = arrays["surf_tris"]
    tet_part = arrays["tet_part"]

    assert verts.dtype == np.float32 and verts.ndim == 2 and verts.shape[1] == 3
    assert tets.dtype == np.int32 and tets.ndim == 2 and tets.shape[1] == 4
    assert surf_tris.dtype == np.int32 and surf_tris.ndim == 2 and surf_tris.shape[1] == 3
    assert tet_part.dtype == np.int8 and tet_part.shape == (len(tets),)

    assert np.all(np.isfinite(verts))
    assert v_min <= len(verts) <= v_max, f"{stem} vertex count {len(verts)} outside [{v_min}, {v_max}]"
    assert len(tets) >= 3 * len(verts)

    # Every vertex referenced by at least one tet
    assert int(np.min(tets)) == 0
    assert int(np.max(tets)) == len(verts) - 1
    assert len(np.unique(tets.ravel())) == len(verts), "Unreferenced vertex detected"

    # Valid part labels
    part_names = meta["part_names"]
    assert int(np.min(tet_part)) >= 0 and int(np.max(tet_part)) < len(part_names)


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_no_inverted_tets_and_clean_dihedrals(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, _ = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    tets = arrays["tets"]

    vols = _tet_signed_volumes(verts, tets)
    assert float(np.min(vols)) > 1e-9, f"Inverted or degenerate tet: min_vol={np.min(vols)}"
    total_vol = float(np.sum(vols))
    assert 0.003 < total_vol < 0.010, f"Unexpected volume {total_vol} m^3"

    dihedrals = _tet_dihedrals_deg(verts, tets)
    min_d = float(np.min(dihedrals))
    max_d = float(np.max(dihedrals))
    assert min_d >= 10.0, f"Minimum dihedral {min_d:.2f} deg < 10 deg"
    assert max_d <= 165.0, f"Maximum dihedral {max_d:.2f} deg > 165 deg"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_manifold_closed_single_component_and_outward_normals(
    stem: str, target_verts: int, v_min: int, v_max: int
) -> None:
    arrays, _ = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    tets = arrays["tets"]
    surf = arrays["surf_tris"]

    # 1. Verify surf_tris matches exact boundary faces of tets & outward orientation
    face_owners: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
    for ti in range(len(tets)):
        tet = tets[ti]
        for local_f in range(4):
            f_idx = TET_OUTWARD_FACES[local_f]
            tri = (int(tet[f_idx[0]]), int(tet[f_idx[1]]), int(tet[f_idx[2]]))
            key = tuple(sorted(tri))
            opp = int(tet[3 - local_f])  # opposite vertex in TET_OUTWARD_FACES ordering
            face_owners[key].append((ti, opp))

    # Map opposite vertex accurately for each face
    tet_face_opp = [3, 2, 1, 0]
    boundary_from_tets: dict[tuple[int, int, int], tuple[int, int]] = {}
    tet_adj: list[list[int]] = [[] for _ in range(len(tets))]
    face_tets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for ti in range(len(tets)):
        tet = tets[ti]
        for lf in range(4):
            f_idx = TET_OUTWARD_FACES[lf]
            tri = (int(tet[f_idx[0]]), int(tet[f_idx[1]]), int(tet[f_idx[2]]))
            key = tuple(sorted(tri))
            face_tets[key].append(ti)
            boundary_from_tets[key] = (ti, int(tet[tet_face_opp[lf]]))

    true_boundary_keys = {k for k, lst in face_tets.items() if len(lst) == 1}
    for lst in face_tets.values():
        assert len(lst) in (1, 2), f"Non-manifold interior tet face shared by {len(lst)} tets"
        if len(lst) == 2:
            tet_adj[lst[0]].append(lst[1])
            tet_adj[lst[1]].append(lst[0])

    surf_keys = {tuple(sorted((int(f[0]), int(f[1]), int(f[2])))) for f in surf}
    assert surf_keys == true_boundary_keys, "surf_tris does not match exact tet boundary"

    # Outward winding check: normal points away from owning tet's 4th vertex
    for f in surf:
        a, b, c = int(f[0]), int(f[1]), int(f[2])
        _, opp = boundary_from_tets[tuple(sorted((a, b, c)))]
        n = np.cross(verts[b] - verts[a], verts[c] - verts[a])
        assert float(np.dot(n, verts[opp] - verts[a])) < 0.0, "Inward-wound surface triangle detected"

    # Divergence theorem surface volume matches positive tet volume
    surf_vol = float(
        np.sum(np.einsum("ij,ij->i", verts[surf[:, 0]], np.cross(verts[surf[:, 1]], verts[surf[:, 2]]))) / 6.0
    )
    tet_vol = float(np.sum(_tet_signed_volumes(verts, tets)))
    assert abs(surf_vol - tet_vol) < 1e-6

    # 2. Single face-connected component of tets
    seen_t = np.zeros(len(tets), dtype=bool)
    q = deque([0])
    seen_t[0] = True
    while q:
        u = q.popleft()
        for nb in tet_adj[u]:
            if not seen_t[nb]:
                seen_t[nb] = True
                q.append(nb)
    assert bool(np.all(seen_t)), "Tet mesh has multiple disconnected components"

    # 3. Closed oriented 2-manifold boundary: every directed half-edge appears once with opposite twin
    directed_edges: dict[tuple[int, int], int] = defaultdict(int)
    undirected_edges: dict[tuple[int, int], int] = defaultdict(int)
    v_tris: dict[int, list[tuple[int, int, int]]] = defaultdict(list)
    surf_tri_adj: dict[tuple[int, int], list[int]] = defaultdict(list)

    for fi, f in enumerate(surf):
        a, b, c = int(f[0]), int(f[1]), int(f[2])
        for u, v in ((a, b), (b, c), (c, a)):
            directed_edges[(u, v)] += 1
            ek = (u, v) if u < v else (v, u)
            undirected_edges[ek] += 1
            surf_tri_adj[ek].append(fi)
        v_tris[a].append((a, b, c))
        v_tris[b].append((a, b, c))
        v_tris[c].append((a, b, c))

    assert all(cnt == 2 for cnt in undirected_edges.values()), "Boundary edge not shared by exactly 2 faces"
    assert all(cnt == 1 for cnt in directed_edges.values()), "Inconsistent boundary edge orientation"
    for (u, v) in directed_edges:
        assert (v, u) in directed_edges, "Unmatched directed half-edge"

    # 4. No non-manifold surface vertex (each vertex link is a single cycle)
    for v, tris in v_tris.items():
        link: dict[int, list[int]] = defaultdict(list)
        for a, b, c in tris:
            if a == v:
                u, w = b, c
            elif b == v:
                u, w = a, c
            else:
                u, w = a, b
            link[u].append(w)
            link[w].append(u)
        assert all(len(nbs) == 2 for nbs in link.values()), f"Non-manifold vertex {v}"
        start = next(iter(link))
        visited = {start}
        dq = deque([start])
        while dq:
            cur = dq.popleft()
            for nb in link[cur]:
                if nb not in visited:
                    visited.add(nb)
                    dq.append(nb)
        assert len(visited) == len(link), f"Pinch non-manifold vertex {v}"

    # 5. Single connected component of surface triangles
    seen_f = np.zeros(len(surf), dtype=bool)
    fq = deque([0])
    seen_f[0] = True
    while fq:
        cur = fq.popleft()
        a, b, c = int(surf[cur, 0]), int(surf[cur, 1]), int(surf[cur, 2])
        for u, v in ((a, b), (b, c), (c, a)):
            ek = (u, v) if u < v else (v, u)
            for nb in surf_tri_adj[ek]:
                if not seen_f[nb]:
                    seen_f[nb] = True
                    fq.append(nb)
    assert bool(np.all(seen_f)), "Boundary surface has multiple disconnected components"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_uniform_surface_edges(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, _ = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    surf = arrays["surf_tris"]
    edges = np.unique(np.sort(np.vstack([surf[:, [0, 1]], surf[:, [1, 2]], surf[:, [2, 0]]]), axis=1), axis=0)
    lens = np.linalg.norm(verts[edges[:, 0]] - verts[edges[:, 1]], axis=1)
    ratio = float(np.max(lens) / np.min(lens))
    assert ratio <= 2.5, f"{stem} surface edge ratio {ratio:.3f} > 2.5"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_no_thin_parts_and_interior_limb_vertices(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, meta = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    tets = arrays["tets"]
    surf = arrays["surf_tris"]
    tet_part = arrays["tet_part"]
    part_names = meta["part_names"]

    edges = np.unique(np.sort(np.vstack([surf[:, [0, 1]], surf[:, [1, 2]], surf[:, [2, 0]]]), axis=1), axis=0)
    mean_edge = float(np.mean(np.linalg.norm(verts[edges[:, 0]] - verts[edges[:, 1]], axis=1)))

    # Every limb >= 4 mean edge lengths thick (recorded and independently checked)
    assert meta["stats"]["min_limb_thickness_edges"] >= 4.0
    for limb_name, info in meta["stats"]["limb_thickness"].items():
        assert info["min_diameter_m"] >= 4.0 * mean_edge, f"{stem} {limb_name} too thin"

    # Every limb must have interior vertices (not all on surface) so it can be torn through
    surf_v = set(np.unique(surf).tolist())
    for limb_name in ("arm_l", "arm_r", "leg_l", "leg_r", "head", "torso", "pelvis"):
        pid = part_names.index(limb_name)
        part_v = set(np.unique(tets[tet_part == pid]).tolist())
        interior = part_v - surf_v
        assert len(interior) >= 20, f"{stem} {limb_name} has only {len(interior)} interior vertices"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_rest_gaps_and_fact9_clearance(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, meta = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    tets = arrays["tets"]
    surf = arrays["surf_tris"]
    tet_part = arrays["tet_part"]
    part_names = meta["part_names"]

    # Map each surface triangle to its owning tet's part
    face_to_part: dict[tuple[int, int, int], int] = {}
    for ti in range(len(tets)):
        tet = tets[ti]
        pid = int(tet_part[ti])
        for lf in range(4):
            f_idx = TET_OUTWARD_FACES[lf]
            key = tuple(sorted((int(tet[f_idx[0]]), int(tet[f_idx[1]]), int(tet[f_idx[2]]))))
            face_to_part[key] = pid

    tri_part = np.array(
        [face_to_part[tuple(sorted((int(f[0]), int(f[1]), int(f[2]))))] for f in surf],
        dtype=np.int8,
    )

    adj_pairs = {
        tuple(sorted((part_names.index(a), part_names.index(b))))
        for a, b in meta["adjacent_part_pairs"]
    }

    for i in range(len(part_names)):
        for j in range(i + 1, len(part_names)):
            if (i, j) in adj_pairs:
                continue
            ti = surf[tri_part == i]
            tj = surf[tri_part == j]
            pi = verts[np.unique(ti)]
            pj = verts[np.unique(tj)]
            d = min(
                _point_to_tris_min_dist(pi, verts[tj[:, 0]], verts[tj[:, 1]], verts[tj[:, 2]]),
                _point_to_tris_min_dist(pj, verts[ti[:, 0]], verts[ti[:, 1]], verts[ti[:, 2]]),
            )
            assert d >= 0.025, f"{stem} gap({part_names[i]}, {part_names[j]}) = {d*1000:.2f} mm < 25 mm"

    # Also verify global >=3-hop surface vertex distance > 20 mm (Fact 9 rest_exclusion_radius)
    sv = np.unique(surf)
    adj: dict[int, set[int]] = defaultdict(set)
    for a, b, c in surf:
        ai, bi, ci = int(a), int(b), int(c)
        adj[ai].update((bi, ci))
        adj[bi].update((ai, ci))
        adj[ci].update((ai, bi))
    sv_idx = {int(v): k for k, v in enumerate(sv)}
    sv_pts = verts[sv]
    min_far = float("inf")
    for k, u in enumerate(sv):
        ui = int(u)
        r1 = adj[ui]
        r2 = set(r1) | {ui}
        for w in r1:
            r2.update(adj[w])
        mask = np.ones(len(sv), dtype=bool)
        for w in r2:
            mask[sv_idx[w]] = False
        d = float(np.min(np.linalg.norm(sv_pts[mask] - sv_pts[k], axis=1)))
        if d < min_far:
            min_far = d
    assert min_far > 0.020, f"{stem} min >=3-hop surface separation {min_far*1000:.2f} mm <= 20 mm"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_symmetry_frame_and_flat_soles(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, _ = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    surf = arrays["surf_tris"]
    sv = verts[np.unique(surf)]

    # Coordinate frame: height ~0.40 m, feet on y = 0, centred on x = z = 0
    bmin = np.min(verts, axis=0)
    bmax = np.max(verts, axis=0)
    height = float(bmax[1] - bmin[1])
    assert 0.38 <= height <= 0.42, f"Unexpected height {height:.4f} m"
    assert abs(float(bmin[1])) <= 1e-4, f"Feet not on y = 0 (min_y={bmin[1]})"
    assert abs(0.5 * float(bmin[0] + bmax[0])) <= 1e-3, "Not centred on x = 0"
    assert abs(0.5 * float(bmin[2] + bmax[2])) <= 1e-3, "Not centred on z = 0"

    # Left-right symmetry under x -> -x (pure NumPy chunked nearest neighbor)
    mir = sv.copy()
    mir[:, 0] = -mir[:, 0]
    min_dists = np.empty(len(sv), dtype=np.float64)
    for start in range(0, len(sv), 128):
        diff = mir[start : start + 128, None, :] - sv[None, :, :]
        d2 = np.einsum("ijk,ijk->ij", diff, diff)
        min_dists[start : start + 128] = np.sqrt(np.min(d2, axis=1))
    assert float(np.sqrt(np.mean(min_dists * min_dists))) < 0.0005
    assert float(np.max(min_dists)) < 0.001

    # Flat-ish soles under both feet on y = 0
    sole = sv[sv[:, 1] <= 0.002]
    sole_l = sole[sole[:, 0] > 0.0]
    sole_r = sole[sole[:, 0] < 0.0]
    assert len(sole_l) >= 6 and len(sole_r) >= 6, f"Too few sole verts: L={len(sole_l)}, R={len(sole_r)}"
    for foot_pts in (sole_l, sole_r):
        span_x = float(np.max(foot_pts[:, 0]) - np.min(foot_pts[:, 0]))
        span_z = float(np.max(foot_pts[:, 2]) - np.min(foot_pts[:, 2]))
        assert span_x >= 0.020 and span_z >= 0.025, "Sole footprint too narrow to stand cleanly"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_metadata_vertex_sets_and_face_anchors(stem: str, target_verts: int, v_min: int, v_max: int) -> None:
    arrays, meta = _load_mesh(stem)
    verts = arrays["verts"].astype(np.float64)
    tets = arrays["tets"]
    tet_part = arrays["tet_part"]
    part_names = meta["part_names"]

    for pname in REQUIRED_PARTS:
        assert pname in part_names
        pid = part_names.index(pname)
        assert int(np.sum(tet_part == pid)) > 0

    vsets = meta["vertex_sets"]
    for vs_name in REQUIRED_VERTEX_SETS:
        assert vs_name in vsets
        idxs = vsets[vs_name]
        assert len(idxs) > 0
        assert min(idxs) >= 0 and max(idxs) < len(verts)
        assert len(idxs) == len(set(idxs))

    pelvis_id = part_names.index("pelvis")
    torso_id = part_names.index("torso")
    expected_core = set(np.unique(tets[(tet_part == pelvis_id) | (tet_part == torso_id)]).tolist())
    assert set(vsets["core"]) == expected_core
    assert set(vsets["pelvis"]).issubset(expected_core)
    assert set(vsets["chest"]).issubset(expected_core)

    # Face anchors on head tets + local frame reconstruction
    head_pid = part_names.index("head")
    anchors = meta["face_anchors"]
    for aname in REQUIRED_FACE_ANCHORS:
        assert aname in anchors, f"Missing face anchor {aname}"
        a = anchors[aname]
        ti = int(a["tet"])
        bary = np.asarray(a["bary"], dtype=np.float64)
        assert 0 <= ti < len(tets)
        assert int(tet_part[ti]) == head_pid, f"Face anchor {aname} not on a head tet"
        assert bary.shape == (4,)
        assert np.all(bary >= -1e-7) and abs(float(np.sum(bary)) - 1.0) < 1e-6
        recon = bary @ verts[tets[ti]]
        rest_pos = np.asarray(a["rest_pos"], dtype=np.float64)
        assert float(np.linalg.norm(recon - rest_pos)) < 1e-4

    # Verify non-degenerate outward-facing (+Z) local frames for eye_l, eye_r, mouth
    for feat in ("eye_l", "eye_r", "mouth"):
        p0 = np.asarray(anchors[feat]["rest_pos"], dtype=np.float64)
        pr = np.asarray(anchors[f"{feat}_right"]["rest_pos"], dtype=np.float64)
        pu = np.asarray(anchors[f"{feat}_up"]["rest_pos"], dtype=np.float64)
        rv = pr - p0
        uv = pu - p0
        assert 0.005 < float(np.linalg.norm(rv)) < 0.025
        assert 0.005 < float(np.linalg.norm(uv)) < 0.025
        fwd = np.cross(rv, uv)
        fn = float(np.linalg.norm(fwd))
        assert fn > 1e-5, f"Degenerate local frame for {feat}"
        fwd /= fn
        assert float(fwd[2]) > 0.7, f"Local frame for {feat} does not face +Z (fwd={fwd})"

    # Eye symmetry: eye_l at +X, eye_r at -X, similar Y and Z
    el = np.asarray(anchors["eye_l"]["rest_pos"])
    er = np.asarray(anchors["eye_r"]["rest_pos"])
    assert el[0] > 0.015 and er[0] < -0.015
    assert abs(el[0] + er[0]) < 0.002
    assert abs(el[1] - er[1]) < 0.002


def test_preview_images_present_and_compact() -> None:
    preview_dir = BOOP_DIR / "preview"
    for name in ("front.png", "side.png", "three_quarter.png", "top.png"):
        p = preview_dir / name
        assert p.is_file(), f"Missing preview image {p}"
        data = p.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{p} is not a valid PNG"
        assert len(data) < 200 * 1024, f"{p} is {len(data)} bytes (>= 200 KB limit)"


@pytest.mark.parametrize("stem,target_verts,v_min,v_max", MESH_SPECS)
def test_generator_reproducibility(
    tmp_path: Path, stem: str, target_verts: int, v_min: int, v_max: int
) -> None:
    out_npz = tmp_path / f"{stem}_regen.npz"
    cmd = [
        sys.executable,
        str(GENERATOR),
        "--target-verts",
        str(target_verts),
        "--output",
        str(out_npz),
    ]
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    assert res.returncode == 0
    assert out_npz.is_file()

    saved, _ = _load_mesh(stem)
    with np.load(out_npz) as regen:
        for key in ("verts", "tets", "surf_tris", "tet_part"):
            assert np.array_equal(saved[key], regen[key]), f"Non-deterministic mismatch in {stem}:{key}"
