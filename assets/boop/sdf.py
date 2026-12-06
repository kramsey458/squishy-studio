"""Implicit signed-distance model of Boop.

Coordinate convention:
- Units: metres
- Up axis: +Y, soles resting on y = 0.0
- Facing direction: +Z
- Symmetry plane: x = 0.0 (character's left is +X, character's right is -X)
- Target height: ~0.40 m

Boop is an original chunky, friendly soft-body figure composed purely of
smoothly blended implicit primitives (ellipsoids, tapered capsules, and a
soft sole plane) designed for volumetric soft-body simulation:
- Big expressive rounded-cheek head
- Plump rounded torso and pelvis
- Thick, tearable neck and limbs (>= 4 mean edge lengths in diameter)
- Relaxed open A-pose with >= 25 mm clearance between all non-adjacent parts
- Flat-ish soles under both feet so Boop stands stably on y = 0
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np


PART_NAMES: tuple[str, ...] = (
    "head",    # 0
    "torso",   # 1
    "pelvis",  # 2
    "arm_l",   # 3 (+X)
    "arm_r",   # 4 (-X)
    "leg_l",   # 5 (+X)
    "leg_r",   # 6 (-X)
)

PART_INDEX: dict[str, int] = {name: i for i, name in enumerate(PART_NAMES)}

# Directly adjacent body-part pairs (may share a boundary).
ADJACENT_PART_PAIRS: frozenset[tuple[int, int]] = frozenset(
    tuple(sorted((PART_INDEX[a], PART_INDEX[b])))
    for a, b in (
        ("head", "torso"),
        ("torso", "pelvis"),
        ("torso", "arm_l"),
        ("torso", "arm_r"),
        ("pelvis", "leg_l"),
        ("pelvis", "leg_r"),
    )
)


def smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    """Polynomial smooth minimum (C1 smooth union) of two SDF arrays."""
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def smax(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    """Polynomial smooth maximum (C1 smooth intersection) of two SDF arrays."""
    return -smin(-a, -b, k)


def sd_ellipsoid(
    p: np.ndarray,
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
) -> np.ndarray:
    """Approximate Euclidean signed distance to an axis-aligned ellipsoid."""
    c = np.asarray(center, dtype=np.float64)
    r = np.asarray(radii, dtype=np.float64)
    q = p - c
    k0 = np.linalg.norm(q / r, axis=-1)
    k1 = np.linalg.norm(q / (r * r), axis=-1)
    safe_k1 = np.where(k1 > 1e-12, k1, 1.0)
    d = k0 * (k0 - 1.0) / safe_k1
    return np.where(k0 > 1e-12, d, -float(np.min(r)))


def sd_tapered_capsule(
    p: np.ndarray,
    a: tuple[float, float, float],
    b: tuple[float, float, float],
    ra: float,
    rb: float,
) -> np.ndarray:
    """Signed distance to a round cone / tapered capsule from a (radius ra) to b (radius rb)."""
    pa = p - np.asarray(a, dtype=np.float64)
    ba = np.asarray(b, dtype=np.float64) - np.asarray(a, dtype=np.float64)
    l2 = float(np.dot(ba, ba))
    if l2 < 1e-16:
        return np.linalg.norm(pa, axis=-1) - max(ra, rb)
    t = np.clip(np.einsum("...i,i->...", pa, ba) / l2, 0.0, 1.0)
    closest = pa - t[..., None] * ba
    dist = np.linalg.norm(closest, axis=-1)
    r = ra + (rb - ra) * t
    return dist - r


def sd_capsule(
    p: np.ndarray,
    a: tuple[float, float, float],
    b: tuple[float, float, float],
    radius: float,
) -> np.ndarray:
    """Exact signed distance to a constant-radius capsule."""
    return sd_tapered_capsule(p, a, b, radius, radius)


@dataclass(frozen=True)
class BoopParams:
    """Geometric parameters of Boop in metres."""

    # Head: big cute stylized head with fuller cheeks (top at y = 0.400)
    head_center: tuple[float, float, float] = (0.0, 0.328, 0.000)
    head_radii: tuple[float, float, float] = (0.086, 0.072, 0.078)
    cheek_offset_x: float = 0.039
    cheek_center_y: float = 0.308
    cheek_center_z: float = 0.021
    cheek_radii: tuple[float, float, float] = (0.048, 0.040, 0.046)
    cheek_blend: float = 0.025

    # Compact, thick, tearable neck (diameter >= 74 mm)
    neck_a: tuple[float, float, float] = (0.0, 0.228, -0.002)
    neck_b: tuple[float, float, float] = (0.0, 0.274, 0.000)
    neck_r_bottom: float = 0.039
    neck_r_top: float = 0.037

    # Plump rounded torso and pelvis
    torso_center: tuple[float, float, float] = (0.0, 0.192, -0.002)
    torso_radii: tuple[float, float, float] = (0.060, 0.056, 0.054)
    pelvis_center: tuple[float, float, float] = (0.0, 0.130, -0.002)
    pelvis_radii: tuple[float, float, float] = (0.063, 0.040, 0.054)
    belly_center: tuple[float, float, float] = (0.0, 0.150, 0.012)
    belly_radii: tuple[float, float, float] = (0.058, 0.046, 0.050)

    # Chunky arms in friendly open A-pose (~18 deg below horizontal, generous clearances)
    # Character's left is +X, right is -X.
    arm_shoulder: tuple[float, float, float] = (0.058, 0.204, -0.002)
    arm_hand: tuple[float, float, float] = (0.152, 0.174, 0.012)
    arm_r_shoulder: float = 0.034
    arm_r_hand: float = 0.036

    # Thick legs in stable A-stance with cute forward-rounded chunky feet
    leg_hip: tuple[float, float, float] = (0.055, 0.104, -0.002)
    leg_ankle: tuple[float, float, float] = (0.076, 0.035, -0.001)
    leg_r_hip: float = 0.036
    leg_r_ankle: float = 0.036
    foot_toe: tuple[float, float, float] = (0.076, 0.030, 0.025)
    foot_r_heel: float = 0.036
    foot_r_toe: float = 0.034

    # Smooth union blend radii
    k_torso_pelvis: float = 0.022
    k_neck_torso: float = 0.016
    k_head_neck: float = 0.016
    k_arm_torso: float = 0.014
    k_leg_pelvis: float = 0.014
    k_foot_leg: float = 0.012
    k_sole_cut: float = 0.009

    # Partition planes for semantic body parts
    neck_split_y: float = 0.258
    waist_split_y: float = 0.132
    shoulder_split_x: float = 0.082
    hip_split_y: float = 0.082


DEFAULT_PARAMS = BoopParams()


def boop_component_sdfs(p: np.ndarray, params: BoopParams = DEFAULT_PARAMS) -> dict[str, np.ndarray]:
    """Evaluate individual component SDFs (before full body union) at points p (..., 3)."""
    p = np.asarray(p, dtype=np.float64)
    p_sym = p.copy()
    p_sym[..., 0] = np.abs(p_sym[..., 0])

    # Head with cute fuller cheeks (exact x symmetry via p_sym)
    d_cranium = sd_ellipsoid(p, params.head_center, params.head_radii)
    d_cheek = sd_ellipsoid(
        p_sym,
        (params.cheek_offset_x, params.cheek_center_y, params.cheek_center_z),
        params.cheek_radii,
    )
    d_head = smin(d_cranium, d_cheek, params.cheek_blend)

    # Neck
    d_neck = sd_tapered_capsule(p, params.neck_a, params.neck_b, params.neck_r_bottom, params.neck_r_top)

    # Torso & Pelvis
    d_chest = sd_ellipsoid(p, params.torso_center, params.torso_radii)
    d_pelvis = sd_ellipsoid(p, params.pelvis_center, params.pelvis_radii)
    d_belly = sd_ellipsoid(p, params.belly_center, params.belly_radii)
    d_torso_core = smin(d_chest, d_belly, 0.020)
    d_pelvis_core = smin(d_pelvis, d_belly, 0.022)

    # Left (+X) and right (-X) arms
    sx, sy, sz = params.arm_shoulder
    hx, hy, hz = params.arm_hand
    d_arm_l = sd_tapered_capsule(p, (sx, sy, sz), (hx, hy, hz), params.arm_r_shoulder, params.arm_r_hand)
    d_arm_r = sd_tapered_capsule(p, (-sx, sy, sz), (-hx, hy, hz), params.arm_r_shoulder, params.arm_r_hand)

    # Left (+X) and right (-X) legs + chunky feet
    lx0, ly0, lz0 = params.leg_hip
    lx1, ly1, lz1 = params.leg_ankle
    fx1, fy1, fz1 = params.foot_toe

    d_leg_l_shaft = sd_tapered_capsule(p, (lx0, ly0, lz0), (lx1, ly1, lz1), params.leg_r_hip, params.leg_r_ankle)
    d_foot_l = sd_tapered_capsule(p, (lx1, ly1, lz1), (fx1, fy1, fz1), params.foot_r_heel, params.foot_r_toe)
    d_leg_l = smin(d_leg_l_shaft, d_foot_l, params.k_foot_leg)

    d_leg_r_shaft = sd_tapered_capsule(p, (-lx0, ly0, lz0), (-lx1, ly1, lz1), params.leg_r_hip, params.leg_r_ankle)
    d_foot_r = sd_tapered_capsule(p, (-lx1, ly1, lz1), (-fx1, fy1, fz1), params.foot_r_heel, params.foot_r_toe)
    d_leg_r = smin(d_leg_r_shaft, d_foot_r, params.k_foot_leg)

    return {
        "head": d_head,
        "neck": d_neck,
        "torso": d_torso_core,
        "pelvis": d_pelvis_core,
        "arm_l": d_arm_l,
        "arm_r": d_arm_r,
        "leg_l": d_leg_l,
        "leg_r": d_leg_r,
    }


def boop_sdf(p: np.ndarray, params: BoopParams = DEFAULT_PARAMS) -> np.ndarray:
    """Evaluate Boop's combined signed-distance field (< 0 inside, > 0 outside).

    Smooth unions are scoped to anatomically adjacent pairs only, avoiding any
    webbing across armpits, hips, or neck while staying C1 smooth everywhere.
    """
    c = boop_component_sdfs(p, params)

    # Core trunk: torso <-> pelvis
    d_core = smin(c["torso"], c["pelvis"], params.k_torso_pelvis)

    # Neck blends torso <-> neck <-> head (never webbing head to shoulders/arms)
    d_torso_neck = smin(c["torso"], c["neck"], params.k_neck_torso)
    d_neck_head = smin(d_torso_neck, c["head"], params.k_head_neck)

    # Arms blend strictly with upper torso (clean armpit, no webbing to hips)
    d_arms = np.minimum(c["arm_l"], c["arm_r"])
    d_shoulders = smin(c["torso"], d_arms, params.k_arm_torso)

    # Legs blend smoothly with core trunk (pelvis + lower waist, smooth hip contour)
    d_legs = np.minimum(c["leg_l"], c["leg_r"])
    d_lower = smin(d_core, d_legs, params.k_leg_pelvis)

    d_body = np.minimum(np.minimum(d_lower, d_neck_head), d_shoulders)

    # Smooth flat-ish sole plane at y = 0 (smax with -y rounds the sole edge slightly)
    d_sole = -np.asarray(p, dtype=np.float64)[..., 1]
    d_final = smax(d_body, d_sole, params.k_sole_cut)
    return d_final


def boop_sdf_grad(p: np.ndarray, params: BoopParams = DEFAULT_PARAMS, eps: float = 1e-5) -> np.ndarray:
    """Central-difference gradient of boop_sdf at points p (..., 3)."""
    p = np.asarray(p, dtype=np.float64)
    grad = np.empty_like(p)
    for axis in range(3):
        offset = np.zeros(3, dtype=np.float64)
        offset[axis] = eps
        grad[..., axis] = (boop_sdf(p + offset, params) - boop_sdf(p - offset, params)) / (2.0 * eps)
    return grad


def boop_bounds(params: BoopParams = DEFAULT_PARAMS) -> tuple[np.ndarray, np.ndarray]:
    """Conservative axis-aligned bounding box (min, max) enclosing Boop."""
    bmin = np.array([-0.20, -0.02, -0.10], dtype=np.float64)
    bmax = np.array([0.20, 0.42, 0.10], dtype=np.float64)
    return bmin, bmax


def classify_points_part(p: np.ndarray, params: BoopParams = DEFAULT_PARAMS) -> np.ndarray:
    """Assign each 3D point (typically tet centroids) to a semantic body part index.

    Partition boundaries are clean, symmetric across x = 0, and respect the
    part adjacency graph so non-adjacent parts never touch.
    """
    p = np.asarray(p, dtype=np.float64)
    x = p[..., 0]
    y = p[..., 1]

    c = boop_component_sdfs(p, params)
    out = np.full(p.shape[:-1], PART_INDEX["torso"], dtype=np.int8)

    # Pelvis vs torso below neck
    is_pelvis = y < params.waist_split_y
    out[is_pelvis] = PART_INDEX["pelvis"]

    # Arms: below neck split, outside shoulder plane, and clearly closer to arm than trunk/legs
    other_l = np.minimum(np.minimum(c["torso"], c["pelvis"]), c["leg_l"])
    other_r = np.minimum(np.minimum(c["torso"], c["pelvis"]), c["leg_r"])
    arm_y_band = (y < params.neck_split_y - 0.015) & (y > params.hip_split_y + 0.010)
    is_arm_l = (x > params.shoulder_split_x) & arm_y_band & (c["arm_l"] < other_l - 0.004)
    is_arm_r = (x < -params.shoulder_split_x) & arm_y_band & (c["arm_r"] < other_r - 0.004)
    out[is_arm_l] = PART_INDEX["arm_l"]
    out[is_arm_r] = PART_INDEX["arm_r"]

    # Legs: below hip split plane, keeping central crotch bridge in pelvis
    is_leg_l = (y < params.hip_split_y) & (x > 0.015)
    is_leg_r = (y < params.hip_split_y) & (x < -0.015)
    out[is_leg_l] = PART_INDEX["leg_l"]
    out[is_leg_r] = PART_INDEX["leg_r"]

    # Head: everything above the neck split plane (assigned last so arms can never steal head)
    is_head = y >= params.neck_split_y
    out[is_head] = PART_INDEX["head"]

    return out


def project_to_surface(
    p: np.ndarray,
    params: BoopParams = DEFAULT_PARAMS,
    iters: int = 10,
) -> np.ndarray:
    """Project 3D point(s) onto the zero-level set of boop_sdf via damped Newton steps."""
    q = np.asarray(p, dtype=np.float64).copy()
    for _ in range(iters):
        d = boop_sdf(q, params)
        g = boop_sdf_grad(q, params)
        g2 = np.sum(g * g, axis=-1, keepdims=True)
        g2 = np.maximum(g2, 1e-12)
        q = q - (d[..., None] / g2) * g
    return q
