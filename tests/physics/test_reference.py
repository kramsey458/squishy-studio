"""Tool 4: reference rollout driver, K_ref search, one-frame error, statistics.

The GPU tests use a small procedural scene: a 309-vertex egg dropped 0.3 m.
"""
import numpy as np
import pytest

from physics import reference as R
from physics.scenes import drop_scene, placeholder_buddy
from physics.sim import FRAME_DT, Sim, SimSettings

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
    ref = {"first_bounce_height": 0.10, "wobble_decay_time": 0.50, "resting_height": 0.40, "settled": True}
    assert R.compare_statistics(dict(ref), ref)["passed"]
    near = {"first_bounce_height": 0.119, "wobble_decay_time": 0.41, "resting_height": 0.33}
    assert R.compare_statistics(near, ref)["passed"]
    for key, value in (("first_bounce_height", 0.121), ("wobble_decay_time", 0.39), ("resting_height", 0.49)):
        result = R.compare_statistics(dict(ref, **{key: value}), ref)
        assert not result["passed"] and not result["statistics"][key]["passed"]
    # A missing value fails, also when it is missing on both sides: nothing was compared (review S4).
    assert not R.compare_statistics(dict(ref, wobble_decay_time=None), ref)["passed"]
    assert not R.compare_statistics(dict(ref, wobble_decay_time=None), dict(ref, wobble_decay_time=None))["passed"]
    # A reference that did not come to rest has no resting values to compare with.
    assert not R.compare_statistics(dict(ref), dict(ref, settled=False))["passed"]
    assert not R.compare_statistics(dict(ref), {k: v for k, v in ref.items() if k != "settled"})["passed"]
    assert R.compare_statistics(dict(ref), dict(ref, settled=False), require_settled=False)["passed"]
    # Tiny values: strict by default, slack only when the caller asks for it.
    tiny_ref = dict(ref, first_bounce_height=0.001)
    tiny = dict(ref, first_bounce_height=0.002)
    assert not R.compare_statistics(tiny, tiny_ref)["passed"]
    assert R.compare_statistics(tiny, tiny_ref, floors={"first_bounce_height": 0.002})["passed"]


def test_first_bounce_is_measured_from_the_first_squash():
    """Review M4: a body that comes to rest LOWER than its first squash (it
    slumps or falls over later). The lowest centroid of the rest of the run is
    then near the end, and a bounce measured from there is noise."""
    times = np.arange(0, 3.0, FRAME_DT)
    centroid = np.empty_like(times)
    fall = times < 0.5
    centroid[fall] = 0.20 + 0.5 * 9.81 * (0.5 - times[fall]) ** 2
    after = times[~fall] - 0.5
    # First squash at 0.17, bounce to 0.22, then a slow sag to a rest at 0.15.
    bounce = 0.17 + 0.05 * np.sin(np.pi * np.clip(after / 0.3, 0.0, 1.0)) ** 2
    sag = 0.02 * np.clip((after - 0.3) / 1.0, 0.0, 1.0)
    centroid[~fall] = bounce - sag
    positions = np.zeros((len(times), 3, 3))
    positions[:, :, 1] = centroid[:, None] + np.array([-0.17, 0.0, 0.17])[None, :]
    stats = R.trajectory_statistics(positions, times)
    assert stats["resting_centroid"] == pytest.approx(0.15, abs=1e-3)          # below the first squash
    assert stats["first_squash_time"] == pytest.approx(0.5, abs=2 * FRAME_DT)
    assert stats["first_bounce_height"] == pytest.approx(0.05, abs=0.004)       # not about zero


def test_sample_states_gives_the_count_asked_for_and_the_frame_before():
    """Review S6 and S1."""
    frames, verts = 121, 4
    positions = np.zeros((frames, verts, 3), np.float32)
    positions[:, :, 0] = np.arange(frames)[:, None]                             # frame number in x
    rollout = R.Rollout("s", {}, np.arange(frames) * FRAME_DT, positions, np.zeros_like(positions))
    for seed in range(40):                                                      # bins that collide are topped up
        states = R.sample_states(rollout, 70, seed=seed)
        picked = [s["frame"] for s in states]
        assert len(picked) == 70 == len(set(picked)) and picked == sorted(picked) and max(picked) < frames - 1
    extra = R.sample_states(rollout, 10, seed=0, extra_frames=[3, 4, 119, 120, 500])
    picked = [s["frame"] for s in extra]
    assert {3, 4, 119} <= set(picked) and 120 not in picked and 500 not in picked     # the last frame has no next
    assert 10 <= len(picked) <= 13 and len(picked) == len(set(picked))
    for state in extra:
        if state["frame"] == 0:
            assert state["previous"] is None
        else:                                                                   # the state of the frame before
            assert state["previous"]["positions"][0, 0] == state["frame"] - 1
            assert state["previous"]["time"] == pytest.approx((state["frame"] - 1) * FRAME_DT)
    assert R.sample_states(rollout, 5, seed=0)[0]["frame"] >= 0
    assert R.states_of_frames(rollout, [0])[0]["previous"] is None


def test_impact_frames_are_found():
    """Review M2: the frames around an impact are always part of the K_ref search."""
    frames, verts = 90, 5
    velocity = np.zeros((frames, verts, 3), np.float32)
    velocity[:30, :, 1] = -3.0                                                  # falls
    velocity[30:33, :, 1] = [[4.0], [-2.0], [1.0]]                              # the impact: frames 29 to 32
    positions = np.zeros((frames, verts, 3), np.float32)
    rollout = R.Rollout("s", {}, np.arange(frames) * FRAME_DT, positions, velocity)
    found = R.impact_frames(rollout)
    assert found == [29, 30, 31, 32]
    # With a collider, the frame of the deepest penetration and the one before it are added.
    from physics.scenes import drop_scene, placeholder_buddy

    mesh = placeholder_buddy(1)
    scene = drop_scene(mesh, height=0.5)
    positions = np.repeat(scene.positions[None].astype(np.float32), 20, axis=0)
    positions[12, :, 1] -= 0.52                                                 # 2 cm into the floor at frame 12
    rollout = R.Rollout("s", {}, np.arange(20) * FRAME_DT, positions, np.zeros_like(positions))
    assert {11, 12} <= set(R.impact_frames(rollout, scene))


def test_first_contact_frames_hold_the_whole_episode():
    """Step 2 review M2: the states of a reference hold every frame of the
    first contact episode, from the frame before the contact to 10 after."""
    from physics.scenes import drop_scene, placeholder_buddy, proxy_scene, throw_scene
    from physics.sim import SimSettings

    mesh = placeholder_buddy(1)
    # A drop: the body is 0.5 m up, comes within 4 mm of the floor at frame 12, and stays there.
    scene = drop_scene(mesh, height=0.5)
    positions = np.repeat(scene.positions[None].astype(np.float32), 40, axis=0)
    positions[12:, :, 1] -= 0.498
    rollout = R.Rollout("s", {}, np.arange(40) * FRAME_DT, positions, np.zeros_like(positions))
    assert R.first_contact_frames(rollout, scene) == list(range(11, 23))
    assert R.first_contact_frames(rollout, scene, after=3) == [11, 12, 13, 14, 15]
    states = R.sample_states(rollout, 5, seed=0, extra_frames=R.first_contact_frames(rollout, scene))
    assert set(range(11, 23)) <= {s["frame"] for s in states}
    # Near the end of the rollout the last frame is left out (nothing follows it).
    assert R.first_contact_frames(R.Rollout("s", {}, rollout.times[:16], positions[:16], positions[:16] * 0), scene) \
        == [11, 12, 13, 14]
    # No contact, no collider, no scene: nothing.
    flying = np.repeat(scene.positions[None].astype(np.float32), 40, axis=0)
    assert R.first_contact_frames(R.Rollout("s", {}, rollout.times, flying, flying * 0), scene) == []
    assert R.first_contact_frames(rollout, None) == []
    # A throw: the first wall that the body reaches, among six parts.
    scene = throw_scene(mesh, 6.0)
    positions = np.repeat(scene.positions[None].astype(np.float32), 30, axis=0)
    positions[:, :, 0] += (np.arange(30) * 0.12)[:, None]                       # 7.2 m/s along x
    hit = next(i for i in range(30) if positions[i, :, 0].max() > 1.2 - 0.004)  # the +x wall is at 1.2 m
    rollout = R.Rollout("s", {}, np.arange(30) * FRAME_DT, positions, np.zeros_like(positions))
    found = R.first_contact_frames(rollout, scene)
    assert found[0] == hit - 1 and found[-1] == min(hit + 10, 28)
    # A squash: the body lies on the floor from the start, so the floor is no "first contact". The plate is.
    scene = proxy_scene("T2", mesh, SimSettings())
    positions = np.repeat(scene.positions[None].astype(np.float32), 240, axis=0)
    rollout = R.Rollout("s", {}, np.arange(240) * FRAME_DT, positions, np.zeros_like(positions))
    found = R.first_contact_frames(rollout, scene)
    assert found and found[0] > 0 and len(found) == 12
    plate = next(c for c in scene.colliders if c.name == "plate")
    low = np.asarray(plate.vertices)[:, 1].min() + plate.offset_at(rollout.times[found[1]])[1]
    assert low - positions[0, :, 1].max() < 0.004                               # the plate has come down to the body


def test_step_scale_divergence_rule():
    """Review S3: "no step-size divergence" as a rule on the optimizer's step scale."""
    steady = np.full(180, 1.0e-4)
    assert not R.step_scale_divergence(steady)["diverged"]
    bump = steady.copy()
    bump[40:50] = 5.0e-4                                                        # an impact early in the run
    assert not R.step_scale_divergence(bump)["diverged"]
    late = steady.copy()
    late[-25:] = 2.5e-4                                                         # more than 2 x the median at the end
    assert R.step_scale_divergence(late)["diverged"]
    # The scale after a frame is noisy: spikes in the last window are no divergence (measured on Boop, T3).
    noisy = steady.copy()
    noisy[-25::5] = 4.4e-4                                                      # the largest ratio of a healthy run: 4.46
    result = R.step_scale_divergence(noisy)
    assert not result["diverged"] and result["last_max_rule"]                   # the review's rule would fail it
    runaway = steady.copy()
    runaway[90] = 0.2                                                           # a step scale of 0.2 m (limit 0.1 m)
    assert R.step_scale_divergence(runaway)["diverged"]
    healthy_peak = steady.copy()
    healthy_peak[90] = 0.0114                                                   # the largest value of a healthy run
    assert not R.step_scale_divergence(healthy_peak)["diverged"]
    # Step 2 review S3: a rise by 1.6 x a frame that begins 14 frames before the end. The median of the last
    # 0.5 s does not move, 14 frames are fewer than 30, and the value stays below 0.1 m.
    late_rise = steady.copy()
    late_rise[-14:] = 1.0e-4 * 1.6 ** np.arange(1, 15)
    result = R.step_scale_divergence(late_rise)
    assert late_rise.max() < 0.1 and result["last_median"] == pytest.approx(1.0e-4) and result["longest_rise"] == 14
    assert result["diverged"] and "largest value" in result["reason"]
    creeping = 1.0e-4 * (1.0 + 0.004 * np.arange(180))
    creeping[:100] = 1.0e-4
    result = R.step_scale_divergence(creeping)                                  # rises 79 frames in a row
    assert result["diverged"] and result["longest_rise"] >= 30
    assert R.step_scale_divergence(np.array([1e-4, np.nan]))["diverged"]
    assert not R.step_scale_divergence([])["diverged"]


def test_launch_speed_held():
    times = np.arange(3) * FRAME_DT
    positions = np.zeros((3, 4, 3))
    positions[1, :, 0] = 8.5 * FRAME_DT                                         # moved at 8.5 m/s
    assert R.launch_speed_held(positions, times, 8.5)["held"]
    positions[1, :, 0] = 6.0 * FRAME_DT                                         # the solver could not keep up
    held = R.launch_speed_held(positions, times, 8.5)
    assert not held["held"] and held["speed_first_frame"] == pytest.approx(6.0)
    # Damping of the settings is physics, not a fault: exp(-8 / 60) takes 12% off.
    positions[1, :, 0] = 8.5 * np.exp(-8.0 * FRAME_DT) * FRAME_DT
    assert not R.launch_speed_held(positions, times, 8.5)["held"]
    assert R.launch_speed_held(positions, times, 8.5, damping_rate=8.0)["held"]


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

    # Fewer iterations are worse.
    errors = {k: R.one_frame_error(scene, BASE.with_(iterations=k), reference, states,
                                   reference_results=ref_results) for k in (2, 15, 60)}
    assert errors[2]["rms_max"] > errors[15]["rms_max"] > errors[60]["rms_max"]
    assert errors[2]["rms_max"] > 1.0e-3
    assert errors[15]["passed"] and errors[15]["rms_max"] < 1.0e-3
    # The gate is strict: one state more than 3 mm off fails it, whatever the others do.
    off = ref_results.copy()
    off[3, :, 0] += 3.5e-3
    failed = R.one_frame_error(scene, reference, reference, states, reference_results=off)
    assert not failed["passed"] and failed["worst_state"] == 3 and failed["rms_max"] == pytest.approx(3.5e-3, abs=1e-4)
    assert failed["passed_pooled"]                       # the pooled value would have let it through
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
    # An impossible tolerance: the search must stop at k_max and say so. It makes
    # no run above k_max (review M2 d): the last K that ran is 120.
    search = R.find_k_ref(scene, BASE, states[:2], tolerance=0.0, k_max=120)
    assert not search["converged"] and search["k_ref"] == 120
    assert [(row["k"], row["k_doubled"]) for row in search["history"]] == [(60, 120)]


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


@pytest.mark.gpu
def test_warm_start_comes_from_the_frame_before(small):
    """Review S1: the history is that of play. One frame from the reference
    state before, then the sampled state: the reference then repeats its own
    rollout, which a history made from the measured frame itself does not."""
    scene, rollout, states = small
    reference = R.reference_settings(BASE, 60)
    sim = Sim(scene, reference)
    later = [s for s in states if s["frame"] >= 20][:3]              # in contact
    assert later and all(s["previous"] is not None for s in later)
    for state in later:
        result = R._advance_one_frame(sim, state, 1, FRAME_DT)
        assert R.rms_difference(result, rollout.positions[state["frame"] + 1]) < 0.1e-3
    # Frame 0 has no frame before it: warm and cold are the same there.
    start = R.states_of_frames(rollout, [0])
    assert R.rms_difference(R.one_frame_results(scene, BASE, start, warm_frames=1, sim=sim)[0],
                            R.one_frame_results(scene, BASE, start, warm_frames=0, sim=sim)[0]) < 0.05e-3


@pytest.mark.gpu
def test_substep_hook_sees_every_substep(small):
    """Review M1: checks run after every substep, not only at frame ends."""
    scene, rollout, states = small
    seen = []
    again = R.run_rollout(scene, BASE, frames=4, on_substep=lambda sim, frame, substep: seen.append(
        (frame, substep, sim.step_index)))
    assert seen == [(f, s, (f - 1) * 5 + s + 1) for f in range(1, 5) for s in range(5)]
    assert again.frames == 5 and len(again.meta["step_scale"]) == 4
    with pytest.raises(ValueError, match="one substep at a time"):
        from tools.frame_timer import FrameTimer

        R.run_rollout(scene, BASE, frames=1, timer=FrameTimer(), on_substep=lambda *a: None)
