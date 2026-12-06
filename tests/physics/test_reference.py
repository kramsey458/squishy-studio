"""Tool 4: reference rollout driver, K_ref search, one-frame error, statistics.

The GPU tests use a small procedural scene: a 309-vertex egg dropped 0.3 m.
"""
import numpy as np
import pytest

from physics import reference as R
from physics.scenes import drop_scene, placeholder_buddy
from physics.sim import FRAME_DT, SimSettings

BASE = SimSettings()


# ----- pure NumPy parts ----------------------------------------------------

def test_reference_settings_and_constants():
    ref = R.reference_settings(BASE.with_(dt=1 / 120, iterations=7, young_modulus=25e3), 240)
    assert ref.dt == pytest.approx(1 / 300) and ref.iterations == 240
    assert ref.young_modulus == 25e3                     # physics is not touched
    assert (R.K_REF_START, R.K_REF_TOLERANCE, R.ONE_FRAME_LIMIT) == (60, 0.3e-3, 3.0e-3)


def test_settings_formulas():
    s = SimSettings(dt=1 / 300, iterations=15, query_radius=0.005, dat_gamma=0.85, predictor_gravity=True)
    assert s.refresh_speed == pytest.approx(0.6375)              # fact 4: 0.64 m/s
    assert s.v_max == pytest.approx(23 * 0.6375)
    assert s.with_(predictor_gravity=False).v_max == pytest.approx(16 * 0.6375)
    assert s.substeps() == 5 and s.with_(dt=1 / 180).substeps() == 3 and s.with_(dt=1 / 120).substeps() == 2
    with pytest.raises(ValueError):
        s.with_(dt=1 / 250).substeps()
    assert s.key() == SimSettings().key() != s.with_(iterations=16).key()


def test_rms_difference():
    a = np.zeros((4, 3))
    b = np.zeros((4, 3))
    b[0] = [0.003, 0.004, 0.0]                           # one vertex 5 mm away
    assert R.rms_difference(a, b) == pytest.approx(0.005 / 2.0)
    assert R.rms_difference(a, a) == 0.0


def synthetic_drop(rest=0.2, amplitude=0.05, tau=0.2, frames=240, period=0.15):
    """A point cloud that falls, hits the floor at t = 0.5 s and rings down."""
    times = np.arange(frames) * FRAME_DT
    centroid = np.where(times < 0.5, rest + 2.0 * (0.5 - times), 0.0)
    after = times >= 0.5
    ring = -amplitude * np.exp(-(times - 0.5) / tau) * np.cos(2 * np.pi * (times - 0.5) / period)
    centroid = np.where(after, rest + ring, centroid)
    offsets = np.array([-rest, 0.0, rest])               # three vertices: bottom, middle, top
    positions = np.zeros((frames, 3, 3))
    positions[:, :, 1] = centroid[:, None] + offsets[None, :]
    return positions, times


def test_trajectory_statistics_on_a_known_signal():
    positions, times = synthetic_drop()
    stats = R.trajectory_statistics(positions, times)
    assert stats["resting_height"] == pytest.approx(0.4)
    assert stats["resting_centroid"] == pytest.approx(0.2, abs=1e-4)
    assert stats["first_contact_time"] == pytest.approx(0.5, abs=FRAME_DT)
    # Lowest point at the impact (rest - amplitude), next peak half a period later.
    expected_bounce = 0.05 + 0.05 * np.exp(-0.075 / 0.2)
    assert stats["first_bounce_height"] == pytest.approx(expected_bounce, rel=0.05)
    # The envelope falls to 10% after tau * ln(10) = 0.46 s.
    assert stats["wobble_decay_time"] == pytest.approx(0.2 * np.log(10.0), abs=0.08)
    assert stats["settled"]


def test_statistics_without_contact_or_without_settling():
    positions, times = synthetic_drop()
    high = positions.copy()
    high[:, :, 1] += 1.0                                 # never reaches the floor
    stats = R.trajectory_statistics(high, times)
    assert stats["first_contact_time"] is None and stats["first_bounce_height"] is None
    short, short_times = positions[:40], times[:40]      # stops while still ringing
    assert R.trajectory_statistics(short, short_times)["wobble_decay_time"] is None


def test_compare_statistics_is_strict_by_default():
    ref = {"first_bounce_height": 0.10, "wobble_decay_time": 0.50, "resting_height": 0.40}
    assert R.compare_statistics(dict(ref), ref)["passed"]
    near = {"first_bounce_height": 0.119, "wobble_decay_time": 0.41, "resting_height": 0.33}
    assert R.compare_statistics(near, ref)["passed"]
    for key, value in (("first_bounce_height", 0.121), ("wobble_decay_time", 0.39), ("resting_height", 0.49)):
        result = R.compare_statistics(dict(ref, **{key: value}), ref)
        assert not result["passed"] and not result["statistics"][key]["passed"]
    # A missing value fails unless it is missing on both sides.
    assert not R.compare_statistics(dict(ref, wobble_decay_time=None), ref)["passed"]
    assert R.compare_statistics(dict(ref, wobble_decay_time=None), dict(ref, wobble_decay_time=None))["passed"]
    # Tiny values: strict by default, slack only when the caller asks for it.
    tiny_ref = dict(ref, first_bounce_height=0.001)
    tiny = dict(ref, first_bounce_height=0.002)
    assert not R.compare_statistics(tiny, tiny_ref)["passed"]
    assert R.compare_statistics(tiny, tiny_ref, floors={"first_bounce_height": 0.002})["passed"]


def test_sample_states_is_seeded_and_skips_the_last_frame():
    frames, verts = 50, 4
    rollout = R.Rollout("s", {}, np.arange(frames) * FRAME_DT, np.zeros((frames, verts, 3), np.float32),
                        np.zeros((frames, verts, 3), np.float32))
    first = [s["frame"] for s in R.sample_states(rollout, 10, seed=3)]
    assert first == [s["frame"] for s in R.sample_states(rollout, 10, seed=3)]
    assert first != [s["frame"] for s in R.sample_states(rollout, 10, seed=4)]
    assert first == sorted(set(first)) and max(first) < frames - 1 and len(first) == 10
    everything = R.sample_states(rollout, 500)
    assert [s["frame"] for s in everything] == list(range(frames - 1))
    assert everything[7]["time"] == pytest.approx(7 * FRAME_DT)


# ----- GPU parts -------------------------------------------------------------

@pytest.fixture(scope="module")
def small():
    """Scene, a K = 60 reference rollout and eight states sampled from it."""
    scene = drop_scene(placeholder_buddy(2), height=0.3, duration=1.0)
    rollout = R.run_rollout(scene, R.reference_settings(BASE, 60))
    states = R.sample_states(rollout, 8, seed=1)
    return scene, rollout, states


@pytest.mark.gpu
def test_reference_rollout(small, tmp_path):
    scene, rollout, states = small
    assert rollout.finite and rollout.frames == 61
    assert rollout.positions.shape == (61, scene.mesh.num_verts, 3) == rollout.velocity.shape
    assert rollout.times[-1] == pytest.approx(1.0)
    assert rollout.settings["dt"] == pytest.approx(1 / 300) and rollout.settings["iterations"] == 60
    # Frame 0 is the start state, in the mesh's own vertex order.
    assert rollout.positions[0] == pytest.approx(scene.positions, abs=1e-6)
    # Free fall for the first frames: implicit Euler, y0 - g t (t + dt) / 2.
    t = rollout.times[5]
    fall = scene.positions[:, 1].mean() - rollout.positions[5][:, 1].mean()
    assert fall == pytest.approx(0.5 * 9.81 * t * (t + 1 / 300), abs=2e-4)
    # It lands and stays above the floor.
    stats = R.trajectory_statistics(rollout.positions, rollout.times)
    assert stats["first_contact_time"] == pytest.approx(0.25, abs=0.035)
    # This 309-vertex mesh is coarse: it sinks 13 mm at the impact even at K = 60
    # (measured). The depth gate belongs to step 2 and to the real mesh.
    assert rollout.positions[:, :, 1].min() > -0.02
    # Round trip through the cache format.
    path = R.save_rollout(rollout, tmp_path / "ref" / "small.npz")
    loaded = R.load_rollout(path)
    assert (loaded.positions == rollout.positions).all() and (loaded.velocity == rollout.velocity).all()
    assert loaded.scene == rollout.scene and loaded.settings == rollout.settings and loaded.finite


@pytest.mark.gpu
def test_k_ref_search_and_one_frame_error(small):
    scene, rollout, states = small
    lines = []
    search = R.find_k_ref(scene, BASE, states, k_max=960, log=lines.append)
    assert search["converged"] and search["k_ref"] >= 60
    assert len(lines) == len(search["history"]) >= 1
    last = search["history"][-1]
    assert last["k"] == search["k_ref"] and last["k_doubled"] == 2 * search["k_ref"]
    assert last["rms_max"] < R.K_REF_TOLERANCE
    for row in search["history"][:-1]:                   # every earlier doubling was not enough
        assert row["rms_max"] >= R.K_REF_TOLERANCE

    reference = R.reference_settings(BASE, search["k_ref"])
    ref_results = R.one_frame_results(scene, reference, states)
    assert ref_results.shape == (len(states), scene.mesh.num_verts, 3)

    # The reference against itself: only GPU scatter-order noise is left.
    same = R.one_frame_error(scene, reference, reference, states, reference_results=ref_results)
    assert same["passed"] and same["rms_max"] < 0.05e-3

    # Fewer iterations are worse, and two iterations fail the 3 mm gate.
    errors = {k: R.one_frame_error(scene, BASE.with_(iterations=k), reference, states,
                                   reference_results=ref_results) for k in (2, 15, 60)}
    assert errors[2]["rms_max"] > errors[15]["rms_max"] > errors[60]["rms_max"]
    assert not errors[2]["passed"] and errors[2]["rms_max"] > R.ONE_FRAME_LIMIT
    assert errors[15]["passed"] and errors[15]["rms_max"] < 1.0e-3
    assert errors[15]["states"] == len(states) == len(errors[15]["rms"])
    assert errors[2]["worst_state"] == int(np.argmax(errors[2]["rms"]))
    assert errors[2]["rms_pooled"] <= errors[2]["rms_max"]

    # Another time step is a valid candidate too: 1/120 s, two substeps a frame.
    coarse = R.one_frame_error(scene, BASE.with_(dt=1 / 120, iterations=30), reference, states,
                               reference_results=ref_results)
    assert coarse["finite"] and coarse["rms_max"] > same["rms_max"]


@pytest.mark.gpu
def test_k_ref_search_reports_no_convergence(small):
    scene, rollout, states = small
    # An impossible tolerance: the search must stop at k_max and say so.
    search = R.find_k_ref(scene, BASE, states[:2], tolerance=0.0, k_max=120)
    assert not search["converged"] and search["k_ref"] == 240
    assert [row["k"] for row in search["history"]] == [60, 120]


@pytest.mark.gpu
def test_cold_and_warm_start_both_run(small):
    scene, rollout, states = small
    reference = R.reference_settings(BASE, 60)
    warm = R.one_frame_results(scene, BASE, states[:3], warm_frames=1)
    cold = R.one_frame_results(scene, BASE, states[:3], warm_frames=0)
    ref = R.one_frame_results(scene, reference, states[:3])
    for result in (warm, cold):
        assert np.isfinite(result).all()
        assert max(R.rms_difference(a, b) for a, b in zip(result, ref)) < R.ONE_FRAME_LIMIT
