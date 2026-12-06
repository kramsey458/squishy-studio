"""Generate golden binary fixtures for protocol v1 cross-language tests.

Writes one `.bin` file per message case under ``tests/e2e/fixtures/`` plus
``manifest.json`` describing the expected decoded values for the JS codec tests.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from protocol_ref import (
    BODY_FLAG_GRABBED,
    BODY_FLAG_POSE_ACTIVE,
    BODY_FLAG_SUPPORT,
    BODY_FLAG_TORN,
    BTN_ACT,
    MOD_SHIFT,
    MSG_HELLO,
    MSG_METRICS,
    MSG_REPLY,
    MSG_SCENE,
    MSG_STATS,
    MSG_STATUS,
    PROP_FLAG_NEW,
    SNAP_FLAG_DISCONTINUITY,
    SNAP_FLAG_DROPPED_EVENTS,
    SNAP_FLAG_HITCH,
    SNAP_FLAG_ROLLBACK,
    SNAP_FLAG_U16_POS,
    TOPO_FLAG_CONTINUES,
    TOPO_FLAG_RESYNC,
    BodyRecord,
    CommandMsg,
    EventRecord,
    ExtensionSection,
    InputMsg,
    MarkerRecord,
    PropRecord,
    SnapshotMsg,
    TopoDiffMsg,
    TopologyMsg,
    VertexAttrMsg,
    pack_command,
    pack_input,
    pack_json,
    pack_snapshot,
    pack_topo_diff,
    pack_topology,
    pack_vertex_attr,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def build_all_fixtures() -> dict[str, tuple[bytes, dict[str, Any]]]:
    """Return mapping of fixture name -> (raw_bytes, expected_metadata)."""
    out: dict[str, tuple[bytes, dict[str, Any]]] = {}

    # 1. HELLO
    hello_obj = {
        "protocol": 1,
        "game": "Squishy Studio",
        "build": "fixture-v1",
        "tick_hz": 60,
        "dt": 1.0 / 300.0,
        "substeps_per_frame": 5,
        "room": {"min": [-1.2, 0.0, -0.8], "max": [1.2, 1.5, 0.8]},
        "position_encoding": "f32",
        "quant": {"min": [-1.4, -0.2, -1.0], "max": [1.4, 1.7, 1.0]},
        "records": {"body": 16, "prop": 32, "marker": 28, "event": 44},
        "tearing": "A",
        "presets": [
            {"id": 0, "name": "Jelly"},
            {"id": 1, "name": "Gummy"},
            {"id": 2, "name": "Rubber"},
            {"id": 3, "name": "Dough"},
        ],
        "default_preset": 1,
        "tools": [
            {"id": 0, "name": "grab", "tier": 1, "kind": "pointer"},
            {"id": 2, "name": "pin", "tier": 1, "kind": "pointer"},
            {"id": 3, "name": "ball", "tier": 1, "kind": "pointer"},
        ],
        "anchors": [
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
        ],
        "limits": {
            "max_verts": 20000,
            "max_tris": 40000,
            "max_props": 32,
            "max_pins": 16,
            "max_bodies": 4,
        },
        "speed_cap": 8.5,
        "impact_min": 0.02,
        "test_commands": True,
    }
    out["hello"] = (pack_json(MSG_HELLO, hello_obj), {"type": MSG_HELLO, "flags": 0, "payload": hello_obj})

    # 2. TOPOLOGY (odd n_verts=5 and odd n_tris=3 to exercise every pad4 boundary!)
    tri = np.array([[0, 1, 2], [0, 2, 3], [1, 4, 2]], dtype="<u4")
    rest_pos = np.array(
        [
            [0.0, 0.0, 0.0],
            [0.1, 0.0, 0.0],
            [0.05, 0.1, 0.02],
            [-0.05, 0.08, -0.01],
            [0.12, 0.09, 0.03],
        ],
        dtype="<f4",
    )
    weld = np.array([0, 1, 2, 3, 1], dtype="<u4")
    piece = np.array([0, 0, 0, 1, 0xFFFF], dtype="<u2")
    body = np.array([0, 0, 0, 0, 1], dtype=np.uint8)
    part = np.array([0, 1, 2, 3, 4], dtype=np.uint8)
    tri_mat = np.array([0, 1, 2], dtype=np.uint8)
    topo_msg = TopologyMsg(
        topo_epoch=7,
        n_bodies=2,
        tri=tri,
        rest_pos=rest_pos,
        weld=weld,
        piece=piece,
        body=body,
        part=part,
        tri_material=tri_mat,
        flags=TOPO_FLAG_RESYNC | TOPO_FLAG_CONTINUES,
        extensions=[ExtensionSection(ext_id=0x0101, payload=b"hello")],
    )
    out["topology"] = (
        pack_topology(topo_msg),
        {
            "type": 0x02,
            "flags": topo_msg.flags,
            "topo_epoch": 7,
            "n_verts": 5,
            "n_tris": 3,
            "n_bodies": 2,
            "tri": tri.reshape(-1).tolist(),
            "rest_pos": rest_pos.reshape(-1).tolist(),
            "weld": weld.tolist(),
            "piece": piece.tolist(),
            "body": body.tolist(),
            "part": part.tolist(),
            "tri_material": tri_mat.tolist(),
        },
    )

    # 3. TOPO_DIFF
    diff_msg = TopoDiffMsg(
        from_epoch=7,
        to_epoch=8,
        tear_id=42,
        rest_pos=np.array([[0.1, 0.0, 0.0], [0.05, 0.1, 0.02]], dtype="<f4"),
        weld=np.array([5, 6], dtype="<u4"),
        parent=np.array([1, 2], dtype="<u4"),
        tri_set=np.array(
            [
                [2, 0, 0, 0, 2],
                [3, 5, 6, 4, 1],
            ],
            dtype="<u4",
        ),
        vert_set=np.array(
            [
                [5, 5, 2, 0 | (3 << 8)],
                [6, 6, 2, 0 | (3 << 8)],
                [4, 4, 2, 0 | (3 << 8)],
            ],
            dtype="<u4",
        ),
        flags=0,
        extensions=[ExtensionSection(ext_id=0x0202, payload=b"\xAA\xBB\xCC")],
    )
    out["topo_diff"] = (
        pack_topo_diff(diff_msg),
        {
            "type": 0x04,
            "flags": 0,
            "from_epoch": 7,
            "to_epoch": 8,
            "tear_id": 42,
            "n_new_verts": 2,
            "n_tri_set": 2,
            "n_vert_set": 3,
            "rest_pos": diff_msg.rest_pos.reshape(-1).tolist(),
            "weld": diff_msg.weld.tolist(),
            "parent": diff_msg.parent.tolist(),
            "tri_set": diff_msg.tri_set.reshape(-1).tolist(),
            "vert_set": diff_msg.vert_set.reshape(-1).tolist(),
        },
    )

    # 4. SNAPSHOT (f32)
    snap_pos = np.array(
        [
            [-0.15, 0.01, 0.02],
            [0.12, 0.25, -0.05],
            [0.0, 0.39, 0.07],
            [-0.08, 0.18, 0.04],
            [0.09, 0.31, -0.02],
        ],
        dtype="<f4",
    )
    snap_anchors = np.array(
        [
            [0.0, 0.326, 0.003],
            [0.027, 0.337, 0.074],
            [0.039, 0.337, 0.070],
        ],
        dtype="<f4",
    )
    snap_bodies = [
        BodyRecord(
            body=0,
            state=7,
            preset=1,
            flags=BODY_FLAG_GRABBED | BODY_FLAG_SUPPORT | BODY_FLAG_POSE_ACTIVE,
            tear_progress=0.45,
            core_speed=1.25,
            n_pieces=1,
            core_piece=0,
        ),
        BodyRecord(
            body=1,
            state=6,
            preset=0,
            flags=BODY_FLAG_TORN,
            tear_progress=1.1,
            core_speed=3.5,
            n_pieces=2,
            core_piece=10,
        ),
    ]
    snap_props = [
        PropRecord(
            prop=3,
            kind=0,
            flags=PROP_FLAG_NEW,
            pos=(0.4, 0.2, -0.1),
            quat=(0.0, 0.70710677, 0.0, 0.70710677),
        )
    ]
    snap_markers = [
        MarkerRecord(slot=0, kind=1, point=(0.05, 0.3, 0.05), target=(0.2, 0.45, 0.05)),
        MarkerRecord(slot=2, kind=0, point=(-0.1, 0.2, 0.0), target=(-0.1, 0.2, 0.0)),
    ]
    snap_events = [
        EventRecord(
            type=1,
            body=0,
            a=0x30000000,
            b=0x10000000,
            pos=(0.0, 0.0, 0.0),
            vec=(0.0, 1.0, 0.0),
            magnitude=0.85,
            param=2.4,
        ),
        EventRecord(
            type=2,
            body=0,
            a=42,
            b=0x30000002,
            pos=(0.08, 0.22, 0.01),
            vec=(1.0, 0.0, 0.0),
            magnitude=0.0025,
            param=1.02,
        ),
    ]
    snap_f32 = SnapshotMsg(
        frame=1234,
        topo_epoch=7,
        last_input_seq=99,
        sim_time=20.5666666667,
        server_time=1001.25,
        time_scale=0.5,
        frame_ms=4.25,
        gravity=(0.0, -9.81, 0.0),
        substeps=3,
        bodies=snap_bodies,
        pos=snap_pos,
        anchors=snap_anchors,
        props=snap_props,
        markers=snap_markers,
        events=snap_events,
        flags=SNAP_FLAG_HITCH | SNAP_FLAG_DROPPED_EVENTS,
        extensions=[
            ExtensionSection(ext_id=1, payload=b"\x01\x02\x03\x04\x05"),
            ExtensionSection(ext_id=2, payload=b"\x10\x20"),
        ],
    )
    snap_expected_common = {
        "type": 0x03,
        "frame": 1234,
        "topo_epoch": 7,
        "last_input_seq": 99,
        "sim_time": 20.5666666667,
        "server_time": 1001.25,
        "time_scale": 0.5,
        "frame_ms": 4.25,
        "gravity": [0.0, -9.81, 0.0],
        "n_verts": 5,
        "substeps": 3,
        "bodies": [
            {
                "body": b.body,
                "state": b.state,
                "preset": b.preset,
                "flags": b.flags,
                "tear_progress": b.tear_progress,
                "core_speed": b.core_speed,
                "n_pieces": b.n_pieces,
                "core_piece": b.core_piece,
            }
            for b in snap_bodies
        ],
        "pos": snap_pos.reshape(-1).tolist(),
        "anchors": snap_anchors.reshape(-1).tolist(),
        "props": [
            {
                "prop": p.prop,
                "kind": p.kind,
                "flags": p.flags,
                "pos": list(p.pos),
                "quat": list(p.quat),
            }
            for p in snap_props
        ],
        "markers": [
            {
                "slot": m.slot,
                "kind": m.kind,
                "point": list(m.point),
                "target": list(m.target),
            }
            for m in snap_markers
        ],
        "events": [
            {
                "type": e.type,
                "body": e.body,
                "a": e.a,
                "b": e.b,
                "pos": list(e.pos),
                "vec": list(e.vec),
                "magnitude": e.magnitude,
                "param": e.param,
            }
            for e in snap_events
        ],
    }
    out["snapshot_f32"] = (
        pack_snapshot(snap_f32),
        {**snap_expected_common, "flags": snap_f32.flags, "quantized": False},
    )

    # 5. SNAPSHOT (u16, odd n_verts=5 tests 2-byte pad before anchors, plus rollback+discontinuity)
    snap_u16 = SnapshotMsg(
        frame=1235,
        topo_epoch=7,
        last_input_seq=100,
        sim_time=20.5833333333,
        server_time=1001.2666666667,
        time_scale=1.0,
        frame_ms=5.5,
        gravity=(0.0, 9.81, 0.0),
        substeps=5,
        bodies=snap_bodies,
        pos=snap_pos,
        anchors=snap_anchors,
        props=snap_props,
        markers=snap_markers,
        events=snap_events,
        flags=SNAP_FLAG_U16_POS | SNAP_FLAG_ROLLBACK | SNAP_FLAG_DISCONTINUITY,
    )
    out["snapshot_u16"] = (
        pack_snapshot(snap_u16, quant=hello_obj["quant"]),
        {
            **snap_expected_common,
            "frame": 1235,
            "last_input_seq": 100,
            "sim_time": 20.5833333333,
            "server_time": 1001.2666666667,
            "time_scale": 1.0,
            "frame_ms": 5.5,
            "gravity": [0.0, 9.81, 0.0],
            "substeps": 5,
            "flags": snap_u16.flags,
            "quantized": True,
            "quant": hello_obj["quant"],
        },
    )

    # 6. SNAPSHOT with larger forward-compat record strides (§1.5 rule 1)
    big_records = {"body": 20, "prop": 36, "marker": 32, "event": 52}
    out["snapshot_ext_strides"] = (
        pack_snapshot(snap_f32, records=big_records),
        {
            **snap_expected_common,
            "flags": snap_f32.flags,
            "quantized": False,
            "records": big_records,
        },
    )

    # 7. VERTEX_ATTR
    vattr_arr = np.array(
        [
            [0, 10, 20, 30],
            [255, 128, 64, 32],
            [12, 34, 56, 78],
            [90, 80, 70, 60],
            [1, 2, 3, 250],
        ],
        dtype=np.uint8,
    )
    vattr_msg = VertexAttrMsg(topo_epoch=7, attrs=vattr_arr)
    out["vertex_attr"] = (
        pack_vertex_attr(vattr_msg),
        {
            "type": 0x05,
            "flags": 0,
            "topo_epoch": 7,
            "n_verts": 5,
            "attrs": vattr_arr.reshape(-1).tolist(),
        },
    )

    # 8. SCENE, STATUS, STATS, REPLY, METRICS
    scene_obj = {
        "settings": {
            "preset": 1,
            "toughness": 1.0,
            "gravity_mode": "normal",
            "time_scale": 1.0,
            "sandbox": False,
            "debug": True,
        },
        "bodies": [{"id": 0, "kind": "buddy", "anchor_first": 0}],
        "parts": ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"],
        "props": [
            {
                "id": 3,
                "kind": 0,
                "shape": "sphere",
                "size": [0.06, 0.0, 0.0],
                "round": 0.0,
                "colour": "#ff7a59",
            },
            {
                "id": 4,
                "kind": 1,
                "shape": "box",
                "size": [0.09, 0.09, 0.09],
                "round": 0.015,
                "colour": "#d9a05b",
            },
            {
                "id": 5,
                "kind": 3,
                "shape": "capsule",
                "size": [0.03, 0.14, 0.0],
                "round": 0.0,
                "colour": "#6b8afd",
            },
        ],
        "unlocked_tools": [0, 1, 2, 3, 4],
        "sticky_surfaces": [0, 4],
    }
    out["scene"] = (pack_json(MSG_SCENE, scene_obj), {"type": MSG_SCENE, "flags": 0, "payload": scene_obj})

    status_obj = {
        "phase": "loading",
        "progress": 0.4,
        "detail": "Compiling kernels",
        "expected_ms": 1500,
        "notice": "First start",
    }
    out["status"] = (pack_json(MSG_STATUS, status_obj), {"type": MSG_STATUS, "flags": 0, "payload": status_obj})

    stats_obj = {
        "frame_ms_p50": 4.1,
        "frame_ms_p99": 7.8,
        "hitches": 0,
        "rollbacks": 0,
        "rollback_causes": {},
        "i_self": 0,
        "k_iters": 15,
        "k_burst_ticks": 0,
        "n_pieces": 1,
        "contact_pairs": 142,
        "dat_refreshes": 1,
        "overflows": 0,
        "grace_pairs": 0,
        "gpu_mem_mb": 512.0,
        "host_rss_mb": 240.5,
        "metrics_ms": 0.3,
    }
    out["stats"] = (pack_json(MSG_STATS, stats_obj), {"type": MSG_STATS, "flags": 0, "payload": stats_obj})

    reply_obj = {"seq": 12, "ok": True, "frame": 1235, "result": {"prop": 3}}
    out["reply"] = (pack_json(MSG_REPLY, reply_obj), {"type": MSG_REPLY, "flags": 0, "payload": reply_obj})

    metrics_obj = {
        "frame": 1235,
        "sim_time": 20.5833,
        "frame_ms": 4.2,
        "metrics_ms": 0.4,
        "i_self": 0,
        "i_self_grace": 0,
        "depth_mm": 0.8,
        "depth_prop_mm": 0.0,
        "inverted": 0,
        "volume_ratio": [1.001],
        "upright": [True],
        "head_height": [0.34],
        "ke": [0.02],
        "ke_props": {"3": 0.05},
        "max_speed": 0.4,
        "tear_progress": 0.1,
        "seam_gap_max_mm": 0.0,
        "grace_pairs": 0,
        "grace_s_min_mm": 0.0,
        "n_pieces": 1,
        "contact_rows": 64,
        "contact_pairs": 142,
        "k_iters": 15,
        "rollbacks": 0,
        "nan": False,
        "step_ratio": 1.0,
        "host_rss_mb": 240.5,
        "gpu_mem_mb": 512.0,
    }
    out["metrics"] = (pack_json(MSG_METRICS, metrics_obj), {"type": MSG_METRICS, "flags": 0, "payload": metrics_obj})

    # 9. INPUT (72 bytes)
    inp = InputMsg(
        seq=77,
        client_ms=123456,
        ray_origin=(0.0, 0.55, 1.35),
        ray_dir=(0.0, -0.24253562, -0.9701425),
        cam_forward=(0.0, -0.19611613, -0.9805807),
        depth_offset=-0.25,
        buttons=BTN_ACT,
        modifiers=MOD_SHIFT,
        tool=0,
        view_frame=1234,
        pick_vertex=0xFFFFFFFF,
        pick_epoch=7,
    )
    out["input"] = (
        pack_input(inp),
        {
            "type": 0x81,
            "flags": 0,
            "seq": inp.seq,
            "client_ms": inp.client_ms,
            "ray_origin": list(inp.ray_origin),
            "ray_dir": list(inp.ray_dir),
            "cam_forward": list(inp.cam_forward),
            "depth_offset": inp.depth_offset,
            "buttons": inp.buttons,
            "modifiers": inp.modifiers,
            "tool": inp.tool,
            "view_frame": inp.view_frame,
            "pick_vertex": inp.pick_vertex,
            "pick_epoch": inp.pick_epoch,
        },
    )

    # 10. COMMAND
    cmd = CommandMsg(seq=78, payload={"cmd": "set_preset", "preset": 2})
    out["command"] = (
        pack_command(cmd),
        {"type": 0x82, "flags": 0, "seq": cmd.seq, "payload": cmd.payload},
    )

    return out


def write_fixtures(target_dir: Path = FIXTURES_DIR) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    fixtures = build_all_fixtures()
    manifest: dict[str, Any] = {}
    for name, (raw, meta) in fixtures.items():
        (target_dir / f"{name}.bin").write_bytes(raw)
        manifest[name] = {**meta, "file": f"{name}.bin", "byte_length": len(raw)}
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    write_fixtures()
    print(f"Wrote fixtures to {FIXTURES_DIR}")
