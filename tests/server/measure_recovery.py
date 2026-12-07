"""Measure material-driven shape recovery, impact fidelity, energy/jitter, tick cost,
thickness/silhouette readability, and get-up time on the CPU stand-in (ToyBackend).

Gates covered:
  S1  Volume ratio and shape RMS over time (4 materials x 3 hits x 5 seeds)
  S2  Peak deformation, min volume during hit, peak force within 5% of baseline commit
  S3  No energy gain; KE and max vertex speed at rest <= baseline floor within 6 s (10 s Dough)
  S4  Single-threaded tick cost growth <= 3% vs baseline
  S7  At rest (3 hits + 1.2 m drop flat on back/face, 5 seeds): torso & every limb thickness
      >= 60% of rest, default-camera silhouette area >= 70% of rest
  S8  Head back above 50% of standing height (Rubber <= 1.5 s, Jelly <= 2.5 s, Gummy <= 4.0 s,
      Dough <= 10.0 s)

Usage:
    python tests/server/measure_recovery.py --out out/baseline_89553f0.json
    python tests/server/measure_recovery.py --baseline out/baseline_89553f0.json --out out/after.json
    python tests/server/measure_recovery.py --only s1,s7,s8
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from measure_charged_throw import CAMS, Rig, _nobusy, hold_ticks_for  # noqa: E402
from server.protocol import BTN_ACT, PARTY_PLANE_TAG, prop_party  # noqa: E402
from server.toy_backend import ToyBackend, _PRESET_PARAMS, _tet_signed_volumes  # noqa: E402

STANDING_H0 = 0.400
BOWLING_TOOL = 5

# Ordered Rubber < Jelly < Gummy < Dough
MATERIALS: tuple[tuple[int, str], ...] = (
    (2, "Rubber"),
    (0, "Jelly"),
    (1, "Gummy"),
    (3, "Dough"),
)

# S1 & S8 targets (material name -> thresholds)
TARGETS: dict[str, dict[str, Any]] = {
    "Rubber": {
        "vol_back_max_s": 0.6,
        "vol_back_min_s": 0.0,
        "shape_back_max_s": 1.0,
        "head_up_max_s": 1.5,
        "rest_check_s": 6.0,
    },
    "Jelly": {
        "vol_back_max_s": 1.2,
        "vol_back_min_s": 0.0,
        "shape_back_max_s": 2.5,
        "head_up_max_s": 2.5,
        "rest_check_s": 6.0,
    },
    "Gummy": {
        "vol_back_max_s": 3.0,
        "vol_back_min_s": 2.0,
        "shape_back_max_s": 3.5,
        "head_up_max_s": 4.0,
        "rest_check_s": 6.0,
    },
    "Dough": {
        "vol_3s_min": 0.80,
        "vol_3s_max": 0.95,
        "vol_back_max_s": 8.0,
        "vol_back_min_s": 0.0,
        "shape_back_max_s": 10.0,
        "head_up_max_s": 10.0,
        "rest_check_s": 10.0,
    },
}

HIT_KINDS = ("tap", "full", "wall")
S7_SCENARIOS = ("tap", "full", "wall", "drop_back", "drop_face")
LIMB_NAMES = ("arm_l", "arm_r", "leg_l", "leg_r")


def _kabsch_rms_pct(pos: np.ndarray, asset: Any) -> float:
    """Mass-weighted Kabsch-aligned RMS distance to rest shape, as % of standing height H0."""
    com = asset.Wm_norm_T[-1] @ pos
    pc = (pos - com[None, :]).astype(np.float64)
    qc = asset.q_global.astype(np.float64)
    w = asset.vert_mass.astype(np.float64)
    H = (qc * w[:, None]).T @ pc
    U, _S, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if np.linalg.det(R) < 0.0:
        Vt[-1, :] *= -1.0
        R = Vt.T @ U.T
    diff = pc - qc @ R.T
    rms = math.sqrt(float(np.sum(w * np.einsum("ij,ij->i", diff, diff)) / asset.total_mass))
    return (rms / STANDING_H0) * 100.0


def _part_min_thickness(pts: np.ndarray) -> float:
    """Smallest principal-axis extent (m) of a 3D part vertex cloud."""
    c = pts.mean(axis=0)
    x = (pts - c[None, :]).astype(np.float64)
    cov = (x.T @ x) / max(1, len(x))
    _vals, vecs = np.linalg.eigh(cov)
    proj = x @ vecs[:, 0]  # smallest variance axis = thickness axis
    return float(proj.max() - proj.min())


def _part_masks(asset: Any) -> dict[str, np.ndarray]:
    """Map part name -> boolean mask over tet vertices."""
    n_tet = len(asset.tet_verts)
    n_parts = len(asset.part_names)
    votes = np.zeros((n_tet, n_parts), dtype=np.float32)
    for col in range(4):
        np.add.at(votes, (asset.tets[:, col], asset.tet_part), 1.0)
    vpart = votes.argmax(axis=1)
    return {name: (vpart == idx) for idx, name in enumerate(asset.part_names)}


def _silhouette_area(
    surf_pos: np.ndarray,
    surf_tris: np.ndarray,
    cam_pos: np.ndarray,
    *,
    ortho_at_com: bool = True,
    grid: int = 160,
) -> float:
    """Compute exact 2D projected silhouette area from ``cam_pos`` via vectorized triangle rasterization.

    If ``ortho_at_com=True``, projects orthogonally along the camera-to-COM ray (returns m^2).
    If ``ortho_at_com=False``, uses perspective projection onto unit focal plane (returns sr).
    """
    pts = surf_pos.astype(np.float64)
    com = pts.mean(axis=0)
    fwd = com - cam_pos
    dist = float(np.linalg.norm(fwd))
    fwd /= max(1e-9, dist)
    up_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    right = np.cross(fwd, up_ref)
    right /= max(1e-9, float(np.linalg.norm(right)))
    up = np.cross(right, fwd)

    rel = pts - cam_pos[None, :]
    z = rel @ fwd
    if ortho_at_com:
        u = (pts - com[None, :]) @ right
        v = (pts - com[None, :]) @ up
    else:
        z_safe = np.maximum(0.1, z)
        u = (rel @ right) / z_safe
        v = (rel @ up) / z_safe

    umin, umax = float(u.min()), float(u.max())
    vmin, vmax = float(v.min()), float(v.max())
    span_u = max(1e-6, umax - umin)
    span_v = max(1e-6, vmax - vmin)
    pad_u = 0.04 * span_u
    pad_v = 0.04 * span_v
    u0, u1 = umin - pad_u, umax + pad_u
    v0, v1 = vmin - pad_v, vmax + pad_v
    du = (u1 - u0) / grid
    dv = (v1 - v0) / grid

    # Rasterize bounding-box-culled triangles onto (grid, grid)
    gx = u0 + (np.arange(grid, dtype=np.float64) + 0.5) * du
    gy = v0 + (np.arange(grid, dtype=np.float64) + 0.5) * dv
    occ = np.zeros((grid, grid), dtype=bool)

    t0 = surf_tris[:, 0]
    t1 = surf_tris[:, 1]
    t2 = surf_tris[:, 2]
    ax, ay = u[t0], v[t0]
    bx, by = u[t1], v[t1]
    cx, cy = u[t2], v[t2]

    # Triangle AABBs in pixel coords
    ix0 = np.clip(np.floor((np.minimum(np.minimum(ax, bx), cx) - u0) / du).astype(np.int32), 0, grid - 1)
    ix1 = np.clip(np.ceil((np.maximum(np.maximum(ax, bx), cx) - u0) / du).astype(np.int32), 0, grid - 1)
    iy0 = np.clip(np.floor((np.minimum(np.minimum(ay, by), cy) - v0) / dv).astype(np.int32), 0, grid - 1)
    iy1 = np.clip(np.ceil((np.maximum(np.maximum(ay, by), cy) - v0) / dv).astype(np.int32), 0, grid - 1)

    area2 = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    valid = np.abs(area2) > 1e-12
    for idx in np.nonzero(valid)[0]:
        x0_i, x1_i = int(ix0[idx]), int(ix1[idx])
        y0_i, y1_i = int(iy0[idx]), int(iy1[idx])
        px = gx[x0_i : x1_i + 1][None, :]
        py = gy[y0_i : y1_i + 1][:, None]
        e0 = (bx[idx] - ax[idx]) * (py - ay[idx]) - (by[idx] - ay[idx]) * (px - ax[idx])
        e1 = (cx[idx] - bx[idx]) * (py - by[idx]) - (cy[idx] - by[idx]) * (px - bx[idx])
        e2 = (ax[idx] - cx[idx]) * (py - cy[idx]) - (ay[idx] - cy[idx]) * (px - cx[idx])
        if area2[idx] > 0.0:
            inside = (e0 >= 0.0) & (e1 >= 0.0) & (e2 >= 0.0)
        else:
            inside = (e0 <= 0.0) & (e1 <= 0.0) & (e2 <= 0.0)
        occ[y0_i : y1_i + 1, x0_i : x1_i + 1] |= inside

    return float(np.count_nonzero(occ)) * du * dv


def _head_y(pos: np.ndarray, asset: Any) -> float:
    return float(np.sum(pos[asset.anchor_tet_verts[0], 1] * asset.anchor_bary[0]))


def _body_ke(vel: np.ndarray, asset: Any) -> float:
    return float(0.5 * np.sum(asset.vert_mass * np.einsum("ij,ij->i", vel, vel)))


def _max_vert_speed(vel: np.ndarray) -> float:
    return float(np.sqrt(np.einsum("ij,ij->i", vel, vel).max()))


def _torso_front_targets(rig: Rig) -> list[np.ndarray]:
    """Five seeded front-body aim points across torso/belly/chest/head (all reliable direct hits)."""
    sp = rig.surface()
    # Deterministic spread around front torso/chest/pelvis so all 5 seeds strike solidly
    offsets = (
        np.array([0.00, 0.23, 0.06]),
        np.array([0.03, 0.25, 0.06]),
        np.array([-0.03, 0.25, 0.06]),
        np.array([0.00, 0.32, 0.06]),
        np.array([0.00, 0.17, 0.06]),
    )
    pts = []
    for off in offsets:
        j = int(np.argmin(np.sum((sp - off[None, :]) ** 2, axis=1)))
        pts.append(sp[j].copy())
    return pts


def _settle_time(times: list[float], values: list[float], pred: Any, start_idx: int = 0) -> float | None:
    """Earliest time t >= times[start_idx] such that pred(v) holds for ALL ticks from t to end."""
    n = len(values)
    last_bad = -1
    for i in range(start_idx, n):
        if not pred(values[i]):
            last_bad = i
    if last_bad < 0:
        return round(times[start_idx], 3)
    if last_bad + 1 < n:
        return round(times[last_bad + 1], 3)
    return None


def _first_sustained_time(
    times: list[float], values: list[float], pred: Any, start_idx: int = 0, hold_ticks: int = 15
) -> float | None:
    """Earliest time t >= times[start_idx] where pred holds continuously for ``hold_ticks`` ticks."""
    n = len(values)
    run = 0
    for i in range(start_idx, n):
        if pred(values[i]):
            run += 1
            if run >= hold_ticks:
                return round(times[i - hold_ticks + 1], 3)
        else:
            run = 0
    return None


def _run_scenario(
    preset: int,
    scenario: str,
    seed: int,
    *,
    reflexes: bool = True,
    duration_s: float = 10.5,
    part_masks: dict[str, np.ndarray],
    rest_thick: dict[str, float],
    rest_sil_ortho: float,
    rest_sil_persp: float,
    move_pointer_away: bool = True,
) -> dict[str, Any]:
    rig = Rig("default", preset=preset, reflexes=reflexes, seed=seed)
    rig.step(20)
    asset = rig.asset
    b = rig.tb._bodies[0]
    cam = rig.cam

    targets = _torso_front_targets(rig)
    tgt = targets[(seed - 1) % len(targets)]
    pid: int | None = None

    if scenario in ("tap", "full"):
        charge = None if scenario == "tap" else 1.0
        d = rig.ray_to(tgt)
        rig.pointer(d, tool=BOWLING_TOOL, buttons=BTN_ACT, edges=(True, True, False, False))
        pid = rig.tb._held_prop_id
        rig.step(hold_ticks_for(charge))
        rig.pointer(d, tool=BOWLING_TOOL, buttons=0, edges=(False, False, True, False))
        if move_pointer_away:
            # Neutral far hover so the pointer isn't parked 5 cm from Boop's face
            far_dir = rig.ray_to(np.array([1.15, 1.35, 0.0]))
            rig.pointer(far_dir, tool=BOWLING_TOOL, buttons=0, edges=(False, False, False, False))
    elif scenario == "wall":
        vx = (-1.6, -0.8, 0.0, 0.8, 1.6)[(seed - 1) % 5]
        vz = -math.sqrt(max(1.0, 14.0 * 14.0 - vx * vx))
        rig.tb.apply_command(
            "test_launch",
            {"body": 0, "vel": [vx, 2.0, vz]},
            frame=rig.frame,
            busy_cb=_nobusy,
        )
    elif scenario in ("drop_back", "drop_face"):
        # Flat on back (-pi/2 about X) or flat on face (+pi/2 about X), with small seeded yaw
        pitch = -math.pi / 2.0 if scenario == "drop_back" else math.pi / 2.0
        yaw = (-0.28, -0.14, 0.0, 0.14, 0.28)[(seed - 1) % 5]
        # q = q_yaw * q_pitch
        cy, sy = math.cos(yaw * 0.5), math.sin(yaw * 0.5)
        cp, sp = math.cos(pitch * 0.5), math.sin(pitch * 0.5)
        q = [cy * sp, sy * cp, -sy * sp, cy * cp]
        rig.tb.apply_command(
            "test_place",
            {"body": 0, "pos": [0.0, 1.20, 0.0], "orient": q, "vel": [0.0, 0.0, 0.0], "rest": True},
            frame=rig.frame,
            busy_cb=_nobusy,
        )
    else:
        raise ValueError(f"Unknown scenario {scenario}")

    n_ticks = int(round(duration_s * 60.0))
    impact_tick: int | None = None
    peak_force_n = 0.0
    peak_deform_pct = 0.0
    min_vol = 9.0
    min_vol_tick = 0
    peak_def_tick = 0

    times: list[float] = []
    vols: list[float] = []
    rmss: list[float] = []
    head_ys: list[float] = []
    kes: list[float] = []
    max_vs: list[float] = []

    pp = prop_party(pid) if pid is not None else -1
    for k in range(n_ticks + 1):
        if k > 0:
            rig.step(1)
        # Detect impact and peak force during hit window
        if k <= 60:
            for s in rig.tb._last_tick_force_samples:
                is_match = (
                    (scenario in ("tap", "full") and s.other_code == pp)
                    or (scenario == "wall" and (s.other_code & 0xF0000000) == PARTY_PLANE_TAG and (s.other_code & 0xFFFF) >= 2)
                    or (scenario in ("drop_back", "drop_face") and (s.other_code & 0xF0000000) == PARTY_PLANE_TAG)
                )
                if is_match:
                    if impact_tick is None and s.impulse > 0.1:
                        impact_tick = k
                    if s.force > peak_force_n:
                        peak_force_n = float(s.force)

        t_rel = k / 60.0
        vr = float(_tet_signed_volumes(b.pos, asset.tets).sum()) / asset.rest_volume
        rms = _kabsch_rms_pct(b.pos, asset)
        hy = _head_y(b.pos, asset)
        ke = _body_ke(b.vel, asset)
        mv = _max_vert_speed(b.vel)

        times.append(t_rel)
        vols.append(vr)
        rmss.append(rms)
        head_ys.append(hy)
        kes.append(ke)
        max_vs.append(mv)

        if t_rel <= 0.85:
            if vr < min_vol:
                min_vol = vr
                min_vol_tick = k
            if rms > peak_deform_pct:
                peak_deform_pct = rms
                peak_def_tick = k

    t0_s = (impact_tick / 60.0) if impact_tick is not None else 0.0
    t_from_imp = [t - t0_s for t in times]
    imp_idx = impact_tick if impact_tick is not None else 0

    # Settling times relative to impact onset
    start_vol = max(imp_idx, min_vol_tick)
    start_rms = max(imp_idx, peak_def_tick)
    vol_back_s = _settle_time(t_from_imp, vols, lambda v: 0.97 <= v <= 1.06, start_idx=start_vol)
    vol_first_recover_s = _first_sustained_time(t_from_imp, vols, lambda v: v >= 0.97, start_idx=start_vol, hold_ticks=15)
    shape_back_s = _settle_time(t_from_imp, rmss, lambda r: r < 5.0, start_idx=start_rms)

    # Head back above 50% of standing height (asset.rest_head_y)
    head_thresh = 0.50 * asset.rest_head_y
    # Wait until after impact (or lowest head point in first 1.0 s)
    low_head_idx = imp_idx + int(np.argmin(head_ys[imp_idx : min(len(head_ys), imp_idx + 60)]))
    if min(head_ys[imp_idx : min(len(head_ys), imp_idx + 90)]) >= head_thresh:
        head_up_s: float | None = 0.0
    else:
        head_up_s = _settle_time(t_from_imp, head_ys, lambda y: y >= head_thresh, start_idx=low_head_idx)

    # Volume at 3.0 s and 8.0 s after impact
    def _at_t(arr: list[float], sec: float) -> float:
        idx = min(len(arr) - 1, max(0, imp_idx + int(round(sec * 60.0))))
        return float(arr[idx])

    vol_at_3s = _at_t(vols, 3.0)
    vol_at_8s = _at_t(vols, 8.0)

    # Energy & max vertex speed at rest windows (5.5..6.0 s and 9.5..10.0 s after impact)
    def _window_stats(arr: list[float], t_a: float, t_b: float) -> tuple[float, float]:
        ia = min(len(arr) - 1, max(0, imp_idx + int(round(t_a * 60.0))))
        ib = min(len(arr), max(ia + 1, imp_idx + int(round(t_b * 60.0))))
        sl = arr[ia:ib]
        return float(np.mean(sl)), float(np.max(sl))

    ke_6s_mean, ke_6s_max = _window_stats(kes, 5.5, 6.0)
    mv_6s_mean, mv_6s_max = _window_stats(max_vs, 5.5, 6.0)
    ke_10s_mean, ke_10s_max = _window_stats(kes, 9.5, 10.0)
    mv_10s_mean, mv_10s_max = _window_stats(max_vs, 9.5, 10.0)

    # S7 at rest (end of run = 10.5 s): torso thickness, torso y-height, limb thicknesses, silhouettes
    torso_pts = b.pos[part_masks["torso"]]
    torso_thick = _part_min_thickness(torso_pts)
    torso_thick_ratio = torso_thick / rest_thick["torso"]
    torso_y_span = float(torso_pts[:, 1].max() - torso_pts[:, 1].min())
    torso_height_ratio = torso_y_span / rest_thick["torso"]
    limb_ratios = {
        ln: round(_part_min_thickness(b.pos[part_masks[ln]]) / rest_thick[ln], 4)
        for ln in LIMB_NAMES
    }
    surf_now = b.pos[asset.surf_vert_ids]
    sil_ortho = _silhouette_area(surf_now, asset.surf_tris, cam, ortho_at_com=True)
    sil_persp = _silhouette_area(surf_now, asset.surf_tris, cam, ortho_at_com=False)

    return {
        "seed": seed,
        "impact_s": round(t0_s, 3),
        "peak_force_kn": round(peak_force_n / 1000.0, 3),
        "peak_deform_pct": round(peak_deform_pct, 2),
        "min_vol": round(min_vol, 4),
        "vol_at_3s": round(vol_at_3s, 4),
        "vol_at_8s": round(vol_at_8s, 4),
        "vol_end": round(vols[-1], 4),
        "rms_end_pct": round(rmss[-1], 2),
        "vol_back_s": vol_back_s,
        "vol_first_recover_s": vol_first_recover_s,
        "shape_back_s": shape_back_s,
        "head_up_s": head_up_s,
        "head_end_ratio": round(head_ys[-1] / asset.rest_head_y, 3),
        "ke_6s_max_j": round(ke_6s_max, 5),
        "ke_10s_max_j": round(ke_10s_max, 5),
        "max_v_6s_ms": round(mv_6s_max, 4),
        "max_v_10s_ms": round(mv_10s_max, 4),
        "torso_thick_ratio": round(torso_thick_ratio, 4),
        "torso_height_ratio": round(torso_height_ratio, 4),
        "min_limb_thick_ratio": round(min(limb_ratios.values()), 4),
        "limb_ratios": limb_ratios,
        "sil_ortho_ratio": round(sil_ortho / rest_sil_ortho, 4),
        "sil_persp_ratio": round(sil_persp / rest_sil_persp, 4),
        "final_mode": b.mood.reflex_mode,
        "finite": bool(np.isfinite(b.pos).all() and np.isfinite(b.vel).all()),
        "rollbacks": rig.tb._rollback_count,
    }


def measure_rest_floor(reflexes: bool = True) -> dict[str, Any]:
    """Resting KE and fastest-vertex speed floor across all 4 materials at idle standing."""
    out: dict[str, Any] = {}
    for preset, name in MATERIALS:
        rig = Rig("default", preset=preset, reflexes=reflexes, seed=1)
        rig.step(120)
        asset = rig.asset
        b = rig.tb._bodies[0]
        kes, mvs = [], []
        for _ in range(60):
            rig.step(1)
            kes.append(_body_ke(b.vel, asset))
            mvs.append(_max_vert_speed(b.vel))
        out[name] = {
            "ke_max_j": round(max(kes), 6),
            "ke_mean_j": round(float(np.mean(kes)), 6),
            "max_v_ms": round(max(mvs), 5),
        }
    return out


def measure_tick_cost(ticks_per_preset: int = 360) -> dict[str, Any]:
    """Single-threaded tick cost (ms) across all 4 materials (idle + post-hit active)."""
    all_ms: list[float] = []
    by_mat: dict[str, float] = {}
    for preset, name in MATERIALS:
        rig = Rig("default", preset=preset, reflexes=True, seed=1, hook=False)
        rig.step(20)
        tgt = _torso_front_targets(rig)[0]
        d = rig.ray_to(tgt)
        rig.pointer(d, tool=BOWLING_TOOL, buttons=BTN_ACT, edges=(True, True, False, False))
        rig.step(hold_ticks_for(1.0))
        rig.pointer(d, tool=BOWLING_TOOL, buttons=0, edges=(False, False, True, False))
        # Warm up 10 ticks
        rig.step(10)
        ms = []
        for _ in range(ticks_per_preset):
            t0 = time.perf_counter()
            rig.step(1)
            ms.append((time.perf_counter() - t0) * 1000.0)
        by_mat[name] = round(float(np.mean(ms)), 4)
        all_ms.extend(ms)
    arr = np.asarray(all_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(np.mean(arr)), 4),
        "p50_ms": round(float(np.median(arr)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "by_material_ms": by_mat,
        "ticks": len(all_ms),
    }


def _aggregate_cell(rows: list[dict[str, Any]], mat_name: str, scenario: str) -> dict[str, Any]:
    tgt = TARGETS[mat_name]
    vb = [r["vol_back_s"] for r in rows]
    sb = [r["shape_back_s"] for r in rows]
    hu = [r["head_up_s"] for r in rows]
    v3 = [r["vol_at_3s"] for r in rows]
    v8 = [r["vol_at_8s"] for r in rows]

    # S1 check (for the 3 hits)
    s1_pass = True
    if scenario in HIT_KINDS:
        if mat_name == "Dough":
            s1_pass = (
                all(tgt["vol_3s_min"] <= x <= tgt["vol_3s_max"] for x in v3)
                and all(x is not None and x <= tgt["vol_back_max_s"] for x in vb)
                and all(x >= 0.97 for x in v8)
                and all(x is not None and x <= tgt["shape_back_max_s"] for x in sb)
            )
        else:
            s1_pass = (
                all(x is not None and tgt["vol_back_min_s"] <= x <= tgt["vol_back_max_s"] for x in vb)
                and all(x is not None and x <= tgt["shape_back_max_s"] for x in sb)
            )

    # S7 check (torso & limb thickness >= 0.60, silhouette >= 0.70)
    s7_pass = (
        min(r["torso_thick_ratio"] for r in rows) >= 0.60
        and min(r["torso_height_ratio"] for r in rows) >= 0.60
        and min(r["min_limb_thick_ratio"] for r in rows) >= 0.60
        and min(r["sil_ortho_ratio"] for r in rows) >= 0.70
    )

    # S8 check (head up <= target)
    s8_pass = all(x is not None and x <= tgt["head_up_max_s"] for x in hu)

    ke_key = "ke_10s_max_j" if mat_name == "Dough" else "ke_6s_max_j"
    mv_key = "max_v_10s_ms" if mat_name == "Dough" else "max_v_6s_ms"

    def _rng(vals: list[float | None]) -> list[float | None]:
        non_null = [v for v in vals if v is not None]
        if not non_null:
            return [None, None]
        return [round(min(non_null), 3), round(max(non_null), 3)]

    return {
        "s1_pass": s1_pass if scenario in HIT_KINDS else None,
        "s7_pass": s7_pass,
        "s8_pass": s8_pass,
        "vol_back_s": vb,
        "vol_first_recover_s": [r.get("vol_first_recover_s") for r in rows],
        "shape_back_s": sb,
        "head_up_s": hu,
        "vol_at_3s_range": _rng(v3),
        "vol_at_8s_range": _rng(v8),
        "peak_force_kn_mean": round(float(np.mean([r["peak_force_kn"] for r in rows])), 3),
        "peak_deform_pct_mean": round(float(np.mean([r["peak_deform_pct"] for r in rows])), 2),
        "min_vol_mean": round(float(np.mean([r["min_vol"] for r in rows])), 4),
        "min_vol_min": round(min(r["min_vol"] for r in rows), 4),
        "ke_rest_max_j": round(max(r[ke_key] for r in rows), 5),
        "max_v_rest_ms": round(max(r[mv_key] for r in rows), 4),
        "torso_thick_min": round(min(r["torso_thick_ratio"] for r in rows), 4),
        "torso_height_min": round(min(r["torso_height_ratio"] for r in rows), 4),
        "limb_thick_min": round(min(r["min_limb_thick_ratio"] for r in rows), 4),
        "sil_ortho_min": round(min(r["sil_ortho_ratio"] for r in rows), 4),
        "sil_persp_min": round(min(r["sil_persp_ratio"] for r in rows), 4),
        "all_finite": all(r["finite"] for r in rows),
        "rollbacks": sum(r["rollbacks"] for r in rows),
        "seeds": rows,
    }


def _compare_baseline(report: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """Evaluate S2 (5% hit fidelity), S3 (energy & rest jitter vs baseline), S4 (3% tick cost)."""
    s2_cells: dict[str, Any] = {}
    s2_pass = True
    s3_cells: dict[str, Any] = {}
    s3_pass = True

    base_floor = base.get("rest_floor", {})
    for _p, name in MATERIALS:
        # Baseline resting floor: take max of idle resting floor and post-hit resting floor of baseline
        idle_ke = float(base_floor.get(name, {}).get("ke_max_j", 0.01))
        idle_mv = float(base_floor.get(name, {}).get("max_v_ms", 0.05))
        for sc in HIT_KINDS:
            key = f"{name}:{sc}"
            if key not in report.get("cells", {}) or key not in base.get("cells", {}):
                continue
            cur = report["cells"][key]
            bcell = base["cells"][key]

            def _rel_pct(new_v: float, old_v: float) -> float:
                return round((new_v - old_v) / max(1e-6, abs(old_v)) * 100.0, 2)

            f_pct = _rel_pct(cur["peak_force_kn_mean"], bcell["peak_force_kn_mean"])
            d_pct = _rel_pct(cur["peak_deform_pct_mean"], bcell["peak_deform_pct_mean"])
            # "The minimum volume during a hit must never go under today's value by more than 5 %."
            # Also within 5% of today (positive delta = less inverted / better, check >= -0.05 absolute or relative)
            mv_drop = round(bcell["min_vol_mean"] - cur["min_vol_mean"], 4)
            mv_ok = mv_drop <= 0.05
            ok_s2 = (abs(f_pct) <= 5.0) and (abs(d_pct) <= 5.0) and mv_ok
            s2_pass = s2_pass and ok_s2
            s2_cells[key] = {
                "pass": ok_s2,
                "force_delta_pct": f_pct,
                "deform_delta_pct": d_pct,
                "min_vol_now": cur["min_vol_mean"],
                "min_vol_base": bcell["min_vol_mean"],
                "min_vol_drop": mv_drop,
            }

            # S3: KE at rest <= baseline resting floor (with tiny tolerance for float noise if baseline was ~0)
            ke_lim = max(idle_ke, float(bcell["ke_rest_max_j"]), 0.005)
            mv_lim = max(idle_mv, float(bcell["max_v_rest_ms"]), 0.05)
            ok_s3 = (cur["ke_rest_max_j"] <= ke_lim * 1.05 + 1e-4) and (cur["max_v_rest_ms"] <= mv_lim * 1.05 + 1e-3)
            s3_pass = s3_pass and ok_s3
            s3_cells[key] = {
                "pass": ok_s3,
                "ke_now": cur["ke_rest_max_j"],
                "ke_floor": round(ke_lim, 5),
                "max_v_now": cur["max_v_rest_ms"],
                "max_v_floor": round(mv_lim, 4),
            }

    s4_res: dict[str, Any] = {}
    if "tick_cost" in report and "tick_cost" in base:
        cur_ms = report["tick_cost"]["mean_ms"]
        base_ms = base["tick_cost"]["mean_ms"]
        rise_pct = round((cur_ms / max(1e-9, base_ms) - 1.0) * 100.0, 2)
        s4_res = {
            "pass": rise_pct <= 3.0,
            "now_ms": cur_ms,
            "base_ms": base_ms,
            "rise_pct": rise_pct,
        }

    return {
        "s2": {"pass": s2_pass, "cells": s2_cells},
        "s3": {"pass": s3_pass, "cells": s3_cells},
        "s4": s4_res,
    }


def main() -> int:
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("MKL_NUM_THREADS", "1")

    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--no-reflexes", action="store_true")
    ap.add_argument("--only", default="all", help="all, hits, drops, tick")
    ap.add_argument("--baseline", default=None, help="Baseline JSON path for S2/S3/S4 comparison")
    ap.add_argument("--out", default=None, help="Write JSON report to this path")
    args = ap.parse_args()

    reflexes = not args.no_reflexes
    t_start = time.perf_counter()

    # Precompute rest geometry references
    ref_rig = Rig("default", preset=1, reflexes=False, seed=1)
    asset = ref_rig.asset
    part_masks = _part_masks(asset)
    rest_thick = {name: _part_min_thickness(asset.tet_verts[m]) for name, m in part_masks.items()}
    rest_sil_ortho = _silhouette_area(asset.surf_rest, asset.surf_tris, ref_rig.cam, ortho_at_com=True)
    rest_sil_persp = _silhouette_area(asset.surf_rest, asset.surf_tris, ref_rig.cam, ortho_at_com=False)

    scenarios = S7_SCENARIOS if args.only == "all" else (
        HIT_KINDS if args.only == "hits" else (
            ("drop_back", "drop_face") if args.only == "drops" else ()
        )
    )

    report: dict[str, Any] = {
        "reflexes": reflexes,
        "seeds": args.seeds,
        "recover_tau_s": {
            name: _PRESET_PARAMS[p].get("recover_tau_s") for p, name in MATERIALS
        },
        "rest_thick_m": {k: round(v, 4) for k, v in rest_thick.items()},
        "rest_sil_ortho_m2": round(rest_sil_ortho, 5),
        "rest_sil_persp_sr": round(rest_sil_persp, 6),
        "cells": {},
    }

    if args.only in ("all", "hits"):
        report["rest_floor"] = measure_rest_floor(reflexes=reflexes)

    for preset, name in MATERIALS:
        for sc in scenarios:
            rows = [
                _run_scenario(
                    preset,
                    sc,
                    seed,
                    reflexes=reflexes,
                    part_masks=part_masks,
                    rest_thick=rest_thick,
                    rest_sil_ortho=rest_sil_ortho,
                    rest_sil_persp=rest_sil_persp,
                )
                for seed in range(1, args.seeds + 1)
            ]
            cell = _aggregate_cell(rows, name, sc)
            report["cells"][f"{name}:{sc}"] = cell
            print(
                f"[{name:6s}:{sc:9s}] S1={cell['s1_pass']} S7={cell['s7_pass']} S8={cell['s8_pass']} "
                f"volBack={cell['vol_back_s']} shapeBack={cell['shape_back_s']} headUp={cell['head_up_s']} "
                f"v3={cell['vol_at_3s_range']} thickT={cell['torso_thick_min']:.2f}/{cell['torso_height_min']:.2f} "
                f"limb={cell['limb_thick_min']:.2f} sil={cell['sil_ortho_min']:.2f}",
                file=sys.stderr,
                flush=True,
            )

    if args.only in ("all", "tick"):
        report["tick_cost"] = measure_tick_cost()
        print(f"[tick_cost] {report['tick_cost']}", file=sys.stderr, flush=True)

    # Gate summaries
    s1_cells = [v for k, v in report["cells"].items() if k.split(":")[1] in HIT_KINDS]
    s7_cells = list(report["cells"].values())
    s8_cells = [v for k, v in report["cells"].items() if k.split(":")[1] in HIT_KINDS]
    report["gates"] = {
        "s1_pass": all(c["s1_pass"] for c in s1_cells) if s1_cells else None,
        "s7_pass": all(c["s7_pass"] for c in s7_cells) if s7_cells else None,
        "s8_pass": all(c["s8_pass"] for c in s8_cells) if s8_cells else None,
    }

    if args.baseline:
        base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        cmp_res = _compare_baseline(report, base)
        report["gates"]["s2"] = cmp_res["s2"]
        report["gates"]["s3"] = cmp_res["s3"]
        report["gates"]["s4"] = cmp_res["s4"]

    report["elapsed_s"] = round(time.perf_counter() - t_start, 1)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Wrote {out_p}", file=sys.stderr)
    else:
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
