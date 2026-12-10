"""Tests for visceral soft-body physics (Goal 1), physical Nail pin with rip-out (Goal 2),
velocity-scaled hand power (Goal 3), and 60-second random violent play stability."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.protocol import BTN_ACT, EV_IMPACT, EV_TOOL, MARKER_PIN  # noqa: E402
from server.toy_backend import ToyBackend  # noqa: E402
from tests.server.measure_visceral import (  # noqa: E402
    _local_extents,
    _make_backend,
    _make_pick_frame,
    _measure_bowling_hit,
    _measure_drop,
    _measure_fast_shake,
    _measure_grab_yank,
    _measure_poke,
    _measure_wall_hit,
    _rest_metrics,
)


def _measure_pure_ring(preset: int, rm: dict) -> tuple[float, float, float]:
    """Zero-g symmetric axial squash impulse -> exact material ring time (10% envelope), comp%, bulge%."""
    tb = _make_backend(preset)
    tb.apply_command("set_sandbox", {"on": True}, frame=0, busy_cb=lambda _a, _b: None)
    tb.apply_command("set_gravity", {"mode": "zero"}, frame=0, busy_cb=lambda _a, _b: None)
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 0.72, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _a, _b: None,
    )
    asset = tb._require_asset()
    com_y = float(asset.Wm_norm_T[-1] @ tb._bodies[0].pos[:, 1])
    tb._bodies[0].vel[:, 1] = -(tb._bodies[0].pos[:, 1] - com_y) * 24.0
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    hs = []
    ws = []
    rmss = []
    for f in range(1, 200):
        tb.step(sub, dt, f, f / 60.0, busy_cb=lambda _a, _b: None)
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
    ring_s = float(above[-1] / 60.0) if len(above) > 0 else 0.0
    comp_pct = float((0.40 - hs_a.min()) / 0.40 * 100.0)
    bulge_pct = float((ws_a.max() - float(rm["span"][0])) / float(rm["span"][0]) * 100.0)
    return ring_s, comp_pct, bulge_pct


def test_goal1_visceral_wall_drop_bowling_and_distinct_material_ring_times() -> None:
    rm = _rest_metrics()

    # 10 m/s wall hit: Jelly & Gummy compress >= 35% with clear sideways bulge and ragdoll limb whip
    w_jelly = _measure_wall_hit(0, 10.0, rm)
    w_gummy = _measure_wall_hit(1, 10.0, rm)
    w_rubber = _measure_wall_hit(2, 10.0, rm)
    w_dough = _measure_wall_hit(3, 10.0, rm)

    assert w_jelly["comp_pct"] >= 35.0, w_jelly
    assert w_gummy["comp_pct"] >= 35.0, w_gummy
    assert w_jelly["bulge_pct"] >= 25.0, w_jelly
    assert w_gummy["bulge_pct"] >= 25.0, w_gummy
    assert w_jelly["limb_mm"] >= 100.0, w_jelly
    assert w_rubber["rebound_ratio"] > w_dough["rebound_ratio"] * 1.8, (w_rubber, w_dough)
    assert w_jelly["wave_lag_ms"] >= 10.0, w_jelly

    # 1.2 m drop: juicy splat compression + sideways bulge
    d_jelly = _measure_drop(0, rm)
    d_gummy = _measure_drop(1, rm)
    assert d_jelly["comp_pct"] >= 35.0 and d_jelly["bulge_pct"] >= 20.0, d_jelly
    assert d_gummy["comp_pct"] >= 30.0 and d_gummy["bulge_pct"] >= 15.0, d_gummy

    # Bowling ball 8 m/s: folds Boop around the ball and sends it flying (vs ~8 mm before)
    bw = _measure_bowling_hit(1, rm)
    assert bw["fold_mm"] >= 40.0, bw
    assert bw["disp_m"] >= 0.80, bw

    # Fast shake: limbs whip wildly like a ragdoll (vs ~3.6 mm before)
    sk = _measure_fast_shake(0, rm)
    assert sk["limb_mm"] >= 120.0, sk

    # Distinct material ring times near 2.0 / 1.0 / 0.6 / 0.2 s
    r_jelly, _, _ = _measure_pure_ring(0, rm)
    r_gummy, _, _ = _measure_pure_ring(1, rm)
    r_rubber, _, _ = _measure_pure_ring(2, rm)
    r_dough, _, _ = _measure_pure_ring(3, rm)
    assert r_jelly > r_gummy > r_rubber > r_dough, (r_jelly, r_gummy, r_rubber, r_dough)
    assert 1.4 <= r_jelly <= 2.8, r_jelly
    assert 0.70 <= r_gummy <= 1.45, r_gummy
    assert 0.40 <= r_rubber <= 0.90, r_rubber
    assert 0.08 <= r_dough <= 0.35, r_dough


def test_goal2_nail_holds_under_gravity_stretches_and_rips_out_with_pop() -> None:
    tb = _make_backend(1)  # Gummy
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    asset = tb._require_asset()

    # Lift Boop to mid-air so we can nail a hand and let Boop hang!
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 0.55, 0.0], "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _a, _b: None,
    )
    spos = tb._bodies[0].pos[asset.surf_vert_ids]
    hand_v = int(np.argmax(spos[:, 0]))  # left hand tip (+X)
    hand_pt = spos[hand_v].copy()

    # Drive a Nail (tool 2) into Boop's left hand
    tb.apply_input(
        ValidatedInput(
            1, 0, (float(hand_pt[0]), float(hand_pt[1]), 1.32), (0, 0, -1), (0, 0, -1),
            0.0, BTN_ACT, 0, 2, 0, hand_v, 1,
        ),
        ButtonEdges(True, True, False, False),
        _make_pick_frame(tb, 0),
        allowed_tool=True,
    )
    out0 = tb.step(sub, dt, 1, dt_tick, busy_cb=lambda _a, _b: None)
    assert any(m.kind == MARKER_PIN for m in out0.markers)
    assert any(e.type == EV_TOOL and e.a == 2 and e.b == 0 for e in out0.events)

    # Let Boop hang from the nail for 0.5 s under gravity: nail MUST hold without ripping out!
    sim_t = dt_tick
    for f in range(2, 32):
        sim_t += dt_tick
        out = tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b: None)
        assert any(m.kind == MARKER_PIN for m in out.markers), f"Nail dropped prematurely at frame {f}"

    # Now grab Boop's opposite foot and YANK hard to the left (-X) and down (-Y) until the nail rips out!
    # A firm mouse yank: 6 m/s. The nail's hold grows with the room width (server/limits.py):
    # in the 2.4 m room a slow pull stretches Boop to the wall and holds; a yank rips.
    spos2 = tb._bodies[0].pos[asset.surf_vert_ids]
    foot_v = int(np.argmin(spos2[:, 1]))
    foot_pt = spos2[foot_v].copy()
    seq = 10
    tb.apply_input(
        ValidatedInput(
            seq, 500, (float(foot_pt[0]), float(foot_pt[1]), 1.32), (0, 0, -1), (0, 0, -1),
            0.0, BTN_ACT, 0, 0, 32, foot_v, 1,
        ),
        ButtonEdges(True, True, False, False),
        _make_pick_frame(tb, 32),
        allowed_tool=True,
    )
    ripped_tool_ev = False
    ripped_impact_ev = False
    max_load_seen = 0.0
    for k in range(1, 55):
        seq += 1
        sim_t += dt_tick
        tx = max(-1.12, float(foot_pt[0]) - 0.10 * k)
        ty = max(0.06, float(foot_pt[1]) - 0.025 * k)
        tb.apply_input(
            ValidatedInput(
                seq, 500 + k * 16, (tx, ty, 1.32), (0, 0, -1), (0, 0, -1),
                0.0, BTN_ACT, 0, 0, 32 + k, 0xFFFFFFFF, 1,
            ),
            ButtonEdges(False, True, False, False),
            _make_pick_frame(tb, 32 + k),
            allowed_tool=True,
        )
        out = tb.step(sub, dt, 32 + k, sim_t, busy_cb=lambda _a, _b: None)
        for p in tb._pins.values():
            max_load_seen = max(max_load_seen, p.load)
        if any(e.type == EV_TOOL and e.a == 2 and e.b == 1 for e in out.events):
            ripped_tool_ev = True
        if ripped_tool_ev and any(e.type == EV_IMPACT for e in out.events):
            ripped_impact_ev = True
        if ripped_tool_ev:
            assert not any(m.kind == MARKER_PIN for m in out.markers)
            break

    assert ripped_tool_ev, f"Nail never ripped out under hard yank (max_load={max_load_seen:.2f})"
    assert ripped_impact_ev, "Nail rip-out must emit an impact pop event for sound/wave"


def test_goal3_hand_power_scales_monotonically_with_cursor_speed() -> None:
    rm = _rest_metrics()
    speeds = (0.5, 2.0, 5.0, 10.0)
    grab_res = [_measure_grab_yank(1, s, rm) for s in speeds]
    poke_res = [_measure_poke(1, s, rm) for s in speeds]

    # Release speed keeps growing monotonically and reaches >= 10 m/s on a 10 m/s flick!
    rel_vs = [r["release_com_speed"] for r in grab_res]
    assert rel_vs[0] < rel_vs[1] < rel_vs[2] < rel_vs[3], rel_vs
    assert rel_vs[-1] >= 10.0, rel_vs
    assert grab_res[-1]["deform_pct"] > grab_res[0]["deform_pct"] * 2.0, grab_res

    # Poke peak speed & deformation grow monotonically instead of flattening!
    poke_vs = [r["max_speed"] for r in poke_res]
    poke_defs = [r["deform_pct"] for r in poke_res]
    assert poke_vs[0] < poke_vs[1] < poke_vs[2] < poke_vs[3], poke_vs
    assert poke_vs[-1] >= 6.0, poke_vs
    assert poke_defs[0] < poke_defs[1] < poke_defs[2] < poke_defs[3], poke_defs
    assert poke_defs[-1] >= poke_defs[0] * 2.0, poke_defs


def test_60s_random_violent_play_zero_nan_explosion_or_wall_stick() -> None:
    """60 full simulated seconds (3,600 ticks, 18,000 substeps) of chaotic violent play:
    12-14 m/s throws, 8 m/s bowling balls, rapid mouse shaking while grabbed, fast slaps,
    nailing & ripping out, preset changes, gravity flips, and shockwaves."""
    tb = _make_backend(0, seed=2026)
    tb.apply_command("set_sandbox", {"on": True}, frame=0, busy_cb=lambda _a, _b: None)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    rng = np.random.default_rng(2026)
    asset = tb._require_asset()
    r_min = tb._room_min
    r_max = tb._room_max

    seq = 1
    sim_t = 0.0
    grabbing = False
    grab_end_frame = 0

    for f in range(1, 3601):  # 60.0 simulated seconds
        sim_t += dt_tick
        pf = _make_pick_frame(tb, f)

        if grabbing:
            # Violent 6 Hz 10 m/s mouse shake while holding Boop!
            tx = float(0.45 * math.sin(2.0 * math.pi * 6.0 * sim_t))
            ty = float(0.60 + 0.28 * math.cos(2.0 * math.pi * 5.2 * sim_t))
            seq += 1
            if f >= grab_end_frame:
                grabbing = False
                tb.apply_input(
                    ValidatedInput(seq, f * 16, (tx, ty, 1.32), (0, 0, -1), (0, 0, -1), 0.0, 0, 0, 0, f, 0xFFFFFFFF, 1),
                    ButtonEdges(False, False, True, False),
                    pf,
                    allowed_tool=True,
                )
            else:
                tb.apply_input(
                    ValidatedInput(seq, f * 16, (tx, ty, 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 0, f, 0xFFFFFFFF, 1),
                    ButtonEdges(False, True, False, False),
                    pf,
                    allowed_tool=True,
                )
        else:
            action = f % 90
            if action == 1:
                # Switch preset across all 4 materials
                tb.apply_command("set_preset", {"preset": int(rng.integers(0, 4))}, frame=f, busy_cb=lambda _a, _b: None)
            elif action == 5:
                # 11-14 m/s violent launch in a random direction!
                v_dir = rng.normal(size=3)
                v_dir /= max(1e-6, float(np.linalg.norm(v_dir)))
                vel = (v_dir * float(rng.uniform(10.0, 14.0))).tolist()
                tb.apply_command("test_launch", {"body": 0, "vel": vel}, frame=f, busy_cb=lambda _a, _b: None)
            elif action == 20:
                # Nail a random surface vertex, then immediately start a violent grab-shake!
                v_nail = int(rng.integers(0, len(asset.surf_vert_ids)))
                npt = pf.surf_pos[v_nail]
                seq += 1
                tb.apply_input(
                    ValidatedInput(seq, f * 16, (float(npt[0]), float(npt[1]), 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 2, f, v_nail, 1),
                    ButtonEdges(True, True, False, False),
                    pf,
                    allowed_tool=True,
                )
            elif action == 24:
                v_grab = int(rng.integers(0, len(asset.surf_vert_ids)))
                gpt = pf.surf_pos[v_grab]
                seq += 1
                tb.apply_input(
                    ValidatedInput(seq, f * 16, (float(gpt[0]), float(gpt[1]), 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 0, f, v_grab, 1),
                    ButtonEdges(True, True, False, False),
                    pf,
                    allowed_tool=True,
                )
                grabbing = True
                grab_end_frame = f + 32
            elif action == 65:
                # Spawn a fast 8-12 m/s bowling ball or crate aimed at Boop
                com = tb._bodies[0].pos.mean(axis=0)
                side = -1.0 if (f % 180 < 90) else 1.0
                sp_pos = [float(np.clip(com[0] + side * 0.45, -1.0, 1.0)), float(np.clip(com[1], 0.18, 1.2)), 0.0]
                sp_vel = [-side * float(rng.uniform(7.0, 12.0)), 0.4, 0.0]
                tb.apply_command("test_spawn", {"kind": int(rng.choice([0, 1, 2])), "pos": sp_pos, "vel": sp_vel}, frame=f, busy_cb=lambda _a, _b: None)
                if len(tb._props) > 6:
                    tb.apply_command("clear_props", {}, frame=f, busy_cb=lambda _a, _b: None)
            elif action == 78:
                # Shockwave right next to Boop
                com = tb._bodies[0].pos.mean(axis=0)
                seq += 1
                tb.apply_input(
                    ValidatedInput(seq, f * 16, (float(com[0]), float(com[1]), 1.32), (0, 0, -1), (0, 0, -1), 0.0, BTN_ACT, 0, 16, f, 0, 1),
                    ButtonEdges(True, True, False, False),
                    pf,
                    allowed_tool=True,
                )
            elif action == 85:
                tb.apply_command("clear_pins", {}, frame=f, busy_cb=lambda _a, _b: None)

        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b: None)
        b = tb._bodies[0]
        assert np.isfinite(b.pos).all(), f"NaN/Inf pos at frame {f}"
        assert np.isfinite(b.vel).all(), f"NaN/Inf vel at frame {f}"
        # Strictly inside room bounds (zero stuck-inside-wall)
        d_out = max(
            float(np.maximum(0.0, r_min[None, :] - b.pos).max()),
            float(np.maximum(0.0, b.pos - r_max[None, :]).max()),
        )
        assert d_out < 0.002, f"Vertex penetrated room wall by {d_out*1000:.2f} mm at frame {f}"

    assert tb._rollback_count == 0, f"Unexpected rollbacks during 60s violent play: {tb._rollback_count}"
