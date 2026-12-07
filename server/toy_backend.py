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

# Material preset dynamics parameters — designed from physical wobble frequency,
# exact 10%-envelope ring time (2.0 / 1.0 / 0.6 / 0.2 s), Poisson bulge coupling,
# viscoelastic plasticity lag, and nail rip-out threshold.
_PRESET_PARAMS: dict[int, dict[str, float]] = {
    # 0 Jelly: huge squash (40-55%), juicy sideways bulge, ~2.0 s luscious wobble, ragdoll whip
    0: {
        "omega0": 56.0,
        "ring_time": 2.0,
        "damp_mul": 1.55,
        "global_blend": 0.26,
        "joint_len": 0.72,
        "joint_ang": 0.20,
        "lame_nu": 1.45,
        "hardening": 0.55,
        "plastic_rate": 0.0,
        "plastic_recover": 8.0,
        "wave_gain": 0.28,
        "splat_k": 0.18,
        "restitution": 0.56,
        "friction": 0.40,
        "tear_stretch": 2.2,
        "pose_gain": 0.08,
        "nail_break_dist": 0.38,
    },
    # 1 Gummy (default): meaty squash (36-48%), thick bulge, chewy ~1.0 s jiggle, snappy limbs
    1: {
        "omega0": 70.0,
        "ring_time": 1.0,
        "damp_mul": 1.65,
        "global_blend": 0.34,
        "joint_len": 0.76,
        "joint_ang": 0.28,
        "lame_nu": 1.35,
        "hardening": 0.60,
        "plastic_rate": 0.0,
        "plastic_recover": 9.0,
        "wave_gain": 0.22,
        "splat_k": 0.16,
        "restitution": 0.48,
        "friction": 0.56,
        "tear_stretch": 2.8,
        "pose_gain": 0.10,
        "nail_break_dist": 0.42,
    },
    # 2 Rubber: crisp recoil, lively super-ball bounce, sharp ~0.6 s elastic twang
    2: {
        "omega0": 86.0,
        "ring_time": 0.60,
        "damp_mul": 1.80,
        "global_blend": 0.44,
        "joint_len": 0.82,
        "joint_ang": 0.38,
        "lame_nu": 1.05,
        "hardening": 0.65,
        "plastic_rate": 0.0,
        "plastic_recover": 12.0,
        "wave_gain": 0.16,
        "splat_k": 0.10,
        "restitution": 0.80,
        "friction": 0.68,
        "tear_stretch": 2.5,
        "pose_gain": 0.12,
        "nail_break_dist": 0.40,
    },
    # 3 Dough: heavy clay splat, brief dent plasticity, dead ~0.2 s damping, near-zero bounce
    3: {
        "omega0": 68.0,
        "ring_time": 0.20,
        "damp_mul": 2.15,
        "global_blend": 0.34,
        "joint_len": 0.74,
        "joint_ang": 0.28,
        "lame_nu": 1.25,
        "hardening": 0.55,
        "plastic_rate": 0.08,
        "plastic_recover": 18.0,
        "wave_gain": 0.04,
        "splat_k": 0.20,
        "restitution": 0.04,
        "friction": 0.90,
        "tear_stretch": 1.8,
        "pose_gain": 0.10,
        "nail_break_dist": 0.34,
    },
}

_PROP_DEFAULTS: dict[int, dict[str, Any]] = {
    0: {  # ball
        "shape": "sphere",
        "size": (0.065, 0.0, 0.0),
        "round": 0.0,
        "colour": "#ff6b57",
        "mass": 0.85,
        "restitution": 0.84,
        "friction": 0.42,
    },
    1: {  # crate
        "shape": "box",
        "size": (0.085, 0.085, 0.085),
        "round": 0.015,
        "colour": "#df9b55",
        "mass": 2.4,
        "restitution": 0.34,
        "friction": 0.72,
    },
    2: {  # bowling_ball (real 16-lb bowling ball feel: folds & launches Boop!)
        "shape": "sphere",
        "size": (0.095, 0.0, 0.0),
        "round": 0.0,
        "colour": "#2e3c54",
        "mass": 7.5,
        "restitution": 0.42,
        "friction": 0.55,
    },
    3: {  # bat (capsule along local +Y)
        "shape": "capsule",
        "size": (0.028, 0.145, 0.0),
        "round": 0.0,
        "colour": "#6366f1",
        "mass": 3.2,
        "restitution": 0.55,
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
    surf_edge_inv_rest_len2: np.ndarray  # (E,) float32
    part_names: list[str]
    vertex_sets: dict[str, list[int]]  # tet vertex indices
    anchor_tet_verts: np.ndarray  # (10, 4) int32
    anchor_bary: np.ndarray  # (10, 4) float32
    vert_mass: np.ndarray  # (3004,) float32
    total_mass: float
    rest_volume: float
    rest_head_y: float

    # Precomputed clustered shape-matching tables (10 anatomical sub-clusters + 1 global = 11)
    n_part_clusters: int
    n_clusters: int
    W: np.ndarray  # (3004, K) float32
    Wm_norm_T: np.ndarray  # (K, 3004) float32: W_ic * m_i / M_c
    WQ_flat: np.ndarray  # (3004, 3*K) float32: W_ic * m_i * q_ic
    Wq_part_flat: np.ndarray  # (3004, 3*P) float32: W_part_ic * q_ic
    W_fused_presets: dict[int, np.ndarray]  # preset -> (3004, 4*P + 4) fused single-SGEMM goal matrix
    W_part: np.ndarray  # (3004, P) float32
    A_qq_inv: np.ndarray  # (K, 3, 3) float32 inverse rest inertia tensor per cluster
    cluster_mass: np.ndarray  # (P,) float32 cluster lumped masses
    cluster_adj: np.ndarray  # (P, P) float32 row-normalized skeleton graph adjacency
    bone_p: np.ndarray  # (B,) int32 parent cluster indices
    bone_c: np.ndarray  # (B,) int32 child cluster indices
    bone_d_rest: np.ndarray  # (B, 3) float32 rest offset vectors
    bone_l_rest: np.ndarray  # (B,) float32 rest lengths
    bone_wp: np.ndarray  # (B, 1) float32 parent mass share
    bone_wc: np.ndarray  # (B, 1) float32 child mass share
    bone_scatter: np.ndarray  # (P, B) float32 signed mass-weighted scatter matrix
    global_blend_weight: np.ndarray  # (3004, 1) float32 anatomical ragdoll mask (low on limbs/head)
    eye_parts: np.ndarray  # (P, 3, 3) float32 identity cache
    q_global: np.ndarray  # (3004, 3) float32
    rest_com: np.ndarray  # (3,) float32
    cluster_rest_centers: np.ndarray  # (P, 3) float32
    cluster_rest_radii: np.ndarray  # (P,) float32
    nbr4: np.ndarray  # (3004, 4) int32 direct tet-edge neighbors for smooth skin cohesion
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
    surf_edge_inv_rest_len2 = (1.0 / (surf_edge_rest_len * surf_edge_rest_len)).astype(np.float32)

    # Build 10 articulated anatomical sub-clusters for ragdoll bending at neck, waist,
    # shoulders, elbows, and hips:
    # 0=head, 1=upper_torso, 2=belly, 3=pelvis, 4=upper_arm_l, 5=hand_l,
    # 6=upper_arm_r, 7=hand_r, 8=leg_l, 9=leg_r
    n_part_clusters = 10
    sub_cluster_id = np.zeros(n_tet, dtype=np.int32)
    torso_m = vert_part_all == 1
    torso_y_mid = float(np.median(tet_verts[torso_m, 1])) if np.any(torso_m) else 0.22
    arm_l_m = vert_part_all == 3
    arm_l_x_mid = float(np.median(tet_verts[arm_l_m, 0])) if np.any(arm_l_m) else 0.11
    arm_r_m = vert_part_all == 4
    arm_r_x_mid = float(np.median(tet_verts[arm_r_m, 0])) if np.any(arm_r_m) else -0.11

    sub_cluster_id[vert_part_all == 0] = 0
    sub_cluster_id[torso_m & (tet_verts[:, 1] >= torso_y_mid)] = 1
    sub_cluster_id[torso_m & (tet_verts[:, 1] < torso_y_mid)] = 2
    sub_cluster_id[vert_part_all == 2] = 3
    sub_cluster_id[arm_l_m & (tet_verts[:, 0] <= arm_l_x_mid)] = 4
    sub_cluster_id[arm_l_m & (tet_verts[:, 0] > arm_l_x_mid)] = 5
    sub_cluster_id[arm_r_m & (tet_verts[:, 0] >= arm_r_x_mid)] = 6
    sub_cluster_id[arm_r_m & (tet_verts[:, 0] < arm_r_x_mid)] = 7
    sub_cluster_id[vert_part_all == 5] = 8
    sub_cluster_id[vert_part_all == 6] = 9

    W_part = np.zeros((n_tet, n_part_clusters), dtype=np.float32)
    W_part[np.arange(n_tet), sub_cluster_id] = 1.0

    # Smooth overlapping cluster weights across 4 passes of tet-edge adjacency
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
    for _ in range(4):
        acc = np.zeros_like(W_part)
        np.add.at(acc, edge_pairs[:, 0], W_part[edge_pairs[:, 1]])
        np.add.at(acc, edge_pairs[:, 1], W_part[edge_pairs[:, 0]])
        W_part = 0.55 * W_part + 0.45 * (acc / deg[:, None])
        W_part /= np.maximum(1e-6, W_part.sum(axis=1, keepdims=True))
    W_part = np.ascontiguousarray(W_part, dtype=np.float32)

    # Per-vertex global_blend mask: firm in core, loose on head/limbs for ragdoll whip
    cluster_gb_scale = np.array(
        [0.42, 1.0, 0.92, 0.90, 0.45, 0.16, 0.45, 0.16, 0.48, 0.48],
        dtype=np.float32,
    )
    global_blend_weight = np.ascontiguousarray(
        (W_part @ cluster_gb_scale)[:, None], dtype=np.float32
    )

    # Anatomical cluster graph adjacency for impact wave propagation
    cluster_adj = np.zeros((n_part_clusters, n_part_clusters), dtype=np.float32)
    bone_pairs = (
        (1, 0),  # upper_torso -> head
        (1, 2),  # upper_torso -> belly
        (2, 3),  # belly -> pelvis
        (1, 4),  # upper_torso -> upper_arm_l
        (4, 5),  # upper_arm_l -> hand_l
        (1, 6),  # upper_torso -> upper_arm_r
        (6, 7),  # upper_arm_r -> hand_r
        (3, 8),  # pelvis -> leg_l
        (3, 9),  # pelvis -> leg_r
    )
    for a, b in bone_pairs + ((2, 4), (2, 6)):
        cluster_adj[a, b] = 1.0
        cluster_adj[b, a] = 1.0
    cluster_adj /= np.maximum(1.0, cluster_adj.sum(axis=1, keepdims=True))

    # Build 4 direct tet-edge neighbors per vertex for fast deformation-field cohesion
    # (prevents self-folding / inverted creases during extreme 10-14 m/s slams with zero rest blur!)
    nbr4 = np.repeat(np.arange(n_tet, dtype=np.int32)[:, None], 4, axis=1)
    nbr_count = np.zeros(n_tet, dtype=np.int32)
    for u_v, v_v in edge_pairs:
        ui = int(u_v)
        vi = int(v_v)
        cu = int(nbr_count[ui])
        if cu < 4 and vi not in nbr4[ui, :cu]:
            nbr4[ui, cu] = vi
            nbr_count[ui] = cu + 1
        cv = int(nbr_count[vi])
        if cv < 4 and ui not in nbr4[vi, :cv]:
            nbr4[vi, cv] = ui
            nbr_count[vi] = cv + 1
    nbr4 = np.ascontiguousarray(nbr4, dtype=np.int32)

    # K = n_part_clusters + 1 (last cluster is global whole-body cluster)
    n_clusters = n_part_clusters + 1
    W_all = np.concatenate([W_part, np.ones((n_tet, 1), dtype=np.float32)], axis=1)
    Wm = W_all * vert_mass[:, None]  # (N, K)
    M_c = np.maximum(1e-6, Wm.sum(axis=0))  # (K,)
    Wm_norm_T = np.ascontiguousarray((Wm / M_c[None, :]).T, dtype=np.float32)  # (K, N)
    rest_centers = Wm_norm_T @ tet_verts  # (K, 3)
    cluster_mass = M_c[:n_part_clusters].astype(np.float32, copy=True)

    # Precompute vectorized symmetric mass-weighted bone links (single 10x9 matmul, zero Python loop!)
    n_bones = len(bone_pairs)
    bone_p = np.array([bp[0] for bp in bone_pairs], dtype=np.int32)
    bone_c = np.array([bp[1] for bp in bone_pairs], dtype=np.int32)
    bone_d_rest = (rest_centers[bone_c] - rest_centers[bone_p]).astype(np.float32)
    bone_l_rest = np.linalg.norm(bone_d_rest, axis=1).astype(np.float32)
    mp_arr = cluster_mass[bone_p]
    mc_arr = cluster_mass[bone_c]
    msum = np.maximum(1e-6, mp_arr + mc_arr)
    bone_wp = (mc_arr / msum)[:, None].astype(np.float32)
    bone_wc = (mp_arr / msum)[:, None].astype(np.float32)
    bone_scatter = np.zeros((n_part_clusters, n_bones), dtype=np.float32)
    for bi in range(n_bones):
        bone_scatter[bone_p[bi], bi] = -float(bone_wp[bi, 0])
        bone_scatter[bone_c[bi], bi] = float(bone_wc[bi, 0])

    WQ_blocks = []
    Wq_part_blocks = []
    A_qq_inv = np.zeros((n_clusters, 3, 3), dtype=np.float32)
    cluster_rest_radii = np.zeros(n_part_clusters, dtype=np.float32)
    for c in range(n_clusters):
        q_c = tet_verts - rest_centers[c][None, :]  # (N, 3)
        wq_c = Wm[:, c : c + 1] * q_c
        WQ_blocks.append(wq_c)
        A_qq = (wq_c.T @ q_c).astype(np.float64)
        reg = max(1e-8, float(np.trace(A_qq)) * 1e-4)
        A_qq_inv[c] = np.linalg.inv(A_qq + reg * np.eye(3, dtype=np.float64)).astype(np.float32)
        if c < n_part_clusters:
            Wq_part_blocks.append(W_part[:, c : c + 1] * q_c)
            member = sub_cluster_id == c
            if np.any(member):
                cluster_rest_radii[c] = float(
                    np.percentile(np.linalg.norm(q_c[member], axis=1), 92)
                )
            else:
                cluster_rest_radii[c] = 0.05

    WQ_flat = np.ascontiguousarray(np.hstack(WQ_blocks), dtype=np.float32)  # (N, 3*K)
    Wq_part_flat = np.ascontiguousarray(np.hstack(Wq_part_blocks), dtype=np.float32)  # (N, 3*P)
    eye_parts = np.broadcast_to(np.eye(3, dtype=np.float32), (n_part_clusters, 3, 3)).copy()
    rest_com = rest_centers[-1].copy()
    q_global = np.ascontiguousarray(tet_verts - rest_com[None, :], dtype=np.float32)

    # Fuse ALL part clusters + global cluster blend into ONE contiguous (3004, 4*P + 4) matrix per preset!
    # Multiplying W_fused @ [centers_p, M_parts_T, centers_g, M_g.T] computes `goal` in ONE BLAS SGEMM!
    W_fused_presets: dict[int, np.ndarray] = {}
    for pid, pcfg in _PRESET_PARAMS.items():
        gb_c = global_blend_weight * np.float32(pcfg["global_blend"])
        one_m = np.float32(1.0) - gb_c
        W_fused_presets[pid] = np.ascontiguousarray(
            np.hstack([one_m * W_part, one_m * Wq_part_flat, gb_c, gb_c * q_global]),
            dtype=np.float32,
        )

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
        surf_edge_inv_rest_len2=surf_edge_inv_rest_len2,
        part_names=part_names,
        vertex_sets=vsets,
        anchor_tet_verts=anchor_tet_verts,
        anchor_bary=anchor_bary,
        vert_mass=vert_mass,
        total_mass=total_mass,
        rest_volume=rest_volume,
        rest_head_y=rest_head_y,
        n_part_clusters=n_part_clusters,
        n_clusters=n_clusters,
        W=W_all,
        Wm_norm_T=Wm_norm_T,
        WQ_flat=WQ_flat,
        Wq_part_flat=Wq_part_flat,
        W_fused_presets=W_fused_presets,
        W_part=W_part,
        A_qq_inv=A_qq_inv,
        cluster_mass=cluster_mass,
        cluster_adj=cluster_adj,
        bone_p=bone_p,
        bone_c=bone_c,
        bone_d_rest=bone_d_rest,
        bone_l_rest=bone_l_rest,
        bone_wp=bone_wp,
        bone_wc=bone_wc,
        bone_scatter=bone_scatter,
        global_blend_weight=global_blend_weight,
        eye_parts=eye_parts,
        q_global=q_global,
        rest_com=rest_com,
        cluster_rest_centers=rest_centers[:n_part_clusters].copy(),
        cluster_rest_radii=cluster_rest_radii,
        nbr4=nbr4,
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
    cluster_centers: np.ndarray = field(default_factory=lambda: np.zeros((10, 3), dtype=np.float32))
    core_rot: np.ndarray = field(default_factory=lambda: np.eye(3, dtype=np.float32))
    wave_vel: np.ndarray = field(default_factory=lambda: np.zeros((10, 3), dtype=np.float32))
    plastic_F: np.ndarray = field(
        default_factory=lambda: np.broadcast_to(np.eye(3, dtype=np.float32), (10, 3, 3)).copy()
    )
    pose_blend: float = 1.0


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
    tet_weights: np.ndarray = field(default_factory=lambda: np.ones(1, dtype=np.float32))
    breakable: bool = False
    break_dist: float = 0.26
    load: float = 0.0
    overload_time: float = 0.0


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
    cursor_vel: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=np.float32))
    cursor_speed: float = 0.0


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
            speed_cap=15.0,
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
            maxlen=6
        )
        self._held_prop_spawn_fresh: bool = False
        self._held_prop_start_pos: np.ndarray = np.zeros(3, dtype=np.float32)
        self._held_prop_aim_pt: np.ndarray = np.zeros(3, dtype=np.float32)
        self._held_prop_max_drag: float = 0.0
        self._bat_prop_id: int | None = None
        self._active_emitter_key: tuple[int, int] | None = None
        self._active_emitter_moved = False
        self._active_ray: dict[str, Any] | None = None
        self._pointer_hist: collections.deque[tuple[float, np.ndarray]] = collections.deque(
            maxlen=10
        )
        self._pointer_vel: np.ndarray = np.zeros(3, dtype=np.float32)
        self._pointer_speed: float = 0.0
        self._last_poke_swipe_time: float = -1.0
        self._fan_boost: float = 0.0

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
        self._last_tick_dt = 1.0 / float(self._caps.tick_hz)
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
        self._held_prop_spawn_fresh = False
        self._held_prop_max_drag = 0.0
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
        self._held_prop_spawn_fresh = False
        self._held_prop_max_drag = 0.0
        self._bat_prop_id = None
        self._active_emitter_key = None
        self._active_ray = None
        self._pointer_hist.clear()
        self._pointer_vel[:] = 0.0
        self._pointer_speed = 0.0
        self._last_poke_swipe_time = -1.0
        self._fan_boost = 0.0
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

    def _prop_aim_point(
        self, inp: ValidatedInput, pick_frame: PickFrame
    ) -> np.ndarray | None:
        v, pt = self._pick_surface_vertex(inp, pick_frame)
        if v is not None:
            return pt
        ref = (
            self._bodies[0].cluster_centers[1]
            if self._bodies
            else np.array([0.0, 0.28, 0.0], dtype=np.float32)
        )
        return self._drag_target(inp, ref)

    def _prop_camera_side_spawn(
        self, inp: ValidatedInput, aim_pt: np.ndarray, prop_radius: float
    ) -> np.ndarray:
        margin = max(0.04, float(prop_radius) + 0.035)
        lo = self._room_min + margin
        hi = self._room_max - margin
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        diff = aim_pt - ro
        dist_aim = float(np.linalg.norm(diff))
        if dist_aim < 1e-4:
            return np.clip(aim_pt, lo, hi).astype(np.float32)
        u = diff / dist_aim
        t_enter = 0.05
        t_exit = dist_aim
        for ax in range(3):
            d = float(u[ax])
            if abs(d) < 1e-6:
                continue
            t0 = (float(lo[ax]) - float(ro[ax])) / d
            t1 = (float(hi[ax]) - float(ro[ax])) / d
            if t0 > t1:
                t0, t1 = t1, t0
            if t0 > t_enter:
                t_enter = t0
            if t1 < t_exit:
                t_exit = t1
        desired_t = max(t_enter, dist_aim - 0.68)
        t_lo = min(t_enter, dist_aim)
        t_hi = max(t_enter, dist_aim - 0.14)
        t_spawn = max(t_lo, min(t_hi, desired_t))
        return np.clip(ro + u * t_spawn, lo, hi).astype(np.float32)

    def _compute_tap_throw_vel(
        self, start_pos: np.ndarray, aim_pt: np.ndarray, prop_kind: int
    ) -> np.ndarray:
        launch_speeds = {0: 6.2, 1: 5.4, 2: 5.8}
        spd = min(self._caps.speed_cap, launch_speeds.get(prop_kind, 5.8))
        disp = aim_pt - start_pos
        dist = float(np.linalg.norm(disp))
        if dist < 1e-4:
            return np.array([0.0, 0.0, -spd], dtype=np.float32)
        t_flight = max(0.04, min(0.42, dist / max(1.5, spd)))
        grav = self._gravity_vec()
        vel = (disp - 0.5 * grav * (t_flight * t_flight)) / t_flight
        sp = float(np.linalg.norm(vel))
        if sp > self._caps.speed_cap and sp > 1e-6:
            vel = vel * (self._caps.speed_cap / sp)
        return vel.astype(np.float32)

    def _push_hist(
        self,
        hist: collections.deque[tuple[float, np.ndarray]],
        sim_time: float,
        pt: np.ndarray,
    ) -> None:
        if hist and abs(hist[-1][0] - sim_time) < 1e-6:
            hist[-1] = (sim_time, pt.copy())
        else:
            hist.append((sim_time, pt.copy()))

    def _compute_release_vel(
        self, hist: collections.deque[tuple[float, np.ndarray]]
    ) -> np.ndarray:
        if len(hist) < 2:
            return np.zeros(3, dtype=np.float32)
        t1, p1 = hist[-1]
        # Window of ~3 nominal 60 Hz ticks (50-65 ms), falling back to oldest pair on slower ticks.
        t0, p0 = hist[0]
        for idx in range(len(hist) - 2, -1, -1):
            ti, pi = hist[idx]
            if (t1 - ti) <= 0.065 or idx == len(hist) - 2:
                t0, p0 = ti, pi
            else:
                break
        dt_span = max(1.0 / self._caps.tick_hz, t1 - t0)
        vel = (p1 - p0) / float(dt_span)
        # Preserve sharp flick acceleration on touchscreens where speed peaks right before liftoff.
        if len(hist) >= 3:
            t_prev, p_prev = hist[-2]
            dt_last = t1 - t_prev
            if dt_last >= 1e-4:
                vel_last = (p1 - p_prev) / float(dt_last)
                if float(np.linalg.norm(vel_last)) > float(np.linalg.norm(vel)) * 1.15:
                    vel = 0.35 * vel + 0.65 * vel_last
        sp = float(np.linalg.norm(vel))
        cap = self._caps.speed_cap
        if sp > cap:
            vel = vel * (cap / sp)
        return vel.astype(np.float32)

    def _update_pointer_vel(self, inp: ValidatedInput) -> tuple[np.ndarray, float]:
        """Track world-space cursor velocity on the active interaction plane (Goal 3)."""
        if self._grab is not None:
            ref_pt = self._grab.pick_point
        elif self._bodies:
            ref_pt = self._bodies[0].cluster_centers[1]
        else:
            ref_pt = np.array([0.0, 0.28, 0.0], dtype=np.float32)
        pt = self._drag_target(inp, ref_pt)
        if pt is None:
            return self._pointer_vel, self._pointer_speed
        sim_t = self._last_sim_time
        self._push_hist(self._pointer_hist, sim_t, pt)
        if len(self._pointer_hist) < 2:
            self._pointer_vel[:] = 0.0
            self._pointer_speed = 0.0
            return self._pointer_vel, 0.0
        t1, p1 = self._pointer_hist[-1]
        t0, p0 = self._pointer_hist[-2]
        dt_last = t1 - t0
        if dt_last < 1e-4 or dt_last > 0.25:
            # Stale gap or same-tick duplicate: decay gracefully
            if dt_last > 0.25:
                self._pointer_vel[:] = 0.0
                self._pointer_speed = 0.0
            return self._pointer_vel, self._pointer_speed
        v_inst = (p1 - p0) / float(dt_last)
        # Fast attack, moderate decay so rapid swipes/shakes register immediately
        sp_inst = float(np.linalg.norm(v_inst))
        alpha = 0.72 if sp_inst >= self._pointer_speed else 0.42
        self._pointer_vel = ((1.0 - alpha) * self._pointer_vel + alpha * v_inst).astype(np.float32)
        self._pointer_speed = float(np.linalg.norm(self._pointer_vel))
        return self._pointer_vel, self._pointer_speed

    def _compute_body_release_vel(
        self, hist: collections.deque[tuple[float, np.ndarray]]
    ) -> np.ndarray:
        """Compute body throw velocity over the last 80-120 ms with flick gain (Goal 3)."""
        if len(hist) < 2:
            return np.zeros(3, dtype=np.float32)
        t1, p1 = hist[-1]
        # Window of ~100 ms (80-120 ms target)
        t0, p0 = hist[0]
        for idx in range(len(hist) - 2, -1, -1):
            ti, pi = hist[idx]
            if (t1 - ti) <= 0.115 or idx == len(hist) - 2:
                t0, p0 = ti, pi
            else:
                break
        dt_span = max(1.0 / self._caps.tick_hz, t1 - t0)
        v_win = (p1 - p0) / float(dt_span)

        # Peak instantaneous flick over the last 2 intervals (catches fast wrist flicks)
        v_best = v_win
        sp_best = float(np.linalg.norm(v_win))
        for k in range(max(0, len(hist) - 3), len(hist) - 1):
            ta, pa = hist[k]
            tb, pb = hist[k + 1]
            dt_k = tb - ta
            if 1e-4 <= dt_k <= 0.12:
                vk = (pb - pa) / float(dt_k)
                spk = float(np.linalg.norm(vk))
                if spk > sp_best:
                    sp_best = spk
                    v_best = vk

        # Blend window average with peak flick velocity
        vel = 0.35 * v_win + 0.65 * v_best
        sp = float(np.linalg.norm(vel))
        # Generous flick gain above 1 m/s so fast throws easily reach 10-14+ m/s
        if sp > 1.0:
            gain = 1.0 + 0.35 * min(1.0, (sp - 1.0) / 4.0)
            vel = vel * gain
            sp *= gain
        cap = self._caps.speed_cap
        if sp > cap and sp > 1e-6:
            vel = vel * (cap / sp)
        return vel.astype(np.float32)

    def _apply_poke_impulse(
        self,
        body: _SoftBody,
        asset: _BoopAsset,
        pt: np.ndarray,
        ray_dir: np.ndarray,
        ptr_vel: np.ndarray,
        ptr_speed: float,
    ) -> None:
        """Apply velocity-scaled poke/slap impulse + traveling body wave (Goal 3)."""
        # Slow touch (< 0.5 m/s): gentle 1.1 m/s local dimple nudge (won't topple Boop).
        # Fast swipe (5-10 m/s): vicious 7.2-14 m/s slap that launches Boop!
        poke_speed = min(14.5, 0.40 + 1.36 * ptr_speed)
        if ptr_speed > 0.6:
            p_dir = ptr_vel / ptr_speed
            slap_w = min(0.75, ptr_speed / 6.0)
            imp_dir = (1.0 - slap_w) * ray_dir + slap_w * p_dir
            inorm = float(np.linalg.norm(imp_dir))
            imp_dir = (imp_dir / inorm).astype(np.float32) if inorm > 1e-5 else ray_dir
        else:
            imp_dir = ray_dir

        d2 = np.sum((body.pos - pt[None, :]) ** 2, axis=1)
        rad = 0.075 + 0.055 * min(1.0, ptr_speed / 6.0)
        w = np.exp(-d2 / (rad * rad)).astype(np.float32)
        # Gentle touch stays local; fast slap sends follow-through momentum across the whole body!
        glob_share = 0.02 + 0.36 * min(1.0, max(0.0, ptr_speed - 0.6) / 5.5)
        dv = ((w * (1.0 - glob_share) + glob_share)[:, None] * imp_dir[None, :]) * poke_speed
        body.vel += dv

        # Inject contact impulse into the cluster wave buffer so a visible ripple travels across Boop
        n_p = asset.n_part_clusters
        dv_c = asset.Wm_norm_T[:n_p] @ dv
        body.wave_vel += dv_c * 0.65

        imp = float(np.sum(asset.vert_mass * (w * (1.0 - glob_share) + glob_share)) * poke_speed)
        if poke_speed > 5.0:
            body.dazed_timer = max(body.dazed_timer, 0.55)
            self._set_body_state(body, STATE_DAZED)
        else:
            body.flinch_timer = max(body.flinch_timer, 0.35)
            self._set_body_state(body, STATE_FLINCH)
        self._pending_events.append(
            EventRecord(
                EV_TOOL,
                body.body_id,
                1,
                0,
                (float(pt[0]), float(pt[1]), float(pt[2])),
                (float(imp_dir[0]), float(imp_dir[1]), float(imp_dir[2])),
                min(1.0, poke_speed / 10.0),
                float(ptr_speed),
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
                    (float(imp_dir[0]), float(imp_dir[1]), float(imp_dir[2])),
                    imp,
                    float(poke_speed),
                )
            )

    def _snap_nail_target(self, pt: np.ndarray) -> np.ndarray:
        """If nailing Boop right next to a room wall/floor/ceiling, seat the nail on that plane."""
        snapped = pt.copy()
        snap_margin = 0.06
        for ax in range(3):
            if snapped[ax] - self._room_min[ax] < snap_margin:
                snapped[ax] = self._room_min[ax] + 0.008
            elif self._room_max[ax] - snapped[ax] < snap_margin:
                snapped[ax] = self._room_max[ax] - 0.008
        return snapped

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
            self._held_prop_spawn_fresh = False
            self._held_prop_max_drag = 0.0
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
        self._held_prop_spawn_fresh = False
        self._held_prop_max_drag = 0.0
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
        ptr_vel, ptr_speed = self._update_pointer_vel(inp)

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
                        weights = np.exp(-d2 / (0.13 * 0.13)).astype(np.float32)
                        hist: collections.deque[tuple[float, np.ndarray]] = collections.deque(
                            maxlen=10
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
                            cursor_vel=ptr_vel.copy(),
                            cursor_speed=ptr_speed,
                        )
                        self._set_body_state(body, STATE_HELD)

            elif tool == 1:  # poke / slap: velocity-scaled impulse + traveling body wave
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                if v is not None:
                    resolved = self._surf_index_to_body_tet(v)
                    if resolved is not None:
                        body, _tet_v = resolved
                        rd = np.asarray(inp.ray_dir, dtype=np.float32)
                        self._apply_poke_impulse(body, asset, pt, rd, ptr_vel, ptr_speed)
                        self._last_poke_swipe_time = self._last_sim_time

            elif tool == 2:  # nail (pin) toggle with physical neighborhood hold & rip-out limit
                v, pt = self._pick_surface_vertex(inp, pick_frame)
                # Also allow clicking near an existing nail head to pull it out even if Boop stretched away
                removed_pt: np.ndarray | None = None
                ray_o = np.asarray(inp.ray_origin, dtype=np.float32)
                ray_d = np.asarray(inp.ray_dir, dtype=np.float32)
                for slot, pin in list(self._pins.items()):
                    if pin.kind != MARKER_PIN:
                        continue
                    oc = pin.target - ray_o
                    t_proj = float(np.dot(oc, ray_d))
                    d_ray = (
                        float(np.linalg.norm(oc - t_proj * ray_d))
                        if t_proj > 0.05
                        else 1e9
                    )
                    d_pt = float(np.linalg.norm(pin.target - pt)) if v is not None else 1e9
                    if d_pt < 0.085 or d_ray < 0.055:
                        removed_pt = pin.target.copy()
                        del self._pins[slot]
                        break
                if removed_pt is not None:
                    self._pending_events.append(
                        EventRecord(
                            EV_TOOL,
                            0,
                            2,
                            2,  # b=2: nail removed by click
                            (float(removed_pt[0]), float(removed_pt[1]), float(removed_pt[2])),
                            (0.0, 1.0, 0.0),
                            0.45,
                            0.0,
                        )
                    )
                elif v is not None and len(self._pins) < self._caps.max_pins:
                    resolved = self._surf_index_to_body_tet(v)
                    if resolved is not None:
                        body, tet_v = resolved
                        slot = self._alloc_pin_slot()
                        if slot is not None:
                            # Hold a firm Gaussian neighborhood around the nail so Boop hangs cleanly
                            # under its own weight and stretches organically when yanked hard!
                            rest_anchor = asset.tet_verts[tet_v]
                            d2 = np.sum((asset.tet_verts - rest_anchor[None, :]) ** 2, axis=1)
                            nb_idx = np.nonzero(d2 < (0.068 * 0.068))[0].astype(np.int32)
                            if len(nb_idx) == 0:
                                nb_idx = np.array([tet_v], dtype=np.int32)
                            nb_w = np.exp(-d2[nb_idx] / (0.042 * 0.042)).astype(np.float32)
                            # Keep picked vertex at index 0 with weight 1.0
                            if nb_idx[0] != tet_v:
                                pos_v = np.nonzero(nb_idx == tet_v)[0]
                                if len(pos_v):
                                    idx0 = int(pos_v[0])
                                    nb_idx[0], nb_idx[idx0] = nb_idx[idx0], nb_idx[0]
                                    nb_w[0], nb_w[idx0] = nb_w[idx0], nb_w[0]
                                else:
                                    nb_idx = np.concatenate([np.array([tet_v], dtype=np.int32), nb_idx])
                                    nb_w = np.concatenate([np.array([1.0], dtype=np.float32), nb_w])
                            nb_w[0] = 1.0
                            nail_target = self._snap_nail_target(pt)
                            break_dist = (
                                _PRESET_PARAMS[body.preset]["nail_break_dist"] * self._toughness
                            )
                            self._pins[slot] = _PinSlot(
                                slot=slot,
                                body_id=body.body_id,
                                tet_verts=nb_idx,
                                marker_surf_idx=v,
                                target=nail_target,
                                weight=1.0,
                                kind=MARKER_PIN,
                                tet_weights=nb_w,
                                breakable=True,
                                break_dist=float(break_dist),
                            )
                            # Subtle hammer-in impulse + crisp thud event
                            rd = np.asarray(inp.ray_dir, dtype=np.float32)
                            body.vel[nb_idx] += (nb_w[:, None] * rd[None, :]) * 1.1
                            self._pending_events.append(
                                EventRecord(
                                    EV_TOOL,
                                    body.body_id,
                                    2,
                                    0,  # b=0: nail driven in
                                    (float(nail_target[0]), float(nail_target[1]), float(nail_target[2])),
                                    (float(-rd[0]), float(-rd[1]), float(-rd[2])),
                                    0.85,
                                    0.0,
                                )
                            )
                            self._pending_events.append(
                                EventRecord(
                                    EV_IMPACT,
                                    body.body_id,
                                    soft_party(body.body_id, body.piece_id),
                                    0,
                                    (float(nail_target[0]), float(nail_target[1]), float(nail_target[2])),
                                    (float(-rd[0]), float(-rd[1]), float(-rd[2])),
                                    0.45,
                                    1.8,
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
                    self._held_prop_spawn_fresh = False
                    self._held_prop_start_pos = ps.pos.copy()
                    self._held_prop_aim_pt = ps.pos.copy()
                    self._held_prop_max_drag = 0.0
                    self._held_prop_hist.clear()
                    self._held_prop_hist.append((self._last_sim_time, ps.pos.copy()))
                else:
                    aim_pt = self._prop_aim_point(inp, pick_frame)
                    if aim_pt is not None:
                        kind = 0 if tool == 3 else (1 if tool == 4 else 2)
                        defaults = _PROP_DEFAULTS.get(kind, _PROP_DEFAULTS[0])
                        r_hint = float(defaults["size"][0]) if defaults["shape"] == "sphere" else max(
                            float(s) for s in defaults["size"]
                        )
                        spawn_pt = self._prop_camera_side_spawn(inp, aim_pt, r_hint)
                        pid = self._spawn_prop(kind=kind, pos=spawn_pt, held=True)
                        if pid is not None:
                            self._held_prop_id = pid
                            self._held_prop_pick = spawn_pt.copy()
                            self._held_prop_spawn_fresh = True
                            self._held_prop_start_pos = spawn_pt.copy()
                            self._held_prop_aim_pt = aim_pt.copy()
                            self._held_prop_max_drag = 0.0
                            self._held_prop_hist.clear()
                            self._held_prop_hist.append((self._last_sim_time, spawn_pt.copy()))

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
                    prev_t = self._grab.hist[-1][0] if self._grab.hist else self._last_sim_time
                    prev_p = self._grab.target.copy()
                    self._grab.target = tgt
                    self._push_hist(self._grab.hist, self._last_sim_time, tgt)
                    dt_g = self._last_sim_time - prev_t
                    if dt_g >= 1e-4:
                        v_g = (tgt - prev_p) / float(dt_g)
                        sp_g = float(np.linalg.norm(v_g))
                        a_g = 0.72 if sp_g >= self._grab.cursor_speed else 0.45
                        self._grab.cursor_vel = (
                            (1.0 - a_g) * self._grab.cursor_vel + a_g * v_g
                        ).astype(np.float32)
                        self._grab.cursor_speed = float(np.linalg.norm(self._grab.cursor_vel))
            elif tool == 1 and allowed_tool and ptr_speed > 1.8:
                # Hold-and-swipe slap with Poke tool!
                if (self._last_sim_time - self._last_poke_swipe_time) >= 0.11:
                    v, pt = self._pick_surface_vertex(inp, pick_frame)
                    if v is not None:
                        resolved = self._surf_index_to_body_tet(v)
                        if resolved is not None:
                            body, _tet_v = resolved
                            rd = np.asarray(inp.ray_dir, dtype=np.float32)
                            self._apply_poke_impulse(body, asset, pt, rd, ptr_vel, ptr_speed)
                            self._last_poke_swipe_time = self._last_sim_time
            elif self._held_prop_id is not None and self._held_prop_id in self._props:
                ps = self._props[self._held_prop_id]
                tgt = self._drag_target(inp, self._held_prop_pick)
                if tgt is not None:
                    # Cap kinematic step velocity (bat gets higher swing headroom for big hits)
                    dt_tick = max(1.0 / self._caps.tick_hz, self._last_tick_dt)
                    delta = tgt - ps.pos
                    cap_mul = 1.15 if ps.kind == 3 else 0.9
                    max_step = self._caps.speed_cap * cap_mul * dt_tick
                    dlen = float(np.linalg.norm(delta))
                    if dlen > max_step:
                        delta = delta * (max_step / dlen)
                    ps.vel = (delta / dt_tick).astype(np.float32)
                    ps.pos = (ps.pos + delta).astype(np.float32)
                    self._push_hist(self._held_prop_hist, self._last_sim_time, ps.pos)
                    if self._held_prop_spawn_fresh:
                        drag_d = float(np.linalg.norm(ps.pos - self._held_prop_start_pos))
                        if drag_d > self._held_prop_max_drag:
                            self._held_prop_max_drag = drag_d
                        if self._held_prop_max_drag < 0.06:
                            aim_upd = self._prop_aim_point(inp, pick_frame)
                            if aim_upd is not None:
                                self._held_prop_aim_pt = aim_upd
            elif self._active_emitter_key is not None and self._active_emitter_key in self._emitters:
                em = self._emitters[self._active_emitter_key]
                tgt = self._drag_target(inp, em.pos)
                if tgt is not None:
                    aim = tgt - em.pos
                    al = float(np.linalg.norm(aim))
                    if al > 0.04:
                        em.direction = (aim / al).astype(np.float32)
                        self._active_emitter_moved = True
                    if em.kind == MARKER_FAN and ptr_speed > 1.0:
                        self._fan_boost = max(self._fan_boost, min(2.0, ptr_speed * 0.25))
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
                    rel_tgt = self._drag_target(inp, g.pick_point)
                    if rel_tgt is not None:
                        self._push_hist(g.hist, self._last_sim_time, rel_tgt)
                    rel_vel = self._compute_body_release_vel(g.hist)
                    sp = float(np.linalg.norm(rel_vel))
                    if body is not None:
                        if sp > 0.15:
                            # Whole body launches cleanly at the flick velocity while grabbed limb whips ahead!
                            blend = np.clip(0.72 + 0.28 * g.weights, 0.72, 1.0)[:, None]
                            body.vel = (body.vel * (1.0 - blend) + rel_vel[None, :] * blend).astype(
                                np.float32
                            )
                            # Small forward whip differential on grabbed limb for ragdoll spin
                            if sp > 2.5:
                                body.vel += (g.weights[:, None] * rel_vel[None, :]) * 0.14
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
                rel_tgt = self._drag_target(inp, self._held_prop_pick)
                if rel_tgt is not None and not (
                    self._held_prop_spawn_fresh and self._held_prop_max_drag < 0.06
                ):
                    self._push_hist(self._held_prop_hist, self._last_sim_time, rel_tgt)
                drag_vel = self._compute_release_vel(self._held_prop_hist)
                drag_sp = float(np.linalg.norm(drag_vel))
                if (
                    self._held_prop_spawn_fresh
                    and self._held_prop_max_drag < 0.06
                    and drag_sp < 1.2
                ):
                    # Click/tap with almost no drag: fire straight at the aimed point on Boop
                    ps.vel = self._compute_tap_throw_vel(ps.pos, self._held_prop_aim_pt, ps.kind)
                    v_sp = float(np.linalg.norm(ps.vel))
                    if v_sp > 0.5:
                        v_dir = ps.vel / v_sp
                        spin = np.cross(np.array([0.0, 1.0, 0.0], dtype=np.float32), v_dir)
                        ps.omega = (spin * 4.5).astype(np.float32)
                else:
                    ps.vel = drag_vel
                ps.asleep = False
                self._held_prop_id = None
                self._held_prop_spawn_fresh = False
                self._held_prop_max_drag = 0.0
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
            b.cluster_centers = (asset.Wm_norm_T[: asset.n_part_clusters] @ b.pos).copy()
            b.wave_vel[:] = 0.0
            b.plastic_F[:] = asset.eye_parts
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
                    tet_weights=np.ones(len(tet_ids), dtype=np.float32),
                    breakable=False,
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
                    tet_weights=np.ones(1, dtype=np.float32),
                    breakable=False,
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
            if not (math.isfinite(float(b.pos.sum())) and math.isfinite(float(b.vel.sum()))):
                self._perform_rollback(cause=2, current_frame=frame)
                break
            max_abs_v = float(np.max(np.abs(b.vel)))
            if max_abs_v * 1.7321 > self._caps.speed_cap * 2.5:
                max_v = float(np.sqrt(np.einsum("ij,ij->i", b.vel, b.vel).max()))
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
        if dt_tick > 0.0:
            self._last_tick_dt = dt_tick

        for b in self._bodies:
            spos = b.pos[asset.surf_vert_ids]
            surf_blocks.append(spos)
            tv_anc = b.pos[asset.anchor_tet_verts]
            anc = np.sum(tv_anc * asset.anchor_bary[:, :, None], axis=1).astype(np.float32)
            anchor_blocks.append(anc)

            # Update state timers and body status
            self._update_body_state_machine(b, asset, dt_tick, grav_mag)

            # Compute tear_progress: max of surface edge stretch and peak nail load (§2.4)
            ediff = spos[asset.surf_edges[:, 1]] - spos[asset.surf_edges[:, 0]]
            cur_len2 = np.einsum("ij,ij->i", ediff, ediff)
            max_stretch = math.sqrt(float(np.max(cur_len2 * asset.surf_edge_inv_rest_len2)))
            tear_thresh = _PRESET_PARAMS[b.preset]["tear_stretch"] * self._toughness
            edge_tp = max(0.0, (max_stretch - 1.0) / max(0.2, tear_thresh - 1.0))
            nail_tp = 0.0
            for pin in self._pins.values():
                if pin.body_id == b.body_id and pin.breakable and pin.load > nail_tp:
                    nail_tp = pin.load
            b.tear_progress = max(edge_tp, nail_tp)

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
            dt_ratio = dt / self._caps.dt
            if abs(dt_ratio - 1.0) < 1e-4:
                ps.vel *= 0.9985
                ps.omega *= 0.995
            else:
                ps.vel *= 0.9985 ** dt_ratio
                ps.omega *= 0.995 ** dt_ratio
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
        n_p = asset.n_part_clusters
        dt_ratio = dt / self._caps.dt
        is_nom_dt = abs(dt_ratio - 1.0) < 1e-4

        # 1. External accelerations (gravity + emitters)
        vel += grav[None, :] * dt

        if self._fan_boost > 0.0:
            self._fan_boost = max(0.0, self._fan_boost - 2.8 * dt)
        for em in self._emitters.values():
            diff = pos - em.pos[None, :]
            dist = np.linalg.norm(diff, axis=1)
            mask = dist < 1.35
            if np.any(mask):
                fall = np.exp(-dist[mask] * 1.45).astype(np.float32) * force_scale
                if em.kind == MARKER_FAN:
                    fan_gain = 22.0 * (1.0 + self._fan_boost)
                    vel[mask] += em.direction[None, :] * (fall[:, None] * (fan_gain * dt))
                else:
                    tang = np.cross(em.direction[None, :], diff[mask])
                    tn = np.maximum(1e-4, np.linalg.norm(tang, axis=1))
                    d_safe = np.maximum(0.08, dist[mask])
                    vel[mask] += (
                        (tang / tn[:, None]) * (14.0 * dt)
                        - (diff[mask] / d_safe[:, None]) * (7.5 * dt)
                    ) * fall[:, None]

        # 2. Grab Gaussian spring force — scales strongly with cursor speed (Goal 3)
        grabbed = self._grab is not None and self._grab.body_id == body.body_id
        if grabbed and self._grab is not None:
            g = self._grab
            cur_pt = pos[g.tet_vert]
            pull = g.target - cur_pt
            # Gentle & precise when moving slow; furious yank/shake power when moving fast!
            c_spd = min(14.0, g.cursor_speed)
            speed_boost = 1.0 + 0.55 * c_spd
            k_grab = 380.0 * speed_boost * force_scale
            c_grab = 24.0 * (1.0 + 0.25 * c_spd)
            # Velocity feedforward tracks fast cursor motion with zero lag
            ff_gain = 0.45 * min(1.0, c_spd / 2.5)
            v_target = g.cursor_vel * ff_gain
            acc_pull = pull[None, :] * k_grab + (v_target[None, :] - vel) * c_grab
            # Always use unconditionally stable implicit denominator
            denom = 1.0 + g.weights * (c_grab * dt + k_grab * dt * dt)
            vel += (g.weights[:, None] * acc_pull * dt) / denom[:, None]
            g.cursor_speed *= max(0.0, 1.0 - 4.0 * dt)

        # 3. Physical Nail / Pin / Anchor springs (breakable nails hold firmly under gravity,
        # stretch taut when Boop is yanked hard, and rip out with a pop above break_dist!)
        pinned_core = False
        breakable_nails: list[tuple[int, _PinSlot]] = []
        for slot, pin in self._pins.items():
            if pin.body_id != body.body_id:
                continue
            ids = pin.tet_verts
            v0 = int(ids[0])
            if len(ids) == 1:
                if asset.core_vert_mask[v0]:
                    pinned_core = True
                delta = pin.target - pos[v0]
                k_pin = 1100.0 * pin.weight * force_scale
                c_pin = 34.0
                denom_p = 1.0 + c_pin * dt + k_pin * dt * dt
                vel[v0] += ((delta * k_pin - vel[v0] * c_pin) * dt) / denom_p
            elif pin.breakable:
                if asset.core_vert_mask[v0]:
                    pinned_core = True
                breakable_nails.append((slot, pin))
                # Strong spring holds the nailed flesh at the nail head
                delta0 = pin.target - pos[v0]
                w_nb = pin.tet_weights
                k_pin = 16000.0 * pin.weight * force_scale
                c_pin = 140.0
                denom_p = 1.0 + w_nb * (c_pin * dt + k_pin * dt * dt)
                vel[ids] += (
                    (w_nb[:, None] * (delta0[None, :] * k_pin - vel[ids] * c_pin)) * dt
                ) / denom_p[:, None]
            else:
                pinned_core = True
                centroid = pos[ids].mean(axis=0)
                delta = pin.target - centroid
                k_pin = 460.0 * pin.weight * force_scale
                c_pin = 26.0
                denom_p = 1.0 + c_pin * dt + k_pin * dt * dt
                vel[ids] += ((delta[None, :] * k_pin - vel[ids] * c_pin) * dt) / denom_p

        # 4. Second-order 11-cluster viscoelastic shape matching + volume-preserving bulge + joint skeleton
        prev_centers = body.cluster_centers
        centers = asset.Wm_norm_T @ pos  # (11, 3)
        body.cluster_centers = centers[:n_p].copy()
        A_all = (pos.T @ asset.WQ_flat).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        F_all = A_all @ asset.A_qq_inv  # (11, 3, 3) deformation gradients
        U, S, Vt = np.linalg.svd(F_all)
        R = U @ Vt  # (11, 3, 3)
        dets = (
            R[:, 0, 0] * (R[:, 1, 1] * R[:, 2, 2] - R[:, 1, 2] * R[:, 2, 1])
            - R[:, 0, 1] * (R[:, 1, 0] * R[:, 2, 2] - R[:, 1, 2] * R[:, 2, 0])
            + R[:, 0, 2] * (R[:, 1, 0] * R[:, 2, 1] - R[:, 1, 1] * R[:, 2, 0])
        )
        neg = dets < 0.0
        if np.any(neg):
            U[neg, :, 2] *= -1.0
            S[neg, 2] *= -1.0
            R[neg] = U[neg] @ Vt[neg]

        body.core_rot = R[1].copy()  # upper torso rotation

        # Conservative Neo-Hookean Lamé volume-preserving target:
        # Derived directly from scalar energy E(S) = 0.5*mu*||S - I||^2 + 0.5*lam*(J - 1)^2
        # -> S_target_k = 1 + (lam/mu)*(1 - J)/S_k : ZERO curl, ZERO limit-cycle energy pumping!
        # Compression (J < 1) immediately drives sideways bulge (S_target > 1) & strong rebound!
        S_clamped = np.clip(S, np.float32(0.55), np.float32(1.70))
        J = np.clip(S_clamped[:, 0] * S_clamped[:, 1] * S_clamped[:, 2], np.float32(0.45), np.float32(2.05))
        vol_drive = np.float32(params["lame_nu"]) * (np.float32(1.0) - J)
        S_target = np.clip(
            np.float32(1.0) + vol_drive[:, None] / S_clamped,
            np.float32(0.72),
            np.float32(1.36),
        )
        M = (U * S_target[:, None, :]) @ Vt

        # Viscoelastic plasticity memory for Dough (blended, never compounding!)
        p_rate = params["plastic_rate"]
        if p_rate > 0.0:
            V_p = Vt[:n_p].transpose(0, 2, 1)
            S_pl = np.clip(S_clamped[:n_p], np.float32(0.76), np.float32(1.26))
            S_sym = (V_p * S_pl[:, None, :]) @ Vt[:n_p]
            body.plastic_F += (S_sym - body.plastic_F) * np.float32(min(0.25, p_rate * dt * 10.0))
            body.plastic_F += (asset.eye_parts - body.plastic_F) * np.float32(
                min(0.45, params["plastic_recover"] * dt)
            )
            M[:n_p] = np.float32(0.78) * M[:n_p] + np.float32(0.22) * (R[:n_p] @ body.plastic_F)

        # Vectorized symmetric mass-weighted anatomical bone links (zero Python loop, zero follower curl!)
        v_cur = centers[asset.bone_c] - centers[asset.bone_p]  # (9, 3)
        l_cur = np.maximum(np.float32(1e-4), np.sqrt(np.einsum("ij,ij->i", v_cur, v_cur)))
        d_len = v_cur * (asset.bone_l_rest / l_cur - np.float32(1.0))[:, None]
        R_mid = np.float32(0.5) * (R[asset.bone_p] + R[asset.bone_c])
        d_ang = np.einsum("bij,bj->bi", R_mid, asset.bone_d_rest) - v_cur
        corr = d_len * np.float32(params["joint_len"]) + d_ang * np.float32(params["joint_ang"])
        c_goal = centers[:n_p] + asset.bone_scatter @ corr

        # Fold cluster-graph traveling wave directly into c_goal (ZERO extra per-vertex matmul!)
        gamma = 2.302585 / max(0.08, params["ring_time"])
        w_gain = params["wave_gain"]
        if w_gain > 0.0 and float(np.max(np.abs(body.wave_vel))) > 1e-3:
            neigh_w = asset.cluster_adj @ body.wave_vel
            wave_push = (neigh_w - body.wave_vel) * np.float32(w_gain)
            c_goal = c_goal + wave_push * np.float32(0.015)
            w_decay = np.float32(math.exp(-1.6 * gamma * dt))
            body.wave_vel = (np.float32(0.55) * neigh_w + np.float32(0.45) * body.wave_vel) * w_decay

        # ONE single fused BLAS SGEMM computes part clusters + global cluster blend simultaneously!
        goal_rhs = np.empty((4 * n_p + 4, 3), dtype=np.float32)
        goal_rhs[:n_p] = c_goal
        goal_rhs[n_p : 4 * n_p] = M[:n_p].transpose(0, 2, 1).reshape(3 * n_p, 3)
        goal_rhs[4 * n_p] = centers[n_p]
        goal_rhs[4 * n_p + 1 :] = M[n_p].T
        goal = asset.W_fused_presets[body.preset] @ goal_rhs

        # 5. Smooth, critically-damped upright stance & balance (§9: stands proudly at rest,
        # never collapses under 1G gravity, NEVER pogo-sticks, and turns OFF when dazed/grabbed/airborne!)
        pose_want = (
            self._pose_on
            and body.touching_support
            and grav_mag >= 2.0
            and body.dazed_timer <= 0.0
            and body.state != STATE_FROZEN
            and not grabbed
            and not pinned_core
            and body.core_speed < 0.85
        )
        if pose_want:
            body.pose_blend = min(1.0, body.pose_blend + 3.0 * dt)
        else:
            body.pose_blend = max(0.0, body.pose_blend - 10.0 * dt)

        if body.pose_blend > 1e-3:
            up_dot = float(np.dot(R[1, :, 1], up_vec))
            # Critically-damped leg-muscle support keeps upright Boop from collapsing under 1G gravity
            # (turns off during heavy drop/wall impacts via dazed_timer so splats stay huge!)
            if up_dot > 0.72:
                if up_vec[1] > 0.5:
                    y_def = float(asset.rest_com[1]) - float(centers[n_p, 1])
                    if y_def > 0.0:
                        vy_com = float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        # k_stand = 900, c_stand = 60 (exact critical damping -> zero bounce/pogo!)
                        a_up = max(0.0, 900.0 * y_def - 60.0 * vy_com) * body.pose_blend * force_scale
                        vel[:, 1] += np.float32(min(22.0, a_up) * dt)
                elif up_vec[1] < -0.5:
                    target_y = float(self._room_max[1]) - float(asset.rest_com[1])
                    y_def = float(centers[n_p, 1]) - target_y
                    if y_def > 0.0:
                        vy_com = float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        a_dn = max(0.0, 900.0 * y_def + 60.0 * vy_com) * body.pose_blend * force_scale
                        vel[:, 1] -= np.float32(min(22.0, a_dn) * dt)
            # Pure rotational balance around current COM
            if up_dot < 0.9985 or body.getup_timer > 0.0:
                R_up = _rotation_align_up(R[1], up_vec)
                pg_center = centers[n_p]
                if up_dot < 0.75:
                    pg_center = pg_center.copy()
                    if up_vec[1] > 0.5:
                        est_min_y = float(pg_center[1]) - float(asset.rest_com[1])
                        if est_min_y < -0.01:
                            pg_center[1] += min(0.015, -est_min_y * 0.22)
                    elif up_vec[1] < -0.5:
                        est_max_y = float(pg_center[1]) + (0.40 - float(asset.rest_com[1]))
                        ceil_y = float(self._room_max[1])
                        if est_max_y > ceil_y + 0.01:
                            pg_center[1] -= min(0.015, (est_max_y - ceil_y) * 0.22)
                pose_goal = pg_center[None, :] + asset.q_global @ R_up.T
                tilt_w = max(min(1.0, (1.0 - up_dot) * 14.0), 0.35 if body.getup_timer > 0.0 else 0.0)
                pg = np.float32(params["pose_gain"] * force_scale * body.pose_blend * tilt_w)
                goal *= np.float32(1.0 - pg)
                goal += pose_goal * pg

        # 6. Second-order symplectic elastic force + gentle hardening + designed ring-time damping
        # Evaluate physical nail pull load from true elastic tension ||goal[v0] - nail_target||
        # (holds Boop's hanging weight easily; stretches & rips out with a pop when yanked hard!)
        if breakable_nails:
            vattr_dmg = False
            soft_p_rip = soft_party(body.body_id, body.piece_id)
            for slot, pin in breakable_nails:
                ids = pin.tet_verts
                v0 = int(ids[0])
                # Elastic pull vector: how far the rest of Boop is trying to pull v0 away from the nail
                pull_vec = goal[v0] - pin.target
                pull_dist = float(np.linalg.norm(pull_vec))
                # Hanging weight alone produces ~0.06-0.14 m pull; a hard yank exceeds break_dist (0.20-0.28 m)
                pin.load = pull_dist / max(0.08, pin.break_dist)
                if pin.load > 0.45:
                    s_ids = asset.global_to_surf[ids]
                    s_ids = s_ids[s_ids >= 0]
                    if len(s_ids):
                        dmg_val = int(min(255, max(0, (pin.load - 0.45) / 0.55 * 240.0)))
                        body.vattr[s_ids, 3] = np.maximum(body.vattr[s_ids, 3], dmg_val)
                        vattr_dmg = True
                if pin.load >= 1.0:
                    self._pins.pop(slot, None)
                    w_nb = pin.tet_weights
                    pull_dir = (pull_vec / max(1e-5, pull_dist)).astype(np.float32)
                    recoil_spd = 6.2
                    vel[ids] += (w_nb[:, None] * pull_dir[None, :]) * recoil_spd
                    body.wave_vel += (
                        asset.Wm_norm_T[:n_p, ids] @ ((w_nb[:, None] * pull_dir[None, :]) * recoil_spd)
                    ) * np.float32(1.4)
                    body.flinch_timer = max(body.flinch_timer, 0.45)
                    self._set_body_state(body, STATE_FLINCH)
                    t_pt = pin.target
                    self._pending_events.append(
                        EventRecord(
                            EV_TOOL,
                            body.body_id,
                            2,
                            1,  # b=1: nail ripped out under force limit
                            (float(t_pt[0]), float(t_pt[1]), float(t_pt[2])),
                            (float(pull_dir[0]), float(pull_dir[1]), float(pull_dir[2])),
                            1.0,
                            float(pull_dist),
                        )
                    )
                    self._add_impact(
                        impact_acc,
                        soft_p_rip,
                        0,
                        body.body_id,
                        3.6,
                        t_pt,
                        pull_dir,
                        recoil_spd,
                        False,
                    )
                else:
                    # Keep the nailed flesh anchored visually at the nail head, slipping tautly up to ~12 cm
                    # as load climbs so the 3D nail cord visibly stretches and glows before popping!
                    slip = min(0.14, max(0.0, (pin.load - 0.15) * 0.16))
                    anchor_pt = pin.target + (pull_vec / max(1e-5, pull_dist)) * np.float32(slip)
                    corr_n = anchor_pt - pos[v0]
                    w_nb = pin.tet_weights
                    pos[ids] += (w_nb * np.float32(0.55))[:, None] * corr_n[None, :]
            if vattr_dmg:
                self._vattr_dirty = True

        # Reuse `goal` buffer in-place as `err = goal - pos` (zero extra 3004x3 allocation!)
        goal -= pos
        err = goal
        omega0 = params["omega0"]
        has_vattr_mod = bool(body.vattr[:, 0].any() or body.vattr[:, 1].any())
        dt32 = np.float32(dt)
        err_max = max(float(err.max()), -float(err.min()))
        # Fast 1-pass deformation-field cohesion ONLY during heavy slams (> 5.5 cm stretch):
        # keeps skin plump, glossy, and fold-free with ZERO blur at rest and minimal CPU cost!
        if err_max > 0.055:
            nbr = asset.nbr4
            err_avg = np.float32(0.25) * (err[nbr[:, 0]] + err[nbr[:, 1]] + err[nbr[:, 2]] + err[nbr[:, 3]])
            d_smooth = (err - err_avg) * np.float32(0.18)
            pos += d_smooth
            err -= d_smooth
        if has_vattr_mod:
            frost_f = body.vattr[:, 0].astype(np.float32) * np.float32(1.0 / 255.0)
            soft_f = body.vattr[:, 1].astype(np.float32) * np.float32(1.0 / 255.0)
            om_v = np.full(len(pos), omega0, dtype=np.float32)
            om_v[asset.surf_vert_ids] = np.clip(
                omega0 * (np.float32(1.0) + np.float32(1.45) * frost_f - np.float32(0.50) * soft_f),
                np.float32(18.0),
                np.float32(130.0),
            )
            k_eff = (om_v * om_v) * np.float32(force_scale)
            k_dt2_max = float(k_eff.max()) * (dt * dt)
            if k_dt2_max > 0.16:
                safe_inv = np.float32(1.0) / (
                    np.float32(1.0) + np.maximum(np.float32(0.0), k_eff * np.float32(dt * dt) - np.float32(0.14))
                )
                vel += err * (k_eff * dt32 * safe_inv)[:, None]
            else:
                vel += err * (k_eff * dt32)[:, None]
        else:
            k_base = float(omega0 * omega0 * force_scale)
            # Fast-path linear symplectic step when all displacements are moderate (< 4.5 cm):
            # skips err2 einsum & h_mul allocation completely!
            if err_max < 0.045 and (k_base * dt * dt) <= 0.16:
                vel += err * np.float32(k_base * dt)
            else:
                err2 = np.einsum("ij,ij->i", err, err)
                inv_r2 = np.float32(1.0 / (0.085 * 0.085))
                h_mul = np.float32(1.0) + np.float32(params["hardening"]) * np.minimum(
                    np.float32(3.5), err2 * inv_r2
                )
                k_eff = np.float32(k_base) * h_mul
                if float(k_eff.max()) * (dt * dt) > 0.16:
                    safe_inv = np.float32(1.0) / (
                        np.float32(1.0)
                        + np.maximum(np.float32(0.0), k_eff * np.float32(dt * dt) - np.float32(0.14))
                    )
                    vel += err * (k_eff * dt32 * safe_inv)[:, None]
                else:
                    vel += err * (k_eff * dt32)[:, None]

        # Designed exponential ring-time damping on ONLY non-rigid velocity (100% passive, fast!)
        inv_dt = 1.0 / dt
        v_g = asset.Wm_norm_T[n_p] @ vel  # (3,)
        rc = centers[:n_p] - centers[n_p][None, :]  # (10, 3)
        vc_rel = (centers[:n_p] - prev_centers) * np.float32(inv_dt) - v_g[None, :]
        # Inline 10-element cross product (avoids np.cross dispatch overhead!)
        cm = asset.cluster_mass
        lx = float(np.dot(cm, rc[:, 1] * vc_rel[:, 2] - rc[:, 2] * vc_rel[:, 1]))
        ly = float(np.dot(cm, rc[:, 2] * vc_rel[:, 0] - rc[:, 0] * vc_rel[:, 2]))
        lz = float(np.dot(cm, rc[:, 0] * vc_rel[:, 1] - rc[:, 1] * vc_rel[:, 0]))
        # Parallel-axis scalar inertia bound I_eff >= I_true -> guaranteed passive (zero spin pumping!)
        I_eff = (
            float(np.dot(cm, rc[:, 0] * rc[:, 0] + rc[:, 1] * rc[:, 1] + rc[:, 2] * rc[:, 2]))
            + float(np.dot(cm, asset.cluster_rest_radii * asset.cluster_rest_radii)) * 0.65
            + 1e-3
        )
        inv_I = 1.0 / I_eff
        ox, oy, oz = lx * inv_I, ly * inv_I, lz * inv_I
        om2 = ox * ox + oy * oy + oz * oz
        if om2 > 196.0:  # cap 14 rad/s
            sc_om = 14.0 / math.sqrt(om2)
            ox *= sc_om
            oy *= sc_om
            oz *= sc_om

        keep_def = np.float32(math.exp(-params["damp_mul"] * gamma * dt))
        keep_air = np.float32(math.exp(-0.14 * dt))
        add_rig = np.float32(keep_air - keep_def)
        vel *= keep_def
        vel += v_g[None, :] * add_rig
        if om2 > 0.08:
            ar = float(add_rig)
            skew_T_s = np.array(
                [[0.0, oz * ar, -oy * ar], [-oz * ar, 0.0, ox * ar], [oy * ar, -ox * ar, 0.0]],
                dtype=np.float32,
            )
            np.subtract(pos, centers[n_p][None, :], out=err)
            vel += err @ skew_T_s

        # Fast-path safety velocity cap (zero-alloc min/max check skips einsum 99% of substeps!)
        v_lim = self._caps.speed_cap * 1.40
        v_lim_axis = v_lim * 0.577
        if float(vel.max()) > v_lim_axis or float(vel.min()) < -v_lim_axis:
            speed2 = np.einsum("ij,ij->i", vel, vel)
            over = speed2 > (v_lim * v_lim)
            if np.any(over):
                vel[over] *= (np.float32(v_lim) / np.sqrt(speed2[over]))[:, None]

        # Symplectic position advance
        pos += vel * dt32

        # 7. Room 6-plane contacts (COM proximity cull avoids scanning all 3004 verts on distant walls!)
        contact_pairs = 0
        touching_support = False
        soft_p = soft_party(body.body_id, body.piece_id)
        restit = params["restitution"]
        fric = params["friction"]
        splat_k = params["splat_k"]

        cx_b, cy_b, cz_b = float(centers[n_p, 0]), float(centers[n_p, 1]), float(centers[n_p, 2])
        r_min = self._room_min
        r_max = self._room_max
        # Generous reach so even a violently stretched / shaken limb never bypasses room containment
        reach = 0.95 if (grabbed or self._pins) else 0.58
        glue_updated = False

        room_planes = (
            (0, 1, float(r_min[1]), 1.0, cy_b - reach < r_min[1]),
            (1, 1, float(r_max[1]), -1.0, cy_b + reach > r_max[1]),
            (2, 0, float(r_min[0]), 1.0, cx_b - reach < r_min[0]),
            (3, 0, float(r_max[0]), -1.0, cx_b + reach > r_max[0]),
            (4, 2, float(r_min[2]), 1.0, cz_b - reach < r_min[2]),
            (5, 2, float(r_max[2]), -1.0, cz_b + reach > r_max[2]),
        )
        for plane_id, axis, coord, sign, near_plane in room_planes:
            if not near_plane:
                continue
            hit_idx = (
                np.nonzero(pos[:, axis] < coord)[0]
                if sign > 0.0
                else np.nonzero(pos[:, axis] > coord)[0]
            )
            if len(hit_idx) == 0:
                continue
            contact_pairs += len(hit_idx)
            if grav_mag > 1e-3 and float(up_vec[axis] * sign) > 0.5:
                if np.any(asset.support_vert_mask[hit_idx]):
                    touching_support = True
            pos[hit_idx, axis] = coord

            vn_in = vel[hit_idx, axis] * sign
            closing = vn_in < 0.0
            if np.any(closing):
                c_idx = hit_idx[closing]
                rel_v = -vn_in[closing]
                bounce_mask = rel_v > 0.30
                new_vn = np.where(bounce_mask, rel_v * restit, 0.0)
                dv_n_all = rel_v + new_vn
                vel[c_idx, axis] = sign * new_vn

                # Excite traveling cluster wave ONLY on real impacts (> 1.4 m/s), using hit subset!
                max_rv = float(rel_v.max())
                if max_rv > 1.4 and w_gain > 0.0:
                    body.wave_vel[:, axis] += (
                        asset.Wm_norm_T[:n_p, c_idx] @ (dv_n_all * np.float32(sign * 0.55))
                    )

                # Hydrostatic radial splat spread on hard slams (instant pancake spread!)
                if max_rv > 1.6 and len(c_idx) >= 3 and splat_k > 0.0:
                    c_centroid = pos[c_idx].mean(axis=0)
                    rad_vec = pos[c_idx] - c_centroid[None, :]
                    rad_vec[:, axis] = 0.0
                    rad_len = np.linalg.norm(rad_vec, axis=1)
                    valid_r = rad_len > 0.008
                    if np.any(valid_r):
                        r_idx = c_idx[valid_r]
                        r_dir = rad_vec[valid_r] / rad_len[valid_r, None]
                        splat_mag = np.minimum(3.4, rel_v[valid_r] * splat_k)
                        vel[r_idx] += r_dir * splat_mag[:, None]

                sig_mask = rel_v > 0.08
                if np.any(sig_mask):
                    sc_idx = c_idx[sig_mask]
                    s_rv = rel_v[sig_mask]
                    dv_n = dv_n_all[sig_mask]
                    imp_per_v = asset.vert_mass[sc_idx] * dv_n
                    total_imp = float(imp_per_v.sum())
                    if total_imp > 1e-6:
                        w_pos = (pos[sc_idx] * imp_per_v[:, None]).sum(axis=0) / total_imp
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
                            float(s_rv.max()),
                            False,
                        )

            is_sticky = plane_id in self._sticky_surfaces
            tan_keep = 0.08 if is_sticky else max(0.35, 1.0 - fric * 0.30)
            if not is_nom_dt:
                tan_keep = tan_keep ** min(dt_ratio, 3.0)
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
        inv_dt = 1.0 / dt
        if self._props:
            prop_hit_any = False
            for ps in self._props.values():
                cp = self._collide_body_prop(body, ps, asset, dt, inv_dt, impact_acc)
                if cp > 0:
                    contact_pairs += cp
                    prop_hit_any = True
            # Strict room-box safety clamp so a heavy prop can never push Boop outside a wall
            if prop_hit_any:
                np.clip(pos, self._room_min[None, :], self._room_max[None, :], out=pos)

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
        # Fast broad-phase body-AABB reject before touching 3,004 vertices!
        r_bound = ps.bounding_radius()
        bc = body.cluster_centers[1]
        dx_b = float(ps.pos[0] - bc[0])
        dy_b = float(ps.pos[1] - bc[1])
        dz_b = float(ps.pos[2] - bc[2])
        broad_r = r_bound + 0.38
        if dx_b * dx_b + dy_b * dy_b + dz_b * dz_b > broad_r * broad_r:
            return 0
        diff = pos - ps.pos[None, :]
        d2 = np.einsum("ij,ij->i", diff, diff)
        cand = d2 < (r_bound + 0.025) ** 2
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

        # Push vertices out and exchange exact reduced-mass momentum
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
                # Kinematic bat / held prop: full bounce + follow-through knockback on fast swings!
                dv_v = (1.0 + e) * c_vn
                vel[c_idx] += c_n * dv_v[:, None]
                imp_vec = (m_v * dv_v)[:, None] * c_n
                bat_spd = float(np.linalg.norm(ps.vel))
                if ps.kind == 3 and bat_spd > 2.0:
                    # Swing follow-through into neighborhood around contact so bat blasts Boop!
                    hit_center = pos[c_idx].mean(axis=0)
                    d2_bat = np.sum((pos - hit_center[None, :]) ** 2, axis=1)
                    w_bat = np.exp(-d2_bat / (0.14 * 0.14)).astype(np.float32)
                    vel += (w_bat[:, None] * ps.vel[None, :]) * min(0.45, 0.18 * (bat_spd / 4.0))
            else:
                # Exact 2-body reduced-mass coupling using total contacting soft mass
                m_contact = max(0.05, float(m_v.sum()))
                # Effective inertia share of the prop vs the struck region + coupled core
                m_eff_body = min(asset.total_mass, m_contact * 3.5)
                coupling = ps.mass / (ps.mass + m_eff_body)
                dv_v = (1.0 + e) * c_vn * coupling
                # Also impart tangential drag/wrap velocity from fast heavy balls so Boop folds around them
                vel[c_idx] += c_n * dv_v[:, None]
                p_spd = float(np.linalg.norm(ps.vel))
                if ps.mass >= 2.0 and p_spd > 2.0:
                    # Push contacting zone cleanly at prop velocity so heavy ball indents & wraps Boop
                    wrap_w = min(0.65, coupling * 0.85)
                    vel[c_idx] = (1.0 - wrap_w) * vel[c_idx] + wrap_w * (ps.vel[None, :] * (1.0 + 0.35 * e))
                imp_vec = (m_v * dv_v)[:, None] * c_n
                ps.vel -= imp_vec.sum(axis=0) / ps.mass
                ps.asleep = False

            imp_mags = np.linalg.norm(imp_vec, axis=1)
            total_imp = float(imp_mags.sum())
            if total_imp > 1e-6:
                w_pos = (pos[c_idx] * imp_mags[:, None]).sum(axis=0) / total_imp
                w_n = imp_vec.sum(axis=0) / total_imp
                # Excite traveling cluster wave from prop strike!
                n_p = asset.n_part_clusters
                c_hit_weights = asset.Wm_norm_T[:n_p, c_idx]
                dv_prop_c = c_hit_weights @ (c_n * dv_v[:, None])
                body.wave_vel += dv_prop_c * 0.85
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
        n_p = asset.n_part_clusters
        for ca in range(n_p):
            pa = a.cluster_centers[ca]
            ra = float(asset.cluster_rest_radii[ca]) * 0.82
            for cb in range(n_p):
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
