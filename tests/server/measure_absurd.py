"""Measure absurd speeds in the play room (CPU stand-in).

The owner (2026-12-07): no felt caps in the play room, "the absurdity is the
fun". One internal safety limit stays (``server/limits.py``). This script sets
it: it slings each prop at 30, 60, 120 and 250 m/s and faster into Boop and
into a wall, in each material, and it flings Boop into a wall. For each run it
records, as measured:

- tunnelling: the prop's centre inside Boop at the end of a tick, a path that
  crosses Boop's surface with no contact, or the prop outside the room;
- NaN or inf in Boop or the prop;
- health rollbacks;
- Boop's volume: the lowest ratio to rest, the seconds after the throw until
  it is back to 0.9 of rest, and the ratio at the end;
- inverted tets (a body left inside out): a tet counts when its signed volume
  is below -5 % of its rest volume. A tet pressed flat on the floor (volume
  about 0, measured: the sole under a planted foot) is "flat", not inverted.
  The run records the most at once, the count at the end, and the longest time
  that one tet stays inverted with no break;
- the longest skin edge, as a ratio to its rest length (a body thrown apart
  into spikes has edges many times their rest length);
- the tick time (ms) after the throw.

Usage:
    python tests/server/measure_absurd.py                       # the full grid, JSON report
    python tests/server/measure_absurd.py --speeds 30,250 --materials 2 --kinds 2
    python tests/server/measure_absurd.py --safety 3000 --speeds 600,1000,2000,3000

``--safety`` raises the safety limit in this process only, to find the speed
at which the stand-in breaks. These numbers are of the CPU stand-in, not of
the real solver.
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
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import server.limits as limits_mod  # noqa: E402
import server.prop_throw as prop_throw_mod  # noqa: E402
import server.toy_backend as toy_backend_mod  # noqa: E402
from measure_charged_throw import KIND_NAMES, Rig, _nobusy, segment_crosses_surface  # noqa: E402
from server.protocol import PARTY_PLANE_TAG, PARTY_SOFT_TAG, prop_party  # noqa: E402
from server.toy_backend import _tet_signed_volumes  # noqa: E402

MATERIALS: tuple[tuple[int, str], ...] = ((2, "Rubber"), (0, "Jelly"), (1, "Gummy"), (3, "Dough"))
SPEEDS: tuple[float, ...] = (30.0, 60.0, 120.0, 250.0, 400.0)
TARGETS: tuple[str, ...] = ("boop", "wall")
VOLUME_BACK = 0.9
# The volume is back to 0.9 of rest this many seconds after the throw: 3 s plus
# 2.5 times the material's shape recovery time (recover_tau_s). The slow
# materials keep a dent by design. The old code at its own 15 m/s cap needs up
# to 5.9 s in Dough and 4.1 s in Gummy (measured with this script on eecbc1a).
VOLUME_BACK_BASE_S = 3.0
VOLUME_BACK_TAU_MUL = 2.5


def volume_back_max_s(preset: int) -> float:
    """Seconds allowed until Boop's volume is back to 0.9 of rest, by material."""
    tau = float(toy_backend_mod._PRESET_PARAMS[preset]["recover_tau_s"])
    return round(VOLUME_BACK_BASE_S + VOLUME_BACK_TAU_MUL * tau, 3)
# The stand-in inverts some tets in a hard hit and in a get-up even at a 6 m/s
# launch with the old code (measured), and its shape recovery clears them. A
# tet is inverted below this ratio of its rest volume. Above it and below
# +FLAT_REL it is flat (the sole on the floor: all four corners at y = 0).
INVERTED_REL = -0.05
FLAT_REL = 0.05
# A body left inside out: one tet inverted for longer than this, with no break.
STUCK_S = 3.0
# A body thrown apart into spikes: a skin edge longer than this many times its
# rest length. The old code reaches about 21 at its own top speeds (a 30 m/s
# fling of Jelly into a wall; measured with tests/server/splat probes).
EDGE_STRETCH_MAX = 30.0
FOLLOW_S = 8.0
TAG_MASK = 0xF0000000
# The prop's centre inside Boop for this many ticks in a row is a pass-through.
# One tick inside is Boop folding over the prop as it rebounds from a wall
# (measured: a crate at 120 m/s in Rubber), and is recorded, not failed.
INSIDE_RUN_TUNNEL = 3


def set_safety(speed: float) -> None:
    """Set the safety limit in this process (every module that reads it)."""
    for mod in (limits_mod, prop_throw_mod, toy_backend_mod):
        if hasattr(mod, "SAFETY_SPEED_MS"):
            mod.SAFETY_SPEED_MS = float(speed)
    prop_throw_mod.CHARGED_THROW["speed_cap"] = float(speed)


def winding_number(p: np.ndarray, verts: np.ndarray, tris: np.ndarray) -> float:
    """Generalised winding number of the closed surface at ``p`` (about 1 inside, 0 outside)."""
    a = verts[tris[:, 0]] - p
    b = verts[tris[:, 1]] - p
    c = verts[tris[:, 2]] - p
    la = np.linalg.norm(a, axis=1)
    lb = np.linalg.norm(b, axis=1)
    lc = np.linalg.norm(c, axis=1)
    det = np.einsum("ij,ij->i", a, np.cross(b, c))
    den = la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la + np.einsum("ij,ij->i", c, a) * lb
    return float(np.sum(np.arctan2(det, den)) / (2.0 * math.pi))


class Run:
    """Boop's state through one run: volume, inverted tets, NaN, tick time."""

    def __init__(self, rig: Rig) -> None:
        self.rig = rig
        self.asset = rig.asset
        self.rest_vols = _tet_signed_volumes(self.asset.tet_verts, self.asset.tets).astype(np.float64)
        self.inv_run = np.zeros(len(self.rest_vols), dtype=np.int32)
        tris = self.asset.surf_tris.astype(np.int64)
        self.edges = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
        rest_s = self.asset.tet_verts[self.asset.surf_vert_ids].astype(np.float64)
        self.edge_rest = np.linalg.norm(rest_s[self.edges[:, 0]] - rest_s[self.edges[:, 1]], axis=1)
        self.edge_max = 0.0
        self.inv_longest = 0
        self.flat_end = 0
        self.vol_min = 1.0
        self.vol_end = 1.0
        self.back_s: float | None = None
        self.dipped = False
        self.inv_max = 0
        self.inv_end = 0
        self.inv_clear_s: float | None = 0.0
        self.nan = False
        self.tick_ms: list[float] = []
        self.peak_core = 0.0

    def tick(self, t_s: float) -> None:
        tb = self.rig.tb
        t0 = time.perf_counter()
        self.rig.step(1)
        self.tick_ms.append((time.perf_counter() - t0) * 1000.0)
        b = tb._bodies[0]
        if not (np.isfinite(b.pos).all() and np.isfinite(b.vel).all()):
            self.nan = True
            return
        vols = _tet_signed_volumes(b.pos, self.asset.tets)
        ratio = float(vols.sum()) / float(self.asset.rest_volume)
        rel = vols.astype(np.float64) / self.rest_vols
        inv_mask = rel < INVERTED_REL
        inv = int(np.count_nonzero(inv_mask))
        self.inv_run = np.where(inv_mask, self.inv_run + 1, 0).astype(np.int32)
        self.inv_longest = max(self.inv_longest, int(self.inv_run.max()))
        self.inv_max = max(self.inv_max, inv)
        self.inv_end = inv
        self.flat_end = int(np.count_nonzero(np.abs(rel) <= FLAT_REL))
        s = b.pos[self.asset.surf_vert_ids].astype(np.float64)
        e_len = np.linalg.norm(s[self.edges[:, 0]] - s[self.edges[:, 1]], axis=1) / self.edge_rest
        self.edge_max = max(self.edge_max, float(e_len.max()))
        if inv:
            self.inv_clear_s = None
        elif self.inv_clear_s is None:
            self.inv_clear_s = round(t_s, 3)
        self.vol_min = min(self.vol_min, ratio)
        self.vol_end = ratio
        self.peak_core = max(self.peak_core, float(b.core_speed))
        if ratio < VOLUME_BACK:
            self.dipped = True
            self.back_s = None
        elif self.back_s is None:
            self.back_s = round(t_s, 3)

    def summary(self) -> dict[str, Any]:
        ms = np.asarray(self.tick_ms[:60] or [0.0])
        tail = np.asarray(self.tick_ms[-60:] or [0.0])
        return {
            "nan": self.nan,
            "vol_min": round(self.vol_min, 3),
            "vol_end": round(self.vol_end, 3),
            # seconds after the throw until the volume stays at 0.9 of rest or more (0 if it never dipped)
            "vol_back_s": (0.0 if not self.dipped else self.back_s),
            "inverted_max": self.inv_max,
            "inverted_end": self.inv_end,
            # seconds after the throw from which no tet stays inverted (None: some at the end)
            "inverted_clear_s": self.inv_clear_s,
            # the longest time one tet stayed inverted with no break, s
            "inverted_longest_s": round(self.inv_longest / 60.0, 3),
            "flat_end": self.flat_end,
            # the longest skin edge in the run, as a ratio to its rest length
            "edge_stretch_max": round(self.edge_max, 2),
            "peak_core_ms": round(self.peak_core, 2),
            "tick_ms_first_s_mean": round(float(ms.mean()), 2),
            "tick_ms_first_s_max": round(float(ms.max()), 2),
            "tick_ms_last_s_mean": round(float(tail.mean()), 2),
        }


def _inside_room(tb: Any, p: np.ndarray, r: float, tol: float = 0.01) -> bool:
    lo = np.asarray(tb._room_min, dtype=np.float64) + r - tol
    hi = np.asarray(tb._room_max, dtype=np.float64) - r + tol
    return bool(np.all(p >= lo) and np.all(p <= hi))


def sling(rig: Rig, kind: int, speed: float, target: str, follow_s: float, preset: int) -> dict[str, Any]:
    """Throw prop ``kind`` at ``speed`` into Boop or the right wall, and follow it."""
    rig.reset(settle=30)
    tb = rig.tb
    b = tb._bodies[0]
    com = b.pos.mean(axis=0).astype(np.float64)
    lo = np.asarray(tb._room_min, dtype=np.float64)
    hi = np.asarray(tb._room_max, dtype=np.float64)
    if target == "boop":
        start = np.array([lo[0] + 0.2, com[1], com[2]])
        aim = com
    else:
        top = float(b.pos[:, 1].max())
        y = min(hi[1] - 0.2, top + 0.25)
        start = np.array([com[0] + 0.3, y, com[2]])
        aim = np.array([hi[0], y, com[2]])
    d = aim - start
    d /= np.linalg.norm(d)
    vel = d * speed
    rb0 = tb._rollback_count
    out = tb.apply_command(
        "throw_prop", {"kind": kind, "pos": start.tolist(), "vel": vel.tolist()}, frame=rig.frame, busy_cb=_nobusy
    )
    if not out.ok:
        return {"ok": False, "why": out.error}
    pid = int(tb._throw.last_throw["prop"])
    ps = tb._props[pid]
    r = float(ps.bounding_radius()) if ps.shape == "sphere" else float(min(ps.size))
    launch = float(np.linalg.norm(ps.vel))
    pp = prop_party(pid)
    run = Run(rig)
    tris = rig.asset.surf_tris.astype(np.int64)
    hit_boop_frame: int | None = None
    hit_wall_frame: int | None = None
    crossed_no_contact = 0
    inside_ticks = 0
    inside_run = 0
    inside_run_max = 0
    out_of_room = 0
    prop_nan = False
    f0 = rig.frame
    n_ticks = int(round(follow_s * 60))
    for k in range(n_ticks):
        p_prev = ps.pos.astype(np.float64).copy()
        surf_prev = rig.surface()
        n_c0 = len(rig.contacts)
        run.tick((k + 1) / 60.0)
        if run.nan:
            break
        if pid not in tb._props:
            break
        p_now = ps.pos.astype(np.float64)
        if not (np.isfinite(ps.pos).all() and np.isfinite(ps.vel).all()):
            prop_nan = True
            break
        boop_contact = False
        for _fr, pa, pb, _pos, _imp in rig.contacts[n_c0:]:
            if pb == pp and (pa & TAG_MASK) == PARTY_SOFT_TAG:
                boop_contact = True
            if pa == pp and (pb & TAG_MASK) == PARTY_PLANE_TAG and hit_wall_frame is None:
                hit_wall_frame = rig.frame - f0
        if boop_contact and hit_boop_frame is None:
            hit_boop_frame = rig.frame - f0
        if hit_boop_frame is None and not boop_contact and segment_crosses_surface(p_prev, p_now, surf_prev, tris):
            crossed_no_contact += 1
        if k < 120 and winding_number(p_now, rig.surface(), tris) > 0.5:
            inside_ticks += 1
            inside_run += 1
            inside_run_max = max(inside_run_max, inside_run)
        else:
            inside_run = 0
        if not _inside_room(tb, p_now, r):
            out_of_room += 1
    res: dict[str, Any] = {
        "ok": True,
        "kind": KIND_NAMES[kind],
        "target": target,
        "speed_asked": speed,
        "launch_ms": round(launch, 2),
        "hit_boop_tick": hit_boop_frame,
        "hit_wall_tick": hit_wall_frame,
        "crossed_with_no_contact": crossed_no_contact,
        "prop_inside_boop_ticks": inside_ticks,
        "prop_inside_boop_run_max": inside_run_max,
        "prop_out_of_room_ticks": out_of_room,
        "prop_nan": prop_nan,
        "rollbacks": tb._rollback_count - rb0,
    }
    res.update(run.summary())
    res["tunnel"] = bool(crossed_no_contact or inside_run_max >= INSIDE_RUN_TUNNEL or out_of_room)
    if target == "boop" and hit_boop_frame is None and not res["nan"]:
        res["tunnel"] = True
        res["why"] = "no contact with Boop"
    res["pass"] = bool(
        not res["tunnel"]
        and not res["nan"]
        and not prop_nan
        and res["vol_back_s"] is not None
        and res["vol_back_s"] <= volume_back_max_s(preset)
        and res["inverted_longest_s"] <= STUCK_S
        and res["edge_stretch_max"] <= EDGE_STRETCH_MAX
    )
    tb.apply_command("clear_props", {}, frame=rig.frame, busy_cb=_nobusy)
    return res


def fling_boop(rig: Rig, speed: float, follow_s: float, preset: int) -> dict[str, Any]:
    """Launch Boop at ``speed`` into the right wall (the hand's fling takes the same path)."""
    rig.reset(settle=30)
    tb = rig.tb
    rb0 = tb._rollback_count
    out = tb.apply_command("test_launch", {"body": 0, "vel": [speed, 0.0, 0.0]}, frame=rig.frame, busy_cb=_nobusy)
    if not out.ok:
        return {"ok": False, "why": out.error}
    run = Run(rig)
    out_of_room = 0
    for k in range(int(round(follow_s * 60))):
        run.tick((k + 1) / 60.0)
        if run.nan:
            break
        b = tb._bodies[0]
        lo = np.asarray(tb._room_min) - 0.02
        hi = np.asarray(tb._room_max) + 0.02
        if np.any(b.pos < lo) or np.any(b.pos > hi):
            out_of_room += 1
    res: dict[str, Any] = {
        "ok": True,
        "kind": "boop",
        "target": "wall",
        "speed_asked": speed,
        "rollbacks": tb._rollback_count - rb0,
        "boop_out_of_room_ticks": out_of_room,
    }
    res.update(run.summary())
    res["tunnel"] = bool(out_of_room)
    res["pass"] = bool(
        not res["tunnel"]
        and not res["nan"]
        and res["vol_back_s"] is not None
        and res["vol_back_s"] <= volume_back_max_s(preset)
        and res["inverted_longest_s"] <= STUCK_S
        and res["edge_stretch_max"] <= EDGE_STRETCH_MAX
    )
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--speeds", default=",".join(str(int(s)) for s in SPEEDS))
    ap.add_argument("--materials", default=",".join(str(m) for m, _ in MATERIALS))
    ap.add_argument("--kinds", default="0,1,2")
    ap.add_argument("--targets", default=",".join(TARGETS))
    ap.add_argument("--boop", action="store_true", help="also fling Boop into a wall")
    ap.add_argument("--no-props", action="store_true")
    ap.add_argument("--follow", type=float, default=FOLLOW_S, help="seconds to follow each run")
    ap.add_argument("--safety", type=float, default=None, help="raise the safety limit (m/s) in this process")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if args.safety is not None:
        set_safety(args.safety)
    speeds = [float(s) for s in args.speeds.split(",") if s]
    mats = [int(m) for m in args.materials.split(",") if m]
    kinds = [int(k) for k in args.kinds.split(",") if k]
    targets = [t for t in args.targets.split(",") if t]
    names = dict(MATERIALS)
    rows: list[dict[str, Any]] = []
    t_all = time.perf_counter()
    for preset in mats:
        rig = Rig("default", preset=preset)
        rig.step(20)
        if not args.no_props:
            for kind in kinds:
                for target in targets:
                    for sp in speeds:
                        res = sling(rig, kind, sp, target, args.follow, preset)
                        res["material"] = names.get(preset, str(preset))
                        rows.append(res)
                        print(json.dumps(res), flush=True)
        if args.boop:
            for sp in speeds:
                res = fling_boop(rig, sp, args.follow, preset)
                res["material"] = names.get(preset, str(preset))
                rows.append(res)
                print(json.dumps(res), flush=True)
    fails = [r for r in rows if not r.get("pass")]
    report = {
        "safety_speed_ms": limits_mod.SAFETY_SPEED_MS,
        "runs": len(rows),
        "passed": len(rows) - len(fails),
        "failed": [
            {k: r.get(k) for k in ("material", "kind", "target", "speed_asked", "tunnel", "nan", "vol_back_s", "inverted_end", "inverted_longest_s", "edge_stretch_max", "rollbacks", "why")}
            for r in fails
        ],
        "lowest_failing_speed": min((float(r["speed_asked"]) for r in fails), default=None),
        "seconds": round(time.perf_counter() - t_all, 1),
        "rows": rows,
    }
    text = json.dumps(report, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
