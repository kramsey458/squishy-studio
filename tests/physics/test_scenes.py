"""Passive proxy scenes for T0 to T3 and the solver wrapper, on the placeholder mesh."""
import numpy as np
import pytest

from physics import reference as R
from physics import scenes as S
from physics.meshes import mesh_report
from physics.sim import Sim, SimSettings
from tools.frame_timer import FrameTimer
from tools.intersections import IntersectionCounter
from tools.inverted_tets import InvertedTetCounter

BASE = SimSettings()


def test_placeholder_buddy():
    mesh = S.placeholder_buddy()
    report = mesh_report(mesh.verts, mesh.tets)
    assert report.ok and report.num_verts == 2057
    assert report.extent == pytest.approx((0.3, 0.4, 0.3))
    assert mesh.verts[:, 1].min() == pytest.approx(0.0)


def test_room_is_six_separate_closed_boxes():
    parts = S.room_colliders()
    assert [p.name for p in parts] == ["floor", "ceiling", "wall-x-", "wall-x+", "wall-z-", "wall-z+"]
    inner_lo = np.array([-1.2, 0.0, -0.8])
    inner_hi = np.array([1.2, 1.5, 0.8])
    for part in parts:
        assert part.vertices.shape == (8, 3) and part.faces.shape == (12, 3)
        tri = part.vertices[part.faces]
        normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        assert (np.einsum("ij,ij->i", normal, tri.mean(1) - part.vertices.mean(0)) > 0).all()   # outward
        # No box reaches into the room.
        lo, hi = part.vertices.min(0), part.vertices.max(0)
        assert ((hi <= inner_lo + 1e-9) | (lo >= inner_hi - 1e-9)).any()
    assert S.collider_depth(np.array([[0.0, 0.7, 0.0], [1.19, 1.49, 0.79]]), type("X", (), {"colliders": parts})()) == 0.0


def test_smooth_step():
    assert (S.smooth_step(-1), S.smooth_step(0), S.smooth_step(1), S.smooth_step(2)) == (0.0, 0.0, 1.0, 1.0)
    assert S.smooth_step(0.5) == pytest.approx(0.5)
    xs = np.linspace(0, 1, 101)
    values = np.array([S.smooth_step(x) for x in xs])
    assert (np.diff(values) >= 0).all()
    assert np.max(np.diff(values) / np.diff(xs)) == pytest.approx(1.875, rel=0.01)


def test_scene_shapes_and_timelines():
    mesh = S.placeholder_buddy(2)
    t0 = S.proxy_scene("T0", mesh, BASE)
    t1 = S.proxy_scene("t1", mesh, BASE)
    assert t0.positions[:, 1].min() == pytest.approx(0.8) and t1.positions[:, 1].min() == pytest.approx(1.0)
    assert not t0.velocity.any() and len(t0.colliders) == 1

    t2 = S.proxy_scene("T2", mesh, BASE, squash=0.4)
    plate = t2.colliders[1]
    meta = t2.meta
    assert meta["hold_end"] - meta["hold_start"] == pytest.approx(0.5)            # T2 holds 0.5 s
    assert not plate.offset_at(0.0).any() and not plate.offset_at(meta["lower_start"]).any()
    held = plate.offset_at((meta["hold_start"] + meta["hold_end"]) / 2)
    assert held[1] == pytest.approx(-meta["plate_travel"])
    plate_bottom = plate.vertices[:, 1].min()
    assert plate_bottom + held[1] == pytest.approx(0.002 + 0.6 * meta["body_height"])
    assert not plate.offset_at(meta["lift_end"]).any() and not plate.offset_at(t2.duration).any()

    t3 = S.proxy_scene("T3", mesh, BASE)
    speed = np.linalg.norm(t3.velocity, axis=1)
    assert speed == pytest.approx(0.85 * BASE.v_max)
    assert len(t3.colliders) == 6 and S.collider_depth(t3.positions, t3) == 0.0
    assert np.linalg.norm(S.proxy_scene("T3", mesh, BASE, speed=6.0).velocity[0]) == pytest.approx(6.0)
    spun = S.throw_scene(mesh, 5.0, spin=(0.0, 20.0, 0.0))
    assert np.ptp(np.linalg.norm(spun.velocity, axis=1)) > 1.0
    with pytest.raises(ValueError):
        S.proxy_scene("T9", mesh, BASE)


def test_collider_depth():
    mesh = S.placeholder_buddy(1)
    scene = S.drop_scene(mesh, height=0.5)
    assert S.collider_depth(scene.positions, scene) == 0.0
    sunk = scene.positions.copy()
    sunk[:, 1] -= 0.5 + 0.007                         # lowest point 7 mm under the floor
    assert S.collider_depth(sunk, scene) == pytest.approx(0.007)
    squash = S.squash_scene(mesh)
    top = squash.positions.copy()
    hold = (squash.meta["hold_start"] + squash.meta["hold_end"]) / 2
    assert S.collider_depth(top, squash, time=0.0) == 0.0
    # Depth is the distance to the nearest plate face: at most half the plate thickness.
    assert S.collider_depth(top, squash, time=hold) > 0.03     # the plate is where the body was


# ----- GPU: the wrapper and each proxy -----------------------------------------

@pytest.mark.gpu
def test_sim_keeps_the_original_vertex_order():
    mesh = S.placeholder_buddy(2)
    scene = S.drop_scene(mesh, height=0.2)
    sim = Sim(scene, BASE)
    assert sim.positions.cpu().numpy() == pytest.approx(scene.positions, abs=1e-6)
    assert not (sim.perm.cpu().numpy() == np.arange(mesh.num_verts)).all()        # Morton order is on
    # Surface faces and tets come back in original indices.
    faces = sim.surface_faces.cpu().numpy()
    assert sorted(map(tuple, np.sort(faces, 1))) == sorted(map(tuple, np.sort(mesh.faces(), 1)))
    assert InvertedTetCounter(mesh.verts, sim.tets).count(sim.positions).inverted == 0
    assert float(sim.vertex_mass.sum()) == pytest.approx(1000.0 * mesh.volume(), rel=1e-4)
    # set_state / snapshot round trip, and the clock.
    sim.step(7)
    snap = sim.snapshot()
    assert snap["time"] == pytest.approx(7 / 300)
    sim.step(5)
    later = sim.snapshot()
    sim.set_state(snap["positions"], snap["velocity"], snap["time"])
    assert sim.step_index == 7 and sim.state.history is None
    sim.step(5)
    again = sim.snapshot()
    assert again["time"] == pytest.approx(later["time"])
    assert R.rms_difference(again["positions"], later["positions"]) < 2e-4       # free fall: history hardly matters
    assert sim.is_finite() and sim.kinetic_energy() > 0 and sim.max_speed() > 0.3


@pytest.mark.gpu
@pytest.mark.parametrize("test", ["T0", "T2", "T3"])
def test_proxy_runs_clean(test):
    mesh = S.placeholder_buddy(2)
    options = {"T0": {"duration": 1.2}, "T2": {"recover": 0.4}, "T3": {"duration": 0.8, "speed": 6.0}}[test]
    scene = S.proxy_scene(test, mesh, BASE, **options)
    timer = FrameTimer()
    depth = []
    rollout = R.run_rollout(scene, BASE, timer=timer,
                            on_frame=lambda sim, i: depth.append(S.collider_depth(sim.positions, scene, sim.time)))
    assert rollout.finite and rollout.frames == int(round(scene.duration * 60)) + 1
    assert len(timer) == rollout.frames - 1 and timer.summary()["sim_p99"] > 0
    assert max(depth) < 0.03                                    # contact holds (the gate itself is step 2)
    final = rollout.positions[-1]
    lo, hi = np.array([-1.25, -0.03, -0.85]), np.array([1.25, 1.53, 0.85])
    if test == "T3":
        assert ((final > lo) & (final < hi)).all()              # still inside the room after the bounces
        assert np.abs(rollout.positions[:, :, 0]).max() > 1.0   # it reached a side wall
    if test == "T2":
        hold = int(round((scene.meta["hold_start"] + scene.meta["hold_end"]) / 2 * 60))
        squashed = np.ptp(rollout.positions[hold][:, 1])
        assert squashed < 0.7 * scene.meta["body_height"]       # the plate did squash it
        assert np.ptp(final[:, 1]) > 0.85 * scene.meta["body_height"]   # and it came back
    faces = Sim(scene, BASE).surface_faces
    assert IntersectionCounter(faces, mesh.num_verts).count(final) == 0
