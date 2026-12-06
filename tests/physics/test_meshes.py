"""Procedural meshes, mesh checks and the Boop loader (interchange format)."""
import json

import numpy as np
import pytest

from physics.meshes import (
    TetMesh, boundary_faces, load_boop, load_tet_mesh, mesh_report, save_tet_mesh, tet_ball, tet_box,
)
from physics.paths import repo_root
from tools.inverted_tets import signed_volumes


def test_box():
    mesh = tet_box((4, 3, 2), 0.05)
    report = mesh_report(mesh.verts, mesh.tets)
    assert report.ok
    assert (report.num_verts, report.num_tets) == (5 * 4 * 3, 6 * 24)
    assert report.volume == pytest.approx(0.2 * 0.15 * 0.1)
    assert report.num_surface_faces == 2 * 2 * (12 + 8 + 6)


@pytest.mark.parametrize("levels, verts, tets", [(1, 55, 160), (2, 309, 1280), (3, 2057, 10240)])
def test_ball(levels, verts, tets):
    mesh = tet_ball(0.15, levels=levels)
    report = mesh_report(mesh.verts, mesh.tets)
    assert report.ok
    assert (report.num_verts, report.num_tets) == (verts, tets)
    radius = np.linalg.norm(mesh.verts, axis=1)
    assert radius.max() == pytest.approx(0.15)
    surface = np.unique(boundary_faces(mesh.tets))
    assert np.allclose(radius[surface], 0.15)
    assert sorted(mesh.vertex_sets["surface"].tolist()) == surface.tolist()
    assert 0.85 * 4 / 3 * np.pi * 0.15**3 < report.volume < 4 / 3 * np.pi * 0.15**3


def test_boundary_faces_point_outward():
    mesh = tet_ball(0.1, levels=2)
    faces = boundary_faces(mesh.tets)
    tri = mesh.verts[faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    assert (np.einsum("ij,ij->i", normal, tri.mean(1)) > 0).all()


def test_report_finds_defects():
    mesh = tet_box((2, 2, 2), 0.1)
    flipped = mesh.tets.copy()
    flipped[0] = flipped[0][[0, 2, 1, 3]]
    assert mesh_report(mesh.verts, flipped).inverted_tets == 1
    # Two boxes that touch at one vertex only: that vertex is not manifold.
    other = tet_box((1, 1, 1), 0.1, origin=(0.2, 0.2, 0.2))
    corner = int(np.argmin(np.linalg.norm(mesh.verts - 0.2, axis=1)))
    tets = other.tets + mesh.num_verts
    first = int(np.argmin(np.linalg.norm(other.verts - 0.2, axis=1)))
    tets[tets == first + mesh.num_verts] = corner
    verts = np.concatenate((mesh.verts, other.verts))
    report = mesh_report(verts, np.concatenate((mesh.tets, tets)))
    assert report.non_manifold_verts == 1 and report.unused_verts == 1 and not report.ok
    # Two separate boxes: two components.
    apart = tet_box((1, 1, 1), 0.1, origin=(1.0, 0.0, 0.0))
    report = mesh_report(np.concatenate((mesh.verts, apart.verts)),
                         np.concatenate((mesh.tets, apart.tets + mesh.num_verts)))
    assert report.components == 2 and not report.ok


def test_loader_round_trip(tmp_path):
    mesh = tet_ball(0.2, levels=2, center=(0.0, 0.2, 0.0), name="blob")
    mesh.vertex_sets["head"] = np.array([5, 6, 7])
    mesh.anchors["eye_left"] = {"tet": 3, "weights": [0.25, 0.25, 0.25, 0.25]}
    save_tet_mesh(mesh, tmp_path / "blob.npz")
    loaded = load_tet_mesh(tmp_path / "blob.npz")
    assert loaded.verts == pytest.approx(mesh.verts, abs=1e-7)
    assert (loaded.tets == mesh.tets).all()
    assert loaded.vertex_sets["head"].tolist() == [5, 6, 7]
    assert loaded.anchors["eye_left"]["tet"] == 3
    assert loaded.meta["flipped_tets"] == 0 and loaded.meta["dropped_verts"] == 0


def test_loader_flips_the_other_orientation(tmp_path):
    mesh = tet_box((2, 2, 2), 0.05)
    reversed_tets = mesh.tets[:, [0, 2, 1, 3]]               # every tet negative
    np.savez(tmp_path / "neg.npz", verts=mesh.verts.astype(np.float32), tets=reversed_tets.astype(np.int32))
    loaded = load_tet_mesh(tmp_path / "neg.npz")
    assert loaded.meta["flipped_tets"] == mesh.num_tets
    assert (signed_volumes(loaded.verts, loaded.tets) > 0).all()
    mixed = mesh.tets.copy()
    mixed[::3] = mixed[::3][:, [0, 2, 1, 3]]
    np.savez(tmp_path / "mixed.npz", verts=mesh.verts, tets=mixed)
    assert (signed_volumes(*[getattr(load_tet_mesh(tmp_path / "mixed.npz"), k) for k in ("verts", "tets")]) > 0).all()


def test_loader_drops_unused_vertices_and_remaps_sets(tmp_path):
    mesh = tet_box((1, 1, 1), 0.1)
    verts = np.concatenate(([[9.0, 9.0, 9.0]], mesh.verts))       # vertex 0 is unused
    np.savez(tmp_path / "pad.npz", verts=verts, tets=mesh.tets + 1)
    (tmp_path / "pad.json").write_text(json.dumps({"vertex_sets": {"feet": [0, 1, 8]}, "units": "m"}))
    loaded = load_tet_mesh(tmp_path / "pad.npz")
    assert loaded.num_verts == 8 and loaded.meta["dropped_verts"] == 1
    assert loaded.vertex_sets["feet"].tolist() == [0, 7]           # old 1 -> 0, old 8 -> 7, old 0 dropped
    assert loaded.meta["units"] == "m"


def test_loader_rejects_bad_files(tmp_path):
    mesh = tet_box((1, 1, 1), 0.1)
    bad = mesh.tets.copy()
    bad[0, 0] = 99
    np.savez(tmp_path / "range.npz", verts=mesh.verts, tets=bad)
    with pytest.raises(ValueError):
        load_tet_mesh(tmp_path / "range.npz")
    flat = mesh.verts.copy()
    flat[:, 2] = 0.0
    np.savez(tmp_path / "flat.npz", verts=flat, tets=mesh.tets)
    with pytest.raises(ValueError):
        load_tet_mesh(tmp_path / "flat.npz")


def test_transformed_keeps_orientation():
    mesh = tet_ball(0.1, levels=1)
    angle = np.radians(30.0)
    rot = np.array([[1, 0, 0], [0, np.cos(angle), -np.sin(angle)], [0, np.sin(angle), np.cos(angle)]])
    moved = mesh.transformed(scale=2.0, rotation=rot, translation=(0, 1, 0))
    assert moved.volume() == pytest.approx(8.0 * mesh.volume())
    assert isinstance(moved, TetMesh) and (moved.tets == mesh.tets).all()


def test_boop_asset_when_present():
    """The character mesh arrives from the asset pipeline. Check it when it is there."""
    path = repo_root() / "assets" / "boop" / "boop.npz"
    if not path.exists():
        pytest.skip("assets/boop/boop.npz is not in this checkout yet")
    mesh = load_boop()
    report = mesh_report(mesh.verts, mesh.tets)
    assert report.ok, report
    assert mesh.verts[:, 1].min() == pytest.approx(0.0, abs=2e-3)      # feet on y = 0
    assert 0.25 < report.extent[1] < 0.6                               # about 0.4 m tall
