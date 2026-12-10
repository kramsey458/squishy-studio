"""The Far Field (server/range_far.py, docs/RANGE.md "The Far Field").

The data and the pure functions, then the real sim: the moving origin, TENSE, the pond, a stretch
catcher, the gale, the rail and one whole flight past 1 km.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from range_flight_proof import TICK_S, DirectRunner  # noqa: E402

from server import range_far as rfar  # noqa: E402
from server import range_flight as rf  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import range_world as RW  # noqa: E402
from server import body2 as body2_mod  # noqa: E402
from server import soft_core  # noqa: E402

GEAR2 = {"helmet": 2, "kneepads": 2, "chestpad": 2}


# ---------------------------------------------------------------------------
# The data
# ---------------------------------------------------------------------------


def test_the_laps_double_and_each_distance_has_one_band() -> None:
    assert rfar.lap_of(0.0)[0] == -1 and rfar.band_at(rfar.FAR_FROM_M - 0.01) == "yard"
    start = rfar.FAR_FROM_M
    for n in range(8):
        s, length = rfar.lap_span(n)
        assert s == pytest.approx(start) and length == pytest.approx(rfar.LAP0_M * rfar.LAP_GROW**n)
        assert rfar.lap_of(s)[0] == n and rfar.lap_of(s + length - 1e-6)[0] == n
        start = s + length
    # The bands of one lap cover it with no hole and no overlap
    at = 0.0
    for kind, a, b in rfar.LAP_BANDS:
        assert kind in rfar.BANDS and a == pytest.approx(at) and b > a
        at = b
    assert at == pytest.approx(1.0)
    kinds = {k for k, _a, _b in rfar.LAP_BANDS}
    assert {"pond", "meadow", "ice", "hills"} <= kinds  # at least three bands that answer a soft body
    assert all(k in rfar.BAND_IDS for k in kinds)
    for d in (120.0, 150.0, 300.0, 5000.0, 123456.0):
        assert rfar.band_at(d) in kinds


def test_each_lap_has_one_chimney_and_the_first_laps_have_three_catchers_that_grow() -> None:
    for n in range(6):
        s, length = rfar.lap_span(n)
        x0, x1 = rfar.lap_chimney(n)
        assert s < x0 < x1 < s + length and x1 - x0 == pytest.approx(rfar.CHIMNEY_WIDTH_M)
        assert rfar.chimney_near(0.5 * (x0 + x1)) == pytest.approx((x0, x1))
        assert rfar.chimney_near(x1 + 30.0) is None
        cs = rfar.lap_catchers(n)
        # (only the first laps have catchers: a flight must end)
        assert len(cs) == (len(rfar.LAP_CATCHERS) if n < rfar.CATCH_LAPS else 0)
        assert all(s < c["x"] < s + length for c in cs)
    a, b = rfar.lap_catchers(0)[0], rfar.lap_catchers(3)[0]
    assert b["y"] > a["y"] and b["r"] > a["r"] and b["dv"] > a["dv"]
    # The chimneys become rare: the gap between two doubles with each lap
    gaps = [rfar.lap_chimney(n + 1)[0] - rfar.lap_chimney(n)[0] for n in range(5)]
    assert all(g2 > 1.9 * g1 for g1, g2 in zip(gaps, gaps[1:]))


def test_the_gale_the_thin_air_and_the_landmarks() -> None:
    assert rfar.gale_at(rfar.GALE_FLOOR_M - 1.0) == (-1, 0.0)
    # Two slopes: a steep one under the knee (the Hop Rail's height), a flat one over it
    w0 = rfar.gale_at(rfar.GALE_KNEE_M)[1]
    w1 = rfar.gale_at(rfar.GALE_KNEE_M + 100.0)[1]
    w2 = rfar.gale_at(rfar.GALE_KNEE_M + 200.0)[1]
    assert w0 == pytest.approx(rfar.GALE_LOW_PER_M * (rfar.GALE_KNEE_M - rfar.GALE_FLOOR_M))
    assert w1 - w0 == pytest.approx(rfar.GALE_PER_M * 100.0) and w2 - w1 == pytest.approx(w1 - w0)
    assert rfar.GALE_LOW_PER_M > rfar.GALE_PER_M and rfar.GALE_KNEE_M > rfar.GALE_FLOOR_M
    assert [rfar.gale_at(h + 1.0)[0] for h in rfar.CLOUD_DECKS_M] == list(range(len(rfar.CLOUD_DECKS_M)))
    assert rfar.rho_share(0.0) == 1.0 and rfar.rho_share(rfar.THICK_AIR_M) == 1.0
    assert rfar.rho_share(rfar.THICK_AIR_M + rfar.AIR_SCALE_M) == pytest.approx(math.exp(-1.0))
    assert rfar.rho_share(1.0e7) == rfar.RHO_MIN
    dists = [d for d, _k in rfar.LANDMARKS]
    assert dists == sorted(dists) and dists[0] <= 100.0 and max(dists) >= 10000.0
    assert {100.0, 1000.0, 10000.0} <= set(dists)
    assert len({k for _d, k in rfar.LANDMARKS}) == len(rfar.LANDMARKS)


def test_the_rail_tiers_are_three_machines_and_the_kit_row_agrees() -> None:
    assert len(rfar.RAIL_GAIN) == len(rfar.RAIL_LEN_M) == len(rfar.RAIL_NAMES) == 4
    assert rfar.RAIL_GAIN[0] == 1.0 and rfar.RAIL_LEN_M[0] == 0.0
    assert rfar.RAIL_GAIN[3] > rfar.RAIL_GAIN[2] > rfar.RAIL_GAIN[1] > 1.0
    assert rfar.RAIL_LEN_M[3] > rfar.RAIL_LEN_M[2] > rfar.RAIL_LEN_M[1] > 0.0
    row = rp.KIT["rail"]
    assert row["boost"] == "range_rail" and rp.kit_top("rail") == 3
    assert tuple(row["tier_names"][1:]) == tuple(rfar.RAIL_NAMES[1:])
    for tier in (1, 2, 3):
        # (the line gives the gain with one decimal, cut and not rounded up: "1.4 times" for 1.45)
        gain = f"{math.floor(rfar.RAIL_GAIN[tier] * 10) / 10:.1f}"
        assert f"{rfar.RAIL_LEN_M[tier]:.0f} m" in row["lines"][tier] and gain in row["lines"][tier]
    assert rp.boosts({"rail": 3}, 6)["range_rail"] == 3.0 and rp.boosts({}, 6)["range_rail"] == 0.0


def test_hello_gives_the_far_field_as_data() -> None:
    h = rfar.hello_json()
    json.dumps(h)  # plain data
    assert h["from_m"] == rfar.FAR_FROM_M and h["ext_id"] == rfar.EXT_RANGE_FAR == 0x0103
    assert h["landmarks"][0] == [100.0, "cone"] and len(h["bands"]) == len(rfar.LAP_BANDS)
    assert h["rail"]["len_m"] == list(rfar.RAIL_LEN_M)
    assert "range_tense" in RW.RANGE_COMMANDS
    # Your Track (machine-1, 2026-12-10): the yard is his track, and only his own pieces stand there
    field = rf.LONG_COURSES["field"]
    assert field["name"] == "Your Track" and field["field_sections"] == rf.FIELD_YARD_SECTIONS == 0
    assert not any(rf.field_section_rows(0)) and not any(rf.field_section_rows(1))


def test_the_extension_round_trip() -> None:
    far = rfar.FarField()
    far.reset(True, 3.0, 0.0)
    far.x0, far.y0 = 76288.0, 3456.0
    far.tense, far.stretch, far.rho, far.speed = 0.75, 1.5, 0.25, 222.5
    far.band, far.touching, far.skid, far.last_e, far.gale = "ice", True, True, 0.5, 2
    far.crew = 3
    out = rfar.unpack(far.pack())
    assert out["crew"] == 3
    assert out["x0"] == 76288.0 and out["y0"] == 3456.0  # float64 on the wire
    assert (out["tense"], out["stretch"], out["rho"], out["speed"]) == (0.75, 1.5, 0.25, 222.5)
    assert out["band"] == "ice" and out["flags"] == rfar.FLAG_TOUCH | rfar.FLAG_SKID
    assert out["catch"] == -1.0 and out["rail"] == -1.0 and out["e"] == 0.5 and out["gale"] == 2 and out["gust"] == 1.0
    ext = rfar.pack_far_ext(far)
    assert ext.ext_id == rfar.EXT_RANGE_FAR and len(ext.payload) == 52


def test_the_rebase_keeps_the_true_place_exact() -> None:
    far = rfar.FarField()
    far.reset(True, 2.0, 0.0)
    rng = np.random.default_rng(3)
    pos = (rng.random((200, 3)) * 2.0).astype(np.float32)
    pos[:, 0] += np.float32(1300.0)
    pos[:, 1] += np.float32(300.0)
    body = SimpleNamespace(pos=pos.copy(), cluster_centers=pos[:10].copy(), hurt=None)
    true_before = body.pos.astype(np.float64)
    dx, dy = far.rebase(body, body.pos.mean(axis=0))
    assert dx > 0 and dx % rfar.REBASE_M == 0 and dy > 0 and dy % rfar.REBASE_Y_M == 0
    assert (far.x0, far.y0) == (dx, dy)
    true_after = body.pos.astype(np.float64) + np.array([far.x0, far.y0, 0.0])
    # A shift by a power of two is exact in float32 at these sizes: not one bit of the place is lost
    assert np.array_equal(true_before, true_after)
    assert float(body.pos[:, 0].max()) < rfar.REBASE_AT_M and float(body.pos[:, 1].max()) < rfar.REBASE_Y_HI_M
    # Down again: the height comes home before he lands, so the floor is the solver's own plane
    body.pos[:, 1] -= np.float32(body.pos[:, 1].mean() - 20.0)
    _dx, dy2 = far.rebase(body, body.pos.mean(axis=0))
    assert dy2 < 0 and far.y0 == 0.0
    # A lost limb lies in the solver's frame: the origin stays
    body.pos[:, 0] += np.float32(2000.0)
    body.hurt = SimpleNamespace(detached_parts={3})
    assert far.rebase(body, body.pos.mean(axis=0)) == (0.0, 0.0)


# ---------------------------------------------------------------------------
# The real sim
# ---------------------------------------------------------------------------


def _fly(dr: DirectRunner, *, rail: int = 0, pull: float = 0.5, ang: float = 30.0, kit: dict | None = None) -> None:
    assert dr.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **GEAR2, **(kit or {}), "rail": rail}).ok
    assert dr.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
    a = math.radians(ang)
    assert dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": "cannon"}).ok


def _place(dr: DirectRunner, d: float, h: float, vx: float, vy: float) -> None:
    """Put the flying body at a distance and a height with a velocity (its shape and spin stay)."""
    rw, b = dr.rw, dr.body
    far = rw.far
    w = rw._w_com32
    com = (w @ b.pos).astype(np.float64)
    dx = np.float32(far.rig_x + d - far.x0 - com[0])
    dy = np.float32(far.floor_y + h - far.y0 - com[1])
    for arr in (b.pos, b.cluster_centers):
        arr[:, 0] += dx
        arr[:, 1] += dy
    b.vel[:] = b.vel - (w @ b.vel)[None, :] + np.array([vx, vy, 0.0], dtype=np.float32)[None, :]
    far.last_dist, far.last_h = d, h
    dr.tb._discontinuity_next = True


def _airborne(dr: DirectRunner) -> None:
    """A soft launch, flown until he is clear of the launcher."""
    _fly(dr)
    for _ in range(60):
        dr.step(1)
        if dr.rw._piston is None and dr.rw.far.height(dr.rw._com[1]) > 1.5:
            break
    assert dr.rw.phase == "flight"


def _touchdown(dr: DirectRunner, band_x: float, vx: float, vy: float, *, hold: bool, tense: bool, steps: int = 150) -> dict:
    """Drop him on a band and follow him: the top of the rebound, the speed kept, the state."""
    rw = dr.rw
    far = rw.far
    _airborne(dr)
    dr.cmd("range_hold", {"on": hold})
    dr.step(12)  # the pose settles
    _place(dr, band_x, 2.5, vx, vy)
    if tense:
        assert dr.cmd("range_tense", {"on": True}).ok
    touched = False
    top = 0.0
    vx_after = None
    crush = 0.0
    water = False
    for _ in range(steps):
        dr.step(1)
        if rw.phase != "flight":
            break
        crush = max(crush, float(rw.run.crush_share.max()))
        water = water or far.water
        if far.touching:
            touched = True
        elif touched:
            top = max(top, far.height(rw._com[1]))
            if vx_after is None:
                vx_after = float(rw._vcom[0])  # as he leaves the ground
    return {"touched": touched, "top": top, "vx": float(rw._vcom[0]) if vx_after is None else vx_after, "skips": far.best_skips,
            "water": water, "e": far.last_e, "crush": crush, "phase": rw.phase}


def _band_mid(kind: str, lap: int = 1) -> float:
    for b in rfar.lap_bands(lap):
        if b["kind"] == kind:
            return 0.5 * (b["x0"] + b["x1"])
    raise AssertionError(kind)


def test_a_yard_flight_does_not_touch_the_far_field() -> None:
    """The first FAR_FROM_M metres are the Field of before: no origin move, no own limit, no band."""
    dr = DirectRunner(seed=7, preset=1)
    _fly(dr, pull=0.45, ang=35.0, kit={"cannon": 1, "glide": 0})
    far = dr.rw.far
    assert far.on and far.rail_tier == 0
    seen = set()
    for _ in range(240):
        dr.step(1)
        seen.add(far.band)
        assert far.x0 == 0.0 and far.y0 == 0.0 and far.v_lim == 0.0 and far.rho == 1.0 and far.wind == 0.0
        if dr.rw.phase != "flight":
            break
    assert seen == {"yard"}
    # A stage never has it on
    assert dr.cmd("range_level", {"level": 1}).ok
    assert not dr.rw.far.on


def test_tense_bounces_and_limp_slides() -> None:
    dr = DirectRunner(seed=7, preset=1)
    x = _band_mid("turf")
    soft = _touchdown(dr, x, 14.0, -7.0, hold=False, tense=False)
    dr.cmd("range_again", {})
    dr.step(2)
    stiff = _touchdown(dr, x, 14.0, -7.0, hold=False, tense=True)
    assert soft["touched"] and stiff["touched"]
    assert stiff["e"] > soft["e"] + 0.2
    assert stiff["top"] > 2.0 * max(0.2, soft["top"])  # a high bounce against a low one
    assert stiff["skips"] >= 1
    # Neither is a hard landing at this speed: the spring back is the whole body's push
    assert stiff["crush"] < 1.0 and soft["crush"] < 1.0


def test_the_meadow_is_a_trampoline_and_the_ice_keeps_his_speed() -> None:
    dr = DirectRunner(seed=7, preset=1)
    meadow = _touchdown(dr, _band_mid("meadow"), 12.0, -9.0, hold=False, tense=True)
    dr.cmd("range_again", {})
    dr.step(2)
    turf = _touchdown(dr, _band_mid("turf"), 12.0, -9.0, hold=False, tense=True)
    dr.cmd("range_again", {})
    dr.step(2)
    ice = _touchdown(dr, _band_mid("ice"), 16.0, -3.0, hold=False, tense=False)
    dr.cmd("range_again", {})
    dr.step(2)
    grass = _touchdown(dr, _band_mid("turf"), 16.0, -3.0, hold=False, tense=False)
    assert meadow["top"] > 1.5 * turf["top"] and meadow["top"] > 3.0
    assert meadow["crush"] <= turf["crush"]  # the meadow gives way under him
    assert ice["vx"] > grass["vx"] + 2.0 and ice["vx"] > 13.0


def test_the_pond_skips_a_flat_body_and_takes_a_tucked_one() -> None:
    dr = DirectRunner(seed=7, preset=1)
    x = rfar.lap_bands(1)[0]["x0"] + 12.0
    assert rfar.band_at(x) == "pond"
    flat = _touchdown(dr, x, 22.0, -5.0, hold=True, tense=False)
    dr.cmd("range_again", {})
    dr.step(2)
    ball = _touchdown(dr, x, 22.0, -5.0, hold=False, tense=False)
    assert flat["skips"] >= 1 and flat["top"] > 0.8 and flat["vx"] > 15.0
    assert ball["water"] and ball["skips"] == 0 and ball["top"] < 0.8
    assert flat["crush"] < 1.0 and ball["crush"] < 1.0


def test_a_stretch_catcher_flings_him_and_does_not_hurt_him() -> None:
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    far = rw.far
    c = rfar.lap_catchers(0)[0]
    _airborne(dr)
    crush0 = float(rw.run.crush_share.max())
    _place(dr, c["x"] - 3.0, c["y"], 18.0, 0.0)
    v0 = np.array(rw._w_com32 @ dr.body.vel, dtype=np.float64)
    seen_stretch = 1.0
    v1 = v0
    for _ in range(int((rfar.CATCH_S + 0.4) / TICK_S)):
        dr.step(1)
        seen_stretch = max(seen_stretch, far.stretch)
        v = np.array(rw._w_com32 @ dr.body.vel, dtype=np.float64)
        if math.hypot(v[0], v[1]) > math.hypot(v1[0], v1[1]):
            v1 = v  # the end of the band's pull
    assert far.catches == 1 and (0, 0) in far.caught
    gain = math.hypot(v1[0], v1[1]) - math.hypot(v0[0], v0[1])
    assert gain > 0.5 * rfar.CATCH_DV0_MPS * rfar.CATCH_LIMP_SHARE  # the air and the weight take some
    assert v1[1] > 1.5  # along the band: up and on (his weight takes about 4 m/s in the pull)
    assert seen_stretch > 1.5  # the drawn stretch of the catch
    # The catch adds under 8 percent of a limit (Body 1: under 5; Body 2, 2026-12-09: 5.1)
    assert float(rw.run.crush_share.max()) <= crush0 + 0.08 and not rw.run.gave
    # The same catcher catches one time in a run
    _place(dr, c["x"] - 3.0, c["y"], 18.0, 0.0)
    dr.step(30)
    assert far.catches == 1


def test_a_chimney_lifts_a_spread_body_into_the_gale() -> None:
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    far = rw.far
    x0, _x1 = rfar.lap_chimney(1)
    _airborne(dr)
    dr.cmd("range_hold", {"on": True})
    dr.step(12)
    _place(dr, x0 - 4.0, 14.0, 14.0, -1.0)
    updraft = False
    top = 0.0
    top_wind = 0.0
    for _ in range(int(14.0 / TICK_S)):
        dr.step(1)
        if rw.phase != "flight":
            break
        updraft = updraft or far.in_updraft
        top = max(top, far.height(rw._com[1]))
        top_wind = max(top_wind, far.wind)
    assert updraft and top > rfar.GALE_FLOOR_M + 20.0 and top_wind > 10.0
    assert float(rw._vcom[0]) > 14.0 + 3.0  # the gale took him along


def test_the_rail_carries_him_to_its_speed_with_the_launchers_own_push() -> None:
    def launch(rail: int) -> dict:
        dr = DirectRunner(seed=7, preset=1)
        _fly(dr, rail=rail, pull=0.7, ang=40.0, kit={"cannon": 2, "glide": 1})
        rw = dr.rw
        out = {"speeds": [], "crush": [], "start": -1, "end": -1, "gave": []}
        for k in range(int(14.0 / TICK_S)):
            dr.step(1)
            if rw.phase != "flight":
                break
            out["speeds"].append(float(np.hypot(rw._vcom[0], rw._vcom[1])))
            out["crush"].append(float(rw.run.crush_share.max()))
            out["gave"] = list(rw.run.gave)
            if rw.far.rail_left > 0.0:
                if out["start"] < 0:
                    out["start"] = k
                    out["top"] = rw.far.rail_top
                assert rw.far.spread_share(rw._vcom) == 0.0  # the rail's shield: no spread, no wind
            elif out["start"] >= 0:
                out["end"] = k
                break
        return out

    plain = launch(0)
    rail = launch(2)
    k0, k1 = rail["start"], rail["end"]
    assert plain["start"] < 0 and k0 > 0 and k1 > k0
    # The same pull gives the same launch: up to the rail the two flights are one
    assert plain["speeds"][: k0 + 1] == rail["speeds"][: k0 + 1] and plain["crush"][: k0 + 1] == rail["crush"][: k0 + 1]
    v_launch = rail["top"] / rfar.RAIL_GAIN[2]  # the speed that the launcher gave him
    assert max(plain["speeds"][k0 : k0 + 3]) == pytest.approx(v_launch, rel=0.03)
    assert rail["speeds"][k1] == pytest.approx(rfar.RAIL_GAIN[2] * v_launch, rel=0.04)
    # The rail strains nothing: under 8 percent of a limit (Body 1: under 5; Body 2, 2026-12-09: 5.9)
    assert rail["crush"][k1] - rail["crush"][k0] < 0.08 and not rail["gave"]


def test_a_zip_rail_flight_goes_past_one_kilometre_and_the_distance_is_true() -> None:
    """One whole flight of a player who only holds the spread key (about 20 s of wall time)."""
    dr = DirectRunner(seed=7, preset=1)
    # Pull 0.75: in the cannon's good zone for Body 2 (at 0.85 the top of the zone is 0.794, 2026-12-09)
    _fly(dr, rail=2, pull=0.75, ang=40.0, kit={"cannon": 3, "glide": 2})
    rw = dr.rw
    far = rw.far
    t = 0.0
    top_stretch = 1.0
    moved = False
    last_true = 0.0
    while rw.phase == "flight" and t < rf.FIELD_RUN_MAX_S + 5.0:
        if t >= 1.2 and not rw.hold and not dr.body.touching_support:
            dr.cmd("range_hold", {"on": True})
        dr.step(1)
        t += TICK_S
        top_stretch = max(top_stretch, far.stretch)
        true_x = far.dist(rw._com[0])
        assert true_x > last_true - 60.0  # the origin's move never shows in the true place
        last_true = true_x
        moved = moved or far.x0 > 0.0
        assert abs(float(rw._com[0]) - far.rig_x) < rfar.REBASE_AT_M + 200.0  # the solver stays near its origin
    run = rw.last_run
    assert run and run["result"] == "field" and not run.get("gave")
    m = run["measures"]
    assert m["distance_m"] > 1000.0 and moved
    assert m["distance_m"] == pytest.approx(last_true, abs=3.0)
    assert m["max_height_m"] > rfar.GALE_FLOOR_M and m["top_speed_mps"] > 45.0
    assert top_stretch > 1.05
    # A ride ends by itself, before the run's cap. Body 1 came to rest after 130 s and 4.4 km. Body 2
    # glides further with the spread key: on a Zip Rail of x1.9 219 s and 6.1 km for the same pay.
    # The Zip Rail of x2.4 (2026-12-09): 127 s and 4.9 km
    assert t < 150.0
    pay = sum(ln["cents"] for ln in run["pay"]["lines"]) / 100.0
    # The first Zip Rail flight, with its first medals, pays well. Until machine-2 it stayed under the
    # Sky Rail's price ($640). His track pays by distance now (server/machine.py distance_pay): this
    # flight of several km pays about $1150, and it stays under the machine's dearest step
    from server import machine as mc

    assert 150.0 < pay < max(float(p) for row in mc.STEPS.values() for _n, _s, p in row)
    # Again: the origin is home and the next launch is the launch of before
    dr.cmd("range_again", {})
    dr.step(2)
    assert far.x0 == 0.0 and far.y0 == 0.0 and far.catches == 0


def test_the_fields_pay_grows_with_distance_and_does_not_flood_the_shop() -> None:
    # His track pays by distance (machine-2, 2026-12-10): each metre pays, a far one less than a near
    # one, and a farther machine always pays more. The flat bands of the Far Field (their reason was
    # the dream items of the stages' shop) are gone: the machine's own steps are the long goals now
    from server import machine as mc

    def pay(d: float) -> float:
        rec = {"level": "field", "result": "field", "measures": {"distance_m": d, "air_time_s": 0.0}}
        return rp.run_pay(rec, 0).total

    ds = (32.0, 100.0, 1000.0, 3000.0, 10000.0)
    pays = [pay(d) for d in ds]
    assert pays == sorted(pays) and len(set(pays)) == len(ds)
    assert [p / d for p, d in zip(pays, ds)] == sorted((p / d for p, d in zip(pays, ds)), reverse=True)
    assert pays[0] >= 8.0  # the bare sling's first run pays for a first piece within two runs
    steps = [float(p) for row in mc.STEPS.values() for _n, _s, p in row if p]
    assert pays[3] < 0.15 * max(steps)  # a 3 km machine saves several runs for its dearest step
    assert pays[4] < max(steps)  # no one flight of 10 km buys the dearest step


def test_the_gust_dies_and_the_extension_tells_the_page() -> None:
    far = rfar.FarField()
    far.reset(True, 0.0, 0.0)
    assert far.gust() == 1.0
    far.flight_s = rfar.GALE_GUST_S
    assert far.gust() == 1.0
    far.flight_s = rfar.GALE_GUST_S + 0.5 * rfar.GALE_FADE_S
    assert far.gust() == pytest.approx(0.5)
    assert rfar.unpack(far.pack())["gust"] == pytest.approx(0.5, abs=0.003)
    far.flight_s = rfar.GALE_GUST_S + rfar.GALE_FADE_S + 30.0
    assert far.gust() == 0.0
    # High over the field, far from a chimney: the air is still when the gust is over
    pts = np.array([[rfar.FAR_FROM_M + 2000.0, 300.0, 0.0]], dtype=np.float32)
    assert rfar.chimney_near(rfar.FAR_FROM_M + 2000.0) is None
    still = far.wind_at(pts)
    assert still is None or float(np.abs(still).max()) == 0.0
    far.flight_s = 10.0
    blow = far.wind_at(pts)
    assert blow is not None and float(blow[0, 0]) == pytest.approx(float(rfar.gale_speed(300.0)), rel=1e-6)
    assert float(blow[0, 1]) < 0.0  # the wind sinks
    # A new launch starts a new gust
    far.flight_s = 400.0
    far.start_rail(np.array([20.0, 10.0, 0.0]))
    assert far.flight_s == 0.0 and far.gust() == 1.0


# ---------------------------------------------------------------------------
# The compiled soft-body core (server/soft_core.py): the web page's path
# ---------------------------------------------------------------------------


def _native_core() -> soft_core.SoftCore | None:
    if soft_core.CORE is not None and soft_core.CORE.kind == "native":
        return soft_core.CORE
    try:
        return soft_core._load_native()
    except (FileNotFoundError, OSError):
        return None


NATIVE = _native_core()


@pytest.mark.skipif(NATIVE is None, reason="no native build (python scripts/build_softcore.py --native)")
def test_the_compiled_core_gives_the_flight_of_the_numpy_path_on_the_far_field() -> None:
    """The start of a Zip Rail flight with each path: the rail, the wind, the spread and TENSE.

    The web page runs the compiled core. Its gravity and air kernel does not know the Far Field's
    push (the rail, a catch), so the Far Field keeps the NumPy lines for that step. Before that
    rule the rail did nothing with the core (107 m in place of 328 m). The limits are those of
    tests/server/test_soft_core.py: native NumPy rounds a matrix product in another order.

    A third flight runs the native core with Body 2's own NumPy lines (server/body2.py ``project``)
    in place of its kernel (softcore/src/body2.rs ``b2_project``): the two give the same bits.
    """
    out = []
    for core, b2_lines in ((None, False), (NATIVE, False), (NATIVE, True)):
        old = soft_core.set_core(core)
        keep = body2_mod.soft_core
        if b2_lines:
            body2_mod.soft_core = SimpleNamespace(CORE=None)  # type: ignore[assignment]
        try:
            dr = DirectRunner(seed=7, preset=1)
            _fly(dr, rail=2, pull=0.75, ang=40.0, kit={"cannon": 3, "glide": 2})
            top = 0.0
            for k in range(420):
                if k == 80:
                    dr.cmd("range_hold", {"on": True})
                if k == 300:
                    dr.cmd("range_tense", {"on": True})
                dr.step(1)
                top = max(top, float(np.linalg.norm(dr.rw._vcom)))
            far = dr.rw.far
            out.append((dr.body.pos.copy(), far.dist(dr.rw._com[0]), top))
        finally:
            soft_core.set_core(old)
            body2_mod.soft_core = keep  # type: ignore[assignment]
    (p0, d0, top0), (p1, d1, top1), (p2, d2, top2) = out
    assert np.array_equal(p1, p2) and d1 == d2 and top1 == top2  # Body 2's kernel: the bits of its NumPy lines
    assert top0 > 60.0 and d0 > 300.0  # the rail took him on
    assert abs(d1 - d0) < 1.0 and abs(top1 - top0) < 0.5, (d0, d1, top0, top1)
    # Body 1: his place agreed to 5 cm (the distance above) and his shape to 1 cm. Body 2 (2026-12-09):
    # his place to 0.51 m and 0.24 m/s, his shape to 0.9 cm (median) and 3.5 cm (top). Its skin and
    # its breath grow the first tick's difference more than Body 1's clusters alone. Body 2 with no
    # ring-out split, on the Zip Rail of x2.4 at a pull of 0.75: 0.37 m, 0.76 m/s, 4.8 cm and 15.5 cm:
    # this test FAILS, and its limits stay (the orchestrator, 2026-12-09). The core against itself
    # with each vertex nudged by up to 1e-6 m at the launch gives 0.19 m, 0.62 m/s, 5.7 cm, 17.2 cm.
    # The shape is compared with the offset of the centres removed. The cause
    # is not the wind and not a band. It is BLAS in native NumPy: the products ``Wm_norm_T @ pos``
    # and ``pos.T @ WQ_flat`` (the cluster centres and the shape sums of toy_backend.py) add their
    # terms in another order than the core, which adds them one by one. The two paths differ by
    # 1e-5 m at the first tick, at rest in the launcher, and the steep wind makes that grow. The
    # page (Pyodide, NumPy with no BLAS) gives the same bits with each path for a full flight:
    # tests/tools_mac/jobs/core_bench, the cases far_low, far_hop, far_sky and far_crew.
    diff = p0.astype(np.float64) - p1
    off = diff.mean(axis=0)
    gap = np.abs(diff).max(axis=1)
    shape = np.abs(diff - off[None, :]).max(axis=1)
    assert float(np.abs(off).max()) < 1.0 and float(gap.max()) < 1.0, (off.tolist(), float(gap.max()))
    assert float(np.median(shape)) < 0.01 and float(shape.max()) < 0.05, (float(np.median(shape)), float(shape.max()))


def test_the_band_crew_strings_more_laps_and_a_hit_makes_the_gust_longer() -> None:
    top = len(rfar.CREW_AT_KM)
    assert rfar.crew_level(0.0) == 0 and rfar.crew_level(1000.0 * rfar.CREW_AT_KM[0] - 1.0) == 0
    assert [rfar.crew_level(1000.0 * km) for km in rfar.CREW_AT_KM] == list(range(1, top + 1))
    assert list(rfar.CREW_AT_KM) == sorted(rfar.CREW_AT_KM)
    assert [rfar.crew_laps(k) for k in (-1, 0, 1, top, top + 3)] == [rfar.CATCH_LAPS, rfar.CATCH_LAPS, rfar.CATCH_LAPS + 1, rfar.CATCH_LAPS + top, rfar.CATCH_LAPS + top]
    reach = [rfar.crew_reach_m(k) for k in range(top + 1)]
    assert all(b > 1.9 * a for a, b in zip(reach, reach[1:]))  # each level doubles the land with bands
    assert rfar.lap_catchers(rfar.CATCH_LAPS) == []
    assert len(rfar.lap_catchers(rfar.CATCH_LAPS, rfar.crew_laps(1))) == len(rfar.LAP_CATCHERS)
    h = rfar.hello_json()["catch"]
    assert h["crew_at_km"] == list(rfar.CREW_AT_KM) and h["crew_dv_gain"] == rfar.CREW_DV_GAIN and h["crew_wind_s"] == rfar.CREW_WIND_S
    assert h["crew_gain_from_lap"] == rfar.CREW_GAIN_FROM_LAP
    # The harder fling is for the far bands only (2026-12-09): a band of the first laps flings as
    # with no crew, so the start of a flight is the same at each level
    assert 0 < rfar.CREW_GAIN_FROM_LAP < rfar.CATCH_LAPS
    assert [rfar.crew_dv_share(lap, top) for lap in range(rfar.CREW_GAIN_FROM_LAP)] == [1.0] * rfar.CREW_GAIN_FROM_LAP
    assert rfar.crew_dv_share(rfar.CREW_GAIN_FROM_LAP, 0) == 1.0
    assert rfar.crew_dv_share(rfar.CREW_GAIN_FROM_LAP, 2) == pytest.approx(1.0 + 2 * rfar.CREW_DV_GAIN)
    assert rfar.crew_dv_share(rfar.CATCH_LAPS + 2, top + 9) == pytest.approx(1.0 + top * rfar.CREW_DV_GAIN)
    # A hit on a band with a crew: a longer gust, and a harder fling in a far lap. With no crew the
    # gust is as before
    for crew, lap in ((0, 0), (2, 0), (2, rfar.CREW_GAIN_FROM_LAP)):
        dr = DirectRunner(seed=7, preset=1)
        rw = dr.rw
        far = rw.far
        c = rfar.lap_catchers(lap)[0]
        _airborne(dr)
        far.crew = crew
        assert far.gust_s == rfar.GALE_GUST_S
        _place(dr, c["x"] - 3.0, c["y"], 18.0, 0.0)
        for _ in range(30):
            dr.step(1)
            if far.catches:
                break
        assert far.catches == 1
        assert far.catch_dv == pytest.approx(c["dv"] * (1.0 + (rfar.CREW_DV_GAIN * crew if lap >= rfar.CREW_GAIN_FROM_LAP else 0.0)))
        assert far.gust_s == pytest.approx(rfar.GALE_GUST_S + rfar.CREW_WIND_S * crew)
        assert rfar.GALE_GUST_S + rfar.CREW_WIND_S * crew < rfar.GALE_GUST_MAX_S
        far.flight_s = far.gust_s
        assert far.gust() == 1.0
        # The next try starts with the plain gust
        dr.cmd("range_again", {})
        dr.step(2)
        assert far.gust_s == rfar.GALE_GUST_S and far.catches == 0


def test_a_flight_is_the_same_at_each_crew_level_until_the_far_bands() -> None:
    """The repair of the play-through's fault (a higher level flew 8.0 km and then 3.9 km): the crew
    changes nothing before lap CREW_GAIN_FROM_LAP. tests/server/far_crew_proof.py has the whole
    flights at each level."""
    import measure_far as mf

    far_from = rfar.lap_span(rfar.CREW_GAIN_FROM_LAP)[0]
    paths = []
    for crew in (0, len(rfar.CREW_AT_KM)):
        dr = DirectRunner(seed=7, preset=1)
        rw = dr.rw
        assert dr.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **mf.KITS[10][1], "rail": 3, "crew": crew}).ok
        assert dr.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
        # 35 degrees (was 40): the yard's pieces are gone (machine-1, the yard is his track), and the
        # flight at 40 degrees meets no catcher before the far bands. At 35 degrees it meets one
        a = math.radians(35.0)
        assert dr.cmd("range_launch", {"dir": [math.cos(a), math.sin(a)], "pull": 1.0, "launcher": "cannon"}).ok
        path = []
        for i in range(int(rfar.GALE_GUST_S / TICK_S) - 60):  # (the gust's length is the same until then)
            if i == 72:
                dr.cmd("range_hold", {"on": True})
            dr.step(1)
            d = rw.far.dist(rw._com[0])
            if d >= far_from or rw.phase != "flight":
                break
            path.append((round(d, 3), round(rw.far.height(rw._com[1]), 3), rw.far.catches))
        paths.append(path)
    assert len(paths[0]) > 600 and paths[0][-1][0] > 0.9 * far_from  # he came to the far bands
    assert paths[0][-1][2] >= 1  # with a band hit on the way
    assert paths[0] == paths[1]


def test_the_odometer_sets_the_crew_of_the_next_try_and_the_test_hook_wins() -> None:
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    assert dr.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **GEAR2, "rail": 1}).ok
    assert dr.cmd("range_level", {"course": "field", "launcher": "cannon"}).ok
    assert rw.far.crew == 0 and rw.crew_level() == 0
    rw.wallet.progress.goals.odo_m = 1000.0 * rfar.CREW_AT_KM[1]
    dr.cmd("range_again", {})
    dr.step(2)
    assert rw.crew_level() == 2 and rw.far.crew == 2
    assert rfar.unpack(rw.far.pack())["crew"] == 2
    top = len(rfar.CREW_AT_KM)
    assert dr.cmd("range_kit", {**rf.VIADUCT_DEFAULT_KIT, **GEAR2, "rail": 1, "crew": top + 5}).ok
    assert rw.far.crew == top and rw.crew_level() == top


# ---------------------------------------------------------------------------
# The lawn of the yard and the pop (2026-12-09, docs/worklog/boop-acts-2.md)
# ---------------------------------------------------------------------------

FREE_KIT = {"sling": 0, "cannon": 1, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0}


def _first_flight(pull: float, ang: float) -> dict:
    """A whole flight of a new player: the free kit, no key."""
    import measure_far as mf

    return mf.fly(DirectRunner(seed=7, preset=1), FREE_KIT, 0, mf.POLICIES["nokey"], pull=pull, ang_deg=ang)


def test_the_first_flight_of_a_new_player_with_no_key_ends_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    """The yard's lawn takes the landing. On the floor of before, each of these launches was a
    knock-out (the head), at 23 m to 49 m."""
    launches = ((0.6, 28.0), (0.75, 40.0), (0.9, 28.0), (1.0, 20.0), (1.0, 40.0))
    for pull, ang in launches:
        r = _first_flight(pull, ang)
        assert r["res"] == "field" and r["part"] == "", (pull, ang, r)
        assert rfar.LAWN_FROM_M < r["d"] < rfar.FAR_FROM_M
    # The proof that the lawn does it: with no lawn the same launch knocks him out
    monkeypatch.setattr(rfar, "LAWN_SOFT", 0.0)
    r = _first_flight(0.9, 28.0)
    assert (r["res"], r["part"]) == ("ko", "head")


def _drop(dr: DirectRunner, d: float, vx: float, vy: float, *, h: float = 2.5, tense: bool = True, release_s: float | None = None,
          again_s: float | None = None, press_s: float | None = None, spread: bool = False, steps: int = 150) -> dict:
    """Drop him at a distance and follow him. TENSE from the start, or from ``press_s`` before the
    ground. He lets go ``release_s`` before the ground (None: he holds), and presses again
    ``again_s`` before it (None: he does not)."""
    rw = dr.rw
    far = rw.far
    _airborne(dr)
    dr.step(12)
    _place(dr, d, h, vx, vy)
    if tense and press_s is None:
        assert dr.cmd("range_tense", {"on": True}).ok
    if spread:  # (the Space key too, held to the ground)
        assert dr.cmd("range_hold", {"on": True}).ok
    let_go = pressed = touched = False
    down = press_s is None
    top = 0.0
    vx_after = None
    armed = popped = False
    e_first = None
    for _ in range(steps):
        hh = far.height(rw._com[1])
        to_ground = (hh - 0.45) / max(-float(rw._vcom[1]), 0.1)
        if tense and not down and to_ground <= press_s:
            assert dr.cmd("range_tense", {"on": True}).ok
            down = True
        if tense and release_s is not None and not let_go and to_ground <= release_s:
            assert dr.cmd("range_tense", {"on": False}).ok
            let_go = True
        elif let_go and again_s is not None and not pressed and to_ground <= again_s:
            assert dr.cmd("range_tense", {"on": True}).ok
            pressed = True
        dr.step(1)
        if rw.phase != "flight":
            break
        armed = armed or bool(far.flags() & rfar.FLAG_ARMED)
        popped = popped or bool(far.flags() & rfar.FLAG_POP)
        if far.in_touch:
            touched = True
            if far.bounced and e_first is None:
                e_first = far.last_e  # the spring back of the first touchdown
        elif touched:
            top = max(top, far.height(rw._com[1]))
            if vx_after is None:
                vx_after = float(rw._vcom[0])
    hurt = rw.phase != "flight" and str((rw.last_run or {}).get("result", "")) in ("ko", "pop")
    out = {"top": top, "vx": float(rw._vcom[0]) if vx_after is None else vx_after, "pops": far.pops, "chain": far.best_chain,
           "e": far.last_e if e_first is None else e_first, "armed": armed, "popped": popped, "hurt": hurt}
    dr.cmd("range_again", {})
    dr.step(2)
    return out


def test_a_held_ball_pops_at_a_touchdown_and_keeps_the_speed_that_a_soft_landing_loses() -> None:
    dr = DirectRunner(seed=7, preset=1)
    x = _band_mid("turf")
    soft = _drop(dr, x, 14.0, -7.0, tense=False)
    pop = _drop(dr, x, 14.0, -7.0)
    assert (soft["pops"], soft["popped"]) == (0, False)
    # (he holds the key, so each touchdown of the follow is a pop: a chain)
    assert pop["pops"] >= 1 and pop["chain"] == pop["pops"] and pop["armed"] and pop["popped"]
    # The band's best spring back and his own push more: he leaves the ground faster than he came
    assert soft["e"] < 0.3
    assert pop["e"] > soft["e"] + 0.5 and pop["e"] > 0.9 and pop["top"] > 1.5 * max(0.3, soft["top"])
    # He pushes off the ground and does not drag on it
    assert pop["vx"] > soft["vx"] + 2.0
    # A slow body gets a share of the push: a chain ends when his forward speed ends
    assert rfar.pop_share(rfar.POP_FULL_VX_MPS) == 1.0 and rfar.pop_share(0.0) == 0.0
    slow = _drop(dr, x, 2.0, -7.0)
    assert slow["pops"] >= 1 and slow["e"] < pop["e"] - 0.2 and slow["top"] < pop["top"]


def test_the_pop_has_no_moment_to_hit() -> None:
    """The owner's rule (2026-12-09): no timed windows. The key is held at the ground or it is not."""
    dr = DirectRunner(seed=7, preset=1)
    x = _band_mid("turf")
    # The key goes down at the start of a fall of 6 m, or 0.15 s before the ground: each is a pop
    early = _drop(dr, x, 14.0, -7.0, h=6.0)
    late = _drop(dr, x, 14.0, -7.0, h=6.0, press_s=0.15)
    assert early["pops"] >= 1 and late["pops"] >= 1
    assert abs(early["e"] - late["e"]) < 0.05
    # He lets go before the ground: he lands soft
    let_go = _drop(dr, x, 14.0, -7.0, h=6.0, release_s=0.5)
    assert let_go["pops"] == 0 and let_go["e"] < 0.3
    # A tap that never made him stiff is no ball
    far = dr.rw.far
    _airborne(dr)
    assert dr.cmd("range_tense", {"on": True}).ok
    assert dr.cmd("range_tense", {"on": False}).ok
    assert not far.ball and not far.stiff
    dr.cmd("range_again", {})
    dr.step(2)
    # The jelly hills take a pop as they take each body
    hill = _drop(dr, _band_mid("hills"), 14.0, -7.0)
    assert hill["pops"] == 0


def test_the_price_of_the_ball_on_the_far_field_is_the_glide() -> None:
    """A ball is stiff: with the A key down he does not spread, also with the Space key down. So
    the player glides or bounces, and he chooses when he changes."""
    dr = DirectRunner(seed=7, preset=1)
    rw = dr.rw
    x = _band_mid("turf")
    levels = {}
    for name, tense in (("spread", False), ("both", True)):
        _airborne(dr)
        dr.step(12)
        _place(dr, x, 30.0, 14.0, 0.0)
        assert dr.cmd("range_hold", {"on": True}).ok
        if tense:
            assert dr.cmd("range_tense", {"on": True}).ok
        dr.step(40)
        assert rw.phase == "flight"
        levels[name] = float(rw.spread)
    assert levels["spread"] > 0.8  # the Space key alone: a spread body, a glide
    assert levels["both"] < 0.1  # with the ball: no spread, no glide
    # With both keys down a touchdown is a pop, as with the A key alone
    both = _drop(dr, x, 14.0, -7.0, h=6.0, spread=True)
    assert both["pops"] >= 1


def test_the_lawn_gives_a_pop_too() -> None:
    dr = DirectRunner(seed=7, preset=1)
    d = 22.0  # (the lawn before the yard's pads)
    plain = _drop(dr, d, 9.0, -6.0, tense=False)
    pop = _drop(dr, d, 9.0, -6.0)
    assert plain["pops"] == 0 and pop["pops"] >= 1 and pop["popped"]
    assert pop["top"] > plain["top"] + 0.5
    assert not plain["hurt"] and not pop["hurt"]


def test_a_chain_of_pops_takes_a_weak_kit_farther_than_a_plain_flight() -> None:
    """Whole flights of the first cannon at one launch: the pop player against the player who
    only spreads (measure_far.py: casual and popper)."""
    import measure_far as mf

    kit = mf.KITS[0][1]
    plain = mf.fly(DirectRunner(seed=7, preset=1), kit, 0, mf.POLICIES["casual"], pull=0.7)
    pop = mf.fly(DirectRunner(seed=7, preset=1), kit, 0, mf.POLICIES["popper"], pull=0.7)
    assert plain["res"] == "field" and pop["res"] == "field"
    assert plain["pops"] == 0 and pop["pops"] >= 3 and pop["chain"] >= 3
    assert pop["d"] > 1.5 * plain["d"]
    assert pop["t"] < 40.0  # the chain has an end
