"""Gate & ceiling tests for Boop's CPU stand-in body reflexes (Goal 1, Pass 1 & 2) and force_report (Goal 2).

Covers every required gate and second-pass ceiling (both floor and ceiling bounds):
  A (Gate 1): Pointer fear/cower in place (3 m/s): head 15..80 mm within 250 ms on all 4 presets;
              feet (lowest 10% verts) < 20 mm; body centroid < 40 mm; min_y < 10 mm; reflexes off < 2 mm.
  B: Aim not harder with reflexes ON: tap-to-throw (ball & crate across 4 speeds) hits 20/20;
     fast grab (3 m/s ending on torso) grabs 20/20.
  C (Gate 3): Floor scramble from lying flat reaches 60% standing height in [0.8 s, 3.0 s] (Gummy & Rubber);
              peak upward COM speed < 1.0 m/s; lowest vertex <= 10 mm from floor (no hop).
              Floor curl shrinks bounding size >= 15% with pointer within 0.3 m.
  D: Smooth stun duration curve (~0.4 s at 2.5 N*s, ~1.2 s at 8 N*s, 2.5 s at >=15 N*s),
     active work == 0.0 J while stunned, deterministic seeded post-stun wait in [0.3, 0.8] s.
  E (Gate 2): Pre-impact brace raises peak contact force by +15% to +60% vs no brace.
  F: High fear (>0.7) curls instead of scrambling even with pointer far until calm decays fear;
     high trust weakens cower down to ~30% while gentle-touch lean stays.
  Gate 4: 60 s stability with reflexes on and no input (0 NaN, < 25 mm drift, bounded KE, rest <= 5 s).
  Gate 5: Command-log replay twice produces bit-equal snapshots.
  Goal 2: force_report(out, events), fan/vortex/shockwave non-contact impulses, true prop/body impulse
          & closing speed, core_vel & mass, peak contact force, and zero idle/reflex money.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(REPO_ROOT / "tests" / "server"), str(REPO_ROOT / "tests" / "e2e")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from economy_sim import Player, make_core  # noqa: E402
import protocol_ref as ref  # noqa: E402

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.core import ServerConfig, ServerCore, replay_cmdlog  # noqa: E402
from server.economy import Economy, ForceReport  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    EV_IMPACT,
    MSG_SNAPSHOT,
    CommandMsg,
    InputMsg,
    pack_command,
    pack_input,
    pack_snapshot,
    unpack_header,
)
from server.toy_backend import ToyBackend, _compute_stun_duration  # noqa: E402
from server.web_entry import WebSession  # noqa: E402

PRESETS = (0, 1, 2, 3)  # Jelly, Gummy, Rubber, Dough
STANDING_H0 = 0.400


def _make_backend(preset: int = 1, *, reflexes: bool = True, seed: int = 1) -> ToyBackend:
    tb = ToyBackend(repo_root=REPO_ROOT, seed=seed, reflexes=reflexes)
    tb.initialize(lambda _p, _m: None)
    tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=lambda _a, _b, _c: None)
    return tb


def _pick_frame(tb: ToyBackend, frame: int) -> PickFrame:
    asset = tb._require_asset()
    spos = tb._bodies[0].pos[asset.surf_vert_ids].copy()
    return PickFrame(frame=frame, topo_epoch=tb._topo_epoch, surf_pos=spos, props=())


def _head_pos(tb: ToyBackend) -> np.ndarray:
    asset = tb._require_asset()
    b = tb._bodies[0]
    return np.sum(b.pos[asset.anchor_tet_verts[0]] * asset.anchor_bary[0][:, None], axis=0).astype(np.float64)


def _body_ke(tb: ToyBackend) -> float:
    asset = tb._require_asset()
    b = tb._bodies[0]
    return float(0.5 * np.sum(asset.vert_mass * np.sum(b.vel * b.vel, axis=1)))


def _run_cower_trial(
    preset: int, reflexes: bool, *, initial_trust: float | None = None
) -> dict[str, float]:
    """Move a hover pointer toward Boop's head at 3.0 m/s from +X for 250 ms; return displacement metrics (mm)."""
    tb = _make_backend(preset, reflexes=reflexes)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub

    # Settle calmly for 0.5 s
    sim_t = 0.0
    for f in range(1, 31):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)

    b = tb._bodies[0]
    if initial_trust is not None:
        b.mood.trust = float(initial_trust)
    head0 = _head_pos(tb)
    com0 = b.pos.mean(axis=0).copy()
    low10_idx = np.argsort(b.pos[:, 1])[: max(1, int(len(b.pos) * 0.10))]
    feet0 = b.pos[low10_idx].mean(axis=0).copy()

    # Lunge hover pointer (buttons=0) from x=+0.82 toward head at 3.0 m/s over 15 frames (250 ms)
    max_away_mm = 0.0
    max_feet_mm = 0.0
    max_com_mm = 0.0
    max_ymin_mm = 0.0
    seq = 1
    for k in range(15):
        px = 0.82 - 3.0 * (k * dt_tick)
        py = float(head0[1])
        # Ray from camera (px, py, 1.32) along (0, 0, -1) hits interaction plane at (px, py, 0)
        tb.apply_input(
            ValidatedInput(
                seq, k * 16, (px, py, 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
                0.0, 0, 0, 0, 30 + k, 0xFFFFFFFF, 1,
            ),
            ButtonEdges(False, False, False, False),
            _pick_frame(tb, 30 + k),
            allowed_tool=True,
        )
        seq += 1
        sim_t += dt_tick
        tb.step(sub, dt, 31 + k, sim_t, busy_cb=lambda _a, _b, _c: None)
        head_now = _head_pos(tb)
        # Away from +X pointer is -X direction
        away_mm = float((head0[0] - head_now[0]) * 1000.0)
        feet_mm = float(np.linalg.norm(b.pos[low10_idx].mean(axis=0) - feet0) * 1000.0)
        com_mm = float(np.linalg.norm(b.pos.mean(axis=0) - com0) * 1000.0)
        ymin_mm = float(b.pos[:, 1].min() * 1000.0)
        max_away_mm = max(max_away_mm, away_mm)
        max_feet_mm = max(max_feet_mm, feet_mm)
        max_com_mm = max(max_com_mm, com_mm)
        max_ymin_mm = max(max_ymin_mm, ymin_mm)
    return {
        "head_mm": max_away_mm,
        "feet_mm": max_feet_mm,
        "com_mm": max_com_mm,
        "max_ymin_mm": max_ymin_mm,
    }


def test_gate1_cower_all_presets_and_reflexes_off() -> None:
    """Ceiling A: Cower in place (15..80 mm head, <20 mm feet, <40 mm COM, grounded; off <2 mm)."""
    for preset in PRESETS:
        on = _run_cower_trial(preset, reflexes=True)
        off = _run_cower_trial(preset, reflexes=False)
        assert 15.0 <= on["head_mm"] <= 80.0, (
            f"Preset {preset}: cower head shift {on['head_mm']:.2f} mm outside [15, 80] mm"
        )
        assert on["feet_mm"] < 20.0, (
            f"Preset {preset}: cower feet shift {on['feet_mm']:.2f} mm >= 20 mm"
        )
        assert on["com_mm"] < 40.0, (
            f"Preset {preset}: cower body COM shift {on['com_mm']:.2f} mm >= 40 mm"
        )
        assert on["max_ymin_mm"] < 10.0, (
            f"Preset {preset}: Boop left floor during cower (min_y={on['max_ymin_mm']:.2f} mm)"
        )
        assert off["head_mm"] < 2.0, (
            f"Preset {preset}: reflexes-off head shift {off['head_mm']:.2f} mm >= 2 mm"
        )


def _web_snapshots(frames: list[bytes]) -> list[object]:
    return [ref.unpack_snapshot(f) for f in frames if unpack_header(f)[1] == MSG_SNAPSHOT]


def _web_inp(
    seq: int,
    *,
    buttons: int = 0,
    tool: int = 0,
    ray_origin: tuple[float, float, float] = (0.0, 0.42, 1.32),
    ray_dir: tuple[float, float, float] = (0.0, -0.142, -0.99),
    cam_forward: tuple[float, float, float] = (0.0, -0.142, -0.99),
) -> bytes:
    return pack_input(
        InputMsg(
            seq=seq,
            client_ms=seq * 16,
            ray_origin=ray_origin,
            ray_dir=ray_dir,
            cam_forward=cam_forward,
            depth_offset=0.0,
            buttons=buttons,
            modifiers=0,
            tool=tool,
            view_frame=seq,
            pick_vertex=0xFFFFFFFF,
            pick_epoch=1,
        )
    )


def test_ceiling_b_tap_throw_hits_20_of_20() -> None:
    """Ceiling B: With reflexes ON, tap-to-throw (ball & crate) hits Boop 20/20 across 4 pointer speeds."""
    cam_pos = np.array([0.0, 0.42, 1.32], dtype=np.float64)
    cam_fwd = (0.0, -0.142, -0.99)
    hits = 0
    total = 0
    for speed in (0.5, 1.5, 3.0, 5.0):
        for trial_idx in range(5):
            tool_id = 3 if (trial_idx % 2 == 0) else 4  # Ball (3) and Crate (4)
            sess = WebSession(REPO_ROOT, seed=10 + total, test_commands=True)
            sess.connect()
            sess.initialize()
            sess.receive(pack_command(CommandMsg(seq=1, payload={"cmd": "set_sandbox", "on": True})))
            for _ in range(12):
                sess.tick()
            snap0 = _web_snapshots(sess.tick())[-1]
            com0 = snap0.pos.reshape(-1, 3).mean(axis=0)  # type: ignore[attr-defined]
            seq = 2
            side = 1.0 if (trial_idx % 2 == 0) else -1.0
            # Sweep hover pointer at `speed` m/s across Boop before tapping to throw
            for k in range(10):
                rem = (9 - k) / 60.0
                aim_pt = com0 + np.array([side * speed * rem, 0.0, 0.0])
                rv = aim_pt - cam_pos
                rd = tuple((rv / np.linalg.norm(rv)).tolist())
                sess.receive(_web_inp(seq, buttons=0, tool=tool_id, ray_origin=tuple(cam_pos.tolist()), ray_dir=rd, cam_forward=cam_fwd))
                seq += 1
                sess.tick()
            rv = com0 - cam_pos
            rd = tuple((rv / np.linalg.norm(rv)).tolist())
            sess.receive(_web_inp(seq, buttons=BTN_ACT, tool=tool_id, ray_origin=tuple(cam_pos.tolist()), ray_dir=rd, cam_forward=cam_fwd))
            seq += 1
            sess.tick()
            sess.receive(_web_inp(seq, buttons=0, tool=tool_id, ray_origin=tuple(cam_pos.tolist()), ray_dir=rd, cam_forward=cam_fwd))
            seq += 1
            hit = False
            for _ in range(30):
                sn = _web_snapshots(sess.tick())[-1]
                for ev in sn.events:  # type: ignore[attr-defined]
                    if ev.type == EV_IMPACT and ((ev.b >> 28) & 0xF) == 2:
                        hit = True
            total += 1
            if hit:
                hits += 1
    assert hits == 20 and total == 20, f"Tap-to-throw hit {hits}/{total} (expected 20/20)"


def test_ceiling_b_fast_grab_hits_20_of_20() -> None:
    """Ceiling B: With reflexes ON, fast 3 m/s pointer ending on Boop's torso grabs 20/20."""
    cam_pos = np.array([0.0, 0.42, 1.32], dtype=np.float64)
    cam_fwd = (0.0, -0.142, -0.99)
    grabs = 0
    for trial_idx in range(20):
        sess = WebSession(REPO_ROOT, seed=100 + trial_idx, test_commands=True)
        sess.connect()
        sess.initialize()
        for _ in range(12):
            sess.tick()
        torso0 = sess.core.backend._bodies[0].cluster_centers[1].astype(np.float64).copy()
        seq = 1
        angle = (trial_idx / 20.0) * 2.0 * math.pi
        dir_v = np.array([math.cos(angle), 0.35 * math.sin(angle), 0.0])
        dir_v = dir_v / np.linalg.norm(dir_v)
        for k in range(12):
            rem = (11 - k) / 60.0
            pt = torso0 + dir_v * (3.0 * rem)
            rv = pt - cam_pos
            rd = tuple((rv / np.linalg.norm(rv)).tolist())
            btn = BTN_ACT if k == 11 else 0
            sess.receive(_web_inp(seq, buttons=btn, tool=0, ray_origin=tuple(cam_pos.tolist()), ray_dir=rd, cam_forward=cam_fwd))
            seq += 1
            sess.tick()
        if sess.core.backend._grab is not None:
            grabs += 1
    assert grabs == 20, f"Fast 3 m/s grab succeeded {grabs}/20 (expected 20/20)"


def _run_brace_trial(reflexes: bool, preset: int = 1) -> tuple[float, float, int]:
    """Launch a crate at Boop from 0.85 m away at 5.0 m/s; return (peak_force_N, max_stun_work_J, stun_ticks)."""
    tb = _make_backend(preset, reflexes=reflexes)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub

    sim_t = 0.0
    for f in range(1, 21):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)

    tb.apply_command(
        "test_spawn",
        {"kind": 1, "pos": [-0.85, 0.24, 0.0], "vel": [5.0, 0.35, 0.0]},
        frame=20,
        busy_cb=lambda _a, _b, _c: None,
    )

    peak_prop_force = 0.0
    max_stun_work = 0.0
    stun_ticks = 0
    for f in range(21, 95):
        was_stunned = tb._bodies[0].mood.stun_timer > 0.0
        sim_t += dt_tick
        out = tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)
        rep = tb.force_report(out, out.events)
        for s in rep.samples:
            if s.other == "crate" and s.force > peak_prop_force:
                peak_prop_force = s.force
        m = tb._bodies[0].mood
        if was_stunned:
            stun_ticks += 1
            if m.active_work_j > max_stun_work:
                max_stun_work = m.active_work_j
    return peak_prop_force, max_stun_work, stun_ticks


def test_gate2_brace_raises_peak_force_and_limp_stun_zero_work() -> None:
    """Ceiling E & Gate 2: Brace raises peak contact force by +15% to +60% vs no brace; stun work == 0.0 J."""
    f_braced, stun_work, stun_ticks = _run_brace_trial(reflexes=True, preset=1)
    f_nobrace, _, _ = _run_brace_trial(reflexes=False, preset=1)

    assert f_nobrace > 100.0, f"Expected real prop impact, got {f_nobrace:.1f} N"
    ratio = f_braced / f_nobrace
    assert 1.15 <= ratio <= 1.60, (
        f"Brace force boost {ratio:.3f}x outside [1.15x, 1.60x] ({f_braced:.1f} N vs {f_nobrace:.1f} N)"
    )
    assert stun_ticks >= 15, f"Expected limp stun window after hard hit, got {stun_ticks} ticks"
    assert stun_work == 0.0, f"Active work while stunned must be exactly 0.0 J, got {stun_work}"


def test_ceiling_d_stun_duration_curve_and_post_stun_wait() -> None:
    """Ceiling D: Stun scales smoothly (~0.4 s @ 2.5 Ns, ~1.2 s @ 8 Ns, 2.5 s @ >=15 Ns), 0 J work, 0.3..0.8 s wait."""
    assert 0.35 <= _compute_stun_duration(2.5) <= 0.45
    assert 1.10 <= _compute_stun_duration(8.0) <= 1.35
    assert _compute_stun_duration(15.0) == pytest.approx(2.50, abs=0.02)
    assert _compute_stun_duration(25.0) == pytest.approx(2.50, abs=0.02)

    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]

    def _measure_hit_and_wait(impulse: float, seed: int) -> tuple[float, float, float]:
        tb = _make_backend(1, reflexes=True, seed=seed)
        dt = tb.capabilities().dt
        sub = tb.capabilities().substeps_per_frame
        dt_tick = dt * sub
        tb.apply_command(
            "test_place",
            {"body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
            frame=0,
            busy_cb=lambda _a, _b, _c: None,
        )
        tb._trigger_mood_hit(tb._bodies[0], impulse, 5.0)
        # Keep fear below 0.7 so Boop scrambles right after the post-stun wait
        tb._bodies[0].mood.fear = 0.25
        stun_ticks = 0
        wait_ticks = 0
        stun_work = 0.0
        stun_ended = False
        for f in range(1, 270):
            tb.step(sub, dt, f, f * dt_tick, busy_cb=lambda _a, _b, _c: None)
            m = tb._bodies[0].mood
            if m.reflex_mode == "stunned":
                stun_ticks += 1
                stun_work += m.active_work_j
            elif stun_ticks > 0 and not stun_ended:
                stun_ended = True
                if m.reflex_mode != "scramble":
                    wait_ticks += 1
            elif stun_ended:
                if m.reflex_mode == "scramble":
                    break
                wait_ticks += 1
        return stun_ticks * dt_tick, wait_ticks * dt_tick, stun_work

    s25, w25, wk25 = _measure_hit_and_wait(2.5, seed=7)
    s80, w80, wk80 = _measure_hit_and_wait(8.0, seed=7)
    s15, w15, wk15 = _measure_hit_and_wait(15.0, seed=7)
    s80_repeat, w80_repeat, _ = _measure_hit_and_wait(8.0, seed=7)

    assert 0.35 <= s25 <= 0.50, f"2.5 N*s stun {s25:.3f} s"
    assert 1.10 <= s80 <= 1.38, f"8.0 N*s stun {s80:.3f} s"
    assert 2.40 <= s15 <= 2.65, f"15.0 N*s stun {s15:.3f} s"
    assert wk25 == 0.0 and wk80 == 0.0 and wk15 == 0.0
    assert 0.30 <= w25 <= 0.85 and 0.30 <= w80 <= 0.85 and 0.30 <= w15 <= 0.85
    # Deterministic for identical seed
    assert s80 == pytest.approx(s80_repeat, abs=1e-9)
    assert w80 == pytest.approx(w80_repeat, abs=1e-9)


def test_gate3_floor_scramble_gummy_and_rubber() -> None:
    """Ceiling C: From lying flat, 60% standing height reached in [0.8 s, 3.0 s], vy < 1.0 m/s, min_y <= 10 mm."""
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
    for preset in (1, 2):  # Gummy, Rubber
        tb = _make_backend(preset, reflexes=True)
        dt = tb.capabilities().dt
        sub = tb.capabilities().substeps_per_frame
        dt_tick = dt * sub
        asset = tb._require_asset()

        tb.apply_command(
            "test_place",
            {"body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
            frame=0,
            busy_cb=lambda _a, _b, _c: None,
        )
        b = tb._bodies[0]
        h_start = float(b.pos[:, 1].max() - b.pos[:, 1].min())
        assert h_start < 0.22, f"Start pose not lying flat: h={h_start:.3f} m"

        max_h = 0.0
        t_60pct: float | None = None
        peak_vy = 0.0
        max_ymin_mm = 0.0
        prev_com_y: float | None = None
        sim_t = 0.0
        for f in range(1, 211):  # 3.5 s
            sim_t += dt_tick
            tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)
            ymin = float(b.pos[:, 1].min())
            ymax = float(b.pos[:, 1].max())
            h = ymax - ymin
            if h > max_h:
                max_h = h
            if t_60pct is None and f > 5 and h >= 0.60 * STANDING_H0:
                t_60pct = sim_t
            com_y = float((asset.Wm_norm_T[-1] @ b.pos)[1])
            if prev_com_y is not None and f > 12:
                vy = (com_y - prev_com_y) / dt_tick
                if vy > peak_vy:
                    peak_vy = vy
                if ymin * 1000.0 > max_ymin_mm:
                    max_ymin_mm = ymin * 1000.0
            prev_com_y = com_y

        assert t_60pct is not None, f"Preset {preset}: never reached 60% height (max={max_h:.3f} m)"
        assert 0.80 <= t_60pct <= 3.00, (
            f"Preset {preset}: t_60pct={t_60pct:.3f} s outside [0.80 s, 3.00 s]"
        )
        assert peak_vy < 1.0, f"Preset {preset}: scramble peak upward COM speed {peak_vy:.3f} m/s >= 1.0 m/s"
        assert max_ymin_mm <= 10.0, f"Preset {preset}: scramble hopped off floor (max min_y={max_ymin_mm:.2f} mm)"


def test_gate3_floor_curl_with_close_pointer() -> None:
    """Lying on floor with pointer within 0.3 m: bounding size shrinks >= 15%."""
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]

    def _run_curl(reflexes: bool) -> tuple[float, float]:
        tb = _make_backend(1, reflexes=reflexes)
        dt = tb.capabilities().dt
        sub = tb.capabilities().substeps_per_frame
        dt_tick = dt * sub
        tb.apply_command(
            "test_place",
            {"body": 0, "pos": [0.0, 0.12, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
            frame=0,
            busy_cb=lambda _a, _b, _c: None,
        )
        # Place stationary hover pointer 0.18 m from lying Boop
        tb.apply_input(
            ValidatedInput(
                1, 0, (0.0, 0.24, 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
                0.0, 0, 0, 0, 0, 0xFFFFFFFF, 1,
            ),
            ButtonEdges(False, False, False, False),
            _pick_frame(tb, 0),
            allowed_tool=True,
        )
        sim_t = 0.0
        for f in range(1, 61):  # 1.0 s
            sim_t += dt_tick
            tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)
        pos = tb._bodies[0].pos
        diag = float(np.linalg.norm(pos.max(axis=0) - pos.min(axis=0)))
        com = pos.mean(axis=0)
        rad = float(np.linalg.norm(pos - com[None, :], axis=1).max())
        return diag, rad

    diag_on, rad_on = _run_curl(reflexes=True)
    diag_off, rad_off = _run_curl(reflexes=False)
    shrink_diag_pct = (diag_off - diag_on) / diag_off * 100.0
    shrink_rad_pct = (rad_off - rad_on) / rad_off * 100.0
    assert shrink_diag_pct >= 15.0, f"Curl AABB shrink {shrink_diag_pct:.1f}% < 15% ({diag_on:.3f} vs {diag_off:.3f})"
    assert shrink_rad_pct >= 15.0, f"Curl radius shrink {shrink_rad_pct:.1f}% < 15% ({rad_on:.3f} vs {rad_off:.3f})"


def test_gate4_energy_60s_idle_and_return_to_rest_after_stimulus() -> None:
    """60 s idle with reflexes ON: 0 NaN, 0 drift, bounded KE; returns to rest within 5 s of stimulus."""
    tb = _make_backend(1, reflexes=True)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    com0 = tb._bodies[0].pos.mean(axis=0).copy()

    sim_t = 0.0
    max_ke_idle = 0.0
    for f in range(1, 3601):  # 60.0 s
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)
        b = tb._bodies[0]
        assert np.isfinite(b.pos).all() and np.isfinite(b.vel).all(), f"NaN/Inf at frame {f}"
        ke = _body_ke(tb)
        if f > 30 and ke > max_ke_idle:
            max_ke_idle = ke
    com_end = tb._bodies[0].pos.mean(axis=0)
    drift_mm = float(np.linalg.norm(com_end - com0) * 1000.0)
    assert max_ke_idle < 0.5, f"Unbounded KE during 60 s idle: {max_ke_idle:.4f} J"
    assert drift_mm < 25.0, f"Unexpected COM drift during 60 s idle: {drift_mm:.2f} mm"

    # Now apply a fast pointer lunge stimulus, then stop input and verify return to rest within 5 s
    head0 = _head_pos(tb)
    for k in range(12):
        px = 0.72 - 3.0 * (k * dt_tick)
        tb.apply_input(
            ValidatedInput(
                k + 1, k * 16, (px, float(head0[1]), 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
                0.0, 0, 0, 0, 3600 + k, 0xFFFFFFFF, 1,
            ),
            ButtonEdges(False, False, False, False),
            _pick_frame(tb, 3600 + k),
            allowed_tool=True,
        )
        sim_t += dt_tick
        tb.step(sub, dt, 3601 + k, sim_t, busy_cb=lambda _a, _b, _c: None)

    # Clear pointer away to far corner & step 5.0 s (300 frames) with no further stimulus
    tb.apply_input(
        ValidatedInput(
            100, 9999, (1.15, 1.35, 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
            0.0, 0, 0, 0, 3612, 0xFFFFFFFF, 1,
        ),
        ButtonEdges(False, False, False, False),
        _pick_frame(tb, 3612),
        allowed_tool=True,
    )
    for k in range(300):
        sim_t += dt_tick
        tb.step(sub, dt, 3613 + k, sim_t, busy_cb=lambda _a, _b, _c: None)

    ke_after = _body_ke(tb)
    speed_after = float(tb._bodies[0].core_speed)
    assert ke_after < 0.05, f"Body did not return to rest within 5 s: KE={ke_after:.4f} J"
    assert speed_after < 0.05, f"Body still moving after 5 s: core_speed={speed_after:.4f} m/s"


def test_gate5_determinism_cmdlog_replay_bit_equal(tmp_path: Path) -> None:
    """Recording a session with reflexes active and replaying the command log twice gives bit-equal snapshots."""
    sess_dir = tmp_path / "sessions"
    cfg = ServerConfig(
        pace="step",
        test_commands=True,
        seed=42,
        pid_file=None,
        sessions_dir=sess_dir,
        log_file=None,
    )
    core = ServerCore(ToyBackend(repo_root=REPO_ROOT, seed=42), cfg)
    core.initialize()
    try:
        seq = 1
        # Hover lunge (cower), spawn prop (brace -> hit -> stun), toggle reflexes
        for k in range(10):
            px = 0.70 - 0.05 * k
            core.handle(
                pack_input(
                    InputMsg(
                        seq=seq,
                        client_ms=k * 16,
                        ray_origin=(px, 0.32, 1.32),
                        ray_dir=(0.0, 0.0, -1.0),
                        cam_forward=(0.0, 0.0, -1.0),
                        depth_offset=0.0,
                        buttons=0,
                        modifiers=0,
                        tool=0,
                        view_frame=k,
                        pick_vertex=0xFFFFFFFF,
                        pick_epoch=1,
                    )
                )
            )
            seq += 1
            core.step_tick_bundle()

        core.handle(
            pack_command(
                CommandMsg(
                    seq=seq,
                    payload={"cmd": "test_spawn", "kind": 1, "pos": [-0.75, 0.24, 0.0], "vel": [5.0, 0.3, 0.0]},
                )
            )
        )
        seq += 1
        for _ in range(35):
            core.step_tick_bundle()

        core.handle(pack_command(CommandMsg(seq=seq, payload={"cmd": "set_reflexes", "on": False})))
        seq += 1
        for _ in range(10):
            core.step_tick_bundle()
    finally:
        core.shutdown()

    logs = list(sess_dir.glob("*.cmdlog"))
    assert len(logs) == 1

    rep_a = replay_cmdlog(logs[0], lambda s: ToyBackend(repo_root=REPO_ROOT, seed=s))
    rep_b = replay_cmdlog(logs[0], lambda s: ToyBackend(repo_root=REPO_ROOT, seed=s))
    assert len(rep_a) == len(rep_b) and len(rep_a) >= 40

    for idx, (sa, sb) in enumerate(zip(rep_a, rep_b)):
        # Normalize only wall-clock telemetry fields; every physics/protocol byte must be bit-equal
        sa.server_time = 0.0
        sa.frame_ms = 0.0
        sb.server_time = 0.0
        sb.frame_ms = 0.0
        # The slow-tick flag (bit 1) comes from the wall clock, like the two times above: a busy host sets it.
        sa.flags = int(sa.flags) & ~0x02
        sb.flags = int(sb.flags) & ~0x02
        assert pack_snapshot(sa) == pack_snapshot(sb), f"Bit mismatch in snapshot bytes at tick {idx + 1}"


def test_gentle_touch_builds_trust_and_leans_toward_pointer() -> None:
    """Slow gentle touch builds trust and leans head gently toward the pointer; SCENE.mood exposes fear & trust."""
    tb = _make_backend(1, reflexes=True)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub

    sim_t = 0.0
    for f in range(1, 20):
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)

    trust0 = tb._bodies[0].mood.trust
    head0 = _head_pos(tb)

    # Hold a slow gentle hover 0.22 m to Boop's left (+X) for 2.0 s
    for k in range(120):
        px = 0.22 + 0.015 * math.sin(k * 0.1)
        py = float(head0[1])
        tb.apply_input(
            ValidatedInput(
                k + 1, k * 16, (px, py, 1.32), (0.0, 0.0, -1.0), (0.0, 0.0, -1.0),
                0.0, 0, 0, 0, 20 + k, 0xFFFFFFFF, 1,
            ),
            ButtonEdges(False, False, False, False),
            _pick_frame(tb, 20 + k),
            allowed_tool=True,
        )
        sim_t += dt_tick
        tb.step(sub, dt, 20 + k, sim_t, busy_cb=lambda _a, _b, _c: None)

    m = tb._bodies[0].mood
    head_after = _head_pos(tb)
    assert m.trust > trust0 + 0.15, f"Trust did not rise with gentle touch: {trust0:.3f} -> {m.trust:.3f}"
    assert head_after[0] > head0[0] + 0.004, f"Boop did not lean toward gentle hand: dx={(head_after[0]-head0[0])*1000:.2f} mm"

    scene = tb.get_scene_state()
    assert scene.reflexes is True
    assert len(scene.mood) == 1
    assert scene.mood[0]["trust"] == pytest.approx(m.trust, abs=1e-3)
    assert scene.mood[0]["fear"] == pytest.approx(m.fear, abs=1e-3)


def test_ceiling_f_high_fear_curls_until_calm_and_trust_weakens_cower() -> None:
    """Ceiling F: fear > 0.7 curls instead of scrambling even with pointer far; high trust weakens cower to ~30%."""
    q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
    tb = _make_backend(1, reflexes=True)
    dt = tb.capabilities().dt
    sub = tb.capabilities().substeps_per_frame
    dt_tick = dt * sub
    tb.apply_command(
        "test_place",
        {"body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0], "rest": True},
        frame=0,
        busy_cb=lambda _a, _b, _c: None,
    )
    b = tb._bodies[0]
    b.mood.fear = 0.85
    b.mood.calm_time = 0.0

    # For the first 2.0 s with pointer far, high fear keeps Boop curled instead of scrambling
    sim_t = 0.0
    t_first_scramble: float | None = None
    for f in range(1, 421):  # 7.0 s
        sim_t += dt_tick
        tb.step(sub, dt, f, sim_t, busy_cb=lambda _a, _b, _c: None)
        if f == 60:
            assert b.mood.reflex_mode == "curl", f"Expected curl at 1 s with high fear, got {b.mood.reflex_mode}"
            assert b.mood.scramble_level < 0.05
        if t_first_scramble is None and b.mood.reflex_mode == "scramble":
            t_first_scramble = sim_t
    assert t_first_scramble is not None and t_first_scramble > 2.0, (
        f"Expected high fear to delay scramble past 2.0 s, started at {t_first_scramble}"
    )
    h_final = float(b.pos[:, 1].max() - b.pos[:, 1].min())
    assert h_final >= 0.60 * STANDING_H0, f"After calm decay, Boop failed to get up (h={h_final:.3f} m)"

    # High trust weakens cower smoothly down to ~30% of neutral trust
    c_neutral = _run_cower_trial(1, reflexes=True, initial_trust=0.55)["head_mm"]
    c_trusted = _run_cower_trial(1, reflexes=True, initial_trust=1.00)["head_mm"]
    ratio = c_trusted / max(1e-6, c_neutral)
    assert 0.20 <= ratio <= 0.45, (
        f"High-trust cower ratio {ratio*100:.1f}% outside [20%, 45%] ({c_trusted:.1f} vs {c_neutral:.1f} mm)"
    )


def _measure_reports(core: ServerCore) -> tuple[list[ForceReport], Economy]:
    """Keep the stand-in's force report of each tick, and feed it to a library ``Economy``.

    The play room pays no money (docs/MVP.md), so ``ServerCore`` holds no economy. The
    library economy here only measures whether Boop's own motion would count as pay.
    """
    backend = core.backend
    eco = Economy(core.caps.tools)
    reports: list[ForceReport] = []
    step = backend.step

    def step_and_measure(*args, **kwargs):
        out = step(*args, **kwargs)
        rep = backend.force_report(out, out.events)
        reports.append(rep)
        eco.apply_report(rep)
        return out

    backend.step = step_and_measure
    return reports, eco


def test_goal2_force_report_all_five_items_and_non_contact_tools() -> None:
    """Verify board issue 19: force_report(), fan/vortex/shockwave pushes, prop impulse, core_vel/mass, peak force."""
    core = make_core()
    p = Player(core)
    reports, _eco = _measure_reports(core)
    try:
        p.wait(0.5)
        assert hasattr(core.backend, "force_report")

        # 1) Check BodySample mass, strain_energy, and core_vel vector
        b_kin = core.backend.get_body_kinematics(0)
        assert 5.5 <= b_kin["mass"] <= 6.0
        assert len(b_kin["core_vel"]) == 3
        assert b_kin["strain_energy"] >= 0.0

        # 2) Shockwave (tool 16): non-contact pulse emits EV_IMPACT(b=0) and ForceSample(other='push')
        v, pos = p.part_vertex("torso")
        p.send_input(pos + np.array([-0.15, 0.0, 0.0]), buttons=BTN_ACT, tool=16, pick_vertex=v)
        p.tick(1)
        rep_sw = reports[-1]
        assert isinstance(rep_sw, ForceReport)
        assert rep_sw.estimated == ()
        pushes_sw = [s for s in rep_sw.samples if s.other == "push" and s.other_code == 0]
        assert pushes_sw and pushes_sw[0].impulse > 1.0 and pushes_sw[0].force > 100.0
        p.send_input(pos, buttons=0, tool=16)
        p.wait(0.5)

        # 3) Fan (tool 10): continuous non-contact emitter emits ForceSample(other='push')
        p.place_at(10, (-0.45, 0.25, 0.0))
        saw_fan_push = False
        for _ in range(10):
            p.tick(1)
            rep = reports[-1]
            if rep and any(s.other == "push" and s.impulse > 0.05 for s in rep.samples):
                saw_fan_push = True
                break
        assert saw_fan_push, "Fan emitter did not emit non-contact push in force_report"
        p.command({"cmd": "clear_tools"})

        # 4) Vortex (tool 11): continuous non-contact emitter emits ForceSample(other='push')
        p.place_at(11, (0.35, 0.25, 0.0))
        saw_vortex_push = False
        for _ in range(10):
            p.tick(1)
            rep = reports[-1]
            if rep and any(s.other == "push" and s.impulse > 0.05 for s in rep.samples):
                saw_vortex_push = True
                break
        assert saw_vortex_push, "Vortex emitter did not emit non-contact push in force_report"
        p.command({"cmd": "clear_tools"})

        # 5) Prop impact: true reduced-mass impulse, touching-part closing speed, peak force > mean force
        p.command({"cmd": "reset"})
        p.wait(0.3)
        p.command({"cmd": "test_spawn", "kind": 1, "pos": [-0.60, 0.24, 0.0], "vel": [5.0, 0.3, 0.0]})
        prop_sample = None
        for _ in range(25):
            p.tick(1)
            rep = reports[-1]
            if rep:
                for s in rep.samples:
                    if s.other == "crate":
                        prop_sample = s
                        break
            if prop_sample is not None:
                break
        assert prop_sample is not None
        assert 0.5 < prop_sample.speed < 8.0, f"Unexpected prop closing speed {prop_sample.speed}"
        assert prop_sample.force >= prop_sample.impulse / (1.0 / 60.0) - 1e-3
    finally:
        core.shutdown()


def test_reflexes_alone_earn_zero_money() -> None:
    """Boop's own active motion (idle standing OR floor scramble) with no player input pays $0.00."""
    # Case 1: 60 s idle with reflexes ON
    core = make_core()
    p = Player(core)
    _reports, eco = _measure_reports(core)
    try:
        p.wait(60.0)
        assert eco.ledger.earned_cents == 0, (
            f"Idle with reflexes ON earned {eco.ledger.earned_cents} cents!"
        )
    finally:
        core.shutdown()

    # Case 2: Floor scramble from lying flat with NO player input
    core2 = make_core()
    p2 = Player(core2)
    _reports2, eco2 = _measure_reports(core2)
    try:
        q_flat = [math.sin(math.pi / 4.0), 0.0, 0.0, math.cos(math.pi / 4.0)]
        assert p2.command(
            {"cmd": "test_place", "body": 0, "pos": [0.0, 0.14, 0.0], "orient": q_flat, "vel": [0.0, 0.0, 0.0]}
        ).get("ok")
        p2.wait(4.0)
        assert eco2.ledger.earned_cents == 0, (
            f"Floor scramble with no player input earned {eco2.ledger.earned_cents} cents!"
        )
    finally:
        core2.shutdown()
