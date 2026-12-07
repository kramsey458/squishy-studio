"""``GameEnergy`` and ``GameSim`` (specification section 7, items 1, 3, 4, 5,
7, 7a and 9). GPU tests: they are skipped where CUDA is absent."""
import numpy as np
import pytest
import torch

from physics.meshes import tet_ball, tet_box
from physics.sim import SimSettings

pytestmark = pytest.mark.gpu

ROOM = ((-0.5, 0.0, -0.5), (0.5, 1.0, 0.5))


def _settings(**changes) -> SimSettings:
    # The pair reserve is what the game does (section 12 item 1): with it no contact makes a new graph.
    base = dict(iterations=10, query_radius=0.020, filter_rings=1, body_contact_stiffness=1.0e4,
                young_modulus=30000.0, graph_pair_reserve=(1 << 14, 1 << 15))
    return SimSettings().with_(**{**base, **changes})


def _ball(center=(0.0, 0.3, 0.0), radius=0.12):
    return tet_ball(radius=radius, levels=2, center=center)


def _sim(warp_device, mesh=None, **options):
    from physics.game_sim import GameSim

    settings = options.pop("settings", None) or _settings()
    return GameSim(mesh or _ball(), settings, room=options.pop("room", ROOM), **options)


# ----- the gradient against an independent float64 form ---------------------

def _reference_energy(x, sim, inertial, current, step, *, friction_load=None):
    """The objective without self contact, in float64 PyTorch, written from
    the formulas and not from the kernels. Friction uses the load of the
    current point as a constant, as the release does (a lagged load)."""
    from physics import game_energy as G

    game = sim.game
    p = game.params.double()
    s = step.double()
    mass = sim.model.vertex_mass.double()
    dt = sim.settings.dt
    gravity = p[G.P_GRAVITY:G.P_GRAVITY + 3]
    total = (0.5 * mass[:, None] * (x - inertial) ** 2).sum() / dt ** 2 - (mass[:, None] * gravity * x).sum()

    radius, eps = p[G.P_ROOM_RADIUS], p[G.P_FRICTION_EPS]

    def contact(gap, stiffness):
        pen = (radius - gap).clamp(min=0.0)
        return stiffness * pen ** 3 / (3.0 * radius), stiffness * pen ** 2 / radius

    def friction(relative, normal, load):
        tangent = relative - (relative * normal).sum(-1, keepdim=True) * normal
        d = tangent.norm(dim=-1)
        ratio = (d / eps).clamp(max=1.0)
        smooth = load * d * ratio * (1.0 - ratio / 3.0)
        return torch.where(d < eps, smooth, load * (d - eps / 3.0))

    moved = x - current
    relative = moved + s[G.S_FRAME_MOVE:G.S_FRAME_MOVE + 3]
    for axis in range(3):
        for sign, corner in ((1.0, G.S_ROOM_MIN), (-1.0, G.S_ROOM_MAX)):
            normal = torch.zeros(3, dtype=torch.float64, device=x.device)
            normal[axis] = sign
            gap = sign * (x[:, axis] - s[corner + axis])
            value, load = contact(gap, p[G.P_ROOM_K])
            total = total + value.sum() + friction(relative, normal, p[G.P_ROOM_FRICTION] * load.detach()).sum()

    for box in range(G.BOXES):
        size = game.box_half[box].double()
        if size[0] <= 0:
            continue
        base = G.S_BOXES + 6 * box
        axes = game.box_axes[box].double()
        local = (x - s[base:base + 3]) @ axes.T
        q = local.abs() - (size[:3] - size[3])
        outside = q.clamp(min=0.0)
        distance = outside.norm(dim=-1)
        gap_out = distance - size[3]
        gap_in = q.max(dim=-1).values - size[3]
        gap = torch.where(distance > 0, gap_out, gap_in)
        value, load = contact(gap, p[G.P_BOX_K])
        normal = torch.autograd.grad(gap.sum(), x, retain_graph=True, create_graph=False)[0].detach()
        against = moved - s[base + 3:base + 6]
        touching = (gap < radius).double()
        total = total + value.sum() + (touching * friction(against, normal, p[G.P_BOX_FRICTION] * load.detach())).sum()

    for h in range(G.HANDLES):
        k = float(game.handle_stiffness[h])
        rows = int(game.handle_counts[h])
        if k <= 0 or rows <= 0:
            continue
        ids = game.handle_ids[h, :rows].long()
        weights = game.handle_weights[h, :rows].double()
        apart = (weights[:, None] * x[ids]).sum(0) - s[G.S_HANDLES + 3 * h:G.S_HANDLES + 3 * h + 3]
        d = apart.norm()
        limit = float(game.handle_cap[h]) / k
        total = total + (0.5 * k * d * d if d <= limit else float(game.handle_cap[h]) * (d - 0.5 * limit))

    mu, lam = p[G.P_MU], p[G.P_LAMBDA]
    tets = sim.model.tets
    dm = sim.model.tet_dm_inverse.double()
    edges = torch.stack([x[tets[:, 1]] - x[tets[:, 0]], x[tets[:, 2]] - x[tets[:, 0]], x[tets[:, 3]] - x[tets[:, 0]]],
                        dim=-1)
    f = edges @ dm
    volume = sim.model.tet_volume.double() * game.tet_scale.double()
    invariant = (f ** 2).sum((-1, -2))
    stretch = torch.linalg.det(f) - 1.0 - mu / lam
    total = total + (volume * (0.5 * mu * (invariant - 3.0) + 0.5 * lam * stretch ** 2 - 0.5 * mu * mu / lam)).sum()
    return total


def _scene_for_gradient(warp_device):
    """A ball pushed into a corner of the room, under a box, held by two handles, in a frame that moves."""
    from physics import game_energy as G

    sim = _sim(warp_device, _ball(center=(-0.40, 0.11, -0.41)))
    sim.set_gravity((0.4, -9.81, 1.1))
    sim.grab(16, 0, 0.08, (0.0, 0.5, 0.0), stiffness=300.0, cap=1.0e9)            # in the spring range
    sim.grab(0, sim.num_verts // 2, 0.06, (2.0, 0.5, 0.0), stiffness=500.0, cap=3.0)   # at its force cap
    sim.set_box(0, (-0.40, 0.25, -0.41), (0.2, 0.04, 0.2), 0.01)
    sim.set_tet_scale(torch.linspace(0.5, 1.5, len(sim.model.tets)))
    offsets = np.array([[0.01, 0.0, -0.02], [0.012, 0.001, -0.021]])
    step = sim._step_rows(offsets)[0]
    step[G.S_BOXES + 3:G.S_BOXES + 6] = torch.tensor([0.0, -0.002, 0.0005])       # the box moves in this substep
    generator = torch.Generator(device="cpu").manual_seed(5)
    current = sim.state.positions.clone() - torch.as_tensor(offsets[0], dtype=torch.float32, device=sim.device)
    noise = lambda scale: (scale * torch.randn(current.shape, generator=generator)).to(sim.device)  # noqa: E731
    inertial = current + noise(0.002)
    candidate = current + noise(0.004)
    return sim, candidate, inertial, current, step


def test_gradient_matches_a_float64_reference(warp_device):
    sim, candidate, inertial, current, step = _scene_for_gradient(warp_device)
    sim.game.step.copy_(step)
    gradient = sim.game.gradient(candidate, inertial, current, None, cloth_pairs=None)
    x = candidate.double().requires_grad_(True)
    energy = _reference_energy(x, sim, inertial.double(), current.double(), step)
    expected = torch.autograd.grad(energy, x)[0]
    scale = expected.abs().max()
    assert torch.isfinite(gradient).all()
    assert float((gradient.double() - expected).abs().max() / scale) < 2.0e-4
    # every part of the scene is in play: room, box, both handles
    values, terms = sim.game.evaluate(candidate, inertial, current, None, cloth_pairs=None)
    assert float(terms["room_contact"]) > 0 and float(terms["room_friction"]) > 0 and float(terms["handles"]) > 0
    assert float(values) == pytest.approx(float(energy), rel=2.0e-3)


def test_a_corner_feels_every_wall(warp_device):
    from physics import game_energy as G

    sim = _sim(warp_device)
    game = sim.game
    x = sim.state.positions.clone()
    x[0] = torch.tensor([-0.5005, -0.0005, -0.5005])             # 0.5 mm past three walls
    game.set_gravity((0.0, 0.0, 0.0))
    game.params[G.P_ROOM_FRICTION] = 0.0
    game.step.copy_(sim._step_rows(np.zeros((2, 3)))[0])
    with_room = game.gradient(x, x.clone(), x.clone(), None, cloth_pairs=None)[0].clone()
    game.step[G.S_ROOM_MIN:G.S_ROOM_MIN + 3] = -1.0e6            # the same point with no room
    without = game.gradient(x, x.clone(), x.clone(), None, cloth_pairs=None)[0].clone()
    push = (without - with_room).cpu().numpy()                    # the force of the room on that vertex
    radius, stiffness = 0.002, 1.0e4
    load = stiffness * (radius + 0.0005) ** 2 / radius
    assert push == pytest.approx([load, load, load], rel=0.02)   # three walls, summed


# ----- live values through one captured graph ---------------------------------

def _run(sim, frames):
    for _ in range(frames):
        sim.advance_frame()
    return sim.positions.cpu().numpy()


def test_gravity_is_live_in_the_energy_and_in_the_predictor(warp_device):
    sim = _sim(warp_device)
    _run(sim, 2)
    graph = sim.solver.iteration_graph
    start = sim.positions.cpu().numpy().mean(0)
    sim.scale_velocity(0.0)
    sim.set_gravity((0.0, 0.0, 0.0))
    still = _run(sim, 12).mean(0)
    assert abs(still[1] - start[1]) < 1.0e-4                      # zero g: nothing pushes the body down
    sim.set_gravity((0.0, 9.81, 0.0))
    up = _run(sim, 12).mean(0)
    fall = 0.5 * 9.81 * (12 / 60) ** 2
    assert up[1] - still[1] == pytest.approx(fall, rel=0.05)      # flipped: it falls up, at g
    sim.set_gravity((3.0, 0.0, 0.0))
    side = _run(sim, 6).mean(0)
    assert side[0] - up[0] > 0.01
    assert sim.solver.iteration_graph is graph                    # one graph all the time


def test_two_iteration_limits_through_one_graph(warp_device):
    """Item 9 (fact 8): a limit that differs from the one at capture time must commit the step."""
    from physics.game_sim import GameSim

    mesh = _ball()
    sim = GameSim(mesh, _settings(iterations=10), room=ROOM)
    twin = GameSim(mesh, _settings(iterations=10), room=ROOM)    # the same run with 10 iterations all the time
    _run(sim, 2)
    _run(twin, 2)
    assert np.abs(sim.positions.cpu().numpy() - twin.positions.cpu().numpy()).max() < 1.0e-5   # sums are not ordered
    graph = sim.solver.iteration_graph
    for count in (18, 10, 25):
        sim.set_iterations(count)
        before, height = sim.state.frame, float(sim.positions[:, 1].mean())
        sim.advance_frame()
        twin.advance_frame()
        assert sim.state.frame == before + 5                      # every substep is committed
        assert int(graph.last_status[2]) == count and int(graph.last_status[0]) == count
        assert float(sim.positions[:, 1].mean()) < height - 1.0e-4    # and the body did fall in that frame
        assert sim.v_max == pytest.approx((8 + count) * sim.settings.refresh_speed)
    assert sim.solver.iteration_graph is graph                    # one graph for every limit
    apart = np.abs(sim.positions.cpu().numpy() - twin.positions.cpu().numpy()).max()
    assert 0.0 < apart < 1.0e-3                                   # more iterations change the result a little


def test_material_and_damping_are_live(warp_device):
    sim = _sim(warp_device, _ball(center=(0.0, 0.125, 0.0)))
    _run(sim, 60)
    graph = sim.solver.iteration_graph
    soft = float(sim.positions[:, 1].max())
    sim.set_material(300000.0)
    _run(sim, 60)
    stiff = float(sim.positions[:, 1].max())
    assert stiff > soft + 0.002                                   # ten times the modulus: it sags less
    assert sim.solver.iteration_graph is graph
    # damping: a body in free flight at zero g loses speed at the rate of the buffer
    sim.set_gravity((0.0, 0.0, 0.0))
    sim.scale_velocity(0.0)
    sim.add_velocity((0.0, 0.5, 0.0))
    sim.set_damping(2.0)
    _run(sim, 30)
    speed = float(sim.velocity[:, 1].mean())
    assert speed == pytest.approx(0.5 * np.exp(-2.0 * 0.5), rel=0.05)
    assert sim.solver.iteration_graph is graph


# ----- handles ----------------------------------------------------------------

def test_a_handle_pulls_to_its_target_and_keeps_its_force_cap(warp_device):
    sim = _sim(warp_device)
    _run(sim, 2)
    graph = sim.solver.iteration_graph
    top = int(sim.positions[:, 1].argmax())
    mass = float(sim.vertex_mass.sum())
    hold = np.array([0.1, 0.6, 0.05])
    sim.set_damping(6.0)                                          # so that it hangs still within the test
    sim.grab(16, top, 0.06, hold, stiffness=2000.0, cap=1.0e6)
    _run(sim, 240)
    centre = sim.handle_centre(16)
    weight = mass * 9.81
    assert float(sim.positions[:, 1].min()) > 0.05                # it hangs: nothing touches the floor
    assert np.linalg.norm(centre - hold) == pytest.approx(weight / 2000.0, rel=0.15)
    force = sim.handle_forces()[16]
    assert force[1] == pytest.approx(weight, rel=0.15)            # the handle carries the weight
    assert abs(force[0]) + abs(force[2]) < 0.1 * weight
    # a cap below the weight: the handle cannot carry the body, and its force is the cap
    sim.set_handle_strength(16, 2000.0, 0.3 * weight)
    _run(sim, 60)
    assert np.linalg.norm(sim.handle_forces()[16]) <= 0.3 * weight * 1.001
    assert sim.handle_centre(16)[1] < hold[1] - 0.05
    sim.clear_handle(16)
    assert np.abs(sim.handle_forces()).max() == 0.0
    assert sim.solver.iteration_graph is graph


def test_sixteen_pins_and_no_prescribed_vertex(warp_device):
    sim = _sim(warp_device)
    assert not bool(sim.model.pinned.any())                       # no vertex is ever pinned (section 6)
    _run(sim, 1)
    positions = sim.positions.cpu().numpy()
    order = np.argsort(positions[:, 1])[-16:]
    for slot, vertex in enumerate(order):
        sim.grab(slot, int(vertex), 0.03, positions[vertex], stiffness=1500.0, cap=1.0e6)
    _run(sim, 60)
    after = sim.positions.cpu().numpy()
    assert np.abs(after[order] - positions[order]).max() < 0.02   # the pins hold the top of the ball
    assert sim.is_finite()


# ----- the room, friction and the frame ----------------------------------------

def test_friction_holds_a_body_on_a_tilted_gravity(warp_device):
    slab = tet_box(cells=(4, 2, 4), cell_size=0.05, origin=(-0.1, 0.002, -0.1))     # a slab cannot roll
    sim = _sim(warp_device, slab)
    _run(sim, 45)
    tilt = np.radians(15.0)                                       # tan 15 deg = 0.27, below the friction of 0.6
    sim.set_gravity((9.81 * np.sin(tilt), -9.81 * np.cos(tilt), 0.0))
    start = sim.positions.cpu().numpy().mean(0)
    _run(sim, 60)
    held = sim.positions.cpu().numpy().mean(0)
    sim.set_contact(room_friction=0.0)
    _run(sim, 60)
    slid = sim.positions.cpu().numpy().mean(0)
    assert held[0] - start[0] < 0.03
    assert slid[0] - held[0] > 0.2


def test_the_moving_frame_gives_the_same_flight_and_the_same_wall(warp_device):
    from physics.game_sim import GameSim

    mesh = _ball(center=(-0.2, 0.3, 0.0))
    velocity = np.tile([4.0, 1.0, 0.0], (mesh.num_verts, 1))
    runs = []
    for comoving in (True, False):
        sim = GameSim(mesh, _settings(comoving=comoving), velocity=velocity, room=ROOM)
        flight = _run(sim, 4).copy()
        moved = bool(sim.frame.offset.any())
        hit = _run(sim, 26)
        runs.append((flight, hit, moved, sim.room_depth(), sim.is_finite()))
    assert runs[0][2] and not runs[1][2]                          # the frame did move in the first run
    assert np.abs(runs[0][0] - runs[1][0]).max() < 5.0e-4         # free flight: the same motion
    for flight, hit, moved, depth, finite in runs:
        assert finite and depth < 0.005
        assert hit[:, 0].max() < ROOM[1][0] + 0.002               # the wall stopped the body
    assert abs(runs[0][1].mean(0) - runs[1][1].mean(0)).max() < 0.05


def test_a_kinematic_box_squashes_the_body(warp_device):
    sim = _sim(warp_device, _ball(center=(0.0, 0.125, 0.0)))
    _run(sim, 30)
    top = float(sim.positions[:, 1].max())
    sim.set_box(0, (0.0, top + 0.06, 0.0), (0.2, 0.05, 0.2), 0.01)
    for frame in range(30):
        sim.move_box(0, (0.0, top + 0.06 - 0.06 * (frame + 1) / 30, 0.0))
        sim.advance_frame()
    squashed = float(sim.positions[:, 1].max())
    assert squashed < top - 0.04                                  # the box is 6 cm lower than the top was
    assert squashed < top + 0.06 - 0.06 - 0.05 + 0.004            # no vertex deep inside the box
    sim.clear_box(0)
    _run(sim, 45)
    assert float(sim.positions[:, 1].max()) > top - 0.01          # it comes back
    assert sim.volume_ratio() == pytest.approx(1.0, abs=0.05)
