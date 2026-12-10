"""The Far Field: the Open Field past its yard (docs/RANGE.md, "The Far Field").

Pure simulation module: no I/O, no clock, no randomness. ``server/range_world.py`` calls it through
a few small hooks. It acts on the course "field" only. The six stages, the Viaduct and the
Greenhouse never read it, and a flight that stays in the yard (the first FAR_FROM_M metres, under
THICK_AIR_M of height, at 40 m/s or less) has the same bits as before this module.

The ideas:

1. A moving origin. The solver keeps float32 positions. Past REBASE_AT_M the body is moved back by
   a multiple of REBASE_M, and ``x0`` (a float64) keeps what was taken. The same holds for the
   height (``y0``). True place = solver place + (x0, y0). So the physics is local and exact at any
   distance. The velocities stay true: a constant velocity changes nothing in the solver. Only the
   safety limit of one vertex follows the body's own speed.
2. The ground is a toy. Bands of terrain answer the body: a pond, a trampoline meadow, an ice
   sheet, jelly hills. The floor is the solver's own plane, so each vertex that touches stops for
   real and the body squashes for real. The band adds the answer of the whole body: a spring back
   (a uniform push, no strain), a Coulomb friction, a soft share of the touchdown.
3. TENSE, the third body move. Held, Boop is a ball: he pops off each ground that he meets.
   Released, he is limp: he slides. There is no moment to hit: the key is held or it is not.
4. Stretch catchers: loaded rubber bands in the air. A catch adds a fixed speed along the band.
5. Updraft chimneys: a wide column of rising air (the solver's own air model lifts his skin).
6. The gale: over the field the wind blows along it, and it is faster with each metre of height
   (zero under GALE_FLOOR_M). It is the engine of the absurd distance. Thick air takes a fast
   launch back in 100 m, so speed alone goes nowhere. A spread Boop is a sail: the wind's own air
   force takes him to its speed. So "up is fast": each chimney and each catch that lifts him
   makes him faster, and he slows again while he sinks, which is his landing approach.
7. Thin air: the density falls above THICK_AIR_M. High up he keeps his speed.
8. The rail: a machine after the launcher, a ramp along the aim. It takes the whole body evenly
   to a multiple of the launch speed and carries him at that speed to its end, high over the
   field. The launcher's own push is as before, so the gauge's zones stay true.

A flight must end. The gale is a gust: it dies 100 s to 150 s after the launch. It sinks, so
each ride on it ends on the ground. Only the first five laps have catchers. Each lap has one
chimney and three catchers, and each lap is two times as long as the one before, so each next
lift is farther off. A catcher catches one time in a flight. (2026-12-09: with chimneys that grew
with each lap, a player who only held the spread key flew 76 km in 200 s and still climbed.)

All numbers are design values (dv) until tests/server/measure_far.py measures them.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import body2_air

# ---------------------------------------------------------------------------
# Data. Change these, not the code.
# ---------------------------------------------------------------------------

FAR_FROM_M = 120.0  # the yard ends here: the first band starts (distance from the launcher)
LAP0_M = 400.0  # the length of the first lap of bands
LAP_GROW = 2.0  # each lap is this much longer than the one before: the scale goes silly

# One lap of bands, as shares of the lap: (kind, from, to)
LAP_BANDS: tuple[tuple[str, float, float], ...] = (
    ("pond", 0.00, 0.16),
    ("meadow", 0.16, 0.30),
    ("turf", 0.30, 0.34),
    ("ice", 0.34, 0.62),
    ("hills", 0.62, 0.74),
    ("meadow", 0.74, 0.84),
    ("turf", 0.84, 1.00),
)

# The answer of each band to the whole body.
#   e        spring back of a limp or tucked body (share of the touchdown's vertical speed)
#   e_tense  spring back of a tense body
#   e_best   spring back of a pop: a touchdown with TENSE held
#   mu       Coulomb friction
#   soft     the share of the touchdown that the band takes with no hurt
BANDS: dict[str, dict[str, float]] = {
    "turf": {"e": 0.22, "e_tense": 0.50, "e_best": 0.62, "mu": 0.50, "soft": 0.0},
    "pond": {"e": 0.0, "e_tense": 0.62, "e_best": 0.80, "mu": 0.03, "soft": 0.60},
    "meadow": {"e": 0.70, "e_tense": 0.92, "e_best": 1.04, "mu": 0.08, "soft": 0.85},
    "ice": {"e": 0.08, "e_tense": 0.45, "e_best": 0.60, "mu": 0.012, "soft": 0.0},
    "hills": {"e": 0.0, "e_tense": 0.0, "e_best": 0.0, "mu": 0.30, "soft": 0.90},
}
# The yard's lawn (2026-12-09). The yard is the stages' floor: a body that lands on it with no key
# and no helmet is knocked out (the first flight of a new player: 10 of 18 launches with the free
# kit, at 15 to 49 m). From LAWN_FROM_M to the yard's end the ground is a lawn: it takes LAWN_SOFT
# of each touchdown with no hurt, as a band does. After the squash it gives LAWN_BACK of that speed
# back, so he bounces as far as on the floor of before: with no give-back the weak kits flew 33 m
# and not 60 m to 88 m. With these two values 7 of the 8 measured flights of the weak kits are
# within 4 m of the old ones, and the eighth is longer (123 m, was 88 m). The friction stays the
# floor's own. Proof: tests/server/test_range_far.py (the first flights) and measure_far.py.
LAWN_FROM_M = 6.0
LAWN_SOFT = 0.55
LAWN_BACK = 0.8  # the share of the taken speed that the lawn gives back after the squash
LAWN_POP_E = 0.62  # the spring back of a pop on the lawn (the turf's best one)
# The pond: flat and fast, he skips. Tucked or slow, the water takes him.
POND_SKIP_MPS = 8.0  # the least horizontal speed of a skip
POND_FLAT_MIN = 0.5  # the least spread or tense level of a skip
POND_DRAG_PER_S = 4.5  # the water's drag on a body that it took (1/s)
POND_SINK_M = 0.22  # the page draws the water this high over the floor
POND_REST_S = 0.12  # he stays on the water this long after a skip's spring back: the water takes him
# The jelly hills: he goes through with a wobble. The jelly takes speed for each metre, and it
# holds him up: a fall from any height ends soft in a hill.
HILL_HEIGHT_M = 7.0
HILL_WAVE_M = 26.0  # one hill each this many metres
HILL_DRAG_PER_M = 0.016
HILL_FALL_PER_S = 9.0  # the jelly takes the vertical speed at this rate
HILL_FLOAT_MPS2 = 7.0  # and holds up this share of his weight
# The material: Rubber bounces more, Jelly slides more (the preset's own restitution and friction)
MAT_E_REF = 0.56
MAT_MU_REF = 0.56
MAT_E_GAIN = 0.35  # a band's spring back times 1 + gain * (e_material - ref)
MAT_MU_GAIN = 0.8

# TENSE
TENSE_TAU_S = 0.05  # the body goes stiff this fast
TOUCH_MIN_MPS = 1.2  # a slower touchdown is no bounce
BOUNCE_MIN_MPS = 0.9
AIR_RESET_S = 0.08  # this long in the air, and the next touch is a new touchdown

# The pop (the same move as on the stages, server/range_acts.py): a touchdown with TENSE held is a
# pop. No release and no moment to hit (the owner, 2026-12-09: no timed windows). The price of the
# held ball is in the air: a tense body does not glide and does not steer.
# - The spring back is the band's best one, and the pop adds POP_ADD_MPS: the speed that the pop of
#   his own body gives on a floor (measured in the room: 5.2 to 7.2 m/s after a pop, 1.9 to 2.3 m/s
#   with none, tests/server/test_range_acts.py). It is a fixed speed, not a share: his body has a
#   fixed store of energy, so a pop at 100 m/s adds no more than a pop at 10 m/s.
# - He pushes off the ground and does not drag on it: the touchdown's friction takes POP_GRIP of its
#   usual speed. A chain of pops keeps the speed that a chain of plain bounces loses.
# - A pop is a push off the ground in his own direction: it gives its full speed from a forward
#   speed of POP_FULL_VX_MPS, and a share of it under that. With the full speed at each pop, a
#   player hopped on one spot with no end (measured: a flight of 239 m took 91 s, and 18 pops in a
#   row on the ice moved him 2 m each). Now a chain ends when his forward speed ends.
# The jelly hills take a pop as they take each body: they have no spring back.
# The yard's lawn gives a pop too (LAWN_POP_E of the touchdown and POP_ADD_MPS): the first ground of
# a new player answers the move. The lawn's drag stays the floor's own.
POP_FROM = 0.5  # the least tense level of a pop
POP_ADD_MPS = 3.0
POP_GRIP = 0.35
POP_FULL_VX_MPS = 8.0  # (the pond's skip speed: "fast" has one meaning on the field)
POP_SHOW_S = 0.2  # the page gets the pop's flag this long

# Updraft chimneys: one in each lap, all the same size. The laps double, so the chimneys become
# rare: a glider can not go from one to the next for ever (with one each 640 m, a Dough Boop
# with wings floated at 14 m/s for 5 minutes). The wind falls to zero at the top.
CHIMNEY_SHARE = 0.19  # the near edge, as a share of the lap: at the start of the first meadow
CHIMNEY_WIDTH_M = 52.0
UPDRAFT_W0_MPS = 55.0
UPDRAFT_TOP_M = 220.0
UPDRAFT_EDGE_M = 10.0

# Stretch catchers: (share of the lap, height in units of the lap's catcher height)
LAP_CATCHERS: tuple[tuple[float, float], ...] = ((0.36, 1.0), (0.50, 2.2), (0.80, 5.0))
CATCH_H0_M = 6.0  # the first catcher's height in lap 0
CATCH_H_GROW = 1.9
# Half of the band's opening, as a share of the height of its middle. A band is tall: the three of a lap
# together catch each height from 2 m to 49 m in lap 0, and 1.9 times as high in each next lap. With
# an opening of 3.4 m, a flight met a band in 9 of 100 measured flights (docs/worklog/far-field.md).
CATCH_R_SHARE = 0.62
# Only the first laps have catchers: the last one stands 11.2 km out. With catchers in each lap, a
# flight that met them went on with no end: each fling is 1.7 times the one before, and it throws
# him up into a wind that carries him to the next band. One measured flight was still in the air
# at the run's time limit, 26.9 km out (docs/worklog/far-field.md). The land past the last band is
# for later machines.
CATCH_LAPS = 5
CATCH_DV0_MPS = 26.0  # the speed that the first lap's bands add
CATCH_DV_GROW = 1.7
# The Band Crew: the reward of the far distances that is not money. Each flight on the Far Field
# adds its distance to an odometer (server/range_goals.py). At each of these totals (km) the crew's
# level goes up. A level strings the stretch catchers of one more lap, makes each band of the far
# laps (from CREW_GAIN_FROM_LAP) fling him CREW_DV_GAIN harder, and makes each band that he hits
# worth CREW_WIND_S more seconds of gust. The pay of a flight is almost flat past 700 m (the shop's
# rules), so the kilometres themselves buy the reach.
# The harder fling is for the far laps only (2026-12-09, docs/worklog/boop-acts-2.md). With a
# harder fling at each band, a near band threw him over the next ones: of 12 launches, one fell
# from 8.0 km at level 2 to 3.9 km at level 3, and one from 11.1 km to 4.0 km. The bands of the
# laps 0 to 2 are now the same at each level.
# Measured with the Sky Rail, 30 launches at each level (three kits, two ways to fly, five pulls,
# tests/server/far_crew_proof.py):
#   level 0: 4.5 km to  9.7 km (mean  7.5 km, middle  7.9 km),  69 s to 184 s
#   level 1: 4.5 km to 10.7 km (mean  8.1 km, middle  8.1 km),  72 s to 161 s
#   level 2: 4.5 km to 16.1 km (mean 10.5 km, middle 10.5 km),  63 s to 209 s
#   level 3: 4.5 km to 17.3 km (mean 12.1 km, middle 12.9 km),  82 s to 218 s
# The mean and the middle flight go up with each level. A single launch can still be shorter at a
# higher level: in 12 of the 90 pairs of one launch at two levels, by 32 % at most. A chain of
# catches is not stable against a small change, so "never shorter" has no rule. The gain in the
# crew's own new laps only gave no reward (7.2, 7.4, 7.4, 7.6 km).
# A fourth level (a fling 40 % harder) made the flights no longer: the first band threw him over
# the next ones (3.9 km to 18.7 km), so there are three. With more laps and a harder fling only,
# no flight went past the old last band, and with more wind time only, the flights were as long as
# at level 0 (docs/worklog/far-field.md).
# The totals: the model's player (tests/server/range_economy.py) has 41 km when he buys the Sky
# Rail, and 25 flights more to his last buy. With the crew's own gain the levels come at about
# that buy, 9 flights later and 9 flights after that.
CREW_AT_KM: tuple[float, ...] = (40.0, 120.0, 250.0)
CREW_DV_GAIN = 0.10
CREW_GAIN_FROM_LAP = 3  # the bands of this lap and of each later one fling harder with the crew
CREW_WIND_S = 3.0
CATCH_ANGLE_DEG = 27.0
CATCH_S = 0.42  # the band pulls for this long
CATCH_LIMP_SHARE = 0.72  # a limp body gets this share of the fling (the rest goes into his wobble)

# The gale: the wind along the field is GALE_PER_M m/s for each metre over GALE_FLOOR_M
GALE_FLOOR_M = 60.0
GALE_PER_M = 0.55
# Under GALE_KNEE_M the wind grows by GALE_LOW_PER_M for each metre, and over it by GALE_PER_M.
# So the wind is strong where the Hop Rail puts him (60 m/s at 100 m, it was 28 m/s), and the Sky
# Rail's wind at 300 m is as before (170 m/s: a faster one knocked him out in the measures).
GALE_KNEE_M = 100.0
GALE_LOW_PER_M = 1.5
# The gale sinks toward the ground: its fall is this share of its speed. So a fast ride is a
# short ride (a ride from 390 m took over 3 minutes with a level gale: too long to be fun).
GALE_SINK = 0.07
# A slow gale also falls at this speed (in full at GALE_DOWN_FULL_MPS of wind): the end of a ride
# is a landing approach and not a long slow float.
GALE_DOWN_MPS = 2.5
GALE_DOWN_FULL_MPS = 8.0
GALE_RAMP_M = 60.0  # it starts at the yard's end and reaches its full strength this far past it
# The wind is a gust: it blows in full for GALE_GUST_S after the launch and dies in the next
# GALE_FADE_S. So a flight has an end in time: about 2 minutes at most. Without it, a top kit with
# the spread key held and nothing else was in the air for 300 s, the run's time limit, in 3 of 24
# measured flights (each catch starts a new ride on the wind of 30 s to 60 s).
GALE_GUST_S = 60.0
GALE_FADE_S = 30.0
# The Band Crew makes the gust longer (CREW_WIND_S), up to this length: a flight still has an end
GALE_GUST_MAX_S = 100.0
# The cloud decks (the page draws them, and the read-out names the highest one that he reached)
CLOUD_DECKS_M: tuple[float, ...] = (150.0, 500.0, 1500.0, 4000.0, 9000.0)

# Thin air
THICK_AIR_M = 400.0  # under this height the air is the stages' air
AIR_SCALE_M = 600.0  # above it the density falls by e for each this many metres
RHO_MIN = 2.0e-5

# The rail: for each tier, the gain on the launch speed and the rail's length. Tier 0 is no rail.
# The Zip Rail is x2.4 (was x1.9; 2026-12-09, Body 2): Body 2 glides further with the spread key, and
# at x1.9 one ride took 219 s for the pay of Body 1's 130 s. At x2.4 the median of 8 players is 127 s
# (96 to 193 s, no knock-out, the same pay). The ride time is not smooth in the rail's numbers: a
# small change moves the place where he comes down near a pad (docs/worklog/opus-body-2.md).
RAIL_GAIN: tuple[float, ...] = (1.0, 1.45, 2.4, 2.6)
RAIL_LEN_M: tuple[float, ...] = (0.0, 120.0, 240.0, 420.0)
RAIL_NAMES: tuple[str, ...] = ("", "Hop Rail", "Zip Rail", "Sky Rail")
RAIL_ACC_MPS2 = 260.0
# On the rail he sits in its sled, behind a wind shield: the air does not act on him there.
# The wind pins his arms: he cannot spread into an air speed that would tear them. Over
# SPREAD_AIR_MAX_MPS his arms stay in, and they open in full SPREAD_AIR_BAND_MPS under it.
SPREAD_AIR_MAX_MPS = 46.0
SPREAD_AIR_BAND_MPS = 10.0

# Moving origin
REBASE_M = 512.0
REBASE_AT_M = 1100.0  # the solver's x past the rig's origin that starts a move back
REBASE_KEEP_M = 300.0
REBASE_Y_M = 128.0
REBASE_Y_HI_M = 224.0
REBASE_Y_LO_M = 48.0

# Safety: the solver's own limits were measured to 40 m/s into a surface (G4). In the Far Field the
# body may fly at any speed, so the limit of one vertex follows the body's speed, and a fall that
# would meet the floor faster than G4 is held at it (each such landing is a knock-out with any gear).
FREE_SPEED_FROM_MPS = 40.0
VERTEX_OVER_MPS = 20.0
ROLLBACK_OVER_MPS = 40.0
FLOOR_CLOSE_MAX_MPS = 38.0
FLOOR_GUARD_M = 8.0

# The drawn stretch (the page draws it on his body: the solver keeps his true shape)
STRETCH_FROM_MPS = 45.0
STRETCH_FULL_MPS = 420.0
STRETCH_MAX = 1.15  # added to 1 at the full speed
STRETCH_CATCH = 1.6  # added at the top of a catch by a limp body

# Landmarks: (distance m, kind). The page draws them. They are ours.
LANDMARKS: tuple[tuple[float, str], ...] = (
    (100.0, "cone"),
    (250.0, "spring"),
    (500.0, "donut"),
    (1000.0, "duck"),
    (2500.0, "pancakes"),
    (5000.0, "lamp"),
    (10000.0, "moon"),
    (25000.0, "cheese"),
    (50000.0, "ringworld"),
    (100000.0, "goldboop"),
)

EXT_RANGE_FAR = 0x0103  # Protocol v1 additive SNAPSHOT extension (docs/PROTOCOL.md section 10)
# x0, y0, tense, stretch, catch share, rho share, speed, rail share, band, flags, catch lap, catch idx,
# e of the last bounce, cloud deck, the gust's strength (0 to 255), the Band Crew's level
_EXT_FMT = "<ddffffffBBBBfbBBx"
BAND_IDS: tuple[str, ...] = ("yard", "turf", "pond", "meadow", "ice", "hills")
FLAG_TOUCH = 1
FLAG_WATER = 2  # the pond took him
FLAG_IN_HILL = 4
FLAG_UPDRAFT = 8
FLAG_SKID = 16  # he slides on the ground fast enough to leave a trench
FLAG_ARMED = 32  # he holds TENSE as a ball: the next touchdown is a pop
FLAG_POP = 64  # a touchdown was a pop (for POP_SHOW_S)
SKID_MIN_MPS = 6.0


# ---------------------------------------------------------------------------
# The layout (pure functions of the distance)
# ---------------------------------------------------------------------------


def lap_of(dist_m: float) -> tuple[int, float, float]:
    """The lap that holds a distance: (index, its start, its length). Lap -1 is the yard."""
    if dist_m < FAR_FROM_M:
        return -1, 0.0, FAR_FROM_M
    start = FAR_FROM_M
    length = LAP0_M
    n = 0
    while dist_m >= start + length:
        start += length
        length *= LAP_GROW
        n += 1
        if n > 60:
            break
    return n, start, length


def lap_span(n: int) -> tuple[float, float]:
    """The start and the length of lap ``n`` (0 or more)."""
    start = FAR_FROM_M
    length = LAP0_M
    for _ in range(max(0, int(n))):
        start += length
        length *= LAP_GROW
    return start, length


def band_at(dist_m: float) -> str:
    from . import range_zones  # (here: range_zones reads this module's catchers)

    zg = range_zones.ground_at(dist_m)  # a place along the track has its own ground (server/range_zones.py)
    if zg is not None:
        return zg
    n, start, length = lap_of(dist_m)
    if n < 0:
        return "yard"
    s = (dist_m - start) / length
    for kind, a, b in LAP_BANDS:
        if a <= s < b:
            return kind
    return "turf"


def lap_bands(n: int) -> list[dict[str, Any]]:
    start, length = lap_span(n)
    return [{"kind": k, "x0": round(start + a * length, 3), "x1": round(start + b * length, 3)} for k, a, b in LAP_BANDS]


def chimney_near(dist_m: float) -> tuple[float, float] | None:
    """The chimney at a distance: (near edge, far edge), or None between two chimneys."""
    n, start, length = lap_of(dist_m)
    if n < 0:
        return None
    x0 = start + CHIMNEY_SHARE * length
    if not (x0 - 2.0 <= dist_m <= x0 + CHIMNEY_WIDTH_M + 2.0):
        return None
    return x0, x0 + CHIMNEY_WIDTH_M


def lap_chimney(n: int) -> tuple[float, float]:
    start, length = lap_span(n)
    x0 = start + CHIMNEY_SHARE * length
    return x0, x0 + CHIMNEY_WIDTH_M


def pop_share(vx: float) -> float:
    """The share of POP_ADD_MPS that a pop gives at a forward speed."""
    return max(0.0, min(1.0, abs(float(vx)) / POP_FULL_VX_MPS))


def crew_level(odo_m: float) -> int:
    """The Band Crew's level for an odometer value (m): 0 to len(CREW_AT_KM)."""
    return sum(1 for at in CREW_AT_KM if float(odo_m) >= 1000.0 * at - 1e-6)


def crew_laps(crew: int) -> int:
    """The count of laps that have stretch catchers with a crew level."""
    return CATCH_LAPS + max(0, min(len(CREW_AT_KM), int(crew)))


def crew_dv_share(lap: int, crew: int) -> float:
    """The crew's gain on the fling of a band in a lap: only the crew's own laps fling harder."""
    if int(lap) < CREW_GAIN_FROM_LAP:
        return 1.0
    return 1.0 + CREW_DV_GAIN * max(0, min(len(CREW_AT_KM), int(crew)))


def crew_reach_m(crew: int) -> float:
    """Where the last lap with catchers ends (m): the crew's line in plain words."""
    start, length = lap_span(crew_laps(crew) - 1)
    return start + length


def lap_catchers(n: int, laps: int = CATCH_LAPS) -> list[dict[str, float]]:
    if n >= laps:
        return []
    start, length = lap_span(n)
    h = CATCH_H0_M * CATCH_H_GROW**n
    return [
        {
            "lap": n,
            "idx": i,
            "x": round(start + s * length, 3),
            "y": round(h * k, 3),
            "r": round(h * k * CATCH_R_SHARE, 3),
            "dv": round(CATCH_DV0_MPS * CATCH_DV_GROW**n, 3),
        }
        for i, (s, k) in enumerate(LAP_CATCHERS)
    ]


def hill_height(dist_m: float, x0: float, x1: float) -> float:
    """The top of the jelly over the floor at a distance inside a hills band."""
    if not (x0 < dist_m < x1):
        return 0.0
    edge = min(dist_m - x0, x1 - dist_m)
    ramp = min(1.0, edge / 6.0)
    wave = 0.72 + 0.28 * math.cos(2.0 * math.pi * (dist_m - x0) / HILL_WAVE_M)
    return HILL_HEIGHT_M * ramp * wave


def gale_speed(height_m: Any) -> Any:
    """The full wind along the field (m/s) at a height, or at each height of an array."""
    low = GALE_LOW_PER_M * np.clip(height_m - GALE_FLOOR_M, 0.0, GALE_KNEE_M - GALE_FLOOR_M)
    return low + GALE_PER_M * np.maximum(0.0, height_m - GALE_KNEE_M)


def gale_at(height_m: float) -> tuple[int, float]:
    """The gale at a height: (the highest cloud deck under it or -1, wind speed m/s along the field)."""
    w = float(gale_speed(height_m))
    deck = -1
    for i, top in enumerate(CLOUD_DECKS_M):
        if height_m >= top:
            deck = i
    return deck, w


def rho_share(height_m: float) -> float:
    """The air's density as a share of the stages' air."""
    if height_m <= THICK_AIR_M:
        return 1.0
    return max(RHO_MIN, math.exp(-(height_m - THICK_AIR_M) / AIR_SCALE_M))


def _zones_hello() -> dict[str, Any]:
    from . import range_zones

    return range_zones.hello_json()


def hello_json() -> dict[str, Any]:
    """The Far Field's data for the page (HELLO.range.far)."""
    return {
        "from_m": FAR_FROM_M,
        "lap0_m": LAP0_M,
        "lap_grow": LAP_GROW,
        "bands": [[k, a, b] for k, a, b in LAP_BANDS],
        "band_ids": list(BAND_IDS),
        "chimney": {"share": CHIMNEY_SHARE, "width_m": CHIMNEY_WIDTH_M, "w0": UPDRAFT_W0_MPS, "top_m": UPDRAFT_TOP_M},
        "catchers": [[s, k] for s, k in LAP_CATCHERS],
        "catch": {
            "h0": CATCH_H0_M, "h_grow": CATCH_H_GROW, "r_share": CATCH_R_SHARE, "laps": CATCH_LAPS,
            "crew_at_km": list(CREW_AT_KM), "crew_dv_gain": CREW_DV_GAIN, "crew_wind_s": CREW_WIND_S,
            "crew_gain_from_lap": CREW_GAIN_FROM_LAP,
            "dv0": CATCH_DV0_MPS, "dv_grow": CATCH_DV_GROW, "angle_deg": CATCH_ANGLE_DEG, "pull_s": CATCH_S,
        },
        "hill": {"height": HILL_HEIGHT_M, "wave": HILL_WAVE_M},
        "pond": {"sink": POND_SINK_M, "skip_mps": POND_SKIP_MPS},
        "air": {"thick_m": THICK_AIR_M, "scale_m": AIR_SCALE_M},
        "gale": {
            "floor_m": GALE_FLOOR_M, "per_m": GALE_PER_M, "knee_m": GALE_KNEE_M, "low_per_m": GALE_LOW_PER_M,
            "ramp_m": GALE_RAMP_M, "sink": GALE_SINK, "down": GALE_DOWN_MPS,
            "down_full": GALE_DOWN_FULL_MPS, "gust_s": GALE_GUST_S, "fade_s": GALE_FADE_S,
        },
        "cloud_decks": list(CLOUD_DECKS_M),
        "rail": {"gain": list(RAIL_GAIN), "len_m": list(RAIL_LEN_M), "names": list(RAIL_NAMES), "acc": RAIL_ACC_MPS2},
        "landmarks": [[d, k] for d, k in LANDMARKS],
        "stretch": {"from": STRETCH_FROM_MPS, "full": STRETCH_FULL_MPS, "max": STRETCH_MAX},
        "ext_id": EXT_RANGE_FAR,
        "zones": _zones_hello(),  # the places along the track (server/range_zones.py)
    }


# ---------------------------------------------------------------------------
# The state of one backend
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class FarField:
    """The Far Field's state. ``on`` is true while the course is the Field."""

    on: bool = False
    x0: float = 0.0  # true x = solver x + x0
    y0: float = 0.0
    rig_x: float = 0.0  # the solver's x of the launcher (the rig's origin plus the launch point)
    floor_y: float = 0.0
    # TENSE
    tense_on: bool = False
    tense: float = 0.0
    tense_s: float = 1.0e9  # time since the press
    pops: int = 0  # the pops of this run
    pop_chain: int = 0  # the pops in a row (a touchdown with no pop ends the chain)
    pop_fwd: float = 0.0  # the share of POP_ADD_MPS of the last pop (pop_share)
    best_chain: int = 0
    pop_show_s: float = 0.0
    # The touchdown
    in_touch: bool = False
    bounced: bool = False
    pop_now: bool = False  # the touchdown in progress is a pop
    air_s: float = 0.0
    flight_s: float = 0.0  # time since the launch (the gust)
    gust_s: float = GALE_GUST_S  # the gust blows in full this long in this run (the Band Crew adds to it)
    vy_in: float = 0.0
    e_now: float = 0.0
    mu_now: float = 0.0
    band: str = "yard"
    last_e: float = 0.0
    touching: bool = False
    water: bool = False  # the pond took him
    in_hill: bool = False
    in_updraft: bool = False
    skid: bool = False
    gale: int = -1  # the highest cloud deck under him now
    top_gale: int = -1  # the highest one of this run
    wind: float = 0.0  # the gale's speed at his height (m/s)
    rest_wet_s: float = 0.0
    # The catch in progress
    catch_t: float = -1.0
    catch_dv: float = 0.0
    catch_dir: tuple[float, float] = (1.0, 0.0)
    catch_lap: int = 0
    catch_idx: int = 0
    caught: set = field(default_factory=set)  # (lap, idx) of this run
    last_dist: float = 0.0
    last_h: float = 0.0
    # The rail
    rail_tier: int = 0
    crew: int = 0  # the Band Crew's level: more laps with catchers (crew_laps)
    rail_left: float = 0.0  # the rail's length still ahead (m)
    rail_total: float = 0.0
    rail_speed: float = 0.0  # his speed on the rail now
    rail_top: float = 0.0  # the speed that the rail takes him to
    rail_dir: tuple[float, float] = (1.0, 0.0)
    # Per tick
    rho: float = 1.0
    speed: float = 0.0
    stretch: float = 1.0
    v_lim: float = 0.0  # 0: the Range's own limits
    v_rollback: float = 0.0
    kick: np.ndarray = field(default_factory=lambda: np.zeros(3))  # the uniform pushes of this substep (no hurt)
    catches: int = 0
    skips: int = 0
    best_skips: int = 0

    # -- the run ---------------------------------------------------------

    def reset(self, on: bool, rig_x: float, floor_y: float) -> None:
        """A new try (or another course): the origin goes home and the run's state clears."""
        self.on = bool(on)
        self.x0 = 0.0
        self.y0 = 0.0
        self.rig_x = float(rig_x)
        self.floor_y = float(floor_y)
        self.tense_on = False
        self.tense = 0.0
        self.tense_s = 1.0e9
        self.pops = 0
        self.pop_chain = 0
        self.best_chain = 0
        self.pop_show_s = 0.0
        self.in_touch = False
        self.bounced = False
        self.pop_now = False
        self.air_s = 0.0
        self.flight_s = 0.0
        self.gust_s = GALE_GUST_S
        self.band = "yard"
        self.last_e = 0.0
        self.touching = False
        self.water = False
        self.in_hill = False
        self.in_updraft = False
        self.skid = False
        self.gale = -1
        self.top_gale = -1
        self.rest_wet_s = 0.0
        self.catch_t = -1.0
        self.caught = set()
        self.last_dist = 0.0
        self.last_h = 0.0
        self.rail_left = 0.0
        self.rail_total = 0.0
        self.rho = 1.0
        self.speed = 0.0
        self.stretch = 1.0
        self.v_lim = 0.0
        self.v_rollback = 0.0
        self.kick = np.zeros(3)
        self.catches = 0
        self.skips = 0
        self.best_skips = 0

    def dist(self, x_solver: float) -> float:
        """The true distance from the launcher of a solver x."""
        return float(x_solver) + self.x0 - self.rig_x

    def height(self, y_solver: float) -> float:
        return float(y_solver) + self.y0 - self.floor_y

    def set_tense(self, on: bool) -> None:
        on = bool(on)
        if on and not self.tense_on:
            self.tense_s = 0.0
        self.tense_on = on

    def _count_pop(self) -> None:
        self.pops += 1
        self.pop_chain += 1
        self.best_chain = max(self.best_chain, self.pop_chain)
        self.pop_show_s = POP_SHOW_S

    @property
    def stiff(self) -> bool:
        """He holds TENSE (the pose and the level)."""
        return self.tense_on

    @property
    def ball(self) -> bool:
        """He is a ball now: a touchdown is a pop."""
        return self.tense_on and self.tense >= POP_FROM

    def spread_share(self, vcom: np.ndarray) -> float:
        """The share of a full spread that the air lets him open now (0 on the rail)."""
        if self.rail_left > 0.0:
            return 0.0
        a = math.hypot(float(vcom[0]) - self.wind, float(vcom[1]))
        return max(0.0, min(1.0, (SPREAD_AIR_MAX_MPS - a) / SPREAD_AIR_BAND_MPS))

    def start_rail(self, vcom: np.ndarray) -> None:
        """The launcher let go: the rail takes him on to its multiple of the launch speed."""
        gain = RAIL_GAIN[max(0, min(len(RAIL_GAIN) - 1, int(self.rail_tier)))]
        sp = float(math.hypot(float(vcom[0]), float(vcom[1])))
        self.flight_s = 0.0  # the gust starts with the launch
        self.gust_s = GALE_GUST_S
        if not self.on or gain <= 1.0 or sp < 3.0:
            self.rail_left = 0.0
            self.rail_total = 0.0
            return
        self.rail_total = RAIL_LEN_M[max(0, min(len(RAIL_LEN_M) - 1, int(self.rail_tier)))]
        self.rail_left = self.rail_total
        self.rail_speed = sp
        self.rail_top = gain * sp
        self.rail_dir = (float(vcom[0]) / sp, float(vcom[1]) / sp)

    # -- per tick --------------------------------------------------------

    def tick(self, com: np.ndarray, vcom: np.ndarray, dt_tick: float, flying: bool, limp: bool) -> None:
        """Once per tick, before the substeps: the tense level, the air, the limits, the catch."""
        if not self.on:
            return
        if limp:
            self.tense_on = False
        self.pop_show_s = max(0.0, self.pop_show_s - dt_tick)
        k = 1.0 - math.exp(-dt_tick / TENSE_TAU_S)
        self.tense += ((1.0 if (self.stiff and flying) else 0.0) - self.tense) * k
        if self.tense < 1e-3:
            self.tense = 0.0
        self.tense_s += dt_tick
        if flying:
            self.flight_s += dt_tick
        d = self.dist(float(com[0]))
        h = self.height(float(com[1]))
        sp = float(math.hypot(float(vcom[0]), float(vcom[1])))
        self.speed = sp
        self.rho = rho_share(h)
        if sp > FREE_SPEED_FROM_MPS:
            self.v_lim = sp + VERTEX_OVER_MPS
            self.v_rollback = sp + ROLLBACK_OVER_MPS
        else:
            self.v_lim = 0.0
            self.v_rollback = 0.0
        self.in_updraft = False
        self.band = band_at(d)
        self.gale, self.wind = gale_at(h) if d >= FAR_FROM_M else (-1, 0.0)
        self.wind *= min(1.0, max(0.0, (d - FAR_FROM_M) / GALE_RAMP_M)) * self.gust()
        self.top_gale = max(self.top_gale, self.gale)
        # A catch: his centre went through the band's opening in this tick
        if flying and not limp and self.catch_t < 0.0 and d > self.last_dist and d >= FAR_FROM_M:
            n, _start, _length = lap_of(d)
            for lap in (n - 1, n):
                if lap < 0:
                    continue
                for c in lap_catchers(lap, crew_laps(self.crew)):
                    key = (int(c["lap"]), int(c["idx"]))
                    if key in self.caught or not (self.last_dist < c["x"] <= d):
                        continue
                    t = (c["x"] - self.last_dist) / max(1e-9, d - self.last_dist)
                    y_at = self.last_h + (h - self.last_h) * t
                    if abs(y_at - c["y"]) <= c["r"]:
                        self.caught.add(key)
                        self.catch_t = 0.0
                        self.catch_dv = float(c["dv"]) * crew_dv_share(int(c["lap"]), self.crew)
                        a = math.radians(CATCH_ANGLE_DEG)
                        self.catch_dir = (math.cos(a), math.sin(a))
                        self.catch_lap, self.catch_idx = key
                        self.catches += 1
                        self.gust_s = min(GALE_GUST_MAX_S, self.gust_s + CREW_WIND_S * max(0, min(len(CREW_AT_KM), int(self.crew))))
        self.last_dist = d
        self.last_h = h
        # The drawn stretch: the speed, and the catch
        s = 0.0
        if sp > STRETCH_FROM_MPS:
            u = min(1.0, (sp - STRETCH_FROM_MPS) / (STRETCH_FULL_MPS - STRETCH_FROM_MPS))
            s = STRETCH_MAX * math.sqrt(u)
        if self.catch_t >= 0.0:
            ph = min(1.0, self.catch_t / CATCH_S)
            s += STRETCH_CATCH * (1.0 - 0.55 * self.tense) * math.sin(math.pi * ph) * min(1.0, self.catch_dv / 60.0 + 0.45)
        self.stretch = 1.0 + s

    def gust(self) -> float:
        """The strength of the wind over the field now (1 to 0): the gust dies some time after the launch."""
        return min(1.0, max(0.0, 1.0 - (self.flight_s - self.gust_s) / GALE_FADE_S))

    def wind_at(self, pts: np.ndarray) -> np.ndarray | None:
        """The updrafts and the gales at solver points (N, 3), or None when the air is still there."""
        if not self.on:
            return None
        d0 = self.dist(float(pts[0, 0]))
        if d0 < FAR_FROM_M - 2.0:
            return None
        w = None
        h0 = self.height(float(pts[0, 1]))
        if h0 > GALE_FLOOR_M - 2.0:
            hy = pts[:, 1].astype(np.float64) + (self.y0 - self.floor_y)
            ramp = min(1.0, max(0.0, (d0 - FAR_FROM_M) / GALE_RAMP_M)) * self.gust()
            w = np.zeros_like(pts, dtype=np.float64)
            w[:, 0] = ramp * gale_speed(hy)
            w[:, 1] = -(GALE_SINK * w[:, 0] + GALE_DOWN_MPS * np.minimum(1.0, w[:, 0] / GALE_DOWN_FULL_MPS))
        ch = chimney_near(d0) if h0 < UPDRAFT_TOP_M + 2.0 else None
        if ch is not None:
            dx = pts[:, 0].astype(np.float64) + (self.x0 - self.rig_x)
            hy = pts[:, 1].astype(np.float64) + (self.y0 - self.floor_y)
            edge = np.clip(np.minimum(dx - ch[0], ch[1] - dx) / UPDRAFT_EDGE_M, 0.0, 1.0)
            prof = edge * np.clip(1.0 - hy / UPDRAFT_TOP_M, 0.0, 1.0)
            if np.any(prof > 0.0):
                if w is None:
                    w = np.zeros_like(pts, dtype=np.float64)
                w[:, 1] += UPDRAFT_W0_MPS * prof
                self.in_updraft = True
        return w

    # -- per substep -----------------------------------------------------

    def push(self, vel: np.ndarray, dt: float, vcom: np.ndarray, com: np.ndarray, flying: bool, w_com: np.ndarray | None = None) -> None:
        """Before the substep moves the body: the rail, the catch, the jelly, the fall guard.

        Each one is the same change of velocity on every vertex: the whole body moves, and nothing
        strains. ``vcom`` and ``com`` are the tick's centre values (the solver's frame).
        """
        if not self.on or not flying:
            return
        if self.rail_left > 0.0 and w_com is not None:
            # The rail carries the whole body along the aim: up to its speed, then at that speed
            self.rail_speed = min(self.rail_top, self.rail_speed + RAIL_ACC_MPS2 * dt)
            now = (w_com @ vel).astype(np.float64)
            vel[:, 0] += np.float32(self.rail_speed * self.rail_dir[0] - float(now[0]))
            vel[:, 1] += np.float32(self.rail_speed * self.rail_dir[1] - float(now[1]))
            self.rail_left -= self.rail_speed * dt
        if self.catch_t >= 0.0:
            share = CATCH_LIMP_SHARE + (1.0 - CATCH_LIMP_SHARE) * self.tense
            dv = self.catch_dv * share * dt / CATCH_S
            vel[:, 0] += np.float32(dv * self.catch_dir[0])
            vel[:, 1] += np.float32(dv * self.catch_dir[1])
            self.catch_t += dt
            if self.catch_t >= CATCH_S:
                self.catch_t = -1.0
        d = self.dist(float(com[0]))
        h = self.height(float(com[1]))
        self.in_hill = False
        if self.band == "hills":
            n, start, length = lap_of(d)
            for b in lap_bands(n):
                if b["kind"] == "hills" and b["x0"] <= d < b["x1"]:
                    top = hill_height(d, b["x0"], b["x1"])
                    if h < top:
                        self.in_hill = True
                        vx = float(vcom[0])
                        keep = math.exp(-HILL_DRAG_PER_M * abs(vx) * dt)
                        vel[:, 0] *= np.float32(keep)
                        vel[:, 2] *= np.float32(math.exp(-4.0 * dt))
                        vy = float(vcom[1])
                        dvy = -vy * (1.0 - math.exp(-HILL_FALL_PER_S * dt)) + HILL_FLOAT_MPS2 * dt
                        vel[:, 1] += np.float32(dvy)
        # The fall guard: no closing speed on the floor over the solver's measured limit
        if self.y0 == 0.0 and h < FLOOR_GUARD_M and float(vcom[1]) < -FLOOR_CLOSE_MAX_MPS:
            vy_min = float(vel[:, 1].min())
            if vy_min < -FLOOR_CLOSE_MAX_MPS - 6.0:
                vel[:, 1] += np.float32((-FLOOR_CLOSE_MAX_MPS) - float(vcom[1]))

    def surface(self, restitution: float, friction: float, com_x: float) -> tuple[float, float]:
        """The floor's restitution and friction for this substep (the solver's plane contact)."""
        if not self.on or self.dist(com_x) < FAR_FROM_M:
            return restitution, friction
        # The band's own friction is Coulomb (ground below): the plane itself takes no tangent speed
        return restitution, 0.0

    def ground(
        self,
        pos: np.ndarray,
        vel: np.ndarray,
        v_before: np.ndarray | None,
        w_com: np.ndarray,
        dt: float,
        params: dict[str, float],
        spread: float,
        tuck: float,
        limp: bool,
        g: float,
        b2: Any = None,
    ) -> bool:
        """After the solver's plane contact: the band's answer to the whole body. Returns True when
        he rests on the floor here (support). ``b2``: Body 2's state (server/body2.py) or None. Its
        air sets the band's answer (server/body2_air.py): the gas spring sets the spring back, and a
        pancake slides and skims the pond as a spread body does."""
        self.kick[:] = 0.0
        self.touching = False
        self.skid = False
        if not self.on or self.y0 != 0.0:
            self.air_s += dt
            if self.air_s > AIR_RESET_S:
                self.in_touch = False
                self.water = False
            return False
        floor = np.float32(self.floor_y)
        com_x = float(w_com @ pos[:, 0])
        d = self.dist(com_x)
        on_floor = pos[:, 1] <= floor + np.float32(2.0e-4)
        n_floor = int(np.count_nonzero(on_floor))
        if d < FAR_FROM_M:
            self.band = "yard"
            self.water = False
            if d < LAWN_FROM_M:
                self.in_touch = False
            elif n_floor == 0:
                self.air_s += dt
                if self.air_s > AIR_RESET_S:
                    self.in_touch = False
            else:
                self.air_s = 0.0
                vy = float((w_com @ v_before)[1]) if v_before is not None else float((w_com @ vel)[1])
                if not self.in_touch and vy < -TOUCH_MIN_MPS:
                    # A touchdown on the lawn: it gives way under him (a uniform push, no hurt)
                    self.in_touch = True
                    self.bounced = False
                    self.vy_in = -vy
                    dvy = LAWN_SOFT * -vy
                    vel[:, 1] += np.float32(dvy)
                    self.kick[1] += dvy
                    self.pop_now = self.ball and not limp
                    if self.pop_now:
                        vx = float((w_com @ v_before)[0]) if v_before is not None else float((w_com @ vel)[0])
                        self.pop_fwd = pop_share(vx)
                        self._count_pop()
                    else:
                        self.pop_chain = 0
                if self.in_touch and not self.bounced:
                    cur = float((w_com @ vel)[1])
                    if cur > -0.6:
                        # The squash is over. The lawn gives back a share of what it took, so he
                        # bounces as far as on the floor of before. A pop is the pop's spring back.
                        self.bounced = True
                        push = LAWN_BACK * LAWN_SOFT * self.vy_in
                        if self.pop_now:
                            push = max(push, LAWN_POP_E * self.vy_in + POP_ADD_MPS * self.pop_fwd - cur)
                        vel[:, 1] += np.float32(push)
                        self.kick[1] += push
            return False
        kind = band_at(d)
        self.band = kind
        if n_floor == 0:
            self.air_s += dt
            # A body that the water took stays in it while his lowest point is under the water's
            # surface. Body 2's skin springs back after a splat and lifts him 1 to 3 cm off the floor
            # for longer than AIR_RESET_S: the pond let go, his slow touch after it was no
            # touchdown, and a limp Boop slid on over the pond's floor (2026-12-09).
            wet = self.water and kind == "pond" and float(pos[:, 1].min()) < floor + np.float32(POND_SINK_M)
            if self.air_s > AIR_RESET_S and not wet:
                self.in_touch = False
                self.water = False
            return False
        self.air_s = 0.0
        self.touching = True
        band = BANDS[kind]
        vcom = (w_com @ vel).astype(np.float64)
        vpre = (w_com @ v_before).astype(np.float64) if v_before is not None else vcom
        # (the material's own numbers: the air of Body 2 acts on the band's answer below)
        mat_e = float(params.get("own_restitution", params.get("restitution", MAT_E_REF)))
        mat_mu = float(params.get("own_friction", params.get("friction", MAT_MU_REF)))
        mu = body2_air.grip(max(0.0, band["mu"] * (1.0 + MAT_MU_GAIN * (mat_mu - MAT_MU_REF))), b2)
        if not self.in_touch and vpre[1] < -TOUCH_MIN_MPS:
            # A touchdown
            self.in_touch = True
            self.bounced = False
            self.vy_in = -float(vpre[1])
            flat = max(float(spread), self.tense, body2_air.flat_share(b2))
            pop = self.ball and not limp and kind != "hills"
            self.pop_now = False
            if kind == "pond" and (abs(float(vpre[0])) < POND_SKIP_MPS or flat < POND_FLAT_MIN or limp):
                self.water = True
                e = 0.0
            elif limp:
                e = band["e"] * 0.5
            else:
                # (a key that went down in the last ticks: a part of the tense spring back, no pop)
                e = band["e"] + (band["e_tense"] - band["e"]) * self.tense
                e = body2_air.bounce(e, b2)  # the gas spring: a balloon bounces, a pancake splats
                if kind == "pond":
                    e = max(e, band["e_tense"] * 0.75 * flat)  # a spread belly skips too
                e *= max(0.5, 1.0 + MAT_E_GAIN * (mat_e - MAT_E_REF))
                if pop:
                    # The pop: the band's best spring back, and his own push more
                    e = band["e_best"] * max(0.5, 1.0 + MAT_E_GAIN * (mat_e - MAT_E_REF))
                    self.pop_fwd = pop_share(float(vpre[0]))
                    e += POP_ADD_MPS * self.pop_fwd / max(self.vy_in, TOUCH_MIN_MPS)
                    self.pop_now = True
                    self._count_pop()
            if not self.pop_now:
                self.pop_chain = 0
            self.e_now = e
            self.mu_now = mu
            # The soft share of the touchdown: the band gives way under him (a uniform push, no hurt)
            soft = band["soft"]
            if soft > 0.0:
                dvy = soft * self.vy_in
                vel[:, 1] += np.float32(dvy)
                self.kick[1] += dvy
            # The touchdown's friction (Coulomb: the friction's impulse is mu times the normal one)
            if not self.water:
                dvx = min(abs(float(vcom[0])), mu * (1.0 + e) * self.vy_in)
                if self.pop_now:
                    dvx *= POP_GRIP
                sgn = 1.0 if vcom[0] >= 0.0 else -1.0
                vel[:, 0] -= np.float32(sgn * dvx)
                self.kick[0] -= sgn * dvx
        if kind == "pond" and self.bounced and not self.water:
            # A skip is a touch and a spring back. A body that stays on the water is in it
            self.rest_wet_s += dt
            if self.rest_wet_s > POND_REST_S:
                self.water = True
        else:
            self.rest_wet_s = 0.0
        if self.water:
            keep = math.exp(-POND_DRAG_PER_S * dt)
            vel[:, 0] *= np.float32(keep)
            vel[:, 2] *= np.float32(keep)
            return True
        if self.in_touch and not self.bounced:
            cur = float((w_com @ vel)[1])
            if cur > -0.6:
                # The squash is over: the spring back of the whole body
                self.bounced = True
                target = self.e_now * self.vy_in
                self.last_e = self.e_now
                if target >= BOUNCE_MIN_MPS and target > cur:
                    vel[:, 1] += np.float32(target - cur)
                    self.kick[1] += target - cur
                    self.skips += 1
                    self.best_skips = max(self.best_skips, self.skips)
                else:
                    self.skips = 0
        # The slide's friction: mu times his weight
        vx = float((w_com @ vel)[0])
        if abs(vx) > 1e-4:
            dvx = min(abs(vx), mu * g * dt)
            sgn = 1.0 if vx >= 0.0 else -1.0
            vel[:, 0] -= np.float32(sgn * dvx)
            self.kick[0] -= sgn * dvx
            self.skid = abs(vx) > SKID_MIN_MPS and kind != "pond"
        return True

    # -- the moving origin -----------------------------------------------

    def rebase(self, body: Any, com: np.ndarray) -> tuple[float, float]:
        """Move the body back toward the solver's origin. Returns the (x, y) that was taken."""
        if not self.on:
            return 0.0, 0.0
        dx = 0.0
        dy = 0.0
        lx = float(com[0]) - self.rig_x
        if lx > REBASE_AT_M:
            dx = REBASE_M * math.floor((lx - REBASE_KEEP_M) / REBASE_M)
        ly = float(com[1]) - self.floor_y
        if ly > REBASE_Y_HI_M:
            dy = REBASE_Y_M * math.floor((ly - REBASE_Y_M) / REBASE_Y_M)
        elif self.y0 > 0.0 and ly < REBASE_Y_LO_M:
            dy = -min(self.y0, REBASE_Y_M * math.ceil((REBASE_Y_M - ly) / REBASE_Y_M))
        if dx == 0.0 and dy == 0.0:
            return 0.0, 0.0
        hurt = getattr(body, "hurt", None)
        if hurt is not None and getattr(hurt, "detached_parts", None):
            return 0.0, 0.0  # a lost limb lies in the solver's frame: the origin stays
        if dx:
            body.pos[:, 0] -= np.float32(dx)
            body.cluster_centers[:, 0] -= np.float32(dx)
            self.x0 += dx
        if dy:
            body.pos[:, 1] -= np.float32(dy)
            body.cluster_centers[:, 1] -= np.float32(dy)
            self.y0 += dy
        return dx, dy

    # -- the wire --------------------------------------------------------

    def flags(self) -> int:
        f = 0
        if self.touching:
            f |= FLAG_TOUCH
        if self.water:
            f |= FLAG_WATER
        if self.in_hill:
            f |= FLAG_IN_HILL
        if self.in_updraft:
            f |= FLAG_UPDRAFT
        if self.skid:
            f |= FLAG_SKID
        if self.ball:
            f |= FLAG_ARMED
        if self.pop_show_s > 0.0:
            f |= FLAG_POP
        return f

    def pack(self) -> bytes:
        catch = min(1.0, self.catch_t / CATCH_S) if self.catch_t >= 0.0 else -1.0
        rail = (1.0 - self.rail_left / self.rail_total) if (self.rail_total > 0.0 and self.rail_left > 0.0) else -1.0
        band = BAND_IDS.index(self.band) if self.band in BAND_IDS else 0
        return struct.pack(
            _EXT_FMT, self.x0, self.y0, self.tense, self.stretch, catch, self.rho, self.speed, rail,
            band, self.flags(), min(255, self.catch_lap), min(255, self.catch_idx), self.last_e, self.gale,
            int(round(255.0 * self.gust())), max(0, min(255, int(self.crew))),
        )


def unpack(payload: bytes) -> dict[str, Any]:
    """Decode the extension (tests and tools)."""
    x0, y0, tense, stretch, catch, rho, speed, rail, band, flags, c_lap, c_idx, e, gale, gust, crew = struct.unpack(_EXT_FMT, payload[: struct.calcsize(_EXT_FMT)])
    return {
        "x0": x0, "y0": y0, "tense": tense, "stretch": stretch, "catch": catch, "rho": rho, "speed": speed,
        "rail": rail, "band": BAND_IDS[band] if band < len(BAND_IDS) else "yard", "flags": flags,
        "catch_lap": c_lap, "catch_idx": c_idx, "e": e, "gale": gale, "gust": gust / 255.0, "crew": crew,
    }


def pack_far_ext(far: FarField) -> Any:
    """The Far Field's SNAPSHOT extension (EXT_RANGE_FAR)."""
    from .protocol import ExtensionSection

    return ExtensionSection(ext_id=EXT_RANGE_FAR, payload=far.pack())
