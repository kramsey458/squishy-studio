"""Tool 1: count intersecting pairs of surface triangles that share no vertex.

Two implementations with the same meaning:

* ``IntersectionCounter``: a Warp kernel over a BVH (``wp.Mesh``,
  ``wp.mesh_query_aabb``, ``wp.intersect_tri_tri``). It runs in tests and in
  the live game. The BVH is built once and refitted on every count.
* ``count_brute_force``: every pair, in float64 NumPy. It is the reference the
  kernel is validated against. Use it on small meshes only.

Both accept an *active-face mask*. A pair counts only when both faces are
active (section 8: buried seam faces and parked pieces are inactive).

A pair is counted once (i < j). Faces that share a vertex are never counted:
neighbours always touch along their common edge or corner.
"""
from __future__ import annotations

import numpy as np

__all__ = ["IntersectionCounter", "count_brute_force", "warp_api_report", "tri_tri_pairs"]


# --------------------------------------------------------------------------
# Brute-force reference (NumPy, float64)
# --------------------------------------------------------------------------

def _segments_hit_triangles(p0, p1, a, b, c):
    """Moller-Trumbore for segments p0->p1 against triangles (a, b, c).

    All inputs are (N, 3) float64. Returns a bool array (N,). A hit needs the
    crossing point strictly inside the segment and inside the closed triangle.
    Segments parallel to the triangle plane never hit.
    """
    direction = p1 - p0
    edge1 = b - a
    edge2 = c - a
    pvec = np.cross(direction, edge2)
    det = np.einsum("ij,ij->i", edge1, pvec)
    scale = (np.linalg.norm(edge1, axis=1) * np.linalg.norm(edge2, axis=1)
             * np.linalg.norm(direction, axis=1))
    ok = np.abs(det) > 1e-12 * np.maximum(scale, 1e-300)
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    tvec = p0 - a
    u = np.einsum("ij,ij->i", tvec, pvec) * inv
    qvec = np.cross(tvec, edge1)
    v = np.einsum("ij,ij->i", direction, qvec) * inv
    t = np.einsum("ij,ij->i", edge2, qvec) * inv
    return ok & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0) & (t >= 0.0) & (t <= 1.0)


def count_brute_force(vertices, faces, active=None, return_pairs=False):
    """Count intersecting triangle pairs that share no vertex. O(F^2).

    vertices: (N, 3) float. faces: (F, 3) int. active: optional (F,) bool.
    Two triangles intersect when an edge of one crosses the other.
    """
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    count = len(faces)
    if active is None:
        active = np.ones(count, dtype=bool)
    else:
        active = np.asarray(active, dtype=bool)

    first, second = np.triu_indices(count, k=1)
    keep = active[first] & active[second]
    shared = (faces[first][:, :, None] == faces[second][:, None, :]).any(axis=(1, 2))
    keep &= ~shared
    first, second = first[keep], second[keep]
    if not len(first):
        return (0, np.empty((0, 2), dtype=np.int64)) if return_pairs else 0

    tri_a = vertices[faces[first]]
    tri_b = vertices[faces[second]]
    # Cheap reject: bounding boxes.
    lo_a, hi_a = tri_a.min(1), tri_a.max(1)
    lo_b, hi_b = tri_b.min(1), tri_b.max(1)
    near = ((lo_a <= hi_b) & (lo_b <= hi_a)).all(1)
    first, second, tri_a, tri_b = first[near], second[near], tri_a[near], tri_b[near]

    hit = np.zeros(len(first), dtype=bool)
    for edge in range(3):
        nxt = (edge + 1) % 3
        hit |= _segments_hit_triangles(tri_a[:, edge], tri_a[:, nxt], tri_b[:, 0], tri_b[:, 1], tri_b[:, 2])
        hit |= _segments_hit_triangles(tri_b[:, edge], tri_b[:, nxt], tri_a[:, 0], tri_a[:, 1], tri_a[:, 2])
    total = int(hit.sum())
    if return_pairs:
        return total, np.stack((first[hit], second[hit]), axis=1)
    return total


# --------------------------------------------------------------------------
# Warp kernel over a BVH
# --------------------------------------------------------------------------

def warp_api_report():
    """Which Warp features the kernel needs, and whether this Warp has them.

    ``wp.Mesh`` is a Python class. The other three are kernel builtins: they
    live in Warp's builtin registry, not as attributes of the ``warp`` module.
    """
    import warp as wp

    registry = {}
    for module_name in ("warp._src.context", "warp.context"):
        try:
            module = __import__(module_name, fromlist=["builtin_functions"])
        except ImportError:
            continue
        registry = getattr(module, "builtin_functions", None) or {}
        if registry:
            break
    report = {"Mesh": hasattr(wp, "Mesh")}
    for name in ("mesh_query_aabb", "mesh_query_aabb_next", "intersect_tri_tri"):
        report[name] = name in registry or hasattr(wp, name)
    return report


def _kernels():
    """Import the kernels on first use, so importing this module needs no Warp."""
    import warp as wp

    from . import _intersection_kernels as kernels

    return wp, kernels.count_pairs


def tri_tri_pairs(tris_a, tris_b, *, normalise=True, device="cuda:0"):
    """Test pair i of two (P, 3, 3) triangle arrays with the Warp kernel.

    Returns a bool array (P,). ``normalise=False`` calls the raw builtin, which
    is wrong for small triangles (see ``_intersection_kernels``).
    """
    import warp as wp

    from . import _intersection_kernels as kernels

    wp.init()
    a = np.ascontiguousarray(np.asarray(tris_a, dtype=np.float32).reshape(-1, 3))
    b = np.ascontiguousarray(np.asarray(tris_b, dtype=np.float32).reshape(-1, 3))
    count = len(a) // 3
    out = wp.zeros(count, dtype=wp.int32, device=device)
    wp.launch(kernels.tri_tri_pairs, dim=count,
              inputs=[wp.array(a, dtype=wp.vec3, device=device), wp.array(b, dtype=wp.vec3, device=device),
                      int(bool(normalise))],
              outputs=[out], device=device)
    return out.numpy() != 0


class IntersectionCounter:
    """Counts intersecting surface-triangle pairs with a refitted BVH.

    faces: (F, 3) integer array or tensor of vertex indices (fixed topology).
    num_vertices: length of the position array given to ``count``.
    device: a Warp device name. The default is the first CUDA device.
    max_pairs: how many intersecting pairs ``count(return_pairs=True)`` can
        report. The count itself is never capped.
    """

    def __init__(self, faces, num_vertices, device="cuda:0", max_pairs=4096):
        wp, _ = _kernels()
        wp.init()
        missing = [name for name, present in warp_api_report().items() if not present]
        if missing:
            raise RuntimeError(f"this Warp build lacks: {missing}")
        faces_np = _to_numpy(faces).astype(np.int32).reshape(-1, 3)
        self.device = wp.get_device(device)
        self.num_faces = len(faces_np)
        self.num_vertices = int(num_vertices)
        self.max_pairs = int(max_pairs)
        self.points = wp.zeros(self.num_vertices, dtype=wp.vec3, device=self.device)
        self.indices = wp.array(faces_np.reshape(-1), dtype=wp.int32, device=self.device)
        self.faces = wp.array(faces_np, dtype=wp.vec3i, device=self.device)
        self.all_active = wp.ones(self.num_faces, dtype=wp.int32, device=self.device)
        self.active = wp.ones(self.num_faces, dtype=wp.int32, device=self.device)
        self.counts = wp.zeros(self.num_faces, dtype=wp.int32, device=self.device)
        self.pair_cursor = wp.zeros(1, dtype=wp.int32, device=self.device)
        self.pairs = wp.zeros(max(self.max_pairs, 1), dtype=wp.vec2i, device=self.device)
        self.mesh = None

    def _load_points(self, positions):
        wp, _ = _kernels()
        if hasattr(positions, "detach"):  # a torch tensor
            tensor = positions.detach()
            if tensor.is_cuda and self.device.is_cuda:
                import torch

                tensor = tensor.to(torch.float32).contiguous()
                torch.cuda.synchronize(tensor.device)
                wp.copy(self.points, wp.from_torch(tensor, dtype=wp.vec3))
                # The copy is queued on Warp's stream. Finish it before the
                # temporary tensor can be reused by PyTorch.
                wp.synchronize_device(self.device)
                return
            positions = tensor.cpu().numpy()
        array = np.ascontiguousarray(np.asarray(positions, dtype=np.float32).reshape(-1, 3))
        if len(array) != self.num_vertices:
            raise ValueError(f"expected {self.num_vertices} vertices, got {len(array)}")
        wp.copy(self.points, wp.array(array, dtype=wp.vec3, device=self.device))

    def _load_active(self, active):
        wp, _ = _kernels()
        if active is None:
            return self.all_active
        mask = _to_numpy(active).astype(bool).reshape(-1)
        if len(mask) != self.num_faces:
            raise ValueError(f"active mask needs {self.num_faces} entries, got {len(mask)}")
        wp.copy(self.active, wp.array(mask.astype(np.int32), dtype=wp.int32, device=self.device))
        return self.active

    def count(self, positions, active=None, return_pairs=False, margin=0.0):
        """Count intersecting pairs at ``positions``.

        positions: (N, 3) NumPy array or torch tensor (CPU or CUDA).
        active: optional (F,) bool mask. A pair needs both faces active.
        return_pairs: also return an (M, 2) array of face index pairs (i < j),
            at most ``max_pairs`` of them.
        """
        wp, count_pairs = _kernels()
        if not self.num_faces:
            return (0, np.empty((0, 2), dtype=np.int64)) if return_pairs else 0
        self._load_points(positions)
        if self.mesh is None:
            self.mesh = wp.Mesh(points=self.points, indices=self.indices)
        else:
            self.mesh.refit()
        active_wp = self._load_active(active)
        want = self.max_pairs if return_pairs else 0
        self.pair_cursor.zero_()
        wp.launch(
            count_pairs,
            dim=self.num_faces,
            inputs=[self.mesh.id, self.points, self.faces, active_wp, float(margin), want],
            outputs=[self.counts, self.pair_cursor, self.pairs],
            device=self.device,
        )
        total = int(self.counts.numpy().sum())
        if not return_pairs:
            return total
        kept = min(int(self.pair_cursor.numpy()[0]), self.max_pairs)
        pairs = self.pairs.numpy()[:kept].astype(np.int64)
        if len(pairs):
            pairs = pairs[np.lexsort((pairs[:, 1], pairs[:, 0]))]
        return total, pairs.reshape(-1, 2)


def _to_numpy(value):
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)
