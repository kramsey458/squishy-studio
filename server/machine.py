"""The machine: the player builds his own track (docs/worklog/machine-1.md).

The Far Field is the player's track. He puts pieces along it where he wants, turns the ones where
turning means something, and launches Boop through his own machine. The machine stays between
runs (it is in the save). Each run pays by distance. Money buys more pieces, stronger pieces and
more track.

Pure simulation and rules. No I/O, no clock, no randomness. ``server/range_world.py`` calls it
through a few hooks:

- ``MachineRun.tick`` once a tick: it finds the piece that his centre meets and starts its act;
- ``MachineRun.push`` once a substep, before the substep moves the body: the act of the piece on
  each vertex of his body;
- ``MachineRun.wind_at``: the air of the fans (the solver's own air model lifts his skin).

A piece acts on the body through the velocity of each vertex. An even push moves the whole body
and makes no strain. A piece that pushes one side more than the other (the side that it touches)
squeezes him for real, and the solver's crush and tear measure that as they measure any hit. So a
violent machine hurts him, and gear helps, with no rule of its own.

Each piece acts one time in a run (its act, then it goes dark). The fans blow all the time.

Places are in track coordinates: ``x`` is the distance from the launcher along the track (m), ``h``
is the height over the floor (m). Angles are in degrees from the +x axis, up is positive.

All numbers are design values (dv).
"""
from __future__ import annotations

import math
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import wreck_pieces as wp

# ---------------------------------------------------------------------------
# The pieces (data)
# ---------------------------------------------------------------------------

# Each piece:
#   name, does: the tray's words
#   where: "ground" (it stands on the floor or on a platform: the player sets x), "air" (on a post:
#     x and h) or "deck" (a platform on legs: x and h; ground pieces stand on it)
#   turn: (least, most, start) angle in degrees, or None (the piece does not turn)
#   half_x: the half length that it takes on the track (m), for the placing rules
#   mk: the numbers of each strength (Mk 1, 2, 3)
PIECES: dict[str, dict[str, Any]] = {
    "deck": {
        "name": "Platform",
        "does": "Stands pieces up high",
        "where": "deck",
        "turn": None,
        "half_x": 4.0,
        "mk": ({}, {}, {}),
    },
    "kicker": {
        "name": "Bounce pad",
        "does": "Throws him on",
        "where": "ground",
        "turn": (20.0, 75.0, 40.0),
        "half_x": 0.9,
        "mk": ({"kick": 13.0}, {"kick": 19.0}, {"kick": 27.0}),
    },
    "spring": {
        "name": "Spring",
        "does": "Kicks him up",
        "where": "ground",
        "turn": None,
        "half_x": 0.6,
        "mk": ({"kick": 13.0}, {"kick": 20.0}, {"kick": 29.0}),
    },
    "ramp": {
        "name": "Ramp",
        "does": "A slide into a jump",
        "where": "ground",
        "turn": (12.0, 55.0, 30.0),
        "half_x": 2.0,
        "mk": ({"gain": 1.05}, {"gain": 1.3}, {"gain": 1.6}),
    },
    "fan": {
        "name": "Fan",
        "does": "Lifts him",
        "where": "ground",
        "turn": None,
        "half_x": 1.6,
        "mk": (
            {"radius": 1.6, "height": 12.0, "w0": 48.0, "lift": 45.0, "up": 13.0},
            {"radius": 2.2, "height": 26.0, "w0": 62.0, "lift": 60.0, "up": 19.0},
            {"radius": 3.0, "height": 55.0, "w0": 82.0, "lift": 80.0, "up": 27.0},
        ),
    },
    "tramp": {
        "name": "Trampoline",
        "does": "Soft catch, bounce on",
        "where": "ground",
        "turn": None,
        "half_x": 1.7,
        "mk": ({"e": 0.8}, {"e": 0.95}, {"e": 1.12}),
    },
    "balloons": {
        "name": "Balloons",
        "does": "Grab them: up he goes",
        "where": "air",
        "turn": None,
        "half_x": 0.8,
        "mk": ({"rise": 3.0, "secs": 3.0}, {"rise": 5.0, "secs": 5.0}, {"rise": 8.0, "secs": 9.0}),
    },
    "rocket": {
        "name": "Rocket ring",
        "does": "Straps on a rocket",
        "where": "air",
        "turn": (-30.0, 85.0, 20.0),
        "half_x": 0.9,
        "mk": ({"accel": 38.0, "secs": 0.8}, {"accel": 55.0, "secs": 1.0}, {"accel": 80.0, "secs": 1.3}),
    },
    "cannon": {
        "name": "Cannon",
        "does": "Catches him, fires again",
        "where": "air",
        "turn": (-5.0, 85.0, 35.0),
        "half_x": 1.2,
        "mk": ({"speed": 25.0}, {"speed": 35.0}, {"speed": 47.0}),
    },
    "rollers": {
        "name": "Rollers",
        "does": "Squeeze him flat, shoot him",
        "where": "ground",
        "turn": None,
        "half_x": 1.0,
        "mk": ({"rim": 28.0}, {"rim": 40.0}, {"rim": 56.0}),
    },
    "stretcher": {
        "name": "Stretcher",
        "does": "Pulls him long, then snap",
        "where": "air",
        "turn": (-10.0, 80.0, 30.0),
        "half_x": 1.2,
        "mk": ({"fling": 30.0, "pull": 4.0}, {"fling": 44.0, "pull": 6.0}, {"fling": 62.0, "pull": 9.0}),
    },
    "whirler": {
        "name": "Whirler",
        "does": "Spins him round, lets go",
        "where": "air",
        "turn": (0.0, 80.0, 40.0),
        "half_x": 3.0,
        "mk": ({"speed": 30.0}, {"speed": 45.0}, {"speed": 64.0}),
    },
    # The soft-body pieces of machine-2: each one changes his shape (big, flat, thin, wobbly)
    "pump": {
        "name": "Pump",
        "does": "Blows him up: he floats, then zips off",
        "where": "ground",
        "turn": None,
        "half_x": 0.9,
        "mk": (
            {"air": 1.75, "float_s": 2.0, "zip": 24.0},
            {"air": 1.9, "float_s": 3.2, "zip": 34.0},
            {"air": 2.0, "float_s": 4.5, "zip": 46.0},
        ),
    },
    "press": {
        "name": "Press",
        "does": "Slams him flat: he skids far",
        "where": "ground",
        "turn": None,
        "half_x": 1.3,
        "mk": ({"skid": 12.0, "flat_s": 1.6}, {"skid": 17.0, "flat_s": 2.4}, {"skid": 24.0, "flat_s": 3.2}),
    },
    "wobbler": {
        "name": "Wobbler",
        "does": "Shakes him to jelly, then boing",
        "where": "ground",
        "turn": (45.0, 90.0, 60.0),
        "half_x": 1.2,
        "mk": ({"up": 22.0}, {"up": 30.0}, {"up": 40.0}),
    },
    "tube": {
        "name": "Tube",
        "does": "Sucks him in thin, blows him out",
        "where": "air",
        "turn": (-10.0, 60.0, 15.0),
        "half_x": 2.0,
        "mk": ({"speed": 28.0, "gain": 1.15}, {"speed": 40.0, "gain": 1.3}, {"speed": 55.0, "gain": 1.45}),
    },
    # The breakables (wreck-track-1): things that he smashes through. Each one is a structure of the
    # block world (server/wreck.py, server/wreck_pieces.py): "wreck" is its kind there, and each Mk
    # gives its size. What breaks pays (WRECK_K). A barrel's first burst throws him on ("kick", m/s).
    # It stands whole again at each launch.
    "w_glass": {
        "name": "Glass wall",
        "does": "Smash it: glass pays",
        "where": "ground",
        "turn": None,
        "half_x": 0.4,
        "mk": ({"size": 1.0}, {"size": 1.5}, {"size": 2.0}),
        "wreck": {"kind": "wall", "mat": "glass", "cols": 2},
    },
    "w_crates": {
        "name": "Crate stack",
        "does": "Smash it: the crates fly",
        "where": "ground",
        "turn": None,
        "half_x": 1.5,
        "mk": ({"size": 1.0}, {"size": 1.34}, {"size": 1.67}),
        "wreck": {"kind": "crates"},
    },
    "w_barrels": {
        "name": "Blast barrels",
        "does": "Burst them: the blast throws him on",
        "where": "ground",
        "turn": None,
        "half_x": 1.0,
        "mk": ({"size": 0.67, "kick": 12.0}, {"size": 1.0, "kick": 17.0}, {"size": 1.34, "kick": 24.0}),
        "wreck": {"kind": "barrels", "rows": 2},
    },
    "w_tower": {
        "name": "Brick tower",
        "does": "Knock it down",
        "where": "ground",
        "turn": None,
        "half_x": 0.5,
        "mk": ({"size": 1.0}, {"size": 1.5}, {"size": 2.0}),
        "wreck": {"kind": "tower", "cols": 2},
    },
}
# The tray's and the Shop's order: what comes first in a game first
PIECE_ORDER: tuple[str, ...] = (
    "kicker", "spring", "w_glass", "ramp", "w_crates", "tramp", "w_barrels", "fan", "w_tower", "deck", "balloons",
    "cannon", "rocket", "pump", "rollers", "press", "wobbler", "stretcher", "tube", "whirler",
)
assert set(PIECE_ORDER) == set(PIECES)
# The breakables: no act of their own (the block world breaks them)
WRECK_KEYS = frozenset(k for k, p in PIECES.items() if "wreck" in p)
# The strange pieces: they do what only a soft body allows (the tray marks them)
STRANGE = frozenset({"rollers", "stretcher", "whirler", "pump", "press", "wobbler", "tube"})

# The shelf of each piece in the Shop: steps of (how many he owns, its strength 0..2, price $). Step 0
# is what a new player owns. Each step gives one more piece or a stronger one.
# The prices (machine-2, played from a new save to a 3 km machine): each step costs about two runs of
# the pay that a player earns when it comes in reach, so a next thing he wants is one to three runs off.
def _ladder(first: int, *prices: float) -> tuple[tuple[int, int, float], ...]:
    """Steps: (count, strength, price). ``first``: the count that a new player owns."""
    shape = ((1, 0), (2, 0), (2, 1), (3, 1), (3, 2), (4, 2)) if first else ((1, 0), (2, 0), (2, 1), (3, 1), (3, 2))
    head = ((first, 0, 0.0),) if first else ((0, 0, 0.0),)
    body = shape[1:] if first else shape
    return head + tuple((c, s, float(p)) for (c, s), p in zip(body, prices))


STEPS: dict[str, tuple[tuple[int, int, float], ...]] = {
    # A platform has one size: each step is one more
    "deck": ((0, 0, 0.0), (1, 0, 45.0), (2, 0, 90.0), (3, 0, 160.0), (4, 0, 260.0), (5, 0, 400.0), (6, 0, 600.0)),
    "kicker": _ladder(1, 12, 35, 80, 180, 400),
    "spring": _ladder(1, 15, 45, 100, 220, 480),
    "ramp": _ladder(0, 20, 50, 110, 230, 480),
    "tramp": _ladder(0, 26, 60, 130, 260, 520),
    "fan": _ladder(0, 40, 90, 180, 360, 700),
    "balloons": _ladder(0, 60, 130, 260, 500, 950),
    "cannon": _ladder(0, 100, 200, 400, 750, 1350),
    "rocket": _ladder(0, 150, 290, 550, 1000, 1800),
    "rollers": _ladder(0, 220, 420, 780, 1400, 2400),
    "stretcher": _ladder(0, 350, 650, 1200, 2100, 3600),
    "whirler": _ladder(0, 600, 1100, 2000, 3500, 6000),
    "pump": _ladder(0, 180, 360, 650, 1150, 2000),
    "press": _ladder(0, 260, 500, 900, 1600, 2800),
    "wobbler": _ladder(0, 320, 600, 1100, 1900, 3300),
    "tube": _ladder(0, 480, 900, 1600, 2800, 4800),
    # The breakables: one glass wall is in the box. Each pays a part of its price back in each run
    # that smashes it, and it stands again for the next run.
    "w_glass": _ladder(1, 15, 40, 90, 200, 420),
    "w_crates": _ladder(0, 25, 60, 130, 280, 560),
    "w_barrels": _ladder(0, 45, 110, 240, 480, 900),
    "w_tower": _ladder(0, 35, 80, 170, 340, 700),
}
MK_NAMES = ("", "Big ", "Mega ")

# The track: how far along it he may build, and how high the air pieces may go. Step 0 is free.
TRACK_STEPS: tuple[tuple[float, float, float], ...] = (
    # (length m, highest air piece m, price $)
    (60.0, 12.0, 0.0),
    (150.0, 25.0, 20.0),
    (400.0, 50.0, 75.0),
    (1000.0, 100.0, 220.0),
    (3000.0, 200.0, 650.0),
    # (machine-2: each far step about 3 runs of the pay where it comes: a 2.3 km run pays about $440)
    (10000.0, 400.0, 1300.0),
    (30000.0, 800.0, 3300.0),
    (100000.0, 1600.0, 9000.0),
)
TRACK_KEY = "m_track"
TRACK_FULL_SHARE = 0.75  # a flight past this share of his track: more track is his next buy
SHOP_PREFIX = "m_"

# Where a piece may stand
BUILD_FROM_M = 2.5  # the launch pier ends at 0.6 m: the first piece stands past it
AIR_MIN_H = 1.6  # an air piece's centre is at least this high
GAP_M = 0.2  # free track between two ground pieces
AIR_GAP_M = 2.2  # an air piece keeps this far from another air piece (centre to centre)
X_ROUND = 2  # a place is kept to the centimetre: the same machine gives the same run

# The platforms (machine-2): a deck DECK_THICK_M thick on legs, its top at h. Boop lands on it and
# rolls along it; ground pieces stand on it. A deck keeps DECK_CLEAR_M of room over another deck, so
# he fits between them, and an air piece keeps clear of a deck's slab.
DECK_HALF_M = float(PIECES["deck"]["half_x"])  # a deck is 8 m long
DECK_THICK_M = 0.35
DECK_HALF_Z = 1.4  # the deck's half width across the track (he cannot roll off its side)
DECK_MIN_H = 2.0
DECK_CLEAR_M = 1.8
DECK_GAP_M = 0.3
DECK_AIR_CLEAR_M = 1.2  # an air piece's centre keeps this far over a deck's top or under its slab
DECK_E = 0.25  # the deck's bounce (a wooden deck: a little)
DECK_KEEP = 0.94  # the share of his speed along the deck that a contact keeps, each substep (wood: smooth)
ON_H_EPS = 1e-3  # a ground piece stands on a deck when its h is the deck's top
DECK_HIT_NAME_MPS = 6.0  # a hit on a deck this hard: the hurt read-out names the platform

# ---------------------------------------------------------------------------
# The pay: by distance (docs/worklog/machine-1.md)
# ---------------------------------------------------------------------------

# $ = PAY_K * distance^PAY_POW: it grows with each metre, slower far out, so there is always more
# to get and no run floods the Shop.
PAY_K = 0.45
PAY_POW = 0.88
PAY_AIR_PER_S = 0.25  # each second in the air pays a little too
PAY_AIR_MAX_S = 120.0
HURT_SHARE = 0.5  # a run that ends with him hurt pays this share
# The breakables pay by what breaks: $1 for each value unit of the blocks that broke (glass 1,
# crate 1.5, barrel 3, brick 0.5: server/wreck_pieces.py MATERIALS). A block that only fell pays
# FELL_SHARE of it. The chains and the combo add their extra as in the wreck yards (server/wreck.py).
WRECK_K = 1.0
WRECK_KICK_DEG = 35.0  # a barrel's burst throws him on, this far up from the track
WRECK_FLOOR_BACK_M = 10.0  # the block world's floor reaches this far before the first breakable
WRECK_FLOOR_ON_M = 60.0  # and this far past the last one (the debris flies on)


def distance_pay(dist_m: float, air_s: float = 0.0) -> float:
    d = max(0.0, float(dist_m))
    return PAY_K * d**PAY_POW + PAY_AIR_PER_S * min(PAY_AIR_MAX_S, max(0.0, float(air_s)))


# ---------------------------------------------------------------------------
# The acts (design values)
# ---------------------------------------------------------------------------

GROUND_REACH_M = 1.15  # his centre this low over a ground piece: it acts
TRAMP_REACH_M = 2.2  # the trampoline catches him from this high (so the floor never takes the hit)
TRAMP_DECK_M = 0.62  # the trampoline's deck over the floor
AIR_REACH_M = 1.9  # an air piece catches his centre this near
BALLOON_REACH_M = 1.6
ROCKET_REACH_M = 1.6
WHIRL_ARM_M = 2.6  # the whirler's arm (hub to his centre)
WHIRL_REACH_M = WHIRL_ARM_M + 0.9
ROLLER_GAP_H = 0.55  # the rollers' gap over the floor
ROLLER_REACH_M = 1.5  # his centre this low in the rollers' span: they take him

KICK_TAU_S = 0.07
KICK_E = 0.72  # a pad keeps this share of his speed when that is more than its kick
KICK_SQUASH = 0.55
SPRING_TAU_S = 0.06
SPRING_SQUASH = 0.55
RAMP_TAU_S = 0.12
RAMP_SQUASH = 0.25
RAMP_MIN_VX = 2.5
CANNON_CATCH_S = 0.16
CANNON_HOLD_S = 0.35
CANNON_FIRE_S = 0.09
CANNON_SQUASH = 0.75  # the catch stops his front first, the shot pushes his back first
ROLLER_S = 0.13
ROLLER_FLAT = 0.55  # the rollers squeeze him this much flatter
ROLLER_ANGLE_DEG = 6.0
ROLLER_SQUASH = 0.6
STRETCH_GRAB_S = 0.14
STRETCH_PULL_S = 0.45
STRETCH_FLING_S = 0.05
WHIRL_GRAB_S = 0.08
WHIRL_SPINUP_S = 0.35
WHIRL_MIN_TURN_DEG = 240.0  # at least this much of a turn before he lets go (the show)
WHIRL_GRIP = 0.82  # the arm holds his whole body this hard; his hand holds all of it
BALLOON_GRIP = 2.5
BALLOON_ARM_SHARE = 0.12
BALLOON_MAX_G = 2.6
BALLOON_DRAG = 0.10
ROCKET_TRUNK_SHARE = 0.7
G_MPS2 = 9.81
# The pump: he fills (PUMP_FILL_S), floats (float_s), then leaks (PUMP_LEAK_S) and the jet zips him
# on, in a zigzag (a let-go balloon). The breath of Body 2 sets his size (server/body2.py).
PUMP_POP_MPS = 6.0  # the hose's puff lifts him off the ground
PUMP_FILL_S = 0.6
PUMP_RATE = 3.0
PUMP_LIFT_G = 0.32  # lift over the balloon's own (server/body2_air.py BUOY_G): he floats nearly level
PUMP_LEAK_S = 1.6
PUMP_LEAK_RATE = 1.4
PUMP_ZIG_HZ = 2.2
PUMP_ZIG_RAD = 0.55
# The press: the plate slams him flat (Body 2's pancake), shoots him on like a puck; he skids, then
# pops back up
PRESS_SLAM_S = 0.12
PRESS_SQUEEZE_MPS = 6.0  # the plate's push on his top, over the slam
PRESS_FLAT_AIR = 0.45
PRESS_FLAT_RATE = 12.0
PRESS_POP_MPS = 4.5
PRESS_SLIDE_DECEL = 1.0  # flat, he slides like a puck: he loses at most this speed a second (m/s^2)
# The wobbler: it holds him on its plate and shakes him (his jelly wobbles), then throws him along its arrow
WOB_STOP_S = 0.25
WOB_SHAKE_S = 0.9
WOB_HZ = 6.5
WOB_AMP_MPS = 2.0  # the plate's shake speed at the end (it grows from a fifth of this)
WOB_THROW_S = 0.08
WOB_SQUASH = 0.6
# The tube: it sucks him into its back end, squeezes him thin and long through it, and blows him out
TUBE_LEN_M = 3.6
TUBE_CATCH_S = 0.1
TUBE_PASS_S = 0.3
TUBE_THIN = 0.45  # his width in the tube, as a part of his own
TUBE_LONG = 1.7  # his length in the tube, as a part of his own
TUBE_SHOT_S = 0.06

# The trace of the last flight (machine-2): his centre's path, so that he builds with sight of where
# he flew. A point each TRACE_DT_S; a long flight keeps every second point and doubles the step.
TRACE_DT_S = 0.05
TRACE_MAX = 900
LAND_H_M = 0.8  # his centre this low over what he stands on: he touched down (the first landing)

# The page's extension (docs/PROTOCOL.md section 10): the act in progress
EXT_RANGE_MACHINE = 0x0110
_EXT_FMT = "<HBBff"  # piece id (0: none), act kind index, the act's step, a value (the whirler's angle), its time
# The kind index on the wire: fixed (a new piece goes at the end; client/src/protocol.js MACHINE_KINDS)
ACT_KINDS = (
    "", "kicker", "spring", "ramp", "fan", "tramp", "balloons", "rocket", "cannon", "rollers", "stretcher", "whirler",
    "deck", "pump", "press", "wobbler", "tube",
)

# The wire (docs/PROTOCOL.md section 10): put a piece on the track, move or turn it, take it back
MACHINE_COMMANDS = frozenset({"machine_place", "machine_move", "machine_take"})


def mk_of(key: str, level: int) -> dict[str, float]:
    mk = PIECES[key]["mk"]
    return dict(mk[max(0, min(len(mk) - 1, int(level)))])


def step_top(key: str) -> int:
    return len(STEPS[key]) - 1 if key in STEPS else len(TRACK_STEPS) - 1


def owned(key: str, step: int) -> tuple[int, int]:
    """(count, strength) of a piece at a step of its shelf."""
    s = STEPS[key][max(0, min(step_top(key), int(step)))]
    return int(s[0]), int(s[1])


def track_of(step: int) -> tuple[float, float]:
    """(length, highest air piece) of the track at a step."""
    s = TRACK_STEPS[max(0, min(len(TRACK_STEPS) - 1, int(step)))]
    return float(s[0]), float(s[1])


def clamp_angle(key: str, a: Any) -> float:
    t = PIECES[key]["turn"]
    if t is None:
        return 0.0
    if not _num(a):
        return float(t[2])
    return round(max(t[0], min(t[1], float(a))), 1)


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _len_text(m: float) -> str:
    return f"{m / 1000.0:g} km" if m >= 1000.0 else f"{m:g} m"


def _count_text(key: str, n: int, s: int) -> str:
    name = PIECES[key]["name"]
    if n <= 0:
        return f"No {name.lower()}"
    if n > 1 and not name.endswith("s"):
        name += "s"
    return f"{n} {MK_NAMES[s]}{name}"


def _step_line(key: str, i: int) -> str:
    c, s, _p = STEPS[key][i]
    if i == 0:
        return "In your box from the start." if c > 0 else ""
    c0, _s0, _ = STEPS[key][i - 1]
    if c > c0:
        return f"One more for your track ({c} in all)."
    return "Each one is stronger." if s == 1 else "Each one is much stronger."


# ---------------------------------------------------------------------------
# The breakables: their blocks in the block world (server/wreck.py)
# ---------------------------------------------------------------------------

_SHAPES: dict[tuple[str, int], dict[str, Any]] = {}


def wreck_shape(key: str, level: int) -> dict[str, Any]:
    """The blocks of a breakable at a strength, round its foot's centre: {"w", "h", "blocks":
    [[mat, cx, cy, hx, hy], ...]}. The page draws its ghost from it."""
    k = (key, max(0, min(2, int(level))))
    if k not in _SHAPES:
        spec = PIECES[key]
        mk = mk_of(key, k[1])
        built = wp.build_piece({**spec["wreck"], "x": 0.0, "y": 0.0, "size": float(mk["size"])})
        w = float(built["x1"] - built["x0"])
        _SHAPES[k] = {
            "w": round(w, 4),
            "h": round(float(built["y1"]), 4),
            "blocks": [[b["mat"], round(b["x"] - 0.5 * w, 4), round(b["y"], 4), round(b["hx"], 4), round(b["hy"], 4)] for b in built["blocks"]],
        }
    return _SHAPES[k]


def wreck_build(machine: Machine) -> dict[str, Any] | None:
    """The block world of his track: its breakables as wreck_pieces rows, the floor under them and
    a slab on each platform that holds one. Track coordinates (x from the rig's origin, y over the
    floor). None: no breakable stands on his track."""
    rows: list[dict[str, Any]] = []
    x0, x1 = math.inf, -math.inf
    for p in sorted(machine.pieces, key=lambda q: q.x):
        if p.key not in WRECK_KEYS:
            continue
        lv = machine.strength(p.key)
        mk = mk_of(p.key, lv)
        w = float(wreck_shape(p.key, lv)["w"])
        rows.append({
            **PIECES[p.key]["wreck"], "x": p.x - 0.5 * w, "y": p.h, "size": float(mk["size"]),
            "name": MK_NAMES[lv] + PIECES[p.key]["name"], "kick": float(mk.get("kick", 0.0)), "pid": p.pid,
        })
        x0, x1 = min(x0, p.x - 0.5 * w), max(x1, p.x + 0.5 * w)
    if not rows:
        return None
    slabs = []
    for d in machine.pieces:
        if d.key == "deck" and any(q.key in WRECK_KEYS for q in machine.riders(d)):
            slabs.append((d.x, d.h - 0.5 * DECK_THICK_M, DECK_HALF_M, 0.5 * DECK_THICK_M))
    return {"pieces": rows, "floor": (x0 - WRECK_FLOOR_BACK_M, x1 + WRECK_FLOOR_ON_M), "slabs": slabs}


# ---------------------------------------------------------------------------
# The machine: the placed pieces and what the player owns (the save)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Placed:
    pid: int
    key: str
    x: float
    h: float = 0.0
    a: float = 0.0

    def to_json(self) -> dict[str, Any]:
        return {"id": self.pid, "key": self.key, "x": round(self.x, X_ROUND), "h": round(self.h, X_ROUND), "a": round(self.a, 1)}


@dataclass
class Machine:
    """The player's machine: his shelf steps, his track, and the pieces on it."""

    steps: dict[str, int] = field(default_factory=dict)  # piece key -> step (0: a new player's)
    track: int = 0
    pieces: list[Placed] = field(default_factory=list)
    next_id: int = 1

    # -- what he owns --------------------------------------------------

    def step(self, key: str) -> int:
        return max(0, min(step_top(key), int(self.steps.get(key, 0))))

    def count(self, key: str) -> int:
        return owned(key, self.step(key))[0]

    def strength(self, key: str) -> int:
        return owned(key, self.step(key))[1]

    def used(self, key: str) -> int:
        return sum(1 for p in self.pieces if p.key == key)

    def length(self) -> float:
        return track_of(self.track)[0]

    def ceiling(self) -> float:
        return track_of(self.track)[1]

    # -- the shop ------------------------------------------------------

    @staticmethod
    def shop_key(key: str) -> str:
        return SHOP_PREFIX + key

    @staticmethod
    def is_shop_key(key: Any) -> bool:
        return isinstance(key, str) and key.startswith(SHOP_PREFIX) and (key == TRACK_KEY or key[len(SHOP_PREFIX):] in PIECES)

    def price(self, shop_key: str) -> float | None:
        if shop_key == TRACK_KEY:
            return None if self.track >= len(TRACK_STEPS) - 1 else float(TRACK_STEPS[self.track + 1][2])
        key = shop_key[len(SHOP_PREFIX):]
        if key not in PIECES or self.step(key) >= step_top(key):
            return None
        return float(STEPS[key][self.step(key) + 1][2])

    def level(self, shop_key: str) -> int:
        if shop_key == TRACK_KEY:
            return self.track
        return self.step(shop_key[len(SHOP_PREFIX):])

    def buy(self, shop_key: str) -> None:
        if shop_key == TRACK_KEY:
            self.track = min(len(TRACK_STEPS) - 1, self.track + 1)
            return
        key = shop_key[len(SHOP_PREFIX):]
        self.steps[key] = min(step_top(key), self.step(key) + 1)

    # -- the placing rules --------------------------------------------

    def deck_under(self, x: float, h: float, hx: float = 0.0, skip: Any = ()) -> Placed | None:
        """The deck whose top is at h and that holds x +- hx, or None."""
        for p in self.pieces:
            if p.key != "deck" or p.pid in skip:
                continue
            if abs(p.h - h) <= ON_H_EPS and x - hx >= p.x - DECK_HALF_M - 1e-6 and x + hx <= p.x + DECK_HALF_M + 1e-6:
                return p
        return None

    def riders(self, deck: Placed) -> list[Placed]:
        """The ground pieces that stand on a deck."""
        return [
            p for p in self.pieces
            if PIECES[p.key]["where"] == "ground" and abs(p.h - deck.h) <= ON_H_EPS and p.h > 0.0
            and abs(p.x - deck.x) <= DECK_HALF_M + 1e-6
        ]

    def fits(self, key: str, x: float, h: float, skip: Any = -1) -> bool:
        spec = PIECES.get(key)
        if spec is None or not (math.isfinite(x) and math.isfinite(h)):
            return False
        skip = set(skip) if isinstance(skip, (set, frozenset, list, tuple)) else {skip}
        others = [p for p in self.pieces if p.pid not in skip]
        hx = float(spec["half_x"])
        where = spec["where"]
        if x - hx < BUILD_FROM_M or x + hx > self.length():
            return False
        if where == "deck":
            if h < DECK_MIN_H or h > self.ceiling():
                return False
            for p in others:
                w = PIECES[p.key]["where"]
                if w == "deck":
                    if abs(p.x - x) < 2.0 * DECK_HALF_M + DECK_GAP_M and abs(p.h - h) < DECK_CLEAR_M:
                        return False
                elif w == "air":
                    if abs(p.x - x) < DECK_HALF_M + 0.6 and -DECK_THICK_M - DECK_AIR_CLEAR_M < p.h - h < DECK_AIR_CLEAR_M:
                        return False
            return True
        if where == "air":
            if h < AIR_MIN_H or h > self.ceiling():
                return False
            for p in others:
                w = PIECES[p.key]["where"]
                if w == "air":
                    if math.hypot(p.x - x, p.h - h) < AIR_GAP_M + 0.5 * (hx + float(PIECES[p.key]["half_x"])):
                        return False
                elif w == "deck":
                    if abs(p.x - x) < DECK_HALF_M + 0.6 and -DECK_THICK_M - DECK_AIR_CLEAR_M < h - p.h < DECK_AIR_CLEAR_M:
                        return False
            return True
        # A ground piece: on the floor (h 0) or on a deck's top
        if h > 0.0 and self.deck_under(x, h, hx, skip) is None:
            return False
        for p in others:
            if PIECES[p.key]["where"] != "ground" or abs(p.h - h) > ON_H_EPS:
                continue
            ph = float(PIECES[p.key]["half_x"])
            if x + hx + GAP_M > p.x - ph and x - hx - GAP_M < p.x + ph:
                return False
        return True

    def place(self, key: str, x: Any, h: Any = 0.0, a: Any = None) -> Placed | None:
        if key not in PIECES or not _num(x):
            return None
        if self.used(key) >= self.count(key):
            return None
        x = round(float(x), X_ROUND)
        h = round(float(h), X_ROUND) if _num(h) and (PIECES[key]["where"] != "ground" or float(h) > 0.0) else 0.0
        if not self.fits(key, x, h):
            return None
        p = Placed(self.next_id, key, x, h, clamp_angle(key, a))
        self.next_id += 1
        self.pieces.append(p)
        return p

    def move(self, pid: Any, x: Any, h: Any = None, a: Any = None) -> Placed | None:
        p = next((q for q in self.pieces if q.pid == pid), None)
        if p is None:
            return None
        nx = round(float(x), X_ROUND) if _num(x) else p.x
        nh = p.h
        if _num(h):
            nh = round(max(0.0, float(h)), X_ROUND)
        if nx != p.x or nh != p.h:
            if p.key == "deck":
                # The pieces on a deck go with it
                ride = self.riders(p)
                old = [(q, q.x, q.h) for q in [p, *ride]]
                dx, dh = nx - p.x, nh - p.h
                p.x, p.h = nx, nh
                for q in ride:
                    q.x, q.h = round(q.x + dx, X_ROUND), round(q.h + dh, X_ROUND)
                moved = {q.pid for q, _, _ in old}
                ok = all(self.fits(q.key, q.x, q.h, skip=moved if q.key == "deck" else moved - {p.pid}) for q, _, _ in old)
                if not ok:
                    for q, ox, oh in old:
                        q.x, q.h = ox, oh
                    return None
            else:
                if not self.fits(p.key, nx, nh, skip=p.pid):
                    return None
                p.x, p.h = nx, nh
        if a is not None:
            p.a = clamp_angle(p.key, a)
        return p

    def take(self, pid: Any) -> bool:
        """A piece back to the box (a deck: with the pieces on it)."""
        p = next((q for q in self.pieces if q.pid == pid), None)
        if p is None:
            return False
        gone = {p.pid} | ({q.pid for q in self.riders(p)} if p.key == "deck" else set())
        self.pieces = [q for q in self.pieces if q.pid not in gone]
        return True

    def trim(self) -> bool:
        """Pieces past the track or over the counts go back to the box (a smaller save). True: a change."""
        keep: list[Placed] = []
        for p in sorted(self.pieces, key=lambda q: q.pid):
            if p.key not in PIECES or sum(1 for q in keep if q.key == p.key) >= self.count(p.key):
                continue
            if p.x + float(PIECES[p.key]["half_x"]) > self.length() + 1e-6:
                continue
            keep.append(p)
        # A piece up high with no deck under it goes back too
        decks = [p for p in keep if p.key == "deck"]
        keep = [
            p for p in keep
            if PIECES[p.key]["where"] != "ground" or p.h <= 0.0
            or any(abs(d.h - p.h) <= ON_H_EPS and abs(p.x - d.x) <= DECK_HALF_M + 1e-6 for d in decks)
        ]
        changed = len(keep) != len(self.pieces)
        self.pieces = keep
        return changed

    def signature(self) -> tuple[Any, ...]:
        return tuple((p.key, p.x, p.h, p.a) for p in sorted(self.pieces, key=lambda q: q.pid))

    def sig(self) -> int:
        """A short mark of the machine as it stands and its strengths: the page dims the trace of a
        flight through a machine that changed since."""
        mk = tuple(self.strength(k) for k in sorted({p.key for p in self.pieces}))
        return zlib.crc32(repr((self.signature(), mk)).encode("ascii"))

    # -- the save ------------------------------------------------------

    def to_json(self) -> dict[str, Any]:
        return {
            "steps": {k: int(v) for k, v in sorted(self.steps.items()) if v > 0},
            "track": int(self.track),
            "pieces": [p.to_json() for p in sorted(self.pieces, key=lambda q: q.pid)],
            "next_id": int(self.next_id),
        }

    @property
    def empty(self) -> bool:
        return not self.steps and self.track == 0 and not self.pieces

    @staticmethod
    def from_json(obj: Any) -> Machine:
        m = Machine()
        if not isinstance(obj, dict):
            return m
        st = obj.get("steps")
        if isinstance(st, dict):
            m.steps = {k: max(0, min(step_top(k), int(v))) for k, v in st.items() if k in PIECES and _whole(v)}
        if _whole(obj.get("track")):
            m.track = max(0, min(len(TRACK_STEPS) - 1, int(obj["track"])))
        nid = 1
        rows = obj.get("pieces")
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or row.get("key") not in PIECES or not _whole(row.get("id")):
                continue
            if not _num(row.get("x")):
                continue
            key = str(row["key"])
            h = max(0.0, float(row["h"])) if _num(row.get("h")) else 0.0
            m.pieces.append(Placed(int(row["id"]), key, round(float(row["x"]), X_ROUND), round(h, X_ROUND), clamp_angle(key, row.get("a"))))
            nid = max(nid, int(row["id"]) + 1)
        m.next_id = max(nid, int(obj["next_id"]) if _whole(obj.get("next_id")) else 1)
        m.trim()
        return m

    @staticmethod
    def merge(a: Machine, b: Machine) -> Machine:
        """Two saves: the larger steps, and the pieces of the one with more pieces (a saved machine
        wins over the empty machine of a fresh session)."""
        out = Machine()
        for k in set(a.steps) | set(b.steps):
            out.steps[k] = max(int(a.steps.get(k, 0)), int(b.steps.get(k, 0)))
        out.track = max(a.track, b.track)
        src = a if len(a.pieces) >= len(b.pieces) else b
        out.pieces = [Placed(p.pid, p.key, p.x, p.h, p.a) for p in src.pieces]
        out.next_id = max(a.next_id, b.next_id)
        out.trim()
        return out

    # -- the wire ------------------------------------------------------

    def shelf_rows(self) -> list[dict[str, Any]]:
        """The Machine shelves of the Shop: rows in the form of a kit row (client/src/range_shop.js)."""
        rows = []
        ln, _ce = self.length(), self.ceiling()
        rows.append(
            {
                "key": TRACK_KEY,
                "piece": "track",
                "name": "Your track",
                "tier": f"{_len_text(ln)} of track",
                "kind": "machine",
                "level": self.track,
                "worn": self.track,
                "wear_min": 0,
                "top": len(TRACK_STEPS) - 1,
                "value": ln,
                "price": self.price(TRACK_KEY),
                "text": "More track to build on, and taller posts.",
                "tiers": [
                    {
                        "level": i, "name": f"{_len_text(L)} of track", "value": L,
                        "price": None if i == 0 else float(p),
                        "line": f"Build up to {_len_text(L)} out and {_len_text(H)} up.",
                        "helps_from": 1, "dream": False,
                    }
                    for i, (L, H, p) in enumerate(TRACK_STEPS)
                ],
            }
        )
        for key in PIECE_ORDER:
            st = self.step(key)
            n, s = owned(key, st)
            rows.append(
                {
                    "key": self.shop_key(key),
                    "piece": key,
                    "name": PIECES[key]["name"],
                    "tier": _count_text(key, n, s),
                    "kind": "machine",
                    "level": st,
                    "worn": st,
                    "wear_min": 0,
                    "top": step_top(key),
                    "value": float(n),
                    "price": self.price(self.shop_key(key)),
                    "text": PIECES[key]["does"] + ".",
                    "strange": key in STRANGE,
                    "tiers": [
                        {
                            "level": i, "name": _count_text(key, c, k), "value": float(c),
                            "price": None if i == 0 else float(p),
                            "line": _step_line(key, i), "helps_from": 1, "dream": False,
                        }
                        for i, (c, k, p) in enumerate(STEPS[key])
                    ],
                }
            )
        return rows

    def full(self, dist_m: float) -> bool:
        """His flight reaches the far part of his track: he needs more track to build on."""
        return self.price(TRACK_KEY) is not None and float(dist_m) > TRACK_FULL_SHARE * self.length()

    def next_buys(self, money: float, pay_per_run: float, n: int = 2, dist_m: float = 0.0) -> list[dict[str, Any]]:
        """The card's offers after a run on his track: the cheapest next steps of his machine.
        More track comes first when his flight reaches the far part of his track (it is full)."""
        out = []
        for row in self.shelf_rows():
            price = row["price"]
            if price is None:
                continue
            nxt = row["tiers"][int(row["level"]) + 1]
            out.append(
                {
                    "key": row["key"], "name": row["name"], "tier": nxt["name"], "kind": "machine",
                    "level": int(row["level"]) + 1, "now": row["tier"], "next": nxt["name"],
                    "now_v": float(row["value"]), "next_v": float(nxt["value"]), "parts": [],
                    "price": float(price),
                    "runs": 0 if money >= price else int(math.ceil((price - money) / max(0.01, pay_per_run))),
                    "text": nxt["line"] or row["text"],
                }
            )
        full = self.full(dist_m)
        out.sort(key=lambda r: (not (full and r["key"] == TRACK_KEY), r["price"]))
        return out[:n]

    def scene_json(self) -> dict[str, Any]:
        """SCENE.range.machine: the machine on the track, and what he owns."""
        return {
            "length": self.length(),
            "ceiling": self.ceiling(),
            "track": self.track,
            "pieces": [p.to_json() for p in self.pieces],
            "sig": self.sig(),
            "own": {
                k: {"count": self.count(k), "mk": self.strength(k), "step": self.step(k), "price": self.price(self.shop_key(k))}
                for k in PIECE_ORDER
            },
        }


def hello_json() -> dict[str, Any]:
    """HELLO.range.machine: the pieces as data for the page's tray, its pictures and its ghosts."""
    return {
        "order": list(PIECE_ORDER),
        "pieces": {
            k: {
                "name": p["name"], "does": p["does"], "where": p["where"],
                "turn": list(p["turn"]) if p["turn"] else None,
                "half_x": float(p["half_x"]), "mk": [dict(m) for m in p["mk"]], "strange": k in STRANGE,
                **({"wreck": {
                    "kind": p["wreck"]["kind"],
                    "mk": [wreck_shape(k, i) for i in range(len(p["mk"]))],
                    "top": max(wreck_shape(k, i)["h"] for i in range(len(p["mk"]))),
                    "kick": [float(m.get("kick", 0.0)) for m in p["mk"]],
                    "kick_deg": WRECK_KICK_DEG,
                }} if k in WRECK_KEYS else {}),
            }
            for k, p in PIECES.items()
        },
        "track": [[L, H] for L, H, _ in TRACK_STEPS],
        "build_from": BUILD_FROM_M,
        "air_min_h": AIR_MIN_H,
        "gap": GAP_M,
        "air_gap": AIR_GAP_M,
        "deck": {"half": DECK_HALF_M, "thick": DECK_THICK_M, "min_h": DECK_MIN_H, "clear": DECK_CLEAR_M, "gap": DECK_GAP_M, "air_clear": DECK_AIR_CLEAR_M},
        "reach": {
            "ground": GROUND_REACH_M, "air": AIR_REACH_M, "whirl_arm": WHIRL_ARM_M, "tramp_deck": TRAMP_DECK_M,
            "roller_gap": ROLLER_GAP_H, "tramp": TRAMP_REACH_M,
        },
        "pay": {"k": PAY_K, "pow": PAY_POW, "air": PAY_AIR_PER_S, "wreck": WRECK_K,
                "mats": {m: float(v["value"]) for m, v in wp.MATERIALS.items() if v["value"] > 0}, "fell": wp.FELL_SHARE},
        "ext_id": EXT_RANGE_MACHINE,
    }


# ---------------------------------------------------------------------------
# One run through the machine
# ---------------------------------------------------------------------------


def _unit(a_deg: float) -> tuple[float, float]:
    r = math.radians(a_deg)
    return math.cos(r), math.sin(r)


def _seg_point_dist(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> tuple[float, float]:
    """(distance, t) from a point to the segment a-b."""
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
    return math.hypot(ax + t * vx - px, ay + t * vy - py), t


@dataclass
class Act:
    """The act of one piece on him now."""

    piece: Placed
    mk: dict[str, float]
    t: float = 0.0
    stage: int = 0  # the act's own steps (a catch, a hold, a shot ...)
    v_in: tuple[float, float] = (0.0, 0.0)
    data: dict[str, float] = field(default_factory=dict)


# The pieces whose act goes on with him (he flies on, it acts): the others hold him while they act
CARRY = frozenset({"balloons", "rocket", "pump", "press"})


class MachineRun:
    """The machine in one run: which piece acts now, and which ones have acted (they go dark)."""

    def __init__(self) -> None:
        self.on = False
        self.pieces: list[Placed] = []
        self.mk: dict[str, int] = {}
        self.spent: set[int] = set()
        self.act: Act | None = None
        self.carry: list[Act] = []  # acts that go on with him (the balloons, a rocket)
        self.last: tuple[float, float] | None = None
        self.acted = 0  # acts in this run
        self.hit_piece = ""  # the last piece that acted on him (the read-out names it)
        self.hit_t = -1.0e9
        self.changed = False  # a piece went dark: the scene shows it
        self._groups: dict[str, np.ndarray] | None = None
        self._vpart_id = 0
        self.time_s = 0.0
        self.has_fan = False
        self.fan_t = -1.0e9  # the last time a fan lifted him
        # The trace of this flight, and of the last one (SCENE.range.machine.trace)
        self.trace: list[tuple[float, float]] = []
        self._trace_dt = TRACE_DT_S
        self._trace_t = 0.0
        self.land_d: float | None = None
        self.land_h = 0.0
        self.sig = 0
        self.last_trace: dict[str, Any] | None = None
        self.decks: list[Placed] = []  # the platforms (the solver meets them: server/range_world.py)
        # His air (Body 2's target volume and its rate) that the pump or the press sets now, or None
        self.air_override: tuple[float, float] | None = None
        # His powers on his track (server/track_picks.py sets them at each launch): a factor on the
        # numbers of each piece, a factor on all, the Pinball's share for each act before, and the
        # Echo (the throws that come again at his next landings)
        self.boost: dict[str, float] = {}
        self.boost_all = 1.0
        self.pinball = 0.0
        self.echo = 0
        self.echo_q: list[tuple[float, float]] = []

    # -- the run -------------------------------------------------------

    def start(self, machine: Machine, on: bool) -> None:
        self.on = bool(on)
        self.pieces = sorted((Placed(p.pid, p.key, p.x, p.h, p.a) for p in machine.pieces), key=lambda p: p.x)
        self.decks = [p for p in self.pieces if p.key == "deck"]
        self.mk = {k: machine.strength(k) for k in PIECE_ORDER}
        self.has_fan = any(p.key == "fan" for p in self.pieces)
        self.fan_t = -1.0e9
        self.spent = set()
        self.act = None
        self.carry = []
        self.last = None
        self.acted = 0
        self.hit_piece = ""
        self.hit_t = -1.0e9
        self.changed = True
        self.time_s = 0.0
        self.trace = []
        self._trace_dt = TRACE_DT_S
        self._trace_t = -1.0
        self.land_d = None
        self.land_h = 0.0
        self.sig = machine.sig()
        self.boost, self.boost_all, self.pinball, self.echo, self.echo_q = {}, 1.0, 0.0, 0, []

    def set_pieces(self, machine: Machine) -> None:
        """The machine changed between runs (the fans blow before a launch too)."""
        self.pieces = sorted((Placed(p.pid, p.key, p.x, p.h, p.a) for p in machine.pieces), key=lambda p: p.x)
        self.decks = [p for p in self.pieces if p.key == "deck"]
        self.mk = {k: machine.strength(k) for k in PIECE_ORDER}
        self.has_fan = any(p.key == "fan" for p in self.pieces)

    def deck_boxes(self, to_d: float, to_h: float) -> list[tuple[float, float, float, float]]:
        """The decks in solver coordinates: (x0, x1, bottom, top). ``to_d``, ``to_h``: add to a solver
        x, y for d, h."""
        return [
            (p.x - DECK_HALF_M - to_d, p.x + DECK_HALF_M - to_d, p.h - DECK_THICK_M - to_h, p.h - to_h)
            for p in self.decks
        ]

    def stop(self) -> None:
        self.act = None
        self.carry = []
        self.air_override = None
        if self.on and self.trace:
            end = self.trace[-1][0] if self.last is None else self.last[0]
            self.last_trace = {
                "pts": [[round(d, 2), round(h, 2)] for d, h in self.trace],
                "land": round(self.land_d if self.land_d is not None else end, 2),
                "land_h": round(self.land_h, 2),
                "end": round(end, 2),
                "sig": self.sig,
            }
        self.trace = []

    def _record(self, d: float, h: float, vy: float) -> None:
        """The trace: a point each step, the first landing once."""
        if self.time_s - self._trace_t >= self._trace_dt:
            self._trace_t = self.time_s
            self.trace.append((d, h))
            if len(self.trace) > TRACE_MAX:
                self.trace = self.trace[::2]
                self._trace_dt *= 2.0
        if self.land_d is None and self.time_s > 0.3 and vy <= 0.0:
            f = self.floor_at(d, h)
            if h - f < LAND_H_M:
                self.land_d = d
                self.land_h = f

    def floor_at(self, d: float, h: float) -> float:
        """The height of what he would stand on at d: the highest deck under him, or the floor."""
        top = 0.0
        for p in self.decks:
            if abs(d - p.x) <= DECK_HALF_M and p.h <= h + 0.3 and p.h > top:
                top = p.h
        return top

    def mk_now(self, key: str, before: int = 0) -> dict[str, float]:
        """The numbers of a piece in this run: its Mk, times his powers' factors (server/track_picks.py
        BOOST_FIELDS: which numbers grow). ``before``: the acts before it in this flight (Pinball)."""
        mk = mk_of(key, self.mk.get(key, 0))
        k = self.boost_all * self.boost.get(key, 1.0) * (1.0 + self.pinball * before)
        if k == 1.0:
            return mk
        from .track_picks import boost_mk

        return boost_mk(key, mk, k)

    @property
    def busy(self) -> bool:
        """A piece holds him now (the run does not end while a cannon holds him or a fan lifts him)."""
        return self.act is not None or bool(self.carry) or self.time_s - self.fan_t < 0.3

    @property
    def active(self) -> bool:
        return self.act is not None or bool(self.carry)

    def _bind(self, vpart: np.ndarray) -> dict[str, np.ndarray]:
        if self._groups is None or self._vpart_id != id(vpart):
            self._vpart_id = id(vpart)
            from .range_levels import PARTS

            def ids(*names: str) -> np.ndarray:
                want = [PARTS.index(n) for n in names]
                idx = np.nonzero(np.isin(vpart, want))[0].astype(np.int64)
                return idx if len(idx) else np.arange(len(vpart), dtype=np.int64)

            self._groups = {
                "head": ids("head"),
                "front": ids("head", "torso", "arm_l", "arm_r"),
                "back": ids("pelvis", "leg_l", "leg_r"),
                "trunk": ids("torso", "pelvis"),
                "hand": ids("arm_r"),
                "legs": ids("leg_l", "leg_r"),
            }
        return self._groups

    # -- per tick ------------------------------------------------------

    def tick(self, d: float, h: float, vx: float, vy: float, dt: float, flying: bool, limp: bool) -> None:
        """Once a tick (true place and speed of his centre): start the act of a piece that he meets."""
        if not self.on:
            return
        self.time_s += dt
        prev = self.last
        self.last = (d, h)
        if flying:
            self._record(d, h, vy)
        if not flying or prev is None or self.act is not None:
            return
        best: tuple[float, Placed] | None = None
        pd, ph = prev
        for p in self.pieces:
            if p.pid in self.spent or p.key in ("fan", "deck") or p.key in WRECK_KEYS:
                continue
            hx = float(PIECES[p.key]["half_x"])
            if p.x + hx + 4.0 < min(pd, d) or p.x - hx - 4.0 > max(pd, d):
                continue
            t = self._meets(p, pd, ph, d, h, vx, vy)
            if t is not None and (best is None or t < best[0]):
                best = (t, p)
        if best is None:
            return
        p = best[1]
        act = Act(piece=p, mk=self.mk_now(p.key, self.acted), v_in=(vx, vy))
        if p.key == "whirler":
            act.data["ang"] = math.atan2(h - p.h, d - p.x)
            act.data["turned"] = 0.0
            act.data["w"] = max(3.0, math.hypot(vx, vy) / WHIRL_ARM_M)
        self.spent.add(p.pid)
        self.changed = True
        self.acted += 1
        self.hit_piece = p.key
        self.hit_t = self.time_s
        if p.key in CARRY:
            self.carry.append(act)  # it goes on with him: no hold
        else:
            self.act = act

    def _meets(self, p: Placed, pd: float, ph: float, d: float, h: float, vx: float, vy: float) -> float | None:
        """Where on this tick's path his centre meets the piece (0..1), or None."""
        key = p.key
        spec = PIECES[key]
        hx = float(spec["half_x"])
        if spec["where"] == "ground":
            reach = TRAMP_REACH_M if key == "tramp" else (ROLLER_REACH_M if key == "rollers" else GROUND_REACH_M)
            if key == "tramp" and vy > -0.5:
                return None  # the trampoline takes a fall
            if key == "ramp" and vx < RAMP_MIN_VX:
                return None
            # The path in this tick, in a few steps (a fast body crosses a piece in one tick). A piece on
            # a deck acts from the deck's top (p.h)
            n = max(1, int(math.ceil(math.hypot(d - pd, h - ph) / 0.25)))
            for i in range(n + 1):
                t = i / n
                x = pd + (d - pd) * t
                y = ph + (h - ph) * t - p.h
                if abs(x - p.x) <= hx + 0.15 and -0.6 <= y <= reach:
                    return t
            return None
        r = WHIRL_REACH_M if key == "whirler" else (BALLOON_REACH_M if key == "balloons" else (ROCKET_REACH_M if key == "rocket" else AIR_REACH_M))
        dist, t = _seg_point_dist(pd, ph, d, h, p.x, p.h)
        return t if dist <= r else None

    # -- the air of the fans ------------------------------------------

    def wind_at(self, pts: np.ndarray, to_d: float, to_h: float) -> np.ndarray | None:
        """The fans' air at solver points (N, 3). ``to_d``, ``to_h``: add to a solver x, y for d, h."""
        if not self.on:
            return None
        w = None
        x0 = float(pts[0, 0]) + to_d
        for p in self.pieces:
            if p.key != "fan":
                continue
            mk = self.mk_now("fan")
            rad = float(mk["radius"])
            if abs(x0 - p.x) > rad + 3.0:
                continue
            dx = pts[:, 0].astype(np.float64) + (to_d - p.x)
            hy = pts[:, 1].astype(np.float64) + (to_h - p.h)
            r2 = (dx * dx + pts[:, 2].astype(np.float64) ** 2) / (rad * rad)
            edge = np.clip((1.0 - r2) * 3.0, 0.0, 1.0)
            prof = edge * np.clip(2.0 * (1.0 - hy / float(mk["height"])), 0.0, 1.0) * (hy > -0.3)
            if not np.any(prof > 0.0):
                continue
            if w is None:
                w = np.zeros_like(pts, dtype=np.float64)
            w[:, 1] += float(mk["w0"]) * prof
        return w

    # -- per substep ---------------------------------------------------

    def push(
        self, vel: np.ndarray, pos: np.ndarray, w_com: np.ndarray, vpart: np.ndarray, dt: float,
        to_d: float, to_h: float, flying: bool,
    ) -> None:
        """The act of the piece on each vertex, before the substep moves the body."""
        if not self.on or not flying or (self.act is None and not self.carry and not self.has_fan):
            return
        g = self._bind(vpart)
        self.air_override = None
        c = (w_com @ pos).astype(np.float64)
        vc = (w_com @ vel).astype(np.float64)
        if self.has_fan:
            self._fan_lift(vel, pos, w_com, c, vc, dt, c[0] + to_d, c[1] + to_h)
            vc = (w_com @ vel).astype(np.float64)
        if self.carry:
            keep = []
            for a in self.carry:
                if self._carry_step(a, vel, pos, w_com, c, vc, g, dt):
                    keep.append(a)
            self.carry = keep
            vc = (w_com @ vel).astype(np.float64)
        a = self.act
        if a is None:
            return
        a.t += dt
        d, h = c[0] + to_d, c[1] + to_h
        done = getattr(self, "_act_" + a.piece.key)(a, vel, pos, w_com, c, vc, g, dt, d, h)
        if done:
            self.act = None
            if self.echo > 0:
                # Echo (server/track_picks.py): the throw of this piece comes again at his next landing
                v = (w_com @ vel).astype(np.float64)
                self.echo_q.extend([(float(v[0]), float(v[1]))] * self.echo)

    def _fan_lift(self, vel: np.ndarray, pos: np.ndarray, w_com: np.ndarray, c: np.ndarray, vc: np.ndarray,
                  dt: float, d: float, h: float) -> None:
        """A fan's column lifts him: up to its ``up`` speed, weaker near its top. The air is for the look."""
        mk = self.mk_now("fan")
        rad, hgt = float(mk["radius"]), float(mk["height"])
        for p in self.pieces:
            hl = h - p.h  # over the fan (a fan on a deck blows from the deck)
            if p.key != "fan" or abs(d - p.x) > rad or hl > hgt or hl < -0.5:
                continue
            prof = min(1.0, 2.0 * (1.0 - hl / hgt)) * min(1.0, 3.0 * (1.0 - abs(d - p.x) / rad))
            dvy = min(float(mk["lift"]) * prof * dt, max(0.0, float(mk["up"]) - vc[1]))
            if dvy <= 0.0:
                continue
            self.fan_t = self.time_s
            w = self._weights(pos, c, w_com, 0.0, 1.0, 0.25).astype(np.float32)
            vel[:, 1] += w * np.float32(dvy)
            vc[1] += dvy

    # The helpers: an even push, and a push that squeezes (more on the side that the piece touches)

    @staticmethod
    def _weights(pos: np.ndarray, c: np.ndarray, w_com: np.ndarray, nx: float, ny: float, squash: float) -> np.ndarray:
        """Per vertex: more push on the side of the body that the push meets first (behind its line)."""
        s = (pos[:, 0].astype(np.float64) - c[0]) * nx + (pos[:, 1].astype(np.float64) - c[1]) * ny
        rms = math.sqrt(max(1e-8, float(w_com @ (s * s))))
        w = 1.0 - squash * np.clip(s / rms, -1.6, 1.6)
        w /= float(w_com @ w)
        return w

    def _drive(self, vel: np.ndarray, pos: np.ndarray, w_com: np.ndarray, c: np.ndarray, vc: np.ndarray,
               tx: float, ty: float, k: float, squash: float) -> None:
        """Take his centre's velocity a share ``k`` of the way to (tx, ty)."""
        dvx = (tx - vc[0]) * k
        dvy = (ty - vc[1]) * k
        n = math.hypot(dvx, dvy)
        if n < 1e-9:
            return
        if squash <= 0.0:
            vel[:, 0] += np.float32(dvx)
            vel[:, 1] += np.float32(dvy)
            return
        w = self._weights(pos, c, w_com, dvx / n, dvy / n, squash).astype(np.float32)
        vel[:, 0] += w * np.float32(dvx)
        vel[:, 1] += w * np.float32(dvy)

    @staticmethod
    def _share(t: float, tau: float, dt: float) -> float:
        """The share of the way to go in this substep so that the act ends at ``tau``."""
        left = tau - (t - dt)
        return 1.0 if left <= dt else dt / left

    # The acts. Each returns True when it is over.

    def _act_kicker(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        if a.stage == 0:
            ux, uy = _unit(a.piece.a)
            sp = max(float(a.mk["kick"]), KICK_E * math.hypot(a.v_in[0], a.v_in[1]))
            a.data["tx"], a.data["ty"] = sp * ux, sp * uy
            a.stage = 1
        self._drive(vel, pos, w_com, c, vc, a.data["tx"], a.data["ty"], self._share(a.t, KICK_TAU_S, dt), KICK_SQUASH)
        return a.t >= KICK_TAU_S

    def _act_spring(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        if a.stage == 0:
            a.data["tx"] = 0.95 * a.v_in[0]
            a.data["ty"] = max(float(a.mk["kick"]), 0.8 * abs(a.v_in[1]))
            a.stage = 1
        self._drive(vel, pos, w_com, c, vc, a.data["tx"], a.data["ty"], self._share(a.t, SPRING_TAU_S, dt), SPRING_SQUASH)
        return a.t >= SPRING_TAU_S

    def _act_ramp(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        if a.stage == 0:
            ux, uy = _unit(a.piece.a)
            sp = float(a.mk["gain"]) * math.hypot(a.v_in[0], a.v_in[1])
            a.data["tx"], a.data["ty"] = sp * ux, sp * uy
            a.stage = 1
        self._drive(vel, pos, w_com, c, vc, a.data["tx"], a.data["ty"], self._share(a.t, RAMP_TAU_S, dt), RAMP_SQUASH)
        return a.t >= RAMP_TAU_S

    def _act_tramp(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        # Down: an even stop before the floor (a soft catch, no hurt). Up: the bounce.
        if a.stage == 0:
            v = abs(min(-0.5, a.v_in[1]))
            room = max(0.25, h - a.piece.h - 0.42)
            acc = max(12.0, v * v / (2.0 * room))
            a.data.update({"acc": acc, "out": float(a.mk["e"]) * max(v, 6.0), "vx": 0.97 * a.v_in[0]})
            a.stage = 1
        if a.stage == 1:
            vy = min(0.0, vc[1] + (a.data["acc"] + G_MPS2) * dt)
            self._drive(vel, pos, w_com, c, vc, a.data["vx"], vy, 1.0, 0.15)
            if vy >= 0.0:
                a.stage = 2
                a.data["t2"] = a.t
            return False
        tau = max(0.08, a.data["out"] / max(1.0, a.data["acc"]))
        k = self._share(a.t - a.data["t2"], tau, dt)
        self._drive(vel, pos, w_com, c, vc, a.data["vx"], a.data["out"], k, 0.15)
        return a.t - a.data["t2"] >= tau

    def _act_cannon(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        p = a.piece
        if a.stage == 0:
            # The catch: his centre goes to the mouth and stops there; the front of him stops first
            left = CANNON_CATCH_S - a.t
            if left <= dt:
                self._drive(vel, pos, w_com, c, vc, 0.0, 0.0, 1.0, CANNON_SQUASH)
                a.stage = 1
                a.data["t1"] = a.t
                return False
            tx = (p.x - d) / left
            ty = (p.h - h) / left
            k = self._share(a.t, CANNON_CATCH_S, dt)
            self._drive(vel, pos, w_com, c, vc, tx, ty, min(1.0, 2.0 * k), CANNON_SQUASH)
            return False
        if a.stage == 1:
            # The hold: he sits in the mouth (a spring to it)
            self._drive(vel, pos, w_com, c, vc, (p.x - d) * 12.0, (p.h - h) * 12.0, 0.5, 0.0)
            if a.t - a.data["t1"] >= CANNON_HOLD_S:
                a.stage = 2
                a.data["t2"] = a.t
            return False
        ux, uy = _unit(p.a)
        sp = float(a.mk["speed"])
        k = self._share(a.t - a.data["t2"], CANNON_FIRE_S, dt)
        self._drive(vel, pos, w_com, c, vc, sp * ux, sp * uy, k, CANNON_SQUASH)
        return a.t - a.data["t2"] >= CANNON_FIRE_S

    def _act_rollers(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        # The squeeze: the top of him goes down and the bottom up (flat), and the rims shoot him on.
        # The rims touch his top and his bottom: they push there more than in his middle.
        if a.stage == 0:
            ux, uy = _unit(ROLLER_ANGLE_DEG)
            sp = max(float(a.mk["rim"]), math.hypot(a.v_in[0], a.v_in[1]))
            a.data["tx"], a.data["ty"] = sp * ux, sp * uy
            a.stage = 1
        yy = pos[:, 1].astype(np.float64) - c[1]
        if a.t <= 0.6 * ROLLER_S:
            kap = ROLLER_FLAT / (0.6 * ROLLER_S)
            rel = vel[:, 1].astype(np.float64) - vc[1]
            vel[:, 1] += ((-kap * yy - rel) * 0.5).astype(np.float32)
            vel[:, 1] += np.float32(((a.piece.h + ROLLER_GAP_H - h) / (0.6 * ROLLER_S) - vc[1]) * 0.25)
        vc = (w_com @ vel).astype(np.float64)
        k = self._share(a.t, ROLLER_S, dt)
        rms = math.sqrt(max(1e-8, float(w_com @ (yy * yy))))
        wt = 1.0 + ROLLER_SQUASH * (np.minimum(2.0, np.abs(yy) / rms) - 1.0)
        wt /= float(w_com @ wt)
        vel[:, 0] += (wt * (a.data["tx"] - vc[0]) * k).astype(np.float32)
        vel[:, 1] += np.float32((a.data["ty"] - vc[1]) * k)
        return a.t >= ROLLER_S

    def _act_stretcher(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        p = a.piece
        ux, uy = _unit(p.a)
        if a.stage == 0:
            # The grab: his centre to the clamps' middle, softly
            left = STRETCH_GRAB_S - a.t
            if left <= dt:
                self._drive(vel, pos, w_com, c, vc, 0.0, 0.0, 1.0, 0.3)
                a.stage = 1
                a.data["t1"] = a.t
                return False
            self._drive(vel, pos, w_com, c, vc, (p.x - d) / left, (p.h - h) / left, self._share(a.t, STRETCH_GRAB_S, dt), 0.3)
            return False
        if a.stage == 1:
            # The pull: his head end along the arrow, his feet end the other way; his centre stays
            acc = float(a.mk["pull"]) * G_MPS2 * min(1.0, (a.t - a.data["t1"]) / (0.5 * STRETCH_PULL_S))
            f, b = g["front"], g["back"]
            vel[f, 0] += np.float32(acc * ux * dt)
            vel[f, 1] += np.float32(acc * uy * dt)
            vel[b, 0] -= np.float32(acc * ux * dt)
            vel[b, 1] -= np.float32(acc * uy * dt)
            vc2 = (w_com @ vel).astype(np.float64)
            vel[:, 0] -= np.float32(vc2[0] - (p.x - d) * 8.0)
            vel[:, 1] -= np.float32(vc2[1] - (p.h - h) * 8.0)
            if a.t - a.data["t1"] >= STRETCH_PULL_S:
                a.stage = 2
                a.data["t2"] = a.t
            return False
        # The snap: the clamps let go, and the band flings him along the arrow
        sp = float(a.mk["fling"])
        k = self._share(a.t - a.data["t2"], STRETCH_FLING_S, dt)
        self._drive(vel, pos, w_com, c, vc, sp * ux, sp * uy, k, 0.0)
        return a.t - a.data["t2"] >= STRETCH_FLING_S

    def _act_whirler(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        p = a.piece
        # The arm turns the clock's way (at the top it moves on, toward +x). Its speed grows to the
        # piece's, and it lets go when his path points along the arrow and he went round enough.
        w_top = float(a.mk["speed"]) / WHIRL_ARM_M
        w0 = a.data["w"]
        w = w0 + (w_top - w0) * min(1.0, a.t / WHIRL_SPINUP_S)
        rx, ry = d - p.x, h - p.h
        r = math.hypot(rx, ry)
        ang = math.atan2(ry, rx)
        dang = (a.data["ang"] - ang + math.pi) % (2.0 * math.pi) - math.pi
        a.data["turned"] += max(0.0, dang)
        a.data["ang"] = ang
        # Let go: his place on the circle is the one where the arm's motion points along the arrow
        # (the clock's way: at the angle of the arrow less 90 degrees). He crossed it in this substep.
        ux, uy = _unit(p.a)
        rel = (ang - math.radians(p.a - 90.0) + math.pi) % (2.0 * math.pi) - math.pi
        prev = a.data.get("rel", rel)
        a.data["rel"] = rel
        if a.data["turned"] >= math.radians(WHIRL_MIN_TURN_DEG) and a.t >= WHIRL_SPINUP_S and prev > 0.0 >= rel and prev - rel < 1.0:
            sp = w * WHIRL_ARM_M
            self._drive(vel, pos, w_com, c, vc, sp * ux, sp * uy, 1.0, 0.0)
            return True
        if a.t > 6.0:
            return True
        # The swing: each vertex takes the arm's turn about the hub; his hand all of it, the rest
        # WHIRL_GRIP of it (the rest of him trails out: his arm stretches)
        k_in = min(1.0, a.t / WHIRL_GRAB_S)
        hub_x = c[0] - rx
        hub_y = c[1] - ry
        corr = (WHIRL_ARM_M - r) * 10.0  # his centre stays on the arm's circle
        px = pos[:, 0].astype(np.float64) - hub_x
        py = pos[:, 1].astype(np.float64) - hub_y
        vtx = w * py + corr * (rx / max(1e-6, r))
        vty = -w * px + corr * (ry / max(1e-6, r))
        grip = np.full(len(vel), WHIRL_GRIP * k_in, dtype=np.float64)
        grip[g["hand"]] = k_in
        vel[:, 0] += (grip * (vtx - vel[:, 0])).astype(np.float32)
        vel[:, 1] += (grip * (vty - vel[:, 1])).astype(np.float32)
        vel[:, 2] *= np.float32(1.0 - 0.5 * k_in)
        return False

    def _carry_step(self, a: Act, vel, pos, w_com, c, vc, g, dt) -> bool:
        """The balloons, the rocket, the pump and the press go on with him. False: it is over."""
        a.t += dt
        if a.piece.key == "pump":
            return self._carry_pump(a, vel, pos, w_com, c, vc, g, dt)
        if a.piece.key == "press":
            return self._carry_press(a, vel, pos, w_com, c, vc, g, dt)
        if a.t >= float(a.mk["secs"]):
            return False
        if a.piece.key == "balloons":
            a_up = G_MPS2 + BALLOON_GRIP * (float(a.mk["rise"]) - float(vc[1]))
            cap = BALLOON_MAX_G * G_MPS2
            a_up = min(cap, max(-cap, a_up))
            hand = g["hand"]
            m_hand = max(1e-3, float(w_com[hand].sum()))
            vel[hand, 1] += np.float32(BALLOON_ARM_SHARE * a_up / m_hand * dt)
            vel[:, 1] += np.float32((1.0 - BALLOON_ARM_SHARE) * a_up * dt)
            vel[:, 0] -= np.float32(BALLOON_DRAG * dt * float(vc[0]))
            return True
        # The rocket: it pushes along the ring's arrow, mostly on his trunk
        ux, uy = _unit(a.piece.a)
        acc = float(a.mk["accel"])
        tr = g["trunk"]
        m_tr = max(1e-3, float(w_com[tr].sum()))
        a_t = ROCKET_TRUNK_SHARE * acc / m_tr * dt
        a_a = (1.0 - ROCKET_TRUNK_SHARE) * acc * dt
        vel[tr, 0] += np.float32(a_t * ux)
        vel[tr, 1] += np.float32(a_t * uy)
        vel[:, 0] += np.float32(a_a * ux)
        vel[:, 1] += np.float32(a_a * uy)
        return True

    def _carry_pump(self, a: Act, vel, pos, w_com, c, vc, g, dt) -> bool:
        fill_end = PUMP_FILL_S
        float_end = fill_end + float(a.mk["float_s"])
        leak_end = float_end + PUMP_LEAK_S
        if a.t >= leak_end:
            return False
        if a.t < 0.1 and vc[1] < PUMP_POP_MPS:
            self._drive(vel, pos, w_com, c, vc, vc[0], PUMP_POP_MPS, 0.5, 0.0)  # the hose's puff
        if a.t < float_end:
            self.air_override = (float(a.mk["air"]), PUMP_RATE)
            # The pump's gas is lighter than the room's air: a lift over the balloon's own
            k = min(1.0, a.t / fill_end)
            vel[:, 1] += np.float32(PUMP_LIFT_G * G_MPS2 * k * dt)
            a.stage = 0 if a.t < fill_end else 1
            return True
        # The leak: his air goes out, and the jet pushes him along his path, swinging side to side
        a.stage = 2
        self.air_override = (1.0, PUMP_LEAK_RATE)
        left = 1.0 - (a.t - float_end) / PUMP_LEAK_S
        sp = math.hypot(vc[0], vc[1])
        base = math.atan2(vc[1], vc[0]) if sp > 1.0 else math.radians(30.0)
        ang = base + PUMP_ZIG_RAD * math.sin(2.0 * math.pi * PUMP_ZIG_HZ * (a.t - float_end))
        acc = float(a.mk["zip"]) * left
        tr = g["trunk"]
        m_tr = max(1e-3, float(w_com[tr].sum()))
        vel[tr, 0] += np.float32(0.6 * acc / m_tr * dt * math.cos(ang))
        vel[tr, 1] += np.float32(0.6 * acc / m_tr * dt * math.sin(ang))
        vel[:, 0] += np.float32(0.4 * acc * dt * math.cos(ang))
        vel[:, 1] += np.float32(0.4 * acc * dt * math.sin(ang))
        return True

    def _carry_press(self, a: Act, vel, pos, w_com, c, vc, g, dt) -> bool:
        flat_end = float(a.mk["flat_s"])
        if a.t >= flat_end + 0.15:
            return False
        if a.t < PRESS_SLAM_S:
            # The slam: the plate comes down on his top (his top first), and shoots him on
            a.stage = 0
            k = self._share(a.t, PRESS_SLAM_S, dt)
            self._drive(vel, pos, w_com, c, vc, max(vc[0], float(a.mk["skid"])), min(0.0, vc[1]), k, 0.0)
            yy = pos[:, 1].astype(np.float64) - c[1]
            rms = math.sqrt(max(1e-8, float(w_com @ (yy * yy))))
            down = np.clip(yy / rms, 0.0, 1.6) * (PRESS_SQUEEZE_MPS * dt / PRESS_SLAM_S)
            vel[:, 1] -= down.astype(np.float32)
            vel[:, 1] += np.float32(float(w_com @ down))  # the squeeze moves no centre
            self.air_override = (PRESS_FLAT_AIR, PRESS_FLAT_RATE)
            return True
        if a.t < flat_end:
            a.stage = 1  # flat: he skids like a puck (on any floor: the pancake's own slide)
            self.air_override = (PRESS_FLAT_AIR, PRESS_FLAT_RATE)
            v_keep = a.data.get("vx", float(vc[0])) - PRESS_SLIDE_DECEL * dt
            if vc[0] < v_keep and abs(vc[1]) < 3.0:
                vel[:, 0] += np.float32(v_keep - vc[0])
            a.data["vx"] = max(float(vc[0]), v_keep)
            return True
        if a.stage != 2:
            a.stage = 2  # he pops back to his own size, with a hop
            self._drive(vel, pos, w_com, c, vc, vc[0], max(vc[1], PRESS_POP_MPS), 1.0, 0.0)
        return True

    def _act_wobbler(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        p = a.piece
        top = p.h + 0.95  # his centre over the plate
        if a.stage == 0:
            # The stop and the shake: the plate holds him over it and shakes his bottom up and down
            k_in = min(1.0, a.t / WOB_STOP_S)
            tx = (p.x - d) * 4.0 * k_in + a.v_in[0] * (1.0 - k_in)
            ty = (top - h) * 6.0
            self._drive(vel, pos, w_com, c, vc, tx, ty, 0.35, 0.0)
            ts = a.t
            amp = WOB_AMP_MPS * (0.2 + 0.8 * min(1.0, ts / WOB_SHAKE_S))
            w = 2.0 * math.pi * WOB_HZ
            yy = pos[:, 1].astype(np.float64) - c[1]
            low = np.clip(-yy, 0.0, None)
            low /= max(1e-6, float(low.max()))
            shake = amp * math.cos(w * ts) * w * dt * low
            vel[:, 1] += shake.astype(np.float32)
            vel[:, 1] -= np.float32(float(w_com @ shake))
            if a.t >= WOB_SHAKE_S:
                a.stage = 1
                a.data["t1"] = a.t
            return False
        # The throw: the plate kicks along its arrow, his bottom first (he stretches out of it)
        ux, uy = _unit(p.a)
        sp = float(a.mk["up"])
        k = self._share(a.t - a.data["t1"], WOB_THROW_S, dt)
        self._drive(vel, pos, w_com, c, vc, sp * ux, sp * uy, k, WOB_SQUASH)
        return a.t - a.data["t1"] >= WOB_THROW_S

    def _act_tube(self, a: Act, vel, pos, w_com, c, vc, g, dt, d, h) -> bool:
        p = a.piece
        ux, uy = _unit(p.a)
        nx, ny = -uy, ux
        back = (p.x - 0.5 * TUBE_LEN_M * ux, p.h - 0.5 * TUBE_LEN_M * uy)
        if a.stage == 0:
            # The suck: his centre to the tube's back end
            left = TUBE_CATCH_S - a.t
            if left <= dt:
                a.stage = 1
                a.data["t1"] = a.t
                return False
            tx = (back[0] - d) / left
            ty = (back[1] - h) / left
            self._drive(vel, pos, w_com, c, vc, tx, ty, self._share(a.t, TUBE_CATCH_S, dt), 0.2)
            return False
        if a.stage == 1:
            # Through the tube: his centre runs along its axis, and the tube squeezes him thin and long
            s = (a.t - a.data["t1"]) / TUBE_PASS_S
            run = TUBE_LEN_M / TUBE_PASS_S
            want = (back[0] + ux * TUBE_LEN_M * min(1.0, s), back[1] + uy * TUBE_LEN_M * min(1.0, s))
            self._drive(vel, pos, w_com, c, vc, run * ux + (want[0] - d) * 10.0, run * uy + (want[1] - h) * 10.0, 0.6, 0.0)
            vc2 = (w_com @ vel).astype(np.float64)
            rx = pos[:, 0].astype(np.float64) - c[0]
            ry = pos[:, 1].astype(np.float64) - c[1]
            rz = pos[:, 2].astype(np.float64)
            rz = rz - float(w_com @ rz)
            al = rx * ux + ry * uy
            pe = rx * nx + ry * ny
            tau = 0.5 * TUBE_PASS_S
            k = min(1.0, dt / tau) * 0.5
            v_al = (TUBE_LONG - 1.0) * al / tau
            v_pe = (TUBE_THIN - 1.0) * pe / tau
            v_z = (TUBE_THIN - 1.0) * rz / tau
            rv_x = vel[:, 0].astype(np.float64) - vc2[0]
            rv_y = vel[:, 1].astype(np.float64) - vc2[1]
            rv_al = rv_x * ux + rv_y * uy
            rv_pe = rv_x * nx + rv_y * ny
            d_al = (v_al - rv_al) * k * (s < 0.8)
            d_pe = (v_pe - rv_pe) * k
            vel[:, 0] += (d_al * ux + d_pe * nx).astype(np.float32)
            vel[:, 1] += (d_al * uy + d_pe * ny).astype(np.float32)
            vel[:, 2] += ((v_z - (vel[:, 2].astype(np.float64))) * k).astype(np.float32)
            if s >= 1.0:
                a.stage = 2
                a.data["t2"] = a.t
            return False
        # The shot: out along the arrow, faster than he came in; his shape springs back on its own
        sp = max(float(a.mk["speed"]), float(a.mk["gain"]) * math.hypot(a.v_in[0], a.v_in[1]))
        k = self._share(a.t - a.data["t2"], TUBE_SHOT_S, dt)
        self._drive(vel, pos, w_com, c, vc, sp * ux, sp * uy, k, 0.0)
        return a.t - a.data["t2"] >= TUBE_SHOT_S

    # -- the wire ------------------------------------------------------

    def pack(self) -> bytes:
        a = self.act
        if a is None and self.carry:
            a = self.carry[-1]
        if a is None:
            return struct.pack(_EXT_FMT, 0, 0, 0, 0.0, 0.0)
        kind = ACT_KINDS.index(a.piece.key) if a.piece.key in ACT_KINDS else 0
        val = float(a.data.get("ang", 0.0)) if a.piece.key == "whirler" else 0.0
        return struct.pack(_EXT_FMT, min(65535, a.piece.pid), kind, min(255, a.stage), val, float(a.t))


def unpack(payload: bytes) -> dict[str, Any]:
    pid, kind, stage, val, t = struct.unpack(_EXT_FMT, payload[: struct.calcsize(_EXT_FMT)])
    return {"id": pid, "kind": ACT_KINDS[kind] if kind < len(ACT_KINDS) else "", "stage": stage, "value": val, "t": t}


def pack_machine_ext(run: MachineRun) -> Any:
    from .protocol import ExtensionSection

    return ExtensionSection(ext_id=EXT_RANGE_MACHINE, payload=run.pack())
