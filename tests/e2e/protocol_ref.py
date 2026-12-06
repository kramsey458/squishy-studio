"""Reference codec for Squishy Studio wire protocol version 1.

Standalone, NumPy-only implementation of every message defined in
``docs/PROTOCOL.md``. Used by the mock server, golden fixture tests, and
cross-validation against the browser client codec and the real server.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

PROTOCOL_VERSION = 1

# Message types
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

# TOPOLOGY flags
TOPO_FLAG_RESYNC = 1 << 0
TOPO_FLAG_CONTINUES = 1 << 1

# SNAPSHOT flags
SNAP_FLAG_U16_POS = 1 << 0
SNAP_FLAG_HITCH = 1 << 1
SNAP_FLAG_ROLLBACK = 1 << 2
SNAP_FLAG_DISCONTINUITY = 1 << 3
SNAP_FLAG_DROPPED_EVENTS = 1 << 4

# Body flags
BODY_FLAG_GRABBED = 1 << 0
BODY_FLAG_TORN = 1 << 1
BODY_FLAG_SUPPORT = 1 << 2
BODY_FLAG_POSE_ACTIVE = 1 << 3

# Prop flags
PROP_FLAG_HELD = 1 << 0
PROP_FLAG_ASLEEP = 1 << 1
PROP_FLAG_NEW = 1 << 2

# Input buttons / modifiers
BTN_ACT = 1 << 0
BTN_CANCEL = 1 << 1
MOD_SHIFT = 1 << 0
MOD_CTRL = 1 << 1
MOD_ALT = 1 << 2

# Close codes
CLOSE_REPLACED = 4001
CLOSE_VERSION = 4002
CLOSE_LIMIT_OR_MALFORMED = 4004

# Limits (§1.1)
MAX_CLIENT_MSG_BYTES = 64 * 1024
MIN_INPUT_BYTES = 72
MAX_COMMAND_JSON_BYTES = 16 * 1024
MAX_CLIENT_MSG_PER_SEC = 240

# Fixed defaults
DEFAULT_RECORDS: dict[str, int] = {
    "body": 16,
    "prop": 32,
    "marker": 28,
    "event": 44,
}
DEFAULT_QUANT: dict[str, list[float]] = {
    "min": [-1.4, -0.2, -1.0],
    "max": [1.4, 1.7, 1.0],
}

# Structs (all little-endian)
_HEADER = struct.Struct("<BBH")
_TOPO_HEAD = struct.Struct("<5I")
_TOPO_DIFF_HEAD = struct.Struct("<6I")
_SNAP_HEAD = struct.Struct("<3I2d5fI6H")
_VATTR_HEAD = struct.Struct("<2I")
_INPUT_STRUCT = struct.Struct("<BBH2I9ff2H4B3I")
_EXT_HEAD = struct.Struct("<HHI")

_BODY_REC = struct.Struct("<BBBBffHH")
_PROP_REC = struct.Struct("<HBB3f4f")
_MARKER_REC = struct.Struct("<HH3f3f")
_EVENT_REC = struct.Struct("<BBHII3f3fff")

assert _HEADER.size == 4
assert _SNAP_HEAD.size == 64  # header(4) + 64 = 68
assert _INPUT_STRUCT.size == 72
assert _BODY_REC.size == 16
assert _PROP_REC.size == 32
assert _MARKER_REC.size == 28
assert _EVENT_REC.size == 44


class ProtocolError(ValueError):
    """Raised when a message violates the protocol v1 wire format."""


class VersionMismatchError(ProtocolError):
    """Raised when the message version byte is not PROTOCOL_VERSION."""

    def __init__(self, version: int) -> None:
        super().__init__(f"Unsupported protocol version: {version}")
        self.version = version


def pad4(n: int) -> int:
    """Round byte offset ``n`` up to the next multiple of 4."""
    return (n + 3) & ~3


def _append_pad4(buf: bytearray) -> None:
    rem = len(buf) & 3
    if rem:
        buf.extend(b"\x00" * (4 - rem))


@dataclass
class ExtensionSection:
    """Trailing extension section (§1.5 rule 2)."""

    ext_id: int
    payload: bytes
    reserved: int = 0


def _pack_extensions(buf: bytearray, extensions: list[ExtensionSection] | None) -> None:
    if not extensions:
        return
    _append_pad4(buf)
    for ext in extensions:
        buf.extend(_EXT_HEAD.pack(ext.ext_id, ext.reserved, len(ext.payload)))
        buf.extend(ext.payload)
        _append_pad4(buf)


def _unpack_extensions(view: memoryview, offset: int) -> list[ExtensionSection]:
    offset = pad4(offset)
    exts: list[ExtensionSection] = []
    n = len(view)
    while offset < n:
        if offset + _EXT_HEAD.size > n:
            raise ProtocolError(f"Truncated extension header at offset {offset}")
        ext_id, reserved, byte_len = _EXT_HEAD.unpack_from(view, offset)
        offset += _EXT_HEAD.size
        if offset + byte_len > n:
            raise ProtocolError(
                f"Truncated extension payload (id={ext_id}, len={byte_len}) at {offset}"
            )
        payload = bytes(view[offset : offset + byte_len])
        offset = pad4(offset + byte_len)
        exts.append(ExtensionSection(ext_id=ext_id, payload=payload, reserved=reserved))
    return exts


def pack_header(msg_type: int, flags: int = 0, version: int = PROTOCOL_VERSION) -> bytes:
    return _HEADER.pack(version, msg_type, flags)


def unpack_header(data: bytes | bytearray | memoryview) -> tuple[int, int, int]:
    if len(data) < 4:
        raise ProtocolError(f"Message shorter than 4-byte header: {len(data)} bytes")
    version, msg_type, flags = _HEADER.unpack_from(data, 0)
    if version != PROTOCOL_VERSION:
        raise VersionMismatchError(version)
    return version, msg_type, flags


# ---------------------------------------------------------------------------
# Quantisation helpers (§2.1)
# ---------------------------------------------------------------------------

def quantize_positions(
    pos: np.ndarray,
    qmin: np.ndarray | list[float] | tuple[float, ...],
    qmax: np.ndarray | list[float] | tuple[float, ...],
) -> np.ndarray:
    """Quantise (N, 3) float32 metres into (N, 3) uint16 per §2.1."""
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
    out = lo + (arr / 65535.0) * (hi - lo)
    return out.astype("<f4")


# ---------------------------------------------------------------------------
# JSON messages (HELLO, SCENE, STATUS, STATS, REPLY, METRICS)
# ---------------------------------------------------------------------------

def pack_json(msg_type: int, payload: dict[str, Any], flags: int = 0) -> bytes:
    if msg_type not in JSON_MSG_TYPES:
        raise ProtocolError(f"Message type 0x{msg_type:02x} is not a JSON message")
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return pack_header(msg_type, flags) + raw


def unpack_json(data: bytes | bytearray | memoryview) -> tuple[int, int, dict[str, Any]]:
    _, msg_type, flags = unpack_header(data)
    if msg_type not in JSON_MSG_TYPES:
        raise ProtocolError(f"Expected JSON message, got type 0x{msg_type:02x}")
    text = bytes(memoryview(data)[4:]).decode("utf-8")
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ProtocolError("JSON payload must be an object")
    return msg_type, flags, obj


# ---------------------------------------------------------------------------
# TOPOLOGY (0x02)
# ---------------------------------------------------------------------------

@dataclass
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

    buf = bytearray()
    buf.extend(pack_header(MSG_TOPOLOGY, msg.flags))
    buf.extend(_TOPO_HEAD.pack(msg.topo_epoch, n_verts, n_tris, msg.n_bodies, 0))
    buf.extend(tri.tobytes())
    buf.extend(rest_pos.tobytes())
    buf.extend(weld.tobytes())
    buf.extend(piece.tobytes())
    _append_pad4(buf)
    buf.extend(body.tobytes())
    _append_pad4(buf)
    buf.extend(part.tobytes())
    _append_pad4(buf)
    buf.extend(tri_mat.tobytes())
    _append_pad4(buf)
    _pack_extensions(buf, msg.extensions)
    return bytes(buf)


def unpack_topology(data: bytes | bytearray | memoryview) -> TopologyMsg:
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_TOPOLOGY:
        raise ProtocolError(f"Expected TOPOLOGY (0x02), got 0x{msg_type:02x}")
    if len(view) < 24:
        raise ProtocolError("Truncated TOPOLOGY header")
    topo_epoch, n_verts, n_tris, n_bodies, _reserved = _TOPO_HEAD.unpack_from(view, 4)
    off = 24

    def take_arr(count: int, dtype: str, shape: tuple[int, ...]) -> np.ndarray:
        nonlocal off
        nbytes = count * np.dtype(dtype).itemsize
        if off + nbytes > len(view):
            raise ProtocolError(f"Truncated TOPOLOGY array at offset {off}")
        arr = np.frombuffer(view, dtype=dtype, count=count, offset=off).reshape(shape).copy()
        off = pad4(off + nbytes)
        return arr

    tri = take_arr(3 * n_tris, "<u4", (n_tris, 3))
    rest_pos = take_arr(3 * n_verts, "<f4", (n_verts, 3))
    weld = take_arr(n_verts, "<u4", (n_verts,))
    piece = take_arr(n_verts, "<u2", (n_verts,))
    body = take_arr(n_verts, "u1", (n_verts,))
    part = take_arr(n_verts, "u1", (n_verts,))
    tri_mat = take_arr(n_tris, "u1", (n_tris,))
    exts = _unpack_extensions(view, off)
    return TopologyMsg(
        topo_epoch=topo_epoch,
        n_bodies=n_bodies,
        tri=tri,
        rest_pos=rest_pos,
        weld=weld,
        piece=piece,
        body=body,
        part=part,
        tri_material=tri_mat,
        flags=flags,
        extensions=exts,
    )


# ---------------------------------------------------------------------------
# TOPO_DIFF (0x04)
# ---------------------------------------------------------------------------

@dataclass
class TopoDiffMsg:
    from_epoch: int
    to_epoch: int
    tear_id: int
    rest_pos: np.ndarray  # (n_new_verts, 3) float32
    weld: np.ndarray  # (n_new_verts,) uint32
    parent: np.ndarray  # (n_new_verts,) uint32
    tri_set: np.ndarray  # (n_tri_set, 5) uint32: (tri_index, a, b, c, material)
    vert_set: np.ndarray  # (n_vert_set, 4) uint32: (vertex, weld, piece, body_part)
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


def pack_topo_diff(msg: TopoDiffMsg) -> bytes:
    rest_pos = np.ascontiguousarray(msg.rest_pos, dtype="<f4").reshape(-1, 3)
    n_new = int(rest_pos.shape[0])
    weld = np.ascontiguousarray(msg.weld, dtype="<u4").reshape(n_new)
    parent = np.ascontiguousarray(msg.parent, dtype="<u4").reshape(n_new)
    tri_set = np.ascontiguousarray(msg.tri_set, dtype="<u4").reshape(-1, 5)
    vert_set = np.ascontiguousarray(msg.vert_set, dtype="<u4").reshape(-1, 4)
    n_tri_set = int(tri_set.shape[0])
    n_vert_set = int(vert_set.shape[0])

    buf = bytearray()
    buf.extend(pack_header(MSG_TOPO_DIFF, msg.flags))
    buf.extend(
        _TOPO_DIFF_HEAD.pack(
            msg.from_epoch, msg.to_epoch, n_new, n_tri_set, n_vert_set, msg.tear_id
        )
    )
    buf.extend(rest_pos.tobytes())
    buf.extend(weld.tobytes())
    buf.extend(parent.tobytes())
    buf.extend(tri_set.tobytes())
    buf.extend(vert_set.tobytes())
    _pack_extensions(buf, msg.extensions)
    return bytes(buf)


def unpack_topo_diff(data: bytes | bytearray | memoryview) -> TopoDiffMsg:
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_TOPO_DIFF:
        raise ProtocolError(f"Expected TOPO_DIFF (0x04), got 0x{msg_type:02x}")
    if len(view) < 28:
        raise ProtocolError("Truncated TOPO_DIFF header")
    from_epoch, to_epoch, n_new, n_tri_set, n_vert_set, tear_id = (
        _TOPO_DIFF_HEAD.unpack_from(view, 4)
    )
    off = 28

    def take_arr(count: int, dtype: str, shape: tuple[int, ...]) -> np.ndarray:
        nonlocal off
        nbytes = count * np.dtype(dtype).itemsize
        if off + nbytes > len(view):
            raise ProtocolError(f"Truncated TOPO_DIFF array at offset {off}")
        arr = np.frombuffer(view, dtype=dtype, count=count, offset=off).reshape(shape).copy()
        off = pad4(off + nbytes)
        return arr

    rest_pos = take_arr(3 * n_new, "<f4", (n_new, 3))
    weld = take_arr(n_new, "<u4", (n_new,))
    parent = take_arr(n_new, "<u4", (n_new,))
    tri_set = take_arr(5 * n_tri_set, "<u4", (n_tri_set, 5))
    vert_set = take_arr(4 * n_vert_set, "<u4", (n_vert_set, 4))
    exts = _unpack_extensions(view, off)
    return TopoDiffMsg(
        from_epoch=from_epoch,
        to_epoch=to_epoch,
        tear_id=tear_id,
        rest_pos=rest_pos,
        weld=weld,
        parent=parent,
        tri_set=tri_set,
        vert_set=vert_set,
        flags=flags,
        extensions=exts,
    )


# ---------------------------------------------------------------------------
# SNAPSHOT (0x03)
# ---------------------------------------------------------------------------

@dataclass
class BodyRecord:
    body: int
    state: int
    preset: int
    flags: int
    tear_progress: float
    core_speed: float
    n_pieces: int
    core_piece: int


@dataclass
class PropRecord:
    prop: int
    kind: int
    flags: int
    pos: tuple[float, float, float]
    quat: tuple[float, float, float, float]  # x, y, z, w


@dataclass
class MarkerRecord:
    slot: int
    kind: int
    point: tuple[float, float, float]
    target: tuple[float, float, float]


@dataclass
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


@dataclass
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
    pos: np.ndarray  # (n_verts, 3) float32 metres (or uint16 if raw)
    anchors: np.ndarray  # (n_anchors, 3) float32
    props: list[PropRecord] = field(default_factory=list)
    markers: list[MarkerRecord] = field(default_factory=list)
    events: list[EventRecord] = field(default_factory=list)
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


def pack_snapshot(
    msg: SnapshotMsg,
    *,
    quant: dict[str, list[float]] | None = None,
    records: dict[str, int] | None = None,
) -> bytes:
    rec = {**DEFAULT_RECORDS, **(records or {})}
    body_stride = rec["body"]
    prop_stride = rec["prop"]
    marker_stride = rec["marker"]
    event_stride = rec["event"]
    if (
        body_stride < _BODY_REC.size
        or prop_stride < _PROP_REC.size
        or marker_stride < _MARKER_REC.size
        or event_stride < _EVENT_REC.size
    ):
        raise ProtocolError("Record stride smaller than v1 record size")

    use_u16 = bool(msg.flags & SNAP_FLAG_U16_POS)
    pos_arr = np.asarray(msg.pos).reshape(-1, 3)
    n_verts = int(pos_arr.shape[0])
    anc_arr = np.ascontiguousarray(msg.anchors, dtype="<f4").reshape(-1, 3)
    n_anchors = int(anc_arr.shape[0])

    buf = bytearray()
    buf.extend(pack_header(MSG_SNAPSHOT, msg.flags))
    buf.extend(
        _SNAP_HEAD.pack(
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
            len(msg.bodies),
            n_anchors,
            len(msg.props),
            len(msg.markers),
            len(msg.events),
            msg.substeps,
        )
    )
    assert len(buf) == 68

    # Bodies
    b_pad = b"\x00" * (body_stride - _BODY_REC.size)
    for b in msg.bodies:
        buf.extend(
            _BODY_REC.pack(
                b.body,
                b.state,
                b.preset,
                b.flags,
                float(b.tear_progress),
                float(b.core_speed),
                b.n_pieces,
                b.core_piece,
            )
        )
        if b_pad:
            buf.extend(b_pad)
    _append_pad4(buf)

    # Positions
    if use_u16:
        if pos_arr.dtype == np.uint16:
            qpos = np.ascontiguousarray(pos_arr, dtype="<u2")
        else:
            q = quant or DEFAULT_QUANT
            qpos = quantize_positions(pos_arr, q["min"], q["max"])
        buf.extend(qpos.tobytes())
        _append_pad4(buf)
    else:
        buf.extend(np.ascontiguousarray(pos_arr, dtype="<f4").tobytes())

    # Anchors
    buf.extend(anc_arr.tobytes())

    # Props
    p_pad = b"\x00" * (prop_stride - _PROP_REC.size)
    for p in msg.props:
        buf.extend(
            _PROP_REC.pack(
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
        )
        if p_pad:
            buf.extend(p_pad)
    _append_pad4(buf)

    # Markers
    m_pad = b"\x00" * (marker_stride - _MARKER_REC.size)
    for m in msg.markers:
        buf.extend(
            _MARKER_REC.pack(
                m.slot,
                m.kind,
                float(m.point[0]),
                float(m.point[1]),
                float(m.point[2]),
                float(m.target[0]),
                float(m.target[1]),
                float(m.target[2]),
            )
        )
        if m_pad:
            buf.extend(m_pad)
    _append_pad4(buf)

    # Events
    e_pad = b"\x00" * (event_stride - _EVENT_REC.size)
    for ev in msg.events:
        buf.extend(
            _EVENT_REC.pack(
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
        )
        if e_pad:
            buf.extend(e_pad)
    _append_pad4(buf)

    _pack_extensions(buf, msg.extensions)
    return bytes(buf)


def unpack_snapshot(
    data: bytes | bytearray | memoryview,
    *,
    quant: dict[str, list[float]] | None = None,
    records: dict[str, int] | None = None,
) -> SnapshotMsg:
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_SNAPSHOT:
        raise ProtocolError(f"Expected SNAPSHOT (0x03), got 0x{msg_type:02x}")
    if len(view) < 68:
        raise ProtocolError("Truncated SNAPSHOT header")

    rec = {**DEFAULT_RECORDS, **(records or {})}
    body_stride = rec["body"]
    prop_stride = rec["prop"]
    marker_stride = rec["marker"]
    event_stride = rec["event"]

    (
        frame,
        topo_epoch,
        last_input_seq,
        sim_time,
        server_time,
        time_scale,
        frame_ms,
        gx,
        gy,
        gz,
        n_verts,
        n_bodies,
        n_anchors,
        n_props,
        n_markers,
        n_events,
        substeps,
    ) = _SNAP_HEAD.unpack_from(view, 4)

    off = 68

    # Bodies
    if off + n_bodies * body_stride > len(view):
        raise ProtocolError("Truncated SNAPSHOT bodies")
    bodies: list[BodyRecord] = []
    for _ in range(n_bodies):
        b_id, state, preset, bflags, tp, cs, npcs, cpc = _BODY_REC.unpack_from(view, off)
        bodies.append(BodyRecord(b_id, state, preset, bflags, tp, cs, npcs, cpc))
        off += body_stride
    off = pad4(off)

    # Positions
    use_u16 = bool(flags & SNAP_FLAG_U16_POS)
    if use_u16:
        nbytes = 3 * n_verts * 2
        if off + nbytes > len(view):
            raise ProtocolError("Truncated SNAPSHOT u16 pos")
        qpos = np.frombuffer(view, dtype="<u2", count=3 * n_verts, offset=off).reshape(n_verts, 3)
        q = quant or DEFAULT_QUANT
        pos = dequantize_positions(qpos, q["min"], q["max"])
        off = pad4(off + nbytes)
    else:
        nbytes = 3 * n_verts * 4
        if off + nbytes > len(view):
            raise ProtocolError("Truncated SNAPSHOT f32 pos")
        pos = (
            np.frombuffer(view, dtype="<f4", count=3 * n_verts, offset=off)
            .reshape(n_verts, 3)
            .copy()
        )
        off += nbytes

    # Anchors
    anc_bytes = 3 * n_anchors * 4
    if off + anc_bytes > len(view):
        raise ProtocolError("Truncated SNAPSHOT anchors")
    anchors = (
        np.frombuffer(view, dtype="<f4", count=3 * n_anchors, offset=off)
        .reshape(n_anchors, 3)
        .copy()
    )
    off += anc_bytes

    # Props
    if off + n_props * prop_stride > len(view):
        raise ProtocolError("Truncated SNAPSHOT props")
    props: list[PropRecord] = []
    for _ in range(n_props):
        pid, kind, pflags, px, py, pz, qx, qy, qz, qw = _PROP_REC.unpack_from(view, off)
        props.append(PropRecord(pid, kind, pflags, (px, py, pz), (qx, qy, qz, qw)))
        off += prop_stride
    off = pad4(off)

    # Markers
    if off + n_markers * marker_stride > len(view):
        raise ProtocolError("Truncated SNAPSHOT markers")
    markers: list[MarkerRecord] = []
    for _ in range(n_markers):
        slot, kind, bx, by, bz, tx, ty, tz = _MARKER_REC.unpack_from(view, off)
        markers.append(MarkerRecord(slot, kind, (bx, by, bz), (tx, ty, tz)))
        off += marker_stride
    off = pad4(off)

    # Events
    if off + n_events * event_stride > len(view):
        raise ProtocolError("Truncated SNAPSHOT events")
    events: list[EventRecord] = []
    for _ in range(n_events):
        et, eb, eres, ea, eb_p, ex, ey, ez, vx, vy, vz, mag, param = _EVENT_REC.unpack_from(
            view, off
        )
        events.append(
            EventRecord(et, eb, ea, eb_p, (ex, ey, ez), (vx, vy, vz), mag, param, eres)
        )
        off += event_stride
    off = pad4(off)

    exts = _unpack_extensions(view, off)
    return SnapshotMsg(
        frame=frame,
        topo_epoch=topo_epoch,
        last_input_seq=last_input_seq,
        sim_time=sim_time,
        server_time=server_time,
        time_scale=time_scale,
        frame_ms=frame_ms,
        gravity=(gx, gy, gz),
        substeps=substeps,
        bodies=bodies,
        pos=pos,
        anchors=anchors,
        props=props,
        markers=markers,
        events=events,
        flags=flags,
        extensions=exts,
    )


# ---------------------------------------------------------------------------
# VERTEX_ATTR (0x05)
# ---------------------------------------------------------------------------

@dataclass
class VertexAttrMsg:
    topo_epoch: int
    attrs: np.ndarray  # (n_verts, 4) uint8: [frost, soften, glue, damage]
    flags: int = 0
    extensions: list[ExtensionSection] = field(default_factory=list)


def pack_vertex_attr(msg: VertexAttrMsg) -> bytes:
    attrs = np.ascontiguousarray(msg.attrs, dtype=np.uint8).reshape(-1, 4)
    n_verts = int(attrs.shape[0])
    buf = bytearray()
    buf.extend(pack_header(MSG_VERTEX_ATTR, msg.flags))
    buf.extend(_VATTR_HEAD.pack(msg.topo_epoch, n_verts))
    buf.extend(attrs.tobytes())
    _pack_extensions(buf, msg.extensions)
    return bytes(buf)


def unpack_vertex_attr(data: bytes | bytearray | memoryview) -> VertexAttrMsg:
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_VERTEX_ATTR:
        raise ProtocolError(f"Expected VERTEX_ATTR (0x05), got 0x{msg_type:02x}")
    if len(view) < 12:
        raise ProtocolError("Truncated VERTEX_ATTR header")
    topo_epoch, n_verts = _VATTR_HEAD.unpack_from(view, 4)
    nbytes = 4 * n_verts
    if 12 + nbytes > len(view):
        raise ProtocolError("Truncated VERTEX_ATTR array")
    attrs = np.frombuffer(view, dtype="u1", count=nbytes, offset=12).reshape(n_verts, 4).copy()
    exts = _unpack_extensions(view, 12 + nbytes)
    return VertexAttrMsg(topo_epoch=topo_epoch, attrs=attrs, flags=flags, extensions=exts)


# ---------------------------------------------------------------------------
# INPUT (0x81, 72 bytes)
# ---------------------------------------------------------------------------

@dataclass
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


def pack_input(msg: InputMsg) -> bytes:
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


def unpack_input(data: bytes | bytearray | memoryview) -> InputMsg:
    if len(data) < MIN_INPUT_BYTES:
        raise ProtocolError(f"INPUT shorter than 72 bytes: {len(data)}")
    version, msg_type, flags = unpack_header(data)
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


# ---------------------------------------------------------------------------
# COMMAND (0x82)
# ---------------------------------------------------------------------------

@dataclass
class CommandMsg:
    seq: int
    payload: dict[str, Any]
    flags: int = 0


def pack_command(msg: CommandMsg) -> bytes:
    raw = json.dumps(msg.payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_COMMAND_JSON_BYTES:
        raise ProtocolError(f"COMMAND JSON exceeds {MAX_COMMAND_JSON_BYTES} bytes")
    return pack_header(MSG_COMMAND, msg.flags) + struct.pack("<I", msg.seq) + raw


def unpack_command(data: bytes | bytearray | memoryview) -> CommandMsg:
    view = memoryview(data)
    _, msg_type, flags = unpack_header(view)
    if msg_type != MSG_COMMAND:
        raise ProtocolError(f"Expected COMMAND (0x82), got 0x{msg_type:02x}")
    if len(view) < 8:
        raise ProtocolError("Truncated COMMAND header")
    (seq,) = struct.unpack_from("<I", view, 4)
    raw = bytes(view[8:])
    if len(raw) > MAX_COMMAND_JSON_BYTES:
        raise ProtocolError(f"COMMAND JSON exceeds {MAX_COMMAND_JSON_BYTES} bytes")
    obj = json.loads(raw.decode("utf-8"))
    if not isinstance(obj, dict) or not isinstance(obj.get("cmd"), str):
        raise ProtocolError("COMMAND payload must be a JSON object with string 'cmd'")
    return CommandMsg(seq=seq, payload=obj, flags=flags)


def unpack_any(
    data: bytes | bytearray | memoryview,
    *,
    quant: dict[str, list[float]] | None = None,
    records: dict[str, int] | None = None,
) -> tuple[int, Any]:
    """Dispatch and unpack any protocol v1 message."""
    _, msg_type, _ = unpack_header(data)
    if msg_type in JSON_MSG_TYPES:
        return msg_type, unpack_json(data)[2]
    if msg_type == MSG_TOPOLOGY:
        return msg_type, unpack_topology(data)
    if msg_type == MSG_SNAPSHOT:
        return msg_type, unpack_snapshot(data, quant=quant, records=records)
    if msg_type == MSG_TOPO_DIFF:
        return msg_type, unpack_topo_diff(data)
    if msg_type == MSG_VERTEX_ATTR:
        return msg_type, unpack_vertex_attr(data)
    if msg_type == MSG_INPUT:
        return msg_type, unpack_input(data)
    if msg_type == MSG_COMMAND:
        return msg_type, unpack_command(data)
    raise ProtocolError(f"Unknown message type 0x{msg_type:02x}")
