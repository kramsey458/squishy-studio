"""Long-flight aerodynamics, the Brick Viaduct stage, and the endless Open Field.

Pure simulation module (no I/O, no clock, no randomness): safe for both the desktop server and
Pyodide in the web preview (`scripts/build_preview.py`).

Three layers of flight on one input (Hold = spread/glide/flare, Release = tuck/dive):
1. Real outline drag at 60 Hz (`RangeWorld.air_forces`, scaled by `(1 - fairing * deploy)` when
   wings are deployed so bluff torso drag is not double-counted on top of wing drag).
2. Pose-Coupled Circulation Wing Polar (`compute_wing_polar`): reads Boop's real deformed hand
   span (`||c[5] - c[7]||`) and live angle of attack `alpha` against relative airflow
   `v_a = v_com - wind(com)`, computes a cambered pre-stall + smooth post-stall polar, caps lift
   at `1.9 g`, and distributes force across trunk and upper arms (zero force on fingertips to
   eliminate arm-tip flutter while flexing the wings visibly).
3. Airflow-Trimmed Glider Righting Reflex (`compute_glide_steer`): trims pitch to
   `clamp(max(gamma + 8.5 deg, +2.0 deg), -20 deg, +18 deg)` so cruise/apex gives peak L/D glide
   while holding Spread during a steep dive pitches the nose up into a high-lift airbrake flare.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .range_pieces import seg
from .range_pilot import PITCH_DOWN_MIN_DEG, PITCH_UP_MAX_DEG, STALL_NOSE_DROP

# ---------------------------------------------------------------------------
# Glide Suit tiers & aerodynamic constants
# ---------------------------------------------------------------------------

# Glide Suit tiers: (S_wing m^2, aspect ratio AR, parasitic C_D0, fairing drag cut, label). The
# steered glide (2026-12-10, server/range_pilot.py) adds two things to each tier: "control", the
# couple that his reflex may use to tip him (a share of the bare body's), and "stall", the stall
# angle of the wing (deg). A better suit is more wing, less drag and more control.
GLIDE_TIERS: tuple[dict[str, Any], ...] = (
    {"tier": 0, "name": "Bare", "S": 0.14, "AR": 3.2, "cd0": 0.055, "fairing": 0.38, "control": 1.0, "stall": 18.0},
    {"tier": 1, "name": "Paper Wings", "S": 0.28, "AR": 5.0, "cd0": 0.042, "fairing": 0.62, "control": 1.3, "stall": 19.0},
    {"tier": 2, "name": "Stunt Glider", "S": 0.42, "AR": 6.5, "cd0": 0.035, "fairing": 0.76, "control": 1.6, "stall": 20.5},
    {"tier": 3, "name": "Comet Wing", "S": 0.50, "AR": 8.5, "cd0": 0.028, "fairing": 0.86, "control": 2.0, "stall": 22.0},
)

ALPHA_TRIM_DEG = 8.5  # cruise angle of attack above flight path (near peak L/D)
FLARE_FLOOR_DEG = 2.0  # minimum nose pitch to horizon while spread -> automatic dive flare
PITCH_MAX_DEG = 18.0  # cap on nose pitch so high-speed climbs never loop
PITCH_MIN_DEG = -20.0
STALL_DEG = 18.0
CAMBER_DEG = 3.5
WING_G_MAX = 1.9
WING_G_MIN = -0.4
GLIDE_STEER_OMEGA = 11.0  # rad/s, critically damped pitch/roll righting reflex
GLIDE_STEER_COEFF = 0.26 * 0.45 * 0.35  # torque authority q * coeff
# His wing is his real body (2026-12-10). The membrane is the skin between his arms and his legs:
# - A lost or torn arm takes LIMB_ARM_SHARE of the wing, a leg LIMB_LEG_SHARE. A lost limb also
#   leaves a ragged edge: the wing's drag is LIMB_DRAG times as much.
# - A puffed Boop (Body 2's air, server/body2_air.py) has a bigger skin: the wing grows with his
#   air to the power PUFF_AREA_POW. With the balloon's lift he floats on a big, light wing.
# - A floppy wing flutters. The flutter is the speed of his limbs across the wing, relative to his
#   centre (from the solver's own clusters). The wing gives 1 / (1 + (flutter / FLUTTER_REF)^2) of
#   its lift, and the lost lift is drag. A soft material or a limp body rings more and glides worse.
LIMB_ARM_SHARE = 0.32
LIMB_LEG_SHARE = 0.18
LIMB_DRAG = 1.8
PUFF_AREA_POW = 0.67
FLUTTER_REF_MPS = 1.2
# A flutter under this costs nothing: a taut wing, and the wobble of his body after the launch (up to
# about 1 m/s; at 0.25 m/s that wobble took 60 % of the lift and changed the stages' hits)
FLUTTER_FREE_MPS = 1.5
FLUTTER_LP_K = 0.25  # the share of each air tick that the slow part of the limbs' motion follows
DEEP_STALL_DEG = 10.0
RISING_AIR_MPS = 4.0  # in air that rises faster than this the stall of a held nose-up does not count
DEEP_STALL_CL = 0.4
FLUTTER_LIMBS = (4, 5, 6, 7, 8, 9)
_ARM_PARTS = (3, 4)  # range_levels.PARTS: arm_l, arm_r
_LEG_PARTS = (5, 6)

# Long-range Sling tier (free-loadout long courses only; keeps paid 3-tier Sling untouched on S1-S6)
SLING_LONG_MPS = 32.6
SLING_LONG_STROKE_M = 1.02

# Fast run-end thresholds on long courses (Viaduct & Open Field)
LONG_REST_SPEED_MPS = 2.2
LONG_REST_HOLD_S = 0.25
LONG_REST_LOW_M = 0.34
LONG_CLEAR_SPEED_MPS = 4.0
LONG_CLEAR_HOLD_S = 0.35
LONG_STALL_S = 1.5
LONG_STALL_WALL_S = 0.65
# A hurt run on a long course ends when the limp body rests (LONG_REST_*), and at the latest this
# long after the break. So the run's distance is where he came to rest: the bar, the card and the
# record give one number, and the Field's window slides under him while he flies on. (2026-12-08:
# it was 1.0 s; the run ended at 28 m while the limp body flew on to 88 m.) The page's card waits
# as long at most (client/src/range_look/hurt.js HURT.cardLastS).
LONG_FAIL_END_S = 14.0
LONG_TURF_BRAKE_SPEED_MPS = 4.5
LONG_TURF_BRAKE_RATE = 4.2  # 1/s extra grounded drag below 4.5 m/s so landings finish briskly
FIELD_RUN_MAX_S = 300.0  # the Far Field: a flight of many kilometres takes minutes (it was 120 s)

# ---------------------------------------------------------------------------
# Cluster lift weights (flutter-free: 0% on hand_l=5 & hand_r=7, gentle upward bias on upper arms)
# ---------------------------------------------------------------------------


def wing_cluster_weights(asset: Any) -> np.ndarray:
    """Normalized per-cluster weights (P,) for wing polar forces: exact sum = 1, zero on hands."""
    cm = np.asarray(asset.cluster_mass, dtype=np.float64).copy()
    n_p = len(cm)
    scale = np.ones(n_p, dtype=np.float64)
    if n_p >= 8:
        scale[4] = 1.50  # upper_arm_l: gentle visible upward wing flex under lift/flare
        scale[6] = 1.50  # upper_arm_r
        scale[5] = 0.0   # hand_l: zero fingertip force -> zero flutter
        scale[7] = 0.0   # hand_r
    w = cm * scale
    tot = float(w.sum())
    if tot <= 1e-9:
        w = np.ones(n_p, dtype=np.float64) / max(1, n_p)
    else:
        w /= tot
    return w.astype(np.float32)


def glide_spec(tier: int) -> dict[str, Any]:
    i = max(0, min(len(GLIDE_TIERS) - 1, int(tier)))
    return GLIDE_TIERS[i]


# ---------------------------------------------------------------------------
# Layer 2 & Layer 3 flight physics (called from RangeWorld)
# ---------------------------------------------------------------------------


def wing_body(rw: Any, body: Any) -> tuple[float, float]:
    """The share of his wing that his body has now (lost limbs, puff) and the drag factor of a
    ragged edge."""
    share = 1.0
    drag = 1.0
    hurt = getattr(body, "hurt", None)
    if hurt is not None:
        gone = set(hurt.detached_parts)  # (a limb that tears is still there: only a lost one costs wing)
        lost = sum(LIMB_ARM_SHARE for p in _ARM_PARTS if p in gone) + sum(LIMB_LEG_SHARE for p in _LEG_PARTS if p in gone)
        if lost > 0.0:
            share -= lost
            drag = LIMB_DRAG
    b2 = getattr(body, "b2", None)
    if b2 is not None and float(b2.air) > 1.0:
        share *= float(b2.air) ** PUFF_AREA_POW
    return max(0.0, share), drag


def compute_wing_polar(
    rw: Any,
    body: Any,
    asset: Any,
    rho_air: float,
    g_mps2: float,
    wing_w: np.ndarray,
) -> None:
    """Pose-Coupled Circulation Wing Polar: scales outline bluff drag and adds lift + wing drag.

    The wing is his real body now: the span of his hands, the limbs that he has, his puff and the
    flutter of his limbs (wing_body, FLUTTER_REF_MPS). The stall of the wing goes to the pilot
    (server/range_pilot.py): the page shows it on his body."""
    pilot = getattr(rw, "pilot", None)
    if pilot is not None:
        pilot.stall_wing = 0.0
        pilot.deploy = 0.0
    wind = rw.wind_at(rw._com[None, :])
    va = rw._vcom - (wind[0] if wind is not None else 0.0)
    sp = float(np.linalg.norm(va))
    if sp < 3.0:
        return
    u = va / sp
    # Live wing deployment read from REAL deformed hand-cluster span (clusters 5 & 7) + pose blend
    c = body.cluster_centers
    hurt = getattr(body, "hurt", None)
    arms_whole = hurt is None or not ((set(hurt.detached_parts) | set(hurt.tearing)) & set(_ARM_PARTS))
    if len(c) >= 8 and arms_whole:
        span_now = float(np.linalg.norm(c[5] - c[7]))
        span_deploy = max(0.0, min(1.0, (span_now - 0.22) / 0.14))
    else:
        span_deploy = float(rw.spread)
    deploy = max(0.0, min(1.0, 0.35 * float(rw.spread) + 0.65 * span_deploy)) * float(rw.spread > 0.05)
    if deploy <= 0.01:
        return
    spec = glide_spec(rw.glide_tier)
    fairing = float(spec["fairing"])
    if fairing > 0.0 and rw._acc_air is not None:
        rw._acc_air *= np.float32(1.0 - fairing * deploy)
    R = np.asarray(body.core_rot, dtype=np.float64)
    e_head = R[:, 1]
    e_up_wing = -R[:, 2]  # back faces up when belly (R[:, 2]) faces down
    sin_a = max(-1.0, min(1.0, -float(u @ e_up_wing)))
    cos_a = float(u @ e_head)
    alpha = math.atan2(sin_a, max(0.15, abs(cos_a)))
    if pilot is not None:
        alpha = pilot.wing_alpha(alpha)  # a pitch key trims the membrane (server/range_pilot.py)
    a_stall = math.radians(float(spec.get("stall", STALL_DEG)))
    x_st = max(-40.0, min(40.0, -14.0 * (abs(alpha) - a_stall)))
    w_stall = 1.0 / (1.0 + math.exp(x_st))
    a_eff = alpha + math.radians(CAMBER_DEG)
    cl_lin = max(-0.8, min(1.45, 2.0 * math.pi * 0.78 * a_eff))
    # A deep stall (past the stall angle, with the nose held up) loses more of its lift: the flow
    # has left his back. With no pitch key the reflex of before flies the bare wing past its stall
    # angle at times, and that glide is measured (the stages): it keeps its lift.
    up_key = min(1.0, max(0.0, float(pilot.pitch) / 0.3)) if pilot is not None else 0.0
    if wind is not None and float(wind[0][1]) > RISING_AIR_MPS:
        up_key = 0.0  # rising air (a fan, a chimney) carries him: no stall of his own there
    deep = max(0.0, min(1.0, (abs(alpha) - a_stall) / math.radians(DEEP_STALL_DEG))) * up_key
    cl_post = (1.05 - DEEP_STALL_CL * deep) * math.sin(2.0 * alpha)
    belly_down = max(0.0, min(1.0, (float(e_up_wing[1]) + 0.15) / 0.65))
    cl = ((1.0 - w_stall) * cl_lin + w_stall * cl_post) * belly_down
    # The flutter of his limbs across the wing: the fast part of their motion relative to his centre
    # (a pose change is slow and is no flutter). A floppy wing lifts less and drags more.
    cv = rw.cluster_vel(body.vel).astype(np.float64)
    limbs = [k for k in FLUTTER_LIMBS if k < len(cv)]
    flutter = 0.0
    if limbs:
        rel = (cv[limbs] - rw._vcom[None, :]) @ e_up_wing
        lp = getattr(rw, "_flutter_lp", None)
        if lp is None or len(lp) != len(rel):
            lp = rel.copy()
        lp += (rel - lp) * FLUTTER_LP_K
        rw._flutter_lp = lp
        hi = rel - lp
        flutter = float(np.sqrt(np.mean(hi * hi)))
    taut = 1.0 / (1.0 + (max(0.0, flutter - FLUTTER_FREE_MPS) / FLUTTER_REF_MPS) ** 2)
    share, ragged = wing_body(rw, body)
    if not getattr(rw, "course", ""):
        # The short stages keep the wing of before: their hits are tuned to the flight, and the flail
        # of a hit on a wall is a flutter of 13 m/s (the hurt tests). The long courses have the real body.
        taut, share, ragged = 1.0, 1.0, 1.0
    cd = float(spec["cd0"]) * ragged + (cl * cl) / (math.pi * 0.85 * float(spec["AR"])) + 1.20 * (math.sin(alpha) ** 2) * w_stall
    cd += abs(cl) * (1.0 - taut) * 0.5
    cl *= taut
    q = 0.5 * rho_air * sp * sp
    s_eff = float(spec["S"]) * deploy * share
    up = np.array([0.0, 1.0, 0.0])
    ldir = up - float(up @ u) * u
    ln = float(np.linalg.norm(ldir))
    if pilot is not None:
        pilot.alpha_now = math.degrees(alpha)
        # The stall that shows (and drops his nose): past the stall angle of his wing, while the
        # player holds the nose up. With no pitch key the reflex keeps the wing at its best angle,
        # and the glide is the glide of before.
        over = max(0.0, min(1.0, (abs(alpha) - a_stall + math.radians(1.0)) / math.radians(5.0)))
        pilot.stall_wing = over * min(1.0, deploy / 0.5) * up_key
        pilot.deploy = deploy
    if ln < 0.15:
        return
    ldir /= ln
    mass = float(rw._mass_kg)
    lift = max(WING_G_MIN * mass * g_mps2, min(WING_G_MAX * mass * g_mps2, q * s_eff * cl))
    drag = q * s_eff * cd
    f = lift * ldir - drag * u
    # Distribute across trunk & upper-arm clusters via _G (exact sum = f, zero fingertip force)
    f_k = wing_w[:, None] * f.astype(np.float32)[None, :]
    assert rw._acc_air is not None
    rw._acc_air += rw._G @ f_k
    rw.air.glide_n = lift
    rw.air.glide_force = f
    rw.air.flutter_mps = flutter


def compute_glide_steer(
    rw: Any,
    body: Any,
    asset: Any,
    dt_tick: float,
    rho_air: float,
    steer_min_speed: float,
    rotvec_fn: Any,
) -> None:
    """Airflow-trimmed glider righting reflex: cruise glide near apex + high-G flare in a dive."""
    wind = rw.wind_at(rw._com[None, :])
    va = rw._vcom - (wind[0] if wind is not None else 0.0)
    sp = float(np.linalg.norm(va))
    if sp < steer_min_speed:
        return
    r = body.pos.astype(np.float64) - rw._com[None, :]
    m = rw._vmass64 if rw._vmass64 is not None else np.asarray(asset.vert_mass, dtype=np.float64)
    vrel = body.vel.astype(np.float64) - rw._vcom[None, :]
    rx, ry, rz = r[:, 0], r[:, 1], r[:, 2]
    vx, vy, vz = vrel[:, 0], vrel[:, 1], vrel[:, 2]
    L = np.array(
        [
            float(np.dot(m, ry * vz - rz * vy)),
            float(np.dot(m, rz * vx - rx * vz)),
            float(np.dot(m, rx * vy - ry * vx)),
        ],
        dtype=np.float64,
    )
    inertia = float(np.dot(m, rx * rx + ry * ry + rz * rz)) * (2.0 / 3.0) + 1e-4
    omega = L / inertia
    up = np.array([0.0, 1.0, 0.0])
    R = np.asarray(body.core_rot, dtype=np.float64)
    h = np.array([va[0], 0.0, va[2]])
    hn = float(np.linalg.norm(h))
    if hn < 0.25 * sp:
        h = R[:, 1] - float(R[:, 1] @ up) * up
        hn = float(np.linalg.norm(h))
        if hn < 1e-3:
            h = np.array([1.0, 0.0, 0.0])
            hn = 1.0
    h = h / hn
    gamma = math.atan2(float(va[1]), hn)
    spec = glide_spec(rw.glide_tier)
    # The pitch keys (server/range_pilot.py): the angle of his wing to the air that the reflex holds.
    # With no key it is the best angle (ALPHA_TRIM_DEG) and the dive flare and the caps of before
    # hold. A key tips him: the caps open to its side, and nose down needs no flare.
    pilot = getattr(rw, "pilot", None)
    p = float(pilot.pitch) if pilot is not None else 0.0
    alpha_cmd = pilot.alpha_deg(ALPHA_TRIM_DEG, float(spec.get("stall", STALL_DEG))) if pilot is not None else ALPHA_TRIM_DEG
    up_k = max(0.0, p)
    down_k = max(0.0, -p)
    base = max(gamma + math.radians(ALPHA_TRIM_DEG), math.radians(FLARE_FLOOR_DEG))  # the reflex of before
    if up_k > 0.0 and pilot is not None:
        # Nose up: never lower than with no key (in a fan the air comes from below), and held high
        pitch_tgt = pilot.hold_nose(max(base, gamma + math.radians(alpha_cmd)), dt_tick)
    elif down_k > 0.0:
        floor = math.radians(FLARE_FLOOR_DEG) * (1.0 - down_k) + math.radians(PITCH_DOWN_MIN_DEG) * down_k
        pitch_tgt = max(gamma + math.radians(alpha_cmd), floor)
    else:
        pitch_tgt = base
        if pilot is not None:
            pilot.nose_mem = None
    p_min = math.radians(PITCH_MIN_DEG + (PITCH_DOWN_MIN_DEG - PITCH_MIN_DEG) * down_k)
    p_max = math.radians(PITCH_MAX_DEG + (PITCH_UP_MAX_DEG - PITCH_MAX_DEG) * up_k)
    pitch_tgt = max(p_min, min(p_max, pitch_tgt))
    if pilot is not None and pilot.stall > 0.05:
        # The stall: the flow breaks over his back and his nose drops toward the flight path
        drop = STALL_NOSE_DROP * min(1.0, pilot.stall)
        pitch_tgt += (min(pitch_tgt, gamma - 0.15) - pitch_tgt) * drop
        pitch_tgt = max(p_min, pitch_tgt)
        pilot.nose_dropped(pitch_tgt)
    if pilot is not None:
        pilot.intent_deg = math.degrees(pitch_tgt - gamma)
        pilot.gamma_deg = math.degrees(gamma)
        pilot.nose_tgt = math.degrees(pitch_tgt)
        pilot.nose_now = math.degrees(math.asin(max(-1.0, min(1.0, float(R[1, 1])))))
    e_head = math.cos(pitch_tgt) * h + math.sin(pitch_tgt) * up
    e_front = math.sin(pitch_tgt) * h - math.cos(pitch_tgt) * up
    e_left = np.array(
        [
            e_head[1] * e_front[2] - e_head[2] * e_front[1],
            e_head[2] * e_front[0] - e_head[0] * e_front[2],
            e_head[0] * e_front[1] - e_head[1] * e_front[0],
        ],
        dtype=np.float64,
    )
    R_t = np.stack([e_left, e_head, e_front], axis=1)
    theta = rotvec_fn(R_t @ R.T)
    w_nat = GLIDE_STEER_OMEGA
    tau = inertia * (w_nat * w_nat * theta - 2.0 * w_nat * omega)
    q = 0.5 * rho_air * sp * sp
    auth = min(1.0, float(rw.spread) / 0.45) * float(spec.get("control", 1.0))
    tau_max = q * GLIDE_STEER_COEFF * auth
    tn = float(np.linalg.norm(tau))
    if tn > tau_max:
        tau *= tau_max / tn
    rw.air.steer_nm = float(np.linalg.norm(tau))
    n_sub = max(1, int(round(dt_tick / (1.0 / 300.0))))
    d_omega = tau / inertia * (dt_tick / n_sub)
    ox, oy, oz = float(d_omega[0]), float(d_omega[1]), float(d_omega[2])
    skew_T = np.array([[0.0, oz, -oy], [-oz, 0.0, ox], [oy, -ox, 0.0]], dtype=np.float32)
    rw._steer_dv = r.astype(np.float32) @ skew_T
    rw._steer_active = True


# ---------------------------------------------------------------------------
# Brick Viaduct (165 m) & Endless Open Field definitions
# ---------------------------------------------------------------------------

# The full kit (the kit of the flight proofs, tests/server/range_flight_proof.py). Since 2026-12-08
# the long courses use the player's own kit (server/range_progress.py): this one is for the proofs.
VIADUCT_DEFAULT_KIT: dict[str, int] = {
    "sling": 3,
    "cannon": 3,
    "helmet": 2,
    "kneepads": 2,
    "chestpad": 2,
    "glide": 2,
}

# Repeating section blueprint for the endless Open Field (pure data, shared with client).
# Each section repeats every FIELD_SECTION_M metres starting at x = FIELD_START_X_M.
# Layout designed so skilled players chain hundreds to 1000+ metres:
#   Updraft Fan (hold spread to soar) -> Wide Bounce Pad (tuck-dive to bounce skyward)
#   -> Forward-Canted Kicker Pad (normal (+0.20, +0.98) restores forward speed AND height!)
#   -> Soft Skip Cushion (trampoline cushion preserving 99.7% forward speed) -> next Updraft Fan!
FIELD_SECTION_M = 80.0
FIELD_START_X_M = 40.0
FIELD_PAD_SPEED_MAX = 25.0  # crisp high bounce & forward kicker pads for absurd distance chains
# The yard: the sections with a fan, pads and a cushion. Past it the ground is the Far Field's
# bands (server/range_far.py, 2026-12-09: the sections went on with no end before).
FIELD_YARD_SECTIONS = 1

# Two alternating section flavors (even / odd) so the field stays lively and rhythmic forever.
FIELD_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "pieces": [
            # Wide flat bounce pad at +25 m inside section
            seg("pad", (20.0, 0.035), (30.0, 0.035), key="pad_a", mat="rubber"),
            # Forward-canted speed kicker pad at +47.5 m: slopes down toward +x so normal points UP-RIGHT
            # (boosts both forward speed +vx and height +vy when Boop dives onto it!)
            seg("pad", (44.0, 1.45), (51.0, 0.04), key="kicker_a", mat="rubber", ramp=True),
        ],
        "objects": [
            # Tall smooth updraft fan at section start (+0 m)
            {"kind": "fan", "x": 0.0, "z": 0.0, "radius": 6.5, "height": 32.0, "w0": 52.0},
            # Wide soft skip cushion (trampoline bouncer) at +65 m
            {"kind": "bouncer", "x": 65.0, "z": 0.0, "half_x": 5.0, "top": 0.22, "restitution": 0.97, "slip_keep": 0.998},
        ],
    },
    {
        "pieces": [
            # Forward-canted speed kicker pad first (+25.5 m), then wide flat bounce pad (+49 m)
            seg("pad", (22.0, 1.45), (29.0, 0.04), key="kicker_b", mat="rubber", ramp=True),
            seg("pad", (44.0, 0.035), (54.0, 0.035), key="pad_b", mat="rubber"),
        ],
        "objects": [
            {"kind": "fan", "x": 2.0, "z": 0.0, "radius": 6.5, "height": 32.0, "w0": 52.0},
            {"kind": "bouncer", "x": 66.0, "z": 0.0, "half_x": 5.0, "top": 0.22, "restitution": 0.97, "slip_keep": 0.998},
        ],
    },
)


def field_section_rows(sec_idx: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic pieces and objects (in rig coordinates) for Open Field section ``sec_idx >= 0``."""
    if sec_idx < 0 or sec_idx >= FIELD_YARD_SECTIONS:
        return [], []
    base_x = FIELD_START_X_M + sec_idx * FIELD_SECTION_M
    tpl = FIELD_TEMPLATES[sec_idx % len(FIELD_TEMPLATES)]
    pieces: list[dict[str, Any]] = []
    for row in tpl["pieces"]:
        pos = row["pos"]
        pieces.append({
            **row,
            "key": f"{row.get('key', 'fp')}_{sec_idx}",
            "pos": [round(float(pos[0]) + base_x, 4), round(float(pos[1]), 4)],
        })
    objs: list[dict[str, Any]] = []
    for o in tpl["objects"]:
        objs.append({**o, "x": round(float(o["x"]) + base_x, 4)})
    return pieces, objs


def field_window(sec_center: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float, float]:
    """Active rolling window of Open Field pieces/objects around ``sec_center``."""
    s0 = max(0, int(sec_center) - 1)
    s1 = max(2, int(sec_center) + 2)
    pieces: list[dict[str, Any]] = []
    objs: list[dict[str, Any]] = []
    # Launch pier always stays active near section 0
    if s0 == 0:
        pieces.extend(FIELD_PIER_PIECES)
    for sec in range(s0, s1 + 1):
        sp, so = field_section_rows(sec)
        pieces.extend(sp)
        objs.extend(so)
    x_lo = -6.0 if s0 == 0 else FIELD_START_X_M + s0 * FIELD_SECTION_M - 24.0
    x_hi = FIELD_START_X_M + (s1 + 1) * FIELD_SECTION_M + 24.0
    return pieces, objs, x_lo, x_hi


def field_section_for_x(rig_x_rel: float) -> int:
    if rig_x_rel < FIELD_START_X_M:
        return 0
    return max(0, int((rig_x_rel - FIELD_START_X_M) // FIELD_SECTION_M))


FIELD_PIER_PIECES: list[dict[str, Any]] = [
    seg("plank", (-1.6, 4.975), (0.6, 4.975), key="pier", mat="concrete", w=0.3, side=-1),
    seg("plank", (-0.5, 0.0), (-0.5, 4.95), key="pier_post", mat="concrete", w=0.8),
]


LONG_COURSES: dict[str, dict[str, Any]] = {
    "viaduct": {
        "key": "viaduct",
        "name": "Brick Viaduct",
        "goal_text": "Soar over the fan, dive under the cap, smash the bricks.",
        "mode": "stage",
        "size": [165.0, 26.0],
        "launch": [0.0, 5.0],
        "start_target": [58.5, 67.5, 0.0, 12.0],
        "free_kit": False,
        "no_pay": False,
        "endless": False,
        "course_map": True,
        "length_max": 24.0,
        "pad_speed_max": 12.0,
        "default_launcher": "cannon",
        "default_kit": dict(VIADUCT_DEFAULT_KIT),
        # It opens when this many stages are cleared (all six: it is stage 7 of the track)
        "opens_after": 6,
        "pieces": [
            seg("plank", (-1.6, 4.975), (0.6, 4.975), key="pier", mat="concrete", w=0.3, side=-1),
            seg("plank", (-0.5, 0.0), (-0.5, 4.95), key="pier_post", mat="concrete", w=0.8),
            # Mid-viaduct stone pier right past the 62m updraft fan: you must ride the fan over it!
            seg("plank", (78.0, 0.0), (78.0, 17.5), key="mid_pier", mat="concrete", w=1.4),
            # Brick wall at 117.0 m (0..16.0 m, 1450 N) under the concrete cap (16.2..27.5 m): clears cleanly on a
            # wide, hole-free dive window (cannon, sling, Gummy & Rubber 0.75..0.95) with zero floor-splash
            # dead zone, while no-dive still hits the cap and no-fan hits the pier.
            seg("barrier", (117.0, 0.0), (117.0, 16.0), key="bricks", need_n=1450.0, mat="brick", slab_mass_kg=3.2),
            seg("plank", (117.0, 16.2), (117.0, 27.5), key="cap", mat="concrete", w=0.3),
            seg("foam", (116.8, -0.02), (143.5, -0.02), key="catch_pad", soft=0.32, mat="foam"),
            seg("foam", (144.0, 0.0), (144.0, 18.0), key="foam", soft=0.75, mat="foam"),
            seg("plank", (145.0, 0.0), (145.0, 18.0), key="backstop", mat="concrete", w=0.4, side=-1),
        ],
        "objects": [
            {"kind": "fan", "x": 62.0, "z": 0.0, "radius": 5.5, "height": 26.0, "w0": 61.0},
        ],
        "landmarks": [
            # Tall brick viaduct archway in midground: rolls into the 10 m frame ~30 m before the bricks
            {"kind": "viaduct_arch", "x": 117.0, "z": -58.0, "width": 16.0, "height": 24.0, "mat": "brick"},
            {"kind": "fan_beacon", "x": 62.0, "z": -22.0, "height": 18.0},
        ],
        "ground_marks": [
            {"kind": "dive_chevron", "x": 82.0},
            {"kind": "dive_chevron", "x": 90.0},
            {"kind": "dive_chevron", "x": 98.0},
        ],
        "board_every_m": 25.0,
        # The pay of a stage (server/range_progress.py run_pay): the wall is its goal ($, dv)
        "pay": {"rate": 140.0, "first": 600.0, "repeat": 70.0},
        # The least kit that clears it. Paper Wings carry him over the middle pier at 78 m (with no
        # wings he hits it: tests/server/measure_field_kits.py). The dive lands him hard on the deck
        # before the wall, so since the hurt window (docs/worklog/opus-hurt-window.md: the head
        # limit 25) it is the kit of stage 6 with the wings: it clears at pulls 0.80, 0.85 and 0.95
        # of the dive policy, and the Heavy Coil with the Hard Hat no longer clears.
        "tests": {"kit": {"cannon": 3, "glide": 1, "helmet": 2, "kneepads": 2, "chestpad": 2}, "band": ["cannon", 28.0, "dive"]},
    },
    "field": {
        "key": "field",
        "name": "Far Field",
        "goal_text": "No wall. Skip, bounce and fling him as far as he can go.",
        "mode": "field",
        "size": [2000.0, 32.0],
        "launch": [0.0, 5.0],
        "start_target": [39.0, 46.5, 0.0, 12.0],
        "free_kit": False,
        "no_pay": False,
        "endless": True,
        # It opens when this many stages are cleared (stage 2 gives the Spring Cannon, the Field's launcher)
        "opens_after": 2,
        "course_map": True,
        "length_max": 24.0,
        "pad_speed_max": FIELD_PAD_SPEED_MAX,
        "default_launcher": "cannon",
        "default_kit": dict(VIADUCT_DEFAULT_KIT),
        "pieces": list(FIELD_PIER_PIECES),
        "objects": [],
        "field_section_m": FIELD_SECTION_M,
        "field_start_x_m": FIELD_START_X_M,
        "field_sections": FIELD_YARD_SECTIONS,
        "field_templates": [
            {"pieces": list(t["pieces"]), "objects": list(t["objects"])}
            for t in FIELD_TEMPLATES
        ],
        "board_every_m": 50.0,
        # The Field has no goal: a flight pays for what it measured (server/range_progress.py
        # run_pay, $, dv). Each term pays a measure in bands [up to, $ for each unit]: the first
        # metres pay most, so a new player's short hop pays, and a long chain does not flood the
        # shop. ``hurt_share``: a flight that ends in a knock-out or a lost limb pays this share.
        "pay": {
            "terms": [
                # The Far Field (2026-12-09): the first 700 m pay as before ($106). Past it each next
                # kilometre pays little: 3 km pays $111, 10 km $115, 30 km $121. The time in the air
                # pays as before to 30 s, then little. Reason: the rule of the dream items (6 to 8 runs
                # of saving at the end, tests/server/test_range_economy.py). A flight with a rail is
                # 2 km to 16 km long and takes 1 to 4 minutes. With the old rates it paid $240 to $490,
                # and a dream item took 2 or 3 runs. The far distances are for the records and the
                # medals, and no flight floods the Shop. Past 30 km a kilometre pays 1 cent: the Band Crew
                # (server/range_far.py) takes him to 100 km and more, and 1,000 km pays $10 more than 30 km.
                {"key": "distance", "measure": "distance_m", "bands": [
                    [100.0, 0.28], [300.0, 0.15], [700.0, 0.12], [3000.0, 0.002], [10000.0, 0.0006],
                    [30000.0, 0.0003], [1.0e9, 0.00001],
                ]},
                {"key": "air", "measure": "air_time_s", "bands": [[30.0, 0.50], [1.0e9, 0.02]]},
            ],
            "hurt_share": 0.5,
        },
    },
}

# The Greenhouse (the toy box, part 4: docs/worklog/toybox.md): a stage that needs a build. A low
# concrete roof over the launcher keeps each pull flat (no pull goes over 3.2 m), and the goal is the
# glass roof of a greenhouse 5.4 m up beyond the roof's end: no pull alone touches it. A spring under
# the glass kicks Boop up through it. A spring under the roof, a fan, a pad or a mattress fail.
# It is a stage of the track's economy (the progression, 2026-12-08): the player's own kit, the pay
# of a stage, and it opens with the clear of stage 3 (the stage after the Open Field opens, so each
# clear names one new course). The free set of the Toys shelf has a spring: it needs no buy.
# Proof: tests/server/toybox_greenhouse_proof.py (the kits from the stage's own to the top kit).
GREENHOUSE_ROOF_Y_M = 3.2
GREENHOUSE_GLASS_Y_M = 5.4
GREENHOUSE_NEED_N = 1100.0
LONG_COURSES["greenhouse"] = {
    "key": "greenhouse",
    "name": "Greenhouse",
    "goal_text": "Break the glass roof from below with a toy. Land whole.",
    "mode": "stage",
    "size": [23.0, 9.0],
    "launch": [0.0, 0.0],
    "free_kit": False,
    "no_pay": False,
    "endless": False,
    "course_map": False,
    "opens_after": 3,
    "default_launcher": "sling",
    "pieces": [
        seg("plank", (-2.0, GREENHOUSE_ROOF_Y_M), (9.5, GREENHOUSE_ROOF_Y_M), key="roof", mat="concrete", w=0.3, side=1),
        seg("barrier", (11.5, GREENHOUSE_GLASS_Y_M), (19.0, GREENHOUSE_GLASS_Y_M), key="glass", need_n=GREENHOUSE_NEED_N, mat="glass"),
        seg("plank", (23.2, 0.0), (23.2, 9.0), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    "objects": [],
    # The pay ($, dv; first = 5 x rate, as the stages): it lies between stage 3 and stage 4, the
    # stages round it. The simulated player who also clears it (tests/server/range_economy.py
    # play(side=True)) keeps each rule of the economy at a rate of 34 only: 32 leaves a dream item
    # 5 runs away, 36 pays the average player too much (a buy each 1.58 runs).
    "pay": {"rate": 34.0, "first": 170.0, "repeat": 18.0},
    # The kit that it was built for (the proof's kit "stage"): the card offers these rows first
    "tests": {"kit": {"helmet": 1, "kneepads": 1}, "band": ["sling", 15.0, ""]},
}

# ---------------------------------------------------------------------------
# The pose stages (2026-12-09, docs/worklog/boop-acts-3.md). The owner's rules: no timed windows, the
# skill is the choice, and the poses are unlocks (server/range_progress.py KIT, kind "pose").
#
# FOUR TEACHERS. Each opens when the player owns its pose ("needs") and the teacher before it is
# cleared ("opens_with"). Each shows one pose, lends its kit and pays a small prize. On each of them a
# launch with no key clears 0 times, and the pose held for the whole flight clears.
#   Updraft   Space, the spread: a fan lifts a spread body over a wall.
#   Wall Kick A, the ball: he bounces off a foam wall, back onto a drum.
#   Gong      S, the brace: his stiff hit rings a gong that a soft body only taps.
#   Float     D, the balloon: he floats over a long room to a far glass.
# TWO BALL STAGES of the track's economy (the player's own kit, the pay of a stage): the Back Door
# and the High Pad. They open after stage 4 and the Wall Kick.
# THREE OPEN STAGES ("open": True): the Back Door, the Rampart and the Long Hall. An open stage has
# more than one flight path that clears it. The paths come from the poses, the toys and the aim
# together (tests/server/test_range_open.py: the ways that differ in kind, and a search of random
# setups). The Rampart and the Long Hall open after the four teachers.
# Each measure below: tests/server/range_pops_proof.py (the launches, the players, the numbers).
# ---------------------------------------------------------------------------
_CONC = {"mat": "concrete", "w": 0.3}
_LENT_KIT = {"sling": 1, "helmet": 3, "kneepads": 3, "chestpad": 3, "glide": 0}
_POP_KIT = {"helmet": 2, "kneepads": 2, "chestpad": 1}


def _pose_stage(key: str, name: str, goal: str, size: tuple[float, float], pieces: list, pay: dict, angle: float, *,
                needs: str, opens_with: str = "", opens_after: int = 1, kit: dict | None = None, objects: list | None = None,
                open_stage: bool = False) -> dict:
    """A stage of the pose chain. ``kit`` None: a teacher, which lends its kit (_LENT_KIT). Else
    the stage uses the player's own kit, and ``kit`` is the kit that it was built for.
    ``open_stage``: more than one flight path clears it (the row's "open")."""
    row = {
        "key": key, "name": name, "goal_text": goal, "mode": "stage", "size": [size[0], size[1]], "launch": [0.0, 0.0],
        "free_kit": kit is None, "no_pay": False, "endless": False, "course_map": False, "open": bool(open_stage),
        # The stage of the walls that it opens after, the course whose clear opens it, and the
        # pose that the player must own (range_progress.RangeProgress.course_open)
        "opens_after": opens_after, "opens_with": opens_with, "needs": needs,
        # A failed try says the goal again on the card (the move is the lesson)
        "goal_card": True,
        "default_launcher": "sling", "pieces": pieces, "objects": list(objects or []), "pay": pay,
        "tests": {"kit": dict(kit or {}), "band": ["sling", angle, ""]},
    }
    if kit is None:
        row["default_kit"] = dict(_LENT_KIT)
    return row


# 1. Updraft (the spread).
#    A roof over the launcher keeps each launch low. A wide fan stands in front of a wall, and a
#    glass pane closes the room behind the wall. A body with no pose crosses the fan too fast and
#    too small: he hits the wall. A spread body is a sail: the fan lifts him over the wall and
#    into the glass. Measured (24 launches, pulls 0.45 to 0.95, 10 to 22 degrees): no key 0
#    clears, Space from the launch 17, Space at the edge of the fan 15, Space after the fan 0.
UPDRAFT_ROOF_X_M = 6.0
UPDRAFT_ROOF_Y_M = 2.6
UPDRAFT_FAN = {"kind": "fan", "x": 10.0, "z": 0.0, "radius": 3.0, "height": 9.0, "w0": 60.0, "flat": 1.0}
UPDRAFT_WALL_X_M = 14.5
UPDRAFT_WALL_Y_M = 4.5
UPDRAFT_GLASS_X_M = 21.0
UPDRAFT_TOP_M = 9.0
UPDRAFT_NEED_N = 600.0
LONG_COURSES["updraft"] = _pose_stage(
    "updraft", "Updraft", "Hold Space over the fan: he spreads out, and the air lifts him over the wall.",
    (UPDRAFT_GLASS_X_M + 0.6, UPDRAFT_TOP_M),
    [
        seg("plank", (-2.0, UPDRAFT_ROOF_Y_M), (UPDRAFT_ROOF_X_M, UPDRAFT_ROOF_Y_M), key="roof", **_CONC),
        seg("plank", (UPDRAFT_WALL_X_M - 1.0, UPDRAFT_TOP_M), (UPDRAFT_GLASS_X_M + 0.6, UPDRAFT_TOP_M), key="ceiling", **_CONC),
        seg("plank", (UPDRAFT_WALL_X_M, 0.0), (UPDRAFT_WALL_X_M, UPDRAFT_WALL_Y_M), key="wall", **_CONC),
        seg("barrier", (UPDRAFT_GLASS_X_M, 0.0), (UPDRAFT_GLASS_X_M, UPDRAFT_TOP_M), key="glass", need_n=UPDRAFT_NEED_N, mat="glass"),
        seg("plank", (UPDRAFT_GLASS_X_M + 0.6, 0.0), (UPDRAFT_GLASS_X_M + 0.6, UPDRAFT_TOP_M), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 12.0, "first": 30.0, "repeat": 3.0}, 16.0, needs="pose_spread", objects=[UPDRAFT_FAN],
)

# 2. Wall Kick (the ball). A divider and a low ceiling hide a brass drum from each launch: a body
#    that flies over the divider goes on to the foam wall behind the drum. Foam is dead: a body
#    with no pose drops at its foot, past the drum. A ball pops off the foam and drops on the drum.
#    Measured (9 launches, pulls 0.6 to 0.8, 26 to 32 degrees): no key 0 clears, the ball 5, the
#    ball with the key down at 80 percent of the approach 7, the brace 0.
WALLKICK_DIVIDER_X_M = 5.6
WALLKICK_WALL_X_M = 9.8
WALLKICK_CEILING_Y_M = 3.9
WALLKICK_NEED_N = 700.0
LONG_COURSES["wallkick"] = _pose_stage(
    "wallkick", "Wall Kick", "Hold A: he is a ball. He bounces off the foam, back onto the drum.",
    (WALLKICK_WALL_X_M + 0.6, 5.0),
    [
        seg("plank", (WALLKICK_DIVIDER_X_M, 0.0), (WALLKICK_DIVIDER_X_M, 2.2), key="divider", **_CONC),
        seg("plank", (-2.0, WALLKICK_CEILING_Y_M), (WALLKICK_WALL_X_M + 0.6, WALLKICK_CEILING_Y_M), key="ceiling", **_CONC),
        seg("target", (WALLKICK_WALL_X_M - 4.0, 0.0), (WALLKICK_WALL_X_M - 2.5, 0.0), key="drum", need_n=WALLKICK_NEED_N, mat="brass"),
        seg("foam", (WALLKICK_WALL_X_M, 0.0), (WALLKICK_WALL_X_M, WALLKICK_CEILING_Y_M), key="foam", soft=0.0, mat="foam"),
        seg("plank", (WALLKICK_WALL_X_M + 0.6, 0.0), (WALLKICK_WALL_X_M + 0.6, WALLKICK_CEILING_Y_M), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 24.0, "first": 60.0, "repeat": 6.0}, 29.0, needs="pose_ball", opens_with="updraft",
)

# 3. Gong (the brace). A brass gong on the far wall of a plain room. A target takes one hit: it
#    keeps no damage. The hit of a soft body or of a ball is under its need at each pull (4623 N at
#    the most, at a full pull). A brace counts range_acts.BRACE_SMASH times: it rings the gong from
#    a pull of 0.6 (8 of 20 launches). From a pull of 0.9 the brace knocks him out with the lent
#    Dome Helmet: the stage shows the price of the pose too.
GONG_X_M = 10.0
GONG_NEED_N = 5200.0
LONG_COURSES["gong"] = _pose_stage(
    "gong", "Gong", "Hold S: he is stiff. His hit rings the gong. Do not pull too far: his head takes it.",
    (GONG_X_M + 0.6, 5.0),
    [
        seg("plank", (-2.0, 3.9), (GONG_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("target", (GONG_X_M, 0.3), (GONG_X_M, 3.5), key="gong", need_n=GONG_NEED_N, mat="brass"),
        seg("plank", (GONG_X_M + 0.6, 0.0), (GONG_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 40.0, "first": 100.0, "repeat": 10.0}, 22.0, needs="pose_brace", opens_with="wallkick",
)

# 4. Float (the balloon). A tall divider near the launcher and a low ceiling let only a slow lob
#    through. A body with no pose lands in the middle of the room. A balloon floats on to the far
#    glass and breaks it (5 of 20 launches with D held from the launch, 6 with D down after the
#    divider, no key 0, the ball 2).
FLOAT_DIVIDER_X_M = 3.0
FLOAT_DIVIDER_Y_M = 2.6
FLOAT_GLASS_X_M = 18.6
FLOAT_NEED_N = 450.0
LONG_COURSES["float"] = _pose_stage(
    "float", "Float", "Hold D over the wall: he puffs up and floats to the far glass.",
    (FLOAT_GLASS_X_M + 0.6, 5.0),
    [
        seg("plank", (FLOAT_DIVIDER_X_M, 0.0), (FLOAT_DIVIDER_X_M, FLOAT_DIVIDER_Y_M), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (FLOAT_GLASS_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("barrier", (FLOAT_GLASS_X_M, 0.0), (FLOAT_GLASS_X_M, 3.9), key="glass", need_n=FLOAT_NEED_N, mat="glass"),
        seg("plank", (FLOAT_GLASS_X_M + 0.6, 0.0), (FLOAT_GLASS_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 56.0, "first": 140.0, "repeat": 14.0}, 50.0, needs="pose_air", opens_with="gong",
)

# The two ball stages of the track. The pay (tests/server/test_range_economy.py): the first clears
# are between those of stage 4 ($210) and stage 5 ($330). A failed try touches no goal, so it pays
# the least share (0.4) of the rate. The rate is 0.4 of the first clear (a stage of the track has
# 0.2): a failed try pays $40 to $50, as a weak try on stage 4 or 5 does.
# 5. Back Door (an open stage): the Wall Kick's room with a glass pane on the back of the divider.
#    The ball's kick off the foam throws him back onto the glass (9 of 20 launches, no key 0, the
#    brace 1). A balloon comes back off the foam too (5 of 20). The rocket turns him in the air
#    (4 of 20). The two widest ways clear 11 of 20: the ball that braces after its bounce, and a
#    fan before the divider with the balloon.
BACKDOOR_DIVIDER_X_M = 5.4
BACKDOOR_WALL_X_M = 8.6
# The glass is thick (900 N, was 550 N until the join of 2026-12-09). At 550 N a fan before the
# divider with the balloon pose cleared 19 of 20 launches: the fan took the aim away, and the soft
# float back off the foam was enough. At 900 N a soft return is not enough, and no way is far
# wider than the others (docs/worklog/boop-acts-3.md, the join).
BACKDOOR_NEED_N = 900.0
LONG_COURSES["backdoor"] = _pose_stage(
    "backdoor", "Back Door", "The glass is on the back of the wall. Come back to it.",
    (BACKDOOR_WALL_X_M + 0.6, 5.0),
    [
        seg("plank", (BACKDOOR_DIVIDER_X_M, 0.0), (BACKDOOR_DIVIDER_X_M, 2.4), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (BACKDOOR_WALL_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("barrier", (BACKDOOR_DIVIDER_X_M + 0.35, 0.0), (BACKDOOR_DIVIDER_X_M + 0.35, 2.4), key="glass", need_n=BACKDOOR_NEED_N, mat="glass"),
        seg("foam", (BACKDOOR_WALL_X_M, 0.0), (BACKDOOR_WALL_X_M, 3.9), key="foam", soft=0.0, mat="foam"),
        seg("plank", (BACKDOOR_WALL_X_M + 0.6, 0.0), (BACKDOOR_WALL_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 100.0, "first": 250.0, "repeat": 26.0}, 30.0, needs="pose_ball", opens_with="wallkick", opens_after=4, kit=_POP_KIT,
    open_stage=True,
)
# 6. High Pad: the foam is a pad that hangs from the ceiling. Under it the way is open to a far foam
#    wall, so the launch must aim at the pad. The ball's kick drops him on the drum (7 of 20
#    launches, no key 0, the brace 0, the balloon 0).
HIGHPAD_PAD_X_M = 11.8
HIGHPAD_PAD_Y_M = 2.3
HIGHPAD_FAR_X_M = 14.8
HIGHPAD_NEED_N = 400.0
LONG_COURSES["highpad"] = _pose_stage(
    "highpad", "High Pad", "Aim at the hanging pad as a ball: the bounce drops him on the drum.",
    (HIGHPAD_FAR_X_M + 0.6, 5.0),
    [
        seg("plank", (5.6, 0.0), (5.6, 2.2), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (HIGHPAD_FAR_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("target", (8.0, 0.0), (9.4, 0.0), key="drum", need_n=HIGHPAD_NEED_N, mat="brass"),
        seg("foam", (HIGHPAD_PAD_X_M, HIGHPAD_PAD_Y_M), (HIGHPAD_PAD_X_M, 3.9), key="pad", soft=0.0, mat="foam"),
        seg("foam", (HIGHPAD_FAR_X_M, 0.0), (HIGHPAD_FAR_X_M, 3.9), key="foam", soft=0.0, mat="foam"),
        seg("plank", (HIGHPAD_FAR_X_M + 0.6, 0.0), (HIGHPAD_FAR_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 108.0, "first": 270.0, "repeat": 28.0}, 32.0, needs="pose_ball", opens_with="backdoor", opens_after=4, kit=_POP_KIT,
)

# 7. Rampart (an open stage). A roof over the launcher keeps each launch low, and a wall stands
#    in the yard, higher than each plain launch. A glass pane closes the yard behind it. There is
#    no fan of the stage's own: the player brings the lift. Measured (24 launches, pulls 0.5 to
#    1.0, 12 to 24 degrees): no key and no toy 0 clears, each pose alone 0. A spring before
#    the wall 4, the balloons 6, the rocket 4, a fan with the balloon pose 5, a fan with the
#    spread 2.
RAMPART_ROOF_X_M = 5.0
RAMPART_ROOF_Y_M = 2.6
RAMPART_WALL_X_M = 17.0
RAMPART_WALL_Y_M = 4.5
RAMPART_GLASS_X_M = 26.0
RAMPART_TOP_M = 11.0
RAMPART_NEED_N = 600.0
LONG_COURSES["rampart"] = _pose_stage(
    "rampart", "Rampart", "Get him over the wall, into the glass.",
    (RAMPART_GLASS_X_M + 0.6, RAMPART_TOP_M),
    [
        seg("plank", (-2.0, RAMPART_ROOF_Y_M), (RAMPART_ROOF_X_M, RAMPART_ROOF_Y_M), key="roof", **_CONC),
        seg("plank", (RAMPART_ROOF_X_M, RAMPART_ROOF_Y_M), (RAMPART_ROOF_X_M, RAMPART_TOP_M), key="front", **_CONC),
        seg("plank", (RAMPART_ROOF_X_M, RAMPART_TOP_M), (RAMPART_GLASS_X_M + 0.6, RAMPART_TOP_M), key="ceiling", **_CONC),
        seg("plank", (RAMPART_WALL_X_M, 0.0), (RAMPART_WALL_X_M, RAMPART_WALL_Y_M), key="wall", **_CONC),
        seg("barrier", (RAMPART_GLASS_X_M, 0.0), (RAMPART_GLASS_X_M, RAMPART_TOP_M), key="glass", need_n=RAMPART_NEED_N, mat="glass"),
        seg("plank", (RAMPART_GLASS_X_M + 0.6, 0.0), (RAMPART_GLASS_X_M + 0.6, RAMPART_TOP_M), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 116.0, "first": 290.0, "repeat": 30.0}, 20.0, needs="pose_air", opens_with="float", opens_after=4, kit=_POP_KIT,
    open_stage=True,
)
# 8. Long Hall (an open stage by the rule, with one wide way: it is the lesson of the fan). A long
#    hall with two kerbs on its floor, a low roof over its middle and a glass pane at its far end.
#    A plain launch lands before the second kerb and stops there. A high launch hits the roof.
#    The wide way goes over the roof: a fan lifts him before it, and the spread carries him to
#    the glass. Each way under the roof is narrow. The measured counts are in docs/RANGE.md.
LONGHALL_KERB_X_M = (16.0, 32.0)
LONGHALL_KERB_Y_M = 1.2
LONGHALL_GLASS_X_M = 48.0
LONGHALL_CEILING_Y_M = 3.9
# The roof is 16 m long (SPACE_LENGTH_MAX_M of server/range_pieces.py: the longest stage piece).
# Until the join of 2026-12-09 the row asked for a ceiling over the whole hall, and the piece
# limit cut it to these same 16 m. So the flights did not change. A trial with a whole ceiling
# (the join, 96 flights) closed the stage: 2 clears.
LONGHALL_ROOF_X_M = (15.3, 31.3)
LONGHALL_NEED_N = 500.0
LONG_COURSES["longhall"] = _pose_stage(
    "longhall", "Long Hall", "Get him to the glass at the far end.",
    (LONGHALL_GLASS_X_M + 0.6, LONGHALL_CEILING_Y_M + 1.1),
    [
        seg("plank", (LONGHALL_ROOF_X_M[0], LONGHALL_CEILING_Y_M), (LONGHALL_ROOF_X_M[1], LONGHALL_CEILING_Y_M), key="ceiling", **_CONC),
        *(seg("plank", (x, 0.0), (x, LONGHALL_KERB_Y_M), key=f"kerb{i + 1}", **_CONC) for i, x in enumerate(LONGHALL_KERB_X_M)),
        seg("barrier", (LONGHALL_GLASS_X_M, 0.0), (LONGHALL_GLASS_X_M, LONGHALL_CEILING_Y_M), key="glass", need_n=LONGHALL_NEED_N, mat="glass"),
        seg("plank", (LONGHALL_GLASS_X_M + 0.6, 0.0), (LONGHALL_GLASS_X_M + 0.6, LONGHALL_CEILING_Y_M), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    {"rate": 124.0, "first": 310.0, "repeat": 32.0}, 20.0, needs="pose_air", opens_with="rampart", opens_after=4, kit=_POP_KIT,
    open_stage=True,
)

COURSE_ORDER: tuple[str, ...] = ("viaduct", "field", "greenhouse", "updraft", "wallkick", "gong", "float", "backdoor", "highpad",
                                 "rampart", "longhall")
