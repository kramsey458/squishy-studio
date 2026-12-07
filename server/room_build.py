"""The room builder of the play room (docs/PROTOCOL.md section 11).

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

The room is a box. Its depth (z) and its centre (x = z = 0) do not change.
Its width and height can grow from the room of the session start (HELLO.room)
to the limits below. The view window of the client stays the start room: the
client scrolls the window along the hall.

This module owns no money, no rank and no goal. The play room pays nothing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from .backend import CommandOutcome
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

# The one safety limit on the count of pieces (for the frame rate).
MAX_PIECES = 120

# Party code of a piece in impact events: a room plane id of 256 + piece id
# (docs/PROTOCOL.md section 11.4). A client that does not know it hears a wall.
PIECE_PLANE_BASE = 256

KINDS: dict[str, dict[str, float]] = {
    # r: half thickness of the contact shape (m). lo, hi: length range. d: default length.
    "plank": {"r": 0.025, "lo": 0.12, "hi": 4.0, "d": 0.6},
    "peg": {"r": 0.035, "lo": 0.0, "hi": 0.0, "d": 0.0},
    "spikes": {"r": 0.045, "lo": 0.12, "hi": 3.0, "d": 0.5},
    "pad": {"r": 0.035, "lo": 0.15, "hi": 2.0, "d": 0.4},
    "fan": {"r": 0.07, "lo": 0.24, "hi": 0.24, "d": 0.24},
}
KIND_IDS = {name: i for i, name in enumerate(KINDS)}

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
PAD_SPEED_MAX = 15.0  # the kick stops adding over this speed (the stand-in speed cap)
FAN_RANGE = 2.6  # m along the face
FAN_ACCEL = 30.0  # m/s^2 on Boop at the mouth
FAN_FORCE_PROP = 24.0  # N on a prop at the mouth
FAN_CENTRE_K = 22.0  # 1/s^2: a jet pulls a body to its axis (a ball in a hair dryer)
FAN_LAT_DAMP = 3.0  # 1/s: lateral damping inside the jet

GRID_CELL = 1.0  # m, the x buckets of the broad phase
FAST_STEP_M = 0.02  # m per substep: a point that moves more gets a swept test against the pieces
BODY_REACH = 0.45  # m: no vertex of a body is farther than this from its centre in normal play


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
    return hit, a0 + tt * da, b0 + tt * db, na, nb


def _finite(*vals: Any) -> bool:
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            return False
    return True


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
    on: bool = True

    def derive(self) -> None:
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        self.ux, self.uy = c, s
        self.nx, self.ny = -s, c
        self.hl = 0.5 * self.length
        self.r = KINDS[self.kind]["r"]
        ex = abs(c) * self.hl + self.r
        ey = abs(s) * self.hl + self.r
        self.x0, self.x1 = self.x - ex, self.x + ex
        self.y0, self.y1 = self.y - ey, self.y + ey
        if self.kind == "fan":
            # The air column counts in the broad phase of the fan.
            ax = self.x + self.nx * (self.r + FAN_RANGE)
            ay = self.y + self.ny * (self.r + FAN_RANGE)
            w = 0.6
            self.x0 = min(self.x0, ax - w)
            self.x1 = max(self.x1, ax + w)
            self.y0 = min(self.y0, ay - w)
            self.y1 = max(self.y1, ay + w)

    def solid_box(self) -> tuple[float, float, float, float]:
        """The box of the solid part (no air)."""
        ex = abs(self.ux) * self.hl + self.r
        ey = abs(self.uy) * self.hl + self.r
        return self.x - ex, self.y - ey, self.x + ex, self.y + ey

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.pid,
            "kind": self.kind,
            "pos": [round(self.x, 4), round(self.y, 4)],
            "angle": round(self.angle, 5),
            "length": round(self.length, 4),
            "on": bool(self.on),
        }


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


class RoomBuild:
    """Room size and placed pieces of one ``ToyBackend``."""

    def __init__(self, room_min: np.ndarray, room_max: np.ndarray) -> None:
        self.start_min = np.asarray(room_min, dtype=np.float32).copy()
        self.start_max = np.asarray(room_max, dtype=np.float32).copy()
        sw = float(self.start_max[0] - self.start_min[0])
        sh = float(self.start_max[1] - self.start_min[1])
        self.start_w = sw
        self.start_h = sh
        self.max_w = round(max(sw, min(ROOM_WIDTH_MAX_M, sw * ROOM_WIDTH_FACTOR_MAX)), 4)
        self.max_h = round(max(sh, min(ROOM_HEIGHT_MAX_M, sh * ROOM_HEIGHT_FACTOR_MAX)), 4)
        self.pieces: dict[int, Piece] = {}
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
        self.time = 0.0

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def on_world_reset(self, tb: ToyBackend, *, keep: bool) -> None:
        """A reset keeps the room and the pieces. A seed reset (tests) restores the start room."""
        self._catches.clear()
        self._cooldown.clear()
        self._prop_catch.clear()
        self._pad_cool.clear()
        self._marks.clear()
        if not keep:
            self.pieces.clear()
            self._next_id = 1
            tb._room_min = self.start_min.copy()
            tb._room_max = self.start_max.copy()
            self._reindex(tb)

    def room_json(self, tb: ToyBackend) -> dict[str, Any]:
        return {
            "min": [round(float(v), 4) for v in tb._room_min],
            "max": [round(float(v), 4) for v in tb._room_max],
            "max_width": self.max_w,
            "max_height": self.max_h,
            "max_pieces": MAX_PIECES,
        }

    def pieces_json(self) -> list[dict[str, Any]]:
        return [self.pieces[k].to_json() for k in sorted(self.pieces)]

    def _reindex(self, tb: ToyBackend) -> None:
        lo = tb._room_min
        hi = tb._room_max
        self._active = []
        self._grid = {}
        self._air_cache.clear()
        for k in sorted(self.pieces):
            pc = self.pieces[k]
            pc.on = bool(lo[0] <= pc.x <= hi[0] and lo[1] <= pc.y <= hi[1])
            if not pc.on:
                continue
            self._active.append(pc)
            for cell in range(int(math.floor(pc.x0 / GRID_CELL)), int(math.floor(pc.x1 / GRID_CELL)) + 1):
                self._grid.setdefault(cell, []).append(pc)
        live = set(self.pieces)
        self._catches = [c for c in self._catches if c.pid in live and self.pieces[c.pid].on]

    def _query(self, x0: float, y0: float, x1: float, y1: float) -> list[Piece]:
        if not self._active:
            return []
        out: list[Piece] = []
        seen: set[int] = set()
        c0 = int(math.floor(x0 / GRID_CELL))
        c1 = int(math.floor(x1 / GRID_CELL))
        for cell in range(c0, c1 + 1):
            for pc in self._grid.get(cell, ()):
                if pc.x1 < x0 or pc.x0 > x1 or pc.y1 < y0 or pc.y0 > y1 or pc.pid in seen:
                    continue
                seen.add(pc.pid)
                out.append(pc)
        return out

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def apply(self, tb: ToyBackend, cmd: str, args: dict[str, Any]) -> CommandOutcome:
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
            if len(self.pieces) >= MAX_PIECES:
                return CommandOutcome(ok=False, error="range", result={"reason": "max_pieces"})
            pc = self._piece_from_args(tb, args, pid=None)
            if pc is None:
                return CommandOutcome(ok=False, error="range")
            self.pieces[pc.pid] = pc
            self._reindex(tb)
            ev = self._piece_event(pc, 1)
            return CommandOutcome(ok=True, result={"id": pc.pid}, scene_changed=True, events=[ev])

        if cmd == "move_piece":
            pid = args.get("id")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid not in self.pieces:
                return CommandOutcome(ok=False, error="range")
            old = self.pieces[pid]
            merged = {
                "kind": old.kind,
                "pos": args.get("pos", [old.x, old.y]),
                "angle": args.get("angle", old.angle),
                "length": args.get("length", old.length),
            }
            pc = self._piece_from_args(tb, merged, pid=pid)
            if pc is None:
                return CommandOutcome(ok=False, error="range")
            self.pieces[pid] = pc
            self._release_piece(pid)
            self._reindex(tb)
            return CommandOutcome(ok=True, result={"id": pid}, scene_changed=True)

        if cmd == "remove_piece":
            pid = args.get("id")
            if isinstance(pid, bool) or not isinstance(pid, int) or pid not in self.pieces:
                return CommandOutcome(ok=False, error="range")
            pc = self.pieces.pop(pid)
            self._release_piece(pid)
            self._reindex(tb)
            return CommandOutcome(ok=True, result={"id": pid}, scene_changed=True, events=[self._piece_event(pc, 2)])

        if cmd == "clear_pieces":
            n = len(self.pieces)
            self.pieces.clear()
            self._catches.clear()
            self._prop_catch.clear()
            self._reindex(tb)
            return CommandOutcome(ok=True, result={"removed": n}, scene_changed=True)

        if cmd == "restore_build":
            room = args.get("room")
            moved = False
            if isinstance(room, dict) and _finite(room.get("width"), room.get("height")):
                w = min(self.max_w, max(self.start_w, round(float(room["width"]), 2)))
                h = min(self.max_h, max(self.start_h, round(float(room["height"]), 2)))
                moved = self.set_room(tb, w, h)
            raw = args.get("pieces")
            self.pieces.clear()
            self._catches.clear()
            self._prop_catch.clear()
            placed = 0
            if isinstance(raw, list):
                for item in raw[:MAX_PIECES]:
                    if not isinstance(item, dict):
                        continue
                    # No clamp: a piece outside a smaller room waits, off, until the room grows again.
                    pc = self._piece_from_args(tb, item, pid=None, clamp=False)
                    if pc is not None:
                        self.pieces[pc.pid] = pc
                        placed += 1
            self._reindex(tb)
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
        kind = args.get("kind")
        if kind not in KINDS:
            return None
        pos = args.get("pos")
        if not isinstance(pos, (list, tuple)) or len(pos) != 2 or not _finite(*pos):
            return None
        angle = args.get("angle", 0.0)
        length = args.get("length", KINDS[kind]["d"])
        if not _finite(angle, length):
            return None
        spec = KINDS[kind]
        angle = math.remainder(float(angle), 2.0 * math.pi)
        length = min(spec["hi"], max(spec["lo"], float(length)))
        x = float(pos[0])
        y = float(pos[1])
        lo = tb._room_min
        hi = tb._room_max
        if clamp:
            x = min(float(hi[0]) - 0.02, max(float(lo[0]) + 0.02, x))
            y = min(float(hi[1]) - 0.02, max(float(lo[1]) + 0.02, y))
        if pid is None:
            pid = self._next_id
            self._next_id += 1
        pc = Piece(pid=pid, kind=kind, x=round(x, 4), y=round(y, 4), angle=round(angle, 5), length=round(length, 4))
        pc.derive()
        return pc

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

    def _release_piece(self, pid: int) -> None:
        self._catches = [c for c in self._catches if c.pid != pid]
        self._prop_catch = {k: v for k, v in self._prop_catch.items() if v.pid != pid}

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
        self._reindex(tb)
        tb._scene_dirty = True
        return moved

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
        """
        if not self._active:
            return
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
            # Cheap cull: the body centre must be in the jet, with the body radius as margin.
            dc = (cx - mx) * pc.nx + (cy - my) * pc.ny
            lc = (cx - mx) * pc.ux + (cy - my) * pc.uy
            if dc < -BODY_REACH or dc > FAN_RANGE + BODY_REACH:
                continue
            if abs(lc) > (0.16 + max(0.0, dc) * 0.12) * 2.2 + BODY_REACH:
                continue
            rel = body.pos[:, :2] - np.array([mx, my], dtype=np.float32)
            dl = rel @ np.array([[pc.nx, pc.ux], [pc.ny, pc.uy]], dtype=np.float32)
            d = dl[:, 0]
            lat = dl[:, 1]
            width = np.float32(0.16) + d * np.float32(0.12)
            inside = (d > -0.02) & (d < FAN_RANGE) & (np.abs(lat) < width * np.float32(2.2))
            if not np.any(inside):
                continue
            idx = np.nonzero(inside)[0]
            di = np.clip(d[idx], 0.0, FAN_RANGE)
            li = lat[idx]
            wi = width[idx]
            fall = np.power(np.float32(1.0) - di / np.float32(FAN_RANGE), np.float32(0.7))
            gauss = np.exp(-((li / wi) ** 2))
            a_n = np.float32(FAN_ACCEL * force_scale) * fall * gauss
            # The jet pulls toward its axis (a ball in a hair dryer) and flutters a little.
            flutter = np.float32(1.8 * math.sin(self.time * 11.0 + pc.pid * 1.7)) * fall * gauss
            a_l = -np.float32(FAN_CENTRE_K * force_scale) * li * fall + flutter
            ax = (a_n * np.float32(pc.nx) + a_l * np.float32(pc.ux)).astype(np.float32)
            ay = (a_n * np.float32(pc.ny) + a_l * np.float32(pc.uy)).astype(np.float32)
            damp = (np.float32(FAN_LAT_DAMP * force_scale) * fall).astype(np.float32)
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
        body.support_y = float(tb._room_min[1])
        self._hold_catches(tb, body, asset, grabbed, dt)
        if not self._active:
            return 0, False
        pos = body.pos
        vel = body.vel
        # A fast vertex moves more than a piece is thick in one substep: it gets a swept test.
        step2 = vel[:, 0] * vel[:, 0] + vel[:, 1] * vel[:, 1]
        fast = np.nonzero(step2 > np.float32((FAST_STEP_M / dt) ** 2))[0]
        max_step = float(np.sqrt(step2.max())) * dt if len(fast) else 0.0
        reach = (0.95 if (grabbed or tb._pins) else 0.62) + max_step
        cx = float(com[0])
        cy = float(com[1])
        near = self._query(cx - reach, cy - reach, cx + reach, cy + reach)
        if not near:
            return 0, False
        sweep = min(0.08, v_lim * dt)
        # The box of the body this substep. A piece that does not touch it gets no vertex scan.
        bx0 = float(pos[:, 0].min())
        bx1 = float(pos[:, 0].max())
        by0 = float(pos[:, 1].min())
        by1 = float(pos[:, 1].max())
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
            ox = np.float32(pc.x)
            oy = np.float32(pc.y)
            a = (pos[:, 0] - ox) * np.float32(pc.ux) + (pos[:, 1] - oy) * np.float32(pc.uy)
            b = (pos[:, 0] - ox) * np.float32(pc.nx) + (pos[:, 1] - oy) * np.float32(pc.ny)
            cand = (np.abs(b) < rr) & (np.abs(a) < pc.hl + rr)
            s_idx, s_nla, s_nlb = self._swept_body(pc, pos, vel, fast, a, b, cand, dt)
            if not np.any(cand) and s_idx is None:
                continue
            idx = np.nonzero(cand)[0]
            ai = a[idx]
            bi = b[idx]
            va = vel[idx, 0] * np.float32(pc.ux) + vel[idx, 1] * np.float32(pc.uy)
            vb = vel[idx, 0] * np.float32(pc.nx) + vel[idx, 1] * np.float32(pc.ny)
            b_prev = bi - vb * np.float32(dt)
            side = np.where(b_prev >= 0.0, np.float32(1.0), np.float32(-1.0))
            ca = np.clip(ai, -pc.hl, pc.hl)
            da = ai - ca
            face = np.abs(da) < 1e-7
            # Face region: the side the vertex came from. Cap region: radial.
            dist_cap = np.sqrt(da * da + bi * bi)
            pen = np.where(face, np.float32(pc.r) - side * bi, np.float32(pc.r) - dist_cap)
            hit = pen > 0.0
            if not np.any(hit) and s_idx is None:
                continue
            safe = np.maximum(dist_cap, np.float32(1e-6))
            nla = np.where(face, np.float32(0.0), da / safe)
            nlb = np.where(face, side, bi / safe)
            idx = idx[hit]
            pen = pen[hit]
            nla = nla[hit]
            nlb = nlb[hit]
            nwx = nla * np.float32(pc.ux) + nlb * np.float32(pc.nx)
            nwy = nla * np.float32(pc.uy) + nlb * np.float32(pc.ny)
            pos[idx, 0] += nwx * pen
            pos[idx, 1] += nwy * pen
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
                    new_vn = np.where(rel_v > 0.30, rel_v * np.float32(restit), np.float32(0.0))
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
            tan_keep = PEG_TAN_KEEP if pc.kind == "peg" else (0.25 if pc.kind == "spikes" else tan_keep_plain)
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

        if support and sup_n:
            body.support_y = max(float(tb._room_min[1]), sup_y_sum / sup_n)
        return contacts, support

    @staticmethod
    def _swept_body(
        pc: Piece,
        pos: np.ndarray,
        vel: np.ndarray,
        fast: np.ndarray,
        a: np.ndarray,
        b: np.ndarray,
        cand: np.ndarray,
        dt: float,
    ) -> tuple[np.ndarray | None, np.ndarray, np.ndarray]:
        """Fast vertices that jumped over the piece in this substep: move them back to the entry point."""
        if len(fast) == 0:
            return None, np.empty(0), np.empty(0)
        f = fast[~cand[fast]]  # a vertex that ended inside the piece gets the normal contact
        if len(f) == 0:
            return None, np.empty(0), np.empty(0)
        a1 = a[f].astype(np.float64)
        b1 = b[f].astype(np.float64)
        va = vel[f, 0] * pc.ux + vel[f, 1] * pc.uy
        vb = vel[f, 0] * pc.nx + vel[f, 1] * pc.ny
        hit, ea, eb, nla, nlb = swept_hits(a1 - va * dt, b1 - vb * dt, a1, b1, pc.hl, pc.r)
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
        want = min(PAD_SPEED_MAX, max(PAD_MIN_KICK, PAD_GAIN * max(0.0, -v_n), v_close * PAD_GAIN))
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
            d = (px - mx) * pc.nx + (py - my) * pc.ny
            if d < -0.05 or d > FAN_RANGE:
                continue
            lat = (px - mx) * pc.ux + (py - my) * pc.uy
            width = 0.16 + max(0.0, d) * 0.12
            if abs(lat) > width * 2.2:
                continue
            fall = (1.0 - max(0.0, d) / FAN_RANGE) ** 0.7
            gauss = math.exp(-((lat / width) ** 2))
            a_n = FAN_FORCE_PROP * force_scale * fall * gauss / max(0.2, float(ps.mass))
            v_lat = float(ps.vel[0]) * pc.ux + float(ps.vel[1]) * pc.uy
            a_l = (-FAN_CENTRE_K * lat - FAN_LAT_DAMP * v_lat) * fall * gauss * min(1.0, 1.5 / max(0.2, float(ps.mass)))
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
            if self.time < hold.until and hold.pid in self.pieces:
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
        qx0, qx1 = px, px
        qy0, qy1 = py, py
        if prev is not None:
            qx0, qx1 = min(px, float(prev[0])), max(px, float(prev[0]))
            qy0, qy1 = min(py, float(prev[1])), max(py, float(prev[1]))
        near = self._query(qx0 - rb - 0.1, qy0 - rb - 0.1, qx1 + rb + 0.1, qy1 + rb + 0.1)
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
                vb = float(ps.vel[0]) * pc.nx + float(ps.vel[1]) * pc.ny
                b_prev = b - vb * dt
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
            if pc.kind == "pad":
                out = min(PAD_SPEED_MAX, max(PAD_MIN_KICK, rel_v * PAD_GAIN))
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
