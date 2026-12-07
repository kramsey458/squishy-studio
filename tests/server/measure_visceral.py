"""Measurement suite for ToyBackend visceral physics (Goal 1) and hand power (Goal 3).

Measures honest, rotation-invariant deformation (compression along contact normal,
transverse bulge, elastic wobble ring time & dominant frequency, limb whip relative
to torso frame, rebound ratio, bowling-ball fold & launch, traveling wave lag,
cursor-speed power curves, and CPython tick cost).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.protocol import BTN_ACT  # noqa: E402
from server.toy_backend import ToyBackend, _load_boop_asset  # noqa: E402

PRESET_NAMES = {0: "Jelly", 1: "Gummy", 2: "Rubber", 3: "Dough"}


def _make_backend(preset: int, seed: int = 1) -> ToyBackend:
    tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
    tb.initialize(lambda _p, _m: None)
    tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=lambda _d, _m: None)
    return tb


def _best_fit_rot(pos: np.ndarray, q_rest: np.ndarray, mass: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mass-weighted Kabsch rotation R such that (pos - com) ~= q_rest @ R.T."""
    m_sum = float(mass.sum())
    com = (mass @ pos) / m_sum
    p_rel = pos - com[None, :]
    A = (p_rel * mass[:, None]).T @ q_rest
    U, _, Vt = np.linalg.svd(A)
    R = U @ Vt
    if np.linalg.det(R) < 0.0:
        U[:, 2] *= -1.0
        R = U @ Vt
    return com.astype(np.float32), R.astype(np.float32)


def _rest_metrics() -> dict[str, Any]:
    asset = _load_boop_asset(REPO_ROOT)
    v = asset.tet_verts
    mins = v.min(axis=0)
    maxs = v.max(axis=0)
    span = maxs - mins
    parts: dict[str, np.ndarray] = {}
    for idx, name in enumerate(asset.part_names):
        mask = asset.tet_part == idx
        vids = np.unique(asset.tets[mask].reshape(-1))
        parts[name] = vids
    torso_c = v[parts["torso"]].mean(axis=0)
    part_offsets = {name: (v[vids].mean(axis=0) - torso_c).astype(np.float32) for name, vids in parts.items()}
    # Extremity tip vertices (head top, left/right hand tips, left/right foot tips)
    tips = {
        "head": int(parts["head"][np.argmax(v[parts["head"], 1])]),
        "arm_l": int(parts["arm_l"][np.argmax(v[parts["arm_l"], 0])]),
        "arm_r": int(parts["arm_r"][np.argmin(v[parts["arm_r"], 0])]),
        "leg_l": int(parts["leg_l"][np.argmin(v[parts["leg_l"], 1])]),
        "leg_r": int(parts["leg_r"][np.argmin(v[parts["leg_r"], 1])]),
    }
    tip_offsets = {name: (v[vid] - torso_c).astype(np.float32) for name, vid in tips.items()}
    return {
        "asset": asset,
        "span": span.astype(np.float32),  # (W_x, H_y, D_z)
        "mins": mins.astype(np.float32),
        "maxs": maxs.astype(np.float32),
        "parts": parts,
        "part_offsets": part_offsets,
        "tips": tips,
        "tip_offsets": tip_offsets,
    }


def _local_extents(pos: np.ndarray, rm: dict[str, Any]) -> tuple[np.ndarray, float]:
    """Compute body extents in its own co-rotated rest frame (immune to rigid tumbling)
    and RMS elastic deformation (m) relative to rigid rest shape."""
    asset = rm["asset"]
    com, R = _best_fit_rot(pos, asset.q_global, asset.vert_mass)
    p_local = (pos - com[None, :]) @ R  # back in rest-pose axes (X=width, Y=height, Z=depth)
    ext = (p_local.max(axis=0) - p_local.min(axis=0)).astype(np.float32)
    diff = p_local - asset.q_global
    rms_def = float(math.sqrt(float(np.mean(np.sum(diff * diff, axis=1)))))
    return ext, rms_def


def _limb_swing_m(pos: np.ndarray, core_rot: np.ndarray, rm: dict[str, Any]) -> float:
    """Peak displacement (m) of head/hands/feet tips relative to torso's rigid rest frame."""
    parts = rm["parts"]
    tips = rm["tips"]
    tip_offsets = rm["tip_offsets"]
    torso_c = pos[parts["torso"]].mean(axis=0)
    max_d = 0.0
    for name, vid in tips.items():
        cur = pos[vid] - torso_c
        expected = core_rot @ tip_offsets[name]
        d = float(np.linalg.norm(cur - expected))
        if d > max_d:
            max_d = d
    return max_d


def _ring_time_and_freq(
    signed_strain: np.ndarray, rms_def: np.ndarray, dt_tick: float, impact_idx: int
) -> tuple[float, float]:
    """Compute wobble ring time (time after peak until elastic RMS deformation drops to 10%
    of peak above rest floor) and lowest dominant wobble frequency (Hz)."""
    post_rms = rms_def[impact_idx:]
    post_s = signed_strain[impact_idx:]
    if len(post_rms) < 12:
        return 0.0, 0.0

    # Baseline floor at the very end of the window (in case of gentle breathing ~1 mm)
    rest_floor = min(0.0025, float(np.percentile(post_rms[-min(30, len(post_rms) // 4) :], 20)))
    env = np.maximum(0.0, post_rms - rest_floor)
    peak = float(env.max())
    if peak < 0.003:
        return 0.0, 0.0
    peak_i = int(np.argmax(env))
    thresh = 0.10 * peak
    # Smooth envelope with 5-frame (~83ms) moving max so zero-crossings don't cut ring time short
    tail = env[peak_i:]
    above = np.nonzero(tail >= thresh)[0]
    ring_s = float(above[-1] * dt_tick) if len(above) > 0 else 0.0

    # Dominant frequency from signed strain oscillation after peak
    sig = post_s[peak_i:]
    sig = sig - float(sig[-min(30, max(5, len(sig) // 4)) :].mean())
    if len(sig) < 12:
        return ring_s, 0.0
    win = np.hanning(len(sig))
    n_fft = 1024
    spec = np.abs(np.fft.rfft(sig * win, n=n_fft))
    freqs = np.fft.rfftfreq(n_fft, d=dt_tick)
    band = (freqs >= 1.0) & (freqs <= 20.0)
    if not np.any(band):
        return ring_s, 0.0
    bf = freqs[band]
    bs = spec[band]
    # Find lowest significant spectral peak (>= 35% of global max) to capture fundamental mode
    mx = float(bs.max())
    if mx < 1e-6:
        return ring_s, 0.0
    peaks = []
    for i in range(1, len(bs) - 1):
        if bs[i] >= bs[i - 1] and bs[i] >= bs[i + 1] and bs[i] >= 0.35 * mx:
            peaks.append(float(bf[i]))
    dom_freq = peaks[0] if peaks else float(bf[int(np.argmax(bs))])
    return ring_s, dom_freq


def _measure_wall_hit(preset: int, speed: float, rm: dict[str, Any]) -> dict[str, float]:
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w, rest_h, rest_d = [float(x) for x in rm["span"]]

    # Place Boop facing +Z, moving straight into +X wall (x = 1.2)
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.45, 0.35, 0.0], "vel": [speed, 0.15, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    max_comp_pct = 0.0
    max_bulge_pct = 0.0
    max_limb_m = 0.0
    max_speed = 0.0
    impact_speed = 0.0
    rebound_speed = 0.0
    impact_frame = -1
    strain_x_hist: list[float] = []
    rms_hist: list[float] = []

    near_mask = rm["asset"].tet_verts[:, 0] > 0.06
    far_mask = rm["asset"].tet_verts[:, 0] < -0.06
    near_decel_frame = -1
    far_decel_frame = -1
    prev_near_vx = min(speed, tb.capabilities().speed_cap)
    prev_far_vx = prev_near_vx

    sim_t = 0.0
    for f in range(1, 240):
        sim_t += dt_tick
        out = tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        pos = b.pos
        vel = b.vel
        com_vx = float(vel[:, 0].mean())
        sp_max = float(np.linalg.norm(vel, axis=1).max())
        if sp_max > max_speed:
            max_speed = sp_max

        ext, rms_def = _local_extents(pos, rm)
        wx_loc, hy_loc, dz_loc = float(ext[0]), float(ext[1]), float(ext[2])
        strain_x_hist.append((wx_loc - rest_w) / rest_w)
        rms_hist.append(rms_def)

        hit_wall = any(ev.type == 1 and ev.b == (0x10000000 | 3) for ev in out.events)
        if hit_wall and impact_frame < 0:
            impact_frame = f - 1
            impact_speed = max(impact_speed, float(max(ev.param for ev in out.events if ev.type == 1)))

        near_vx = float(vel[near_mask, 0].mean())
        far_vx = float(vel[far_mask, 0].mean())
        if f >= 2:
            if near_decel_frame < 0 and (prev_near_vx - near_vx) > 0.25 * max(1.0, prev_near_vx):
                near_decel_frame = f
            if far_decel_frame < 0 and (prev_far_vx - far_vx) > 0.25 * max(1.0, prev_far_vx):
                far_decel_frame = f
        prev_near_vx = near_vx
        prev_far_vx = far_vx

        if impact_frame >= 0 and f <= impact_frame + 25:
            # Compression along local X (impact axis) and bulge along local Y/Z
            comp_pct = max(0.0, (rest_w - wx_loc) / rest_w * 100.0)
            bulge_pct = max(0.0, (hy_loc - rest_h) / rest_h * 100.0, (dz_loc - rest_d) / rest_d * 100.0)
            if comp_pct > max_comp_pct:
                max_comp_pct = comp_pct
            if bulge_pct > max_bulge_pct:
                max_bulge_pct = bulge_pct
            if -com_vx > rebound_speed:
                rebound_speed = -com_vx

        limb = _limb_swing_m(pos, b.core_rot, rm)
        if limb > max_limb_m:
            max_limb_m = limb

    ring_s, dom_hz = _ring_time_and_freq(
        np.asarray(strain_x_hist, dtype=np.float64),
        np.asarray(rms_hist, dtype=np.float64),
        dt_tick,
        max(0, impact_frame),
    )
    wave_lag_ms = (
        max(0, far_decel_frame - near_decel_frame) * dt_tick * 1000.0
        if (near_decel_frame >= 0 and far_decel_frame >= 0)
        else 0.0
    )
    return {
        "comp_pct": round(float(max_comp_pct), 1),
        "bulge_pct": round(float(max_bulge_pct), 1),
        "ring_s": round(float(ring_s), 2),
        "freq_hz": round(float(dom_hz), 2),
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
        "rebound_ratio": round(float(rebound_speed / max(0.1, impact_speed if impact_speed > 0 else speed)), 2),
        "max_speed": round(float(max_speed), 2),
        "wave_lag_ms": round(float(wave_lag_ms), 1),
    }


def _measure_drop(preset: int, rm: dict[str, Any]) -> dict[str, float]:
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w, rest_h, rest_d = [float(x) for x in rm["span"]]

    # Feet at y = 1.05 m -> COM ~ 1.24 m, head at 1.45 m (< 1.50 m ceiling)
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 1.05, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    max_comp_pct = 0.0
    max_bulge_pct = 0.0
    max_limb_m = 0.0
    max_speed = 0.0
    impact_frame = -1
    impact_speed = 0.0
    rebound_speed = 0.0
    strain_y_hist: list[float] = []
    rms_hist: list[float] = []

    sim_t = 0.0
    for f in range(1, 260):
        sim_t += dt_tick
        out = tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        pos = b.pos
        vel = b.vel
        sp_max = float(np.linalg.norm(vel, axis=1).max())
        if sp_max > max_speed:
            max_speed = sp_max
        ext, rms_def = _local_extents(pos, rm)
        wx_loc, hy_loc, dz_loc = float(ext[0]), float(ext[1]), float(ext[2])
        strain_y_hist.append((hy_loc - rest_h) / rest_h)
        rms_hist.append(rms_def)

        hit_floor = any(ev.type == 1 and ev.b == (0x10000000 | 0) for ev in out.events)
        if hit_floor and impact_frame < 0:
            impact_frame = f - 1
            impact_speed = max(impact_speed, float(max(ev.param for ev in out.events if ev.type == 1)))

        if impact_frame >= 0 and f <= impact_frame + 30:
            comp_pct = max(0.0, (rest_h - hy_loc) / rest_h * 100.0)
            bulge_pct = max(0.0, (wx_loc - rest_w) / rest_w * 100.0, (dz_loc - rest_d) / rest_d * 100.0)
            if comp_pct > max_comp_pct:
                max_comp_pct = comp_pct
            if bulge_pct > max_bulge_pct:
                max_bulge_pct = bulge_pct
            com_vy = float(vel[:, 1].mean())
            if com_vy > rebound_speed:
                rebound_speed = com_vy

        limb = _limb_swing_m(pos, b.core_rot, rm)
        if limb > max_limb_m:
            max_limb_m = limb

    ring_s, dom_hz = _ring_time_and_freq(
        np.asarray(strain_y_hist, dtype=np.float64),
        np.asarray(rms_hist, dtype=np.float64),
        dt_tick,
        max(0, impact_frame),
    )
    return {
        "comp_pct": round(float(max_comp_pct), 1),
        "bulge_pct": round(float(max_bulge_pct), 1),
        "ring_s": round(float(ring_s), 2),
        "freq_hz": round(float(dom_hz), 2),
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
        "rebound_ratio": round(float(rebound_speed / max(0.1, impact_speed)), 2),
        "max_speed": round(float(max_speed), 2),
    }


def _measure_bowling_hit(preset: int, rm: dict[str, Any]) -> dict[str, float]:
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w = float(rm["span"][0])

    sim_t = 0.0
    for f in range(1, 6):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)

    com0 = tb._bodies[0].pos.mean(axis=0).copy()
    tb.apply_command(
        "test_spawn",
        {"kind": 2, "pos": [-0.45, float(com0[1]) + 0.02, 0.0], "vel": [8.0, 0.2, 0.0]},
        frame=6,
        busy_cb=lambda _d, _m: None,
    )
    max_disp = 0.0
    max_comp_pct = 0.0
    max_limb_m = 0.0
    max_speed = 0.0
    max_fold_mm = 0.0
    for f in range(6, 150):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        com = b.pos.mean(axis=0)
        disp = float(np.linalg.norm(com - com0))
        if disp > max_disp:
            max_disp = disp
        ext, _ = _local_extents(b.pos, rm)
        comp_pct = max(0.0, (rest_w - float(ext[0])) / rest_w * 100.0)
        if comp_pct > max_comp_pct:
            max_comp_pct = comp_pct
        torso_x = float(b.pos[rm["parts"]["torso"], 0].mean())
        head_x = float(b.pos[rm["parts"]["head"], 0].mean())
        legs_x = 0.5 * (
            float(b.pos[rm["parts"]["leg_l"], 0].mean())
            + float(b.pos[rm["parts"]["leg_r"], 0].mean())
        )
        fold = max(0.0, torso_x - 0.5 * (head_x + legs_x)) * 1000.0
        if fold > max_fold_mm:
            max_fold_mm = fold
        sp = float(np.linalg.norm(b.vel, axis=1).max())
        if sp > max_speed:
            max_speed = sp
        limb = _limb_swing_m(b.pos, b.core_rot, rm)
        if limb > max_limb_m:
            max_limb_m = limb

    return {
        "disp_m": round(float(max_disp), 3),
        "comp_pct": round(float(max_comp_pct), 1),
        "fold_mm": round(float(max_fold_mm), 1),
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
        "max_speed": round(float(max_speed), 2),
    }


def _make_pick_frame(tb: ToyBackend, frame: int) -> PickFrame:
    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids].copy()
    return PickFrame(frame=frame, topo_epoch=tb._topo_epoch, surf_pos=spos, props=[])


def _measure_poke(preset: int, cursor_speed: float, rm: dict[str, Any]) -> dict[str, float]:
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w, rest_h, rest_d = [float(x) for x in rm["span"]]

    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    target_pt = np.array([0.0, 0.22, 0.08], dtype=np.float32)
    v_idx = int(np.argmin(np.sum((spos - target_pt[None, :]) ** 2, axis=1)))
    v_pos = spos[v_idx].copy()

    sim_t = 0.0
    seq = 1
    cam_z = 1.32
    for step_i in range(4):
        sim_t += dt_tick
        x_cur = float(v_pos[0]) - cursor_speed * (3 - step_i) * dt_tick
        ro = (x_cur, float(v_pos[1]), cam_z)
        inp = ValidatedInput(
            seq=seq,
            client_ms=step_i * 16,
            ray_origin=ro,
            ray_dir=(0.0, 0.0, -1.0),
            cam_forward=(0.0, 0.0, -1.0),
            depth_offset=0.0,
            buttons=BTN_ACT if step_i == 3 else 0,
            modifiers=0,
            tool=1,
            view_frame=step_i,
            pick_vertex=v_idx if step_i == 3 else 0xFFFFFFFF,
            pick_epoch=1,
        )
        edges = ButtonEdges(
            act_pressed=(step_i == 3),
            act_held=(step_i == 3),
            act_released=False,
            cancel_pressed=False,
        )
        tb.apply_input(inp, edges, _make_pick_frame(tb, step_i), allowed_tool=True)
        tb.step(sub, dt, step_i + 1, sim_t, busy_cb=lambda _d, _m: None)
        seq += 1

    max_com_speed = 0.0
    max_deform_pct = 0.0
    max_limb_m = 0.0
    # Measure peak poke response over the 0.35 s impact window (before any slow post-poke floor tip-over)
    for f in range(5, 26):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        com_sp = float(np.linalg.norm(b.vel.mean(axis=0)))
        if com_sp > max_com_speed:
            max_com_speed = com_sp
        ext, _ = _local_extents(b.pos, rm)
        deform = max(
            abs(float(ext[0]) - rest_w) / rest_w,
            abs(float(ext[1]) - rest_h) / rest_h,
            abs(float(ext[2]) - rest_d) / rest_d,
        ) * 100.0
        if deform > max_deform_pct:
            max_deform_pct = deform
        limb = _limb_swing_m(b.pos, b.core_rot, rm)
        if limb > max_limb_m:
            max_limb_m = limb

    return {
        "max_speed": round(float(max_com_speed), 2),
        "deform_pct": round(float(max_deform_pct), 1),
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
    }


def _measure_grab_yank(preset: int, cursor_speed: float, rm: dict[str, Any]) -> dict[str, float]:
    """Grab Boop's torso, yank at `cursor_speed` m/s for 6 ticks (0.10 s), and release."""
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w, rest_h, rest_d = [float(x) for x in rm["span"]]

    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [-0.55, 0.05, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    v_idx = int(np.argmin(np.sum((spos - np.array([-0.55, 0.28, 0.06])) ** 2, axis=1)))
    p0 = spos[v_idx].copy()

    sim_t = 0.0
    seq = 1
    inp = ValidatedInput(
        seq=seq,
        client_ms=0,
        ray_origin=(float(p0[0]), float(p0[1]), 1.32),
        ray_dir=(0.0, 0.0, -1.0),
        cam_forward=(0.0, 0.0, -1.0),
        depth_offset=0.0,
        buttons=BTN_ACT,
        modifiers=0,
        tool=0,
        view_frame=0,
        pick_vertex=v_idx,
        pick_epoch=1,
    )
    tb.apply_input(
        inp,
        ButtonEdges(act_pressed=True, act_held=True, act_released=False, cancel_pressed=False),
        _make_pick_frame(tb, 0),
        allowed_tool=True,
    )
    sim_t += dt_tick
    tb.step(sub, dt, 1, sim_t, busy_cb=lambda _d, _m: None)

    max_com_speed = 0.0
    max_deform_pct = 0.0
    max_limb_m = 0.0
    drag_ticks = 6
    x_pos = float(p0[0])
    y_pos = float(p0[1])
    for k in range(1, drag_ticks + 1):
        seq += 1
        sim_t += dt_tick
        dx = cursor_speed * dt_tick * 0.96
        dy = cursor_speed * dt_tick * 0.28
        x_pos = min(1.08, x_pos + dx)
        y_pos = min(1.30, y_pos + dy)
        inp = ValidatedInput(
            seq=seq,
            client_ms=k * 16,
            ray_origin=(x_pos, y_pos, 1.32),
            ray_dir=(0.0, 0.0, -1.0),
            cam_forward=(0.0, 0.0, -1.0),
            depth_offset=0.0,
            buttons=BTN_ACT,
            modifiers=0,
            tool=0,
            view_frame=k,
            pick_vertex=0xFFFFFFFF,
            pick_epoch=1,
        )
        tb.apply_input(
            inp,
            ButtonEdges(act_pressed=False, act_held=True, act_released=False, cancel_pressed=False),
            _make_pick_frame(tb, k),
            allowed_tool=True,
        )
        tb.step(sub, dt, k + 1, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        max_com_speed = max(max_com_speed, float(np.linalg.norm(b.vel.mean(axis=0))))
        ext, _ = _local_extents(b.pos, rm)
        deform = max(
            abs(float(ext[0]) - rest_w) / rest_w,
            abs(float(ext[1]) - rest_h) / rest_h,
            abs(float(ext[2]) - rest_d) / rest_d,
        ) * 100.0
        max_deform_pct = max(max_deform_pct, deform)
        max_limb_m = max(max_limb_m, _limb_swing_m(b.pos, b.core_rot, rm))

    seq += 1
    sim_t += dt_tick
    x_pos = min(1.12, x_pos + cursor_speed * dt_tick * 0.96)
    y_pos = min(1.32, y_pos + cursor_speed * dt_tick * 0.28)
    inp = ValidatedInput(
        seq=seq,
        client_ms=(drag_ticks + 1) * 16,
        ray_origin=(x_pos, y_pos, 1.32),
        ray_dir=(0.0, 0.0, -1.0),
        cam_forward=(0.0, 0.0, -1.0),
        depth_offset=0.0,
        buttons=0,
        modifiers=0,
        tool=0,
        view_frame=drag_ticks + 1,
        pick_vertex=0xFFFFFFFF,
        pick_epoch=1,
    )
    tb.apply_input(
        inp,
        ButtonEdges(act_pressed=False, act_held=False, act_released=True, cancel_pressed=False),
        _make_pick_frame(tb, drag_ticks + 1),
        allowed_tool=True,
    )
    release_com_speed = float(np.linalg.norm(tb._bodies[0].vel.mean(axis=0)))
    tb.step(sub, dt, drag_ticks + 2, sim_t, busy_cb=lambda _d, _m: None)
    for f in range(drag_ticks + 3, drag_ticks + 35):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        max_com_speed = max(max_com_speed, float(np.linalg.norm(b.vel.mean(axis=0))))
        ext, _ = _local_extents(b.pos, rm)
        deform = max(
            abs(float(ext[0]) - rest_w) / rest_w,
            abs(float(ext[1]) - rest_h) / rest_h,
            abs(float(ext[2]) - rest_d) / rest_d,
        ) * 100.0
        max_deform_pct = max(max_deform_pct, deform)
        max_limb_m = max(max_limb_m, _limb_swing_m(b.pos, b.core_rot, rm))

    return {
        "release_com_speed": round(float(release_com_speed), 2),
        "max_speed": round(float(max_com_speed), 2),
        "deform_pct": round(float(max_deform_pct), 1),
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
    }


def _measure_fast_shake(preset: int, rm: dict[str, Any]) -> dict[str, float]:
    """Grab torso, shake left-right at 4.5 Hz amplitude 0.26 m (~7.4 m/s peak) for 1 s."""
    tb = _make_backend(preset)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rest_w, rest_h, rest_d = [float(x) for x in rm["span"]]

    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    v_idx = int(np.argmin(np.sum((spos - np.array([0.0, 0.25, 0.06])) ** 2, axis=1)))
    p0 = spos[v_idx].copy()

    sim_t = 0.0
    tb.apply_input(
        ValidatedInput(1, 0, (float(p0[0]), float(p0[1]), 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 0, 0, v_idx, 1),
        ButtonEdges(True, True, False, False),
        _make_pick_frame(tb, 0),
        allowed_tool=True,
    )
    max_limb_m = 0.0
    max_speed = 0.0
    max_deform_pct = 0.0
    for f in range(1, 65):
        sim_t += dt_tick
        x_t = 0.26 * math.sin(2.0 * math.pi * 4.5 * sim_t)
        y_t = 0.55 + 0.08 * math.cos(2.0 * math.pi * 4.5 * sim_t)
        tb.apply_input(
            ValidatedInput(f + 1, f * 16, (x_t, y_t, 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 0, f, 0xFFFFFFFF, 1),
            ButtonEdges(False, True, False, False),
            _make_pick_frame(tb, f),
            allowed_tool=True,
        )
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        b = tb._bodies[0]
        max_limb_m = max(max_limb_m, _limb_swing_m(b.pos, b.core_rot, rm))
        max_speed = max(max_speed, float(np.linalg.norm(b.vel, axis=1).max()))
        ext, _ = _local_extents(b.pos, rm)
        max_deform_pct = max(
            max_deform_pct,
            abs(float(ext[0]) - rest_w) / rest_w * 100.0,
            abs(float(ext[1]) - rest_h) / rest_h * 100.0,
            abs(float(ext[2]) - rest_d) / rest_d * 100.0,
        )

    return {
        "limb_mm": round(float(max_limb_m * 1000.0), 1),
        "deform_pct": round(float(max_deform_pct), 1),
        "max_speed": round(float(max_speed), 2),
    }


def _measure_tick_cost(n_ticks: int = 240) -> dict[str, float]:
    tb = _make_backend(1)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.35, 0.35, 0.0], "vel": [7.5, 1.2, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    tb.apply_command(
        "test_spawn",
        {"kind": 2, "pos": [-0.35, 0.30, 0.0], "vel": [5.0, 0.5, 0.0]},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    sim_t = 0.0
    for f in range(1, 21):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)

    times_ms: list[float] = []
    for f in range(21, 21 + n_ticks):
        sim_t += dt_tick
        t0 = time.perf_counter()
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _d, _m: None)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    arr = np.asarray(times_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(arr.mean()), 3),
        "p50_ms": round(float(np.percentile(arr, 50)), 3),
        "p95_ms": round(float(np.percentile(arr, 95)), 3),
    }


def _measure_pure_ring(preset: int, rm: dict[str, Any]) -> dict[str, float]:
    """Zero-g symmetric axial squash impulse -> pure material ring time & fundamental frequency."""
    tb = _make_backend(preset)
    tb.apply_command("set_sandbox", {"on": True}, frame=0, busy_cb=lambda _d, _m: None)
    tb.apply_command("set_gravity", {"mode": "zero"}, frame=0, busy_cb=lambda _d, _m: None)
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 0.72, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _d, _m: None,
    )
    asset = tb._require_asset()
    com_y = float(asset.Wm_norm_T[-1] @ tb._bodies[0].pos[:, 1])
    tb._bodies[0].vel[:, 1] = -(tb._bodies[0].pos[:, 1] - com_y) * 24.0
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    hs: list[float] = []
    ws: list[float] = []
    rmss: list[float] = []
    for f in range(1, 200):
        tb.step(sub, dt, f, f * dt_tick, busy_cb=lambda _d, _m: None)
        ext, rms = _local_extents(tb._bodies[0].pos, rm)
        hs.append(float(ext[1]))
        ws.append(float(ext[0]))
        rmss.append(rms)
    hs_a = np.asarray(hs, dtype=np.float64)
    ws_a = np.asarray(ws, dtype=np.float64)
    rmss_a = np.asarray(rmss, dtype=np.float64)
    pk = float(rmss_a.max())
    pki = int(np.argmax(rmss_a))
    above = np.nonzero(rmss_a[pki:] >= 0.10 * pk)[0]
    ring_s = float(above[-1] * dt_tick) if len(above) > 0 else 0.0
    sig = hs_a[pki:] - float(rm["span"][1])
    if len(sig) >= 12:
        spec = np.abs(np.fft.rfft(sig * np.hanning(len(sig)), n=1024))
        freqs = np.fft.rfftfreq(1024, d=dt_tick)
        band = (freqs >= 1.5) & (freqs <= 20.0)
        dom_hz = float(freqs[band][int(np.argmax(spec[band]))]) if np.any(band) else 0.0
    else:
        dom_hz = 0.0
    comp_pct = max(0.0, (float(rm["span"][1]) - float(hs_a.min())) / float(rm["span"][1]) * 100.0)
    bulge_pct = max(0.0, (float(ws_a.max()) - float(rm["span"][0])) / float(rm["span"][0]) * 100.0)
    return {
        "comp_pct": round(float(comp_pct), 1),
        "bulge_pct": round(float(bulge_pct), 1),
        "ring_s": round(float(ring_s), 2),
        "freq_hz": round(float(dom_hz), 2),
    }


def run_all() -> dict[str, Any]:
    rm = _rest_metrics()
    report: dict[str, Any] = {
        "presets": {},
        "hand_power": {"grab_yank": {}, "poke": {}},
        "tick_cost": _measure_tick_cost(),
    }
    for pid, pname in PRESET_NAMES.items():
        report["presets"][pname] = {
            "pure_ring": _measure_pure_ring(pid, rm),
            "wall_6": _measure_wall_hit(pid, 6.0, rm),
            "wall_10": _measure_wall_hit(pid, 10.0, rm),
            "drop_1_2": _measure_drop(pid, rm),
            "bowling_8": _measure_bowling_hit(pid, rm),
            "hard_poke": _measure_poke(pid, 6.0, rm),
            "fast_shake": _measure_fast_shake(pid, rm),
        }
    for spd in (0.5, 2.0, 5.0, 10.0):
        report["hand_power"]["grab_yank"][str(spd)] = _measure_grab_yank(1, spd, rm)
        report["hand_power"]["poke"][str(spd)] = _measure_poke(1, spd, rm)
    return report


def _print_summary(rep: dict[str, Any]) -> None:
    tc = rep["tick_cost"]
    print(f"Tick cost (CPython, 5 substeps): mean={tc['mean_ms']} ms, p50={tc['p50_ms']} ms, p95={tc['p95_ms']} ms")
    print("\n--- Pure Material Ring (zero-g axial squash impulse) ---")
    print(f"{'Preset':<8} {'Comp%':>6} {'Bulge%':>7} {'Ring(s)':>8} {'Freq(Hz)':>9}")
    for pname, d in rep["presets"].items():
        pr = d["pure_ring"]
        print(f"{pname:<8} {pr['comp_pct']:>6.1f} {pr['bulge_pct']:>7.1f} {pr['ring_s']:>8.2f} {pr['freq_hz']:>9.2f}")
    print("\n--- Wall Hit 10 m/s (body-local frame) ---")
    print(f"{'Preset':<8} {'Comp%':>6} {'Bulge%':>7} {'Ring(s)':>8} {'Freq(Hz)':>9} {'Limb(mm)':>9} {'Reb':>5} {'MaxV':>6} {'WaveLag':>8}")
    for pname, d in rep["presets"].items():
        w = d["wall_10"]
        print(f"{pname:<8} {w['comp_pct']:>6.1f} {w['bulge_pct']:>7.1f} {w['ring_s']:>8.2f} {w['freq_hz']:>9.2f} {w['limb_mm']:>9.1f} {w['rebound_ratio']:>5.2f} {w['max_speed']:>6.2f} {w['wave_lag_ms']:>7.1f}ms")
    print("\n--- Wall Hit 6 m/s (body-local frame) ---")
    print(f"{'Preset':<8} {'Comp%':>6} {'Bulge%':>7} {'Ring(s)':>8} {'Freq(Hz)':>9} {'Limb(mm)':>9} {'Reb':>5} {'MaxV':>6}")
    for pname, d in rep["presets"].items():
        w = d["wall_6"]
        print(f"{pname:<8} {w['comp_pct']:>6.1f} {w['bulge_pct']:>7.1f} {w['ring_s']:>8.2f} {w['freq_hz']:>9.2f} {w['limb_mm']:>9.1f} {w['rebound_ratio']:>5.2f} {w['max_speed']:>6.2f}")
    print("\n--- Drop 1.2 m (body-local frame) ---")
    print(f"{'Preset':<8} {'Comp%':>6} {'Bulge%':>7} {'Ring(s)':>8} {'Freq(Hz)':>9} {'Limb(mm)':>9} {'Reb':>5} {'MaxV':>6}")
    for pname, d in rep["presets"].items():
        w = d["drop_1_2"]
        print(f"{pname:<8} {w['comp_pct']:>6.1f} {w['bulge_pct']:>7.1f} {w['ring_s']:>8.2f} {w['freq_hz']:>9.2f} {w['limb_mm']:>9.1f} {w['rebound_ratio']:>5.2f} {w['max_speed']:>6.2f}")
    print("\n--- Bowling Ball 8 m/s + Hard Poke + Fast Shake ---")
    print(f"{'Preset':<8} {'BowlDisp':>8} {'BowlFold':>9} {'BowlMaxV':>9} {'PokeV':>7} {'ShakeLimb':>10}")
    for pname, d in rep["presets"].items():
        bw = d["bowling_8"]
        pk = d["hard_poke"]
        sk = d["fast_shake"]
        print(f"{pname:<8} {bw['disp_m']:>7.3f}m {bw['fold_mm']:>7.1f}mm {bw['max_speed']:>9.2f} {pk['max_speed']:>7.2f} {sk['limb_mm']:>8.1f}mm")
    print("\n--- Hand Power (Gummy) ---")
    print(f"{'CursorV':<8} {'GrabRelV':>9} {'GrabMaxV':>9} {'GrabDef%':>9} {'PokeMaxV':>9} {'PokeDef%':>9}")
    for spd in ("0.5", "2.0", "5.0", "10.0"):
        g = rep["hand_power"]["grab_yank"][spd]
        p = rep["hand_power"]["poke"][spd]
        print(f"{spd:<8} {g['release_com_speed']:>9.2f} {g['max_speed']:>9.2f} {g['deform_pct']:>9.1f} {p['max_speed']:>9.2f} {p['deform_pct']:>9.1f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()
    rep = run_all()
    _print_summary(rep)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
