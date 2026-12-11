"""The toy box: one inventory of toys for the play room and the Range (docs/worklog/toybox.md).

Pure data and pure rules. No I/O, no clock, no randomness. ``server/range_world.py`` builds the
placed toys into a stage, and the room builder (``server/room_build.py``) puts the same toys in the
room. The page reads the same data from HELLO.range.toybox.

A toy has:

- ``key`` and ``name`` (the tray's label);
- ``where``: ``"course"`` (the player puts it on the course or in the room) or ``"body"`` (it is
  strapped to Boop for the next run);
- ``tiers``: the toy's shelf in the Shop (``TOY_TIERS``): how many the player owns at each level.
  Level 0 is the free set. The count is the limit in each place: a stage's build and the room each
  take up to that many. ``count`` is the count of the free set;
- ``half_x``: the half length (m) that the toy takes on the floor, for the placing rules;
- the numbers of its physics on the Range (``range``) and in the room (``room``).

The placing rules of a stage (``build_rules``): ``slots`` (the spots of the stage's build; the
stage's data in ``STAGE_BUILD``) and ``no_place`` (rig x spans where no toy may stand: the
launcher, each barrier, target or wall that stands on the floor, and the far end). A toy stands on
the floor (rig y = 0) at the rig x that the player picks, in the middle of the lane.

The cost of a toy (the owner, 2026-12-09: "toys cost"): each toy takes spots of the stage's build
(``TOY_SPOTS``), a toy on the course and a toy on Boop. The spots are few, so a build is a choice.
A stage that teaches one pose has no spots (docs/worklog/boop-acts-3.md, part c).

Units: metres, seconds, m/s. Rig coordinates: x from the launcher, y from the floor.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .range_pieces import seg

# ---------------------------------------------------------------------------
# The toys (design values, measured in tests/server/test_toybox.py)
# ---------------------------------------------------------------------------

# A fan on the Range: a column of rising air (server/range_world.py wind_at), as the Viaduct's fan
# but small. Its reach is its radius along the course and its height. A tucked Boop that flies
# through it at 8 to 14 m/s rises by 1.5 to 3 m; a spread Boop rides it higher.
FAN_RADIUS_M = 1.4
FAN_HEIGHT_M = 7.0
FAN_W0_MPS = 75.0
# A bounce pad on the Range: a kicker. Its deck slopes down toward the goal, so its face looks up
# and forward: the shape shows where it throws. It throws Boop back up to the stage's pad speed.
PAD_LENGTH_M = 1.3
PAD_ANGLE_RAD = -0.5  # the deck's slope: its normal is (0.48, 0.88)
PAD_LOW_M = 0.04  # the deck's low end over the floor
# A mattress on the Range: a soft crash mat (the stage foam: a rigid core under a soft shell).
MATTRESS_LENGTH_M = 2.4
MATTRESS_CORE_Y_M = -0.1  # the core's centre: its top is 0.1 m over the floor
MATTRESS_SOFT_M = 0.38  # the soft shell over the core: the mat's top is 0.48 m over the floor

# The same toys in the play room (server/room_build.py): each is the Range toy at half its size, so
# that it fits the small room, with the same shape. A room toy is a room piece with params.toy: the
# room's fan (a jet), the room's pad and the stage foam. Boop is the same size in both places.
ROOM_SCALE = 0.5
ROOM_FAN_SIZE = 1.4  # the room fan's size: its jet is 0.22 m wide at the mouth, 3.6 m long
ROOM_FAN_POWER = 0.45  # Boop floats about 1 m over it (tests/server/test_toybox.py)
ROOM_PAD_POWER = 1.6  # the room pad's kick: 5.8 m/s at the least
ROOM_MATTRESS_SOFT_M = 0.26
# In the room, the player tunes a fan and a pad with the builder's handles (the owner, 2026-12-07:
# "some ability to scale/control the size and magnitude of forces"): the size square and the
# strength arrow, in the room's tune limits (server/room_build.py SIZE_MIN, SIZE_MAX,
# POWER_RANGE). A fan's arrow also aims its air, up to ROOM_FAN_TILT_RAD from straight up: it
# stands on the floor. The size of a pad scales the whole toy (its length and its thickness).
ROOM_TUNED = ("fan", "pad")
ROOM_BASE_SIZE = {"fan": ROOM_FAN_SIZE, "pad": 1.0}
ROOM_BASE_POWER = {"fan": ROOM_FAN_POWER, "pad": ROOM_PAD_POWER}
ROOM_FAN_TILT_RAD = math.radians(60.0)

# Part 3. A spring on the Range: a steel plate on a coil. It kicks Boop straight up at SPRING_KICK_MPS,
# over the stage's pad limit (a spring is stronger than a pad). Its failure: he goes up 8 m and comes
# down hard, or hits a ceiling. A mattress where he lands is the answer.
SPRING_LENGTH_M = 0.9
SPRING_HEIGHT_M = 0.32  # the plate's top over the floor
SPRING_KICK_MPS = 13.0
# A rubber ramp at each end, from the floor to the plate: a slide rides up onto the plate (and gets
# the kick). With no ramps, a fast slide went under the plate and the gap crushed his head.
SPRING_RAMP_M = 0.3
ROOM_SPRING_KICK_MPS = 8.0
# The balloon bundle: tied to his right hand for the next run (the room: at once). For BALLOON_SECS
# it carries his weight and pulls his climb speed to BALLOON_RISE_MPS: a fast throw goes flat and
# slow, up a little, far over a gap. Then it pops, and he falls from where he is. Its failure: a
# long float puts him high when it pops, or it pops over the wrong place. Part of its pull is on
# his arm: the arm stretches up and he hangs from it.
BALLOON_ARM_SHARE = 0.4  # this share of the pull is on the arm, the rest on the whole body
BALLOON_SECS = 3.0
BALLOON_RISE_MPS = 1.6  # the climb speed that the bundle pulls him to
BALLOON_GRIP = 2.5  # 1/s: how fast his climb speed goes to BALLOON_RISE_MPS
BALLOON_DRAG = 0.12  # 1/s on his speed along the ground
BALLOON_MAX_G = 2.2  # the largest pull, up or down, as a share of his weight
# The small rocket: strapped to his back. It burns while the player holds F (or the Right arrow) in
# flight, and it stops when the key comes up (2026-12-10, the flight you steer: server/range_pilot.py).
# Its fuel is ROCKET_SECS of burn. It pushes along his body, from the bottom to the head: fired
# head-down, it drives him into the floor. Most of the push is on his trunk: the arms and the legs
# trail. On the Far Field the booster of the kit is the rocket on his back, with its own fuel and push.
ROCKET_ACCEL = 32.0  # m/s^2 on Boop as a whole during the burn
ROCKET_TRUNK_SHARE = 0.7
ROCKET_SECS = 0.7
G_MPS2 = 9.81

# The Toys shelf of the Shop (the progression, 2026-12-08: docs/worklog/toybox.md, the merge). Each
# step is (the count owned, its price $, the stage where it helps first, 1-based). Level 0 is the
# free set: one of each course toy, so the first Build step needs no buy. A second copy helps from
# stage 1 (two toys on a course). A third helps from stage 6, the first stage with three spots.
# The balloons help from stage 2 and the rocket from stage 4 (its late push clears the bricks:
# tests/server/test_toybox.py). Each price is 1.7 to 2.9 runs of the simulated player's pay on that
# stage: an average run pays 35 % to 60 % of it (tests/server/test_toybox.py).
# (the third copy: $430 since the pose stages, 2026-12-09. The player comes to stage 6 with more
# money and a better kit, so a run there pays more: $204 to $247 in the model, before $160 to $228.)
_COURSE_STEPS: tuple[tuple[int, float, int], ...] = ((1, 0.0, 1), (2, 60.0, 1), (3, 430.0, 6))
TOY_TIERS: dict[str, tuple[tuple[int, float, int], ...]] = {
    "fan": _COURSE_STEPS,
    "pad": _COURSE_STEPS,
    "mattress": _COURSE_STEPS,
    "spring": _COURSE_STEPS,
    "balloons": ((0, 0.0, 1), (1, 90.0, 2)),
    "rocket": ((0, 0.0, 1), (1, 230.0, 4)),
}
# The names of the counts on the shelf (one, two, three of a toy)
TOY_COUNT_NAMES: dict[str, tuple[str, ...]] = {
    "fan": ("1 fan", "2 fans", "3 fans"),
    "pad": ("1 bounce pad", "2 bounce pads", "3 bounce pads"),
    "mattress": ("1 mattress", "2 mattresses", "3 mattresses"),
    "spring": ("1 spring", "2 springs", "3 springs"),
    "balloons": ("No balloons", "Balloons"),
    "rocket": ("No rocket", "Rocket"),
}


TOYS: dict[str, dict[str, Any]] = {
    "fan": {
        "key": "fan",
        "name": "Fan",
        "does": "Lifts him",
        "where": "course",
        "count": TOY_TIERS["fan"][0][0],
        "half_x": FAN_RADIUS_M,
        "range": {"radius": FAN_RADIUS_M, "height": FAN_HEIGHT_M, "w0": FAN_W0_MPS, "flat": 1.0},
        "room": {"kind": "fan", "size": ROOM_FAN_SIZE, "power": ROOM_FAN_POWER},
    },
    "pad": {
        "key": "pad",
        "name": "Bounce pad",
        "does": "Throws him up and on",
        "where": "course",
        "count": TOY_TIERS["pad"][0][0],
        "half_x": 0.5 * PAD_LENGTH_M * math.cos(PAD_ANGLE_RAD) + 0.05,
        "range": {"length": PAD_LENGTH_M, "angle": PAD_ANGLE_RAD, "low": PAD_LOW_M},
        "room": {"kind": "pad", "length": PAD_LENGTH_M * ROOM_SCALE, "power": ROOM_PAD_POWER},
    },
    "mattress": {
        "key": "mattress",
        "name": "Mattress",
        "does": "Soft landing",
        "where": "course",
        "count": TOY_TIERS["mattress"][0][0],
        "half_x": 0.5 * MATTRESS_LENGTH_M + 0.2,
        "range": {"length": MATTRESS_LENGTH_M, "core_y": MATTRESS_CORE_Y_M, "soft": MATTRESS_SOFT_M},
        "room": {"kind": "foam", "length": MATTRESS_LENGTH_M * ROOM_SCALE, "size": ROOM_SCALE, "soft": ROOM_MATTRESS_SOFT_M},
    },
    "spring": {
        "key": "spring",
        "name": "Spring",
        "does": "Kicks him straight up",
        "where": "course",
        "count": TOY_TIERS["spring"][0][0],
        "half_x": 0.5 * SPRING_LENGTH_M + SPRING_RAMP_M + 0.05,
        "range": {"length": SPRING_LENGTH_M, "height": SPRING_HEIGHT_M, "kick": SPRING_KICK_MPS, "ramp": SPRING_RAMP_M},
        "room": {"kind": "pad", "length": SPRING_LENGTH_M * ROOM_SCALE, "kick": ROOM_SPRING_KICK_MPS},
    },
    "balloons": {
        "key": "balloons",
        "name": "Balloons",
        "does": "Float him, then pop",
        "where": "body",
        "count": TOY_TIERS["balloons"][0][0],
        "half_x": 0.0,
        "body": {"rise": BALLOON_RISE_MPS, "secs": BALLOON_SECS},
    },
    "rocket": {
        "key": "rocket",
        "name": "Rocket",
        "does": "Hold F in the air: it burns",
        "where": "body",
        "count": TOY_TIERS["rocket"][0][0],
        "half_x": 0.0,
        "body": {"accel": ROCKET_ACCEL, "secs": ROCKET_SECS},
    },
}
TOY_ORDER: tuple[str, ...] = tuple(TOYS)
# The cost of each toy: the spots that it takes of a stage's build (2026-12-09: "toys cost"). A toy
# on Boop takes spots too. The rocket is the strongest toy alone, so it takes two
# (tests/server/range_open_search.json: each toy alone on each stage).
TOY_SPOTS: dict[str, int] = {"fan": 1, "pad": 1, "mattress": 1, "spring": 1, "balloons": 1, "rocket": 2}
COURSE_TOYS = frozenset(k for k, t in TOYS.items() if t["where"] == "course")


def toy_top(key: str) -> int:
    """The highest level of a toy's shelf."""
    return len(TOY_TIERS[key]) - 1


def toy_count(key: str, level: int) -> int:
    """How many of a toy the player owns at a level of its shelf."""
    lv = max(0, min(toy_top(key), int(level)))
    return int(TOY_TIERS[key][lv][0])


def toy_price(key: str, level: int) -> float | None:
    """The price of the next step from ``level``; None at the top."""
    if key not in TOY_TIERS or level >= toy_top(key):
        return None
    return float(TOY_TIERS[key][level + 1][1])


def owned_counts(levels: dict[str, int]) -> dict[str, int]:
    """The count of each toy for the levels of the player's shelves (a toy with no level: the free set)."""
    return {k: toy_count(k, int(levels.get(k, 0))) for k in TOYS}


def _toy_line(key: str, n: int) -> str:
    if TOYS[key]["where"] == "body":
        return "On Boop for each run that you strap it on." if n > 0 else ""
    return f"Up to {n} on a course. In the play room, as many as you like."


def shelf_rows(levels: dict[str, int]) -> list[dict[str, Any]]:
    """The Toys shelf of the Shop (SCENE.range.wallet.toys): one row of the kind "toy" for each toy,
    in the form of a kit row (client/src/range_shop.js shopModel reads both)."""
    out = []
    for key in TOY_ORDER:
        lv = max(0, min(toy_top(key), int(levels.get(key, 0))))
        out.append(
            {
                "key": key,
                "name": TOYS[key]["name"],
                "tier": TOY_COUNT_NAMES[key][lv],
                "kind": "toy",
                "level": lv,
                "worn": lv,
                "wear_min": 0,
                "top": toy_top(key),
                "value": float(toy_count(key, lv)),
                "price": toy_price(key, lv),
                "text": TOYS[key]["does"] + ".",
                "tiers": [
                    {
                        "level": i,
                        "name": TOY_COUNT_NAMES[key][i],
                        "value": float(n),
                        "price": None if i == 0 else float(price),
                        "line": _toy_line(key, n),
                        "helps_from": int(stage),
                        "dream": False,
                    }
                    for i, (n, price, stage) in enumerate(TOY_TIERS[key])
                ],
            }
        )
    return out
BODY_TOYS = frozenset(k for k, t in TOYS.items() if t["where"] == "body")

# ---------------------------------------------------------------------------
# The placing rules of each stage
# ---------------------------------------------------------------------------

# The spots of each stage's build: the toys on its course and on Boop take them (TOY_SPOTS). A
# stage that is not here takes DEFAULT_SLOTS; 0 turns the build off (the endless Field rebuilds its
# course as he flies; a stage that teaches one pose shows that pose and nothing else).
DEFAULT_SLOTS = 2
STAGE_BUILD: dict[str, dict[str, Any]] = {
    "s1": {"slots": 2},
    "s2": {"slots": 2},
    "s3": {"slots": 2},
    "s4": {"slots": 2},
    "s5": {"slots": 2},
    "s6": {"slots": 3},
    "viaduct": {"slots": 3},
    "field": {"slots": 0},
    "updraft": {"slots": 0},
    "wallkick": {"slots": 0},
    "gong": {"slots": 0},
    "float": {"slots": 0},
    "rampart": {"slots": 3},
    "longhall": {"slots": 3},
}
LAUNCH_ZONE_M = (-3.0, 1.6)  # rig x round the launcher's x = 0 where no toy may stand
FLOOR_REACH_M = 1.2  # a stage piece whose low end is under this height stands in a toy's way
PIECE_MARGIN_M = 0.35  # and keeps this much floor free on each side
END_MARGIN_M = 0.6  # no toy within this of the stage's far end
TOY_GAP_M = 0.1  # free floor between two toys
X_ROUND = 3  # a toy's x is kept to the millimetre: the same build gives the same run


def build_rules(stage_key: str, row: dict[str, Any]) -> dict[str, Any]:
    """The placing rules of a stage: {"slots": n, "no_place": [[x0, x1], ...], "x_min", "x_max"} (rig x).

    ``row`` is the stage's row (server/range_levels.py LEVELS or server/range_flight.py
    LONG_COURSES). The spans come from the stage's own pieces, so a new stage needs no new rule.
    """
    spec = STAGE_BUILD.get(stage_key, {})
    slots = int(spec.get("slots", DEFAULT_SLOTS))
    if row.get("endless"):
        slots = 0
    lx = float(row.get("launch", [0.0, 0.0])[0])
    spans: list[list[float]] = [[lx + LAUNCH_ZONE_M[0], lx + LAUNCH_ZONE_M[1]]]
    for pc in row.get("pieces", []):
        kind = pc.get("kind")
        if kind not in ("barrier", "target", "plank", "foam"):
            continue
        x, y = float(pc["pos"][0]), float(pc["pos"][1])
        hl = 0.5 * float(pc.get("length", 0.0))
        a = float(pc.get("angle", 0.0))
        ux, uy = math.cos(a) * hl, math.sin(a) * hl
        low = min(y - uy, y + uy)
        if low > FLOOR_REACH_M:
            continue  # a ceiling, a lintel, a high glass: a toy may stand under it
        if kind == "foam" and abs(uy) < 0.2:
            continue  # a mat on the floor: a toy may not stand in it, but it is the stage's own (below)
        x0, x1 = min(x - ux, x + ux), max(x - ux, x + ux)
        spans.append([round(x0 - PIECE_MARGIN_M, 3), round(x1 + PIECE_MARGIN_M, 3)])
    for pc in row.get("pieces", []):
        if pc.get("kind") in ("foam", "pad") and abs(float(pc.get("angle", 0.0))) < 0.2 and float(pc["pos"][1]) < 0.3:
            hl = 0.5 * float(pc.get("length", 0.0))
            x = float(pc["pos"][0])
            spans.append([round(x - hl - 0.1, 3), round(x + hl + 0.1, 3)])  # a stage's own pad or mat
    for extra in spec.get("no_place", []):
        spans.append([float(extra[0]), float(extra[1])])
    x_max = float(row.get("size", [20.0, 6.0])[0]) - END_MARGIN_M
    x_min = lx + LAUNCH_ZONE_M[1]
    return {"slots": max(0, slots), "no_place": _merge(spans), "x_min": round(x_min, 3), "x_max": round(x_max, 3)}


def _merge(spans: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for a, b in sorted((min(s), max(s)) for s in spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[round(a, 3), round(b, 3)] for a, b in out]


def fits(toy: str, x: float, rules: dict[str, Any], others: list[tuple[str, float]]) -> bool:
    """True when the toy can stand at rig x: on the course, out of each no-place span and of the others."""
    spec = TOYS.get(toy)
    if spec is None or spec["where"] != "course" or not math.isfinite(x):
        return False
    h = float(spec["half_x"])
    lo, hi = x - h, x + h
    if lo < float(rules["x_min"]) or hi > float(rules["x_max"]):
        return False
    for a, b in rules["no_place"]:
        if hi > a and lo < b:
            return False
    for k, ox in others:
        oh = float(TOYS[k]["half_x"])
        if hi + TOY_GAP_M > ox - oh and lo - TOY_GAP_M < ox + oh:
            return False
    return True


# ---------------------------------------------------------------------------
# The toys of a stage as rig rows (pieces of the stage's space) and objects (fans)
# ---------------------------------------------------------------------------


def range_rows(toy: str, x: float, tid: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The pieces (rig rows) and the objects (rig x) that make one placed toy on the Range."""
    spec = TOYS[toy]["range"]
    key = f"toy_{tid}"
    if toy == "fan":
        return [], [{"kind": "fan", "x": x, "z": 0.0, "radius": spec["radius"], "height": spec["height"], "w0": spec["w0"], "flat": 1.0}]
    if toy == "pad":
        L = float(spec["length"])
        a = float(spec["angle"])
        dx = 0.5 * L * math.cos(a)
        dy = 0.5 * L * math.sin(a)
        yc = float(spec["low"]) - dy  # the low end (toward the goal) stands at ``low``
        return [seg("pad", (x - dx, yc - dy), (x + dx, yc + dy), key=key, mat="rubber", toy="pad")], []
    if toy == "spring":
        L = float(spec["length"])
        y = float(spec["height"]) - 0.035  # the plate (a pad of r 0.035) has its top at ``height``
        R = float(spec["ramp"])
        x0, x1 = x - 0.5 * L, x + 0.5 * L
        return [
            seg("pad", (x0, y), (x1, y), key=key, mat="steel", toy="spring", kick=float(spec["kick"])),
            seg("plank", (x0 - R, 0.0), (x0, y - 0.03), key=key, mat="rubber", toy="spring"),
            seg("plank", (x1, y - 0.03), (x1 + R, 0.0), key=key, mat="rubber", toy="spring"),
        ], []
    if toy == "mattress":
        L = float(spec["length"])
        y = float(spec["core_y"])
        return [seg("foam", (x - 0.5 * L, y), (x + 0.5 * L, y), key=key, soft=float(spec["soft"]), mat="foam", toy="mattress")], []
    return [], []


def _good(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and float(v) > 0.0


def room_half_x(toy: str, size: float | None = None) -> float:
    """The half length (m) that a room toy takes on the floor (a tuned fan or pad: at its size)."""
    h = float(TOYS[toy]["half_x"]) * ROOM_SCALE
    if toy in ROOM_TUNED and _good(size):
        h *= float(size) / ROOM_BASE_SIZE[toy]
    return h


def room_piece(
    toy: str,
    x: float,
    floor_y: float,
    room_x: tuple[float, float],
    *,
    size: float | None = None,
    power: float | None = None,
    angle: float | None = None,
) -> dict[str, Any] | None:
    """The room piece (server/room_build.py schema) of one toy that stands on the floor at x.

    The toy keeps inside the room. A pad throws toward the middle of the room: its low end looks to
    the far wall, so it never throws Boop into the near wall. Its shape shows the side. ``size``,
    ``power`` and (a fan) ``angle`` are the player's tune of a fan or a pad (ROOM_TUNED); the
    caller keeps them in the room's limits. None: the toy's own.
    """
    spec = TOYS.get(toy)
    if spec is None or spec["where"] != "course" or "room" not in spec or not math.isfinite(x):
        return None
    room = spec["room"]
    tuned = toy in ROOM_TUNED
    s = float(size) if tuned and _good(size) else (ROOM_BASE_SIZE[toy] if tuned else 1.0)
    pw = float(power) if tuned and _good(power) else (ROOM_BASE_POWER[toy] if tuned else 1.0)
    lo, hi = float(room_x[0]), float(room_x[1])
    if tuned:
        # A tuned toy grows no wider than the room: the size square stops at the walls
        fit = ROOM_BASE_SIZE[toy] * (0.5 * (hi - lo) - 0.02) / room_half_x(toy)
        s = min(s, math.floor(fit * 1e4) / 1e4)
    h = room_half_x(toy, s if tuned else None)
    if hi - lo < 2.0 * h + 0.04:
        return None
    x = round(min(hi - h - 0.02, max(lo + h + 0.02, float(x))), X_ROUND)
    fy = float(floor_y)
    params: dict[str, Any] = {"toy": toy}
    if toy == "fan":
        # Its centre on the floor: the housing stands 0.1 m high, the air goes up from its top
        a = 0.0
        if isinstance(angle, (int, float)) and not isinstance(angle, bool) and math.isfinite(float(angle)):
            a = round(max(-ROOM_FAN_TILT_RAD, min(ROOM_FAN_TILT_RAD, float(angle))), 4)
        return {"kind": "fan", "pos": [x, fy], "angle": a, "length": 0.24, "size": s, "power": pw, "params": params}
    if toy == "pad":
        k = s / ROOM_BASE_SIZE["pad"]
        L = float(room["length"]) * k
        side = 1.0 if x <= 0.5 * (lo + hi) else -1.0  # +1: it throws to +x
        a = PAD_ANGLE_RAD * side
        dy = 0.5 * L * math.sin(abs(a))
        yc = fy + PAD_LOW_M * k + dy  # the low end stands at ``low``, as on the Range
        params["side"] = side
        return {"kind": "pad", "pos": [x, round(yc, 4)], "angle": a, "length": round(L, 4), "size": s, "power": pw, "params": params}
    if toy == "spring":
        L = float(room["length"])
        params["kick"] = float(room["kick"])
        y = fy + SPRING_HEIGHT_M * ROOM_SCALE - 0.035
        return {"kind": "pad", "pos": [x, round(max(fy + 0.02, y), 4)], "angle": 0.0, "length": L, "size": 1.0, "power": 1.0, "params": params}
    if toy == "mattress":
        params["soft"] = float(room["soft"])
        return {"kind": "foam", "pos": [x, fy], "angle": 0.0, "length": float(room["length"]), "size": room["size"], "power": 1.0, "params": params}
    return None


# ---------------------------------------------------------------------------
# The state: the build of each stage and the toys strapped to Boop
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Placed:
    tid: int
    toy: str
    x: float

    def to_json(self) -> dict[str, Any]:
        return {"id": self.tid, "toy": self.toy, "x": round(self.x, X_ROUND)}


@dataclass
class ToyBox:
    """The player's toys: the count of each, the build of each stage, the toys strapped to Boop."""

    owned: dict[str, int] = field(default_factory=lambda: owned_counts({}))
    builds: dict[str, list[Placed]] = field(default_factory=dict)
    packs: dict[str, list[str]] = field(default_factory=dict)
    next_id: int = 1

    def pieces(self, stage: str) -> list[Placed]:
        return self.builds.get(stage, [])

    def set_owned(self, counts: dict[str, int]) -> bool:
        """The player's counts (his Toys shelves). A build or a pack with more of a toy than he owns
        now (a new save) gives back its newest toys. True when a build changed."""
        self.owned = {k: int(counts.get(k, 0)) for k in TOYS}
        changed = False
        for stage, build in self.builds.items():
            keep: list[Placed] = []
            for p in sorted(build, key=lambda q: q.tid):
                if sum(1 for q in keep if q.toy == p.toy) < self.owned.get(p.toy, 0):
                    keep.append(p)
            if len(keep) != len(build):
                self.builds[stage] = keep
                changed = True
        for stage, pack in self.packs.items():
            self.packs[stage] = [k for k in pack if self.owned.get(k, 0) > 0]
        return changed

    def pack(self, stage: str) -> list[str]:
        return self.packs.get(stage, [])

    def left(self, stage: str, toy: str) -> int:
        """How many of the toy the player can still use on this stage."""
        used = sum(1 for p in self.pieces(stage) if p.toy == toy) + sum(1 for k in self.pack(stage) if k == toy)
        return max(0, int(self.owned.get(toy, 0)) - used)

    def used(self, stage: str) -> int:
        """The spots that this stage's build takes now: its toys on the course and on Boop."""
        return sum(TOY_SPOTS[p.toy] for p in self.pieces(stage)) + sum(TOY_SPOTS[k] for k in self.pack(stage))

    def signature(self, stage: str) -> tuple[Any, ...]:
        return tuple((p.toy, round(p.x, X_ROUND)) for p in sorted(self.pieces(stage), key=lambda p: p.tid))

    def place(self, stage: str, toy: str, x: float, rules: dict[str, Any]) -> Placed | None:
        if toy not in COURSE_TOYS or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            return None
        x = round(float(x), X_ROUND)
        build = self.builds.setdefault(stage, [])
        if self.used(stage) + TOY_SPOTS[toy] > int(rules["slots"]) or self.left(stage, toy) <= 0:
            return None
        if not fits(toy, x, rules, [(p.toy, p.x) for p in build]):
            return None
        p = Placed(self.next_id, toy, x)
        self.next_id += 1
        build.append(p)
        return p

    def move(self, stage: str, tid: int, x: float, rules: dict[str, Any]) -> Placed | None:
        if not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            return None
        x = round(float(x), X_ROUND)
        build = self.builds.get(stage, [])
        me = next((p for p in build if p.tid == tid), None)
        if me is None or not fits(me.toy, x, rules, [(p.toy, p.x) for p in build if p.tid != tid]):
            return None
        me.x = x
        return me

    def take(self, stage: str, tid: int) -> bool:
        build = self.builds.get(stage, [])
        n = len(build)
        self.builds[stage] = [p for p in build if p.tid != tid]
        return len(self.builds[stage]) != n

    def set_pack(self, stage: str, toy: str, on: bool, rules: dict[str, Any]) -> bool:
        """Strap a body toy on or off for this stage. It takes its spots of the stage's build."""
        if toy not in BODY_TOYS:
            return False
        pack = [k for k in self.pack(stage) if k != toy]
        if on:
            if int(self.owned.get(toy, 0)) <= 0:
                return False
            if toy not in self.pack(stage) and self.used(stage) + TOY_SPOTS[toy] > int(rules["slots"]):
                return False
            pack.append(toy)
        self.packs[stage] = pack
        return True

    def stage_json(self, stage: str, rules: dict[str, Any]) -> dict[str, Any]:
        return {
            "stage": stage,
            "slots": int(rules["slots"]),
            "used": self.used(stage),
            "no_place": [list(s) for s in rules["no_place"]],
            "x_min": rules["x_min"],
            "x_max": rules["x_max"],
            "pieces": [p.to_json() for p in self.pieces(stage)],
            "pack": list(self.pack(stage)),
            "owned": dict(self.owned),
        }


# ---------------------------------------------------------------------------
# The body toys on Boop: the balloons and the rocket (part 3)
# ---------------------------------------------------------------------------

# The anatomical part clusters of the stand-in (server/toy_backend.py, W_part): 0 head, 1 upper torso,
# 2 belly, 3 pelvis, 4 upper arm l, 5 hand l, 6 upper arm r, 7 hand r, 8 leg l, 9 leg r.
_ARM_R = (6, 7)
_TRUNK = (1, 2)
_HEAD = (0,)
_PELVIS = (3,)


def _groups(asset: Any) -> dict[str, np.ndarray]:
    """The vertex indices of the parts that the body toys push (each vertex in its main cluster)."""
    main = np.asarray(asset.W_part).argmax(axis=1)
    out = {}
    for name, ids in (("arm", _ARM_R), ("trunk", _TRUNK), ("head", _HEAD), ("pelvis", _PELVIS)):
        idx = np.nonzero(np.isin(main, ids))[0].astype(np.int64)
        out[name] = idx if len(idx) else np.arange(len(main), dtype=np.int64)
    return out


@dataclass
class BodyToys:
    """The body toys that Boop wears now: in one run of the Range, or in the room.

    ``start`` straps the toys of a pack at a launch, ``strap`` one toy at once (the room). The
    balloons lift from the strap. The rocket burns while ``hold`` is on and its fuel lasts (``fire``
    burns it to the end, the old one-press blast). ``step`` pushes the body in one substep and
    returns True when a toy changed its state (a pop, a burn's start or end, an empty tank): the
    scene shows it. Deterministic: only the sim's dt counts.
    """

    balloons: float = 0.0  # seconds of lift left; 0: none
    rocket: str = ""  # "" | "ready" | "burn" | "empty"
    burn: float = 0.0  # seconds of fuel left
    fuel: float = 0.0  # seconds of fuel of a full tank
    accel: float = ROCKET_ACCEL  # the push of the burn (m/s^2 on his whole body)
    keep: bool = False  # the empty tank stays on his back (the booster of the kit)
    held: bool = False  # the burn key is down
    auto: bool = False  # a one-press blast: it burns to the end
    popped: int = 0  # balloon bundles that popped (the page plays the pop)
    burns: int = 0  # burns started (the page plays the blast)
    _cache: tuple[int, dict[str, np.ndarray]] | None = None

    @property
    def active(self) -> bool:
        return self.balloons > 0.0 or self.rocket in ("ready", "burn")

    @property
    def fuel_share(self) -> float:
        return self.burn / self.fuel if self.fuel > 0.0 else 0.0

    def start(self, pack: list[str]) -> None:
        self.clear()
        for toy in pack:
            self.strap(toy)

    def strap(self, toy: str) -> bool:
        if toy == "balloons":
            self.balloons = BALLOON_SECS
            return True
        if toy == "rocket":
            self.strap_booster(ROCKET_SECS, ROCKET_ACCEL, keep=False)
            return True
        return False

    def strap_booster(self, fuel_s: float, accel: float, keep: bool = True) -> None:
        """A rocket with ``fuel_s`` of burn and a push of ``accel``. ``keep``: the empty tank stays."""
        self.rocket = "ready" if fuel_s > 0.0 else ""
        self.burn = float(fuel_s)
        self.fuel = float(fuel_s)
        self.accel = float(accel)
        self.keep = bool(keep)
        self.auto = False

    def hold(self, on: bool) -> bool:
        """The burn key: the rocket burns while it is down and its fuel lasts. True when it burns now."""
        self.held = bool(on)
        if self.held and self.rocket == "ready" and self.burn > 0.0:
            self.rocket = "burn"
            self.burns += 1
            return True
        if not self.held and self.rocket == "burn" and not self.auto:
            self.rocket = "ready"
        return self.rocket == "burn"

    def fire(self) -> bool:
        """One press, one blast: the rocket burns to the end of its fuel."""
        if self.rocket != "ready":
            return False
        self.rocket = "burn"
        self.auto = True
        self.burns += 1
        return True

    def clear(self) -> None:
        self.balloons = 0.0
        self.rocket = ""
        self.burn = 0.0
        self.fuel = 0.0
        self.keep = False
        self.auto = False

    def state_json(self) -> dict[str, Any]:
        return {
            "balloons": "lift" if self.balloons > 0.0 else "",
            "rocket": self.rocket,
            "popped": self.popped,
            "burns": self.burns,
        }

    def _groups(self, asset: Any) -> dict[str, np.ndarray]:
        if self._cache is None or self._cache[0] != id(asset):
            self._cache = (id(asset), _groups(asset))
        return self._cache[1]

    def step(self, body: Any, asset: Any, dt: float) -> bool:
        """Push Boop for one substep. True when a toy changed its state."""
        if not self.active or dt <= 0.0:
            return False
        g = self._groups(asset)
        vel = body.vel
        mass = asset.vert_mass
        m_all = float(asset.total_mass)
        changed = False
        if self.balloons > 0.0:
            # The pull: his weight, and his climb speed to BALLOON_RISE_MPS (it also holds a fast
            # climb back). A share is on the arm (it stretches up: he hangs from it).
            v_com = asset.Wm_norm_T[-1] @ vel
            a_up = G_MPS2 + BALLOON_GRIP * (BALLOON_RISE_MPS - float(v_com[1]))
            cap = BALLOON_MAX_G * G_MPS2
            a_up = min(cap, max(-cap, a_up))
            arm = g["arm"]
            m_arm = float(mass[arm].sum())
            vel[arm, 1] += np.float32(BALLOON_ARM_SHARE * a_up * m_all / max(1e-6, m_arm) * dt)
            vel[:, 1] += np.float32((1.0 - BALLOON_ARM_SHARE) * a_up * dt)
            vel[:, 0] -= np.float32(BALLOON_DRAG * dt * float(v_com[0]))
            self.balloons -= dt
            if self.balloons <= 1e-9:
                self.balloons = 0.0
                self.popped += 1
                changed = True
        if self.rocket == "burn":
            pos = body.pos
            head = pos[g["head"]].mean(axis=0)
            pelvis = pos[g["pelvis"]].mean(axis=0)
            ax = float(head[0] - pelvis[0])
            ay = float(head[1] - pelvis[1])
            n = math.hypot(ax, ay)
            ax, ay = (ax / n, ay / n) if n > 1e-6 else (0.0, 1.0)
            push = self.accel * m_all
            trunk = g["trunk"]
            m_trunk = float(mass[trunk].sum())
            a_t = ROCKET_TRUNK_SHARE * push / max(1e-6, m_trunk) * dt
            a_a = (1.0 - ROCKET_TRUNK_SHARE) * push / m_all * dt
            vel[trunk, 0] += np.float32(a_t * ax)
            vel[trunk, 1] += np.float32(a_t * ay)
            vel[:, 0] += np.float32(a_a * ax)
            vel[:, 1] += np.float32(a_a * ay)
            self.burn -= dt
            if self.burn <= 1e-9:
                self.burn = 0.0
                self.rocket = "empty" if self.keep else ""
                self.auto = False
                changed = True
        return changed


def hello_json() -> dict[str, Any]:
    """The toys for HELLO.range.toybox: the page's tray and its pictures read these numbers."""
    return {
        "order": list(TOY_ORDER),
        "toys": {
            k: {
                "name": t["name"],
                "does": t["does"],
                "where": t["where"],
                "count": int(t["count"]),
                "spots": int(TOY_SPOTS[k]),
                "half_x": round(float(t["half_x"]), 4),
                "range": dict(t.get("range", {})),
                "room": dict(t.get("room", {})),
                "body": dict(t.get("body", {})),
            }
            for k, t in TOYS.items()
        },
        "gap_m": TOY_GAP_M,
        "room_scale": ROOM_SCALE,
    }


# The wire (docs/PROTOCOL.md section 10.8): place, move and take back a toy on the stage that shows,
# strap a body toy on or off, and fire the rocket in flight.
TOY_COMMANDS = frozenset({"toy_place", "toy_move", "toy_take", "toy_pack", "toy_fire"})
