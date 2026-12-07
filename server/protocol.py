"""Single-source-of-truth Protocol v1 codec and validator for Squishy Studio.

Conforms byte-for-byte to ``docs/PROTOCOL.md`` (locked at version 1) and is
verified against ``tests/e2e/protocol_ref.py`` and its golden fixtures.

Design goals:
- Zero global mutable state.
- Typed dataclasses (``slots=True``) for every binary message and record.
- Single-allocation encoders (``bytearray`` + ``struct.pack_into`` + NumPy views)
  so encoding a 3,004-vertex ``SNAPSHOT`` costs far below 1 ms.
- Strict input finiteness, vector length, and range validation (§1.1).
"""
from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# Protocol v1 constants (§1.1 - §2.9)
# ---------------------------------------------------------------------------

PROTOCOL_VERSION = 1

# Message types (§1.3)
MSG_HELLO = 0x01
MSG_TOPOLOGY = 0x02
MSG_SNAPSHOT = 0x03
MSG_TOPO_DIFF = 0x04
MSG_VERTEX_ATTR = 0x05
MSG_SCENE = 0x06
MSG_STATUS = 0x07
MSG_STATS = 0x08
MSG_REPLY = 0x09
MSG_METRICS = 0x0A
MSG_INPUT = 0x81
MSG_COMMAND = 0x82

JSON_MSG_TYPES = frozenset({
    MSG_HELLO,
    MSG_SCENE,
    MSG_STATUS,
    MSG_STATS,
    MSG_REPLY,
    MSG_METRICS,
})

# TOPOLOGY flags (§2.2)
TOPO_FLAG_RESYNC = 1 << 0
TOPO_FLAG_CONTINUES = 1 << 1

# SNAPSHOT flags (§2.4)
SNAP_FLAG_U16_POS = 1 << 0
SNAP_FLAG_HITCH = 1 << 1
SNAP_FLAG_ROLLBACK = 1 << 2
SNAP_FLAG_DISCONTINUITY = 1 << 3
SNAP_FLAG_DROPPED_EVENTS = 1 << 4

# Body flags (§2.4)
BODY_FLAG_GRABBED = 1 << 0
BODY_FLAG_TORN = 1 << 1
BODY_FLAG_SUPPORT = 1 << 2
BODY_FLAG_POSE_ACTIVE = 1 << 3

# Prop flags (§2.4)
PROP_FLAG_HELD = 1 << 0
PROP_FLAG_ASLEEP = 1 << 1
PROP_FLAG_NEW = 1 << 2

# Input buttons & modifiers (§3.1)
BTN_ACT = 1 << 0
BTN_CANCEL = 1 << 1
MOD_SHIFT = 1 << 0
MOD_CTRL = 1 << 1
MOD_ALT = 1 << 2

# Event types (§2.4)
EV_IMPACT = 1
EV_TEAR = 2
EV_STATE = 3
EV_TOOL = 4
EV_HEAL = 5
EV_ROLLBACK = 6
EV_UNLOCK = 7
EV_PROP_SPAWN = 8
EV_PROP_REMOVE = 9
EV_SLIVER = 10
EV_PROP_IMPACT = 11

# Additions for the force economy (additive, version 1; docs/PROTOCOL.md §6)
EV_REWARD = 12
# Addition for the Range (additive, version 1; docs/PROTOCOL.md §10)
EV_RANGE = 13
# Reason bits of a reward event: EventRecord.a, bits 0..15
REWARD_HIT = 1 << 0
REWARD_PUSH = 1 << 1
REWARD_STRETCH = 1 << 2
REWARD_TEAR = 1 << 3
REWARD_NEW_WAY = 1 << 4
REWARD_RECORD = 1 << 5
REWARD_COMBO = 1 << 6
REWARD_AIR = 1 << 7
REWARD_TIRED = 1 << 8
REWARD_IDLE = 1 << 9
# Additions for the progress ramp (additive, version 1; docs/PROTOCOL.md §9)
REWARD_GOAL = 1 << 10  # a goal was done: this reward is its prize
REWARD_STAR = 1 << 11  # a new star in the record book
REWARD_RANK = 1 << 12  # a new rank
REWARD_TIER_SHIFT = 13  # bits 13..15: size of the hit, 0..7 (the pop grows with it)
REWARD_COMBO_SHIFT = 16  # bits 16..23: hits in the combo (0..255)
REWARD_FRESH_SHIFT = 24  # bits 24..31: freshness, 255 = full pay

# Party code prefixes (§2.4)
PARTY_NONE = 0
PARTY_PLANE_TAG = 0x10000000
PARTY_PROP_TAG = 0x20000000
PARTY_SOFT_TAG = 0x30000000

# Marker kinds (§2.4)
MARKER_PIN = 0
MARKER_GRAB = 1
MARKER_ANCHOR = 2
MARKER_FAN = 3
MARKER_VORTEX = 4
MARKER_RAY_HIT = 5
MARKER_CHARGE = 6  # charged throw of a held prop (§8, additive)

# Buddy states (§2.9)
STATE_IDLE = 0
STATE_LOOK = 1
STATE_LEAN = 2
STATE_FLINCH = 3
STATE_DAZED = 4
STATE_GET_UP = 5
STATE_LIMP = 6
STATE_HELD = 7
STATE_AIRBORNE = 8
STATE_FROZEN = 9
STATE_HAPPY = 10

# Rollback causes (§2.4)
ROLLBACK_TANGLE = 1
ROLLBACK_NAN = 2
ROLLBACK_RUNAWAY = 3
ROLLBACK_STRETCH = 4

# Close codes (§1.6)
CLOSE_REPLACED = 4001
CLOSE_VERSION = 4002
CLOSE_LIMIT_OR_MALFORMED = 4004

# Wire limits (§1.1)
MAX_CLIENT_MSG_BYTES = 64 * 1024
MIN_INPUT_BYTES = 72
MAX_COMMAND_JSON_BYTES = 16 * 1024
MAX_CLIENT_MSG_PER_SEC = 240
MAX_VERTEX_ATTR_HZ = 10.0
STATS_HZ = 4.0

# Fixed defaults (§1.1, §1.5, §2.1, §2.9)
DEFAULT_PORT = 47800
DEFAULT_ROOM_MIN: tuple[float, float, float] = (-1.2, 0.0, -0.8)
DEFAULT_ROOM_MAX: tuple[float, float, float] = (1.2, 1.5, 0.8)
DEFAULT_QUANT_MIN: tuple[float, float, float] = (-1.4, -0.2, -1.0)
DEFAULT_QUANT_MAX: tuple[float, float, float] = (1.4, 1.7, 1.0)
DEFAULT_QUANT: dict[str, list[float]] = {
    "min": list(DEFAULT_QUANT_MIN),
    "max": list(DEFAULT_QUANT_MAX),
}

# A session can start with another room shape (the web preview picks one that
# fits the screen). The room stays fixed for the session and HELLO.room sends it.
# Limits: width (x) and height (y) in steps of 0.1 m; depth (z) 1.6 m as the
# default room. The room is centred on x = z = 0 and the floor is at y = 0.
ROOM_WIDTH_RANGE: tuple[float, float] = (1.3, 2.4)
ROOM_HEIGHT_RANGE: tuple[float, float] = (1.5, 2.6)
ROOM_DEPTH: float = 1.6
QUANT_ROOM_MARGIN = 0.2


def room_box(width: float, height: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return ``(room_min, room_max)`` of a room of this width and height (checked against the limits)."""
    w = round(float(width), 4)
    h = round(float(height), 4)
    lo_w, hi_w = ROOM_WIDTH_RANGE
    lo_h, hi_h = ROOM_HEIGHT_RANGE
    if not (math.isfinite(w) and lo_w - 1e-6 <= w <= hi_w + 1e-6):
        raise ValueError(f"room width {width} is outside {lo_w}..{hi_w} m")
    if not (math.isfinite(h) and lo_h - 1e-6 <= h <= hi_h + 1e-6):
        raise ValueError(f"room height {height} is outside {lo_h}..{hi_h} m")
    half_d = round(ROOM_DEPTH / 2.0, 4)
    return (round(-w / 2.0, 4), 0.0, -half_d), (round(w / 2.0, 4), h, half_d)


def check_room(
    room_min: tuple[float, ...] | list[float], room_max: tuple[float, ...] | list[float]
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Check a room box against the limits; return it as two float 3-tuples."""
    lo = tuple(float(v) for v in room_min)
    hi = tuple(float(v) for v in room_max)
    if len(lo) != 3 or len(hi) != 3:
        raise ValueError("room min and max need 3 values each")
    if abs(lo[0] + hi[0]) > 1e-6 or abs(lo[2] + hi[2]) > 1e-6:
        raise ValueError("the room must be centred on x = z = 0")
    if abs(lo[1]) > 1e-9:
        raise ValueError("the room floor must be at y = 0")
    if abs((hi[2] - lo[2]) - ROOM_DEPTH) > 1e-6:
        raise ValueError(f"the room depth must be {ROOM_DEPTH} m")
    rmin, rmax = room_box(hi[0] - lo[0], hi[1] - lo[1])
    return rmin, rmax


def quant_for_room(
    room_min: tuple[float, float, float], room_max: tuple[float, float, float]
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Position quantization box: the room with a 0.2 m margin (the default room gives the default box)."""
    if tuple(room_min) == DEFAULT_ROOM_MIN and tuple(room_max) == DEFAULT_ROOM_MAX:
        return DEFAULT_QUANT_MIN, DEFAULT_QUANT_MAX
    m = QUANT_ROOM_MARGIN
    qmin = tuple(round(float(v) - m, 4) for v in room_min)
    qmax = tuple(round(float(v) + m, 4) for v in room_max)
    return qmin, qmax  # type: ignore[return-value]
DEFAULT_RECORDS: dict[str, int] = {
    "body": 16,
    "prop": 32,
    "marker": 28,
    "event": 44,
}
ANCHOR_ORDER: tuple[str, ...] = (
    "head_centre",
    "eye_l",
    "eye_l_right",
    "eye_l_up",
    "eye_r",
    "eye_r_right",
    "eye_r_up",
    "mouth",
    "mouth_right",
    "mouth_up",
)
ALL_PRESETS: tuple[dict[str, Any], ...] = (
    {"id": 0, "name": "Jelly"},
    {"id": 1, "name": "Gummy"},
    {"id": 2, "name": "Rubber"},
    {"id": 3, "name": "Dough"},
)
ALL_TOOLS: tuple[dict[str, Any], ...] = (
    {"id": 0, "name": "grab", "tier": 1, "kind": "pointer"},
    {"id": 1, "name": "poke", "tier": 1, "kind": "pointer"},
    {"id": 2, "name": "pin", "tier": 1, "kind": "pointer"},
    {"id": 3, "name": "ball", "tier": 1, "kind": "pointer"},
    {"id": 4, "name": "crate", "tier": 1, "kind": "pointer"},
    {"id": 5, "name": "bowling_ball", "tier": 2, "kind": "pointer"},
    {"id": 6, "name": "bat", "tier": 2, "kind": "pointer"},
    {"id": 7, "name": "gravity_flip", "tier": 2, "kind": "command"},
    {"id": 8, "name": "zero_g", "tier": 2, "kind": "command"},
    {"id": 9, "name": "slow_motion", "tier": 2, "kind": "command"},
    {"id": 10, "name": "fan", "tier": 3, "kind": "pointer"},
    {"id": 11, "name": "vortex", "tier": 3, "kind": "pointer"},
    {"id": 12, "name": "freeze_ray", "tier": 3, "kind": "pointer"},
    {"id": 13, "name": "soften_ray", "tier": 3, "kind": "pointer"},
    {"id": 14, "name": "sticky", "tier": 3, "kind": "pointer"},
    {"id": 15, "name": "blade", "tier": 4, "kind": "pointer"},
    {"id": 16, "name": "shockwave", "tier": 4, "kind": "pointer"},
    {"id": 17, "name": "heal", "tier": 4, "kind": "command"},
    {"id": 18, "name": "second_body", "tier": 4, "kind": "command"},
)
TIER1_TOOL_IDS: frozenset[int] = frozenset({0, 1, 2, 3, 4})

# Struct layouts (little-endian, §1.1 - §3.2)
_HEADER = struct.Struct("<BBH")
_TOPO_HEAD = struct.Struct("<5I")
_TOPO_DIFF_HEAD = struct.Struct("<6I")
_SNAP_HEAD = struct.Struct("<3I2d5fI6H")
_VATTR_HEAD = struct.Struct("<2I")
_INPUT_STRUCT = struct.Struct("<BBH2I9ff2H4B3I")
_CMD_SEQ = struct.Struct("<I")
_EXT_HEAD = struct.Struct("<HHI")

_BODY_REC = struct.Struct("<BBBBffHH")
_PROP_REC = struct.Struct("<HBB3f4f")
_MARKER_REC = struct.Struct("<HH3f3f")
_EVENT_REC = struct.Struct("<BBHII3f3fff")

assert _HEADER.size == 4
assert _SNAP_HEAD.size == 64
assert _INPUT_STRUCT.size == 72
assert _BODY_REC.size == 16
assert _PROP_REC.size == 32
assert _MARKER_REC.size == 28
assert _EVENT_REC.size == 44


def soft_party(body: int, piece: int) -> int:
    return PARTY_SOFT_TAG | ((body & 0xFFFF) << 16) | (piece & 0xFFFF)


def prop_party(prop_id: int) -> int:
    return PARTY_PROP_TAG | (prop_id & 0xFFFF)


def plane_party(plane_id: int) -> int:
    return PARTY_PLANE_TAG | (plane_id & 0xFFFF)


class ProtocolError(ValueError):
    """Raised when a wire message violates docs/PROTOCOL.md v1."""


class VersionMismatchError(ProtocolError):
    """Raised when header byte 0 is not PROTOCOL_VERSION (close code 4002)."""

    def __init__(self, version: int) -> None:
        super().__init__(f"Unsupported protocol version: {version}")
        self.version = version


def pad4(n: int) -> int:
    return (n + 3) & ~3


# ---------------------------------------------------------------------------
# Typed message & record dataclasses
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class ExtensionSection:
    ext_id: int
    payload: bytes
    reserved: int = 0


@dataclass(slots=True)
class BodyRecord:
    body: int
    state: int
    preset: int
    flags: int
    tear_progress: float
    core_speed: float
    n_pieces: int
    core_piece: int


@dataclass(slots=True)
class PropRecord:
    prop: int
    kind: int
    flags: int
    pos: tuple[float, float, float]
    quat: tuple[float, float, float, float]  # (x, y, z, w)


@dataclass(slots=True)
class MarkerRecord:
    slot: int
    kind: int
    point: tuple[float, float, float]
    target: tuple[float, float, float]


@dataclass(slots=True)
class EventRecord:
    type: int
    body: int
    a: int
    b: int
    pos: tuple[float, float, float]
    vec: tuple[float, float, float]
    magnitude: float
    param: float
    reserved: int = 0


@dataclass(slots=True)
class TopologyMsg:
    topo_epoch: int
    n_bodies: int
    tri: np.ndarray  # (n_tris, 3) uint32
    rest_pos: np.ndarray  # (n_verts, 3) float32
    weld: np.ndarray  # (n_verts,) uint32
    piece: np.ndarray  # (n_verts,) uint16
    body: np.ndarray  # (n_verts,) uint8
    part: np.ndarray  # (n_verts,) uint8
    tri_material: np.ndarray  # (n_tris,) uint8
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


@dataclass(slots=True)
class TopoDiffMsg:
    from_epoch: int
    to_epoch: int
    tear_id: int
    rest_pos: np.ndarray  # (n_new_verts, 3) float32
    weld: np.ndarray  # (n_new_verts,) uint32
    parent: np.ndarray  # (n_new_verts,) uint32
    tri_set: np.ndarray  # (n_tri_set, 5) uint32
    vert_set: np.ndarray  # (n_vert_set, 4) uint32
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


@dataclass(slots=True)
class SnapshotMsg:
    frame: int
    topo_epoch: int
    last_input_seq: int
    sim_time: float
    server_time: float
    time_scale: float
    frame_ms: float
    gravity: tuple[float, float, float]
    substeps: int
    bodies: list[BodyRecord]
    pos: np.ndarray  # (n_verts, 3) float32 (or uint16 if pre-quantised)
    anchors: np.ndarray  # (n_anchors, 3) float32
    props: list[PropRecord] = field(default_factory=list)
    markers: list[MarkerRecord] = field(default_factory=list)
    events: list[EventRecord] = field(default_factory=list)
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


@dataclass(slots=True)
class VertexAttrMsg:
    topo_epoch: int
    attrs: np.ndarray  # (n_verts, 4) uint8
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


@dataclass(slots=True)
class InputMsg:
    seq: int
    client_ms: int
    ray_origin: tuple[float, float, float]
    ray_dir: tuple[float, float, float]
    cam_forward: tuple[float, float, float]
    depth_offset: float
    buttons: int
    modifiers: int
    tool: int
    view_frame: int
    pick_vertex: int = 0xFFFFFFFF
    pick_epoch: int = 0
    flags: int = 0


@dataclass(slots=True)
class CommandMsg:
    seq: int
    payload: dict[str, Any]
    flags: int = 0


# ---------------------------------------------------------------------------
# Quantisation (§2.1) — bit-identical to protocol_ref.quantize_positions
# ---------------------------------------------------------------------------

def quantize_positions(
    pos: np.ndarray,
    qmin: np.ndarray | list[float] | tuple[float, ...],
    qmax: np.ndarray | list[float] | tuple[float, ...],
) -> np.ndarray:
    """Quantise (N, 3) metres into (N, 3) little-endian uint16 per §2.1."""
    arr = np.asarray(pos, dtype=np.float64).reshape(-1, 3)
    lo = np.asarray(qmin, dtype=np.float64).reshape(1, 3)
    hi = np.asarray(qmax, dtype=np.float64).reshape(1, 3)
    span = hi - lo
    if np.any(span <= 0):
        raise ProtocolError("quant.max must be strictly greater than quant.min")
    scaled = np.rint(((arr - lo) / span) * 65535.0)
    return np.clip(scaled, 0.0, 65535.0).astype("<u2")


def dequantize_positions(
    qpos: np.ndarray,
    qmin: np.ndarray | list[float] | tuple[float, ...],
    qmax: np.ndarray | list[float] | tuple[float, ...],
) -> np.ndarray:
    """Dequantise (N, 3) uint16 into (N, 3) float32 metres per §2.1."""
    arr = np.asarray(qpos, dtype=np.float64).reshape(-1, 3)
    lo = np.asarray(qmin, dtype=np.float64).reshape(1, 3)
    hi = np.asarray(qmax, dtype=np.float64).reshape(1, 3)
    return (lo + (arr / 65535.0) * (hi - lo)).astype("<f4")


# ---------------------------------------------------------------------------
# Header & extension helpers
# ---------------------------------------------------------------------------

def pack_header(msg_type: int, flags: int = 0, version: int = PROTOCOL_VERSION) -> bytes:
    return _HEADER.pack(version, msg_type, flags)


def unpack_header(data: bytes | bytearray | memoryview) -> tuple[int, int, int]:
    if len(data) < 4:
        raise ProtocolError(f"Message shorter than 4-byte header: {len(data)} bytes")
    version, msg_type, flags = _HEADER.unpack_from(data, 0)
    if version != PROTOCOL_VERSION:
        raise VersionMismatchError(version)
    return version, msg_type, flags


def _extensions_size(extensions: list[ExtensionSection] | None) -> int:
    if not extensions:
        return 0
    total = 0
    for ext in extensions:
        total += _EXT_HEAD.size + pad4(len(ext.payload))
    return total


def _write_extensions(
    buf: bytearray, offset: int, extensions: list[ExtensionSection] | None
) -> int:
    if not extensions:
        return offset
    offset = pad4(offset)
    for ext in extensions:
        plen = len(ext.payload)
        _EXT_HEAD.pack_into(buf, offset, ext.ext_id, ext.reserved, plen)
        offset += _EXT_HEAD.size
        buf[offset : offset + plen] = ext.payload
        offset = pad4(offset + plen)
    return offset


def _copy_array_into(buf: bytearray, offset: int, arr: np.ndarray) -> int:
    nbytes = arr.nbytes
    if nbytes:
        buf[offset : offset + nbytes] = memoryview(arr).cast("B")
    return pad4(offset + nbytes)


# ---------------------------------------------------------------------------
# Encoders (single place per message type)
# ---------------------------------------------------------------------------

def pack_json(msg_type: int, payload: dict[str, Any], flags: int = 0) -> bytes:
    if msg_type not in JSON_MSG_TYPES:
        raise ProtocolError(f"Message type 0x{msg_type:02x} is not a JSON message")
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
        "utf-8"
    )
    return _HEADER.pack(PROTOCOL_VERSION, msg_type, flags) + raw


def pack_topology(msg: TopologyMsg) -> bytes:
    tri = np.ascontiguousarray(msg.tri, dtype="<u4").reshape(-1, 3)
    rest_pos = np.ascontiguousarray(msg.rest_pos, dtype="<f4").reshape(-1, 3)
    n_verts = int(rest_pos.shape[0])
    n_tris = int(tri.shape[0])
    weld = np.ascontiguousarray(msg.weld, dtype="<u4").reshape(n_verts)
    piece = np.ascontiguousarray(msg.piece, dtype="<u2").reshape(n_verts)
    body = np.ascontiguousarray(msg.body, dtype=np.uint8).reshape(n_verts)
    part = np.ascontiguousarray(msg.part, dtype=np.uint8).reshape(n_verts)
    tri_mat = np.ascontiguousarray(msg.tri_material, dtype=np.uint8).reshape(n_tris)

    total = 24
    total += tri.nbytes
    total += rest_pos.nbytes
    total += weld.nbytes
    total += pad4(piece.nbytes)
    total += pad4(body.nbytes)
    total += pad4(part.nbytes)
    total += pad4(tri_mat.nbytes)
    total += _extensions_size(msg.extensions)

    buf = bytearray(total)
    _HEADER.pack_into(buf, 0, PROTOCOL_VERSION, MSG_TOPOLOGY, msg.flags)
    _TOPO_HEAD.pack_into(buf, 4, msg.topo_epoch, n_verts, n_tris, msg.n_bodies, 0)
    off = 24
    off = _copy_array_into(buf, off, tri)
    off = _copy_array_into(buf, off, rest_pos)
    off = _copy_array_into(buf, off, weld)
    off = _copy_array_into(buf, off, piece)
    off = _copy_array_into(buf, off, body)
    off = _copy_array_into(buf, off, part)
    off = _copy_array_into(buf, off, tri_mat)
    _write_extensions(buf, off, msg.extensions)
    return bytes(buf)


def pack_topo_diff(msg: TopoDiffMsg) -> bytes:
    rest_pos = np.ascontiguousarray(msg.rest_pos, dtype="<f4").reshape(-1, 3)
    n_new = int(rest_pos.shape[0])
    weld = np.ascontiguousarray(msg.weld, dtype="<u4").reshape(n_new)
    parent = np.ascontiguousarray(msg.parent, dtype="<u4").reshape(n_new)
    tri_set = np.ascontiguousarray(msg.tri_set, dtype="<u4").reshape(-1, 5)
    vert_set = np.ascontiguousarray(msg.vert_set, dtype="<u4").reshape(-1, 4)

    total = (
        28
        + rest_pos.nbytes
        + weld.nbytes
        + parent.nbytes
        + tri_set.nbytes
        + vert_set.nbytes
        + _extensions_size(msg.extensions)
    )
    buf = bytearray(total)
    _HEADER.pack_into(buf, 0, PROTOCOL_VERSION, MSG_TOPO_DIFF, msg.flags)
    _TOPO_DIFF_HEAD.pack_into(
        buf,
        4,
        msg.from_epoch,
        msg.to_epoch,
        n_new,
        int(tri_set.shape[0]),
        int(vert_set.shape[0]),
        msg.tear_id,
    )
    off = 28
    off = _copy_array_into(buf, off, rest_pos)
    off = _copy_array_into(buf, off, weld)
    off = _copy_array_into(buf, off, parent)
    off = _copy_array_into(buf, off, tri_set)
    off = _copy_array_into(buf, off, vert_set)
    _write_extensions(buf, off, msg.extensions)
    return bytes(buf)


def pack_vertex_attr(msg: VertexAttrMsg) -> bytes:
    attrs = np.ascontiguousarray(msg.attrs, dtype=np.uint8).reshape(-1, 4)
    n_verts = int(attrs.shape[0])
    total = 12 + attrs.nbytes + _extensions_size(msg.extensions)
    buf = bytearray(total)
    _HEADER.pack_into(buf, 0, PROTOCOL_VERSION, MSG_VERTEX_ATTR, msg.flags)
    _VATTR_HEAD.pack_into(buf, 4, msg.topo_epoch, n_verts)
    off = _copy_array_into(buf, 12, attrs)
    _write_extensions(buf, off, msg.extensions)
    return bytes(buf)


def pack_snapshot(
    msg: SnapshotMsg,
    *,
    quant: dict[str, list[float]] | None = None,
    records: dict[str, int] | None = None,
) -> bytes:
    """Pack SNAPSHOT (0x03) in a single zero-padded allocation."""
    if records is None:
        body_stride = 16
        prop_stride = 32
        marker_stride = 28
        event_stride = 44
    else:
        body_stride = records.get("body", 16)
        prop_stride = records.get("prop", 32)
        marker_stride = records.get("marker", 28)
        event_stride = records.get("event", 44)
        if (
            body_stride < 16
            or prop_stride < 32
            or marker_stride < 28
            or event_stride < 44
        ):
            raise ProtocolError("Record stride smaller than v1 record size")

    use_u16 = bool(msg.flags & SNAP_FLAG_U16_POS)
    pos_raw = np.asarray(msg.pos).reshape(-1, 3)
    n_verts = int(pos_raw.shape[0])
    if use_u16:
        if pos_raw.dtype == np.uint16:
            pos_arr = np.ascontiguousarray(pos_raw, dtype="<u2")
        else:
            q = quant or DEFAULT_QUANT
            pos_arr = quantize_positions(pos_raw, q["min"], q["max"])
    else:
        pos_arr = np.ascontiguousarray(pos_raw, dtype="<f4")

    anc_arr = np.ascontiguousarray(msg.anchors, dtype="<f4").reshape(-1, 3)
    n_anchors = int(anc_arr.shape[0])
    n_bodies = len(msg.bodies)
    n_props = len(msg.props)
    n_markers = len(msg.markers)
    n_events = len(msg.events)

    off_bodies = 68
    off_pos = pad4(off_bodies + n_bodies * body_stride)
    off_anc = pad4(off_pos + pos_arr.nbytes)
    off_props = off_anc + anc_arr.nbytes
    off_markers = pad4(off_props + n_props * prop_stride)
    off_events = pad4(off_markers + n_markers * marker_stride)
    off_ext = pad4(off_events + n_events * event_stride)
    total = off_ext + _extensions_size(msg.extensions)

    buf = bytearray(total)
    _HEADER.pack_into(buf, 0, PROTOCOL_VERSION, MSG_SNAPSHOT, msg.flags)
    _SNAP_HEAD.pack_into(
        buf,
        4,
        msg.frame,
        msg.topo_epoch,
        msg.last_input_seq,
        float(msg.sim_time),
        float(msg.server_time),
        float(msg.time_scale),
        float(msg.frame_ms),
        float(msg.gravity[0]),
        float(msg.gravity[1]),
        float(msg.gravity[2]),
        n_verts,
        n_bodies,
        n_anchors,
        n_props,
        n_markers,
        n_events,
        msg.substeps,
    )

    off = off_bodies
    for b in msg.bodies:
        _BODY_REC.pack_into(
            buf,
            off,
            b.body,
            b.state,
            b.preset,
            b.flags,
            float(b.tear_progress),
            float(b.core_speed),
            b.n_pieces,
            b.core_piece,
        )
        off += body_stride

    if pos_arr.nbytes:
        buf[off_pos : off_pos + pos_arr.nbytes] = memoryview(pos_arr).cast("B")
    if anc_arr.nbytes:
        buf[off_anc : off_anc + anc_arr.nbytes] = memoryview(anc_arr).cast("B")

    off = off_props
    for p in msg.props:
        _PROP_REC.pack_into(
            buf,
            off,
            p.prop,
            p.kind,
            p.flags,
            float(p.pos[0]),
            float(p.pos[1]),
            float(p.pos[2]),
            float(p.quat[0]),
            float(p.quat[1]),
            float(p.quat[2]),
            float(p.quat[3]),
        )
        off += prop_stride

    off = off_markers
    for m in msg.markers:
        _MARKER_REC.pack_into(
            buf,
            off,
            m.slot,
            m.kind,
            float(m.point[0]),
            float(m.point[1]),
            float(m.point[2]),
            float(m.target[0]),
            float(m.target[1]),
            float(m.target[2]),
        )
        off += marker_stride

    off = off_events
    for ev in msg.events:
        _EVENT_REC.pack_into(
            buf,
            off,
            ev.type,
            ev.body,
            ev.reserved,
            ev.a,
            ev.b,
            float(ev.pos[0]),
            float(ev.pos[1]),
            float(ev.pos[2]),
            float(ev.vec[0]),
            float(ev.vec[1]),
            float(ev.vec[2]),
            float(ev.magnitude),
            float(ev.param),
        )
        off += event_stride

    _write_extensions(buf, off_ext, msg.extensions)
    return bytes(buf)


# ---------------------------------------------------------------------------
# Client-to-server decoders & validators (§1.1, §3.1, §3.2)
# ---------------------------------------------------------------------------

def unpack_input(data: bytes | bytearray | memoryview) -> InputMsg:
    if len(data) > MAX_CLIENT_MSG_BYTES:
        raise ProtocolError(f"Message exceeds {MAX_CLIENT_MSG_BYTES} bytes")
    if len(data) < MIN_INPUT_BYTES:
        raise ProtocolError(f"INPUT shorter than 72 bytes: {len(data)}")
    _, msg_type, flags = unpack_header(data)
    if msg_type != MSG_INPUT:
        raise ProtocolError(f"Expected INPUT (0x81), got 0x{msg_type:02x}")
    (
        _ver,
        _mt,
        _fl,
        seq,
        client_ms,
        ox,
        oy,
        oz,
        dx,
        dy,
        dz,
        fx,
        fy,
        fz,
        depth_offset,
        buttons,
        modifiers,
        tool,
        _r0,
        _r1,
        _r2,
        view_frame,
        pick_vertex,
        pick_epoch,
    ) = _INPUT_STRUCT.unpack_from(data, 0)
    return InputMsg(
        seq=seq,
        client_ms=client_ms,
        ray_origin=(ox, oy, oz),
        ray_dir=(dx, dy, dz),
        cam_forward=(fx, fy, fz),
        depth_offset=depth_offset,
        buttons=buttons,
        modifiers=modifiers,
        tool=tool,
        view_frame=view_frame,
        pick_vertex=pick_vertex,
        pick_epoch=pick_epoch,
        flags=flags,
    )


def unpack_command(data: bytes | bytearray | memoryview) -> CommandMsg:
    if len(data) > MAX_CLIENT_MSG_BYTES:
        raise ProtocolError(f"Message exceeds {MAX_CLIENT_MSG_BYTES} bytes")
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_COMMAND:
        raise ProtocolError(f"Expected COMMAND (0x82), got 0x{msg_type:02x}")
    if len(view) < 8:
        raise ProtocolError("Truncated COMMAND header")
    (seq,) = _CMD_SEQ.unpack_from(view, 4)
    raw = bytes(view[8:])
    if len(raw) > MAX_COMMAND_JSON_BYTES:
        raise ProtocolError(f"COMMAND JSON exceeds {MAX_COMMAND_JSON_BYTES} bytes")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"Invalid COMMAND JSON: {exc}") from exc
    if not isinstance(obj, dict) or not isinstance(obj.get("cmd"), str):
        raise ProtocolError("COMMAND payload must be a JSON object with string 'cmd'")
    return CommandMsg(seq=seq, payload=obj, flags=flags)


def pack_input(msg: InputMsg) -> bytes:
    """Pack INPUT (0x81) — used by command-log replay and tests."""
    return _INPUT_STRUCT.pack(
        PROTOCOL_VERSION,
        MSG_INPUT,
        msg.flags,
        msg.seq,
        msg.client_ms & 0xFFFFFFFF,
        float(msg.ray_origin[0]),
        float(msg.ray_origin[1]),
        float(msg.ray_origin[2]),
        float(msg.ray_dir[0]),
        float(msg.ray_dir[1]),
        float(msg.ray_dir[2]),
        float(msg.cam_forward[0]),
        float(msg.cam_forward[1]),
        float(msg.cam_forward[2]),
        float(msg.depth_offset),
        msg.buttons & 0xFFFF,
        msg.modifiers & 0xFFFF,
        msg.tool & 0xFF,
        0,
        0,
        0,
        msg.view_frame,
        msg.pick_vertex & 0xFFFFFFFF,
        msg.pick_epoch,
    )


def pack_command(msg: CommandMsg) -> bytes:
    """Pack COMMAND (0x82) — used by command-log replay and tests."""
    raw = json.dumps(msg.payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_COMMAND_JSON_BYTES:
        raise ProtocolError(f"COMMAND JSON exceeds {MAX_COMMAND_JSON_BYTES} bytes")
    return _HEADER.pack(PROTOCOL_VERSION, MSG_COMMAND, msg.flags) + _CMD_SEQ.pack(msg.seq) + raw


def normalize_input(inp: InputMsg) -> InputMsg | None:
    """Validate finiteness, renormalise unit vectors, and clamp depth_offset (§1.1).

    Returns ``None`` if any float is non-finite or if ``ray_dir`` or
    ``cam_forward`` has length < 0.5 (the INPUT is dropped and never reaches
    the solver).
    """
    ox, oy, oz = inp.ray_origin
    dx, dy, dz = inp.ray_dir
    fx, fy, fz = inp.cam_forward
    depth = inp.depth_offset
    if not (
        math.isfinite(ox)
        and math.isfinite(oy)
        and math.isfinite(oz)
        and math.isfinite(dx)
        and math.isfinite(dy)
        and math.isfinite(dz)
        and math.isfinite(fx)
        and math.isfinite(fy)
        and math.isfinite(fz)
        and math.isfinite(depth)
    ):
        return None

    d_len = math.sqrt(dx * dx + dy * dy + dz * dz)
    f_len = math.sqrt(fx * fx + fy * fy + fz * fz)
    if d_len < 0.5 or f_len < 0.5:
        return None

    inv_d = 1.0 / d_len
    inv_f = 1.0 / f_len
    clamped_depth = max(-3.0, min(3.0, float(depth)))
    return InputMsg(
        seq=inp.seq,
        client_ms=inp.client_ms,
        ray_origin=(float(ox), float(oy), float(oz)),
        ray_dir=(dx * inv_d, dy * inv_d, dz * inv_d),
        cam_forward=(fx * inv_f, fy * inv_f, fz * inv_f),
        depth_offset=clamped_depth,
        buttons=inp.buttons & (BTN_ACT | BTN_CANCEL),
        modifiers=inp.modifiers & (MOD_SHIFT | MOD_CTRL | MOD_ALT),
        tool=inp.tool & 0xFF,
        view_frame=inp.view_frame,
        pick_vertex=inp.pick_vertex,
        pick_epoch=inp.pick_epoch,
        flags=inp.flags,
    )


def all_floats_finite(value: Any) -> bool:
    """Recursively verify that every numeric float in a JSON command payload is finite."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(all_floats_finite(item) for item in value)
    if isinstance(value, dict):
        return all(all_floats_finite(v) for v in value.values())
    return False
