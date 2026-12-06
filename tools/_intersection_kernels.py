"""Warp kernels of the intersection counter (tools/intersections.py).

``wp.intersect_tri_tri`` (Warp 1.18.0) is Moller's test with an ABSOLUTE
epsilon of about 1e-6 on un-normalised plane distances. Those distances scale
with length cubed, so triangles a few millimetres wide are all treated as
coplanar and the builtin reports false intersections (measured: 14,533
reported against 5,708 true on random 3 mm triangles, and exact agreement on
unit-size triangles). ``tri_tri_normalised`` therefore moves each pair to the
origin and scales it to unit size before the builtin runs. The test result
does not depend on translation or uniform scale.
"""
import warp as wp

wp.set_module_options({"enable_backward": False})


@wp.func
def _share_vertex(a: wp.vec3i, b: wp.vec3i) -> bool:
    for i in range(3):
        for j in range(3):
            if a[i] == b[j]:
                return True
    return False


@wp.func
def tri_tri_normalised(a0: wp.vec3, a1: wp.vec3, a2: wp.vec3, b0: wp.vec3, b1: wp.vec3, b2: wp.vec3) -> int:
    e1 = a1 - a0
    e2 = a2 - a0
    f0 = b0 - a0
    f1 = b1 - a0
    f2 = b2 - a0
    size = wp.max(wp.max(wp.length(e1), wp.length(e2)),
                  wp.max(wp.length(f0), wp.max(wp.length(f1), wp.length(f2))))
    if size <= 0.0:
        return 0
    inv = 1.0 / size
    return wp.intersect_tri_tri(wp.vec3(0.0), e1 * inv, e2 * inv, f0 * inv, f1 * inv, f2 * inv)


@wp.kernel(enable_backward=False)
def tri_tri_pairs(a: wp.array[wp.vec3], b: wp.array[wp.vec3], normalise: int, out: wp.array[wp.int32]):
    """Test triangle i of ``a`` against triangle i of ``b`` (three points each).
    ``normalise`` 0 calls the raw builtin: tests use it to show the scale defect."""
    i = wp.tid()
    if normalise != 0:
        out[i] = tri_tri_normalised(a[3 * i], a[3 * i + 1], a[3 * i + 2], b[3 * i], b[3 * i + 1], b[3 * i + 2])
    else:
        out[i] = wp.intersect_tri_tri(a[3 * i], a[3 * i + 1], a[3 * i + 2], b[3 * i], b[3 * i + 1], b[3 * i + 2])


@wp.kernel(enable_backward=False)
def count_pairs(
    mesh_id: wp.uint64,
    points: wp.array[wp.vec3],
    faces: wp.array[wp.vec3i],
    active: wp.array[wp.int32],
    margin: float,
    max_pairs: int,
    counts: wp.array[wp.int32],
    pair_cursor: wp.array[wp.int32],
    pairs: wp.array[wp.vec2i],
):
    i = wp.tid()
    counts[i] = 0
    if active[i] == 0:
        return
    fi = faces[i]
    a0 = points[fi[0]]
    a1 = points[fi[1]]
    a2 = points[fi[2]]
    pad = wp.vec3(margin, margin, margin)
    lower = wp.min(a0, wp.min(a1, a2)) - pad
    upper = wp.max(a0, wp.max(a1, a2)) + pad
    query = wp.mesh_query_aabb(mesh_id, lower, upper)
    j = int(0)
    found = int(0)
    while wp.mesh_query_aabb_next(query, j):
        if j <= i:
            continue
        if active[j] == 0:
            continue
        fj = faces[j]
        if _share_vertex(fi, fj):
            continue
        if tri_tri_normalised(a0, a1, a2, points[fj[0]], points[fj[1]], points[fj[2]]) != 0:
            found += 1
            if max_pairs > 0:
                slot = wp.atomic_add(pair_cursor, 0, 1)
                if slot < max_pairs:
                    pairs[slot] = wp.vec2i(i, j)
    counts[i] = found
