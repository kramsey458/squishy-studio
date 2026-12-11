"""Soft-body visceral injury physics for the Range (branch ``hurt``).

Three physical systems, all strictly inactive (``body.hurt is None``) on unhurt launches so
non-injuring launches stay bit-equal to baseline:

1. **Material-dependent pre-snap stretch & true limb detachment**:
   When a limb exceeds its tear threshold (at the launcher or on high-shear impact in flight),
   it enters a brief material-specific necking/stretch phase (``TearingLimb``) whose elongation,
   tether stiffness, radial necking, and snap recoil differ cleanly across Jelly (0), Gummy (1),
   Rubber (2), and Dough (3). At snap time the seam physically severs: the limb spawns as its own
   independent 2-cluster + global soft body (``DetachedLimb``) with its real mass, momentum, spin,
   deformation, and collisions against the room planes, Range rig pieces, and bouncers. Main Boop's
   masked operators exclude the detached limb's mass, inertia, clusters, bones, air faces, and
   contacts, and collapse its vertices cleanly onto the trunk-side seam ring (zero ghost pull,
   zero ghost collision, zero ghost shadow).

2. **Hurt-part structural failure (crumple, wrong-way bend, hang & drag, limp KO)**:
   When a core part is knocked out (head/torso/pelvis) or a limb crush-breaks in flight (e.g. a
   broken leg on a landing roll), that part loses elastic stiffness and muscle drive, acquires
   persistent compressive/sheared ``crumple_F`` deformation, relaxes its joint orientation spring
   (with wrong-way buckling on broken limbs), disables upright standing balance, and experiences
   elevated floor-drag friction on broken legs until the next launch (``Again``).

3. **Single-limb flight-impact failure**:
   Measures each limb's specific local impulse velocity (``|J_part| / m_part``) and joint-shear
   asymmetry against its parent trunk and opposite mate during post-launch flight, above every
   clean S1-S6 / Viaduct / Open Field baseline, so a single outstretched arm clipping a barrier or
   a single bare leg slamming a deck fails alone.

Wire protocol:
   Detached soft-body vertex streams ride in an additive Protocol v1 ``SNAPSHOT``
   ``ExtensionSection`` (``EXT_DETACHED_LIMBS = 0x0101``). When no limbs are detached, zero
   extension bytes are sent.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import soft_core
from .protocol import ExtensionSection

# Additive SNAPSHOT ExtensionSection ID for real detached soft-body limb vertex streams.
EXT_DETACHED_LIMBS = 0x0101

_EXT_HDR = struct.Struct("<HH")
_LIMB_HDR = struct.Struct("<BBH7f")

# Anatomical mapping for assets/boop/boop.npz (10 part clusters, 9 bones, 7 parts)
# Parts: 0=head, 1=torso, 2=pelvis, 3=arm_l, 4=arm_r, 5=leg_l, 6=leg_r
# Clusters: 0=head, 1=upper_torso, 2=belly, 3=pelvis, 4=uarm_l, 5=hand_l,
#           6=uarm_r, 7=hand_r, 8=leg_l, 9=leg_r
# Bones: 0:(1->0), 1:(1->2), 2:(2->3), 3:(1->4), 4:(4->5), 5:(1->6), 6:(6->7), 7:(3->8), 8:(3->9)
PART_CLUSTERS: dict[int, tuple[int, ...]] = {
    0: (0,),
    1: (1, 2),
    2: (3,),
    3: (4, 5),
    4: (6, 7),
    5: (8,),
    6: (9,),
}
PART_ROOT_BONE: dict[int, int] = {
    0: 0,
    1: 1,
    2: 2,
    3: 3,
    4: 5,
    5: 7,
    6: 8,
}
PART_ALL_BONES: dict[int, tuple[int, ...]] = {
    0: (0,),
    1: (1, 2),
    2: (2,),
    3: (3, 4),
    4: (5, 6),
    5: (7,),
    6: (8,),
}
LIMB_PARTS: tuple[int, ...] = (3, 4, 5, 6)
LIMB_MATE: dict[int, int] = {3: 4, 4: 3, 5: 6, 6: 5}
LIMB_PARENT_PART: dict[int, int] = {3: 1, 4: 1, 5: 2, 6: 2}
LIMB_PARENT_CLUSTER: dict[int, int] = {3: 1, 4: 1, 5: 3, 6: 3}
LIMB_PROX_CLUSTER: dict[int, int] = {3: 4, 4: 6, 5: 8, 6: 9}

# Single-limb post-launch flight impact failure thresholds (m/s, gear-adjusted g_dv = |J_p|/(m_p*sqrt(gear))).
# Strictly above measured clean maxima across all 93 clean 132-suite runs + all 4 materials + Viaduct + Open Field:
#   clean arms: max g_dv=25.42 (132-suite), 28.50 symmetric (Viaduct Sling, asym<=9.4)
#   clean legs: max asymmetric (asym>=10) g_dv=19.03 across all 4 materials (22.95 symmetric)
# Pure single-leg hits (asym >= 16 m/s, where one bare leg absorbs the entire roll while the core
# and mate leg stay near zero) break at LEG_FLIGHT_PURE_GDV=22.0, keeping a >1.1 m/s cross-platform
# margin across x86 OpenBLAS, ARM64 Accelerate, and Pyodide WASM without touching any near-symmetric hit.
ARM_FLIGHT_TEAR_GDV = 27.8
ARM_FLIGHT_TEAR_ASYM = 12.0
ARM_FLIGHT_TEAR_ABS_GDV = 32.0

LEG_FLIGHT_BREAK_GDV = 24.0
LEG_FLIGHT_BREAK_ASYM = 10.0
LEG_FLIGHT_PURE_GDV = 22.8
LEG_FLIGHT_PURE_ASYM = 16.0
LEG_FLIGHT_BREAK_ABS_GDV = 28.0
LEG_FLIGHT_TEAR_GDV = 34.0
LEG_FLIGHT_TEAR_ASYM = 16.0

# Material scaling on post-launch single-limb flight impacts (0=Jelly, 1=Gummy, 2=Rubber, 3=Dough).
# Gummy stays at 1.00 (baseline parity); soft Jelly and clay Dough tear sooner on high-shear hits;
# taut Rubber withstands harder asymmetric bounces.
MATERIAL_IMPACT_MUL: dict[int, float] = {0: 0.90, 1: 1.00, 2: 1.15, 3: 1.00}

# Material-specific pre-snap stretch, necking, recoil, and post-detach soft-body dynamics.
# Strictly ordered pre-snap elongation: Dough < Jelly < Gummy < Rubber.
MATERIAL_TEAR_PARAMS: dict[int, dict[str, float]] = {
    # 0 Jelly: translucent bouncy wobble, moderate-long stretch, quivering elastic snap
    0: {
        "pre_stretch": 1.90,
        "extra_stretch": 0.60,
        "max_pre_s": 0.110,
        "min_pre_s": 0.014,
        "neck_k": 48.0,
        "neck_damp": 4.0,
        "neck_thin": 0.28,
        "sep_kick": 3.4,
        "tear_pull": 55.0,
        "snap_recoil": 2.4,
        "limb_omega0": 54.0,
        "limb_ring_time": 1.8,
        "limb_damp_mul": 1.45,
        "limb_lame_nu": 1.40,
        "limb_restit": 0.54,
        "limb_fric": 0.40,
        "limb_plastic": 0.0,
        "limb_joint_len": 0.72,
        "limb_joint_ang": 0.22,
    },
    # 1 Gummy (default): chewy viscoelastic taffy pull, strong radial necking, slow gummy snap
    1: {
        "pre_stretch": 2.45,
        "extra_stretch": 1.00,
        "max_pre_s": 0.155,
        "min_pre_s": 0.018,
        "neck_k": 55.0,
        "neck_damp": 9.0,
        "neck_thin": 0.48,
        "sep_kick": 3.8,
        "tear_pull": 82.0,
        "snap_recoil": 1.25,
        "limb_omega0": 60.0,
        "limb_ring_time": 1.0,
        "limb_damp_mul": 2.25,
        "limb_lame_nu": 1.20,
        "limb_restit": 0.26,
        "limb_fric": 0.58,
        "limb_plastic": 0.22,
        "limb_joint_len": 0.76,
        "limb_joint_ang": 0.24,
    },
    # 2 Rubber: high-tension taut band stretch, farthest elongation, violent elastic whip recoil
    2: {
        "pre_stretch": 2.95,
        "extra_stretch": 1.35,
        "max_pre_s": 0.175,
        "min_pre_s": 0.020,
        "neck_k": 75.0,
        "neck_damp": 5.0,
        "neck_thin": 0.36,
        "sep_kick": 4.6,
        "tear_pull": 115.0,
        "snap_recoil": 4.8,
        "limb_omega0": 84.0,
        "limb_ring_time": 0.65,
        "limb_damp_mul": 1.65,
        "limb_lame_nu": 1.50,
        "limb_restit": 0.72,
        "limb_fric": 0.50,
        "limb_plastic": 0.0,
        "limb_joint_len": 0.82,
        "limb_joint_ang": 0.32,
    },
    # 3 Dough: short plastic clay tear, minimal stretch, dead low-recoil thud & permanent squish
    3: {
        "pre_stretch": 1.38,
        "extra_stretch": 0.22,
        "max_pre_s": 0.048,
        "min_pre_s": 0.010,
        "neck_k": 32.0,
        "neck_damp": 16.0,
        "neck_thin": 0.16,
        "sep_kick": 2.2,
        "tear_pull": 38.0,
        "snap_recoil": 0.35,
        "limb_omega0": 44.0,
        "limb_ring_time": 0.25,
        "limb_damp_mul": 3.10,
        "limb_lame_nu": 0.90,
        "limb_restit": 0.08,
        "limb_fric": 0.78,
        "limb_plastic": 0.52,
        "limb_joint_len": 0.65,
        "limb_joint_ang": 0.18,
    },
}

LIMB_SPEED_CAP_MPS = 60.0
LIMB_AIR_DRAG_K = 0.045  # light quadratic drag acceleration scale (1/m)
LIMB_SPLIT_STEP_M = 0.03
LIMB_SPLIT_MAX = 6
LIMB_SLEEP_S = 0.5  # a limb at rest on the floor this long stops its steps (it is drawn only)

# Cache keyed by id(asset) -> HurtAssetCache (assets live for the whole backend lifetime)
_ASSET_CACHE: dict[int, HurtAssetCache] = {}


def _svd_rot(F: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Batch SVD polar decomposition returning (U, S, Vt, R) with det(R) = +1."""
    U, S, Vt = np.linalg.svd(F)
    R = U @ Vt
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
    return U, S, Vt, R


@dataclass(slots=True)
class LimbAsset:
    """Precomputed rest-pose soft-body mesh & 2-cluster shape-matching data for one limb."""

    part: int
    tet_ids: np.ndarray  # (N_l,) int32 global tet vert indices
    surf_local: np.ndarray  # (N_s,) int32 local indices in ascending original surf_vert_id order
    seam_local: np.ndarray  # (N_sm,) int32 proximal tear-face local indices
    distal_local: np.ndarray  # (N_d,) int32 distal half local indices
    trunk_seam_global: np.ndarray  # (N_ts,) int32 global tet verts on trunk side of seam
    seam_rest_axis: np.ndarray  # (3,) float32 unit axis from limb COM -> seam ring in rest pose
    seam_rest_radius: float
    rest_pos: np.ndarray  # (N_l, 3) float32
    vert_mass: np.ndarray  # (N_l,) float32
    total_mass: float
    # 2 anatomical sub-clusters + 1 global cluster = 3 clusters
    n_sub: int
    n_clusters: int
    W_part: np.ndarray  # (N_l, 2) float32
    Wm_norm_T: np.ndarray  # (3, N_l) float32
    WQ_flat: np.ndarray  # (N_l, 9) float32
    Wq_part_flat: np.ndarray  # (N_l, 6) float32
    A_qq_inv: np.ndarray  # (3, 3, 3) float32
    q_global: np.ndarray  # (N_l, 3) float32
    rest_com: np.ndarray  # (3,) float32
    cluster_mass: np.ndarray  # (2,) float32
    cluster_rest_centers: np.ndarray  # (2, 3) float32
    cluster_rest_radii: np.ndarray  # (2,) float32
    bone_d_rest: np.ndarray  # (3,) float32 (cluster 1 - cluster 0)
    bone_l_rest: float
    bone_wp: float
    bone_wc: float
    eye_clusters: np.ndarray  # (3, 3, 3) float32
    # Proximal necking weights on limb vertices (1 at tear seam -> 0 toward distal tip)
    neck_w: np.ndarray  # (N_l,) float32


@dataclass(slots=True)
class HurtAssetCache:
    """Per-asset anatomical masks and precomputed LimbAssets."""

    n_tet: int
    vert_part: np.ndarray  # (N_tet,) int32 in 0..6
    part_tet_ids: dict[int, np.ndarray]
    part_tri_mask: dict[int, np.ndarray]  # (N_surf_tris,) bool: triangles touching this part
    ref_vert: int  # guaranteed core (torso) tet vertex index
    limbs: dict[int, LimbAsset]
    # Precomputed rest-pose axis from parent cluster to limb cluster for each limb part
    limb_rest_dir: dict[int, np.ndarray]
    limb_rest_len: dict[int, float]
    # Base cluster weights (N_tet, 10) & vert_mass (N_tet,) references
    asset_ref: Any


def _build_limb_asset(asset: Any, vert_part: np.ndarray, part: int) -> LimbAsset:
    tet_ids = np.flatnonzero(vert_part == part).astype(np.int32)
    n_l = len(tet_ids)
    g2l = np.full(len(vert_part), -1, dtype=np.int32)
    g2l[tet_ids] = np.arange(n_l, dtype=np.int32)

    # Surface vertices of this part in EXACT ascending global surf_vert index order
    surf_vert_ids = np.asarray(asset.surf_vert_ids, dtype=np.int32)
    surf_mask = vert_part[surf_vert_ids] == part
    surf_global = surf_vert_ids[surf_mask]
    surf_local = g2l[surf_global].astype(np.int32)

    # Seam vertices: tets spanning part and non-part
    tets = np.asarray(asset.tets, dtype=np.int32)
    tp = vert_part[tets]
    in_p = tp == part
    cnt = in_p.sum(axis=1)
    seam_tets = tets[(cnt > 0) & (cnt < 4)]
    if len(seam_tets):
        flat = np.unique(seam_tets.reshape(-1))
        limb_seam_g = flat[vert_part[flat] == part]
        trunk_seam_g = flat[vert_part[flat] != part]
    else:
        limb_seam_g = tet_ids[:1]
        trunk_seam_g = np.flatnonzero(vert_part == LIMB_PARENT_PART[part])[:4].astype(np.int32)

    # Also include surface-triangle seam vertices so trunk_seam matches client ringOf(seamVerts)
    st_g = surf_vert_ids[np.asarray(asset.surf_tris, dtype=np.int32)]
    stp = vert_part[st_g]
    scnt = (stp == part).sum(axis=1)
    stris = st_g[(scnt > 0) & (scnt < 3)]
    if len(stris):
        sflat = np.unique(stris.reshape(-1))
        trunk_surf_g = sflat[vert_part[sflat] != part]
        limb_surf_g = sflat[vert_part[sflat] == part]
        if len(trunk_surf_g) >= 3:
            trunk_seam_g = trunk_surf_g.astype(np.int32)
        if len(limb_surf_g) >= 3:
            limb_seam_g = limb_surf_g.astype(np.int32)

    seam_local = g2l[limb_seam_g].astype(np.int32)
    trunk_seam_global = trunk_seam_g.astype(np.int32)

    rest_pos = np.ascontiguousarray(asset.tet_verts[tet_ids], dtype=np.float32)
    vm = np.ascontiguousarray(asset.vert_mass[tet_ids], dtype=np.float32)
    total_mass = float(vm.sum())
    rest_com = ((vm @ rest_pos) / max(1e-6, total_mass)).astype(np.float32)

    seam_c = rest_pos[seam_local].mean(axis=0)
    axis_v = seam_c - rest_com
    al = float(np.linalg.norm(axis_v))
    seam_rest_axis = (axis_v / max(1e-6, al)).astype(np.float32)
    seam_rest_radius = float(np.mean(np.linalg.norm(rest_pos[seam_local] - seam_c[None, :], axis=1)))

    # Project along limb axis (0 at seam -> 1 at distal tip)
    away = -seam_rest_axis
    proj = (rest_pos - seam_c[None, :]) @ away
    p_lo = float(np.min(proj))
    p_hi = float(np.max(proj))
    p_span = max(1e-4, p_hi - p_lo)
    u_along = np.clip((proj - p_lo) / p_span, 0.0, 1.0).astype(np.float32)
    p_mid = float(np.median(proj))

    # Build 2 smooth anatomical sub-clusters (proximal=0, distal=1) using internal limb tets
    sub_id = (proj >= p_mid).astype(np.int32)
    distal_local = np.flatnonzero(sub_id == 1).astype(np.int32)
    W_part = np.zeros((n_l, 2), dtype=np.float32)
    W_part[np.arange(n_l), sub_id] = 1.0

    # Smooth across internal limb tet edges (3 passes)
    limb_tets_g = tets[cnt == 4]
    if len(limb_tets_g):
        lt = g2l[limb_tets_g]
        ep = np.vstack([lt[:, [0, 1]], lt[:, [0, 2]], lt[:, [0, 3]], lt[:, [1, 2]], lt[:, [1, 3]], lt[:, [2, 3]]])
        deg = np.zeros(n_l, dtype=np.float32)
        np.add.at(deg, ep[:, 0], 1.0)
        np.add.at(deg, ep[:, 1], 1.0)
        deg = np.maximum(1.0, deg)
        for _ in range(3):
            acc = np.zeros_like(W_part)
            np.add.at(acc, ep[:, 0], W_part[ep[:, 1]])
            np.add.at(acc, ep[:, 1], W_part[ep[:, 0]])
            W_part = 0.55 * W_part + 0.45 * (acc / deg[:, None])
            W_part /= np.maximum(1e-6, W_part.sum(axis=1, keepdims=True))
    W_part = np.ascontiguousarray(W_part, dtype=np.float32)

    n_sub = 2
    n_clusters = 3
    W_all = np.concatenate([W_part, np.ones((n_l, 1), dtype=np.float32)], axis=1)
    Wm = W_all * vm[:, None]
    M_c = np.maximum(1e-6, Wm.sum(axis=0))
    Wm_norm_T = np.ascontiguousarray((Wm / M_c[None, :]).T, dtype=np.float32)
    rest_centers = Wm_norm_T @ rest_pos
    cluster_mass = M_c[:n_sub].astype(np.float32, copy=True)

    WQ_blocks = []
    Wq_part_blocks = []
    A_qq_inv = np.zeros((n_clusters, 3, 3), dtype=np.float32)
    cluster_rest_radii = np.zeros(n_sub, dtype=np.float32)
    for c in range(n_clusters):
        q_c = rest_pos - rest_centers[c][None, :]
        wq_c = Wm[:, c : c + 1] * q_c
        WQ_blocks.append(wq_c)
        A_qq = (wq_c.T @ q_c).astype(np.float64)
        reg = max(1e-8, float(np.trace(A_qq)) * 1e-4)
        A_qq_inv[c] = np.linalg.inv(A_qq + reg * np.eye(3, dtype=np.float64)).astype(np.float32)
        if c < n_sub:
            Wq_part_blocks.append(W_part[:, c : c + 1] * q_c)
            mem = sub_id == c
            if np.any(mem):
                cluster_rest_radii[c] = float(np.percentile(np.linalg.norm(q_c[mem], axis=1), 92))
            else:
                cluster_rest_radii[c] = 0.035

    WQ_flat = np.ascontiguousarray(np.hstack(WQ_blocks), dtype=np.float32)
    Wq_part_flat = np.ascontiguousarray(np.hstack(Wq_part_blocks), dtype=np.float32)
    q_global = np.ascontiguousarray(rest_pos - rest_centers[2][None, :], dtype=np.float32)
    bone_d_rest = (rest_centers[1] - rest_centers[0]).astype(np.float32)
    bone_l_rest = max(1e-4, float(np.linalg.norm(bone_d_rest)))
    msum = max(1e-6, float(cluster_mass[0] + cluster_mass[1]))
    bone_wp = float(cluster_mass[1] / msum)
    bone_wc = float(cluster_mass[0] / msum)
    eye_clusters = np.broadcast_to(np.eye(3, dtype=np.float32), (n_clusters, 3, 3)).copy()
    neck_w = np.ascontiguousarray(np.clip(1.0 - u_along * 1.65, 0.0, 1.0), dtype=np.float32)

    return LimbAsset(
        part=part,
        tet_ids=tet_ids,
        surf_local=surf_local,
        seam_local=seam_local,
        distal_local=distal_local,
        trunk_seam_global=trunk_seam_global,
        seam_rest_axis=seam_rest_axis,
        seam_rest_radius=max(0.018, seam_rest_radius),
        rest_pos=rest_pos,
        vert_mass=vm,
        total_mass=total_mass,
        n_sub=n_sub,
        n_clusters=n_clusters,
        W_part=W_part,
        Wm_norm_T=Wm_norm_T,
        WQ_flat=WQ_flat,
        Wq_part_flat=Wq_part_flat,
        A_qq_inv=A_qq_inv,
        q_global=q_global,
        rest_com=rest_centers[2].copy(),
        cluster_mass=cluster_mass,
        cluster_rest_centers=rest_centers[:n_sub].copy(),
        cluster_rest_radii=cluster_rest_radii,
        bone_d_rest=bone_d_rest,
        bone_l_rest=bone_l_rest,
        bone_wp=bone_wp,
        bone_wc=bone_wc,
        eye_clusters=eye_clusters,
        neck_w=neck_w,
    )


def get_hurt_asset(asset: Any) -> HurtAssetCache:
    """Return cached HurtAssetCache for ``asset`` (built once per Boop asset)."""
    key = id(asset)
    cached = _ASSET_CACHE.get(key)
    if cached is not None and cached.asset_ref is asset:
        return cached

    n_tet = int(len(asset.tet_verts))
    votes = np.zeros((n_tet, len(asset.part_names)), dtype=np.float32)
    tets = np.asarray(asset.tets, dtype=np.int32)
    tpart = np.asarray(asset.tet_part, dtype=np.int32)
    for col in range(4):
        np.add.at(votes, (tets[:, col], tpart), 1.0)
    # Match range_levels.PARTS order ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")
    parts_order = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")
    p_map = np.array([parts_order.index(n) if n in parts_order else 1 for n in asset.part_names], dtype=np.int32)
    vert_part = p_map[votes.argmax(axis=1)]

    part_tet_ids = {p: np.flatnonzero(vert_part == p).astype(np.int32) for p in range(7)}
    surf_part = vert_part[np.asarray(asset.surf_vert_ids, dtype=np.int32)]
    tris = np.asarray(asset.surf_tris, dtype=np.int32)
    tp_surf = surf_part[tris]
    part_tri_mask = {p: np.any(tp_surf == p, axis=1) for p in range(7)}

    torso_ids = part_tet_ids[1]
    ref_vert = int(torso_ids[0]) if len(torso_ids) else 0

    limbs = {p: _build_limb_asset(asset, vert_part, p) for p in LIMB_PARTS}
    rc = np.asarray(asset.cluster_rest_centers, dtype=np.float32)
    limb_rest_dir: dict[int, np.ndarray] = {}
    limb_rest_len: dict[int, float] = {}
    for p in LIMB_PARTS:
        pa = LIMB_PARENT_CLUSTER[p]
        ch = PART_CLUSTERS[p][-1]
        dv = rc[ch] - rc[pa]
        dl = max(1e-4, float(np.linalg.norm(dv)))
        limb_rest_dir[p] = (dv / dl).astype(np.float32)
        limb_rest_len[p] = dl

    cache = HurtAssetCache(
        n_tet=n_tet,
        vert_part=vert_part,
        part_tet_ids=part_tet_ids,
        part_tri_mask=part_tri_mask,
        ref_vert=ref_vert,
        limbs=limbs,
        limb_rest_dir=limb_rest_dir,
        limb_rest_len=limb_rest_len,
        asset_ref=asset,
    )
    _ASSET_CACHE[key] = cache
    return cache


# ---------------------------------------------------------------------------
# Detached limb: independent simulated soft body
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class DetachedLimb:
    """A severed limb simulated as its own 2-cluster + global viscoelastic soft body."""

    body_id: int
    part: int
    preset: int
    asset: LimbAsset
    pos: np.ndarray  # (N_l, 3) float32 world
    vel: np.ndarray  # (N_l, 3) float32 world
    cluster_centers: np.ndarray  # (2, 3) float32 world
    plastic_F: np.ndarray  # (3, 3, 3) float32
    age: float = 0.0
    rest_s: float = 0.0
    speed: float = 0.0
    touching_support: bool = False
    bounces: int = 0
    piece_hits: int = 0
    _prev_touch: bool = False
    _sleep_key: tuple[float, float, float, float] | None = None  # the room bounds when it fell asleep
    _held_s: float = 0.0  # a substep held to step with the next one (a calm limb)

    def com(self) -> np.ndarray:
        x_ref = self.pos[0]
        return (self.asset.Wm_norm_T[2] @ (self.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)

    def vcom(self) -> np.ndarray:
        return (self.asset.Wm_norm_T[2] @ self.vel).astype(np.float64)

    def surf_positions(self) -> np.ndarray:
        return self.pos[self.asset.surf_local]

    def seam_frame(self) -> tuple[np.ndarray, np.ndarray, float]:
        """Return (seam_end_world, seam_axis_unit_world, seam_radius_m)."""
        seam_pts = self.pos[self.asset.seam_local]
        end = seam_pts.mean(axis=0).astype(np.float32)
        c = self.com().astype(np.float32)
        ax = end - c
        al = float(np.linalg.norm(ax))
        axis = (ax / al).astype(np.float32) if al > 1e-5 else self.asset.seam_rest_axis.copy()
        rad = float(np.mean(np.linalg.norm(seam_pts - end[None, :], axis=1)))
        return end, axis, max(0.015, min(0.09, rad))

    def step_substep(
        self,
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        pieces_space: Any,
        objects: dict[int, Any] | None,
        hold_ok: bool = False,
    ) -> None:
        """Advance this detached limb by ``dt``, with an internal split when it is fast near a surface
        or rings fast about its own mean motion (see ``_split_speed``). A limb at rest on the floor
        sleeps (no steps) until the room's bounds change.

        ``hold_ok`` (not on the tick's last substep): a calm limb (no split even for two substeps
        at once) holds this substep and steps it with the next one, so it takes 3 steps a tick, not
        5. The limb is drawn only, and it is always current at the end of a tick.
        """
        if self.rest_s >= LIMB_SLEEP_S and self.speed < 0.10:
            key = (float(room_min[0]), float(room_min[1]), float(room_min[2]), float(room_max[2]))
            if self._sleep_key is None and float(self.pos[:, 1].min()) <= key[1] + 0.002:
                self._sleep_key = key
            if self._sleep_key is not None:
                if self._sleep_key == key:
                    self.age += dt + self._held_s
                    self._held_s = 0.0
                    return
                self._sleep_key = None
                self.rest_s = 0.0
        sp2 = np.einsum("ij,ij->i", self.vel, self.vel)
        vmax = math.sqrt(float(sp2.max()))
        if hold_ok and self._held_s == 0.0:
            h2 = 2.0 * dt
            if vmax * h2 <= LIMB_SPLIT_STEP_M or (
                self._split_speed(h2, vmax, room_min, room_max, pieces_space, objects) * h2 <= LIMB_SPLIT_STEP_M
            ):
                self._held_s = dt
                return
        dt = dt + self._held_s
        self._held_s = 0.0
        n_split = 1
        if vmax * dt > LIMB_SPLIT_STEP_M:
            v_split = self._split_speed(dt, vmax, room_min, room_max, pieces_space, objects)
            n_split = max(1, min(LIMB_SPLIT_MAX, int(math.ceil(v_split * dt / LIMB_SPLIT_STEP_M))))
        h = dt / n_split
        for _ in range(n_split):
            self._step_once(h, grav, room_min, room_max, pieces_space, objects)

    def _split_speed(
        self,
        dt: float,
        vmax: float,
        room_min: np.ndarray,
        room_max: np.ndarray,
        pieces_space: Any,
        objects: dict[int, Any] | None,
    ) -> float:
        """The speed that sets the internal split. A rigid flight in open air needs no split: only
        the speed about the limb's mean motion (spin, squash) counts there. Near a room plane the
        speed toward that plane counts too (a half space stops a vertex at any depth). Near a piece
        or a bouncer, the full speed counts, so no vertex passes through a thin piece."""
        pos = self.pos
        vel = self.vel
        reach = vmax * dt + 0.05
        if pieces_space is not None and pieces_space.near_body(pos, vel, dt, margin=0.05):
            return vmax
        lo = pos.min(axis=0)
        hi = pos.max(axis=0)
        if objects:
            y0 = float(room_min[1])
            for o in objects.values():
                if o.kind != "bouncer":
                    continue
                op = o.params
                hx = float(op["half_x"]) if op and "half_x" in op else 0.7
                top = y0 + (float(op["top"]) if op and "top" in op else 0.14)
                if float(lo[1]) < top + reach and float(lo[0]) < o.x + hx + reach and float(hi[0]) > o.x - hx - reach:
                    return vmax
        d = vel - (self.asset.Wm_norm_T[2] @ vel)[None, :]
        v = math.sqrt(float(np.einsum("ij,ij->i", d, d).max()))
        if float(lo[1]) - float(room_min[1]) < reach:
            v = max(v, -float(vel[:, 1].min()))
        if float(lo[0]) - float(room_min[0]) < reach:
            v = max(v, -float(vel[:, 0].min()))
        if float(lo[2]) - float(room_min[2]) < reach:
            v = max(v, -float(vel[:, 2].min()))
        if float(room_max[2]) - float(hi[2]) < reach:
            v = max(v, float(vel[:, 2].max()))
        return min(v, vmax)

    def _advance_numpy(
        self,
        mp: dict[str, float],
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        restit: float,
        tan_keep: np.float32,
    ) -> bool:
        """Steps 1 to 4 of _step_once up to the pieces: gravity and air, the shape matching, the
        elastic push, the damping, the advance, the floor and the walls. Returns the support."""
        la = self.asset
        pos = self.pos
        vel = self.vel
        prev_centers = self.cluster_centers

        # 1. Gravity + light quadratic air drag
        vel += grav[None, :] * np.float32(dt)
        vc = la.Wm_norm_T[2] @ vel
        vsp = float(np.linalg.norm(vc))
        if vsp > 0.4:
            drag_keep = np.float32(math.exp(-LIMB_AIR_DRAG_K * vsp * dt))
            vel *= drag_keep

        # 2. 3-cluster shape matching (relative to pos[0] for full float32 precision past 1 km)
        x_ref = pos[0].copy()
        pos_rel = pos - x_ref[None, :]
        centers = (la.Wm_norm_T @ pos_rel) + x_ref[None, :]  # (3, 3)
        self.cluster_centers = centers[:2].copy()
        A_all = (pos_rel.T @ la.WQ_flat).reshape(3, 3, 3).transpose(1, 0, 2)
        F_all = A_all @ la.A_qq_inv
        U, S, Vt, R = _svd_rot(F_all)

        S_cl = np.clip(S, np.float32(0.55), np.float32(1.65))
        J = np.clip(S_cl[:, 0] * S_cl[:, 1] * S_cl[:, 2], np.float32(0.45), np.float32(2.0))

        # Viscoplastic squash retention (Dough/Gummy stay slightly dented where they hit!)
        p_rate = mp["limb_plastic"]
        if p_rate > 0.0 and float(S[:2, 2].min()) < 0.88:
            excess = np.maximum(np.float32(0.0), np.float32(0.88) - S[:2, 2])
            V_p = Vt[:2].transpose(0, 2, 1)
            S_pl = np.clip(S[:2], np.float32(0.68), np.float32(1.04))
            S_sym = (V_p * S_pl[:, None, :]) @ Vt[:2]
            fw = np.minimum(np.float32(0.25), excess * np.float32(p_rate * dt * 24.0))
            self.plastic_F[:2] += (S_sym - self.plastic_F[:2]) * fw[:, None, None]
            self.plastic_F[2] = np.float32(0.5) * (self.plastic_F[0] + self.plastic_F[1])

        vol_drive = np.float32(mp["limb_lame_nu"]) * (np.float32(1.0) - J)
        S_tgt = np.clip(np.float32(1.0) + vol_drive[:, None] / S_cl, np.float32(0.74), np.float32(1.34))
        M = (U * S_tgt[:, None, :]) @ Vt
        if p_rate > 0.0:
            M = M @ self.plastic_F

        # Internal knee/elbow bone link between proximal (0) and distal (1) sub-clusters
        v_cur = centers[1] - centers[0]
        l_cur = max(1e-4, float(np.linalg.norm(v_cur)))
        d_len = v_cur * np.float32(la.bone_l_rest / l_cur - 1.0)
        R_mid = np.float32(0.5) * (R[0] + R[1])
        d_ang = (R_mid @ la.bone_d_rest) - v_cur
        corr = d_len * np.float32(mp["limb_joint_len"]) + d_ang * np.float32(mp["limb_joint_ang"])
        c_goal0 = centers[0] - corr * np.float32(la.bone_wp)
        c_goal1 = centers[1] + corr * np.float32(la.bone_wc)

        # Blend sub-clusters (72%) + global cluster (28%) in relative coordinates
        c_rel = np.empty((2, 3), dtype=np.float32)
        c_rel[0] = c_goal0 - x_ref
        c_rel[1] = c_goal1 - x_ref
        cg_rel = centers[2] - x_ref
        goal_part = la.W_part @ c_rel + la.Wq_part_flat @ M[:2].transpose(0, 2, 1).reshape(6, 3)
        goal_glob = cg_rel[None, :] + la.q_global @ M[2].T
        err = (np.float32(0.72) * goal_part + np.float32(0.28) * goal_glob) - pos_rel

        omega0 = mp["limb_omega0"]
        k_base = omega0 * omega0
        safe_inv = 1.0 / (1.0 + max(0.0, k_base * dt * dt - 0.14))
        vel += err * np.float32(k_base * dt * safe_inv)

        # Passive non-rigid damping preserving rigid linear velocity & spin
        v_g = la.Wm_norm_T[2] @ vel
        rc = centers[:2] - centers[2][None, :]
        vc_rel = (centers[:2] - prev_centers) * np.float32(1.0 / dt) - v_g[None, :]
        cm = la.cluster_mass
        lx = float(np.dot(cm, rc[:, 1] * vc_rel[:, 2] - rc[:, 2] * vc_rel[:, 1]))
        ly = float(np.dot(cm, rc[:, 2] * vc_rel[:, 0] - rc[:, 0] * vc_rel[:, 2]))
        lz = float(np.dot(cm, rc[:, 0] * vc_rel[:, 1] - rc[:, 1] * vc_rel[:, 0]))
        I_eff = (
            float(np.dot(cm, np.einsum("ij,ij->i", rc, rc)))
            + float(np.dot(cm, la.cluster_rest_radii * la.cluster_rest_radii)) * 0.65
            + 5e-4
        )
        ox, oy, oz = lx / I_eff, ly / I_eff, lz / I_eff
        om2 = ox * ox + oy * oy + oz * oz
        if om2 > 22.0 * 22.0:
            sc = 22.0 / math.sqrt(om2)
            ox *= sc
            oy *= sc
            oz *= sc
        gamma = 2.302585 / max(0.08, mp["limb_ring_time"])
        keep_def = np.float32(math.exp(-mp["limb_damp_mul"] * gamma * dt))
        add_rig = np.float32(1.0 - float(keep_def))
        vel *= keep_def
        vel += v_g[None, :] * add_rig
        if om2 > 0.08:
            ar = float(add_rig)
            rx = pos_rel[:, 0] - cg_rel[0]
            ry = pos_rel[:, 1] - cg_rel[1]
            rz = pos_rel[:, 2] - cg_rel[2]
            vel[:, 0] += np.float32(ar) * (np.float32(oy) * rz - np.float32(oz) * ry)
            vel[:, 1] += np.float32(ar) * (np.float32(oz) * rx - np.float32(ox) * rz)
            vel[:, 2] += np.float32(ar) * (np.float32(ox) * ry - np.float32(oy) * rx)

        # Safety speed clamp
        sp2 = np.einsum("ij,ij->i", vel, vel)
        hi = sp2 > np.float32(LIMB_SPEED_CAP_MPS * LIMB_SPEED_CAP_MPS)
        if np.any(hi):
            vel[hi] *= (np.float32(LIMB_SPEED_CAP_MPS) / np.sqrt(sp2[hi]))[:, None]

        # 3. Integrate
        pos += vel * np.float32(dt)

        # 4. World contacts: room floor, left wall, lane Z walls (the pieces and bouncers: _step_once)
        support = False

        # Floor (y >= room_min[1])
        y0 = float(room_min[1])
        below = pos[:, 1] < y0
        if np.any(below):
            support = True
            bi = np.flatnonzero(below)
            pos[bi, 1] = np.float32(y0)
            vn = vel[bi, 1]
            closing = vn < 0.0
            if np.any(closing):
                ci = bi[closing]
                rv = -vn[closing]
                vel[ci, 1] = np.where(rv > 0.35, rv * np.float32(restit), np.float32(0.0))
            vel[bi, 0] *= tan_keep
            vel[bi, 2] *= tan_keep

        # Left wall (x >= room_min[0])
        x0 = float(room_min[0])
        left = pos[:, 0] < x0
        if np.any(left):
            li = np.flatnonzero(left)
            pos[li, 0] = np.float32(x0)
            vel[li, 0] = np.maximum(np.float32(0.0), -vel[li, 0] * np.float32(restit))
            vel[li, 1] *= tan_keep
            vel[li, 2] *= tan_keep

        # Lane side walls (z in [room_min[2], room_max[2]])
        z0 = float(room_min[2])
        z1 = float(room_max[2])
        zl = pos[:, 2] < z0
        if np.any(zl):
            zi = np.flatnonzero(zl)
            pos[zi, 2] = np.float32(z0)
            vel[zi, 2] = np.maximum(np.float32(0.0), -vel[zi, 2] * np.float32(restit))
            vel[zi, 0] *= tan_keep
            vel[zi, 1] *= tan_keep
        zr = pos[:, 2] > z1
        if np.any(zr):
            zi = np.flatnonzero(zr)
            pos[zi, 2] = np.float32(z1)
            vel[zi, 2] = np.minimum(np.float32(0.0), -vel[zi, 2] * np.float32(restit))
            vel[zi, 0] *= tan_keep
            vel[zi, 1] *= tan_keep
        return support

    def _advance_core(
        self,
        core: Any,
        mp: dict[str, float],
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        restit: float,
        tan_keep: np.float32,
    ) -> tuple[bool, list[float]]:
        """_advance_numpy in the compiled core (server/soft_core.py limb_pre, shape_sums,
        cluster_rot, limb_post): the same float32 operations. Also returns the x and y bounds of the
        positions after the walls (min x, max x, min y, max y)."""
        la = self.asset
        pos = self.pos
        vel = self.vel
        prev_centers = self.cluster_centers
        vsp = core.limb_pre(vel, grav * np.float32(dt), la.Wm_norm_T)
        drag_on = vsp > 0.4
        drag_keep = np.float32(math.exp(-LIMB_AIR_DRAG_K * vsp * dt)) if drag_on else np.float32(1.0)
        centers, a_flat = core.shape_sums(pos, 0, True, la.Wm_norm_T, la.WQ_flat)
        self.cluster_centers = centers[:2].copy()
        F_all = a_flat.reshape(3, 3, 3).transpose(1, 0, 2) @ la.A_qq_inv
        U, S, Vt = np.linalg.svd(F_all)
        R, _s_min = core.cluster_rot(U, S, Vt, 2)
        p_rate = mp["limb_plastic"]
        omega0 = mp["limb_omega0"]
        k_base = omega0 * omega0
        safe_inv = 1.0 / (1.0 + max(0.0, k_base * dt * dt - 0.14))
        gamma = 2.302585 / max(0.08, mp["limb_ring_time"])
        keep_def = np.float32(math.exp(-mp["limb_damp_mul"] * gamma * dt))
        add_rig = np.float32(1.0 - float(keep_def))
        p = np.array(
            [
                drag_keep, 1.0 if drag_on else 0.0, np.float32(p_rate * dt * 24.0), 1.0 if p_rate > 0.0 else 0.0,
                np.float32(mp["limb_lame_nu"]), np.float32(mp["limb_joint_len"]), np.float32(mp["limb_joint_ang"]),
                np.float32(la.bone_wp), np.float32(la.bone_wc), np.float32(k_base * dt * safe_inv),
                np.float32(1.0 / dt), keep_def, add_rig, np.float32(LIMB_SPEED_CAP_MPS),
                np.float32(LIMB_SPEED_CAP_MPS * LIMB_SPEED_CAP_MPS), np.float32(dt), tan_keep, np.float32(restit),
                room_min[1], room_min[0], room_min[2], room_max[2],
            ],
            dtype=np.float32,
        )
        support, bounds = core.limb_post(pos, vel, U, S, Vt, R, centers, prev_centers, self.plastic_F, la, p)
        return support, bounds

    def _step_once(
        self,
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        pieces_space: Any,
        objects: dict[int, Any] | None,
    ) -> None:
        la = self.asset
        mp = MATERIAL_TEAR_PARAMS.get(self.preset, MATERIAL_TEAR_PARAMS[1])
        pos = self.pos
        vel = self.vel
        restit = float(mp["limb_restit"])
        fric = float(mp["limb_fric"])
        tan_keep = np.float32(max(0.15, math.exp(-fric * 18.0 * dt)))
        y0 = float(room_min[1])
        core = soft_core.CORE
        bounds: list[float] | None = None
        if core is not None:
            support, bounds = self._advance_core(core, mp, dt, grav, room_min, room_max, restit, tan_keep)
        else:
            support = self._advance_numpy(mp, dt, grav, room_min, room_max, restit, tan_keep)

        # RangeRig pieces (enabled capsules: planks, barriers, targets, ledges, ceilings, pads, foam)
        if pieces_space is not None:
            if bounds is not None:
                p_lo_x, p_hi_x, p_lo_y, p_hi_y = bounds[0] - 0.05, bounds[1] + 0.05, bounds[2] - 0.05, bounds[3] + 0.05
            else:
                p_lo_x = float(pos[:, 0].min()) - 0.05
                p_hi_x = float(pos[:, 0].max()) + 0.05
                p_lo_y = float(pos[:, 1].min()) - 0.05
                p_hi_y = float(pos[:, 1].max()) + 0.05
            for pc in pieces_space.pieces.values():
                if not pc.on or pc.kind == "fan":
                    continue
                if p_hi_x < pc.x0 or p_lo_x > pc.x1 or p_hi_y < pc.y0 or p_lo_y > pc.y1:
                    continue
                dx = pos[:, 0] - np.float32(pc.x)
                dy = pos[:, 1] - np.float32(pc.y)
                a = dx * np.float32(pc.ux) + dy * np.float32(pc.uy)
                b = dx * np.float32(pc.nx) + dy * np.float32(pc.ny)
                ca = np.clip(a, np.float32(-pc.hl), np.float32(pc.hl))
                pa = a - ca
                d2 = pa * pa + b * b
                r_pc = float(pc.r)
                hit = d2 < np.float32(r_pc * r_pc)
                if not np.any(hit):
                    continue
                hi_idx = np.flatnonzero(hit)
                self.piece_hits += 1
                dist = np.sqrt(np.maximum(np.float32(1e-10), d2[hi_idx]))
                on_c = dist < np.float32(1e-4)
                na = np.where(on_c, np.float32(0.0), pa[hi_idx] / dist)
                nb = np.where(on_c, np.float32(1.0), b[hi_idx] / dist)
                wnx = na * np.float32(pc.ux) + nb * np.float32(pc.nx)
                wny = na * np.float32(pc.uy) + nb * np.float32(pc.ny)
                pen = np.float32(r_pc) - dist
                pos[hi_idx, 0] += wnx * pen
                pos[hi_idx, 1] += wny * pen
                if float(wny.max()) > 0.45:
                    support = True
                vn = vel[hi_idx, 0] * wnx + vel[hi_idx, 1] * wny
                closing = vn < 0.0
                if np.any(closing):
                    ci = hi_idx[closing]
                    vn_c = vn[closing]
                    wnx_c = wnx[closing]
                    wny_c = wny[closing]
                    e_pc = 0.05 if pc.kind == "foam" else (0.70 if pc.kind == "pad" else restit)
                    dv_n = -vn_c * np.float32(1.0 + e_pc)
                    vel[ci, 0] += wnx_c * dv_n
                    vel[ci, 1] += wny_c * dv_n
                # Tangential friction along piece surface
                vt_x = vel[hi_idx, 0] - vn * wnx
                vt_y = vel[hi_idx, 1] - vn * wny
                vel[hi_idx, 0] -= vt_x * np.float32(1.0 - float(tan_keep))
                vel[hi_idx, 1] -= vt_y * np.float32(1.0 - float(tan_keep))
                vel[hi_idx, 2] *= tan_keep

        # Range bouncers
        if objects:
            for o in objects.values():
                if o.kind != "bouncer":
                    continue
                op = o.params
                hx = float(op["half_x"]) if op and "half_x" in op else 0.7
                hz = float(op["half_z"]) if op and "half_z" in op else 0.8
                top = y0 + (float(op["top"]) if op and "top" in op else 0.14)
                in_b = (
                    (pos[:, 0] > o.x - hx)
                    & (pos[:, 0] < o.x + hx)
                    & (pos[:, 2] > o.z - hz)
                    & (pos[:, 2] < o.z + hz)
                    & (pos[:, 1] < top)
                )
                if np.any(in_b):
                    bi = np.flatnonzero(in_b)
                    support = True
                    pos[bi, 1] = np.float32(top)
                    vn = vel[bi, 1]
                    cl = vn < 0.0
                    if np.any(cl):
                        vel[bi[cl], 1] = np.maximum(np.float32(0.0), -vn[cl] * np.float32(0.85))
                    vel[bi, 0] *= np.float32(0.96)
                    vel[bi, 2] *= np.float32(0.96)

        # Gentle rest settling when nearly stopped on a support
        v_end = la.Wm_norm_T[2] @ vel
        sp_end = float(np.linalg.norm(v_end))
        if support and not self._prev_touch and sp_end > 0.8:
            self.bounces += 1
        self._prev_touch = support
        self.touching_support = support
        self.speed = sp_end
        self.age += dt
        if support and sp_end < 0.25:
            self.rest_s += dt
            if sp_end < 0.10:
                vel *= np.float32(math.exp(-12.0 * dt))
        else:
            self.rest_s = 0.0


# ---------------------------------------------------------------------------
# Pre-snap tearing state & attached hurt-part state
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class TearingLimb:
    """A limb undergoing material-dependent pre-snap stretch before severing."""

    part: int
    preset: int
    pull_dir: np.ndarray  # (3,) float32 unit direction pulling limb away from trunk
    base_len: float
    start_stretch: float = 1.0
    elapsed: float = 0.0
    peak_stretch: float = 1.0
    kick_done: bool = False


@dataclass(slots=True)
class HurtPartState:
    """An attached part that suffered structural failure (KO core or broken limb)."""

    part: int
    is_ko: bool
    hit_dir: np.ndarray  # (3,) float32 unit direction
    bend_sign: float  # +1.0 or -1.0 wrong-way bend direction
    severity: float
    crumple_F: dict[int, np.ndarray] = field(default_factory=dict)  # cluster_id -> (3, 3) float32
    kink_R: np.ndarray | None = None  # (3, 3) float32 wrong-way hinge rotation in parent frame
    extra_crumple: float = 0.0  # bounded cumulative impact crush in [0, 0.16]
    age: float = 0.0


def _rot_axis_angle(axis: np.ndarray, angle_rad: float) -> np.ndarray:
    """Rodrigues 3x3 rotation matrix (float32)."""
    u = np.asarray(axis, dtype=np.float64)
    u = u / max(1e-9, float(np.linalg.norm(u)))
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    t = 1.0 - c
    ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
    return np.array(
        [
            [t * ux * ux + c, t * ux * uy - s * uz, t * ux * uz + s * uy],
            [t * ux * uy + s * uz, t * uy * uy + c, t * uy * uz - s * ux],
            [t * ux * uz - s * uy, t * uy * uz + s * ux, t * uz * uz + c],
        ],
        dtype=np.float32,
    )


def _make_crumple_matrix(hit_dir: np.ndarray, squash: float, shear: float) -> np.ndarray:
    """Build a volume-ish compressive + sheared permanent deformation gradient F_crumple."""
    n = np.asarray(hit_dir, dtype=np.float64)
    nl = float(np.linalg.norm(n))
    if nl < 1e-5:
        n = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    else:
        n = n / nl
    # Build orthonormal tangent t1 in x-y plane
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.85 else np.array([0.0, 1.0, 0.0])
    t1 = np.cross(n, ref)
    t1 /= max(1e-6, float(np.linalg.norm(t1)))
    t2 = np.cross(n, t1)
    bulge = 1.0 / math.sqrt(max(0.50, squash))
    bulge = min(1.26, bulge)
    B = np.stack([n, t1, t2], axis=1)
    D = np.diag([squash, bulge, bulge])
    F = B @ D @ B.T + shear * np.outer(t1, n)
    return F.astype(np.float32)


# ---------------------------------------------------------------------------
# Per-body hurt controller (attached as body.hurt; None on unhurt bodies)
# ---------------------------------------------------------------------------


class BodyHurtState:
    """Manages all active soft-body injury physics for one soft body."""

    def __init__(self, body: Any, asset: Any, preset_params: dict[int, dict[str, float]]) -> None:
        self.body_id = int(body.body_id)
        self.cache = get_hurt_asset(asset)
        self.asset = asset
        self.preset_params = preset_params
        self.preset = int(body.preset)

        self.ko: bool = False
        self.hurt_parts: dict[int, HurtPartState] = {}
        self.tearing: dict[int, TearingLimb] = {}
        self.detached: dict[int, DetachedLimb] = {}
        self.detached_parts: set[int] = set()
        self.torn_history: dict[int, dict[str, float]] = {}

        # Cached main-body operators rebuilt whenever hurt/tearing/detached set changes
        self.alive_mask = np.ones(self.cache.n_tet, dtype=bool)
        self.alive_mass = float(asset.total_mass)
        self.w_com_alive = np.ascontiguousarray(asset.Wm_norm_T[asset.n_part_clusters], dtype=np.float32)
        self.Wm_norm_T_alive = asset.Wm_norm_T.copy()
        self.WQ_flat_alive = asset.WQ_flat.copy()
        self.A_qq_inv_alive = asset.A_qq_inv.copy()
        self.W_fused_alive = asset.W_fused_presets[self.preset].copy()
        self.vert_stiff_mul = np.ones(self.cache.n_tet, dtype=np.float32)
        self.bone_len_mul = np.ones(len(asset.bone_p), dtype=np.float32)
        self.bone_ang_mul = np.ones(len(asset.bone_p), dtype=np.float32)
        self.tri_alive_mask = np.ones(len(asset.surf_tris), dtype=bool)
        self.has_broken_leg = False
        self.dirty = True
        # The compiled core (server/soft_core.py): the crumple entries of the hurt parts (made
        # again after each rebuild_ops) and the fixed data of each limb for the tear pull.
        self._crumple_pack: tuple[Any, ...] | None = None
        self._tear_pack: dict[int, tuple[Any, ...]] = {}

    def is_part_disabled(self, part: int) -> bool:
        return part in self.detached_parts or part in self.tearing or part in self.hurt_parts

    def disabled_clusters(self) -> set[int]:
        out: set[int] = set()
        for p in self.detached_parts | set(self.tearing) | set(self.hurt_parts):
            out.update(PART_CLUSTERS.get(p, ()))
        return out

    def start_tear(self, body: Any, part: int, pull_dir: np.ndarray | None = None) -> None:
        """Begin material-dependent pre-snap stretch for limb ``part`` (3..6)."""
        if part not in LIMB_PARTS or part in self.detached_parts or part in self.tearing:
            return
        self.preset = int(body.preset)
        # If previously marked hurt-attached, upgrade cleanly to tearing
        self.hurt_parts.pop(part, None)
        la = self.cache.limbs[part]
        pa_c = LIMB_PARENT_CLUSTER[part]
        ch_c = PART_CLUSTERS[part][-1]
        if pull_dir is not None and float(np.linalg.norm(pull_dir)) > 1e-4:
            u = np.asarray(pull_dir, dtype=np.float32)
            u = u / np.float32(np.linalg.norm(u))
        else:
            dv = body.cluster_centers[ch_c] - body.cluster_centers[pa_c]
            dl = float(np.linalg.norm(dv))
            u = (dv / np.float32(dl)) if dl > 1e-4 else (body.core_rot @ self.cache.limb_rest_dir[part])
            ul = float(np.linalg.norm(u))
            u = (u / np.float32(max(1e-5, ul))).astype(np.float32)
        sep0 = body.cluster_centers[ch_c] - body.cluster_centers[pa_c]
        s0 = max(1.0, float(np.linalg.norm(sep0)) / max(1e-4, self.cache.limb_rest_len[part]))
        self.tearing[part] = TearingLimb(
            part=part,
            preset=self.preset,
            pull_dir=u.astype(np.float32),
            base_len=self.cache.limb_rest_len[part],
            start_stretch=s0,
            peak_stretch=s0,
        )
        self.dirty = True
        self.rebuild_ops(body)

    def mark_hurt(
        self,
        body: Any,
        part: int,
        hit_dir: np.ndarray | None = None,
        severity: float = 1.0,
        is_ko: bool = False,
    ) -> None:
        """Mark an attached part structurally failed (crumple, stiffness loss, wrong-way bend)."""
        if part in self.detached_parts or part in self.tearing:
            return
        self.preset = int(body.preset)
        if is_ko or part < 3:
            self.ko = True
        d = np.asarray(hit_dir, dtype=np.float32) if hit_dir is not None else np.array([0.0, 1.0, 0.0], dtype=np.float32)
        dl = float(np.linalg.norm(d))
        if dl < 1e-4:
            d = np.array([-0.5, 0.866, 0.0], dtype=np.float32)
        else:
            d = d / np.float32(dl)

        # Deterministic wrong-way bend direction (outward/backward relative to body)
        bend_sign = 1.0 if (part in (3, 5)) else -1.0
        if abs(float(d[0])) > 0.25:
            bend_sign = -1.0 if float(d[0]) > 0.0 else 1.0

        # Build initial persistent crumple deformation on the part's cluster(s)
        sev = max(1.0, min(2.0, float(severity)))
        squash = max(0.66, 0.76 - 0.06 * (sev - 1.0)) if part < 3 else max(0.68, 0.78 - 0.05 * (sev - 1.0))
        shear = (0.20 if part < 3 else 0.28) * bend_sign
        # Transform world hit_dir into local cluster rest frame so crumple rotates cleanly with the body
        c_dict: dict[int, np.ndarray] = {}
        R_inv = np.asarray(body.core_rot, dtype=np.float32).T
        d_local = R_inv @ d
        for cid in PART_CLUSTERS.get(part, ()):
            c_dict[cid] = _make_crumple_matrix(d_local, squash, shear)

        # For a core KO, lightly slump adjacent core clusters so the whole trunk crumples together
        if part < 3:
            for core_c in (0, 1, 2, 3):
                if core_c not in c_dict:
                    c_dict[core_c] = _make_crumple_matrix(d_local, 0.85, 0.12 * bend_sign)

        # For a broken attached limb, build a dramatic ~88 deg wrong-way hinge rotation!
        kink_R: np.ndarray | None = None
        if part in LIMB_PARTS and not (is_ko or part < 3):
            if part in (5, 6):
                # Rotate leg ~88 deg outward + backward (axis tilted between z and x in pelvis frame)
                kink_axis = np.array([-0.55, 0.10, bend_sign * 0.85], dtype=np.float32)
                kink_R = _rot_axis_angle(kink_axis, math.radians(88.0))
            else:
                # Broken arm folded ~85 deg awkwardly behind/under shoulder
                kink_axis = np.array([0.45, 0.25, -bend_sign * 0.85], dtype=np.float32)
                kink_R = _rot_axis_angle(kink_axis, math.radians(85.0))

        self.hurt_parts[part] = HurtPartState(
            part=part,
            is_ko=bool(is_ko or part < 3),
            hit_dir=d,
            bend_sign=bend_sign,
            severity=sev,
            crumple_F=c_dict,
            kink_R=kink_R,
        )
        self.dirty = True
        self.rebuild_ops(body)

    def rebuild_ops(self, body: Any) -> None:
        """Rebuild cached masked shape-matching operators, stiffness, and bone multipliers."""
        asset = self.asset
        cache = self.cache
        n_tet = cache.n_tet
        n_p = asset.n_part_clusters
        n_c = asset.n_clusters
        self.preset = int(body.preset)
        self._crumple_pack = None

        alive = np.ones(n_tet, dtype=bool)
        tri_alive = np.ones(len(asset.surf_tris), dtype=bool)
        for dp in self.detached_parts:
            alive[cache.part_tet_ids[dp]] = False
            tri_alive &= ~cache.part_tri_mask[dp]
        self.alive_mask = alive
        self.tri_alive_mask = tri_alive

        m_alive = asset.vert_mass * alive.astype(np.float32)
        alive_mass = max(1e-5, float(m_alive.sum()))
        self.alive_mass = alive_mass
        body.mass = alive_mass
        self.w_com_alive = np.ascontiguousarray(m_alive / np.float32(alive_mass), dtype=np.float32)

        # Rebuild cluster operators with zero weight on detached vertices (and split across tearing seams)
        if self.detached_parts or self.tearing:
            W_all = asset.W.copy()
            W_all[~alive, :] = np.float32(0.0)
            for tp in self.tearing:
                ids = cache.part_tet_ids[tp]
                own_cs = set(PART_CLUSTERS[tp])
                # Split partition of unity cleanly across the tearing seam
                for c in range(n_p):
                    if c not in own_cs:
                        W_all[ids, c] = np.float32(0.0)
                s_own = np.maximum(np.float32(1e-6), W_all[ids, :n_p].sum(axis=1, keepdims=True))
                W_all[ids, :n_p] /= s_own
                # Also remove tearing limb cluster bleed from trunk vertices
                non_ids = ~np.isin(np.arange(n_tet), ids)
                for c in own_cs:
                    W_all[non_ids, c] = np.float32(0.0)
            Wm = W_all * asset.vert_mass[:, None]
            M_c = Wm.sum(axis=0)
            Wm_norm_T = np.zeros((n_c, n_tet), dtype=np.float32)
            for c in range(n_c):
                if float(M_c[c]) > 1e-6:
                    Wm_norm_T[c] = Wm[:, c] / M_c[c]
            rest_centers = Wm_norm_T @ asset.tet_verts
            WQ_blocks = []
            A_qq_inv = np.zeros((n_c, 3, 3), dtype=np.float32)
            for c in range(n_c):
                if float(M_c[c]) <= 1e-6:
                    WQ_blocks.append(np.zeros((n_tet, 3), dtype=np.float32))
                    A_qq_inv[c] = np.eye(3, dtype=np.float32)
                else:
                    q_c = asset.tet_verts - rest_centers[c][None, :]
                    wq_c = Wm[:, c : c + 1] * q_c
                    WQ_blocks.append(wq_c)
                    A_qq = (wq_c.T @ q_c).astype(np.float64)
                    reg = max(1e-8, float(np.trace(A_qq)) * 1e-4)
                    A_qq_inv[c] = np.linalg.inv(A_qq + reg * np.eye(3, dtype=np.float64)).astype(np.float32)
            self.Wm_norm_T_alive = np.ascontiguousarray(Wm_norm_T, dtype=np.float32)
            self.WQ_flat_alive = np.ascontiguousarray(np.hstack(WQ_blocks), dtype=np.float32)
            self.A_qq_inv_alive = A_qq_inv
            q_glob = np.ascontiguousarray(asset.tet_verts - rest_centers[n_p][None, :], dtype=np.float32)
        else:
            self.Wm_norm_T_alive = asset.Wm_norm_T
            self.WQ_flat_alive = asset.WQ_flat
            self.A_qq_inv_alive = asset.A_qq_inv
            q_glob = asset.q_global

        # Per-vertex global_blend modulation: release hurt / tearing / KO parts so they crumple/stretch/flop!
        gb_base = float(self.preset_params[self.preset]["global_blend"])
        gb_v = (asset.global_blend_weight[:, 0] * np.float32(gb_base)).copy()
        stiff_v = np.ones(n_tet, dtype=np.float32)
        if self.ko:
            # Limp ragdoll: joints lose angular tone completely, hurt core softens & crumples,
            # while healthy limbs keep ligament stiffness so KO doesn't spontaneously shed limbs.
            gb_v *= np.float32(0.28)
            stiff_v *= np.float32(0.76)
        for p, hp in self.hurt_parts.items():
            ids = cache.part_tet_ids[p]
            if hp.is_ko:
                gb_v[ids] = np.minimum(gb_v[ids], np.float32(0.08))
                stiff_v[ids] = np.minimum(stiff_v[ids], np.float32(0.38))
            else:
                # Broken attached limb: release global alignment completely so it bends the wrong way!
                gb_v[ids] = np.float32(0.0)
                stiff_v[ids] = np.float32(0.42)
        for p in self.tearing:
            ids = cache.part_tet_ids[p]
            gb_v[ids] = np.float32(0.0)
            stiff_v[ids] = np.float32(0.66)
        for p in self.detached_parts:
            ids = cache.part_tet_ids[p]
            gb_v[ids] = np.float32(0.0)
            stiff_v[ids] = np.float32(0.0)

        gb_col = gb_v[:, None]
        one_m = np.float32(1.0) - gb_col
        W_part_use = asset.W_part
        Wq_part_use = asset.Wq_part_flat
        if self.tearing:
            # Split the cluster partition of unity across the tearing seam so the limb's own
            # clusters move independently along the material tether instead of fighting torso blur!
            W_part_use = asset.W_part.copy()
            Wq_part_use = asset.Wq_part_flat.copy()
            for tp in self.tearing:
                ids = cache.part_tet_ids[tp]
                own_cs = set(PART_CLUSTERS[tp])
                for c in range(n_p):
                    if c not in own_cs:
                        W_part_use[ids, c] = np.float32(0.0)
                        Wq_part_use[ids, 3 * c : 3 * c + 3] = np.float32(0.0)
                s_own = np.maximum(np.float32(1e-6), W_part_use[ids].sum(axis=1, keepdims=True))
                W_part_use[ids] /= s_own
                for c in own_cs:
                    Wq_part_use[ids, 3 * c : 3 * c + 3] /= s_own
        self.W_fused_alive = np.ascontiguousarray(
            np.hstack([one_m * W_part_use, one_m * Wq_part_use, gb_col, gb_col * q_glob]),
            dtype=np.float32,
        )
        self.vert_stiff_mul = stiff_v

        # Bone multipliers
        bl = np.ones(len(asset.bone_p), dtype=np.float32)
        ba = np.ones(len(asset.bone_p), dtype=np.float32)
        if self.ko:
            # Limp ragdoll: angular springs go totally slack while length tethers hold limbs attached
            ba[:] = np.float32(0.04)
            bl[:] = np.float32(1.0)
        for p, hp in self.hurt_parts.items():
            for bi in PART_ALL_BONES.get(p, ()):
                ba[bi] = np.float32(0.0) if not hp.is_ko else np.float32(0.03)
                bl[bi] = np.float32(0.86) if not hp.is_ko else np.float32(0.84)
        for p in self.tearing:
            # Release root bone during pre-snap stretch so the limb stretches along material tether!
            rbi = PART_ROOT_BONE[p]
            bl[rbi] = np.float32(0.0)
            ba[rbi] = np.float32(0.0)
        for p in self.detached_parts:
            for bi in PART_ALL_BONES.get(p, ()):
                bl[bi] = np.float32(0.0)
                ba[bi] = np.float32(0.0)

        self.bone_len_mul = bl
        self.bone_ang_mul = ba
        self.has_broken_leg = any(
            (lp in self.hurt_parts or lp in self.tearing or lp in self.detached_parts)
            for lp in (5, 6)
        )
        self.dirty = False

    def apply_pre_shape(self, body: Any, dt: float) -> None:
        """Advance material-dependent pre-snap stretch; sever limb into DetachedLimb at snap."""
        if not self.tearing:
            return
        if self.dirty or self.preset != int(body.preset):
            self.rebuild_ops(body)
        pos = body.pos
        vel = body.vel
        to_snap: list[int] = []
        core = soft_core.CORE

        for part, tl in list(self.tearing.items()):
            la = self.cache.limbs[part]
            mp = MATERIAL_TEAR_PARAMS.get(tl.preset, MATERIAL_TEAR_PARAMS[1])
            tl.elapsed += dt

            # Measure current separation & stretch ratio between parent cluster and distal limb end
            pa_c = LIMB_PARENT_CLUSTER[part]
            ch_c = PART_CLUSTERS[part][-1]
            if core is not None and tl.kick_done:
                # The compiled core: the lines below after the kick, the same operations in order.
                stretch_c = self._tear_core(core, body, la, tl, mp, pa_c, ch_c, dt)
                if stretch_c is not None:
                    if stretch_c > tl.peak_stretch:
                        tl.peak_stretch = stretch_c
                    target_c = max(mp["pre_stretch"], tl.start_stretch + mp["extra_stretch"])
                    if (tl.elapsed >= mp["min_pre_s"] and stretch_c >= target_c) or tl.elapsed >= mp["max_pre_s"]:
                        to_snap.append(part)
                    continue
            c_pa = self.Wm_norm_T_alive[pa_c] @ pos
            c_ch = self.Wm_norm_T_alive[ch_c] @ pos
            sep_vec = c_ch - c_pa
            sep_len = float(np.linalg.norm(sep_vec))
            stretch = sep_len / max(1e-4, tl.base_len)
            if stretch > tl.peak_stretch:
                tl.peak_stretch = stretch

            # Direction along which seam is stretching (always outward from parent cluster -> limb!)
            u_sep = (sep_vec / np.float32(sep_len)) if sep_len > 1e-4 else tl.pull_dir
            # Track the rotating body's outward seam direction so tumbling never pushes a tearing limb inward
            out_dir = u_sep * np.float32(0.85) + tl.pull_dir * np.float32(0.15)
            on = float(np.linalg.norm(out_dir))
            if on > 1e-4:
                tl.pull_dir = (out_dir / np.float32(on)).astype(np.float32)

            # One-time Newton's 3rd-law separating impulse kick at onset of tear so limb visibly pulls out
            if not tl.kick_done:
                tl.kick_done = True
                kick = float(mp["sep_kick"])
                m_l = la.total_mass
                m_rest = max(0.5, self.alive_mass - m_l)
                dv_l = tl.pull_dir * np.float32(kick * (m_rest / (m_rest + m_l)))
                dv_r = -tl.pull_dir * np.float32(kick * (m_l / (m_rest + m_l)))
                vel[la.tet_ids] += dv_l[None, :]
                other_mask = self.alive_mask.copy()
                other_mask[la.tet_ids] = False
                vel[other_mask] += dv_r[None, :]

            # Material viscoelastic tether + active tearing separation pull (Newton's 3rd law!)
            trunk_seam = pos[la.trunk_seam_global].mean(axis=0)
            trunk_v = vel[la.trunk_seam_global].mean(axis=0)
            limb_seam = pos[la.tet_ids[la.seam_local]].mean(axis=0)
            limb_v = vel[la.tet_ids[la.seam_local]].mean(axis=0)

            gap = limb_seam - trunk_seam
            gap_len = float(np.linalg.norm(gap))
            v_rel = limb_v - trunk_v
            target_stretch = max(mp["pre_stretch"], tl.start_stretch + mp["extra_stretch"])
            # Softening tether as stretch approaches target_stretch (yields & necks before snapping!)
            prog = max(0.0, min(1.0, (stretch - 1.0) / max(0.15, target_stretch - 1.0)))
            soften = max(0.10, 1.0 - 0.85 * prog * prog)
            k_t = mp["neck_k"] * soften
            c_t = mp["neck_damp"]
            # Scale tear drive to overcome preset's internal viscoelastic damping rate cleanly
            pcfg = self.preset_params.get(tl.preset, self.preset_params[1])
            damp_rate = float(pcfg["damp_mul"]) * 2.302585 / max(0.08, float(pcfg["ring_time"]))
            pull_drive = float(mp["tear_pull"]) + 9.0 * min(18.0, damp_rate)
            f_pull = -(gap * np.float32(k_t) + v_rel * np.float32(c_t)) + tl.pull_dir * np.float32(pull_drive)
            # Clamp acceleration for unconditional stability
            f_mag = float(np.linalg.norm(f_pull))
            if f_mag > 260.0:
                f_pull *= np.float32(260.0 / f_mag)
            dv_tether = f_pull * np.float32(dt)
            w_n = la.neck_w
            w_drive = np.float32(0.55) + np.float32(0.45) * w_n
            vel[la.tet_ids] += dv_tether[None, :] * w_drive[:, None]
            # Equal & opposite reaction distributed onto trunk seam vertices
            m_eff_l = float(np.dot(la.vert_mass, w_drive))
            m_ts = float(self.asset.vert_mass[la.trunk_seam_global].sum())
            if m_ts > 1e-6:
                vel[la.trunk_seam_global] -= dv_tether[None, :] * np.float32(m_eff_l / m_ts)

            # Physical radial necking (thinning) around the stretching seam axis!
            if gap_len > 0.015 and prog > 0.05:
                u_g = (gap / np.float32(gap_len)).astype(np.float32)
                pts_l = pos[la.tet_ids] - limb_seam[None, :]
                along = (pts_l @ u_g)[:, None] * u_g[None, :]
                rad_v = pts_l - along
                thin_rate = mp["neck_thin"] * prog * min(1.0, dt * 28.0)
                pos[la.tet_ids] -= rad_v * (w_n * np.float32(thin_rate))[:, None]

            # Snap criterion: strictly material-ordered elongation target (Dough < Jelly < Gummy < Rubber)
            if (tl.elapsed >= mp["min_pre_s"] and stretch >= target_stretch) or tl.elapsed >= mp["max_pre_s"]:
                to_snap.append(part)

        for part in to_snap:
            self._snap_limb(body, part)

    def _tear_core(
        self, core: Any, body: Any, la: LimbAsset, tl: TearingLimb, mp: dict[str, float], pa_c: int, ch_c: int, dt: float
    ) -> float | None:
        """apply_pre_shape for one limb after the kick, in the compiled core (soft_core ``tear``).
        Returns the stretch, or None when the core cannot do it (then the NumPy lines run)."""
        tp = self._tear_pack.get(la.part)
        if tp is None:
            ts = np.ascontiguousarray(la.trunk_seam_global, dtype=np.uint32)
            ls = np.ascontiguousarray(la.tet_ids[la.seam_local], dtype=np.uint32)
            ids = np.ascontiguousarray(la.tet_ids, dtype=np.uint32)
            w_n = la.neck_w
            # The same lines as in apply_pre_shape, so the same values.
            w_drive = np.float32(0.55) + np.float32(0.45) * w_n
            m_eff_l = float(np.dot(la.vert_mass, w_drive))
            m_ts = float(self.asset.vert_mass[la.trunk_seam_global].sum())
            usable = (
                np.unique(ts).size == ts.size and np.unique(ids).size == ids.size
                and w_n.dtype == np.float32 and w_n.flags.c_contiguous and w_drive.flags.c_contiguous
            )
            tp = (usable, ts, ls, ids, w_n, w_drive, (m_eff_l / m_ts) if m_ts > 1e-6 else 0.0, m_ts > 1e-6)
            self._tear_pack[la.part] = tp
        usable, ts, ls, ids, w_n, w_drive, ratio, has_ts = tp
        if not usable or tl.pull_dir.dtype != np.float32 or not tl.pull_dir.flags.c_contiguous:
            return None
        pcfg = self.preset_params.get(tl.preset, self.preset_params[1])
        damp_rate = float(pcfg["damp_mul"]) * 2.302585 / max(0.08, float(pcfg["ring_time"]))
        pull_drive = float(mp["tear_pull"]) + 9.0 * min(18.0, damp_rate)
        target_stretch = max(mp["pre_stretch"], tl.start_stretch + mp["extra_stretch"])
        return core.tear(
            body.pos, body.vel, self.Wm_norm_T_alive, pa_c, ch_c, ts, ls, ids, w_drive, w_n, tl.pull_dir,
            max(1e-4, tl.base_len), max(0.15, target_stretch - 1.0), mp["neck_k"], mp["neck_damp"], pull_drive, dt,
            ratio, has_ts, mp["neck_thin"], min(1.0, dt * 28.0),
        )

    def _snap_limb(self, body: Any, part: int) -> None:
        """Sever ``part`` into an independent DetachedLimb soft body with material snap recoil."""
        tl = self.tearing.pop(part, None)
        if tl is None:
            return
        la = self.cache.limbs[part]
        mp = MATERIAL_TEAR_PARAMS.get(tl.preset, MATERIAL_TEAR_PARAMS[1])

        limb_pos = body.pos[la.tet_ids].copy()
        limb_vel = body.vel[la.tet_ids].copy()

        # Elastic snap recoil along the tear axis (Newton's 3rd law between limb & remaining trunk!)
        trunk_seam = body.pos[la.trunk_seam_global].mean(axis=0)
        limb_com = (la.Wm_norm_T[2] @ (limb_pos - limb_pos[0][None, :])) + limb_pos[0]
        sep = limb_com - trunk_seam
        sl = float(np.linalg.norm(sep))
        u_sep = (sep / np.float32(sl)) if sl > 1e-4 else tl.pull_dir

        recoil = float(mp["snap_recoil"])
        m_l = la.total_mass
        m_rem = max(0.5, self.alive_mass - m_l)
        # Limb snaps slightly away with tumble angular kick from asymmetric seam release
        limb_vel += u_sep[None, :] * np.float32(recoil * (m_rem / (m_rem + m_l)))
        # Add realistic tumble spin about z from the tear pull (higher for Rubber/Jelly, low for Dough)
        spin_z = (5.0 + 1.4 * recoil) * (1.0 if part in (3, 5) else -1.0)
        r_rel = limb_pos - limb_com[None, :]
        limb_vel[:, 0] += np.float32(-spin_z) * r_rel[:, 1]
        limb_vel[:, 1] += np.float32(spin_z) * r_rel[:, 0]

        # Equal & opposite recoil kick on remaining alive body
        rem_mask = self.alive_mask.copy()
        rem_mask[la.tet_ids] = False
        body.vel[rem_mask] -= u_sep[None, :] * np.float32(recoil * (m_l / (m_rem + m_l)))

        x0 = limb_pos[0]
        c_init = (la.Wm_norm_T[:2] @ (limb_pos - x0[None, :])) + x0[None, :]
        dl = DetachedLimb(
            body_id=self.body_id,
            part=part,
            preset=tl.preset,
            asset=la,
            pos=limb_pos,
            vel=limb_vel,
            cluster_centers=c_init.astype(np.float32),
            plastic_F=la.eye_clusters.copy(),
        )
        self.detached[part] = dl
        self.detached_parts.add(part)
        self.torn_history[part] = {
            "preset": float(tl.preset),
            "peak_stretch": round(float(tl.peak_stretch), 4),
            "pre_snap_s": round(float(tl.elapsed), 4),
            "recoil_mps": round(recoil, 4),
        }
        self.dirty = True
        self.rebuild_ops(body)
        # Collapse detached vertices on main body immediately
        self.collapse_detached(body)

    def apply_deformation_and_bones(
        self,
        body: Any,
        dt: float,
        centers: np.ndarray,
        R: np.ndarray,
        S: np.ndarray,
        M: np.ndarray,
        v_cur: np.ndarray,
        l_cur: np.ndarray,
        corr: np.ndarray,
        params: dict[str, float],
    ) -> None:
        """Apply persistent crumple_F, relaxed hurt joints, and wrong-way limb buckling in-place."""
        self.crumple(body, dt, R, S, M)

        # 2. Scale bone length & angular corrections (zero on detached, floppy on hurt/KO!)
        # (the compiled core does these lines in soft_core bones: toy_backend calls crumple, the
        # core and buckle in this order)
        asset = self.asset
        v_len = asset.bone_l_rest / l_cur - np.float32(1.0)
        d_len = v_cur * v_len[:, None]
        R_mid = np.float32(0.5) * (R[asset.bone_p] + R[asset.bone_c])
        d_ang = np.einsum("bij,bj->bi", R_mid, asset.bone_d_rest) - v_cur

        corr[:] = (
            d_len * (np.float32(params["joint_len"]) * self.bone_len_mul)[:, None]
            + d_ang * (np.float32(params["joint_ang"]) * self.bone_ang_mul)[:, None]
        )
        self.buckle(R, v_cur, corr)

    def crumple(self, body: Any, dt: float, R: np.ndarray, S: np.ndarray, M: np.ndarray, core: Any = None) -> None:
        """Part 1 of apply_deformation_and_bones: the persistent crumple of the hurt parts in M
        (``core``: the compiled core does the lines below, soft_core ``crumple``)."""
        if self.dirty or self.preset != int(body.preset):
            self.rebuild_ops(body)

        if core is not None:
            pack = self._crumple_pack
            if pack is None:
                pack = self._crumple_pack = self._make_crumple_pack()
            parts, extra, entries = pack
            for i, hp in enumerate(parts):
                hp.age += dt
                extra[i] = hp.extra_crumple
            if len(entries[0]):
                core.crumple(M, R, S, entries, extra, dt)
                for i, hp in enumerate(parts):
                    hp.extra_crumple = float(extra[i])
            return

        # 1. Persistent bounded physical crumple on hurt parts (no recovery until Again, never collapses!)
        for p, hp in self.hurt_parts.items():
            hp.age += dt
            for cid, cf in hp.crumple_F.items():
                # Bounded extra crush on subsequent hard landing hits (capped at 0.16)
                if float(S[cid, 2]) < 0.78 and hp.extra_crumple < 0.16:
                    hp.extra_crumple = min(0.16, hp.extra_crumple + (0.78 - float(S[cid, 2])) * dt * 2.5)
                if hp.extra_crumple > 1e-4:
                    s_extra = np.diag([1.0 + 0.35 * hp.extra_crumple, 1.0 - hp.extra_crumple, 1.0 + 0.35 * hp.extra_crumple]).astype(np.float32)
                    cf_eff = cf @ s_extra
                else:
                    cf_eff = cf
                if hp.kink_R is not None and p in LIMB_PARTS:
                    # Rotate broken limb's cluster orientation toward the wrong-way kinked frame!
                    pa_c = LIMB_PARENT_CLUSTER[p]
                    M_kink = (R[pa_c] @ hp.kink_R) @ cf_eff
                    M[cid] = np.float32(0.32) * (M[cid] @ cf_eff) + np.float32(0.68) * M_kink
                else:
                    M[cid] = M[cid] @ cf_eff

    def _make_crumple_pack(self) -> tuple[list[HurtPartState], np.ndarray, tuple[np.ndarray, ...]]:
        """The entries of soft_core ``crumple``: one for each cluster of each hurt part, in the
        order of the loops in ``crumple``."""
        parts = list(self.hurt_parts.values())
        cid: list[int] = []
        slot: list[int] = []
        pa: list[int] = []
        cf: list[np.ndarray] = []
        kink: list[np.ndarray] = []
        for i, (p, hp) in enumerate(self.hurt_parts.items()):
            kinked = hp.kink_R is not None and p in LIMB_PARTS
            for c, f in hp.crumple_F.items():
                cid.append(int(c))
                slot.append(i)
                pa.append(LIMB_PARENT_CLUSTER[p] if kinked else 0xFFFFFFFF)
                cf.append(np.asarray(f, dtype=np.float32).reshape(3, 3))
                kink.append(np.asarray(hp.kink_R, dtype=np.float32).reshape(3, 3) if kinked else np.zeros((3, 3), np.float32))
        z = np.zeros((0, 3, 3), np.float32)
        entries = (
            np.asarray(cid, dtype=np.uint32), np.asarray(slot, dtype=np.uint32), np.asarray(pa, dtype=np.uint32),
            np.ascontiguousarray(np.stack(cf) if cf else z), np.ascontiguousarray(np.stack(kink) if kink else z),
        )
        return parts, np.zeros(max(1, len(parts)), dtype=np.float64), entries

    def buckle(self, R: np.ndarray, v_cur: np.ndarray, corr: np.ndarray) -> None:
        """Part 3 of apply_deformation_and_bones: the wrong-way bend of broken attached limbs."""
        asset = self.asset
        # 3. Wrong-way bend buckling for attached broken limbs (e.g. broken leg on a landing roll!)
        for p, hp in self.hurt_parts.items():
            if hp.is_ko or p not in LIMB_PARTS:
                continue
            rbi = PART_ROOT_BONE[p]
            pa = int(asset.bone_p[rbi])
            ch = int(asset.bone_c[rbi])
            if hp.kink_R is not None:
                d_wrong_local = hp.kink_R @ asset.bone_d_rest[rbi]
            else:
                d_wrong_local = np.array(
                    [hp.bend_sign * 0.90 * float(asset.bone_l_rest[rbi]), 0.30 * float(asset.bone_l_rest[rbi]), -0.45 * float(asset.bone_l_rest[rbi])],
                    dtype=np.float32,
                )
            d_wrong_world = R[pa] @ d_wrong_local
            # Strong floppy hinge drive pulls the broken limb into an unmistakable ~70-100 deg wrong-way bend!
            corr[rbi] += (d_wrong_world - v_cur[rbi]) * np.float32(0.62)
            # Also kink the elbow if it's a broken arm
            if p in (3, 4):
                ebi = PART_ALL_BONES[p][1]
                d_el_wrong = R[ch] @ np.array(
                    [hp.bend_sign * 0.4 * float(asset.bone_l_rest[ebi]), -0.82 * float(asset.bone_l_rest[ebi]), -0.48 * float(asset.bone_l_rest[ebi])],
                    dtype=np.float32,
                )
                corr[ebi] += (d_el_wrong - v_cur[ebi]) * np.float32(0.45)

    def apply_post_contacts(self, body: Any, dt: float, room_min: np.ndarray) -> None:
        """Apply broken-limb floor drag & collapse detached vertices cleanly onto the stump seam."""
        pos = body.pos
        vel = body.vel
        y0 = float(room_min[1])

        # Extra floor-drag friction on broken attached limbs so a broken leg catches & drags behind Boop!
        for p, hp in self.hurt_parts.items():
            if hp.is_ko or p not in LIMB_PARTS:
                continue
            ids = self.cache.part_tet_ids[p]
            low = pos[ids, 1] <= np.float32(y0 + 0.085)
            if np.any(low):
                li = ids[low]
                drag = np.float32(math.exp(-24.0 * dt))
                vel[li, 0] *= drag
                vel[li, 2] *= drag
                # Keep broken limb from popping up cleanly off the deck
                vel[li, 1] = np.minimum(vel[li, 1], np.float32(0.6))

        # Collapse detached vertices onto their trunk-side seam centroid (zero ghost shadow/pull/contact)
        if self.detached_parts:
            self.collapse_detached(body)

    def collapse_detached(self, body: Any) -> None:
        """Pin detached limb vertices on Main Boop tightly to the trunk-side seam ring centroid."""
        pos = body.pos
        vel = body.vel
        core = soft_core.CORE
        for part in self.detached_parts:
            la = self.cache.limbs[part]
            if core is not None:
                core.collapse(pos, vel, la.trunk_seam_global, la.tet_ids)  # the lines below
                continue
            ts = la.trunk_seam_global
            seam_c = pos[ts].mean(axis=0)
            seam_v = vel[ts].mean(axis=0)
            pos[la.tet_ids] = seam_c[None, :]
            vel[la.tet_ids] = seam_v[None, :]

    def step_detached(
        self,
        dt: float,
        grav: np.ndarray,
        room_min: np.ndarray,
        room_max: np.ndarray,
        pieces_space: Any,
        objects: dict[int, Any] | None,
        hold_ok: bool = False,
    ) -> None:
        """Advance all independent DetachedLimb soft bodies by ``dt`` (``hold_ok``: see
        ``DetachedLimb.step_substep``)."""
        for dl in self.detached.values():
            dl.step_substep(dt, grav, room_min, room_max, pieces_space, objects, hold_ok)


# ---------------------------------------------------------------------------
# Single-limb post-launch impact failure helper
# ---------------------------------------------------------------------------


def eval_flight_limb_impact(
    part: int,
    local_dv: np.ndarray,
    gear_factor: float,
    preset: int = 1,
) -> tuple[bool, bool, float]:
    """Check whether limb ``part`` (3..6) fails from local post-launch flight impact.

    Args:
        part: limb part index in {3, 4, 5, 6}.
        local_dv: (7,) float64 array of windowed specific impulse speeds |J_p| / m_p (m/s).
        gear_factor: gear multiplier >= 1.0 for ``part``.
        preset: material preset index (0=Jelly, 1=Gummy, 2=Rubber, 3=Dough).

    Returns:
        (failed, is_tear, share) where ``is_tear`` True means detach and False means broken-attached.
    """
    if part not in LIMB_PARTS:
        return False, False, 0.0
    dv_p = float(local_dv[part])
    if dv_p <= 1.0:
        return False, False, 0.0
    g_dv = dv_p / math.sqrt(max(1.0, float(gear_factor)))
    core_mean = float(np.mean(local_dv[:3]))
    mate_dv = float(local_dv[LIMB_MATE[part]])
    asym = dv_p - max(core_mean, mate_dv)
    mul = float(MATERIAL_IMPACT_MUL.get(int(preset), 1.0))

    if part in (3, 4):
        # Single-arm barrier/beam/edge shear tear in flight
        t_gdv = ARM_FLIGHT_TEAR_GDV * mul
        t_asym = ARM_FLIGHT_TEAR_ASYM * mul
        t_abs = ARM_FLIGHT_TEAR_ABS_GDV * mul
        if (g_dv >= t_gdv and asym >= t_asym) or g_dv >= t_abs:
            share = max(g_dv / t_gdv, g_dv / t_abs)
            return True, True, share
        return False, False, 0.0

    # Legs (5, 6): extreme shear tears; hard asymmetric landing crush-breaks (stays attached & drags!)
    lt_gdv = LEG_FLIGHT_TEAR_GDV * mul
    lt_asym = LEG_FLIGHT_TEAR_ASYM * mul
    if g_dv >= lt_gdv and asym >= lt_asym:
        return True, True, g_dv / lt_gdv
    lb_gdv = LEG_FLIGHT_BREAK_GDV * mul
    lb_pure = LEG_FLIGHT_PURE_GDV * mul
    lb_abs = LEG_FLIGHT_BREAK_ABS_GDV * mul
    if (
        (g_dv >= lb_gdv and asym >= LEG_FLIGHT_BREAK_ASYM)
        or (g_dv >= lb_pure and asym >= LEG_FLIGHT_PURE_ASYM)
        or g_dv >= lb_abs
    ):
        share = max(g_dv / lb_pure, g_dv / lb_abs)
        return True, False, share
    return False, False, 0.0


# ---------------------------------------------------------------------------
# Protocol v1 SNAPSHOT ExtensionSection encoder / decoder (EXT_DETACHED_LIMBS)
# ---------------------------------------------------------------------------


def pack_detached_limbs_ext(detached_limbs: list[DetachedLimb]) -> ExtensionSection | None:
    """Pack active DetachedLimbs into an additive SNAPSHOT ExtensionSection (None when empty)."""
    if not detached_limbs:
        return None
    parts_sorted = sorted(detached_limbs, key=lambda d: (d.body_id, d.part))
    total = _EXT_HDR.size
    packed_items: list[tuple[DetachedLimb, np.ndarray, np.ndarray, np.ndarray, float]] = []
    for dl in parts_sorted:
        spos = np.ascontiguousarray(dl.surf_positions(), dtype="<f4").reshape(-1, 3)
        end, axis, rad = dl.seam_frame()
        total += _LIMB_HDR.size + spos.nbytes
        packed_items.append((dl, spos, end, axis, rad))

    buf = bytearray(total)
    _EXT_HDR.pack_into(buf, 0, len(packed_items), 0)
    off = _EXT_HDR.size
    for dl, spos, end, axis, rad in packed_items:
        _LIMB_HDR.pack_into(
            buf,
            off,
            dl.body_id,
            dl.part,
            int(spos.shape[0]),
            float(end[0]),
            float(end[1]),
            float(end[2]),
            float(axis[0]),
            float(axis[1]),
            float(axis[2]),
            float(rad),
        )
        off += _LIMB_HDR.size
        buf[off : off + spos.nbytes] = memoryview(spos).cast("B")
        off += spos.nbytes
    return ExtensionSection(ext_id=EXT_DETACHED_LIMBS, payload=bytes(buf))


def unpack_detached_limbs_ext(payload: bytes) -> list[dict[str, Any]]:
    """Decode an EXT_DETACHED_LIMBS payload (used by server/protocol tests)."""
    if len(payload) < _EXT_HDR.size:
        return []
    n_limbs, _flags = _EXT_HDR.unpack_from(payload, 0)
    off = _EXT_HDR.size
    out: list[dict[str, Any]] = []
    for _ in range(n_limbs):
        if off + _LIMB_HDR.size > len(payload):
            break
        bid, part, n_surf, ex, ey, ez, ax, ay, az, rad = _LIMB_HDR.unpack_from(payload, off)
        off += _LIMB_HDR.size
        nbytes = n_surf * 12
        if off + nbytes > len(payload):
            break
        pos = np.frombuffer(payload, dtype="<f4", count=n_surf * 3, offset=off).reshape(n_surf, 3).copy()
        off += nbytes
        out.append(
            {
                "body": int(bid),
                "part": int(part),
                "n_surf": int(n_surf),
                "seam_end": (ex, ey, ez),
                "seam_axis": (ax, ay, az),
                "seam_radius": rad,
                "pos": pos,
            }
        )
    return out
