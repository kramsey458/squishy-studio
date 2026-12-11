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
from .economy import (
    PART_GROUPS,
    BodySample,
    ForceReport,
    ForceSample,
    classify_party,
)
from .limits import (
    BODY_SHAPE_LOSS_MS,
    BODY_SHAPE_SPEED_MS,
    BODY_SPIN_SAFETY_RADS,
    nail_stretch_gain,
    SAFETY_SPEED_MS,
    SAFETY_STRETCH_M,
    boost_past_sane,
)
from .prop_throw import (
    CHARGED_SPEED_CAP,
    HOLD_RADIUS_M,
    PropThrow,
    hello_info,
    launch_speed,
    prop_scale_for_room,
)
from . import body2 as body2_mod
from . import body2_air
from . import soft_core
from .range_acts import pack_acts_ext
from .range_far import pack_far_ext
from .machine import pack_machine_ext
from .range_pilot import pack_pilot_ext
from .range_hit import pack_range_slabs_ext
from .range_hurt import pack_detached_limbs_ext
from .range_world import (
    BODY_SPEED_MAX_MPS,
    RANGE_COMMANDS,
    RANGE_RELATIVE_FROM_M,
    RangeWorld,
)
from .room_build import BUILD_COMMANDS, RoomBuild
from .protocol import (
    ALL_PRESETS,
    ALL_TOOLS,
    ANCHOR_ORDER,
    BODY_FLAG_GRABBED,
    BODY_FLAG_POSE_ACTIVE,
    BODY_FLAG_SUPPORT,
    BODY_FLAG_TORN,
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
    check_room,
    plane_party,
    prop_party,
    quant_for_room,
    soft_party,
)

# Tools genuinely supported by ToyBackend (tearing="none" -> omits 15 blade, 17 heal)
TOY_UNSUPPORTED_TOOLS = frozenset({15, 17})
TOY_TOOLS: tuple[dict[str, Any], ...] = tuple(
    t for t in ALL_TOOLS if int(t["id"]) not in TOY_UNSUPPORTED_TOOLS
)

# No felt caps in the play room (docs/MVP.md, server/limits.py). A hand speed is
# as before up to its "sane" speed, then it grows fast with no ceiling.
HAND_SANE_MS = 12.0  # the hand's fling of a prop or of Boop (the old cap was 15 m/s)
HAND_GAIN_MS = 4.0
SLAP_SANE_MS = 14.5  # the old cap of the Slap
SLAP_GAIN_MS = 6.0
# A held swipe of the Slap hits a vertex that its path passes within this distance of, on the
# slap plane as the player sees it (the pick cone of a press is the same, 0.07 m).
SLAP_SWEEP_R = 0.07
# A free prop keeps this share of its speed in each substep of HELLO.dt (the air drag). The aim
# line of the client flies its prop with the same number (HELLO.charged_throw.flight).
PROP_DRAG = 0.9985
# A slingshot throw at a part of Boop moves its aim to where that part really is, by at most
# this much (m). More means the client's aim is broken or old: the throw stays as sent.
THROW_REAIM_MAX_M = 0.8
BAT_OMEGA_SAFETY = 160.0  # rad/s, the bat's swing (the old cap was 18 rad/s)

# The last-resort heal of tets that stay inside out. The shape recovery clears
# them by itself: the old code keeps one inverted for at most 2.7 s, and the
# 30 to 400 m/s grid did the same in 139 of 140 runs (tests/server/measure_absurd.py).
# The one other run kept one tet inverted for 4.2 s (Jelly, a bowling ball into
# a wall at 120 m/s). A tet below -5 % of its rest volume for HEAL_AFTER_S with
# no break is pulled toward its rest shape, rotated to fit, by HEAL_RATE of the
# gap at each check (every HEAL_CHECK_S). Nailed vertices are left alone.
HEAL_AFTER_S = 0.70
HEAL_RATE = 0.25
HEAL_CHECK_S = 0.10
HEAL_INVERTED_REL = -0.05
HEAL_MAX_STEP_M = 0.012

# Anatomical bone half-cone limits (deg) relative to parent cluster rotation:
# 0:neck, 1:upper_torso->belly, 2:belly->pelvis, 3/5:shoulders, 4/6:elbows, 7/8:hips
# Wide anti-inversion limits: normal curls, tucks, and launches stay well inside; stops inside-out folding.
_BONE_CONE_DEG = np.array([115.0, 115.0, 115.0, 145.0, 150.0, 145.0, 150.0, 145.0, 145.0], dtype=np.float32)
_BONE_CONE_COS = np.cos(np.deg2rad(_BONE_CONE_DEG)).astype(np.float32)
_BONE_CONE_SIN = np.sin(np.deg2rad(_BONE_CONE_DEG)).astype(np.float32)

# Quiet rest velocity deadband: damps tiny idle floor micro-jitter only when truly idle and
# releases immediately on any outside input, contact change, grab, or velocity wake-up.
REST_DEADBAND_SPEED = 0.012  # m/s max vertex speed
REST_DEADBAND_HOLD_S = 0.35  # s of quiet support before deadband engages
REST_WAKE_JUMP = 0.006  # m/s vertex speed jump that immediately wakes a resting body

# One flight, one stun: the floor landings of a hard hit's own flight are part of that hit, until Boop
# has touched a support for this long without a break (s).
FLIGHT_GROUND_S = 0.25
# In a hard hit's flight, a new floor get-up starts only below this core speed (m/s): the landing is
# absorbed (the standing balance has the same limit)
SCRAMBLE_START_SPEED = 0.85

# Material preset dynamics parameters — designed from physical wobble frequency,
# exact 10%-envelope ring time (2.0 / 1.0 / 0.6 / 0.2 s), Poisson bulge coupling,
# material-driven shape recovery time constant (`recover_tau_s`, strictly ordered
# Rubber < Jelly < Gummy < Dough), yield-gated viscoelastic/viscoplastic memory,
# and nail rip-out threshold.
_PRESET_PARAMS: dict[int, dict[str, float]] = {
    # 0 Jelly: elastic, low damping — fast volume recovery (<=1.2 s), luscious wobble & ring (<=2.5 s)
    0: {
        "omega0": 56.0,
        "ring_time": 2.0,
        "recover_tau_s": 0.55,
        "stun_cap_s": 0.95,
        "wait_scale": 0.22,
        "damp_mul": 1.55,
        "global_blend": 0.26,
        "joint_len": 0.72,
        "joint_ang": 0.20,
        "lame_nu": 1.45,
        "hardening": 0.55,
        "plastic_rate": 0.0,
        "plastic_yield": 1.0,
        "plastic_blend": 0.0,
        "plastic_s_min": 0.90,
        "plastic_recover": 1.0 / 0.55,
        "wave_gain": 0.28,
        "splat_k": 0.18,
        "restitution": 0.56,
        "friction": 0.40,
        "tear_stretch": 2.2,
        "pose_gain": 0.08,
        "nail_break_dist": 0.38,
    },
    # 1 Gummy (default): viscoelastic creep — slow ooze back (vol 2.0-3.0 s, shape <=3.5 s), almost no ring
    1: {
        "omega0": 70.0,
        "ring_time": 1.0,
        "recover_tau_s": 0.95,
        "stun_cap_s": 2.50,
        "wait_scale": 0.85,
        "damp_mul": 1.65,
        "global_blend": 0.34,
        "joint_len": 0.76,
        "joint_ang": 0.28,
        "lame_nu": 1.35,
        "hardening": 0.60,
        "plastic_rate": 4.6,
        "plastic_yield": 0.45,
        "plastic_blend": 0.92,
        "plastic_s_min": 0.75,
        "plastic_recover": 1.0 / 0.95,
        "wave_gain": 0.22,
        "splat_k": 0.16,
        "restitution": 0.48,
        "friction": 0.56,
        "tear_stretch": 2.8,
        "pose_gain": 0.10,
        "nail_break_dist": 0.42,
    },
    # 2 Rubber: elastic, high resilience — snaps back fast (vol <=0.6 s, shape <=1.0 s), crisp bounce
    2: {
        "omega0": 86.0,
        "ring_time": 0.60,
        "recover_tau_s": 0.25,
        "stun_cap_s": 0.22,
        "wait_scale": 0.05,
        "damp_mul": 1.80,
        "global_blend": 0.44,
        "joint_len": 0.82,
        "joint_ang": 0.38,
        "lame_nu": 1.05,
        "hardening": 0.65,
        "plastic_rate": 0.0,
        "plastic_yield": 1.0,
        "plastic_blend": 0.0,
        "plastic_s_min": 0.90,
        "plastic_recover": 1.0 / 0.25,
        "wave_gain": 0.16,
        "splat_k": 0.10,
        "restitution": 0.80,
        "friction": 0.68,
        "tear_stretch": 2.5,
        "pose_gain": 0.12,
        "nail_break_dist": 0.40,
    },
    # 3 Dough: viscoplastic — holds visible dent (0.80-0.95 at 3 s), rises slowly to 0.97 by 8 s
    3: {
        "omega0": 68.0,
        "ring_time": 0.20,
        "recover_tau_s": 2.45,
        "stun_cap_s": 3.40,
        "wait_scale": 1.05,
        "damp_mul": 2.15,
        "global_blend": 0.34,
        "joint_len": 0.74,
        "joint_ang": 0.28,
        "lame_nu": 1.25,
        "hardening": 0.55,
        "plastic_rate": 8.4,
        "plastic_yield": 0.46,
        "plastic_blend": 0.94,
        "plastic_s_min": 0.69,
        "plastic_recover": 1.0 / 2.45,
        "b2_dent": 1.0,  # Body 2: the breath fills only to the plastic volume (the dent holds)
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


def _compute_stun_duration(impulse: float) -> float:
    """Smooth stun duration curve vs impact impulse (N*s):
    ~0.40 s at 2.5 N*s, ~1.22 s at 8.0 N*s, 2.50 s at 15.0 N*s and above.
    """
    u = max(0.0, min(1.0, (float(impulse) - 2.5) / 12.5))
    return 0.40 + 2.10 * (u ** 1.15)


def _impact_daze_s(preset: int, impulse: float) -> float:
    """Daze time (s) of a moderate impact on a material. The mood promotes a daze to a limp stun, so the
    material's stun cap must hold here too: Rubber (cap 0.22 s) snaps back fast also after a moderate
    floor landing. Gummy and Dough (caps 2.50 and 3.40) keep the smooth curve unchanged."""
    return min(_PRESET_PARAMS[preset]["stun_cap_s"], _compute_stun_duration(impulse))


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


def _rotation_align_up(R_cur: np.ndarray, target_up: np.ndarray, face_blend: float = 0.0) -> np.ndarray:
    """Build an upright rotation whose +Y aligns with ``target_up`` preserving yaw
    (or gently turning toward the viewer +Z when ``face_blend > 0``)."""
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

    if face_blend > 1e-4:
        # Project viewer direction +Z onto horizontal plane and step yaw by at most `face_blend` radians
        # around `up` (geodesic bounded-angle turn: smooth facing with zero 180-deg spin/launch!).
        vz_dot = uz
        tx, ty, tz = -vz_dot * ux, -vz_dot * uy, 1.0 - vz_dot * uz
        tn = math.sqrt(tx * tx + ty * ty + tz * tz)
        if tn > 1e-4:
            tx, ty, tz = tx / tn, ty / tn, tz / tn
            cos_a = max(-1.0, min(1.0, fx * tx + fy * ty + fz * tz))
            # (f x t) . u = signed sin(yaw_err)
            cx = fy * tz - fz * ty
            cy = fz * tx - fx * tz
            cz = fx * ty - fy * tx
            sin_a = cx * ux + cy * uy + cz * uz
            yaw_err = math.atan2(sin_a, cos_a)
            d_yaw = max(-face_blend, min(face_blend, yaw_err))
            if abs(d_yaw) > 1e-4:
                cd = math.cos(d_yaw)
                sd = math.sin(d_yaw)
                # u x f
                ufx = uy * fz - uz * fy
                ufy = uz * fx - ux * fz
                ufz = ux * fy - uy * fx
                fx = cd * fx + sd * ufx
                fy = cd * fy + sd * ufy
                fz = cd * fz + sd * ufz
                fn2 = math.sqrt(fx * fx + fy * fy + fz * fz)
                fx, fy, fz = fx / max(1e-6, fn2), fy / max(1e-6, fn2), fz / max(1e-6, fn2)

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


def _rodrigues_rot(axis: np.ndarray, angle: float) -> np.ndarray:
    """3x3 rotation matrix around unit ``axis`` by ``angle`` radians (float32)."""
    if abs(angle) < 1e-6:
        return np.eye(3, dtype=np.float32)
    ax, ay, az = float(axis[0]), float(axis[1]), float(axis[2])
    n = math.sqrt(ax * ax + ay * ay + az * az)
    if n < 1e-6:
        return np.eye(3, dtype=np.float32)
    ax, ay, az = ax / n, ay / n, az / n
    c = math.cos(angle)
    s = math.sin(angle)
    t = 1.0 - c
    return np.array(
        [
            [t * ax * ax + c, t * ax * ay - s * az, t * ax * az + s * ay],
            [t * ax * ay + s * az, t * ay * ay + c, t * ay * az - s * ax],
            [t * ax * az - s * ay, t * ay * az + s * ax, t * az * az + c],
        ],
        dtype=np.float32,
    )


def _clamp_shape_speed(vel: np.ndarray, mass: np.ndarray, total_mass: float, v_shape: float) -> bool:
    """Limit each vertex's speed relative to the body's mean velocity.

    The body as a whole may move at any speed up to the safety limit. Its shape
    changes at most at ``v_shape`` per vertex, so that a hit far past sane
    speeds squashes Boop instead of throwing single vertices across the room
    (measured: a 400 m/s bowling ball gave skin edges 207 times their rest
    length for one frame). The clamp never adds momentum along the body's
    motion: when Boop flies into a wall, the momentum that it gives back to the
    vertices that the wall stopped comes off the whole body. When a hit makes
    some vertices fast, the clamp takes up to ``BODY_SHAPE_LOSS_MS`` of the
    body's mean velocity away, as the old vertex cap did, so a sane hit moves
    Boop as before (tests/server/test_recovery.py). The rest of a larger loss
    goes back to the whole body, so an absurd hit throws Boop clear of the prop.
    Returns True when it changed ``vel``.
    """
    lim_axis = v_shape * 0.2887  # 1 / (2 * sqrt(3)): no vertex can be over the limit below this
    if float(vel.max()) <= lim_axis and float(vel.min()) >= -lim_axis:
        return False
    inv_m = np.float32(1.0 / max(1e-9, total_mass))
    v_mean = (mass @ vel) * inv_m
    rel = vel - v_mean[None, :]
    lim2 = np.float32(v_shape * v_shape)
    changed = False
    # A few passes: giving momentum back shifts every vertex a little.
    for _ in range(4):
        speed2 = np.einsum("ij,ij->i", rel, rel)
        over = speed2 > lim2 * np.float32(1.0001)
        if not np.any(over):
            break
        changed = True
        rel[over] *= (np.float32(v_shape) / np.sqrt(speed2[over]))[:, None]
        # The change of the mean velocity that the clamp made. Along the motion (the
        # clamp would push Boop on into the wall): undo it all. Against it (a hit):
        # keep a loss of BODY_SHAPE_LOSS_MS at most and give the rest back.
        d_mean = (mass @ rel) * inv_m
        if float(np.dot(d_mean, v_mean)) > 0.0:
            rel -= d_mean[None, :]
        else:
            d_len = float(np.linalg.norm(d_mean))
            if d_len > BODY_SHAPE_LOSS_MS:
                rel -= (d_mean * np.float32(1.0 - BODY_SHAPE_LOSS_MS / d_len))[None, :]
    if not changed:
        return False
    vel[:] = rel + v_mean[None, :]
    return True


def _tet_signed_volumes(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    a = verts[tets[:, 0]]
    b = verts[tets[:, 1]] - a
    c = verts[tets[:, 2]] - a
    d = verts[tets[:, 3]] - a
    return np.einsum("ij,ij->i", np.cross(b, c), d) / 6.0


def _charged_throw_hello() -> dict[str, Any]:
    """HELLO.charged_throw (docs/PROTOCOL.md section 8) with what the aim line needs.

    Each prop gets its radius and mass at size 1, and ``flight`` gives the drag of a free
    prop, so the client flies its aim line with the numbers of ``_step_props``.
    """
    out = hello_info()
    for p in out["props"]:
        d = _PROP_DEFAULTS.get(int(p["kind"]), _PROP_DEFAULTS[0])
        p["radius"] = float(d["size"][0]) if d["shape"] == "sphere" else max(float(v) for v in d["size"])
        p["mass"] = float(d["mass"])
    out["flight"] = {"drag": PROP_DRAG}
    return out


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
    eye_parts: np.ndarray  # (K, 3, 3) float32 identity cache (part clusters + global)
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
    eye_parts = np.broadcast_to(np.eye(3, dtype=np.float32), (n_clusters, 3, 3)).copy()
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
class BoopMood:
    """Compact deterministic mood & body-reflex state per soft body (CPU stand-in)."""

    fear: float = 0.15
    trust: float = 0.55
    stun_timer: float = 0.0
    post_stun_wait: float = 0.0
    brace_level: float = 0.0
    cower_level: float = 0.0
    curl_level: float = 0.0
    scramble_level: float = 0.0
    scramble_time: float = 0.0
    scramble_start_theta: float = 1.57
    lean_level: float = 0.0
    cower_dir: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, -1.0], dtype=np.float32))
    lean_dir: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0], dtype=np.float32))
    calm_time: float = 0.0
    active_work_j: float = 0.0
    reflex_mode: str = "idle"
    last_y_min: float = 0.0
    last_y_max: float = 0.40
    last_pub_fear: float = 0.15
    last_pub_trust: float = 0.55
    last_pub_mode: str = "idle"
    last_pub_time: float = -1.0
    # A hard hit's flight is on (FLIGHT_GROUND_S), and the time on a support without a break
    hit_flight: bool = False
    ground_time: float = 0.0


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
    core_vel: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=np.float32))
    mass: float = 5.76
    strain_energy: float = 0.0
    mood: BoopMood = field(default_factory=BoopMood)
    cluster_centers: np.ndarray = field(default_factory=lambda: np.zeros((10, 3), dtype=np.float32))
    core_rot: np.ndarray = field(default_factory=lambda: np.eye(3, dtype=np.float32))
    wave_vel: np.ndarray = field(default_factory=lambda: np.zeros((10, 3), dtype=np.float32))
    plastic_F: np.ndarray = field(
        default_factory=lambda: np.broadcast_to(np.eye(3, dtype=np.float32), (11, 3, 3)).copy()
    )
    plastic_active: bool = False
    plastic_engage: float = 0.0
    pose_blend: float = 1.0
    has_vattr_mod: bool = False
    # Height of the surface under the feet: the room floor, or the top of a placed piece (server/room_build.py)
    support_y: float = 0.0
    rest_sleep_s: float = 0.0
    sleep_vmax: float = 0.0
    prev_contact_pairs: int = 0
    sleep_vel_end: np.ndarray | None = None
    prev_grav: np.ndarray | None = None
    hurt: Any = None
    # Body 2: the breath, the skin and the pressure waves (server/body2.py). None with Body 1.
    b2: Any = None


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
    being_dragged: bool = False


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
        reflexes: bool = True,
        room_min: tuple[float, float, float] | list[float] | None = None,
        room_max: tuple[float, float, float] | list[float] | None = None,
        body2: bool = True,
    ) -> None:
        # The room is fixed for the session (default: the protocol default room).
        if room_min is None and room_max is None:
            room_lo, room_hi = DEFAULT_ROOM_MIN, DEFAULT_ROOM_MAX
        else:
            room_lo, room_hi = check_room(
                room_min if room_min is not None else DEFAULT_ROOM_MIN,
                room_max if room_max is not None else DEFAULT_ROOM_MAX,
            )
        quant_lo, quant_hi = quant_for_room(room_lo, room_hi)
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
            room_min=room_lo,
            room_max=room_hi,
            quant_min=quant_lo,
            quant_max=quant_hi,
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
            charged_throw=_charged_throw_hello(),
            # The Range's fastest launch (HELLO.limits, docs/PROTOCOL.md section 10)
            range_launch_max_mps=BODY_SPEED_MAX_MPS,
        )

        self._asset: _BoopAsset | None = None
        self._rng = np.random.default_rng(self._seed)
        self._room_min = np.asarray(self._caps.room_min, dtype=np.float32)
        self._room_max = np.asarray(self._caps.room_max, dtype=np.float32)
        # The room builder: the live room size and the placed pieces (server/room_build.py)
        self._build = RoomBuild(self._room_min, self._room_max)

        # World settings
        self._preset = self._caps.default_preset
        self._toughness = 1.0
        self._gravity_mode = "normal"
        self._time_scale = 1.0
        self._pose_on = True
        self._default_reflexes = bool(reflexes)
        self._reflexes_on = bool(reflexes)
        # Body 2 (server/body2.py): the body of the room and of the Range. Body 1 is the fallback
        # behind the switch (set_body2 off, or body2=False): one body in both places.
        self._default_body2 = bool(body2)
        self._body2_on = bool(body2)
        self._air = 1.0
        self._b2_asset: body2_mod.Body2Asset | None = None
        # The air key of the player's Boop (server/body2_air.py: hold to puff up, release to blow out)
        self._air_play = body2_air.AirPlay()
        # Body 2 in the Range too (its numbers are fitted to Body 2: docs/worklog/opus-body-2.md)
        self._b2_range = True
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
        self._dragging_pin_slot: int | None = None
        self._dragging_pin_pick: np.ndarray = np.zeros(3, dtype=np.float32)
        self._dragging_pin_moved: bool = False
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
        self._bat_angle: float = -0.35
        self._bat_omega_z: float = 0.0
        self._bat_prev_pos: np.ndarray | None = None
        self._bat_vel_smooth: np.ndarray = np.zeros(3, dtype=np.float32)
        self._active_emitter_key: tuple[int, int] | None = None
        self._active_emitter_moved = False
        self._active_ray: dict[str, Any] | None = None
        self._pointer_hist: collections.deque[tuple[float, np.ndarray]] = collections.deque(
            maxlen=10
        )
        self._pointer_vel: np.ndarray = np.zeros(3, dtype=np.float32)
        self._pointer_speed: float = 0.0
        self._pointer_pos: np.ndarray | None = None
        self._pointer_last_sim_time: float = -1e9
        self._slap_plane_pt: np.ndarray | None = None
        # The pointer of the last input of a held Slap (sim time, point on the slap plane): the
        # path of a swipe runs from it to the pointer of the next input, also in one tick.
        self._slap_prev: tuple[float, np.ndarray] | None = None
        self._pointer_buttons: int = 0
        self._pointer_tool: int = 0
        self._last_poke_swipe_time: float = -1.0
        self._fan_boost: float = 0.0
        # Charged throw of a held prop, and swept contact of fast props (server/prop_throw.py)
        self._throw = PropThrow(self)
        # The Range: the open right wall, air, flight pose, placed objects, runs (server/range_world.py)
        self._range = RangeWorld(self._room_min, self._room_max, preset_params=_PRESET_PARAMS)

        # Pending tick bookkeeping & true force report state (board issue 19)
        self._pending_events: list[EventRecord] = []
        self._pending_push_records: list[tuple[int, int, float, float, float, np.ndarray, np.ndarray]] = []
        self._last_tick_force_samples: list[ForceSample] = []
        self._last_tick_discontinuity: bool = False
        self._last_frame: int = 0
        self._last_step_dt: float = 0.0
        self._last_input_seq: int = 0
        self._last_external_action_time: float = -1e9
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
        # The last-resort heal: seconds each tet has stayed inverted, per body
        self._tet_stuck: dict[int, np.ndarray] = {}
        self._tet_rest_vols: np.ndarray | None = None
        self._vert_tets: tuple[np.ndarray, np.ndarray] | None = None  # (starts, tet ids) per vertex
        self._heal_clock = 0.0
        self._heal_count = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def capabilities(self) -> BackendCapabilities:
        return self._caps

    @property
    def range_active(self) -> bool:
        """The Range is on."""
        return bool(self._range.on)

    def take_run_record(self) -> dict[str, Any] | None:
        """The record of a finished Range run, once (docs/PROTOCOL.md section 10.4). The Range's wallet paid it."""
        return self._range.take_run_record()

    def initialize(self, progress_cb: ProgressCallback) -> None:
        progress_cb(0.1, "Loading Boop mesh (ToyBackend CPU stand-in)")
        self._asset = _load_boop_asset(self._repo_root)
        if self._default_body2:
            self._b2_require(self._asset)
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
        self._dragging_pin_slot = None
        self._dragging_pin_moved = False
        self._held_prop_id = None
        self._held_prop_spawn_fresh = False
        self._held_prop_max_drag = 0.0
        self._bat_prop_id = None
        self._bat_angle = -0.35
        self._bat_omega_z = 0.0
        self._bat_prev_pos = None
        self._bat_vel_smooth[:] = 0.0
        self._active_ray = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _require_asset(self) -> _BoopAsset:
        if self._asset is None:
            self._asset = _load_boop_asset(self._repo_root)
        return self._asset

    def _b2_state(self, body: _SoftBody, asset: _BoopAsset) -> body2_mod.Body2State | None:
        """Body 2's state of ``body`` when Body 2 is on (the room and the Range), else None."""
        if not self._body2_on or (self._range.on and not self._b2_range):
            if body.b2 is not None:
                body.b2 = None
            return None
        self._b2_require(asset)
        if body.b2 is None:
            body.b2 = body2_mod.Body2State()
            body2_mod.set_air(body.b2, self._air)
        return body.b2

    def _b2_require(self, asset: _BoopAsset) -> body2_mod.Body2Asset:
        """Body 2's skin data, made once (at the load when Body 2 starts on: no hitch in play)."""
        if self._b2_asset is None:
            a2 = body2_mod.build_asset(
                asset.tet_verts, asset.vert_mass, asset.surf_vert_ids, asset.surf_tris, asset.surf_edges
            )
            vp = np.zeros((len(asset.tet_verts), len(asset.part_names)), dtype=np.float32)
            for col in range(4):
                np.add.at(vp, (asset.tets[:, col], asset.tet_part), 1.0)
            a2.stiff = body2_mod.stiff_map(
                asset.tet_verts, asset.tets, asset.surf_vert_ids, list(asset.part_names), vp.argmax(axis=1)
            )
            self._b2_asset = a2
        return self._b2_asset

    def _b2_skin_alive(self, body: _SoftBody) -> tuple[np.ndarray | None, bool]:
        """The live skin edges (None: all) and whether the skin is closed (no torn part).

        A limb that tears (server/range_hurt.py, before its snap) has no skin here either: the skin
        across the seam rips first, then the flesh necks and snaps by its material's own stretch.
        With the skin of the limb on, the skin edges held the limb at a stretch of 1.7 to 2.0, under
        Gummy's and Rubber's own snap stretch (2.45, 2.95), and the tear's order of the materials
        was lost (tests/server/test_range_hurt.py)."""
        hurt = body.hurt
        tearing = getattr(hurt, "tearing", None) if hurt is not None else None
        if hurt is None or not (getattr(hurt, "detached_parts", None) or tearing):
            return None, True
        a2 = self._b2_asset
        assert a2 is not None
        tri_alive = np.asarray(hurt.tri_alive_mask, dtype=bool)
        if tearing:
            tri_alive = tri_alive.copy()
            for tp in tearing:
                tri_alive &= ~hurt.cache.part_tri_mask[tp]
        alive = np.zeros(len(a2.edges), dtype=np.uint8)
        alive[a2.edge_of_tri[tri_alive].reshape(-1)] = 1
        return alive, False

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
            mass=float(asset.total_mass),
        )
        b.cluster_centers = asset.cluster_rest_centers.copy()
        b.cluster_centers[:, 0] += float(offset_x)
        return b

    def _reset_world(self, *, keep_settings: bool, bump_epoch: bool = True) -> None:
        if not keep_settings:
            self._rng = np.random.default_rng(self._seed)
            self._preset = self._caps.default_preset
            self._toughness = 1.0
            self._gravity_mode = "normal"
            self._time_scale = 1.0
            self._pose_on = True
            self._reflexes_on = self._default_reflexes
            self._body2_on = self._default_body2
            self._air = 1.0
        self._air_play = body2_air.AirPlay()
        had_multi = len(self._bodies) > 1
        self._bodies = [self._make_body(0, 0.0, self._preset)]
        self._props.clear()
        self._pins.clear()
        self._emitters.clear()
        self._sticky_surfaces.clear()
        self._grab = None
        self._dragging_pin_slot = None
        self._dragging_pin_moved = False
        self._held_prop_id = None
        self._held_prop_spawn_fresh = False
        self._held_prop_max_drag = 0.0
        self._bat_prop_id = None
        self._bat_angle = -0.35
        self._bat_omega_z = 0.0
        self._bat_prev_pos = None
        self._bat_vel_smooth[:] = 0.0
        self._active_emitter_key = None
        self._active_ray = None
        self._pointer_hist.clear()
        self._pointer_vel[:] = 0.0
        self._pointer_speed = 0.0
        self._slap_plane_pt = None
        self._slap_prev = None
        self._pointer_pos = None
        self._pointer_last_sim_time = -1e9
        self._pointer_buttons = 0
        self._pointer_tool = 0
        self._pending_push_records.clear()
        self._last_tick_force_samples.clear()
        self._last_external_action_time = -1e9
        self._last_poke_swipe_time = -1.0
        self._fan_boost = 0.0
        self._tet_stuck.clear()
        self._heal_clock = 0.0
        self._throw = PropThrow(self)
        self._healthy_ring.clear()
        self._halved_force_substeps = 0
        self._build.on_world_reset(self, keep=keep_settings)
        if bump_epoch and had_multi:
            self._topo_epoch += 1
        self._topo_dirty = True
        self._vattr_dirty = True
        self._scene_dirty = True
        self._discontinuity_next = True
        self._range.on_world_reset(self)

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

    def _slap_segment(self, p1: np.ndarray | None) -> tuple[np.ndarray, np.ndarray, np.ndarray, float] | None:
        """The path of a held Slap from the pointer of the last input to ``p1``.

        Returns (p0, p1, velocity, speed), or None. The inputs of a fast swipe can reach the
        server in one tick (a slow page sends its events in a batch): the path then is one
        tick long for the speed, and it is not lost.
        """
        if self._slap_prev is None or p1 is None:
            return None
        t0, p0 = self._slap_prev
        gap = self._last_sim_time - t0
        if gap > 0.25:
            return None
        dt = max(gap, 1.0 / float(self._caps.tick_hz))
        vel = ((p1 - p0) / np.float32(dt)).astype(np.float32)
        return p0, p1.astype(np.float32), vel, float(np.linalg.norm(vel))

    def _swept_slap_vertex(
        self, inp: ValidatedInput, pick_frame: PickFrame, p0: np.ndarray, p1: np.ndarray
    ) -> tuple[int | None, np.ndarray]:
        """The first surface vertex that the pointer passed over on its path p0 -> p1.

        A fast swipe crosses Boop between two inputs: the pointer of one input is before
        Boop and the pointer of the next is after him. So this test is on the path of the
        pointer (``_slap_segment``, on the slap plane), not only on its point now. The test
        is in the view: each vertex of the frame that the player saw goes on the slap plane
        along its line to the camera. A path that passes within ``SLAP_SWEEP_R`` of a vertex
        hits it. Of the vertices hit, the first along the path wins, and of those the vertex
        nearest to the camera.
        """
        none = (None, np.zeros(3, dtype=np.float32))
        pos = pick_frame.surf_pos
        if len(pos) == 0:
            return none
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        cf = np.asarray(inp.cam_forward, dtype=np.float32)
        cn = float(np.linalg.norm(cf))
        if cn < 1e-6:
            return none
        cf = cf / cn
        plane_d = float(np.dot(p1, cf))
        if abs(float(np.dot(p0, cf)) - plane_d) > 0.02:
            return none  # the two points are not on one plane (the plane changed)
        rel = pos - ro[None, :]
        depth = rel @ cf
        ok = depth > 0.05
        if not np.any(ok):
            return none
        k = (plane_d - float(np.dot(ro, cf))) / np.where(ok, depth, 1.0)
        q = ro[None, :] + rel * k[:, None]  # each vertex, seen on the slap plane
        d = (p1 - p0).astype(np.float32)
        l2 = float(np.dot(d, d))
        if l2 < 1e-10:
            return none
        s = np.clip(((q - p0[None, :]) @ d) / l2, 0.0, 1.0)
        near = q - (p0[None, :] + s[:, None] * d[None, :])
        hit = ok & (np.einsum("ij,ij->i", near, near) < SLAP_SWEEP_R * SLAP_SWEEP_R)
        if not np.any(hit):
            return none
        s_first = float(np.min(s[hit]))
        first = hit & (s <= s_first + 0.02 / math.sqrt(l2))
        best = int(np.argmin(np.where(first, depth, np.inf)))
        return best, pos[best].astype(np.float32, copy=True)

    def _reaim_throw(self, vel: np.ndarray, aim: dict[str, Any]) -> np.ndarray:
        """Move a slingshot throw's aim to where the aimed part of Boop really is (section 8.5).

        The client aims at a point of Boop as it draws him: a frame behind the server, and
        where it guesses that point will be when the prop gets there. Here the guess is
        made again with the server's Boop now: the point of that surface vertex now, plus
        his velocity (and gravity while he is in the air) over the flight time ``t``. The
        launch velocity moves by the miss over the flight, with the drag of the flight. A
        still Boop gives no change. A broken aim, or one that moves more than
        ``THROW_REAIM_MAX_M``, leaves the throw as the client sent it.
        """
        try:
            v_idx = int(aim.get("vertex", -1))
            epoch = int(aim.get("epoch", -1))
            target = np.asarray(aim.get("target"), dtype=np.float64)
            t = float(aim.get("t", 0.0))
        except (TypeError, ValueError):
            return vel
        if (
            epoch != self._topo_epoch
            or target.shape != (3,)
            or not np.isfinite(target).all()
            or not math.isfinite(t)
            or not (0.0 < t <= 2.0)
        ):
            return vel
        resolved = self._surf_index_to_body_tet(v_idx)
        if resolved is None:
            return vel
        body, tv = resolved
        asset = self._require_asset()
        p_now = body.pos[tv].astype(np.float64)
        v_com = (asset.Wm_norm_T[-1] @ body.vel).astype(np.float64)
        floor = float(self._room_min[1])
        gap = float(body.pos[:, 1].min()) - floor
        pred = p_now + v_com * t
        if gap > 0.03:  # in the air: he falls while the prop flies
            pred = pred + 0.5 * self._gravity_vec().astype(np.float64) * t * t
            pred[1] = max(pred[1], p_now[1] - gap)
        delta = pred - target
        if float(np.linalg.norm(delta)) > THROW_REAIM_MAX_M:
            return vel
        # The move of the end point per unit of launch velocity: sum of drag^k * dt over the flight
        dt = float(self._caps.dt)
        n = max(1, int(round(t / dt)))
        gain = dt * PROP_DRAG * (1.0 - PROP_DRAG**n) / (1.0 - PROP_DRAG)
        out = vel.astype(np.float64) + delta / max(1e-6, gain)
        self._throw.last_reaim = delta.astype(np.float32)
        return out.astype(np.float32)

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
        # No felt cap (docs/MVP.md): a fast swipe goes far past the old 15 m/s (server/limits.py)
        sp = float(np.linalg.norm(vel))
        if sp > 1e-6:
            vel = vel * (boost_past_sane(sp, HAND_SANE_MS, HAND_GAIN_MS) / sp)
        return vel.astype(np.float32)

    def _update_pointer_vel(self, inp: ValidatedInput) -> tuple[np.ndarray, float]:
        """Track world-space cursor position & velocity on the active interaction plane."""
        if self._grab is not None:
            ref_pt = self._grab.pick_point
        elif self._slap_plane_pt is not None and inp.tool == 1 and (inp.buttons & 1):
            ref_pt = self._slap_plane_pt
        elif self._bodies:
            ref_pt = self._bodies[0].cluster_centers[1]
        else:
            ref_pt = np.array([0.0, 0.28, 0.0], dtype=np.float32)
        ro = np.asarray(inp.ray_origin, dtype=np.float32)
        in_room = bool(
            np.all(ro >= self._room_min - 0.02) and np.all(ro <= self._room_max + 0.02)
        )
        pt = ro.copy() if in_room else self._drag_target(inp, ref_pt)
        if pt is None:
            return self._pointer_vel, self._pointer_speed
        sim_t = self._last_sim_time
        self._pointer_pos = pt.copy()
        self._pointer_last_sim_time = sim_t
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
        # No felt cap (docs/MVP.md): a fast flick throws Boop far past the old 15 m/s
        if sp > 1e-6:
            vel = vel * (boost_past_sane(sp, HAND_SANE_MS, HAND_GAIN_MS) / sp)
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
        # Stationary touch/click tap (ptr_speed < 0.35, absorbing small finger jitter or body bob):
        # crisp finger-tap impulse (~3.32 m/s, > 100 N on EVERY body part including feet/pelvis at every zoom!).
        # Moving swipes (ptr_speed >= 0.35): strictly monotonic speed scaling starting cleanly above 50 N floor!
        if ptr_speed < 0.35:
            eff_ptr_speed = 2.15
            poke_speed = 3.32
        else:
            eff_ptr_speed = ptr_speed
            # No felt cap (docs/MVP.md): past 14.5 m/s a faster swipe slaps much harder
            poke_speed = boost_past_sane(1.35 + 1.32 * eff_ptr_speed, SLAP_SANE_MS, SLAP_GAIN_MS)
        if ptr_speed >= 0.35:
            p_dir = (ptr_vel / ptr_speed).astype(np.float32)
            # Directional strike follows the player's actual swipe vector (< 2 deg error across all 8 directions)
            imp_dir = p_dir
        else:
            imp_dir = ray_dir

        d2 = np.sum((body.pos - pt[None, :]) ** 2, axis=1)
        rad = 0.11 + 0.055 * min(1.0, eff_ptr_speed / 6.0)
        w = np.exp(-d2 / (rad * rad)).astype(np.float32)
        # Carry whole body cleanly with follow-through momentum so no single foot vertex ever snags behind
        glob_share = 0.24 + 0.34 * min(1.0, max(0.0, eff_ptr_speed - 0.6) / 5.5)
        dv = ((w * (1.0 - glob_share) + glob_share)[:, None] * imp_dir[None, :]) * poke_speed
        body.vel += dv

        # Inject contact impulse into the cluster wave buffer so a visible ripple travels across Boop
        n_p = asset.n_part_clusters
        dv_c = asset.Wm_norm_T[:n_p] @ dv
        body.wave_vel += dv_c * 0.65

        imp = float(np.sum(asset.vert_mass * (w * (1.0 - glob_share) + glob_share)) * poke_speed)
        if body.b2 is not None:  # Body 2: a slap starts a pressure wave (server/body2.py)
            body2_mod.hit(body.b2, pt, poke_speed)
        if poke_speed > 5.0:
            self._trigger_mood_hit(body, imp, poke_speed)
            body.dazed_timer = max(body.dazed_timer, _impact_daze_s(body.preset, imp))
            self._set_body_state(body, STATE_DAZED)
        else:
            body.flinch_timer = max(body.flinch_timer, 0.35)
            self._trigger_mood_hit(body, imp, poke_speed)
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
            # True tap/slap peak force (~12 ms finger contact pulse)
            self._pending_push_records.append(
                (body.body_id, 0, imp, imp / 0.012, float(poke_speed), pt.copy(), imp_dir.copy())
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
        if sp > SAFETY_SPEED_MS:
            p_vel *= SAFETY_SPEED_MS / sp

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
        self._bat_angle = -0.35
        self._bat_omega_z = 0.0
        self._bat_prev_pos = None
        self._bat_vel_smooth[:] = 0.0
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
        if self._dragging_pin_slot is not None:
            pin = self._pins.get(self._dragging_pin_slot)
            if pin is not None:
                pin.being_dragged = False
            self._dragging_pin_slot = None
        self._dragging_pin_moved = False
        self._active_ray = None
        self._active_emitter_key = None
        self._pointer_pos = None
        self._pointer_vel[:] = 0.0
        self._pointer_speed = 0.0
        self._slap_plane_pt = None
        self._slap_prev = None
        self._pointer_buttons = 0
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

    def set_last_input_seq(self, seq: int) -> None:
        """Record highest applied protocol seq (INPUT or COMMAND) for ForceReport."""
        self._last_input_seq = max(self._last_input_seq, int(seq))

    def apply_input(
        self,
        inp: ValidatedInput,
        edges: ButtonEdges,
        pick_frame: PickFrame,
        *,
        allowed_tool: bool,
    ) -> None:
        asset = self._require_asset()
        self._last_input_seq = max(self._last_input_seq, int(inp.seq))

        # Cancel always terminates any active action with zero throw and no anchor (§3.1)
        if edges.cancel_pressed:
            if self._dragging_pin_slot is not None:
                self._pins.pop(self._dragging_pin_slot, None)
                self._dragging_pin_slot = None
                self._dragging_pin_moved = False
            self.on_client_disconnect()
            return

        tool = inp.tool
        self._pointer_buttons = int(inp.buttons)
        self._pointer_tool = int(tool)
        if self._dragging_pin_slot is not None and (tool != 2 or not edges.act_held):
            dpin = self._pins.get(self._dragging_pin_slot)
            if dpin is not None:
                dpin.being_dragged = False
            self._dragging_pin_slot = None
            self._dragging_pin_moved = False
        ptr_vel, ptr_speed = self._update_pointer_vel(inp)

        # Press edge (only when tool is unlocked & supported)
        if edges.act_pressed and allowed_tool:
            self._last_external_action_time = self._last_sim_time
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
                if self._bodies:
                    self._slap_plane_pt = self._bodies[0].cluster_centers[1].copy()
                else:
                    self._slap_plane_pt = np.array([0.0, 0.28, 0.0], dtype=np.float32)
                press_pt = self._drag_target(inp, self._slap_plane_pt)
                self._slap_prev = (self._last_sim_time, press_pt) if press_pt is not None else None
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
                has_explicit_pick = inp.pick_vertex != 0xFFFFFFFF
                ray_thresh = 0.048 if has_explicit_pick else 0.082
                pt_thresh = 0.052 if has_explicit_pick else 0.095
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
                    if d_pt < pt_thresh or d_ray < ray_thresh:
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
                            # under its own weight and limbs stretch smoothly out to the nail!
                            rest_anchor = asset.tet_verts[tet_v]
                            d2 = np.sum((asset.tet_verts - rest_anchor[None, :]) ** 2, axis=1)
                            is_limb = int(asset.surf_part[v]) in (3, 4, 5, 6)
                            nb_r = 0.095 if is_limb else 0.072
                            nb_sig = 0.062 if is_limb else 0.045
                            nb_idx = np.nonzero(d2 < (nb_r * nb_r))[0].astype(np.int32)
                            if len(nb_idx) == 0:
                                nb_idx = np.array([tet_v], dtype=np.int32)
                            nb_w = np.exp(-d2[nb_idx] / (nb_sig * nb_sig)).astype(np.float32)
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
                                being_dragged=True,
                            )
                            self._dragging_pin_slot = slot
                            self._dragging_pin_pick = pt.copy()
                            self._dragging_pin_moved = False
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
                            self._pending_push_records.append(
                                (
                                    body.body_id,
                                    0,
                                    0.45,
                                    0.45 / 0.012,
                                    1.8,
                                    nail_target.copy(),
                                    (-rd).copy(),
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
                            self._throw.on_press(pid, aim_pt)

            elif tool == 6:  # bat (weighted kinematic bat in hand, visible press to release, swings around grip)
                ref_b = (
                    self._bodies[0].cluster_centers[1]
                    if self._bodies
                    else np.array([0.0, 0.30, 0.0], dtype=np.float32)
                )
                tgt = self._drag_target(inp, ref_b)
                if tgt is not None:
                    self._bat_angle = -0.35
                    self._bat_omega_z = 0.0
                    self._bat_vel_smooth[:] = 0.0
                    init_q = np.array(
                        [0.0, 0.0, math.sin(self._bat_angle * 0.5), math.cos(self._bat_angle * 0.5)],
                        dtype=np.float32,
                    )
                    pid = self._spawn_prop(kind=3, pos=tgt, orient=init_q, held=True, kinematic=True)
                    if pid is not None:
                        self._bat_prop_id = pid
                        self._held_prop_id = pid
                        self._held_prop_pick = tgt.copy()
                        self._bat_prev_pos = tgt.copy()
                        self._held_prop_hist.clear()
                        self._held_prop_hist.append((self._last_sim_time, tgt.copy()))

            elif tool in (10, 11):  # fan (3) / vortex (4)
                tgt = self._drag_target(inp, np.array([0.0, 0.28, 0.0], dtype=np.float32))
                if tgt is not None:
                    mkind = MARKER_FAN if tool == 10 else MARKER_VORTEX
                    picked_key = None
                    for key, em in self._emitters.items():
                        if key[0] == mkind and float(np.linalg.norm(em.pos - tgt)) < 0.14:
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
                    # Exact shockwave impulse transferred to body (board issue 19 item 2)
                    dv_mags = np.linalg.norm(dv, axis=1)
                    imp_per_v = asset.vert_mass * dv_mags
                    imp_total = float(imp_per_v.sum())
                    if imp_total >= self._caps.impact_min:
                        imp_vec = (asset.vert_mass[:, None] * dv).sum(axis=0)
                        iv_n = float(np.linalg.norm(imp_vec))
                        if iv_n > 1e-5:
                            push_dir = (imp_vec / iv_n).astype(np.float32)
                        else:
                            push_dir = np.array([0.0, 1.0, 0.0], dtype=np.float32)
                        w_pos = ((b.pos * imp_per_v[:, None]).sum(axis=0) / imp_total).astype(np.float32)
                        v_eff = imp_total / max(1e-4, float(asset.total_mass))
                        self._pending_events.append(
                            EventRecord(
                                EV_IMPACT,
                                b.body_id,
                                soft_party(b.body_id, b.piece_id),
                                0,
                                (float(w_pos[0]), float(w_pos[1]), float(w_pos[2])),
                                (float(push_dir[0]), float(push_dir[1]), float(push_dir[2])),
                                imp_total,
                                float(v_eff),
                            )
                        )
                        self._pending_push_records.append(
                            (
                                b.body_id,
                                0,
                                imp_total,
                                imp_total / 0.010,  # 10 ms blast pulse peak force
                                float(v_eff),
                                w_pos,
                                push_dir,
                            )
                        )
                        self._trigger_mood_hit(b, imp_total, float(v_eff))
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

        # The path of a held Slap since the last input (also inside one tick)
        slap_cur: np.ndarray | None = None
        slap_seg: tuple[np.ndarray, np.ndarray, np.ndarray, float] | None = None
        if tool == 1 and self._slap_plane_pt is not None and (edges.act_held or edges.act_released):
            slap_cur = self._drag_target(inp, self._slap_plane_pt)
            slap_seg = self._slap_segment(slap_cur)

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
            elif (
                tool == 2
                and not edges.act_pressed
                and self._dragging_pin_slot is not None
                and self._dragging_pin_slot in self._pins
            ):
                pin = self._pins[self._dragging_pin_slot]
                tgt = self._drag_target(inp, self._dragging_pin_pick)
                if tgt is not None:
                    dt_tick = max(1.0 / self._caps.tick_hz, self._last_tick_dt)
                    delta = tgt - pin.target
                    dlen = float(np.linalg.norm(delta))
                    max_step = SAFETY_SPEED_MS * dt_tick  # no felt cap on the nail drag (docs/MVP.md)
                    if dlen > max_step:
                        delta = delta * (max_step / dlen)
                    if dlen > 0.008:
                        self._dragging_pin_moved = True
                    pin.target = (pin.target + delta).astype(np.float32)
                    if pin.body_id < len(self._bodies):
                        self._set_body_state(self._bodies[pin.body_id], STATE_HELD)
            elif tool == 1 and allowed_tool and max(ptr_speed, slap_seg[3] if slap_seg else 0.0) > 0.25:
                # Hold-and-swipe directional slap with Slap/Poke tool (works at slow, mid, and fast speeds!)
                if slap_seg is not None and slap_seg[3] > ptr_speed:
                    # The inputs came in one tick: the speed of the path, not of the tick
                    ptr_vel, ptr_speed = slap_seg[2], slap_seg[3]
                if (self._last_sim_time - self._last_poke_swipe_time) >= 0.11:
                    v, pt = self._pick_surface_vertex(inp, pick_frame)
                    if v is None and slap_seg is not None:
                        # The path of the pointer since the last input: a fast swipe that crossed Boop
                        v, pt = self._swept_slap_vertex(inp, pick_frame, slap_seg[0], slap_seg[1])
                    if v is None and self._bodies:
                        # Proximity fallback on Boop's plane, at the pointer now
                        b0 = self._bodies[0]
                        c0 = b0.cluster_centers[1] if len(b0.cluster_centers) > 1 else b0.pos.mean(axis=0)
                        tgt = self._drag_target(inp, c0)
                        if tgt is not None:
                            s_pos = b0.pos[asset.surf_vert_ids]
                            d2 = np.sum((s_pos - tgt[None, :]) ** 2, axis=1)
                            j_min = int(np.argmin(d2))
                            if float(d2[j_min]) < (0.11 * 0.11):
                                v = j_min
                                pt = s_pos[j_min].copy()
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
                    dt_tick = max(1.0 / self._caps.tick_hz, self._last_tick_dt)
                    if ps.kind == 3:
                        # Weighted bat tracking: follows finger with heft and swings barrel around grip!
                        self._bat_prev_pos = ps.pos.copy()
                        # Smooth weighted follow (critically damped feel, responsive on fast swings)
                        raw_delta = tgt - ps.pos
                        follow_alpha = 0.68
                        delta = raw_delta * np.float32(follow_alpha)
                        max_step = SAFETY_SPEED_MS * dt_tick  # no felt cap on the bat (docs/MVP.md)
                        dlen = float(np.linalg.norm(delta))
                        if dlen > max_step:
                            delta = delta * (max_step / dlen)
                        inst_vel = (delta / dt_tick).astype(np.float32)
                        self._bat_vel_smooth = (
                            self._bat_vel_smooth * np.float32(0.35) + inst_vel * np.float32(0.65)
                        ).astype(np.float32)
                        ps.vel = self._bat_vel_smooth.copy()
                        ps.pos = (ps.pos + delta).astype(np.float32)
                        # Swing barrel dynamically around the grip along the swing vector
                        svx = float(self._bat_vel_smooth[0])
                        svy = float(self._bat_vel_smooth[1])
                        sv_xy = math.hypot(svx, svy)
                        if sv_xy > 0.25:
                            # Barrel leads/leans into the swing arc around the grip
                            target_ang = math.atan2(svy, svx) - math.pi * 0.5
                            # Shortest angular error in [-pi, pi]
                            diff_a = math.atan2(
                                math.sin(target_ang - self._bat_angle),
                                math.cos(target_ang - self._bat_angle),
                            )
                            swing_gain = min(BAT_OMEGA_SAFETY, 6.0 + sv_xy * 2.2)
                            self._bat_omega_z = float(
                                max(-BAT_OMEGA_SAFETY, min(BAT_OMEGA_SAFETY, diff_a * swing_gain))
                            )
                        else:
                            # Gently relax back toward ready stance when held still
                            diff_a = math.atan2(
                                math.sin(-0.35 - self._bat_angle),
                                math.cos(-0.35 - self._bat_angle),
                            )
                            self._bat_omega_z = float(diff_a * 4.5)
                        self._bat_angle += self._bat_omega_z * dt_tick
                        ps.quat = np.array(
                            [0.0, 0.0, math.sin(self._bat_angle * 0.5), math.cos(self._bat_angle * 0.5)],
                            dtype=np.float32,
                        )
                        ps.omega = np.array([0.0, 0.0, self._bat_omega_z], dtype=np.float32)
                    else:
                        delta = tgt - ps.pos
                        max_step = SAFETY_SPEED_MS * dt_tick  # no felt cap on a held prop (docs/MVP.md)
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
                        if self._held_prop_max_drag < HOLD_RADIUS_M:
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
                        # No felt cap (docs/MVP.md; was a boost of 2.0): the pointer speed is held to the safety limit
                        self._fan_boost = max(self._fan_boost, 0.25 * min(SAFETY_SPEED_MS, ptr_speed))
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

        if tool == 1 and edges.act_held and slap_cur is not None:
            self._slap_prev = (self._last_sim_time, slap_cur)

        # Release edge
        if edges.act_released:
            if (
                tool == 1
                and allowed_tool
                and slap_seg is not None
                and slap_seg[3] > 0.25
                and (self._last_sim_time - self._last_poke_swipe_time) >= 0.11
            ):
                # The release ends the path of a swipe: the last move and the release can come
                # in one input, and a swipe that crossed Boop on that last stretch hits him.
                v, pt = self._swept_slap_vertex(inp, pick_frame, slap_seg[0], slap_seg[1])
                resolved = self._surf_index_to_body_tet(v) if v is not None else None
                if resolved is not None:
                    rd = np.asarray(inp.ray_dir, dtype=np.float32)
                    self._apply_poke_impulse(resolved[0], asset, pt, rd, slap_seg[2], slap_seg[3])
                    self._last_poke_swipe_time = self._last_sim_time
            self._slap_prev = None
            self._slap_plane_pt = None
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

            if self._dragging_pin_slot is not None:
                pin = self._pins.get(self._dragging_pin_slot)
                if pin is not None:
                    pin.target = self._snap_nail_target(pin.target)
                    pin.being_dragged = False
                    if pin.body_id < len(self._bodies):
                        b_pin = self._bodies[pin.body_id]
                        b_pin.vel[pin.tet_verts] *= np.float32(0.2)
                        self._set_body_state(b_pin, STATE_IDLE)
                    if self._dragging_pin_moved:
                        rd = np.asarray(inp.ray_dir, dtype=np.float32)
                        self._pending_events.append(
                            EventRecord(
                                EV_TOOL,
                                pin.body_id,
                                2,
                                0,
                                (float(pin.target[0]), float(pin.target[1]), float(pin.target[2])),
                                (float(-rd[0]), float(-rd[1]), float(-rd[2])),
                                0.85,
                                0.0,
                            )
                        )
                self._dragging_pin_slot = None
                self._dragging_pin_moved = False

            if self._bat_prop_id is not None:
                self._remove_prop(self._bat_prop_id)
            elif self._held_prop_id is not None and self._held_prop_id in self._props:
                ps = self._props[self._held_prop_id]
                ps.held = False
                rel_tgt = self._drag_target(inp, self._held_prop_pick)
                if rel_tgt is not None and not (
                    self._held_prop_spawn_fresh and self._held_prop_max_drag < HOLD_RADIUS_M
                ):
                    self._push_hist(self._held_prop_hist, self._last_sim_time, rel_tgt)
                drag_vel = self._compute_release_vel(self._held_prop_hist)
                drag_sp = float(np.linalg.norm(drag_vel))
                if (
                    self._held_prop_spawn_fresh
                    and self._held_prop_max_drag < HOLD_RADIUS_M
                    and drag_sp < 1.2
                ):
                    # Tap: fire at the aimed point on Boop. Still hold: a charged throw (prop_throw.py)
                    ps.vel = self._throw.release_vel(ps, self._held_prop_aim_pt)
                    v_sp = float(np.linalg.norm(ps.vel))
                    if v_sp > 0.5:
                        v_dir = ps.vel / v_sp
                        spin = np.cross(np.array([0.0, 1.0, 0.0], dtype=np.float32), v_dir)
                        ps.omega = (spin * 4.5).astype(np.float32)
                else:
                    ps.vel = drag_vel
                    if drag_sp > self._caps.speed_cap:
                        self._throw.fast_caps[int(ps.prop_id)] = min(SAFETY_SPEED_MS, drag_sp + 0.5)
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
        self._last_input_seq = 0
        self._last_frame = 0
        self._last_step_dt = 0.0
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

        if cmd in RANGE_COMMANDS:  # the Range (server/range_world.py, docs/PROTOCOL.md section 10)
            return self._range.apply(self, cmd, args)
        if cmd in BUILD_COMMANDS:  # the room builder (server/room_build.py, docs/PROTOCOL.md section 11)
            return self._build.apply(self, cmd, args)

        if cmd == "set_preset":
            pid = int(args["preset"])
            if pid not in self._caps.preset_ids:
                return CommandOutcome(ok=False, error="range")
            if "body" in args and args["body"] is not None:
                bid = int(args["body"])
                if not (0 <= bid < len(self._bodies)):
                    return CommandOutcome(ok=False, error="range")
                self._bodies[bid].preset = pid
                self._bodies[bid].plastic_F[:] = asset.eye_parts
                self._bodies[bid].plastic_active = False
                self._bodies[bid].plastic_engage = 0.0
                if self._bodies[bid].hurt is not None:
                    self._bodies[bid].hurt.dirty = True
                if bid == 0:
                    self._preset = pid
            else:
                self._preset = pid
                for b in self._bodies:
                    b.preset = pid
                    b.plastic_F[:] = asset.eye_parts
                    b.plastic_active = False
                    b.plastic_engage = 0.0
                    if b.hurt is not None:
                        b.hurt.dirty = True
            self._range.on_preset_changed(self)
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

        if cmd == "set_body2":
            self._body2_on = bool(args.get("on", True))
            for b in self._bodies:
                b.b2 = None
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "set_air":
            try:
                air = float(args.get("air", 1.0))
            except (TypeError, ValueError):
                return CommandOutcome(ok=False, error="range")
            if not (body2_mod.AIR_MIN <= air <= body2_mod.AIR_MAX) or not math.isfinite(air):
                return CommandOutcome(ok=False, error="range")
            self._air = air
            for b in self._bodies:
                if b.b2 is not None:
                    body2_mod.set_air(b.b2, air)
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)

        if cmd == "air_puff":  # the air key (server/body2_air.py): True while it is down
            body2_air.press(self._air_play, bool(args.get("on", False)) and self._range.pose_ok("air"))
            return CommandOutcome(ok=True)

        if cmd == "set_reflexes":
            self._reflexes_on = bool(args.get("on", True))
            if not self._reflexes_on:
                for b in self._bodies:
                    m = b.mood
                    m.brace_level = 0.0
                    m.cower_level = 0.0
                    m.curl_level = 0.0
                    m.scramble_level = 0.0
                    m.lean_level = 0.0
                    m.active_work_j = 0.0
                    if m.stun_timer <= 0.0:
                        m.reflex_mode = "idle"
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

        if cmd == "throw_prop":
            kind = int(args.get("kind", 0))
            if kind not in (0, 1, 2):
                return CommandOutcome(ok=False, error="range")
            pos_raw = args.get("pos")
            vel_raw = args.get("vel")
            if not isinstance(pos_raw, (list, tuple)) or len(pos_raw) != 3:
                return CommandOutcome(ok=False, error="range")
            if not isinstance(vel_raw, (list, tuple)) or len(vel_raw) != 3:
                return CommandOutcome(ok=False, error="range")
            pos_arr = np.asarray(pos_raw, dtype=np.float32)
            vel_arr = np.asarray(vel_raw, dtype=np.float32)
            if not (np.isfinite(pos_arr).all() and np.isfinite(vel_arr).all()):
                return CommandOutcome(ok=False, error="range")
            defaults = _PROP_DEFAULTS.get(kind, _PROP_DEFAULTS[0])
            r_base = float(defaults["size"][0]) if defaults["shape"] == "sphere" else max(
                float(s) for s in defaults["size"]
            )
            # The player's size (docs/PROTOCOL.md section 8.5): radius times the scale, mass
            # times its cube. 1 when the client sends none.
            size_raw = args.get("size", 1.0)
            if size_raw is None:
                size_raw = 1.0
            if isinstance(size_raw, bool) or not isinstance(size_raw, (int, float)) or not math.isfinite(
                float(size_raw)
            ) or float(size_raw) <= 0.0:
                return CommandOutcome(ok=False, error="range")
            scale = prop_scale_for_room(float(size_raw), r_base, self._room_min, self._room_max, kind)
            r_in = r_base * scale
            lo = self._room_min + np.float32(r_in + 0.005)
            hi = self._room_max - np.float32(r_in + 0.005)
            pos_clamped = np.minimum(np.maximum(pos_arr, lo), hi).astype(np.float32)
            # No felt cap (docs/MVP.md): a long pull goes far past the old full-charge speed
            max_sp = float(launch_speed(kind, 1.0))
            sp = float(np.linalg.norm(vel_arr))
            aim_raw = args.get("aim")
            if aim_raw is not None:
                if not isinstance(aim_raw, dict):
                    return CommandOutcome(ok=False, error="range")
                vel_arr = self._reaim_throw(vel_arr, aim_raw)
                sp = float(np.linalg.norm(vel_arr))
            if sp > SAFETY_SPEED_MS and sp > 1e-6:
                vel_arr = (vel_arr * (SAFETY_SPEED_MS / sp)).astype(np.float32)
                sp = SAFETY_SPEED_MS
            if scale == 1.0:
                pid = self._spawn_prop(kind=kind, pos=pos_clamped, vel=vel_arr, held=False, kinematic=False)
            else:
                pid = self._spawn_prop(
                    kind=kind,
                    pos=pos_clamped,
                    vel=vel_arr,
                    held=False,
                    kinematic=False,
                    size=[float(v) * scale for v in defaults["size"]],
                    round_r=float(defaults["round"]) * scale,
                    mass=float(defaults["mass"]) * scale**3,
                )
            if pid is None:
                return CommandOutcome(ok=False, error="range")
            ps = self._props[pid]
            if sp > self._caps.speed_cap:
                self._throw.fast_caps[int(pid)] = min(SAFETY_SPEED_MS, sp + 0.5)
            if sp > 0.5:
                v_dir = vel_arr / sp
                spin_axis = np.cross(np.array([0.0, 1.0, 0.0], dtype=np.float32), v_dir)
                sn = float(np.linalg.norm(spin_axis))
                if sn > 1e-3:
                    ps.omega = (spin_axis / sn) * np.float32(min(18.0, sp * 1.1))
            v0_sp = float(launch_speed(kind, 0.0))
            charge_est = max(0.0, min(1.0, (sp - v0_sp) / max(1e-3, max_sp - v0_sp)))
            self._throw.last_throw = {
                "prop": int(pid),
                "kind": int(kind),
                "charge": float(charge_est),
                "hold_s": 0.0,
                "speed": float(sp),
                "start": pos_clamped.copy(),
                "vel": vel_arr.copy(),
            }
            self._last_external_action_time = self._last_sim_time
            tool_for_kind = {0: 3, 1: 4, 2: 5}[kind]
            v_norm = (vel_arr / max(1e-5, sp)).astype(np.float32)
            self._pending_events.append(
                EventRecord(
                    EV_TOOL,
                    0xFF,
                    tool_for_kind,
                    0,
                    (float(pos_clamped[0]), float(pos_clamped[1]), float(pos_clamped[2])),
                    (float(v_norm[0]), float(v_norm[1]), float(v_norm[2])),
                    min(1.0, sp / max(1.0, max_sp)),
                    float(sp),
                )
            )
            self._scene_dirty = True
            return CommandOutcome(
                ok=True, result={"prop": int(pid), "speed": float(sp), "size": float(scale)}, scene_changed=True
            )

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
            if bid == 0:
                self._range.act_placed()
            R = _quat_to_mat3(orient_arg)
            p_world = np.asarray(pos_arg, dtype=np.float32)
            v_world = np.asarray(vel_arg, dtype=np.float32)
            sp = float(np.linalg.norm(v_world))
            cap_t = self._range.test_speed_cap(SAFETY_SPEED_MS)
            if sp > cap_t:
                v_world = v_world * (cap_t / sp)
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
            b.plastic_active = False
            b.plastic_engage = 0.0
            b.core_rot = R.copy()
            b.core_vel = v_world.copy()
            b.core_speed = float(np.linalg.norm(v_world))
            b.dazed_timer = 0.0
            b.flinch_timer = 0.0
            b.mood.stun_timer = 0.0
            b.mood.post_stun_wait = 0.0
            b.mood.brace_level = 0.0
            b.mood.cower_level = 0.0
            b.mood.curl_level = 0.0
            b.mood.scramble_level = 0.0
            b.mood.scramble_time = 0.0
            b.mood.lean_level = 0.0
            b.mood.active_work_j = 0.0
            b.mood.hit_flight = False
            b.mood.ground_time = 0.0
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
            cap_t = self._range.test_speed_cap(SAFETY_SPEED_MS)
            if sp > cap_t:
                v = v * (cap_t / sp)
            self._bodies[bid].vel[:] = v[None, :]
            self._bodies[bid].dazed_timer = max(self._bodies[bid].dazed_timer, 0.4)
            self._last_external_action_time = self._last_sim_time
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
    # Body reflexes & mood (CPU stand-in; bounded-power active goal shapes)
    # ------------------------------------------------------------------

    def _trigger_mood_hit(
        self,
        body: _SoftBody,
        impulse: float,
        rel_speed: float,
        *,
        is_floor: bool = False,
    ) -> None:
        """Update BoopMood on an impact: raise fear, lower trust, and trigger limp stun on hard hits."""
        m = body.mood
        if impulse < 0.25 and rel_speed < 1.2:
            return
        if is_floor and (rel_speed < 2.2 or impulse < 1.5):
            return
        m.calm_time = 0.0
        fear_inc = min(0.45, impulse * 0.10 + max(0.0, rel_speed - 1.5) * 0.03)
        # Prevent chained wall/floor bounces from a single hit from crossing the 0.70 prolonged-curl
        # threshold; explicit high fear (> 0.70) or pointer threat still engages prolonged curl.
        if m.fear <= 0.70:
            m.fear = min(0.66, m.fear + fear_inc * (0.35 if m.stun_timer > 0.0 else 1.0))
        else:
            m.fear = min(1.0, m.fear + fear_inc)
        m.trust = max(0.0, m.trust - min(0.35, impulse * 0.075))
        # Hard hit -> instant limp release (zero active work for stun window)
        hard_hit = (impulse >= 6.0 and rel_speed >= 2.2) if is_floor else (impulse >= 2.5 or rel_speed >= 3.2)
        if hard_hit:
            # One flight, one stun: a floor landing of a hard hit's own flight is part of that hit, also
            # after its stun is over. Rubber's short stun (0.22 s) ends in mid-air. A new stun on the
            # landing made him go limp just as he landed half upright, so he fell over and got up late.
            if m.stun_timer <= 0.0 and self._is_flight_landing(body, rel_speed, is_floor):
                return
            m.hit_flight = True
            m.ground_time = 0.0
            stun_cap = _PRESET_PARAMS[body.preset]["stun_cap_s"]
            stun_raw = _compute_stun_duration(impulse)
            # Material resilience caps peak stun (Rubber snaps back fast, Dough stays down longer)
            # while keeping moderate hits realistic and Gummy (cap 2.50) identical to baseline.
            stun_s = min(stun_cap, stun_raw * (stun_cap / 2.50) if stun_cap > 2.50 else stun_raw)
            # Secondary floor landings during an active stun do not endlessly reset stun timer
            if not (is_floor and m.stun_timer > 0.0 and rel_speed < 7.0):
                m.stun_timer = max(m.stun_timer, stun_s)
                body.dazed_timer = max(body.dazed_timer, stun_s)
            m.post_stun_wait = 0.0
            m.brace_level = 0.0
            m.cower_level = 0.0
            m.curl_level = 0.0
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = 0.0
            m.reflex_mode = "stunned"

    @staticmethod
    def _is_flight_landing(body: _SoftBody, rel_speed: float, is_floor: bool) -> bool:
        """A floor landing below 7 m/s while a hard hit's flight is on: part of that hit, never a new stun or daze."""
        return is_floor and rel_speed < 7.0 and body.mood.hit_flight

    def _update_body_mood_and_reflexes(
        self,
        body: _SoftBody,
        asset: _BoopAsset,
        dt_tick: float,
        sim_time: float,
        grav_mag: float,
        up_vec: np.ndarray,
    ) -> None:
        """Sense pointer, incoming props/walls, floor orientation and update BoopMood (once/tick)."""
        m = body.mood
        m.active_work_j = 0.0
        grabbed = self._grab is not None and self._grab.body_id == body.body_id

        # A hard hit's flight ends after FLIGHT_GROUND_S on a support without a break, or in the hand
        if body.touching_support:
            m.ground_time += dt_tick
            if m.ground_time >= FLIGHT_GROUND_S:
                m.hit_flight = False
        else:
            m.ground_time = 0.0
        if grabbed:
            m.hit_flight = False

        was_stunned = m.stun_timer > 0.0
        if (not was_stunned) and body.dazed_timer > m.stun_timer:
            m.stun_timer = body.dazed_timer
            was_stunned = m.stun_timer > 0.0
        if m.stun_timer > 0.0:
            m.stun_timer = max(0.0, m.stun_timer - dt_tick)
            if m.stun_timer <= 0.0 and was_stunned:
                # Seeded, deterministic post-stun wait (0.30..0.80 s on Gummy, scaled by material resilience)
                wait_scale = _PRESET_PARAMS[body.preset]["wait_scale"]
                m.post_stun_wait = float(self._rng.uniform(0.30, 0.80)) * wait_scale

        if was_stunned or m.stun_timer > 0.0:
            m.brace_level = 0.0
            m.cower_level = 0.0
            m.curl_level = 0.0
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = 0.0
            m.reflex_mode = "stunned"
            return

        drag_nailed = (
            self._dragging_pin_slot is not None
            and self._dragging_pin_slot in self._pins
            and self._pins[self._dragging_pin_slot].body_id == body.body_id
        )
        if (
            (not self._reflexes_on)
            or (not self._pose_on)
            or grabbed
            or drag_nailed
            or body.state == STATE_FROZEN
            or (body.hurt is not None and (body.hurt.ko or body.hurt.has_broken_leg))
        ):
            m.brace_level = 0.0
            m.cower_level = 0.0
            m.curl_level = 0.0
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = 0.0
            m.post_stun_wait = 0.0
            # Gentle grab still builds trust softly
            if grabbed and body.core_speed < 0.35 and body.tear_progress < 0.25 and dt_tick > 0.0:
                m.trust = min(1.0, m.trust + 0.14 * dt_tick)
                m.fear = max(0.0, m.fear - 0.18 * dt_tick)
            m.reflex_mode = "idle"
            return

        # Post-stun recovery pause: stay calmly on the floor before starting the scramble
        if m.post_stun_wait > 0.0:
            m.post_stun_wait = max(0.0, m.post_stun_wait - dt_tick)
            m.brace_level = 0.0
            m.cower_level = 0.0
            m.curl_level = 0.0
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = 0.0
            m.reflex_mode = "idle"
            return

        # 1. Floor orientation check (lying flat vs upright) with scramble completion hysteresis
        head_c = body.cluster_centers[0]
        com_c = body.cluster_centers[2]  # belly/core center (already cached, zero matmul!)
        up_dot = float(np.dot(body.core_rot[:, 1], up_vec))
        y_min = float(body.pos[:, 1].min())
        y_max = float(body.pos[:, 1].max())
        m.last_y_min = y_min
        m.last_y_max = y_max
        body_h = y_max - y_min
        floor_clearance = (y_min - body.support_y) if up_vec[1] > 0.5 else (float(self._room_max[1]) - y_max)
        on_floor = (grav_mag >= 2.0) and (body.touching_support or floor_clearance < 0.045)
        is_lying = on_floor and (up_dot < 0.72 or (body_h < 0.275 and up_dot < 0.86))
        continuing_scramble = (
            on_floor
            and m.scramble_level > 0.15
            and m.scramble_time < 2.15
            and (up_dot < 0.92 or (body_h < 0.355 and up_dot < 0.96))
        )

        # 2. Pointer threat (cower), closeness (curl), and slow gentle touch (trust/lean)
        cower_tgt = 0.0
        lean_tgt = 0.0
        d_ptr = 10.0
        v_close_ptr = 0.0
        if self._pointer_pos is not None:
            ptr_p = self._pointer_pos
            ptr_v = self._pointer_vel
            r_head = ptr_p - head_c
            d_head = float(np.linalg.norm(r_head))
            r_com = ptr_p - com_c
            d_com = float(np.linalg.norm(r_com))
            d_ptr = min(d_head, d_com)

            u_h = r_head / max(1e-4, d_head)
            u_c = r_com / max(1e-4, d_com)
            rv = ptr_v - body.core_vel
            v_close_ptr = max(-float(np.dot(rv, u_h)), -float(np.dot(rv, u_c)))

            if v_close_ptr > 0.45 and d_ptr < 0.95:
                speed_drive = min(1.0, (v_close_ptr - 0.30) / 1.8)
                dist_drive = max(0.35, min(1.0, 1.0 - (d_ptr - 0.12) / 0.90))
                fear_scale = 0.80 + 0.38 * m.fear
                cower_tgt = min(1.0, speed_drive * dist_drive * fear_scale)
                if dt_tick > 0.0:
                    m.fear = min(1.0, m.fear + 0.70 * cower_tgt * dt_tick)
                m.calm_time = 0.0
            if m.fear > 0.45 and d_ptr < 0.42 and not is_lying:
                cower_tgt = max(cower_tgt, min(0.85, (m.fear - 0.35) * (1.0 - d_ptr / 0.48) * 1.4))

            # High trust weakens cower smoothly down to 30% while keeping gentle-touch lean
            trust_cower_scale = 1.0 - 0.70 * max(0.0, min(1.0, (m.trust - 0.55) / 0.45))
            cower_tgt *= trust_cower_scale

            if cower_tgt > 0.02:
                away = head_c - ptr_p
                away_h = away - float(np.dot(away, up_vec)) * up_vec
                an = float(np.linalg.norm(away_h))
                if an > 1e-4:
                    m.cower_dir = (away_h / an).astype(np.float32)
                else:
                    m.cower_dir = (-body.core_rot[:, 2]).astype(np.float32)

            # Slow gentle touch builds trust and triggers relaxed lean toward hand
            is_gentle = (
                d_ptr < 0.36
                and self._pointer_speed < 0.95
                and v_close_ptr < 0.55
                and self._pointer_tool in (0, 1)
                and not is_lying
            )
            if is_gentle and dt_tick > 0.0:
                m.trust = min(1.0, m.trust + 0.16 * dt_tick)
                m.fear = max(0.0, m.fear - 0.22 * dt_tick)
                if m.trust > 0.60:
                    lean_tgt = min(1.0, (m.trust - 0.55) / 0.35) * max(0.25, 1.0 - d_ptr / 0.42)
                    to_ptr = ptr_p - head_c
                    to_h = to_ptr - float(np.dot(to_ptr, up_vec)) * up_vec
                    tn = float(np.linalg.norm(to_h))
                    if tn > 1e-4:
                        m.lean_dir = (to_h / tn).astype(np.float32)
                    else:
                        m.lean_dir = body.core_rot[:, 2].copy()

        # 3. Pre-impact brace: short co-contraction when a prop is on a closing course
        brace_tgt = 0.0
        for ps in self._props.values():
            rp = ps.pos - com_c
            dp = float(np.linalg.norm(rp))
            if 1e-4 < dp < 1.30:
                rel_v = ps.vel - body.core_vel
                v_cl = -float(np.dot(rel_v, rp / dp))
                if v_cl > 1.2:
                    v2 = float(np.dot(rel_v, rel_v))
                    t_cpa = max(0.0, -float(np.dot(rp, rel_v)) / max(1e-4, v2))
                    miss = float(np.linalg.norm(rp + t_cpa * rel_v))
                    p_rad = ps.bounding_radius()
                    surf_d = max(0.01, dp - (p_rad + 0.16))
                    tti = surf_d / v_cl
                    if miss < (p_rad + 0.26) and tti < 0.34:
                        brace_tgt = max(brace_tgt, min(1.0, max(0.55, 1.0 - tti / 0.34)))
                        m.calm_time = 0.0

        # 4. Floor scramble (pointer far & calm enough) vs fetal curl (pointer close OR high fear > 0.7)
        has_nails = any(p.body_id == body.body_id and p.breakable for p in self._pins.values())
        curl_tgt = 0.0
        scramble_tgt = 0.0
        ptr_close = self._pointer_pos is not None and d_ptr < 0.45
        stay_curled = (
            on_floor
            and m.curl_level > 0.25
            and (ptr_close or m.fear > 0.62)
            and not has_nails
        )
        high_fear_curl = m.fear > 0.70 or (stay_curled and m.fear > 0.62)
        # A hard hit's landing is not absorbed yet: no new floor get-up starts. Its stage schedule starts
        # from lying, and a springy landing (Rubber) pops him up ahead of it, so it pulled him back down.
        # Half upright after the rebound, the standing balance takes him instead.
        landing = m.hit_flight and m.scramble_time <= 0.0 and body.core_speed >= SCRAMBLE_START_SPEED
        if has_nails:
            pass
        elif is_lying or stay_curled or continuing_scramble:
            if ptr_close:
                curl_tgt = min(1.0, max(0.88, 1.0 - max(0.0, d_ptr - 0.30) / 0.20))
            elif high_fear_curl:
                curl_tgt = min(1.0, max(0.84, m.fear))
            elif (is_lying or continuing_scramble) and d_ptr > 0.50 and not landing:
                scramble_tgt = 1.0
        elif self._pointer_pos is not None and d_ptr < 0.30 and m.fear > 0.55 and cower_tgt < 0.35:
            curl_tgt = min(0.85, 0.45 + 0.5 * m.fear)

        # 5. Calm decay of fear (even while curled from high fear when pointer is far!) & trust recovery
        if dt_tick > 0.0:
            if cower_tgt < 0.05 and brace_tgt < 0.05 and (not ptr_close):
                m.calm_time += dt_tick
            if m.calm_time > 1.2:
                m.fear = max(0.05, m.fear * math.exp(-dt_tick / 7.5))
            if m.calm_time > 3.0 and m.trust < 0.62:
                m.trust = min(0.62, m.trust + 0.025 * dt_tick)

        # 6. Smooth priority envelopes (fast attack, clean decay back to rest)
        def _ramp(cur: float, tgt: float, tau_up: float, tau_dn: float) -> float:
            if dt_tick <= 0.0:
                return cur
            tau = tau_up if tgt > cur else tau_dn
            val = tgt + (cur - tgt) * math.exp(-dt_tick / max(1e-4, tau))
            return 0.0 if (tgt <= 0.0 and val < 0.005) else val

        if brace_tgt > 0.1:
            m.brace_level = _ramp(m.brace_level, brace_tgt, 0.020, 0.14)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.05, 0.12)
            m.curl_level = _ramp(m.curl_level, 0.0, 0.08, 0.15)
            m.scramble_level = _ramp(m.scramble_level, 0.0, 0.08, 0.12)
            m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, 0.0, 0.10, 0.10)
            m.reflex_mode = "brace"
        elif curl_tgt > 0.05 and (is_lying or stay_curled):
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.04, 0.18)
            m.curl_level = _ramp(m.curl_level, curl_tgt, 0.075, 0.24)
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, 0.0, 0.10, 0.15)
            m.reflex_mode = "curl"
        elif cower_tgt > 0.05:
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, cower_tgt, 0.030, 0.28)
            m.curl_level = _ramp(m.curl_level, 0.0, 0.08, 0.20)
            m.scramble_level = _ramp(m.scramble_level, 0.0, 0.08, 0.18)
            m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, 0.0, 0.10, 0.12)
            m.reflex_mode = "cower"
        elif curl_tgt > 0.05:
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.04, 0.20)
            m.curl_level = _ramp(m.curl_level, curl_tgt, 0.075, 0.24)
            m.scramble_level = 0.0
            m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, 0.0, 0.10, 0.15)
            m.reflex_mode = "curl"
        elif scramble_tgt > 0.05:
            if m.scramble_time <= 0.0:
                m.scramble_start_theta = math.acos(max(-1.0, min(1.0, up_dot)))
            m.scramble_time += max(0.0, dt_tick)
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.04, 0.20)
            m.curl_level = _ramp(m.curl_level, 0.0, 0.08, 0.18)
            m.scramble_level = _ramp(m.scramble_level, scramble_tgt, 0.09, 0.22)
            m.lean_level = _ramp(m.lean_level, 0.0, 0.10, 0.15)
            m.reflex_mode = "scramble"
        elif lean_tgt > 0.05:
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.04, 0.22)
            m.curl_level = _ramp(m.curl_level, 0.0, 0.08, 0.22)
            m.scramble_level = _ramp(m.scramble_level, 0.0, 0.09, 0.20)
            m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, lean_tgt, 0.16, 0.25)
            m.reflex_mode = "affectionate"
        else:
            m.brace_level = _ramp(m.brace_level, 0.0, 0.02, 0.12)
            m.cower_level = _ramp(m.cower_level, 0.0, 0.04, 0.22)
            m.curl_level = _ramp(m.curl_level, 0.0, 0.08, 0.22)
            m.scramble_level = _ramp(m.scramble_level, 0.0, 0.09, 0.20)
            if m.scramble_level <= 0.005:
                m.scramble_time = 0.0
            m.lean_level = _ramp(m.lean_level, 0.0, 0.16, 0.22)
            m.reflex_mode = "idle"

        # Deterministic rate-limited SCENE publication when mood or mode shifts
        if (
            (sim_time - m.last_pub_time) >= 0.25
            and (
                m.reflex_mode != m.last_pub_mode
                or abs(m.fear - m.last_pub_fear) >= 0.05
                or abs(m.trust - m.last_pub_trust) >= 0.05
            )
        ):
            m.last_pub_fear = m.fear
            m.last_pub_trust = m.trust
            m.last_pub_mode = m.reflex_mode
            m.last_pub_time = sim_time
            self._scene_dirty = True

    def _apply_body_reflexes(
        self,
        body: _SoftBody,
        asset: _BoopAsset,
        dt: float,
        sim_time: float,
        up_vec: np.ndarray,
        centers: np.ndarray,
        prev_centers: np.ndarray,
        R: np.ndarray,
        M: np.ndarray,
        c_goal: np.ndarray,
        k_base: float,
        grabbed: bool,
    ) -> tuple[np.ndarray, float, float]:
        """Apply bounded-power active goal-shape reflexes to cluster targets ``c_goal`` and ``M``.

        Returns ``(c_goal_out, stiff_mul, pose_suppress)``.
        Guarantees exact ``0.0 J`` active work when stunned, waiting post-stun, grabbed, frozen, or reflexes off.
        """
        m = body.mood
        if m.stun_timer > 0.0:
            # Limp release after hard hit: exact 0.0 J active work, softened body
            return c_goal, 0.78, 1.0
        drag_nailed = (
            self._dragging_pin_slot is not None
            and self._dragging_pin_slot in self._pins
            and self._pins[self._dragging_pin_slot].body_id == body.body_id
        )
        if (
            (not self._reflexes_on)
            or (not self._pose_on)
            or grabbed
            or drag_nailed
            or body.state == STATE_FROZEN
            or (body.hurt is not None and (body.hurt.ko or body.hurt.has_broken_leg))
        ):
            return c_goal, 1.0, 0.0
        if m.post_stun_wait > 0.0:
            # Post-stun pause on the floor before effortful scramble begins: exact 0.0 J active work
            return c_goal, 0.90, 1.0

        b_lv = m.brace_level
        c_lv = m.cower_level
        k_lv = m.curl_level
        s_lv = m.scramble_level
        ln_lv = m.lean_level
        up_dot_now = float(np.dot(R[1, :, 1], up_vec))
        if b_lv <= 0.005 and c_lv <= 0.005 and k_lv <= 0.005 and s_lv <= 0.005 and ln_lv <= 0.005:
            # While lying on the floor with reflexes ON, do not let step-5 pose_goal snap Boop upright
            if body.touching_support and up_dot_now < 0.78:
                return c_goal, 1.0, 1.0
            return c_goal, 1.0, 0.0

        n_p = asset.n_part_clusters
        cm = asset.cluster_mass
        cm_sum = float(asset.total_mass)
        dc = np.zeros((n_p, 3), dtype=np.float32)
        dM_parts = np.zeros((n_p, 3, 3), dtype=np.float32)
        dM_global = np.zeros((3, 3), dtype=np.float32)
        stiff_mul = 1.0
        pose_suppress = 0.0
        p_max_w = 30.0

        # A. Pre-impact Brace: moderate co-contraction stiffening + arms tucked + chin tuck
        # Tuned for +15% to +60% peak contact force boost (visible anticipation, not a pay trick).
        if b_lv > 0.005:
            p_max_w = max(p_max_w, 35.0)
            stiff_mul = 1.0 + 0.22 * b_lv
            chest = 0.5 * (c_goal[0] + c_goal[1])
            dc_brace = np.zeros((n_p, 3), dtype=np.float32)
            dc_brace[0] -= up_vec * np.float32(0.012 * b_lv)
            dc_brace[1] -= up_vec * np.float32(0.006 * b_lv)
            for arm_c, pull_f in ((4, 0.14), (5, 0.24), (6, 0.14), (7, 0.24)):
                dc_brace[arm_c] += (chest - c_goal[arm_c]) * np.float32(pull_f * b_lv) + up_vec * np.float32(0.014 * b_lv)
            # Zero net horizontal/upward impulse from brace posture
            dc_brace -= ((cm @ dc_brace) / cm_sum)[None, :]
            dc += dc_brace
            pose_suppress = max(pose_suppress, 0.55 * b_lv)

        # B. Pointer Fear / Cower in place (NOT a dodge):
        # Upper body ducks & leans away ~35-55 mm from an upright pelvis frame while feet stay planted (<15 mm)
        # and body COM barely shifts (<25 mm), zero net horizontal/upward reflex thrust.
        if c_lv > 0.005:
            p_max_w = min(p_max_w, 18.0) if b_lv <= 0.005 else p_max_w
            away = m.cower_dir
            R_up0 = _rotation_align_up(R[3], up_vec)
            pelv_c = c_goal[3]
            rest_pelv = asset.cluster_rest_centers[3]
            c_neut = pelv_c[None, :] + (asset.cluster_rest_centers - rest_pelv[None, :]) @ R_up0.T
            dc_cow = np.zeros((n_p, 3), dtype=np.float32)
            tgt_head = c_neut[0] + away * np.float32(0.056 * c_lv) - up_vec * np.float32(0.022 * c_lv)
            tgt_utorso = c_neut[1] + away * np.float32(0.024 * c_lv) - up_vec * np.float32(0.010 * c_lv)
            tgt_belly = c_neut[2] + away * np.float32(0.004 * c_lv) - up_vec * np.float32(0.004 * c_lv)
            dc_cow[0] = (tgt_head - c_goal[0]) * np.float32(0.55)
            dc_cow[1] = (tgt_utorso - c_goal[1]) * np.float32(0.45)
            dc_cow[2] = (tgt_belly - c_goal[2]) * np.float32(0.35)
            # Pelvis counter-anchors the lean slightly; feet press straight down into floor (zero horizontal push)
            dc_cow[3] = -away * np.float32(0.006 * c_lv) - up_vec * np.float32(0.006 * c_lv)
            # Hands come up slightly to guard face
            shield_pt = tgt_head - away * np.float32(0.055) + up_vec * np.float32(0.012)
            for arm_c, pull_f in ((4, 0.35), (5, 0.60), (6, 0.35), (7, 0.60)):
                tgt_arm = c_neut[arm_c] + (shield_pt - c_neut[arm_c]) * np.float32(pull_f * c_lv) + up_vec * np.float32(0.022 * c_lv)
                dc_cow[arm_c] = (tgt_arm - c_goal[arm_c]) * np.float32(0.48)
            # Balance horizontal impulse across upper body + pelvis (clusters 0..7) so legs/feet (8,9) stay planted!
            upper_sl = slice(0, 8)
            cm_u = cm[upper_sl]
            dc_u_v = (dc_cow[upper_sl] @ up_vec)[:, None] * up_vec[None, :]
            dc_u_h = dc_cow[upper_sl] - dc_u_v
            mean_uh = (cm_u @ dc_u_h) / float(cm_u.sum())
            dc_cow[upper_sl] -= mean_uh[None, :]
            dc_cow[8] = -up_vec * np.float32(0.012 * c_lv)
            dc_cow[9] = -up_vec * np.float32(0.012 * c_lv)
            mean_v = float(np.dot(cm @ dc_cow, up_vec)) / cm_sum
            if mean_v > 0.0:
                dc_cow -= (up_vec * np.float32(mean_v))[None, :]
            dc += dc_cow
            tilt_axis = np.cross(up_vec, away)
            R_tilt = _rodrigues_rot(tilt_axis, 0.18 * c_lv)
            dM_parts[0] += (R_tilt @ R_up0 - M[0]) * np.float32(0.35)
            dM_parts[1] += (R_tilt @ R_up0 - M[1]) * np.float32(0.22)
            pose_suppress = max(pose_suppress, 0.65 * c_lv)

        # C. Floor Fetal Curl & Face Cover: fold head, knees, and arms cleanly around the belly
        # WITHOUT deflating flesh volume (det(M) preserved; zero volume-crushing scale on M!).
        # Strictly zero-net-force internal posture around the true COM so curling stays planted in place!
        if k_lv > 0.005:
            p_max_w = max(p_max_w, 30.0)
            cc = centers[n_p]  # true mass-weighted COM
            fwd_b = body.core_rot[:, 2]
            belly_front = cc + fwd_b * np.float32(0.055)
            dc_curl = np.zeros((n_p, 3), dtype=np.float32)
            dc_curl[0] = (belly_front - c_goal[0]) * np.float32(0.40 * k_lv)
            dc_curl[1] = (cc - c_goal[1]) * np.float32(0.14 * k_lv)
            dc_curl[3] = (cc - c_goal[3]) * np.float32(0.16 * k_lv)
            dc_curl[8] = (belly_front - c_goal[8]) * np.float32(0.46 * k_lv)
            dc_curl[9] = (belly_front - c_goal[9]) * np.float32(0.46 * k_lv)
            face_cover = (
                c_goal[0] * np.float32(0.45)
                + belly_front * np.float32(0.55)
                + fwd_b * np.float32(0.03)
            )
            dc_curl[4] = (face_cover - c_goal[4]) * np.float32(0.48 * k_lv)
            dc_curl[5] = (face_cover - c_goal[5]) * np.float32(0.68 * k_lv)
            dc_curl[6] = (face_cover - c_goal[6]) * np.float32(0.48 * k_lv)
            dc_curl[7] = (face_cover - c_goal[7]) * np.float32(0.68 * k_lv)
            dc_curl -= ((cm @ dc_curl) / cm_sum)[None, :]
            dc += dc_curl
            pose_suppress = 1.0

        # D. Effortful Floor Scramble (4-stage biomechanical righting over ~1.8-2.3 s, zero hop):
        # Stage 1 (0.00-0.55 s): arms press into floor & rock shoulders off mat
        # Stage 2 (0.55-1.35 s): torso lifts & head rises steadily (crosses 60% height around ~1.1-1.5 s)
        # Stage 3 (1.35-2.10 s): legs tuck under pelvis & stand up (peak COM vy < 1.0 m/s, min_y < 10 mm)
        # Stage 4 (>2.10 s): smooth handoff to standing balance with subtle settling wobble
        if s_lv > 0.005:
            p_max_w = min(p_max_w, 18.0) if (b_lv <= 0.005 and c_lv <= 0.005 and k_lv <= 0.005) else p_max_w
            # Calm get-up takes an unhurried ~0.9-1.8 s; post-hit get-up (elevated fear) has brisker adrenaline tempo
            scr_tempo = 1.0 + 0.60 * max(0.0, min(1.0, (m.fear - 0.25) / 0.35))
            t_s = m.scramble_time * scr_tempo
            R_up = _rotation_align_up(R[1], up_vec)
            # Compute smooth target tilt schedule theta_goal(t_s) from initial lying angle toward 0
            theta_cur = math.acos(max(-1.0, min(1.0, up_dot_now)))
            theta0 = max(0.35, m.scramble_start_theta)

            def _sstep(t: float, t0: float, t1: float) -> float:
                u = max(0.0, min(1.0, (t - t0) / max(1e-4, t1 - t0)))
                return u * u * (3.0 - 2.0 * u)

            s1 = _sstep(t_s, 0.00, 0.62)   # arms push & head peeks up
            s2 = _sstep(t_s, 0.56, 1.32)   # torso & head lift
            s3 = _sstep(t_s, 1.18, 1.80)   # legs tuck & stand
            # Progress alpha: calm get-up crosses 60% standing height in ~0.90-1.15 s; post-hit is brisker
            alpha_rot = 0.14 * s1 + 0.50 * s2 + 0.36 * s3
            theta_tgt = theta0 * max(0.0, 1.0 - alpha_rot)
            # Build intermediate rotation R_stage rotated by (theta_cur - theta_tgt) toward R_up
            # Avoid 180-deg gimbal stall when Boop lands upside down by falling back to local right axis.
            r1x, r1y, r1z = float(R[1, 0, 1]), float(R[1, 1, 1]), float(R[1, 2, 1])
            ux, uy, uz = float(up_vec[0]), float(up_vec[1]), float(up_vec[2])
            ax_x = r1y * uz - r1z * uy
            ax_y = r1z * ux - r1x * uz
            ax_z = r1x * uy - r1y * ux
            ax_n = math.sqrt(ax_x * ax_x + ax_y * ax_y + ax_z * ax_z)
            if ax_n < 0.20 and up_dot_now < -0.5:
                ax_x, ax_y, ax_z = float(R[1, 0, 0]), float(R[1, 1, 0]), float(R[1, 2, 0])
                ax_n = math.sqrt(ax_x * ax_x + ax_y * ax_y + ax_z * ax_z)
            d_cap = 0.62 if theta_cur > 1.85 else 0.38
            d_theta = max(-0.25, min(d_cap, theta_cur - theta_tgt))
            if ax_n > 1e-4:
                inv_ax = 1.0 / ax_n
                R_stage = _rodrigues_rot(
                    np.array([ax_x * inv_ax, ax_y * inv_ax, ax_z * inv_ax], dtype=np.float32), d_theta
                ) @ R[1]
            else:
                R_stage = R_up
            # Gently roll yaw toward camera (+Z) mid-lift (capped <= 0.08 rad ahead, fades to 0 as feet plant
            # so Boop never builds sideways spin momentum at scramble handoff!)
            yaw_env = s2 * (1.0 - 0.90 * s3)
            if yaw_env > 0.08:
                R_stage = _rotation_align_up(R_stage, R_stage[:, 1], face_blend=0.09 * yaw_env)

            # Grounded pivot: stays anchored to floor contact, climbs only as fast as the stage schedule
            pivot = centers[n_p].copy()
            y_min_now = m.last_y_min
            y_max_now = m.last_y_max
            vy_com_now = float(body.core_vel[1]) if up_vec[1] > 0.5 else float(-body.core_vel[1])
            rest_y = float(asset.rest_com[1])
            # Desired COM height ramps gently from lying height (~0.09 m) to standing (~0.195 m)
            h_frac = 0.46 + 0.08 * s1 + 0.24 * s2 + 0.25 * s3
            if up_vec[1] > 0.5:
                tgt_py = rest_y * h_frac
                # Cap upward target increment & suppress climb if feet begin lifting off floor or rising fast
                climb_cap = 0.018 if (y_min_now < 0.003 and vy_com_now < 0.38) else 0.0
                pivot[1] = min(tgt_py, float(pivot[1]) + climb_cap)
            elif up_vec[1] < -0.5:
                ceil_y = float(self._room_max[1])
                tgt_py = ceil_y - rest_y * h_frac
                climb_cap = 0.018 if ((ceil_y - y_max_now) < 0.003 and vy_com_now < 0.38) else 0.0
                pivot[1] = max(tgt_py, float(pivot[1]) - climb_cap)

            c_stage = pivot[None, :] + (asset.cluster_rest_centers - asset.rest_com[None, :]) @ R_stage.T
            # Never command limb/torso cluster targets underground during scramble (prevents floor-crushing
            # the hands & feet below y=0, which otherwise dips total volume to ~0.955 mid-scramble!)
            if up_vec[1] > 0.5:
                fl_min_c = float(self._room_min[1]) + asset.cluster_rest_radii * np.float32(0.60)
                c_stage[:, 1] = np.maximum(c_stage[:, 1], fl_min_c)
            elif up_vec[1] < -0.5:
                cl_max_c = float(self._room_max[1]) - asset.cluster_rest_radii * np.float32(0.60)
                c_stage[:, 1] = np.minimum(c_stage[:, 1], cl_max_c)
            dc_scr = np.zeros((n_p, 3), dtype=np.float32)

            # Per-part staged effort weights:
            # Stage 1: arms push down into floor, head & upper torso peel up first; legs stay planted
            # Stage 2: upper torso & head lead the lift while arms brace and pelvis anchors
            # Stage 3: legs actively pull underneath pelvis to stand upright
            w_part = np.array(
                [
                    0.18 + 0.16 * s2 + 0.08 * s3,  # 0 head
                    0.14 + 0.18 * s2 + 0.08 * s3,  # 1 upper torso
                    0.08 + 0.14 * s2 + 0.10 * s3,  # 2 belly
                    0.06 + 0.10 * s2 + 0.14 * s3,  # 3 pelvis
                    0.18,                          # 4 arm_l_up
                    0.22,                          # 5 arm_l_low
                    0.18,                          # 6 arm_r_up
                    0.22,                          # 7 arm_r_low
                    0.04 + 0.06 * s2 + 0.20 * s3,  # 8 leg_l
                    0.04 + 0.06 * s2 + 0.20 * s3,  # 9 leg_r
                ],
                dtype=np.float32,
            )
            diff_scr = c_stage - c_goal
            dn = np.maximum(np.float32(1e-5), np.linalg.norm(diff_scr, axis=1))
            clamp_r = np.minimum(np.float32(1.0), np.float32(0.055) / dn)
            dc_scr += (diff_scr * clamp_r[:, None]) * (w_part * np.float32(s_lv))[:, None]

            # Stage 1-2 biomechanical arm press into the floor with subtle alternating push-off
            # (gentle depth so hands/feet stay on y=0 without compressing below y=0 and dipping volume)
            arm_push_env = max(0.0, 1.0 - 0.85 * s3) * s_lv
            if arm_push_env > 0.02:
                wig = math.sin(t_s * 7.2) * 0.005 * arm_push_env
                dc_scr[5] -= up_vec * np.float32(0.003 * arm_push_env - wig)
                dc_scr[7] -= up_vec * np.float32(0.003 * arm_push_env + wig)
                dc_scr[1] += up_vec * np.float32(0.012 * (0.35 + 0.65 * s2) * arm_push_env)

            # Keep legs grounded during push-up (never yank feet upward into a hop, nor crush below y=0!)
            leg_press = 0.002 * (1.0 - 0.85 * s3) * s_lv
            for leg_c in (8, 9):
                up_leg = float(np.dot(dc_scr[leg_c], up_vec))
                if up_leg > 0.0:
                    dc_scr[leg_c] -= up_vec * np.float32(up_leg)
                dc_scr[leg_c] -= up_vec * np.float32(leg_press)

            # Upward COM velocity limiter: never let scramble launch Boop upward or hop
            mean_up = float(np.dot(cm @ dc_scr, up_vec)) / cm_sum
            if vy_com_now > 0.35 and mean_up > 0.0:
                cut = min(1.0, (vy_com_now - 0.35) / 0.25)
                dc_scr -= (up_vec * np.float32(mean_up * cut))[None, :]
            elif y_min_now > 0.004 and up_vec[1] > 0.5 and mean_up > 0.0:
                dc_scr -= (up_vec * np.float32(mean_up))[None, :]

            # Small organic settling wobble near standing
            if s3 > 0.5:
                wob = math.sin(t_s * 6.0) * 0.006 * (1.0 - min(1.0, max(0.0, (t_s - 2.2) / 0.6)))
                dc_scr[0] += R_up[:, 0] * np.float32(wob)

            dc += dc_scr
            rot_gain = np.float32((0.06 + 0.08 * s2 + 0.08 * s3) * s_lv)
            dM_parts += (R_stage[None, :, :] - M[:n_p]) * rot_gain
            dM_global += (R_stage - M[n_p]) * rot_gain
            # Fully suppress fast step-5 pose_goal snap while scrambling so getting up reads as real effort;
            # begin smooth handoff once torso is mostly upright so standing balance takes over cleanly.
            if t_s < 1.28 or up_dot_now < 0.78:
                pose_suppress = 1.0
            else:
                handoff = min(1.0, (t_s - 1.28) / 0.42)
                pose_suppress = max(pose_suppress, 1.0 - handoff)

        # E. High-trust gentle touch: equilibrium relaxed lean (~25-35 mm) toward slow hand
        if ln_lv > 0.005:
            p_max_w = min(p_max_w, 15.0) if (b_lv <= 0.005 and c_lv <= 0.005 and k_lv <= 0.005 and s_lv <= 0.005) else p_max_w
            ldir = m.lean_dir
            R_up0 = _rotation_align_up(R[3], up_vec)
            pelv_c = c_goal[3]
            rest_pelv = asset.cluster_rest_centers[3]
            c_neut = pelv_c[None, :] + (asset.cluster_rest_centers - rest_pelv[None, :]) @ R_up0.T
            dc_ln = np.zeros((n_p, 3), dtype=np.float32)
            tgt_head_ln = c_neut[0] + ldir * np.float32(0.036 * ln_lv)
            tgt_ut_ln = c_neut[1] + ldir * np.float32(0.018 * ln_lv)
            dc_ln[0] = (tgt_head_ln - c_goal[0]) * np.float32(0.45)
            dc_ln[1] = (tgt_ut_ln - c_goal[1]) * np.float32(0.35)
            dc_ln[5] = (c_neut[5] - up_vec * np.float32(0.015 * ln_lv) - c_goal[5]) * np.float32(0.35)
            dc_ln[7] = (c_neut[7] - up_vec * np.float32(0.015 * ln_lv) - c_goal[7]) * np.float32(0.35)
            dc_ln_h = dc_ln - (dc_ln @ up_vec)[:, None] * up_vec[None, :]
            dc_ln -= ((cm @ dc_ln_h) / cm_sum)[None, :]
            dc += dc_ln
            stiff_mul = min(stiff_mul, 1.0 - 0.12 * ln_lv)
            pose_suppress = max(pose_suppress, 0.45 * ln_lv)

        # Airborne zero-net-force guard: internal reflexes never generate mid-air thrust
        if not body.touching_support:
            cm = asset.cluster_mass
            mean_dc = (cm @ dc) / float(cm.sum())
            dc -= mean_dc[None, :]

        # Strict per-cluster displacement bound (<= 0.15 m)
        dc_norm = np.linalg.norm(dc, axis=1)
        over_dc = dc_norm > 0.15
        if np.any(over_dc):
            dc[over_dc] *= (np.float32(0.15) / dc_norm[over_dc])[:, None]

        # Strict passivity / power governor: active mechanical power <= p_max_w (Watts)
        vc = (centers[:n_p] - prev_centers) * np.float32(1.0 / dt)
        p_trans = float(np.sum(asset.cluster_mass[:, None] * (np.float32(k_base) * dc) * vc))
        v_rel_mag = float(np.sqrt(np.mean(np.einsum("ij,ij->i", vc, vc))))
        dM_mag = float(np.linalg.norm(dM_parts)) + float(np.linalg.norm(dM_global))
        p_rot_bound = 0.02 * k_base * dM_mag * v_rel_mag
        p_pos = max(0.0, p_trans) + p_rot_bound
        if p_pos > p_max_w and p_pos > 1e-6:
            scale = np.float32(p_max_w / p_pos)
            dc *= scale
            dM_parts *= scale
            dM_global *= scale
            p_pos = p_max_w
        m.active_work_j += p_pos * dt

        M[:n_p] = M[:n_p] + dM_parts
        M[n_p] = M[n_p] + dM_global
        return c_goal + dc, stiff_mul, pose_suppress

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
        self._last_frame = int(frame)
        dt_tick = max(0, substeps) * dt
        self._last_step_dt = float(dt_tick)
        if dt_tick > 0.0:
            self._last_tick_dt = dt_tick
        grav = self._gravity_vec()
        grav_mag = float(np.linalg.norm(grav))
        up_vec = (-grav / grav_mag).astype(np.float32) if grav_mag > 1e-3 else np.array(
            [0.0, 1.0, 0.0], dtype=np.float32
        )

        # Decay pointer velocity cleanly when no new INPUT arrived recently (deterministic in sim_time)
        if (
            self._pointer_pos is not None
            and dt_tick > 0.0
            and (sim_time - self._pointer_last_sim_time) > 0.04
            and self._pointer_speed > 1e-4
        ):
            decay_p = np.float32(math.exp(-dt_tick / 0.08))
            self._pointer_vel *= decay_p
            self._pointer_speed = float(np.linalg.norm(self._pointer_vel))
            if self._pointer_speed < 0.01:
                self._pointer_vel[:] = 0.0
                self._pointer_speed = 0.0

        # The room builder: its clock and the fade of the spike marks
        self._build.space.tick(self, dt_tick, sim_time)

        # Update mood & reflex targets once per tick (before substeps)
        for body in self._bodies:
            self._update_body_mood_and_reflexes(body, asset, dt_tick, sim_time, grav_mag, up_vec)
        # The Range: the air force of this tick, the flight pose levels, the steering couple
        self._range.tick_begin(self, asset, dt_tick, sim_time)
        # While Boop is seated in the Range launcher (phase == "room"), maintain his stateless
        # soft-body seated pose and warm 1 grid knot per idle tick (skipping stand-in idle substeps).
        seated_idle = self._range.is_seated_idle()
        if seated_idle and self._bodies:
            self._range.step_seat(self, self._bodies[0], asset)

        # Accumulators for §2.4 deduplicated impact events across substeps:
        # key (party_a, party_b) -> [body_id, total_imp, weighted_pos(3), weighted_n(3), max_rel_speed, is_prop, peak_force]
        impact_acc: dict[tuple[int, int], list[Any]] = {}
        contact_pairs = 0

        n_sub = max(0, substeps)
        for sub_i in range(n_sub):
            force_scale = 0.5 if self._halved_force_substeps > 0 else 1.0
            if self._halved_force_substeps > 0:
                self._halved_force_substeps -= 1
            is_last_sub = sub_i == (n_sub - 1)

            # 1. Advance non-held dynamic props
            if self._props:
                self._step_props(dt, grav, force_scale, impact_acc)

            # 2. Advance each soft body (clustered shape matching + room/prop contacts)
            for body in self._bodies:
                if seated_idle and body.body_id == 0:
                    continue
                # A fast body near a surface takes smaller substeps (server/range_world.py). Body 2
                # takes no ring-out split after the push (only the split near a surface).
                n_split = self._range.substep_split(body, dt, ringout=self._b2_state(body, asset) is None)
                for k_split in range(n_split):
                    cp = self._step_soft_body(
                        body,
                        asset,
                        dt / n_split,
                        sim_time,
                        grav,
                        grav_mag,
                        up_vec,
                        force_scale,
                        impact_acc,
                        compute_strain=is_last_sub and k_split == n_split - 1,
                        # Body 2's skin and breath: once for each whole substep, at the end of
                        # its split (server/body2.py project: the room's rate and numbers)
                        b2_dt=dt if k_split == n_split - 1 else 0.0,
                        # The skin's hold mask is read by the pass of the last split: the contacts
                        # of the split before it (or of the last split, when the next substep has
                        # one split) set it (server/body2.py contacts_end)
                        b2_free=k_split >= n_split - 2,
                    )
                    contact_pairs += cp

            # 2b. Advance any detached soft-body limbs independently in the world
            for body in self._bodies:
                if body.hurt is not None and body.hurt.detached and not (seated_idle and body.body_id == 0):
                    body.hurt.step_detached(
                        dt,
                        grav,
                        self._room_min,
                        self._room_max,
                        self._range.pieces.space if self._range.on else None,
                        self._range.objects if self._range.on else None,
                        hold_ok=not is_last_sub,
                    )

            # 2d. The blocks of a wrecking course (server/wreck.py): asleep while he sits in the launcher
            if self._range.on and self._range.wreck.on and not seated_idle:
                self._range.wreck.step(dt, grav)

            # 2c. Advance live physical Range barrier slabs (zero cost when no barrier broke)
            if self._range.on and self._range.slabs.slabs and not seated_idle:
                self._range.slabs.step(
                    dt,
                    grav,
                    self._room_min,
                    self._room_max,
                    self._range.pieces.space,
                )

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
            v_roll = self._range.rollback_speed(SAFETY_SPEED_MS * 1.5)
            if max_abs_v * 1.7321 > v_roll:
                max_v = float(np.sqrt(np.einsum("ij,ij->i", b.vel, b.vel).max()))
                if max_v > v_roll:
                    self._perform_rollback(cause=3, current_frame=frame)
                    break
        else:
            # The last-resort heal of tets that stay inside out (see HEAL_AFTER_S)
            self._heal_clock += dt_tick
            if self._heal_clock >= HEAL_CHECK_S:
                for b in self._bodies:
                    if seated_idle and b.body_id == 0:
                        continue
                    self._heal_count += self._heal_stuck_tets(b, asset, self._heal_clock)
                self._heal_clock = 0.0
            # Record healthy snapshot into ring buffer
            self._healthy_ring.append(
                (frame, [(b.body_id, b.pos.copy(), b.vel.copy()) for b in self._bodies])
            )

        self._last_contact_pairs = contact_pairs

        # Flush accumulated impact events above impact_min (§2.4) and record true ForceSamples (board 19)
        prop_kinds = {pid: ps.kind for pid, ps in self._props.items()}
        tick_force_samples: dict[tuple[int, int], ForceSample] = {}

        # Include instant input pushes (poke, nail, shockwave) with their true peak forces
        if self._pending_push_records:
            for bid, other_code, imp_p, pf_p, spd_p, pos_p, n_p in self._pending_push_records:
                if imp_p < self._caps.impact_min or bid >= len(self._bodies):
                    continue
                part_name = self._part_at_world(self._bodies[bid], asset, pos_p)
                fs = ForceSample(
                    body=bid,
                    other="push",
                    other_code=other_code,
                    impulse=float(imp_p),
                    force=float(pf_p),
                    speed=float(spd_p),
                    point=(float(pos_p[0]), float(pos_p[1]), float(pos_p[2])),
                    normal=(float(n_p[0]), float(n_p[1]), float(n_p[2])),
                    part=part_name,
                )
                key = (bid, other_code)
                prev_fs = tick_force_samples.get(key)
                if prev_fs is None or fs.impulse > prev_fs.impulse:
                    tick_force_samples[key] = fs
            self._pending_push_records.clear()

        for (pa, pb) in sorted(impact_acc):
            body_id, total_imp, w_pos, w_n, max_vrel, is_prop, peak_force = impact_acc[(pa, pb)]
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
            # Record true ForceSample for soft-body impacts/pushes (board issue 19)
            if (not is_prop) and body_id < len(self._bodies):
                hb = self._bodies[body_id]
                other_cls = classify_party(pb, prop_kinds, body_id)
                part_name = self._part_at_world(hb, asset, pos_avg)
                fs = ForceSample(
                    body=body_id,
                    other=other_cls,
                    other_code=int(pb),
                    impulse=float(total_imp),
                    force=float(peak_force),
                    speed=float(max_vrel),
                    point=(float(pos_avg[0]), float(pos_avg[1]), float(pos_avg[2])),
                    normal=(float(n_avg[0]), float(n_avg[1]), float(n_avg[2])),
                    part=part_name,
                )
                key = (body_id, int(pb))
                prev_fs = tick_force_samples.get(key)
                if prev_fs is None or fs.impulse > prev_fs.impulse:
                    tick_force_samples[key] = fs

                # Trigger flinch / dazed / limp stun on big soft-body hits (exclude floor settling contacts)
                is_floor_hit = other_cls in ("floor", "ceiling")
                if pb != 0:
                    self._trigger_mood_hit(hb, total_imp, max_vrel, is_floor=is_floor_hit)
                if hb.mood.stun_timer > 0.0:
                    self._set_body_state(hb, STATE_DAZED)
                elif (
                    total_imp > 3.2
                    and ((not is_floor_hit) or max_vrel >= 2.2)
                    and not self._is_flight_landing(hb, max_vrel, is_floor_hit)
                ):
                    hb.dazed_timer = max(hb.dazed_timer, _impact_daze_s(hb.preset, total_imp))
                    self._set_body_state(hb, STATE_DAZED)
                elif total_imp > 0.8 and ((not is_floor_hit) or max_vrel >= 1.8) and hb.state not in (STATE_HELD, STATE_DAZED, STATE_FROZEN):
                    hb.flinch_timer = max(hb.flinch_timer, 0.25)
                    self._set_body_state(hb, STATE_FLINCH)

        self._last_tick_force_samples = [tick_force_samples[k] for k in sorted(tick_force_samples)]
        # The Range: the run and its measures, events of type 13
        self._range.tick_end(self, asset, dt_tick, sim_time)
        self._range.flush(self)

        # Build surface positions, face anchors, body records, props, markers
        surf_blocks = []
        anchor_blocks = []
        body_records: list[BodyRecord] = []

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
            bhurt = b.hurt
            n_detached = len(bhurt.detached) if bhurt is not None else 0
            pose_active = (
                self._pose_on
                and b.touching_support
                and grav_mag >= 2.0
                and b.dazed_timer <= 0.0
                and b.state != STATE_FROZEN
                and not grabbed
                and (bhurt is None or (not bhurt.ko and not bhurt.has_broken_leg))
            )
            bflags = (
                (BODY_FLAG_GRABBED if grabbed else 0)
                | (BODY_FLAG_SUPPORT if b.touching_support else 0)
                | (BODY_FLAG_POSE_ACTIVE if pose_active else 0)
                | (BODY_FLAG_TORN if n_detached > 0 else 0)
            )
            body_records.append(
                BodyRecord(
                    body=b.body_id,
                    state=b.state,
                    preset=b.preset,
                    flags=bflags,
                    tear_progress=float(b.tear_progress),
                    core_speed=float(b.core_speed),
                    n_pieces=1 + n_detached,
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

        # Charge of a held prop: count the still hold, send the charge marker (prop_throw.py)
        self._throw.tick(dt_tick, marker_records)

        # Consume dirty flags
        topo_msg = self.get_topology() if self._topo_dirty else None
        self._topo_dirty = False
        vattr_msg = self.get_vertex_attr() if self._vattr_dirty else None
        self._vattr_dirty = False
        scene_changed = self._scene_dirty
        self._scene_dirty = False
        discontinuity = self._discontinuity_next
        self._discontinuity_next = False
        self._last_tick_discontinuity = discontinuity
        rollback = self._rollback_next
        rollback_cause = self._rollback_cause
        rollback_restored = self._rollback_restored_frame
        self._rollback_next = False
        self._rollback_cause = 0
        self._rollback_restored_frame = 0
        events = self._pending_events
        self._pending_events = []

        all_detached = [
            dl for b in self._bodies if b.hurt is not None and b.hurt.detached for dl in b.hurt.detached.values()
        ]
        ext_limbs = pack_detached_limbs_ext(all_detached) if all_detached else None
        ext_slabs = pack_range_slabs_ext(self._range.slabs.slabs) if (self._range.on and self._range.slabs.slabs) else None
        snap_exts = []
        if ext_limbs is not None:
            snap_exts.append(ext_limbs)
        if ext_slabs is not None:
            snap_exts.append(ext_slabs)
        if self._range.on and self._range.wreck.on:
            ext_wreck = self._range.wreck.pack_ext()  # the wrecking course's blocks (server/wreck.py)
            if ext_wreck is not None:
                snap_exts.append(ext_wreck)
        if self._range.on and self._range.far.on:
            # The Far Field's frame and body state (server/range_far.py)
            snap_exts.append(pack_far_ext(self._range.far))
            if self._range.machine_run.active:
                snap_exts.append(pack_machine_ext(self._range.machine_run))  # his machine's act (server/machine.py)
        if self._range.acts.echo_t > 0.0:
            snap_exts.append(pack_acts_ext(self._range.acts))  # Boop's acts (server/range_acts.py)
        pilot = self._range.pilot_payload()
        if pilot is not None:
            snap_exts.append(pack_pilot_ext(pilot))  # the pitch, the stall and the fuel (server/range_pilot.py)

        return TickOutput(
            topo_epoch=self._topo_epoch,
            pos=all_surf,
            anchors=all_anchors,
            bodies=body_records,
            props=prop_records,
            markers=marker_records,
            events=events,
            extensions=snap_exts,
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
        peak_force: float | None = None,
    ) -> None:
        if impulse <= 1e-6:
            return
        pf = float(peak_force) if peak_force is not None else float(impulse / max(1e-5, self._caps.dt))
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
                pf,
            ]
        else:
            entry[1] += impulse
            entry[2] += pos * impulse
            entry[3] += normal * impulse
            if rel_speed > entry[4]:
                entry[4] = rel_speed
            if pf > entry[6]:
                entry[6] = pf

    def _heal_stuck_tets(self, body: _SoftBody, asset: _BoopAsset, elapsed: float) -> int:
        """Ease only locally stuck inside-out tets gently toward rest without disturbing velocity or spin."""
        # Never fire while grabbed, pinned, curled, or actively tucked in flight
        is_grabbed = self._grab is not None and self._grab.body_id == body.body_id
        has_pin = any(pin.body_id == body.body_id for pin in self._pins.values())
        if (
            is_grabbed
            or has_pin
            or body.hurt is not None
            or body.mood.curl_level > 0.25
            or (self._range.on and self._range.tuck > 0.25)
        ):
            stuck_c = self._tet_stuck.get(body.body_id)
            if stuck_c is not None:
                stuck_c[:] = 0.0
            return 0
        n_tet = len(asset.tets)
        if self._tet_rest_vols is None or len(self._tet_rest_vols) != n_tet:
            rv = _tet_signed_volumes(asset.tet_verts, asset.tets).astype(np.float32)
            self._tet_rest_vols = np.where(np.abs(rv) > 1e-12, rv, np.float32(1e-12)).astype(np.float32)
            flat = asset.tets.ravel().astype(np.int64)
            order = np.argsort(flat, kind="stable")
            starts = np.searchsorted(flat[order], np.arange(len(asset.tet_verts) + 1))
            self._vert_tets = (starts, (order // 4).astype(np.int64))
        stuck = self._tet_stuck.get(body.body_id)
        if stuck is None or len(stuck) != n_tet:
            stuck = np.zeros(n_tet, dtype=np.float32)
            self._tet_stuck[body.body_id] = stuck
        rel = _tet_signed_volumes(body.pos, asset.tets) / self._tet_rest_vols
        inv = rel < np.float32(HEAL_INVERTED_REL)
        np.add(stuck, np.float32(elapsed), out=stuck, where=inv)
        stuck[~inv] = np.float32(0.0)
        ids = np.flatnonzero(stuck >= np.float32(HEAL_AFTER_S))
        if len(ids) == 0:
            return 0
        pinned = np.zeros(len(body.pos), dtype=bool)
        if self._props:
            for prop in self._props.values():
                r_p = prop.bounding_radius() + 0.04
                d_p = body.pos - prop.pos[None, :]
                near_p = np.einsum("ij,ij->i", d_p, d_p) < np.float32(r_p * r_p)
                if np.any(near_p):
                    pinned |= near_p
        if pinned.any():
            pinned[asset.tets[pinned[asset.tets].any(axis=1)].ravel()] = True
        tets = asset.tets
        box_lo, box_hi = self._range.contact_box(self._room_min, self._room_max)
        # Local 1-ring Kabsch ONLY: weight healthy neighbors higher than inverted vertices so a
        # folded crease aligns to the right-side-out body, capped per step with zero velocity/spin wipe.
        inv_vert = np.zeros(len(body.pos), dtype=bool)
        inv_vert[tets[inv].ravel()] = True
        acc = np.zeros((len(body.pos), 3), dtype=np.float64)
        cnt = np.zeros(len(body.pos), dtype=np.float64)
        covered = np.zeros(len(body.pos), dtype=bool)
        assert self._vert_tets is not None
        starts, tet_of = self._vert_tets
        R_body: np.ndarray | None = None
        healed = 0
        for tid in ids:
            if healed >= 32:
                break
            core = tets[int(tid)].astype(np.int64)
            if covered[core].all():
                continue
            near = np.concatenate([tet_of[starts[v] : starts[v + 1]] for v in core])
            ring = np.unique(tets[near].ravel()).astype(np.int64)
            if pinned[ring].any():
                continue
            covered[core] = True
            healed += 1
            p = body.pos[ring].astype(np.float64)
            q = asset.tet_verts[ring].astype(np.float64)
            healthy = ~inv_vert[ring]
            if int(np.count_nonzero(healthy)) >= 4:
                w_fit = np.where(healthy, 1.0, 0.15)
                pc = (p * w_fit[:, None]).sum(axis=0) / w_fit.sum()
                qc = (q * w_fit[:, None]).sum(axis=0) / w_fit.sum()
                u, _s, vt = np.linalg.svd(((p - pc) * w_fit[:, None]).T @ (q - qc))
                if np.linalg.det(u @ vt) < 0.0:
                    u[:, 2] *= -1.0
                R_patch = u @ vt
            else:
                if R_body is None:
                    w_all = asset.vert_mass.astype(np.float64) * np.where(inv_vert, 0.10, 1.0)
                    w_all_s = max(1e-9, float(w_all.sum()))
                    p64 = body.pos.astype(np.float64)
                    q64 = asset.tet_verts.astype(np.float64)
                    pc_b = (p64 * w_all[:, None]).sum(axis=0) / w_all_s
                    qc_b = (q64 * w_all[:, None]).sum(axis=0) / w_all_s
                    ub, _sb, vtb = np.linalg.svd(((p64 - pc_b) * w_all[:, None]).T @ (q64 - qc_b))
                    if np.linalg.det(ub @ vtb) < 0.0:
                        ub[:, 2] *= -1.0
                    R_body = ub @ vtb
                pc = p.mean(axis=0)
                qc = q.mean(axis=0)
                R_patch = R_body
            target = pc + (q - qc) @ R_patch.T
            for ax in range(3):
                lo_a, hi_a = float(box_lo[ax]), float(box_hi[ax])
                tmin, tmax = float(target[:, ax].min()), float(target[:, ax].max())
                if tmin < lo_a:
                    target[:, ax] += lo_a - tmin
                elif tmax > hi_a:
                    target[:, ax] -= tmax - hi_a
            w_acc = np.where(np.isin(ring, core), 1.0, 0.25)
            np.add.at(acc, ring, (target - p) * (HEAL_RATE * w_acc)[:, None])
            np.add.at(cnt, ring, w_acc)
        moved = np.flatnonzero(cnt > 0.0)
        if len(moved) == 0:
            return 0
        delta = (acc[moved] / cnt[moved, None]).astype(np.float32)
        d_len = np.linalg.norm(delta, axis=1)
        over = d_len > np.float32(HEAL_MAX_STEP_M)
        if np.any(over):
            delta[over] *= (np.float32(HEAL_MAX_STEP_M) / d_len[over])[:, None]
        new_pos = body.pos[moved] + delta
        body.pos[moved] = np.clip(new_pos, box_lo[None, :], box_hi[None, :])
        x_ref = body.pos[0]
        body.cluster_centers = (
            asset.Wm_norm_T[: asset.n_part_clusters] @ (body.pos - x_ref[None, :]) + x_ref[None, :]
        ).astype(np.float32)
        # If plastic creep is holding an inverted crease on a settled body, ease only the affected cluster's plastic_F
        if body.plastic_active and body.core_speed < 0.35 and len(ids) <= 32:
            inv_v = np.unique(tets[ids].ravel()).astype(np.int64)
            cl_inv = (asset.W_part[inv_v] > 0.35).any(axis=0)
            if np.any(cl_inv):
                ci = np.flatnonzero(cl_inv)
                body.plastic_F[ci] += (asset.eye_parts[ci] - body.plastic_F[ci]) * np.float32(0.25)
                body.plastic_F[asset.n_part_clusters] += (
                    asset.eye_parts[asset.n_part_clusters] - body.plastic_F[asset.n_part_clusters]
                ) * np.float32(0.15)
        return int(len(ids))

    def _step_props(
        self,
        dt: float,
        grav: np.ndarray,
        force_scale: float,
        impact_acc: dict[tuple[int, int], list[Any]],
    ) -> None:
        props_list = list(self._props.values())
        self._throw.sweep_start.clear()
        for ps in props_list:
            if ps.held or ps.kinematic:
                continue
            ps.vel += grav * dt
            self._build.space.air_prop(ps, dt, force_scale)  # fans of the room builder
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
                ps.vel *= PROP_DRAG
                ps.omega *= 0.995
            else:
                ps.vel *= PROP_DRAG ** dt_ratio
                ps.omega *= 0.995 ** dt_ratio
            sp = float(np.linalg.norm(ps.vel))
            cap = self._throw.cap_for(ps, sp, self._caps.speed_cap)  # a launched prop: a cap that only goes down
            if sp > cap:
                ps.vel *= cap / sp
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
                if self._range.on and not self._range.prop_plane_active(plane_id, ps.pos):
                    continue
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
            self._build.space.collide_prop(self, ps, dt, impact_acc)  # pieces of the room builder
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
        # Any prop may be fast now (no felt cap): every free prop stays in the room box (open in the Range)
        self._throw.keep_in_room(props_list, *self._range.contact_box(self._room_min, self._room_max))

    def _cluster_m_numpy(
        self,
        body: _SoftBody,
        asset: _BoopAsset,
        params: dict[str, Any],
        dt: float,
        U: np.ndarray,
        S: np.ndarray,
        Vt: np.ndarray,
        breakable_nails: list[Any],
        pin_cluster_w: np.ndarray | None,
        compute_strain: bool,
    ) -> tuple[np.ndarray, float]:
        """The shape target M of each cluster and the plastic memory (step 4 of _step_soft_body),
        and the creep size. The compiled core does the same in _cluster_m_core."""
        n_p = asset.n_part_clusters
        # Conservative Neo-Hookean Lamé volume-preserving target + yield-gated
        # multiplicative viscoelastic/viscoplastic memory (F = F_e F_p, governed by recover_tau_s).
        S_clamped = np.clip(S, np.float32(0.55), np.float32(1.70))
        J = np.clip(S_clamped[:, 0] * S_clamped[:, 1] * S_clamped[:, 2], np.float32(0.45), np.float32(2.05))
        p_rate = params["plastic_rate"]
        p_blend = params["plastic_blend"]
        creep_mag = 0.0
        if p_rate > 0.0:
            p_yield = params["plastic_yield"]
            # SVD returns singular values descending: S[:, 2] is minimum principal stretch (compression).
            # Voluntary fetal curl and nailed limb posing do not induce impact plastic denting.
            s_min_c = S[:n_p, 2]
            if body.mood.curl_level < 0.25 and not breakable_nails and float(s_min_c.min()) < p_yield - 1e-4:
                excess = np.maximum(np.float32(0.0), np.float32(p_yield) - s_min_c)
                V_p = Vt[:n_p].transpose(0, 2, 1)
                s_min_p = np.float32(params["plastic_s_min"])
                S_pl = np.clip(S[:n_p], s_min_p, np.float32(1.02))
                S_sym = (V_p * S_pl[:, None, :]) @ Vt[:n_p]
                flow_w = np.minimum(
                    np.float32(0.18),
                    excess * np.float32((p_rate / max(0.1, p_yield)) * dt * 18.0),
                )
                body.plastic_F[:n_p] += (S_sym - body.plastic_F[:n_p]) * flow_w[:, None, None]
                # Fast 10x10 matmul neighbor diffusion spreads localized prop dent into adjacent clusters
                adj_F = (asset.cluster_adj @ body.plastic_F[:n_p].reshape(n_p, 9)).reshape(n_p, 3, 3)
                body.plastic_F[:n_p] = np.float32(0.88) * body.plastic_F[:n_p] + np.float32(0.12) * adj_F
                w_m = asset.cluster_mass / np.float32(asset.total_mass)
                body.plastic_F[n_p] = (w_m @ body.plastic_F[:n_p].reshape(n_p, 9)).reshape(3, 3)
                if not body.plastic_active:
                    body.plastic_engage = 0.0
                body.plastic_active = True
            if body.plastic_active:
                eng_tau = min(0.88, max(0.38, 0.42 * params["recover_tau_s"]))
                body.plastic_engage = min(1.0, body.plastic_engage + dt / eng_tau)
                rec_alpha = np.float32(1.0 - math.exp(-dt / max(0.05, params["recover_tau_s"])))
                body.plastic_F += (asset.eye_parts - body.plastic_F) * rec_alpha
                if compute_strain:
                    creep_mag = float(np.max(np.abs(body.plastic_F - asset.eye_parts)))
                    if creep_mag < 1e-4:
                        body.plastic_F[:] = asset.eye_parts
                        body.plastic_active = False
                        body.plastic_engage = 0.0
                        creep_mag = 0.0
                else:
                    creep_mag = 0.05

        if body.plastic_active and p_blend > 0.0 and body.plastic_engage > 0.50:
            # Gate plastic dent application smoothly out during violent impact crush (J < 0.55)
            # and high-speed elastic impact wave (core_speed > 2.6 m/s) so peak impact deformation,
            # min volume, and peak force stay within 5% of baseline (gate S2), then engage cleanly
            # during rebound/settling to hold and creep back with recover_tau_s.
            spd_fade = np.float32(max(0.0, min(1.0, (2.6 - body.core_speed) / 1.4)))
            eng_w = np.float32(max(0.0, (body.plastic_engage - 0.50) / 0.50))
            impact_fade = np.clip((J - np.float32(0.55)) / np.float32(0.25), np.float32(0.0), np.float32(1.0)) * spd_fade * eng_w
            pb_c = np.float32(p_blend) * impact_fade
            if pin_cluster_w is not None:
                pb_c[:n_p] *= np.float32(1.0) - pin_cluster_w
            F_p_eff = (np.float32(1.0) - pb_c)[:, None, None] * asset.eye_parts + pb_c[:, None, None] * body.plastic_F
            J_p = np.clip(
                F_p_eff[:, 0, 0] * (F_p_eff[:, 1, 1] * F_p_eff[:, 2, 2] - F_p_eff[:, 1, 2] * F_p_eff[:, 2, 1])
                - F_p_eff[:, 0, 1] * (F_p_eff[:, 1, 0] * F_p_eff[:, 2, 2] - F_p_eff[:, 1, 2] * F_p_eff[:, 2, 0])
                + F_p_eff[:, 0, 2] * (F_p_eff[:, 1, 0] * F_p_eff[:, 2, 1] - F_p_eff[:, 1, 1] * F_p_eff[:, 2, 0]),
                np.float32(0.55),
                np.float32(1.05),
            )
            vol_drive = np.float32(params["lame_nu"]) * (np.float32(1.0) - J / J_p)
            S_target = np.clip(
                np.float32(1.0) + vol_drive[:, None] / S_clamped,
                np.float32(0.72),
                np.float32(1.36),
            )
            M = ((U * S_target[:, None, :]) @ Vt) @ F_p_eff
        else:
            # Elastic materials ONLY (p_rate == 0: Rubber/Jelly): stronger bulk volume restoration when
            # off-feet settling (pose_blend < 0.5, J > 0.72) so upright idle & peak impact squash stay
            # 100% bit-equal to baseline (S2), while post-hit floor landings & scrambles resist sagging.
            nu_eff = params["lame_nu"]
            if p_rate == 0.0 and not breakable_nails and body.pose_blend < 0.5 and body.core_speed < 2.2:
                nu_boost = max(0.0, min(1.0, (2.2 - body.core_speed) / 1.2))
                vol_drive = np.where(
                    J > np.float32(0.72),
                    np.float32(nu_eff + 1.15 * nu_boost),
                    np.float32(nu_eff),
                ) * (np.float32(1.0) - J)
            else:
                vol_drive = np.float32(nu_eff) * (np.float32(1.0) - J)
            S_target = np.clip(
                np.float32(1.0) + vol_drive[:, None] / S_clamped,
                np.float32(0.72),
                np.float32(1.36),
            )
            M = (U * S_target[:, None, :]) @ Vt
        return M, creep_mag

    def _cluster_m_core(
        self,
        core: soft_core.SoftCore,
        body: _SoftBody,
        asset: _BoopAsset,
        params: dict[str, Any],
        dt: float,
        U: np.ndarray,
        S: np.ndarray,
        Vt: np.ndarray,
        s_min: float,
        compute_strain: bool,
    ) -> tuple[np.ndarray, float]:
        """_cluster_m_numpy in the compiled core, with no breakable nails: the same decisions in
        Python, the same float32 operations in the kernels (server/soft_core.py)."""
        n_p = asset.n_part_clusters
        p_rate = params["plastic_rate"]
        p_blend = params["plastic_blend"]
        creep_mag = 0.0
        if p_rate > 0.0:
            p_yield = params["plastic_yield"]
            flow = body.mood.curl_level < 0.25 and s_min < p_yield - 1e-4
            if flow:
                if not body.plastic_active:
                    body.plastic_engage = 0.0
                body.plastic_active = True
            rec_alpha = 0.0
            if body.plastic_active:
                eng_tau = min(0.88, max(0.38, 0.42 * params["recover_tau_s"]))
                body.plastic_engage = min(1.0, body.plastic_engage + dt / eng_tau)
                rec_alpha = 1.0 - math.exp(-dt / max(0.05, params["recover_tau_s"]))
            if flow or body.plastic_active:
                creep = core.plastic(
                    S, Vt, body.plastic_F, n_p, flow, np.float32(p_yield), np.float32(params["plastic_s_min"]),
                    np.float32((p_rate / max(0.1, p_yield)) * dt * 18.0), asset.cluster_adj, asset.cluster_mass,
                    np.float32(asset.total_mass), body.plastic_active, np.float32(rec_alpha), asset.eye_parts,
                    compute_strain and body.plastic_active,
                )
            if body.plastic_active:
                if compute_strain:
                    creep_mag = creep
                    if creep_mag < 1e-4:
                        body.plastic_F[:] = asset.eye_parts
                        body.plastic_active = False
                        body.plastic_engage = 0.0
                        creep_mag = 0.0
                else:
                    creep_mag = 0.05
        if body.plastic_active and p_blend > 0.0 and body.plastic_engage > 0.50:
            spd_fade = np.float32(max(0.0, min(1.0, (2.6 - body.core_speed) / 1.4)))
            eng_w = np.float32(max(0.0, (body.plastic_engage - 0.50) / 0.50))
            M = core.cluster_m(
                U, S, Vt, 1, np.float32(params["lame_nu"]), 0.0, spd_fade, eng_w, np.float32(p_blend),
                body.plastic_F, asset.eye_parts,
            )
        else:
            nu_eff = params["lame_nu"]
            nu_hi = nu_lo = np.float32(nu_eff)
            if p_rate == 0.0 and body.pose_blend < 0.5 and body.core_speed < 2.2:
                nu_boost = max(0.0, min(1.0, (2.2 - body.core_speed) / 1.2))
                nu_hi = np.float32(nu_eff + 1.15 * nu_boost)
            M = core.cluster_m(U, S, Vt, 0, nu_hi, nu_lo, 0.0, 0.0, 0.0, None, None)
        return M, creep_mag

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
        *,
        compute_strain: bool = False,
        b2_dt: float | None = None,
        b2_free: bool = True,
    ) -> int:
        """One substep of ``dt`` of a soft body. ``b2_dt``: the time of Body 2's skin and breath in
        this call (None: ``dt``; 0: not in this call; the split of a fast substep runs them once, at
        its end, over the whole substep). ``b2_free``: this call's contacts set Body 2's hold mask
        (False: a split whose mask no pass reads; its contacts only look for a wave)."""
        # The material's numbers; a run's powers may change them (server/range_powers.py)
        params = self._range.params_for(body, _PRESET_PARAMS[body.preset])
        pos = body.pos
        vel = body.vel
        hurt = body.hurt
        n_p = asset.n_part_clusters
        dt_ratio = dt / self._caps.dt
        is_nom_dt = abs(dt_ratio - 1.0) < 1e-4
        soft_p = soft_party(body.body_id, body.piece_id)
        b2 = self._b2_state(body, asset)
        if b2 is not None and body.body_id == 0:  # the air key (server/body2_air.py)
            body2_air.step(self._air_play, b2, dt, self._air)
            ov = self._range.machine_air()  # his machine's pump or press sets his air (server/machine.py)
            if ov is not None:
                b2.air_goal, b2.air_rate = ov

        # 1. External accelerations (gravity + emitters with true non-contact impulse reporting)
        near_rest_watch = body.core_speed < 0.05 or body.rest_sleep_s > 0.0
        ext_force_active = False
        if near_rest_watch:
            if body.sleep_vel_end is not None and not np.array_equal(vel, body.sleep_vel_end):
                ext_force_active = True
            if body.prev_grav is not None and not np.array_equal(grav, body.prev_grav):
                ext_force_active = True
        core_x = soft_core.CORE
        if core_x is not None and not (near_rest_watch and not ext_force_active) and not self._range.far.on:
            # The compiled core: the gravity, the Range's air and its steering in one pass, the
            # same float32 sums as the two lines below and apply_air (server/soft_core.py ext_vel).
            # Not on the Far Field: apply_air has its push there (the rail, a catch), which the
            # kernel does not know (server/range_far.py).
            air, k_air, steer, k_steer = self._range.air_terms(body, dt)
            core_x.ext_vel(vel, grav * dt, air, k_air, steer, k_steer)
            v_pre_ext = None
        else:
            vel += grav[None, :] * dt
            v_pre_ext = vel.copy() if (near_rest_watch and not ext_force_active) else None
            self._range.apply_air(body, vel, dt)  # the air of the Range (server/range_world.py)
        if b2 is not None and b2.air > 1.0:  # a puffed Boop is light and slow (server/body2_air.py)
            body2_air.lift(b2, vel, grav, asset.vert_mass, float(body.mass), dt, drag=not self._range.on)

        if self._fan_boost > 0.0:
            self._fan_boost = max(0.0, self._fan_boost - 2.8 * dt)
        for em in self._emitters.values():
            diff = pos - em.pos[None, :]
            dist = np.linalg.norm(diff, axis=1)
            mask = dist < 1.35
            if np.any(mask):
                fall = np.exp(-dist[mask] * 1.45).astype(np.float32) * force_scale
                m_mask = asset.vert_mass[mask]
                if em.kind == MARKER_FAN:
                    fan_gain = 22.0 * (1.0 + self._fan_boost)
                    dv_em = em.direction[None, :] * (fall[:, None] * (fan_gain * dt))
                    vel[mask] += dv_em
                    imp_vec = (m_mask[:, None] * dv_em).sum(axis=0)
                    imp_sub = float(np.linalg.norm(imp_vec))
                    if imp_sub > 1e-5:
                        p_dir = (imp_vec / imp_sub).astype(np.float32)
                        v_wind = 5.5 * float(fall.mean()) * (1.0 + self._fan_boost)
                        v_rel = max(0.0, v_wind - float(np.dot(body.core_vel, p_dir)))
                        w_sum = float(np.sum(m_mask * fall))
                        w_pos = (
                            ((pos[mask] * (m_mask * fall)[:, None]).sum(axis=0) / w_sum).astype(np.float32)
                            if w_sum > 1e-6
                            else body.cluster_centers[1]
                        )
                        self._add_impact(
                            impact_acc,
                            soft_p,
                            0,
                            body.body_id,
                            imp_sub,
                            w_pos,
                            p_dir,
                            v_rel,
                            False,
                            peak_force=imp_sub / dt,
                        )
                else:
                    tang = np.cross(em.direction[None, :], diff[mask])
                    tn = np.maximum(1e-4, np.linalg.norm(tang, axis=1))
                    d_safe = np.maximum(0.08, dist[mask])
                    dv_em = (
                        (tang / tn[:, None]) * (14.0 * dt)
                        - (diff[mask] / d_safe[:, None]) * (7.5 * dt)
                    ) * fall[:, None]
                    vel[mask] += dv_em
                    imp_vec = (m_mask[:, None] * dv_em).sum(axis=0)
                    imp_net = float(np.linalg.norm(imp_vec))
                    imp_swirl = float(np.sum(m_mask * np.linalg.norm(dv_em, axis=1)))
                    imp_sub = max(imp_net, 0.5 * imp_swirl)
                    if imp_sub > 1e-5:
                        p_dir = (
                            (imp_vec / imp_net).astype(np.float32)
                            if imp_net > 1e-5
                            else em.direction
                        )
                        v_rel = max(0.0, 4.5 * float(fall.mean()))
                        w_sum = float(np.sum(m_mask * fall))
                        w_pos = (
                            ((pos[mask] * (m_mask * fall)[:, None]).sum(axis=0) / w_sum).astype(np.float32)
                            if w_sum > 1e-6
                            else body.cluster_centers[1]
                        )
                        self._add_impact(
                            impact_acc,
                            soft_p,
                            0,
                            body.body_id,
                            imp_sub,
                            w_pos,
                            p_dir,
                            v_rel,
                            False,
                            peak_force=imp_sub / dt,
                        )

        # 1b. Fans placed with the room builder (server/room_build.py). The room's pieces stay in
        # the room: on the Range they do not show (client/src/room_build.js) and do not act.
        if self._build.space._active and not self._range.on:
            self._build.space.air_body(self, body, asset, dt, force_scale)
        self._range.air_body(self, body, asset, dt, force_scale)  # the Range rig's pieces keep the start too
        if v_pre_ext is not None and not np.array_equal(vel, v_pre_ext):
            ext_force_active = True

        # 2. Grab Gaussian spring force — scales strongly with cursor speed (Goal 3)
        grabbed = self._grab is not None and self._grab.body_id == body.body_id
        if grabbed and self._grab is not None:
            g = self._grab
            cur_pt = pos[g.tet_vert]
            pull = g.target - cur_pt
            # Gentle & precise when moving slow; furious yank/shake power when moving fast!
            c_spd = min(SAFETY_SPEED_MS, g.cursor_speed)  # no felt cap (docs/MVP.md; was 14 m/s)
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
            else:
                pinned_core = True
                centroid = pos[ids].mean(axis=0)
                delta = pin.target - centroid
                k_pin = 460.0 * pin.weight * force_scale
                c_pin = 26.0
                denom_p = 1.0 + c_pin * dt + k_pin * dt * dt
                vel[ids] += ((delta[None, :] * k_pin - vel[ids] * c_pin) * dt) / denom_p

        if hurt is not None:
            hurt.apply_pre_shape(body, dt)
        v_mark = self._range.internal_begin(body, vel, grabbed)  # the Range: internal forces sum to zero
        # 4. Second-order 11-cluster viscoelastic shape matching + volume-preserving bulge + joint skeleton
        prev_centers = body.cluster_centers
        if hurt is not None:
            if hurt.dirty or hurt.preset != int(body.preset):
                hurt.rebuild_ops(body)
            Wm_norm_T_use = hurt.Wm_norm_T_alive
            WQ_flat_use = hurt.WQ_flat_alive
            A_qq_inv_use = hurt.A_qq_inv_alive
            W_fused_use = hurt.W_fused_alive
            ref_idx = hurt.cache.ref_vert
        else:
            Wm_norm_T_use = asset.Wm_norm_T
            WQ_flat_use = asset.WQ_flat
            A_qq_inv_use = asset.A_qq_inv
            W_fused_use = asset.W_fused_presets[body.preset]
            ref_idx = 0
        use_rel = self._range.on and abs(float(pos[ref_idx, 0])) > RANGE_RELATIVE_FROM_M
        x_shift: np.ndarray | None = None
        core = soft_core.CORE
        if core is not None:
            # The compiled core (server/soft_core.py): the same sums as the lines below.
            centers, a_flat = core.shape_sums(pos, ref_idx, use_rel, Wm_norm_T_use, WQ_flat_use)
            if use_rel:
                x_shift = np.array([pos[ref_idx, 0], np.float32(0.0), np.float32(0.0)], dtype=np.float32)
            A_all = a_flat.reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        elif use_rel:
            # Sums relative to one point of the body, so that float32 stays exact far from the origin
            # (the Range). Identical maths: each column block of WQ_flat sums to zero.
            x_ref = pos[ref_idx].copy()
            pos_rel = pos - x_ref[None, :]
            centers = Wm_norm_T_use @ pos_rel + x_ref[None, :]  # (11, 3)
            x_shift = np.array([x_ref[0], np.float32(0.0), np.float32(0.0)], dtype=np.float32)
            A_all = (pos_rel.T @ WQ_flat_use).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        else:
            centers = Wm_norm_T_use @ pos  # (11, 3)
            A_all = (pos.T @ WQ_flat_use).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        body.cluster_centers = centers[:n_p].copy()
        F_all = A_all @ A_qq_inv_use  # (11, 3, 3) deformation gradients
        # Body 2's air changes the rest shape to G @ rest (server/body2.py goal_matrix): the clusters
        # measure their shape against it, and the goal and the bones follow it below.
        G_b2 = body2_mod.goal_matrix(b2, up_vec) if b2 is not None else None
        if G_b2 is not None:
            F_all = np.linalg.inv(G_b2.astype(np.float64)).astype(np.float32) @ F_all
        U, S, Vt = np.linalg.svd(F_all)
        # The compiled core does the cluster stage after the SVD (rotations, plastic memory, shape
        # targets, bones) with the float32 operations of the NumPy lines (server/soft_core.py).
        # With breakable nails, the NumPy lines only.
        core_cl = core if not breakable_nails else None
        s_min_core = 0.0
        if core_cl is not None:
            R, s_min_core = core_cl.cluster_rot(U, S, Vt, n_p)
        else:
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

        pin_cluster_w: np.ndarray | None = None
        if breakable_nails:
            pin_cluster_w = np.zeros(n_p, dtype=np.float32)
            for _slot, pin in breakable_nails:
                w_v0 = asset.W_part[int(pin.tet_verts[0])]
                w_max = float(w_v0.max())
                if w_max > 1e-4:
                    np.maximum(
                        pin_cluster_w,
                        np.minimum(np.float32(1.0), w_v0 / np.float32(w_max)),
                        out=pin_cluster_w,
                    )

        if core_cl is not None:
            M, creep_mag = self._cluster_m_core(core_cl, body, asset, params, dt, U, S, Vt, s_min_core, compute_strain)
        else:
            M, creep_mag = self._cluster_m_numpy(
                body, asset, params, dt, U, S, Vt, breakable_nails, pin_cluster_w, compute_strain
            )

        # Vectorized symmetric mass-weighted anatomical bone links (zero Python loop, zero follower curl!)
        # During fetal curl, joints flex inward moderately without collapsing limb volume.
        curl_flex = (
            body.mood.curl_level
            if (self._reflexes_on and body.mood.stun_timer <= 0.0 and not grabbed)
            else 0.0
        )
        if core_cl is not None:
            # The compiled core: the same bone lines. The hurt state's own lines (range_hurt
            # apply_deformation_and_bones) run around it: crumple, the core's bones, buckle.
            if hurt is not None:
                hurt.crumple(body, dt, R, S, M, core_cl)
                v_cur, l_cur, corr = core_cl.bones(
                    centers, R, asset, 1.0, np.float32(params["joint_len"]), np.float32(params["joint_ang"]),
                    hurt.bone_len_mul, hurt.bone_ang_mul,
                )
                hurt.buckle(R, v_cur, corr)
            else:
                R_bn, l_air, jl_air = body2_mod.bone_frame(G_b2, R)
                v_cur, l_cur, corr = core_cl.bones(
                    centers, R_bn, asset, np.float32((1.0 - 0.24 * curl_flex) * l_air),
                    np.float32(params["joint_len"] * jl_air),
                    np.float32(params["joint_ang"] * (1.0 - 0.85 * curl_flex)), None, None,
                )
        else:
            v_cur = centers[asset.bone_c] - centers[asset.bone_p]  # (9, 3)
            l_cur = np.maximum(
                np.float32(1e-4),
                np.sqrt(v_cur[:, 0] * v_cur[:, 0] + v_cur[:, 1] * v_cur[:, 1] + v_cur[:, 2] * v_cur[:, 2]),
            )
            R_bn, l_air, jl_air = body2_mod.bone_frame(G_b2, R)
            l_target = asset.bone_l_rest * np.float32((1.0 - 0.24 * curl_flex) * l_air)
            d_len = v_cur * (l_target / l_cur - np.float32(1.0))[:, None]
            R_mid = np.float32(0.5) * (R_bn[asset.bone_p] + R_bn[asset.bone_c])
            d_ang = (R_mid @ asset.bone_d_rest[:, :, None])[:, :, 0] - v_cur
            corr = (
                d_len * np.float32(params["joint_len"] * jl_air)
                + d_ang * np.float32(params["joint_ang"] * (1.0 - 0.85 * curl_flex))
            )
            if hurt is not None:
                hurt.apply_deformation_and_bones(body, dt, centers, R, S, M, v_cur, l_cur, corr, params)
        # Anatomical bone angle cones in Play Room (prevent limbs/head from folding inside-out;
        # disabled in Range so stage bands, launch loads, and barrier forces stay bit-exact with main)
        if pin_cluster_w is None and not self._range.on:
            u_ref = (R[asset.bone_p] @ asset.bone_d_rest[:, :, None])[:, :, 0] / np.maximum(
                np.float32(1e-4), asset.bone_l_rest
            )[:, None]
            u_cur = v_cur / l_cur[:, None]
            cos_a = (u_cur * u_ref).sum(axis=1)
            over_cone = cos_a < _BONE_CONE_COS
            if over_cone.any():
                oi = np.flatnonzero(over_cone)
                ur = u_ref[oi]
                uc = u_cur[oi]
                tang = uc - cos_a[oi, None] * ur
                t_len = np.sqrt((tang * tang).sum(axis=1))
                bad = t_len < np.float32(1e-3)
                if bad.any():
                    fb = R[asset.bone_p[oi[bad]], :, 2]
                    fb = fb - (fb * ur[bad]).sum(axis=1)[:, None] * ur[bad]
                    fn = np.maximum(np.float32(1e-4), np.sqrt((fb * fb).sum(axis=1)))
                    tang[bad] = fb / fn[:, None]
                    t_len[bad] = np.float32(1.0)
                u_cone = _BONE_CONE_COS[oi, None] * ur + _BONE_CONE_SIN[oi, None] * (tang / t_len[:, None])
                cone_w = np.minimum(np.float32(0.65), (_BONE_CONE_COS[oi] - cos_a[oi]) * np.float32(2.6))
                corr[oi] += (u_cone * l_cur[oi, None] - v_cur[oi]) * cone_w[:, None]
        dc_bone = asset.bone_scatter @ corr
        if pin_cluster_w is not None and not grabbed:
            # A nail wins over inter-part shape recovery for the cluster(s) it holds,
            # leaving light elastic tension so stretched limbs stay where the player pinned them.
            dc_bone *= (np.float32(1.0) - np.float32(0.85) * pin_cluster_w)[:, None]
        c_goal = centers[:n_p] + dc_bone

        # Fold cluster-graph traveling wave directly into c_goal (ZERO extra per-vertex matmul!)
        gamma = 2.302585 / max(0.08, params["ring_time"])
        w_gain = params["wave_gain"]
        if w_gain > 0.0 and float(np.max(np.abs(body.wave_vel))) > 1e-3:
            neigh_w = asset.cluster_adj @ body.wave_vel
            wave_push = (neigh_w - body.wave_vel) * np.float32(w_gain)
            c_goal = c_goal + wave_push * np.float32(0.015)
            w_decay = np.float32(math.exp(-1.6 * gamma * dt))
            body.wave_vel = (np.float32(0.55) * neigh_w + np.float32(0.45) * body.wave_vel) * w_decay

        # 4b. Bounded-power body reflexes (cower, brace/limp, floor scramble/curl, gentle lean)
        omega0_base = params["omega0"]
        k_base_nom = float(omega0_base * omega0_base * force_scale)
        c_goal, reflex_stiff_mul, pose_suppress = self._apply_body_reflexes(
            body,
            asset,
            dt,
            sim_time,
            up_vec,
            centers,
            prev_centers,
            R,
            M,
            c_goal,
            k_base_nom,
            grabbed,
        )
        # The Range: spread (finger held) or tuck (finger up) in flight
        c_goal = self._range.flight_pose(body, asset, dt, centers, prev_centers, c_goal, k_base_nom, R, params)
        if b2 is not None:  # Body 2: a flat Boop is limp (server/body2.py)
            reflex_stiff_mul *= body2_mod.limp_mul(b2)
        act = self._range.act_body(body)  # a held act or its pop (server/range_acts.py): None with none
        if act is not None:
            reflex_stiff_mul *= act[0]  # the stiffness of his whole body
            gamma *= act[1]  # the damping of his ring
        if b2 is not None:  # Body 2: air^2 times his tension sets his bounce (server/body2_air.py)
            body2_air.firmness(b2, act[0] if act is not None else 1.0)

        # ONE single fused BLAS SGEMM computes part clusters + global cluster blend simultaneously!
        # Far from the origin (Range > 64 m), shift x by x_shift before the SGEMM so float32
        # weights summing to ~1 never multiply large x coordinates (1 km+) and inject sub-mm noise.
        goal_rhs = getattr(self, "_goal_rhs_buf", None)
        if goal_rhs is None or goal_rhs.shape[0] != 4 * n_p + 4:
            goal_rhs = np.empty((4 * n_p + 4, 3), dtype=np.float32)
            self._goal_rhs_buf = goal_rhs
        if x_shift is not None:
            goal_rhs[:n_p] = c_goal - x_shift[None, :]
            goal_rhs[4 * n_p] = centers[n_p] - x_shift
        else:
            goal_rhs[:n_p] = c_goal
            goal_rhs[4 * n_p] = centers[n_p]
        goal_rhs[n_p : 4 * n_p] = M[:n_p].transpose(0, 2, 1).reshape(3 * n_p, 3)
        goal_rhs[4 * n_p + 1 :] = M[n_p].T
        if G_b2 is not None:  # Body 2's air: the goal is G @ M @ rest (server/body2.py goal_matrix)
            goal_rhs[n_p : 4 * n_p] = goal_rhs[n_p : 4 * n_p] @ G_b2
            goal_rhs[4 * n_p + 1 :] = goal_rhs[4 * n_p + 1 :] @ G_b2
        goal = getattr(self, "_goal_buf", None)
        if goal is None or goal.shape != pos.shape:
            goal = np.empty_like(pos)
            self._goal_buf = goal
        if core is not None:
            core.goal_product(W_fused_use, goal_rhs, goal)  # the same sums (server/soft_core.py)
        else:
            np.matmul(W_fused_use, goal_rhs, out=goal)
        if pin_cluster_w is not None and not grabbed:
            # Attenuate whole-body global rest-pose pull on nailed part clusters so pulled limbs
            # keep their full local 3D shape at the nail instead of snapping back toward the torso.
            c_goal_g = (c_goal - x_shift[None, :]) if x_shift is not None else c_goal
            goal_part = asset.W_part @ c_goal_g + asset.Wq_part_flat @ goal_rhs[n_p : 4 * n_p]
            pin_v_w = asset.W_part @ pin_cluster_w
            goal += (goal_part - goal) * (np.float32(0.88) * pin_v_w)[:, None]

        # 5. Smooth, critically-damped upright stance & balance (§9: stands proudly at rest,
        # never collapses under 1G gravity, NEVER pogo-sticks, and turns OFF when dazed/grabbed/airborne!)
        pose_want = (
            self._pose_on
            and body.touching_support
            and grav_mag >= 2.0
            and body.dazed_timer <= 0.0
            and body.mood.stun_timer <= 0.0
            and body.state != STATE_FROZEN
            and not grabbed
            and not pinned_core
            and body.core_speed < 0.85
            and pose_suppress < 0.99
            and (hurt is None or (not hurt.ko and not hurt.has_broken_leg))
        )
        if pose_want:
            body.pose_blend = min(1.0, body.pose_blend + 3.0 * dt)
        else:
            body.pose_blend = max(0.0, body.pose_blend - 10.0 * dt)

        eff_pose_blend = body.pose_blend * max(0.0, 1.0 - pose_suppress)
        # Compute vertical COM velocity ONCE before steps 5/5b when needed (avoids duplicate matvec!)
        vy_com_cached: float | None = None
        stand_a_applied = 0.0
        if body.pose_blend > 1e-3 and pose_suppress < 0.99:
            up_dot = float(R[1, 0, 1] * up_vec[0] + R[1, 1, 1] * up_vec[1] + R[1, 2, 1] * up_vec[2])
            # Critically-damped leg-muscle support keeps upright Boop from collapsing under 1G gravity
            # (turns off during heavy drop/wall impacts via dazed_timer so splats stay huge!)
            stand_blend = body.pose_blend * max(0.15, 1.0 - 0.65 * pose_suppress)
            if up_dot > (0.50 if body.mood.scramble_level > 0.2 else 0.72):
                if up_vec[1] > 0.5:
                    y_def = float(asset.rest_com[1]) - (float(centers[n_p, 1]) - body.support_y)
                    if y_def > 0.0:
                        vy_com_cached = float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        # k_stand = 900, c_stand = 60 (exact critical damping -> zero bounce/pogo!)
                        a_up = min(22.0, max(0.0, 900.0 * y_def - 60.0 * vy_com_cached) * stand_blend * force_scale)
                        dv_y = a_up * dt
                        vel[:, 1] += np.float32(dv_y)
                        vy_com_cached += dv_y
                        stand_a_applied = a_up
                elif up_vec[1] < -0.5:
                    target_y = float(self._room_max[1]) - float(asset.rest_com[1])
                    y_def = float(centers[n_p, 1]) - target_y
                    if y_def > 0.0:
                        vy_com_cached = float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        a_dn = min(22.0, max(0.0, 900.0 * y_def + 60.0 * vy_com_cached) * stand_blend * force_scale)
                        dv_y = a_dn * dt
                        vel[:, 1] -= np.float32(dv_y)
                        vy_com_cached -= dv_y
                        stand_a_applied = a_dn
            # Passive planted-foot horizontal braking once standing upright: stops post-scramble
            # skating / inverted-pendulum drift without adding energy (0.0 J active work, off during cower/brace/hits).
            if (
                up_dot > 0.78
                and stand_blend > 0.05
                and body.touching_support
                and body.core_speed > 0.10
                and body.mood.cower_level < 0.05
                and body.mood.brace_level < 0.05
            ):
                h_brake = np.float32(math.exp(-4.8 * stand_blend * dt))
                if abs(float(up_vec[1])) > 0.5:
                    vel[:, 0] *= h_brake
                    vel[:, 2] *= h_brake
                elif abs(float(up_vec[0])) > 0.5:
                    vel[:, 1] *= h_brake
                    vel[:, 2] *= h_brake
                else:
                    vel[:, 0] *= h_brake
                    vel[:, 1] *= h_brake
            # Pure rotational balance around current COM (in-place multiply eliminates 2x (3004,3) temp allocs)
            if eff_pose_blend > 1e-3 and (up_dot < 0.9985 or body.getup_timer > 0.0):
                R_up = _rotation_align_up(R[1], up_vec)
                pg_center = centers[n_p]
                if up_dot < 0.75:
                    pg_center = pg_center.copy()
                    if up_vec[1] > 0.5:
                        est_min_y = float(pg_center[1]) - float(asset.rest_com[1]) - body.support_y
                        if est_min_y < -0.01:
                            pg_center[1] += min(0.015, -est_min_y * 0.22)
                    elif up_vec[1] < -0.5:
                        est_max_y = float(pg_center[1]) + (0.40 - float(asset.rest_com[1]))
                        ceil_y = float(self._room_max[1])
                        if est_max_y > ceil_y + 0.01:
                            pg_center[1] -= min(0.015, (est_max_y - ceil_y) * 0.22)
                tilt_w = max(min(1.0, (1.0 - up_dot) * 14.0), 0.35 if body.getup_timer > 0.0 else 0.0)
                pg = np.float32(params["pose_gain"] * force_scale * eff_pose_blend * tilt_w)
                goal *= np.float32(1.0 - pg)
                pg_c = (pg_center - x_shift) if x_shift is not None else pg_center
                goal += (pg_c * pg)[None, :]
                goal += asset.q_global @ (R_up.T * pg)

        # 5b. Strictly passive gravity-support floor reaction (when NOT fully upright-standing):
        # Smoothly hands off to stand_blend as pose_blend -> 1.0, strictly 0 at upright idle,
        # gated to core_speed < 0.95 and vy_com <= 0.02 (ZERO positive work, ZERO bounce, ZERO lift,
        # ZERO effect on wall/floor impact peak squash S2!), balancing 98% of static weight on the floor.
        up_dot_fl = float(R[1, 0, 1] * up_vec[0] + R[1, 1, 1] * up_vec[1] + R[1, 2, 1] * up_vec[2])
        if (
            grav_mag >= 2.0
            and (body.pose_blend < 0.96 or up_dot_fl < 0.88)
            and body.core_speed < 0.95
            and (not grabbed)
            and (not pinned_core)
            and body.state != STATE_FROZEN
        ):
            spd_g = max(0.0, min(1.0, (0.95 - body.core_speed) / 0.35))
            if up_vec[1] > 0.5:
                floor_y = max(float(self._room_min[1]), body.support_y)
                if float(pos[:, 1].min()) <= floor_y + 0.006:
                    pen_fl = floor_y - float(goal[:, 1].min())
                    if pen_fl > 0.0:
                        vy_com = (
                            vy_com_cached
                            if vy_com_cached is not None
                            else float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        )
                        if vy_com <= 0.02:
                            calm_fall = max(0.0, min(1.0, 1.0 - max(0.0, -vy_com - 0.30) / 0.80)) * spd_g
                            if calm_fall > 0.0:
                                a_fl = min(
                                    0.98 * grav_mag,
                                    max(0.0, (3200.0 * pen_fl - 115.0 * vy_com) * calm_fall * force_scale),
                                )
                                if hurt is not None and (hurt.ko or hurt.has_broken_leg):
                                    a_fl *= 0.80
                                if a_fl > stand_a_applied:
                                    vel[:, 1] += np.float32((a_fl - stand_a_applied) * dt)
            elif up_vec[1] < -0.5:
                ceil_y = float(self._room_max[1])
                if float(pos[:, 1].max()) >= ceil_y - 0.006:
                    pen_fl = float(goal[:, 1].max()) - ceil_y
                    if pen_fl > 0.0:
                        vy_com = (
                            vy_com_cached
                            if vy_com_cached is not None
                            else float(asset.Wm_norm_T[n_p] @ vel[:, 1])
                        )
                        if vy_com >= -0.02:
                            calm_fall = max(0.0, min(1.0, 1.0 - max(0.0, vy_com - 0.30) / 0.80)) * spd_g
                            if calm_fall > 0.0:
                                a_fl = min(
                                    0.98 * grav_mag,
                                    max(0.0, (3200.0 * pen_fl + 115.0 * vy_com) * calm_fall * force_scale),
                                )
                                if a_fl > stand_a_applied:
                                    vel[:, 1] -= np.float32((a_fl - stand_a_applied) * dt)

        # 6. Second-order symplectic elastic force + gentle hardening + designed ring-time damping
        # Evaluate physical nail pull load from true elastic tension ||goal[v0] - nail_target||
        # (holds Boop's hanging weight easily; stretches & rips out with a pop when yanked hard!)
        surviving_nails: list[tuple[_PinSlot, np.ndarray]] = []
        if breakable_nails:
            vattr_dmg = False
            soft_p_rip = soft_party(body.body_id, body.piece_id)
            for slot, pin in breakable_nails:
                ids = pin.tet_verts
                v0 = int(ids[0])
                # Elastic pull vector: how far the rest of Boop is trying to pull v0 away from the nail
                pull_vec = goal[v0] - pin.target
                pull_dist = float(np.linalg.norm(pull_vec))
                if pin.being_dragged:
                    pin.load = 0.0
                    surviving_nails.append((pin, pin.target.copy()))
                    continue
                if grabbed:
                    # Active Hand yank: include global body stretch and external grab spring tension
                    # so yanking Boop hard away from a nail stretches the nailed flesh and rips cleanly.
                    global_v0 = centers[n_p] + R[n_p] @ asset.q_global[v0]
                    g_vec = global_v0 - pin.target
                    g_dist = float(np.linalg.norm(g_vec))
                    if g_dist * 0.78 > pull_dist:
                        pull_vec = g_vec
                        pull_dist = g_dist * 0.78
                    if self._grab is not None and self._grab.body_id == body.body_id:
                        gv0 = int(self._grab.tet_vert)
                        grab_stretch = self._grab.target - pos[gv0]
                        away = self._grab.target - pin.target
                        away_n = float(np.linalg.norm(away))
                        if away_n > 1e-4:
                            tug = float(np.dot(grab_stretch, away / away_n))
                            if tug > 0.12:
                                pull_dist += (tug - 0.12) * 0.55
                                pull_vec = away
                    # No felt cap on the stretch (docs/MVP.md): a yank stretches the nailed
                    # limb far before the nail rips (was a rip at max(0.08, break_dist)).
                    base_break = max(0.08, pin.break_dist)
                    eff_break = base_break * nail_stretch_gain(float(self._room_max[0] - self._room_min[0]))
                else:
                    # Static multi-nail hanging/posing: strong steel hold so stretching 4 limbs
                    # holds 10 s+ with 0 unintended rip-outs, while extreme impacts still rip.
                    eff_break = max(0.75, pin.break_dist)
                    base_break = eff_break
                # Hanging weight alone produces ~0.06-0.14 m pull; a hard yank exceeds eff_break
                pin.load = pull_dist / eff_break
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
                    # Zero sag/slip while statically holding limbs (not grabbed); a taut cord
                    # that stretches with the pull when yanked by the Hand, up to the rip-out
                    # (no felt cap, docs/MVP.md: was 14 cm; the safety limit is SAFETY_STRETCH_M).
                    if grabbed:
                        slip = min(
                            SAFETY_STRETCH_M,
                            max(0.0, (pull_dist - 0.15 * base_break) * (0.16 / base_break)),
                        )
                    else:
                        slip = 0.0
                    anchor_pt = pin.target + (pull_vec / max(1e-5, pull_dist)) * np.float32(slip)
                    surviving_nails.append((pin, anchor_pt))
            if vattr_dmg:
                self._vattr_dirty = True

        # Reuse `goal` buffer in-place as `err = goal - pos` (zero extra 3004x3 allocation!)
        omega0 = params["omega0"]
        if compute_strain:
            body.has_vattr_mod = bool(body.vattr[:, 0].any() or body.vattr[:, 1].any())
        has_vattr_mod = body.has_vattr_mod
        dt32 = np.float32(dt)
        smooth_ok = not surviving_nails and (hurt is None or not hurt.tearing) and b2 is None
        # Body 2: the clusters' pull on each vertex (soft skin, firm core: server/body2.py stiff_map)
        stiff_v = hurt.vert_stiff_mul if hurt is not None else None
        if b2 is not None and self._b2_asset is not None and self._b2_asset.stiff is not None:
            stiff_v = self._b2_asset.stiff if stiff_v is None else stiff_v * self._b2_asset.stiff
        err2_core: np.ndarray | None = None
        if core is not None:
            # The compiled core: the error, err_max, the smoothing pass and err2 (server/soft_core.py)
            err2_core = getattr(self, "_err2_buf", None)
            if err2_core is None or err2_core.shape[0] != pos.shape[0]:
                err2_core = np.empty(pos.shape[0], dtype=np.float32)
                self._err2_buf = err2_core
            err_max = core.err_smooth(
                goal, pos, float(x_shift[0]) if x_shift is not None else 0.0, x_shift is not None, asset.nbr4,
                smooth_ok, body.core_speed > 0.8 or grabbed, err2_core,
            )
            err = goal
        else:
            if x_shift is not None:
                goal -= pos - x_shift[None, :]
            else:
                goal -= pos
            err = goal
            err_max = max(float(err.max()), -float(err.min()))
            # Fast 1-pass deformation-field cohesion ONLY during heavy slams/stretches (> 5.5 cm):
            # keeps skin plump and fold-free with no blur at rest. Skipped on a nailed body, so that
            # pinned limbs never jitter against the nail constraint.
            if err_max > 0.055 and smooth_ok and (err_max > 0.12 or body.core_speed > 0.8 or grabbed):
                nbr = asset.nbr4
                err_avg = err[nbr[:, 0]]
                err_avg += err[nbr[:, 1]]
                err_avg += err[nbr[:, 2]]
                err_avg += err[nbr[:, 3]]
                err_avg *= np.float32(0.25)
                d_smooth = (err - err_avg) * np.float32(0.18)
                pos += d_smooth
                err -= d_smooth
        err2_cached: np.ndarray | None = None
        need_err2 = (
            compute_strain
            or (self._range.on and body.body_id == 0 and self._range.phase == "flight")
            or stiff_v is not None
            or (not has_vattr_mod and not (err_max < 0.045 and (float(omega0 * omega0 * force_scale * reflex_stiff_mul) * dt * dt) <= 0.16))
        )
        if need_err2:
            if err2_core is not None:
                err2_cached = err2_core
            else:
                err2_cached = err[:, 0] * err[:, 0] + err[:, 1] * err[:, 1] + err[:, 2] * err[:, 2]
        # Body 2: the clusters pull each vertex with its own stiffness (DEPTH_K), so the energy that
        # the springs hold is 0.5 * omega0^2 * m * k_v * |err|^2 (Body 1: k_v = 1).
        err2_strain = err2_cached
        if b2 is not None and err2_cached is not None and self._b2_asset is not None and self._b2_asset.stiff is not None:
            err2_strain = err2_cached * self._b2_asset.stiff
        if compute_strain:
            # Elastic potential energy of the clustered solver (J) once per tick (board issue 19)
            assert err2_strain is not None
            body.strain_energy = float(0.5 * (omega0 * omega0) * float(np.dot(asset.vert_mass, err2_strain)))
        if self._range.on:  # the crush of each part (server/range_world.py, "The measures of the body")
            self._range.strain_sample(body, err, omega0, err2=err2_strain)
        if core is not None and (hurt is not None or not has_vattr_mod):
            # The compiled core: the same elastic push as the NumPy lines below (server/soft_core.py)
            k_base = float(omega0 * omega0 * force_scale * reflex_stiff_mul)
            if stiff_v is not None:
                el_mode = 2
            elif err_max < 0.045 and (k_base * dt * dt) <= 0.16:
                el_mode = 0
            else:
                el_mode = 1
            core.elastic(
                vel, err, err2_core, stiff_v, el_mode,
                k_base * dt, k_base, params["hardening"], 1.0 / (0.085 * 0.085), dt, dt * dt, dt * dt,
            )
        elif stiff_v is not None and (hurt is not None or not has_vattr_mod):
            k_base = float(omega0 * omega0 * force_scale * reflex_stiff_mul)
            err2 = err2_cached if err2_cached is not None else np.einsum("ij,ij->i", err, err)
            inv_r2 = np.float32(1.0 / (0.085 * 0.085))
            h_mul = np.float32(1.0) + np.float32(params["hardening"]) * np.minimum(
                np.float32(3.5), err2 * inv_r2
            )
            k_eff = np.float32(k_base) * h_mul * stiff_v
            if float(k_eff.max()) * (dt * dt) > 0.16:
                safe_inv = np.float32(1.0) / (
                    np.float32(1.0)
                    + np.maximum(np.float32(0.0), k_eff * np.float32(dt * dt) - np.float32(0.14))
                )
                vel += err * (k_eff * dt32 * safe_inv)[:, None]
            else:
                vel += err * (k_eff * dt32)[:, None]
        elif has_vattr_mod:
            frost_f = body.vattr[:, 0].astype(np.float32) * np.float32(1.0 / 255.0)
            soft_f = body.vattr[:, 1].astype(np.float32) * np.float32(1.0 / 255.0)
            om_v = np.full(len(pos), omega0, dtype=np.float32)
            om_v[asset.surf_vert_ids] = np.clip(
                omega0 * (np.float32(1.0) + np.float32(1.45) * frost_f - np.float32(0.50) * soft_f),
                np.float32(18.0),
                np.float32(130.0),
            )
            k_eff = (om_v * om_v) * np.float32(force_scale * reflex_stiff_mul)
            if stiff_v is not None:
                k_eff = k_eff * stiff_v
            k_dt2_max = float(k_eff.max()) * (dt * dt)
            if k_dt2_max > 0.16:
                safe_inv = np.float32(1.0) / (
                    np.float32(1.0) + np.maximum(np.float32(0.0), k_eff * np.float32(dt * dt) - np.float32(0.14))
                )
                vel += err * (k_eff * dt32 * safe_inv)[:, None]
            else:
                vel += err * (k_eff * dt32)[:, None]
        else:
            k_base = float(omega0 * omega0 * force_scale * reflex_stiff_mul)
            # Fast-path linear symplectic step when all displacements are moderate (< 4.5 cm):
            # skips err2 einsum & h_mul allocation completely!
            if err_max < 0.045 and (k_base * dt * dt) <= 0.16:
                err *= np.float32(k_base * dt)
                vel += err
            else:
                err2 = err2_cached if err2_cached is not None else np.einsum("ij,ij->i", err, err)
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
        # Extra passive viscoelastic internal friction only once post-impact creep is fully engaged (Gummy)
        creep_damp = (
            1.0 + min(1.4, creep_mag * 6.0)
            if (creep_mag > 0.015 and body.plastic_engage >= 0.95 and body.core_speed < 0.8)
            else 1.0
        )
        keep_def = np.float32(math.exp(-params["damp_mul"] * creep_damp * gamma * dt))
        keep_air = np.float32(self._range.keep_air(dt))  # 1 in the Range: the real air replaces it
        add_rig = np.float32(keep_air - keep_def)
        spin_max = self._range.spin_limit(BODY_SPIN_SAFETY_RADS)  # no felt cap in the room (was 14 rad/s)
        # The one safety limit on a vertex speed (server/limits.py; was 1.4 x 15 = 21 m/s, a felt cap).
        # The Range keeps its own measured limit (server/range_world.py). The zero-alloc min/max
        # check skips the einsum on almost every substep.
        v_lim = self._range.vertex_speed_limit(SAFETY_SPEED_MS)
        v_lim_axis = v_lim * 0.577
        pos_before_pin = pos.copy() if surviving_nails else None
        if (
            core is not None
            and not surviving_nails
            and self._range.on
            and prev_centers.dtype == np.float32
            and prev_centers.flags.c_contiguous
        ):
            # The compiled core: v_g, the spin, the damping, the speed limit, the internal-force
            # balance of the Range and the position advance in one call, as the lines below
            # (server/soft_core.py ring_tail).
            w_end, alive_end = self._range.internal_end_rows(body, v_mark)
            core.ring_tail(
                vel, pos, core.row(Wm_norm_T_use, n_p), centers, prev_centers, n_p, np.float32(inv_dt),
                asset.cluster_mass, asset.cluster_rest_radii, spin_max, keep_def, add_rig, v_lim_axis,
                v_lim * v_lim, v_lim, core.ptr(w_end) if w_end is not None else 0,
                v_mark if w_end is not None else None, alive_end, True, dt32, None,
            )
        else:
            if core is not None:
                v_g = core.row_dot(core.row(Wm_norm_T_use, n_p), vel)  # the same sum (server/soft_core.py)
            else:
                v_g = Wm_norm_T_use[n_p] @ vel  # (3,)
            if core is not None and prev_centers.dtype == np.float32 and prev_centers.flags.c_contiguous:
                # The compiled core: the same dot products (server/soft_core.py spin_sums)
                lx, ly, lz, i_rc, i_rad = core.spin_sums(
                    centers, prev_centers, n_p, v_g, np.float32(inv_dt), asset.cluster_mass, asset.cluster_rest_radii
                )
                I_eff = i_rc + i_rad * 0.65 + 1e-3
            else:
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
            if om2 > spin_max * spin_max:
                sc_om = spin_max / math.sqrt(om2)
                ox *= sc_om
                oy *= sc_om
                oz *= sc_om
            skew_T_s: np.ndarray | None = None
            if om2 > 0.08:
                ar = float(add_rig)
                skew_T_s = np.array(
                    [[0.0, oz * ar, -oy * ar], [-oz * ar, 0.0, ox * ar], [oy * ar, -ox * ar, 0.0]],
                    dtype=np.float32,
                )
            if core is not None and not surviving_nails and self._range.on:
                # The compiled core: the damping, the speed limit, the internal-force balance of the
                # Range and the position advance, as the NumPy lines below (server/soft_core.py).
                w_end, alive_end = self._range.internal_end_rows(body, v_mark)
                core.step_tail(
                    vel, pos, float(keep_def), v_g * add_rig, skew_T_s is not None,
                    centers[n_p] if skew_T_s is not None else None, skew_T_s, v_lim_axis, v_lim * v_lim, v_lim,
                    core.ptr(w_end) if w_end is not None else 0, v_mark if w_end is not None else None, alive_end,
                    True, float(dt32), None,
                )
            else:
                vel *= keep_def
                vel += v_g[None, :] * add_rig
                if skew_T_s is not None:
                    np.subtract(pos, centers[n_p][None, :], out=err)
                    tmp3 = getattr(self, "_tmp3_buf", None)
                    if tmp3 is None or tmp3.shape != pos.shape:
                        tmp3 = np.empty_like(pos)
                        self._tmp3_buf = tmp3
                    np.matmul(err, skew_T_s, out=tmp3)
                    vel += tmp3
                if float(vel.max()) > v_lim_axis or float(vel.min()) < -v_lim_axis:
                    speed2 = np.einsum("ij,ij->i", vel, vel)
                    over = speed2 > (v_lim * v_lim)
                    if np.any(over):
                        vel[over] *= (np.float32(v_lim) / np.sqrt(speed2[over]))[:, None]
                # The body may fly at absurd speed, but its shape changes at most at BODY_SHAPE_SPEED_MS.
                # Not in the Range: its absolute vertex limit above does this job, as measured.
                if not self._range.on:
                    _clamp_shape_speed(vel, asset.vert_mass, asset.total_mass, BODY_SHAPE_SPEED_MS)

                self._range.internal_end(body, vel, v_mark)
                # Symplectic position advance
                tmp_p = getattr(self, "_tmp3_buf", None)
                if tmp_p is None or tmp_p.shape != pos.shape:
                    tmp_p = np.empty_like(pos)
                    self._tmp3_buf = tmp_p
                np.multiply(vel, dt32, out=tmp_p)
                pos += tmp_p
        b2_step = dt if b2_dt is None else b2_dt
        if b2 is not None and b2_step > 0.0:  # Body 2: the breath, the skin and the waves (server/body2.py)
            assert self._b2_asset is not None
            edge_alive, closed = self._b2_skin_alive(body)
            dent_k = float(params.get("b2_dent", 0.0))  # Dough only: Gummy and the rest keep volume
            b2.plastic_vol = (
                1.0 + dent_k * (body2_mod.plastic_volume(body.plastic_F, n_p, asset.cluster_mass) - 1.0)
                if dent_k > 0.0 else 1.0
            )
            held = body2_mod.nail_held(self._b2_asset, [pin for pin, _a in surviving_nails])
            body2_mod.project(self._b2_asset, b2, pos, vel, b2_step, centers[n_p], edge_alive, closed, held)
        self._range.contacts_begin(body, vel)  # the contact impulse on each part (server/range_world.py)

        # Post-step XPBD nail constraint projection: derives velocity directly from actual
        # projected displacement (dx/dt) so multi-nailed limbs hold statically with zero jitter!
        if surviving_nails and pos_before_pin is not None:
            for pin, anchor_pt in surviving_nails:
                ids = pin.tet_verts
                v0 = int(ids[0])
                corr_n = anchor_pt - pos[v0]
                w_nb = pin.tet_weights
                alpha = np.float32(0.70 if grabbed else (0.88 if pin.being_dragged else 0.96))
                pos[ids] += (w_nb * alpha)[:, None] * corr_n[None, :]
            # True XPBD consistent velocity across the body so pinned limbs settle cleanly to 0 m/s!
            if not grabbed and self._dragging_pin_slot is None:
                vel[:] = (pos - pos_before_pin) * np.float32(inv_dt * math.exp(-7.5 * dt))
            else:
                for pin, _anchor_pt in surviving_nails:
                    ids = pin.tet_verts
                    vel[ids] = (pos[ids] - pos_before_pin[ids]) * np.float32(inv_dt)
        # Body 2's look at the contacts: the hold mask for the next pass, and a hard contact's wave.
        # In a split with no mask to set and a wave that cools, there is nothing to look for (the
        # same bits; in the Range's launch most splits are such)
        b2_look = b2 is not None and (b2_free or b2.wave_cool <= 0.0)
        if b2_look:  # after the nails: a nail's hold is not a contact
            assert self._b2_asset is not None
            body2_mod.contacts_begin(b2, vel, self._b2_asset)

        if b2 is not None:  # the gas behind his skin: a bounce or a splat, and a flat Boop slides (body2_air.py)
            params = body2_air.contact_params(params, b2)

        # 7. Room 6-plane contacts (COM proximity cull avoids scanning all 3004 verts on distant walls!)
        contact_pairs = 0
        touching_support = False
        restit = params["restitution"]
        fric = params["friction"]
        splat_k = params["splat_k"]

        cx_b, cy_b, cz_b = float(centers[n_p, 0]), float(centers[n_p, 1]), float(centers[n_p, 2])
        if self._range.on:  # a sprung lane surface (the Range's bounce level)
            restit, fric = self._range.surface_params(restit, fric, cx_b)
        r_min = self._room_min
        r_max = self._room_max
        # Generous reach so even a violently stretched / shaken limb never bypasses room containment
        reach = 0.95 if (grabbed or self._pins) else 0.58
        glue_updated = False

        range_on = self._range.on
        room_planes = (
            (0, 1, float(r_min[1]), 1.0, cy_b - reach < r_min[1]),
            (1, 1, float(r_max[1]), -1.0, (not range_on) and (cy_b + reach > r_max[1])),
            (2, 0, float(r_min[0]), 1.0, cx_b - reach < r_min[0]),
            (3, 0, float(r_max[0]), -1.0, (not range_on) and (cx_b + reach > r_max[0])),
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
            if self._range.on:
                hit_idx = self._range.room_plane_hits(plane_id, pos, hit_idx)
            if hurt is not None and hurt.detached_parts and len(hit_idx):
                hit_idx = hit_idx[hurt.alive_mask[hit_idx]]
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
                        # Impulse-weighted mean closing speed of the touching patch (board issue 19)
                        v_close_touching = float(np.sum(imp_per_v * s_rv) / total_imp)
                        rep_imp = total_imp
                        if b2 is not None and body.body_id == 0 and body2_air.slumping(self._air_play, body.core_speed):
                            rep_imp = total_imp * body2_air.SLUMP_REPORT  # his own blow-out: a flop, not a slam
                        self._add_impact(
                            impact_acc,
                            soft_p,
                            plane_party(plane_id),
                            body.body_id,
                            rep_imp,
                            w_pos,
                            normal,
                            v_close_touching,
                            False,
                            peak_force=rep_imp / dt,
                        )

            is_sticky = plane_id in self._sticky_surfaces
            tan_keep = 0.08 if is_sticky else max(0.35, 1.0 - fric * 0.30)
            if (not is_sticky) and body.core_speed < 1.2:
                if body.mood.curl_level > 0.2:
                    # Hunkered fetal curl grips the floor passively instead of inchworm-scooting
                    tan_keep = min(tan_keep, 0.25)
                elif body.mood.cower_level > 0.1 and body.core_speed < 0.8:
                    # Planted feet grip the floor during cower so Boop ducks in place instead of sliding
                    tan_keep = min(tan_keep, 0.22)
            if not is_nom_dt:
                tan_keep = tan_keep ** min(dt_ratio, 3.0)
            for t_ax in (0, 1, 2):
                if t_ax != axis:
                    v_pre = vel[hit_idx, t_ax]
                    vt = v_pre * tan_keep
                    # Static Coulomb friction stiction eliminates slow micro-slip creep at rest
                    if not is_sticky:
                        stiction_v = 0.08 if (not grabbed and body.core_speed < 0.25) else 0.03
                        stuck = np.abs(vt) < stiction_v
                        if np.any(stuck):
                            pos[hit_idx[stuck], t_ax] -= v_pre[stuck] * dt32
                            vt = np.where(stuck, np.float32(0.0), vt)
                    vel[hit_idx, t_ax] = vt
            if is_sticky:
                vel[hit_idx, axis] *= 0.1
                s_idx = asset.global_to_surf[hit_idx]
                s_idx = s_idx[s_idx >= 0]
                if len(s_idx):
                    body.vattr[s_idx, 2] = np.maximum(body.vattr[s_idx, 2], 235)
                    glue_updated = True

        if glue_updated:
            self._vattr_dirty = True

        # 7b. Pieces placed with the room builder (server/room_build.py). The floor is the
        # support height, unless a piece under the feet raises it. Then the Range's launcher and
        # objects, then the pieces (the room's and the Range rig's).
        body.support_y = float(self._room_min[1])
        if self._range.on:
            cp_r, sup_r = self._range.object_contacts(
                self, body, asset, pos, vel, dt, impact_acc, params, grabbed, up_vec, centers[n_p], v_lim
            )
            contact_pairs += cp_r
            touching_support = touching_support or sup_r
        if (self._build.space._active or self._build.space._catches) and not self._range.on:
            contact_pairs += self._build.soft_shell(self, body, asset, dt, impact_acc)  # room mattresses
            cp_b, sup_b = self._build.space.collide_body(
                self, body, asset, dt, impact_acc, params, grabbed, up_vec, centers[n_p], v_lim
            )
            contact_pairs += cp_b
            touching_support = touching_support or sup_b
        if self._range.on:
            self._range.contacts_end(body, vel)  # the contact impulse on each part (server/range_world.py)

        # 8. Two-way soft-body <-> prop collisions
        inv_dt = 1.0 / dt
        prop_hit_any = False
        if self._props:
            for ps in self._props.values():
                cp = self._collide_body_prop(body, ps, asset, dt, inv_dt, impact_acc)
                if cp > 0:
                    contact_pairs += cp
                    prop_hit_any = True
            # Strict room-box safety clamp so a heavy prop can never push Boop outside a wall
            if prop_hit_any:
                box_lo, box_hi = self._range.contact_box(self._room_min, self._room_max)
                np.clip(pos, box_lo[None, :], box_hi[None, :], out=pos)
                if self._throw.fast_caps:
                    PropThrow.clamp_body_speed(vel, v_lim)

        if b2_look:  # a hard contact starts a pressure wave (server/body2.py)
            assert self._b2_asset is not None
            body2_mod.contacts_end(b2, vel, pos, self._b2_asset, free=b2_free)

        if hurt is not None:
            hurt.apply_post_contacts(body, dt, self._room_min)

        body.touching_support = touching_support
        if core is not None:
            core_vel = core.row_dot(core.row(asset.Wm_norm_T, 1), vel)  # the same sum (a new array)
            body.core_vel = core_vel
        else:
            core_vel = asset.Wm_norm_T[1] @ vel
            body.core_vel = core_vel.astype(np.float32, copy=True)
        body.core_speed = float(np.linalg.norm(core_vel))
        # Quiet rest velocity deadband: settles tiny idle floor micro-jitter only when truly idle,
        # never while any outside force, fan, prop, input, contact change, or grab is present.
        if touching_support:
            m_b = body.mood
            recent_input = (sim_time - self._last_external_action_time) < REST_DEADBAND_HOLD_S
            contact_changed = abs(contact_pairs - body.prev_contact_pairs) > 8
            v_cap = 0.030 if self._range.on else REST_DEADBAND_SPEED
            core_cap = 0.008 if self._range.on else 0.005
            if body.core_speed < core_cap and (not grabbed) and (not self._pins) and (not self._emitters) and (not ext_force_active) and (not prop_hit_any) and (not recent_input) and (not contact_changed):
                vmax_now = float(np.max(np.abs(vel)))
            else:
                vmax_now = v_cap + 1.0
            woke_up = (
                body.rest_sleep_s >= REST_DEADBAND_HOLD_S
                and vmax_now > body.sleep_vmax + REST_WAKE_JUMP
            )
            quiet_rest = (
                (not woke_up)
                and body.core_speed < core_cap
                and vmax_now < v_cap
                and err_max < 0.012
                and body.dazed_timer <= 0.0
                and m_b.stun_timer <= 0.0
                and m_b.reflex_mode == "idle"
                and m_b.scramble_level <= 0.005
                and m_b.cower_level <= 0.005
                and m_b.curl_level <= 0.005
                and m_b.brace_level <= 0.005
                and m_b.lean_level <= 0.005
                and (not self._range.on or self._range._piston is None)
            )
        else:
            vmax_now = 0.0
            quiet_rest = False
        if quiet_rest:
            body.rest_sleep_s = min(1.0, body.rest_sleep_s + dt)
            if body.rest_sleep_s >= REST_DEADBAND_HOLD_S:
                vel *= np.float32(math.exp(-40.0 * dt))
                vel[np.abs(vel) < np.float32(0.001)] = np.float32(0.0)
                core_vel = asset.Wm_norm_T[1] @ vel
                body.core_vel = core_vel.astype(np.float32, copy=True)
                body.core_speed = float(np.linalg.norm(core_vel))
                body.sleep_vmax = float(np.max(np.abs(vel)))
            else:
                body.sleep_vmax = vmax_now
        else:
            body.rest_sleep_s = 0.0
            body.sleep_vmax = 0.0
        if body.core_speed < 0.05 or body.rest_sleep_s > 0.0:
            if body.sleep_vel_end is None or body.sleep_vel_end.shape != vel.shape:
                body.sleep_vel_end = vel.copy()
            else:
                np.copyto(body.sleep_vel_end, vel)
            if body.prev_grav is None:
                body.prev_grav = grav.copy()
            else:
                np.copyto(body.prev_grav, grav)
        else:
            body.sleep_vel_end = None
            body.prev_grav = None
        body.prev_contact_pairs = contact_pairs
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
        if self._throw.sweep_start:
            self._throw.sweep(body, ps)  # a fast prop: back to its first touch (prop_throw.py)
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
            brace_l = body.mood.brace_level if (self._reflexes_on and body.mood.stun_timer <= 0.0) else 0.0
            e_base = body2_air.bounce(0.5 * (ps.restitution + _PRESET_PARAMS[body.preset]["restitution"]), body.b2)
            e = min(0.88, e_base + 0.05 * brace_l)
            m_v = asset.vert_mass[c_idx]
            m_v_sum = max(1e-6, float(m_v.sum()))
            v_close_mean = float(np.sum(m_v * c_vn) / m_v_sum)
            if ps.held or ps.kinematic:
                bat_spd = float(np.linalg.norm(ps.vel))
                if ps.kind == 3 and bat_spd > 0.35:
                    # Directional weighted bat swing: impulse follows the swing direction (< 12 deg)
                    # and scales monotonically with measured swing speed!
                    swing_dir = (ps.vel / bat_spd).astype(np.float32)
                    hit_dirs = c_n * np.float32(0.12) + swing_dir[None, :] * np.float32(0.88)
                    hd_norm = np.maximum(1e-6, np.linalg.norm(hit_dirs, axis=1, keepdims=True))
                    hit_dirs = (hit_dirs / hd_norm).astype(np.float32)
                    swing_dv = np.float32((0.95 + 0.55 * e) * bat_spd)
                    vel[c_idx] += hit_dirs * swing_dv
                    # Follow-through momentum wave into surrounding neighborhood proportional to swing speed
                    hit_center = pos[c_idx].mean(axis=0)
                    d2_bat = np.sum((pos - hit_center[None, :]) ** 2, axis=1)
                    w_bat = np.exp(-d2_bat / (0.16 * 0.16)).astype(np.float32)
                    follow_gain = np.float32(min(0.65, 0.14 + 0.055 * bat_spd))
                    vel += (w_bat[:, None] * swing_dir[None, :]) * np.float32(bat_spd * follow_gain)
                    imp_contact = (m_v * float(swing_dv))[:, None] * hit_dirs
                    imp_follow = (asset.vert_mass * w_bat * float(bat_spd * follow_gain))[:, None] * swing_dir[None, :]
                    imp_sum_vec = imp_contact.sum(axis=0) + imp_follow.sum(axis=0)
                    total_imp = float(np.linalg.norm(imp_sum_vec))
                    if total_imp > 1e-6:
                        w_pos = hit_center
                        w_n = (imp_sum_vec / total_imp).astype(np.float32)
                        rel_speed_true = float(bat_spd)
                        dv_v = np.full(len(c_idx), float(swing_dv), dtype=np.float32)
                    else:
                        dv_v = np.zeros(len(c_idx), dtype=np.float32)
                else:
                    # Held non-bat prop or slow touch: standard bounce
                    dv_v = (1.0 + e) * c_vn
                    vel[c_idx] += c_n * dv_v[:, None]
                    imp_vec = (m_v * dv_v)[:, None] * c_n
                    imp_mags = np.linalg.norm(imp_vec, axis=1)
                    total_imp = float(imp_mags.sum())
                    if total_imp > 1e-6:
                        w_pos = (pos[c_idx] * imp_mags[:, None]).sum(axis=0) / total_imp
                        w_n = imp_vec.sum(axis=0) / total_imp
                        rel_speed_true = float(np.sum(imp_mags * c_vn) / total_imp)
            else:
                # True 2-body reduced-mass impulse & closing speed of touching parts (board issue 19)
                m_contact = max(0.05, m_v_sum)
                # Co-contraction (brace) locks the core moderately so peak force rises ~15-60%
                brace_mass_mul = 1.0 + 0.36 * brace_l
                m_eff_body = min(asset.total_mass, m_contact * 3.5 * brace_mass_mul)
                m_reduced = (ps.mass * m_eff_body) / (ps.mass + m_eff_body)
                j_total = (1.0 + e) * m_reduced * v_close_mean
                coupling = ps.mass / (ps.mass + m_eff_body)
                dv_v = (1.0 + e) * c_vn * coupling
                vel[c_idx] += c_n * dv_v[:, None]

                imp_contact_vec = (m_v * dv_v)[:, None] * c_n
                imp_contact_sum = imp_contact_vec.sum(axis=0)
                ic_norm = float(np.linalg.norm(imp_contact_sum))
                n_avg_c = (
                    (imp_contact_sum / ic_norm).astype(np.float32)
                    if ic_norm > 1e-6
                    else c_n.mean(axis=0).astype(np.float32)
                )
                extra_j = max(0.0, j_total - ic_norm)
                if extra_j > 1e-5:
                    hit_c = pos[c_idx].mean(axis=0)
                    d2_c = np.sum((pos - hit_c[None, :]) ** 2, axis=1)
                    w_c = np.exp(-d2_c / (0.16 * 0.16)).astype(np.float32)
                    m_wc = float(np.sum(asset.vert_mass * w_c))
                    if m_wc > 1e-4:
                        vel += (w_c[:, None] * n_avg_c[None, :]) * np.float32(extra_j / m_wc)

                p_spd = float(np.linalg.norm(ps.vel))
                if ps.mass >= 2.0 and p_spd > 2.0:
                    # Heavy ball indents & wraps Boop visibly while keeping momentum exchange honest
                    wrap_w = min(0.55, coupling * 0.75)
                    vel[c_idx] = (1.0 - wrap_w) * vel[c_idx] + wrap_w * (ps.vel[None, :] * (1.0 + 0.30 * e))
                # Exact equal-and-opposite reaction impulse on the prop
                ps.vel -= n_avg_c * np.float32(j_total / ps.mass)
                ps.asleep = False

                total_imp = float(j_total)
                w_m = m_v * c_vn
                w_m_sum = float(w_m.sum())
                w_pos = (
                    (pos[c_idx] * w_m[:, None]).sum(axis=0) / w_m_sum
                    if w_m_sum > 1e-6
                    else pos[c_idx].mean(axis=0)
                )
                w_n = n_avg_c
                rel_speed_true = v_close_mean

            if total_imp > 1e-6:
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
                    float(rel_speed_true),
                    False,
                    peak_force=total_imp * inv_dt,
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
                            peak_force=imp / dt,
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

    def range_hello(self) -> dict[str, Any]:
        if getattr(self, "_asset", None) is not None:
            self._range.bind_asset(self._asset)  # the part of each surface vertex (the client's gear)
        return self._range.hello()

    def range_scene(self) -> dict[str, Any]:
        if getattr(self, "_asset", None) is not None:
            self._range.bind_asset(self._asset)  # a HELLO before the load had no part map: SCENE carries it
        return self._range.scene()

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
        mood_meta = [
            {
                "body": b.body_id,
                "fear": round(float(b.mood.fear), 3),
                "trust": round(float(b.mood.trust), 3),
                "stun": round(float(b.mood.stun_timer), 3),
                "mode": b.mood.reflex_mode,
            }
            for b in self._bodies
        ]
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
            reflexes=self._reflexes_on,
            body2=self._body2_on,
            air=float(self._air),
            mood=mood_meta,
            room=self._build.room_json(self),
            pieces=self._build.pieces_json(),
        )

    def _part_at_world(self, body: _SoftBody, asset: _BoopAsset, point: np.ndarray) -> str:
        """Resolve nearest anatomical part group for a world contact point."""
        spos = body.pos[asset.surf_vert_ids]
        d2 = np.sum((spos - point[None, :]) ** 2, axis=1)
        part_id = int(asset.surf_part[int(np.argmin(d2))])
        name = asset.part_names[part_id] if 0 <= part_id < len(asset.part_names) else ""
        return PART_GROUPS.get(name, name)

    def get_body_kinematics(self, body_id: int = 0) -> dict[str, Any]:
        """Return exact per-body mass (kg), core velocity vector (m/s), and strain energy (J)."""
        b = self._bodies[body_id]
        return {
            "body": b.body_id,
            "mass": float(b.mass),
            "core_vel": (float(b.core_vel[0]), float(b.core_vel[1]), float(b.core_vel[2])),
            "core_speed": float(b.core_speed),
            "strain_energy": float(b.strain_energy),
        }

    def force_report(self, out: TickOutput, events: Any) -> ForceReport:
        """Return true stand-in ForceReport directly for ``server/economy.py`` (board issue 19).

        Provides:
        - True per-(body, party) impulse, substep peak contact force, and touching-part closing speed.
        - True non-contact tool impulses (fan, vortex, shockwave, poke) as ``other='push', other_code=0``.
        - Per-body exact mass (kg), core velocity speed, centre, and clustered elastic strain energy (J).
        - Zero active reflex false positives (reflexes never emit push or impact samples).
        """
        asset = self._require_asset()
        g = self._gravity_vec()
        records_by_id = {int(rec.body): rec for rec in out.bodies}
        pinned = any(int(m.kind) in (MARKER_PIN, MARKER_ANCHOR) for m in out.markers)
        has_external = (
            pinned
            or bool(self._props)
            or bool(self._emitters)
            or self._grab is not None
            or (self._last_sim_time - self._last_external_action_time) <= 6.0
        )
        body_samples: list[BodySample] = []
        for b in self._bodies:
            rec = records_by_id.get(b.body_id)
            com = asset.Wm_norm_T[asset.n_part_clusters] @ b.pos
            flags = int(rec.flags) if rec is not None else 0
            # Reflex-only self-motion with no external player action must never trigger stretch pay
            raw_stretch = float(rec.tear_progress) if rec is not None else float(b.tear_progress)
            eff_stretch = raw_stretch if has_external else 0.0
            body_samples.append(
                BodySample(
                    body=b.body_id,
                    mass=float(b.mass),
                    speed=float(np.linalg.norm(b.core_vel)),
                    centre=(float(com[0]), float(com[1]), float(com[2])),
                    grabbed=bool(flags & BODY_FLAG_GRABBED),
                    supported=bool(flags & BODY_FLAG_SUPPORT),
                    frozen=(int(rec.state) == STATE_FROZEN) if rec is not None else (b.state == STATE_FROZEN),
                    pose_active=bool(flags & BODY_FLAG_POSE_ACTIVE),
                    state=int(rec.state) if rec is not None else int(b.state),
                    stretch=eff_stretch,
                    strain_energy=float(b.strain_energy),
                )
            )

        samples_out = (
            tuple(self._last_tick_force_samples)
            if has_external
            else tuple(s for s in self._last_tick_force_samples if s.other not in ("floor", "ceiling"))
        )
        return ForceReport(
            frame=self._last_frame,
            sim_time=float(self._last_sim_time),
            dt=float(self._last_step_dt),
            samples=samples_out,
            bodies=tuple(body_samples),
            tears=(),
            gravity=(float(g[0]), float(g[1]), float(g[2])),
            time_scale=float(self._time_scale),
            pinned=pinned,
            input_seq=int(self._last_input_seq),
            discontinuity=bool(out.discontinuity or self._last_tick_discontinuity),
            estimated=(),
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
