"""Stateless, repeatable soft-body seat solver and shared 3D launcher geometry for the Range.

Single source of truth for:
- The 3D Sling fork (two depth-straddling posts), 3D curved cradle pouch surface, and band lug points.
- The 3D Spring Cannon barrel inner trough and piston plate face.
- The stateless quasi-static soft-body deformation ``seat_deform(...)`` using Boop's real 3,004-vertex
  tetrahedral mesh, 11 shape-matching clusters, 9 articulated bones, and per-material ``_PRESET_PARAMS``.

Determinism guarantee:
- Every grid knot is solved along a fixed, order-independent pull chain from rest ``tet_verts`` with
  zero RNG, zero velocity carry-over, and zero mutable physics history.
- Evaluating ``seat_deform(asset, ...)`` for identical ``(launcher, angle_deg, pull, preset, gear,
  stroke_m, launch_pt)`` always returns bit-for-bit identical positions (``vel = 0``).
- The client draws the pouch, bands, fork, barrel and piston plate from the exact same parameters
  exported via ``seat_hello_spec()``, so nothing passes through Boop.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# Shared 3D launcher geometry constants (single source of truth: collider + UI)
# ---------------------------------------------------------------------------

SEAT_SLING: dict[str, Any] = {"pouch": (0.0, 0.55), "sit_m": 0.12}
SEAT_CANNON: dict[str, Any] = {
    "pivot": (-0.05, 0.30),
    "seat_m": 0.10,
    "back_m": 0.50,
    "front_m": 0.28,
    "radius_m": 0.24,
    "margin_m": 0.03,
}
SEAT_CLEAR_M = 0.02
COM_H_REST_M = 0.204
REST_DEG: dict[str, float] = {"sling": 30.0, "cannon": 10.0}

# Twin-post 3D Y-fork straddling the play plane in depth (+/- Z) so bands run on both sides of Boop
# and no central stem sits in the draw corridor at steep angles (up to 85 deg).
SLING_FORK: dict[str, float] = {
    "tip_x": 0.24,      # forward of pouch rest x=0 so near prong never overlaps Boop's face or limbs
    "tip_y": 0.72,      # fork tip height above launch ledge
    "tip_z": 0.27,      # +/- z half-span in depth (straddles Boop cleanly)
    "base_x": 0.24,     # foot x on ledge
    "base_z": 0.29,     # foot +/- z on ledge
    "crotch_y": 0.26,   # lower brace height on each upright
}

# Parametric 3D cradle pouch surface in local frame (u forward out of cup, v along spine, z depth):
#   u_inner(v, z) = cz*(z/w_z)^2 + cbot*(max(0,-v)/h_bot)^2 + ctop*(max(0,v)/h_top)^2
#                   - sag * cos(pi*v/(2*H)) * cos(pi*z/(2*w_z))
# Leather thickness ``thick`` is strictly on the OUTER (-u) side, guaranteeing zero pass-through.
SLING_POUCH: dict[str, float] = {
    "w_z": 0.138,         # half-width in depth (wraps torso/pelvis +/-0.097m with side room)
    "h_bot": 0.126,       # extent below cup center along -ev (cups seat/pelvis)
    "h_top": 0.088,       # extent above cup center along +ev (cradles back up to shoulders; head clears rim)
    "cz_rest": 0.048,     # depth wrap at rest (m forward at z = +/-w_z)
    "cz_pull": 0.032,     # extra side wrap as stretched bands cinch cradle tighter around ribs
    "cbot_rest": 0.054,   # bottom seat lip curvature under pelvis/thighs
    "cbot_pull": 0.022,   # deeper seat cup under pull load
    "ctop_rest": 0.010,   # upper back lip (gentle roll under neck)
    "ctop_pull": 0.010,   # tighter upper back wrap at full pull
    "sag_rest": 0.016,    # center leather pocket bulge backward (-eu) under weight
    "sag_pull": 0.042,    # extra pocket bulge under full pull tension
    "thick": 0.014,       # leather wall thickness on outer (-u) side
    "back_rest": 0.096,   # COM-to-cup-origin offset along -eu at rest (upright sit)
    "back_pull": 0.082,   # COM-to-cup-origin offset along -eu when reclined into pull
    "spine_off": -0.046,  # cup center shift along ev (toward lower back / seat)
    "rest_tilt_deg": 24.0,# pouch normal elevation at rest (upright hammock; back sits comfortably in cup)
    "lean_pull_full": 0.50,  # pull where pouch finishes rotating from rest angle into aim vector
    "lug_v": 0.010,       # slight upward offset of side band lugs on pouch rims
    "body_yaw_deg": 74.0, # Boop body yaw toward downrange (+X), symmetric in cradle
    "head_turn_deg": -16.0,  # gentle head turn toward camera so both eyes & worried face read clearly
}

CANNON_RIG: dict[str, float] = {
    "plate_off": 0.200,   # offset from Boop seat COM back along -u to piston plate rubber face
    "plate_thick": 0.048, # plate thickness behind its rubber contact face
    "plate_r": 0.186,     # plate disc radius (fits cleanly inside barrel radius_m = 0.24)
    "inner_r": 0.228,     # effective inner barrel collider radius (rendered trough is 0.24)
    "breech_pad": 0.04,   # spring anchor offset in front of -back_m
}

# Coarse deterministic grid knots (pouch/barrel-local space -> bilinear blend + exact collider pass).
SLING_ANGLE_KNOTS: tuple[float, ...] = (0.0, 22.0, 45.0, 67.0, 85.0)
CANNON_ANGLE_KNOTS: tuple[float, ...] = (-30.0, -12.0, 6.0, 25.0, 45.0)
PULL_KNOTS: tuple[float, ...] = (0.0, 0.33, 0.67, 1.0)

# Bone angle half-cones (same anatomical order as ToyBackend._BONE_CONE_DEG)
_SEAT_CONE_DEG = np.array([75.0, 70.0, 70.0, 125.0, 130.0, 125.0, 130.0, 120.0, 120.0], dtype=np.float32)
_SEAT_CONE_COS = np.cos(np.deg2rad(_SEAT_CONE_DEG)).astype(np.float32)
_SEAT_CONE_SIN = np.sin(np.deg2rad(_SEAT_CONE_DEG)).astype(np.float32)

# Quasi-static solver step & iteration budgets (critically damped semi-implicit equilibrium)
_QS_DT = 1.0 / 90.0
_QS_ITERS_ROOT = 22
_QS_ITERS_CHAIN = 14


def _tet_vols(pos: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Signed 6x volumes (actually exact signed volumes) of all tetrahedra."""
    p0 = pos[tets[:, 0]]
    e1 = pos[tets[:, 1]] - p0
    e2 = pos[tets[:, 2]] - p0
    e3 = pos[tets[:, 3]] - p0
    c0 = e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1]
    c1 = e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2]
    c2 = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    return (c0 * e3[:, 0] + c1 * e3[:, 1] + c2 * e3[:, 2]) * np.float32(1.0 / 6.0)


def _uninvert_tets(
    pos: np.ndarray,
    tets: np.ndarray,
    rest_vol: np.ndarray,
    rest_q: np.ndarray,
    frame: dict[str, Any],
    launcher: str,
    fric: float,
    iters: int = 5,
) -> None:
    """Fast vectorized anti-inversion polish on the few tets compressed against a rigid cradle/plate."""
    eu = frame["eu"].astype(np.float32)
    zero_v = np.zeros_like(pos)
    for _ in range(iters):
        vols = _tet_vols(pos, tets)
        bad = np.flatnonzero(vols < rest_vol * np.float32(0.14))
        if len(bad) == 0:
            break
        tb = tets[bad]
        cur = pos[tb]
        cc = cur.mean(axis=1, keepdims=True)
        q_rel = rest_q[bad]
        H = np.einsum("kni,knj->kij", cur - cc, q_rel)
        U, _, Vt = np.linalg.svd(H)
        R = U @ Vt
        det = (
            R[:, 0, 0] * (R[:, 1, 1] * R[:, 2, 2] - R[:, 1, 2] * R[:, 2, 1])
            - R[:, 0, 1] * (R[:, 1, 0] * R[:, 2, 2] - R[:, 1, 2] * R[:, 2, 0])
            + R[:, 0, 2] * (R[:, 1, 0] * R[:, 2, 1] - R[:, 1, 1] * R[:, 2, 0])
        )
        neg = det < 0.0
        if np.any(neg):
            U[neg, :, 2] *= -1.0
            R[neg] = U[neg] @ Vt[neg]
        tgt = cc + np.einsum("kij,knj->kni", R, q_rel * np.float32(0.84))
        if launcher == "sling":
            flat = tgt.reshape(-1, 3).astype(np.float64) - frame["origin"][None, :]
            uf = flat[:, 0] * frame["eu"][0] + flat[:, 1] * frame["eu"][1]
            vf = flat[:, 0] * frame["ev"][0] + flat[:, 1] * frame["ev"][1]
            zf = flat[:, 2]
            prm = frame["params"]
            u_req, _, _ = pouch_inner_u(vf, zf, prm)
            in_r = (
                (np.abs(zf) <= prm["w_z"] + 0.022)
                & (vf >= -prm["h_bot"] - 0.022)
                & (vf <= prm["h_top"] + 0.022)
            )
            pen = np.where(in_r, np.maximum(0.0, u_req + 1e-4 - uf), 0.0).reshape(-1, 4).max(axis=1)
            tgt += pen.astype(np.float32)[:, None, None] * eu[None, None, :]
        else:
            u_cur_min = np.einsum("kni,i->kn", cur, eu).min(axis=1)
            u_tgt_min = np.einsum("kni,i->kn", tgt, eu).min(axis=1)
            push_fwd = np.maximum(np.float32(0.0), u_cur_min - u_tgt_min)
            tgt += push_fwd[:, None, None] * eu[None, None, :]
        delta = (tgt - cur) * np.float32(0.72)
        acc = np.zeros_like(pos)
        cnt = np.zeros(len(pos), dtype=np.float32)
        for j in range(4):
            np.add.at(acc, tb[:, j], delta[:, j])
            np.add.at(cnt, tb[:, j], 1.0)
        m = cnt > 0.0
        pos[m] += acc[m] / cnt[m, None]
        if launcher == "sling":
            _project_sling(pos, zero_v, frame, fric, soft_k=0.0)
        else:
            _project_cannon(pos, zero_v, frame, fric, soft_k=0.0)


def _smooth01(t: float) -> float:
    x = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))
    return x * x * (3.0 - 2.0 * x)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else float(v))


def cannon_lift(angle_deg: float) -> float:
    """How far the Spring Cannon's pivot goes up at an aim so that its barrel stays over the ledge (m)."""
    a = math.radians(float(angle_deg))
    sa = math.sin(a)
    c = SEAT_CANNON
    lowest = min(-c["back_m"] * sa, c["front_m"] * sa) - c["radius_m"] * abs(math.cos(a))
    return max(0.0, c["margin_m"] - (c["pivot"][1] + lowest))


def seat_pose(launcher: str, angle_deg: float, pull: float, com_h: float, draw_m: float) -> tuple[float, float, float]:
    """Boop's anchor seat in a launcher: (x, y) of his centre from the launch point, and reference turn (rad)."""
    a = math.radians(float(angle_deg))
    ux, uy = math.cos(a), math.sin(a)
    d = float(draw_m) * _clamp(float(pull), 0.0, 1.0)
    if launcher == "cannon":
        c = SEAT_CANNON
        r = c["seat_m"] - d
        px, py = c["pivot"][0], c["pivot"][1] + cannon_lift(angle_deg)
        return px + ux * r, py + uy * r, a - math.pi / 2.0
    c = SEAT_SLING
    x = c["pouch"][0] - ux * d
    y = max(c["pouch"][1] - uy * d + c["sit_m"], com_h + SEAT_CLEAR_M)
    return x, y, 0.0


def seat_hello_spec(com_h: float, rest_h: float = 0.40) -> dict[str, Any]:
    """Exported in ``HELLO.range.seat`` so the client builds the exact same 3D launcher geometry."""
    return {
        "sling": {"pouch": list(SEAT_SLING["pouch"]), "sit_m": SEAT_SLING["sit_m"]},
        "cannon": {k: (list(v) if isinstance(v, tuple) else v) for k, v in SEAT_CANNON.items()},
        "clear_m": SEAT_CLEAR_M,
        "com_h_m": round(float(com_h), 4),
        "rest_h_m": round(float(rest_h), 4),
        "fork": dict(SLING_FORK),
        "pouch": dict(SLING_POUCH),
        "cannon_rig": dict(CANNON_RIG),
    }


def pouch_params_at(pull: float) -> dict[str, float]:
    """Parametric cradle dimensions and cup curvatures at ``pull`` in [0, 1]."""
    p = _clamp(float(pull), 0.0, 1.0)
    P = SLING_POUCH
    return {
        "w_z": P["w_z"],
        "h_bot": P["h_bot"],
        "h_top": P["h_top"],
        "cz": P["cz_rest"] + P["cz_pull"] * p,
        "cbot": P["cbot_rest"] + P["cbot_pull"] * p,
        "ctop": P["ctop_rest"] + P["ctop_pull"] * p,
        "sag": P["sag_rest"] + P["sag_pull"] * p,
        "thick": P["thick"],
        "lug_v": P["lug_v"],
    }


def pouch_inner_u(v: np.ndarray, z: np.ndarray, prm: dict[str, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact inner cradle surface ``u(v, z)`` and its partial derivatives ``(du_dv, du_dz)``."""
    w_z = prm["w_z"]
    h_bot = prm["h_bot"]
    h_top = prm["h_top"]
    cz = prm["cz"]
    cbot = prm["cbot"]
    ctop = prm["ctop"]
    sag = prm["sag"]

    zn = np.clip(z / w_z, -1.0, 1.0)
    v_bot = np.clip(-v / h_bot, 0.0, 1.0)
    v_top = np.clip(v / h_top, 0.0, 1.0)
    vn = np.where(v < 0.0, np.clip(v / h_bot, -1.0, 0.0), np.clip(v / h_top, 0.0, 1.0))

    half_pi = 0.5 * math.pi
    cv = np.cos(half_pi * vn)
    sv = np.sin(half_pi * vn)
    cz_c = np.cos(half_pi * zn)
    sz_c = np.sin(half_pi * zn)

    u = cz * zn * zn + cbot * v_bot * v_bot + ctop * v_top * v_top - sag * cv * cz_c

    du_dz = np.where(
        np.abs(z) <= w_z,
        (2.0 * cz / w_z) * zn + sag * cv * (half_pi / w_z) * sz_c,
        0.0,
    )
    dv_scale = np.where(v < 0.0, 1.0 / h_bot, 1.0 / h_top)
    in_v = (v >= -h_bot) & (v <= h_top)
    du_dv_quad = np.where(v < 0.0, (-2.0 * cbot / h_bot) * v_bot, (2.0 * ctop / h_top) * v_top)
    du_dv = np.where(in_v, du_dv_quad + sag * cz_c * (half_pi * dv_scale) * sv, 0.0)
    return u, du_dv, du_dz


def sling_rig_frame(angle_deg: float, pull: float, com_h: float, draw_m: float) -> dict[str, Any]:
    """Exact 3D Sling pouch frame, fork tips, and band lug points in launcher-local coordinates."""
    p = _clamp(float(pull), 0.0, 1.0)
    sx, sy, _ = seat_pose("sling", angle_deg, p, com_h, draw_m)
    a = math.radians(float(angle_deg))
    ux, uy = math.cos(a), math.sin(a)
    P = SLING_POUCH
    lean = _smooth01(p / max(1e-6, P["lean_pull_full"]))
    t0 = math.radians(P["rest_tilt_deg"])
    nx = (1.0 - lean) * math.cos(t0) + lean * ux
    ny = (1.0 - lean) * math.sin(t0) + lean * uy
    nl = math.hypot(nx, ny) or 1.0
    eu = np.array([nx / nl, ny / nl, 0.0], dtype=np.float64)
    ev = np.array([-eu[1], eu[0], 0.0], dtype=np.float64)
    ez = np.array([0.0, 0.0, 1.0], dtype=np.float64)

    back_off = P["back_rest"] * (1.0 - lean) + P["back_pull"] * lean
    origin = np.array(
        [
            sx - back_off * eu[0] + P["spine_off"] * ev[0],
            sy - back_off * eu[1] + P["spine_off"] * ev[1],
            0.0,
        ],
        dtype=np.float64,
    )
    prm = pouch_params_at(p)
    lug_v = np.array([prm["lug_v"], prm["lug_v"]], dtype=np.float64)
    lug_z = np.array([-prm["w_z"], prm["w_z"]], dtype=np.float64)
    lug_u, _, _ = pouch_inner_u(lug_v, lug_z, prm)
    lugs = [
        origin + float(lug_u[k]) * eu + float(lug_v[k]) * ev + float(lug_z[k]) * ez
        for k in range(2)
    ]
    F = SLING_FORK
    tips = [
        np.array([F["tip_x"], F["tip_y"], -F["tip_z"]], dtype=np.float64),
        np.array([F["tip_x"], F["tip_y"], F["tip_z"]], dtype=np.float64),
    ]
    return {
        "launcher": "sling",
        "seat": (sx, sy),
        "origin": origin,
        "eu": eu,
        "ev": ev,
        "ez": ez,
        "lean": lean,
        "params": prm,
        "lugs": lugs,
        "tips": tips,
    }


def cannon_rig_frame(angle_deg: float, pull: float, com_h: float, draw_m: float) -> dict[str, Any]:
    """Exact 3D Spring Cannon barrel frame and piston plate face in launcher-local coordinates."""
    p = _clamp(float(pull), 0.0, 1.0)
    a = math.radians(float(angle_deg))
    ux, uy = math.cos(a), math.sin(a)
    C = SEAT_CANNON
    R = CANNON_RIG
    lift = cannon_lift(angle_deg)
    pivot = np.array([C["pivot"][0], C["pivot"][1] + lift, 0.0], dtype=np.float64)
    eu = np.array([ux, uy, 0.0], dtype=np.float64)
    ev = np.array([-uy, ux, 0.0], dtype=np.float64)
    ez = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    d = float(draw_m) * p
    seat_r = C["seat_m"] - d
    plate_x = seat_r - R["plate_off"]
    origin = pivot + plate_x * eu
    sx, sy = float(pivot[0] + ux * seat_r), float(pivot[1] + uy * seat_r)
    return {
        "launcher": "cannon",
        "seat": (sx, sy),
        "pivot": pivot,
        "lift": lift,
        "angle_rad": a,
        "origin": origin,
        "eu": eu,
        "ev": ev,
        "ez": ez,
        "seat_r": seat_r,
        "plate_x": plate_x,
        "inner_r": R["inner_r"],
        "back_m": C["back_m"],
        "front_m": C["front_m"],
    }


def _rot_y(rad: float) -> np.ndarray:
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)


def _rot_z(rad: float) -> np.ndarray:
    c, s = math.cos(rad), math.sin(rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def _project_sling(
    pos: np.ndarray,
    vel: np.ndarray,
    frame: dict[str, Any],
    fric: float,
    floor_y: float = 0.015,
    soft_k: float = 0.0,
) -> None:
    """Enforce the exact 3D curved cradle surface + floor clearance.

    When ``soft_k > 0`` (during equilibrium relaxation), applies compliant fractional push-out so
    internal tetrahedra compress smoothly without flat-pancaking. When ``soft_k == 0`` (final pass),
    enforces exact zero penetration inside the pouch footprint.
    """
    origin = frame["origin"]
    eu = frame["eu"]
    ev = frame["ev"]
    prm = frame["params"]
    w_z = prm["w_z"]
    h_bot = prm["h_bot"]
    h_top = prm["h_top"]
    relax = soft_k if soft_k > 0.0 else 1.0

    rel = pos.astype(np.float64) - origin[None, :]
    u = rel[:, 0] * eu[0] + rel[:, 1] * eu[1]
    v = rel[:, 0] * ev[0] + rel[:, 1] * ev[1]
    z = rel[:, 2]

    # Footprint with smooth lip rounding margin
    pad = 0.022
    in_zone = (np.abs(z) <= w_z + pad) & (v >= -h_bot - pad) & (v <= h_top + pad)
    if np.any(in_zone):
        zi = z[in_zone]
        vi = v[in_zone]
        ui = u[in_zone]
        u_surf, du_dv, du_dz = pouch_inner_u(vi, zi, prm)
        dz_out = np.maximum(0.0, np.abs(zi) - w_z) / pad
        dv_out = np.maximum(np.maximum(0.0, -h_bot - vi), np.maximum(0.0, vi - h_top)) / pad
        edge_d = np.minimum(1.0, np.hypot(dz_out, dv_out))
        u_eff = u_surf - 0.018 * (edge_d * edge_d)

        pen = u_eff - ui
        hit_local = (pen > 0.0) & (pen < 0.16)
        if np.any(hit_local):
            idx = np.nonzero(in_zone)[0][hit_local]
            p_hit = pen[hit_local] * relax
            dv_h = du_dv[hit_local]
            dz_h = du_dz[hit_local]
            n2 = 1.0 + dv_h * dv_h + dz_h * dz_h
            inv_n = 1.0 / np.sqrt(n2)
            step = p_hit / n2
            du_corr = step
            dv_corr = -step * dv_h
            dz_corr = -step * dz_h

            dx = du_corr * eu[0] + dv_corr * ev[0]
            dy = du_corr * eu[1] + dv_corr * ev[1]
            pos[idx, 0] += dx.astype(np.float32)
            pos[idx, 1] += dy.astype(np.float32)
            pos[idx, 2] += dz_corr.astype(np.float32)

            if soft_k <= 0.0:
                # Strict safety pass inside exact pouch rectangle: guarantee u >= u_inner(v, z)
                in_exact = np.abs(pos[idx, 2]) <= w_z
                if np.any(in_exact):
                    eidx = idx[in_exact]
                    r2 = pos[eidx].astype(np.float64) - origin[None, :]
                    u2 = r2[:, 0] * eu[0] + r2[:, 1] * eu[1]
                    v2 = r2[:, 0] * ev[0] + r2[:, 1] * ev[1]
                    z2 = r2[:, 2]
                    ok_v = (v2 >= -h_bot) & (v2 <= h_top)
                    if np.any(ok_v):
                        eidx = eidx[ok_v]
                        u_req, _, _ = pouch_inner_u(v2[ok_v], z2[ok_v], prm)
                        rem = np.maximum(0.0, u_req + 1e-4 - u2[ok_v])
                        pos[eidx, 0] += (rem * eu[0]).astype(np.float32)
                        pos[eidx, 1] += (rem * eu[1]).astype(np.float32)

            nx_w = (eu[0] - dv_h * ev[0]) * inv_n
            ny_w = (eu[1] - dv_h * ev[1]) * inv_n
            nz_w = (-dz_h) * inv_n
            vh = vel[idx].astype(np.float64)
            vn = vh[:, 0] * nx_w + vh[:, 1] * ny_w + vh[:, 2] * nz_w
            closing = vn < 0.0
            if np.any(closing):
                ci = idx[closing]
                v_c = vh[closing]
                vn_c = vn[closing]
                nx_c, ny_c, nz_c = nx_w[closing], ny_w[closing], nz_w[closing]
                vt_x = v_c[:, 0] - vn_c * nx_c
                vt_y = v_c[:, 1] - vn_c * ny_c
                vt_z = v_c[:, 2] - vn_c * nz_c
                keep_t = max(0.25, 1.0 - 0.55 * fric)
                vel[ci, 0] = (vt_x * keep_t).astype(np.float32)
                vel[ci, 1] = (vt_y * keep_t).astype(np.float32)
                vel[ci, 2] = (vt_z * keep_t).astype(np.float32)

    below = pos[:, 1] < floor_y
    if np.any(below):
        if soft_k > 0.0:
            pos[below, 1] += ((floor_y - pos[below, 1]) * np.float32(relax))
        else:
            pos[below, 1] = np.float32(floor_y)
        vel[below, 1] = np.maximum(vel[below, 1], np.float32(0.0))
        vel[below, 0] *= np.float32(0.5)
        vel[below, 2] *= np.float32(0.5)


def _project_cannon(
    pos: np.ndarray,
    vel: np.ndarray,
    frame: dict[str, Any],
    fric: float,
    floor_y: float = 0.015,
    soft_k: float = 0.0,
) -> None:
    """Enforce the Spring Cannon's piston plate and curved steel half-pipe collider."""
    pivot = frame["pivot"]
    eu = frame["eu"]
    ev = frame["ev"]
    plate_x = frame["plate_x"]
    inner_r = frame["inner_r"]
    front_m = frame["front_m"]
    back_m = frame["back_m"]
    keep_t = max(0.30, 1.0 - 0.50 * fric)
    relax = soft_k if soft_k > 0.0 else 1.0

    rel = pos.astype(np.float64) - pivot[None, :]
    xb = rel[:, 0] * eu[0] + rel[:, 1] * eu[1]
    yb = rel[:, 0] * ev[0] + rel[:, 1] * ev[1]
    zb = rel[:, 2]

    # 1. Piston plate face: x_b >= plate_x
    behind_plate = xb < plate_x
    if np.any(behind_plate):
        idx = np.nonzero(behind_plate)[0]
        gap = (plate_x - xb[idx]) * relax
        pos[idx, 0] += (gap * eu[0]).astype(np.float32)
        pos[idx, 1] += (gap * eu[1]).astype(np.float32)
        vn = vel[idx, 0].astype(np.float64) * eu[0] + vel[idx, 1].astype(np.float64) * eu[1]
        closing = vn < 0.0
        if np.any(closing):
            ci = idx[closing]
            vc = vel[ci].astype(np.float64)
            vnc = vn[closing]
            vel[ci, 0] = ((vc[:, 0] - vnc * eu[0]) * keep_t).astype(np.float32)
            vel[ci, 1] = ((vc[:, 1] - vnc * eu[1]) * keep_t).astype(np.float32)
            vel[ci, 2] *= np.float32(keep_t)
        xb[idx] += gap

    # 2. Curved cylindrical barrel wall (half-pipe z <= 0 plus lower trough support)
    in_len = (xb >= -back_m) & (xb <= front_m + 0.04)
    if np.any(in_len):
        r_yz = np.hypot(yb, zb)
        hit_rad = in_len & (r_yz > inner_r) & ((zb <= 0.06) | (yb < -0.04))
        if np.any(hit_rad):
            idx = np.nonzero(hit_rad)[0]
            rr = np.maximum(1e-6, r_yz[idx])
            ny = yb[idx] / rr
            nz = zb[idx] / rr
            pen = (rr - inner_r) * relax
            pos[idx, 0] -= (pen * ny * ev[0]).astype(np.float32)
            pos[idx, 1] -= (pen * ny * ev[1]).astype(np.float32)
            pos[idx, 2] -= (pen * nz).astype(np.float32)
            vy_b = vel[idx, 0].astype(np.float64) * ev[0] + vel[idx, 1].astype(np.float64) * ev[1]
            vz_b = vel[idx, 2].astype(np.float64)
            vr = vy_b * ny + vz_b * nz
            out_v = vr > 0.0
            if np.any(out_v):
                ci = idx[out_v]
                vrc = vr[out_v]
                nyc, nzc = ny[out_v], nz[out_v]
                vel[ci, 0] -= (vrc * nyc * ev[0]).astype(np.float32)
                vel[ci, 1] -= (vrc * nyc * ev[1]).astype(np.float32)
                vel[ci, 2] -= (vrc * nzc).astype(np.float32)
                vel[ci] *= np.float32(keep_t)
        front_lim = inner_r * 0.85
        too_front = in_len & (zb > front_lim)
        if np.any(too_front):
            if soft_k > 0.0:
                pos[too_front, 2] -= ((pos[too_front, 2] - front_lim) * np.float32(relax))
            else:
                pos[too_front, 2] = np.float32(front_lim)
            vel[too_front, 2] = np.minimum(vel[too_front, 2], np.float32(0.0))

    below = pos[:, 1] < floor_y
    if np.any(below):
        if soft_k > 0.0:
            pos[below, 1] += ((floor_y - pos[below, 1]) * np.float32(relax))
        else:
            pos[below, 1] = np.float32(floor_y)
        vel[below, 1] = np.maximum(vel[below, 1], np.float32(0.0))


def _initial_seated_pos(
    asset: Any,
    launcher: str,
    frame: dict[str, Any],
    pull: float,
) -> np.ndarray:
    """Clean initial rigid placement of Boop's rest mesh inside the pouch or barrel before relaxation."""
    rest = np.asarray(asset.tet_verts, dtype=np.float64)
    com0 = np.asarray(asset.rest_com, dtype=np.float64)
    q = rest - com0[None, :]
    sx, sy = frame["seat"]

    if launcher == "cannon":
        # Head-first along barrel +eu, face (+Z) toward camera, feet against piston plate
        R = _rot_z(frame["angle_rad"] - 0.5 * math.pi)
        pos = q @ R.T
        pos[:, 0] += sx
        pos[:, 1] += sy
        # Gently center back against trough so feet start right at the plate
        pos[:, 2] -= 0.03
        return pos.astype(np.float32)

    # Sling: Boop faces downrange (+X, slightly open toward camera), spine aligned with cradle ev
    P = SLING_POUCH
    yaw = math.radians(P["body_yaw_deg"])
    eu = frame["eu"]
    ev = frame["ev"]
    pitch = math.atan2(ev[1], ev[0]) - 0.5 * math.pi
    R = _rot_z(pitch) @ _rot_y(yaw)
    pos = q @ R.T
    # Place slightly in front of the pouch inner surface so relaxation settles cleanly INTO the cup
    pos[:, 0] += sx + 0.032 * eu[0]
    pos[:, 1] += sy + 0.032 * eu[1]
    return pos.astype(np.float32)


def _solve_seat_knot(
    asset: Any,
    preset_params: dict[str, float],
    preset: int,
    launcher: str,
    angle_deg: float,
    pull: float,
    com_h: float,
    draw_m: float,
    gear_levels: tuple[int, int, int],
    vpart: np.ndarray,
    rest_vol: np.ndarray,
    rest_q: np.ndarray,
    init_pos: np.ndarray | None = None,
    n_iters: int = _QS_ITERS_ROOT,
) -> np.ndarray:
    """Solve true quasi-static soft-body equilibrium in the 3D pouch or barrel collider.

    Returns vertex positions in the launcher's local frame (origin at ``launch_point``).
    Uses Boop's real 3,004 vertices, 11 clusters, 9 bones, Lamé volume preservation, and material params.
    """
    frame = (
        cannon_rig_frame(angle_deg, pull, com_h, draw_m)
        if launcher == "cannon"
        else sling_rig_frame(angle_deg, pull, com_h, draw_m)
    )
    pos = (
        init_pos.astype(np.float32, copy=True)
        if init_pos is not None
        else _initial_seated_pos(asset, launcher, frame, pull)
    )
    vel = np.zeros_like(pos)
    n_p = asset.n_part_clusters
    n_v = len(pos)

    # Material properties (real _PRESET_PARAMS: Jelly softest/saggiest, Rubber firmest, Dough moldable)
    omega0 = float(preset_params["omega0"])
    if preset == 3:
        # Dough: viscoplastic softness lets it mold more deeply into the cradle under sustained hold
        omega0 *= 0.85
    lame_nu = float(preset_params["lame_nu"])
    joint_len = float(preset_params["joint_len"])
    joint_ang = float(preset_params["joint_ang"])
    fric = float(preset_params["friction"])
    W_fused = asset.W_fused_presets[preset]

    # Per-vertex gear stiffness & per-cluster mass adjustments (helmet, chestpad, kneepads)
    h_lv, c_lv, k_lv = gear_levels
    stiff_v = np.ones(n_v, dtype=np.float32)
    grav_c = np.ones(n_p, dtype=np.float32)
    if h_lv > 0:
        m_h = vpart == 0
        stiff_v[m_h] *= np.float32(1.0 + 0.14 * h_lv)
        grav_c[0] *= np.float32(1.0 + 0.12 * h_lv)
    if c_lv > 0:
        m_c = (vpart == 1) | (vpart == 2)
        stiff_v[m_c] *= np.float32(1.0 + 0.12 * c_lv)
        grav_c[1:4] *= np.float32(1.0 + 0.06 * c_lv)
    if k_lv > 0:
        m_k = (vpart == 5) | (vpart == 6)
        stiff_v[m_k] *= np.float32(1.0 + 0.10 * k_lv)
        grav_c[8:10] *= np.float32(1.0 + 0.10 * k_lv)

    # Per-bone angular compliance: trunk stays supportive while free head/limbs drape by material weight
    bone_ang_scale = np.array([0.42, 0.90, 0.90, 0.18, 0.16, 0.18, 0.16, 0.20, 0.20], dtype=np.float32)
    if launcher == "cannon":
        bone_ang_scale = np.array([0.65, 0.95, 0.95, 0.35, 0.32, 0.35, 0.32, 0.38, 0.38], dtype=np.float32)

    eu = frame["eu"].astype(np.float32)
    ev = frame["ev"].astype(np.float32)
    ez = frame["ez"].astype(np.float32)
    p = _clamp(float(pull), 0.0, 1.0)
    p_load = p ** 1.35

    # Per-cluster external acceleration -> mapped smoothly via W_part to vertices (zero local tet shear!)
    # Cluster order: 0=head, 1=upper_torso, 2=belly, 3=pelvis, 4=arm_l, 5=hand_l, 6=arm_r, 7=hand_r, 8=leg_l, 9=leg_r
    a_c = np.zeros((n_p, 3), dtype=np.float32)
    if launcher == "sling":
        # Real gravity + pull press: soft Jelly (omega0=56) visibly sinks deeper & droops limbs far more than Rubber (86)
        g_mult_c = np.array([1.55, 1.05, 1.15, 1.05, 2.05, 2.35, 2.05, 2.35, 2.15, 2.15], dtype=np.float32) * grav_c
        a_c[:, 1] = np.float32(-9.81) * g_mult_c
        press_mag = float(9.0 + 34.0 * p_load)
        pw = np.array([0.36, 1.05, 1.25, 1.10, 0.36, 0.30, 0.36, 0.30, 0.42, 0.42], dtype=np.float32)
        a_c += (-eu)[None, :] * (press_mag * pw)[:, None]
    else:
        # Cannon: accordion compression of head/torso/belly onto rubber plate without pre-crushing pelvis
        g_mult_c = np.array([1.10, 1.00, 1.04, 0.95, 1.05, 1.08, 1.05, 1.08, 0.90, 0.90], dtype=np.float32) * grav_c
        a_c[:, 1] = np.float32(-9.81) * g_mult_c
        charge_mag = float(3.8 + 16.5 * p_load)
        cw = np.array([1.40, 1.18, 1.08, 0.42, 0.92, 0.92, 0.92, 0.92, 0.15, 0.15], dtype=np.float32)
        a_c += (-eu)[None, :] * (charge_mag * cw)[:, None]
    a_ext = asset.W_part @ a_c

    cm = asset.cluster_mass
    cm_sum = float(cm.sum())
    goal_rhs = np.empty((4 * n_p + 4, 3), dtype=np.float32)
    dt = _QS_DT
    dt32 = np.float32(dt)
    hardening = float(preset_params["hardening"])
    k_base_v = (omega0 * omega0) * stiff_v
    c_v = np.float32(1.90 * omega0) * np.sqrt(stiff_v)
    head_rot = _rot_y(math.radians(SLING_POUCH["head_turn_deg"])).astype(np.float32)
    lean = float(frame.get("lean", 0.0))

    # Initial soft collider clearance before stepping
    if launcher == "sling":
        _project_sling(pos, vel, frame, fric, soft_k=0.35)
    else:
        _project_cannon(pos, vel, frame, fric, soft_k=0.35)

    for it in range(n_iters):
        centers = asset.Wm_norm_T @ pos  # (11, 3)
        A_all = (pos.T @ asset.WQ_flat).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        F_all = A_all @ asset.A_qq_inv
        U, S, Vt = np.linalg.svd(F_all)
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

        # Volume-preserving Lamé bulge (real material lame_nu: Jelly bulges more than Rubber!)
        S_clamped = np.clip(S, np.float32(0.58), np.float32(1.65))
        J = np.clip(S_clamped[:, 0] * S_clamped[:, 1] * S_clamped[:, 2], np.float32(0.52), np.float32(1.95))
        vol_drive = np.float32(lame_nu) * (np.float32(1.0) - J)
        S_target = np.clip(np.float32(1.0) + vol_drive[:, None] / S_clamped, np.float32(0.78), np.float32(1.32))
        M = (U * S_target[:, None, :]) @ Vt

        # Gently turn head cluster toward camera in sling so worried face reads cleanly in side view
        if launcher == "sling":
            R_head_tgt = R[1] @ head_rot
            H_mix = np.float32(0.45) * M[0] + np.float32(0.55) * R_head_tgt
            Uh, _, Vth = np.linalg.svd(H_mix)
            M[0] = (Uh @ Vth) * np.float32(S_target[0].mean())

        # Articulated bones + wide angle cones
        v_cur = centers[asset.bone_c] - centers[asset.bone_p]
        l_cur = np.maximum(np.float32(1e-4), np.sqrt(np.einsum("ij,ij->i", v_cur, v_cur)))
        flex = np.zeros(len(asset.bone_p), dtype=np.float32)
        if launcher == "cannon":
            flex[1] = flex[2] = np.float32(0.02 + 0.05 * p)
            flex[3] = flex[5] = np.float32(0.03)
        else:
            brace = max(0.0, (p - 0.45) / 0.55)
            flex[1] = flex[2] = np.float32(0.05 * p)
            flex[7] = flex[8] = np.float32(0.04 + 0.07 * brace)

        l_target = asset.bone_l_rest * (np.float32(1.0) - flex)
        d_len = v_cur * (l_target / l_cur - np.float32(1.0))[:, None]
        R_mid = np.float32(0.5) * (R[asset.bone_p] + R[asset.bone_c])
        d_ang = np.einsum("bij,bj->bi", R_mid, asset.bone_d_rest) - v_cur
        corr = (
            d_len * np.float32(joint_len)
            + d_ang * (np.float32(joint_ang) * bone_ang_scale)[:, None]
        )

        # Bone cone clamps prevent any limb or head fold-over
        u_ref = (R[asset.bone_p] @ asset.bone_d_rest[:, :, None])[:, :, 0] / np.maximum(
            np.float32(1e-4), asset.bone_l_rest
        )[:, None]
        u_cur = v_cur / l_cur[:, None]
        cos_a = (u_cur * u_ref).sum(axis=1)
        over_cone = cos_a < _SEAT_CONE_COS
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
            u_cone = _SEAT_CONE_COS[oi, None] * ur + _SEAT_CONE_SIN[oi, None] * (tang / t_len[:, None])
            cone_w = np.minimum(np.float32(0.65), (_SEAT_CONE_COS[oi] - cos_a[oi]) * np.float32(2.6))
            corr[oi] += (u_cone * l_cur[oi, None] - v_cur[oi]) * cone_w[:, None]

        c_goal = centers[:n_p] + (asset.bone_scatter @ corr)

        # Natural anatomical seated posture offsets (zero net force across clusters):
        # Kept light so real gravity & material stiffness (Jelly vs Rubber) dominate limb droop and sag.
        dc = np.zeros((n_p, 3), dtype=np.float32)
        if launcher == "sling":
            brace = max(0.0, (p - 0.50) / 0.50)
            arm_fwd = np.float32(0.018 + 0.008 * brace)
            arm_dn = np.float32(-0.024)
            hand_fwd = np.float32(0.024 + 0.010 * brace)
            hand_dn = np.float32(-0.036)
            dc[4] = arm_fwd * eu + arm_dn * ev + np.float32(-0.012) * ez
            dc[5] = hand_fwd * eu + hand_dn * ev + np.float32(-0.010) * ez
            dc[6] = arm_fwd * eu + arm_dn * ev + np.float32(0.012) * ez
            dc[7] = hand_fwd * eu + hand_dn * ev + np.float32(0.010) * ez
            leg_fwd = np.float32(0.034 * (1.0 - 0.30 * lean) + 0.024 * lean)
            leg_dn = np.float32(-0.022)
            dc[8] = leg_fwd * eu + leg_dn * ev
            dc[9] = leg_fwd * eu + leg_dn * ev
            head_back = np.float32(-0.010 - 0.018 * p)
            dc[0] = head_back * eu + np.float32(-0.010 * brace) * ev
            dc[2] = np.float32(0.016 * p) * eu
        else:
            arm_in = np.float32(0.014)
            hand_in = np.float32(0.020)
            arm_back = np.float32(-0.004 * p)
            dc[4] = arm_back * eu + arm_in * ev + np.float32(0.006) * ez
            dc[5] = arm_back * eu + hand_in * ev + np.float32(0.008) * ez
            dc[6] = arm_back * eu - arm_in * ev + np.float32(0.006) * ez
            dc[7] = arm_back * eu - hand_in * ev + np.float32(0.008) * ez
            dc[8] = np.float32(0.005 * p) * eu + np.float32(0.006 * p) * ez
            dc[9] = np.float32(0.005 * p) * eu + np.float32(0.006 * p) * ez
            dc[0] = np.float32(-0.006 * p) * eu

        dc -= ((cm @ dc) / cm_sum)[None, :]
        c_goal = c_goal + dc * np.float32(0.38)

        goal_rhs[:n_p] = c_goal
        goal_rhs[n_p : 4 * n_p] = M[:n_p].transpose(0, 2, 1).reshape(3 * n_p, 3)
        goal_rhs[4 * n_p] = centers[n_p]
        goal_rhs[4 * n_p + 1 :] = M[n_p].T
        goal = W_fused @ goal_rhs

        # Soft centering spring toward seat anchor (keeps body seated in cup without fighting sag)
        if launcher == "sling":
            rel_c = centers[n_p].astype(np.float64) - frame["origin"]
            v_err = float(rel_c[0] * ev[0] + rel_c[1] * ev[1]) - (-SLING_POUCH["spine_off"])
            z_err = float(rel_c[2])
            a_hold = (-ev * np.float32(22.0 * v_err)) + (-ez * np.float32(38.0 * z_err))
            a_tot = a_ext + a_hold[None, :]
        else:
            rel_c = centers[n_p].astype(np.float64) - frame["pivot"]
            x_err = float(rel_c[0] * eu[0] + rel_c[1] * eu[1]) - frame["seat_r"]
            a_ret = -eu * np.float32(max(0.0, 24.0 * x_err))
            a_tot = a_ext + a_ret[None, :]

        # Semi-implicit critically damped quasi-static update WITH hardening
        err = goal - pos
        err2 = np.einsum("ij,ij->i", err, err)
        h_mul = np.float32(1.0) + np.float32(hardening) * np.minimum(
            np.float32(3.5), err2 * np.float32(1.0 / (0.085 * 0.085))
        )
        k_v = k_base_v * h_mul
        denom_v = (np.float32(1.0) + c_v * dt32 + k_v * np.float32(dt * dt))[:, None]
        vel = (vel + (err * k_v[:, None] + a_tot) * dt32) / denom_v
        pos += vel * dt32

        sk = 0.72 if it < n_iters - 2 else 1.0
        if launcher == "sling":
            _project_sling(pos, vel, frame, fric, soft_k=sk)
        else:
            _project_cannon(pos, vel, frame, fric, soft_k=sk)

    # Anti-inversion polish on the few tets compressed against leather/plate + exact zero-penetration finish
    _uninvert_tets(pos, asset.tets, rest_vol, rest_q, frame, launcher, fric, iters=5)
    return pos


def _world_to_frame(pos: np.ndarray, frame: dict[str, Any]) -> np.ndarray:
    """Convert launcher-local positions ``(N, 3)`` into pouch/barrel-local ``(u, v, z)`` coordinates."""
    origin = frame["origin"].astype(np.float32)
    eu = frame["eu"].astype(np.float32)
    ev = frame["ev"].astype(np.float32)
    rel = pos - origin[None, :]
    out = np.empty_like(pos)
    out[:, 0] = rel[:, 0] * eu[0] + rel[:, 1] * eu[1]
    out[:, 1] = rel[:, 0] * ev[0] + rel[:, 1] * ev[1]
    out[:, 2] = rel[:, 2]
    return out


def _frame_to_world(local_uvz: np.ndarray, frame: dict[str, Any]) -> np.ndarray:
    """Convert pouch/barrel-local ``(u, v, z)`` positions ``(N, 3)`` back to launcher-local world coords."""
    origin = frame["origin"].astype(np.float32)
    eu = frame["eu"].astype(np.float32)
    ev = frame["ev"].astype(np.float32)
    out = np.empty_like(local_uvz)
    out[:, 0] = origin[0] + local_uvz[:, 0] * eu[0] + local_uvz[:, 1] * ev[0]
    out[:, 1] = origin[1] + local_uvz[:, 0] * eu[1] + local_uvz[:, 1] * ev[1]
    out[:, 2] = origin[2] + local_uvz[:, 2]
    return out


class SeatDeformer:
    """Stateless, order-independent cached soft-body seat deformer.

    For each ``(launcher, preset, gear_levels, stroke_key)`` table, lazily solves a 5 x 4 grid of
    quasi-static equilibria in the real 11-cluster soft-body solver (always along the deterministic
    chain ``pull = 0 -> 0.33 -> 0.67 -> 1.0`` per angle knot) and stores each pose in the pouch/barrel
    local frame. Live queries bilinearly blend the 4 bracketing poses in frame-local coordinates,
    transform to world space, and run 1 exact collider projection (< 0.5 ms in Pyodide).
    """

    def __init__(self, preset_params: dict[int, dict[str, float]]) -> None:
        self._preset_params = preset_params
        # key = (launcher, preset, gear_levels, stroke_mm) -> dict[(ia, ip), np.ndarray (N,3) local_uvz]
        self._tables: dict[tuple[Any, ...], dict[tuple[int, int], np.ndarray]] = {}
        self._max_tables = 16
        self._rest_cache: tuple[int, np.ndarray, np.ndarray] | None = None

    def clear(self) -> None:
        self._tables.clear()

    def _rest_tet_data(self, asset: Any) -> tuple[np.ndarray, np.ndarray]:
        aid = id(asset)
        if self._rest_cache is not None and self._rest_cache[0] == aid:
            return self._rest_cache[1], self._rest_cache[2]
        rv = _tet_vols(asset.tet_verts, asset.tets)
        rt = asset.tet_verts[asset.tets]
        rq = (rt - rt.mean(axis=1, keepdims=True)).astype(np.float32)
        self._rest_cache = (aid, rv, rq)
        return rv, rq

    @staticmethod
    def _angle_knots(launcher: str) -> tuple[float, ...]:
        return CANNON_ANGLE_KNOTS if launcher == "cannon" else SLING_ANGLE_KNOTS

    def _table(self, key: tuple[Any, ...]) -> dict[tuple[int, int], np.ndarray]:
        tbl = self._tables.get(key)
        if tbl is None:
            if len(self._tables) >= self._max_tables:
                # Evict oldest table deterministically
                self._tables.pop(next(iter(self._tables)))
            tbl = {}
            self._tables[key] = tbl
        return tbl

    def _ensure_knot(
        self,
        asset: Any,
        vpart: np.ndarray,
        com_h: float,
        launcher: str,
        preset: int,
        gear_levels: tuple[int, int, int],
        draw_m: float,
        ia: int,
        ip: int,
    ) -> np.ndarray:
        """Return cached frame-local pose for knot ``(ia, ip)``, solving its deterministic pull chain if needed."""
        stroke_mm = int(round(float(draw_m) * 1000.0))
        key = (launcher, int(preset), gear_levels, stroke_mm)
        tbl = self._table(key)
        if (ia, ip) in tbl:
            return tbl[(ia, ip)]

        # Each knot (ia, ip) is solved independently from Boop's clean rest mesh -> 100% stateless,
        # order-independent, zero chaining drift, and O(1) cold solve for any jumped-to (angle, pull).
        angles = self._angle_knots(launcher)
        ang = angles[ia]
        p_val = PULL_KNOTS[ip]
        params = self._preset_params[int(preset)]
        frame = (
            cannon_rig_frame(ang, p_val, com_h, draw_m)
            if launcher == "cannon"
            else sling_rig_frame(ang, p_val, com_h, draw_m)
        )
        rest_vol, rest_q = self._rest_tet_data(asset)
        solved = _solve_seat_knot(
            asset=asset,
            preset_params=params,
            preset=int(preset),
            launcher=launcher,
            angle_deg=ang,
            pull=p_val,
            com_h=com_h,
            draw_m=draw_m,
            gear_levels=gear_levels,
            vpart=vpart,
            rest_vol=rest_vol,
            rest_q=rest_q,
            init_pos=None,
            n_iters=_QS_ITERS_ROOT,
        )
        local = _world_to_frame(solved, frame)
        tbl[(ia, ip)] = local
        return local

    def warm_one(
        self,
        asset: Any,
        vpart: np.ndarray,
        com_h: float,
        launcher: str,
        preset: int,
        gear_levels: tuple[int, int, int],
        draw_m: float,
    ) -> bool:
        """Solve at most ONE uncached knot for the active setup (for hitch-free background warming in idle ticks).

        Returns True if a knot was solved, False if the entire 5 x 4 table is already warm.
        """
        stroke_mm = int(round(float(draw_m) * 1000.0))
        key = (launcher, int(preset), gear_levels, stroke_mm)
        tbl = self._table(key)
        n_a = len(self._angle_knots(launcher))
        n_p = len(PULL_KNOTS)
        # Warm pull=0 across all angles first, then pull=0.33, 0.67, 1.0 (each step only runs 1 knot!)
        for ip in range(n_p):
            for ia in range(n_a):
                if (ia, ip) not in tbl:
                    self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia, ip)
                    return True
        return False

    def seat_deform(
        self,
        asset: Any,
        vpart: np.ndarray,
        com_h: float,
        launcher: str,
        angle_deg: float,
        pull: float,
        preset: int,
        gear_levels: tuple[int, int, int],
        draw_m: float,
        launch_pt: np.ndarray | tuple[float, float] = (0.0, 0.0),
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Evaluate the stateless seated soft-body shape in world coordinates + exact launcher rig frame."""
        angles = self._angle_knots(launcher)
        ang = _clamp(float(angle_deg), angles[0], angles[-1])
        p = _clamp(float(pull), 0.0, 1.0)

        # Bracketing angle knots
        ia0 = 0
        for i in range(len(angles) - 1):
            if ang >= angles[i]:
                ia0 = i
        ia1 = min(len(angles) - 1, ia0 + 1)
        ta = (ang - angles[ia0]) / max(1e-9, angles[ia1] - angles[ia0]) if ia1 > ia0 else 0.0

        # Bracketing pull knots
        ip0 = 0
        for i in range(len(PULL_KNOTS) - 1):
            if p >= PULL_KNOTS[i]:
                ip0 = i
        ip1 = min(len(PULL_KNOTS) - 1, ip0 + 1)
        tp = (p - PULL_KNOTS[ip0]) / max(1e-9, PULL_KNOTS[ip1] - PULL_KNOTS[ip0]) if ip1 > ip0 else 0.0

        # Fetch up to 4 bracketing poses (skipping zero-weight corners)
        q00 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia0, ip0)
        if ta <= 1e-6 and tp <= 1e-6:
            local = q00.copy()
        elif ta <= 1e-6:
            q01 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia0, ip1)
            local = q00 * np.float32(1.0 - tp) + q01 * np.float32(tp)
        elif tp <= 1e-6:
            q10 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia1, ip0)
            local = q00 * np.float32(1.0 - ta) + q10 * np.float32(ta)
        else:
            q10 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia1, ip0)
            q01 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia0, ip1)
            q11 = self._ensure_knot(asset, vpart, com_h, launcher, preset, gear_levels, draw_m, ia1, ip1)
            w00 = np.float32((1.0 - ta) * (1.0 - tp))
            w10 = np.float32(ta * (1.0 - tp))
            w01 = np.float32((1.0 - ta) * tp)
            w11 = np.float32(ta * tp)
            local = q00 * w00 + q10 * w10 + q01 * w01 + q11 * w11

        frame = (
            cannon_rig_frame(ang, p, com_h, draw_m)
            if launcher == "cannon"
            else sling_rig_frame(ang, p, com_h, draw_m)
        )
        pos_local = _frame_to_world(local, frame)

        # Single exact collider projection pass guarantees zero penetration at any off-knot (angle, pull)
        zero_vel = np.zeros_like(pos_local)
        fric = float(self._preset_params[int(preset)]["friction"])
        if launcher == "sling":
            _project_sling(pos_local, zero_vel, frame, fric)
        else:
            _project_cannon(pos_local, zero_vel, frame, fric)

        # Shift from launcher-local to world coordinates
        lx, ly = float(launch_pt[0]), float(launch_pt[1])
        if lx != 0.0:
            pos_local[:, 0] += np.float32(lx)
        if ly != 0.0:
            pos_local[:, 1] += np.float32(ly)
        return pos_local, frame
