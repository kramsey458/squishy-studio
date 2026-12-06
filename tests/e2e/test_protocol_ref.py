"""Unit tests for the Python protocol v1 reference codec and golden fixtures."""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

E2E_DIR = Path(__file__).resolve().parent
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

from generate_fixtures import FIXTURES_DIR, build_all_fixtures, write_fixtures
from protocol_ref import (
    DEFAULT_QUANT,
    MSG_COMMAND,
    MSG_HELLO,
    MSG_INPUT,
    MSG_METRICS,
    MSG_REPLY,
    MSG_SCENE,
    MSG_SNAPSHOT,
    MSG_STATS,
    MSG_STATUS,
    MSG_TOPO_DIFF,
    MSG_TOPOLOGY,
    MSG_VERTEX_ATTR,
    SNAP_FLAG_U16_POS,
    BodyRecord,
    CommandMsg,
    EventRecord,
    ExtensionSection,
    InputMsg,
    MarkerRecord,
    PropRecord,
    ProtocolError,
    SnapshotMsg,
    TopoDiffMsg,
    TopologyMsg,
    VersionMismatchError,
    VertexAttrMsg,
    dequantize_positions,
    pack_command,
    pack_header,
    pack_input,
    pack_json,
    pack_snapshot,
    pack_topo_diff,
    pack_topology,
    pack_vertex_attr,
    quantize_positions,
    unpack_any,
    unpack_command,
    unpack_input,
    unpack_json,
    unpack_snapshot,
    unpack_topo_diff,
    unpack_topology,
    unpack_vertex_attr,
)


def test_header_version_mismatch() -> None:
    bad = pack_header(MSG_HELLO, 0, version=2) + b"{}"
    with pytest.raises(VersionMismatchError) as exc:
        unpack_any(bad)
    assert exc.value.version == 2


def test_input_exact_72_bytes_and_offsets() -> None:
    msg = InputMsg(
        seq=5,
        client_ms=999,
        ray_origin=(1.0, 2.0, 3.0),
        ray_dir=(0.0, 0.0, -1.0),
        cam_forward=(0.0, -0.5, -0.8660254),
        depth_offset=0.75,
        buttons=3,
        modifiers=5,
        tool=15,
        view_frame=42,
        pick_vertex=123,
        pick_epoch=9,
    )
    raw = pack_input(msg)
    assert len(raw) == 72
    # Check offsets directly against docs/PROTOCOL.md §3.1
    assert struct.unpack_from("<BBH", raw, 0) == (1, MSG_INPUT, 0)
    assert struct.unpack_from("<II", raw, 4) == (5, 999)
    assert np.allclose(struct.unpack_from("<3f", raw, 12), (1.0, 2.0, 3.0))
    assert np.allclose(struct.unpack_from("<3f", raw, 24), (0.0, 0.0, -1.0))
    assert np.allclose(struct.unpack_from("<3f", raw, 36), (0.0, -0.5, -0.8660254))
    assert pytest.approx(struct.unpack_from("<f", raw, 48)[0]) == 0.75
    assert struct.unpack_from("<HH", raw, 52) == (3, 5)
    assert struct.unpack_from("<BBBB", raw, 56) == (15, 0, 0, 0)
    assert struct.unpack_from("<III", raw, 60) == (42, 123, 9)

    dec = unpack_input(raw)
    assert dec.seq == msg.seq
    assert dec.client_ms == msg.client_ms
    assert np.allclose(dec.ray_origin, msg.ray_origin)
    assert np.allclose(dec.ray_dir, msg.ray_dir)
    assert np.allclose(dec.cam_forward, msg.cam_forward)
    assert dec.depth_offset == pytest.approx(msg.depth_offset)
    assert dec.buttons == msg.buttons
    assert dec.modifiers == msg.modifiers
    assert dec.tool == msg.tool
    assert dec.view_frame == msg.view_frame
    assert dec.pick_vertex == msg.pick_vertex
    assert dec.pick_epoch == msg.pick_epoch


def test_command_roundtrip_and_limits() -> None:
    cmd = CommandMsg(seq=11, payload={"cmd": "set_gravity", "mode": "flip"})
    raw = pack_command(cmd)
    assert raw[:4] == pack_header(MSG_COMMAND, 0)
    assert struct.unpack_from("<I", raw, 4)[0] == 11
    dec = unpack_command(raw)
    assert dec == cmd

    too_big = CommandMsg(seq=12, payload={"cmd": "x", "pad": "a" * 20000})
    with pytest.raises(ProtocolError):
        pack_command(too_big)


def test_quantize_roundtrip_and_clamping() -> None:
    pos = np.array(
        [
            [-1.4, -0.2, -1.0],
            [1.4, 1.7, 1.0],
            [0.0, 0.35, 0.05],
            [-9.0, 9.0, 0.0],  # out of bounds -> clamped
        ],
        dtype=np.float32,
    )
    q = quantize_positions(pos, DEFAULT_QUANT["min"], DEFAULT_QUANT["max"])
    assert q.dtype == np.dtype("<u2")
    assert tuple(q[0]) == (0, 0, 0)
    assert tuple(q[1]) == (65535, 65535, 65535)
    assert tuple(q[3, :2]) == (0, 65535)

    dq = dequantize_positions(q[:3], DEFAULT_QUANT["min"], DEFAULT_QUANT["max"])
    assert np.max(np.abs(dq - pos[:3])) < 5e-5


def test_topology_alignment_and_zero_padding() -> None:
    # n_verts=5, n_tris=3 -> every u16 and u8 array requires non-zero padding to align to 4
    msg = TopologyMsg(
        topo_epoch=3,
        n_bodies=1,
        tri=np.array([[0, 1, 2], [2, 3, 4], [4, 0, 1]], dtype=np.uint32),
        rest_pos=np.arange(15, dtype=np.float32).reshape(5, 3) * 0.01,
        weld=np.array([0, 1, 2, 3, 4], dtype=np.uint32),
        piece=np.array([0, 0, 1, 1, 0xFFFF], dtype=np.uint16),
        body=np.array([0, 0, 0, 0, 0], dtype=np.uint8),
        part=np.array([0, 1, 2, 3, 4], dtype=np.uint8),
        tri_material=np.array([0, 1, 2], dtype=np.uint8),
        extensions=[ExtensionSection(ext_id=9, payload=b"abc")],
    )
    raw = pack_topology(msg)
    assert len(raw) % 4 == 0
    dec = unpack_topology(raw)
    assert dec.topo_epoch == 3
    assert np.array_equal(dec.tri, msg.tri)
    assert np.allclose(dec.rest_pos, msg.rest_pos)
    assert np.array_equal(dec.weld, msg.weld)
    assert np.array_equal(dec.piece, msg.piece)
    assert np.array_equal(dec.body, msg.body)
    assert np.array_equal(dec.part, msg.part)
    assert np.array_equal(dec.tri_material, msg.tri_material)
    assert len(dec.extensions) == 1
    assert dec.extensions[0] == ExtensionSection(ext_id=9, payload=b"abc")


def test_topo_diff_roundtrip() -> None:
    msg = TopoDiffMsg(
        from_epoch=1,
        to_epoch=2,
        tear_id=10,
        rest_pos=np.array([[0.1, 0.2, 0.3]], dtype=np.float32),
        weld=np.array([5], dtype=np.uint32),
        parent=np.array([2], dtype=np.uint32),
        tri_set=np.array([[0, 5, 1, 2, 1]], dtype=np.uint32),
        vert_set=np.array([[5, 5, 1, 0 | (2 << 8)]], dtype=np.uint32),
    )
    raw = pack_topo_diff(msg)
    dec = unpack_topo_diff(raw)
    assert dec.from_epoch == 1
    assert dec.to_epoch == 2
    assert dec.tear_id == 10
    assert np.allclose(dec.rest_pos, msg.rest_pos)
    assert np.array_equal(dec.weld, msg.weld)
    assert np.array_equal(dec.parent, msg.parent)
    assert np.array_equal(dec.tri_set, msg.tri_set)
    assert np.array_equal(dec.vert_set, msg.vert_set)


def test_snapshot_f32_u16_strides_and_extensions() -> None:
    pos = np.array([[0.1, 0.2, 0.3], [-0.2, 0.4, -0.1], [0.05, 0.15, 0.02]], dtype=np.float32)
    anc = np.array([[0.0, 0.33, 0.07]], dtype=np.float32)
    snap = SnapshotMsg(
        frame=10,
        topo_epoch=1,
        last_input_seq=4,
        sim_time=0.1666666667,
        server_time=50.5,
        time_scale=1.0,
        frame_ms=3.1,
        gravity=(0.0, -9.81, 0.0),
        substeps=5,
        bodies=[BodyRecord(0, 0, 1, 0b1100, 0.25, 0.5, 1, 0)],
        pos=pos,
        anchors=anc,
        props=[PropRecord(1, 0, 0, (0.25, 0.125, 0.0), (0.0, 0.0, 0.0, 1.0))],
        markers=[MarkerRecord(0, 1, (0.125, 0.25, 0.5), (0.25, 0.5, 0.75))],
        events=[EventRecord(1, 0, 10, 20, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.5, 1.25)],
        flags=0,
        extensions=[ExtensionSection(ext_id=77, payload=b"12345")],
    )
    # f32
    raw_f32 = pack_snapshot(snap)
    assert struct.unpack_from("<d", raw_f32, 16)[0] == pytest.approx(0.1666666667)
    assert struct.unpack_from("<d", raw_f32, 24)[0] == pytest.approx(50.5)
    dec_f32 = unpack_snapshot(raw_f32)
    assert dec_f32.frame == 10
    assert np.allclose(dec_f32.pos, pos)
    assert np.allclose(dec_f32.anchors, anc)
    assert dec_f32.bodies == snap.bodies
    assert dec_f32.props == snap.props
    assert dec_f32.markers == snap.markers
    assert dec_f32.events == snap.events
    assert dec_f32.extensions == snap.extensions

    # u16 with odd n_verts=3 (18 bytes -> 2 bytes zero pad before anchors!)
    snap_u16 = SnapshotMsg(**{**snap.__dict__, "flags": SNAP_FLAG_U16_POS})
    raw_u16 = pack_snapshot(snap_u16, quant=DEFAULT_QUANT)
    dec_u16 = unpack_snapshot(raw_u16, quant=DEFAULT_QUANT)
    assert np.max(np.abs(dec_u16.pos - pos)) < 5e-5
    assert np.allclose(dec_u16.anchors, anc)

    # Larger record strides (forward compatibility)
    big = {"body": 24, "prop": 40, "marker": 32, "event": 56}
    raw_big = pack_snapshot(snap, records=big)
    dec_big = unpack_snapshot(raw_big, records=big)
    assert dec_big.bodies == snap.bodies
    assert dec_big.props == snap.props
    assert dec_big.markers == snap.markers
    assert dec_big.events == snap.events


def test_vertex_attr_roundtrip() -> None:
    attrs = np.array([[1, 2, 3, 4], [250, 200, 150, 100]], dtype=np.uint8)
    raw = pack_vertex_attr(VertexAttrMsg(topo_epoch=5, attrs=attrs))
    dec = unpack_vertex_attr(raw)
    assert dec.topo_epoch == 5
    assert np.array_equal(dec.attrs, attrs)


def test_all_json_messages_roundtrip() -> None:
    for mt in (MSG_HELLO, MSG_SCENE, MSG_STATUS, MSG_STATS, MSG_REPLY, MSG_METRICS):
        payload = {"k": mt, "nested": [1, 2, 3]}
        raw = pack_json(mt, payload)
        mt2, obj = unpack_any(raw)
        assert mt2 == mt
        assert obj == payload


def test_truncation_errors() -> None:
    with pytest.raises(ProtocolError):
        unpack_any(b"\x01\x03")
    with pytest.raises(ProtocolError):
        unpack_input(b"\x01\x81" + b"\x00" * 50)
    with pytest.raises(ProtocolError):
        unpack_topology(pack_header(MSG_TOPOLOGY) + b"\x00" * 10)
    with pytest.raises(ProtocolError):
        unpack_snapshot(pack_header(MSG_SNAPSHOT) + b"\x00" * 20)


def test_golden_fixtures_match_disk() -> None:
    write_fixtures()
    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    built = build_all_fixtures()
    assert set(manifest.keys()) == set(built.keys())
    for name, (raw, meta) in built.items():
        on_disk = (FIXTURES_DIR / f"{name}.bin").read_bytes()
        assert on_disk == raw
        assert manifest[name]["byte_length"] == len(raw)
        # Ensure unpack_any decodes every fixture cleanly
        q = meta.get("quant", DEFAULT_QUANT)
        rec = meta.get("records")
        mt, _ = unpack_any(raw, quant=q, records=rec)
        assert mt == meta["type"]
