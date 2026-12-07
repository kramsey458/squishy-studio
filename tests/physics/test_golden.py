"""The golden rollout: the released squishy-ball example (fact 17), DAT on,
CUDA graph on. Stored metrics are in tests/physics/golden/. They were made by
``python scripts/golden_rollout.py --source all --repeat 3 --write``.

These tests also guard the environment: the pinned versions of fact 19 and
the vendored checkpoint.
"""
import hashlib
import sys

import pytest

from physics import golden, paths

CHECKPOINT_SHA256 = "2be06733c735120e89ad008b1a79e216290a3026db9b83d5cb6389e06b3c498f"


def wide_tolerances(*names):
    """Default limits, widened to three times the spread measured over
    repeated runs of the stored variants (the authors' ball crumples
    chaotically, so its final shape differs a little from run to run)."""
    limits = dict(golden.TOLERANCES)
    for name in names:
        spread = golden.load_golden(name)["spread"]
        for key in limits:
            if key != "freefall_rms_error":
                limits[key] = max(limits[key], 3.0 * spread.get(key, 0.0))
    # The authors' ball is not a plain solid, and its vertex mean is not its
    # centre of mass: the free-fall check is loose there (measured 3.6 mm).
    limits["freefall_rms_error"] = 6.0e-3
    return limits


def test_vendored_release_is_intact():
    nedo = paths.nedo_root()
    assert (nedo / "LICENSE").exists() and (nedo / "PATCHES.md").exists()
    assert not (nedo / ".git").exists()
    digest = hashlib.sha256(paths.checkpoint_path().read_bytes()).hexdigest()
    assert digest == CHECKPOINT_SHA256
    assert not (nedo.parent / "nedo-examples").exists()          # example data never in the repo


def test_vendored_files_match_the_manifest():
    """Every vendored file is byte-identical to the pinned upstream commit
    (``scripts/verify_vendor.py``; the manifest was written from a clone)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("verify_vendor", paths.repo_root() / "scripts" / "verify_vendor.py")
    verify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify)
    manifest = verify.read_manifest()
    assert len(manifest) == 54 and verify.COMMIT.startswith("d858433")
    assert verify.check(manifest, verify.vendored_hashes()) == []
    assert manifest["checkpoints/2026-12-05.pt"] == CHECKPOINT_SHA256
    # The check does see a change.
    changed = dict(verify.vendored_hashes(), **{"nedo/config.py": "0" * 64})
    assert verify.check(manifest, changed) == ["changed: nedo/config.py"]


def test_environment_is_the_authors_pin():
    import numpy
    import torch
    import warp

    assert sys.version_info[:3] == (3, 14, 8)
    assert torch.__version__ == "2.14.1+cu126"
    assert numpy.__version__ == "2.5.3"
    assert warp.__version__.split("+")[0] == "1.18.0"


def test_settings_are_the_released_ones():
    s = golden.SQUISHY_BALL_SETTINGS
    assert (s.young_modulus, s.poisson_ratio, s.density) == (100000.0, 0.4, 1000.0)
    assert s.dt == pytest.approx(1 / 300) and s.iterations == 15
    assert s.dat and s.cuda_graph and s.predictor_gravity and s.reuse_contacts
    assert s.query_radius == 0.005 and s.dat_gamma == 0.85
    # The golden scene keeps the upstream floor of the step scale (third_party/nedo/PATCHES.md). The stored
    # settings are older than that field.
    assert s.step_scale_floor is None and not s.comoving
    for name in ("squishy_ball_procedural", "squishy_ball_infer", "squishy_ball_released"):
        stored = golden.load_golden(name)["settings"]              # written before these settings existed
        added = {"step_scale_floor": None, "comoving": False, "frame_velocity": "mean", "grid_side": 64,
                 "grid_sort": "stable", "hard_room": False, "tet_dat": False,
                 "predictor_rounds": 8, "predictor_progress": False}
        assert {**added, **stored} == s.to_dict()


def test_metrics_and_compare_helpers():
    stored = golden.load_golden("squishy_ball_procedural")
    assert golden.compare_metrics(stored, stored) == []
    moved = dict(stored, final_centroid_y=stored["final_centroid_y"] + 0.01)
    assert any("final_centroid_y" in line for line in golden.compare_metrics(moved, stored))
    assert golden.compare_metrics({"finite": False}, stored) == ["rollout is not finite"]


@pytest.mark.gpu
def test_procedural_ball_reproduces():
    from tools.intersections import IntersectionCounter
    from tools.inverted_tets import InvertedTetCounter

    scene = golden.squishy_ball_scene("procedural")
    run = golden.run_scene(scene)
    metrics = golden.trajectory_metrics(run["positions"], run["times"])
    assert golden.compare_metrics(metrics, golden.load_golden("squishy_ball_procedural")) == []
    sim = run["sim"]
    assert IntersectionCounter(sim.surface_faces, sim.num_verts).count(sim.positions) == 0
    assert InvertedTetCounter(scene.mesh.verts, sim.tets).count(sim.positions).inverted == 0


needs_data = pytest.mark.skipif(not golden.released_ball_path().exists(),
                                reason="the authors' example data is not in the cache folder")


@pytest.mark.gpu
@pytest.mark.slow
@needs_data
def test_released_example_reproduces():
    """The unmodified vendored infer.py on examples/configs/squishy-ball.yaml."""
    stored = golden.load_golden("squishy_ball_infer")
    assert golden.file_sha256(golden.released_ball_path()) == stored["mesh_sha256"]
    run = golden.run_released_example(paths.cache_dir() / "golden" / "pytest-infer")
    assert run["result"]["status"] == "complete" and run["result"]["steps"] == 1200
    metrics = golden.trajectory_metrics(run["positions"], run["times"])
    assert golden.compare_metrics(metrics, stored, wide_tolerances("squishy_ball_infer")) == []


@pytest.mark.gpu
@pytest.mark.slow
@needs_data
def test_wrapper_matches_the_released_example():
    """physics.sim.Sim on the same scene gives what infer.py gives."""
    run = golden.run_scene(golden.squishy_ball_scene("released"))
    metrics = golden.trajectory_metrics(run["positions"], run["times"])
    limits = wide_tolerances("squishy_ball_infer", "squishy_ball_released")
    assert golden.compare_metrics(metrics, golden.load_golden("squishy_ball_infer"), limits) == []
