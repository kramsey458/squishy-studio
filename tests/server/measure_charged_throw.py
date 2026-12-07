"""Measure the charged throw of a toy prop (CPU stand-in).

Usage:
    python tests/server/measure_charged_throw.py                 # all gates, JSON report
    python tests/server/measure_charged_throw.py --only t1,t3    # some gates
    python tests/server/measure_charged_throw.py --t2-throws 600

Gates (the brief of 2026-12-06):
    t1  launch speed at full charge, and aim at charge 0, 0.5 and 1 (20 press points each, 2 rooms)
    t2  no tunnelling: seeded random throws that cross Boop (3 props, charge 0..1, 2 rooms)
    t3  peak contact force of a full-charge bowling ball against a tap; Boop after the hit
    t4  tick cost with a charged prop in flight against a tap; real-time ratio of a paced loop
    t6  money of a player that only repeats full-charge bowling throws for 60 s
    t7  a press that moves beyond the hold radius is the carry and fling of before

The press, the hold and the release go through ``apply_input`` as the server
core sends them. A still pointer sends no INPUT, so a hold is only ticks.
These numbers are of the CPU stand-in, not of the real solver.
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

from server.backend import ButtonEdges, PickFrame, ValidatedInput  # noqa: E402
from server.prop_throw import CHARGED_THROW, HOLD_RADIUS_M, RAMP_S, TAP_S  # noqa: E402
from server.protocol import (  # noqa: E402
    BTN_ACT,
    MARKER_CHARGE,
    PARTY_PLANE_TAG,
    PARTY_SOFT_TAG,
    prop_party,
    room_box,
)
from server.toy_backend import ToyBackend, _tet_signed_volumes  # noqa: E402

ROOMS: dict[str, tuple[float, float]] = {"default": (2.4, 1.5), "phone": (1.3, 1.5)}
# Camera positions near the client's fitted still view (field of view 22 degrees):
# landscape default room, and an upright phone with the 1.3 m room.
CAMS: dict[str, tuple[float, float, float]] = {"default": (0.0, 0.85, 4.5), "phone": (0.0, 1.0, 8.0)}
TOOL_OF_KIND = {0: 3, 1: 4, 2: 5}
KIND_NAMES = {0: "ball", 1: "crate", 2: "bowling_ball"}
FAR = 0xFFFFFFFF


def _nobusy(*_a: Any) -> None:
    return None


def hold_ticks_for(charge: float | None) -> int:
    """Ticks of a still hold that give ``charge`` (None: a tap of one tick)."""
    if charge is None:
        return 1
    return int(round((TAP_S + RAMP_S * float(charge)) * 60.0))


class Rig:
    """One stand-in backend driven tick by tick, with a hook that sees every contact."""

    def __init__(
        self,
        room: str = "default",
        *,
        seed: int = 1,
        preset: int = 1,
        reflexes: bool = True,
        hook: bool = True,
    ) -> None:
        lo, hi = room_box(*ROOMS[room])
        self.room = room
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed, reflexes=reflexes, room_min=lo, room_max=hi)
        self.tb.initialize(_nobusy)
        self.tb.apply_command("set_preset", {"preset": preset}, frame=0, busy_cb=_nobusy)
        self.asset = self.tb._require_asset()
        caps = self.tb.capabilities()
        self.dt = caps.dt
        self.sub = caps.substeps_per_frame
        self.cam = np.asarray(CAMS[room], dtype=np.float64)
        self.frame = 0
        self.sim_t = 0.0
        self.seq = 0
        self.out: Any = None
        self.peak_core = 0.0
        # (frame, party a, party b, point, impulse) of every contact, per substep
        self.contacts: list[tuple[int, int, int, np.ndarray, float]] = []
        if hook:
            orig = self.tb._add_impact

            def _hook(acc: Any, pa: int, pb: int, body_id: int, impulse: float, pos: np.ndarray, *a: Any, **k: Any) -> None:
                self.contacts.append((self.frame, int(pa), int(pb), np.asarray(pos, dtype=np.float64).copy(), float(impulse)))
                orig(acc, pa, pb, body_id, impulse, pos, *a, **k)

            self.tb._add_impact = _hook  # type: ignore[method-assign]

    # -- driving -----------------------------------------------------------

    def step(self, n: int = 1) -> Any:
        for _ in range(n):
            self.frame += 1
            self.sim_t += self.dt * self.sub
            self.out = self.tb.step(self.sub, self.dt, self.frame, self.sim_t, busy_cb=_nobusy)
        return self.out

    def pick_frame(self) -> PickFrame:
        spos = self.tb._bodies[0].pos[self.asset.surf_vert_ids].copy()
        return PickFrame(frame=self.frame, topo_epoch=self.tb._topo_epoch, surf_pos=spos, props=())

    def pointer(self, ray_dir: np.ndarray, *, tool: int, buttons: int, edges: tuple[bool, bool, bool, bool]) -> None:
        self.seq += 1
        d = tuple(float(x) for x in ray_dir)
        inp = ValidatedInput(
            self.seq, self.frame * 16, tuple(float(x) for x in self.cam), d, d, 0.0,
            buttons, 0, tool, self.frame, FAR, 1,
        )
        self.tb.apply_input(inp, ButtonEdges(*edges), self.pick_frame(), allowed_tool=True)

    def ray_to(self, point: np.ndarray) -> np.ndarray:
        d = np.asarray(point, dtype=np.float64) - self.cam
        return d / np.linalg.norm(d)

    def reset(self, settle: int = 20) -> None:
        self.tb.apply_command("reset", {}, frame=self.frame, busy_cb=_nobusy)
        self.step(settle)
        self.contacts.clear()

    # -- Boop --------------------------------------------------------------

    def surface(self) -> np.ndarray:
        return self.tb._bodies[0].pos[self.asset.surf_vert_ids].astype(np.float64)

    def part_at(self, point: np.ndarray) -> str:
        sp = self.surface()
        j = int(np.argmin(np.sum((sp - point[None, :]) ** 2, axis=1)))
        return str(self.asset.part_names[int(self.asset.surf_part[j])])

    def front_points(self, n: int, rng: np.random.Generator | None = None) -> list[np.ndarray]:
        """``n`` surface points of Boop that the camera sees, spread over the body."""
        sp = self.surface()
        tris = self.asset.surf_tris.astype(np.int64)
        nrm = np.zeros_like(sp)
        fn = np.cross(sp[tris[:, 1]] - sp[tris[:, 0]], sp[tris[:, 2]] - sp[tris[:, 0]])
        for k in range(3):
            np.add.at(nrm, tris[:, k], fn)
        nrm /= np.maximum(1e-12, np.linalg.norm(nrm, axis=1))[:, None]
        to_cam = self.cam[None, :] - sp
        to_cam /= np.linalg.norm(to_cam, axis=1)[:, None]
        ok = (np.einsum("ij,ij->i", nrm, to_cam) > 0.55) & (sp[:, 1] > 0.11) & (sp[:, 1] < 0.40)
        idx = np.nonzero(ok)[0]
        # visible: the first surface vertex along the camera ray
        vis = []
        for i in idx:
            d = self.ray_to(sp[i])
            t = (sp - self.cam[None, :]) @ d
            off = sp - (self.cam[None, :] + t[:, None] * d[None, :])
            near = np.einsum("ij,ij->i", off, off) < 0.02 * 0.02
            if float(t[near].min()) >= float(t[i]) - 0.01:
                vis.append(int(i))
        vis_a = np.asarray(vis)
        if rng is not None:
            return [sp[int(i)].copy() for i in rng.choice(vis_a, size=n, replace=len(vis_a) < n)]
        # farthest-point spread, deterministic
        chosen = [int(vis_a[np.argmin(np.abs(sp[vis_a, 1] - 0.25) + np.abs(sp[vis_a, 0]))])]
        d2 = np.sum((sp[vis_a] - sp[chosen[0]]) ** 2, axis=1)
        while len(chosen) < n:
            j = int(vis_a[int(np.argmax(d2))])
            chosen.append(j)
            d2 = np.minimum(d2, np.sum((sp[vis_a] - sp[j]) ** 2, axis=1))
        return [sp[i].copy() for i in chosen]

    # -- one throw ---------------------------------------------------------

    def throw(self, kind: int, target: np.ndarray, charge: float | None, *, follow: int = 40) -> dict[str, Any]:
        """Press on ``target``, hold still, let go, and follow the prop."""
        tool = TOOL_OF_KIND[kind]
        d = self.ray_to(target)
        self.contacts.clear()
        self.pointer(d, tool=tool, buttons=BTN_ACT, edges=(True, True, False, False))
        pid = self.tb._held_prop_id
        if pid is None:
            return {"ok": False, "why": "no prop"}
        markers: list[float] = []
        for _ in range(hold_ticks_for(charge)):
            out = self.step(1)
            for m in out.markers:
                if m.kind == MARKER_CHARGE and m.slot == pid:
                    markers.append(float(m.target[0]))
        aim_tap = self.tb._held_prop_aim_pt.copy()
        self.tb._throw.last_throw = None
        f_rel = self.frame
        self.pointer(d, tool=tool, buttons=0, edges=(False, False, True, False))
        ps = self.tb._props[pid]
        lt = self.tb._throw.last_throw
        aim = np.asarray(lt["aim"] if lt else aim_tap, dtype=np.float64)
        launch = float(np.linalg.norm(ps.vel))
        start = ps.pos.astype(np.float64).copy()
        n_contacts0 = len(self.contacts)
        self.step(follow)
        soft = PARTY_SOFT_TAG
        pp = prop_party(pid)
        first: dict[str, Any] | None = None
        for fr, pa, pb, pos, imp in self.contacts[n_contacts0:]:
            if pb == pp and (pa & 0xF0000000) == soft:
                first = {"with": "boop", "frame": fr - f_rel, "point": pos, "impulse": imp}
                break
            if pa == pp:
                tag = pb & 0xF0000000
                first = {"with": "plane" if tag == PARTY_PLANE_TAG else "prop", "frame": fr - f_rel, "point": pos, "impulse": imp}
                break
        res: dict[str, Any] = {
            "ok": True,
            "prop": pid,
            "kind": kind,
            "charge": (lt or {}).get("charge"),
            "launch": launch,
            "aim": aim,
            "start": start,
            "first": first,
            "markers": markers,
        }
        if first is not None and first["with"] == "boop":
            res["miss_m"] = float(np.linalg.norm(first["point"] - aim))
        return res


# ---------------------------------------------------------------------------
# Geometry for the tunnelling check
# ---------------------------------------------------------------------------


def segment_crosses_surface(p0: np.ndarray, p1: np.ndarray, verts: np.ndarray, tris: np.ndarray) -> bool:
    """True if the segment p0 -> p1 meets a surface triangle (Moller-Trumbore)."""
    d = p1 - p0
    if float(np.dot(d, d)) < 1e-14:
        return False
    v0 = verts[tris[:, 0]]
    e1 = verts[tris[:, 1]] - v0
    e2 = verts[tris[:, 2]] - v0
    h = np.cross(d[None, :], e2)
    a = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(a) > 1e-12
    f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
    s = p0[None, :] - v0
    u = f * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, e1)
    v = f * (q @ d)
    t = f * np.einsum("ij,ij->i", e2, q)
    hit = ok & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0) & (t >= 0.0) & (t <= 1.0)
    return bool(np.any(hit))


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------


def gate_t1(n_points: int = 20, rooms: tuple[str, ...] = ("default", "phone")) -> dict[str, Any]:
    """Full-charge launch speed, and aim at charge 0, 0.5 and 1 with the bowling ball."""
    out: dict[str, Any] = {"launch_full": {}, "aim": {}}
    for room in rooms:
        rig = Rig(room)
        rig.step(20)
        for kind in (0, 1, 2):
            rig.reset()
            tgt = rig.front_points(1)[0]
            r = rig.throw(kind, tgt, 1.0, follow=4)
            out["launch_full"][f"{room}:{KIND_NAMES[kind]}"] = round(r["launch"], 3)
        pts_all = None
        for charge in (0.0, 0.5, 1.0):
            hits = 0
            misses: list[float] = []
            for i in range(n_points):
                rig.reset()
                if pts_all is None:
                    pts_all = rig.front_points(n_points)
                    parts = [rig.part_at(p) for p in pts_all]
                r = rig.throw(2, pts_all[i], charge, follow=30)
                f = r.get("first")
                ok = f is not None and f["with"] == "boop" and r.get("miss_m", 1.0) <= 0.08
                hits += int(ok)
                misses.append(round(r.get("miss_m", float("nan")) * 100.0, 2) if f and f["with"] == "boop" else -1.0)
            out["aim"][f"{room}:c{charge}"] = {
                "hits": hits,
                "of": n_points,
                "max_miss_cm": max(misses),
                "mean_miss_cm": round(float(np.mean([m for m in misses if m >= 0])), 2),
                "failed": [
                    {"point": i, "part": parts[i], "miss_cm": m}
                    for i, m in enumerate(misses) if m < 0 or m > 8.0
                ],
            }
        # Diagnosis: the failed charge-0 throws again, with Boop's reflexes off.
        bad = [f["point"] for f in out["aim"][f"{room}:c0.0"]["failed"]]
        if bad:
            calm = Rig(room, reflexes=False)
            calm.step(20)
            rows = []
            for i in bad:
                calm.reset()
                r = calm.throw(2, pts_all[i], 0.0, follow=30)
                f = r.get("first")
                rows.append({"point": i, "first": f["with"] if f else None, "miss_cm": round(r.get("miss_m", -0.01) * 100.0, 2)})
            out["aim"][f"{room}:c0.0:failed_with_reflexes_off"] = rows
    return out


def gate_t2(n_throws: int = 600, seed: int = 2026, rooms: tuple[str, ...] = ("default", "phone")) -> dict[str, Any]:
    """Seeded random throws whose path crosses Boop: tunnelling, props outside, non-finite."""
    rng = np.random.default_rng(seed)
    per_room = n_throws // len(rooms)
    totals = {"throws": 0, "tunnel": 0, "outside": 0, "nonfinite": 0, "no_contact": 0, "rollbacks": 0, "punch_through": 0}
    by_kind: dict[str, int] = {}
    for room in rooms:
        rig = Rig(room, seed=int(rng.integers(1, 1 << 30)))
        rig.step(20)
        tris = rig.asset.surf_tris.astype(np.int64)
        base_cam = rig.cam.copy()
        lo = rig.tb._room_min.astype(np.float64)
        hi = rig.tb._room_max.astype(np.float64)
        rb0 = rig.tb._rollback_count
        for i in range(per_room):
            kind = int(i % 3)
            charge = float(rng.uniform(0.0, 1.0))
            rig.reset(settle=int(rng.integers(8, 20)))
            rig.cam = base_cam + np.array([rng.uniform(-0.5, 0.5), rng.uniform(-0.3, 0.4), 0.0])
            tgt = rig.front_points(1, rng)[0]
            tool = TOOL_OF_KIND[kind]
            d = rig.ray_to(tgt)
            rig.contacts.clear()
            rig.pointer(d, tool=tool, buttons=BTN_ACT, edges=(True, True, False, False))
            pid = rig.tb._held_prop_id
            if pid is None:
                continue
            rig.step(hold_ticks_for(charge))
            rig.pointer(d, tool=tool, buttons=0, edges=(False, False, True, False))
            pp = prop_party(pid)
            contact = False
            tunnel = False
            prev = rig.tb._props[pid].pos.astype(np.float64).copy()
            boop_side0 = None
            for k in range(45):
                n0 = len(rig.contacts)
                surf_before = rig.surface()
                rig.step(1)
                ps = rig.tb._props.get(pid)
                if ps is None:
                    break
                cur = ps.pos.astype(np.float64)
                if not (np.isfinite(cur).all() and np.isfinite(rig.tb._bodies[0].pos).all() and np.isfinite(rig.tb._bodies[0].vel).all()):
                    totals["nonfinite"] += 1
                    break
                touched = any(pb == pp and (pa & 0xF0000000) == PARTY_SOFT_TAG for _f, pa, pb, _p, _i in rig.contacts[n0:])
                if not contact and not touched:
                    # the centre path of this tick against Boop's surface (at the start and the end of the tick)
                    if segment_crosses_surface(prev, cur, surf_before, tris) or segment_crosses_surface(prev, cur, rig.surface(), tris):
                        tunnel = True
                contact = contact or touched
                r = ps.size[0] if ps.shape == "sphere" else max(ps.size)
                if np.any(cur < lo + r - 1e-3) or np.any(cur > hi - r + 1e-3):
                    totals["outside"] += 1
                    break
                if boop_side0 is None:
                    boop_side0 = float(np.dot(rig.tb._bodies[0].cluster_centers[1] - cur, d))
                prev = cur.copy()
            com = rig.tb._bodies[0].cluster_centers[1].astype(np.float64)
            if contact and boop_side0 is not None and float(np.dot(com - prev, d)) < -0.25 and float(np.linalg.norm(rig.tb._props[pid].vel)) > 8.0:
                totals["punch_through"] += 1
            totals["throws"] += 1
            totals["tunnel"] += int(tunnel)
            totals["no_contact"] += int(not contact)
            by_kind[KIND_NAMES[kind]] = by_kind.get(KIND_NAMES[kind], 0) + 1
        totals["rollbacks"] += rig.tb._rollback_count - rb0
    totals["by_kind"] = by_kind
    return totals


def _boop_after_hit(rig: Rig, seconds: float = 3.0, since: int | None = None) -> dict[str, Any]:
    """Follow Boop for ``seconds`` after a hit: speed, states, stretch, volume."""
    asset = rig.asset
    b = rig.tb._bodies[0]
    rest_len = asset.surf_edge_rest_len.astype(np.float64)
    peak_core = 0.0
    peak_stretch = 0.0
    peak_tp = 0.0
    states: set[int] = set()
    modes: set[str] = set()
    walls = 0
    n0 = len(rig.contacts) if since is None else since
    for _ in range(int(round(seconds * 60))):
        rig.step(1)
        peak_core = max(peak_core, float(b.core_speed))
        peak_tp = max(peak_tp, float(b.tear_progress))
        sp = b.pos[asset.surf_vert_ids]
        e = sp[asset.surf_edges[:, 1]] - sp[asset.surf_edges[:, 0]]
        peak_stretch = max(peak_stretch, float((np.sqrt(np.einsum("ij,ij->i", e, e)) / rest_len).max()))
        states.add(int(b.state))
        modes.add(b.mood.reflex_mode)
    for _f, pa, pb, _p, imp in rig.contacts[n0:]:
        if (pa & 0xF0000000) == PARTY_SOFT_TAG and (pb & 0xF0000000) == PARTY_PLANE_TAG and (pb & 0xFFFF) >= 2 and imp > 1.0:
            walls += 1
    vols = _tet_signed_volumes(b.pos, asset.tets)
    ke = float(0.5 * np.sum(asset.vert_mass * np.einsum("ij,ij->i", b.vel, b.vel)))
    return {
        "boop_launch_ms": round(peak_core, 2),
        "peak_edge_stretch": round(peak_stretch, 2),
        "peak_tear_progress": round(peak_tp, 2),
        "wall_contacts": walls,
        "went_limp": 4 in states or "stunned" in modes,
        "volume_ratio_end": round(float(vols.sum()) / asset.rest_volume, 4),
        "inverted_tets_end": int(np.count_nonzero(vols <= 0.0)),
        "ke_end_j": round(ke, 4),
        "finite": bool(np.isfinite(b.pos).all() and np.isfinite(b.vel).all()),
        "rollbacks": rig.tb._rollback_count,
    }


def _volume_back_s(rig: Rig, start_s: float, max_s: float = 7.0, within: float = 0.03) -> float | None:
    """Seconds after the release until Boop's volume is within ``within`` of rest (None: not in time)."""
    asset = rig.asset
    b = rig.tb._bodies[0]
    for k in range(int(round(max_s * 60))):
        if abs(float(_tet_signed_volumes(b.pos, asset.tets).sum()) / asset.rest_volume - 1.0) <= within:
            return round(start_s + k / 60.0, 2)
        rig.step(1)
    return None


def _peak_force_on_boop(rig: Rig, pid: int, ticks: int) -> tuple[float, float]:
    """Peak contact force (N) and the impulse (N s) of that sample, of prop ``pid`` on Boop."""
    best = (0.0, 0.0)
    rig.peak_core = 0.0
    for _ in range(ticks):
        rig.step(1)
        rig.peak_core = max(rig.peak_core, float(rig.tb._bodies[0].core_speed))
        for s in rig.tb._last_tick_force_samples:
            if s.other_code == prop_party(pid) and s.force > best[0]:
                best = (float(s.force), float(s.impulse))
    return best


def gate_t3(n_points: int = 5, reflexes: bool = True) -> dict[str, Any]:
    """Peak force of a full-charge bowling ball against a tap of the same ball, and Boop after it."""
    rig = Rig("default", reflexes=reflexes)
    rig.step(20)
    pts = rig.front_points(n_points)
    rows = []
    for tgt in pts:
        res = {}
        for label, charge in (("tap", None), ("full", 1.0)):
            rig.reset()
            tool = 5
            d = rig.ray_to(tgt)
            rig.pointer(d, tool=tool, buttons=BTN_ACT, edges=(True, True, False, False))
            pid = rig.tb._held_prop_id
            rig.step(hold_ticks_for(charge))
            rig.pointer(d, tool=tool, buttons=0, edges=(False, False, True, False))
            launch = float(np.linalg.norm(rig.tb._props[pid].vel))
            n_rel = len(rig.contacts)
            f, j = _peak_force_on_boop(rig, pid, 30)
            peak_core = rig.peak_core
            after = _boop_after_hit(rig, 2.5, since=n_rel)  # 0.5 s + 2.5 s = 3 s after the release
            after["boop_launch_ms"] = round(max(peak_core, after["boop_launch_ms"]), 2)
            after["volume_within_3pct_after_s"] = _volume_back_s(rig, 3.0)
            res[label] = {"prop_speed": round(launch, 2), "peak_kn": round(f / 1000.0, 2), "impulse_ns": round(j, 2), **after}
        res["ratio"] = round(res["full"]["peak_kn"] / max(1e-9, res["tap"]["peak_kn"]), 2)
        rows.append(res)
    # Today's hardest hit for comparison: a fling at the cap into the back wall
    rig.reset()
    rig.tb.apply_command("test_launch", {"body": 0, "vel": [0.0, 2.0, -14.0]}, frame=rig.frame, busy_cb=_nobusy)
    ref = _boop_after_hit(rig, 3.0)
    ref["volume_within_3pct_after_s"] = _volume_back_s(rig, 3.0)
    return {
        "rows": rows,
        "min_ratio": min(r["ratio"] for r in rows),
        "tap_peak_kn": [r["tap"]["peak_kn"] for r in rows],
        "full_peak_kn": [r["full"]["peak_kn"] for r in rows],
        "today_fling_14ms_into_wall": ref,
    }


def gate_t4(n: int = 12, follow: int = 60) -> dict[str, Any]:
    """Mean tick cost after the release: a tap against a full charge (same press points)."""
    from server.prop_throw import PropThrow

    # Time spent inside the new code (swept contact, room clamp, speed caps), per label.
    added = {"tap": 0.0, "full": 0.0}
    calls = {"sweep": 0, "rewind": 0}
    label_now = ["tap"]
    saved = {name: PropThrow.__dict__[name] for name in ("sweep", "keep_in_room", "cap_for", "clamp_body_speed")}

    def timed(name: str) -> Any:
        fn = saved[name].__func__ if isinstance(saved[name], staticmethod) else saved[name]

        def wrap(*a: Any, **k: Any) -> Any:
            t0 = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                added[label_now[0]] += time.perf_counter() - t0
                if name == "sweep":
                    calls["sweep"] += 1

        return staticmethod(wrap) if isinstance(saved[name], staticmethod) else wrap

    for name in saved:
        setattr(PropThrow, name, timed(name))
    try:
        return _gate_t4_run(n, follow, added, calls, label_now)
    finally:
        for name, fn in saved.items():
            setattr(PropThrow, name, fn)


def _gate_t4_run(n: int, follow: int, added: dict[str, float], calls: dict[str, int], label_now: list[str]) -> dict[str, Any]:
    rig = Rig("default", hook=False)
    rig.step(20)
    pts = rig.front_points(n)
    cost: dict[str, list[float]] = {"tap": [], "full": [], "tap_flight": [], "full_flight": []}
    rewinds = 0
    for tgt in pts:
        for label, charge in (("tap", None), ("full", 1.0)):
            rig.reset()
            d = rig.ray_to(tgt)
            rig.pointer(d, tool=5, buttons=BTN_ACT, edges=(True, True, False, False))
            pid = rig.tb._held_prop_id
            label_now[0] = "hold"
            added.setdefault("hold", 0.0)
            rig.step(hold_ticks_for(charge))
            rig.pointer(d, tool=5, buttons=0, edges=(False, False, True, False))
            label_now[0] = label
            for k in range(follow):
                ps = rig.tb._props.get(pid)
                in_flight = ps is not None and float(np.linalg.norm(ps.vel)) > 1.0
                t0 = time.perf_counter()
                rig.step(1)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                cost[label].append(dt_ms)
                if in_flight and k < 20:
                    cost[label + "_flight"].append(dt_ms)
            rewinds += rig.tb._throw.rewinds
    res: dict[str, Any] = {k: round(float(np.mean(v)), 4) for k, v in cost.items()}
    res["rise_pct"] = round((res["full"] / res["tap"] - 1.0) * 100.0, 2)
    res["rise_flight_pct"] = round((res["full_flight"] / res["tap_flight"] - 1.0) * 100.0, 2)
    ticks = len(cost["tap"])
    res["new_code_ms_per_tick"] = {k: round(added[k] * 1000.0 / ticks, 4) for k in ("tap", "full")}
    res["new_code_pct_of_tap_tick"] = round(added["full"] * 1000.0 / ticks / res["tap"] * 100.0, 2)
    res["sweeps"] = calls["sweep"]
    res["rewinds"] = rewinds
    res["ticks_each"] = ticks
    return res


def gate_t4_realtime(seconds: float = 20.0) -> dict[str, Any]:
    """Real-time ratio of a wall-paced loop (the pacing of server/runtime.py) with full-charge throws."""
    from economy_sim import Player, make_core

    core = make_core(seed=11)
    p = Player(core, cam=np.array([0.0, 0.85, 4.5]))
    p.command({"cmd": "set_sandbox", "on": True})
    period = 1.0 / float(core.caps.tick_hz)
    sim0 = core.sim_time
    t_start = time.perf_counter()
    next_deadline = t_start
    tick_i = 0
    worst_ms = 0.0
    n_ticks = int(seconds * core.caps.tick_hz)
    v = None
    while tick_i < n_ticks:
        phase = tick_i % 90
        if phase == 0:
            v, pos = p.part_vertex("torso")
            p.send_input(pos, buttons=BTN_ACT, tool=5, pick_vertex=v)
            p._aim = pos  # type: ignore[attr-defined]
        elif phase == 64:
            p.send_input(p._aim, buttons=0, tool=5)  # type: ignore[attr-defined]
        elif phase == 89 and len(core.backend._props) > 20:
            p.command({"cmd": "clear_props"})
        t0 = time.perf_counter()
        p.tick(1)
        worst_ms = max(worst_ms, (time.perf_counter() - t0) * 1000.0)
        tick_i += 1
        now = time.perf_counter()
        next_deadline += period
        if now >= next_deadline:
            next_deadline = now
        else:
            remaining = next_deadline - now
            if remaining > 0.0015:
                time.sleep(remaining - 0.0008)
            while time.perf_counter() < next_deadline:
                pass
    wall = time.perf_counter() - t_start
    sim = core.sim_time - sim0
    core.shutdown()
    return {"seconds_wall": round(wall, 3), "seconds_sim": round(sim, 3), "ratio": round(sim / wall, 4), "worst_tick_ms": round(worst_ms, 2), "hitches": core._hitches}


def gate_t6() -> dict[str, Any]:
    from measure_economy import run as run_economy

    varied = run_economy(60.0, verbose=False, player="varied")
    charged = run_economy(60.0, verbose=False, player="charged_bowling")
    ratio = charged["earned_dollars"] / max(1e-9, varied["earned_dollars"])
    return {
        "varied_dollars": varied["earned_dollars"],
        "charged_bowling_dollars": charged["earned_dollars"],
        "ratio": round(ratio, 2),
        "charged_rewards": charged["rewards"],
        "charged_records": charged["records"],
        "charged_discoveries": charged["discoveries"],
        "finding": ratio > 2.0,
    }


def gate_t7() -> dict[str, Any]:
    """A press that moves beyond the hold radius: no charge, the drag velocity of before."""
    rig = Rig("default")
    rig.step(20)
    tgt = rig.front_points(1)[0]
    out: dict[str, Any] = {"hold_radius_m": HOLD_RADIUS_M, "tap_s": TAP_S, "full_s": CHARGED_THROW["full_s"]}
    for label, move in (("still", 0.0), ("inside_radius", 0.7 * HOLD_RADIUS_M), ("beyond_radius", 1.5 * HOLD_RADIUS_M)):
        rig.reset()
        d0 = rig.ray_to(tgt)
        rig.pointer(d0, tool=5, buttons=BTN_ACT, edges=(True, True, False, False))
        pid = rig.tb._held_prop_id
        p0 = rig.tb._props[pid].pos.astype(np.float64).copy()
        # move sideways on the drag plane through the prop, in 3 ticks, then hold still
        side = np.cross(d0, np.array([0.0, 1.0, 0.0]))
        side /= np.linalg.norm(side)
        dist0 = float(np.linalg.norm(p0 - rig.cam))
        for k in range(1, 4):
            q = p0 + side * (move * k / 3.0)
            d = (q - rig.cam) / np.linalg.norm(q - rig.cam)
            rig.pointer(d, tool=5, buttons=BTN_ACT, edges=(False, True, False, False))
            rig.step(1)
        markers = 0
        for _ in range(60):
            o = rig.step(1)
            markers += sum(1 for m in o.markers if m.kind == MARKER_CHARGE)
        moved = float(rig.tb._held_prop_max_drag)
        rig.tb._throw.last_throw = None
        rig.pointer(d, tool=5, buttons=0, edges=(False, False, True, False))
        lt = rig.tb._throw.last_throw
        out[label] = {
            "moved_m": round(moved, 4),
            "charge_markers": markers,
            "charged": lt is not None,
            "release_speed": round(float(np.linalg.norm(rig.tb._props[pid].vel)), 3),
            "plane_distance_m": round(dist0, 3),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="t1,t2,t3,t4,t4rt,t6,t7")
    ap.add_argument("--t2-throws", type=int, default=600)
    args = ap.parse_args()
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    want = set(args.only.split(","))
    report: dict[str, Any] = {"constants": CHARGED_THROW}
    timing: dict[str, float] = {}
    for name, fn in (
        ("t1", gate_t1),
        ("t2", lambda: gate_t2(args.t2_throws)),
        ("t3", gate_t3),
        ("t4", gate_t4),
        ("t4rt", gate_t4_realtime),
        ("t6", gate_t6),
        ("t7", gate_t7),
    ):
        if name in want:
            t0 = time.perf_counter()
            report[name] = fn()
            timing[name] = round(time.perf_counter() - t0, 1)
            print(f"[{name} done in {timing[name]} s]", file=sys.stderr, flush=True)
    report["seconds"] = timing
    print(json.dumps(report, indent=1, default=lambda o: o.tolist() if isinstance(o, np.ndarray) else str(o)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
