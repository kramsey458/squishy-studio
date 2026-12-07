"""CPU-only mock physics server implementing docs/PROTOCOL.md v1.

Serves the static client over HTTP on 127.0.0.1, enforces Host/Origin checks,
manages runs/server.json and /healthz, simulates a loading phase, streams real
Boop surface geometry from assets/boop/boop.npz with cheap NumPy deformations,
supports grabs, throws, pins, shift-anchors, presets, fake tears (TOPO_DIFF with
interior faces), fake props, fake rollbacks, and every protocol COMMAND.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import math
import mimetypes
import os
import signal
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import WSMsgType, web

E2E_DIR = Path(__file__).resolve().parent
REPO_ROOT = E2E_DIR.parent.parent
if str(E2E_DIR) not in sys.path:
    sys.path.insert(0, str(E2E_DIR))

from protocol_ref import (
    BODY_FLAG_GRABBED,
    BODY_FLAG_POSE_ACTIVE,
    BODY_FLAG_SUPPORT,
    BODY_FLAG_TORN,
    BTN_ACT,
    BTN_CANCEL,
    CLOSE_LIMIT_OR_MALFORMED,
    CLOSE_REPLACED,
    CLOSE_VERSION,
    DEFAULT_QUANT,
    DEFAULT_RECORDS,
    MAX_CLIENT_MSG_BYTES,
    MAX_CLIENT_MSG_PER_SEC,
    MIN_INPUT_BYTES,
    MOD_SHIFT,
    MSG_COMMAND,
    MSG_HELLO,
    MSG_INPUT,
    MSG_METRICS,
    MSG_REPLY,
    MSG_SCENE,
    MSG_STATS,
    MSG_STATUS,
    PROP_FLAG_HELD,
    PROP_FLAG_NEW,
    SNAP_FLAG_DISCONTINUITY,
    SNAP_FLAG_ROLLBACK,
    SNAP_FLAG_U16_POS,
    TOPO_FLAG_RESYNC,
    BodyRecord,
    EventRecord,
    InputMsg,
    MarkerRecord,
    PropRecord,
    ProtocolError,
    SnapshotMsg,
    TopoDiffMsg,
    TopologyMsg,
    VersionMismatchError,
    VertexAttrMsg,
    pack_json,
    pack_snapshot,
    pack_topo_diff,
    pack_topology,
    pack_vertex_attr,
    unpack_command,
    unpack_header,
    unpack_input,
)

ANCHOR_ORDER = [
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
]

TOOLS_CATALOG = [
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
]

PRESETS_CATALOG = [
    {"id": 0, "name": "Jelly"},
    {"id": 1, "name": "Gummy"},
    {"id": 2, "name": "Rubber"},
    {"id": 3, "name": "Dough"},
]

ROOM_MIN = np.array([-1.2, 0.0, -0.8], dtype=np.float32)
ROOM_MAX = np.array([1.2, 1.5, 0.8], dtype=np.float32)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _port_available(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _choose_port(requested: int | None, pid_file: Path | None) -> int:
    if requested and requested > 0:
        return requested
    # §1.1: port in runs/server.json if its PID is dead, then 47800, then free port
    if pid_file and pid_file.exists():
        try:
            info = json.loads(pid_file.read_text(encoding="utf-8"))
            old_pid = int(info.get("pid", 0))
            old_port = int(info.get("port", 0))
            if old_port > 0 and not _pid_alive(old_pid) and _port_available(old_port):
                return old_port
        except Exception:
            pass
    if _port_available(47800):
        return 47800
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _load_boop_asset() -> dict[str, Any]:
    npz_path = REPO_ROOT / "assets" / "boop" / "boop.npz"
    json_path = REPO_ROOT / "assets" / "boop" / "boop.json"
    data = np.load(npz_path)
    meta = json.loads(json_path.read_text(encoding="utf-8"))

    tet_verts = data["verts"].astype(np.float32)  # (N_tet, 3)
    tets = data["tets"].astype(np.int32)  # (M, 4)
    surf_tris_global = data["surf_tris"].astype(np.int32)  # (F, 3)
    tet_part = data["tet_part"].astype(np.int32)  # (M,)

    # Map each tet vertex to its dominant part id
    n_tet_verts = tet_verts.shape[0]
    part_names = meta.get("part_names", ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"])
    votes = np.zeros((n_tet_verts, len(part_names)), dtype=np.int32)
    for col in range(4):
        np.add.at(votes, (tets[:, col], tet_part), 1)
    vert_part_all = votes.argmax(axis=1).astype(np.uint8)

    # Extract compact surface vertex subset
    surf_vert_ids = np.unique(surf_tris_global.reshape(-1)).astype(np.int32)
    global_to_local = np.full(n_tet_verts, -1, dtype=np.int32)
    global_to_local[surf_vert_ids] = np.arange(len(surf_vert_ids), dtype=np.int32)
    surf_tris = global_to_local[surf_tris_global].astype(np.uint32)
    surf_rest = tet_verts[surf_vert_ids].copy()
    surf_part = vert_part_all[surf_vert_ids].copy()

    # Anchor evaluation tables (10 anchors from boop.json)
    anchors_meta = meta.get("face_anchors") or meta.get("anchors") or {}
    anchor_tet_verts = np.zeros((len(ANCHOR_ORDER), 4), dtype=np.int32)
    anchor_bary = np.zeros((len(ANCHOR_ORDER), 4), dtype=np.float32)
    for idx, name in enumerate(ANCHOR_ORDER):
        a = anchors_meta[name]
        anchor_tet_verts[idx] = tets[int(a["tet"])]
        anchor_bary[idx] = np.asarray(a["bary"], dtype=np.float32)

    return {
        "tet_verts": tet_verts,
        "surf_vert_ids": surf_vert_ids,
        "surf_tris": surf_tris,
        "surf_rest": surf_rest,
        "surf_part": surf_part,
        "part_names": part_names,
        "anchor_tet_verts": anchor_tet_verts,
        "anchor_bary": anchor_bary,
        "vertex_sets": meta.get("vertex_sets", {}),
    }


class MockSim:
    """Cheap CPU-only Boop deformation and protocol v1 simulation state."""

    def __init__(self, *, seed: int = 1, test_commands: bool = False, position_encoding: str = "f32") -> None:
        self.asset = _load_boop_asset()
        self.rng = np.random.default_rng(seed)
        self.seed = seed
        self.test_commands = test_commands
        self.position_encoding = position_encoding
        self.build = "mock-v1"
        self.tick_hz = 60
        self.dt = 1.0 / 300.0
        self.substeps_per_frame = 5
        self.speed_cap = 8.5

        self.frame = 0
        self.topo_epoch = 1
        self.last_input_seq = 0
        self.sim_time = 0.0
        self.t0_mono = time.monotonic()

        self.settings: dict[str, Any] = {
            "preset": 1,
            "toughness": 1.0,
            "gravity_mode": "normal",
            "time_scale": 1.0,
            "sandbox": False,
            "debug": False,
        }
        self.unlocked_tools: list[int] = [0, 1, 2, 3, 4]
        self.unlocks_restored = False
        self.sticky_surfaces: list[int] = []
        self.pose_on = True
        self.metrics_every = 0
        self.paused = False

        # Live topology arrays
        self.n_base_verts = len(self.asset["surf_rest"])
        self.base_tris = self.asset["surf_tris"].copy()
        self.base_rest = self.asset["surf_rest"].copy()
        self.base_part = self.asset["surf_part"].copy()

        self.tris = self.base_tris.copy()
        self.rest_pos = self.base_rest.copy()
        self.weld = np.arange(self.n_base_verts, dtype=np.uint32)
        self.piece = np.zeros(self.n_base_verts, dtype=np.uint16)
        self.body_arr = np.zeros(self.n_base_verts, dtype=np.uint8)
        self.part_arr = self.base_part.copy()
        self.tri_material = np.zeros(len(self.tris), dtype=np.uint8)
        self.vattr = np.zeros((self.n_base_verts, 4), dtype=np.uint8)

        # Fake tear & pre-cut welded seam state
        self.torn = False
        self.tear_id_counter = 0
        self.precut_mode = False
        self.precut_seam_broken = False
        self.precut_seam_info: dict[str, Any] = {}
        self.head_detached = False
        self.head_detach_offset = np.zeros(3, dtype=np.float32)
        self.head_vert_mask = np.zeros(self.n_base_verts, dtype=bool)
        self.extra_parents: np.ndarray = np.zeros(0, dtype=np.int32)
        self.extra_is_detached: np.ndarray = np.zeros(0, dtype=bool)
        self.extra_base_offsets: np.ndarray = np.zeros((0, 3), dtype=np.float32)
        self.detached_tet_mask = np.zeros(len(self.asset["tet_verts"]), dtype=bool)
        self.detached_offset = np.zeros(3, dtype=np.float32)
        self.detached_vel = np.zeros(3, dtype=np.float32)

        # Deformation & scenario state
        self.body_offset = np.zeros(3, dtype=np.float32)
        self.body_vel = np.zeros(3, dtype=np.float32)
        self.wobble_amp = 0.0
        self.wobble_phase = 0.0
        self.body_state = 0
        self.tear_progress = 0.0
        self.discontinuity_next = False
        self.rollback_next = False
        self.rollback_count = 0

        # Second buddy & per-body test face scenarios (M3/M4 testing)
        self.second_body_on = False
        self.body2_offset = np.array([0.34, 0.0, 0.0], dtype=np.float32)
        self.body2_state = 10  # happy by default so 2nd buddy is visually distinct
        self.body2_preset = 0  # Jelly
        self.face_scenarios: dict[int, dict[str, Any]] = {}

        # Interaction state
        self.prev_buttons = 0
        self.grab_vert: int | None = None
        self.grab_pick_point = np.zeros(3, dtype=np.float32)
        self.grab_target = np.zeros(3, dtype=np.float32)
        self.grab_target_hist: collections.deque[np.ndarray] = collections.deque(maxlen=4)
        self.pins: dict[int, tuple[int, np.ndarray, int]] = {}  # slot -> (vert, target, kind 0=pin 2=anchor)
        self.next_pin_slot = 0

        # Props
        self.props_meta: list[dict[str, Any]] = []
        self.props_state: dict[int, dict[str, Any]] = {}
        self.next_prop_id = 1
        self.held_prop_id: int | None = None
        self.bat_prop_id: int | None = None

        # Emitters (fan=3, vortex=4) and active ray marker (ray_hit=5)
        self.emitters: dict[tuple[int, int], dict[str, Any]] = {}
        self.next_emitter_slot = 0
        self.active_emitter_key: tuple[int, int] | None = None
        self.active_emitter_moved = False
        self.active_ray: dict[str, Any] | None = None
        self.blade_active = False
        self.blade_hits = 0

        # Busy pause simulation (STATUS busy -> ready)
        self.busy_until = 0.0
        self.busy_pending: tuple[int, str] | None = None

        # Feel reel scenario state (Part B showcase & filmstrip verification)
        self.feel_reel: dict[str, Any] | None = None
        self.feel_scale_override: tuple[float, float, float] | None = None

        # Pending tick outputs
        self.pending_events: list[EventRecord] = []
        self.scene_dirty = False
        self.topo_full_dirty = False
        self.topo_diff_pending: TopoDiffMsg | None = None
        self.vattr_dirty = False
        self.frame_history: collections.deque[tuple[int, np.ndarray]] = collections.deque(maxlen=16)

        self.cur_tet_verts = self.asset["tet_verts"].copy()
        self.cur_surf_pos = self.rest_pos.copy()
        self.cur_anchors = self._eval_anchors(self.cur_tet_verts)

    def reset_world(self, keep_settings: bool = True) -> None:
        if not keep_settings:
            self.settings = {
                "preset": 1,
                "toughness": 1.0,
                "gravity_mode": "normal",
                "time_scale": 1.0,
                "sandbox": False,
                "debug": False,
            }
        self.second_body_on = False
        self.face_scenarios.clear()
        self._restore_intact_topology()
        self.body_offset[:] = 0
        self.body_vel[:] = 0
        self.wobble_amp = 0.0
        self.body_state = 0
        self.body2_state = 10
        self.tear_progress = 0.0
        self.grab_vert = None
        self.grab_target_hist.clear()
        self.pins.clear()
        self.props_meta.clear()
        self.props_state.clear()
        self.held_prop_id = None
        self.bat_prop_id = None
        self.emitters.clear()
        self.active_emitter_key = None
        self.active_ray = None
        self.blade_active = False
        self.blade_hits = 0
        self.sticky_surfaces.clear()
        self.feel_reel = None
        self.feel_scale_override = None
        self.discontinuity_next = True
        self.scene_dirty = True
        self.topo_full_dirty = True
        self.vattr_dirty = True

    def _restore_intact_topology(self) -> None:
        expected_verts = self.n_base_verts * (2 if self.second_body_on else 1)
        if self.torn or self.precut_mode or self.head_detached or len(self.rest_pos) != expected_verts:
            self.topo_epoch += 1
            self.topo_full_dirty = True
        self.torn = False
        self.precut_mode = False
        self.precut_seam_broken = False
        self.precut_seam_info = {}
        self.head_detached = False
        self.head_detach_offset[:] = 0
        self.head_vert_mask = np.zeros(self.n_base_verts, dtype=bool)
        if self.second_body_on:
            n0 = self.n_base_verts
            self.tris = np.vstack([self.base_tris, self.base_tris + n0]).astype(np.uint32)
            self.rest_pos = np.vstack([self.base_rest, self.base_rest]).astype(np.float32)
            self.weld = np.arange(n0 * 2, dtype=np.uint32)
            self.piece = np.concatenate(
                [np.zeros(n0, dtype=np.uint16), np.full(n0, 10, dtype=np.uint16)]
            )
            self.body_arr = np.concatenate(
                [np.zeros(n0, dtype=np.uint8), np.ones(n0, dtype=np.uint8)]
            )
            self.part_arr = np.concatenate([self.base_part, self.base_part]).astype(np.uint8)
            self.tri_material = np.zeros(len(self.tris), dtype=np.uint8)
            self.vattr = np.zeros((n0 * 2, 4), dtype=np.uint8)
        else:
            self.tris = self.base_tris.copy()
            self.rest_pos = self.base_rest.copy()
            self.weld = np.arange(self.n_base_verts, dtype=np.uint32)
            self.piece = np.zeros(self.n_base_verts, dtype=np.uint16)
            self.body_arr = np.zeros(self.n_base_verts, dtype=np.uint8)
            self.part_arr = self.base_part.copy()
            self.tri_material = np.zeros(len(self.tris), dtype=np.uint8)
            self.vattr = np.zeros((self.n_base_verts, 4), dtype=np.uint8)
        self.extra_parents = np.zeros(0, dtype=np.int32)
        self.extra_is_detached = np.zeros(0, dtype=bool)
        self.extra_base_offsets = np.zeros((0, 3), dtype=np.float32)
        self.detached_tet_mask[:] = False
        self.detached_offset[:] = 0
        self.detached_vel[:] = 0
        self.vattr_dirty = True

    def hello_payload(self) -> dict[str, Any]:
        return {
            "protocol": 1,
            "game": "Squishy Studio",
            "build": self.build,
            "tick_hz": self.tick_hz,
            "dt": self.dt,
            "substeps_per_frame": self.substeps_per_frame,
            "room": {"min": ROOM_MIN.tolist(), "max": ROOM_MAX.tolist()},
            "position_encoding": self.position_encoding,
            "quant": DEFAULT_QUANT,
            "records": DEFAULT_RECORDS,
            "tearing": "A",
            "presets": PRESETS_CATALOG,
            "default_preset": 1,
            "tools": TOOLS_CATALOG,
            "anchors": ANCHOR_ORDER,
            "limits": {
                "max_verts": 20000,
                "max_tris": 40000,
                "max_props": 32,
                "max_pins": 16,
                "max_bodies": 4,
            },
            "speed_cap": self.speed_cap,
            "impact_min": 0.02,
            "test_commands": self.test_commands,
        }

    def scene_payload(self) -> dict[str, Any]:
        bodies_meta = [{"id": 0, "kind": "buddy", "anchor_first": 0}]
        if self.second_body_on:
            bodies_meta.append({"id": 1, "kind": "buddy", "anchor_first": 10})
        return {
            "settings": dict(self.settings),
            "bodies": bodies_meta,
            "parts": self.asset["part_names"],
            "props": list(self.props_meta),
            "unlocked_tools": list(self.unlocked_tools),
            "sticky_surfaces": list(self.sticky_surfaces),
        }

    def topology_msg(self, flags: int = 0) -> TopologyMsg:
        return TopologyMsg(
            topo_epoch=self.topo_epoch,
            n_bodies=2 if self.second_body_on else 1,
            tri=self.tris,
            rest_pos=self.rest_pos,
            weld=self.weld,
            piece=self.piece,
            body=self.body_arr,
            part=self.part_arr,
            tri_material=self.tri_material,
            flags=flags,
        )

    def vertex_attr_msg(self) -> VertexAttrMsg:
        return VertexAttrMsg(topo_epoch=self.topo_epoch, attrs=self.vattr)

    def _gravity_vec(self) -> tuple[float, float, float]:
        mode = self.settings["gravity_mode"]
        if mode == "flip":
            return (0.0, 9.81, 0.0)
        if mode == "zero":
            return (0.0, 0.0, 0.0)
        return (0.0, -9.81, 0.0)

    def _set_body_state(self, new_state: int, body_id: int = 0) -> None:
        if body_id == 0:
            old = self.body_state
            self.body_state = new_state
        else:
            old = self.body2_state
            self.body2_state = new_state
        if new_state != old:
            self.pending_events.append(
                EventRecord(3, body_id, new_state, old, (0.0, 0.3, 0.0), (0.0, 1.0, 0.0), 0.0, 0.0)
            )

    def _apply_deform_mode(self, tv: np.ndarray, mode: str | None) -> np.ndarray:
        if not mode or mode == "normal":
            return tv
        if mode == "squash":
            tv[:, 1] *= 0.56
            tv[:, 0] *= 1.34
            tv[:, 2] *= 1.34
        elif mode == "stretch":
            tv[:, 1] *= 1.48
            tv[:, 0] *= 0.82
            tv[:, 2] *= 0.82
        elif mode == "shear":
            tv[:, 0] += 0.44 * np.maximum(0.0, tv[:, 1] - 0.04)
        elif mode == "head_squash":
            # Compress head locally around y=0.32 while leaving torso upright
            w = np.exp(-((tv[:, 1] - 0.32) ** 2) / (0.08 * 0.08)).astype(np.float32)
            tv[:, 1] = tv[:, 1] - w * (tv[:, 1] - 0.30) * 0.48
            tv[:, 0] = tv[:, 0] * (1.0 + w * 0.36)
            tv[:, 2] = tv[:, 2] * (1.0 + w * 0.28)
        return tv

    def _eval_anchors(self, tet_verts: np.ndarray) -> np.ndarray:
        tv = tet_verts[self.asset["anchor_tet_verts"]]  # (10, 4, 3)
        bary = self.asset["anchor_bary"][:, :, None]  # (10, 4, 1)
        return np.sum(tv * bary, axis=1).astype(np.float32)

    def _pick_surface_vertex(self, inp: InputMsg) -> tuple[int | None, np.ndarray]:
        # Lookup positions at view_frame (or current if older than history)
        pos = self.cur_surf_pos
        for f, hist_pos in self.frame_history:
            if f == inp.view_frame and len(hist_pos) == len(self.rest_pos):
                pos = hist_pos
                break

        if inp.pick_vertex != 0xFFFFFFFF and inp.pick_epoch == self.topo_epoch:
            if inp.pick_vertex < len(pos):
                return int(inp.pick_vertex), pos[inp.pick_vertex].copy()

        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        n = float(np.linalg.norm(rd))
        if n < 0.5:
            return None, np.zeros(3, dtype=np.float32)
        rd = rd / n

        # Distance of each vertex to the ray (only vertices in front of camera)
        diff = pos - ro[None, :]
        t = diff @ rd
        mask = t > 0.05
        if not np.any(mask):
            return None, np.zeros(3, dtype=np.float32)
        proj = ro[None, :] + t[:, None] * rd[None, :]
        d2 = np.sum((pos - proj) ** 2, axis=1)
        d2[~mask] = 1e9
        best = int(np.argmin(d2))
        if d2[best] < 0.065 * 0.065:
            return best, pos[best].copy()
        return None, np.zeros(3, dtype=np.float32)

    def _drag_target(self, inp: InputMsg, pick_pt: np.ndarray) -> np.ndarray | None:
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        cf = np.asarray(inp.cam_forward, dtype=np.float32)
        rd = rd / max(1e-6, float(np.linalg.norm(rd)))
        cf = cf / max(1e-6, float(np.linalg.norm(cf)))
        depth = max(-3.0, min(3.0, float(inp.depth_offset)))
        plane_p = pick_pt + depth * cf
        denom = float(np.dot(rd, cf))
        if abs(denom) < 1e-5:
            return None
        t = float(np.dot(plane_p - ro, cf)) / denom
        if t <= 0:
            return None
        pt = ro + t * rd
        return np.clip(pt, ROOM_MIN + 0.04, ROOM_MAX - 0.04).astype(np.float32)

    def trigger_fake_tear(self) -> bool:
        """Split Boop's left arm cleanly and emit a TOPO_DIFF with interior cap faces."""
        if self.torn:
            return False

        # Partition surface triangles into detached left-arm tip vs main body
        cut_x = 0.095
        tri_centers_x = self.base_rest[self.base_tris].mean(axis=1)[:, 0]
        tri_parts = self.base_part[self.base_tris[:, 0]]
        detached_tri_mask = (tri_parts == 3) & (tri_centers_x > cut_x)
        if not np.any(detached_tri_mask):
            detached_tri_mask = tri_centers_x > cut_x

        body_tri_verts = set(self.base_tris[~detached_tri_mask].reshape(-1).tolist())
        det_tri_verts = set(self.base_tris[detached_tri_mask].reshape(-1).tolist())
        rim_verts = sorted(body_tri_verts & det_tri_verts)
        if len(rim_verts) < 3:
            return False

        # Order rim vertices cyclically around the cut centroid in YZ plane
        rim_pts = self.base_rest[rim_verts]
        rim_center = rim_pts.mean(axis=0).astype(np.float32)
        angles = np.arctan2(rim_pts[:, 1] - rim_center[1], rim_pts[:, 2] - rim_center[2])
        order = np.argsort(angles)
        rim_ordered = [rim_verts[i] for i in order]

        old_n_verts = len(self.rest_pos)
        old_n_tris = len(self.tris)

        # New vertices:
        # 1) duplicate each rim vertex for the detached arm side
        # 2) one center cap vertex for the body stump (piece 0)
        # 3) one center cap vertex for the detached arm stump (piece 1)
        new_rest_list: list[np.ndarray] = []
        new_weld_list: list[int] = []
        new_parent_list: list[int] = []
        new_vert_set: list[tuple[int, int, int, int]] = []
        extra_parents: list[int] = []
        extra_detached: list[bool] = []
        extra_offsets: list[np.ndarray] = []

        rim_dup_map: dict[int, int] = {}
        for rv in rim_ordered:
            nv = old_n_verts + len(new_rest_list)
            rim_dup_map[rv] = nv
            new_rest_list.append(self.base_rest[rv].copy())
            new_weld_list.append(nv)
            new_parent_list.append(rv)
            new_vert_set.append((nv, nv, 1, 0 | (3 << 8)))
            extra_parents.append(rv)
            extra_detached.append(True)
            extra_offsets.append(np.zeros(3, dtype=np.float32))

        body_cap_v = old_n_verts + len(new_rest_list)
        new_rest_list.append(rim_center.copy())
        new_weld_list.append(body_cap_v)
        new_parent_list.append(rim_ordered[0])
        new_vert_set.append((body_cap_v, body_cap_v, 0, 0 | (1 << 8)))
        extra_parents.append(rim_ordered[0])
        extra_detached.append(False)
        extra_offsets.append(rim_center - self.base_rest[rim_ordered[0]])

        det_cap_v = old_n_verts + len(new_rest_list)
        new_rest_list.append(rim_center.copy())
        new_weld_list.append(det_cap_v)
        new_parent_list.append(rim_ordered[0])
        new_vert_set.append((det_cap_v, det_cap_v, 1, 0 | (3 << 8)))
        extra_parents.append(rim_ordered[0])
        extra_detached.append(True)
        extra_offsets.append(rim_center - self.base_rest[rim_ordered[0]])

        # Mark exclusively detached original vertices as piece 1
        det_only_verts = sorted(det_tri_verts - body_tri_verts)
        for dv in det_only_verts:
            new_vert_set.append((dv, dv, 1, 0 | (int(self.part_arr[dv]) << 8)))

        # Build tri_set records:
        # 1) overwrite detached surface triangles to use duplicated rim vertices
        tri_set_list: list[tuple[int, int, int, int, int]] = []
        for ti in np.nonzero(detached_tri_mask)[0]:
            a, b, c = (int(self.tris[ti, 0]), int(self.tris[ti, 1]), int(self.tris[ti, 2]))
            a2 = rim_dup_map.get(a, a)
            b2 = rim_dup_map.get(b, b)
            c2 = rim_dup_map.get(c, c)
            tri_set_list.append((int(ti), a2, b2, c2, 0))

        # 2) append interior-material (1) cap triangles on body stump (+X normal)
        next_ti = old_n_tris
        n_rim = len(rim_ordered)
        for k in range(n_rim):
            v0 = rim_ordered[k]
            v1 = rim_ordered[(k + 1) % n_rim]
            # Check outward normal (+X for body stump)
            e1 = self.base_rest[v1] - rim_center
            e2 = self.base_rest[v0] - rim_center
            if np.cross(e1, e2)[0] >= 0:
                tri_set_list.append((next_ti, body_cap_v, v1, v0, 1))
            else:
                tri_set_list.append((next_ti, body_cap_v, v0, v1, 1))
            next_ti += 1

        # 3) append interior-material (1) cap triangles on detached arm (-X normal)
        for k in range(n_rim):
            v0 = rim_dup_map[rim_ordered[k]]
            v1 = rim_dup_map[rim_ordered[(k + 1) % n_rim]]
            e1 = self.base_rest[rim_ordered[(k + 1) % n_rim]] - rim_center
            e2 = self.base_rest[rim_ordered[k]] - rim_center
            if np.cross(e1, e2)[0] <= 0:
                tri_set_list.append((next_ti, det_cap_v, v1, v0, 1))
            else:
                tri_set_list.append((next_ti, det_cap_v, v0, v1, 1))
            next_ti += 1

        from_ep = self.topo_epoch
        self.topo_epoch += 1
        self.tear_id_counter += 1

        diff = TopoDiffMsg(
            from_epoch=from_ep,
            to_epoch=self.topo_epoch,
            tear_id=self.tear_id_counter,
            rest_pos=np.asarray(new_rest_list, dtype=np.float32),
            weld=np.asarray(new_weld_list, dtype=np.uint32),
            parent=np.asarray(new_parent_list, dtype=np.uint32),
            tri_set=np.asarray(tri_set_list, dtype=np.uint32),
            vert_set=np.asarray(new_vert_set, dtype=np.uint32),
        )

        # Apply diff to local topology state
        self.rest_pos = np.vstack([self.rest_pos, diff.rest_pos])
        self.weld = np.concatenate([self.weld, diff.weld])
        self.piece = np.concatenate([self.piece, np.zeros(len(new_rest_list), dtype=np.uint16)])
        self.body_arr = np.concatenate([self.body_arr, np.zeros(len(new_rest_list), dtype=np.uint8)])
        self.part_arr = np.concatenate([self.part_arr, np.zeros(len(new_rest_list), dtype=np.uint8)])
        self.vattr = np.vstack([self.vattr, np.zeros((len(new_rest_list), 4), dtype=np.uint8)])

        # Grow tris
        new_tri_count = next_ti
        grown_tris = np.zeros((new_tri_count, 3), dtype=np.uint32)
        grown_tris[:old_n_tris] = self.tris
        grown_mat = np.zeros(new_tri_count, dtype=np.uint8)
        grown_mat[:old_n_tris] = self.tri_material
        for ti, a, b, c, m in tri_set_list:
            grown_tris[ti] = (a, b, c)
            grown_mat[ti] = m
        self.tris = grown_tris
        self.tri_material = grown_mat

        for v, w, pc, bp in new_vert_set:
            self.weld[v] = w
            self.piece[v] = pc & 0xFFFF
            self.body_arr[v] = bp & 0xFF
            self.part_arr[v] = (bp >> 8) & 0xFF

        # Paint damage around cut rim
        for rv in rim_ordered:
            self.vattr[rv, 3] = 220
            self.vattr[rim_dup_map[rv], 3] = 220
        self.vattr[body_cap_v, 3] = 180
        self.vattr[det_cap_v, 3] = 180
        self.vattr_dirty = True

        # Track detached vertices for animation
        self.extra_parents = np.asarray(extra_parents, dtype=np.int32)
        self.extra_is_detached = np.asarray(extra_detached, dtype=bool)
        self.extra_base_offsets = np.asarray(extra_offsets, dtype=np.float32)
        self.detached_tet_mask[:] = False
        surf_ids = self.asset["surf_vert_ids"]
        for dv in det_only_verts:
            self.detached_tet_mask[surf_ids[dv]] = True
        self.detached_offset = np.array([0.08, -0.02, 0.02], dtype=np.float32)
        self.detached_vel = np.array([0.35, 0.25, 0.08], dtype=np.float32)
        self.torn = True
        self.tear_progress = 1.0
        self.body_state = 3  # flinch
        self.topo_diff_pending = diff
        self.pending_events.append(
            EventRecord(
                type=2,
                body=0,
                a=self.tear_id_counter,
                b=0x30000001,
                pos=(float(rim_center[0]), float(rim_center[1]), float(rim_center[2])),
                vec=(1.0, 0.0, 0.0),
                magnitude=0.004,
                param=1.05,
            )
        )
        return True

    def setup_welded_precut(self) -> dict[str, Any]:
        """Build a pre-cut, fully welded Boop (candidates B / B-fine style).

        Splits Boop along the left-arm shoulder seam (x = 0.095) and waist seam (y = 0.175),
        duplicating seam vertices with valid weld groups (`weld[dup] = rep`) and adding buried
        interior seam cap triangles (`tri_material = 2`). During step_tick, duplicate seam
        vertices receive subtle +-0.7 mm stitch separation jitter (within §8's 1.5 mm tolerance)
        so the renderer's weld averaging is genuinely exercised and proved seamless.
        """
        self._restore_intact_topology()
        base_tris = self.base_tris.copy()
        base_rest = self.base_rest.copy()
        base_part = self.base_part.copy()
        n_base = len(base_rest)

        # Partition triangles into 3 pre-cut chunks:
        # chunk 0: upper torso + head + right arm
        # chunk 1: left arm tip (arm_l, x > 0.095)
        # chunk 2: lower body (y < 0.175)
        tri_centers = base_rest[base_tris].mean(axis=1)
        tri_parts = base_part[base_tris[:, 0]]
        chunk1_mask = (tri_parts == 3) & (tri_centers[:, 0] > 0.095)
        if not np.any(chunk1_mask):
            chunk1_mask = tri_centers[:, 0] > 0.095
        chunk2_mask = (~chunk1_mask) & (tri_centers[:, 1] < 0.175)

        verts_c0 = set(base_tris[~chunk1_mask & ~chunk2_mask].reshape(-1).tolist())
        verts_c1 = set(base_tris[chunk1_mask].reshape(-1).tolist())
        verts_c2 = set(base_tris[chunk2_mask].reshape(-1).tolist())
        verts_not_c1 = verts_c0 | verts_c2

        arm_rim = sorted(verts_c1 & verts_not_c1)
        waist_rim = sorted(verts_c0 & verts_c2)

        new_rest: list[np.ndarray] = []
        new_weld: list[int] = []
        new_part: list[int] = []
        extra_parents: list[int] = []
        extra_detached: list[bool] = []
        extra_offsets: list[np.ndarray] = []

        # Duplicate arm seam rim vertices (welded to original rep)
        arm_dup_map: dict[int, int] = {}
        for rv in arm_rim:
            nv = n_base + len(new_rest)
            arm_dup_map[rv] = nv
            new_rest.append(base_rest[rv].copy())
            new_weld.append(rv)  # welded to rep!
            new_part.append(int(base_part[rv]))
            extra_parents.append(rv)
            extra_detached.append(True)
            extra_offsets.append(np.zeros(3, dtype=np.float32))

        # Duplicate waist seam rim vertices (welded to original rep)
        waist_dup_map: dict[int, int] = {}
        for rv in waist_rim:
            nv = n_base + len(new_rest)
            waist_dup_map[rv] = nv
            new_rest.append(base_rest[rv].copy())
            new_weld.append(rv)  # welded to rep!
            new_part.append(int(base_part[rv]))
            extra_parents.append(rv)
            extra_detached.append(False)
            extra_offsets.append(np.zeros(3, dtype=np.float32))

        # Center vertices for buried arm seam cap (body side + arm side, welded together)
        arm_pts = base_rest[arm_rim]
        arm_center = arm_pts.mean(axis=0).astype(np.float32)
        arm_angles = np.arctan2(arm_pts[:, 1] - arm_center[1], arm_pts[:, 2] - arm_center[2])
        arm_ordered = [arm_rim[i] for i in np.argsort(arm_angles)]

        body_cap_v = n_base + len(new_rest)
        new_rest.append(arm_center.copy())
        new_weld.append(body_cap_v)
        new_part.append(1)
        extra_parents.append(arm_ordered[0])
        extra_detached.append(False)
        extra_offsets.append(arm_center - base_rest[arm_ordered[0]])

        arm_cap_v = n_base + len(new_rest)
        new_rest.append(arm_center.copy())
        new_weld.append(body_cap_v)  # welded to body_cap_v until seam breaks
        new_part.append(3)
        extra_parents.append(arm_ordered[0])
        extra_detached.append(True)
        extra_offsets.append(arm_center - base_rest[arm_ordered[0]])

        # Rewrite chunk 1 & chunk 2 triangles to reference their duplicated seam vertices
        tris = base_tris.copy()
        for ti in np.nonzero(chunk1_mask)[0]:
            a, b, c = int(tris[ti, 0]), int(tris[ti, 1]), int(tris[ti, 2])
            tris[ti] = (arm_dup_map.get(a, a), arm_dup_map.get(b, b), arm_dup_map.get(c, c))
        for ti in np.nonzero(chunk2_mask)[0]:
            a, b, c = int(tris[ti, 0]), int(tris[ti, 1]), int(tris[ti, 2])
            tris[ti] = (waist_dup_map.get(a, a), waist_dup_map.get(b, b), waist_dup_map.get(c, c))

        # Append buried arm seam cap triangles with tri_material = 2 (hidden while intact)
        buried_tris: list[tuple[int, int, int]] = []
        n_rim = len(arm_ordered)
        for k in range(n_rim):
            v0 = arm_ordered[k]
            v1 = arm_ordered[(k + 1) % n_rim]
            e1 = base_rest[v1] - arm_center
            e2 = base_rest[v0] - arm_center
            if np.cross(e1, e2)[0] >= 0:
                buried_tris.append((body_cap_v, v1, v0))
            else:
                buried_tris.append((body_cap_v, v0, v1))
        for k in range(n_rim):
            v0 = arm_dup_map[arm_ordered[k]]
            v1 = arm_dup_map[arm_ordered[(k + 1) % n_rim]]
            e1 = base_rest[arm_ordered[(k + 1) % n_rim]] - arm_center
            e2 = base_rest[arm_ordered[k]] - arm_center
            if np.cross(e1, e2)[0] <= 0:
                buried_tris.append((arm_cap_v, v1, v0))
            else:
                buried_tris.append((arm_cap_v, v0, v1))

        buried_start = len(tris)
        all_tris = np.vstack([tris, np.asarray(buried_tris, dtype=np.uint32)])
        tri_mat = np.zeros(len(all_tris), dtype=np.uint8)
        tri_mat[buried_start:] = 2  # hidden buried seam faces!

        self.tris = all_tris
        self.tri_material = tri_mat
        self.rest_pos = np.vstack([base_rest, np.asarray(new_rest, dtype=np.float32)])
        self.weld = np.concatenate([np.arange(n_base, dtype=np.uint32), np.asarray(new_weld, dtype=np.uint32)])
        self.piece = np.zeros(len(self.rest_pos), dtype=np.uint16)
        self.body_arr = np.zeros(len(self.rest_pos), dtype=np.uint8)
        self.part_arr = np.concatenate([base_part, np.asarray(new_part, dtype=np.uint8)])
        self.vattr = np.zeros((len(self.rest_pos), 4), dtype=np.uint8)

        self.extra_parents = np.asarray(extra_parents, dtype=np.int32)
        self.extra_is_detached = np.asarray(extra_detached, dtype=bool)
        self.extra_base_offsets = np.asarray(extra_offsets, dtype=np.float32)

        det_only = sorted(verts_c1 - verts_not_c1)
        self.detached_tet_mask[:] = False
        surf_ids = self.asset["surf_vert_ids"]
        for dv in det_only:
            self.detached_tet_mask[surf_ids[dv]] = True

        self.precut_mode = True
        self.precut_seam_broken = False
        self.precut_seam_info = {
            "arm_rim": arm_rim,
            "arm_dup_map": arm_dup_map,
            "arm_cap_v": arm_cap_v,
            "body_cap_v": body_cap_v,
            "det_only": det_only,
            "buried_start": buried_start,
            "buried_count": len(buried_tris),
            "arm_center": arm_center,
        }
        self.topo_epoch += 1
        self.topo_full_dirty = True
        self.vattr_dirty = True
        self.discontinuity_next = True
        return {
            "n_verts": len(self.rest_pos),
            "n_welded_dups": len(arm_rim) + len(waist_rim) + 1,
            "n_buried_tris": len(buried_tris),
            "topo_epoch": self.topo_epoch,
        }

    def trigger_seam_break(self) -> dict[str, Any]:
        """Break the pre-cut welded arm seam via TOPO_DIFF with n_new_verts == 0 (candidate B style)."""
        if not self.precut_mode:
            self.setup_welded_precut()
        if self.precut_seam_broken:
            return {"broken": False}

        info = self.precut_seam_info
        arm_dup_map: dict[int, int] = info["arm_dup_map"]
        arm_cap_v: int = info["arm_cap_v"]
        det_only: list[int] = info["det_only"]
        buried_start: int = info["buried_start"]
        buried_count: int = info["buried_count"]
        arm_center: np.ndarray = info["arm_center"]

        # Unweld arm seam vertices & assign them to piece 1
        vert_set: list[tuple[int, int, int, int]] = []
        for rv, nv in arm_dup_map.items():
            vert_set.append((nv, nv, 1, 0 | (3 << 8)))
        vert_set.append((arm_cap_v, arm_cap_v, 1, 0 | (3 << 8)))
        for dv in det_only:
            vert_set.append((dv, dv, 1, 0 | (int(self.part_arr[dv]) << 8)))

        # Reveal buried seam cap triangles by switching tri_material from 2 -> 1 (interior)
        tri_set: list[tuple[int, int, int, int, int]] = []
        for ti in range(buried_start, buried_start + buried_count):
            a, b, c = int(self.tris[ti, 0]), int(self.tris[ti, 1]), int(self.tris[ti, 2])
            tri_set.append((ti, a, b, c, 1))
            self.tri_material[ti] = 1

        for v, w, pc, bp in vert_set:
            self.weld[v] = w
            self.piece[v] = pc & 0xFFFF
            self.body_arr[v] = bp & 0xFF
            self.part_arr[v] = (bp >> 8) & 0xFF

        from_ep = self.topo_epoch
        self.topo_epoch += 1
        self.tear_id_counter += 1
        diff = TopoDiffMsg(
            from_epoch=from_ep,
            to_epoch=self.topo_epoch,
            tear_id=self.tear_id_counter,
            rest_pos=np.zeros((0, 3), dtype=np.float32),
            weld=np.zeros(0, dtype=np.uint32),
            parent=np.zeros(0, dtype=np.uint32),
            tri_set=np.asarray(tri_set, dtype=np.uint32),
            vert_set=np.asarray(vert_set, dtype=np.uint32),
        )
        self.topo_diff_pending = diff
        self.precut_seam_broken = True
        self.torn = True
        self.detached_offset = np.array([0.11, -0.01, 0.02], dtype=np.float32)
        self.detached_vel = np.array([0.42, 0.28, 0.05], dtype=np.float32)
        self.body_state = 3  # flinch
        self.pending_events.append(
            EventRecord(
                type=2,
                body=0,
                a=self.tear_id_counter,
                b=0x30000001,
                pos=(float(arm_center[0]), float(arm_center[1]), float(arm_center[2])),
                vec=(1.0, 0.0, 0.0),
                magnitude=0.005,
                param=1.08,
            )
        )
        return {"broken": True, "n_new_verts": 0, "revealed_tris": buried_count, "topo_epoch": self.topo_epoch}

    def trigger_sliver(self, part_name: str = "arm_l") -> dict[str, Any]:
        """Park a piece via TOPO_DIFF (piece=0xFFFF, tris material=2) and emit SLIVER event."""
        part_names = self.asset["part_names"]
        pid = part_names.index(part_name) if part_name in part_names else 3
        v_indices = np.nonzero((self.body_arr == 0) & (self.part_arr == pid))[0]
        if len(v_indices) == 0:
            return {"parked": 0}
        v_set = set(v_indices.tolist())

        vert_set: list[tuple[int, int, int, int]] = []
        for v in v_indices:
            vi = int(v)
            self.piece[vi] = 0xFFFF
            self.weld[vi] = vi
            vert_set.append((vi, vi, 0xFFFF, 0 | (int(self.part_arr[vi]) << 8)))

        tri_set: list[tuple[int, int, int, int, int]] = []
        for ti in range(len(self.tris)):
            if self.tri_material[ti] == 2:
                continue
            a, b, c = int(self.tris[ti, 0]), int(self.tris[ti, 1]), int(self.tris[ti, 2])
            if a in v_set or b in v_set or c in v_set:
                self.tris[ti] = (0, 0, 0)
                self.tri_material[ti] = 2
                tri_set.append((ti, 0, 0, 0, 2))

        from_ep = self.topo_epoch
        self.topo_epoch += 1
        diff = TopoDiffMsg(
            from_epoch=from_ep,
            to_epoch=self.topo_epoch,
            tear_id=0,
            rest_pos=np.zeros((0, 3), dtype=np.float32),
            weld=np.zeros(0, dtype=np.uint32),
            parent=np.zeros(0, dtype=np.uint32),
            tri_set=np.asarray(tri_set, dtype=np.uint32),
            vert_set=np.asarray(vert_set, dtype=np.uint32),
        )
        self.topo_diff_pending = diff
        center = self.cur_surf_pos[v_indices].mean(axis=0)
        self.pending_events.append(
            EventRecord(
                type=10,
                body=0,
                a=1,
                b=0,
                pos=(float(center[0]), float(center[1]), float(center[2])),
                vec=(0.45, 0.65, 0.15),
                magnitude=0.00022,
                param=0.0,
            )
        )
        return {"parked": len(v_indices), "hidden_tris": len(tri_set), "part": part_name}

    def trigger_head_tear(self) -> dict[str, Any]:
        """Detach the head cleanly into an active piece (piece=2) so face rides the torn-off head."""
        self._restore_intact_topology()
        head_mask = self.base_part == 0
        self.head_vert_mask = head_mask.copy()
        head_verts = np.nonzero(head_mask)[0]
        head_set = set(head_verts.tolist())
        for v in head_verts:
            self.piece[int(v)] = 2
        # Hide neck-bridge triangles spanning head & torso so the detached head floats cleanly
        for ti in range(len(self.tris)):
            a, b, c = int(self.tris[ti, 0]), int(self.tris[ti, 1]), int(self.tris[ti, 2])
            in_h = (a in head_set) + (b in head_set) + (c in head_set)
            if 0 < in_h < 3:
                self.tri_material[ti] = 2
        self.head_detached = True
        self.head_detach_offset = np.array([0.16, 0.08, 0.03], dtype=np.float32)
        self.topo_epoch += 1
        self.topo_full_dirty = True
        self.discontinuity_next = True
        self.pending_events.append(
            EventRecord(
                type=2,
                body=0,
                a=99,
                b=0x30000002,
                pos=(0.0, 0.25, 0.0),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.006,
                param=1.0,
            )
        )
        return {"detached_head_verts": int(len(head_verts))}

    def remove_prop(self, pid: int) -> bool:
        ps = self.props_state.pop(pid, None)
        if ps is None:
            return False
        self.props_meta = [m for m in self.props_meta if m["id"] != pid]
        if self.held_prop_id == pid:
            self.held_prop_id = None
        if self.bat_prop_id == pid:
            self.bat_prop_id = None
        self.scene_dirty = True
        p_pos = ps["pos"]
        self.pending_events.append(
            EventRecord(
                type=9,
                body=0xFF,
                a=pid,
                b=0,
                pos=(float(p_pos[0]), float(p_pos[1]), float(p_pos[2])),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )
        return True

    def _intersect_room_plane(self, inp: InputMsg) -> tuple[int, np.ndarray]:
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        rd = rd / max(1e-6, float(np.linalg.norm(rd)))
        candidates: list[tuple[float, int, np.ndarray]] = []
        planes = [
            (0, 1, float(ROOM_MIN[1])),  # floor
            (1, 1, float(ROOM_MAX[1])),  # ceiling
            (2, 0, float(ROOM_MIN[0])),  # left
            (3, 0, float(ROOM_MAX[0])),  # right
            (4, 2, float(ROOM_MIN[2])),  # back
        ]
        for pid, axis, coord in planes:
            if abs(float(rd[axis])) < 1e-5:
                continue
            t = (coord - float(ro[axis])) / float(rd[axis])
            if t <= 0.05:
                continue
            pt = ro + t * rd
            if (
                ROOM_MIN[0] - 0.05 <= pt[0] <= ROOM_MAX[0] + 0.05
                and ROOM_MIN[1] - 0.05 <= pt[1] <= ROOM_MAX[1] + 0.05
                and ROOM_MIN[2] - 0.05 <= pt[2] <= ROOM_MAX[2] + 0.05
            ):
                candidates.append((t, pid, pt))
        if not candidates:
            return 0, np.array([0.0, 0.0, 0.0], dtype=np.float32)
        candidates.sort(key=lambda c: c[0])
        _, best_pid, best_pt = candidates[0]
        return best_pid, best_pt

    def _paint_vattr_sphere(self, center: np.ndarray, channel: int, radius: float = 0.12, amount: int = 160) -> None:
        n = min(len(self.cur_surf_pos), len(self.vattr))
        if n <= 0:
            return
        d2 = np.sum((self.cur_surf_pos[:n] - center[None, :]) ** 2, axis=1)
        w = np.clip(1.0 - np.sqrt(d2) / max(0.01, radius), 0.0, 1.0)
        add = (w * amount).astype(np.int32)
        cur = self.vattr[:n, channel].astype(np.int32)
        self.vattr[:n, channel] = np.clip(cur + add, 0, 255).astype(np.uint8)
        self.vattr_dirty = True

    def spawn_prop(
        self,
        *,
        kind: int = 0,
        shape: str | None = None,
        size: list[float] | None = None,
        round_r: float = 0.0,
        pos: list[float] | None = None,
        vel: list[float] | None = None,
        held: bool = False,
    ) -> int:
        pid = self.next_prop_id
        self.next_prop_id = 1 if self.next_prop_id >= 65535 else self.next_prop_id + 1
        if shape is None:
            if kind == 1:
                shape, size, round_r, col = "box", [0.08, 0.08, 0.08], 0.015, "#e09f5a"
            elif kind == 2:
                shape, size, round_r, col = "sphere", [0.095, 0.0, 0.0], 0.0, "#334155"
            elif kind == 3:
                shape, size, round_r, col = "capsule", [0.028, 0.14, 0.0], 0.0, "#6366f1"
            else:
                shape, size, round_r, col = "sphere", [0.065, 0.0, 0.0], 0.0, "#ef4444"
        else:
            col = "#38bdf8"
            size = size or [0.06, 0.06, 0.06]
        meta = {
            "id": pid,
            "kind": kind,
            "shape": shape,
            "size": list(size),
            "round": float(round_r),
            "colour": col,
        }
        self.props_meta.append(meta)
        p_pos = np.asarray(pos if pos is not None else [0.32, 0.42, 0.05], dtype=np.float32)
        p_vel = np.asarray(vel if vel is not None else [-0.4, 0.1, 0.0], dtype=np.float32)
        self.props_state[pid] = {
            "kind": kind,
            "pos": p_pos,
            "vel": p_vel,
            "quat": np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32),
            "held": held,
            "new": True,
            "radius": float(size[0]),
        }
        self.scene_dirty = True
        self.pending_events.append(
            EventRecord(
                type=8,
                body=0xFF,
                a=pid,
                b=0,
                pos=(float(p_pos[0]), float(p_pos[1]), float(p_pos[2])),
                vec=(0.0, 0.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )
        return pid

    def apply_input(self, inp: InputMsg) -> None:
        self.last_input_seq = max(self.last_input_seq, inp.seq)
        # Validate finite floats and ray lengths (§1.1)
        vals = (*inp.ray_origin, *inp.ray_dir, *inp.cam_forward, inp.depth_offset)
        if not all(math.isfinite(x) for x in vals):
            return
        if math.sqrt(sum(c * c for c in inp.ray_dir)) < 0.5:
            return
        if math.sqrt(sum(c * c for c in inp.cam_forward)) < 0.5:
            return

        act_now = bool(inp.buttons & BTN_ACT)
        act_prev = bool(self.prev_buttons & BTN_ACT)
        cancel_now = bool(inp.buttons & BTN_CANCEL)
        cancel_prev = bool(self.prev_buttons & BTN_CANCEL)
        self.prev_buttons = inp.buttons

        if cancel_now and not cancel_prev:
            self.grab_vert = None
            self.grab_target_hist.clear()
            self.active_ray = None
            self.blade_active = False
            self.active_emitter_key = None
            if self.bat_prop_id is not None:
                self.remove_prop(self.bat_prop_id)
            if self.held_prop_id is not None and self.held_prop_id in self.props_state:
                self.props_state[self.held_prop_id]["held"] = False
                self.props_state[self.held_prop_id]["vel"][:] = 0
                self.held_prop_id = None
            return

        tool = inp.tool
        unlocked = self.settings["sandbox"] or (tool in self.unlocked_tools)
        if not unlocked:
            return

        # Press edge
        if act_now and not act_prev:
            if tool == 0:  # grab
                v, pt = self._pick_surface_vertex(inp)
                if v is not None:
                    self.grab_vert = v
                    self.grab_pick_point = pt
                    self.grab_target = pt.copy()
                    self.grab_target_hist.clear()
                    self.grab_target_hist.append(pt.copy())
                    self._set_body_state(7, 0)  # held
            elif tool == 1:  # poke
                v, pt = self._pick_surface_vertex(inp)
                if v is not None:
                    rd = np.asarray(inp.ray_dir, dtype=np.float32)
                    rd /= max(1e-6, float(np.linalg.norm(rd)))
                    self.body_vel += rd * 1.4
                    self.wobble_amp = min(0.04, self.wobble_amp + 0.025)
                    self._set_body_state(3, 0)
                    self.pending_events.append(
                        EventRecord(4, 0, 1, 0, (float(pt[0]), float(pt[1]), float(pt[2])), (float(rd[0]), float(rd[1]), float(rd[2])), 0.8, 0.0)
                    )
                    self.pending_events.append(
                        EventRecord(1, 0, 0x30000000, 0x20000000, (float(pt[0]), float(pt[1]), float(pt[2])), (float(rd[0]), float(rd[1]), float(rd[2])), 0.9, 2.2)
                    )
            elif tool == 2:  # pin toggle
                v, pt = self._pick_surface_vertex(inp)
                if v is not None:
                    removed = False
                    for slot, (_pv, ptarget, _k) in list(self.pins.items()):
                        if float(np.linalg.norm(ptarget - pt)) < 0.06:
                            del self.pins[slot]
                            removed = True
                            break
                    if not removed and len(self.pins) < 16:
                        slot = self.next_pin_slot
                        self.next_pin_slot = (self.next_pin_slot + 1) % 16
                        self.pins[slot] = (v, pt.copy(), 0)
                    self.pending_events.append(
                        EventRecord(4, 0, 2, 0, (float(pt[0]), float(pt[1]), float(pt[2])), (0.0, 1.0, 0.0), 0.6, 0.0)
                    )
            elif tool in (3, 4, 5):  # ball, crate, bowling_ball
                tgt = self._drag_target(inp, np.array([0.0, 0.35, 0.0], dtype=np.float32))
                kind = 0 if tool == 3 else (1 if tool == 4 else 2)
                if tgt is not None:
                    pid = self.spawn_prop(kind=kind, pos=tgt.tolist(), vel=[0.0, 0.0, 0.0], held=True)
                    self.held_prop_id = pid
            elif tool == 6:  # bat (kinematic while held, disappears on release)
                tgt = self._drag_target(inp, np.array([0.0, 0.30, 0.0], dtype=np.float32))
                if tgt is not None:
                    pid = self.spawn_prop(kind=3, pos=tgt.tolist(), vel=[0.0, 0.0, 0.0], held=True)
                    self.bat_prop_id = pid
                    self.held_prop_id = pid
            elif tool in (10, 11):  # fan (marker kind 3) / vortex (marker kind 4)
                tgt = self._drag_target(inp, np.array([0.0, 0.25, 0.0], dtype=np.float32))
                if tgt is not None:
                    mkind = 3 if tool == 10 else 4
                    # Check if clicking an existing emitter to pick/toggle-remove
                    picked_key = None
                    for key, em in self.emitters.items():
                        if key[0] == mkind and float(np.linalg.norm(em["pos"] - tgt)) < 0.10:
                            picked_key = key
                            break
                    if picked_key is not None:
                        self.active_emitter_key = picked_key
                        self.active_emitter_moved = False
                    else:
                        slot = self.next_emitter_slot
                        self.next_emitter_slot = (self.next_emitter_slot + 1) % 8
                        default_dir = np.array([1.0, 0.0, 0.0], dtype=np.float32) if tool == 10 else np.array([0.0, 1.0, 0.0], dtype=np.float32)
                        # Point fan toward Boop by default
                        if tool == 10:
                            to_boop = (self.body_offset + np.array([0.0, 0.22, 0.0], dtype=np.float32)) - tgt
                            n = float(np.linalg.norm(to_boop))
                            if n > 0.05:
                                default_dir = (to_boop / n).astype(np.float32)
                        key = (mkind, slot)
                        self.emitters[key] = {"pos": tgt.copy(), "dir": default_dir}
                        self.active_emitter_key = key
                        self.active_emitter_moved = True
                        self.pending_events.append(
                            EventRecord(4, 0xFF, tool, 0, (float(tgt[0]), float(tgt[1]), float(tgt[2])), (float(default_dir[0]), float(default_dir[1]), float(default_dir[2])), 0.85, 0.0)
                        )
            elif tool in (12, 13):  # freeze_ray (12) / soften_ray (13)
                v, pt = self._pick_surface_vertex(inp)
                if v is None:
                    tgt = self._drag_target(inp, np.array([0.0, 0.24, 0.0], dtype=np.float32))
                    pt = tgt if tgt is not None else np.array([0.0, 0.24, 0.0], dtype=np.float32)
                # Offset emitter nozzle slightly off camera axis so the ray beam reads clearly in 3D
                ro = np.asarray(inp.ray_origin, dtype=np.float32)
                rd = np.asarray(inp.ray_dir, dtype=np.float32)
                start = ro + rd * 0.42 + np.array([-0.34 if tool == 12 else 0.34, 0.16, -0.10], dtype=np.float32)
                self.active_ray = {"tool": tool, "slot": 0 if tool == 12 else 1, "hit": pt.copy(), "start": start.copy()}
                self._paint_vattr_sphere(pt, 0 if tool == 12 else 1, radius=0.14, amount=190)
                if tool == 12:
                    self._set_body_state(9, 0)  # frozen
                else:
                    self.wobble_amp = min(0.05, self.wobble_amp + 0.025)
                self.pending_events.append(
                    EventRecord(4, 0, tool, 0, (float(pt[0]), float(pt[1]), float(pt[2])), (0.0, 1.0, 0.0), 0.9, 0.0)
                )
            elif tool == 14:  # sticky plane toggle
                plane_id, hit_pt = self._intersect_room_plane(inp)
                if plane_id in self.sticky_surfaces:
                    self.sticky_surfaces.remove(plane_id)
                else:
                    self.sticky_surfaces.append(plane_id)
                    # Paint glue on nearby Boop vertices (e.g. feet when floor is sticky)
                    if plane_id == 0:
                        low_mask = self.cur_surf_pos[:, 1] < 0.12
                        self.vattr[low_mask, 2] = 230
                        self.vattr_dirty = True
                self.scene_dirty = True
                self.pending_events.append(
                    EventRecord(4, 0xFF, 14, plane_id, (float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2])), (0.0, 1.0, 0.0), 0.8, 0.0)
                )
            elif tool == 15:  # blade cut path
                self.blade_active = True
                self.blade_hits = 0
                v, pt = self._pick_surface_vertex(inp)
                if v is not None:
                    self._paint_vattr_sphere(pt, 3, radius=0.09, amount=220)
                    self.pending_events.append(
                        EventRecord(4, 0, 15, 0, (float(pt[0]), float(pt[1]), float(pt[2])), (1.0, 0.0, 0.0), 0.9, 0.0)
                    )
                self.trigger_fake_tear()
            elif tool == 16:  # shockwave radial impulse
                tgt = self._drag_target(inp, np.array([0.0, 0.22, 0.0], dtype=np.float32))
                pt = tgt if tgt is not None else np.array([0.0, 0.22, 0.0], dtype=np.float32)
                boop_c = self.body_offset + np.array([0.0, 0.22, 0.0], dtype=np.float32)
                d = boop_c - pt
                dn = float(np.linalg.norm(d))
                push_dir = d / dn if dn > 0.03 else np.array([0.0, 1.0, 0.0], dtype=np.float32)
                self.body_vel += push_dir * 2.4 + np.array([0.0, 1.2, 0.0], dtype=np.float32)
                self.wobble_amp = min(0.06, self.wobble_amp + 0.04)
                self._set_body_state(3, 0)
                for ps in self.props_state.values():
                    if not ps["held"]:
                        pd = ps["pos"] - pt
                        pn = max(0.05, float(np.linalg.norm(pd)))
                        ps["vel"] += (pd / pn) * 2.2
                self.pending_events.append(
                    EventRecord(4, 0, 16, 0, (float(pt[0]), float(pt[1]), float(pt[2])), (float(push_dir[0]), float(push_dir[1]), float(push_dir[2])), 0.95, 0.0)
                )

        # Hold
        if act_now:
            if self.grab_vert is not None:
                tgt = self._drag_target(inp, self.grab_pick_point)
                if tgt is not None:
                    self.grab_target = tgt
                    self.grab_target_hist.append(tgt.copy())
            elif self.held_prop_id is not None and self.held_prop_id in self.props_state:
                prev_p = self.props_state[self.held_prop_id]["pos"].copy()
                tgt = self._drag_target(inp, prev_p)
                if tgt is not None:
                    self.props_state[self.held_prop_id]["pos"] = tgt
                    if self.held_prop_id == self.bat_prop_id:
                        vel = (tgt - prev_p) * float(self.tick_hz)
                        boop_c = self.body_offset + np.array([0.0, 0.22, 0.0], dtype=np.float32)
                        if float(np.linalg.norm(tgt - boop_c)) < 0.25 and float(np.linalg.norm(vel)) > 0.2:
                            self.body_vel += np.clip(vel * 0.25, -3.0, 3.0)
                            self.wobble_amp = min(0.05, self.wobble_amp + 0.02)
                            self._set_body_state(3, 0)
            elif self.active_emitter_key is not None and self.active_emitter_key in self.emitters:
                em = self.emitters[self.active_emitter_key]
                tgt = self._drag_target(inp, em["pos"])
                if tgt is not None:
                    aim = tgt - em["pos"]
                    al = float(np.linalg.norm(aim))
                    if al > 0.04:
                        em["dir"] = (aim / al).astype(np.float32)
                        self.active_emitter_moved = True
            elif self.active_ray is not None:
                v, pt = self._pick_surface_vertex(inp)
                if v is None:
                    tgt = self._drag_target(inp, self.active_ray["hit"])
                    if tgt is not None:
                        pt = tgt
                if pt is not None:
                    ro = np.asarray(inp.ray_origin, dtype=np.float32)
                    rd = np.asarray(inp.ray_dir, dtype=np.float32)
                    start = ro + rd * 0.42 + np.array([-0.34 if self.active_ray["tool"] == 12 else 0.34, 0.16, -0.10], dtype=np.float32)
                    self.active_ray["hit"] = pt.copy()
                    self.active_ray["start"] = start.copy()
                    ch = 0 if self.active_ray["tool"] == 12 else 1
                    self._paint_vattr_sphere(pt, ch, radius=0.12, amount=35)
            elif self.blade_active:
                v, pt = self._pick_surface_vertex(inp)
                if v is not None:
                    self._paint_vattr_sphere(pt, 3, radius=0.07, amount=75)
                    self.blade_hits += 1

        # Release edge
        if not act_now and act_prev:
            if self.grab_vert is not None:
                if inp.modifiers & MOD_SHIFT:
                    if len(self.pins) < 16:
                        slot = self.next_pin_slot
                        self.next_pin_slot = (self.next_pin_slot + 1) % 16
                        self.pins[slot] = (self.grab_vert, self.grab_target.copy(), 2)
                elif len(self.grab_target_hist) >= 2:
                    dt_hist = max(1, len(self.grab_target_hist) - 1) / float(self.tick_hz)
                    vel = (self.grab_target_hist[-1] - self.grab_target_hist[0]) / dt_hist
                    speed = float(np.linalg.norm(vel))
                    if speed > self.speed_cap:
                        vel = vel * (self.speed_cap / speed)
                    self.body_vel = vel * 0.45
                    self.wobble_amp = min(0.05, self.wobble_amp + 0.025)
                    self.body_state = 8 if speed > 0.8 else 0
                self.grab_vert = None
                self.grab_target_hist.clear()
            if self.bat_prop_id is not None:
                self.remove_prop(self.bat_prop_id)
            elif self.held_prop_id is not None and self.held_prop_id in self.props_state:
                self.props_state[self.held_prop_id]["held"] = False
                self.held_prop_id = None
            if self.active_emitter_key is not None:
                if not self.active_emitter_moved:
                    # Press and release on existing emitter without moving removes it (§3.1)
                    self.emitters.pop(self.active_emitter_key, None)
                self.active_emitter_key = None
            self.active_ray = None
            self.blade_active = False

    def apply_command(self, seq: int, payload: dict[str, Any]) -> dict[str, Any]:
        self.last_input_seq = max(self.last_input_seq, seq)
        cmd = payload.get("cmd", "")
        next_frame = self.frame + 1

        def ok(result: dict[str, Any] | None = None) -> dict[str, Any]:
            return {"seq": seq, "ok": True, "frame": next_frame, "result": result or {}}

        def err(code: str) -> dict[str, Any]:
            return {"seq": seq, "ok": False, "frame": next_frame, "error": code, "result": {}}

        if time.monotonic() < self.busy_until and not cmd.startswith("test_"):
            return err("busy")

        if cmd == "set_preset":
            pid = int(payload.get("preset", -1))
            if pid not in (0, 1, 2, 3):
                return err("range")
            self.settings["preset"] = pid
            self.wobble_amp = max(self.wobble_amp, 0.018)
            self.scene_dirty = True
            return ok()
        if cmd == "set_toughness":
            v = float(payload.get("value", 1.0))
            if not (0.7 <= v <= 1.2):
                return err("range")
            self.settings["toughness"] = v
            self.scene_dirty = True
            return ok()
        if cmd == "set_gravity":
            mode = payload.get("mode")
            if mode not in ("normal", "flip", "zero"):
                return err("range")
            if mode == "flip" and not (self.settings["sandbox"] or 7 in self.unlocked_tools):
                return err("locked")
            if mode == "zero" and not (self.settings["sandbox"] or 8 in self.unlocked_tools):
                return err("locked")
            self.settings["gravity_mode"] = mode
            self.scene_dirty = True
            return ok()
        if cmd == "set_time_scale":
            v = float(payload.get("value", 1.0))
            if not (0.1 <= v <= 1.0):
                return err("range")
            if v < 0.99 and not (self.settings["sandbox"] or 9 in self.unlocked_tools):
                return err("locked")
            self.settings["time_scale"] = v
            self.scene_dirty = True
            return ok()
        if cmd == "reset":
            self.reset_world(keep_settings=True)
            return ok()
        if cmd == "heal":
            if not (self.settings["sandbox"] or 17 in self.unlocked_tools or self.test_commands):
                return err("locked")
            self._restore_intact_topology()
            self.discontinuity_next = True
            self.pending_events.append(
                EventRecord(5, 0, 0, 0, (0.0, 0.2, 0.0), (0.0, 1.0, 0.0), 0.0, 0.0)
            )
            return ok()
        if cmd == "clear_props":
            for pid in list(self.props_state.keys()):
                self.remove_prop(pid)
            self.props_meta.clear()
            self.props_state.clear()
            self.held_prop_id = None
            self.bat_prop_id = None
            self.scene_dirty = True
            return ok()
        if cmd == "clear_pins":
            self.pins.clear()
            return ok()
        if cmd == "clear_tools":
            self.emitters.clear()
            self.active_emitter_key = None
            self.active_ray = None
            self.sticky_surfaces.clear()
            self.scene_dirty = True
            return ok()
        if cmd == "second_body":
            on = bool(payload.get("on", False))
            if on and not (self.settings["sandbox"] or 18 in self.unlocked_tools or self.test_commands):
                return err("locked")
            if on != self.second_body_on:
                self.second_body_on = on
                self.body_offset[0] = -0.18 if on else 0.0
                self.body2_offset = np.array([0.22, 0.0, 0.0], dtype=np.float32)
                self._restore_intact_topology()
                self.discontinuity_next = True
                self.scene_dirty = True
                self.topo_full_dirty = True
                self.vattr_dirty = True
            return ok({"on": self.second_body_on})
        if cmd == "set_sandbox":
            self.settings["sandbox"] = bool(payload.get("on", False))
            self.scene_dirty = True
            return ok()
        if cmd == "restore_unlocks":
            if not self.unlocks_restored:
                tools = payload.get("tools", [])
                if isinstance(tools, list):
                    valid = sorted({int(t) for t in tools if 0 <= int(t) <= 18} | {0, 1, 2, 3, 4})
                    self.unlocked_tools = valid
                    self.scene_dirty = True
                self.unlocks_restored = True
            return ok()
        if cmd == "set_debug":
            self.settings["debug"] = bool(payload.get("on", False))
            self.scene_dirty = True
            return ok()
        if cmd == "resync":
            self.scene_dirty = True
            self.topo_full_dirty = True
            self.vattr_dirty = True
            return ok()
        if cmd == "client_stats":
            return ok()

        # Test commands (§3.2)
        if cmd.startswith("test_"):
            if not self.test_commands:
                return err("test_off")
            if cmd == "test_seed":
                self.seed = int(payload.get("seed", 1))
                self.rng = np.random.default_rng(self.seed)
                self.reset_world(keep_settings=False)
                return ok()
            if cmd == "test_pause":
                self.paused = bool(payload.get("on", True))
                return ok()
            if cmd == "test_step":
                frames = max(0, int(payload.get("frames", 1)))
                snaps: list[SnapshotMsg] = []
                for _ in range(frames):
                    snaps.append(self.step_tick())
                self._last_stepped_snaps = snaps
                return ok({"frame": self.frame})
            if cmd == "test_place":
                p = payload.get("pos", [0.0, 0.0, 0.0])
                self.body_offset = np.asarray(p, dtype=np.float32)
                self.body_vel = np.asarray(payload.get("vel", [0.0, 0.0, 0.0]), dtype=np.float32)
                self.discontinuity_next = True
                return ok()
            if cmd == "test_launch":
                v = np.asarray(payload.get("vel", [0.0, 2.0, 0.0]), dtype=np.float32)
                sp = float(np.linalg.norm(v))
                if sp > self.speed_cap:
                    v = v * (self.speed_cap / sp)
                self.body_vel = v
                return ok()
            if cmd == "test_spawn":
                pid = self.spawn_prop(
                    kind=int(payload.get("kind", 4)),
                    shape=payload.get("shape"),
                    size=payload.get("size"),
                    round_r=float(payload.get("round", 0.0)),
                    pos=payload.get("pos"),
                    vel=payload.get("vel"),
                    held=bool(payload.get("kinematic", False)),
                )
                return ok({"prop": pid})
            if cmd == "test_move_prop":
                pid = int(payload.get("prop", 0))
                if pid in self.props_state and "pos" in payload:
                    self.props_state[pid]["pos"] = np.asarray(payload["pos"], dtype=np.float32)
                return ok()
            if cmd == "test_pin":
                slot = int(payload.get("slot", 0))
                weight = float(payload.get("weight", 1.0))
                if weight <= 0:
                    self.pins.pop(slot, None)
                else:
                    v = int(payload.get("vertex", 0))
                    tgt = np.asarray(payload.get("target", [0.0, 0.2, 0.0]), dtype=np.float32)
                    self.pins[slot] = (min(v, len(self.rest_pos) - 1), tgt, 0)
                return ok()
            if cmd == "test_vertex_set":
                sname = str(payload.get("set", "core"))
                verts = self.asset["vertex_sets"].get(sname, [])
                return ok({"vertices": verts[:32], "centroid": [0.0, 0.2, 0.0]})
            if cmd == "test_pose":
                self.pose_on = bool(payload.get("on", True))
                return ok()
            if cmd == "test_metrics":
                self.metrics_every = max(0, int(payload.get("every", 0)))
                return ok()
            if cmd == "test_rollback":
                cause = int(payload.get("cause", 1))
                self.rollback_count += 1
                self.body_offset *= 0.2
                self.body_vel[:] = 0
                self.discontinuity_next = True
                self.rollback_next = True
                self.pending_events.append(
                    EventRecord(6, 0, cause, max(0, self.frame - 5), (0.0, 0.2, 0.0), (0.0, 1.0, 0.0), 0.0, 0.0)
                )
                return ok()
            if cmd == "test_fake_tear":
                did = self.trigger_fake_tear()
                return ok({"torn": did})
            if cmd == "test_welded_precut":
                res = self.setup_welded_precut()
                return ok(res)
            if cmd == "test_seam_break":
                res = self.trigger_seam_break()
                return ok(res)
            if cmd == "test_sliver":
                part_name = str(payload.get("part", "arm_l"))
                res = self.trigger_sliver(part_name)
                return ok(res)
            if cmd == "test_head_tear":
                res = self.trigger_head_tear()
                return ok(res)
            if cmd == "test_vattr_scenario":
                ch = str(payload.get("channel", "clear"))
                strength = int(max(0, min(255, int(payload.get("strength", 230)))))
                region = str(payload.get("region", "all"))
                self.vattr[:] = 0
                if ch != "clear":
                    ch_map = {"frost": 0, "soften": 1, "glue": 2, "damage": 3}
                    idx = ch_map.get(ch, 0)
                    y = self.rest_pos[:, 1]
                    if region == "upper":
                        mask = y > 0.18
                    elif region == "lower":
                        mask = y < 0.18
                    elif region == "band":
                        mask = (y > 0.16) & (y < 0.28)
                    else:
                        mask = np.ones(len(self.rest_pos), dtype=bool)
                    self.vattr[mask, idx] = strength
                    if ch == "glue" and 0 not in self.sticky_surfaces:
                        self.sticky_surfaces.append(0)
                        self.scene_dirty = True
                self.vattr_dirty = True
                return ok({"channel": ch, "strength": strength})
            if cmd == "test_unlock":
                tid = int(payload.get("tool", 5))
                if not (0 <= tid <= 18):
                    return err("range")
                if tid not in self.unlocked_tools:
                    self.unlocked_tools = sorted(set(self.unlocked_tools) | {tid})
                    self.scene_dirty = True
                self.pending_events.append(
                    EventRecord(7, 0xFF, tid, 0, (0.0, 0.3, 0.0), (0.0, 1.0, 0.0), 0.0, 0.0)
                )
                return ok({"unlocked": tid, "unlocked_tools": list(self.unlocked_tools)})
            if cmd == "test_reset_unlocks":
                self.settings["sandbox"] = False
                self.unlocked_tools = [0, 1, 2, 3, 4]
                self.scene_dirty = True
                return ok({"unlocked_tools": list(self.unlocked_tools)})
            if cmd == "test_busy":
                ms = int(max(120, min(3000, int(payload.get("ms", 420)))))
                detail = str(payload.get("detail", "Rebuilding CUDA graph (mock)"))
                self.busy_pending = (ms, detail)
                self.busy_until = time.monotonic() + ms / 1000.0
                return ok({"ms": ms, "detail": detail})
            if cmd == "test_marker":
                action = str(payload.get("action", "set"))
                if action == "clear":
                    self.emitters.clear()
                    self.active_ray = None
                    return ok({"cleared": True})
                mkind = int(payload.get("kind", 3))
                slot = int(payload.get("slot", 0))
                pt = np.asarray(payload.get("point", [-0.45, 0.24, 0.0]), dtype=np.float32)
                tgt = np.asarray(payload.get("target", [1.0, 0.0, 0.0]), dtype=np.float32)
                if mkind in (3, 4):
                    self.emitters[(mkind, slot)] = {"pos": pt, "dir": tgt}
                elif mkind == 5:
                    tool_id = int(payload.get("tool", 12 if slot == 0 else 13))
                    self.active_ray = {"tool": tool_id, "slot": slot, "hit": pt, "start": tgt}
                return ok({"kind": mkind, "slot": slot})
            if cmd == "test_face_scenario":
                bid = int(payload.get("body", 0))
                if payload.get("clear", False):
                    self.face_scenarios.pop(bid, None)
                    if bid == 0:
                        self._set_body_state(0, 0)
                        self.tear_progress = 0.0
                    else:
                        self._set_body_state(10, 1)
                    if payload.get("discontinuity", False):
                        self.discontinuity_next = True
                    return ok({"body": bid, "cleared": True})
                sc = self.face_scenarios.setdefault(bid, {})
                if "state" in payload:
                    st_val = int(payload["state"])
                    if not (0 <= st_val <= 10):
                        return err("range")
                    sc["state"] = st_val
                    self._set_body_state(st_val, bid)
                if "tear_progress" in payload:
                    sc["tear_progress"] = float(payload["tear_progress"])
                if "core_speed" in payload:
                    sc["core_speed"] = float(payload["core_speed"])
                if "grabbed" in payload:
                    sc["grabbed"] = bool(payload["grabbed"])
                if "torn_flag" in payload:
                    sc["torn_flag"] = bool(payload["torn_flag"])
                if "pose_active" in payload:
                    sc["pose_active"] = bool(payload["pose_active"])
                if "preset" in payload:
                    sc["preset"] = int(payload["preset"])
                if "deform" in payload:
                    sc["deform"] = str(payload["deform"])
                if payload.get("discontinuity", False):
                    self.discontinuity_next = True
                return ok({"body": bid, "scenario": dict(sc)})
            if cmd == "test_emit_event":
                ev_type = int(payload.get("type", 1))
                ev_body = int(payload.get("body", 0))
                ev_a = int(payload.get("a", 0))
                ev_b = int(payload.get("b", 0))
                ev_pos = payload.get("pos", [0.0, 0.25, 0.0])
                ev_vec = payload.get("vec", [0.0, 1.0, 0.0])
                ev_mag = float(payload.get("magnitude", 0.5))
                ev_param = float(payload.get("param", 1.0))
                self.pending_events.append(
                    EventRecord(
                        ev_type,
                        ev_body,
                        ev_a,
                        ev_b,
                        (float(ev_pos[0]), float(ev_pos[1]), float(ev_pos[2])),
                        (float(ev_vec[0]), float(ev_vec[1]), float(ev_vec[2])),
                        ev_mag,
                        ev_param,
                    )
                )
                return ok({"emitted": ev_type})
            if cmd == "test_feel_reel":
                action = str(payload.get("action", "moment"))
                if action == "stop":
                    self.feel_reel = None
                    self.feel_scale_override = None
                    return ok({"stopped": True})
                if action == "start":
                    # Continuous playback of all 5 iconic feel moments
                    res = self._start_feel_reel_moment("light_tap", sequence=True)
                    return ok(res)
                moment = str(payload.get("moment", "drop_slam"))
                if moment not in ("light_tap", "drop_slam", "hard_slam", "wall_hit", "prop_hit"):
                    return err("range")
                res = self._start_feel_reel_moment(moment, sequence=False)
                return ok(res)
            if cmd == "test_shutdown":
                return ok({"shutdown": True})
            return err("unknown")

        return err("unknown")

    def _start_feel_reel_moment(self, moment: str, *, sequence: bool = False) -> dict[str, Any]:
        """Stage a deterministic impact feel-reel moment with realistic approach, impact, and wobble.

        Each moment runs on a 40-tick (0.67 s) timeline at 60 Hz:
          ticks  0..11 : approach (high velocity / falling / flying toward surface -> anticipation & speed trail)
          tick  12     : exact impact instant (genuine Protocol v1 impact event + peak volume-preserving squash)
          ticks 13..39 : elastic rebound, damped wobble oscillations, and flinch -> dazed recovery
        """
        self.reset_world(keep_settings=True)
        self.feel_scale_override = None
        prop_id: int | None = None
        if moment == "light_tap":
            self.body_offset = np.array([0.0, 0.16, 0.0], dtype=np.float32)
            self.body_vel = np.array([0.0, -0.85, 0.0], dtype=np.float32)
            self.body_state = 0
        elif moment == "drop_slam":
            self.body_offset = np.array([0.0, 0.56, 0.0], dtype=np.float32)
            self.body_vel = np.array([0.0, -4.4, 0.0], dtype=np.float32)
            self.body_state = 8  # airborne
        elif moment == "hard_slam":
            self.body_offset = np.array([0.0, 0.72, 0.0], dtype=np.float32)
            self.body_vel = np.array([0.0, -7.6, 0.0], dtype=np.float32)
            self.body_state = 8  # airborne
        elif moment == "wall_hit":
            self.body_offset = np.array([-0.15, 0.34, 0.0], dtype=np.float32)
            self.body_vel = np.array([7.8, 0.25, 0.0], dtype=np.float32)
            self.body_state = 8  # airborne
        elif moment == "prop_hit":
            self.body_offset = np.array([-0.06, 0.0, 0.0], dtype=np.float32)
            self.body_vel = np.array([0.0, 0.0, 0.0], dtype=np.float32)
            self.body_state = 2  # lean alert
            prop_id = self.spawn_prop(
                kind=2,  # bowling_ball
                pos=[0.62, 0.22, 0.02],
                vel=[-5.0, 0.0, 0.0],
                held=False,
            )

        self.feel_reel = {
            "moment": moment,
            "tick": 0,
            "impact_tick": 12,
            "duration": 44,
            "sequence": sequence,
            "prop_id": prop_id,
        }
        self.discontinuity_next = True
        return {"moment": moment, "impact_tick": 12, "duration": 44, "prop_id": prop_id}

    def _step_feel_reel(self) -> bool:
        """Advance the active feel-reel moment by one 60 Hz tick. Returns True if reel owns physics."""
        fr = self.feel_reel
        if not fr:
            return False
        moment = str(fr["moment"])
        t = int(fr["tick"])
        imp_t = int(fr["impact_tick"])
        fr["tick"] = t + 1

        # Advance to next moment if running full sequence
        if t >= int(fr["duration"]):
            order = ["light_tap", "drop_slam", "hard_slam", "wall_hit", "prop_hit"]
            if fr["sequence"]:
                idx = order.index(moment)
                if idx + 1 < len(order):
                    self._start_feel_reel_moment(order[idx + 1], sequence=True)
                    return True
            self.feel_reel = None
            self.feel_scale_override = None
            return False

        self.feel_scale_override = None

        if moment in ("light_tap", "drop_slam", "hard_slam"):
            cfg = {
                "light_tap": {"h0": 0.16, "spd": 0.95, "imp": 0.24, "sy_min": 0.87, "reb": 0.035, "wob": 0.07, "daze": False},
                "drop_slam": {"h0": 0.56, "spd": 4.40, "imp": 4.60, "sy_min": 0.62, "reb": 0.11, "wob": 0.18, "daze": False},
                "hard_slam": {"h0": 0.72, "spd": 7.60, "imp": 11.80, "sy_min": 0.48, "reb": 0.15, "wob": 0.24, "daze": True},
            }[moment]
            if t < imp_t:
                u = t / float(imp_t)
                # Accelerating fall toward y = 0
                y = cfg["h0"] * (1.0 - u * u)
                vy = -cfg["spd"] * (0.4 + 0.6 * u)
                self.body_offset = np.array([0.0, max(0.015, y), 0.0], dtype=np.float32)
                self.body_vel = np.array([0.0, vy, 0.0], dtype=np.float32)
                # Slight vertical elongation during fast plummet
                stretch = 1.0 + (0.09 if moment == "hard_slam" else 0.05 if moment == "drop_slam" else 0.01) * u
                sxz = 1.0 / math.sqrt(stretch)
                self.feel_scale_override = (sxz, stretch, sxz)
                self.body_state = 8 if moment != "light_tap" else 0
            elif t == imp_t:
                self.body_offset = np.array([0.0, 0.0, 0.0], dtype=np.float32)
                self.body_vel = np.array([0.0, 0.0, 0.0], dtype=np.float32)
                sy = cfg["sy_min"]
                sxz = 1.0 / math.sqrt(sy)
                self.feel_scale_override = (sxz, sy, sxz)
                self.body_state = 3  # flinch
                self.pending_events.append(
                    EventRecord(
                        1,
                        0,
                        0x30000000,
                        0x10000000,
                        (0.0, 0.0, 0.0),
                        (0.0, 1.0, 0.0),
                        float(cfg["imp"]),
                        float(cfg["spd"]),
                    )
                )
            else:
                k = t - imp_t
                tau = k / 60.0
                # Peak squash lingers 2 ticks, then rebounds & oscillates with honest volume conservation
                squash_hold = math.exp(-k * 0.42)
                wob = cfg["wob"] * math.exp(-tau * 3.8) * math.sin(tau * 26.0)
                sy = max(0.45, 1.0 - (1.0 - cfg["sy_min"]) * squash_hold + wob)
                sxz = 1.0 / math.sqrt(sy)
                self.feel_scale_override = (sxz, sy, sxz)
                # Small parabolic rebound hop after squash release
                hop = cfg["reb"] * math.sin(min(math.pi, max(0.0, (k - 2) / 14.0) * math.pi)) if 2 <= k <= 16 else 0.0
                self.body_offset = np.array([0.0, hop, 0.0], dtype=np.float32)
                self.body_vel = np.array([0.0, 0.0, 0.0], dtype=np.float32)
                if k < 8:
                    self.body_state = 3  # flinch
                elif cfg["daze"] and k < 26:
                    self.body_state = 4  # dazed
                elif k < 30:
                    self.body_state = 5 if moment != "light_tap" else 0
                else:
                    self.body_state = 0

        elif moment == "wall_hit":
            # Fast rightward throw -> lateral pancake slam against right wall x = +1.2 -> rebound tumble
            wall_x = float(ROOM_MAX[0])
            contact_cx = wall_x - 0.14
            if t < imp_t:
                u = t / float(imp_t)
                x = -0.32 + (contact_cx - (-0.32)) * u
                y = 0.28 + 0.10 * math.sin(u * math.pi)
                self.body_offset = np.array([x, y, 0.0], dtype=np.float32)
                self.body_vel = np.array([7.8, 0.0, 0.0], dtype=np.float32)
                sx = 1.12
                syz = 1.0 / math.sqrt(sx)
                self.feel_scale_override = (sx, syz, syz)
                self.body_state = 8  # airborne
            elif t == imp_t:
                sx = 0.56
                syz = 1.0 / math.sqrt(sx)
                self.body_offset = np.array([wall_x - 0.095, 0.30, 0.0], dtype=np.float32)
                self.body_vel = np.array([0.0, 0.0, 0.0], dtype=np.float32)
                self.feel_scale_override = (sx, syz, syz)
                self.body_state = 3  # flinch
                self.pending_events.append(
                    EventRecord(
                        1,
                        0,
                        0x30000000,
                        0x10000003,  # plane 3 = right wall x = +1.2
                        (wall_x, 0.48, 0.0),
                        (-1.0, 0.0, 0.0),
                        9.4,
                        7.8,
                    )
                )
            else:
                k = t - imp_t
                tau = k / 60.0
                squash_hold = math.exp(-k * 0.45)
                wob = 0.20 * math.exp(-tau * 4.0) * math.sin(tau * 24.0)
                sx = max(0.52, 1.0 - 0.44 * squash_hold + wob)
                syz = 1.0 / math.sqrt(sx)
                self.feel_scale_override = (sx, syz, syz)
                rebound_u = min(1.0, k / 18.0)
                x = (wall_x - 0.11) - 0.54 * (1.0 - (1.0 - rebound_u) ** 2)
                y = max(0.0, 0.30 * (1.0 - rebound_u * rebound_u))
                self.body_offset = np.array([x, y, 0.0], dtype=np.float32)
                self.body_vel = np.array([-2.4 * (1.0 - rebound_u), 0.0, 0.0], dtype=np.float32)
                self.body_state = 3 if k < 6 else 4 if k < 26 else 5

        elif moment == "prop_hit":
            # Bowling ball flies left into standing Boop -> direct impact + prop_impact + deflection
            pid = fr.get("prop_id")
            ps = self.props_state.get(pid) if pid is not None else None
            if t < imp_t:
                u = t / float(imp_t)
                self.body_offset = np.array([-0.06, 0.0, 0.0], dtype=np.float32)
                self.body_vel = np.array([0.0, 0.0, 0.0], dtype=np.float32)
                self.body_state = 2  # lean/alert
                if ps is not None:
                    px = 0.62 - 0.45 * u
                    ps["pos"] = np.array([px, 0.22, 0.02], dtype=np.float32)
                    ps["vel"] = np.array([-5.0, 0.0, 0.0], dtype=np.float32)
            elif t == imp_t:
                self.body_offset = np.array([-0.09, 0.0, 0.0], dtype=np.float32)
                self.body_vel = np.array([-2.6, 0.4, 0.0], dtype=np.float32)
                sx = 0.72
                syz = 1.0 / math.sqrt(sx)
                self.feel_scale_override = (sx, syz, syz)
                self.body_state = 3  # flinch
                if ps is not None:
                    ps["pos"] = np.array([0.14, 0.22, 0.02], dtype=np.float32)
                    ps["vel"] = np.array([1.2, 0.3, 0.0], dtype=np.float32)
                pcode = 0x20000000 | (pid or 1)
                self.pending_events.append(
                    EventRecord(1, 0, 0x30000000, pcode, (0.04, 0.22, 0.02), (-1.0, 0.0, 0.0), 3.4, 5.0)
                )
                self.pending_events.append(
                    EventRecord(11, 0xFF, pcode, 0x30000000, (0.04, 0.22, 0.02), (1.0, 0.0, 0.0), 3.4, 5.0)
                )
            else:
                k = t - imp_t
                tau = k / 60.0
                squash_hold = math.exp(-k * 0.45)
                wob = 0.14 * math.exp(-tau * 4.5) * math.sin(tau * 22.0)
                sx = max(0.68, 1.0 - 0.28 * squash_hold + wob)
                syz = 1.0 / math.sqrt(sx)
                self.feel_scale_override = (sx, syz, syz)
                u = min(1.0, k / 18.0)
                self.body_offset = np.array([-0.09 - 0.26 * (1.0 - (1.0 - u) ** 2), 0.04 * math.sin(u * math.pi), 0.0], dtype=np.float32)
                self.body_vel = np.array([-1.2 * (1.0 - u), 0.0, 0.0], dtype=np.float32)
                self.body_state = 3 if k < 8 else 4 if k < 22 else 0
                if ps is not None:
                    ps["pos"] = np.array([0.14 + 0.28 * u, max(ps["radius"], 0.22 - 0.14 * u * u), 0.02], dtype=np.float32)
                    ps["vel"] = np.array([1.2 * (1.0 - u), 0.0, 0.0], dtype=np.float32)

        return True

    def step_tick(self) -> SnapshotMsg:
        t_start = time.perf_counter()
        self.frame += 1
        dt_tick = (1.0 / self.tick_hz) * float(self.settings["time_scale"])
        self.sim_time += dt_tick

        # Preset-dependent damping & squash feel
        preset = self.settings["preset"]
        wobble_freq = {0: 8.5, 1: 11.5, 2: 15.0, 3: 6.5}.get(preset, 11.5)
        wobble_decay = {0: 0.96, 1: 0.92, 2: 0.89, 3: 0.80}.get(preset, 0.92)
        grav = np.asarray(self._gravity_vec(), dtype=np.float32)

        reel_active = self._step_feel_reel()

        # Body translation (clamped cleanly inside room; springy bounce on walls/floor)
        if not reel_active and self.grab_vert is None and not self.pins:
            self.body_vel += grav * dt_tick * 0.45
            self.body_vel *= 0.965
            self.body_offset += self.body_vel * dt_tick
            # Keep feet on floor y = 0 and inside room walls
            if self.body_offset[1] < 0.0:
                if self.body_vel[1] < -0.3:
                    self.wobble_amp = min(0.055, self.wobble_amp + abs(float(self.body_vel[1])) * 0.015)
                    self.pending_events.append(
                        EventRecord(
                            1,
                            0,
                            0x30000000,
                            0x10000000,
                            (float(self.body_offset[0]), 0.0, float(self.body_offset[2])),
                            (0.0, 1.0, 0.0),
                            min(3.0, abs(float(self.body_vel[1])) * 0.4),
                            abs(float(self.body_vel[1])),
                        )
                    )
                self.body_offset[1] = 0.0
                self.body_vel[1] = -self.body_vel[1] * 0.35
                self.body_vel[0] *= 0.82
                self.body_vel[2] *= 0.82
            elif self.body_offset[1] > 1.05:
                self.body_offset[1] = 1.05
                self.body_vel[1] = -abs(self.body_vel[1]) * 0.35

            for axis, lim in ((0, 0.92), (2, 0.56)):
                if self.body_offset[axis] < -lim:
                    self.body_offset[axis] = -lim
                    self.body_vel[axis] = abs(self.body_vel[axis]) * 0.5
                elif self.body_offset[axis] > lim:
                    self.body_offset[axis] = lim
                    self.body_vel[axis] = -abs(self.body_vel[axis]) * 0.5
            if abs(float(self.body_offset[1])) < 0.005 and float(np.linalg.norm(self.body_vel)) < 0.12:
                if 0 not in self.face_scenarios or "state" not in self.face_scenarios[0]:
                    self.body_state = 0
        else:
            self.body_vel *= 0.8

        # Detached torn piece motion
        if self.torn:
            self.detached_vel += grav * dt_tick * 0.5
            self.detached_offset += self.detached_vel * dt_tick
            if self.detached_offset[1] < -0.17:
                self.detached_offset[1] = -0.17
                self.detached_vel[1] = -self.detached_vel[1] * 0.3
                self.detached_vel[0] *= 0.85
                self.detached_vel[2] *= 0.85
            self.detached_offset[0] = float(np.clip(self.detached_offset[0], -0.9, 0.95))
            self.detached_offset[2] = float(np.clip(self.detached_offset[2], -0.6, 0.6))

        # Breathing + squash-and-stretch wobble on full tet verts (for exact anchors!)
        self.wobble_phase += dt_tick * wobble_freq
        self.wobble_amp *= wobble_decay
        breath = 0.012 * math.sin(self.sim_time * 2.4)
        wobble = self.wobble_amp * math.sin(self.wobble_phase)
        sy = 1.0 + breath - wobble
        sxz = 1.0 / math.sqrt(max(0.6, sy))

        tv = self.asset["tet_verts"].copy()
        sc0 = self.face_scenarios.get(0, {})
        if self.feel_scale_override is not None:
            fsx, fsy, fsz = self.feel_scale_override
            tv[:, 0] *= fsx
            tv[:, 1] *= fsy
            tv[:, 2] *= fsz
        elif sc0.get("deform") and sc0["deform"] != "normal":
            tv = self._apply_deform_mode(tv, sc0["deform"])
        else:
            tv[:, 1] *= sy
            tv[:, 0] *= sxz
            tv[:, 2] *= sxz
        tv += self.body_offset[None, :]
        if reel_active:
            tv = np.clip(tv, ROOM_MIN[None, :], ROOM_MAX[None, :])

        # Local Gaussian grab deformation
        self.tear_progress = 0.0
        if self.grab_vert is not None and self.grab_vert < self.n_base_verts:
            anchor_rest = self.base_rest[self.grab_vert]
            cur_v = tv[self.asset["surf_vert_ids"][self.grab_vert]]
            delta = self.grab_target - cur_v
            dist_pull = float(np.linalg.norm(delta))
            self.tear_progress = min(1.2, dist_pull / 0.35)
            d2 = np.sum((self.asset["tet_verts"] - anchor_rest[None, :]) ** 2, axis=1)
            weights = np.exp(-d2 / (0.14 * 0.14)).astype(np.float32)
            tv += weights[:, None] * delta[None, :] * 0.85
            # Keep every vertex inside the room
            tv = np.clip(tv, ROOM_MIN[None, :], ROOM_MAX[None, :])

        # Local pin pull
        for _slot, (pvert, ptarget, _kind) in self.pins.items():
            if pvert < self.n_base_verts:
                anchor_rest = self.base_rest[pvert]
                cur_v = tv[self.asset["surf_vert_ids"][pvert]]
                delta = ptarget - cur_v
                d2 = np.sum((self.asset["tet_verts"] - anchor_rest[None, :]) ** 2, axis=1)
                weights = np.exp(-d2 / (0.10 * 0.10)).astype(np.float32)
                tv += weights[:, None] * delta[None, :] * 0.65

        if self.torn:
            tv[self.detached_tet_mask] += self.detached_offset[None, :]
        if self.head_detached:
            surf_ids = self.asset["surf_vert_ids"]
            head_tet_ids = surf_ids[self.head_vert_mask]
            tv[head_tet_ids] += self.head_detach_offset[None, :]
            # Also shift interior anchor tet vertices once so face anchors sit flush on the torn head
            anc_tv_ids = np.unique(self.asset["anchor_tet_verts"].reshape(-1))
            non_surf_anc = np.setdiff1d(anc_tv_ids, head_tet_ids)
            tv[non_surf_anc] += self.head_detach_offset[None, :]

        # Floor clamp
        tv[:, 1] = np.maximum(tv[:, 1], 0.0)
        self.cur_tet_verts = tv

        # Surface positions (base + any appended tear/precut vertices + optional second buddy)
        base_pos = tv[self.asset["surf_vert_ids"]]
        if len(self.extra_parents) > 0:
            ex_pos = base_pos[self.extra_parents] + self.extra_base_offsets
            if self.precut_mode and not self.precut_seam_broken:
                # Subtle +-0.7 mm stitch separation jitter within §8's 1.5 mm tolerance
                # so welded intact seam averaging is genuinely exercised on the client.
                jitter_x = 0.0007 * math.sin(self.sim_time * 3.1)
                jitter_y = 0.0005 * math.cos(self.sim_time * 2.3)
                ex_pos[:, 0] += jitter_x
                ex_pos[:, 1] += jitter_y
            if self.torn:
                ex_pos[self.extra_is_detached] += self.detached_offset[None, :]
            ex_pos[:, 1] = np.maximum(ex_pos[:, 1], 0.0)
            body0_surf = np.vstack([base_pos, ex_pos]).astype(np.float32)
        else:
            body0_surf = base_pos.astype(np.float32)

        anc0 = self._eval_anchors(tv)

        if self.second_body_on:
            tv2 = self.asset["tet_verts"].copy()
            sc1 = self.face_scenarios.get(1, {})
            if sc1.get("deform") and sc1["deform"] != "normal":
                tv2 = self._apply_deform_mode(tv2, sc1["deform"])
            else:
                b2 = 0.012 * math.sin(self.sim_time * 2.4 + 1.4)
                sy2 = 1.0 + b2
                sxz2 = 1.0 / math.sqrt(max(0.6, sy2))
                tv2[:, 1] *= sy2
                tv2[:, 0] *= sxz2
                tv2[:, 2] *= sxz2
            tv2 += self.body2_offset[None, :]
            tv2[:, 1] = np.maximum(tv2[:, 1], 0.0)
            body1_surf = tv2[self.asset["surf_vert_ids"]].astype(np.float32)
            anc1 = self._eval_anchors(tv2)
            self.cur_surf_pos = np.vstack([body0_surf, body1_surf]).astype(np.float32)
            self.cur_anchors = np.vstack([anc0, anc1]).astype(np.float32)
        else:
            self.cur_surf_pos = body0_surf
            self.cur_anchors = anc0

        self.frame_history.append((self.frame, self.cur_surf_pos.copy()))

        # Update props
        prop_records: list[PropRecord] = []
        for pid, ps in self.props_state.items():
            if not ps["held"] and not (reel_active and self.feel_reel and self.feel_reel.get("prop_id") == pid):
                ps["vel"] += grav * dt_tick
                ps["pos"] += ps["vel"] * dt_tick
                r = ps["radius"]
                if ps["pos"][1] < r:
                    if ps["vel"][1] < -0.35:
                        self.pending_events.append(
                            EventRecord(
                                11,
                                0xFF,
                                0x20000000 | pid,
                                0x10000000,
                                (float(ps["pos"][0]), 0.0, float(ps["pos"][2])),
                                (0.0, 1.0, 0.0),
                                min(2.0, abs(float(ps["vel"][1])) * 0.25),
                                abs(float(ps["vel"][1])),
                            )
                        )
                    ps["pos"][1] = r
                    ps["vel"][1] = -ps["vel"][1] * 0.55
                    ps["vel"][0] *= 0.92
                    ps["vel"][2] *= 0.92
                for axis, lo, hi in ((0, ROOM_MIN[0] + r, ROOM_MAX[0] - r), (2, ROOM_MIN[2] + r, ROOM_MAX[2] - r)):
                    if ps["pos"][axis] < lo:
                        ps["pos"][axis] = lo
                        ps["vel"][axis] = abs(ps["vel"][axis]) * 0.6
                    elif ps["pos"][axis] > hi:
                        ps["pos"][axis] = hi
                        ps["vel"][axis] = -abs(ps["vel"][axis]) * 0.6
            pflags = (PROP_FLAG_HELD if ps["held"] else 0) | (PROP_FLAG_NEW if ps["new"] else 0)
            ps["new"] = False
            prop_records.append(
                PropRecord(
                    prop=pid,
                    kind=ps["kind"],
                    flags=pflags,
                    pos=(float(ps["pos"][0]), float(ps["pos"][1]), float(ps["pos"][2])),
                    quat=(
                        float(ps["quat"][0]),
                        float(ps["quat"][1]),
                        float(ps["quat"][2]),
                        float(ps["quat"][3]),
                    ),
                )
            )

        # Markers
        marker_records: list[MarkerRecord] = []
        if self.grab_vert is not None and self.grab_vert < len(self.cur_surf_pos):
            gp = self.cur_surf_pos[self.grab_vert]
            marker_records.append(
                MarkerRecord(
                    slot=0,
                    kind=1,
                    point=(float(gp[0]), float(gp[1]), float(gp[2])),
                    target=(float(self.grab_target[0]), float(self.grab_target[1]), float(self.grab_target[2])),
                )
            )
        for slot, (pvert, ptarget, kind) in self.pins.items():
            if pvert < len(self.cur_surf_pos):
                pp = self.cur_surf_pos[pvert]
                marker_records.append(
                    MarkerRecord(
                        slot=slot,
                        kind=kind,
                        point=(float(pp[0]), float(pp[1]), float(pp[2])),
                        target=(float(ptarget[0]), float(ptarget[1]), float(ptarget[2])),
                    )
                )
        for (mkind, slot), em in self.emitters.items():
            ep = em["pos"]
            ed = em["dir"]
            marker_records.append(
                MarkerRecord(
                    slot=slot,
                    kind=mkind,
                    point=(float(ep[0]), float(ep[1]), float(ep[2])),
                    target=(float(ed[0]), float(ed[1]), float(ed[2])),
                )
            )
        if self.active_ray is not None:
            rh = self.active_ray["hit"]
            rs = self.active_ray["start"]
            marker_records.append(
                MarkerRecord(
                    slot=int(self.active_ray["slot"]),
                    kind=5,
                    point=(float(rh[0]), float(rh[1]), float(rh[2])),
                    target=(float(rs[0]), float(rs[1]), float(rs[2])),
                )
            )

        # Body records (with optional test_face_scenario overrides)
        sc0 = self.face_scenarios.get(0, {})
        b0_grabbed = sc0["grabbed"] if "grabbed" in sc0 else (self.grab_vert is not None)
        b0_torn = sc0["torn_flag"] if "torn_flag" in sc0 else self.torn
        b0_pose = sc0["pose_active"] if "pose_active" in sc0 else self.pose_on
        b0_flags = (
            (BODY_FLAG_GRABBED if b0_grabbed else 0)
            | (BODY_FLAG_TORN if b0_torn else 0)
            | (BODY_FLAG_SUPPORT if self.body_offset[1] < 0.02 else 0)
            | (BODY_FLAG_POSE_ACTIVE if b0_pose else 0)
        )
        body0_rec = BodyRecord(
            body=0,
            state=int(sc0.get("state", self.body_state)),
            preset=int(sc0.get("preset", self.settings["preset"])),
            flags=b0_flags,
            tear_progress=float(sc0.get("tear_progress", self.tear_progress)),
            core_speed=float(sc0.get("core_speed", float(np.linalg.norm(self.body_vel)))),
            n_pieces=2 if self.torn else 1,
            core_piece=0,
        )
        body_records = [body0_rec]
        if self.second_body_on:
            sc1 = self.face_scenarios.get(1, {})
            b1_flags = (
                (BODY_FLAG_GRABBED if sc1.get("grabbed", False) else 0)
                | (BODY_FLAG_TORN if sc1.get("torn_flag", False) else 0)
                | BODY_FLAG_SUPPORT
                | (BODY_FLAG_POSE_ACTIVE if sc1.get("pose_active", True) else 0)
            )
            body_records.append(
                BodyRecord(
                    body=1,
                    state=int(sc1.get("state", self.body2_state)),
                    preset=int(sc1.get("preset", self.body2_preset)),
                    flags=b1_flags,
                    tear_progress=float(sc1.get("tear_progress", 0.0)),
                    core_speed=float(sc1.get("core_speed", 0.0)),
                    n_pieces=1,
                    core_piece=10,
                )
            )

        sflags = 0
        if self.position_encoding == "u16":
            sflags |= SNAP_FLAG_U16_POS
        if self.rollback_next:
            sflags |= SNAP_FLAG_ROLLBACK
            self.rollback_next = False
        if self.discontinuity_next:
            sflags |= SNAP_FLAG_DISCONTINUITY
            self.discontinuity_next = False

        events = self.pending_events
        self.pending_events = []
        frame_ms = (time.perf_counter() - t_start) * 1000.0
        return SnapshotMsg(
            frame=self.frame,
            topo_epoch=self.topo_epoch,
            last_input_seq=self.last_input_seq,
            sim_time=self.sim_time,
            server_time=time.monotonic() - self.t0_mono,
            time_scale=float(self.settings["time_scale"]),
            frame_ms=frame_ms,
            gravity=self._gravity_vec(),
            substeps=self.substeps_per_frame,
            bodies=body_records,
            pos=self.cur_surf_pos,
            anchors=self.cur_anchors,
            props=prop_records,
            markers=marker_records,
            events=events,
            flags=sflags,
        )


class MockServerApp:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.client_dir = Path(args.client_dir).resolve()
        self.pid_file = None if args.no_pid_file else (REPO_ROOT / "runs" / "server.json")
        self.port = _choose_port(args.port, self.pid_file)
        self.sim = MockSim(
            seed=args.seed,
            test_commands=args.test_commands,
            position_encoding=args.position_encoding,
        )
        self.phase = "loading" if args.loading_ms > 0 else "ready"
        self.progress = 0.0 if args.loading_ms > 0 else 1.0
        self.detail = "Compiling kernels (mock)" if args.loading_ms > 0 else "Ready"
        self.active_ws: web.WebSocketResponse | None = None
        self.shutdown_event = asyncio.Event()
        self.cmdlog_path = self._open_cmdlog()

    def _open_cmdlog(self) -> Path:
        sess_dir = REPO_ROOT / "runs" / "sessions"
        sess_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        p = sess_dir / f"{stamp}-mock-{os.getpid()}.cmdlog"
        first = {
            "seed": self.sim.seed,
            "settings": self.sim.settings,
            "build": self.sim.build,
        }
        p.write_text(json.dumps(first) + "\n", encoding="utf-8")
        return p

    def _log_cmd(self, record: dict[str, Any]) -> None:
        try:
            with self.cmdlog_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except OSError:
            pass

    def _check_host(self, request: web.Request) -> bool:
        host = (request.headers.get("Host") or "").strip().lower()
        return host in (f"localhost:{self.port}", f"127.0.0.1:{self.port}")

    def _check_origin(self, request: web.Request) -> bool:
        origin = request.headers.get("Origin")
        if origin is None:
            return bool(self.args.allow_no_origin)
        origin = origin.strip().lower()
        if origin == "null":
            return False
        return origin in (f"http://localhost:{self.port}", f"http://127.0.0.1:{self.port}")

    async def handle_healthz(self, request: web.Request) -> web.Response:
        if not self._check_host(request):
            return web.Response(status=403, text="Forbidden Host")
        return web.json_response(
            {
                "status": "ok",
                "phase": self.phase,
                "progress": round(self.progress, 3),
                "detail": self.detail,
                "pid": os.getpid(),
                "port": self.port,
                "protocol": 1,
                "build": self.sim.build,
            },
            headers={"Cache-Control": "no-cache"},
        )

    async def handle_static(self, request: web.Request) -> web.StreamResponse:
        if not self._check_host(request):
            return web.Response(status=403, text="Forbidden Host")
        rel = request.match_info.get("tail", "").lstrip("/")
        if not rel:
            rel = "index.html"
        # Reject directory traversal and symlinks (§1.1)
        candidate = self.client_dir
        for part in Path(rel).parts:
            if part in ("", ".", ".."):
                return web.Response(status=403, text="Forbidden")
            candidate = candidate / part
            if candidate.is_symlink():
                return web.Response(status=403, text="Symlinks forbidden")
        resolved = candidate.resolve()
        if not str(resolved).startswith(str(self.client_dir)):
            return web.Response(status=403, text="Forbidden")
        if not resolved.is_file():
            return web.Response(status=404, text="Not Found")

        ctype, _ = mimetypes.guess_type(str(resolved))
        if resolved.suffix in (".js", ".mjs"):
            ctype = "application/javascript"
        elif resolved.suffix == ".css":
            ctype = "text/css"
        elif resolved.suffix == ".html":
            ctype = "text/html"
        elif not ctype:
            ctype = "application/octet-stream"
        return web.Response(
            body=resolved.read_bytes(),
            content_type=ctype,
            headers={"Cache-Control": "no-cache"},
        )

    async def handle_ws(self, request: web.Request) -> web.StreamResponse:
        if not self._check_host(request) or not self._check_origin(request):
            return web.Response(status=403, text="Forbidden Host or Origin")

        ws = web.WebSocketResponse(max_msg_size=MAX_CLIENT_MSG_BYTES + 1024)
        await ws.prepare(request)

        # Replace previous controlling client with code 4001 (§1.1, §1.6)
        if self.active_ws is not None and not self.active_ws.closed:
            await self.active_ws.close(code=CLOSE_REPLACED, message=b"Replaced")
        self.active_ws = ws
        self._log_cmd({"tick": self.sim.frame, "event": "connect"})

        # Connect sequence (§1.6): HELLO -> STATUS -> (when ready) SCENE, TOPOLOGY, VERTEX_ATTR
        await ws.send_bytes(pack_json(MSG_HELLO, self.sim.hello_payload()))
        if self.phase != "ready":
            await ws.send_bytes(
                pack_json(
                    MSG_STATUS,
                    {"phase": self.phase, "progress": self.progress, "detail": self.detail},
                )
            )
        else:
            await self._send_ready_burst(ws)

        msg_times: collections.deque[float] = collections.deque()
        try:
            async for msg in ws:
                if msg.type != WSMsgType.BINARY:
                    await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                    break
                raw = msg.data
                now = time.monotonic()
                msg_times.append(now)
                while msg_times and now - msg_times[0] > 1.0:
                    msg_times.popleft()
                if len(raw) > MAX_CLIENT_MSG_BYTES or len(msg_times) > MAX_CLIENT_MSG_PER_SEC:
                    await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                    break
                try:
                    _, mtype, _ = unpack_header(raw)
                except VersionMismatchError:
                    await ws.close(code=CLOSE_VERSION)
                    break
                except ProtocolError:
                    await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                    break

                if mtype == MSG_INPUT:
                    if len(raw) < MIN_INPUT_BYTES:
                        await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                        break
                    inp = unpack_input(raw)
                    self.sim.apply_input(inp)
                    self._log_cmd(
                        {
                            "tick": self.sim.frame,
                            "type": "INPUT",
                            "seq": inp.seq,
                            "buttons": inp.buttons,
                            "modifiers": inp.modifiers,
                            "tool": inp.tool,
                        }
                    )
                elif mtype == MSG_COMMAND:
                    try:
                        cmd = unpack_command(raw)
                    except ProtocolError:
                        await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                        break
                    self._log_cmd(
                        {"tick": self.sim.frame, "type": "COMMAND", "seq": cmd.seq, "payload": cmd.payload}
                    )
                    reply = self.sim.apply_command(cmd.seq, cmd.payload)
                    stepped = getattr(self.sim, "_last_stepped_snaps", None)
                    if stepped:
                        self.sim._last_stepped_snaps = None
                        for st_snap in stepped:
                            await self._send_tick_messages(ws, st_snap)
                    await ws.send_bytes(pack_json(MSG_REPLY, reply))
                    if reply.get("ok") and cmd.payload.get("cmd") == "test_shutdown":
                        self.shutdown_event.set()
                        break
                else:
                    await ws.close(code=CLOSE_LIMIT_OR_MALFORMED)
                    break
        finally:
            if self.active_ws is ws:
                self.active_ws = None
                self.sim.grab_vert = None
                self.sim.prev_buttons = 0
                if self.sim.held_prop_id is not None and self.sim.held_prop_id in self.sim.props_state:
                    self.sim.props_state[self.sim.held_prop_id]["held"] = False
                    self.sim.props_state[self.sim.held_prop_id]["vel"][:] = 0
                    self.sim.held_prop_id = None
                self._log_cmd({"tick": self.sim.frame, "event": "disconnect_pause"})
        return ws

    async def _send_ready_burst(self, ws: web.WebSocketResponse) -> None:
        await ws.send_bytes(pack_json(MSG_STATUS, {"phase": "ready", "progress": 1.0, "detail": "Ready"}))
        await ws.send_bytes(pack_json(MSG_SCENE, self.sim.scene_payload()))
        await ws.send_bytes(pack_topology(self.sim.topology_msg(flags=TOPO_FLAG_RESYNC)))
        await ws.send_bytes(pack_vertex_attr(self.sim.vertex_attr_msg()))

    async def _send_tick_messages(self, ws: web.WebSocketResponse, snap: SnapshotMsg) -> None:
        # §1.4 rule 1 ordering: SCENE -> TOPOLOGY/TOPO_DIFF -> VERTEX_ATTR -> SNAPSHOT
        if self.sim.scene_dirty:
            self.sim.scene_dirty = False
            await ws.send_bytes(pack_json(MSG_SCENE, self.sim.scene_payload()))
        if self.sim.topo_full_dirty:
            self.sim.topo_full_dirty = False
            self.sim.topo_diff_pending = None
            await ws.send_bytes(pack_topology(self.sim.topology_msg()))
        elif self.sim.topo_diff_pending is not None:
            diff = self.sim.topo_diff_pending
            self.sim.topo_diff_pending = None
            await ws.send_bytes(pack_topo_diff(diff))
        if self.sim.vattr_dirty:
            self.sim.vattr_dirty = False
            await ws.send_bytes(pack_vertex_attr(self.sim.vertex_attr_msg()))

        await ws.send_bytes(pack_snapshot(snap, quant=DEFAULT_QUANT))

    async def sim_loop(self) -> None:
        # Simulated loading phase
        if self.args.loading_ms > 0:
            steps = max(2, self.args.loading_ms // 80)
            for i in range(1, steps + 1):
                if self.shutdown_event.is_set():
                    return
                await asyncio.sleep(self.args.loading_ms / 1000.0 / steps)
                self.progress = min(0.99, i / float(steps))
                self.detail = "Compiling kernels (mock)"
                if self.active_ws and not self.active_ws.closed:
                    try:
                        await self.active_ws.send_bytes(
                            pack_json(
                                MSG_STATUS,
                                {"phase": "loading", "progress": self.progress, "detail": self.detail},
                            )
                        )
                    except Exception:
                        pass
            self.phase = "ready"
            self.progress = 1.0
            self.detail = "Ready"
            if self.active_ws and not self.active_ws.closed:
                try:
                    await self._send_ready_burst(self.active_ws)
                except Exception:
                    pass

        tick_period = 1.0 / self.sim.tick_hz
        last_stats_t = time.monotonic()
        while not self.shutdown_event.is_set():
            t0 = time.monotonic()
            ws = self.active_ws
            if ws is not None and not ws.closed and self.sim.busy_pending is not None:
                ms, detail = self.sim.busy_pending
                self.sim.busy_pending = None
                try:
                    await ws.send_bytes(
                        pack_json(
                            MSG_STATUS,
                            {"phase": "busy", "detail": detail, "expected_ms": ms},
                        )
                    )
                except Exception:
                    pass
                await asyncio.sleep(ms / 1000.0)
                self.sim.busy_until = 0.0
                if ws is not None and not ws.closed:
                    try:
                        await ws.send_bytes(
                            pack_json(
                                MSG_STATUS,
                                {"phase": "ready", "progress": 1.0, "detail": "Ready"},
                            )
                        )
                    except Exception:
                        pass
                continue
            if ws is not None and not ws.closed and not self.sim.paused:
                snap = self.sim.step_tick()
                try:
                    await self._send_tick_messages(ws, snap)

                    if self.sim.settings.get("debug") and (t0 - last_stats_t) >= 0.25:
                        last_stats_t = t0
                        await ws.send_bytes(
                            pack_json(
                                MSG_STATS,
                                {
                                    "frame_ms_p50": round(snap.frame_ms, 2),
                                    "frame_ms_p99": round(snap.frame_ms * 1.4, 2),
                                    "hitches": 0,
                                    "rollbacks": self.sim.rollback_count,
                                    "rollback_causes": {},
                                    "i_self": 0,
                                    "k_iters": 15,
                                    "k_burst_ticks": 0,
                                    "n_pieces": 2 if self.sim.torn else 1,
                                    "contact_pairs": 48,
                                    "dat_refreshes": 0,
                                    "overflows": 0,
                                    "grace_pairs": 0,
                                    "gpu_mem_mb": 0.0,
                                    "host_rss_mb": 64.0,
                                    "metrics_ms": 0.05,
                                },
                            )
                        )
                    if self.sim.metrics_every > 0 and self.sim.frame % self.sim.metrics_every == 0:
                        await ws.send_bytes(
                            pack_json(
                                MSG_METRICS,
                                {
                                    "frame": snap.frame,
                                    "sim_time": snap.sim_time,
                                    "frame_ms": snap.frame_ms,
                                    "metrics_ms": 0.05,
                                    "i_self": 0,
                                    "i_self_grace": 0,
                                    "depth_mm": 0.0,
                                    "depth_prop_mm": 0.0,
                                    "inverted": 0,
                                    "volume_ratio": [1.0],
                                    "upright": [True],
                                    "head_height": [0.34],
                                    "ke": [0.01],
                                    "ke_props": {},
                                    "max_speed": float(np.linalg.norm(self.sim.body_vel)),
                                    "tear_progress": float(self.sim.tear_progress),
                                    "seam_gap_max_mm": 0.0,
                                    "grace_pairs": 0,
                                    "grace_s_min_mm": 0.0,
                                    "n_pieces": 2 if self.sim.torn else 1,
                                    "contact_rows": 0,
                                    "contact_pairs": 48,
                                    "k_iters": 15,
                                    "rollbacks": self.sim.rollback_count,
                                    "nan": False,
                                    "step_ratio": 1.0,
                                    "host_rss_mb": 64.0,
                                    "gpu_mem_mb": 0.0,
                                },
                            )
                        )
                except Exception:
                    pass
            elapsed = time.monotonic() - t0
            await asyncio.sleep(max(0.001, tick_period - elapsed))

    def write_pid_file(self) -> None:
        if not self.pid_file:
            return
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        self.pid_file.write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "port": self.port,
                    "started": datetime.now(timezone.utc).isoformat(),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    def remove_pid_file(self) -> None:
        if not self.pid_file or not self.pid_file.exists():
            return
        try:
            info = json.loads(self.pid_file.read_text(encoding="utf-8"))
            if int(info.get("pid", 0)) == os.getpid():
                self.pid_file.unlink(missing_ok=True)
        except Exception:
            pass

    async def run(self) -> None:
        app = web.Application()
        app.router.add_get("/healthz", self.handle_healthz)
        app.router.add_get("/ws", self.handle_ws)
        app.router.add_get("/", self.handle_static)
        app.router.add_get("/{tail:.*}", self.handle_static)

        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", self.port)
        await site.start()
        self.write_pid_file()
        print(f"MOCK_SERVER_READY http://127.0.0.1:{self.port}/ pid={os.getpid()}", flush=True)

        loop_task = asyncio.create_task(self.sim_loop())
        try:
            await self.shutdown_event.wait()
        finally:
            self.shutdown_event.set()
            loop_task.cancel()
            try:
                await loop_task
            except asyncio.CancelledError:
                pass
            if self.active_ws and not self.active_ws.closed:
                await self.active_ws.close()
            await runner.cleanup()
            self.remove_pid_file()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Squishy Studio CPU-only protocol v1 mock server")
    ap.add_argument("--port", type=int, default=0, help="Port to bind on 127.0.0.1 (default: §1.1 rule)")
    ap.add_argument("--pace", choices=("wall", "free", "step"), default="wall")
    ap.add_argument("--test-commands", action="store_true", help="Enable test_* protocol commands")
    ap.add_argument("--allow-no-origin", action="store_true", help="Allow WS without Origin header")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--client-dir", default=str(REPO_ROOT / "client"))
    ap.add_argument("--loading-ms", type=int, default=250, help="Simulated loading phase duration in ms")
    ap.add_argument("--position-encoding", choices=("f32", "u16"), default="f32")
    ap.add_argument("--no-pid-file", action="store_true", help="Do not touch runs/server.json")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = MockServerApp(args)

    def _handle_sig(_sig: int, _frame: Any) -> None:
        server.shutdown_event.set()

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
