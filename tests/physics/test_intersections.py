"""Tool 1: the Warp intersection counter against the brute-force reference.

Fixtures (section 10): separated, grazing, one known piercing triangle, a
folded slab with a known count. Sizes are millimetres to centimetres, the
scale of the game, because the Warp builtin is wrong at that scale unless the
pair is normalised first.
"""
import numpy as np
import pytest

from physics.meshes import boundary_faces, tet_ball, tet_box
from tools.intersections import IntersectionCounter, count_brute_force, tri_tri_pairs, warp_api_report

pytestmark = pytest.mark.gpu

MM = 1.0e-3


def both(vertices, faces, active=None, device="cuda:0"):
    """Count with the kernel and with brute force. They must agree, pair for pair."""
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    expected, expected_pairs = count_brute_force(vertices, faces, active, return_pairs=True)
    counter = IntersectionCounter(faces, len(vertices), device=device)
    got, got_pairs = counter.count(vertices.astype(np.float32), active, return_pairs=True)
    assert got == expected
    assert got_pairs.tolist() == expected_pairs.tolist()
    return got


def sheet(nx, ny, cell, origin=(0.0, 0.0, 0.0), u=(1.0, 0.0, 0.0), v=(0.0, 1.0, 0.0)):
    """A grid of nx * ny quads, two triangles each. Returns (vertices, faces)."""
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    ids = np.arange((nx + 1) * (ny + 1)).reshape(nx + 1, ny + 1)
    i, j = np.meshgrid(np.arange(nx + 1), np.arange(ny + 1), indexing="ij")
    vertices = np.asarray(origin) + cell * (i[..., None] * u + j[..., None] * v)
    a = ids[:-1, :-1].ravel()
    b = ids[1:, :-1].ravel()
    c = ids[1:, 1:].ravel()
    d = ids[:-1, 1:].ravel()
    faces = np.concatenate((np.stack((a, b, c), 1), np.stack((a, c, d), 1)))
    return vertices.reshape(-1, 3), faces


def test_warp_has_the_needed_functions(warp_device):
    report = warp_api_report()
    assert report == {"Mesh": True, "mesh_query_aabb": True, "mesh_query_aabb_next": True,
                      "intersect_tri_tri": True}


def test_separated(warp_device):
    # Two parallel triangles 10 mm apart, and one more far away.
    tri = np.array([[0, 0, 0], [20, 0, 0], [0, 20, 0]], dtype=np.float64) * MM
    vertices = np.concatenate((tri, tri + [0, 0, 10 * MM], tri + [0.5, 0.5, 0.5]))
    assert both(vertices, np.arange(9).reshape(3, 3)) == 0


@pytest.mark.parametrize("gap_mm, expected", [(0.1, 0), (0.01, 0), (-0.01, 1), (-0.1, 1)])
def test_grazing(warp_device, gap_mm, expected):
    # A vertical triangle whose lowest corner stops ``gap`` above a flat
    # triangle (positive gap: a near miss) or goes ``-gap`` through it.
    flat = np.array([[0, 0, 0], [20, 0, 0], [0, 20, 0]], dtype=np.float64) * MM
    tip = np.array([5, 5, gap_mm], dtype=np.float64) * MM
    blade = np.array([tip, tip + [3 * MM, 0, 12 * MM], tip + [-3 * MM, 1 * MM, 12 * MM]])
    assert both(np.concatenate((flat, blade)), [[0, 1, 2], [3, 4, 5]]) == expected


def test_grazing_edge_pass(warp_device):
    # Two triangles whose edges pass 0.05 mm from each other without touching.
    a = np.array([[0, 0, 0], [20, 0, 0], [10, 0, 15]], dtype=np.float64) * MM
    b = np.array([[10, -10, -0.05], [10, 10, -0.05], [10, 0, -15]], dtype=np.float64) * MM
    assert both(np.concatenate((a, b)), [[0, 1, 2], [3, 4, 5]]) == 0
    b[:, 2] += 0.1 * MM   # now the top edge of b cuts through a
    assert both(np.concatenate((a, b)), [[0, 1, 2], [3, 4, 5]]) == 1


def test_one_piercing_triangle(warp_device):
    # A closed box surface (neighbours share vertices: never counted) and one
    # extra triangle that goes through exactly one of its faces.
    box = tet_box((2, 2, 2), 10 * MM)
    faces = boundary_faces(box.tets)
    assert both(box.verts, faces) == 0

    top = [f for f in range(len(faces)) if np.allclose(box.verts[faces[f]][:, 2], 20 * MM)]
    centre = box.verts[faces[top[0]]].mean(0)
    spike = np.array([centre + [0, 0, 6 * MM], centre + [1 * MM, 0.5 * MM, -6 * MM],
                      centre + [-0.5 * MM, 1 * MM, -6 * MM]])
    vertices = np.concatenate((box.verts, spike))
    count = len(box.verts)
    all_faces = np.concatenate((faces, [[count, count + 1, count + 2]]))
    expected, pairs = count_brute_force(vertices, all_faces, return_pairs=True)
    assert expected == 1
    assert pairs.tolist() == [[top[0], len(faces)]]
    assert both(vertices, all_faces) == 1


def folded_slab(rows=12, cell=5 * MM):
    """A strip in the plane z = 0 and the same strip folded back through it.

    Strip A: one quad wide (x in [0, cell]), ``rows`` quads along y.
    Strip B: one quad wide, tilted 40 degrees about the y axis, crossing A
    along the line x = 0.37 * cell. B is one row longer and shifted in y, so
    no two edges cross at a single point.

    The crossing line cuts each strip into intervals (one per triangle it
    passes through). Two triangles intersect exactly when their intervals
    overlap. With no shared break points that is
    ``(number of A intervals) + (B break points strictly inside A's range)``.
    """
    x_line = 0.37
    va, fa = sheet(1, rows, cell)
    tilt = np.radians(40.0)
    u = np.array([np.cos(tilt), 0.0, np.sin(tilt)])
    shift = 0.23
    before = 0.61            # the part of B's width that is below A
    origin = np.array([x_line * cell, -shift * cell, 0.0]) - before * cell * u
    vb, fb = sheet(1, rows + 1, cell, origin=origin, u=u)

    # Break points along the line, in cells. A quad (a, b, c, d) is split by
    # the diagonal a-c, which the line meets at y = row + position across.
    a_breaks = sorted([float(k) for k in range(rows + 1)] + [k + x_line for k in range(rows)])
    b_breaks = sorted([k - shift for k in range(rows + 2)] + [k - shift + before for k in range(rows + 1)])
    inside = [y for y in b_breaks if 0.0 < y < rows]
    assert not set(np.round(a_breaks, 9)) & set(np.round(b_breaks, 9))
    known = (len(a_breaks) - 1) + len(inside)
    vertices = np.concatenate((va, vb))
    faces = np.concatenate((fa, fb + len(va)))
    return vertices, faces, known


def test_folded_slab_known_count(warp_device):
    vertices, faces, known = folded_slab()
    assert known == 48                      # 24 intervals of A + 24 break points of B
    assert count_brute_force(vertices, faces) == known
    assert both(vertices, faces) == known


def test_active_mask(warp_device):
    vertices, faces, known = folded_slab()
    rng = np.random.default_rng(7)
    for _ in range(4):
        active = rng.random(len(faces)) > 0.4
        assert both(vertices, faces, active) <= known
    # Turning every face of strip B off leaves nothing to intersect.
    active = np.ones(len(faces), dtype=bool)
    active[len(faces) // 2 - 1:] = False
    assert both(vertices, faces, active) == 0
    # A mask of the wrong length is an error, not a silent truncation.
    with pytest.raises(ValueError):
        IntersectionCounter(faces, len(vertices)).count(vertices, active[:-1])


def test_overlapping_solids(warp_device):
    # Two tet balls pushed into each other: a realistic tangle.
    a = tet_ball(0.05, levels=2)
    b = tet_ball(0.05, levels=2, center=(0.06, 0.013, 0.007))
    vertices = np.concatenate((a.verts, b.verts))
    faces = np.concatenate((boundary_faces(a.tets), boundary_faces(b.tets) + len(a.verts)))
    count = both(vertices, faces)
    assert count > 20


@pytest.mark.parametrize("scale, offset", [(0.0005, 1.5), (0.003, 0.7), (1.0, 0.0), (30.0, -100.0)])
def test_random_soup_matches_brute_force(warp_device, scale, offset):
    rng = np.random.default_rng(11)
    vertices = rng.uniform(-1, 1, (240 * 3, 3)) * scale
    vertices += rng.uniform(-3, 3, (240, 1, 3)).repeat(3, axis=1).reshape(-1, 3) * scale + offset
    vertices = vertices.astype(np.float32).astype(np.float64)
    faces = np.arange(240 * 3).reshape(240, 3)
    assert both(vertices, faces) > 50


def test_refit_follows_motion(warp_device):
    flat = np.array([[0, 0, 0], [20, 0, 0], [0, 20, 0]], dtype=np.float64) * MM
    blade = np.array([[5, 5, 2], [8, 5, 14], [2, 6, 14]], dtype=np.float64) * MM
    faces = [[0, 1, 2], [3, 4, 5]]
    counter = IntersectionCounter(faces, 6)
    for dz, expected in ((0.0, 0), (-5 * MM, 1), (-0.5, 0), (-4 * MM, 1), (0.0, 0)):
        moved = np.concatenate((flat, blade + [0, 0, dz]))
        assert counter.count(moved) == expected


def test_torch_input(warp_device):
    import torch

    vertices, faces, known = folded_slab()
    counter = IntersectionCounter(torch.as_tensor(faces, device="cuda"), len(vertices))
    on_gpu = torch.as_tensor(vertices, dtype=torch.float32, device="cuda")
    assert counter.count(on_gpu) == known
    assert counter.count(on_gpu.cpu()) == known
    mask = torch.ones(len(faces), dtype=torch.bool, device="cuda")
    mask[0] = False
    assert counter.count(on_gpu, mask) == count_brute_force(vertices, faces, mask.cpu().numpy())


def test_pair_test_is_scale_free(warp_device):
    # The reason for tri_tri_normalised: the same pairs at 3 mm and at 1 m.
    rng = np.random.default_rng(0)
    a = rng.uniform(-1, 1, (4000, 3, 3))
    b = rng.uniform(-1, 1, (4000, 3, 3))
    truth = np.array([
        count_brute_force(np.concatenate((x, y)), [[0, 1, 2], [3, 4, 5]]) for x, y in zip(a, b)
    ], dtype=bool)
    assert (tri_tri_pairs(a, b) == truth).all()
    small_a = (a * 0.003 + 0.7).astype(np.float32).astype(np.float64)
    small_b = (b * 0.003 + 0.7).astype(np.float32).astype(np.float64)
    small_truth = np.array([
        count_brute_force(np.concatenate((x, y)), [[0, 1, 2], [3, 4, 5]]) for x, y in zip(small_a, small_b)
    ], dtype=bool)
    assert (tri_tri_pairs(small_a, small_b) == small_truth).all()
    raw = tri_tri_pairs(small_a, small_b, normalise=False)
    print(f"raw builtin at 3 mm: {int(raw.sum())} reported, {int(small_truth.sum())} true")


def test_cpu_device_agrees(warp_device):
    vertices, faces, known = folded_slab(rows=6)
    assert both(vertices, faces, device="cpu") == known


FAT = np.array([[0, 0, 0], [20, 0, 0], [0, 20, 0]]) * MM
SLIVER = np.array([[6, 6, -5], [6.02, 6, -5], [6.01, 6, 5]]) * MM
SMALL = np.array([[5, 5, -0.1], [5.2, 5, 0.1], [5, 5.2, 0.1]]) * MM


@pytest.mark.parametrize("name, other, expected, brute", [
    ("coplanar, apart", FAT + np.array([40, 0, 0]) * MM, 0, 0),
    # Two overlapping triangles in one plane: the kernel counts them, the brute force (edge against face) does
    # not. A count is the safe answer for a gate that must be zero.
    ("coplanar overlap", FAT + np.array([5, 5, 0]) * MM, 1, 0),
    ("vertex exactly on a face", np.array([[5, 5, 0], [5, 5, 10], [9, 5, 10]]) * MM, 1, 1),
    ("vertex 1 um above a face", np.array([[5, 5, 0.001], [5, 5, 10], [9, 5, 10]]) * MM, 0, 0),
    ("vertex 1 um below a face", np.array([[5, 5, -0.001], [5, 5, 10], [9, 5, 10]]) * MM, 1, 1),
    ("edge lying in a face", np.array([[4, 4, 0], [8, 4, 0], [6, 4, 10]]) * MM, 1, 1),
    ("edge 1 um above a face", np.array([[4, 4, 0.001], [8, 4, 0.001], [6, 4, 10]]) * MM, 0, 0),
    ("1:100 size ratio, small pierces big", SMALL, 1, 1),
    ("1:100 size ratio, small 0.05 mm above", SMALL + np.array([0, 0, 0.15]) * MM, 0, 0),
    ("sliver (1:500) pierces a fat triangle", SLIVER, 1, 1),
    ("sliver beside the fat triangle", SLIVER + np.array([30, 0, 0]) * MM, 0, 0),
])
def test_degenerate_pairs(warp_device, name, other, expected, brute):
    """Review note: pairs at the edge of the test (coplanar, touching, slivers, a large size ratio)."""
    vertices = np.concatenate((FAT, np.asarray(other, dtype=np.float64)))
    faces = np.arange(6).reshape(2, 3)
    assert IntersectionCounter(faces, 6).count(vertices.astype(np.float32)) == expected, name
    assert count_brute_force(vertices, faces) == brute, name
