"""Tetrahedral meshes: procedural placeholders, checks, and the Boop loader.

Mesh interchange format (``assets/boop/boop.npz``, made by the character
pipeline): ``verts`` float32 (N, 3) in metres, Y up, feet on y = 0, facing +Z;
``tets`` int32 (M, 4) with positive signed volume
``dot(cross(b - a, c - a), d - a) > 0``. A JSON file beside it holds named
vertex sets and anchors.

The solver (``nedo.model.TetModelBuilder``) wants ``det([b-a, c-a, d-a]) > 0``,
which is the same sign. ``load_tet_mesh`` checks every tet and flips any that
disagree, so either sign convention loads.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

import numpy as np

from tools.inverted_tets import orient_tets, signed_volumes

__all__ = [
    "TetMesh", "MeshReport", "boundary_faces", "mesh_report", "tet_box", "tet_ball",
    "load_tet_mesh", "load_boop", "save_tet_mesh",
]


@dataclass
class TetMesh:
    verts: np.ndarray                 # (N, 3) float64, metres
    tets: np.ndarray                  # (M, 4) int64, positive volume
    name: str = "mesh"
    vertex_sets: dict = field(default_factory=dict)   # name -> int array
    anchors: dict = field(default_factory=dict)       # free-form, from the JSON file
    meta: dict = field(default_factory=dict)

    @property
    def num_verts(self) -> int:
        return len(self.verts)

    @property
    def num_tets(self) -> int:
        return len(self.tets)

    def faces(self) -> np.ndarray:
        return boundary_faces(self.tets)

    def volume(self) -> float:
        return float(signed_volumes(self.verts, self.tets).sum())

    def transformed(self, *, scale=1.0, rotation=None, translation=(0.0, 0.0, 0.0)) -> "TetMesh":
        verts = self.verts * scale
        if rotation is not None:
            verts = verts @ np.asarray(rotation, dtype=np.float64).T
        verts = verts + np.asarray(translation, dtype=np.float64)
        return TetMesh(verts, self.tets.copy(), self.name, dict(self.vertex_sets), dict(self.anchors),
                       dict(self.meta))


def boundary_faces(tets) -> np.ndarray:
    """Triangles that belong to exactly one tet, wound to point outward.

    Same face order and winding as ``nedo.model.TetModelBuilder``.
    """
    tets = np.asarray(tets, dtype=np.int64)
    faces = tets[:, [[0, 2, 1], [0, 3, 2], [0, 1, 3], [1, 2, 3]]].reshape(-1, 3)
    key = np.sort(faces, axis=1)
    _, inverse, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    return faces[counts[inverse.reshape(-1)] == 1]


@dataclass(frozen=True)
class MeshReport:
    num_verts: int
    num_tets: int
    num_surface_verts: int
    num_surface_faces: int
    min_volume: float
    volume: float
    inverted_tets: int
    unused_verts: int
    non_manifold_edges: int     # boundary edges not shared by exactly two boundary faces
    non_manifold_verts: int     # boundary vertices whose face fan is not one disc
    components: int             # connected components of the tet graph
    min_edge: float
    mean_surface_edge: float
    max_surface_edge: float
    extent: tuple

    @property
    def ok(self) -> bool:
        return (self.inverted_tets == 0 and self.unused_verts == 0 and self.non_manifold_edges == 0
                and self.non_manifold_verts == 0 and self.components == 1)


def _component_count(num_verts, pairs) -> int:
    parent = np.arange(num_verts)

    def find(i):
        root = i
        while parent[root] != root:
            root = parent[root]
        while parent[i] != root:
            parent[i], i = root, parent[i]
        return root

    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return len({find(i) for i in range(num_verts)})


def mesh_report(verts, tets) -> MeshReport:
    verts = np.asarray(verts, dtype=np.float64)
    tets = np.asarray(tets, dtype=np.int64)
    volume = signed_volumes(verts, tets)
    faces = boundary_faces(tets)

    edges = np.sort(faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    unique_edges, edge_counts = np.unique(edges, axis=0, return_counts=True)
    non_manifold_edges = int((edge_counts != 2).sum())

    # A boundary vertex is manifold when its faces form one fan (one component
    # when faces are joined across shared edges at that vertex).
    non_manifold_verts = 0
    surface_verts = np.unique(faces)
    vert_faces = {int(v): [] for v in surface_verts}
    for index, face in enumerate(faces):
        for v in face:
            vert_faces[int(v)].append(index)
    for v, fan in vert_faces.items():
        if len(fan) < 3:
            non_manifold_verts += 1
            continue
        local = {f: i for i, f in enumerate(fan)}
        by_other = {}
        pairs = []
        for f in fan:
            for other in faces[f]:
                if other == v:
                    continue
                if int(other) in by_other:
                    pairs.append((local[by_other[int(other)]], local[f]))
                else:
                    by_other[int(other)] = f
        if _component_count(len(fan), pairs) != 1:
            non_manifold_verts += 1

    all_edges = np.sort(tets[:, [[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]]].reshape(-1, 2), axis=1)
    all_edges = np.unique(all_edges, axis=0)
    used = np.zeros(len(verts), dtype=bool)
    used[tets.reshape(-1)] = True
    components = _component_count(len(verts), all_edges) - int((~used).sum())
    edge_len = np.linalg.norm(verts[all_edges[:, 0]] - verts[all_edges[:, 1]], axis=1)
    surf_len = np.linalg.norm(verts[unique_edges[:, 0]] - verts[unique_edges[:, 1]], axis=1)
    return MeshReport(
        num_verts=len(verts),
        num_tets=len(tets),
        num_surface_verts=len(surface_verts),
        num_surface_faces=len(faces),
        min_volume=float(volume.min()),
        volume=float(volume.sum()),
        inverted_tets=int((volume <= 0).sum()),
        unused_verts=int((~used).sum()),
        non_manifold_edges=non_manifold_edges,
        non_manifold_verts=non_manifold_verts,
        components=components,
        min_edge=float(edge_len.min()),
        mean_surface_edge=float(surf_len.mean()),
        max_surface_edge=float(surf_len.max()),
        extent=tuple(float(x) for x in np.ptp(verts, axis=0)),
    )


# --------------------------------------------------------------------------
# Procedural placeholders
# --------------------------------------------------------------------------

def tet_box(cells=(4, 4, 4), cell_size=0.05, origin=(0.0, 0.0, 0.0), name="box") -> TetMesh:
    """A box of ``cells`` cubes, each split into six tets (Kuhn split)."""
    nx, ny, nz = (int(c) for c in cells)
    ids = np.arange((nx + 1) * (ny + 1) * (nz + 1)).reshape(nx + 1, ny + 1, nz + 1)
    grid = np.stack(np.meshgrid(np.arange(nx + 1), np.arange(ny + 1), np.arange(nz + 1), indexing="ij"), axis=-1)
    verts = grid.reshape(-1, 3).astype(np.float64) * cell_size + np.asarray(origin, dtype=np.float64)
    cell = np.stack(np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij"), axis=-1).reshape(-1, 3)
    tets = []
    for order in ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)):
        corner = cell.copy()
        corners = [corner]
        for axis in order:
            corner = corner.copy()
            corner[:, axis] += 1
            corners.append(corner)
        tets.append(np.stack([ids[c[:, 0], c[:, 1], c[:, 2]] for c in corners], axis=1))
    tets = orient_tets(verts, np.concatenate(tets))
    return TetMesh(verts, tets, name, meta={"kind": "box", "cells": [nx, ny, nz], "cell_size": cell_size})


def tet_ball(radius=0.15, levels=3, center=(0.0, 0.0, 0.0), name="ball") -> TetMesh:
    """A solid ball. Twenty tets (the centre and each face of an icosahedron),
    refined ``levels`` times: every tet is split into eight (Bey's red
    refinement) and new surface vertices are pushed out to the sphere.

    The mesh is conforming and deterministic. Vertex counts: levels 2 -> 309,
    3 -> 2,057, 4 -> 14,993. Surface edge at level 3 and radius 0.15 m: 2 cm.
    """
    golden = (1.0 + 5.0**0.5) / 2.0
    verts = [(-1, golden, 0), (1, golden, 0), (-1, -golden, 0), (1, -golden, 0),
             (0, -1, golden), (0, 1, golden), (0, -1, -golden), (0, 1, -golden),
             (golden, 0, -1), (golden, 0, 1), (-golden, 0, -1), (-golden, 0, 1)]
    verts = np.array(verts, dtype=np.float64)
    verts /= np.linalg.norm(verts, axis=1, keepdims=True)
    faces = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4),
             (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8),
             (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    verts = [tuple(v) for v in verts] + [(0.0, 0.0, 0.0)]
    surface = [True] * 12 + [False]
    tets = [(12, a, b, c) for a, b, c in faces]

    for _ in range(int(levels)):
        midpoint = {}

        def mid(i, j):
            key = (i, j) if i < j else (j, i)
            if key not in midpoint:
                point = (np.asarray(verts[i]) + np.asarray(verts[j])) / 2.0
                on_surface = surface[i] and surface[j]
                if on_surface:
                    point = point / np.linalg.norm(point)
                midpoint[key] = len(verts)
                verts.append(tuple(point))
                surface.append(on_surface)
            return midpoint[key]

        refined = []
        for x0, x1, x2, x3 in tets:
            m01, m02, m03 = mid(x0, x1), mid(x0, x2), mid(x0, x3)
            m12, m13, m23 = mid(x1, x2), mid(x1, x3), mid(x2, x3)
            refined += [
                (x0, m01, m02, m03), (m01, x1, m12, m13), (m02, m12, x2, m23), (m03, m13, m23, x3),
                (m01, m02, m03, m13), (m01, m02, m12, m13), (m02, m03, m13, m23), (m02, m12, m13, m23),
            ]
        tets = refined

    verts = np.array(verts, dtype=np.float64) * float(radius)
    tets = orient_tets(verts, np.array(tets, dtype=np.int64))
    surface_ids = np.flatnonzero(np.array(surface))
    verts = verts + np.asarray(center, dtype=np.float64)
    return TetMesh(verts, tets, name, vertex_sets={"surface": surface_ids},
                   meta={"kind": "ball", "radius": float(radius), "levels": int(levels)})


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------

def save_tet_mesh(mesh: TetMesh, path) -> None:
    """Write the interchange format (``verts`` float32, ``tets`` int32)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, verts=mesh.verts.astype(np.float32), tets=mesh.tets.astype(np.int32))
    sidecar = {"name": mesh.name, "vertex_sets": {k: np.asarray(v).tolist() for k, v in mesh.vertex_sets.items()},
               "anchors": mesh.anchors, "meta": mesh.meta}
    path.with_suffix(".json").write_text(json.dumps(sidecar, indent=1) + "\n", encoding="utf-8")


def _first_key(data, names):
    for name in names:
        if name in data:
            return data[name]
    raise KeyError(f"none of {names} in {list(data.keys())}")


def load_tet_mesh(path, *, name=None, check=True) -> TetMesh:
    """Load ``verts`` / ``tets`` from an ``.npz`` file and adapt it to the solver.

    * Tets with negative volume are flipped. Zero-volume tets are an error.
    * Vertices that no tet uses are dropped, and every index (tets and the
      vertex sets of the JSON file) is remapped.
    * A JSON file with the same stem, when present, gives ``vertex_sets`` and
      ``anchors``. Unknown keys are kept in ``meta``.
    """
    path = Path(path)
    with np.load(path) as data:
        verts = np.asarray(_first_key(data, ("verts", "vertices", "rest")), dtype=np.float64)
        tets = np.asarray(_first_key(data, ("tets", "tetrahedra")), dtype=np.int64)
    if verts.ndim != 2 or verts.shape[1] != 3 or tets.ndim != 2 or tets.shape[1] != 4:
        raise ValueError(f"bad shapes: verts {verts.shape}, tets {tets.shape}")
    if not np.isfinite(verts).all():
        raise ValueError("non-finite vertex positions")
    if tets.min() < 0 or tets.max() >= len(verts):
        raise ValueError("tet index out of range")

    flipped = int((signed_volumes(verts, tets) < 0).sum())
    tets = orient_tets(verts, tets)

    used = np.zeros(len(verts), dtype=bool)
    used[tets.reshape(-1)] = True
    dropped = int((~used).sum())
    remap = np.where(used, np.cumsum(used) - 1, -1)
    verts = verts[used]
    tets = remap[tets]

    vertex_sets, anchors, meta = {}, {}, {}
    sidecar = path.with_suffix(".json")
    if sidecar.exists():
        raw = json.loads(sidecar.read_text(encoding="utf-8"))
        for key, value in (raw.get("vertex_sets") or {}).items():
            ids = remap[np.asarray(value, dtype=np.int64).reshape(-1)]
            vertex_sets[key] = ids[ids >= 0]
        anchors = raw.get("anchors") or {}
        meta = {k: v for k, v in raw.items() if k not in ("vertex_sets", "anchors")}
    meta = dict(meta, flipped_tets=flipped, dropped_verts=dropped, source=path.name)

    mesh = TetMesh(verts, tets, name or path.stem, vertex_sets, anchors, meta)
    if check:
        report = mesh_report(mesh.verts, mesh.tets)
        if not report.ok:
            raise ValueError(f"mesh {path.name} fails its checks: {report}")
    return mesh


def load_boop(root=None, *, check=True) -> TetMesh:
    """Load Boop from ``assets/boop/boop.npz`` (relative to the project root)."""
    from .paths import repo_root

    base = Path(root) if root is not None else repo_root()
    return load_tet_mesh(base / "assets" / "boop" / "boop.npz", name="boop", check=check)
