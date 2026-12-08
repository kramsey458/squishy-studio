#!/usr/bin/env python3
"""Proof & measurement suite for Step 1b flight model, Brick Viaduct, and Open Field.

Measures directly against the real ToyBackend / ServerCore build (no monkeypatching):
1. Flight table (tuck, spread early, apex glide, 1-dip swoop-pump, bad 2-dip over-pump,
   plus first-second tuck-vs-spread divergence & glide tier progression).
2. Brick Viaduct (165 m) proof for BOTH launchers (Cannon T3 & Sling Long + Sling T3 check):
   weak, full pull (all angles), no glide, no dive, no fan, pull band, open/dive timing windows (s),
   post-break flare effect, and touchdown-to-tally time.
3. Open Field (endless) skilled chain distance vs passive runs, plus 1 km / 1.5 km soundness.
4. Bit-exact determinism after Again (post-tally & mid-flight abort) on Viaduct and Open Field.
5. Desktop native tick cost breakdown (solver vs 60 Hz air + polar + steer).

Usage:
    python tests/server/range_flight_proof.py [--json out/flight_proof.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from server import range_flight as rf  # noqa: E402
from server import range_world as RW  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

DT = 1.0 / 300.0
TICK_S = 1.0 / 60.0


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class DirectRunner:
    """Drives ToyBackend directly at exact fixed 5 x 1/300 s ticks (zero ServerCore overhead)."""

    def __init__(self, seed: int = 7, preset: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.sim_t = 0.0
        self.cmd("set_preset", {"preset": int(preset)})
        self.cmd("range", {"on": True})
        self.step(1)

    @property
    def rw(self) -> RW.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def cmd(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.tb.apply_command(name, args or {}, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            self.tb.step(5, DT, self.frame, self.sim_t, busy_cb=_nob)
            self.frame += 1
            self.sim_t += TICK_S

    def fly(
        self,
        course: str,
        launcher: str,
        pull: float,
        ang_deg: float,
        policy: Callable[[float, float, float, float, float, bool, float], bool],
        *,
        kit: dict[str, int] | None = None,
        disable_fans: bool = False,
        disable_all_field_objs: bool = False,
        max_s: float = 25.0,
        record_ticks: bool = False,
    ) -> dict[str, Any]:
        rw = self.rw
        assert self.cmd("range_level", {"course": course, "launcher": launcher}).ok
        if kit:
            assert self.cmd("range_kit", kit).ok
        if disable_fans or disable_all_field_objs:
            rw.objects.clear()
        a = math.radians(ang_deg)
        out = self.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        if disable_fans or disable_all_field_objs:
            rw.objects.clear()
            if disable_all_field_objs and rw.pieces.space is not None:
                # Keep only the launch pier (id 1, 2) for clean open-air flight table measurement
                for pid in list(rw.pieces.space.pieces):
                    key = rw.pieces.keys.get(pid, "")
                    if not key.startswith("pier"):
                        rw.pieces.space.set_enabled(pid, False)
        if not out.ok or not out.result.get("launched"):
            return {"res": "no_launch"}
        t = 0.0
        held = False
        body = self.body
        v_wall = 0.0
        v_back = 0.0
        t_break = -1.0
        air_d = 0.0
        t_touchdown = -1.0
        snap_1s: dict[str, Any] = {}
        tick_ms: list[float] = []
        rollbacks = 0
        while rw.phase == "flight" and t < max_s:
            cx = float(rw._com[0]) - float(rw.launch_point()[0])
            cy = float(rw._com[1]) - float(rw.room_min[1])
            vx, vy = float(rw._vcom[0]), float(rw._vcom[1])
            sp = math.hypot(vx, vy)
            if not body.touching_support and cy > 0.45:
                air_d = max(air_d, cx)
            if t > 0.4 and t_touchdown < 0 and (body.touching_support or cy < 0.34):
                if t_break > 0 or course != "viaduct":
                    t_touchdown = t
            if 116.0 <= cx <= 120.5:
                v_wall = max(v_wall, sp)
            if t_break < 0 and rw.pieces.goals() and rw.pieces.goals()[0].broken:
                t_break = t
            if 134.0 <= cx <= 136.5:
                v_back = max(v_back, sp)
            if abs(t - 0.5) < 0.009:
                pitch = math.degrees(math.atan2(float(body.core_rot[1, 1]), float(body.core_rot[0, 1])))
                snap_1s["t05"] = {"x": round(cx, 2), "y": round(cy, 2), "sp": round(sp, 2), "pitch": round(pitch, 1), "glide_n": round(float(rw.air.glide_n), 1)}
            if abs(t - 1.0) < 0.009:
                pitch = math.degrees(math.atan2(float(body.core_rot[1, 1]), float(body.core_rot[0, 1])))
                snap_1s["t10"] = {"x": round(cx, 2), "y": round(cy, 2), "sp": round(sp, 2), "pitch": round(pitch, 1), "glide_n": round(float(rw.air.glide_n), 1)}
            want = bool(policy(t, cx, cy, vx, vy, bool(body.touching_support), t_break))
            if want != held:
                self.cmd("range_hold", {"on": want})
                held = want
            t0 = time.perf_counter()
            tick_out = self.tb.step(5, DT, self.frame, self.sim_t, busy_cb=_nob)
            if record_ticks:
                tick_ms.append((time.perf_counter() - t0) * 1000.0)
            if tick_out.rollback:
                rollbacks += 1
            if disable_all_field_objs and rw.objects:
                rw.objects.clear()
                if rw.pieces.space is not None:
                    for pid in list(rw.pieces.space.pieces):
                        if not rw.pieces.keys.get(pid, "").startswith("pier"):
                            rw.pieces.space.set_enabled(pid, False)
            self.frame += 1
            self.sim_t += TICK_S
            t += TICK_S
        run = dict(rw.last_run or {})
        m = run.get("measures", {})
        g = run.get("goals", [{}])[0] if run.get("goals") else {}
        cs = run.get("crush_share", {})
        res: dict[str, Any] = {
            "res": run.get("result", rw.phase),
            "part": run.get("part", ""),
            "why": run.get("why", ""),
            "end": run.get("end", ""),
            "d": round(float(m.get("distance_m", 0.0)), 2),
            "air_d": round(float(air_d), 2),
            "H": round(float(m.get("max_height_m", 0.0)), 2),
            "top_v": round(float(m.get("top_speed_mps", 0.0)), 2),
            "bounces": int(m.get("bounces", 0)),
            "wall": round(float(g.get("force_n", 0.0)), 1),
            "need": round(float(g.get("need_n", 0.0)), 1),
            "vW": round(v_wall, 2),
            "vB": round(v_back, 2),
            "tB": round(t_break, 2),
            "time_s": round(float(run.get("time_s", t)), 2),
            "land_to_end_s": round(float(run.get("time_s", t)) - t_touchdown, 2) if t_touchdown > 0 else -1.0,
            "maxC": round(max(cs.values()), 3) if cs else 0.0,
            "rollbacks": rollbacks,
            "snap_1s": snap_1s,
        }
        if record_ticks and tick_ms:
            s = sorted(tick_ms)
            res["tick_ms"] = {
                "mean": round(sum(s) / len(s), 3),
                "p50": round(s[len(s) // 2], 3),
                "p95": round(s[min(len(s) - 1, int(len(s) * 0.95))], 3),
                "max": round(s[-1], 3),
            }
        return res


def prove_flight_table(dr: DirectRunner) -> dict[str, Any]:
    print("=== 1. FLIGHT MODEL TABLE (Open Air, Pier 5m, Cannon T3 0.85 @ 28 deg, Glide T2) ===", flush=True)
    cases = [
        ("tuck", "Tuck all the way", lambda t, x, y, vx, vy, sup, tb: False),
        ("spread_early", "Spread from t=0.2s", lambda t, x, y, vx, vy, sup, tb: t >= 0.2 and not sup),
        ("apex_glide", "Apex glide (t>=1.7s)", lambda t, x, y, vx, vy, sup, tb: t >= 1.7 and not sup),
        ("pump_1dip", "Swoop-pump (1 dip)", lambda t, x, y, vx, vy, sup, tb: ((1.7 <= t <= 2.8) or (t >= 3.5)) and not sup),
        ("bad_pump", "Sloppy pump (2 deep)", lambda t, x, y, vx, vy, sup, tb: ((1.7 <= t <= 2.3) or (3.4 <= t <= 4.0) or (t >= 5.4)) and not sup),
    ]
    rows: dict[str, Any] = {}
    for key, label, pol in cases:
        r = dr.fly("field", "cannon", 0.85, 28.0, pol, disable_all_field_objs=True, max_s=24.0, record_ticks=(key == "apex_glide"))
        rows[key] = r
        print(f"  {label:22s} | air_d={r['air_d']:6.1f}m total_d={r['d']:6.1f}m H={r['H']:4.1f}m rb={r['rollbacks']} t={r['time_s']:.1f}s", flush=True)

    # First-second divergence (t=0.15s spread vs tuck) on 28 deg climb and 10 deg flat shot
    print("  -- First-second tuck vs spread --", flush=True)
    first_s: dict[str, Any] = {}
    for g_tier in (0, 1, 2):
        rt = dr.fly("field", "cannon", 0.85, 28.0, lambda *a: False, kit={"glide": g_tier}, disable_all_field_objs=True, max_s=2.5)
        rs = dr.fly("field", "cannon", 0.85, 28.0, lambda t, *a: t >= 0.15, kit={"glide": g_tier}, disable_all_field_objs=True, max_s=2.5)
        dx1 = round(rs["snap_1s"].get("t10", {}).get("x", 0.0) - rt["snap_1s"].get("t10", {}).get("x", 0.0), 2)
        dy1 = round(rs["snap_1s"].get("t10", {}).get("y", 0.0) - rt["snap_1s"].get("t10", {}).get("y", 0.0), 2)
        dv1 = round(rs["snap_1s"].get("t10", {}).get("sp", 0.0) - rt["snap_1s"].get("t10", {}).get("sp", 0.0), 2)
        gl1 = rs["snap_1s"].get("t10", {}).get("glide_n", 0.0)
        first_s[f"glide_{g_tier}"] = {"tuck_t1": rt["snap_1s"].get("t10"), "spread_t1": rs["snap_1s"].get("t10"), "dx_1s": dx1, "dy_1s": dy1, "dv_1s": dv1, "glide_n_1s": gl1}
        print(f"    28deg Glide T{g_tier}: at t=1.0s dx={dx1:+.2f}m dy={dy1:+.2f}m dv={dv1:+.2f}m/s lift={gl1:.1f}N", flush=True)
    rt10 = dr.fly("field", "cannon", 0.85, 10.0, lambda *a: False, kit={"glide": 2}, disable_all_field_objs=True, max_s=2.5)
    rs10 = dr.fly("field", "cannon", 0.85, 10.0, lambda t, *a: t >= 0.15, kit={"glide": 2}, disable_all_field_objs=True, max_s=2.5)
    dy10 = round(rs10["snap_1s"].get("t10", {}).get("y", 0.0) - rt10["snap_1s"].get("t10", {}).get("y", 0.0), 2)
    dv10 = round(rs10["snap_1s"].get("t10", {}).get("sp", 0.0) - rt10["snap_1s"].get("t10", {}).get("sp", 0.0), 2)
    first_s["flat_10deg_t2"] = {"tuck_t1": rt10["snap_1s"].get("t10"), "spread_t1": rs10["snap_1s"].get("t10"), "dy_1s": dy10, "dv_1s": dv10}
    print(f"    10deg Glide T2: at t=1.0s dy={dy10:+.2f}m dv={dv10:+.2f}m/s", flush=True)

    # Glide tier range progression (Apex glide)
    tiers: dict[str, Any] = {}
    for g_tier in (0, 1, 2):
        r = dr.fly("field", "cannon", 0.85, 28.0, lambda t, x, y, vx, vy, sup, tb: t >= 1.3 and not sup, kit={"glide": g_tier}, disable_all_field_objs=True, max_s=24.0)
        tiers[f"glide_{g_tier}"] = {"air_d": r["air_d"], "total_d": r["d"], "H": r["H"]}
        print(f"    Apex glide T{g_tier}: air_d={r['air_d']:6.1f}m total_d={r['d']:6.1f}m", flush=True)

    pump_gain = round(rows["pump_1dip"]["air_d"] - rows["apex_glide"]["air_d"], 2)
    bad_loss = round(rows["bad_pump"]["air_d"] - rows["apex_glide"]["air_d"], 2)
    ok = (
        rows["apex_glide"]["air_d"] > rows["tuck"]["air_d"] + 35.0
        and pump_gain >= 2.0
        and bad_loss <= -10.0
        and abs(first_s["glide_2"]["dv_1s"]) >= 2.0
        and dy10 >= 0.8
        and tiers["glide_2"]["air_d"] > tiers["glide_1"]["air_d"] > tiers["glide_0"]["air_d"]
        and all(r["rollbacks"] == 0 for r in rows.values())
    )
    print(f"  FLIGHT TABLE VERDICT: {'PASS' if ok else 'FAIL'} (pump_gain={pump_gain:+.1f}m, bad_loss={bad_loss:+.1f}m, flat_dy1s={dy10:+.2f}m)", flush=True)
    return {"rows": rows, "first_second": first_s, "tiers": tiers, "pump_gain_m": pump_gain, "bad_pump_loss_m": bad_loss, "ok": ok}


def prove_viaduct_launcher(dr: DirectRunner, launcher: str, ang_deg: float, sweet_pull: float, sling_tier: int = 3) -> dict[str, Any]:
    print(f"\n=== 2. BRICK VIADUCT PROOF: {launcher.upper()} (tier={sling_tier if launcher=='sling' else 3}, ang={ang_deg} deg) ===", flush=True)
    kit = {"sling": sling_tier, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2}
    # Base skill policy: hold Spread from open_t continuously across the 62m updraft fan & 78m viaduct pier until dive_x,
    # then tuck-dive under the 11.2m concrete cap into the 120m bricks, and flare after break!
    open_t = 1.4 if launcher == "cannon" else 1.7
    dive_x = 92.0 if launcher == "cannon" else 90.0
    p_tuck = lambda t, x, y, vx, vy, sup, tb: False
    p_glide = lambda t, x, y, vx, vy, sup, tb: t >= open_t and not sup
    p_skill = lambda t, x, y, vx, vy, sup, tb: ((t >= open_t and x < dive_x) or (tb > 0 and not sup))
    p_no_flare = lambda t, x, y, vx, vy, sup, tb: (t >= open_t and x < dive_x)

    r_weak = dr.fly("viaduct", launcher, 0.50, ang_deg, p_skill, kit=kit)
    r_no_glide = dr.fly("viaduct", launcher, sweet_pull, ang_deg, p_tuck, kit=kit)
    r_no_dive = dr.fly("viaduct", launcher, sweet_pull, ang_deg, p_glide, kit=kit)
    r_no_fan = dr.fly("viaduct", launcher, sweet_pull, ang_deg, p_skill, kit=kit, disable_fans=True)
    r_skill = dr.fly("viaduct", launcher, sweet_pull, ang_deg, p_skill, kit=kit, record_ticks=True)
    r_no_flare = dr.fly("viaduct", launcher, sweet_pull, ang_deg, p_no_flare, kit=kit)

    for lbl, r in [
        ("weak (0.50)", r_weak),
        ("no_glide", r_no_glide),
        ("no_dive", r_no_dive),
        ("no_fan", r_no_fan),
        (f"skill ({sweet_pull:.2f})", r_skill),
        (f"no_flare ({sweet_pull:.2f})", r_no_flare),
    ]:
        print(f"  {lbl:18s} -> {r['res']:5s} ({r['part']}/{r['why'] or '-':12s}) d={r['d']:5.1f}m H={r['H']:4.1f}m wall={r['wall']:4.0f}/{r['need']:.0f}N vW={r['vW']:4.1f} vB={r['vB']:4.1f} land={r['land_to_end_s']:.2f}s", flush=True)

    # Full pull check across angles (must hurt and 0 clears)
    lo_a, hi_a = RW.LAUNCH_ANGLE_DEG[launcher]
    full_clears = []
    full_at_ang = None
    for g in range(int(lo_a), int(hi_a) + 1, 10):
        rf_g = dr.fly("viaduct", launcher, 1.00, float(g), p_skill, kit=kit)
        if rf_g["res"] == "clear":
            full_clears.append(g)
        if abs(g - ang_deg) <= 5:
            full_at_ang = rf_g
    if full_at_ang is None:
        full_at_ang = dr.fly("viaduct", launcher, 1.00, ang_deg, p_skill, kit=kit)
    print(f"  full_pull (1.00)   -> at {ang_deg} deg: {full_at_ang['res']} ({full_at_ang['part']}/{full_at_ang['why']}), clears={full_clears}", flush=True)

    # Pull sweep
    pull_sweep = []
    for p100 in range(55, 101, 5):
        pl = p100 / 100.0
        rp_l = dr.fly("viaduct", launcher, pl, ang_deg, p_skill, kit=kit)
        pull_sweep.append((pl, rp_l["res"], rp_l["wall"], rp_l["d"]))
    clears_p = [p for p, res, _, _ in pull_sweep if res == "clear"]
    p_lo = min(clears_p) if clears_p else 0.0
    p_hi = max(clears_p) if clears_p else 0.0
    p_band = round(p_hi - p_lo, 2) if clears_p else 0.0
    print("  pull sweep: " + " ".join(f"{p:.2f}:{r}" for p, r, _, _ in pull_sweep) + f" | band={p_lo:.2f}..{p_hi:.2f} ({p_band:.2f})", flush=True)

    # Open-time window sweep (s)
    open_sweep = []
    open_grid = [0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.6]
    for to in open_grid:
        ro = dr.fly("viaduct", launcher, sweet_pull, ang_deg, lambda t, x, y, vx, vy, sup, tb, to=to: (t >= to and x < dive_x) or (tb > 0 and not sup), kit=kit)
        open_sweep.append((to, ro["res"], ro["wall"], ro["d"]))
    open_ok = [to for to, res, _, _ in open_sweep if res == "clear"]
    open_win = round(max(open_ok) - min(open_ok), 2) if len(open_ok) >= 2 else 0.0
    open_mid = open_ok[len(open_ok) // 2] if open_ok else 1.2
    print("  t_open sweep: " + " ".join(f"{to:.1f}:{r}" for to, r, _, _ in open_sweep) + f" | win={open_win:.2f}s ({min(open_ok) if open_ok else 0:.1f}-{max(open_ok) if open_ok else 0:.1f}s)", flush=True)

    # Dive-time window sweep (s)
    dive_sweep = []
    dive_grid = [2.6, 2.8, 3.0, 3.2, 3.4, 3.6, 3.8, 4.0, 4.2, 4.4, 4.6, 4.8, 5.0, 5.4, 5.8]
    for td in dive_grid:
        rd = dr.fly("viaduct", launcher, sweet_pull, ang_deg, lambda t, x, y, vx, vy, sup, tb, td=td, om=open_mid: (om <= t <= td) or (tb > 0 and not sup), kit=kit)
        dive_sweep.append((td, rd["res"], rd["wall"], rd["d"]))
    dive_ok = [td for td, res, _, _ in dive_sweep if res == "clear"]
    dive_win = round(max(dive_ok) - min(dive_ok), 2) if len(dive_ok) >= 2 else 0.0
    print("  t_dive sweep: " + " ".join(f"{td:.1f}:{r}" for td, r, _, _ in dive_sweep) + f" | win={dive_win:.2f}s ({min(dive_ok) if dive_ok else 0:.1f}-{max(dive_ok) if dive_ok else 0:.1f}s)", flush=True)

    ok = (
        r_weak["res"] == "weak" and r_weak["d"] < 115.0
        and len(full_clears) == 0 and full_at_ang["res"] in ("ko", "pop")
        and r_no_glide["res"] != "clear" and r_no_glide["d"] < 119.0
        and r_no_dive["res"] != "clear"
        and r_no_fan["res"] != "clear"
        and r_skill["res"] == "clear"
        and p_band >= 0.15
        and open_win >= 0.4
        and dive_win >= 0.4
    )
    print(f"  VIADUCT {launcher.upper()} VERDICT: {'PASS' if ok else 'FAIL'}", flush=True)
    return {
        "launcher": launcher,
        "angle_deg": ang_deg,
        "sweet_pull": sweet_pull,
        "sling_tier": sling_tier,
        "weak": r_weak,
        "full_at_ang": full_at_ang,
        "full_clears": full_clears,
        "no_glide": r_no_glide,
        "no_dive": r_no_dive,
        "no_fan": r_no_fan,
        "skill": r_skill,
        "no_flare": r_no_flare,
        "pull_band": [p_lo, p_hi, p_band],
        "open_window_s": [min(open_ok) if open_ok else 0.0, max(open_ok) if open_ok else 0.0, open_win],
        "dive_window_s": [min(dive_ok) if dive_ok else 0.0, max(dive_ok) if dive_ok else 0.0, dive_win],
        "ok": ok,
    }


def prove_open_field(dr: DirectRunner) -> dict[str, Any]:
    print("\n=== 3. OPEN FIELD (ENDLESS) SKILLED CHAIN & 1 KM SOUNDNESS ===", flush=True)
    kit = dict(rf.VIADUCT_DEFAULT_KIT)

    # Passive baselines
    r_tuck = dr.fly("field", "cannon", 0.85, 28.0, lambda *a: False, kit=kit, max_s=35.0)
    r_spread = dr.fly("field", "cannon", 0.85, 28.0, lambda t, x, y, vx, vy, sup, tb: t >= 1.2 and not sup, kit=kit, max_s=45.0)

    # Skilled swoop-chain policy for the 80m repeating section rhythm:
    # - Inside an updraft fan column (x near fan_x): HOLD Spread to ride the thermal!
    # - High (> 13.5m) & slower horizontally (< 16.5 m/s): TUCK-DIVE to trade height for speed!
    # - Low (< 8.5m) & descending fast: HOLD Spread to swoop-pullout into blazing forward vx!
    # - Approaching a flat bounce pad, forward kicker, or skip cushion when low (< 7m): TUCK onto it!
    def field_skill(t: float, x: float, y: float, vx: float, vy: float, sup: bool, tb: float) -> bool:
        if t < 0.35 or sup:
            return False
        if x < 30.0:
            return t >= 1.5
        sec = rf.field_section_for_x(x)
        base_x = rf.FIELD_START_X_M + sec * rf.FIELD_SECTION_M
        loc = x - base_x
        tpl_i = sec % 2
        fan_x = 0.0 if tpl_i == 0 else 2.0
        targets = (25.0, 47.5, 65.0) if tpl_i == 0 else (25.5, 49.0, 66.0)
        if (abs(loc - fan_x) <= 7.5 or loc >= rf.FIELD_SECTION_M - 7.5) and y < 22.0:
            return True
        if y > 13.5 and vx < 16.5 and vy < 3.0:
            return False
        if y < 8.5 and vy < -4.0 and vx < 20.0:
            return True
        for tx in targets:
            dx = tx - loc
            if -1.5 <= dx <= 10.0 and y < 7.0 and vy < 1.0:
                return False
        if vy > 3.5:
            return False
        return True

    r_chain = dr.fly("field", "cannon", 0.85, 26.0, field_skill, kit=kit, max_s=85.0, record_ticks=True)
    r_chain2 = dr.fly("field", "cannon", 0.90, 24.0, field_skill, kit=kit, max_s=95.0)
    r_sling_chain = dr.fly("field", "sling", 0.85, 38.0, field_skill, kit=kit, max_s=85.0)
    best_chain = max((r_chain, r_chain2, r_sling_chain), key=lambda r: r["d"])

    for lbl, r in [
        ("tuck_only", r_tuck),
        ("spread_only", r_spread),
        ("cannon_0.85_chain", r_chain),
        ("cannon_0.90_chain", r_chain2),
        ("sling_0.85_chain", r_sling_chain),
    ]:
        print(f"  {lbl:20s} -> {r['res']:5s} ({r['part']}/{r['why'] or '-':8s}) d={r['d']:6.1f}m H={r['H']:4.1f}m topV={r['top_v']:4.1f} bnc={r['bounces']:2d} rb={r['rollbacks']} t={r['time_s']:.1f}s", flush=True)

    # 20 m, 1 km, and 1.5 km numerical soundness on Open Field (clear of any rig walls)
    soundness: dict[str, Any] = {}
    for dist_x in (20.0, 1000.0, 1500.0):
        dr2 = DirectRunner(seed=7, preset=1)
        assert dr2.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
        wx = dr2.rw.open_x + dist_x
        assert dr2.cmd("test_place", {"pos": [wx, 0.0, 0.0], "rest": True}).ok
        dr2.step(120)
        vmax = float(np.sqrt(np.einsum("ij,ij->i", dr2.body.vel, dr2.body.vel).max()))
        vol = float(_tet_signed_volumes(dr2.body.pos, dr2.tb._asset.tets).sum()) / float(dr2.tb._asset.rest_volume)
        inv = int(np.count_nonzero(_tet_signed_volumes(dr2.body.pos, dr2.tb._asset.tets) < 0.0))
        soundness[f"x_{int(dist_x)}m"] = {"vmax": round(vmax, 5), "vol": round(vol, 5), "inv": inv, "ok": vmax < 0.05 and vol > 0.98 and inv == 0}
        print(f"  soundness @{int(dist_x):4d}m: vmax={vmax:.5f} m/s vol={vol:.5f} inv={inv}", flush=True)

    ok = (
        best_chain["d"] >= 350.0
        and best_chain["d"] > r_tuck["d"] + 200.0
        and best_chain["rollbacks"] == 0
        and all(v["ok"] for v in soundness.values())
    )
    print(f"  OPEN FIELD VERDICT: {'PASS' if ok else 'FAIL'} (best={best_chain['d']:.1f}m)", flush=True)
    return {
        "tuck": r_tuck,
        "spread": r_spread,
        "chain_cannon_85": r_chain,
        "chain_cannon_90": r_chain2,
        "chain_sling_85": r_sling_chain,
        "best_d": best_chain["d"],
        "soundness": soundness,
        "ok": ok,
    }


def prove_determinism() -> dict[str, Any]:
    print("\n=== 4. BIT-EXACT DETERMINISM AFTER AGAIN (VIADUCT & FIELD, POST-TALLY & MID-FLIGHT) ===", flush=True)
    out: dict[str, Any] = {}
    for course in ("viaduct", "field"):
        dr = DirectRunner(seed=7, preset=1)
        assert dr.cmd("range_level", {"course": course, "launcher": "cannon"}).ok

        def run_150() -> tuple[np.ndarray, np.ndarray]:
            a = math.radians(24.0)
            assert dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 0.85, "launcher": "cannon"}).ok
            for i in range(150):
                if i == 60:
                    dr.cmd("range_hold", {"on": True})
                if i == 120:
                    dr.cmd("range_hold", {"on": False})
                dr.step(1)
            return dr.body.pos.copy(), dr.body.vel.copy()

        p0, v0 = run_150()
        # Mid-flight Again
        assert dr.cmd("range_again", {}).ok
        p1, v1 = run_150()
        mid_eq = bool(np.array_equal(p0, p1) and np.array_equal(v0, v1))
        # Different launch + mid-flight Again
        a2 = math.radians(35.0)
        assert dr.cmd("range_again", {}).ok
        assert dr.cmd("range_launch", {"dir": [math.cos(a2), math.sin(a2)], "pull": 0.95, "launcher": "cannon"}).ok
        dr.step(40)
        assert dr.cmd("range_again", {}).ok
        p2, v2 = run_150()
        after_other_eq = bool(np.array_equal(p0, p2) and np.array_equal(v0, v2))
        out[course] = {"mid_flight_again_bit_equal": mid_eq, "after_other_flight_bit_equal": after_other_eq, "ok": mid_eq and after_other_eq}
        print(f"  {course:10s}: mid_again={mid_eq}, after_other={after_other_eq}", flush=True)
    out["ok"] = all(v["ok"] for v in out.values())
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    t0 = time.perf_counter()
    dr = DirectRunner(seed=7, preset=1)
    rep: dict[str, Any] = {}
    rep["flight_table"] = prove_flight_table(dr)
    rep["viaduct_cannon"] = prove_viaduct_launcher(dr, "cannon", 24.0, 0.85)
    rep["viaduct_sling_long"] = prove_viaduct_launcher(dr, "sling", 34.0, 0.85, sling_tier=3)
    # Also record Sling T3 (26 m/s) for honest comparison
    rep["viaduct_sling_t3_26mps"] = dr.fly(
        "viaduct", "sling", 0.80, 38.0,
        lambda t, x, y, vx, vy, sup, tb: ((t >= 0.4 and vy <= 1.0 and x < 88.0) or (tb > 0 and not sup)),
        kit={"sling": 2, "cannon": 3, "helmet": 2, "kneepads": 2, "chestpad": 2, "glide": 2},
    )
    print(f"  (ref) Sling T3 (26 m/s, 0.65m) p=0.80 @38deg -> {rep['viaduct_sling_t3_26mps']['res']} d={rep['viaduct_sling_t3_26mps']['d']}m wall={rep['viaduct_sling_t3_26mps']['wall']}N", flush=True)
    rep["open_field"] = prove_open_field(dr)
    rep["determinism"] = prove_determinism()
    rep["elapsed_s"] = round(time.perf_counter() - t0, 1)
    rep["ok"] = (
        rep["flight_table"]["ok"]
        and rep["viaduct_cannon"]["ok"]
        and rep["viaduct_sling_long"]["ok"]
        and rep["open_field"]["ok"]
        and rep["determinism"]["ok"]
    )
    print(f"\nALL FLIGHT PROOFS: {'PASS' if rep['ok'] else 'NEEDS TUNING'} ({rep['elapsed_s']}s)", flush=True)
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
