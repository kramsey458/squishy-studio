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

# ---------------------------------------------------------------------------
# Glide Suit tiers & aerodynamic constants
# ---------------------------------------------------------------------------

# Glide Suit tiers: (S_wing m^2, aspect ratio AR, parasitic C_D0, fairing drag cut, label)
GLIDE_TIERS: tuple[dict[str, Any], ...] = (
    {"tier": 0, "name": "Bare", "S": 0.14, "AR": 3.2, "cd0": 0.055, "fairing": 0.38},
    {"tier": 1, "name": "Paper Wings", "S": 0.28, "AR": 5.0, "cd0": 0.042, "fairing": 0.62},
    {"tier": 2, "name": "Stunt Glider", "S": 0.42, "AR": 6.5, "cd0": 0.035, "fairing": 0.76},
    {"tier": 3, "name": "Comet Wing", "S": 0.50, "AR": 8.5, "cd0": 0.028, "fairing": 0.86},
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


def compute_wing_polar(
    rw: Any,
    body: Any,
    asset: Any,
    rho_air: float,
    g_mps2: float,
    wing_w: np.ndarray,
) -> None:
    """Pose-Coupled Circulation Wing Polar: scales outline bluff drag and adds lift + wing drag."""
    wind = rw.wind_at(rw._com[None, :])
    va = rw._vcom - (wind[0] if wind is not None else 0.0)
    sp = float(np.linalg.norm(va))
    if sp < 3.0:
        return
    u = va / sp
    # Live wing deployment read from REAL deformed hand-cluster span (clusters 5 & 7) + pose blend
    c = body.cluster_centers
    if len(c) >= 8:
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
    a_stall = math.radians(STALL_DEG)
    x_st = max(-40.0, min(40.0, -14.0 * (abs(alpha) - a_stall)))
    w_stall = 1.0 / (1.0 + math.exp(x_st))
    a_eff = alpha + math.radians(CAMBER_DEG)
    cl_lin = max(-0.8, min(1.45, 2.0 * math.pi * 0.78 * a_eff))
    cl_post = 1.05 * math.sin(2.0 * alpha)
    belly_down = max(0.0, min(1.0, (float(e_up_wing[1]) + 0.15) / 0.65))
    cl = ((1.0 - w_stall) * cl_lin + w_stall * cl_post) * belly_down
    cd = float(spec["cd0"]) + (cl * cl) / (math.pi * 0.85 * float(spec["AR"])) + 1.20 * (math.sin(alpha) ** 2) * w_stall
    q = 0.5 * rho_air * sp * sp
    s_eff = float(spec["S"]) * deploy
    up = np.array([0.0, 1.0, 0.0])
    ldir = up - float(up @ u) * u
    ln = float(np.linalg.norm(ldir))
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
    pitch_tgt = max(gamma + math.radians(ALPHA_TRIM_DEG), math.radians(FLARE_FLOOR_DEG))
    pitch_tgt = max(math.radians(PITCH_MIN_DEG), min(math.radians(PITCH_MAX_DEG), pitch_tgt))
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
    auth = min(1.0, float(rw.spread) / 0.45)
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
        "goal_text": "No wall. Skip, bounce and fling him as far as he can go. Hold S, and let go just before the ground: he pops.",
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

# The Wall Kick: a training stage for the pop (server/range_acts.py). A divider and a low ceiling
# hide a brass drum from each launch: a body that flies over the divider goes on to the foam wall
# behind the drum. Foam is dead: a body that hits it drops at its foot, past the drum (a rebound
# of 1.5 m/s). A curled Boop who lets go at the foam kicks back at 4 to 5 m/s and drops on the
# drum. The stage lends its kit. It was a training stage with no pay. It is now the first stage
# of the pop chain (below) and pays a small prize: with no pay, the model's new player had 8 to 10
# runs with no buy at this place (tests/server/range_economy.py, POP_TRIES).
# Measured (tests/server/range_acts_proof.py --part kick, the lent kit, the sling, pulls 0.6 to
# 1.0, 26 to 32 degrees, 15 launches): the drum gets 504 N at most with no key and 3 N at most
# with the key held. With a release from 5 ticks before the stop to the stop itself it gets 725
# to 1862 N in 12 of the 14 launches that reach the foam, and a pull of 0.9 at 26 or 29 degrees
# knocks him out there. The window of the release is from range_acts.ARM_S before the stop to 2
# ticks after it. A release 3 ticks after the stop, or later, gives no kick.
WALLKICK_DIVIDER_X_M = 5.6
WALLKICK_WALL_X_M = 9.8
WALLKICK_CEILING_Y_M = 3.9
WALLKICK_NEED_N = 700.0
LONG_COURSES["wallkick"] = {
    "key": "wallkick",
    "name": "Wall Kick",
    "goal_text": "Hold A to curl. Let go just before the foam: he kicks back onto the drum.",
    "mode": "stage",
    "size": [WALLKICK_WALL_X_M + 0.6, 5.0],
    "launch": [0.0, 0.0],
    "free_kit": True,
    "no_pay": False,
    "endless": False,
    "course_map": False,
    # It opens after stage 4 (a number that no other course has: each clear names one new course)
    "opens_after": 4,
    "goal_card": True,
    "default_launcher": "sling",
    "default_kit": {"sling": 1, "helmet": 3, "kneepads": 3, "chestpad": 3},
    "pieces": [
        seg("plank", (WALLKICK_DIVIDER_X_M, 0.0), (WALLKICK_DIVIDER_X_M, 2.2), key="divider", mat="concrete", w=0.3),
        seg("plank", (-2.0, WALLKICK_CEILING_Y_M), (WALLKICK_WALL_X_M + 0.6, WALLKICK_CEILING_Y_M), key="ceiling", mat="concrete", w=0.3),
        seg("target", (WALLKICK_WALL_X_M - 4.0, 0.0), (WALLKICK_WALL_X_M - 2.5, 0.0), key="drum", need_n=WALLKICK_NEED_N, mat="brass"),
        seg("foam", (WALLKICK_WALL_X_M, 0.0), (WALLKICK_WALL_X_M, WALLKICK_CEILING_Y_M), key="foam", soft=0.0, mat="foam"),
        seg("plank", (WALLKICK_WALL_X_M + 0.6, 0.0), (WALLKICK_WALL_X_M + 0.6, WALLKICK_CEILING_Y_M), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    "objects": [],
    "pay": {"rate": 24.0, "first": 60.0, "repeat": 6.0},
    "tests": {"kit": {}, "band": ["sling", 29.0, ""]},
}

# The pop stages (2026-12-09, docs/worklog/boop-acts-2.md): four stages of the track's economy that
# only a pop clears (server/range_acts.py). They open in a chain after the Wall Kick: the clear of
# one opens the next (``opens_with``), so each teaches one step. The player's own kit, the pay of a
# stage. On each of them a body that hits the foam with no pop drops at its foot.
# The pay (tests/server/test_range_economy.py, the player who clears the chain keeps each rule): the
# first clears are between those of stage 4 ($210) and stage 5 ($330). A failed try touches no goal,
# so it pays the least share (0.4) of the rate. The rate is 0.4 of the first clear (a stage of the
# track has 0.2): a failed try pays $40 to $50, as a weak try on stage 4 or 5 does.
# Each measure below: tests/server/range_pops_proof.py (the launches, the players and the numbers).
#
# 1. Back Door: the Wall Kick's room with a glass pane on the back of the divider. The kick off the
#    foam throws him back onto the glass (630 to 1471 N in the prototype, 71 N at most with no pop).
BACKDOOR_DIVIDER_X_M = 5.4
BACKDOOR_WALL_X_M = 8.6
BACKDOOR_NEED_N = 550.0
# 2. High Pad: the foam is a pad that hangs from the ceiling. Under it the way is open to a far foam
#    wall, so the launch must aim at the pad. The kick drops him on the drum (740 to 1728 N).
HIGHPAD_PAD_X_M = 9.8
HIGHPAD_PAD_Y_M = 2.3
HIGHPAD_FAR_X_M = 12.8
HIGHPAD_NEED_N = 600.0
# 3. Steel Wall: the wall is a steel plate (hard and dead). A soft body stops on it and drops at its
#    foot (1.7 to 2.0 m/s back). A braced body comes back off it with no timing (3.0 to 4.0 m/s) onto
#    the drum, and his head takes the hit: only the Dome Helmet keeps him awake. A timed curl pop
#    comes back too (2.5 to 6.7 m/s, with no hurt), so the stage is a choice: timing or helmet.
STEEL_WALL_X_M = 12.0
STEEL_NEED_N = 700.0
# 4. Kick Hop: a chain of two pops, the last stage and the hardest. A glass pane stands under a low
#    roof. The kick off the foam lands him short of the roof. A pop off the floor carries him under
#    it into the glass (a hop of 3 to 5 m/s up with 2 to 4 m/s on; a landing with no pop keeps 1 to
#    2 m/s and stops). A drum under the roof (the first build) took the hop of 4 of 16 launches. The
#    glass takes 7 of 20, in one zone of pulls. One strong kick alone slides him into the glass in 3
#    of 20: the hop is the sure way, not the only one.
KICKHOP_WALL_X_M = 14.6
KICKHOP_ROOF_X_M = 9.7
KICKHOP_ROOF_Y_M = 2.3
KICKHOP_GLASS_X_M = 7.6
KICKHOP_NEED_N = 350.0


def _pop_stage(key: str, name: str, goal: str, size: tuple[float, float], pieces: list, opens_with: str, pay: dict, kit: dict, angle: float) -> dict:
    return {
        "key": key, "name": name, "goal_text": goal, "mode": "stage", "size": [size[0], size[1]], "launch": [0.0, 0.0],
        "free_kit": False, "no_pay": False, "endless": False, "course_map": False,
        # The stage of the walls that the chain starts at, and the course whose clear opens this one
        "opens_after": 4, "opens_with": opens_with,
        # A failed try says the goal again on the card (the move is the lesson)
        "goal_card": True,
        "default_launcher": "sling", "pieces": pieces, "objects": [], "pay": pay,
        "tests": {"kit": kit, "band": ["sling", angle, ""]},
    }


_CONC = {"mat": "concrete", "w": 0.3}
_POP_KIT = {"helmet": 2, "kneepads": 2, "chestpad": 1}
LONG_COURSES["backdoor"] = _pop_stage(
    "backdoor", "Back Door", "Curl, and let go at the foam: the kick breaks the glass behind the wall.",
    (BACKDOOR_WALL_X_M + 0.6, 5.0),
    [
        seg("plank", (BACKDOOR_DIVIDER_X_M, 0.0), (BACKDOOR_DIVIDER_X_M, 2.4), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (BACKDOOR_WALL_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("barrier", (BACKDOOR_DIVIDER_X_M + 0.35, 0.0), (BACKDOOR_DIVIDER_X_M + 0.35, 2.4), key="glass", need_n=BACKDOOR_NEED_N, mat="glass"),
        seg("foam", (BACKDOOR_WALL_X_M, 0.0), (BACKDOOR_WALL_X_M, 3.9), key="foam", soft=0.0, mat="foam"),
        seg("plank", (BACKDOOR_WALL_X_M + 0.6, 0.0), (BACKDOOR_WALL_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    "wallkick", {"rate": 100.0, "first": 250.0, "repeat": 26.0}, _POP_KIT, 30.0,
)
LONG_COURSES["highpad"] = _pop_stage(
    "highpad", "High Pad", "Aim at the hanging pad. Let go at it: the kick drops him on the drum.",
    (HIGHPAD_FAR_X_M + 0.6, 5.0),
    [
        seg("plank", (5.6, 0.0), (5.6, 2.2), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (HIGHPAD_FAR_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("target", (5.9, 0.0), (7.5, 0.0), key="drum", need_n=HIGHPAD_NEED_N, mat="brass"),
        seg("foam", (HIGHPAD_PAD_X_M, HIGHPAD_PAD_Y_M), (HIGHPAD_PAD_X_M, 3.9), key="pad", soft=0.0, mat="foam"),
        seg("foam", (HIGHPAD_FAR_X_M, 0.0), (HIGHPAD_FAR_X_M, 3.9), key="foam", soft=0.0, mat="foam"),
        seg("plank", (HIGHPAD_FAR_X_M + 0.6, 0.0), (HIGHPAD_FAR_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    "backdoor", {"rate": 108.0, "first": 270.0, "repeat": 28.0}, _POP_KIT, 32.0,
)
LONG_COURSES["steel"] = _pop_stage(
    "steel", "Steel Wall", "Come back off the steel onto the drum. Hold S to brace: no timing, but his head takes it.",
    (STEEL_WALL_X_M + 0.4, 5.0),
    [
        seg("plank", (4.6, 0.0), (4.6, 2.0), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (STEEL_WALL_X_M + 0.4, 3.9), key="ceiling", **_CONC),
        seg("target", (8.3, 0.0), (10.1, 0.0), key="drum", need_n=STEEL_NEED_N, mat="brass"),
        seg("plate", (STEEL_WALL_X_M, 0.0), (STEEL_WALL_X_M, 3.9), key="plate", mat="steel", w=0.4, side=-1),
    ],
    "highpad", {"rate": 116.0, "first": 290.0, "repeat": 31.0}, {"helmet": 3, "kneepads": 2, "chestpad": 2}, 33.0,
)
LONG_COURSES["kickhop"] = _pop_stage(
    "kickhop", "Kick Hop", "Kick off the foam. Curl again, and let go at the floor: he hops into the glass under the roof.",
    (KICKHOP_WALL_X_M + 0.6, 5.0),
    [
        seg("plank", (5.6, 0.0), (5.6, KICKHOP_ROOF_Y_M), key="divider", **_CONC),
        seg("plank", (-2.0, 3.9), (KICKHOP_WALL_X_M + 0.6, 3.9), key="ceiling", **_CONC),
        seg("plank", (5.6, KICKHOP_ROOF_Y_M), (KICKHOP_ROOF_X_M, KICKHOP_ROOF_Y_M), key="roof", side=1, **_CONC),
        seg("barrier", (KICKHOP_GLASS_X_M, 0.0), (KICKHOP_GLASS_X_M, KICKHOP_ROOF_Y_M), key="glass", need_n=KICKHOP_NEED_N, mat="glass"),
        seg("foam", (KICKHOP_WALL_X_M, 0.0), (KICKHOP_WALL_X_M, 3.9), key="foam", soft=0.0, mat="foam"),
        seg("plank", (KICKHOP_WALL_X_M + 0.6, 0.0), (KICKHOP_WALL_X_M + 0.6, 3.9), key="backstop", mat="concrete", w=0.4, side=-1),
    ],
    "steel", {"rate": 124.0, "first": 310.0, "repeat": 33.0}, _POP_KIT, 31.0,
)

COURSE_ORDER: tuple[str, ...] = ("viaduct", "field", "greenhouse", "wallkick", "backdoor", "highpad", "steel", "kickhop")
