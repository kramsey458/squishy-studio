"""Unit and integration tests for soft-body visceral injury physics (server/range_hurt.py).

Covers all three deliverables plus wire protocol and bit-exact determinism:
1. True limb detachment (independent soft body, mass shedding, seam collapse, piece/floor
   collisions, rest, Protocol v1 EXT_DETACHED_LIMBS stream) and material-dependent pre-snap
   stretch across Jelly (0), Gummy (1), Rubber (2), and Dough (3).
2. Hurt-part structural failure: knocked-out torso crumpling and landing limp; broken leg
   losing stiffness & muscle drive, bending the wrong way, and dragging on a landing roll.
3. Single-limb impact break/tear in flight (one arm tearing alone at a barrier, one leg
   breaking alone on landing) with RANGE_EV_WHERE + RANGE_EV_GAVE ordering.
4. Bit-exact determinism after Again across tears and breaks, and zero overhead on clean runs.
"""
from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from server import range_hurt as rh
from server import range_levels as rl
from server import range_world as rw_mod
from server.protocol import (
    BODY_FLAG_TORN,
    EV_RANGE,
    SnapshotMsg,
    pack_snapshot,
)
from server.toy_backend import ToyBackend

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DT = 1.0 / 300.0
TICK_S = 1.0 / 60.0
ZERO_KIT = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0}


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class _HurtRunner:
    def __init__(self, seed: int = 7, preset: int = 1) -> None:
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed)
        self.tb.initialize(_nob)
        self.frame = 0
        self.sim_t = 0.0
        self.events: list[Any] = []
        self.last_out: Any = None
        self.cmd("set_preset", {"preset": preset})
        self.cmd("range", {"on": True})
        self.step(2)

    @property
    def rw(self) -> rw_mod.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def cmd(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.tb.apply_command(name, args or {}, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> Any:
        for _ in range(n):
            out = self.tb.step(5, DT, self.frame, self.sim_t, busy_cb=_nob)
            self.last_out = out
            self.events.extend(out.events)
            self.frame += 1
            self.sim_t += TICK_S
        return self.last_out

    def setup(self, level: int, kit: dict[str, int], launcher: str, preset: int | None = None) -> None:
        if preset is not None:
            self.cmd("set_preset", {"preset": preset})
        self.cmd("range_kit", {**ZERO_KIT, **kit, "open": 6})
        self.cmd("range_level", {"level": level, "launcher": launcher})
        self.step(2)

    def launch(self, launcher: str, pull: float, ang_deg: float, *, hold: bool = False) -> None:
        a = math.radians(ang_deg)
        out = self.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        assert out.ok and out.result.get("launched"), out
        if hold:
            self.cmd("range_hold", {"on": True})


def test_true_limb_detach_mass_collision_rest_and_wire_stream() -> None:
    """Launcher leg tear spawns real independent soft-body leg(s), sheds mass, collapses main-body seam, and streams via EXT_DETACHED_LIMBS."""
    r = _HurtRunner(seed=7, preset=1)
    # Clean launch first: zero extensions, intact mass, no hurt state
    r.setup(0, {}, "sling")
    r.launch("sling", 0.50, 20.0)
    r.step(25)
    assert r.body.hurt is None
    assert r.last_out.extensions == []
    assert r.last_out.bodies[0].n_pieces == 1
    assert (r.last_out.bodies[0].flags & BODY_FLAG_TORN) == 0

    # Launcher leg tear: the Super Coil on stage 3 at 0.80, -5 deg, bare legs (kneepads=0). Since the
    # hurt window (range_levels.LAUNCH_HOLD) the launch is gentle on the body: a strong launcher with
    # bare legs still tears them, in its red zone on the gauge
    kit = {"helmet": 3, "kneepads": 0, "sling": 1, "cannon": 3, "chestpad": 2}
    r.setup(2, kit, "cannon", preset=1)
    orig_mass = float(r.tb._asset.total_mass)
    r.launch("cannon", 0.80, -5.0)

    saw_tearing = False
    saw_detached_ext = False
    ext_payloads: list[bytes] = []
    for _ in range(260):
        out = r.step(1)
        h = r.body.hurt
        if h is not None and h.tearing:
            saw_tearing = True
        if out.extensions:
            saw_detached_ext = True
            ext_payloads.append(out.extensions[0].payload)

    h = r.body.hurt
    assert h is not None and not h.ko
    assert saw_tearing, "expected material pre-snap stretch phase before severing"
    assert saw_detached_ext, "expected EXT_DETACHED_LIMBS wire extension after snap"
    assert 5 in h.detached and 6 in h.detached
    # Mass strictly drops by both detached legs (~0.785 kg)
    expected_drop = h.detached[5].asset.total_mass + h.detached[6].asset.total_mass
    assert abs((orig_mass - h.alive_mass) - expected_drop) < 1e-4
    assert abs(r.body.mass - h.alive_mass) < 1e-4

    # Main Boop's detached vertices are tightly collapsed onto the trunk-side seam centroid (zero ghost shadow/pull!)
    for p in (5, 6):
        la = h.cache.limbs[p]
        seam_c = r.body.pos[la.trunk_seam_global].mean(axis=0)
        max_dev = float(np.max(np.linalg.norm(r.body.pos[la.tet_ids] - seam_c[None, :], axis=1)))
        assert max_dev < 1e-4, f"detached verts for part {p} not collapsed onto seam: {max_dev}"

    # Detached soft-body limbs moved independently, bounced/collided, and settled cleanly in the world
    main_com = r.rw._com
    for p in (5, 6):
        dl = h.detached[p]
        c = dl.com()
        assert np.all(np.isfinite(dl.pos)) and np.all(np.isfinite(dl.vel))
        assert float(np.linalg.norm(c[:2] - main_com[:2])) > 0.4, "detached limb must separate from main body"
        assert c[1] >= float(r.tb._room_min[1]) - 0.01
        assert dl.bounces >= 1 or dl.piece_hits >= 1
        assert dl.speed < 0.35

    # BodyRecord & Protocol v1 SnapshotMsg round-trip with EXT_DETACHED_LIMBS
    brec = r.last_out.bodies[0]
    assert (brec.flags & BODY_FLAG_TORN) != 0
    assert brec.n_pieces == 1 + len(h.detached)
    snap = SnapshotMsg(
        frame=r.frame,
        topo_epoch=r.last_out.topo_epoch,
        last_input_seq=0,
        sim_time=r.sim_t,
        server_time=r.sim_t,
        time_scale=1.0,
        frame_ms=1.0,
        gravity=(0.0, -9.81, 0.0),
        substeps=5,
        bodies=r.last_out.bodies,
        pos=r.last_out.pos,
        anchors=r.last_out.anchors,
        props=[],
        markers=[],
        events=[],
        extensions=r.last_out.extensions,
    )
    raw_no_ext = pack_snapshot(
        SnapshotMsg(
            frame=r.frame,
            topo_epoch=r.last_out.topo_epoch,
            last_input_seq=0,
            sim_time=r.sim_t,
            server_time=r.sim_t,
            time_scale=1.0,
            frame_ms=1.0,
            gravity=(0.0, -9.81, 0.0),
            substeps=5,
            bodies=r.last_out.bodies,
            pos=r.last_out.pos,
            anchors=r.last_out.anchors,
            props=[],
            markers=[],
            events=[],
            extensions=[],
        )
    )
    raw = pack_snapshot(snap)
    assert len(raw) > len(raw_no_ext) + 8
    ext_id, _res, ext_len = struct.unpack_from("<HHI", raw, len(raw_no_ext))
    assert ext_id == rh.EXT_DETACHED_LIMBS
    payload = raw[len(raw_no_ext) + 8 : len(raw_no_ext) + 8 + ext_len]
    limbs = rh.unpack_detached_limbs_ext(payload)
    assert [l["part"] for l in limbs] == [5, 6]
    for l in limbs:
        assert l["n_surf"] == 141
        assert l["pos"].shape == (141, 3)
        assert np.all(np.isfinite(l["pos"]))


def test_pre_snap_stretch_differs_across_all_four_materials() -> None:
    """Before snapping, Dough < Jelly < Gummy < Rubber in peak pre-snap stretch and distinct snap recoil."""
    r = _HurtRunner(seed=7, preset=1)
    kit = {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1}
    results: dict[int, dict[str, float]] = {}
    for preset in (3, 0, 1, 2):
        r.setup(3, kit, "cannon", preset=preset)
        r.launch("cannon", 0.65, 12.0)
        # The tear starts when his arm is near its rest length: a material's snap stretch is its
        # pre_stretch, or the stretch at the start plus its extra_stretch. At 15 ticks Body 2's Jelly
        # arm still whips (a stretch of 1.72 at the start, so it snapped at 2.34). At 20 to 30 ticks
        # it starts at 1.0 to 1.36 (measured 2026-12-09).
        r.step(25)
        b = r.body
        b.hurt = rh.BodyHurtState(b, r.tb._asset, r.rw._preset_params)
        b.hurt.start_tear(b, 4, np.array([-1.0, 0.2, 0.0], dtype=np.float32))
        r.step(30)
        assert 4 in b.hurt.detached, f"preset {preset} did not sever"
        results[preset] = dict(b.hurt.torn_history[4])

    s_dough = results[3]["peak_stretch"]
    s_jelly = results[0]["peak_stretch"]
    s_gummy = results[1]["peak_stretch"]
    s_rubber = results[2]["peak_stretch"]
    assert s_dough < s_jelly < s_gummy < s_rubber, (s_dough, s_jelly, s_gummy, s_rubber)
    # Material gap is genuinely substantial (> 0.35x between neighbors)
    assert (s_jelly - s_dough) > 0.35
    assert (s_gummy - s_jelly) > 0.35
    assert (s_rubber - s_gummy) > 0.35
    # Snap recoil ordering: Dough < Gummy < Jelly < Rubber
    assert results[3]["recoil_mps"] < results[1]["recoil_mps"] < results[0]["recoil_mps"] < results[2]["recoil_mps"]


def test_hurt_part_torso_ko_crumples_and_lands_limp() -> None:
    """Knocked-out torso loses stiffness & muscle drive, stays crumpled, and lands plump & limp until Again."""
    r = _HurtRunner(seed=7, preset=1)
    # The Hard Hat: since the hurt window the bare head's limit is 25 J/kg, and the limp landing
    # after the knock-out goes over it (the head gives too). The hat gives the old bare limit back.
    r.setup(0, {"helmet": 1}, "sling", preset=1)
    r.launch("sling", 1.0, 20.0)
    while r.rw.phase == "flight" and r.sim_t < 15.0:
        r.step(1)
    r.step(140)  # settle completely on the floor

    run = r.rw.last_run
    assert run is not None
    assert run["result"] == "ko" and run["part"] == "torso"
    assert run["gave"] == ["torso"]
    h = r.body.hurt
    assert h is not None and h.ko
    assert 1 in h.hurt_parts and not h.detached
    # Hurt torso lost elastic stiffness while remaining plump 3D volume (never flattened to 0!)
    torso_ids = h.cache.part_tet_ids[1]
    assert float(h.vert_stiff_mul[torso_ids].mean()) < 0.45
    assert r.rw.limp and r.body.dazed_timer > 0.0
    assert 0.04 < float(r.rw._com[1]) < 0.16, f"limp torso COM y out of plump ground range: {r.rw._com[1]}"
    assert r.body.pose_blend < 0.05


def test_broken_leg_loses_stiffness_bends_wrong_way_and_drags_on_landing_roll() -> None:
    """A single bare leg breaking on a hard landing stays attached, bends wrong-way, and drags on the roll.
    Stage 3, a flat shot (Body 2, 2026-12-09: 0.75 at 0 deg; Body 1: 0.62 at -5 deg, the case of
    tests/e2e/range_hurt_shots.py). The case before the hurt window
    (stage 5, 0.78 at -12 deg) broke the leg 0.2 s after the plate stopped: the launch's own whip,
    which the launch's window (range_world.LAUNCH_WINDOW_S) now holds."""
    r = _HurtRunner(seed=7, preset=1)
    kit = {"helmet": 2, "kneepads": 0, "sling": 1, "cannon": 2, "chestpad": 2}
    r.setup(2, kit, "cannon", preset=1)
    r.launch("cannon", 0.75, 0.0, hold=True)

    max_bend_deg = 0.0
    break_x: float | None = None
    roll_dist = 0.0
    while r.rw.phase == "flight" and r.sim_t < 15.0:
        r.step(1)
        h = r.body.hurt
        if h is not None and h.hurt_parts:
            if break_x is None:
                break_x = float(r.rw._com[0])
            roll_dist = max(roll_dist, abs(float(r.rw._com[0]) - break_x))
            for p in h.hurt_parts:
                if p in rh.LIMB_PARTS:
                    rbi = rh.PART_ROOT_BONE[p]
                    pa = int(r.tb._asset.bone_p[rbi])
                    ch = int(r.tb._asset.bone_c[rbi])
                    vc = r.body.cluster_centers[ch] - r.body.cluster_centers[pa]
                    vr = r.body.core_rot @ r.tb._asset.bone_d_rest[rbi]
                    ca = float(np.dot(vc, vr)) / max(1e-6, float(np.linalg.norm(vc) * np.linalg.norm(vr)))
                    max_bend_deg = max(max_bend_deg, math.degrees(math.acos(max(-1.0, min(1.0, ca)))))
    r.step(90)
    r.cmd("range_hold", {"on": False})

    run = r.rw.last_run
    assert run is not None
    assert run["result"] == "pop" and run["why"] == "crush"
    assert len(run["gave"]) == 1 and run["gave"][0] in ("leg_l", "leg_r")
    broken_p = rl.PARTS.index(run["gave"][0])
    healthy_p = rh.LIMB_MATE[broken_p]
    h = r.body.hurt
    assert h is not None and not h.ko
    assert broken_p in h.hurt_parts and not h.detached
    # Local stiffness drop ONLY on broken leg; opposite healthy leg stays at 1.0!
    assert float(h.vert_stiff_mul[h.cache.part_tet_ids[broken_p]].mean()) < 0.5
    assert float(h.vert_stiff_mul[h.cache.part_tet_ids[healthy_p]].mean()) > 0.99
    # Unmistakable wrong-way bend (> 70 deg) while rolling > 3 m across the deck
    assert max_bend_deg > 70.0, f"expected wrong-way bend > 70 deg, got {max_bend_deg:.1f}"
    assert roll_dist > 3.0, f"expected landing roll > 3 m, got {roll_dist:.2f}"
    assert h.has_broken_leg and r.body.pose_blend < 0.05
    # Even well past impact stun, a broken leg never triggers floor-scramble get-up reflex
    r.step(120)
    assert r.body.pose_blend < 0.05 and r.body.mood.scramble_level == 0.0


def test_single_arm_tears_alone_at_barrier_in_flight() -> None:
    """One outstretched arm clipping the S4 brick wall in flight tears off ALONE with WHERE + GAVE.
    Body 2 (2026-12-09): 0.76 at 10 deg tears the left arm alone (Body 1: 0.80 at 12 deg, the right arm).
    The top kit (the hurt window, docs/worklog/opus-hurt-window.md): with all the gear the arms are his
    weakest parts, and a too-fast hit on the bricks tears one off."""
    r = _HurtRunner(seed=7, preset=1)
    kit = {"helmet": 3, "chestpad": 3, "kneepads": 3, "cannon": 4}
    r.setup(3, kit, "cannon", preset=1)
    r.events.clear()
    r.launch("cannon", 0.76, 10.0, hold=True)
    while r.rw.phase == "flight" and r.sim_t < 15.0:
        r.step(1)
    r.step(120)
    r.cmd("range_hold", {"on": False})

    run = r.rw.last_run
    assert run is not None
    assert run["result"] == "pop" and run["why"] == "tear"
    assert run["gave"] == ["arm_l"], f"expected ONLY arm_l to tear, got {run['gave']}"
    h = r.body.hurt
    assert h is not None and not h.ko
    assert sorted(h.detached) == [3]
    assert abs((r.tb._asset.total_mass - h.alive_mass) - h.detached[3].asset.total_mass) < 1e-4

    # Check RANGE_EV_WHERE precedes RANGE_EV_GAVE with exact contact flag & tear code (v[2] == 2.0)
    revs = [e for e in r.events if e.type == EV_RANGE]
    gave_idx = [k for k, e in enumerate(revs) if e.a == rw_mod.RANGE_EV_GAVE]
    assert len(gave_idx) == 1
    gi = gave_idx[0]
    assert gi > 0 and revs[gi - 1].a == rw_mod.RANGE_EV_WHERE
    where_ev, gave_ev = revs[gi - 1], revs[gi]
    assert int(round(where_ev.vec[0])) == 3
    assert int(round(gave_ev.vec[0])) == 3
    assert gave_ev.vec[1] == 0.0 and gave_ev.vec[2] == 2.0
    assert where_ev.magnitude == 1.0  # real barrier contact!


def test_bit_exact_determinism_after_again_across_tears_and_breaks() -> None:
    """Again resets hurt/detached state completely: clean & tear runs are 100% bit-equal before and after."""
    r = _HurtRunner(seed=7, preset=1)

    def _run_clean() -> tuple[np.ndarray, np.ndarray]:
        r.setup(0, {}, "sling", preset=1)
        r.launch("sling", 0.70, 20.0)
        r.step(60)
        assert r.body.hurt is None
        return r.body.pos.copy(), r.body.vel.copy()

    def _run_tear() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        r.setup(2, {"helmet": 3, "kneepads": 0, "sling": 1, "cannon": 3, "chestpad": 2}, "cannon", preset=1)
        r.launch("cannon", 0.80, -5.0)
        r.step(80)
        assert r.body.hurt is not None and 5 in r.body.hurt.detached
        return r.body.pos.copy(), r.body.vel.copy(), r.body.hurt.detached[5].pos.copy()

    # 1. Baseline clean launch
    p0, v0 = _run_clean()

    # 2. Launcher leg tear -> Again -> clean launch must be bit-equal
    tp1, tv1, tl1 = _run_tear()
    r.cmd("range_again", {})
    r.step(1)
    assert r.body.hurt is None and r.last_out.extensions == [] and r.last_out.bodies[0].n_pieces == 1
    p1, v1 = _run_clean()
    assert np.array_equal(p0, p1) and np.array_equal(v0, v1)

    # 3. Broken leg landing roll -> Again -> clean launch must be bit-equal
    r.setup(2, {"helmet": 2, "kneepads": 0, "sling": 1, "cannon": 2, "chestpad": 2}, "cannon", preset=1)
    r.launch("cannon", 0.75, 0.0, hold=True)
    for _ in range(240):
        r.step(1)
        if r.body.hurt is not None and r.body.hurt.has_broken_leg:
            break
    r.cmd("range_hold", {"on": False})
    assert r.body.hurt is not None and r.body.hurt.has_broken_leg
    r.cmd("range_again", {})
    r.step(1)
    assert r.body.hurt is None
    p2, v2 = _run_clean()
    assert np.array_equal(p0, p2) and np.array_equal(v0, v2)

    # 4. Repeating the exact same tear launch yields bit-equal main body AND bit-equal detached limb!
    tp2, tv2, tl2 = _run_tear()
    assert np.array_equal(tp1, tp2)
    assert np.array_equal(tv1, tv2)
    assert np.array_equal(tl1, tl2)
