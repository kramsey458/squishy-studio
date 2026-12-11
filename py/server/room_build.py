"""The room builder of the play room (docs/PROTOCOL.md section 11), and the piece space under it.

The player sets the size of the room (a long hall, a tall ceiling) and places
pieces in it: planks, pegs, spike boards, bounce pads and fans. Each piece is
a 2D shape in the x-y plane (the plane of the side view). It goes through the
full depth of the room, so what the player sees from the side is what Boop
hits. The pieces act on Boop's soft body and on every prop.

Shapes. A plank, a spike board and a pad are a segment with a half
thickness (a 2D capsule). A peg is a circle. A fan is a small block that blows
air along its face direction.

Frame of a piece: centre (x, y), axis u = (cos a, sin a), face n = (-sin a,
cos a). The length goes along u. A fan blows along n.

Two layers:

- ``PieceSpace``: the pieces, the grid broad phase, the swept query and all
  piece physics (soft body, props, air). It has its own bounds and does not
  know the room. A Range stage can load its rig into a space of its own, up
  to SPACE_WIDTH_MAX_M x SPACE_HEIGHT_MAX_M (docs/RANGE.md section 4).
- ``RoomBuild``: the play room on top of one space. It owns the room size,
  the clamp of new pieces to the room, MAX_PIECES and the wire commands.

The room is a box. Its depth (z) and its centre (x = z = 0) do not change.
Its width and height can grow from the room of the session start (HELLO.room)
to the limits below. The view window of the client stays the start room: the
client scrolls the window along the hall.

Schema of a piece (the wire and a stage file): kind, pos [x, y], angle (rad),
length (m), and params (a small dict, for the kinds that need more numbers).
A room piece also has ``size`` and ``power`` (the player sets them, docs/PROTOCOL.md
section 11.4): scale factors of the kind's own numbers, 1 for the piece of before.
A stage piece has neither: it keeps the kind's numbers.
The five room kinds have no params. ``register_kind`` adds a kind (the Range
adds barrier, target and foam). ``PieceSpace.body_hooks`` and
``PieceSpace.prop_hooks`` let a host add the behaviour of a kind after the
normal contact.

This module owns no money, no rank and no goal. The play room pays nothing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Sequence

import numpy as np

from . import body2_air, soft_core
from .backend import CommandOutcome
from .limits import SAFETY_SPEED_MS
from .protocol import EV_TOOL, EventRecord, plane_party

if TYPE_CHECKING:  # pragma: no cover
    from .toy_backend import ToyBackend

BUILD_COMMANDS = frozenset(
    {"set_room", "place_piece", "move_piece", "remove_piece", "clear_pieces", "restore_build"}
)

# The room size: the hall can grow to 8 start widths and the ceiling to 3 start
# heights, never over these absolute limits (m).
ROOM_WIDTH_FACTOR_MAX = 8.0
ROOM_HEIGHT_FACTOR_MAX = 3.0
ROOM_WIDTH_MAX_M = 19.2
ROOM_HEIGHT_MAX_M = 7.8

# The largest bounds of one piece space (a Range stage, docs/RANGE.md section 4).
SPACE_WIDTH_MAX_M = 40.0
SPACE_HEIGHT_MAX_M = 16.0

# The one safety limit on the count of pieces in the room (for the frame rate).
MAX_PIECES = 120

# Party code of a piece in impact events: a room plane id of 256 + piece id
# (docs/PROTOCOL.md section 11.2). A client that does not know it hears a wall.
PIECE_PLANE_BASE = 256

KINDS: dict[str, dict[str, float]] = {
    # r: half thickness of the contact shape (m). lo, hi: length range. d: default length.
    # Optional keys of a registered kind: "restitution" (replaces the body's own on its
    # face) and "grip" (tangential velocity kept per substep).
    "plank": {"r": 0.025, "lo": 0.12, "hi": 4.0, "d": 0.6},
    "peg": {"r": 0.035, "lo": 0.0, "hi": 0.0, "d": 0.0},
    "spikes": {"r": 0.045, "lo": 0.12, "hi": 3.0, "d": 0.5},
    "pad": {"r": 0.035, "lo": 0.15, "hi": 2.0, "d": 0.4},
    "fan": {"r": 0.07, "lo": 0.24, "hi": 0.24, "d": 0.24},
}
KIND_IDS = {name: i for i, name in enumerate(KINDS)}
# The kinds that a player can place in the room. A registered kind is for a space only.
ROOM_KINDS = frozenset(KINDS)

# Feel of the pieces (stand-in numbers, tuned by test in tests/server/test_room_build.py).
PEG_TAN_KEEP = 0.55  # tangential velocity kept per substep on a peg: high grip, Boop hangs
PEG_CARRY_MIN_VERTS = 6  # contact vertices before a peg carries the body
PEG_CARRY_RATE = 18.0  # 1/s: how fast a peg stops the body's centre moving into it
PEG_STICTION_V = 0.12  # slower tangential speeds stop on a peg
SPIKE_CATCH_SPEED = 0.7  # closing speed (m/s) that drives the spikes in
SPIKE_HOLD_S = 0.75  # how long the spikes hold
SPIKE_COOLDOWN_S = 0.45  # no new catch on the same board for this time after a release
SPIKE_MARK = 120  # skin mark (VERTEX_ATTR damage) where the spikes went in
SPIKE_GRIP_R = 0.07  # m: flesh around the spike tips that the board holds
SPIKE_CARRY = 0.85  # share of the body's weight that the spikes carry directly
SPIKE_SPRING = 40.0  # 1/s^2: pull back toward the catch when the body stretches past its first reach
SPIKE_SWAY_DAMP = 5.0  # 1/s: the hanging body stops swaying in about a second
SPIKE_STICK = 0.85  # share of the body's speed that the catch stops
SPIKE_RIP_STRETCH = 0.25  # the body tears free when its centre pulls this far (m) from where it was caught
PAD_GAIN = 1.3  # a pad returns this much of the closing speed
PAD_MIN_KICK = 3.6  # and never less than this (m/s)
PAD_COOLDOWN_S = 0.1
PAD_SPEED_MAX = 15.0  # the room's pad: the kick stops adding over this speed (a space parameter)
FAN_RANGE = 2.6  # m along the face
FAN_ACCEL = 30.0  # m/s^2 on Boop at the mouth
FAN_FORCE_PROP = 24.0  # N on a prop at the mouth
FAN_CENTRE_K = 22.0  # 1/s^2: a jet pulls a body to its axis (a ball in a hair dryer)
FAN_LAT_DAMP = 3.0  # 1/s: lateral damping inside the jet
FAN_MOUTH_W = 0.16  # m: half width scale of the jet at the mouth (a size 1 fan)
FAN_SPREAD = 0.12  # the jet widens by this much per metre along it
FAN_FLUTTER = 1.8  # m/s^2: the jet flutters a little

# Size and strength of a room piece, set by the player (the owner, 2026-12-07: "i want some
# ability to scale/control the size and magnitude of forces"). Both are scale factors of the
# kind's own numbers; 1 is the piece of before. Size scales the thickness of a plank, a spike
# board and a pad (their ends set the length), the radius of a peg, and the whole fan with
# the width and the reach of its air. Power scales the push of a fan and the kick of a pad.
# There is no felt cap (docs/MVP.md): the limits are safety limits of the stand-in, measured
# with tests/server/measure_room_tune.py (docs/worklog/room-tune.md).
SIZE_MIN = 0.5
SIZE_MAX = 6.0
POWER_KINDS = frozenset({"fan", "pad"})
POWER_RANGE: dict[str, tuple[float, float]] = {
    # A breeze to a storm that pins Boop to the ceiling. Every material survives 150 at each
    # size (0.5 to 6); at 400 Rubber, Jelly and Gummy overstretch.
    "fan": (0.05, 150.0),
    # A dead pad to a launcher (a kick of 14 m/s at the least, up to 60 m/s). Every material
    # survives 4; from 6 Jelly overstretches between the pad and the ceiling.
    "pad": (0.1, 4.0),
}

GRID_CELL = 1.0  # m, the x buckets of the broad phase
FAST_STEP_M = 0.02  # m per substep: a point that moves more gets a swept test against the pieces
BODY_REACH = 0.45  # m: no vertex of a body is farther than this from its centre in normal play

PARAMS_MAX_KEYS = 16
PARAMS_MAX_TEXT = 32


def register_kind(name: str, *, r: float, lo: float, hi: float, d: float, **extra: float) -> int:
    """Add a piece kind for a space (not for the room tray). Returns its kind id.

    The ids of the five room kinds do not change. A kind that exists keeps its id and gets
    the new numbers.
    """
    if not isinstance(name, str) or not name or len(name) > PARAMS_MAX_TEXT:
        raise ValueError("kind name")
    if not _finite(r, lo, hi, d) or r <= 0.0 or lo < 0.0 or hi < lo or not (lo <= d <= hi):
        raise ValueError("kind shape")
    spec = {"r": float(r), "lo": float(lo), "hi": float(hi), "d": float(d)}
    for k, v in extra.items():
        if not _finite(v):
            raise ValueError(f"kind key {k}")
        spec[k] = float(v)
    KINDS[name] = spec
    if name not in KIND_IDS:
        KIND_IDS[name] = len(KIND_IDS)
    return KIND_IDS[name]


def is_segment_kind(kind: str) -> bool:
    """True for a kind whose length the player or a stage sets (not a peg or a fan)."""
    spec = KINDS[kind]
    return spec["hi"] > spec["lo"] > 0.0


def swept_hits(
    a0: np.ndarray, b0: np.ndarray, a1: np.ndarray, b1: np.ndarray, hl: float, r: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Points that went through a capsule in one step (a fast point can jump over a thin piece).

    The capsule is the segment [-hl, hl] on the a axis, grown by r (a peg has hl = 0).
    Each point moves from (a0, b0) to (a1, b1) in the frame of the piece. Only a point
    that starts outside the capsule can hit. Returns (hit mask, a and b of the entry
    point, the local normal at the entry point).
    """
    n = len(a0)
    da = a1 - a0
    db = b1 - b0
    t_hit = np.full(n, np.inf)
    na = np.zeros(n)
    nb = np.zeros(n)
    # The two faces: the path crosses b = +r or b = -r from the outside, at |a| <= hl.
    if hl > 0.0:
        for sgn in (1.0, -1.0):
            s0 = sgn * b0
            s1 = sgn * b1
            cond = (s0 >= r) & (s1 < r)
            if not np.any(cond):
                continue
            t = np.where(cond, (s0 - r) / np.where(cond, s0 - s1, 1.0), np.inf)
            ax = a0 + np.where(np.isfinite(t), t, 0.0) * da
            ok = cond & (np.abs(ax) <= hl) & (t < t_hit)
            t_hit = np.where(ok, t, t_hit)
            na = np.where(ok, 0.0, na)
            nb = np.where(ok, sgn, nb)
    # The end caps: circles of radius r at a = -hl and a = +hl.
    big = da * da + db * db
    for c in ((-hl, hl) if hl > 0.0 else (0.0,)):
        px = a0 - c
        q_b = 2.0 * (px * da + b0 * db)
        q_c = px * px + b0 * b0 - r * r
        disc = q_b * q_b - 4.0 * big * q_c
        cond = (q_c >= 0.0) & (disc >= 0.0) & (big > 1e-12)
        if not np.any(cond):
            continue
        t = np.where(cond, (-q_b - np.sqrt(np.maximum(disc, 0.0))) / np.where(cond, 2.0 * big, 1.0), np.inf)
        ok = cond & (t >= 0.0) & (t <= 1.0) & (t < t_hit)
        tt = np.where(ok, t, 0.0)
        t_hit = np.where(ok, t, t_hit)
        na = np.where(ok, (px + tt * da) / r, na)
        nb = np.where(ok, (b0 + tt * db) / r, nb)
    hit = np.isfinite(t_hit)
    tt = np.where(hit, t_hit, 0.0)
    ea = a0 + tt * da
    eb = b0 + tt * db
    # A point that starts inside the capsule (a hair inside after the last push) and ends
    # outside it, past its core: it went through. It goes back to the surface on its start side.
    ca0 = np.clip(a0, -hl, hl)
    pa = a0 - ca0
    d0 = np.sqrt(pa * pa + b0 * b0)
    inside = (d0 < r) & ~hit
    if np.any(inside):
        ca1 = np.clip(a1, -hl, hl)
        end_out = np.sqrt((a1 - ca1) ** 2 + b1 * b1) >= r
        through = inside & end_out & (((a1 - ca0) * pa + b1 * b0) < 0.0)
        if np.any(through):
            span = np.sqrt(np.maximum(big, 1e-18))
            on_core = d0 < 1e-9
            safe = np.maximum(d0, 1e-9)
            n_a = np.where(on_core, -da / span, pa / safe)
            n_b = np.where(on_core, -db / span, b0 / safe)
            hit = hit | through
            na = np.where(through, n_a, na)
            nb = np.where(through, n_b, nb)
            ea = np.where(through, ca0 + n_a * r, ea)
            eb = np.where(through, n_b * r, eb)
    return hit, ea, eb, na, nb


def _pt_seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx = bx - ax
    dy = by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < 1e-18 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _seg_seg_dist(
    ax: float, ay: float, bx: float, by: float, cx: float, cy: float, dx: float, dy: float
) -> float:
    """Distance between the 2D segments ab and cd (0 when they cross)."""

    def orient(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    o1 = orient(ax, ay, bx, by, cx, cy)
    o2 = orient(ax, ay, bx, by, dx, dy)
    o3 = orient(cx, cy, dx, dy, ax, ay)
    o4 = orient(cx, cy, dx, dy, bx, by)
    if ((o1 > 0.0 > o2) or (o1 < 0.0 < o2)) and ((o3 > 0.0 > o4) or (o3 < 0.0 < o4)):
        return 0.0
    return min(
        _pt_seg_dist(ax, ay, cx, cy, dx, dy),
        _pt_seg_dist(bx, by, cx, cy, dx, dy),
        _pt_seg_dist(cx, cy, ax, ay, bx, by),
        _pt_seg_dist(dx, dy, ax, ay, bx, by),
    )


def _finite(*vals: Any) -> bool:
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            return False
    return True


def clean_params(raw: Any) -> dict[str, Any] | None:
    """The params of a piece: up to PARAMS_MAX_KEYS keys, each a finite number, a bool or a short text.

    Returns None for no params, and raises ValueError for a bad value.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict) or len(raw) > PARAMS_MAX_KEYS:
        raise ValueError("params")
    out: dict[str, Any] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k or len(k) > PARAMS_MAX_TEXT:
            raise ValueError("params key")
        if isinstance(v, bool):
            out[k] = v
        elif isinstance(v, str):
            if len(v) > PARAMS_MAX_TEXT:
                raise ValueError("params text")
            out[k] = v
        elif _finite(v):
            out[k] = float(v)
        else:
            raise ValueError("params value")
    return out or None


@dataclass(slots=True)
class Piece:
    pid: int
    kind: str
    x: float
    y: float
    angle: float
    length: float
    ux: float = 1.0
    uy: float = 0.0
    nx: float = 0.0
    ny: float = 1.0
    hl: float = 0.0  # half length
    r: float = 0.0
    x0: float = 0.0
    y0: float = 0.0
    x1: float = 0.0
    y1: float = 0.0
    on: bool = True  # inside the bounds of its space and enabled: it acts
    enabled: bool = True  # a host can switch a piece off (a broken barrier), PieceSpace.set_enabled
    params: dict[str, Any] | None = None
    size: float = 1.0  # a room piece: the player's size (a stage piece: 1)
    power: float = 1.0  # a room fan or pad: the player's strength (else 1)
    reach: float = FAN_RANGE  # a fan: the length of its air (m)
    mouth_w: float = FAN_MOUTH_W  # a fan: the half width scale of its air at the mouth (m)

    @property
    def tuned(self) -> bool:
        """The player gave this piece a size or a power (a room piece).

        A piece at size 1 and power 1 (each stage piece of the Range, and a room piece of
        before) runs the code of before, the same to the bit: the room-tune numbers act only on
        a tuned piece. tests/server/test_room_tune.py runs Range launches with them forced on
        and off and compares each tick.
        """
        return self.size != 1.0 or self.power != 1.0

    def derive(self) -> None:
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        self.ux, self.uy = c, s
        self.nx, self.ny = -s, c
        k = self.size
        # The ends of a plank, a spike board and a pad set their length. A peg and a fan
        # grow as a whole.
        self.hl = 0.5 * self.length * (1.0 if is_segment_kind(self.kind) else k)
        self.r = KINDS[self.kind]["r"] * k
        ex = abs(c) * self.hl + self.r
        ey = abs(s) * self.hl + self.r
        self.x0, self.x1 = self.x - ex, self.x + ex
        self.y0, self.y1 = self.y - ey, self.y + ey
        if self.kind == "fan" and k == 1.0:
            self.reach = FAN_RANGE
            self.mouth_w = FAN_MOUTH_W
            # The air column counts in the broad phase of the fan (the box of before).
            ax = self.x + self.nx * (self.r + FAN_RANGE)
            ay = self.y + self.ny * (self.r + FAN_RANGE)
            w = 0.6
            self.x0 = min(self.x0, ax - w)
            self.x1 = max(self.x1, ax + w)
            self.y0 = min(self.y0, ay - w)
            self.y1 = max(self.y1, ay + w)
        elif self.kind == "fan":
            self.reach = FAN_RANGE * k
            self.mouth_w = FAN_MOUTH_W * k
            # The air column of a sized fan counts in the broad phase: the box of its mouth and
            # of its far end, each as wide as the air there (2.2 widths, as the jet field).
            mx = self.x + self.nx * self.r
            my = self.y + self.ny * self.r
            ax = mx + self.nx * self.reach
            ay = my + self.ny * self.reach
            w_far = (self.mouth_w + FAN_SPREAD * self.reach) * 2.2
            w_near = self.mouth_w * 2.2
            self.x0 = min(self.x0, ax - w_far, mx - w_near)
            self.x1 = max(self.x1, ax + w_far, mx + w_near)
            self.y0 = min(self.y0, ay - w_far, my - w_near)
            self.y1 = max(self.y1, ay + w_far, my + w_near)

    def ends(self) -> tuple[float, float, float, float]:
        """The two ends of the solid segment (a peg: both at its centre)."""
        return (
            self.x - self.ux * self.hl,
            self.y - self.uy * self.hl,
            self.x + self.ux * self.hl,
            self.y + self.uy * self.hl,
        )

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.pid,
            "kind": self.kind,
            "pos": [round(self.x, 4), round(self.y, 4)],
            "angle": round(self.angle, 5),
            "length": round(self.length, 4),
            "on": bool(self.on),
            "size": round(self.size, 4),
        }
        if self.kind in POWER_KINDS:
            out["power"] = round(self.power, 4)
        if self.params:
            out["params"] = dict(self.params)
        return out


@dataclass(slots=True)
class _Catch:
    """Vertices of one body that a spike board holds."""

    body_id: int
    pid: int
    ids: np.ndarray  # tet vertex ids
    anchors: np.ndarray  # (k, 3) held positions
    weights: np.ndarray  # (k,) hold strength: 1 at the spike tips, less in the flesh around them
    until: float
    centre: np.ndarray  # (3,) centroid of the anchors
    d0: float  # distance from the anchors to the body centre at the catch
    grabbed_since: float = -1.0


@dataclass(slots=True)
class _PropCatch:
    pid: int
    pos: np.ndarray
    until: float


# A hook of a kind on a soft body: (host, body, asset, piece, normal impulse N s of this substep,
# mean closing speed m/s, dt). It runs after the normal contact of each substep with a contact.
BodyHook = Callable[[Any, Any, Any, Piece, float, float, float], None]
# A hook of a kind on a prop: (host, prop, piece, normal impulse N s, closing speed m/s).
PropHook = Callable[[Any, Any, Piece, float, float], None]


class PieceSpace:
    """Placed pieces and their physics, inside bounds that the host chooses.

    The play room keeps one space over its live room box (``RoomBuild``). A Range stage can
    load its rig into a space of its own, up to ``width_max`` x SPACE_HEIGHT_MAX_M. A piece
    outside the bounds stays in the space, off: it acts on nothing until the bounds include it.

    The host is a ``ToyBackend`` (duck typed). The space uses these names of it: ``_caps.dt``,
    ``_add_impact``, ``_gravity_vec()``, ``_pins``, ``_bodies``, ``_last_external_action_time``,
    ``_last_sim_time`` and ``_vattr_dirty``. The host sets ``body.support_y`` to its floor before
    ``collide_body``. The space only raises it (a piece under the feet).

    Order in each substep: ``air_body`` / ``air_prop`` before the host moves the body or the prop
    (they keep the start positions), then ``collide_body`` / ``collide_prop`` after the host's own
    walls. The swept test and the side of each contact use the start positions, so a wall that
    turns a velocity round in the same substep cannot send a point through a piece.

    Swept query: ``query_swept`` and ``near_body`` find the pieces near a moving box. A host
    that splits its substeps (the Range, ``range_world.substep_split``) can ask
    ``space.near_body(body.pos, body.vel, t_ahead)`` before it decides.
    """

    # The widest box (m): the room builder's limit. A host with a longer space (the Range's stages)
    # sets its own; the broad phase keeps only the cells that hold a piece, so width costs nothing.
    width_max = SPACE_WIDTH_MAX_M
    height_max = SPACE_HEIGHT_MAX_M

    def __init__(
        self,
        bounds_min: Sequence[float],
        bounds_max: Sequence[float],
        *,
        pad_speed_max: float = PAD_SPEED_MAX,
        length_max: float | None = None,
    ) -> None:
        if not _finite(pad_speed_max) or pad_speed_max <= 0.0:
            raise ValueError("pad_speed_max")
        if length_max is not None and (not _finite(length_max) or length_max <= 0.0):
            raise ValueError("length_max")
        self.pad_speed_max = float(pad_speed_max)
        # A stage may place a segment kind up to this length (None: the kind's own range).
        self.length_max = None if length_max is None else float(length_max)
        self.bounds_min = (0.0, 0.0)
        self.bounds_max = (0.0, 0.0)
        self.pieces: dict[int, Piece] = {}
        self.body_hooks: dict[str, BodyHook] = {}
        self.prop_hooks: dict[str, PropHook] = {}
        self._active: list[Piece] = []
        self._grid: dict[int, list[Piece]] = {}
        self._next_id = 1
        self._catches: list[_Catch] = []
        self._cooldown: dict[tuple[int, int], float] = {}
        self._prop_catch: dict[int, _PropCatch] = {}
        self._pad_cool: dict[tuple[int, int], float] = {}
        self._marks: dict[int, tuple[np.ndarray, float]] = {}
        self._mark_clock = 0.0
        self._air_cache: dict[tuple[int, float], list[tuple[Any, ...]]] = {}
        self._prop_prev: dict[int, np.ndarray] = {}
        # Body positions at the start of the substep (air_body keeps them for collide_body).
        self._body_prev: dict[int, np.ndarray] = {}
        self._body_prev_ok: set[int] = set()
        self.time = 0.0
        self.set_bounds(bounds_min, bounds_max)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def set_bounds(self, bounds_min: Sequence[float], bounds_max: Sequence[float]) -> None:
        """Set the box (x, y first) in which a piece acts. A piece outside it goes off."""
        x0, y0 = float(bounds_min[0]), float(bounds_min[1])
        x1, y1 = float(bounds_max[0]), float(bounds_max[1])
        if not _finite(x0, y0, x1, y1) or x1 <= x0 or y1 <= y0:
            raise ValueError("bounds")
        if x1 - x0 > self.width_max + 1e-6 or y1 - y0 > self.height_max + 1e-6:
            raise ValueError("bounds over the space limits")
        self.bounds_min = (x0, y0)
        self.bounds_max = (x1, y1)
        self.reindex()

    def reset_state(self) -> None:
        """Let go of every catch, cooldown and mark (a world reset). The pieces stay."""
        self._catches.clear()
        self._cooldown.clear()
        self._prop_catch.clear()
        self._pad_cool.clear()
        self._marks.clear()
        self._prop_prev.clear()
        self._body_prev_ok.clear()

    def pieces_json(self) -> list[dict[str, Any]]:
        return [self.pieces[k].to_json() for k in sorted(self.pieces)]

    def make_piece(
        self,
        args: dict[str, Any],
        *,
        pid: int | None = None,
        clamp_min: Sequence[float] | None = None,
        clamp_max: Sequence[float] | None = None,
        kinds: frozenset[str] | None = None,
        tune: bool = False,
    ) -> Piece | None:
        """A new piece from the schema (kind, pos, angle, length, params), or None if it is bad.

        The length clamps to the kind's range (a space with ``length_max`` lets a segment kind
        grow to it). With a clamp box, the centre clamps 2 cm inside it. With ``kinds``, only
        those kinds are good. With ``tune`` (the play room), ``size`` and ``power`` of the args
        are read and held inside their safety limits; without it (a stage) they stay 1. The
        piece gets the next free id when ``pid`` is None. It is not added: call ``put``.
        """
        kind = args.get("kind")
        if not isinstance(kind, str) or kind not in KINDS or (kinds is not None and kind not in kinds):
            return None
        pos = args.get("pos")
        if not isinstance(pos, (list, tuple)) or len(pos) != 2 or not _finite(*pos):
            return None
        spec = KINDS[kind]
        angle = args.get("angle", 0.0)
        length = args.get("length", spec["d"])
        if not _finite(angle, length):
            return None
        try:
            params = clean_params(args.get("params"))
        except ValueError:
            return None
        size = 1.0
        power = 1.0
        if tune:
            size_raw = args.get("size", 1.0)
            power_raw = args.get("power", 1.0)
            if size_raw is None:
                size_raw = 1.0
            if power_raw is None:
                power_raw = 1.0
            if not _finite(size_raw, power_raw) or size_raw <= 0.0 or power_raw <= 0.0:
                return None
            size = round(min(SIZE_MAX, max(SIZE_MIN, float(size_raw))), 4)
            if kind in POWER_KINDS:
                lo_p, hi_p = POWER_RANGE[kind]
                power = round(min(hi_p, max(lo_p, float(power_raw))), 4)
        hi = spec["hi"]
        if self.length_max is not None and is_segment_kind(kind):
            hi = max(hi, self.length_max)
        angle = math.remainder(float(angle), 2.0 * math.pi)
        length = min(hi, max(spec["lo"], float(length)))
        x = float(pos[0])
        y = float(pos[1])
        if clamp_min is not None and clamp_max is not None:
            x = min(float(clamp_max[0]) - 0.02, max(float(clamp_min[0]) + 0.02, x))
            y = min(float(clamp_max[1]) - 0.02, max(float(clamp_min[1]) + 0.02, y))
        if pid is None:
            pid = self._next_id
            self._next_id += 1
        else:
            self._next_id = max(self._next_id, pid + 1)
        pc = Piece(
            pid=pid,
            kind=kind,
            x=round(x, 4),
            y=round(y, 4),
            angle=round(angle, 5),
            length=round(length, 4),
            params=params,
            size=size,
            power=power,
        )
        pc.derive()
        return pc

    def put(self, pc: Piece) -> None:
        """Add a piece, or replace the piece with its id (a move lets go of its catches)."""
        if pc.pid in self.pieces:
            self.release(pc.pid)
        self.pieces[pc.pid] = pc
        self._next_id = max(self._next_id, pc.pid + 1)
        self.reindex()

    def remove(self, pid: int) -> Piece | None:
        pc = self.pieces.pop(pid, None)
        if pc is not None:
            self.release(pid)
            self.reindex()
        return pc

    def clear(self, *, restart_ids: bool = False) -> int:
        n = len(self.pieces)
        self.pieces.clear()
        self._catches.clear()
        self._prop_catch.clear()
        if restart_ids:
            self._next_id = 1
        self.reindex()
        return n

    def load(self, items: Sequence[dict[str, Any]]) -> list[int]:
        """Add pieces from schema items (a stage rig). A bad item is skipped. Returns the new ids."""
        ids: list[int] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pc = self.make_piece(item)
            if pc is not None:
                self.pieces[pc.pid] = pc
                ids.append(pc.pid)
        self.reindex()
        return ids

    def set_enabled(self, pid: int, enabled: bool) -> None:
        """Switch one piece on or off (a barrier that broke). An off piece acts on nothing."""
        pc = self.pieces.get(pid)
        if pc is None or pc.enabled == bool(enabled):
            return
        pc.enabled = bool(enabled)
        if not enabled:
            self.release(pid)
        self.reindex()

    def release(self, pid: int) -> None:
        """Let go of the bodies and props that a piece holds."""
        self._catches = [c for c in self._catches if c.pid != pid]
        self._prop_catch = {k: v for k, v in self._prop_catch.items() if v.pid != pid}

    def reindex(self) -> None:
        (lx, ly), (hx, hy) = self.bounds_min, self.bounds_max
        self._active = []
        self._grid = {}
        self._air_cache.clear()
        for k in sorted(self.pieces):
            pc = self.pieces[k]
            pc.on = bool(pc.enabled and lx <= pc.x <= hx and ly <= pc.y <= hy)
            if not pc.on:
                continue
            self._active.append(pc)
            for cell in range(int(math.floor(pc.x0 / GRID_CELL)), int(math.floor(pc.x1 / GRID_CELL)) + 1):
                self._grid.setdefault(cell, []).append(pc)
        live = set(self.pieces)
        self._catches = [c for c in self._catches if c.pid in live and self.pieces[c.pid].on]

    def _query(self, x0: float, y0: float, x1: float, y1: float) -> list[Piece]:
        """The active pieces whose broad box (a fan: with its air) meets the box x0..x1, y0..y1."""
        if not self._active:
            return []
        out: list[Piece] = []
        seen: set[int] = set()
        c0 = int(math.floor(x0 / GRID_CELL))
        c1 = int(math.floor(x1 / GRID_CELL))
        if c1 - c0 > len(self._grid) + 2:
            cells: Any = sorted(c for c in self._grid if c0 <= c <= c1)
        else:
            cells = range(c0, c1 + 1)
        for cell in cells:
            for pc in self._grid.get(cell, ()):
                if pc.x1 < x0 or pc.x0 > x1 or pc.y1 < y0 or pc.y0 > y1 or pc.pid in seen:
                    continue
                seen.add(pc.pid)
                out.append(pc)
        return out

    query = _query

    def query_swept(
        self,
        lo: Sequence[float],
        hi: Sequence[float],
        d: Sequence[float] = (0.0, 0.0),
        margin: float = 0.0,
    ) -> list[Piece]:
        """The active pieces whose solid shape comes within ``margin`` of a moving box.

        ``lo``, ``hi``: the box at the start (x, y first). ``d``: its motion (dx, dy). The test
        takes the box as its bounding circle and moves the circle along d. So it never misses a
        piece that the box touches on its path. It can name a piece that the box misses by less
        than 0.42 x the half diagonal of the box. A fan counts by its solid block, not its air.
        """
        lx, ly = float(lo[0]), float(lo[1])
        hx, hy = float(hi[0]), float(hi[1])
        dx, dy = float(d[0]), float(d[1])
        m = max(0.0, float(margin))
        cx0 = 0.5 * (lx + hx)
        cy0 = 0.5 * (ly + hy)
        cx1 = cx0 + dx
        cy1 = cy0 + dy
        rad = math.hypot(0.5 * (hx - lx), 0.5 * (hy - ly)) + m
        near = self._query(
            min(lx, lx + dx) - m, min(ly, ly + dy) - m, max(hx, hx + dx) + m, max(hy, hy + dy) + m
        )
        out: list[Piece] = []
        for pc in near:
            ax, ay, bx, by = pc.ends()
            if _seg_seg_dist(ax, ay, bx, by, cx0, cy0, cx1, cy1) <= pc.r + rad:
                out.append(pc)
        return out

    def near_body(self, pos: np.ndarray, vel: np.ndarray, t: float, margin: float = 0.0) -> list[Piece]:
        """The pieces that a body can touch in the next ``t`` seconds at its present velocities.

        The box of the vertices moves with their mean velocity. The spread of the vertex
        velocities about that mean grows the margin, so no vertex path is missed.
        """
        if not self._active or len(pos) == 0:
            return []
        px = pos[:, 0]
        py = pos[:, 1]
        lo = (float(px.min()), float(py.min()))
        hi = (float(px.max()), float(py.max()))
        vx = vel[:, 0]
        vy = vel[:, 1]
        vmx = float(vx.mean())
        vmy = float(vy.mean())
        dvx = vx - np.float32(vmx)
        dvy = vy - np.float32(vmy)
        spread = math.sqrt(float((dvx * dvx + dvy * dvy).max())) * t
        return self.query_swept(lo, hi, (vmx * t, vmy * t), margin + spread)

    # ------------------------------------------------------------------
    # Physics: the soft body
    # ------------------------------------------------------------------

    def tick(self, tb: ToyBackend, dt_tick: float, sim_time: float) -> None:
        """Once per tick: the clock, and the fade of the spike marks on the skin."""
        self.time = float(sim_time)
        self._air_cache.clear()
        if not self._marks:
            return
        self._mark_clock += dt_tick
        if self._mark_clock < 0.25:
            return
        self._mark_clock = 0.0
        done = []
        for bid, (s_ids, level) in self._marks.items():
            if bid >= len(tb._bodies):
                done.append(bid)
                continue
            body = tb._bodies[bid]
            new_level = level - 18.0
            col = body.vattr[s_ids, 3]
            mine = col <= np.uint8(max(0, min(255, int(level))))
            if new_level <= 0.0:
                col = np.where(mine, np.uint8(0), col)
                done.append(bid)
            else:
                col = np.where(mine, np.minimum(col, np.uint8(int(new_level))), col)
                self._marks[bid] = (s_ids, new_level)
            body.vattr[s_ids, 3] = col
            tb._vattr_dirty = True
        for bid in done:
            self._marks.pop(bid, None)

    def air_body(self, tb: ToyBackend, body: Any, asset: Any, dt: float, force_scale: float) -> None:
        """Fans push Boop: a jet along the face, with a pull to its axis.

        The jet field of each vertex depends on the vertex position. The field changes little in
        one tick, so the first substep of a tick finds it and the next substeps use it again.
        Only the damping of the side motion uses the velocity of each substep.

        Call it before the substep moves the body: it also keeps the start positions. The swept
        test and the side of each contact use them, because a room wall can turn a vertex
        velocity round in the same substep.
        """
        if not self._active:
            return
        buf = self._body_prev.get(body.body_id)
        if buf is None or buf.shape != body.pos.shape:
            self._body_prev[body.body_id] = body.pos.copy()
        else:
            np.copyto(buf, body.pos)
        self._body_prev_ok.add(body.body_id)
        key = (body.body_id, force_scale)
        jets = self._air_cache.get(key)
        if jets is None:
            jets = self._air_jets(body, force_scale)
            self._air_cache[key] = jets
        for idx, ax, ay, damp, ux, uy in jets:
            v_lat = body.vel[idx, 0] * ux + body.vel[idx, 1] * uy
            body.vel[idx, 0] += (ax - damp * v_lat * ux) * np.float32(dt)
            body.vel[idx, 1] += (ay - damp * v_lat * uy) * np.float32(dt)

    def _air_jets(self, body: Any, force_scale: float) -> list[tuple[Any, ...]]:
        """The jet field of each fan on the vertices of one body, for one tick."""
        out: list[tuple[Any, ...]] = []
        com = body.cluster_centers[1]
        cx = float(com[0])
        cy = float(com[1])
        for pc in self._query(cx - 0.6, cy - 0.6, cx + 0.6, cy + 0.6):
            if pc.kind != "fan":
                continue
            mx = pc.x + pc.nx * pc.r
            my = pc.y + pc.ny * pc.r
            if pc.tuned:
                # The player's strength scales the whole jet. A larger fan pulls to its axis as
                # hard at the same share of its width (the pull per metre goes down with the size).
                reach, w0, fs = pc.reach, pc.mouth_w, force_scale * pc.power
                k_axis = FAN_CENTRE_K * fs / pc.size
                flut = FAN_FLUTTER * math.sqrt(pc.power)
            else:
                # A fan at size 1 and power 1: the numbers of before.
                reach, w0, fs = FAN_RANGE, 0.16, force_scale
                k_axis = FAN_CENTRE_K * force_scale
                flut = 1.8
            # Cheap cull: the body centre must be in the jet, with the body radius as margin.
            dc = (cx - mx) * pc.nx + (cy - my) * pc.ny
            lc = (cx - mx) * pc.ux + (cy - my) * pc.uy
            if dc < -BODY_REACH or dc > reach + BODY_REACH:
                continue
            if abs(lc) > (w0 + max(0.0, dc) * FAN_SPREAD) * 2.2 + BODY_REACH:
                continue
            rel = body.pos[:, :2] - np.array([mx, my], dtype=np.float32)
            dl = rel @ np.array([[pc.nx, pc.ux], [pc.ny, pc.uy]], dtype=np.float32)
            d = dl[:, 0]
            lat = dl[:, 1]
            width = np.float32(w0) + d * np.float32(FAN_SPREAD)
            inside = (d > -0.02) & (d < reach) & (np.abs(lat) < width * np.float32(2.2))
            if not np.any(inside):
                continue
            idx = np.nonzero(inside)[0]
            di = np.clip(d[idx], 0.0, reach)
            li = lat[idx]
            wi = width[idx]
            fall = np.power(np.float32(1.0) - di / np.float32(reach), np.float32(0.7))
            gauss = np.exp(-((li / wi) ** 2))
            a_n = np.float32(FAN_ACCEL * fs) * fall * gauss
            # The jet pulls toward its axis (a ball in a hair dryer) and flutters a little.
            flutter = np.float32(flut * math.sin(self.time * 11.0 + pc.pid * 1.7)) * fall * gauss
            a_l = -np.float32(k_axis) * li * fall + flutter
            ax = (a_n * np.float32(pc.nx) + a_l * np.float32(pc.ux)).astype(np.float32)
            ay = (a_n * np.float32(pc.ny) + a_l * np.float32(pc.uy)).astype(np.float32)
            damp = (np.float32(FAN_LAT_DAMP * fs) * fall).astype(np.float32)
            out.append((idx, ax, ay, damp, np.float32(pc.ux), np.float32(pc.uy)))
        return out

    def collide_body(
        self,
        tb: ToyBackend,
        body: Any,
        asset: Any,
        dt: float,
        impact_acc: dict[tuple[int, int], list[Any]],
        params: dict[str, float],
        grabbed: bool,
        up_vec: np.ndarray,
        com: np.ndarray,
        v_lim: float,
    ) -> tuple[int, bool]:
        """Contacts of one soft body with the pieces. Returns (contact count, standing on a piece)."""
        self._hold_catches(tb, body, asset, grabbed, dt)
        if not self._active:
            return 0, False
        pos = body.pos
        vel = body.vel
        # O(1) spatial hash pre-check before touching all 3004 vertices (99% early exit in open sky)
        cx = float(com[0])
        cy = float(com[1])
        reach_hi = (0.95 if (grabbed or tb._pins) else 0.62) + min(0.55, v_lim * dt + 0.05)
        if not self._query(cx - reach_hi, cy - reach_hi, cx + reach_hi, cy + reach_hi):
            self._body_prev_ok.discard(body.body_id)
            return 0, False
        # The start of the substep: kept by air_body, else estimated from the velocity.
        prev: np.ndarray | None
        if body.body_id in self._body_prev_ok:
            self._body_prev_ok.discard(body.body_id)
            prev = self._body_prev[body.body_id]
        else:
            prev = None
        core = soft_core.CORE
        if core is not None and pos.dtype == np.float32 and vel.dtype == np.float32 and (prev is None or prev.dtype == np.float32):
            # The compiled core: the lines below in one pass (server/soft_core.py body_scan). An
            # estimated start is made below only for a piece that the body box touches, before
            # any vertex moves.
            fast, scan = core.body_scan(pos, prev, vel, np.float32(dt), np.float32(FAST_STEP_M * FAST_STEP_M))
            max_step = float(np.sqrt(scan[4])) if len(fast) else 0.0
            bx0, bx1, by0, by1 = float(scan[0]), float(scan[1]), float(scan[2]), float(scan[3])
        else:
            if prev is None:
                prev = pos - vel * np.float32(dt)
            # A fast vertex moves more than a piece is thick in one substep: it gets a swept test.
            dx = pos[:, 0] - prev[:, 0]
            dy = pos[:, 1] - prev[:, 1]
            step2 = dx * dx + dy * dy
            fast = np.nonzero(step2 > np.float32(FAST_STEP_M * FAST_STEP_M))[0]
            max_step = float(np.sqrt(step2.max())) if len(fast) else 0.0
            # The box of the body this substep. A piece that does not touch it gets no vertex scan.
            bx0 = float(pos[:, 0].min())
            bx1 = float(pos[:, 0].max())
            by0 = float(pos[:, 1].min())
            by1 = float(pos[:, 1].max())
        reach = (0.95 if (grabbed or tb._pins) else 0.62) + max_step
        near = self._query(cx - reach, cy - reach, cx + reach, cy + reach)
        if not near:
            return 0, False
        sweep = min(0.08, v_lim * dt)
        bcx = 0.5 * (bx0 + bx1)
        bcy = 0.5 * (by0 + by1)
        bhx = 0.5 * (bx1 - bx0) + max_step
        bhy = 0.5 * (by1 - by0) + max_step
        restit = params["restitution"]
        fric = params["friction"]
        tan_keep_plain = max(0.35, 1.0 - fric * 0.30)
        dt_ratio = dt / tb._caps.dt
        is_nom = abs(dt_ratio - 1.0) < 1e-4
        soft_p = (0x30000000) | ((body.body_id & 0xFFFF) << 16) | (body.piece_id & 0xFFFF)
        up2 = (float(up_vec[0]), float(up_vec[1]))
        contacts = 0
        support = False
        sup_y_sum = 0.0
        sup_n = 0
        for pc in near:
            rr = pc.r + sweep
            if not self._box_touches(pc, bcx, bcy, bhx, bhy, rr):
                continue
            if prev is None:  # the core path: no vertex has moved yet (only a touched piece moves one)
                prev = pos - vel * np.float32(dt)
            ox = np.float32(pc.x)
            oy = np.float32(pc.y)
            a = (pos[:, 0] - ox) * np.float32(pc.ux) + (pos[:, 1] - oy) * np.float32(pc.uy)
            b = (pos[:, 0] - ox) * np.float32(pc.nx) + (pos[:, 1] - oy) * np.float32(pc.ny)
            cand = (np.abs(b) < rr) & (np.abs(a) < pc.hl + rr)
            idx = np.nonzero(cand)[0]
            if len(idx) == 0 and len(fast) == 0:
                continue
            ai = a[idx]
            bi = b[idx]
            # The side of the face: where the vertex was at the start of the substep.
            b_prev = (prev[idx, 0] - ox) * np.float32(pc.nx) + (prev[idx, 1] - oy) * np.float32(pc.ny)
            side = np.where(b_prev >= 0.0, np.float32(1.0), np.float32(-1.0))
            ca = np.clip(ai, -pc.hl, pc.hl)
            da = ai - ca
            face = np.abs(da) < 1e-7
            # Face region: the side the vertex came from. Cap region: radial, and also on the side
            # the vertex came from (a fast vertex can cross the axis inside a cap).
            dist_cap = np.sqrt(da * da + bi * bi)
            pen = np.where(face, np.float32(pc.r) - side * bi, np.float32(pc.r) - dist_cap)
            hit = pen > 0.0
            safe = np.maximum(dist_cap, np.float32(1e-6))
            nla = np.where(face, np.float32(0.0), da / safe)
            nlb = np.where(face, side, side * np.abs(bi) / safe)
            idx = idx[hit]
            nla = nla[hit]
            nlb = nlb[hit]
            # Each vertex goes onto the surface along its normal (the local move from where it is).
            r32 = np.float32(pc.r)
            move_a = ca[hit] + nla * r32 - ai[hit]
            move_b = nlb * r32 - bi[hit]
            # A fast vertex that the contact above does not answer: its path gets the swept test
            # (a path can cross the face and end a hair past the end of the piece, on the far side).
            s_idx, s_nla, s_nlb = self._swept_body(pc, pos, prev, fast, a, b, idx)
            if len(idx) == 0 and s_idx is None:
                continue
            nwx = nla * np.float32(pc.ux) + nlb * np.float32(pc.nx)
            nwy = nla * np.float32(pc.uy) + nlb * np.float32(pc.ny)
            pos[idx, 0] += move_a * np.float32(pc.ux) + move_b * np.float32(pc.nx)
            pos[idx, 1] += move_a * np.float32(pc.uy) + move_b * np.float32(pc.ny)
            if s_idx is not None:
                # The swept vertices are already at their entry points: add them to the contact patch.
                idx = np.concatenate([idx, s_idx])
                nwx = np.concatenate([nwx, s_nla * np.float32(pc.ux) + s_nlb * np.float32(pc.nx)]).astype(np.float32)
                nwy = np.concatenate([nwy, s_nla * np.float32(pc.uy) + s_nlb * np.float32(pc.ny)]).astype(np.float32)
            contacts += len(idx)

            # Standing on a piece: a face that looks up holds the feet.
            ndu = nwx * np.float32(up2[0]) + nwy * np.float32(up2[1])
            up_hit = ndu > 0.6
            if np.any(up_hit) and np.any(asset.support_vert_mask[idx[up_hit]]):
                support = True
                sup_y_sum += float(pos[idx[up_hit], 1].mean())
                sup_n += 1

            vn = vel[idx, 0] * nwx + vel[idx, 1] * nwy
            closing = vn < 0.0
            v_close_mean = 0.0
            total_imp = 0.0
            if np.any(closing):
                c_idx = idx[closing]
                rel_v = -vn[closing]
                cnx = nwx[closing]
                cny = nwy[closing]
                if pc.kind == "pad":
                    new_vn = np.zeros_like(rel_v)  # the kick below throws the whole body
                else:
                    kind_e = KINDS[pc.kind].get("restitution")
                    # A piece's own bounce meets the gas behind Body 2's skin (server/body2_air.py)
                    rest_k = np.float32(restit if kind_e is None else body2_air.bounce(kind_e, getattr(body, "b2", None)))
                    new_vn = np.where(rel_v > 0.30, rel_v * rest_k, np.float32(0.0))
                dv = rel_v + new_vn
                vel[c_idx, 0] += cnx * dv
                vel[c_idx, 1] += cny * dv
                m_v = asset.vert_mass[c_idx]
                imp_v = m_v * dv
                total_imp = float(imp_v.sum())
                v_close_mean = float(np.sum(m_v * rel_v) / max(1e-6, float(m_v.sum())))
                max_rv = float(rel_v.max())
                if max_rv > 1.4 and params["wave_gain"] > 0.0:
                    n_p = asset.n_part_clusters
                    body.wave_vel[:, 0] += asset.Wm_norm_T[:n_p, c_idx] @ (dv * cnx * np.float32(0.55))
                    body.wave_vel[:, 1] += asset.Wm_norm_T[:n_p, c_idx] @ (dv * cny * np.float32(0.55))
                if total_imp > 1e-6:
                    w_pos = (pos[c_idx] * imp_v[:, None]).sum(axis=0) / total_imp
                    n_avg = np.array([float(np.sum(cnx * imp_v)), float(np.sum(cny * imp_v)), 0.0], dtype=np.float32)
                    nn = float(np.linalg.norm(n_avg))
                    n_avg = n_avg / nn if nn > 1e-6 else np.array([pc.nx, pc.ny, 0.0], dtype=np.float32)
                    tb._add_impact(
                        impact_acc,
                        soft_p,
                        plane_party(PIECE_PLANE_BASE + pc.pid),
                        body.body_id,
                        total_imp,
                        w_pos.astype(np.float32),
                        n_avg,
                        v_close_mean,
                        False,
                        peak_force=total_imp / dt,
                    )

            # Tangential friction of the contact patch.
            if pc.kind == "peg":
                tan_keep = PEG_TAN_KEEP
            elif pc.kind == "spikes":
                tan_keep = 0.25
            else:
                tan_keep = KINDS[pc.kind].get("grip", tan_keep_plain)
            if not is_nom:
                tan_keep = tan_keep ** min(dt_ratio, 3.0)
            vn_now = vel[idx, 0] * nwx + vel[idx, 1] * nwy
            vtx = vel[idx, 0] - vn_now * nwx
            vty = vel[idx, 1] - vn_now * nwy
            keep = np.float32(tan_keep)
            if pc.kind == "peg" and not grabbed:
                slow = np.sqrt(vtx * vtx + vty * vty + vel[idx, 2] ** 2) < PEG_STICTION_V
                keep = np.where(slow, np.float32(0.0), keep)
            vel[idx, 0] = vn_now * nwx + vtx * keep
            vel[idx, 1] = vn_now * nwy + vty * keep
            vel[idx, 2] *= keep

            if pc.kind == "peg":
                self._peg_carry(tb, body, asset, pc, idx, dt)
            elif pc.kind == "pad":
                self._pad_kick(tb, body, asset, pc, idx, nwx, nwy, v_close_mean, v_lim)
            elif pc.kind == "spikes" and v_close_mean >= SPIKE_CATCH_SPEED and not grabbed:
                self._spike_catch(tb, body, asset, pc, idx)
            hook = self.body_hooks.get(pc.kind)
            if hook is not None:
                hook(tb, body, asset, pc, total_imp, v_close_mean, dt)

        if support and sup_n:
            body.support_y = max(float(body.support_y), sup_y_sum / sup_n)
        return contacts, support

    @staticmethod
    def _swept_body(
        pc: Piece,
        pos: np.ndarray,
        prev: np.ndarray,
        fast: np.ndarray,
        a: np.ndarray,
        b: np.ndarray,
        done: np.ndarray,
    ) -> tuple[np.ndarray | None, np.ndarray, np.ndarray]:
        """Fast vertices that jumped over the piece in this substep: move them back to the entry point.

        The path of a vertex goes from its start position (``prev``) to its position now. The
        vertices in ``done`` already have a contact with this piece.
        """
        if len(fast) == 0:
            return None, np.empty(0), np.empty(0)
        if len(done):
            answered = np.zeros(len(pos), dtype=bool)
            answered[done] = True
            f = fast[~answered[fast]]
        else:
            f = fast
        if len(f) == 0:
            return None, np.empty(0), np.empty(0)
        # Exact cut: a straight path can touch the capsule only if its b enters [-r, r].
        r32 = np.float32(pc.r)
        b0s = (prev[f, 0] - np.float32(pc.x)) * np.float32(pc.nx) + (prev[f, 1] - np.float32(pc.y)) * np.float32(pc.ny)
        b1s = b[f]
        near = (
            ((b0s >= r32) != (b1s >= r32))
            | ((b0s <= -r32) != (b1s <= -r32))
            | (np.abs(b0s) < r32 * np.float32(1.01))
            | (np.abs(b1s) < r32 * np.float32(1.01))
        )
        if not np.any(near):
            return None, np.empty(0), np.empty(0)
        f = f[near]
        a1 = a[f].astype(np.float64)
        b1 = b[f].astype(np.float64)
        px = prev[f, 0].astype(np.float64) - pc.x
        py = prev[f, 1].astype(np.float64) - pc.y
        a0 = px * pc.ux + py * pc.uy
        b0 = px * pc.nx + py * pc.ny
        hit, ea, eb, nla, nlb = swept_hits(a0, b0, a1, b1, pc.hl, pc.r)
        if not np.any(hit):
            return None, np.empty(0), np.empty(0)
        ids = f[hit]
        ea = ea[hit] + nla[hit] * 1e-4
        eb = eb[hit] + nlb[hit] * 1e-4
        pos[ids, 0] = (pc.x + ea * pc.ux + eb * pc.nx).astype(np.float32)
        pos[ids, 1] = (pc.y + ea * pc.uy + eb * pc.ny).astype(np.float32)
        return ids, nla[hit].astype(np.float32), nlb[hit].astype(np.float32)

    @staticmethod
    def _box_touches(pc: Piece, bcx: float, bcy: float, bhx: float, bhy: float, rr: float) -> bool:
        """Separating axis test of a body box against the rectangle of a piece (grown by rr)."""
        ex = abs(pc.ux) * pc.hl + rr
        ey = abs(pc.uy) * pc.hl + rr
        dx = bcx - pc.x
        dy = bcy - pc.y
        if abs(dx) > ex + bhx or abs(dy) > ey + bhy:
            return False
        # The face axis of the piece.
        if abs(dx * pc.nx + dy * pc.ny) > rr + bhx * abs(pc.nx) + bhy * abs(pc.ny):
            return False
        # The length axis of the piece.
        return abs(dx * pc.ux + dy * pc.uy) <= pc.hl + rr + bhx * abs(pc.ux) + bhy * abs(pc.uy)

    def _peg_carry(self, tb: ToyBackend, body: Any, asset: Any, pc: Piece, idx: np.ndarray, dt: float) -> None:
        """A thin peg carries the whole body along its contact normal.

        Vertex contacts alone let a thin peg slip between the vertices and cut through the body.
        The peg takes the body's weight along the normal and slows the body's centre into it.
        The tangential part stays free: an off-centre body rolls round the peg and falls off.
        """
        if len(idx) < PEG_CARRY_MIN_VERTS:
            return
        patch = body.pos[idx].mean(axis=0)
        nx = float(patch[0]) - pc.x
        ny = float(patch[1]) - pc.y
        nn = math.hypot(nx, ny)
        if nn < 1e-5:
            return
        nx /= nn
        ny /= nn
        v_com = asset.Wm_norm_T[-1] @ body.vel
        v_n = float(v_com[0]) * nx + float(v_com[1]) * ny
        g = tb._gravity_vec()
        g_n = float(g[0]) * nx + float(g[1]) * ny
        dv = 0.0
        if g_n < 0.0:
            dv -= g_n * dt  # the weight along the normal
        if v_n < 0.0:
            dv -= v_n * (1.0 - math.exp(-PEG_CARRY_RATE * dt))  # the body squashes on, then stops
        if dv > 0.0:
            body.vel[:, 0] += np.float32(dv * nx)
            body.vel[:, 1] += np.float32(dv * ny)

    def _pad_kick(
        self,
        tb: ToyBackend,
        body: Any,
        asset: Any,
        pc: Piece,
        idx: np.ndarray,
        nwx: np.ndarray,
        nwy: np.ndarray,
        v_close: float,
        v_lim: float,
    ) -> None:
        """A pad throws the whole body back: more speed out than in, never less than the minimum kick."""
        key = (body.body_id, pc.pid)
        if self._pad_cool.get(key, -1.0) > self.time:
            return
        if pc.params and pc.params.get("toy"):
            # A toy pad (server/toybox.py) throws along its face from each side: its shape shows
            # where it throws, and a hit on its tall end does not throw Boop back.
            nwx = np.full_like(nwx, np.float32(pc.nx))
            nwy = np.full_like(nwy, np.float32(pc.ny))
        nx = float(np.mean(nwx))
        ny = float(np.mean(nwy))
        nn = math.hypot(nx, ny)
        if nn < 1e-4:
            return
        nx /= nn
        ny /= nn
        v_com = asset.Wm_norm_T[-1] @ body.vel
        v_n = float(v_com[0]) * nx + float(v_com[1]) * ny
        if v_n > 0.6:
            return  # already leaving
        # The cap: the space's pad limit, and never over the vertex speed limit of the host. A room
        # pad's power scales the kick, its gain and its cap (an untuned pad: the code of before).
        kick = pc.params.get("kick") if pc.params else None
        if isinstance(kick, float) and kick > 0.0:
            # A toy spring (server/toybox.py): its own kick, over the space's pad limit
            want = min(v_lim, max(kick, PAD_GAIN * max(0.0, -v_n)))
        elif pc.tuned:
            p = pc.power
            want = min(
                self.pad_speed_max * p,
                v_lim,
                max(PAD_MIN_KICK * p, PAD_GAIN * p * max(0.0, -v_n), v_close * PAD_GAIN * p),
            )
        else:
            want = min(self.pad_speed_max, v_lim, max(PAD_MIN_KICK, PAD_GAIN * max(0.0, -v_n), v_close * PAD_GAIN))
        dv = want - v_n
        if dv <= 0.0:
            return
        # More kick near the pad: the body squashes, then stretches as it leaves.
        hit_c = body.pos[idx].mean(axis=0)
        d2 = np.sum((body.pos - hit_c[None, :]) ** 2, axis=1)
        w = np.exp(-d2 / np.float32(0.18 * 0.18)).astype(np.float32)
        w_mean = float(np.dot(asset.vert_mass, w) / max(1e-6, float(asset.vert_mass.sum())))
        w = np.float32(0.75) + np.float32(0.25) * w / np.float32(max(1e-4, w_mean))
        body.vel[:, 0] += w * np.float32(dv * nx)
        body.vel[:, 1] += w * np.float32(dv * ny)
        body.dazed_timer = max(body.dazed_timer, 0.35)
        self._pad_cool[key] = self.time + PAD_COOLDOWN_S
        tb._last_external_action_time = tb._last_sim_time

    def _spike_catch(self, tb: ToyBackend, body: Any, asset: Any, pc: Piece, idx: np.ndarray) -> None:
        key = (body.body_id, pc.pid)
        if self._cooldown.get(key, -1.0) > self.time:
            return
        for c in self._catches:
            if c.body_id == body.body_id and c.pid == pc.pid:
                return
        tips = np.unique(idx).astype(np.int64)
        if len(tips) == 0:
            return
        # The spikes go into the flesh: hold the tips and, less, the body around them.
        centre = body.pos[tips].mean(axis=0)
        d2 = np.sum((body.pos - centre[None, :]) ** 2, axis=1)
        near = d2 < np.float32(SPIKE_GRIP_R * SPIKE_GRIP_R)
        near[tips] = True
        ids = np.nonzero(near)[0].astype(np.int64)
        weights = np.exp(-d2[ids] / np.float32(0.5 * SPIKE_GRIP_R * SPIKE_GRIP_R)).astype(np.float32)
        weights[np.isin(ids, tips)] = 1.0
        # The body sticks like a dart: most of its motion stops at the catch.
        body.vel *= np.float32(1.0 - SPIKE_STICK)
        body.vel[tips] = 0.0
        anchors = body.pos[ids].copy()
        d0 = float(np.linalg.norm(centre - asset.Wm_norm_T[-1] @ body.pos))
        self._catches.append(
            _Catch(
                body_id=body.body_id,
                pid=pc.pid,
                ids=ids,
                anchors=anchors,
                weights=weights,
                until=self.time + SPIKE_HOLD_S,
                centre=centre,
                d0=d0,
            )
        )
        body.flinch_timer = max(body.flinch_timer, 0.3)
        s_ids = asset.global_to_surf[tips]
        s_ids = s_ids[s_ids >= 0]
        if len(s_ids):
            body.vattr[s_ids, 3] = np.maximum(body.vattr[s_ids, 3], np.uint8(SPIKE_MARK))
            prev = self._marks.get(body.body_id)
            if prev is not None:
                s_ids = np.union1d(prev[0], s_ids)
            self._marks[body.body_id] = (s_ids, float(SPIKE_MARK))
            tb._vattr_dirty = True

    def _hold_catches(self, tb: ToyBackend, body: Any, asset: Any, grabbed: bool, dt: float) -> None:
        if not self._catches:
            return
        keep: list[_Catch] = []
        com = None
        carried = False
        for c in self._catches:
            if c.body_id != body.body_id:
                keep.append(c)
                continue
            if com is None:
                com = asset.Wm_norm_T[-1] @ body.pos
            if float(np.linalg.norm(com - c.centre)) > c.d0 + SPIKE_RIP_STRETCH:
                # Torn free: the stretched skin snaps back toward the body.
                self._cooldown[(c.body_id, c.pid)] = self.time + SPIKE_COOLDOWN_S
                pull = com - c.centre
                pull = pull / max(1e-5, float(np.linalg.norm(pull)))
                body.vel[c.ids] += (pull * np.float32(2.5))[None, :]
                continue
            if grabbed:
                if c.grabbed_since < 0.0:
                    c.grabbed_since = self.time
                elif self.time - c.grabbed_since > 0.12:
                    self._cooldown[(c.body_id, c.pid)] = self.time + SPIKE_COOLDOWN_S
                    continue
            if self.time >= c.until:
                self._cooldown[(c.body_id, c.pid)] = self.time + SPIKE_COOLDOWN_S
                continue
            w = c.weights[:, None]
            body.pos[c.ids] += (c.anchors - body.pos[c.ids]) * w
            body.vel[c.ids] *= np.float32(1.0) - w
            if not carried:
                # The flesh in the spikes carries the body's weight: the body hangs and sways,
                # and its centre stretches a little below the catch.
                carried = True
                g = tb._gravity_vec().astype(np.float32)
                acc = -g * np.float32(SPIKE_CARRY)
                off = c.centre - com
                d = float(np.linalg.norm(off))
                if d > c.d0:
                    acc = acc + (off / d * np.float32(SPIKE_SPRING * (d - c.d0))).astype(np.float32)
                v_com = asset.Wm_norm_T[-1] @ body.vel
                acc = acc - v_com.astype(np.float32) * np.float32(SPIKE_SWAY_DAMP)
                body.vel += (acc * np.float32(dt))[None, :]
            keep.append(c)
        self._catches = keep

    def caught(self, body_id: int) -> bool:
        return any(c.body_id == body_id for c in self._catches)

    # ------------------------------------------------------------------
    # Physics: the props
    # ------------------------------------------------------------------

    def air_prop(self, ps: Any, dt: float, force_scale: float) -> None:
        if not self._active:
            return
        # Called before the prop moves in this substep: keep its position for the swept test.
        self._prop_prev[ps.prop_id] = ps.pos.copy()
        px = float(ps.pos[0])
        py = float(ps.pos[1])
        for pc in self._query(px - 0.2, py - 0.2, px + 0.2, py + 0.2):
            if pc.kind != "fan":
                continue
            mx = pc.x + pc.nx * pc.r
            my = pc.y + pc.ny * pc.r
            if pc.tuned:
                reach, w0, fs = pc.reach, pc.mouth_w, force_scale * pc.power
                k_axis, k_damp = FAN_CENTRE_K * fs / pc.size, FAN_LAT_DAMP * fs
            else:  # a fan at size 1 and power 1: the numbers of before
                reach, w0, fs = FAN_RANGE, 0.16, force_scale
                k_axis, k_damp = FAN_CENTRE_K, FAN_LAT_DAMP
            d = (px - mx) * pc.nx + (py - my) * pc.ny
            if d < -0.05 or d > reach:
                continue
            lat = (px - mx) * pc.ux + (py - my) * pc.uy
            width = w0 + max(0.0, d) * FAN_SPREAD
            if abs(lat) > width * 2.2:
                continue
            fall = (1.0 - max(0.0, d) / reach) ** 0.7
            gauss = math.exp(-((lat / width) ** 2))
            a_n = FAN_FORCE_PROP * fs * fall * gauss / max(0.2, float(ps.mass))
            v_lat = float(ps.vel[0]) * pc.ux + float(ps.vel[1]) * pc.uy
            a_l = (-k_axis * lat - k_damp * v_lat) * fall * gauss * min(1.0, 1.5 / max(0.2, float(ps.mass)))
            ps.vel[0] += np.float32((a_n * pc.nx + a_l * pc.ux) * dt)
            ps.vel[1] += np.float32((a_n * pc.ny + a_l * pc.uy) * dt)
            ps.asleep = False

    @staticmethod
    def _sweep_prop(ps: Any, prev: np.ndarray, near: list[Piece], rb: float) -> int:
        """A fast prop that jumped over a piece goes back to where its path first touched it.

        Returns the id of that piece (its contact below always answers), or -1.
        """
        best_t = math.inf
        best = None
        x1 = float(ps.pos[0])
        y1 = float(ps.pos[1])
        x0 = float(prev[0])
        y0 = float(prev[1])
        for pc in near:
            a0 = np.array([(x0 - pc.x) * pc.ux + (y0 - pc.y) * pc.uy])
            b0 = np.array([(x0 - pc.x) * pc.nx + (y0 - pc.y) * pc.ny])
            a1 = np.array([(x1 - pc.x) * pc.ux + (y1 - pc.y) * pc.uy])
            b1 = np.array([(x1 - pc.x) * pc.nx + (y1 - pc.y) * pc.ny])
            hit, ea, eb, _na, _nb = swept_hits(a0, b0, a1, b1, pc.hl, pc.r + rb)
            if not hit[0]:
                continue
            da = float(a1[0] - a0[0])
            db = float(b1[0] - b0[0])
            span = math.hypot(da, db)
            t = math.hypot(float(ea[0] - a0[0]), float(eb[0] - b0[0])) / max(1e-9, span)
            if t < best_t:
                best_t = t
                best = (pc, float(ea[0]), float(eb[0]))
        if best is None:
            return -1
        pc, ea, eb = best
        # A hair inside the grown shape, so that the contact below answers it.
        k = 1.0 - 1e-3
        ps.pos[0] = np.float32(pc.x + (ea * pc.ux + eb * pc.nx) * k)
        ps.pos[1] = np.float32(pc.y + (ea * pc.uy + eb * pc.ny) * k)
        return pc.pid

    def collide_prop(self, tb: ToyBackend, ps: Any, dt: float, impact_acc: dict[tuple[int, int], list[Any]]) -> None:
        if not self._active:
            return
        hold = self._prop_catch.get(ps.prop_id)
        if hold is not None:
            if self.time < hold.until and hold.pid in self.pieces and self.pieces[hold.pid].on:
                ps.pos[:] = hold.pos
                ps.vel[:] = 0.0
                ps.omega *= np.float32(0.5)
                return
            self._prop_catch.pop(ps.prop_id, None)
            self._cooldown[(-1 - ps.prop_id, hold.pid)] = self.time + SPIKE_COOLDOWN_S
        px = float(ps.pos[0])
        py = float(ps.pos[1])
        rb = ps.bounding_radius()
        prev = self._prop_prev.pop(ps.prop_id, None)
        sx, sy = (float(prev[0]), float(prev[1])) if prev is not None else (px, py)
        # The pieces near the path of this substep (a fast prop: along the whole path).
        near = self.query_swept((sx, sy), (sx, sy), (px - sx, py - sy), rb + 0.1)
        if not near:
            return
        forced = -1
        if prev is not None and math.hypot(px - float(prev[0]), py - float(prev[1])) > FAST_STEP_M:
            forced = self._sweep_prop(ps, prev, near, rb)
            px = float(ps.pos[0])
            py = float(ps.pos[1])
        R = None
        for pc in near:
            dx = px - pc.x
            dy = py - pc.y
            a = dx * pc.ux + dy * pc.uy
            b = dx * pc.nx + dy * pc.ny
            ca = min(pc.hl, max(-pc.hl, a))
            da = a - ca
            if abs(da) < 1e-9:
                # The side of the face: where the prop was at the start of the substep.
                if prev is not None:
                    b_prev = (sx - pc.x) * pc.nx + (sy - pc.y) * pc.ny
                else:
                    b_prev = b - (float(ps.vel[0]) * pc.nx + float(ps.vel[1]) * pc.ny) * dt
                side = 1.0 if b_prev >= 0.0 else -1.0
                nlx, nly = 0.0, side
                dist = side * b
            else:
                dist = math.hypot(da, b)
                if dist < 1e-9:
                    continue
                nlx, nly = da / dist, b / dist
            nwx = nlx * pc.ux + nly * pc.nx
            nwy = nlx * pc.uy + nly * pc.ny
            # Support radius of the prop shape along the contact normal.
            if ps.shape == "sphere":
                r_eff = float(ps.size[0])
            else:
                if R is None:
                    from .toy_backend import _quat_to_mat3

                    R = _quat_to_mat3(ps.quat)
                if ps.shape == "capsule":
                    ax_n = abs(float(R[0, 1]) * nwx + float(R[1, 1]) * nwy)
                    r_eff = float(ps.size[0]) + ax_n * float(ps.size[1])
                else:
                    r_eff = sum(
                        abs(float(R[0, k]) * nwx + float(R[1, k]) * nwy) * float(ps.size[k]) for k in range(3)
                    )
            pen = pc.r + r_eff - dist
            if pen <= 0.0:
                if pc.pid != forced:
                    continue
                pen = 0.0  # the swept test put the prop on this piece
            ps.pos[0] += np.float32(nwx * pen)
            ps.pos[1] += np.float32(nwy * pen)
            px = float(ps.pos[0])
            py = float(ps.pos[1])
            vn = float(ps.vel[0]) * nwx + float(ps.vel[1]) * nwy
            if vn >= 0.0:
                continue
            rel_v = -vn
            if pc.kind == "pad" and pc.tuned:
                p = pc.power
                out = min(self.pad_speed_max * p, SAFETY_SPEED_MS, max(PAD_MIN_KICK * p, rel_v * PAD_GAIN * p))
            elif pc.kind == "pad":
                out = min(self.pad_speed_max, max(PAD_MIN_KICK, rel_v * PAD_GAIN))
            elif pc.kind == "spikes" and rel_v >= SPIKE_CATCH_SPEED and self._cooldown.get((-1 - ps.prop_id, pc.pid), -1.0) <= self.time:
                ps.vel[:] = 0.0
                ps.omega[:] = 0.0
                self._prop_catch[ps.prop_id] = _PropCatch(pid=pc.pid, pos=ps.pos.copy(), until=self.time + SPIKE_HOLD_S)
                out = 0.0
            else:
                out = rel_v * float(ps.restitution) if rel_v > 0.15 else 0.0
            dvn = rel_v + out
            ps.vel[0] += np.float32(nwx * dvn)
            ps.vel[1] += np.float32(nwy * dvn)
            # Friction and rolling spin, as on a room plane.
            n3 = np.array([nwx, nwy, 0.0], dtype=np.float32)
            vt = ps.vel - np.float32(float(np.dot(ps.vel, n3))) * n3
            grip = 0.5 if pc.kind == "peg" else 0.22
            ps.vel -= vt * np.float32(float(ps.friction) * grip)
            ps.omega += np.cross(n3, vt) * np.float32(0.25 / max(0.03, r_eff))
            ps.asleep = False
            imp = float(ps.mass) * dvn
            hit = np.array([px - nwx * r_eff, py - nwy * r_eff, float(ps.pos[2])], dtype=np.float32)
            tb._add_impact(
                impact_acc,
                0x20000000 | (ps.prop_id & 0xFFFF),
                plane_party(PIECE_PLANE_BASE + pc.pid),
                0xFF,
                imp,
                hit,
                n3,
                rel_v,
                True,
            )
            hook = self.prop_hooks.get(pc.kind)
            if hook is not None:
                hook(tb, ps, pc, imp, rel_v)


class RoomBuild:
    """Room size and placed pieces of one ``ToyBackend``: the room rules over one ``PieceSpace``.

    The room clamps a new piece to the live room box, keeps MAX_PIECES and gives the room
    kinds only. Its space has the live room box as bounds, so a piece outside a smaller room
    waits, off, until the room grows again.
    """

    def __init__(self, room_min: np.ndarray, room_max: np.ndarray) -> None:
        self.start_min = np.asarray(room_min, dtype=np.float32).copy()
        self.start_max = np.asarray(room_max, dtype=np.float32).copy()
        sw = float(self.start_max[0] - self.start_min[0])
        sh = float(self.start_max[1] - self.start_min[1])
        self.start_w = sw
        self.start_h = sh
        self.max_w = round(max(sw, min(ROOM_WIDTH_MAX_M, sw * ROOM_WIDTH_FACTOR_MAX)), 4)
        self.max_h = round(max(sh, min(ROOM_HEIGHT_MAX_M, sh * ROOM_HEIGHT_FACTOR_MAX)), 4)
        self.space = PieceSpace(self.start_min, self.start_max, pad_speed_max=PAD_SPEED_MAX)
        self._foam: list[int] = []  # the ids of the room's mattresses (toys with a soft shell)

    @property
    def pieces(self) -> dict[int, Piece]:
        return self.space.pieces

    # ------------------------------------------------------------------
    # The toys of the toy box in the room (server/toybox.py)
    # ------------------------------------------------------------------

    def toys_used(self) -> dict[str, int]:
        """How many of each toy stand in the room."""
        out: dict[str, int] = {}
        for pc in self.space.pieces.values():
            toy = (pc.params or {}).get("toy")
            if isinstance(toy, str):
                out[toy] = out.get(toy, 0) + 1
        return out

    def _toy_piece(
        self, tb: ToyBackend, toy: Any, x: Any, *, pid: int | None, tune: dict[str, Any] | None = None
    ) -> Piece | None:
        """A room toy on the floor at x, or None (not a room toy, a bad x, a room too small).

        ``tune``: the player's ``size``, ``power`` and (a fan) ``angle`` of a fan or a pad, kept in
        the room's limits (server/toybox.py ROOM_TUNED). A bad number gives None.
        """
        from . import toybox as tbx  # toybox imports range_pieces, which imports this module

        if not isinstance(toy, str) or not _finite(x):
            return None
        over: dict[str, float] = {}
        if toy in tbx.ROOM_TUNED:
            for k, v in (tune or {}).items():
                if k not in ("size", "power", "angle") or v is None:
                    continue
                if not _finite(v) or (k != "angle" and float(v) <= 0.0):
                    return None
                over[k] = float(v)
            if "size" in over:
                over["size"] = round(min(SIZE_MAX, max(SIZE_MIN, over["size"])), 4)
            if "power" in over:
                lo_p, hi_p = POWER_RANGE[toy]
                over["power"] = round(min(hi_p, max(lo_p, over["power"])), 4)
        args = tbx.room_piece(
            toy, float(x), float(tb._room_min[1]), (float(tb._room_min[0]), float(tb._room_max[0])), **over
        )
        if args is None:
            return None
        if args["kind"] not in KINDS:
            from .range_pieces import ensure_kinds

            ensure_kinds()  # the stage foam is a kind of the Range's spaces
        return self.space.make_piece(args, pid=pid, kinds=ROOM_KINDS | {args["kind"]}, tune=True)

    def _toy_owned(self, tb: ToyBackend, toy: str) -> int:
        rng = getattr(tb, "_range", None)
        box = getattr(rng, "toybox", None)
        if box is None:
            from . import toybox as tbx

            return int(tbx.TOYS.get(toy, {}).get("count", 0))
        return int(box.owned.get(toy, 0))

    def _refresh_toys(self) -> None:
        self._foam = [pid for pid in sorted(self.space.pieces) if self.space.pieces[pid].kind == "foam"]

    def soft_shell(self, tb: ToyBackend, body: Any, asset: Any, dt: float, impact_acc: Any) -> int:
        """One substep of the soft shells of the room's mattresses (the stage foam's shell)."""
        if not self._foam:
            return 0
        from .range_pieces import foam_shell

        return foam_shell(tb, body, asset, dt, impact_acc, self.space, self._foam)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def on_world_reset(self, tb: ToyBackend, *, keep: bool) -> None:
        """A reset keeps the room and the pieces. A seed reset (tests) restores the start room."""
        self.space.reset_state()
        if not keep:
            tb._room_min = self.start_min.copy()
            tb._room_max = self.start_max.copy()
            self.space.clear(restart_ids=True)
            self.space.set_bounds(tb._room_min, tb._room_max)
            self._refresh_toys()

    def room_json(self, tb: ToyBackend) -> dict[str, Any]:
        return {
            "min": [round(float(v), 4) for v in tb._room_min],
            "max": [round(float(v), 4) for v in tb._room_max],
            "max_width": self.max_w,
            "max_height": self.max_h,
            "max_pieces": MAX_PIECES,
            # The shapes of the room kinds (half thickness r, length range lo..hi, default d).
            # (and the stage foam while a toy mattress stands in the room, server/toybox.py)
            "kinds": {k: {n: KINDS[k][n] for n in ("r", "lo", "hi", "d")} for k in KINDS if k in ROOM_KINDS or (k == "foam" and self._foam)},
            # The player's size and power of a piece (docs/PROTOCOL.md section 11.4).
            "tune": {
                "size": [SIZE_MIN, SIZE_MAX],
                "power": {k: list(v) for k, v in POWER_RANGE.items()},
                # The jet of a size 1 fan, and its push on a prop (the client's aim line flies
                # a prop through it: client/src/controls_logic.js fanAirOnProp)
                "fan": {
                    "reach": FAN_RANGE,
                    "mouth_w": FAN_MOUTH_W,
                    "spread": FAN_SPREAD,
                    "force_prop": FAN_FORCE_PROP,
                    "centre_k": FAN_CENTRE_K,
                    "lat_damp": FAN_LAT_DAMP,
                },
            },
            # The toy box (server/toybox.py): the toys that the player owns and the toys in the room.
            # One inventory: a stage's build and the room each take up to the owned count.
            "toys": self._toys_json(tb),
        }

    def _toys_json(self, tb: ToyBackend) -> dict[str, Any]:
        from . import toybox as tbx

        rng = getattr(tb, "_range", None)
        body = rng.body_toys.state_json() if rng is not None and not rng.on else {}
        return {
            "owned": {k: self._toy_owned(tb, k) for k in tbx.TOY_ORDER},
            "used": self.toys_used(),
            # The balloons and the rocket on Boop in the room (server/toybox.py BodyToys)
            "body": body,
        }

    def pieces_json(self) -> list[dict[str, Any]]:
        return self.space.pieces_json()

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def apply(self, tb: ToyBackend, cmd: str, args: dict[str, Any]) -> CommandOutcome:
        out = self._apply(tb, cmd, args)
        self._refresh_toys()
        return out

    def _apply(self, tb: ToyBackend, cmd: str, args: dict[str, Any]) -> CommandOutcome:
        space = self.space
        if cmd == "set_room":
            w = args.get("width")
            h = args.get("height")
            if not _finite(w, h):
                return CommandOutcome(ok=False, error="range")
            w = round(float(w), 2)
            h = round(float(h), 2)
            if not (self.start_w - 1e-3 <= w <= self.max_w + 1e-3 and self.start_h - 1e-3 <= h <= self.max_h + 1e-3):
                return CommandOutcome(ok=False, error="range")
            moved = self.set_room(tb, w, h)
            return CommandOutcome(
                ok=True, result=self.room_json(tb), scene_changed=True, discontinuity=moved
            )

        if cmd == "place_piece":
            if len(space.pieces) >= MAX_PIECES:
                return CommandOutcome(ok=False, error="range", result={"reason": "max_pieces"})
            toy = args.get("toy")
            if toy is not None:
                # A toy of the toy box: it stands on the floor at pos[0]. A toy that the player owns
                # has no count in the room (the room is for play): only MAX_PIECES limits it.
                if not isinstance(toy, str) or self._toy_owned(tb, toy) <= 0:
                    return CommandOutcome(ok=False, error="range", result={"reason": "no_toys"})
                pos = args.get("pos")
                x = pos[0] if isinstance(pos, (list, tuple)) and pos else None
                pc = self._toy_piece(tb, toy, x, pid=None, tune=args)
            else:
                pc = self._piece_from_args(tb, args, pid=None)
            if pc is None:
                return CommandOutcome(ok=False, error="range")
            space.put(pc)
            ev = self._piece_event(pc, 1)
            return CommandOutcome(ok=True, result={"id": pc.pid}, scene_changed=True, events=[ev])

        if cmd == "move_piece":
            pid = args.get("id")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid not in space.pieces:
                return CommandOutcome(ok=False, error="range")
            old = space.pieces[pid]
            toy = (old.params or {}).get("toy")
            if toy is not None:
                # A toy moves along the floor only (a pad turns to face the room). A fan or a pad
                # keeps its size, its strength and (a fan) its aim, or takes the new ones.
                pos = args.get("pos", [old.x, old.y])
                x = pos[0] if isinstance(pos, (list, tuple)) and pos else None
                tune = {"size": old.size, "power": old.power, "angle": old.angle}
                tune.update({k: args[k] for k in ("size", "power", "angle") if k in args})
                pc = self._toy_piece(tb, toy, x, pid=pid, tune=tune)
                if pc is None:
                    return CommandOutcome(ok=False, error="range")
                space.put(pc)
                return CommandOutcome(ok=True, result={"id": pid}, scene_changed=True)
            merged = {
                "kind": old.kind,
                "pos": args.get("pos", [old.x, old.y]),
                "angle": args.get("angle", old.angle),
                "length": args.get("length", old.length),
                "size": args.get("size", old.size),
                "power": args.get("power", old.power),
            }
            pc = self._piece_from_args(tb, merged, pid=pid)
            if pc is None:
                return CommandOutcome(ok=False, error="range")
            space.put(pc)
            return CommandOutcome(ok=True, result={"id": pid}, scene_changed=True)

        if cmd == "remove_piece":
            pid = args.get("id")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid not in space.pieces:
                return CommandOutcome(ok=False, error="range")
            pc = space.remove(pid)
            assert pc is not None
            return CommandOutcome(ok=True, result={"id": pid}, scene_changed=True, events=[self._piece_event(pc, 2)])

        if cmd == "clear_pieces":
            n = space.clear()
            return CommandOutcome(ok=True, result={"removed": n}, scene_changed=True)

        if cmd == "restore_build":
            room = args.get("room")
            moved = False
            if isinstance(room, dict) and _finite(room.get("width"), room.get("height")):
                w = min(self.max_w, max(self.start_w, round(float(room["width"]), 2)))
                h = min(self.max_h, max(self.start_h, round(float(room["height"]), 2)))
                moved = self.set_room(tb, w, h)
            raw = args.get("pieces")
            space.clear()
            placed = 0
            if isinstance(raw, list):
                for item in raw[:MAX_PIECES]:
                    if not isinstance(item, dict):
                        continue
                    toy = (item.get("params") or {}).get("toy") if isinstance(item.get("params"), dict) else None
                    if toy is not None:
                        # A saved toy stands again on the floor with its tune, when the player owns it
                        if not isinstance(toy, str) or self._toy_owned(tb, toy) <= 0:
                            continue
                        pos = item.get("pos")
                        x = pos[0] if isinstance(pos, (list, tuple)) and pos else None
                        tune = {k: item[k] for k in ("size", "power", "angle") if k in item}
                        pc = self._toy_piece(tb, toy, x, pid=None, tune=tune)
                        if pc is None:
                            pc = self._toy_piece(tb, toy, x, pid=None)  # a bad tune: the toy's own
                        if pc is not None:
                            space.pieces[pc.pid] = pc
                            placed += 1
                        continue
                    # A fan or a pad of the builder of before (no toy name) stands as it was: the
                    # same place, aim, size and strength. The tray makes toys only (2026-12-08).
                    # No clamp: a piece outside a smaller room waits, off, until the room grows again.
                    pc = self._piece_from_args(tb, item, pid=None, clamp=False)
                    if pc is not None:
                        space.pieces[pc.pid] = pc
                        placed += 1
            space.reindex()
            return CommandOutcome(
                ok=True,
                result={"placed": placed, "room": self.room_json(tb)},
                scene_changed=True,
                discontinuity=moved,
            )

        return CommandOutcome(ok=False, error="unknown")

    def _piece_from_args(
        self, tb: ToyBackend, args: dict[str, Any], *, pid: int | None, clamp: bool = True
    ) -> Piece | None:
        """A room piece: a room kind, no params, the centre clamped into the live room.

        ``size`` and ``power`` are optional (an old save has neither): 1 when they are missing.
        """
        room_args = {k: args[k] for k in ("kind", "pos", "angle", "length", "size", "power") if k in args}
        if clamp:
            return self.space.make_piece(
                room_args, pid=pid, clamp_min=tb._room_min, clamp_max=tb._room_max, kinds=ROOM_KINDS, tune=True
            )
        return self.space.make_piece(room_args, pid=pid, kinds=ROOM_KINDS, tune=True)

    def _piece_event(self, pc: Piece, action: int) -> EventRecord:
        """A tool event for the sound of a placed (1) or removed (2) piece. ``a`` = 256 + kind id."""
        return EventRecord(
            EV_TOOL,
            0xFF,
            PIECE_PLANE_BASE + KIND_IDS[pc.kind],
            action,
            (pc.x, pc.y, 0.0),
            (pc.nx, pc.ny, 0.0),
            0.3,
            float(pc.pid),
        )

    def set_room(self, tb: ToyBackend, width: float, height: float) -> bool:
        """Set the live room box. Move Boop and the props inside it. Return True if something moved."""
        half_w = 0.5 * width
        new_min = np.array([-half_w, float(self.start_min[1]), float(self.start_min[2])], dtype=np.float32)
        new_max = np.array([half_w, float(self.start_min[1]) + height, float(self.start_max[2])], dtype=np.float32)
        tb._room_min = new_min
        tb._room_max = new_max
        moved = False
        margin = np.float32(0.01)
        for b in tb._bodies:
            lo = b.pos.min(axis=0)
            hi = b.pos.max(axis=0)
            shift = np.zeros(3, dtype=np.float32)
            for ax in (0, 1):
                if hi[ax] > new_max[ax] - margin:
                    shift[ax] = (new_max[ax] - margin) - hi[ax]
                if lo[ax] + shift[ax] < new_min[ax] + margin:
                    shift[ax] = (new_min[ax] + margin) - lo[ax]
            if float(np.abs(shift).max()) > 0.0:
                b.pos += shift[None, :]
                b.cluster_centers = b.cluster_centers + shift[None, :]
                moved = True
        for ps in tb._props.values():
            r = np.float32(ps.bounding_radius() + 0.005)
            clamped = np.minimum(np.maximum(ps.pos, new_min + r), new_max - r).astype(np.float32)
            if not np.array_equal(clamped, ps.pos):
                ps.pos = clamped
                ps.is_new = True
                ps.asleep = False
                moved = True
        if tb._grab is not None:
            tb._grab.target = np.minimum(np.maximum(tb._grab.target, new_min), new_max).astype(np.float32)
        for pin in tb._pins.values():
            pin.target = np.minimum(np.maximum(pin.target, new_min), new_max).astype(np.float32)
        if moved:
            tb._discontinuity_next = True
            tb._healthy_ring.clear()
        self.space.set_bounds(new_min, new_max)
        tb._scene_dirty = True
        return moved
