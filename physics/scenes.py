"""Passive proxy scenes for T0 to T3 (build specification, M0).

They use the released energies only: tet elasticity, self contact, and
contact with collider meshes. No pose springs, no MuJoCo, no GameEnergy.

* T0 / T1 proxy, ``drop_scene``: the body falls onto a floor collider.
* T2 proxy, ``squash_scene``: a plate collider comes down on the resting
  body, holds, and lifts.
* T3 proxy, ``throw_scene``: wall colliders and a prescribed launch velocity
  (0.85 x the speed target for every candidate, see ``physics.bench``).

Pose. A passive body that stands upright falls over, and when and where it
falls is chance: it differs between a candidate and its reference whatever
the solver quality. So the T1 and T2 proxies start from a stable pose, the
body lying on its back (``LYING``). T0 stays upright: it exists to record the
slump.

Room: 2.4 m wide (x), 1.5 m high (y), 1.6 m deep (z), floor at y = 0.
Every wall is its own closed box, so each is one contact component (fact 5).
"""
from __future__ import annotations

import numpy as np

from .meshes import TetMesh, tet_ball
from .sim import ColliderPart, SceneSpec, SimSettings, box_part

__all__ = [
    "ROOM", "placeholder_buddy", "room_colliders", "floor_collider", "drop_scene", "squash_scene",
    "throw_scene", "proxy_scene", "PROXY_TESTS", "collider_depth", "smooth_step", "LYING", "plate_reaction",
    "T2_LOAD_MASSES", "collider_gaps",
]

ROOM = {"width": 2.4, "height": 1.5, "depth": 1.6, "wall": 0.5}
PROXY_TESTS = ("T0", "T1", "T2", "T3")
SPEED_FRACTION = 0.85      # section 7: launch and clamp below 0.85 * v_max
# Rotation (degrees about x, y, z) that lays a body that faces +Z on its back:
# +Z turns to +Y (up), the head points to -Z.
LYING = (-90.0, 0.0, 0.0)
T2_LOAD_MASSES = 10.0      # the real T2: a weight of 10 buddy masses


def placeholder_buddy(levels: int = 3) -> TetMesh:
    """A stand-in for Boop until the character mesh exists: an egg 0.3 m wide
    and 0.4 m tall, feet on y = 0. 2,057 vertices at ``levels`` 3."""
    ball = tet_ball(0.15, levels=levels)
    verts = ball.verts * np.array([1.0, 0.2 / 0.15, 1.0])
    verts[:, 1] -= verts[:, 1].min()
    return TetMesh(verts, ball.tets, "placeholder-buddy", dict(ball.vertex_sets),
                   meta={"kind": "placeholder-buddy", "levels": levels})


def floor_collider(side: float = 3.0, thickness: float = ROOM["wall"]) -> ColliderPart:
    return box_part((0.0, -thickness / 2.0, 0.0), (side, thickness, side), name="floor")


def room_colliders(size=None) -> list:
    """Floor, ceiling and four walls as six separate boxes. ``size``: width,
    height and depth in metres (the room of M0 when it is None). The floor is
    at y = 0 and the room is centred on x = 0 and z = 0."""
    w, h, d = (ROOM["width"], ROOM["height"], ROOM["depth"]) if size is None else (float(v) for v in size)
    t = ROOM["wall"]
    span_x, span_z, span_y = w + 2 * t, d + 2 * t, h + 2 * t
    return [
        box_part((0.0, -t / 2, 0.0), (span_x, t, span_z), name="floor"),
        box_part((0.0, h + t / 2, 0.0), (span_x, t, span_z), name="ceiling"),
        box_part((-(w + t) / 2, h / 2, 0.0), (t, span_y, span_z), name="wall-x-"),
        box_part(((w + t) / 2, h / 2, 0.0), (t, span_y, span_z), name="wall-x+"),
        box_part((0.0, h / 2, -(d + t) / 2), (span_x, span_y, t), name="wall-z-"),
        box_part((0.0, h / 2, (d + t) / 2), (span_x, span_y, t), name="wall-z+"),
    ]


def smooth_step(x: float) -> float:
    """0 at x <= 0, 1 at x >= 1, zero slope at both ends (quintic)."""
    x = min(max(float(x), 0.0), 1.0)
    return x * x * x * (10.0 + x * (6.0 * x - 15.0))


def _placed(mesh: TetMesh, lowest: float, tilt_degrees=(0.0, 0.0, 0.0)) -> np.ndarray:
    verts = mesh.verts.copy()
    centre = (verts.min(0) + verts.max(0)) / 2.0
    verts -= centre
    for axis, degrees in enumerate(tilt_degrees):
        if degrees:
            angle = np.radians(degrees)
            c, s = np.cos(angle), np.sin(angle)
            i, j = [(1, 2), (2, 0), (0, 1)][axis]
            rot = np.eye(3)
            rot[i, i], rot[i, j], rot[j, i], rot[j, j] = c, -s, s, c
            verts = verts @ rot.T
    verts[:, 0] += 0.0
    verts[:, 1] += lowest - verts[:, 1].min()
    return verts


def drop_scene(mesh: TetMesh, *, height: float = 0.8, duration: float = 3.0, tilt_degrees=(0.0, 0.0, 0.0),
               name: str = "drop") -> SceneSpec:
    """The body is released with its lowest point ``height`` above the floor."""
    positions = _placed(mesh, height, tilt_degrees)
    return SceneSpec(name=name, mesh=mesh, positions=positions, velocity=np.zeros_like(positions),
                     colliders=[floor_collider()], duration=duration,
                     meta={"proxy": "drop", "height": height, "tilt_degrees": list(tilt_degrees)})


def squash_scene(mesh: TetMesh, *, squash: float = 0.4, settle: float = 0.5, lower: float = 0.5,
                 hold: float = 0.5, lift: float = 0.25, recover: float = 1.0, rest_gap: float = 0.002,
                 tilt_degrees=(0.0, 0.0, 0.0), name: str = "squash") -> SceneSpec:
    """A plate comes down on the resting body until the gap between plate and
    floor is ``(1 - squash)`` of the body's height, holds, then lifts.

    Timeline: settle, lower, hold (0.5 s as in T2), lift, recover.
    ``meta["lift_end"]`` is the time the plate is back up: recovery is
    measured from there. ``tilt_degrees`` turns the body first (``LYING``).
    """
    positions = _placed(mesh, rest_gap, tilt_degrees)
    body_height = float(np.ptp(positions[:, 1]))
    top = float(positions[:, 1].max())
    thickness = 0.1
    start_gap = 0.05                       # plate starts this far above the body
    travel = start_gap + squash * body_height
    t1, t2, t3 = settle, settle + lower, settle + lower + hold
    t4 = t3 + lift

    def offset_at(time: float) -> np.ndarray:
        if time <= t2:
            down = smooth_step((time - t1) / lower)
        else:
            down = 1.0 - smooth_step((time - t3) / lift)
        return np.array([0.0, -travel * down, 0.0])

    plate = box_part((0.0, top + start_gap + thickness / 2.0, 0.0), (0.8, thickness, 0.8),
                     name="plate", offset_at=offset_at)
    peak_speed = 1.875 * travel / min(lower, lift)       # quintic smooth step
    return SceneSpec(name=name, mesh=mesh, positions=positions, velocity=np.zeros_like(positions),
                     colliders=[floor_collider(), plate], duration=t4 + recover,
                     meta={"proxy": "squash", "squash": squash, "body_height": body_height,
                           "tilt_degrees": list(tilt_degrees), "plate_thickness": thickness,
                           "lower_start": t1, "hold_start": t2, "hold_end": t3, "lift_end": t4,
                           "plate_travel": travel, "plate_peak_speed": peak_speed,
                           "plate_rest_y": top + start_gap})


def throw_scene(mesh: TetMesh, speed: float, *, direction=(0.80, 0.33, 0.50), start=None,
                spin=(0.0, 0.0, 0.0), duration: float = 2.0, name: str = "throw", room=None) -> SceneSpec:
    """The body starts in the room with a rigid launch velocity of ``speed``
    m/s along ``direction``. The default direction hits the +x wall, then the
    +z wall and the ceiling or floor: three bounces in well under 2 s at 6 m/s
    and above. ``spin`` is an angular velocity (rad/s) about the centre.
    ``room``: width, height and depth of the room (the room of M0 when it is
    None). The default ``start`` is a quarter of the width and an eighth of
    the depth from the centre: (-0.6, 0.55, -0.2) in the room of M0."""
    width, _, depth = (ROOM["width"], ROOM["height"], ROOM["depth"]) if room is None else (float(v) for v in room)
    if start is None:
        start = (-0.25 * width, 0.55, -0.125 * depth)
    positions = _placed(mesh, 0.0)
    centre = (positions.min(0) + positions.max(0)) / 2.0
    positions = positions - centre + np.asarray(start, dtype=np.float64)
    direction = np.asarray(direction, dtype=np.float64)
    direction = direction / np.linalg.norm(direction)
    velocity = np.tile(direction * float(speed), (len(positions), 1))
    spin = np.asarray(spin, dtype=np.float64)
    if spin.any():
        velocity = velocity + np.cross(spin, positions - np.asarray(start, dtype=np.float64))
    return SceneSpec(name=name, mesh=mesh, positions=positions, velocity=velocity,
                     colliders=room_colliders(room), duration=duration,
                     meta={"proxy": "throw", "speed": float(speed), "direction": direction.tolist(),
                           "start": list(start), "room": None if room is None else [float(v) for v in room]})


def proxy_scene(test: str, mesh: TetMesh, settings: SimSettings, **options) -> SceneSpec:
    """The passive proxy of a test by its name (T0, T1, T2, T3).

    T0 is upright. T1 and T2 start lying on the back unless ``tilt_degrees``
    is given. T3 uses ``0.85 * settings.v_max`` unless ``speed`` is given.

    ``analytic=True`` gives the same scene for the solver of the game
    (``physics.sim.make_sim`` then builds a ``GameSim``): the floor and the
    walls are the analytic planes of ``GameEnergy`` and the plate of T2 is a
    kinematic box. The box colliders stay in the scene: the depth and the
    load are measured against them as before.
    """
    test = test.upper()
    options = {k: tuple(v) if isinstance(v, list) else v for k, v in options.items()}
    if options.pop("analytic", False):
        scene = proxy_scene(test, mesh, settings, **options)
        scene.name += "-game"
        scene.meta["analytic"] = True
        return scene
    if test == "T0":
        return drop_scene(mesh, **{"height": 0.8, "name": "T0-drop", **options})
    if test == "T1":
        return drop_scene(mesh, **{"height": 1.0, "name": "T1-proxy-drop", "tilt_degrees": LYING, **options})
    if test == "T2":
        return squash_scene(mesh, **{"name": "T2-proxy-squash", "tilt_degrees": LYING, **options})
    if test == "T3":
        speed = options.pop("speed", SPEED_FRACTION * settings.v_max)
        return throw_scene(mesh, speed, **{"name": "T3-proxy-throw", **options})
    raise ValueError(f"unknown test {test!r}")


def collider_depth(positions, scene: SceneSpec, time: float = 0.0) -> float:
    """Deepest penetration (metres) of any body vertex into any box collider.

    The first half of ``depth`` in section 10 (the second half, prop surface
    samples inside the body, needs props and comes with M3). Colliders here
    are axis-aligned boxes: the depth of a point inside a box is its distance
    to the nearest face.
    """
    points = positions.detach().cpu().numpy() if hasattr(positions, "detach") else np.asarray(positions)
    points = points.astype(np.float64)
    deepest = 0.0
    for part in scene.colliders:
        verts = np.asarray(part.vertices, dtype=np.float64)
        if part.offset_at is not None:
            verts = verts + np.asarray(part.offset_at(time), dtype=np.float64)
        lo, hi = verts.min(0), verts.max(0)
        inside = ((points > lo) & (points < hi)).all(1)
        if inside.any():
            p = points[inside]
            depth = np.minimum(p - lo, hi - p).min(1)
            deepest = max(deepest, float(depth.max()))
    return deepest


def collider_gaps(positions, scene: SceneSpec, time: float = 0.0) -> dict:
    """Smallest distance (metres) of any body vertex to each box collider, by
    the name of the part. Zero when a vertex is inside the box."""
    points = positions.detach().cpu().numpy() if hasattr(positions, "detach") else np.asarray(positions)
    points = points.astype(np.float64)
    gaps = {}
    for part in scene.colliders:
        verts = np.asarray(part.vertices, dtype=np.float64)
        if part.offset_at is not None:
            verts = verts + np.asarray(part.offset_at(time), dtype=np.float64)
        lo, hi = verts.min(0), verts.max(0)
        distance = np.linalg.norm(np.maximum(np.maximum(lo - points, points - hi), 0.0), axis=1)
        gaps[part.name] = min(float(distance.min()), gaps.get(part.name, float("inf")))
    return gaps


def plate_reaction(positions, scene: SceneSpec, time: float, settings: SimSettings, part: str = "plate") -> float:
    """Force (newtons, upward on the plate) that the body puts on the moving
    plate of a squash scene, from the released penalty law: a vertex at a gap
    ``g`` below the plate's lower face, inside the contact radius ``r``, pushes
    with ``k * (r - g)**2 / r`` (``nedo/energy/contact.py:11-14``).

    It is how the T2 proxy gets the load of the real test: the squash is set
    so that this force is the weight of ``T2_LOAD_MASSES`` buddy masses.
    """
    points = positions.detach().cpu().numpy() if hasattr(positions, "detach") else np.asarray(positions)
    points = points.astype(np.float64)
    radius, stiffness = settings.body_contact_radius, settings.body_contact_stiffness
    total = 0.0
    for collider in scene.colliders:
        if collider.name != part:
            continue
        verts = np.asarray(collider.vertices, dtype=np.float64)
        if collider.offset_at is not None:
            verts = verts + np.asarray(collider.offset_at(time), dtype=np.float64)
        lo, hi = verts.min(0), verts.max(0)
        under = (points[:, 0] > lo[0]) & (points[:, 0] < hi[0]) & (points[:, 2] > lo[2]) & (points[:, 2] < hi[2])
        gap = lo[1] - points[under, 1]                       # signed: below zero is inside the plate
        gap = gap[gap > -0.5 * (hi[1] - lo[1])]              # the closest face is the lower one
        penetration = np.maximum(radius - gap, 0.0)
        total += float((stiffness * penetration**2 / radius).sum())
    return total
