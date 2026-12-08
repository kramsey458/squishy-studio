"""Measure the player's size and strength in the play room (CPU stand-in).

The owner (2026-12-07): "i want some ability to scale/control the size and
magnitude of forces for like fans. i now ball can control force but size would
be nice". The room has no felt caps (docs/MVP.md): the limits of size and power
are safety limits. This script finds what the stand-in survives:

- props: each prop at each size (a marble to a boulder) thrown at 30 to 400 m/s
  into Boop, in each material;
- fans: a fan under Boop at each size and power (a breeze to a storm), 4 s on,
  then the fan goes and Boop must come back;
- pads: Boop dropped on a pad at each power (a dead pad to a launcher).

A run passes with the rules of tests/server/measure_absurd.py: no NaN, no
tunnel (a prop) and no body out of the room, the volume back to 0.9 of rest in
time, no tet inverted for more than 3 s, no skin edge over 30 times its rest
length. A fan or a pad run also records what the player sees: the height of
Boop's centre (a storm pins him to the ceiling) and his top speed.

Usage:
    python tests/server/measure_room_tune.py                  # the full grid, JSON report
    python tests/server/measure_room_tune.py --part fans --materials 2
    python tests/server/measure_room_tune.py --fan-powers 60,120 --fan-sizes 6

These numbers are of the CPU stand-in, not of the real solver.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import server.prop_throw as ptm  # noqa: E402
import server.room_build as rbm  # noqa: E402
from measure_absurd import (  # noqa: E402
    EDGE_STRETCH_MAX,
    INSIDE_RUN_TUNNEL,
    MATERIALS,
    STUCK_S,
    TAG_MASK,
    Run,
    _inside_room,
    volume_back_max_s,
    winding_number,
)
from measure_charged_throw import KIND_NAMES, Rig, _nobusy, segment_crosses_surface  # noqa: E402
from server.protocol import PARTY_SOFT_TAG, prop_party  # noqa: E402

# The grid of the chosen limits (server/prop_throw.py, server/room_build.py). Use
# --unlimited with larger values to find where the stand-in breaks.
PROP_SIZES = (0.25, 1.0, 2.0, 3.0, 4.0)
PROP_SPEEDS = (30.0, 120.0, 400.0)
FAN_SIZES = (0.5, 1.0, 3.0, 6.0)
FAN_POWERS = (0.05, 1.0, 10.0, 60.0, 150.0)
PAD_POWERS = (0.1, 1.0, 2.0, 4.0)
FOLLOW_S = 8.0
FAN_ON_S = 4.0
PAD_ON_S = 3.0


def _cmd(rig: Rig, name: str, args: dict[str, Any]) -> Any:
    return rig.tb.apply_command(name, args, frame=rig.frame, busy_cb=_nobusy)


def _fresh(rig: Rig, settle: int) -> None:
    """A reset with no pieces (a reset keeps the room's pieces)."""
    _cmd(rig, "clear_pieces", {})
    rig.reset(settle=settle)


def _pass(res: dict[str, Any], preset: int) -> bool:
    return bool(
        not res.get("tunnel")
        and not res["nan"]
        and not res.get("prop_nan")
        and res["vol_back_s"] is not None
        and res["vol_back_s"] <= volume_back_max_s(preset)
        and res["inverted_longest_s"] <= STUCK_S
        and res["edge_stretch_max"] <= EDGE_STRETCH_MAX
    )


def throw_sized(rig: Rig, kind: int, size: float, speed: float, preset: int, follow_s: float) -> dict[str, Any]:
    """A prop of ``size`` thrown at ``speed`` from the left wall at Boop's centre."""
    _fresh(rig, 30)
    tb = rig.tb
    b = tb._bodies[0]
    com = b.pos.mean(axis=0).astype(np.float64)
    lo = np.asarray(tb._room_min, dtype=np.float64)
    start = np.array([lo[0] + 0.05, com[1], com[2]])
    d = com - start
    vel = d / np.linalg.norm(d) * speed
    rb0 = tb._rollback_count
    out = _cmd(rig, "throw_prop", {"kind": kind, "pos": start.tolist(), "vel": vel.tolist(), "size": size})
    if not out.ok:
        return {"ok": False, "why": out.error}
    pid = int(out.result["prop"])
    ps = tb._props[pid]
    r = float(ps.bounding_radius()) if ps.shape == "sphere" else float(min(ps.size))
    pp = prop_party(pid)
    run = Run(rig)
    tris = rig.asset.surf_tris.astype(np.int64)
    hit = None
    crossed = 0
    inside_run = 0
    inside_run_max = 0
    out_of_room = 0
    prop_nan = False
    f0 = rig.frame
    for k in range(int(round(follow_s * 60))):
        p_prev = ps.pos.astype(np.float64).copy()
        surf_prev = rig.surface()
        n_c0 = len(rig.contacts)
        run.tick((k + 1) / 60.0)
        if run.nan or pid not in tb._props:
            break
        if not (np.isfinite(ps.pos).all() and np.isfinite(ps.vel).all()):
            prop_nan = True
            break
        p_now = ps.pos.astype(np.float64)
        touched = any(pb == pp and (pa & TAG_MASK) == PARTY_SOFT_TAG for _f, pa, pb, _p, _i in rig.contacts[n_c0:])
        if touched and hit is None:
            hit = rig.frame - f0
        if hit is None and not touched and segment_crosses_surface(p_prev, p_now, surf_prev, tris):
            crossed += 1
        # A small prop inside Boop (its centre in the closed surface) for 3 ticks is a tunnel. A
        # prop larger than Boop holds him inside its own outline: only the small ones count.
        if r < 0.12 and k < 120 and winding_number(p_now, rig.surface(), tris) > 0.5:
            inside_run += 1
            inside_run_max = max(inside_run_max, inside_run)
        else:
            inside_run = 0
        if not _inside_room(tb, p_now, r):
            out_of_room += 1
    res: dict[str, Any] = {
        "ok": True,
        "part": "prop",
        "kind": KIND_NAMES[kind],
        "size": size,
        "size_got": float(out.result.get("size", 1.0)),
        "radius_m": round(r, 4),
        "mass_kg": round(float(ps.mass), 2),
        "speed": speed,
        "hit_tick": hit,
        "crossed_with_no_contact": crossed,
        "inside_run_max": inside_run_max,
        "out_of_room_ticks": out_of_room,
        "prop_nan": prop_nan,
        "rollbacks": tb._rollback_count - rb0,
    }
    res.update(run.summary())
    res["tunnel"] = bool(crossed or inside_run_max >= INSIDE_RUN_TUNNEL or out_of_room or hit is None)
    res["pass"] = _pass(res, preset)
    _cmd(rig, "clear_props", {})
    return res


def _boop_out_of_room(tb: Any) -> bool:
    b = tb._bodies[0]
    lo = np.asarray(tb._room_min) - 0.02
    hi = np.asarray(tb._room_max) + 0.02
    return bool(np.any(b.pos < lo) or np.any(b.pos > hi))


def fan_run(rig: Rig, size: float, power: float, preset: int, follow_s: float) -> dict[str, Any]:
    """A fan on the floor under Boop blows up for FAN_ON_S, then goes. Boop must come back."""
    _fresh(rig, 10)
    tb = rig.tb
    r_fan = rbm.KINDS["fan"]["r"] * size
    out = _cmd(rig, "place_piece", {"kind": "fan", "pos": [0.0, r_fan + 0.01], "angle": 0.0, "size": size, "power": power})
    if not out.ok:
        return {"ok": False, "why": out.error}
    _cmd(rig, "test_place", {"body": 0, "pos": [0.0, 2.0 * r_fan + 0.05, 0.0], "rest": True})
    pid = int(out.result["id"])
    pc = tb._build.space.pieces[pid]
    rb0 = tb._rollback_count
    run = Run(rig)
    ys: list[float] = []
    peak_core = 0.0
    out_of_room = 0
    ceiling = float(tb._room_max[1])
    n_on = int(round(FAN_ON_S * 60))
    for k in range(int(round((FAN_ON_S + follow_s) * 60))):
        if k == n_on:
            _cmd(rig, "remove_piece", {"id": pid})
            run = _restart_run(run, rig)
        run.tick(max(0.0, (k + 1 - n_on)) / 60.0)
        if run.nan:
            break
        c = tb._bodies[0].cluster_centers[1]
        if k < n_on:
            ys.append(float(c[1]))
            peak_core = max(peak_core, float(tb._bodies[0].core_speed))
        if _boop_out_of_room(tb):
            out_of_room += 1
    tail = ys[-60:] if ys else [0.0]
    res: dict[str, Any] = {
        "ok": True,
        "part": "fan",
        "size": size,
        "power": power,
        "power_got": pc.power,
        "reach_m": round(pc.reach, 3),
        "centre_y_last_s_mean": round(float(np.mean(tail)), 3),
        "centre_y_max": round(max(ys) if ys else 0.0, 3),
        "ceiling_m": round(ceiling, 3),
        "pinned_to_ceiling": bool(np.mean(tail) > ceiling - 0.3),
        "peak_core_ms_on": round(peak_core, 2),
        "rollbacks": tb._rollback_count - rb0,
        "out_of_room_ticks": out_of_room,
    }
    res.update({f"after_{k}": v for k, v in run.summary().items()})
    res["nan"] = run.nan
    for k in ("vol_back_s", "inverted_longest_s", "edge_stretch_max"):
        res[k] = res[f"after_{k}"]
    res["tunnel"] = bool(out_of_room)
    res["pass"] = _pass(res, preset)
    return res


def _restart_run(old: Run, rig: Rig) -> Run:
    """Keep the worst numbers of the fan's time, and measure the recovery from now on."""
    new = Run(rig)
    new.nan = old.nan
    new.edge_max = old.edge_max
    new.inv_longest = old.inv_longest
    new.inv_run = old.inv_run.copy()
    new.inv_max = old.inv_max
    return new


def pad_run(rig: Rig, power: float, preset: int, follow_s: float) -> dict[str, Any]:
    """Boop falls from 0.6 m onto a level pad of the power, and bounces for PAD_ON_S.

    Then the pad goes and Boop must come back. A strong pad in a low room bounces him
    between the pad and the ceiling for as long as it is there, so the recovery is
    measured after the pad goes. The worst numbers of the bounce time are kept.
    """
    _fresh(rig, 10)
    tb = rig.tb
    out = _cmd(rig, "place_piece", {"kind": "pad", "pos": [0.0, 0.06], "angle": 0.0, "length": 1.2, "power": power})
    if not out.ok:
        return {"ok": False, "why": out.error}
    _cmd(rig, "test_place", {"body": 0, "pos": [0.0, 0.6, 0.0], "rest": True})
    pid = int(out.result["id"])
    rb0 = tb._rollback_count
    run = Run(rig)
    peak_core = 0.0
    y_max = 0.0
    out_of_room = 0
    n_on = int(round(PAD_ON_S * 60))
    for k in range(int(round((PAD_ON_S + follow_s) * 60))):
        if k == n_on:
            _cmd(rig, "remove_piece", {"id": pid})
            run = _restart_run(run, rig)
        run.tick(max(0.0, (k + 1 - n_on)) / 60.0)
        if run.nan:
            break
        b = tb._bodies[0]
        peak_core = max(peak_core, float(b.core_speed))
        y_max = max(y_max, float(b.cluster_centers[1][1]))
        if _boop_out_of_room(tb):
            out_of_room += 1
    res: dict[str, Any] = {
        "ok": True,
        "part": "pad",
        "power": power,
        "peak_core_ms": round(peak_core, 2),
        "centre_y_max": round(y_max, 3),
        "rollbacks": tb._rollback_count - rb0,
        "out_of_room_ticks": out_of_room,
    }
    res.update(run.summary())
    res["tunnel"] = bool(out_of_room)
    res["pass"] = _pass(res, preset)
    return res


def _floats(text: str) -> list[float]:
    return [float(v) for v in text.split(",") if v.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--part", choices=("all", "props", "fans", "pads"), default="all")
    ap.add_argument("--materials", default="2,0,1,3", help="preset ids")
    ap.add_argument("--kinds", default="0,1,2")
    ap.add_argument("--prop-sizes", default=",".join(str(v) for v in PROP_SIZES))
    ap.add_argument("--prop-speeds", default=",".join(str(v) for v in PROP_SPEEDS))
    ap.add_argument("--fan-sizes", default=",".join(str(v) for v in FAN_SIZES))
    ap.add_argument("--fan-powers", default=",".join(str(v) for v in FAN_POWERS))
    ap.add_argument("--pad-powers", default=",".join(str(v) for v in PAD_POWERS))
    ap.add_argument("--follow", type=float, default=FOLLOW_S)
    ap.add_argument("--unlimited", action="store_true", help="lift the safety limits of size and power (to find the break)")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    if args.unlimited:
        rbm.SIZE_MAX = 100.0
        rbm.POWER_RANGE["fan"] = (0.001, 10000.0)
        rbm.POWER_RANGE["pad"] = (0.001, 10000.0)
        ptm.PROP_SIZE_MAX_BY_KIND.update({k: 100.0 for k in ptm.PROP_SIZE_MAX_BY_KIND})
        ptm.PROP_SIZE_MAX = 100.0
    names = dict(MATERIALS)
    results: list[dict[str, Any]] = []
    t0 = time.perf_counter()
    for preset in (int(v) for v in args.materials.split(",") if v.strip()):
        rig = Rig("default", preset=preset)
        if args.part in ("all", "props"):
            for kind in (int(v) for v in args.kinds.split(",")):
                for size in _floats(args.prop_sizes):
                    for speed in _floats(args.prop_speeds):
                        r = throw_sized(rig, kind, size, speed, preset, args.follow)
                        r["material"] = names.get(preset, str(preset))
                        results.append(r)
                        print(json.dumps({k: r.get(k) for k in ("part", "material", "kind", "size", "speed", "pass", "tunnel", "nan", "vol_back_s", "inverted_longest_s", "edge_stretch_max")}), flush=True)
        if args.part in ("all", "fans"):
            for size in _floats(args.fan_sizes):
                for power in _floats(args.fan_powers):
                    r = fan_run(rig, size, power, preset, args.follow)
                    r["material"] = names.get(preset, str(preset))
                    results.append(r)
                    print(json.dumps({k: r.get(k) for k in ("part", "material", "size", "power", "pass", "pinned_to_ceiling", "centre_y_last_s_mean", "peak_core_ms_on", "vol_back_s", "inverted_longest_s", "edge_stretch_max", "nan")}), flush=True)
        if args.part in ("all", "pads"):
            for power in _floats(args.pad_powers):
                r = pad_run(rig, power, preset, args.follow)
                r["material"] = names.get(preset, str(preset))
                results.append(r)
                print(json.dumps({k: r.get(k) for k in ("part", "material", "power", "pass", "peak_core_ms", "centre_y_max", "vol_back_s", "inverted_longest_s", "edge_stretch_max", "nan")}), flush=True)
    summary = {
        "runs": len(results),
        "passed": sum(1 for r in results if r.get("pass")),
        "seconds": round(time.perf_counter() - t0, 1),
        "failed": [
            {k: r.get(k) for k in ("part", "material", "kind", "size", "speed", "power")} for r in results if not r.get("pass")
        ],
    }
    report = {"summary": summary, "results": results}
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
