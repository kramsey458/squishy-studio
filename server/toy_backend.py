"""CPU-only clustered shape-matching stand-in backend (``ToyBackend``).

Runs honest, real-time soft-body physics on Boop's real 3,004-vertex
tetrahedral mesh (``assets/boop/boop.npz``) in pure NumPy, holding 60 Hz on a
single CPU core with large headroom.

Explicitly labelled as a stand-in in ``HELLO`` and ``/healthz``
(``backend: "toy-cpu"``, ``backend_standin: true``) so toy measurements are
never mistaken for the real CUDA NeDO solver.

Tearing is disabled (``tearing: "none"``), so ``blade`` (15) and ``heal`` (17)
are omitted from ``HELLO.tools`` per ``docs/PROTOCOL.md`` §2.1. Every other
tool (grab, throw, shift-anchor, poke, pin, ball, crate, bowling ball, bat,
gravity flip, zero-g, slow-motion, fan, vortex, freeze ray, soften ray, sticky
planes, shockwave, second body) is simulated physically.
"""
from __future__ import annotations

import collections
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .backend import (
    BackendCapabilities,
    BackendSceneState,
    BusyCallback,
    ButtonEdges,
    CommandOutcome,
    PhysicsBackend,
    PickFrame,
    ProgressCallback,
    PropPose,
    TickOutput,
    ValidatedInput,
)
from .protocol import (
    ALL_PRESETS,
    ALL_TOOLS,
    ANCHOR_ORDER,
    BODY_FLAG_GRABBED,
    BODY_FLAG_POSE_ACTIVE,
    BODY_FLAG_SUPPORT,
    DEFAULT_QUANT_MAX,
    DEFAULT_QUANT_MIN,
    DEFAULT_ROOM_MAX,
    DEFAULT_ROOM_MIN,
    EV_IMPACT,
    EV_PROP_IMPACT,
    EV_PROP_REMOVE,
    EV_PROP_SPAWN,
    EV_ROLLBACK,
    EV_STATE,
    EV_TOOL,
    MARKER_ANCHOR,
    MARKER_FAN,
    MARKER_GRAB,
    MARKER_PIN,
    MARKER_RAY_HIT,
    MARKER_VORTEX,
    MOD_SHIFT,
    PROP_FLAG_ASLEEP,
    PROP_FLAG_HELD,
    PROP_FLAG_NEW,
    STATE_AIRBORNE,
    STATE_DAZED,
    STATE_FLINCH,
    STATE_FROZEN,
    STATE_GET_UP,
    STATE_HELD,
    STATE_IDLE,
    STATE_LIMP,
    BodyRecord,
    EventRecord,
    MarkerRecord,
    PropRecord,
    TopologyMsg,
    VertexAttrMsg,
    plane_party,
    prop_party,
    soft_party,
)

# Tools genuinely supported by ToyBackend (tearing="none" -> omits 15 blade, 17 heal)
TOY_UNSUPPORTED_TOOLS = frozenset({15, 17})
TOY_TOOLS: tuple[dict[str, Any], ...] = tuple(
    t for t in ALL_TOOLS if int(t["id"]) not in TOY_UNSUPPORTED_TOOLS
)

# Material preset dynamics parameters (matching §9 character)
_PRESET_PARAMS: dict[int, dict[str, float]] = {
    # 0 Jelly: wobbly, big squash, lively bounce
    0: {
        "stiffness": 0.42,
        "global_blend": 0.32,
        "damping": 0.995,
        "restitution": 0.48,
        "friction": 0.52,
        "tear_stretch": 2.2,
        "pose_gain": 0.14,
    },
    # 1 Gummy (default): chewy, responsive, soft rebound
    1: {
        "stiffness": 0.60,
        "global_blend": 0.42,
        "damping": 0.992,
        "restitution": 0.38,
        "friction": 0.65,
        "tear_stretch": 2.8,
        "pose_gain": 0.20,
    },
    # 2 Rubber: crisp bounce, firm shape retention
    2: {
        "stiffness": 0.80,
        "global_blend": 0.52,
        "damping": 0.995,
        "restitution": 0.68,
        "friction": 0.74,
        "tear_stretch": 2.5,
        "pose_gain": 0.26,
    },
    # 3 Dough: heavy, sluggish, high damping, low bounce
    3: {
        "stiffness": 0.64,
        "global_blend": 0.38,
        "damping": 0.975,
        "restitution": 0.10,
        "friction": 0.82,
        "tear_stretch": 1.8,
        "pose_gain": 0.18,
    },
}

_PROP_DEFAULTS: dict[int, dict[str, Any]] = {
    0: {  # ball
        "shape": "sphere",
        "size": (0.065, 0.0, 0.0),
        "round": 0.0,
        "colour": "#ff6b57",
        "mass": 0.65,
        "restitution": 0.78,
        "friction": 0.45,
    },
    1: {  # crate
        "shape": "box",
        "size": (0.085, 0.085, 0.085),
        "round": 0.015,
        "colour": "#df9b55",
        "mass": 1.6,
        "restitution": 0.30,
        "friction": 0.72,
    },
    2: {  # bowling_ball
        "shape": "sphere",
        "size": (0.095, 0.0, 0.0),
        "round": 0.0,
        "colour": "#2e3c54",
        "mass": 4.8,
        "restitution": 0.36,
        "friction": 0.55,
    },
    3: {  # bat (capsule along local +Y)
        "shape": "capsule",
        "size": (0.028, 0.145, 0.0),
        "round": 0.0,
        "colour": "#6366f1",
        "mass": 2.2,
        "restitution": 0.45,
        "friction": 0.50,
    },
    4: {  # test prop fallback
        "shape": "sphere",
        "size": (0.065, 0.0, 0.0),
        "round": 0.0,
        "colour": "#38bdf8",
        "mass": 1.0,
        "restitution": 0.50,
        "friction": 0.55,
    },
}


def _quat_to_mat3(q: tuple[float, float, float, float] | np.ndarray) -> np.ndarray:
    """Convert unit quaternion (x, y, z, w) to 3x3 rotation matrix."""
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-8:
        return np.eye(3, dtype=np.float32)
    x, y, z, w = x / n, y / n, z / n, w / n
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array(
        [
            [1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy)],
            [2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx)],
            [2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy)],
        ],
        dtype=np.float32,
    )


def _quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = float(a[0]), float(a[1]), float(a[2]), float(a[3])
    bx, by, bz, bw = float(b[0]), float(b[1]), float(b[2]), float(b[3])
    out = np.array(
        [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ],
        dtype=np.float32,
    )
    n = float(np.linalg.norm(out))
    return out / n if n > 1e-8 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)


def _integrate_quat(q: np.ndarray, omega: np.ndarray, dt: float) -> np.ndarray:
    speed = float(np.linalg.norm(omega))
    if speed < 1e-6:
        return q
    half_angle = 0.5 * speed * dt
    s = math.sin(half_angle) / speed
    dq = np.array([omega[0] * s, omega[1] * s, omega[2] * s, math.cos(half_angle)], dtype=np.float32)
    return _quat_mul(dq, q)


def _rotation_align_up(R_cur: np.ndarray, target_up: np.ndarray) -> np.ndarray:
    """Build an upright rotation whose +Y aligns with ``target_up`` preserving yaw."""
    ux, uy, uz = float(target_up[0]), float(target_up[1]), float(target_up[2])
    un = math.sqrt(ux * ux + uy * uy + uz * uz)
    if un < 1e-6:
        ux, uy, uz = 0.0, 1.0, 0.0
    else:
        ux, uy, uz = ux / un, uy / un, uz / un

    fx, fy, fz = float(R_cur[0, 2]), float(R_cur[1, 2]), float(R_cur[2, 2])
    dot = fx * ux + fy * uy + fz * uz
    fx, fy, fz = fx - dot * ux, fy - dot * uy, fz - dot * uz
    fn = math.sqrt(fx * fx + fy * fy + fz * fz)
    if fn < 1e-4:
        ax, ay, az = (1.0, 0.0, 0.0) if abs(uz) > 0.9 else (0.0, 0.0, 1.0)
        d2 = ax * ux + ay * uy + az * uz
        fx, fy, fz = ax - d2 * ux, ay - d2 * uy, az - d2 * uz
        fn = math.sqrt(fx * fx + fy * fy + fz * fz)
    fx, fy, fz = fx / max(1e-6, fn), fy / max(1e-6, fn), fz / max(1e-6, fn)

    # right = up x fwd
    rx = uy * fz - uz * fy
    ry = uz * fx - ux * fz
    rz = ux * fy - uy * fx
    rn = math.sqrt(rx * rx + ry * ry + rz * rz)
    rx, ry, rz = rx / max(1e-6, rn), ry / max(1e-6, rn), rz / max(1e-6, rn)

    # fwd = right x up
    fx = ry * uz - rz * uy
    fy = rz * ux - rx * uz
    fz = rx * uy - ry * ux
    return np.array(
        [[rx, ux, fx], [ry, uy, fy], [rz, uz, fz]],
        dtype=np.float32,
    )


def _tet_signed_volumes(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    a = verts[tets[:, 0]]
    b = verts[tets[:, 1]] - a
    c = verts[tets[:, 2]] - a
    d = verts[tets[:, 3]] - a
    return np.einsum("ij,ij->i", np.cross(b, c), d) / 6.0


@dataclass(slots=True)
class _BoopAsset:
    tet_verts: np.ndarray  # (3004, 3) float32
    tets: np.ndarray  # (12660, 4) int32
    tet_part: np.ndarray  # (12660,) int32
    surf_vert_ids: np.ndarray  # (1528,) int32 (indices into tet_verts)
    global_to_surf: np.ndarray  # (3004,) int32 (-1 if interior)
    surf_tris: np.ndarray  # (3052, 3) uint32 (compact surface indices)
    surf_rest: np.ndarray  # (1528, 3) float32
    surf_part: np.ndarray  # (1528,) uint8
    surf_edges: np.ndarray  # (E, 2) int32 (compact surface indices)
    surf_edge_rest_len: np.ndarray  # (E,) float32
    part_names: list[str]
    vertex_sets: dict[str, list[int]]  # tet vertex indices
    anchor_tet_verts: np.ndarray  # (10, 4) int32
    anchor_bary: np.ndarray  # (10, 4) float32
    vert_mass: np.ndarray  # (3004,) float32
    total_mass: float
    rest_volume: float
    rest_head_y: float

    # Precomputed clustered shape-matching tables (K = 8: 7 part clusters + 1 global)
    n_clusters: int
    W: np.ndarray  # (3004, K) float32, rows sum to 1 (for part clusters)
    Wm_norm_T: np.ndarray  # (K, 3004) float32: W_ic * m_i / M_c
    WQ_flat: np.ndarray  # (3004, 3*K) float32: W_ic * m_i * q_ic
    Wq_part_flat: np.ndarray  # (3004, 21) float32: W_part_ic * q_ic (7 part clusters)
    W_part: np.ndarray  # (3004, 7) float32
    q_global: np.ndarray  # (3004, 3) float32
    rest_com: np.ndarray  # (3,) float32
    cluster_rest_centers: np.ndarray  # (7, 3) float32
    cluster_rest_radii: np.ndarray  # (7,) float32
    core_vert_mask: np.ndarray  # (3004,) bool
    support_vert_mask: np.ndarray  # (3004,) bool


def _load_boop_asset(repo_root: Path) -> _BoopAsset:
    npz_path = repo_root / "assets" / "boop" / "boop.npz"
    json_path = repo_root / "assets" / "boop" / "boop.json"
    data = np.load(npz_path)
    meta = json.loads(json_path.read_text(encoding="utf-8"))

    tet_verts = np.ascontiguousarray(data["verts"], dtype=np.float32)
    tets = np.ascontiguousarray(data["tets"], dtype=np.int32)
    surf_tris_global = np.ascontiguousarray(data["surf_tris"], dtype=np.int32)
    tet_part = np.ascontiguousarray(data["tet_part"], dtype=np.int32)
    n_tet = len(tet_verts)

    part_names: list[str] = list(
        meta.get("part_names", ["head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r"])
    )
    n_parts = len(part_names)

    # Lumped tet vertex masses (density = 1000 kg/m^3)
    tet_vols = np.maximum(1e-10, _tet_signed_volumes(tet_verts, tets)).astype(np.float32)
    rest_volume = float(tet_vols.sum())
    vert_mass = np.zeros(n_tet, dtype=np.float32)
    tet_m_quarter = tet_vols * 250.0  # 1000 / 4
    for col in range(4):
        np.add.at(vert_mass, tets[:, col], tet_m_quarter)
    vert_mass = np.maximum(vert_mass, 1e-5)
    total_mass = float(vert_mass.sum())

    # Part votes per tet vertex
    votes = np.zeros((n_tet, n_parts), dtype=np.float32)
    for col in range(4):
        np.add.at(votes, (tets[:, col], tet_part), 1.0)
    vert_part_all = votes.argmax(axis=1).astype(np.uint8)

    # Compact surface subset
    surf_vert_ids = np.unique(surf_tris_global.reshape(-1)).astype(np.int32)
    global_to_surf = np.full(n_tet, -1, dtype=np.int32)
    global_to_surf[surf_vert_ids] = np.arange(len(surf_vert_ids), dtype=np.int32)
    surf_tris = global_to_surf[surf_tris_global].astype(np.uint32)
    surf_rest = tet_verts[surf_vert_ids].copy()
    surf_part = vert_part_all[surf_vert_ids].copy()

    # Unique surface edges for tear_progress stretch criterion (§2.4)
    e01 = surf_tris[:, [0, 1]]
    e12 = surf_tris[:, [1, 2]]
    e20 = surf_tris[:, [2, 0]]
    all_e = np.vstack([e01, e12, e20]).astype(np.int32)
    all_e.sort(axis=1)
    surf_edges = np.unique(all_e, axis=0)
    surf_edge_rest_len = np.maximum(
        1e-5,
        np.linalg.norm(surf_rest[surf_edges[:, 0]] - surf_rest[surf_edges[:, 1]], axis=1),
    ).astype(np.float32)

    # Smooth overlapping cluster weights across 3 passes of tet-edge adjacency
    W_part = votes / np.maximum(1.0, votes.sum(axis=1, keepdims=True))
    # Build unique tet edges once for smoothing
    edge_pairs = np.vstack([
        tets[:, [0, 1]],
        tets[:, [0, 2]],
        tets[:, [0, 3]],
        tets[:, [1, 2]],
        tets[:, [1, 3]],
        tets[:, [2, 3]],
    ])
    deg = np.zeros(n_tet, dtype=np.float32)
    np.add.at(deg, edge_pairs[:, 0], 1.0)
    np.add.at(deg, edge_pairs[:, 1], 1.0)
    deg = np.maximum(1.0, deg)
    for _ in range(3):
        acc = np.zeros_like(W_part)
        np.add.at(acc, edge_pairs[:, 0], W_part[edge_pairs[:, 1]])
        np.add.at(acc, edge_pairs[:, 1], W_part[edge_pairs[:, 0]])
        W_part = 0.55 * W_part + 0.45 * (acc / deg[:, None])
        W_part /= np.maximum(1e-6, W_part.sum(axis=1, keepdims=True))
    W_part = np.ascontiguousarray(W_part, dtype=np.float32)

    # K = n_parts + 1 (last cluster is global whole-body cluster)
    n_clusters = n_parts + 1
    W_all = np.concatenate([W_part, np.ones((n_tet, 1), dtype=np.float32)], axis=1)
    Wm = W_all * vert_mass[:, None]  # (N, K)
    M_c = np.maximum(1e-6, Wm.sum(axis=0))  # (K,)
    Wm_norm_T = np.ascontiguousarray((Wm / M_c[None, :]).T, dtype=np.float32)  # (K, N)
    rest_centers = Wm_norm_T @ tet_verts  # (K, 3)

    WQ_blocks = []
    Wq_part_blocks = []
    cluster_rest_radii = np.zeros(n_parts, dtype=np.float32)
    for c in range(n_clusters):
        q_c = tet_verts - rest_centers[c][None, :]  # (N, 3)
        WQ_blocks.append(Wm[:, c : c + 1] * q_c)
        if c < n_parts:
            Wq_part_blocks.append(W_part[:, c : c + 1] * q_c)
            member = vert_part_all == c
            if np.any(member):
                cluster_rest_radii[c] = float(
                    np.percentile(np.linalg.norm(q_c[member], axis=1), 92)
                )
            else:
                cluster_rest_radii[c] = 0.06

    WQ_flat = np.ascontiguousarray(np.hstack(WQ_blocks), dtype=np.float32)  # (N, 3*K)
    Wq_part_flat = np.ascontiguousarray(np.hstack(Wq_part_blocks), dtype=np.float32)  # (N, 21)
    rest_com = rest_centers[-1].copy()
    q_global = np.ascontiguousarray(tet_verts - rest_com[None, :], dtype=np.float32)

    # Face anchors from boop.json
    anchors_meta = meta.get("face_anchors") or meta.get("anchors") or {}
    anchor_tet_verts = np.zeros((len(ANCHOR_ORDER), 4), dtype=np.int32)
    anchor_bary = np.zeros((len(ANCHOR_ORDER), 4), dtype=np.float32)
    for idx, name in enumerate(ANCHOR_ORDER):
        a = anchors_meta[name]
        anchor_tet_verts[idx] = tets[int(a["tet"])]
        anchor_bary[idx] = np.asarray(a["bary"], dtype=np.float32)
    rest_anchors = np.sum(tet_verts[anchor_tet_verts] * anchor_bary[:, :, None], axis=1)
    rest_head_y = float(rest_anchors[0, 1])

    vsets: dict[str, list[int]] = {
        k: [int(i) for i in v] for k, v in (meta.get("vertex_sets") or {}).items()
    }
    core_mask = np.isin(vert_part_all, [1, 2])  # torso, pelvis
    support_mask = np.isin(vert_part_all, [1, 2, 5, 6])  # torso, pelvis, leg_l, leg_r

    return _BoopAsset(
        tet_verts=tet_verts,
        tets=tets,
        tet_part=tet_part,
        surf_vert_ids=surf_vert_ids,
        global_to_surf=global_to_surf,
        surf_tris=surf_tris,
        surf_rest=surf_rest,
        surf_part=surf_part,
        surf_edges=surf_edges,
        surf_edge_rest_len=surf_edge_rest_len,
        part_names=part_names,
        vertex_sets=vsets,
        anchor_tet_verts=anchor_tet_verts,
        anchor_bary=anchor_bary,
        vert_mass=vert_mass,
        total_mass=total_mass,
        rest_volume=rest_volume,
        rest_head_y=rest_head_y,
        n_clusters=n_clusters,
        W=W_all,
        Wm_norm_T=Wm_norm_T,
        WQ_flat=WQ_flat,
        Wq_part_flat=Wq_part_flat,
        W_part=W_part,
        q_global=q_global,
        rest_com=rest_com,
        cluster_rest_centers=rest_centers[:n_parts].copy(),
        cluster_rest_radii=cluster_rest_radii,
        core_vert_mask=core_mask,
        support_vert_mask=support_mask,
    )


@dataclass(slots=True)
class _SoftBody:
    body_id: int
    piece_id: int
    preset: int
    pos: np.ndarray  # (3004, 3) float32 world
    vel: np.ndarray  # (3004, 3) float32 world
    vattr: np.ndarray  # (1528, 4) uint8 [frost, soften, glue, damage]
    state: int = STATE_IDLE
    dazed_timer: float = 0.0
    flinch_timer: float = 0.0
    getup_timer: float = 0.0
    touching_support: bool = True
    tear_progress: float = 0.0
    core_speed: float = 0.0
    cluster_centers: np.ndarray = field(default_factory=lambda: np.zeros((7, 3), dtype=np.float32))
    core_rot: np.ndarray = field(default_factory=lambda: np.eye(3, dtype=np.float32))


@dataclass(slots=True)
class _PropState:
    prop_id: int
    kind: int
    shape: str
    size: tuple[float, float, float]
    round_r: float
    colour: str
    mass: float
    restitution: float
    friction: float
    pos: np.ndarray  # (3,) float32
    vel: np.ndarray  # (3,) float32
    quat: np.ndarray  # (4,) float32 (x, y, z, w)
    omega: np.ndarray  # (3,) float32
    held: bool = False
    kinematic: bool = False
    asleep: bool = False
    is_new: bool = True

    def bounding_radius(self) -> float:
        if self.shape == "sphere":
            return max(0.02, self.size[0])
        if self.shape == "capsule":
            return max(0.02, self.size[0] + self.size[1])
        return max(0.02, math.sqrt(self.size[0] ** 2 + self.size[1] ** 2 + self.size[2] ** 2))


@dataclass(slots=True)
class _PinSlot:
    slot: int
    body_id: int
    tet_verts: np.ndarray  # (K,) int32
    marker_surf_idx: int  # global topology index
    target: np.ndarray  # (3,) float32
    weight: float
    kind: int  # MARKER_PIN (0) or MARKER_ANCHOR (2)


@dataclass(slots=True)
class _Emitter:
    slot: int
    kind: int  # MARKER_FAN (3) or MARKER_VORTEX (4)
    pos: np.ndarray  # (3,) float32
    direction: np.ndarray  # (3,) float32 unit


@dataclass(slots=True)
class _GrabState:
    body_id: int
    surf_vert_global: int
    tet_vert: int
    pick_point: np.ndarray  # (3,) float32
    target: np.ndarray  # (3,) float32
    weights: np.ndarray  # (3004,) float32 Gaussian rest-space weights
    hist: collections.deque[tuple[float, np.ndarray]]  # (sim_time, target)


class ToyBackend(PhysicsBackend):
    """CPU-only clustered shape-matching physics stand-in on Boop's real mesh."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        seed: int = 1,
        build: str = "dev-toy",
        loading_ms: int = 0,
    ) -> None:
        self._repo_root = (
            Path(repo_root).resolve()
            if repo_root is not None
            else Path(__file__).resolve().parent.parent
        )
        self._seed = int(seed)
        self._loading_ms = max(0, int(loading_ms))
        self._caps = BackendCapabilities(
            backend_name="toy-cpu",
            backend_label="ToyBackend (CPU clustered shape-matching stand-in; not NeDO GPU)",
            is_standin=True,
            build=build,
            tick_hz=60,
            dt=1.0 / 300.0,
            substeps_per_frame=5,
            room_min=DEFAULT_ROOM_MIN,
            room_max=DEFAULT_ROOM_MAX,
            quant_min=DEFAULT_QUANT_MIN,
            quant_max=DEFAULT_QUANT_MAX,
            tearing="none",
            presets=ALL_PRESETS,
            default_preset=1,
            tools=TOY_TOOLS,
            anchors=ANCHOR_ORDER,
            max_verts=20000,
            max_tris=40000,
            max_props=32,
            max_pins=16,
            max_bodies=4,
            speed_cap=8.5,
            impact_min=0.02,
        )

        self._asset: _BoopAsset | None = None
        self._rng = np.random.default_rng(self._seed)
        self._room_min = np.asarray(self._caps.room_min, dtype=np.float32)
        self._room_max = np.asarray(self._caps.room_max, dtype=np.float32)

        # World settings
        self._preset = self._caps.default_preset
        self._toughness = 1.0
        self._gravity_mode = "normal"
        self._time_scale = 1.0
        self._pose_on = True
        self._sticky_surfaces: list[int] = []

        # Simulation state
        self._topo_epoch = 1
        self._bodies: list[_SoftBody] = []
        self._props: dict[int, _PropState] = {}
        self._next_prop_id = 1
        self._pins: dict[int, _PinSlot] = {}
        self._next_pin_slot = 0
        self._emitters: dict[tuple[int, int], _Emitter] = {}
        self._next_emitter_slot = 0

        # Active client-held controls
        self._grab: _GrabState | None = None
        self._held_prop_id: int | None = None
        self._held_prop_pick: np.ndarray = np.zeros(3, dtype=np.float32)
        self._held_prop_hist: collections.deque[tuple[float, np.ndarray]] = collections.deque(
            maxlen=4
        )
        self._bat_prop_id: int | None = None
        self._active_emitter_key: tuple[int, int] | None = None
        self._active_emitter_moved = False
        self._active_ray: dict[str, Any] | None = None

        # Pending tick bookkeeping
        self._pending_events: list[EventRecord] = []
        self._scene_dirty = False
        self._topo_dirty = False
        self._vattr_dirty = False
        self._discontinuity_next = False
        self._rollback_next = False
        self._rollback_cause = 0
        self._rollback_restored_frame = 0
        self._rollback_count = 0
        self._halved_force_substeps = 0
        self._last_sim_time = 0.0
        self._last_contact_pairs = 0

        # Healthy state ring buffer for real rollback (§12)
        self._healthy_ring: collections.deque[
            tuple[int, list[tuple[int, np.ndarray, np.ndarray]]]
        ] = collections.deque(maxlen=16)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def capabilities(self) -> BackendCapabilities:
        return self._caps

    def initialize(self, progress_cb: ProgressCallback) -> None:
        progress_cb(0.1, "Loading Boop mesh (ToyBackend CPU stand-in)")
        self._asset = _load_boop_asset(self._repo_root)
        progress_cb(0.6, "Precomputing shape-matching clusters")
        if self._loading_ms > 0:
            import time

            steps = max(2, self._loading_ms // 60)
            for i in range(1, steps + 1):
                time.sleep(self._loading_ms / 1000.0 / steps)
                progress_cb(0.6 + 0.35 * (i / steps), "Warming ToyBackend (CPU stand-in)")
        self._reset_world(keep_settings=False, bump_epoch=False)
        progress_cb(1.0, "Ready (ToyBackend CPU stand-in)")

    def shutdown(self) -> None:
        self._grab = None
        self._held_prop_id = None
        self._bat_prop_id = None
        self._active_ray = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _require_asset(self) -> _BoopAsset:
        if self._asset is None:
            self._asset = _load_boop_asset(self._repo_root)
        return self._asset

    def _gravity_vec(self) -> np.ndarray:
        if self._gravity_mode == "flip":
            return np.array([0.0, 9.81, 0.0], dtype=np.float32)
        if self._gravity_mode == "zero":
            return np.array([0.0, 0.0, 0.0], dtype=np.float32)
        return np.array([0.0, -9.81, 0.0], dtype=np.float32)

    def _make_body(self, body_id: int, offset_x: float = 0.0, preset: int | None = None) -> _SoftBody:
        asset = self._require_asset()
        pos = asset.tet_verts.copy()
        pos[:, 0] += float(offset_x)
        vel = np.zeros_like(pos)
        vattr = np.zeros((len(asset.surf_rest), 4), dtype=np.uint8)
        b = _SoftBody(
            body_id=body_id,
            piece_id=body_id * 10,
            preset=self._preset if preset is None else preset,
            pos=pos,
            vel=vel,
            vattr=vattr,
            state=STATE_IDLE,
        )
        b.cluster_centers = asset.cluster_rest_centers.copy()
        b.cluster_centers[:, 0] += float(offset_x)
        return b

    def _reset_world(self, *, keep_settings: bool, bump_epoch: bool = True) -> None:
        if not keep_settings:
            self._preset = self._caps.default_preset
            self._toughness = 1.0
            self._gravity_mode = "normal"
            self._time_scale = 1.0
            self._pose_on = True
        had_multi = len(self._bodies) > 1
        self._bodies = [self._make_body(0, 0.0, self._preset)]
        self._props.clear()
        self._pins.clear()
        self._emitters.clear()
        self._sticky_surfaces.clear()
        self._grab = None
        self._held_prop_id = None
        self._bat_prop_id = None
        self._active_emitter_key = None
        self._active_ray = None
        self._healthy_ring.clear()
        self._halved_force_substeps = 0
        if bump_epoch and had_multi:
            self._topo_epoch += 1
        self._topo_dirty = True
        self._vattr_dirty = True
        self._scene_dirty = True
        self._discontinuity_next = True

    def _set_body_state(self, body: _SoftBody, new_state: int) -> None:
        if body.state == new_state:
            return
        old = body.state
        body.state = new_state
        com = body.cluster_centers[1]  # torso
        self._pending_events.append(
            EventRecord(
                type=EV_STATE,
                body=body.body_id,
                a=new_state,
                b=old,
                pos=(float(com[0]), float(com[1]), float(com[2])),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )

    def _surf_index_to_body_tet(self, surf_idx: int) -> tuple[_SoftBody, int] | None:
        asset = self._require_asset()
        n_surf = len(asset.surf_vert_ids)
        if surf_idx < 0:
            return None
        b_idx = surf_idx // n_surf
        local_surf = surf_idx % n_surf
        if b_idx >= len(self._bodies):
            return None
        return self._bodies[b_idx], int(asset.surf_vert_ids[local_surf])

    def _pick_surface_vertex(
        self, inp: ValidatedInput, pick_frame: PickFrame
    ) -> tuple[int | None, np.ndarray]:
        pos = pick_frame.surf_pos
        if len(pos) == 0:
            return None, np.zeros(3, dtype=np.float32)

        if inp.pick_vertex != 0xFFFFFFFF and inp.pick_epoch == pick_frame.topo_epoch:
            if inp.pick_vertex < len(pos):
                return int(inp.pick_vertex), pos[inp.pick_vertex].astype(np.float32, copy=True)

        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        diff = pos - ro[None, :]
        t = diff @ rd
        mask = t > 0.05
        if not np.any(mask):
            return None, np.zeros(3, dtype=np.float32)
        proj = ro[None, :] + t[:, None] * rd[None, :]
        d2 = np.sum((pos - proj) ** 2, axis=1)
        # Prefer closest vertex along ray among vertices within pick cone radius (0.07 m)
        hit_mask = mask & (d2 < 0.07 * 0.07)
        if not np.any(hit_mask):
            return None, np.zeros(3, dtype=np.float32)
        scores = np.where(hit_mask, t + 4.0 * np.sqrt(d2), 1e9)
        best = int(np.argmin(scores))
        return best, pos[best].astype(np.float32, copy=True)

    def _pick_prop(self, inp: ValidatedInput, pick_frame: PickFrame) -> int | None:
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        best_pid: int | None = None
        best_t = 1e9
        for p in pick_frame.props:
            if p.prop_id not in self._props:
                continue
            center = np.asarray(p.pos, dtype=np.float32)
            r = self._props[p.prop_id].bounding_radius() * 1.15
            oc = center - ro
            t = float(np.dot(oc, rd))
            if t <= 0.05 or t >= best_t:
                continue
            d2 = float(np.dot(oc, oc) - t * t)
            if d2 <= r * r:
                best_t = t
                best_pid = p.prop_id
        return best_pid

    def _drag_target(self, inp: ValidatedInput, pick_pt: np.ndarray) -> np.ndarray | None:
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        cf = np.asarray(inp.cam_forward, dtype=np.float32)
        plane_p = pick_pt + float(inp.depth_offset) * cf
        denom = float(np.dot(rd, cf))
        if abs(denom) < 1e-5:
            return None
        t = float(np.dot(plane_p - ro, cf)) / denom
        if t <= 0.0:
            return None
        pt = ro + t * rd
        return np.clip(pt, self._room_min + 0.03, self._room_max - 0.03).astype(np.float32)

    def _intersect_room_plane(self, inp: ValidatedInput) -> tuple[int, np.ndarray]:
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        rd = np.asarray(inp.ray_dir, dtype=np.float32)
        planes = (
            (0, 1, float(self._room_min[1])),
            (1, 1, float(self._room_max[1])),
            (2, 0, float(self._room_min[0])),
            (3, 0, float(self._room_max[0])),
            (4, 2, float(self._room_min[2])),
        )
        best: tuple[float, int, np.ndarray] | None = None
        for pid, axis, coord in planes:
            if abs(float(rd[axis])) < 1e-5:
                continue
            t = (coord - float(ro[axis])) / float(rd[axis])
            if t <= 0.05:
                continue
            pt = ro + t * rd
            if (
                self._room_min[0] - 0.05 <= pt[0] <= self._room_max[0] + 0.05
                and self._room_min[1] - 0.05 <= pt[1] <= self._room_max[1] + 0.05
                and self._room_min[2] - 0.05 <= pt[2] <= self._room_max[2] + 0.05
            ):
                if best is None or t < best[0]:
                    best = (t, pid, pt.astype(np.float32))
        if best is None:
            return 0, np.array([0.0, 0.0, 0.0], dtype=np.float32)
        return best[1], best[2]

    def _compute_release_vel(
        self, hist: collections.deque[tuple[float, np.ndarray]]
    ) -> np.ndarray:
        if len(hist) < 2:
            return np.zeros(3, dtype=np.float32)
        t0, p0 = hist[0]
        t1, p1 = hist[-1]
        dt_span = max(1.0 / self._caps.tick_hz, t1 - t0)
        vel = (p1 - p0) / float(dt_span)
        sp = float(np.linalg.norm(vel))
        cap = self._caps.speed_cap
        if sp > cap:
            vel = vel * (cap / sp)
        return vel.astype(np.float32)

    def _spawn_prop(
        self,
        *,
        kind: int = 0,
        shape: str | None = None,
        size: list[float] | tuple[float, ...] | None = None,
        round_r: float | None = None,
        pos: list[float] | tuple[float, ...] | np.ndarray | None = None,
        orient: list[float] | tuple[float, ...] | None = None,
        vel: list[float] | tuple[float, ...] | np.ndarray | None = None,
        mass: float | None = None,
        held: bool = False,
        kinematic: bool = False,
    ) -> int | None:
        if len(self._props) >= self._caps.max_props:
            return None
        # Allocate rising u16 prop id, wrapping at 65535 and skipping live ids (§2.9)
        for _ in range(65535):
            pid = self._next_prop_id
            self._next_prop_id = 1 if self._next_prop_id >= 65535 else self._next_prop_id + 1
            if pid not in self._props:
                break
        else:
            return None

        defaults = _PROP_DEFAULTS.get(kind, _PROP_DEFAULTS[4])
        p_shape = shape if shape in ("sphere", "box", "capsule") else defaults["shape"]
        if size is not None:
            s_list = [max(0.01, float(v)) for v in size[:3]]
            while len(s_list) < 3:
                s_list.append(0.0)
            p_size = (s_list[0], s_list[1], s_list[2])
        else:
            p_size = tuple(defaults["size"])
        p_round = float(defaults["round"] if round_r is None else max(0.0, round_r))
        p_mass = float(defaults["mass"] if mass is None else max(0.05, mass))

        p_pos = np.asarray(pos if pos is not None else [0.3, 0.4, 0.05], dtype=np.float32).copy()
        p_vel = np.asarray(vel if vel is not None else [0.0, 0.0, 0.0], dtype=np.float32).copy()
        sp = float(np.linalg.norm(p_vel))
        if sp > self._caps.speed_cap:
            p_vel *= self._caps.speed_cap / sp

        if orient is not None and len(orient) == 4:
            q = np.asarray(orient, dtype=np.float32)
            qn = float(np.linalg.norm(q))
            p_quat = (q / qn) if qn > 1e-6 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)
        else:
            p_quat = np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float32)

        ps = _PropState(
            prop_id=pid,
            kind=kind,
            shape=p_shape,
            size=p_size,
            round_r=p_round,
            colour=defaults["colour"],
            mass=p_mass,
            restitution=float(defaults["restitution"]),
            friction=float(defaults["friction"]),
            pos=p_pos,
            vel=p_vel,
            quat=p_quat,
            omega=np.zeros(3, dtype=np.float32),
            held=held,
            kinematic=kinematic,
            is_new=True,
        )
        self._props[pid] = ps
        self._scene_dirty = True
        self._pending_events.append(
            EventRecord(
                type=EV_PROP_SPAWN,
                body=0xFF,
                a=pid,
                b=0,
                pos=(float(p_pos[0]), float(p_pos[1]), float(p_pos[2])),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )
        return pid

    def _remove_prop(self, pid: int) -> bool:
        ps = self._props.pop(pid, None)
        if ps is None:
            return False
        if self._held_prop_id == pid:
            self._held_prop_id = None
        if self._bat_prop_id == pid:
            self._bat_prop_id = None
        self._scene_dirty = True
        self._pending_events.append(
            EventRecord(
                type=EV_PROP_REMOVE,
                body=0xFF,
                a=pid,
                b=0,
                pos=(float(ps.pos[0]), float(ps.pos[1]), float(ps.pos[2])),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )
        return True

    def _paint_vattr_sphere(
        self, center: np.ndarray, channel: int, radius: float, amount: int
    ) -> None:
        asset = self._require_asset()
        changed = False
        for b in self._bodies:
            spos = b.pos[asset.surf_vert_ids]
            d2 = np.sum((spos - center[None, :]) ** 2, axis=1)
            if float(d2.min()) > radius * radius:
                continue
            w = np.clip(1.0 - np.sqrt(d2) / max(0.01, radius), 0.0, 1.0)
            add = (w * amount).astype(np.int32)
            cur = b.vattr[:, channel].astype(np.int32)
            new_col = np.clip(cur + add, 0, 255).astype(np.uint8)
            if not np.array_equal(new_col, b.vattr[:, channel]):
                b.vattr[:, channel] = new_col
                changed = True
            if channel == 0 and float(b.vattr[:, 0].mean()) > 95.0:
                self._set_body_state(b, STATE_FROZEN)
        if changed:
            self._vattr_dirty = True

    # ------------------------------------------------------------------
    # Input handling (§3.1)
    # ------------------------------------------------------------------

    def on_client_disconnect(self) -> None:
        self._grab = None
        self._active_ray = None
        self._active_emitter_key = None
        if self._bat_prop_id is not None:
            self._remove_prop(self._bat_prop_id)
        if self._held_prop_id is not None:
            ps = self._props.get(self._held_prop_id)
            if ps is not None:
                ps.held = False
                ps.vel[:] = 0.0
                ps.omega[:] = 0.0
            self._held_prop_id = None
        self._held_prop_hist.clear()
        for b in self._bodies:
            if b.state == STATE_HELD:
                self._set_body_state(b, STATE_IDLE)

    def apply_input(
        self,
        inp: ValidatedInput,
        edges: ButtonEdges,
        pick_frame: PickFrame,
        *,
        allowed_tool: bool,
    ) -> None:
        asset = self._require_asset()

        # Cancel always terminates any active action with zero throw and no anchor (§3.1)
        if edges.cancel_pressed:
            self.on_client_disconnect()
            return

        tool = inp.tool

        # Press edge (only when tool is unlocked & supported)
        if edges.act_pressed and allowed_tool:
            if tool == 0:  # grab
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is not None:
                    resolved = self._surf_index_to_body_tet(v)
                    if resolved is not None:
                        body, tet_v = resolved
                        anchor_rest = asset.tet_verts[tet_v]
                        d2 = np.sum((asset.tet_verts - anchor_rest[None, :]) ** 2, axis=1)
                        weights = np.exp(-d2 / (0.11 * 0.11)).astype(np.float32)
                        hist: collections.deque[tuple[float, np.ndarray]] = collections.deque(
                            maxlen=4
                        )
                        hist.append((self._last_sim_time, pt.copy()))
                        self._grab = _GrabState(
                            body_id=body.body_id,
                            surf_vert_global=v,
                            tet_vert=tet_v,
                            pick_point=pt.copy(),
                            target=pt.copy(),
                            weights=weights,
                            hist=hist,
                        )
                        self._set_body_state(body, STATE_HELD)

            elif tool == 1:  # poke: short capped impulse along ray
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is not None:
                    resolved = self._surf_index_to_body_tet(v)
                    if resolved is not None:
                        body, tet_v = resolved
                        rd = np.asarray(inp.ray_dir, dtype=np.float32)
                        d2 = np.sum((body.pos - pt[None, :]) ** 2, axis=1)
                        w = np.exp(-d2 / (0.10 * 0.10)).astype(np.float32)
                        dv = (w[:, None] * rd[None, :]) * 3.8
                        body.vel += dv
                        imp = float(np.sum(asset.vert_mass * w) * 3.8)
                        body.flinch_timer = max(body.flinch_timer, 0.35)
                        self._set_body_state(body, STATE_FLINCH)
                        self._pending_events.append(
                            EventRecord(
                                EV_TOOL,
                                body.body_id,
                                1,
                                0,
                                (float(pt[0]), float(pt[1]), float(pt[2])),
                                (float(rd[0]), float(rd[1]), float(rd[2])),
                                0.85,
                                0.0,
                            )
                        )
                        if imp >= self._caps.impact_min:
                            self._pending_events.append(
                                EventRecord(
                                    EV_IMPACT,
                                    body.body_id,
                                    soft_party(body.body_id, body.piece_id),
                                    0,
                                    (float(pt[0]), float(pt[1]), float(pt[2])),
                                    (float(rd[0]), float(rd[1]), float(rd[2])),
                                    imp,
                                    3.8,
                                )
                            )

            elif tool == 2:  # pin toggle
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is not None:
                    removed = False
                    for slot, pin in list(self._pins.items()):
                        if float(np.linalg.norm(pin.target - pt)) < 0.07:
                            del self._pins[slot]
                            removed = True
                            break
                    if not removed and len(self._pins) < self._caps.max_pins:
                        resolved = self._surf_index_to_body_tet(v)
                        if resolved is not None:
                            body, tet_v = resolved
                            slot = self._alloc_pin_slot()
                            if slot is not None:
                                self._pins[slot] = _PinSlot(
                                    slot=slot,
                                    body_id=body.body_id,
                                    tet_verts=np.array([tet_v], dtype=np.int32),
                                    marker_surf_idx=v,
                                    target=pt.copy(),
                                    weight=1.0,
                                    kind=MARKER_PIN,
                                )
                    self._pending_events.append(
                        EventRecord(
                            EV_TOOL,
                            0,
                            2,
                            0,
                            (float(pt[0]), float(pt[1]), float(pt[2])),
                            (0.0, 1.0, 0.0),
                            0.7,
                            0.0,
                        )
                    )

            elif tool in (3, 4, 5):  # ball, crate, bowling_ball
                picked_pid = self._pick_prop(inp, pick_frame)
                if picked_pid is not None and picked_pid in self._props:
                    ps = self._props[picked_pid]
                    ps.held = True
                    ps.asleep = False
                    ps.vel[:] = 0.0
                    self._held_prop_id = picked_pid
                    self._held_prop_pick = ps.pos.copy()
                    self._held_prop_hist.clear()
                    self._held_prop_hist.append((self._last_sim_time, ps.pos.copy()))
                else:
                    tgt = self._drag_target(inp, np.array([0.0, 0.35, 0.0], dtype=np.float32))
                    if tgt is not None:
                        kind = 0 if tool == 3 else (1 if tool == 4 else 2)
                        pid = self._spawn_prop(kind=kind, pos=tgt, held=True)
                        if pid is not None:
                            self._held_prop_id = pid
                            self._held_prop_pick = tgt.copy()
                            self._held_prop_hist.clear()
                            self._held_prop_hist.append((self._last_sim_time, tgt.copy()))

            elif tool == 6:  # bat (kinematic while held, disappears on release)
                tgt = self._drag_target(inp, np.array([0.0, 0.30, 0.0], dtype=np.float32))
                if tgt is not None:
                    pid = self._spawn_prop(kind=3, pos=tgt, held=True, kinematic=True)
                    if pid is not None:
                        self._bat_prop_id = pid
                        self._held_prop_id = pid
                        self._held_prop_pick = tgt.copy()
                        self._held_prop_hist.clear()
                        self._held_prop_hist.append((self._last_sim_time, tgt.copy()))

            elif tool in (10, 11):  # fan (3) / vortex (4)
                tgt = self._drag_target(inp, np.array([0.0, 0.28, 0.0], dtype=np.float32))
                if tgt is not None:
                    mkind = MARKER_FAN if tool == 10 else MARKER_VORTEX
                    picked_key = None
                    for key, em in self._emitters.items():
                        if key[0] == mkind and float(np.linalg.norm(em.pos - tgt)) < 0.11:
                            picked_key = key
                            break
                    if picked_key is not None:
                        self._active_emitter_key = picked_key
                        self._active_emitter_moved = False
                    else:
                        slot = self._next_emitter_slot
                        self._next_emitter_slot = (self._next_emitter_slot + 1) % 8
                        default_dir = (
                            np.array([1.0, 0.0, 0.0], dtype=np.float32)
                            if tool == 10
                            else np.array([0.0, 1.0, 0.0], dtype=np.float32)
                        )
                        if tool == 10 and self._bodies:
                            to_boop = self._bodies[0].cluster_centers[1] - tgt
                            n = float(np.linalg.norm(to_boop))
                            if n > 0.05:
                                default_dir = (to_boop / n).astype(np.float32)
                        key = (mkind, slot)
                        self._emitters[key] = _Emitter(slot=slot, kind=mkind, pos=tgt.copy(), direction=default_dir)
                        self._active_emitter_key = key
                        self._active_emitter_moved = True
                        self._pending_events.append(
                            EventRecord(
                                EV_TOOL,
                                0xFF,
                                tool,
                                0,
                                (float(tgt[0]), float(tgt[1]), float(tgt[2])),
                                (float(default_dir[0]), float(default_dir[1]), float(default_dir[2])),
                                0.85,
                                0.0,
                            )
                        )

            elif tool in (12, 13):  # freeze_ray / soften_ray
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is None:
                    tgt = self._drag_target(inp, np.array([0.0, 0.24, 0.0], dtype=np.float32))
                    pt = tgt if tgt is not None else np.array([0.0, 0.24, 0.0], dtype=np.float32)
                ro = np.asarray(inp.ray_origin, dtype=np.float32)
                rd = np.asarray(inp.ray_dir, dtype=np.float32)
                start = ro + rd * 0.42 + np.array(
                    [-0.32 if tool == 12 else 0.32, 0.14, -0.10], dtype=np.float32
                )
                self._active_ray = {
                    "tool": tool,
                    "slot": 0 if tool == 12 else 1,
                    "hit": pt.copy(),
                    "start": start.copy(),
                }
                self._paint_vattr_sphere(pt, 0 if tool == 12 else 1, radius=0.14, amount=140)
                self._pending_events.append(
                    EventRecord(
                        EV_TOOL,
                        0,
                        tool,
                        0,
                        (float(pt[0]), float(pt[1]), float(pt[2])),
                        (0.0, 1.0, 0.0),
                        0.9,
                        0.0,
                    )
                )

            elif tool == 14:  # sticky plane toggle
                plane_id, hit_pt = self._intersect_room_plane(inp)
                if plane_id in self._sticky_surfaces:
                    self._sticky_surfaces.remove(plane_id)
                else:
                    self._sticky_surfaces.append(plane_id)
                self._scene_dirty = True
                self._pending_events.append(
                    EventRecord(
                        EV_TOOL,
                        0xFF,
                        14,
                        plane_id,
                        (float(hit_pt[0]), float(hit_pt[1]), float(hit_pt[2])),
                        (0.0, 1.0, 0.0),
                        0.8,
                        0.0,
                    )
                )

            elif tool == 16:  # shockwave radial impulse
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is None:
                    tgt = self._drag_target(inp, np.array([0.0, 0.24, 0.0], dtype=np.float32))
                    pt = tgt if tgt is not None else np.array([0.0, 0.24, 0.0], dtype=np.float32)
                for b in self._bodies:
                    diff = b.pos - pt[None, :]
                    dist = np.linalg.norm(diff, axis=1)
                    safe_d = np.maximum(0.04, dist)
                    dirs = diff / safe_d[:, None]
                    falloff = np.exp(-dist / 0.45).astype(np.float32)
                    dv = dirs * (falloff[:, None] * 5.2) + np.array([0.0, 1.4, 0.0], dtype=np.float32) * falloff[:, None]
                    b.vel += dv
                    b.dazed_timer = max(b.dazed_timer, 0.55)
                    self._set_body_state(b, STATE_FLINCH)
                for ps in self._props.values():
                    if not ps.held and not ps.kinematic:
                        diff_p = ps.pos - pt
                        dist_p = max(0.05, float(np.linalg.norm(diff_p)))
                        fall = math.exp(-dist_p / 0.55)
                        ps.vel += (diff_p / dist_p) * (4.5 * fall) + np.array([0.0, 1.2 * fall, 0.0], dtype=np.float32)
                        ps.asleep = False
                self._pending_events.append(
                    EventRecord(
                        EV_TOOL,
                        0,
                        16,
                        0,
                        (float(pt[0]), float(pt[1]), float(pt[2])),
                        (0.0, 1.0, 0.0),
                        0.95,
                        0.0,
                    )
                )

        # Hold
        if edges.act_held:
            if self._grab is not None:
                tgt = self._drag_target(inp, self._grab.pick_point)
                if tgt is not None:
                    self._grab.target = tgt
                    self._grab.hist.append((self._last_sim_time, tgt.copy()))
            elif self._held_prop_id is not None and self._held_prop_id in self._props:
                ps = self._props[self._held_prop_id]
                tgt = self._drag_target(inp, self._held_prop_pick)
                if tgt is not None:
                    # Cap kinematic step velocity to speed_cap (§7)
                    dt_tick = 1.0 / self._caps.tick_hz
                    delta = tgt - ps.pos
                    max_step = self._caps.speed_cap * 0.9 * dt_tick
                    dlen = float(np.linalg.norm(delta))
                    if dlen > max_step:
                        delta = delta * (max_step / dlen)
                    ps.vel = (delta / dt_tick).astype(np.float32)
                    ps.pos = (ps.pos + delta).astype(np.float32)
                    self._held_prop_hist.append((self._last_sim_time, ps.pos.copy()))
            elif self._active_emitter_key is not None and self._active_emitter_key in self._emitters:
                em = self._emitters[self._active_emitter_key]
                tgt = self._drag_target(inp, em.pos)
                if tgt is not None:
                    aim = tgt - em.pos
                    al = float(np.linalg.norm(aim))
                    if al > 0.04:
                        em.direction = (aim / al).astype(np.float32)
                        self._active_emitter_moved = True
            elif self._active_ray is not None:
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is None:
                    tgt = self._drag_target(inp, self._active_ray["hit"])
                    pt = tgt if tgt is not None else self._active_ray["hit"]
                ro = np.asarray(inp.ray_origin, dtype=np.float32)
                rd = np.asarray(inp.ray_dir, dtype=np.float32)
                rtool = int(self._active_ray["tool"])
                start = ro + rd * 0.42 + np.array(
                    [-0.32 if rtool == 12 else 0.32, 0.14, -0.10], dtype=np.float32
                )
                self._active_ray["hit"] = pt.copy()
                self._active_ray["start"] = start.copy()
                self._paint_vattr_sphere(pt, 0 if rtool == 12 else 1, radius=0.13, amount=35)

        # Release edge
        if edges.act_released:
            if self._grab is not None:
                g = self._grab
                self._grab = None
                body = self._bodies[g.body_id] if g.body_id < len(self._bodies) else None
                if inp.modifiers & MOD_SHIFT:
                    slot = self._alloc_pin_slot()
                    if slot is not None:
                        self._pins[slot] = _PinSlot(
                            slot=slot,
                            body_id=g.body_id,
                            tet_verts=np.array([g.tet_vert], dtype=np.int32),
                            marker_surf_idx=g.surf_vert_global,
                            target=g.target.copy(),
                            weight=1.0,
                            kind=MARKER_ANCHOR,
                        )
                    if body is not None:
                        self._set_body_state(body, STATE_IDLE)
                else:
                    rel_vel = self._compute_release_vel(g.hist)
                    sp = float(np.linalg.norm(rel_vel))
                    if body is not None:
                        if sp > 0.2:
                            blend = np.clip(0.35 + 0.65 * g.weights, 0.35, 1.0)[:, None]
                            body.vel = (body.vel * (1.0 - blend) + rel_vel[None, :] * blend).astype(
                                np.float32
                            )
                        if sp > 1.2:
                            body.dazed_timer = max(body.dazed_timer, 0.45)
                            self._set_body_state(body, STATE_AIRBORNE)
                        else:
                            self._set_body_state(body, STATE_IDLE)

            if self._bat_prop_id is not None:
                self._remove_prop(self._bat_prop_id)
            elif self._held_prop_id is not None and self._held_prop_id in self._props:
                ps = self._props[self._held_prop_id]
                ps.held = False
                ps.vel = self._compute_release_vel(self._held_prop_hist)
                ps.asleep = False
                self._held_prop_id = None
            self._held_prop_hist.clear()

            if self._active_emitter_key is not None:
                if not self._active_emitter_moved:
                    self._emitters.pop(self._active_emitter_key, None)
                self._active_emitter_key = None
            self._active_ray = None

    def _alloc_pin_slot(self) -> int | None:
        if len(self._pins) >= self._caps.max_pins:
            return None
        for _ in range(self._caps.max_pins):
            slot = self._next_pin_slot
            self._next_pin_slot = (self._next_pin_slot + 1) % self._caps.max_pins
            if slot not in self._pins:
                return slot
        return None

    # ------------------------------------------------------------------
    # Commands (§3.2)
    # ------------------------------------------------------------------

    def reset_for_seed(self, seed: int, *, busy_cb: BusyCallback) -> None:
        self._seed = int(seed)
        self._rng = np.random.default_rng(self._seed)
        self._reset_world(keep_settings=False, bump_epoch=True)

    def apply_command(
        self,
        cmd: str,
        args: dict[str, Any],
        *,
        frame: int,
        busy_cb: BusyCallback,
    ) -> CommandOutcome:
        asset = self._require_asset()

        if cmd == "set_preset":
            pid = int(args["preset"])
            if pid not in self._caps.preset_ids:
                return CommandOutcome(ok=False, error="range")
            if "body" in args and args["body"] is not None:
                bid = int(args["body"])
                if not (0 <= bid < len(self._bodies)):
                    return CommandOutcome(ok=False, error="range")
                self._bodies[bid].preset = pid
                if bid == 0:
                    self._preset = pid
            else:
                self._preset = pid
                for b in self._bodies:
                    b.preset = pid
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "set_toughness":
            val = float(args["value"])
            if not (0.7 <= val <= 1.2):
                return CommandOutcome(ok=False, error="range")
            self._toughness = val
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "set_gravity":
            mode = str(args["mode"])
            if mode not in ("normal", "flip", "zero"):
                return CommandOutcome(ok=False, error="range")
            self._gravity_mode = mode
            for ps in self._props.values():
                ps.asleep = False
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "set_time_scale":
            val = float(args["value"])
            if not (0.1 <= val <= 1.0):
                return CommandOutcome(ok=False, error="range")
            self._time_scale = val
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "reset":
            if "body" in args and args["body"] is not None:
                bid = int(args["body"])
                if not (0 <= bid < len(self._bodies)):
                    return CommandOutcome(ok=False, error="range")
                ox = -0.22 if (len(self._bodies) > 1 and bid == 0) else (0.22 if bid == 1 else 0.0)
                self._bodies[bid] = self._make_body(bid, ox, self._bodies[bid].preset)
                self._vattr_dirty = True
                self._discontinuity_next = True
                return CommandOutcome(ok=True, discontinuity=True, vertex_attr_changed=True)
            self._reset_world(keep_settings=True, bump_epoch=True)
            return CommandOutcome(
                ok=True,
                scene_changed=True,
                topology_changed=True,
                vertex_attr_changed=True,
                discontinuity=True,
            )

        if cmd == "heal":
            # Tearing is "none" -> tool 17 is absent from HELLO.tools (shell gates as "locked")
            return CommandOutcome(ok=False, error="locked")

        if cmd == "clear_props":
            for pid in list(self._props.keys()):
                self._remove_prop(pid)
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "clear_pins":
            self._pins.clear()
            return CommandOutcome(ok=True)

        if cmd == "clear_tools":
            self._emitters.clear()
            self._active_emitter_key = None
            self._active_ray = None
            self._sticky_surfaces.clear()
            for b in self._bodies:
                b.vattr[:, 2] = 0
            self._vattr_dirty = True
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True, vertex_attr_changed=True)

        if cmd == "second_body":
            on = bool(args.get("on", False))
            has_two = len(self._bodies) >= 2
            if on and not has_two:
                self._bodies[0] = self._make_body(0, -0.22, self._bodies[0].preset)
                self._bodies.append(self._make_body(1, 0.22, 0))
                self._topo_epoch += 1
                self._topo_dirty = True
                self._vattr_dirty = True
                self._scene_dirty = True
                self._discontinuity_next = True
                self._healthy_ring.clear()
            elif (not on) and has_two:
                self._bodies = [self._make_body(0, 0.0, self._bodies[0].preset)]
                self._pins = {k: v for k, v in self._pins.items() if v.body_id == 0}
                if self._grab is not None and self._grab.body_id != 0:
                    self._grab = None
                self._topo_epoch += 1
                self._topo_dirty = True
                self._vattr_dirty = True
                self._scene_dirty = True
                self._discontinuity_next = True
                self._healthy_ring.clear()
            return CommandOutcome(
                ok=True,
                result={"on": len(self._bodies) >= 2},
                scene_changed=True,
                topology_changed=self._topo_dirty,
                vertex_attr_changed=self._vattr_dirty,
                discontinuity=self._discontinuity_next,
            )

        # ---- Test commands (§3.2) ----

        if cmd == "test_place":
            bid = int(args.get("body", 0))
            if not (0 <= bid < len(self._bodies)):
                return CommandOutcome(ok=False, error="range")
            pos_arg = args.get("pos", [0.0, 0.0, 0.0])
            vel_arg = args.get("vel", [0.0, 0.0, 0.0])
            orient_arg = args.get("orient", [0.0, 0.0, 0.0, 1.0])
            rest_flag = bool(args.get("rest", True))
            if len(pos_arg) != 3 or len(vel_arg) != 3 or len(orient_arg) != 4:
                return CommandOutcome(ok=False, error="range")
            b = self._bodies[bid]
            R = _quat_to_mat3(orient_arg)
            p_world = np.asarray(pos_arg, dtype=np.float32)
            v_world = np.asarray(vel_arg, dtype=np.float32)
            sp = float(np.linalg.norm(v_world))
            if sp > self._caps.speed_cap:
                v_world = v_world * (self._caps.speed_cap / sp)
            if rest_flag:
                b.pos = (asset.tet_verts @ R.T + p_world[None, :]).astype(np.float32)
            else:
                com = (asset.Wm_norm_T[-1] @ b.pos).astype(np.float32)
                b.pos = ((b.pos - com[None, :]) @ R.T + p_world[None, :] + asset.rest_com[None, :]).astype(
                    np.float32
                )
            b.vel[:] = v_world[None, :]
            b.dazed_timer = 0.0
            b.flinch_timer = 0.0
            self._discontinuity_next = True
            return CommandOutcome(ok=True, discontinuity=True)

        if cmd == "test_launch":
            bid = int(args.get("body", 0))
            if not (0 <= bid < len(self._bodies)):
                return CommandOutcome(ok=False, error="range")
            vel_arg = args.get("vel", [0.0, 0.0, 0.0])
            if len(vel_arg) != 3:
                return CommandOutcome(ok=False, error="range")
            v = np.asarray(vel_arg, dtype=np.float32)
            sp = float(np.linalg.norm(v))
            if sp > self._caps.speed_cap:
                v = v * (self._caps.speed_cap / sp)
            self._bodies[bid].vel[:] = v[None, :]
            self._bodies[bid].dazed_timer = max(self._bodies[bid].dazed_timer, 0.4)
            return CommandOutcome(ok=True)

        if cmd == "test_spawn":
            kind = int(args.get("kind", 4))
            if not (0 <= kind <= 4):
                return CommandOutcome(ok=False, error="range")
            pid = self._spawn_prop(
                kind=kind,
                shape=args.get("shape"),
                size=args.get("size"),
                round_r=args.get("round"),
                pos=args.get("pos"),
                orient=args.get("orient"),
                vel=args.get("vel"),
                mass=args.get("mass"),
                held=bool(args.get("kinematic", False)),
                kinematic=bool(args.get("kinematic", False)),
            )
            if pid is None:
                return CommandOutcome(ok=False, error="range")
            return CommandOutcome(ok=True, result={"prop": pid}, scene_changed=True)

        if cmd == "test_move_prop":
            pid = int(args.get("prop", -1))
            ps = self._props.get(pid)
            if ps is None:
                return CommandOutcome(ok=False, error="range")
            if "pos" in args and args["pos"] is not None:
                if len(args["pos"]) != 3:
                    return CommandOutcome(ok=False, error="range")
                ps.pos = np.asarray(args["pos"], dtype=np.float32).copy()
            if "orient" in args and args["orient"] is not None:
                if len(args["orient"]) != 4:
                    return CommandOutcome(ok=False, error="range")
                q = np.asarray(args["orient"], dtype=np.float32)
                qn = float(np.linalg.norm(q))
                if qn > 1e-6:
                    ps.quat = (q / qn).astype(np.float32)
            if "vel" in args and args["vel"] is not None:
                if len(args["vel"]) != 3:
                    return CommandOutcome(ok=False, error="range")
                ps.vel = np.asarray(args["vel"], dtype=np.float32).copy()
            ps.asleep = False
            return CommandOutcome(ok=True)

        if cmd == "test_pin":
            slot = int(args.get("slot", 0))
            if not (0 <= slot < self._caps.max_pins):
                return CommandOutcome(ok=False, error="range")
            weight = float(args.get("weight", 1.0))
            if weight < 0.0:
                return CommandOutcome(ok=False, error="range")
            if weight == 0.0:
                self._pins.pop(slot, None)
                return CommandOutcome(ok=True)
            bid = int(args.get("body", 0))
            if not (0 <= bid < len(self._bodies)):
                return CommandOutcome(ok=False, error="range")
            tgt_arg = args.get("target")
            if tgt_arg is None or len(tgt_arg) != 3:
                return CommandOutcome(ok=False, error="range")
            target = np.asarray(tgt_arg, dtype=np.float32).copy()
            n_surf = len(asset.surf_vert_ids)
            if "set" in args and args["set"] is not None:
                tet_ids = self._resolve_vertex_set_tet_ids(str(args["set"]))
                if len(tet_ids) == 0:
                    return CommandOutcome(ok=False, error="range")
                surf_ids = asset.global_to_surf[tet_ids]
                surf_valid = surf_ids[surf_ids >= 0]
                marker_idx = (
                    bid * n_surf + int(surf_valid[0])
                    if len(surf_valid)
                    else bid * n_surf
                )
                self._pins[slot] = _PinSlot(
                    slot=slot,
                    body_id=bid,
                    tet_verts=tet_ids,
                    marker_surf_idx=marker_idx,
                    target=target,
                    weight=min(10.0, weight),
                    kind=MARKER_PIN,
                )
            elif "vertex" in args and args["vertex"] is not None:
                v_surf = int(args["vertex"])
                if not (0 <= v_surf < n_surf * len(self._bodies)):
                    return CommandOutcome(ok=False, error="range")
                resolved = self._surf_index_to_body_tet(v_surf)
                if resolved is None:
                    return CommandOutcome(ok=False, error="range")
                body_r, tet_v = resolved
                self._pins[slot] = _PinSlot(
                    slot=slot,
                    body_id=body_r.body_id,
                    tet_verts=np.array([tet_v], dtype=np.int32),
                    marker_surf_idx=v_surf,
                    target=target,
                    weight=min(10.0, weight),
                    kind=MARKER_PIN,
                )
            else:
                return CommandOutcome(ok=False, error="range")
            return CommandOutcome(ok=True)

        if cmd == "test_vertex_set":
            bid = int(args.get("body", 0))
            if not (0 <= bid < len(self._bodies)):
                return CommandOutcome(ok=False, error="range")
            sname = str(args.get("set", ""))
            tet_ids = self._resolve_vertex_set_tet_ids(sname)
            if len(tet_ids) == 0:
                return CommandOutcome(ok=False, error="range")
            surf_local = asset.global_to_surf[tet_ids]
            surf_valid = surf_local[surf_local >= 0]
            offset = bid * len(asset.surf_vert_ids)
            topo_indices = [int(offset + idx) for idx in surf_valid]
            centroid = self._bodies[bid].pos[tet_ids].mean(axis=0)
            return CommandOutcome(
                ok=True,
                result={
                    "vertices": topo_indices,
                    "centroid": [float(centroid[0]), float(centroid[1]), float(centroid[2])],
                },
            )

        if cmd == "test_pose":
            self._pose_on = bool(args.get("on", True))
            if not self._pose_on:
                for b in self._bodies:
                    self._set_body_state(b, STATE_LIMP)
            return CommandOutcome(ok=True)

        if cmd == "test_rollback":
            cause = int(args.get("cause", 1))
            if cause not in (1, 2, 3, 4):
                return CommandOutcome(ok=False, error="range")
            restored = self._perform_rollback(cause=cause, current_frame=frame)
            return CommandOutcome(
                ok=True,
                result={"cause": cause, "restored_frame": restored},
                discontinuity=True,
                rollback=True,
                rollback_cause=cause,
            )

        return CommandOutcome(ok=False, error="unknown")

    def _resolve_vertex_set_tet_ids(self, name: str) -> np.ndarray:
        asset = self._require_asset()
        if name in asset.vertex_sets:
            return np.asarray(asset.vertex_sets[name], dtype=np.int32)
        if name in asset.part_names:
            p_idx = asset.part_names.index(name)
            mask = asset.tet_part == p_idx
            return np.unique(asset.tets[mask].reshape(-1)).astype(np.int32)
        return np.zeros(0, dtype=np.int32)

    def _perform_rollback(self, *, cause: int, current_frame: int) -> int:
        self._rollback_count += 1
        restored_frame = max(0, current_frame - 1)
        if self._healthy_ring:
            restored_frame, snap_bodies = self._healthy_ring[0]
            for b_id, pos_snap, vel_snap in snap_bodies:
                if b_id < len(self._bodies):
                    self._bodies[b_id].pos = pos_snap.copy()
                    # §12 item 3: halve world velocity on rollback
                    self._bodies[b_id].vel = (vel_snap * 0.5).astype(np.float32)
        else:
            for b in self._bodies:
                b.vel *= 0.5
        self._halved_force_substeps = 10
        self._discontinuity_next = True
        self._rollback_next = True
        self._rollback_cause = cause
        self._rollback_restored_frame = restored_frame
        com = self._bodies[0].cluster_centers[1] if self._bodies else np.zeros(3, dtype=np.float32)
        self._pending_events.append(
            EventRecord(
                type=EV_ROLLBACK,
                body=0,
                a=cause,
                b=restored_frame,
                pos=(float(com[0]), float(com[1]), float(com[2])),
                vec=(0.0, 1.0, 0.0),
                magnitude=0.0,
                param=0.0,
            )
        )
        return restored_frame

    # ------------------------------------------------------------------
    # Substep physics engine (clustered shape matching + contacts)
    # ------------------------------------------------------------------

    def step(
        self,
        substeps: int,
        dt: float,
        frame: int,
        sim_time: float,
        *,
        busy_cb: BusyCallback,
    ) -> TickOutput:
        asset = self._require_asset()
        self._last_sim_time = sim_time
        grav = self._gravity_vec()
        grav_mag = float(np.linalg.norm(grav))
        up_vec = (-grav / grav_mag).astype(np.float32) if grav_mag > 1e-3 else np.array(
            [0.0, 1.0, 0.0], dtype=np.float32
        )

        # Accumulators for §2.4 deduplicated impact events across substeps:
        # key (party_a, party_b) -> [body_id, total_imp, weighted_pos(3), weighted_n(3), max_rel_speed, is_prop]
        impact_acc: dict[tuple[int, int], list[Any]] = {}
        contact_pairs = 0

        for _ in range(max(0, substeps)):
            force_scale = 0.5 if self._halved_force_substeps > 0 else 1.0
            if self._halved_force_substeps > 0:
                self._halved_force_substeps -= 1

            # 1. Advance non-held dynamic props
            self._step_props(dt, grav, force_scale, impact_acc)

            # 2. Advance each soft body (clustered shape matching + room/prop contacts)
            for body in self._bodies:
                cp = self._step_soft_body(
                    body, asset, dt, sim_time, grav, grav_mag, up_vec, force_scale, impact_acc
                )
                contact_pairs += cp

            # 3. Soft-body to soft-body cluster separation when 2nd body is active
            if len(self._bodies) >= 2:
                contact_pairs += self._step_body_pair(
                    self._bodies[0], self._bodies[1], asset, dt, impact_acc
                )

        # Check numerical health (NaN / extreme speed -> §12 rollback)
        for b in self._bodies:
            if not (np.isfinite(b.pos).all() and np.isfinite(b.vel).all()):
                self._perform_rollback(cause=2, current_frame=frame)
                break
            max_v = float(np.linalg.norm(b.vel, axis=1).max())
            if max_v > self._caps.speed_cap * 2.5:
                self._perform_rollback(cause=3, current_frame=frame)
                break
        else:
            # Record healthy snapshot into ring buffer
            self._healthy_ring.append(
                (frame, [(b.body_id, b.pos.copy(), b.vel.copy()) for b in self._bodies])
            )

        self._last_contact_pairs = contact_pairs

        # Flush accumulated impact events above impact_min (§2.4)
        for (pa, pb), entry in impact_acc.items():
            body_id, total_imp, w_pos, w_n, max_vrel, is_prop = entry
            if total_imp < self._caps.impact_min:
                continue
            pos_avg = w_pos / total_imp
            n_len = float(np.linalg.norm(w_n))
            n_avg = (w_n / n_len) if n_len > 1e-6 else np.array([0.0, 1.0, 0.0], dtype=np.float32)
            self._pending_events.append(
                EventRecord(
                    type=EV_PROP_IMPACT if is_prop else EV_IMPACT,
                    body=body_id,
                    a=pa,
                    b=pb,
                    pos=(float(pos_avg[0]), float(pos_avg[1]), float(pos_avg[2])),
                    vec=(float(n_avg[0]), float(n_avg[1]), float(n_avg[2])),
                    magnitude=float(total_imp),
                    param=float(max_vrel),
                )
            )
            # Trigger flinch / dazed on big soft-body hits
            if (not is_prop) and body_id < len(self._bodies):
                hb = self._bodies[body_id]
                if total_imp > 3.2:
                    hb.dazed_timer = max(hb.dazed_timer, 0.75)
                    self._set_body_state(hb, STATE_DAZED)
                elif total_imp > 0.8 and hb.state not in (STATE_HELD, STATE_DAZED, STATE_FROZEN):
                    hb.flinch_timer = max(hb.flinch_timer, 0.25)
                    self._set_body_state(hb, STATE_FLINCH)

        # Build surface positions, face anchors, body records, props, markers
        surf_blocks = []
        anchor_blocks = []
        body_records: list[BodyRecord] = []
        dt_tick = substeps * dt

        for b in self._bodies:
            spos = b.pos[asset.surf_vert_ids]
            surf_blocks.append(spos)
            tv_anc = b.pos[asset.anchor_tet_verts]
            anc = np.sum(tv_anc * asset.anchor_bary[:, :, None], axis=1).astype(np.float32)
            anchor_blocks.append(anc)

            # Update state timers and body status
            self._update_body_state_machine(b, asset, dt_tick, grav_mag)

            # Compute tear_progress: max surface edge stretch / preset tear stretch (§2.4)
            e0 = spos[asset.surf_edges[:, 0]]
            e1 = spos[asset.surf_edges[:, 1]]
            cur_len = np.linalg.norm(e1 - e0, axis=1)
            max_stretch = float(np.max(cur_len / asset.surf_edge_rest_len))
            tear_thresh = _PRESET_PARAMS[b.preset]["tear_stretch"] * self._toughness
            b.tear_progress = max(0.0, (max_stretch - 1.0) / max(0.2, tear_thresh - 1.0))

            grabbed = self._grab is not None and self._grab.body_id == b.body_id
            pose_active = (
                self._pose_on
                and b.touching_support
                and grav_mag >= 2.0
                and b.dazed_timer <= 0.0
                and b.state != STATE_FROZEN
                and not grabbed
            )
            bflags = (
                (BODY_FLAG_GRABBED if grabbed else 0)
                | (BODY_FLAG_SUPPORT if b.touching_support else 0)
                | (BODY_FLAG_POSE_ACTIVE if pose_active else 0)
            )
            body_records.append(
                BodyRecord(
                    body=b.body_id,
                    state=b.state,
                    preset=b.preset,
                    flags=bflags,
                    tear_progress=float(b.tear_progress),
                    core_speed=float(b.core_speed),
                    n_pieces=1,
                    core_piece=b.piece_id,
                )
            )

        all_surf = (
            surf_blocks[0].astype(np.float32, copy=False)
            if len(surf_blocks) == 1
            else np.vstack(surf_blocks).astype(np.float32)
        )
        all_anchors = (
            anchor_blocks[0]
            if len(anchor_blocks) == 1
            else np.vstack(anchor_blocks).astype(np.float32)
        )

        # Props
        prop_records: list[PropRecord] = []
        for pid, ps in self._props.items():
            pflags = (
                (PROP_FLAG_HELD if (ps.held or ps.kinematic) else 0)
                | (PROP_FLAG_ASLEEP if ps.asleep else 0)
                | (PROP_FLAG_NEW if ps.is_new else 0)
            )
            ps.is_new = False
            prop_records.append(
                PropRecord(
                    prop=pid,
                    kind=ps.kind,
                    flags=pflags,
                    pos=(float(ps.pos[0]), float(ps.pos[1]), float(ps.pos[2])),
                    quat=(float(ps.quat[0]), float(ps.quat[1]), float(ps.quat[2]), float(ps.quat[3])),
                )
            )

        # Markers
        marker_records: list[MarkerRecord] = []
        if self._grab is not None and self._grab.surf_vert_global < len(all_surf):
            gp = all_surf[self._grab.surf_vert_global]
            marker_records.append(
                MarkerRecord(
                    slot=0,
                    kind=MARKER_GRAB,
                    point=(float(gp[0]), float(gp[1]), float(gp[2])),
                    target=(
                        float(self._grab.target[0]),
                        float(self._grab.target[1]),
                        float(self._grab.target[2]),
                    ),
                )
            )
        for slot, pin in self._pins.items():
            if pin.marker_surf_idx < len(all_surf):
                pp = all_surf[pin.marker_surf_idx]
                marker_records.append(
                    MarkerRecord(
                        slot=slot,
                        kind=pin.kind,
                        point=(float(pp[0]), float(pp[1]), float(pp[2])),
                        target=(float(pin.target[0]), float(pin.target[1]), float(pin.target[2])),
                    )
                )
        for em in self._emitters.values():
            marker_records.append(
                MarkerRecord(
                    slot=em.slot,
                    kind=em.kind,
                    point=(float(em.pos[0]), float(em.pos[1]), float(em.pos[2])),
                    target=(float(em.direction[0]), float(em.direction[1]), float(em.direction[2])),
                )
            )
        if self._active_ray is not None:
            rh = self._active_ray["hit"]
            rs = self._active_ray["start"]
            marker_records.append(
                MarkerRecord(
                    slot=int(self._active_ray["slot"]),
                    kind=MARKER_RAY_HIT,
                    point=(float(rh[0]), float(rh[1]), float(rh[2])),
                    target=(float(rs[0]), float(rs[1]), float(rs[2])),
                )
            )

        # Consume dirty flags
        topo_msg = self.get_topology() if self._topo_dirty else None
        self._topo_dirty = False
        vattr_msg = self.get_vertex_attr() if self._vattr_dirty else None
        self._vattr_dirty = False
        scene_changed = self._scene_dirty
        self._scene_dirty = False
        discontinuity = self._discontinuity_next
        self._discontinuity_next = False
        rollback = self._rollback_next
        rollback_cause = self._rollback_cause
        rollback_restored = self._rollback_restored_frame
        self._rollback_next = False
        self._rollback_cause = 0
        self._rollback_restored_frame = 0
        events = self._pending_events
        self._pending_events = []

        return TickOutput(
            topo_epoch=self._topo_epoch,
            pos=all_surf,
            anchors=all_anchors,
            bodies=body_records,
            props=prop_records,
            markers=marker_records,
            events=events,
            topology=topo_msg,
            topo_diff=None,
            vertex_attr=vattr_msg,
            scene_changed=scene_changed,
            discontinuity=discontinuity,
            rollback=rollback,
            rollback_cause=rollback_cause,
            rollback_restored_frame=rollback_restored,
            k_iters=1,
            k_burst=False,
            i_self=0,
            contact_pairs=contact_pairs,
            contact_rows=contact_pairs,
            dat_refreshes=0,
            overflows=0,
            grace_pairs=0,
            gpu_mem_mb=0.0,
        )

    def _add_impact(
        self,
        acc: dict[tuple[int, int], list[Any]],
        pa: int,
        pb: int,
        body_id: int,
        impulse: float,
        pos: np.ndarray,
        normal: np.ndarray,
        rel_speed: float,
        is_prop: bool,
    ) -> None:
        if impulse <= 1e-6:
            return
        key = (pa, pb)
        entry = acc.get(key)
        if entry is None:
            acc[key] = [
                body_id,
                impulse,
                pos.astype(np.float32) * impulse,
                normal.astype(np.float32) * impulse,
                rel_speed,
                is_prop,
            ]
        else:
            entry[1] += impulse
            entry[2] += pos * impulse
            entry[3] += normal * impulse
            if rel_speed > entry[4]:
                entry[4] = rel_speed

    def _step_props(
        self,
        dt: float,
        grav: np.ndarray,
        force_scale: float,
        impact_acc: dict[tuple[int, int], list[Any]],
    ) -> None:
        props_list = list(self._props.values())
        for ps in props_list:
            if ps.held or ps.kinematic:
                continue
            ps.vel += grav * dt
            # Emitter fields on props
            for em in self._emitters.values():
                d = ps.pos - em.pos
                dist = float(np.linalg.norm(d))
                if dist > 1.3:
                    continue
                fall = math.exp(-dist * 1.4) * force_scale
                if em.kind == MARKER_FAN:
                    ps.vel += em.direction * (14.0 * fall * dt)
                else:  # vortex
                    tangent = np.cross(em.direction, d)
                    tn = float(np.linalg.norm(tangent))
                    if tn > 1e-4:
                        ps.vel += (tangent / tn) * (10.0 * fall * dt) - (d / max(0.08, dist)) * (6.0 * fall * dt)
            ps.vel *= 0.9985
            ps.omega *= 0.995
            sp = float(np.linalg.norm(ps.vel))
            if sp > self._caps.speed_cap:
                ps.vel *= self._caps.speed_cap / sp
            ps.pos += ps.vel * dt
            ps.quat = _integrate_quat(ps.quat, ps.omega, dt)

            # Room boundary collisions for prop
            r = ps.size[0] if ps.shape == "sphere" else (
                max(ps.size[0], ps.size[1]) if ps.shape == "capsule" else max(ps.size)
            )
            planes = (
                (0, 1, float(self._room_min[1]) + r, 1.0),
                (1, 1, float(self._room_max[1]) - r, -1.0),
                (2, 0, float(self._room_min[0]) + r, 1.0),
                (3, 0, float(self._room_max[0]) - r, -1.0),
                (4, 2, float(self._room_min[2]) + r, 1.0),
                (5, 2, float(self._room_max[2]) - r, -1.0),
            )
            for plane_id, axis, bound, sign in planes:
                pen = (bound - float(ps.pos[axis])) * sign
                if pen > 0.0:
                    ps.pos[axis] = bound
                    vn = float(ps.vel[axis]) * sign
                    if vn < 0.0:
                        rel_v = -vn
                        imp = ps.mass * (1.0 + ps.restitution) * rel_v
                        ps.vel[axis] = -float(ps.vel[axis]) * ps.restitution
                        normal = np.zeros(3, dtype=np.float32)
                        normal[axis] = sign
                        # Tangential friction + rolling spin
                        vt = ps.vel - float(np.dot(ps.vel, normal)) * normal
                        ps.vel -= vt * (ps.friction * 0.22)
                        ps.omega += np.cross(normal, vt) * (0.25 / max(0.03, r))
                        hit_pt = ps.pos.copy()
                        hit_pt[axis] -= sign * r
                        self._add_impact(
                            impact_acc,
                            prop_party(ps.prop_id),
                            plane_party(plane_id),
                            0xFF,
                            imp,
                            hit_pt,
                            normal,
                            rel_v,
                            True,
                        )
            ps.asleep = float(np.linalg.norm(ps.vel)) < 0.03 and float(np.linalg.norm(ps.omega)) < 0.08

        # Simple prop-prop elastic collisions
        n_p = len(props_list)
        for i in range(n_p):
            a = props_list[i]
            ra = a.bounding_radius()
            for j in range(i + 1, n_p):
                b = props_list[j]
                if (a.held or a.kinematic) and (b.held or b.kinematic):
                    continue
                rb = b.bounding_radius()
                diff = b.pos - a.pos
                dist = float(np.linalg.norm(diff))
                min_d = ra + rb
                if 1e-6 < dist < min_d:
                    n = diff / dist
                    overlap = min_d - dist
                    inv_ma = 0.0 if (a.held or a.kinematic) else (1.0 / a.mass)
                    inv_mb = 0.0 if (b.held or b.kinematic) else (1.0 / b.mass)
                    inv_sum = inv_ma + inv_mb
                    if inv_sum <= 0.0:
                        continue
                    a.pos -= n * (overlap * inv_ma / inv_sum)
                    b.pos += n * (overlap * inv_mb / inv_sum)
                    vn = float(np.dot(b.vel - a.vel, n))
                    if vn < 0.0:
                        e = 0.5 * (a.restitution + b.restitution)
                        j_imp = -(1.0 + e) * vn / inv_sum
                        a.vel -= n * (j_imp * inv_ma)
                        b.vel += n * (j_imp * inv_mb)
                        a.asleep = False
                        b.asleep = False
                        mid = a.pos + n * ra
                        self._add_impact(
                            impact_acc,
                            prop_party(a.prop_id),
                            prop_party(b.prop_id),
                            0xFF,
                            j_imp,
                            mid,
                            n,
                            -vn,
                            True,
                        )

    def _step_soft_body(
        self,
        body: _SoftBody,
        asset: _BoopAsset,
        dt: float,
        sim_time: float,
        grav: np.ndarray,
        grav_mag: float,
        up_vec: np.ndarray,
        force_scale: float,
        impact_acc: dict[tuple[int, int], list[Any]],
    ) -> int:
        params = _PRESET_PARAMS[body.preset]
        pos = body.pos
        vel = body.vel

        # 1. External accelerations (gravity + emitters)
        vel += grav[None, :] * dt

        for em in self._emitters.values():
            diff = pos - em.pos[None, :]
            dist = np.linalg.norm(diff, axis=1)
            mask = dist < 1.35
            if np.any(mask):
                fall = np.exp(-dist[mask] * 1.45).astype(np.float32) * force_scale
                if em.kind == MARKER_FAN:
                    vel[mask] += em.direction[None, :] * (fall[:, None] * (16.0 * dt))
                else:
                    tang = np.cross(em.direction[None, :], diff[mask])
                    tn = np.maximum(1e-4, np.linalg.norm(tang, axis=1))
                    d_safe = np.maximum(0.08, dist[mask])
                    vel[mask] += (
                        (tang / tn[:, None]) * (12.0 * dt)
                        - (diff[mask] / d_safe[:, None]) * (7.0 * dt)
                    ) * fall[:, None]

        # 2. Grab Gaussian spring force
        grabbed = self._grab is not None and self._grab.body_id == body.body_id
        if grabbed and self._grab is not None:
            g = self._grab
            cur_pt = pos[g.tet_vert]
            pull = g.target - cur_pt
            # Damped PD spring toward cursor target
            k_grab = 420.0 * force_scale
            c_grab = 26.0
            acc_pull = pull[None, :] * k_grab - vel * c_grab
            vel += (g.weights[:, None] * acc_pull) * dt

        # 3. Pin / anchor springs
        pinned_core = False
        for pin in self._pins.values():
            if pin.body_id != body.body_id:
                continue
            ids = pin.tet_verts
            if len(ids) == 1:
                v0 = int(ids[0])
                if asset.core_vert_mask[v0]:
                    pinned_core = True
                delta = pin.target - pos[v0]
                vel[v0] += (delta * (520.0 * pin.weight * force_scale) - vel[v0] * 28.0) * dt
            else:
                pinned_core = True
                centroid = pos[ids].mean(axis=0)
                delta = pin.target - centroid
                vel[ids] += (delta[None, :] * (380.0 * pin.weight * force_scale) - vel[ids] * 24.0) * dt

        # 4. Predict unconstrained positions (PBD)
        prev_pos = pos.copy()
        vel *= params["damping"]
        # Speed cap before position integration (§7)
        speed2 = np.einsum("ij,ij->i", vel, vel)
        cap = self._caps.speed_cap
        over = speed2 > (cap * cap)
        if np.any(over):
            vel[over] *= (cap / np.sqrt(speed2[over]))[:, None]
        pos += vel * dt

        # 5. Fast vectorized 8-cluster co-rotated shape matching (7 parts + 1 global)
        centers = asset.Wm_norm_T @ pos  # (8, 3)
        body.cluster_centers = centers[:7].copy()
        A_all = (pos.T @ asset.WQ_flat).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        U, _, Vt = np.linalg.svd(A_all)
        R = U @ Vt  # (8, 3, 3)
        dets = np.linalg.det(R)
        neg = dets < 0.0
        if np.any(neg):
            U[neg, :, 2] *= -1.0
            R[neg] = U[neg] @ Vt[neg]

        body.core_rot = R[1].copy()  # torso cluster rotation
        R_parts_T = np.ascontiguousarray(R[:7].transpose(0, 2, 1)).reshape(21, 3)
        goal_part = asset.W_part @ centers[:7] + asset.Wq_part_flat @ R_parts_T
        goal_global = centers[7][None, :] + asset.q_global @ R[7].T
        gb = params["global_blend"]
        goal = (1.0 - gb) * goal_part + gb * goal_global

        # Per-vertex frost/soften stiffness modulation
        stiff_base = params["stiffness"]
        if body.vattr[:, 0].any() or body.vattr[:, 1].any():
            frost_f = body.vattr[:, 0].astype(np.float32) * (1.0 / 255.0)
            soft_f = body.vattr[:, 1].astype(np.float32) * (1.0 / 255.0)
            stiff = np.full(len(pos), stiff_base, dtype=np.float32)
            stiff[asset.surf_vert_ids] = np.clip(
                stiff_base * (1.0 + 2.2 * frost_f - 0.65 * soft_f), 0.05, 0.92
            )
            stiff_col: Any = stiff[:, None]
        else:
            stiff_col = stiff_base

        # 6. Upright pose rig (§9: only when touching support, |g| >= 2, not grabbed/dazed/frozen)
        if (
            self._pose_on
            and body.touching_support
            and grav_mag >= 2.0
            and body.dazed_timer <= 0.0
            and body.state != STATE_FROZEN
            and not grabbed
            and not pinned_core
        ):
            R_up = _rotation_align_up(R[1], up_vec)
            breath = 1.0 + 0.012 * math.sin(sim_time * 2.4 + body.body_id * 1.1)
            inv_sq_b = 1.0 / math.sqrt(breath)
            R_up_b = R_up.copy()
            R_up_b[:, 0] *= inv_sq_b
            R_up_b[:, 1] *= breath
            R_up_b[:, 2] *= inv_sq_b
            pose_goal = centers[7][None, :] + asset.q_global @ R_up_b.T
            # Standing legs push off the supporting plane (floor or ceiling on flip)
            # without ever pulling back to a fixed horizontal spot in the room (§9).
            if up_vec[1] > 0.5:
                min_pg_y = float(pose_goal[:, 1].min())
                if min_pg_y < 0.0:
                    pose_goal[:, 1] -= min_pg_y
            elif up_vec[1] < -0.5:
                max_pg_y = float(pose_goal[:, 1].max())
                ceil_y = float(self._room_max[1])
                if max_pg_y > ceil_y:
                    pose_goal[:, 1] -= (max_pg_y - ceil_y)
            pg = params["pose_gain"] * force_scale
            if body.getup_timer > 0.0:
                pg *= 1.4
            goal = (1.0 - pg) * goal + pg * pose_goal

        # PBD shape-matching projection
        pos += (goal - pos) * stiff_col

        # Capture pre-contact velocity for accurate impact restitution & impulse
        inv_dt = 1.0 / dt
        v_pre = (pos - prev_pos) * inv_dt

        # 7. Room 6-plane contacts + sticky plane adhesion + accumulated impulse
        contact_pairs = 0
        touching_support = False
        soft_p = soft_party(body.body_id, body.piece_id)
        restit = params["restitution"]
        fric = params["friction"]

        room_planes = (
            (0, 1, float(self._room_min[1]), 1.0),
            (1, 1, float(self._room_max[1]), -1.0),
            (2, 0, float(self._room_min[0]), 1.0),
            (3, 0, float(self._room_max[0]), -1.0),
            (4, 2, float(self._room_min[2]), 1.0),
            (5, 2, float(self._room_max[2]), -1.0),
        )
        hit_records: list[tuple[int, int, float, np.ndarray]] = []
        glue_updated = False
        for plane_id, axis, coord, sign in room_planes:
            pen = (coord - pos[:, axis]) * sign
            hit = pen > 0.0
            if not np.any(hit):
                continue
            hit_idx = np.nonzero(hit)[0]
            contact_pairs += len(hit_idx)
            if grav_mag > 1e-3 and float(up_vec[axis] * sign) > 0.5:
                if np.any(asset.support_vert_mask[hit_idx]):
                    touching_support = True
            pos[hit_idx, axis] = coord
            hit_records.append((plane_id, axis, sign, hit_idx))

        # Derive consistent PBD velocity from constrained displacement
        vel[:] = (pos - prev_pos) * inv_dt

        # Apply restitution, Coulomb friction, sticky goo, and accumulate impulses
        for plane_id, axis, sign, hit_idx in hit_records:
            vn_in = v_pre[hit_idx, axis] * sign
            closing = vn_in < -0.08
            if np.any(closing):
                c_idx = hit_idx[closing]
                rel_v = -vn_in[closing]
                # Apply bounce only above small rest threshold so resting contact is rock-still
                bounce_mask = rel_v > 0.35
                if np.any(bounce_mask):
                    b_idx = c_idx[bounce_mask]
                    vel[b_idx, axis] = sign * rel_v[bounce_mask] * restit
                dv_n = rel_v * (1.0 + np.where(bounce_mask, restit, 0.0))
                imp_per_v = asset.vert_mass[c_idx] * dv_n
                total_imp = float(imp_per_v.sum())
                if total_imp > 1e-6:
                    w_pos = (pos[c_idx] * imp_per_v[:, None]).sum(axis=0) / total_imp
                    normal = np.zeros(3, dtype=np.float32)
                    normal[axis] = sign
                    self._add_impact(
                        impact_acc,
                        soft_p,
                        plane_party(plane_id),
                        body.body_id,
                        total_imp,
                        w_pos,
                        normal,
                        float(rel_v.max()),
                        False,
                    )

            is_sticky = plane_id in self._sticky_surfaces
            tan_keep = 0.08 if is_sticky else max(0.2, 1.0 - fric * 0.45)
            for t_ax in (0, 1, 2):
                if t_ax != axis:
                    vel[hit_idx, t_ax] *= tan_keep
            if is_sticky:
                vel[hit_idx, axis] *= 0.1
                s_idx = asset.global_to_surf[hit_idx]
                s_idx = s_idx[s_idx >= 0]
                if len(s_idx):
                    body.vattr[s_idx, 2] = np.maximum(body.vattr[s_idx, 2], 235)
                    glue_updated = True

        if glue_updated:
            self._vattr_dirty = True

        # 8. Two-way soft-body <-> prop collisions
        for ps in self._props.values():
            contact_pairs += self._collide_body_prop(body, ps, asset, dt, inv_dt, impact_acc)

        body.touching_support = touching_support
        core_vel = asset.Wm_norm_T[1] @ vel
        body.core_speed = float(np.linalg.norm(core_vel))
        return contact_pairs

    def _collide_body_prop(
        self,
        body: _SoftBody,
        ps: _PropState,
        asset: _BoopAsset,
        dt: float,
        inv_dt: float,
        impact_acc: dict[tuple[int, int], list[Any]],
    ) -> int:
        pos = body.pos
        vel = body.vel
        r_bound = ps.bounding_radius()
        diff = pos - ps.pos[None, :]
        # Fast broad-phase sphere reject
        d2 = np.sum(diff * diff, axis=1)
        cand = d2 < (r_bound + 0.02) ** 2
        if not np.any(cand):
            return 0
        cand_idx = np.nonzero(cand)[0]
        rel = diff[cand_idx]

        if ps.shape == "sphere":
            r = max(0.015, ps.size[0])
            dist = np.maximum(1e-6, np.linalg.norm(rel, axis=1))
            pen = r - dist
            hit_local = pen > 0.0
            if not np.any(hit_local):
                return 0
            hit_idx = cand_idx[hit_local]
            normals = rel[hit_local] / dist[hit_local, None]
            depths = pen[hit_local]
        elif ps.shape == "capsule":
            R = _quat_to_mat3(ps.quat)
            axis = R[:, 1]  # local +Y capsule axis (§2.4)
            half_h = max(0.0, ps.size[1])
            r = max(0.015, ps.size[0])
            proj = np.clip(rel @ axis, -half_h, half_h)
            closest = proj[:, None] * axis[None, :]
            delta = rel - closest
            dist = np.maximum(1e-6, np.linalg.norm(delta, axis=1))
            pen = r - dist
            hit_local = pen > 0.0
            if not np.any(hit_local):
                return 0
            hit_idx = cand_idx[hit_local]
            normals = delta[hit_local] / dist[hit_local, None]
            depths = pen[hit_local]
        else:  # rounded box
            R = _quat_to_mat3(ps.quat)
            local = rel @ R  # world -> local
            half = np.asarray(ps.size, dtype=np.float32)
            clamped = np.clip(local, -half[None, :], half[None, :])
            inside = np.all(np.abs(local) < half[None, :], axis=1)
            if not np.any(inside):
                return 0
            hit_idx = cand_idx[inside]
            loc_in = local[inside]
            margins = half[None, :] - np.abs(loc_in)
            min_ax = np.argmin(margins, axis=1)
            depths = margins[np.arange(len(hit_idx)), min_ax]
            n_loc = np.zeros_like(loc_in)
            signs = np.where(loc_in[np.arange(len(hit_idx)), min_ax] >= 0.0, 1.0, -1.0)
            n_loc[np.arange(len(hit_idx)), min_ax] = signs
            normals = n_loc @ R.T

        # Push vertices out and exchange momentum
        pos[hit_idx] += normals * depths[:, None]
        v_rel = vel[hit_idx] - ps.vel[None, :]
        vn = np.einsum("ij,ij->i", v_rel, normals)
        closing = vn < 0.0
        if np.any(closing):
            c_idx = hit_idx[closing]
            c_n = normals[closing]
            c_vn = -vn[closing]
            e = 0.5 * (ps.restitution + _PRESET_PARAMS[body.preset]["restitution"])
            m_v = asset.vert_mass[c_idx]
            if ps.held or ps.kinematic:
                dv_v = (1.0 + e) * c_vn
                vel[c_idx] += c_n * dv_v[:, None]
                imp_vec = (m_v * dv_v)[:, None] * c_n
            else:
                # Two-way mass-weighted impulse exchange
                inv_mv = 1.0 / m_v
                inv_mp = 1.0 / ps.mass
                j_scalar = (1.0 + e) * c_vn / (inv_mv + inv_mp * len(c_idx) * 0.25)
                vel[c_idx] += c_n * (j_scalar * inv_mv)[:, None]
                imp_vec = j_scalar[:, None] * c_n
                ps.vel -= imp_vec.sum(axis=0) * inv_mp
                ps.asleep = False

            imp_mags = np.linalg.norm(imp_vec, axis=1)
            total_imp = float(imp_mags.sum())
            if total_imp > 1e-6:
                w_pos = (pos[c_idx] * imp_mags[:, None]).sum(axis=0) / total_imp
                w_n = imp_vec.sum(axis=0) / total_imp
                self._add_impact(
                    impact_acc,
                    soft_party(body.body_id, body.piece_id),
                    prop_party(ps.prop_id),
                    body.body_id,
                    total_imp,
                    w_pos,
                    w_n,
                    float(c_vn.max()),
                    False,
                )
        return len(hit_idx)

    def _step_body_pair(
        self,
        a: _SoftBody,
        b: _SoftBody,
        asset: _BoopAsset,
        dt: float,
        impact_acc: dict[tuple[int, int], list[Any]],
    ) -> int:
        pairs = 0
        for ca in range(7):
            pa = a.cluster_centers[ca]
            ra = float(asset.cluster_rest_radii[ca]) * 0.82
            for cb in range(7):
                pb = b.cluster_centers[cb]
                rb = float(asset.cluster_rest_radii[cb]) * 0.82
                diff = pb - pa
                dist = float(np.linalg.norm(diff))
                min_d = ra + rb
                if 1e-5 < dist < min_d:
                    n = diff / dist
                    pen = min_d - dist
                    wa = asset.W_part[:, ca : ca + 1]
                    wb = asset.W_part[:, cb : cb + 1]
                    a.pos -= wa * (n[None, :] * (0.35 * pen))
                    b.pos += wb * (n[None, :] * (0.35 * pen))
                    va = asset.Wm_norm_T[ca] @ a.vel
                    vb = asset.Wm_norm_T[cb] @ b.vel
                    vn = float(np.dot(vb - va, n))
                    if vn < 0.0:
                        dv = -0.65 * vn
                        a.vel -= wa * (n[None, :] * dv)
                        b.vel += wb * (n[None, :] * dv)
                        mid = 0.5 * (pa + pb)
                        imp = 0.4 * dv
                        self._add_impact(
                            impact_acc,
                            soft_party(a.body_id, a.piece_id),
                            soft_party(b.body_id, b.piece_id),
                            a.body_id,
                            imp,
                            mid,
                            -n,
                            -vn,
                            False,
                        )
                    pairs += 1
        return pairs

    def _update_body_state_machine(
        self, body: _SoftBody, asset: _BoopAsset, dt_tick: float, grav_mag: float
    ) -> None:
        if self._grab is not None and self._grab.body_id == body.body_id:
            self._set_body_state(body, STATE_HELD)
            return
        if float(body.vattr[:, 0].mean()) > 95.0:
            self._set_body_state(body, STATE_FROZEN)
            return
        if not self._pose_on:
            self._set_body_state(body, STATE_LIMP)
            return

        if body.dazed_timer > 0.0:
            body.dazed_timer = max(0.0, body.dazed_timer - dt_tick)
            if body.dazed_timer == 0.0:
                body.getup_timer = 0.45
                self._set_body_state(body, STATE_GET_UP)
            return
        if body.flinch_timer > 0.0:
            body.flinch_timer = max(0.0, body.flinch_timer - dt_tick)
            if body.flinch_timer == 0.0:
                self._set_body_state(body, STATE_IDLE)
            return
        if body.getup_timer > 0.0:
            body.getup_timer = max(0.0, body.getup_timer - dt_tick)
            if body.getup_timer == 0.0:
                self._set_body_state(body, STATE_IDLE)
            return

        if (not body.touching_support) and (body.core_speed > 0.45 or grav_mag < 2.0):
            self._set_body_state(body, STATE_AIRBORNE)
        else:
            self._set_body_state(body, STATE_IDLE)

    # ------------------------------------------------------------------
    # State queries & test metrics
    # ------------------------------------------------------------------

    def get_topology(self, *, resync: bool = False) -> TopologyMsg:
        asset = self._require_asset()
        n0 = len(asset.surf_rest)
        n_b = len(self._bodies)
        tris = np.vstack([asset.surf_tris + i * n0 for i in range(n_b)]).astype(np.uint32)
        rest = np.vstack([asset.surf_rest for _ in range(n_b)]).astype(np.float32)
        weld = np.arange(n0 * n_b, dtype=np.uint32)
        piece = np.concatenate(
            [np.full(n0, b.piece_id, dtype=np.uint16) for b in self._bodies]
        )
        body_arr = np.concatenate(
            [np.full(n0, b.body_id, dtype=np.uint8) for b in self._bodies]
        )
        part_arr = np.concatenate([asset.surf_part for _ in range(n_b)]).astype(np.uint8)
        tri_mat = np.zeros(len(tris), dtype=np.uint8)
        return TopologyMsg(
            topo_epoch=self._topo_epoch,
            n_bodies=n_b,
            tri=tris,
            rest_pos=rest,
            weld=weld,
            piece=piece,
            body=body_arr,
            part=part_arr,
            tri_material=tri_mat,
            flags=1 if resync else 0,
        )

    def get_vertex_attr(self) -> VertexAttrMsg:
        attrs = (
            self._bodies[0].vattr.copy()
            if len(self._bodies) == 1
            else np.vstack([b.vattr for b in self._bodies]).astype(np.uint8)
        )
        return VertexAttrMsg(topo_epoch=self._topo_epoch, attrs=attrs)

    def get_scene_state(self) -> BackendSceneState:
        asset = self._require_asset()
        n_anc = len(self._caps.anchors)
        bodies_meta = [
            {"id": b.body_id, "kind": "buddy", "anchor_first": i * n_anc}
            for i, b in enumerate(self._bodies)
        ]
        props_meta = [
            {
                "id": ps.prop_id,
                "kind": ps.kind,
                "shape": ps.shape,
                "size": [float(ps.size[0]), float(ps.size[1]), float(ps.size[2])],
                "round": float(ps.round_r),
                "colour": ps.colour,
            }
            for ps in self._props.values()
        ]
        g = self._gravity_vec()
        return BackendSceneState(
            preset=self._preset,
            toughness=self._toughness,
            gravity_mode=self._gravity_mode,
            time_scale=self._time_scale,
            gravity=(float(g[0]), float(g[1]), float(g[2])),
            bodies=bodies_meta,
            parts=list(asset.part_names),
            props=props_meta,
            sticky_surfaces=list(self._sticky_surfaces),
        )

    def compute_metrics(
        self, frame: int, sim_time: float, frame_ms: float
    ) -> dict[str, Any]:
        asset = self._require_asset()
        grav = self._gravity_vec()
        grav_mag = float(np.linalg.norm(grav))
        up_vec = (-grav / grav_mag) if grav_mag > 1e-3 else np.array([0.0, 1.0, 0.0], dtype=np.float32)

        depth_max = 0.0
        inverted_total = 0
        vol_ratios: list[float] = []
        uprights: list[bool] = []
        head_heights: list[float] = []
        kes: list[float] = []
        max_speed = 0.0
        max_tp = 0.0
        has_nan = False

        for b in self._bodies:
            if not (np.isfinite(b.pos).all() and np.isfinite(b.vel).all()):
                has_nan = True
            # Penetration depth against room boundaries (m -> mm)
            d_lo = np.maximum(0.0, self._room_min[None, :] - b.pos)
            d_hi = np.maximum(0.0, b.pos - self._room_max[None, :])
            depth_max = max(depth_max, float(max(d_lo.max(), d_hi.max())) * 1000.0)

            vols = _tet_signed_volumes(b.pos, asset.tets)
            inverted_total += int(np.count_nonzero(vols <= 0.0))
            vol_ratios.append(round(float(vols.sum()) / max(1e-8, asset.rest_volume), 4))

            head_c = np.sum(
                b.pos[asset.anchor_tet_verts[0]] * asset.anchor_bary[0][:, None], axis=0
            )
            head_h = float(head_c[1]) if up_vec[1] >= 0 else float(self._room_max[1] - head_c[1])
            head_heights.append(round(head_h, 4))
            up_dot = float(np.dot(b.core_rot[:, 1], up_vec))
            is_upright = (head_h >= 0.85 * asset.rest_head_y) and (up_dot >= math.cos(math.radians(15.0)))
            uprights.append(bool(is_upright))

            v2 = np.sum(b.vel * b.vel, axis=1)
            ke = float(0.5 * np.sum(asset.vert_mass * v2))
            kes.append(round(ke, 5))
            max_speed = max(max_speed, float(np.sqrt(v2.max())))
            max_tp = max(max_tp, float(b.tear_progress))

        ke_props: dict[str, float] = {}
        for pid, ps in self._props.items():
            ke_p = 0.5 * ps.mass * float(np.dot(ps.vel, ps.vel))
            ke_props[str(pid)] = round(ke_p, 5)
            max_speed = max(max_speed, float(np.linalg.norm(ps.vel)))

        return {
            "i_self": 0,
            "i_self_grace": 0,
            "depth_mm": round(depth_max, 4),
            "depth_prop_mm": 0.0,
            "inverted": inverted_total,
            "volume_ratio": vol_ratios,
            "upright": uprights,
            "head_height": head_heights,
            "ke": kes,
            "ke_props": ke_props,
            "max_speed": round(max_speed, 4),
            "tear_progress": round(max_tp, 4),
            "seam_gap_max_mm": 0.0,
            "grace_pairs": 0,
            "grace_s_min_mm": 0.0,
            "n_pieces": len(self._bodies),
            "contact_rows": self._last_contact_pairs,
            "contact_pairs": self._last_contact_pairs,
            "k_iters": 1,
            "rollbacks": self._rollback_count,
            "nan": has_nan,
            "step_ratio": 1.0,
            "gpu_mem_mb": 0.0,
        }
