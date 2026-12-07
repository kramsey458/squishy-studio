"""Measure the Range (docs/GAME.md "The Range", docs/worklog/opus-range.md) on the CPU stand-in.

Usage:
    python tests/server/measure_range.py                  # all gates, JSON report in out/range_measure.json
    python tests/server/measure_range.py --only g2,g4     # some gates

Gates (the brief of 2026-12-06):
    g2  air: measured drag and lift against the model at 5, 15 and 30 m/s, tucked and spread;
        energy in flight and at bounces; repeat distance over 5 seeds
    g3  the pose: spread at the right time against tucked, per material, on the plain range
        and over a fan; speed kept at a tucked and a spread landing
    g4  speed: 30 to 60 m/s in flight and into the floor (NaN, inverted tets, size, volume after rest)
    g7  tick cost: the Range against the room for the same scene; a flight at 10 m against 1 km
    prec  rest far from the origin (1, 2, 5 and 10 km)

The backend is driven directly (no wire). These numbers are of the CPU stand-in.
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
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import range_world as RW  # noqa: E402
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

DT = 1.0 / 300.0
SUB = 5
TICK = DT * SUB
PRESETS = {0: "Jelly", 1: "Gummy", 2: "Rubber", 3: "Dough"}


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class Rig:
    """One stand-in backend with the Range on (or off), stepped tick by tick."""

    def __init__(self, *, seed: int = 1, preset: int | None = None, gravity: str = "normal", range_on: bool = True):
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.tick_ms: list[float] = []
        self.rollbacks = 0
        self.events: list[Any] = []
        if preset is not None:
            self.cmd("set_preset", {"preset": preset})
        if gravity != "normal":
            self.cmd("set_gravity", {"mode": gravity})
        if range_on:
            self.cmd("range", {"on": True})
        self.asset = self.tb._asset
        self.m = np.asarray(self.asset.vert_mass, dtype=np.float64)
        self.M = float(self.m.sum())
        self.g = 0.0 if gravity == "zero" else 9.81

    @property
    def rw(self) -> RW.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def cmd(self, name: str, args: dict[str, Any]) -> Any:
        out = self.tb.apply_command(name, args, frame=self.frame, busy_cb=_nob)
        if not out.ok:
            raise RuntimeError(f"{name} {args}: {out.error}")
        return out

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            t0 = time.perf_counter()
            o = self.tb.step(SUB, DT, self.frame, self.t, busy_cb=_nob)
            self.tick_ms.append((time.perf_counter() - t0) * 1e3)
            self.frame += 1
            self.t += TICK
            if o.rollback:
                self.rollbacks += 1
            self.events.extend(e for e in o.events if e.type == RW.EV_RANGE)

    def place(self, pos: tuple[float, float, float], vel: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
        self.cmd("test_place", {"pos": list(pos), "rest": True})
        self.set_vel(vel)

    def set_vel(self, vel: tuple[float, float, float]) -> None:
        """A rigid launch at any speed (test_launch caps at the body speed limit)."""
        b = self.body
        b.vel[:] = np.asarray(vel, dtype=np.float32)[None, :]
        b.dazed_timer = max(b.dazed_timer, 0.4)

    def launch(self, speed: float, angle_deg: float, x: float = 0.6) -> None:
        self.place((x, 0.0, 0.0))
        a = math.radians(angle_deg)
        self.cmd("test_launch", {"vel": [speed * math.cos(a), speed * math.sin(a), 0.0]})

    def hold(self, on: bool) -> None:
        self.cmd("range_hold", {"on": bool(on)})

    def com(self) -> np.ndarray:
        x = self.body.pos.astype(np.float64)
        return (self.m @ (x - x[0])) / self.M + x[0]

    def vcom(self) -> np.ndarray:
        return (self.m @ self.body.vel.astype(np.float64)) / self.M

    def momentum(self) -> np.ndarray:
        return self.m @ self.body.vel.astype(np.float64)

    def energy(self) -> float:
        v = self.body.vel.astype(np.float64)
        ke = 0.5 * float(self.m @ np.einsum("ij,ij->i", v, v))
        return ke + self.M * self.g * float(self.com()[1]) + float(self.body.strain_energy)

    def volume_ratio(self) -> float:
        return float(_tet_signed_volumes(self.body.pos, self.asset.tets).sum()) / float(self.asset.rest_volume)

    def inverted(self) -> int:
        return int(np.count_nonzero(_tet_signed_volumes(self.body.pos, self.asset.tets) <= 0.0))

    def radius(self) -> float:
        return float(np.linalg.norm(self.body.pos.astype(np.float64) - self.com()[None, :], axis=1).max())

    def run_to_tally(self, policy: Callable[["Rig"], bool] | None = None, max_s: float = 60.0) -> dict[str, Any] | None:
        held = False
        while self.t < max_s:
            if self.rw.phase == "flight" and policy is not None:
                want = bool(policy(self))
                if want != held:
                    self.hold(want)
                    held = want
            self.step()
            if self.rw.phase == "tally":
                return self.rw.last_run
        return None


# ---------------------------------------------------------------------------
# G2: the air model, energy and repeat
# ---------------------------------------------------------------------------


def g2() -> dict[str, Any]:
    out: dict[str, Any] = {"aero": [], "energy": {}, "repeat": {}}
    # (a) drag and lift: the momentum change of one tick in zero gravity against the model
    for pose in ("tuck", "spread"):
        for v in (5.0, 15.0, 30.0):
            r = Rig(gravity="zero")
            r.place((3.0, 5.0, 0.0), (v, 0.0, 0.0))
            r.step(1)  # the run starts (Boop is past the open wall)
            r.hold(pose == "spread")
            r.step(36)  # the pose settles (0.6 s)
            r.body.vel += (np.array([v, 0.0, 0.0]) - r.vcom()).astype(np.float32)[None, :]
            r.rw._air_fresh = False  # compute the air on the next tick
            p0 = r.momentum()
            r.step(1)
            f_meas = (r.momentum() - p0) / TICK
            air = r.rw.air
            u = np.asarray(air.u, dtype=np.float64)
            d_meas = float(-f_meas @ u)
            l_meas = float(np.linalg.norm(f_meas + d_meas * u))
            fm = float(np.linalg.norm(air.force))
            q = 0.5 * RW.RHO_AIR * air.speed_mps**2
            row = {
                "pose": pose,
                "speed_mps": round(air.speed_mps, 2),
                "outline_m2": round(air.area_m2, 4),
                "drag_model_n": round(air.drag_n, 3),
                "drag_meas_n": round(d_meas, 3),
                "lift_model_n": round(air.lift_n, 3),
                "lift_meas_n": round(l_meas, 3),
                "drag_err": round(abs(d_meas - air.drag_n) / max(1e-9, abs(air.drag_n)), 4),
                # lift can be near zero (a tuck): its error is taken against the whole force
                "lift_err": round(abs(l_meas - air.lift_n) / max(1e-9, fm), 4),
                "cd_outline": round(air.drag_n / max(1e-9, q * air.area_m2), 3),
            }
            row["pass"] = row["drag_err"] <= 0.10 and row["lift_err"] <= 0.10
            out["aero"].append(row)
    out["aero_pass"] = all(r["pass"] for r in out["aero"])

    # (b) energy in flight and at each bounce. "passive": no flight pose, so no muscle does work:
    # the gate. "tuck" and "spread": Boop's muscles work (reported, with the spread's counted work).
    tol_j = 0.05
    for pose in ("passive", "tuck", "spread"):
        r = Rig()
        r.rw.pose_enabled = pose != "passive"
        r.launch(25.0, 35.0)
        es: list[tuple[float, float, bool]] = []
        held = False
        run_t0 = None
        while r.t < 25.0:
            if r.rw.phase == "flight":
                if run_t0 is None:
                    run_t0 = r.t
                if pose == "spread" and not held:
                    r.hold(True)
                    held = True
            r.step()
            if run_t0 is not None:
                es.append((r.t - run_t0, r.energy(), bool(r.body.touching_support)))
            if r.rw.phase == "tally":
                break
        # passive flight: airborne ticks after the pose settled (0.5 s), both ends airborne
        ups = [
            es[i][1] - es[i - 1][1]
            for i in range(1, len(es))
            if es[i][0] > 0.5 and not es[i][2] and not es[i - 1][2]
        ]
        # bounces: energy at the last airborne tick before a contact and at the first after it
        bounces = []
        i = 1
        while i < len(es):
            if es[i][2] and not es[i - 1][2] and es[i][0] > 0.5:
                e_before = es[i - 1][1]
                j = i
                while j < len(es) and es[j][2]:
                    j += 1
                if j < len(es) and j - i < 120:
                    bounces.append(round(es[j][1] / max(1e-9, e_before), 4))
                i = j
            i += 1
        out["energy"][pose] = {
            "flight_ticks": len(ups),
            "max_tick_gain_j": round(max(ups) if ups else 0.0, 4),
            "pass_flight": (max(ups) if ups else 0.0) <= tol_j,
            "bounce_e_after_over_before": bounces,
            "pass_bounce": all(b <= 1.0 for b in bounces),
            "muscle_work_j": round(r.rw.muscle_work_j, 2),
        }
    out["energy_tol_j_per_tick"] = tol_j
    out["energy_pass"] = out["energy"]["passive"]["pass_flight"] and out["energy"]["passive"]["pass_bounce"]
    out["energy_pass_with_muscles"] = all(v["pass_flight"] and v["pass_bounce"] for v in out["energy"].values())

    # (c) repeat: no input, no objects, 5 seeds
    dists = []
    for seed in (1, 2, 3, 4, 5):
        r = Rig(seed=seed)
        r.launch(20.0, 35.0)
        res = r.run_to_tally(None)
        dists.append(res["measures"]["distance_m"] if res else float("nan"))
    spread = (max(dists) - min(dists)) / max(1e-9, float(np.mean(dists)))
    out["repeat"] = {"distances_m": dists, "spread": round(spread, 4), "pass": spread <= 0.02}
    out["pass"] = out["aero_pass"] and out["energy_pass"] and out["repeat"]["pass"]
    return out


# ---------------------------------------------------------------------------
# G3: the pose
# ---------------------------------------------------------------------------


def _apex(r: Rig) -> bool:
    """Spread from the top of the arc until Boop is 0.8 m from the ground, then tuck to land."""
    return r.rw._vcom[1] < 0.0 and r.com()[1] > 0.8


def _over_fan(r: Rig) -> bool:
    c = r.com()
    for o in r.rw.objects.values():
        if o.kind == "fan" and abs(c[0] - o.x) < RW.FAN["radius"] + 0.5:
            return True
    return False


def _landing_keep(preset: int, spread: bool) -> dict[str, float]:
    """Speed kept 0.15 s after the first landing of a 20 m/s, 30 degree launch."""
    r = Rig(preset=preset)
    r.launch(20.0, 30.0)
    held = False
    v_before = None
    t_touch = None
    while r.t < 15.0:
        if r.rw.phase == "flight" and spread and not held:
            r.hold(True)
            held = True
        sp = float(np.linalg.norm(r.vcom()))
        air = not r.body.touching_support
        r.step()
        if r.rw.phase == "flight" and t_touch is None and r.body.touching_support and air and r.com()[0] > r.rw.open_x + 1.0:
            v_before = sp
            t_touch = r.t
        if t_touch is not None and r.t >= t_touch + 0.15:
            v_after = float(np.linalg.norm(r.vcom()))
            return {"v_before": round(v_before or 0.0, 3), "v_after": round(v_after, 3), "keep": round(v_after / max(1e-9, v_before or 0.0), 4)}
    return {"v_before": float("nan"), "v_after": float("nan"), "keep": float("nan")}


def g3() -> dict[str, Any]:
    out: dict[str, Any] = {"materials": {}}
    speed, angle = 25.0, 35.0
    for pid, name in PRESETS.items():
        row: dict[str, Any] = {}
        for pol_name, pol in (("tuck", None), ("spread", lambda r: True), ("apex_spread", _apex)):
            r = Rig(preset=pid)
            r.launch(speed, angle)
            res = r.run_to_tally(pol)
            row[pol_name] = res["measures"] if res else None
        d_t = row["tuck"]["distance_m"]
        d_best = max(row["spread"]["distance_m"], row["apex_spread"]["distance_m"])
        row["plain_gain"] = round(d_best / max(1e-9, d_t) - 1.0, 4)
        # Over a fan placed where the tucked flight comes down
        r0 = Rig(preset=pid)
        fan_x = r0.rw.open_x + 0.55 * d_t
        fan_rows = {}
        for pol_name, pol in (("tuck", None), ("spread_over_fan", _over_fan)):
            r = Rig(preset=pid)
            r.cmd("range_place", {"kind": "fan", "x": fan_x})
            r.launch(speed, angle)
            res = r.run_to_tally(pol)
            fan_rows[pol_name] = res["measures"] if res else None
        row["fan_x_m"] = round(fan_x - r0.rw.open_x, 2)
        row["fan"] = fan_rows
        row["fan_gain"] = round(
            fan_rows["spread_over_fan"]["distance_m"] / max(1e-9, fan_rows["tuck"]["distance_m"]) - 1.0, 4
        )
        kt = _landing_keep(pid, False)
        ks = _landing_keep(pid, True)
        row["landing_tuck"] = kt
        row["landing_spread"] = ks
        row["landing_ratio"] = round(kt["keep"] / max(1e-9, ks["keep"]), 4)
        row["pass_plain"] = row["plain_gain"] >= 0.25
        row["pass_fan"] = row["fan_gain"] >= 0.25
        row["pass_landing"] = row["landing_ratio"] >= 1.15
        out["materials"][name] = row
        print(f"  g3 {name}: plain {row['plain_gain']:+.1%} fan {row['fan_gain']:+.1%} landing x{row['landing_ratio']:.2f}", flush=True)
    mats = out["materials"].values()
    out["pass_plain"] = all(m["pass_plain"] for m in mats)
    out["pass_fan"] = all(m["pass_fan"] for m in mats)
    out["pass_landing"] = all(m["pass_landing"] for m in mats)
    out["pass"] = out["pass_plain"] and out["pass_landing"]
    return out


# ---------------------------------------------------------------------------
# G4: speed
# ---------------------------------------------------------------------------


def _speed_case(v: float, kind: str) -> dict[str, Any]:
    r = Rig()
    if kind == "floor":
        r.place((4.0, 2.5, 0.0))
        r.step(1)
        a = math.radians(45.0)
        r.set_vel((v * math.cos(a), -v * math.sin(a), 0.0))
    else:  # flight: level, high, then it falls and lands
        r.place((4.0, 6.0, 0.0))
        r.step(1)
        r.set_vel((v, 0.0, 0.0))
    max_inv = 0
    max_rad = 0.0
    nan = False
    while r.t < 20.0:
        r.step()
        pos = r.body.pos
        if not np.isfinite(pos).all():
            nan = True
            break
        if r.frame % 3 == 0:
            max_inv = max(max_inv, r.inverted())
            max_rad = max(max_rad, r.radius())
        if r.rw.phase == "tally":
            break
    # After the rest: the body's own get-up takes it back to its shape (the room does the same
    # after a hard slide). Wait for it, at most 8 s.
    t_rest = r.t
    while not nan and r.t < t_rest + 8.0:
        r.step(15)
        if r.volume_ratio() >= 0.97 and r.inverted() == 0:
            break
    vol = r.volume_ratio() if not nan else float("nan")
    inv_end = r.inverted() if not nan else -1
    res = {
        "speed_mps": v,
        "kind": kind,
        "nan": nan,
        "rollbacks": r.rollbacks,
        "max_inverted_tets": max_inv,
        "inverted_after_rest": inv_end,
        "max_radius_m": round(max_rad, 3),
        "volume_after_rest": round(vol, 4),
        "get_up_s": round(r.t - t_rest, 2) if not nan else None,
        "max_split": r.rw.max_split,
    }
    res["pass"] = (not nan) and r.rollbacks == 0 and inv_end == 0 and vol >= 0.97 and max_rad < 0.8
    return res


def g4() -> dict[str, Any]:
    rows = []
    best = 0.0
    for v in (30.0, 40.0, 45.0, 50.0, 60.0):
        both = [_speed_case(v, "flight"), _speed_case(v, "floor")]
        rows.extend(both)
        ok = all(b["pass"] for b in both)
        print(f"  g4 {v:.0f} m/s: {'pass' if ok else 'FAIL'} {[(b['kind'], b['volume_after_rest'], b['max_inverted_tets'], b['inverted_after_rest']) for b in both]}", flush=True)
        if ok and v > best:
            best = v
    return {"rows": rows, "highest_passing_mps": best, "pass": best >= 40.0}


# ---------------------------------------------------------------------------
# G7: tick cost
# ---------------------------------------------------------------------------


def _median(xs: list[float]) -> float:
    return float(np.median(np.asarray(xs))) if xs else float("nan")


def g7() -> dict[str, Any]:
    out: dict[str, Any] = {}
    # (a) the same idle scene, Range on and off, in alternating blocks
    a, b = Rig(range_on=False), Rig(range_on=True)
    a.step(60)
    b.step(60)
    a.tick_ms.clear()
    b.tick_ms.clear()
    for _ in range(6):
        a.step(50)
        b.step(50)
    out["idle_room_ms"] = round(_median(a.tick_ms), 4)
    out["idle_range_ms"] = round(_median(b.tick_ms), 4)
    out["idle_ratio"] = round(out["idle_range_ms"] / out["idle_room_ms"], 4)
    # (b) the same 15 m/s launch, 4 s: the room (walls) against the Range (flight)
    rows = {}
    for name, on in (("room", False), ("range", True)):
        ms: list[float] = []
        for rep in range(3):
            r = Rig(range_on=on, seed=1 + rep)
            r.launch(15.0, 35.0)
            r.step(240)
            ms.extend(r.tick_ms)
        rows[name] = {"median_ms": round(_median(ms), 4), "mean_ms": round(float(np.mean(ms)), 4), "p95_ms": round(float(np.percentile(ms, 95)), 4)}
    out["launch"] = rows
    out["launch_ratio_median"] = round(rows["range"]["median_ms"] / rows["room"]["median_ms"], 4)
    out["launch_ratio_mean"] = round(rows["range"]["mean_ms"] / rows["room"]["mean_ms"], 4)
    # (c) a flight at 10 m against one at 1 km (zero gravity, the same speed, alternating blocks)
    near, far = Rig(gravity="zero"), Rig(gravity="zero")
    near.place((near.rw.open_x + 10.0, 5.0, 0.0), (15.0, 0.0, 0.0))
    far.place((far.rw.open_x + 1000.0, 5.0, 0.0), (15.0, 0.0, 0.0))
    near.step(10)
    far.step(10)
    near.tick_ms.clear()
    far.tick_ms.clear()
    for _ in range(6):
        near.step(30)
        far.step(30)
    out["flight_10m_ms"] = round(_median(near.tick_ms), 4)
    out["flight_1km_ms"] = round(_median(far.tick_ms), 4)
    out["far_over_near"] = round(out["flight_1km_ms"] / out["flight_10m_ms"], 4)
    out["pass_idle"] = out["idle_ratio"] <= 1.05
    out["pass_launch"] = out["launch_ratio_median"] <= 1.05
    out["pass_far"] = out["far_over_near"] <= 1.05
    out["pass"] = out["pass_idle"] and out["pass_launch"] and out["pass_far"]
    return out


# ---------------------------------------------------------------------------
# Precision far from the origin
# ---------------------------------------------------------------------------


def prec() -> dict[str, Any]:
    rows = []
    for km in (0.0, 1.0, 2.0, 5.0, 10.0):
        r = Rig()
        x = r.rw.open_x + 2.0 + 1000.0 * km
        r.place((x, 0.0, 0.0))
        r.step(60)
        c0 = r.com()
        r.step(60)
        c1 = r.com()
        vmax = float(np.sqrt(np.einsum("ij,ij->i", r.body.vel, r.body.vel).max()))
        rows.append({"km": km, "drift_mm_per_s": round(float(np.linalg.norm(c1 - c0)) * 1e3, 3), "max_vertex_speed_mps": round(vmax, 4), "volume": round(r.volume_ratio(), 4)})
    return {"rows": rows}


GATES = {"g2": g2, "g3": g3, "g4": g4, "g7": g7, "prec": prec}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(GATES))
    ap.add_argument("--out", default=str(REPO_ROOT / "out" / "range_measure.json"))
    args = ap.parse_args()
    report: dict[str, Any] = {}
    outp = Path(args.out)
    if outp.exists():
        try:
            report = json.loads(outp.read_text(encoding="utf-8"))
        except ValueError:
            report = {}
    for name in [s.strip() for s in args.only.split(",") if s.strip()]:
        t0 = time.perf_counter()
        print(f"{name} ...", flush=True)
        report[name] = GATES[name]()
        report[name]["seconds"] = round(time.perf_counter() - t0, 1)
        summary = {k: v for k, v in report[name].items() if k.startswith("pass") or k in ("highest_passing_mps", "idle_ratio", "launch_ratio_median", "far_over_near")}
        print(f"{name}: {json.dumps(summary)}", flush=True)
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"report: {outp}")


if __name__ == "__main__":
    main()
