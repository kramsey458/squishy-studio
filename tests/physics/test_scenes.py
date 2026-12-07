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


def test_t1_and_t2_proxies_lie_on_the_back_and_t0_stands():
    """Review M4: an upright passive body falls over by chance. T1 and T2 start lying."""
    mesh = S.placeholder_buddy(1)                                   # 0.3 m wide, 0.4 m tall
    t0 = S.proxy_scene("T0", mesh, BASE)
    t1 = S.proxy_scene("T1", mesh, BASE)
    t2 = S.proxy_scene("T2", mesh, BASE)
    assert np.ptp(t0.positions[:, 1]) == pytest.approx(0.4) and t0.meta["tilt_degrees"] == [0.0, 0.0, 0.0]
    for scene in (t1, t2):
        assert np.ptp(scene.positions[:, 1]) == pytest.approx(0.3)              # the thin way up
        assert np.ptp(scene.positions[:, 2]) == pytest.approx(0.4)              # the long way along z
        assert scene.meta["tilt_degrees"] == list(S.LYING)
    assert t1.positions[:, 1].min() == pytest.approx(1.0) and t0.positions[:, 1].min() == pytest.approx(0.8)
    # The front (+Z of the rest shape) faces up and the head (+Y of the rest shape) points to -Z.
    rest = mesh.verts - (mesh.verts.min(0) + mesh.verts.max(0)) / 2.0
    front, head = int(np.argmax(rest[:, 2])), int(np.argmax(rest[:, 1]))
    assert int(np.argmax(t1.positions[:, 1])) == front and int(np.argmin(t1.positions[:, 2])) == head
    assert S.proxy_scene("T1", mesh, BASE, tilt_degrees=[0, 0, 0]).meta["tilt_degrees"] == [0, 0, 0]
    assert t2.meta["body_height"] == pytest.approx(0.3)


def test_plate_reaction_follows_the_penalty_law():
    """The load on the plate of the T2 proxy (review S7)."""
    mesh = S.placeholder_buddy(1)
    scene = S.squash_scene(mesh, squash=0.4)
    settings = BASE.with_(body_contact_radius=0.002, body_contact_stiffness=1000.0)
    plate = next(part for part in scene.colliders if part.name == "plate")
    low = float(plate.vertices[:, 1].min())                         # lower face at time 0
    points = np.array([[0.0, low - 0.0010, 0.0],                    # 1 mm below the face: inside the radius
                       [0.1, low - 0.0030, 0.0],                    # 3 mm below: no contact
                       [0.0, low + 0.0010, 0.1],                    # 1 mm inside the plate
                       [2.0, low - 0.0005, 0.0]])                   # not under the plate
    expected = 1000.0 * (0.001**2 + 0.003**2) / 0.002
    assert S.plate_reaction(points, scene, 0.0, settings) == pytest.approx(expected)
    assert S.plate_reaction(points, scene, 0.0, settings.with_(body_contact_stiffness=4000.0)) == pytest.approx(
        4 * expected)
    # The plate moves: at the hold it is lower by its travel, so the same points are far above its face.
    hold = (scene.meta["hold_start"] + scene.meta["hold_end"]) / 2
    assert S.plate_reaction(points - [0, scene.meta["plate_travel"], 0], scene, hold, settings) == pytest.approx(
        expected)
    assert S.plate_reaction(points, scene, 0.0, settings, part="floor") == 0.0


@pytest.mark.gpu
def test_step_scale_floor_keeps_the_optimizer_alive():
    """With many iterations in free flight the step scale falls to its floor.
    The upstream floor (2e-9 m) is below float32 resolution: no update moves a
    vertex, and the optimizer stays there. The default floor is 1e-6 m."""
    mesh = S.placeholder_buddy(2)
    scales = {}
    for floor in (1.0e-6, None):
        settings = SimSettings(iterations=120, step_scale_floor=floor)
        sim = Sim(S.drop_scene(mesh, height=2.0, duration=0.2), settings)
        low = np.inf
        for _ in range(6):
            sim.step(settings.substeps())
            low = min(low, sim.step_scale())
        scales[floor] = low
        assert np.isfinite(sim.positions.cpu().numpy()).all()
    assert scales[1.0e-6] >= 0.999e-6                                         # never below the floor
    assert scales[None] < 1.0e-7                                                # upstream: unchanged, far below
    assert Sim(S.drop_scene(mesh), SimSettings()).network is not Sim(S.drop_scene(mesh), SimSettings()).network


@pytest.mark.gpu
@pytest.mark.parametrize("damping_rate, frame_velocity", [(0.0, "mean"), (2.0, "mean"), (0.0, "midrange"),
                                                          (2.0, "midrange")])
def test_comoving_frame_does_not_change_the_motion(damping_rate, frame_velocity):
    """The solver works in a frame that moves with the body (Sim.step). The
    world motion must be the same as in the world frame: a throw, a wall hit
    and the bounce, with and without damping, for both velocities that the
    frame can follow."""
    mesh = S.placeholder_buddy(2)
    base = SimSettings(iterations=30, body_contact_stiffness=1.0e4, damping_rate=damping_rate,
                       frame_velocity=frame_velocity)
    scene = S.throw_scene(mesh, 6.0)
    tracks, inside = {}, {}
    for comoving in (True, False):
        sim = Sim(scene, base.with_(comoving=comoving))
        start = sim.state.positions.mean(0).cpu().numpy()
        rows = []
        for frame in range(40):
            sim.advance_frame()
            rows.append(np.concatenate((sim.positions.mean(0).cpu().numpy(), sim.velocity.mean(0).cpu().numpy())))
            if frame == 7:
                inside[comoving] = float(np.linalg.norm(sim.state.positions.mean(0).cpu().numpy() - start))
        tracks[comoving] = np.array(rows)
        assert sim.is_finite()
    moved = float(np.linalg.norm(tracks[True][7, :3] - scene.positions.mean(0)))
    assert moved > 0.6                                                  # the body flew
    assert inside[True] < 0.05 and inside[False] > 0.6                  # but not in the solver's frame
    # Free flight (8 frames): the same to float precision. What happens in contact is measured from one
    # state, not along two free rollouts: ``test_comoving_frame_agrees_at_a_wall_hit``.
    assert np.abs(tracks[True][:8, :3] - tracks[False][:8, :3]).max() < 2.0e-4
    assert np.abs(tracks[True][:8, 3:] - tracks[False][:8, 3:]).max() < 5.0e-3
    if damping_rate:
        speed = np.linalg.norm(tracks[True][5, 3:])
        assert speed < 6.0 * np.exp(-damping_rate * 6 / 60) + 0.2      # the damping acted on the world velocity


@pytest.mark.gpu
@pytest.mark.parametrize("frame_velocity", ["mean", "midrange", "robust"])
def test_comoving_frame_agrees_at_a_wall_hit(frame_velocity):
    """Step 2 review S1. The collider query is not the same in a moving frame
    in general (physics/frame.py). On the flat walls of the room it must be:
    from each state of the first wall hit, one frame at K = 120 with the frame
    on and with the frame off agree within the K_ref tolerance (0.3 mm RMS)."""
    mesh = S.placeholder_buddy(2)
    off = SimSettings(iterations=120, body_contact_stiffness=1.0e4, filter_rings=1, query_radius=0.02,
                      comoving=False)
    on = off.with_(comoving=True, frame_velocity=frame_velocity)
    scene = S.throw_scene(mesh, 8.5)
    rollout = R.run_rollout(scene, off, frames=40)
    frames = R.first_contact_frames(rollout, scene, after=6)
    assert rollout.finite and len(frames) == 8 and frames[0] > 2      # the wall hit is inside the rollout
    states = R.states_of_frames(rollout, frames)
    world = R.one_frame_results(scene, off, states)
    moving = R.one_frame_results(scene, on, states)
    rms = [R.rms_difference(a, b) for a, b in zip(world, moving)]
    assert max(rms) < R.K_REF_TOLERANCE, [round(v * 1e3, 4) for v in rms]


@pytest.mark.gpu
def test_substep_calls_and_frame_calls_choose_the_same_frame():
    """Step 2 review M1. ``step(1)`` five times and ``step(5)`` choose the
    frame at the same moments: only at the start of a rendered frame."""
    mesh = S.placeholder_buddy(2)
    settings = SimSettings(iterations=30, body_contact_stiffness=1.0e4)
    scene = S.throw_scene(mesh, 6.0)
    by_frame, by_substep = Sim(scene, settings), Sim(scene, settings)
    for frame in range(8):                                             # free flight
        by_frame.step(5)
        inside = []
        for _ in range(5):
            by_substep.step(1)
            inside.append(by_substep.frame.velocity.copy())
        assert all(np.array_equal(v, inside[0]) for v in inside)       # not chosen again inside the frame
        assert np.linalg.norm(inside[0]) > 5.0                         # the frame follows the throw
        assert np.abs(by_frame.frame.velocity - by_substep.frame.velocity).max() < 5.0e-3
        assert np.abs(by_frame.frame.offset - by_substep.frame.offset).max() < 2.0e-4
        assert by_frame.step_index == by_substep.step_index == 5 * (frame + 1)
    # A call that crosses frame starts chooses the frame at each of them.
    crossing = Sim(scene, settings)
    crossing.step(3)
    first = crossing.frame.velocity.copy()
    crossing.step(4)                                                   # substeps 3 to 6: a new choice at substep 5
    assert crossing.step_index == 7 and np.linalg.norm(first) > 5.0
    crossing.step(33)
    assert crossing.step_index == 40
    assert np.abs(crossing.positions.mean(0).cpu().numpy() - by_frame.positions.mean(0).cpu().numpy()).max() < 2.0e-3


@pytest.mark.gpu
def test_comoving_frame_snapshot_round_trip_in_flight():
    mesh = S.placeholder_buddy(2)
    sim = Sim(S.throw_scene(mesh, 6.0), SimSettings(iterations=30))
    for _ in range(4):
        sim.advance_frame()
    snap = sim.snapshot()                                               # world coordinates
    assert np.linalg.norm(snap["velocity"].mean(0)) > 5.0
    for _ in range(3):
        sim.advance_frame()
    later = sim.snapshot()
    sim.set_state(snap["positions"], snap["velocity"], snap["time"])
    for _ in range(3):
        sim.advance_frame()
    again = sim.snapshot()
    assert R.rms_difference(again["positions"], later["positions"]) < 3e-4
    assert sim.kinetic_energy() > 0.4 * float(sim.vertex_mass.sum()) * 5.0 ** 2
