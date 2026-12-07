"""``GameEnergy``: the energies of the game inside the captured CUDA graph.

Specification section 7. The released solver freezes every Python scalar
when its graph is captured (fact 7): gravity, the material, the damping and
the contact stiffness cannot change in play. This energy takes their place
in the solver (``solver.energy``). It reads every value that can change from
a GPU buffer, so one captured graph serves every preset and every tool.

What it adds up, in the gradient and in the energy:

* inertia, and gravity as a live vector (item 7a; the predictor of the step
  reads the same buffer through ``predict`` and ``predictor_target``);
* the room: six analytic planes, evaluated in every iteration and summed, so
  a corner holds (item 1), with the cubic penalty of the release;
* kinematic boxes with rounded edges (the weight of test T2; the props of
  item 2 with their rigid coupling come in M3);
* friction on the room and on the boxes: the smoothed Coulomb form of the
  release, from the motion of the surface over the step (item 3);
* handles: springs with a force cap between a target and the weighted centre
  of a neighbourhood of vertices. The grab is one handle (item 4) and each
  of the 16 pins is one (item 5). No vertex is ever prescribed;
* tet elasticity (Stable Neo-Hookean, as the release) with live Lame values
  and a live stiffness scale for each tet (item 7);
* self contact with the kernels of the release and a live stiffness.

Coordinates. The solver works in a frame that moves with the body
(``physics/frame.py``): world = solver + offset. Everything here is in the
SOLVER frame. ``physics/game_sim.py`` moves the room, the targets and the
boxes into it for each substep, and gives the motion of the frame over the
substep, so friction sees the motion against the room.

Two buffers hold what changes:

* ``params`` (``P_SIZE`` floats): what changes at most once a frame.
* ``step`` (``step_size`` floats): what changes in every substep. The solver
  copies one row into it before each substep (``load_controls``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import torch
import warp as wp

from . import paths  # noqa: F401  (puts third_party/nedo on sys.path)

from nedo.energy.contact import contact_potential, friction_work  # noqa: E402
from nedo.energy.kernels import (  # noqa: E402
    _ee_cull_and_closest, _scatter_contact_gradient, _vt_cull_and_closest, build_primitive_spheres,
)
from nedo.energy.tet import _tet_kinematics  # noqa: E402
from nedo.state import Control  # noqa: E402
from nedo.warp_utils import KernelLauncher, from_torch, warp_stream  # noqa: E402

__all__ = ["GameEnergy", "GameControl", "HANDLES", "HANDLE_ROWS", "BOXES", "P_SIZE"]

wp.set_module_options({"enable_backward": False})

HANDLES = 20            # 16 pins and 4 handles of the pointer
HANDLE_ROWS = 512       # the most vertices in the neighbourhood of one handle
BOXES = 4               # kinematic boxes

# ----- params: at most one change a frame ----------------------------------
P_GRAVITY = 0           # 3: gravity, m/s^2 (world axes; (0, -9.81, 0) is the default)
P_ROOM_K = 3            # stiffness of the room penalty, N/m
P_ROOM_RADIUS = 4       # contact radius of the room, m
P_ROOM_FRICTION = 5     # friction coefficient of the room
P_FRICTION_EPS = 6      # slip distance below which friction is smoothed, m (friction_eps * dt)
P_MU = 7                # Lame mu, Pa
P_LAMBDA = 8            # Lame lambda (with the shift of the stable form), Pa
P_SELF_K = 9            # stiffness of self contact, N/m
P_SELF_FRICTION = 10    # friction coefficient of self contact
P_BOX_K = 11            # stiffness of the box penalty, N/m
P_BOX_FRICTION = 12     # friction coefficient of the boxes
P_SIZE = 16

# ----- step: one row for each substep --------------------------------------
S_ROOM_MIN = 0          # 3: lower corner of the room, solver frame, at the end of the substep
S_ROOM_MAX = 3          # 3: upper corner
S_FRAME_MOVE = 6        # 3: motion of the frame over the substep (the room moves by minus this)
S_HANDLES = 9           # 3 * HANDLES: handle targets, solver frame, at the end of the substep
S_BOXES = S_HANDLES + 3 * HANDLES   # 6 * BOXES: centre at the end of the substep, and its motion over the substep
STEP_SIZE = S_BOXES + 6 * BOXES

_P_GRAVITY = wp.constant(P_GRAVITY)
_P_ROOM_K = wp.constant(P_ROOM_K)
_P_ROOM_RADIUS = wp.constant(P_ROOM_RADIUS)
_P_ROOM_FRICTION = wp.constant(P_ROOM_FRICTION)
_P_FRICTION_EPS = wp.constant(P_FRICTION_EPS)
_P_MU = wp.constant(P_MU)
_P_LAMBDA = wp.constant(P_LAMBDA)
_P_SELF_K = wp.constant(P_SELF_K)
_P_SELF_FRICTION = wp.constant(P_SELF_FRICTION)
_P_BOX_K = wp.constant(P_BOX_K)
_P_BOX_FRICTION = wp.constant(P_BOX_FRICTION)
_S_ROOM_MIN = wp.constant(S_ROOM_MIN)
_S_ROOM_MAX = wp.constant(S_ROOM_MAX)
_S_FRAME_MOVE = wp.constant(S_FRAME_MOVE)
_S_HANDLES = wp.constant(S_HANDLES)
_S_BOXES = wp.constant(S_BOXES)
_BOXES = wp.constant(BOXES)


@dataclass(frozen=True)
class GameControl(Control):
    """The control of one substep: the collider buffers of the release (empty
    in the game) and one row for ``GameEnergy.step``."""

    game: torch.Tensor | None = None


@wp.func
def _vec3_at(values: wp.array[float], start: int):
    return wp.vec3(values[start], values[start + 1], values[start + 2])


@wp.func
def _plane_terms(gap: float, normal: wp.vec3, relative: wp.vec3, radius: float, stiffness: float, friction: float,
                 epsilon: float):
    """Energy, friction work and gradient of one plane or surface at signed
    distance ``gap`` (positive: free side) with the outward ``normal``."""
    value, load = contact_potential(gap, radius, stiffness)
    work, slip = friction_work(relative, normal, friction * load, epsilon)
    return value, work, slip - load * normal


@wp.func
def _box_gap(point: wp.vec3, centre: wp.vec3, axes: wp.mat33, half: wp.vec3, rounding: float):
    """Signed distance of ``point`` to a box with rounded edges, and the
    outward normal. ``axes`` has the box axes as rows (world from box is its
    transpose). ``half`` is the half size with the rounding included."""
    local = axes * (point - centre)
    core = half - wp.vec3(rounding)
    q = wp.vec3(wp.abs(local[0]), wp.abs(local[1]), wp.abs(local[2])) - core
    outside = wp.vec3(wp.max(q[0], 0.0), wp.max(q[1], 0.0), wp.max(q[2], 0.0))
    distance = wp.length(outside)
    sign = wp.vec3(wp.sign(local[0]), wp.sign(local[1]), wp.sign(local[2]))
    normal_local = wp.vec3(0.0)
    gap = float(0.0)
    if distance > 0.0:
        normal_local = wp.cw_mul(sign, outside) / distance
        gap = distance - rounding
    else:                                           # inside the core: leave through the nearest face
        axis = int(0)
        if q[1] > q[axis]:
            axis = 1
        if q[2] > q[axis]:
            axis = 2
        gap = q[axis] - rounding
        normal_local[axis] = sign[axis]
        if sign[axis] == 0.0:
            normal_local[axis] = 1.0
    return gap, wp.transpose(axes) * normal_local


@wp.func
def _vertex_terms(
    i: int, x: wp.array[wp.vec3], inertial: wp.array[wp.vec3], current: wp.array[wp.vec3], mass: wp.array[float],
    inv_dt2: float, p: wp.array[float], s: wp.array[float],
    box_axes: wp.array[wp.mat33], box_half: wp.array[wp.vec4],
):
    """Inertia, gravity, room and boxes of vertex ``i``: the values
    (inertia, gravity, contact, friction) and the gradient."""
    xi = x[i]
    gravity = _vec3_at(p, _P_GRAVITY)
    offset = xi - inertial[i]
    inertia = 0.5 * mass[i] * inv_dt2 * wp.dot(offset, offset)
    weight = -mass[i] * wp.dot(gravity, xi)
    total = mass[i] * (offset * inv_dt2 - gravity)
    contact = float(0.0)
    work = float(0.0)

    radius = p[_P_ROOM_RADIUS]
    epsilon = p[_P_FRICTION_EPS]
    moved = xi - current[i]
    relative = moved + _vec3_at(s, _S_FRAME_MOVE)        # the motion against the room
    for axis in range(3):
        low = xi[axis] - s[_S_ROOM_MIN + axis]
        high = s[_S_ROOM_MAX + axis] - xi[axis]
        if low < radius:
            normal = wp.vec3(0.0)
            normal[axis] = 1.0
            value, slip_work, gradient = _plane_terms(low, normal, relative, radius, p[_P_ROOM_K],
                                                      p[_P_ROOM_FRICTION], epsilon)
            contact += value
            work += slip_work
            total += gradient
        if high < radius:
            normal = wp.vec3(0.0)
            normal[axis] = -1.0
            value, slip_work, gradient = _plane_terms(high, normal, relative, radius, p[_P_ROOM_K],
                                                      p[_P_ROOM_FRICTION], epsilon)
            contact += value
            work += slip_work
            total += gradient

    for box in range(_BOXES):
        size = box_half[box]
        if size[0] > 0.0:                                # a box with no size is off
            base = _S_BOXES + 6 * box
            gap, normal = _box_gap(xi, _vec3_at(s, base), box_axes[box], wp.vec3(size[0], size[1], size[2]), size[3])
            if gap < radius:
                against = moved - _vec3_at(s, base + 3)
                value, slip_work, gradient = _plane_terms(gap, normal, against, radius, p[_P_BOX_K],
                                                          p[_P_BOX_FRICTION], epsilon)
                contact += value
                work += slip_work
                total += gradient
    return inertia, weight, contact, work, total


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_vertex_gradient(
    x: wp.array[wp.vec3], inertial: wp.array[wp.vec3], current: wp.array[wp.vec3], mass: wp.array[float],
    inv_dt2: float, p: wp.array[float], s: wp.array[float],
    box_axes: wp.array[wp.mat33], box_half: wp.array[wp.vec4],
    gradient: wp.array[wp.vec3],
):
    i = wp.tid()
    _a, _b, _c, _d, total = _vertex_terms(i, x, inertial, current, mass, inv_dt2, p, s, box_axes, box_half)
    gradient[i] = total


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_vertex_values(
    x: wp.array[wp.vec3], inertial: wp.array[wp.vec3], current: wp.array[wp.vec3], mass: wp.array[float],
    inv_dt2: float, p: wp.array[float], s: wp.array[float],
    box_axes: wp.array[wp.mat33], box_half: wp.array[wp.vec4],
    values: wp.array2d[float],
):
    i = wp.tid()
    inertia, weight, contact, work, _total = _vertex_terms(i, x, inertial, current, mass, inv_dt2, p, s, box_axes,
                                                           box_half)
    values[0, i] = inertia
    values[1, i] = weight
    values[2, i] = contact
    values[3, i] = work


@wp.func
def _handle_centre(h: int, x: wp.array[wp.vec3], ids: wp.array2d[wp.int32], weights: wp.array2d[float], rows: int):
    centre = wp.vec3(0.0)
    for row in range(rows):
        centre += weights[h, row] * x[ids[h, row]]
    return centre


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_handle_gradient(
    x: wp.array[wp.vec3], s: wp.array[float],
    ids: wp.array2d[wp.int32], weights: wp.array2d[float], counts: wp.array[wp.int32],
    stiffness: wp.array[float], cap: wp.array[float],
    gradient: wp.array[wp.vec3],
):
    """One thread for each handle: a spring of ``stiffness`` (N/m) between the
    target and the weighted centre of the handle's vertices, with a force of
    at most ``cap`` (N). The weights of a handle add up to 1."""
    h = wp.tid()
    k = stiffness[h]
    rows = int(counts[h])
    if k <= 0.0 or rows <= 0:
        return
    apart = _handle_centre(h, x, ids, weights, rows) - _vec3_at(s, _S_HANDLES + 3 * h)
    distance = wp.length(apart)
    if distance * k > cap[h]:
        k = cap[h] / distance
    force = k * apart
    for row in range(rows):
        wp.atomic_add(gradient, ids[h, row], weights[h, row] * force)


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_handle_values(
    x: wp.array[wp.vec3], s: wp.array[float],
    ids: wp.array2d[wp.int32], weights: wp.array2d[float], counts: wp.array[wp.int32],
    stiffness: wp.array[float], cap: wp.array[float],
    values: wp.array[float], pull: wp.array[wp.vec3],
):
    """Energy of each handle, and the force (N) with which it pulls the body."""
    h = wp.tid()
    k = stiffness[h]
    rows = int(counts[h])
    values[h] = 0.0
    pull[h] = wp.vec3(0.0)
    if k <= 0.0 or rows <= 0:
        return
    apart = _handle_centre(h, x, ids, weights, rows) - _vec3_at(s, _S_HANDLES + 3 * h)
    distance = wp.length(apart)
    limit = cap[h] / k                                   # the stretch at which the force stops to grow
    if distance <= limit:
        values[h] = 0.5 * k * distance * distance
        pull[h] = -k * apart
    else:
        values[h] = cap[h] * (distance - 0.5 * limit)
        pull[h] = -(cap[h] / distance) * apart


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_tet_gradient(
    x: wp.array[wp.vec3], tets: wp.array2d[wp.int32], dm_inverse: wp.array[wp.mat33], volume: wp.array[float],
    scale: wp.array[float], p: wp.array[float], gradient: wp.array[wp.vec3],
):
    t = wp.tid()
    mu = p[_P_MU]
    lam = p[_P_LAMBDA]
    dm = dm_inverse[t]
    i, j, k, l, f0, f1, f2, c0, c1, c2 = _tet_kinematics(x, tets, dm, t)
    pressure = lam * (wp.dot(f0, c0) - 1.0 - mu / lam)
    stress = wp.matrix_from_cols(mu * f0 + pressure * c0, mu * f1 + pressure * c1, mu * f2 + pressure * c2)
    h = (volume[t] * scale[t]) * stress * wp.transpose(dm)
    gj = wp.vec3(h[0, 0], h[1, 0], h[2, 0])
    gk = wp.vec3(h[0, 1], h[1, 1], h[2, 1])
    gl = wp.vec3(h[0, 2], h[1, 2], h[2, 2])
    wp.atomic_add(gradient, i, -gj - gk - gl)
    wp.atomic_add(gradient, j, gj)
    wp.atomic_add(gradient, k, gk)
    wp.atomic_add(gradient, l, gl)


@wp.kernel(module="unique", module_options={"enable_backward": False})
def game_tet_values(
    x: wp.array[wp.vec3], tets: wp.array2d[wp.int32], dm_inverse: wp.array[wp.mat33], volume: wp.array[float],
    scale: wp.array[float], p: wp.array[float], values: wp.array[float],
):
    t = wp.tid()
    mu = p[_P_MU]
    lam = p[_P_LAMBDA]
    _i, _j, _k, _l, f0, f1, f2, c0, _c1, _c2 = _tet_kinematics(x, tets, dm_inverse[t], t)
    stretch = wp.dot(f0, c0) - 1.0 - mu / lam
    invariant = wp.dot(f0, f0) + wp.dot(f1, f1) + wp.dot(f2, f2)
    values[t] = volume[t] * scale[t] * (0.5 * mu * (invariant - 3.0) + 0.5 * lam * stretch * stretch
                                         - 0.5 * mu * mu / lam)


# Self contact: the pair loops of the release (nedo/energy/kernels.py, cloth_vt_gradient and cloth_ee_gradient)
# with the stiffness and the friction read from ``params`` in place of two frozen scalars.

@wp.kernel(grid_stride=False, module="unique", module_options={"enable_backward": False})
def game_vt_gradient(
    x: wp.array[wp.vec3], current: wp.array[wp.vec3], faces: wp.array2d[wp.int32],
    face_spheres: wp.array[wp.vec4],
    vertices: wp.array[wp.int32], face_ids: wp.array[wp.int32],
    radius: float, p: wp.array[float], epsilon: float,
    pair_counts: wp.array[int], stride: int, gradient: wp.array[wp.vec3],
):
    vertex_count = vertices.shape[0]
    if pair_counts.shape[0] > 0:
        vertex_count = int(pair_counts[0])
    stiffness = p[_P_SELF_K]
    friction = p[_P_SELF_FRICTION]
    pair = wp.tid()
    while pair < vertex_count:
        v_id = int(vertices[pair])
        face = int(face_ids[pair])
        point = x[v_id]
        fs = face_spheres[face]
        dx, dy, dz = point[0] - fs[0], point[1] - fs[1], point[2] - fs[2]
        r_lim = fs[3] + radius
        if dx * dx + dy * dy + dz * dz <= r_lim * r_lim:
            ids = wp.vec4i(v_id, faces[face, 0], faces[face, 1], faces[face, 2])
            hit, separation, bary = _vt_cull_and_closest(point, x[ids[1]], x[ids[2]], x[ids[3]], radius)
            if hit:
                weights = wp.vec4(1.0, -bary[0], -bary[1], -bary[2])
                _scatter_contact_gradient(separation, ids, weights, x, current, radius, stiffness, friction, epsilon,
                                          gradient)
        pair += stride


@wp.kernel(grid_stride=False, module="unique", module_options={"enable_backward": False})
def game_ee_gradient(
    x: wp.array[wp.vec3], current: wp.array[wp.vec3], edges: wp.array2d[wp.int32],
    edge_spheres: wp.array[wp.vec4],
    first_edges: wp.array[wp.int32], second_edges: wp.array[wp.int32],
    radius: float, p: wp.array[float], epsilon: float, edge_epsilon: float,
    pair_counts: wp.array[int], stride: int, gradient: wp.array[wp.vec3],
):
    edge_count = first_edges.shape[0]
    if pair_counts.shape[0] > 0:
        edge_count = int(pair_counts[1])
    stiffness = p[_P_SELF_K]
    friction = p[_P_SELF_FRICTION]
    row = wp.tid()
    while row < edge_count:
        first, second = int(first_edges[row]), int(second_edges[row])
        s0 = edge_spheres[first]
        s1 = edge_spheres[second]
        dx, dy, dz = s0[0] - s1[0], s0[1] - s1[1], s0[2] - s1[2]
        r_lim = s0[3] + s1[3] + radius
        if dx * dx + dy * dy + dz * dz <= r_lim * r_lim:
            ids = wp.vec4i(edges[first, 0], edges[first, 1], edges[second, 0], edges[second, 1])
            hit, separation, st = _ee_cull_and_closest(x[ids[0]], x[ids[1]], x[ids[2]], x[ids[3]], radius,
                                                       edge_epsilon)
            if hit:
                weights = wp.vec4(1.0 - st[0], st[0], st[1] - 1.0, -st[1])
                _scatter_contact_gradient(separation, ids, weights, x, current, radius, stiffness, friction, epsilon,
                                          gradient)
        row += stride


class GameEnergy:
    """The objective of one substep, with live buffers. It takes the place of
    ``solver.energy`` (same ``gradient`` and ``evaluate`` as the release).

    ``released``: the energy that the solver built (tet elasticity over the
    physical energy). Only its self-contact energy VALUE is used, in
    ``evaluate``. The stiffness goes to it as an argument there.
    """

    def __init__(self, model, solver_config, released):
        wp.init()
        self.model = model
        self.solver_config = solver_config
        self.released = released
        device = model.rest.device
        self.device = device
        config = model.config
        material = model.tet_material
        self.dt = float(config.dt)
        self.launcher = KernelLauncher()
        sm_count = wp.get_device(str(device)).sm_count
        self.contact_launch_size = sm_count * 16 * 256
        vertices = len(model.rest)

        def zeros(*shape, dtype=torch.float32):
            return torch.zeros(shape, dtype=dtype, device=device)

        # live buffers
        self.params = zeros(P_SIZE)
        self.step = zeros(STEP_SIZE)
        self.dt_damped = zeros(1)                        # dt * exp(-damping rate * dt): the predictor's time step
        self.gravity_step = zeros(3)                     # gravity * dt^2: the predictor's fall
        self.tet_scale = torch.ones(len(model.tets), dtype=torch.float32, device=device)
        self.handle_ids = zeros(HANDLES, HANDLE_ROWS, dtype=torch.int32)
        self.handle_weights = zeros(HANDLES, HANDLE_ROWS)
        self.handle_counts = zeros(HANDLES, dtype=torch.int32)
        self.handle_stiffness = zeros(HANDLES)
        self.handle_cap = zeros(HANDLES)
        self.box_axes = torch.eye(3, dtype=torch.float32, device=device).repeat(BOXES, 1, 1).contiguous()
        self.box_half = zeros(BOXES, 4)                  # half size (rounding included) and rounding; 0 = off

        mu, lam = material.lame
        self.set_params({
            P_ROOM_K: config.body_contact_stiffness, P_ROOM_RADIUS: config.body_contact_radius,
            P_ROOM_FRICTION: material.friction, P_FRICTION_EPS: config.friction_eps * config.dt,
            P_MU: mu, P_LAMBDA: lam, P_SELF_K: config.cloth_contact_stiffness,
            P_SELF_FRICTION: material.friction if material.cloth_friction is None else material.cloth_friction,
            P_BOX_K: config.body_contact_stiffness, P_BOX_FRICTION: material.friction,
        })
        self.set_gravity((0.0, -float(config.gravity), 0.0))
        self.set_damping(float(config.damping_rate))
        far = 1.0e6                                      # no room until one is set
        self.step[S_ROOM_MIN:S_ROOM_MIN + 3] = -far
        self.step[S_ROOM_MAX:S_ROOM_MAX + 3] = far

        # static arrays (the tensors stay alive here)
        self._mass = model.vertex_mass.contiguous()
        self._faces = model.faces.int().contiguous()
        self._edges = model.edges.int().contiguous()
        self._tets = model.tets.to(torch.int32).contiguous()
        self._dm_inverse = model.tet_dm_inverse.contiguous()
        volume = model.tet_volume if model.tet_stiffness_scale is None else model.tet_volume * model.tet_stiffness_scale
        self._volume = volume.contiguous()
        self._face_spheres = model.rest.new_empty((len(self._faces), 4))
        self._edge_spheres = model.rest.new_empty((len(self._edges), 4))
        self._empty_spheres = from_torch(model.rest.new_empty((0, 4)), dtype=wp.vec4)
        self._empty_counts = from_torch(self._faces.new_empty(0, dtype=torch.int32))
        self._handle_values = zeros(HANDLES)
        self._handle_pull = zeros(HANDLES, 3)
        self._vertex_count = vertices

    # ----- writes (the host, between two substeps) --------------------------

    def set_params(self, values: dict) -> None:
        for index, value in values.items():
            self.params[index] = float(value)

    def set_gravity(self, vector) -> None:
        gravity = torch.as_tensor([float(v) for v in vector], dtype=torch.float32, device=self.device)
        self.params[P_GRAVITY:P_GRAVITY + 3] = gravity
        self.gravity_step.copy_(gravity * (self.dt * self.dt))

    def set_damping(self, rate: float) -> None:
        self.damping_rate = float(rate)
        self.dt_damped.fill_(self.dt * math.exp(-self.damping_rate * self.dt))

    def set_material(self, mu: float, lam: float) -> None:
        self.set_params({P_MU: mu, P_LAMBDA: lam})

    def set_handle(self, slot: int, ids, weights, stiffness: float, cap: float) -> None:
        """Vertices (solver order) and weights of one handle. The weights are
        scaled to a sum of 1. ``stiffness`` 0 turns the handle off."""
        ids = torch.as_tensor(ids, dtype=torch.int32, device=self.device).flatten()
        weights = torch.as_tensor(weights, dtype=torch.float32, device=self.device).flatten()
        if len(ids) > HANDLE_ROWS:                       # keep the heaviest rows
            keep = torch.topk(weights, HANDLE_ROWS).indices
            ids, weights = ids[keep], weights[keep]
        total = float(weights.sum())
        if len(ids) == 0 or total <= 0.0:
            self.clear_handle(slot)
            return
        self.handle_stiffness[slot] = 0.0                # off while its rows change
        self.handle_ids[slot, :len(ids)] = ids
        self.handle_weights[slot, :len(ids)] = weights / total
        self.handle_counts[slot] = len(ids)
        self.handle_cap[slot] = float(cap)
        self.handle_stiffness[slot] = float(stiffness)

    def set_handle_strength(self, slot: int, stiffness: float, cap: float | None = None) -> None:
        if cap is not None:
            self.handle_cap[slot] = float(cap)
        self.handle_stiffness[slot] = float(stiffness)

    def clear_handle(self, slot: int) -> None:
        self.handle_stiffness[slot] = 0.0
        self.handle_counts[slot] = 0

    def set_box(self, slot: int, half, rounding: float, axes=None) -> None:
        """Size of one kinematic box: half size with the rounding included,
        and its axes as the rows of a rotation matrix. A zero size is off."""
        self.box_half[slot] = torch.as_tensor([*[float(v) for v in half], float(rounding)], dtype=torch.float32,
                                              device=self.device)
        if axes is not None:
            self.box_axes[slot] = torch.as_tensor(axes, dtype=torch.float32, device=self.device)

    def clear_box(self, slot: int) -> None:
        self.box_half[slot] = 0.0

    # ----- hooks of the patched solver (third_party/nedo/PATCHES.md) --------

    def load_controls(self, control) -> None:
        """Before each substep, in the graph's own buffers: the row of this substep."""
        row = getattr(control, "game", None)
        if row is not None:
            self.step.copy_(row)

    def predict(self, positions, velocity):
        """Where inertia alone takes each vertex in this substep (live damping)."""
        return positions + self.dt_damped * velocity

    def predictor_target(self, inertial):
        """The target of the predictor: the inertial position plus the fall (live gravity)."""
        return inertial + self.gravity_step

    # ----- the objective ---------------------------------------------------

    def _vertex_inputs(self, candidate, inertial, current):
        return [(candidate, wp.vec3), (inertial, wp.vec3), (current, wp.vec3), self._mass, 1.0 / (self.dt * self.dt),
                self.params, self.step, (self.box_axes, wp.mat33), (self.box_half, wp.vec4)]

    def _handle_inputs(self, candidate):
        return [(candidate, wp.vec3), self.step, self.handle_ids, self.handle_weights, self.handle_counts,
                self.handle_stiffness, self.handle_cap]

    @torch.no_grad()
    def gradient(self, candidate, inertial, current, body_contact=None, *, cloth_pairs, cloth_stiffness=None,
                 body_stiffness=None, pair_counts=None):
        config = self.model.config
        gradient = torch.empty_like(candidate)
        grad_arg = (gradient, wp.vec3)
        x = (candidate, wp.vec3)
        epsilon = config.friction_eps * config.dt
        launch = self.launcher.launch
        with wp.ScopedStream(warp_stream(candidate.device), sync_enter=False, sync_exit=False):
            launch(game_vertex_gradient, self._vertex_count, inputs=[*self._vertex_inputs(candidate, inertial, current),
                                                                     grad_arg])
            launch(game_handle_gradient, HANDLES, inputs=[*self._handle_inputs(candidate), grad_arg])
            launch(game_tet_gradient, len(self._tets),
                   inputs=[x, self._tets, (self._dm_inverse, wp.mat33), self._volume, self.tet_scale, self.params,
                           grad_arg])
            if cloth_pairs is not None:
                counts = self._empty_counts if pair_counts is None else pair_counts
                vt_cap = len(cloth_pairs.vertex_ids)
                ee_cap = len(cloth_pairs.edge_a)
                radius = config.cloth_contact_radius
                if vt_cap or ee_cap:
                    face_spheres = (self._face_spheres, wp.vec4) if vt_cap else self._empty_spheres
                    edge_spheres = (self._edge_spheres, wp.vec4) if ee_cap else self._empty_spheres
                    count = max(len(self._faces) if vt_cap else 0, len(self._edges) if ee_cap else 0)
                    launch(build_primitive_spheres, count, inputs=[x, self._faces, self._edges, face_spheres,
                                                                   edge_spheres])
                if vt_cap:
                    stride = min(vt_cap, self.contact_launch_size)
                    launch(game_vt_gradient, stride,
                           inputs=[x, (current, wp.vec3), self._faces, face_spheres, cloth_pairs.vertex_ids,
                                   cloth_pairs.face_ids, radius, self.params, epsilon, counts, stride, grad_arg])
                if ee_cap:
                    stride = min(ee_cap, self.contact_launch_size)
                    launch(game_ee_gradient, stride,
                           inputs=[x, (current, wp.vec3), self._edges, edge_spheres, cloth_pairs.edge_a,
                                   cloth_pairs.edge_b, radius, self.params, epsilon, self.solver_config.edge_eps,
                                   counts, stride, grad_arg])
        return gradient

    @torch.no_grad()
    def tet_energies(self, positions) -> torch.Tensor:
        """The elastic energy of each tet in joules, in the tet order of the model (a read-out, not the frame
        loop). Zero at rest."""
        tets = positions.new_zeros(len(self._tets))
        with wp.ScopedStream(warp_stream(positions.device), sync_enter=False, sync_exit=False):
            self.launcher.launch(game_tet_values, len(self._tets),
                                 inputs=[(positions, wp.vec3), self._tets, (self._dm_inverse, wp.mat33), self._volume,
                                         self.tet_scale, self.params, tets])
        return tets

    @torch.no_grad()
    def evaluate(self, candidate, inertial, current, body_contact=None, *, cloth_pairs, cloth_stiffness=None,
                 body_stiffness=None):
        """The value of the objective and its terms (a host path: tests and
        energy read-outs, not the frame loop)."""
        values = candidate.new_zeros((4, self._vertex_count))
        tets = candidate.new_zeros(len(self._tets))
        with wp.ScopedStream(warp_stream(candidate.device), sync_enter=False, sync_exit=False):
            self.launcher.launch(game_vertex_values, self._vertex_count,
                                 inputs=[*self._vertex_inputs(candidate, inertial, current), values])
            self.launcher.launch(game_handle_values, HANDLES,
                                 inputs=[*self._handle_inputs(candidate), self._handle_values,
                                         (self._handle_pull, wp.vec3)])
            self.launcher.launch(game_tet_values, len(self._tets),
                                 inputs=[(candidate, wp.vec3), self._tets, (self._dm_inverse, wp.mat33), self._volume,
                                         self.tet_scale, self.params, tets])
        inertia, weight, contact, work = values.sum(1).unbind()
        terms = {"inertia": inertia, "gravity": weight, "room_contact": contact, "room_friction": work,
                 "handles": self._handle_values.sum(), "tet_elasticity": tets.sum()}
        zero = candidate.new_zeros(())
        terms["cloth_contact"], terms["cloth_friction"] = zero, zero
        if cloth_pairs is not None and len(cloth_pairs.vertex_ids) + len(cloth_pairs.edge_a):
            _, released = self.released.base.evaluate(
                candidate, inertial, current, None, cloth_pairs=cloth_pairs,
                cloth_stiffness=float(self.params[P_SELF_K]))
            terms["cloth_contact"], terms["cloth_friction"] = released["cloth_contact"], released["cloth_friction"]
        return torch.stack(tuple(terms.values())).sum(), terms

    @torch.no_grad()
    def handle_pull(self, positions) -> torch.Tensor:
        """The force (N) of each handle on the body at ``positions`` (solver
        frame), shape (HANDLES, 3). A host read-out for the tools."""
        with wp.ScopedStream(warp_stream(positions.device), sync_enter=False, sync_exit=False):
            self.launcher.launch(game_handle_values, HANDLES,
                                 inputs=[*self._handle_inputs(positions), self._handle_values,
                                         (self._handle_pull, wp.vec3)])
        return self._handle_pull.clone()
