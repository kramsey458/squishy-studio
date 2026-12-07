"""The proxy scenes on the solver of the game: the analytic room and the
kinematic box in place of the collider meshes (``make_sim``,
``GameSim.from_scene``). GPU tests: they are skipped where CUDA is absent."""
import numpy as np
import pytest

from physics import scenes as S
from physics.meshes import tet_ball
from physics.sim import FRAME_DT, SimSettings, make_sim

pytestmark = pytest.mark.gpu


def _settings(**changes) -> SimSettings:
    base = dict(iterations=10, query_radius=0.020, filter_rings=1, body_contact_stiffness=1.0e4,
                young_modulus=30000.0, graph_pair_reserve=(1 << 14, 1 << 15))
    return SimSettings().with_(**{**base, **changes})


def _ball():
    return tet_ball(radius=0.12, levels=2)


def _centre(sim) -> np.ndarray:
    mass = sim.vertex_mass.double().cpu().numpy()
    return (mass[:, None] * sim.positions.double().cpu().numpy()).sum(0) / mass.sum()


def test_room_from_the_named_boxes(warp_device):
    from physics.game_sim import FAR, GameSim, room_of

    settings = _settings()
    throw = S.proxy_scene("T3", _ball(), settings, speed=4.0, analytic=True)
    low, high = room_of(throw)
    assert np.allclose(low, (-1.2, 0.0, -0.8)) and np.allclose(high, (1.2, 1.5, 0.8))
    assert throw.meta["analytic"] and throw.name.endswith("-game")
    drop = S.proxy_scene("T1", _ball(), settings, analytic=True)
    low, high = room_of(drop)
    assert low[1] == 0.0 and high[1] == FAR and low[0] == -FAR
    sim = make_sim(drop, settings)
    assert isinstance(sim, GameSim) and sim.scene is drop
    assert not isinstance(make_sim(S.proxy_scene("T1", _ball(), settings), settings), GameSim)


def test_drop_matches_the_collider_mesh(warp_device):
    """The same drop on the two paths: the body comes to the same height."""
    settings = _settings()
    heights, depths = [], []
    for analytic in (False, True):
        scene = S.proxy_scene("T1", _ball(), settings, height=0.3, analytic=analytic)
        sim = make_sim(scene, settings)
        deepest = 0.0
        for _ in range(90):
            sim.step(settings.substeps())
            deepest = max(deepest, S.collider_depth(sim.positions, scene, sim.time))
        assert sim.is_finite()
        heights.append(_centre(sim)[1])
        depths.append(deepest)
    assert abs(heights[0] - heights[1]) < 0.004, heights
    assert max(depths) < 0.005, depths


def test_squash_with_a_kinematic_box(warp_device):
    """T2: the plate is a kinematic box that follows the script of the scene.
    At the hold the body is under the plate and carries the same load as on
    the collider-mesh path."""
    settings = _settings()
    loads, tops = [], []
    for analytic in (False, True):
        scene = S.proxy_scene("T2", _ball(), settings, squash=0.3, tilt_degrees=(0.0, 0.0, 0.0),
                              analytic=analytic)
        sim = make_sim(scene, settings)
        hold = 0.5 * (scene.meta["hold_start"] + scene.meta["hold_end"])
        deepest = 0.0
        while sim.time < hold:
            sim.step(settings.substeps())
            deepest = max(deepest, S.collider_depth(sim.positions, scene, sim.time))
        assert sim.is_finite() and deepest < 0.005, deepest
        loads.append(S.plate_reaction(sim.positions, scene, sim.time, settings))
        tops.append(float(sim.positions[:, 1].max()))
        plate_low = scene.meta["plate_rest_y"] - scene.meta["plate_travel"]
        assert tops[-1] < plate_low + 0.001, (tops[-1], plate_low)
        assert tops[-1] > plate_low - settings.body_contact_radius - 0.003
    assert loads[1] > 1.0
    assert abs(loads[0] - loads[1]) < 0.15 * loads[0], loads
    # After the lift the body is free again and the box is back at its start.
    while sim.time < scene.duration:
        sim.step(settings.substeps())
    assert S.plate_reaction(sim.positions, scene, sim.time, settings) == 0.0


def test_throw_stays_in_the_analytic_room(warp_device):
    settings = _settings()
    scene = S.proxy_scene("T3", _ball(), settings, speed=8.5, analytic=True)
    sim = make_sim(scene, settings)
    deepest, walls = 0.0, set()
    for _ in range(int(round(1.5 / FRAME_DT))):
        for _ in range(settings.substeps()):
            sim.step(1)
            deepest = max(deepest, S.collider_depth(sim.positions, scene, sim.time))
        walls.update(name for name, gap in S.collider_gaps(sim.positions, scene, sim.time).items() if gap < 0.004)
    assert sim.is_finite()
    assert deepest < 0.005, deepest
    assert sim.room_depth() <= deepest + 1e-6
    assert len(walls) >= 3, walls


def test_hard_room_keeps_every_vertex_inside(warp_device):
    """With ``hard_room`` no vertex passes a plane of the room, also in a hit that the penalty alone does
    not hold; with the penalty alone the same hit goes deeper."""
    depths = {}
    for hard in (False, True):
        settings = _settings(hard_room=hard)
        scene = S.proxy_scene("T3", _ball(), settings, speed=12.0, analytic=True)
        sim = make_sim(scene, settings)
        deepest = 0.0
        for _ in range(40 * settings.substeps()):
            sim.step(1)
            deepest = max(deepest, sim.room_depth())
        assert sim.is_finite()
        depths[hard] = deepest
    assert depths[True] <= 2.0e-5, depths                 # float32 of a position near 1 m, in a moving frame
    assert depths[False] > 10.0 * max(depths[True], 1.0e-5), depths


def test_tet_dat_keeps_every_tet(warp_device):
    """With ``tet_dat`` and the hard room no tet turns inside out in a wall hit that inverts tets without
    them, and the ball comes back from the wall."""
    from tools.inverted_tets import InvertedTetCounter

    worst = {}
    for guard in (False, True):
        settings = _settings(hard_room=guard, tet_dat=guard)
        scene = S.proxy_scene("T3", _ball(), settings, speed=16.0, analytic=True)
        sim = make_sim(scene, settings)
        counter = InvertedTetCounter(scene.mesh.verts, sim.tets)
        inverted, deepest, back = 0, 0.0, False
        start = sim.kinetic_energy()
        gain = 0.0
        for _ in range(40 * settings.substeps()):
            sim.step(1)
            inverted = max(inverted, int(counter.count(sim.positions).inverted))
            deepest = max(deepest, sim.room_depth())
            back = back or float(sim.mean_velocity()[0]) < -0.5
            gain = max(gain, sim.kinetic_energy() / start)
        assert sim.is_finite()
        worst[guard] = (inverted, deepest, back, gain)
    assert worst[True][0] == 0 and worst[True][1] <= 2.0e-5 and worst[True][2], worst
    assert worst[True][3] <= 1.05, worst                  # the guards make no energy (gravity adds a little)
    assert worst[False][0] > 0, worst                     # the case is hard enough to need the guard


def test_frame_stop_is_the_same_for_any_batch(warp_device):
    """The frame stops inside a rendered frame when a vertex comes within one carry of a plane. The stop is
    planned at the choice of the frame, so ``step(5)`` and five ``step(1)`` stop at the same substep. The
    comparison ends with the first frame that has a stop: after the first contact two runs of the same case
    differ in the last digits, and the substep of a later stop can change with them."""
    settings = _settings(hard_room=True, tet_dat=True)
    substeps = settings.substeps()
    tracks = []
    for batch in (substeps, 1):
        scene = S.proxy_scene("T3", _ball(), settings, speed=16.0, analytic=True)
        sim = make_sim(scene, settings)
        plans = []
        guard = sim._guard_frame

        def recorded(velocity, sim=sim, guard=guard, plans=plans):
            out = guard(velocity)
            plans.append({index - sim.step_index: axes for index, axes in sim._frame_stops.items()})
            return out

        sim._guard_frame = recorded
        track = []
        for _ in range(40):
            for _ in range(substeps // batch):
                sim.step(batch)
            track.append(np.concatenate([sim.frame.offset, sim.frame.velocity, [float(len(plans[-1]))]]))
            if plans[-1]:
                break
        assert plans[-1], "no stop inside a frame in this case"
        assert all(0 < substep < substeps for substep in plans[-1])
        stopped = [axis for axes in plans[-1].values() for axis in axes]
        assert not sim.frame.velocity[stopped].any()      # the frame stands on the stopped axes
        assert sim.is_finite() and sim.room_depth() <= 2.0e-5
        tracks.append(np.asarray(track))
    assert tracks[0].shape == tracks[1].shape
    np.testing.assert_allclose(tracks[0], tracks[1], rtol=0.0, atol=1.0e-4)
