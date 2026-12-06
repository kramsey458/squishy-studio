"""Passive proxy scenes for T0 to T3 (build specification, M0).

They use the released energies only: tet elasticity, self contact, and
contact with collider meshes. No pose springs, no MuJoCo, no GameEnergy.

* T0 / T1 proxy, ``drop_scene``: the body falls onto a floor collider.
* T2 proxy, ``squash_scene``: a plate collider comes down on the resting
  body, holds, and lifts.
* T3 proxy, ``throw_scene``: wall colliders and a prescribed launch velocity
  of ``0.85 * v_max``.

Room: 2.4 m wide (x), 1.5 m high (y), 1.6 m deep (z), floor at y = 0.
Every wall is its own closed box, so each is one contact component (fact 5).
"""
from __future__ import annotations

import numpy as np

from .meshes import TetMesh, tet_ball
from .sim import ColliderPart, SceneSpec, SimSettings, box_part

__all__ = [
    "ROOM", "placeholder_buddy", "room_colliders", "floor_collider", "drop_scene", "squash_scene",
    "throw_scene", "proxy_scene", "PROXY_TESTS", "collider_depth", "smooth_step",
]

ROOM = {"width": 2.4, "height": 1.5, "depth": 1.6, "wall": 0.5}
PROXY_TESTS = ("T0", "T1", "T2", "T3")
SPEED_FRACTION = 0.85      # section 7: launch and clamp below 0.85 * v_max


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


def room_colliders() -> list:
    """Floor, ceiling and four walls as six separate boxes."""
    w, h, d, t = ROOM["width"], ROOM["height"], ROOM["depth"], ROOM["wall"]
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
                 name: str = "squash") -> SceneSpec:
    """A plate comes down on the resting body until the gap between plate and
    floor is ``(1 - squash)`` of the body's height, holds, then lifts.

    Timeline: settle, lower, hold (0.5 s as in T2), lift, recover.
    ``meta["lift_end"]`` is the time the plate is back up: recovery is
    measured from there.
    """
    positions = _placed(mesh, rest_gap)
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
                           "lower_start": t1, "hold_start": t2, "hold_end": t3, "lift_end": t4,
                           "plate_travel": travel, "plate_peak_speed": peak_speed,
                           "plate_rest_y": top + start_gap})


def throw_scene(mesh: TetMesh, speed: float, *, direction=(0.80, 0.33, 0.50), start=(-0.6, 0.55, -0.2),
                spin=(0.0, 0.0, 0.0), duration: float = 2.0, name: str = "throw") -> SceneSpec:
    """The body starts in the room with a rigid launch velocity of ``speed``
    m/s along ``direction``. The default direction hits the +x wall, then the
    +z wall and the ceiling or floor: three bounces in well under 2 s at 6 m/s
    and above. ``spin`` is an angular velocity (rad/s) about the centre."""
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
                     colliders=room_colliders(), duration=duration,
                     meta={"proxy": "throw", "speed": float(speed), "direction": direction.tolist(),
                           "start": list(start)})


def proxy_scene(test: str, mesh: TetMesh, settings: SimSettings, **options) -> SceneSpec:
    """The passive proxy of a test by its name (T0, T1, T2, T3).

    T3 uses ``0.85 * settings.v_max`` unless ``speed`` is given.
    """
    test = test.upper()
    if test == "T0":
        return drop_scene(mesh, **{"height": 0.8, "name": "T0-drop", **options})
    if test == "T1":
        return drop_scene(mesh, **{"height": 1.0, "name": "T1-proxy-drop", **options})
    if test == "T2":
        return squash_scene(mesh, **{"name": "T2-proxy-squash", **options})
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
