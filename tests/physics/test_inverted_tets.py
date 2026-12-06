"""Tool 2: the inverted-tet counter."""
import numpy as np
import pytest

from physics.meshes import tet_ball, tet_box
from tools.inverted_tets import InvertedTetCounter, orient_tets, signed_volumes

UNIT = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
TET = np.array([[0, 1, 2, 3]])


def test_signed_volume_convention():
    # dot(cross(b - a, c - a), d - a) / 6 > 0 for the unit tet.
    assert signed_volumes(UNIT, TET)[0] == pytest.approx(1.0 / 6.0)
    assert signed_volumes(UNIT, TET[:, [0, 2, 1, 3]])[0] == pytest.approx(-1.0 / 6.0)


def test_orient_tets_flips_negative_and_rejects_flat():
    flipped = orient_tets(UNIT, TET[:, [0, 2, 1, 3]])
    assert signed_volumes(UNIT, flipped)[0] > 0
    flat = UNIT.copy()
    flat[3] = [0.3, 0.3, 0.0]
    with pytest.raises(ValueError):
        orient_tets(flat, TET)


def test_rest_state_is_clean():
    report = InvertedTetCounter(UNIT, TET).count(UNIT)
    assert (report.inverted, report.active_tets, report.worst_tet) == (0, 1, 0)
    assert report.min_j == pytest.approx(1.0)
    assert int(report) == 0


def test_flipped_and_flat_tets_count():
    counter = InvertedTetCounter(UNIT, TET)
    through = UNIT.copy()
    through[3] = [0.2, 0.2, -0.5]            # corner pushed through the opposite face
    report = counter.count(through)
    assert report.inverted == 1 and report.min_j == pytest.approx(-0.5)
    flat = UNIT.copy()
    flat[3] = [0.2, 0.2, 0.0]                # zero volume counts as inverted
    assert counter.count(flat).inverted == 1
    squashed = UNIT.copy()
    squashed[3] = [0.0, 0.0, 0.05]           # thin but not inverted
    assert counter.count(squashed).inverted == 0
    assert counter.count(squashed, threshold=0.1).inverted == 1


def test_rest_must_be_positive():
    with pytest.raises(ValueError):
        InvertedTetCounter(UNIT, TET[:, [0, 2, 1, 3]])


def test_one_vertex_pushed_through_a_mesh():
    mesh = tet_box((3, 3, 3), 0.01)
    counter = InvertedTetCounter(mesh.verts, mesh.tets)
    assert counter.count(mesh.verts).inverted == 0
    moved = mesh.verts.copy()
    corner = int(np.argmin(np.linalg.norm(moved - moved.max(0), axis=1)))
    moved[corner] -= 0.025                    # drag one corner deep inside
    volume = signed_volumes(moved, mesh.tets)
    expected = int((volume <= 0).sum())
    assert expected >= 1
    report = counter.count(moved)
    assert report.inverted == expected
    assert report.worst_tet == int(np.argmin(volume / signed_volumes(mesh.verts, mesh.tets)))
    assert corner in mesh.tets[report.worst_tet]


def test_rigid_motion_and_mirror():
    mesh = tet_ball(0.1, levels=2)
    counter = InvertedTetCounter(mesh.verts, mesh.tets)
    angle = 0.7
    rot = np.array([[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]])
    assert counter.count(mesh.verts @ rot.T + [1, 2, 3]).inverted == 0
    assert counter.count(1.7 * mesh.verts).min_j == pytest.approx(1.7**3)
    mirrored = mesh.verts * [1, 1, -1]
    assert counter.count(mirrored).inverted == mesh.num_tets


def test_active_mask_and_nan():
    mesh = tet_box((2, 2, 2), 0.01)
    counter = InvertedTetCounter(mesh.verts, mesh.tets)
    mirrored = mesh.verts * [1, 1, -1]
    active = np.zeros(mesh.num_tets, dtype=bool)
    active[:5] = True
    report = counter.count(mirrored, active=active)
    assert (report.inverted, report.active_tets) == (5, 5)
    assert counter.count(mirrored, active=np.zeros(mesh.num_tets, dtype=bool)).active_tets == 0
    broken = mesh.verts.copy()
    broken[0, 0] = np.nan
    report = counter.count(broken)
    assert report.inverted >= 1 and np.isnan(report.min_j)   # a NaN tet is never "fine"


@pytest.mark.gpu
def test_torch_matches_numpy():
    import torch

    mesh = tet_ball(0.1, levels=2)
    rng = np.random.default_rng(3)
    noisy = mesh.verts + rng.normal(0, 0.012, mesh.verts.shape)
    counter = InvertedTetCounter(mesh.verts, mesh.tets)
    expected = counter.count(noisy.astype(np.float32).astype(np.float64))
    assert expected.inverted > 0
    for device in ("cpu", "cuda"):
        got = counter.count(torch.as_tensor(noisy, dtype=torch.float32, device=device))
        assert got.inverted == expected.inverted
        assert got.worst_tet == expected.worst_tet
        assert got.min_j == pytest.approx(expected.min_j, rel=1e-3, abs=1e-4)
    active = rng.random(mesh.num_tets) > 0.5
    got = counter.count(torch.as_tensor(noisy, dtype=torch.float32, device="cuda"),
                        active=torch.as_tensor(active, device="cuda"))
    assert got.inverted == counter.count(noisy.astype(np.float32).astype(np.float64), active=active).inverted
