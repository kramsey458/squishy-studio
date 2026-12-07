"""Byte-exact conformance tests of server.protocol against tests/e2e/protocol_ref.py and fixtures."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
E2E_DIR = REPO_ROOT / "tests" / "e2e"
FIXTURES_DIR = E2E_DIR / "fixtures"
for p in (str(REPO_ROOT), str(E2E_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import protocol_ref as ref
import server.protocol as sp


def test_golden_fixtures_roundtrip_and_byte_exact_reencode() -> None:
    manifest_path = FIXTURES_DIR / "manifest.json"
    assert manifest_path.exists(), "Golden fixtures manifest missing"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest) >= 10

    for name, meta in manifest.items():
        raw_disk = (FIXTURES_DIR / f"{name}.bin").read_bytes()
        mtype = int(meta["type"])
        quant = meta.get("quant", ref.DEFAULT_QUANT)
        records = meta.get("records")

        if mtype in sp.JSON_MSG_TYPES:
            _, flags, obj = ref.unpack_json(raw_disk)
            reencoded = sp.pack_json(mtype, obj, flags=flags)
            assert reencoded == raw_disk, f"JSON fixture mismatch: {name}"
        elif mtype == sp.MSG_TOPOLOGY:
            dec = ref.unpack_topology(raw_disk)
            msg = sp.TopologyMsg(
                topo_epoch=dec.topo_epoch,
                n_bodies=dec.n_bodies,
                tri=dec.tri,
                rest_pos=dec.rest_pos,
                weld=dec.weld,
                piece=dec.piece,
                body=dec.body,
                part=dec.part,
                tri_material=dec.tri_material,
                flags=dec.flags,
                extensions=[sp.ExtensionSection(e.ext_id, e.payload, e.reserved) for e in dec.extensions],
            )
            assert sp.pack_topology(msg) == raw_disk, f"TOPOLOGY fixture mismatch: {name}"
        elif mtype == sp.MSG_TOPO_DIFF:
            dec = ref.unpack_topo_diff(raw_disk)
            msg = sp.TopoDiffMsg(
                from_epoch=dec.from_epoch,
                to_epoch=dec.to_epoch,
                tear_id=dec.tear_id,
                rest_pos=dec.rest_pos,
                weld=dec.weld,
                parent=dec.parent,
                tri_set=dec.tri_set,
                vert_set=dec.vert_set,
                flags=dec.flags,
                extensions=[sp.ExtensionSection(e.ext_id, e.payload, e.reserved) for e in dec.extensions],
            )
            assert sp.pack_topo_diff(msg) == raw_disk, f"TOPO_DIFF fixture mismatch: {name}"
        elif mtype == sp.MSG_VERTEX_ATTR:
            dec = ref.unpack_vertex_attr(raw_disk)
            msg = sp.VertexAttrMsg(
                topo_epoch=dec.topo_epoch,
                attrs=dec.attrs,
                flags=dec.flags,
                extensions=[sp.ExtensionSection(e.ext_id, e.payload, e.reserved) for e in dec.extensions],
            )
            assert sp.pack_vertex_attr(msg) == raw_disk, f"VERTEX_ATTR fixture mismatch: {name}"
        elif mtype == sp.MSG_SNAPSHOT:
            dec = ref.unpack_snapshot(raw_disk, quant=quant, records=records)
            msg = sp.SnapshotMsg(
                frame=dec.frame,
                topo_epoch=dec.topo_epoch,
                last_input_seq=dec.last_input_seq,
                sim_time=dec.sim_time,
                server_time=dec.server_time,
                time_scale=dec.time_scale,
                frame_ms=dec.frame_ms,
                gravity=dec.gravity,
                substeps=dec.substeps,
                bodies=[sp.BodyRecord(**b.__dict__) for b in dec.bodies],
                pos=dec.pos,
                anchors=dec.anchors,
                props=[sp.PropRecord(**p.__dict__) for p in dec.props],
                markers=[sp.MarkerRecord(**m.__dict__) for m in dec.markers],
                events=[sp.EventRecord(**e.__dict__) for e in dec.events],
                flags=dec.flags,
                extensions=[sp.ExtensionSection(e.ext_id, e.payload, e.reserved) for e in dec.extensions],
            )
            assert sp.pack_snapshot(msg, quant=quant, records=records) == raw_disk, (
                f"SNAPSHOT fixture mismatch: {name}"
            )
        elif mtype == sp.MSG_INPUT:
            dec_s = sp.unpack_input(raw_disk)
            dec_r = ref.unpack_input(raw_disk)
            assert dec_s.seq == dec_r.seq
            assert dec_s.buttons == dec_r.buttons
            assert dec_s.tool == dec_r.tool
            assert sp.pack_input(dec_s) == raw_disk, f"INPUT fixture mismatch: {name}"
        elif mtype == sp.MSG_COMMAND:
            dec_s = sp.unpack_command(raw_disk)
            dec_r = ref.unpack_command(raw_disk)
            assert dec_s.seq == dec_r.seq
            assert dec_s.payload == dec_r.payload
            assert sp.pack_command(dec_s) == raw_disk, f"COMMAND fixture mismatch: {name}"


def test_snapshot_f32_and_u16_byte_exact_against_protocol_ref() -> None:
    rng = np.random.default_rng(42)
    # Odd vertex count (3003) exercises u16 2-byte zero-padding before anchors
    pos = rng.uniform(-1.3, 1.3, (3003, 3)).astype(np.float32)
    anc = rng.uniform(-0.4, 0.5, (10, 3)).astype(np.float32)

    bodies_r = [ref.BodyRecord(0, 7, 1, 0b1101, 0.42, 1.35, 2, 0)]
    bodies_s = [sp.BodyRecord(0, 7, 1, 0b1101, 0.42, 1.35, 2, 0)]
    props_r = [ref.PropRecord(5, 1, 0b101, (0.2, 0.3, -0.1), (0.0, 0.0, 0.0, 1.0))]
    props_s = [sp.PropRecord(5, 1, 0b101, (0.2, 0.3, -0.1), (0.0, 0.0, 0.0, 1.0))]
    markers_r = [ref.MarkerRecord(0, 1, (0.1, 0.2, 0.3), (0.2, 0.4, 0.1))]
    markers_s = [sp.MarkerRecord(0, 1, (0.1, 0.2, 0.3), (0.2, 0.4, 0.1))]
    events_r = [ref.EventRecord(1, 0, 0x30000000, 0x10000000, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 1.5, 3.2)]
    events_s = [sp.EventRecord(1, 0, 0x30000000, 0x10000000, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 1.5, 3.2)]
    exts_r = [ref.ExtensionSection(12, b"hello")]
    exts_s = [sp.ExtensionSection(12, b"hello")]

    for flags in (0, sp.SNAP_FLAG_U16_POS | sp.SNAP_FLAG_DROPPED_EVENTS | sp.SNAP_FLAG_HITCH):
        s_ref = ref.SnapshotMsg(
            frame=99,
            topo_epoch=3,
            last_input_seq=77,
            sim_time=1.65,
            server_time=12.345,
            time_scale=0.5,
            frame_ms=4.25,
            gravity=(0.0, -9.81, 0.0),
            substeps=2,
            bodies=bodies_r,
            pos=pos,
            anchors=anc,
            props=props_r,
            markers=markers_r,
            events=events_r,
            flags=flags,
            extensions=exts_r,
        )
        s_srv = sp.SnapshotMsg(
            frame=99,
            topo_epoch=3,
            last_input_seq=77,
            sim_time=1.65,
            server_time=12.345,
            time_scale=0.5,
            frame_ms=4.25,
            gravity=(0.0, -9.81, 0.0),
            substeps=2,
            bodies=bodies_s,
            pos=pos,
            anchors=anc,
            props=props_s,
            markers=markers_s,
            events=events_s,
            flags=flags,
            extensions=exts_s,
        )
        raw_r = ref.pack_snapshot(s_ref, quant=ref.DEFAULT_QUANT)
        raw_s = sp.pack_snapshot(s_srv, quant=sp.DEFAULT_QUANT)
        assert raw_s == raw_r
        assert len(raw_s) % 4 == 0


def test_topology_and_topo_diff_and_vattr_byte_exact_against_protocol_ref() -> None:
    tri = np.array([[0, 1, 2], [2, 3, 4], [4, 0, 1]], dtype=np.uint32)
    rest = np.arange(15, dtype=np.float32).reshape(5, 3) * 0.05
    weld = np.array([0, 1, 2, 3, 4], dtype=np.uint32)
    piece = np.array([0, 0, 1, 1, 0xFFFF], dtype=np.uint16)
    body = np.array([0, 0, 0, 0, 0], dtype=np.uint8)
    part = np.array([0, 1, 2, 3, 4], dtype=np.uint8)
    tmat = np.array([0, 1, 2], dtype=np.uint8)

    t_r = ref.TopologyMsg(4, 1, tri, rest, weld, piece, body, part, tmat, flags=3)
    t_s = sp.TopologyMsg(4, 1, tri, rest, weld, piece, body, part, tmat, flags=3)
    assert sp.pack_topology(t_s) == ref.pack_topology(t_r)

    td_r = ref.TopoDiffMsg(
        4,
        5,
        9,
        np.array([[0.1, 0.2, 0.3]], dtype=np.float32),
        np.array([5], dtype=np.uint32),
        np.array([1], dtype=np.uint32),
        np.array([[3, 5, 1, 2, 1]], dtype=np.uint32),
        np.array([[5, 5, 1, 0 | (3 << 8)]], dtype=np.uint32),
    )
    td_s = sp.TopoDiffMsg(
        4,
        5,
        9,
        np.array([[0.1, 0.2, 0.3]], dtype=np.float32),
        np.array([5], dtype=np.uint32),
        np.array([1], dtype=np.uint32),
        np.array([[3, 5, 1, 2, 1]], dtype=np.uint32),
        np.array([[5, 5, 1, 0 | (3 << 8)]], dtype=np.uint32),
    )
    assert sp.pack_topo_diff(td_s) == ref.pack_topo_diff(td_r)

    va_arr = np.array([[10, 20, 30, 40], [255, 0, 128, 64], [1, 2, 3, 4]], dtype=np.uint8)
    assert sp.pack_vertex_attr(sp.VertexAttrMsg(5, va_arr)) == ref.pack_vertex_attr(
        ref.VertexAttrMsg(5, va_arr)
    )


def test_input_validation_and_clamping() -> None:
    # Valid non-unit ray gets renormalised, depth_offset clamped to +-3.0
    inp = sp.InputMsg(
        seq=1,
        client_ms=10,
        ray_origin=(0.0, 0.5, 1.2),
        ray_dir=(0.0, 0.0, -2.0),
        cam_forward=(0.0, -1.5, -2.0),
        depth_offset=9.5,
        buttons=0xFFFF,
        modifiers=0xFFFF,
        tool=0,
        view_frame=0,
    )
    norm = sp.normalize_input(inp)
    assert norm is not None
    assert math.isclose(math.sqrt(sum(c * c for c in norm.ray_dir)), 1.0, rel_tol=1e-6)
    assert math.isclose(math.sqrt(sum(c * c for c in norm.cam_forward)), 1.0, rel_tol=1e-6)
    assert norm.depth_offset == 3.0
    assert norm.buttons == (sp.BTN_ACT | sp.BTN_CANCEL)
    assert norm.modifiers == (sp.MOD_SHIFT | sp.MOD_CTRL | sp.MOD_ALT)

    # Short ray (< 0.5) dropped
    short = sp.InputMsg(1, 0, (0, 0, 1), (0, 0, -0.49), (0, 0, -1), 0.0, 1, 0, 0, 0)
    assert sp.normalize_input(short) is None

    # Short cam_forward (< 0.5) dropped
    short_cam = sp.InputMsg(1, 0, (0, 0, 1), (0, 0, -1), (0.1, 0, 0), 0.0, 1, 0, 0, 0)
    assert sp.normalize_input(short_cam) is None

    # NaN / Inf dropped
    nan_inp = sp.InputMsg(1, 0, (float("nan"), 0, 1), (0, 0, -1), (0, 0, -1), 0.0, 1, 0, 0, 0)
    assert sp.normalize_input(nan_inp) is None
    inf_inp = sp.InputMsg(1, 0, (0, 0, 1), (0, 0, -1), (0, 0, -1), float("inf"), 1, 0, 0, 0)
    assert sp.normalize_input(inf_inp) is None


def test_version_and_limit_errors() -> None:
    with pytest.raises(sp.VersionMismatchError) as exc:
        sp.unpack_header(sp.pack_header(sp.MSG_COMMAND, 0, version=2) + b"\x00\x00\x00\x00{}")
    assert exc.value.version == 2

    with pytest.raises(sp.ProtocolError):
        sp.unpack_input(sp.pack_header(sp.MSG_INPUT) + b"\x00" * 10)

    with pytest.raises(sp.ProtocolError):
        sp.unpack_command(sp.pack_header(sp.MSG_COMMAND) + b"\x01\x00\x00\x00" + b"{" + b"a" * 17000)

    with pytest.raises(sp.ProtocolError):
        sp.unpack_command(sp.pack_header(sp.MSG_COMMAND) + b"\x01\x00\x00\x00" + b'{"no_cmd":1}')
