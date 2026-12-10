"""Server tests for Step 2 Hit deliverables & findings (a), (b), (d):

1. Real physical barrier slabs for all 4 materials (cardboard, glass, wood, brick) with
   exact momentum exchange (sum m_k v_k . s_dir == J_transfer) and EXT_RANGE_SLABS wire round-trip.
2. Two-way slab <-> Boop collision (rebounding slab hits Boop back and exchanges momentum).
3. Near-miss barrier cracks (>= 45% of need_n sets damage metadata, resets on Again, zero physics change).
4. Fast run end (< 2.0 s after Boop comes to rest anywhere) & instant mid-flight R (bit-exact Again).
5. All 6 stages x all 4 materials clear window and full-pull failure checks.
6. Finding (a): Brick Viaduct clean flight reliability across both Gummy & Rubber.
7. Finding (b): Broken-leg launch consistency across room_width / open_x & deterministic range_launch(hold=True).
8. Finding (d): Limp knocked-out Boop over a fan sinks cleanly to the ground (never hovers 14 s in air).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import range_flight as rf
from server import range_hit as rhit
from server import range_levels as rl
from server import range_world as rw_mod
from server.protocol import room_box
from server.toy_backend import ToyBackend

DT = 1.0 / 300.0
TICK_S = 1.0 / 60.0
ZERO_KIT = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0}


def _nob(*_a: Any, **_k: Any) -> None:
    return None


class _Rig:
    def __init__(self, seed: int = 7, preset: int = 1, room_w: float | None = None) -> None:
        rmin = rmax = None
        if room_w is not None:
            rmin, rmax = room_box(room_w, 2.4)
        self.tb = ToyBackend(repo_root=REPO_ROOT, seed=seed, room_min=rmin, room_max=rmax)
        self.tb.initialize(_nob)
        self.frame = 0
        self.t = 0.0
        self.cmd("set_preset", {"preset": preset})
        self.cmd("range", {"on": True})
        self.step(1)

    def cmd(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.tb.apply_command(name, args or {}, frame=self.frame, busy_cb=_nob)

    def step(self, n: int = 1) -> Any:
        out = None
        for _ in range(n):
            out = self.tb.step(5, DT, self.frame, self.t, busy_cb=_nob)
            self.frame += 1
            self.t += TICK_S
        return out

    @property
    def rw(self) -> rw_mod.RangeWorld:
        return self.tb._range

    @property
    def body(self) -> Any:
        return self.tb._bodies[0]

    def launch(
        self,
        level: int | str,
        kit: dict[str, int],
        launcher: str,
        pull: float,
        ang_deg: float,
        *,
        hold: bool = False,
        preset: int | None = None,
    ) -> dict[str, Any]:
        if preset is not None:
            self.cmd("set_preset", {"preset": preset})
        if isinstance(level, str):
            # A long course: the full kit of the flight proofs, and the course open by the test hook
            # (a player's courses use his own kit and open by his clears)
            self.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **kit, "open": 6})
            self.cmd("range_level", {"course": level, "launcher": launcher})
        else:
            self.cmd("range_kit", {**ZERO_KIT, **kit, "open": 6})
            self.cmd("range_level", {"level": level, "launcher": launcher})
        self.step(1)
        a = math.radians(ang_deg)
        res = self.cmd(
            "range_launch",
            {"dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher, "hold": bool(hold)},
        )
        assert res.ok and res.result.get("launched"), res
        return res.result


@pytest.mark.parametrize(
    "mat,level,kit,launcher,pull,ang,expected_min_slabs",
    [
        ("cardboard", 0, {}, "sling", 0.70, 20.0, 4),
        ("glass", 1, {"helmet": 1}, "sling", 0.70, 65.0, 8),
        ("wood", 4, {"helmet": 2, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.80, -6.0, 4),
        ("brick", 3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.80, 12.0, 10),
    ],
)
def test_all_four_barrier_materials_spawn_real_slabs_with_exact_momentum_and_wire_codec(
    mat: str,
    level: int,
    kit: dict[str, int],
    launcher: str,
    pull: float,
    ang: float,
    expected_min_slabs: int,
) -> None:
    r = _Rig(preset=1)
    r.launch(level, kit, launcher, pull, ang)
    saw_ext = False
    max_slabs = 0
    for _ in range(360):
        out = r.step(1)
        if r.rw.slabs.slabs:
            max_slabs = max(max_slabs, len(r.rw.slabs.slabs))
            exts = [e for e in out.extensions if e.ext_id == rhit.EXT_RANGE_SLABS]
            assert len(exts) == 1
            decoded = rhit.unpack_range_slabs_ext(exts[0].payload)
            assert len(decoded) == len(r.rw.slabs.slabs)
            assert any(d["mat"] == mat for d in decoded)
            saw_ext = True
        if r.rw.phase == "tally":
            break
    lr = r.rw.last_run or {}
    assert lr.get("result") == "clear", (mat, lr.get("result"), lr.get("part"), lr.get("why"))
    assert saw_ext and max_slabs >= expected_min_slabs, (mat, max_slabs)
    # Verify exact Newton 3rd-law momentum conservation at barrier break
    assert r.rw.slabs.last_break_momentum, "expected break momentum record"
    for rec in r.rw.slabs.last_break_momentum.values():
        assert rec["j_transfer_ns"] > 5.0
        assert abs(rec["slab_momentum_ns"] - rec["j_transfer_ns"]) < 1e-3, rec
    # Again clears slabs completely and sends zero EXT_RANGE_SLABS bytes
    assert r.cmd("range_again").ok
    out_after = r.step(1)
    assert len(r.rw.slabs.slabs) == 0
    assert not any(e.ext_id == rhit.EXT_RANGE_SLABS for e in out_after.extensions)


def test_real_slab_physically_collides_with_boop_and_exchanges_momentum() -> None:
    """After breaking a barrier, a real toppling/rebounding slab collides back with Boop."""
    r = _Rig(preset=1)
    # Stage 4 Brick Wall: heavy brick wall breaks, top courses tumble & backstop rebounds bricks into Boop
    r.launch(3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.85, 12.0)
    for _ in range(360):
        r.step(1)
        if r.rw.phase == "tally":
            break
    # Also step 30 frames into tally (rebounding bricks keep simulating physically after run ends)
    r.step(30)
    assert r.rw.slabs.boop_hits_total > 0, (
        "expected a live physical brick slab to collide back with Boop after break"
    )
    assert any(s.hit_boop_count > 0 for s in r.rw.slabs.slabs)


def test_near_miss_cracks_appear_above_45_pct_and_stay_after_again() -> None:
    """A non-breaking hit reaching >= 45% of need_n records visual crack damage. The barrier keeps
    it after Again (2026-12-08, tests/server/test_range_carry.py); the test hook ``carry: False``
    makes the barrier whole."""
    r = _Rig(preset=1)
    # Stage 1 Cardboard Door weak hit (pull=0.50 -> ~55-75% of 1200 N, does not break)
    r.launch(0, {}, "sling", 0.50, 20.0)
    saw_damage = False
    for _ in range(240):
        r.step(1)
        dmg = r.rw.scene().get("damage") or {}
        if "door" in dmg and dmg["door"]["share"] >= 0.45:
            saw_damage = True
        if r.rw.phase == "tally":
            break
    lr = r.rw.last_run or {}
    assert lr.get("result") == "weak", lr
    assert saw_damage, f"expected near-miss crack on S1 door, got damage={r.rw.scene().get('damage')}"
    # No slabs spawned on a non-breaking near miss
    assert len(r.rw.slabs.slabs) == 0
    # The barrier keeps the crack on Again: no crack of a new hit yet, one kept mark, a lower need
    assert r.cmd("range_again").ok
    kept = r.rw.scene().get("damage") or {}
    assert set(kept) == {"door"} and kept["door"]["share"] == 0.0 and len(kept["door"]["marks"]) == 1
    assert 0.0 < kept["door"]["carry"] <= 0.70 and kept["door"]["need_n"] < kept["door"]["need_base"]
    # The test hook makes each try start whole
    assert r.cmd("range_kit", {"carry": False}).ok
    assert r.rw.scene().get("damage") == {}


def test_fast_run_end_under_2s_and_instant_mid_flight_r_bit_exact() -> None:
    """Run ends in < 2.0 s after Boop comes to rest anywhere; mid-flight Again (R) is immediate & bit-exact."""
    r = _Rig(preset=1)
    # Check both a breaking clear (S1) and a grounded non-breaking landing (S1 weak)
    for pull in (0.70, 0.45):
        r.launch(0, {}, "sling", pull, 20.0)
        last_moving_t = 0.0
        end_t = None
        for _ in range(400):
            r.step(1)
            vcom = r.rw._w_com32 @ r.body.vel
            sp = float(np.linalg.norm(vcom))
            if r.rw.run is not None and sp >= rw_mod.REST_SPEED_MPS:
                last_moving_t = r.rw.run.time_s
            if r.rw.phase == "tally":
                end_t = float((r.rw.last_run or {}).get("time_s", 0.0))
                break
        assert end_t is not None
        assert (end_t - last_moving_t) < 2.0, f"pull={pull} took {end_t - last_moving_t:.2f}s after rest"

    # Mid-flight R (range_again) immediately restores room phase and makes next run bit-exact
    assert r.cmd("range_again").ok
    r.launch(0, {}, "sling", 0.70, 20.0)
    r.step(22)
    assert r.rw.phase == "flight"
    pos_a = r.body.pos.copy()
    vel_a = r.body.vel.copy()
    assert r.cmd("range_again").ok
    assert r.rw.phase == "room"
    assert len(r.rw.slabs.slabs) == 0
    r.launch(0, {}, "sling", 0.70, 20.0)
    r.step(22)
    assert np.array_equal(r.body.pos, pos_a)
    assert np.array_equal(r.body.vel, vel_a)


def test_all_six_stages_clear_window_for_all_four_materials_and_full_pull_fails() -> None:
    """Every stage 1-6 clears in a sensible pull window for all 4 materials, and a too-hard pull fails.
    Since the hurt window (docs/worklog/opus-hurt-window.md) the launch is gentle on the body: a too-hard
    pull fails at the barrier or after it, and in the launcher only in its red zone on the gauge."""
    r = _Rig(preset=1)
    for preset in (0, 1, 2, 3):
        for lv_idx, row in enumerate(rl.LEVELS):
            tcfg = row["tests"]
            kit = dict(tcfg["kit"])
            ln, _pl, ang, _h = tcfg["clear"]
            # Check sensible pull window [0.60..0.94] finds at least one clean clear
            # (Dough on S3 Bell has lower trampoline bounce so allow +6 deg launch angle)
            cleared = False
            angs = (ang, ang + 6.0) if (preset == 3 and lv_idx == 2) else (ang,)
            for a_try in angs:
                for pull in (0.65, 0.70, 0.75, 0.80, 0.82, 0.85, 0.90, 0.94):
                    r.launch(lv_idx, kit, ln, pull, a_try, preset=preset)
                    for _ in range(360):
                        r.step(1)
                        if r.rw.phase == "tally":
                            break
                    if (r.rw.last_run or {}).get("result") == "clear":
                        cleared = True
                        break
                if cleared:
                    break
            # Jelly (0) on Stage 6 is designed to crush/tear with standard kit (docs/RANGE.md);
            # all other 23 stage x material pairs clear cleanly in a sensible pull window.
            if not (preset == 0 and lv_idx == 5):
                assert cleared, f"preset={preset} stage={lv_idx+1} found no clear in sensible pull window"

    # Too hard, on Gummy (tests/server/measure_hurt_window.py, 2026-12-08; Body 2, 2026-12-09). The
    # Sling's full pull on stages 1 and 2 is in its red zone. On stages 3 to 6 a pull under the red zone
    # fails in flight: at the barrier or after it. The stage's own least launcher with its own kit leaves
    # him whole at a full pull on stages 3 and 5: there less gear (a kit of the middle of the track) makes
    # the too-hard band. On stage 6 Body 2's full pull tears an arm at the wall.
    mid = {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1}
    too_hard = [
        (0, dict(rl.LEVELS[0]["tests"]["kit"]), "sling", 1.00, 20.0, "launch"),
        (1, dict(rl.LEVELS[1]["tests"]["kit"]), "sling", 1.00, 65.0, "launch"),
        (2, mid, "cannon", 0.85, 20.0, "flight"),  # the backstop after the bell
        (3, dict(rl.LEVELS[3]["tests"]["kit"]), "cannon", 0.95, 12.0, "flight"),  # the bricks
        (4, mid, "cannon", 0.90, -6.0, "flight"),  # the shutter
        (5, dict(rl.LEVELS[5]["tests"]["kit"]), "cannon", 1.00, 5.0, "flight"),  # the wall: an arm tears
    ]
    for lv_idx, kit, ln, pull, ang, where in too_hard:
        r.launch(lv_idx, kit, ln, pull, ang, preset=1)
        for _ in range(360):
            r.step(1)
            if r.rw.phase == "tally":
                break
        lr = r.rw.last_run or {}
        assert lr.get("result") in ("ko", "pop"), f"stage={lv_idx+1} pull={pull}: {lr.get('result')}"
        in_launch = str(lr.get("why", "")).endswith("_launch")
        assert in_launch == (where == "launch"), f"stage={lv_idx+1} pull={pull}: {lr.get('why')} (expected: {where})"


def test_finding_a_viaduct_reliable_clear_on_both_gummy_and_rubber() -> None:
    """Finding (a): Clean Brick Viaduct flights clear reliably without post-break backstop KO."""
    cases = [
        # Gummy (preset=1): 9/9 full grid across pull 0.80..0.88 and dive-close 84..89 m. Since the hurt
        # window (docs/worklog/opus-hurt-window.md: the head's limit 60 J/kg with this helmet) a pull of
        # 0.75 knocks him out on the bricks or on the landing after them. On the compiled core (the
        # page, 2026-12-09) each pull from 0.79 to 0.89 in steps of 0.01 clears at 84, 86, 88 and 89 m.
        # 90 m is the far edge: there 0.85 tears the right arm and 0.90 knocks him out (0.84 and 0.86 clear)
        *((1, p, dc) for p in (0.80, 0.85, 0.88) for dc in (84.0, 88.0, 89.0)),
        # Rubber (preset=2): clean flights across 0.75..0.82 clear with zero backstop KO
        (2, 0.75, 90.0),
        (2, 0.80, 86.0),
        (2, 0.82, 82.0),
        (2, 0.82, 86.0),
        (2, 0.82, 90.0),
    ]
    r_by_preset: dict[int, _Rig] = {}
    for preset, pull, dc in cases:
        r = r_by_preset.setdefault(preset, _Rig(preset=preset))
        r.launch("viaduct", {}, "cannon", pull, 24.0, preset=preset)
        held = False
        t = 0.0
        while r.rw.phase == "flight" and t < 20.0:
            d = float(r.rw._com[0] - r.rw.rig_origin()[0])
            br = sum(1 for g in r.rw.pieces.goals() if g.met)
            sup = bool(r.body.touching_support)
            want = (34.0 <= d < dc and br == 0) or (br > 0 and not sup)
            if want != held:
                r.cmd("range_hold", {"on": want})
                held = want
            r.step(1)
            t += TICK_S
        lr = r.rw.last_run or {}
        assert lr.get("result") == "clear", (
            f"preset={preset} pull={pull} dc={dc} -> {lr.get('result')} part={lr.get('part')} why={lr.get('why')}"
        )


def test_finding_b_broken_leg_consistent_across_room_widths_and_jitter() -> None:
    """Finding (b): S3 0.80 5.0 hold=True breaks leg_l reliably across room_width/open_x & float jitter.
    (Body 2 with no ring-out split, 2026-12-09; Body 2 before: 0.75 at 0 deg; Body 1: 0.62 at -5 deg.)"""
    kit = {"helmet": 2, "kneepads": 0, "sling": 1, "cannon": 2, "chestpad": 2}
    for rw_m in (1.5, 1.8, 2.0, 2.4):
        r = _Rig(seed=1, preset=1, room_w=rw_m)
        r.launch(2, kit, "cannon", 0.80, 5.0, hold=True)
        for _ in range(240):
            r.step(1)
            if r.rw.phase == "tally":
                break
        lr = r.rw.last_run or {}
        assert lr.get("result") == "pop" and lr.get("part") == "leg_l", (rw_m, lr.get("result"), lr.get("part"))


def test_finding_d_limp_boop_sinks_through_fan_and_ends_on_ground() -> None:
    """Finding (d): A knocked-out limp Boop over a fan column must not hover 14 s; he sinks to the ground."""
    for course, fan_x in (("viaduct", 62.0), ("field", 40.0)):
        r = _Rig(preset=1)
        r.launch(course, {}, "cannon", 0.80, 24.0)
        r.step(10)
        assert r.rw.run is not None
        # Place knocked-out limp Boop directly above the fan centre at y = 10 m
        ox, oy = r.rw.rig_origin()
        com_now = r.rw._com.copy()
        shift = np.array([ox + fan_x - com_now[0], oy + 10.0 - com_now[1], -com_now[2]], dtype=np.float32)
        r.body.pos += shift[None, :]
        r.body.vel[:] = 0.0
        r.rw.run.gave.append(0)
        r.rw.run.gave_how[0] = "crush"
        r.rw.run.gave_share[0] = 1.2
        r.rw.run.gave_when[0] = "flight"
        r.rw.run.ko = True
        r.rw.run.fail_s = 0.0
        r.rw.limp = True
        r.rw.hold = False
        t0 = r.rw.run.time_s
        for _ in range(int(15.0 * 60)):
            r.step(1)
            if r.rw.phase == "tally":
                break
        assert r.rw.phase == "tally"
        lr = r.rw.last_run or {}
        elapsed = float(lr.get("time_s", 99.0)) - t0
        final_y = float(r.rw._com[1]) - oy
        assert final_y < 0.75, f"{course}: limp Boop still in mid-air at y={final_y:.2f}m"
        assert elapsed < 9.0, f"{course}: limp Boop hung in fan for {elapsed:.2f}s (should sink well before 14s)"


def test_live_play_s6_window_and_natural_material_tears() -> None:
    """Live-play Findings #2 & #3:
    - Stage 6 has a contiguous >=0.20 clear window for Gummy (0.75..0.95 at an aim of 10 deg) and clears on
      Rubber & Dough.
    - Arriving player without Spring Guards (kneepads=1) gets honest primary leg tear, never masked by a later head hit.
    - Jelly full pull on Stage 6 at 5, 12, and 20 deg tears arm_l (pop / tear_launch) with real detached limb.
    """
    top_kit = dict(rl.LEVELS[5]["tests"]["kit"])

    # 1. Stage 6 contiguous clear band on Gummy (0.75..0.95) + Rubber (0.80) + Dough (0.70 / 0.95). Body 2
    # (2026-12-09): at 10 deg 0.75 to 1.00 clear; at 5 deg 0.80 to 0.95 (0.75 leaves the bricks whole)
    r = _Rig(preset=1)
    for pull in (0.75, 0.80, 0.85, 0.90, 0.95):
        r.launch(5, top_kit, "cannon", pull, 10.0)
        for _ in range(360):
            r.step(1)
            if r.rw.phase == "tally":
                break
        assert (r.rw.last_run or {}).get("result") == "clear", (pull, r.rw.last_run)

    # 2. Missing Spring Guards (kneepads=1) reports primary launch leg tear, not secondary glass head crush.
    # Since the hurt window (range_levels.LAUNCH_HOLD) the Super Coil's red zone for his legs starts at
    # 0.85 with that kit: a pull of 0.90 is in it
    r_no_kp = _Rig(preset=1)
    r_no_kp.launch(5, {**top_kit, "kneepads": 1}, "cannon", 0.90, 5.0)
    for _ in range(240):
        r_no_kp.step(1)
        if r_no_kp.rw.phase == "tally":
            break
    lr_kp = r_no_kp.rw.last_run or {}
    assert lr_kp.get("result") == "pop" and lr_kp.get("part") in ("leg_l", "leg_r"), lr_kp

    # 3. Jelly full pull on Stage 6 at 5, 12, and 20 deg naturally tears an arm (triggers material advice)
    r_j = _Rig(preset=0)
    for ang in (5.0, 12.0, 20.0):
        r_j.launch(5, top_kit, "cannon", 1.00, ang)
        for _ in range(240):
            r_j.step(1)
            if r_j.rw.phase == "tally":
                break
        lr_j = r_j.rw.last_run or {}
        assert lr_j.get("result") == "pop", (ang, lr_j)
        assert lr_j.get("part") in ("arm_l", "arm_r"), (ang, lr_j)
        assert str(lr_j.get("why", "")).startswith("tear"), (ang, lr_j)
        assert r_j.body.hurt is not None and bool(r_j.body.hurt.detached), (ang, "expected detached limb")


def test_near_miss_crack_pull_band_on_glass_and_timber_matches_brick() -> None:
    """Job 3c: Near-miss crack pull bands on Stage 2 (glass) and Stage 5 (timber) match Stage 4 (brick)."""
    r = _Rig(preset=1)

    def crack_span(level: int, kit: dict[str, int], launcher: str, ang: float) -> tuple[float, list[float]]:
        cracked: list[float] = []
        for p100 in range(40, 74, 2):
            p = p100 / 100.0
            r.launch(level, kit, launcher, p, ang)
            for _ in range(300):
                r.step(1)
                if r.rw.phase == "tally":
                    break
            g = ((r.rw.last_run or {}).get("goals") or [{}])[0]
            dmg = r.rw.scene().get("damage") or {}
            if dmg and not g.get("met"):
                cracked.append(p)
        span = round(max(cracked) - min(cracked), 2) if len(cracked) >= 2 else 0.0
        return span, cracked

    brick_span, brick_p = crack_span(3, dict(rl.LEVELS[3]["tests"]["kit"]), "cannon", 12.0)
    glass_span, glass_p = crack_span(1, dict(rl.LEVELS[1]["tests"]["kit"]), "sling", 65.0)
    wood_span, wood_p = crack_span(4, dict(rl.LEVELS[4]["tests"]["kit"]), "cannon", -6.0)
    # The brick's band of cracks with no clear: 0.50 to 0.64 on Body 1, 0.52 to 0.64 on Body 2
    # (2026-12-09: 0.50 leaves the bricks whole)
    assert brick_span >= 0.12, (brick_span, brick_p)
    assert glass_span >= brick_span, f"S2 glass crack span {glass_span} ({glass_p}) < S4 brick {brick_span}"
    assert wood_span >= brick_span, f"S5 timber crack span {wood_span} ({wood_p}) < S4 brick {brick_span}"
