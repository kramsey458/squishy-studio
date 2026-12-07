"""Charged throw of a toy prop, and swept contact for fast props (CPU stand-in).

The gesture (no protocol change: the server sees the press, the pointer and
the release, and measures the hold itself):

- Press with the ball, the crate or the bowling ball. The prop appears on the
  camera side of the aimed point, as before.
- Hold the pointer still: the charge builds with the hold time.
- Let go: the prop flies at the aimed point with the speed of that charge.
- A hold shorter than ``tap_s`` is a tap: the throw of before, unchanged.
- A press that moves ``hold_radius_m`` or more from the press point (on the
  drag plane through the prop) is the carry and fling of before, with no charge.

The hold time is counted in server ticks (game time over the time scale, so
real seconds also in slow motion). A command-log replay gives the same throw.

A launched prop (charged, slingshot or flung) may fly at any speed up to the
safety limit (server/limits.py). Its own cap starts at its launch speed and
only goes down while it flies. Any prop faster than ``SWEEP_FROM_MS`` moves
about its radius or more in one substep, so its path in each substep is
tested against Boop's vertices before the discrete contact test: the exact
time of first touch for a sphere and for a box. The prop is put back to that
point plus a small skin, and the discrete test then makes the contact. The
room needs no sweep: the room is a box, and the clamp of the prop centre to
the box (shrunk by the prop size) cannot be crossed by a straight path.

All numbers are data in ``CHARGED_THROW``. ``hello_info()`` gives them to the
client (``HELLO.charged_throw``, docs/PROTOCOL.md section 8). While a charge
builds, the server sends a marker of kind ``MARKER_CHARGE`` with the live
charge. These are stand-in numbers, not numbers of the real solver.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .limits import SAFETY_SPEED_MS, SANE_SPEED_MS
from .protocol import MARKER_CHARGE, MarkerRecord

# Prop kind -> (tool id, launch speed at charge 0, launch speed at charge 1), m/s.
# Charge 0 is the tap speed of before, so a charge starts where a tap ends.
_SPEEDS: dict[int, tuple[int, float, float]] = {
    0: (3, 6.2, 30.0),  # ball, 0.85 kg
    1: (4, 5.4, 26.0),  # crate, 2.4 kg
    2: (5, 5.8, 32.0),  # bowling ball, 7.5 kg
}

CHARGED_THROW: dict[str, Any] = {
    # A hold shorter than this is a tap (the throw of before).
    "tap_s": 0.15,
    # After the tap window, the charge rises linearly from 0 to 1 in this time.
    "ramp_s": 0.90,
    # Hold time from the press to full charge (tap_s + ramp_s).
    "full_s": 1.05,
    # The pointer must stay this near the press point, on the drag plane through
    # the prop (the plane that faces the camera). Also the tap and fling split.
    "hold_radius_m": 0.06,
    # The highest speed of a thrown prop, m/s: the one safety limit of the play
    # room (server/limits.py). There is no felt cap: a long slingshot pull goes
    # past "at_full" with no ceiling that a player can reach (docs/MVP.md).
    "speed_cap": SAFETY_SPEED_MS,
    # Past this speed a throw is absurd: the aim arrow shows the danger.
    "sane_speed": SANE_SPEED_MS,
    # Overcharge: a still hold past full_s keeps going. The speed grows by e for
    # each over_s more seconds, from at_full up to speed_cap (no felt cap).
    "over_s": 0.8,
    # Launch speed is linear in the charge: at_zero + (at_full - at_zero) * charge.
    "props": [
        {"kind": k, "tool": t, "at_zero": v0, "at_full": v1}
        for k, (t, v0, v1) in sorted(_SPEEDS.items())
    ],
    # Swept contact: after the first touch, the prop goes this share of its
    # inner radius into Boop, so the discrete test sees the contact.
    "skin": 0.25,
    "marker_kind": MARKER_CHARGE,
}

# The size of a thrown prop, set by the player (the owner, 2026-12-07: "i now ball can control
# force but size would be nice"). A scale factor of the prop's own radius (a box: its half
# sides). The mass grows with the cube of the scale (the same density), so a big ball hits
# like a big ball. 1 is the prop of before. 0.25 makes a ball a marble (3.2 cm). No felt cap
# (docs/MVP.md): the limits are safety limits of the stand-in. Below 0.25 the smallest props
# are smaller than the contact floor of Boop's points (1.5 cm). The largest size of each kind
# is the largest size that the stand-in survives at 30 to 400 m/s in all four materials,
# less one or two runs at the edge of the stretch rule: a ball 4 (a boulder 0.52 m wide,
# more than one and a half times Boop's height), a bowling ball 3 (0.57 m wide), a crate 2
# (0.34 m wide: from 3 its corners overstretch Jelly's skin). The runs at the edge are in
# docs/worklog/room-tune.md. The live room also limits the radius (``prop_scale_for_room``).
# Measured: tests/server/measure_room_tune.py.
PROP_SIZE_MIN: float = 0.25
PROP_SIZE_MAX_BY_KIND: dict[int, float] = {0: 4.0, 1: 2.0, 2: 3.0}
PROP_SIZE_MAX: float = max(PROP_SIZE_MAX_BY_KIND.values())
# A prop's radius may be at most this share of the smaller of the room's height and depth.
PROP_ROOM_SHARE: float = 0.45
CHARGED_THROW["prop_size"] = [PROP_SIZE_MIN, PROP_SIZE_MAX]
for _p in CHARGED_THROW["props"]:
    _p["size_max"] = PROP_SIZE_MAX_BY_KIND[int(_p["kind"])]

TAP_S: float = float(CHARGED_THROW["tap_s"])
RAMP_S: float = float(CHARGED_THROW["ramp_s"])
HOLD_RADIUS_M: float = float(CHARGED_THROW["hold_radius_m"])
CHARGED_SPEED_CAP: float = float(CHARGED_THROW["speed_cap"])
SKIN: float = float(CHARGED_THROW["skin"])
# A prop faster than this gets the swept contact in each substep (m/s): the
# smallest prop (radius 0.06 m) moves 0.03 m, half its radius, in a 1/300 s substep.
SWEEP_FROM_MS: float = 9.0
# A vertex this near the aimed point anchors the aim to Boop's body.
_ANCHOR_DIST = 0.04


def hello_info() -> dict[str, Any]:
    """The constants for ``HELLO.charged_throw`` (a copy)."""
    out = dict(CHARGED_THROW)
    out["props"] = [dict(p) for p in CHARGED_THROW["props"]]
    out["prop_size"] = list(CHARGED_THROW["prop_size"])
    return out


def prop_scale_for_room(
    scale: float, base_radius: float, room_min: np.ndarray, room_max: np.ndarray, kind: int | None = None
) -> float:
    """The player's prop size, held inside the safety limits and inside the live room.

    ``base_radius`` is the prop's own outer radius at scale 1 (a box: its largest half side).
    ``kind`` picks the largest size of that prop kind (``PROP_SIZE_MAX_BY_KIND``).
    """
    s = float(scale)
    if not math.isfinite(s) or s <= 0.0:
        return 1.0
    s_max = PROP_SIZE_MAX_BY_KIND.get(int(kind), PROP_SIZE_MAX) if kind is not None else PROP_SIZE_MAX
    s = min(s_max, max(PROP_SIZE_MIN, s))
    room = float(min(room_max[1] - room_min[1], room_max[2] - room_min[2]))
    if base_radius > 1e-6 and room > 0.0:
        s = min(s, PROP_ROOM_SHARE * room / base_radius)
    return round(max(PROP_SIZE_MIN, s), 4)


def charge_of(hold_s: float) -> float | None:
    """Charge 0..1 for a still hold of ``hold_s`` seconds, or None for a tap."""
    if hold_s < TAP_S - 1e-9:
        return None
    return max(0.0, min(1.0, (hold_s - TAP_S) / RAMP_S))


def launch_speed(kind: int, charge: float) -> float:
    _tool, v0, v1 = _SPEEDS.get(int(kind), _SPEEDS[2])
    c = max(0.0, min(1.0, float(charge)))
    return min(CHARGED_SPEED_CAP, v0 + (v1 - v0) * c)


def hold_speed(kind: int, hold_s: float) -> float:
    """Launch speed of a still hold of ``hold_s`` seconds (0 for a tap).

    Up to ``full_s`` it is ``launch_speed`` of the charge. Past it the speed
    grows by e for each ``over_s`` seconds more, with no felt cap, up to the
    safety limit (docs/MVP.md: no felt caps in the play room).
    """
    c = charge_of(hold_s)
    if c is None:
        return 0.0
    over = float(hold_s) - float(CHARGED_THROW["full_s"])
    if over <= 0.0:
        return launch_speed(kind, c)
    _tool, _v0, v1 = _SPEEDS.get(int(kind), _SPEEDS[2])
    x = min(50.0, over / float(CHARGED_THROW["over_s"]))
    return min(CHARGED_SPEED_CAP, v1 * math.exp(x))


def aim_velocity(start: np.ndarray, aim: np.ndarray, speed: float, grav: np.ndarray) -> np.ndarray:
    """Velocity that takes a prop from ``start`` to ``aim`` at about ``speed``.

    The same ballistic aim as the tap throw (time = distance / speed, gravity
    compensated), with no lower bound on the flight time, so a fast prop
    is not slowed. The result is capped at the charged speed cap.
    """
    disp = (aim - start).astype(np.float32)
    dist = float(np.linalg.norm(disp))
    spd = max(1e-3, float(speed))
    if dist < 1e-4:
        return np.array([0.0, 0.0, -spd], dtype=np.float32)
    t_flight = max(1e-3, min(0.42, dist / spd))
    vel = (disp - 0.5 * grav * (t_flight * t_flight)) / t_flight
    for _ in range(3):  # make the launch speed the charged speed (gravity changes it a little)
        sp = float(np.linalg.norm(vel))
        if dist / spd >= 0.42 or sp < 1e-6:
            break
        t_flight = max(1e-3, t_flight * sp / spd)
        vel = (disp - 0.5 * grav * (t_flight * t_flight)) / t_flight
    sp = float(np.linalg.norm(vel))
    if sp > CHARGED_SPEED_CAP:
        vel = vel * (CHARGED_SPEED_CAP / sp)
    return vel.astype(np.float32)


def _toi_sphere(c0: np.ndarray, d: np.ndarray, r: float, pts: np.ndarray) -> float | None:
    """First time s in (0, 1] at which a sphere moving c0 -> c0 + d touches a point."""
    l2 = float(np.dot(d, d))
    if l2 < 1e-12:
        return None
    w = pts - c0[None, :]
    ww = np.einsum("ij,ij->i", w, w)
    wd = w @ d
    r2 = r * r
    disc = wd * wd - l2 * (ww - r2)
    ok = (ww > r2) & (disc >= 0.0) & (wd > 0.0)
    if not np.any(ok):
        return None
    s = (wd[ok] - np.sqrt(disc[ok])) / l2
    s = s[(s >= 0.0) & (s <= 1.0)]
    if len(s) == 0:
        return None
    return float(s.min())


def _first_touch(c0: np.ndarray, d: np.ndarray, r: float, pts: np.ndarray) -> tuple[float, int] | None:
    """Like ``_toi_sphere``, with the index of the point touched first."""
    l2 = float(np.dot(d, d))
    if l2 < 1e-12:
        return None
    w = pts - c0[None, :]
    ww = np.einsum("ij,ij->i", w, w)
    wd = w @ d
    disc = wd * wd - l2 * (ww - r * r)
    ok = (ww > r * r) & (disc >= 0.0) & (wd > 0.0)
    if not np.any(ok):
        return None
    s = np.full(len(pts), np.inf)
    s[ok] = (wd[ok] - np.sqrt(disc[ok])) / l2
    i = int(np.argmin(s))
    return (float(s[i]), i) if s[i] <= 1.0 else None


def _predicted_touch(
    start: np.ndarray, tgt: np.ndarray, aim: np.ndarray, r: float, pts: np.ndarray,
    speed: float, grav: np.ndarray, floor_y: float,
) -> float:
    """Distance from ``aim`` to the first touch on Boop of a prop thrown at ``tgt``.

    The path is the real arc (8 straight pieces, past the target by two radii).
    The touch point is the mean of the surface points inside the prop one
    substep after the first touch, as the contact code reports it. A path that
    touches the floor first gives infinity.
    """
    v = aim_velocity(start, tgt, speed, grav).astype(np.float64)
    sp = max(1e-3, float(np.linalg.norm(v)))
    t_end = (float(np.linalg.norm(tgt - start)) + 2.0 * r) / sp
    depth = min(0.25 * r, sp / 300.0)
    g = grav.astype(np.float64)
    prev = start
    for k in range(1, 9):
        t = t_end * k / 8.0
        cur = start + v * t + 0.5 * g * (t * t)
        seg = cur - prev
        hit = _first_touch(prev, seg, r, pts)
        s_floor = np.inf
        if cur[1] < floor_y + r and seg[1] < 0.0:
            s_floor = max(0.0, (floor_y + r - prev[1]) / seg[1])
        if hit is not None and hit[0] <= s_floor:
            c = prev + seg * hit[0] + seg / max(1e-9, float(np.linalg.norm(seg))) * depth
            inside = np.sum((pts - c[None, :]) ** 2, axis=1) < r * r
            cp = pts[inside].mean(axis=0) if np.any(inside) else pts[hit[1]]
            return float(np.linalg.norm(cp - aim))
        if s_floor <= 1.0:
            return np.inf
        prev = cur
    return np.inf


def best_line_target(
    start: np.ndarray, aim: np.ndarray, r: float, surf: np.ndarray,
    speed: float, grav: np.ndarray, floor_y: float,
) -> np.ndarray:
    """Centre target near ``aim`` so that the prop first touches Boop near ``aim``.

    A prop aimed with its centre at a point of a slanted or hollow part of Boop
    can touch another part first. The server knows Boop's surface, so it
    predicts the first touch of the centre aim. If that touch is more than
    ``LINE_KEEP_M`` from the aimed point, it tries 12 more centre targets within
    one prop radius and keeps the best one, if it is better by ``LINE_GAIN_M``.
    """
    start = np.asarray(start, dtype=np.float64)
    aim = np.asarray(aim, dtype=np.float64)
    fwd = aim - start
    dist = float(np.linalg.norm(fwd))
    if dist < 1e-4:
        return aim.astype(np.float32)
    fwd /= dist
    pts = np.asarray(surf, dtype=np.float64)
    g = np.asarray(grav, dtype=np.float32)
    e_centre = _predicted_touch(start, aim, aim, r, pts, speed, g, floor_y)
    if e_centre <= LINE_KEEP_M:
        return aim.astype(np.float32)
    up = np.array([0.0, 1.0, 0.0]) if abs(fwd[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    a = np.cross(fwd, up)
    a /= np.linalg.norm(a)
    b = np.cross(a, fwd)
    best_t = aim
    best_e = e_centre - LINE_GAIN_M
    for u, v in _LINE_OFFSETS[1:]:
        tgt = aim + (a * u + b * v) * r
        e = _predicted_touch(start, tgt, aim, r, pts, speed, g, floor_y)
        if e < best_e:
            best_e = e
            best_t = tgt
    return best_t.astype(np.float32)


LINE_KEEP_M = 0.05  # a predicted touch this near the aimed point keeps the centre aim
LINE_GAIN_M = 0.01  # another line must be this much better to replace the centre aim

_LINE_OFFSETS: tuple[tuple[float, float], ...] = (
    (0.0, 0.0),
    (0.5, 0.0), (-0.5, 0.0), (0.0, 0.5), (0.0, -0.5),
    (1.0, 0.0), (-1.0, 0.0), (0.0, 1.0), (0.0, -1.0),
    (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7),
)


def _toi_box(
    c0: np.ndarray, d: np.ndarray, rot: np.ndarray, half: np.ndarray, pts: np.ndarray
) -> float | None:
    """First time s in (0, 1] at which a box moving c0 -> c0 + d (no turn) touches a point."""
    w = (pts - c0[None, :]) @ rot  # points in the box frame at s = 0
    dl = d @ rot  # box motion in its own frame; a point moves by -dl
    outside = np.any(np.abs(w) >= half[None, :], axis=1)
    if not np.any(outside):
        return None
    w = w[outside]
    s_in = np.zeros(len(w), dtype=np.float64)
    s_out = np.ones(len(w), dtype=np.float64)
    for k in range(3):
        dk = float(dl[k])
        if abs(dk) < 1e-12:
            miss = np.abs(w[:, k]) >= half[k]
            s_in[miss] = 2.0
            continue
        a = (w[:, k] - half[k]) / dk
        b = (w[:, k] + half[k]) / dk
        s_in = np.maximum(s_in, np.minimum(a, b))
        s_out = np.minimum(s_out, np.maximum(a, b))
    hit = (s_in <= s_out) & (s_in > 0.0) & (s_in <= 1.0)
    if not np.any(hit):
        return None
    return float(s_in[hit].min())


def _quat_mat(q: np.ndarray) -> np.ndarray:
    x, y, z, w = (float(v) for v in q)
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-8:
        return np.eye(3, dtype=np.float32)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float32,
    )


class PropThrow:
    """Charge of the held prop, fast-prop caps and the swept contact.

    ``owner`` is the stand-in backend (``ToyBackend``). This class reads its
    held-prop state, its bodies and its surface mesh, and never writes them.
    """

    def __init__(self, owner: Any) -> None:
        self._owner = owner
        # The press that can charge (a fresh prop held still)
        self.prop_id: int | None = None
        self.hold_s: float = 0.0
        self.cancelled: bool = False
        self._aim_seen: np.ndarray | None = None
        self._anchor: tuple[int, int, np.ndarray] | None = None  # (body index, surface vertex, offset)
        # Charged props in flight: prop id -> its own speed cap (only goes down)
        self.fast_caps: dict[int, float] = {}
        # Start position of each fast prop in the current substep
        self.sweep_start: dict[int, np.ndarray] = {}
        # Counters and the last throw, for tests and measurements
        self.sweeps: int = 0
        self.rewinds: int = 0
        self.last_throw: dict[str, Any] | None = None
        # The last move of a slingshot throw's aim by the server (m), for tests
        self.last_reaim: np.ndarray | None = None

    # -- the press ---------------------------------------------------------

    def _end_press(self) -> None:
        self.prop_id = None
        self.hold_s = 0.0
        self.cancelled = False
        self._aim_seen = None
        self._anchor = None

    def on_press(self, prop_id: int, aim_pt: np.ndarray) -> None:
        """A fresh prop was spawned by a press: a charge may start."""
        self._end_press()
        self.prop_id = int(prop_id)
        self._anchor_aim(aim_pt)

    def _anchor_aim(self, aim_pt: np.ndarray) -> None:
        """Tie the aimed point to the nearest surface vertex of Boop, so the aim follows Boop."""
        self._aim_seen = np.asarray(aim_pt, dtype=np.float32).copy()
        self._anchor = None
        surf = self._owner._require_asset().surf_vert_ids
        best = (_ANCHOR_DIST * _ANCHOR_DIST, -1, -1)
        for bi, b in enumerate(self._owner._bodies):
            rel = b.pos[surf] - self._aim_seen[None, :]
            d2 = np.einsum("ij,ij->i", rel, rel)
            j = int(np.argmin(d2))
            if float(d2[j]) < best[0]:
                best = (float(d2[j]), bi, j)
        if best[1] >= 0:
            b = self._owner._bodies[best[1]]
            off = self._aim_seen - b.pos[surf[best[2]]]
            self._anchor = (best[1], best[2], off.astype(np.float32))

    def _aim_now(self, aim_pt: np.ndarray) -> np.ndarray:
        """The aimed point now: it follows the part of Boop that was aimed at."""
        bodies = self._owner._bodies
        if self._anchor is None or self._anchor[0] >= len(bodies):
            return np.asarray(aim_pt, dtype=np.float32).copy()
        bi, j, off = self._anchor
        surf = self._owner._require_asset().surf_vert_ids
        return (bodies[bi].pos[surf[j]] + off).astype(np.float32)

    def charge(self) -> float | None:
        if self.prop_id is None or self.cancelled:
            return None
        return charge_of(self.hold_s)

    def tick(self, dt_tick: float, markers: list[MarkerRecord]) -> None:
        """Once per tick, after the substeps: count the hold and send the charge marker."""
        tb = self._owner
        if self.fast_caps:
            for pid in [p for p in self.fast_caps if p not in tb._props]:
                del self.fast_caps[pid]
        if self.prop_id is None:
            return
        pid = self.prop_id
        if tb._held_prop_id != pid or pid not in tb._props or not tb._held_prop_spawn_fresh:
            self._end_press()
            return
        if self.cancelled or tb._held_prop_max_drag >= HOLD_RADIUS_M:
            self.cancelled = True
            return
        # Real seconds: game time over the time scale (slow motion does not slow the charge)
        self.hold_s += float(dt_tick) / max(0.1, float(tb._time_scale))
        aim_pt = tb._held_prop_aim_pt
        if self._aim_seen is None or not np.array_equal(aim_pt, self._aim_seen):
            self._anchor_aim(aim_pt)
        c = charge_of(self.hold_s)
        if c is None:
            return
        ps = tb._props[pid]
        aim = self._aim_now(aim_pt)
        markers.append(
            MarkerRecord(
                slot=pid & 0xFFFF,
                kind=MARKER_CHARGE,
                point=(float(aim[0]), float(aim[1]), float(aim[2])),
                target=(float(c), float(hold_speed(ps.kind, self.hold_s)), float(self.hold_s)),
            )
        )

    def release_vel(self, ps: Any, aim_pt: np.ndarray) -> np.ndarray:
        """Velocity of a fresh prop let go with no drag: a tap, or a charged throw."""
        tb = self._owner
        c = self.charge() if self.prop_id == ps.prop_id else None
        if c is None or int(ps.kind) not in _SPEEDS:
            self._end_press()
            return tb._compute_tap_throw_vel(ps.pos, aim_pt, ps.kind)
        aim = self._aim_now(aim_pt)
        target = aim.copy()
        if self._anchor is not None:
            # The prop's first touch, not its centre, goes to the aimed point.
            r_in = float(min(ps.size)) if ps.shape == "box" else float(ps.size[0])
            surf = tb._require_asset().surf_vert_ids
            body = tb._bodies[self._anchor[0]]
            target = best_line_target(
                ps.pos, aim, r_in, body.pos[surf], hold_speed(ps.kind, self.hold_s),
                tb._gravity_vec(), float(tb._room_min[1]),
            )
        speed = hold_speed(ps.kind, self.hold_s)
        vel = aim_velocity(ps.pos, target, speed, tb._gravity_vec())
        sp = float(np.linalg.norm(vel))
        if sp > tb._caps.speed_cap:
            self.fast_caps[int(ps.prop_id)] = min(CHARGED_SPEED_CAP, sp + 0.5)
        self.last_throw = {
            "prop": int(ps.prop_id),
            "kind": int(ps.kind),
            "charge": float(c),
            "hold_s": float(self.hold_s),
            "speed": sp,
            "aim": aim.copy(),
            "target": target.copy(),
            "start": ps.pos.copy(),
        }
        self._end_press()
        return vel

    # -- fast props in flight ----------------------------------------------

    def cap_for(self, ps: Any, sp: float, launch_floor: float) -> float:
        """Speed cap of this prop in this substep; records its start for the sweep.

        A prop launched faster than ``launch_floor`` keeps a cap that only goes
        down until it is slower than ``launch_floor``. Every other prop has the
        safety limit as its cap (no felt cap, docs/MVP.md).
        """
        pid = int(ps.prop_id)
        if sp > SWEEP_FROM_MS:
            self.sweep_start[pid] = ps.pos.copy()
        cap = self.fast_caps.get(pid)
        if cap is None:
            return SAFETY_SPEED_MS
        if sp <= launch_floor:
            del self.fast_caps[pid]
            return SAFETY_SPEED_MS
        # The cap only goes down: a launched prop never gains speed over its launch.
        self.fast_caps[pid] = min(cap, sp + 0.5)
        return cap

    def keep_in_room(self, props: list[Any], room_min: np.ndarray, room_max: np.ndarray) -> None:
        """Clamp every free prop centre into the room box shrunk by its size."""
        for ps in props:
            if ps.held or ps.kinematic:
                continue
            r = ps.size[0] if ps.shape == "sphere" else (
                max(ps.size[0], ps.size[1]) if ps.shape == "capsule" else max(ps.size)
            )
            lo = room_min + np.float32(r)
            hi = room_max - np.float32(r)
            if np.any(ps.pos < lo) or np.any(ps.pos > hi):
                np.clip(ps.pos, lo, hi, out=ps.pos)

    def sweep(self, body: Any, ps: Any) -> None:
        """Put a fast prop back to its first touch with Boop in this substep (plus a skin)."""
        c0 = self.sweep_start.get(int(ps.prop_id))
        if c0 is None or ps.held or ps.kinematic:
            return
        c1 = ps.pos
        d = (c1 - c0).astype(np.float32)
        travel = float(np.linalg.norm(d))
        if travel < 1e-6:
            return
        if ps.shape == "box":
            r_in = float(min(ps.size))
            r_out = float(math.sqrt(sum(float(s) * float(s) for s in ps.size)))
        else:
            r_in = float(max(0.015, ps.size[0]))
            r_out = r_in
        pos = body.pos
        lo = np.minimum(c0, c1) - np.float32(r_out)
        hi = np.maximum(c0, c1) + np.float32(r_out)
        # Broad phase: the swept box of the prop against Boop's vertices
        near = np.all((pos >= lo[None, :]) & (pos <= hi[None, :]), axis=1)
        if not np.any(near):
            return
        self.sweeps += 1
        pts = pos[near]
        if ps.shape == "box":
            s = _toi_box(c0, d, _quat_mat(ps.quat), np.asarray(ps.size, dtype=np.float32), pts)
        else:
            s = _toi_sphere(c0, d, r_in, pts)
        if s is None:
            return
        skin = min(travel * (1.0 - s), SKIN * r_in)
        s_new = s + skin / travel
        if s_new >= 1.0:
            return
        ps.pos = (c0 + d * np.float32(s_new)).astype(np.float32)
        self.rewinds += 1

    @staticmethod
    def clamp_body_speed(vel: np.ndarray, v_lim: float) -> None:
        """After a hit by a fast prop: no vertex faster than the stand-in's vertex limit."""
        speed2 = np.einsum("ij,ij->i", vel, vel)
        over = speed2 > (v_lim * v_lim)
        if np.any(over):
            vel[over] *= (np.float32(v_lim) / np.sqrt(speed2[over]))[:, None]
