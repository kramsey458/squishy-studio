"""The toy box: one inventory of toys for the play room and the Range (docs/worklog/toybox.md).

Pure data and pure rules. No I/O, no clock, no randomness. ``server/range_world.py`` builds the
placed toys into a stage, and the room builder (``server/room_build.py``) puts the same toys in the
room. The page reads the same data from HELLO.range.toybox.

A toy has:

- ``key`` and ``name`` (the tray's label);
- ``where``: ``"course"`` (the player puts it on the course or in the room) or ``"body"`` (it is
  strapped to Boop for the next run);
- ``count``: how many the player owns. The count is the limit in each place: a stage's build and
  the room each take up to that many. The progression (branch ``prog``) sets the counts and the
  prices later. ``price_cents`` is its place, None for now;
- ``half_x``: the half length (m) that the toy takes on the floor, for the placing rules;
- the numbers of its physics on the Range (``range``) and in the room (``room``).

The placing rules of a stage (``build_rules``): ``slots`` (how many toys the player may put on the
course; the stage's data in ``STAGE_BUILD``) and ``no_place`` (rig x spans where no toy may stand:
the launcher, each barrier, target or wall that stands on the floor, and the far end). A toy
stands on the floor (rig y = 0) at the rig x that the player picks, in the middle of the lane.

Units: metres, seconds, m/s. Rig coordinates: x from the launcher, y from the floor.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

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

TOYS: dict[str, dict[str, Any]] = {
    "fan": {
        "key": "fan",
        "name": "Fan",
        "does": "Lifts him",
        "where": "course",
        "count": 2,
        "price_cents": None,
        "half_x": FAN_RADIUS_M,
        "range": {"radius": FAN_RADIUS_M, "height": FAN_HEIGHT_M, "w0": FAN_W0_MPS, "flat": 1.0},
    },
    "pad": {
        "key": "pad",
        "name": "Bounce pad",
        "does": "Throws him up and on",
        "where": "course",
        "count": 2,
        "price_cents": None,
        "half_x": 0.5 * PAD_LENGTH_M * math.cos(PAD_ANGLE_RAD) + 0.05,
        "range": {"length": PAD_LENGTH_M, "angle": PAD_ANGLE_RAD, "low": PAD_LOW_M},
    },
    "mattress": {
        "key": "mattress",
        "name": "Mattress",
        "does": "Soft landing",
        "where": "course",
        "count": 2,
        "price_cents": None,
        "half_x": 0.5 * MATTRESS_LENGTH_M + 0.2,
        "range": {"length": MATTRESS_LENGTH_M, "core_y": MATTRESS_CORE_Y_M, "soft": MATTRESS_SOFT_M},
    },
}
TOY_ORDER: tuple[str, ...] = tuple(TOYS)
COURSE_TOYS = frozenset(k for k, t in TOYS.items() if t["where"] == "course")
BODY_TOYS = frozenset(k for k, t in TOYS.items() if t["where"] == "body")

# ---------------------------------------------------------------------------
# The placing rules of each stage
# ---------------------------------------------------------------------------

# How many toys the player may put on each stage's course. A stage that is not here takes
# DEFAULT_SLOTS; 0 turns the build off (the endless Field rebuilds its course as he flies).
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
    if toy == "mattress":
        L = float(spec["length"])
        y = float(spec["core_y"])
        return [seg("foam", (x - 0.5 * L, y), (x + 0.5 * L, y), key=key, soft=float(spec["soft"]), mat="foam", toy="mattress")], []
    return [], []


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

    owned: dict[str, int] = field(default_factory=lambda: {k: int(t["count"]) for k, t in TOYS.items()})
    builds: dict[str, list[Placed]] = field(default_factory=dict)
    packs: dict[str, list[str]] = field(default_factory=dict)
    next_id: int = 1

    def pieces(self, stage: str) -> list[Placed]:
        return self.builds.get(stage, [])

    def pack(self, stage: str) -> list[str]:
        return self.packs.get(stage, [])

    def left(self, stage: str, toy: str) -> int:
        """How many of the toy the player can still use on this stage."""
        used = sum(1 for p in self.pieces(stage) if p.toy == toy) + sum(1 for k in self.pack(stage) if k == toy)
        return max(0, int(self.owned.get(toy, 0)) - used)

    def signature(self, stage: str) -> tuple[Any, ...]:
        return tuple((p.toy, round(p.x, X_ROUND)) for p in sorted(self.pieces(stage), key=lambda p: p.tid))

    def place(self, stage: str, toy: str, x: float, rules: dict[str, Any]) -> Placed | None:
        if toy not in COURSE_TOYS or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            return None
        x = round(float(x), X_ROUND)
        build = self.builds.setdefault(stage, [])
        if len(build) >= int(rules["slots"]) or self.left(stage, toy) <= 0:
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

    def set_pack(self, stage: str, toy: str, on: bool) -> bool:
        if toy not in BODY_TOYS:
            return False
        pack = [k for k in self.pack(stage) if k != toy]
        if on:
            if int(self.owned.get(toy, 0)) <= 0:
                return False
            pack.append(toy)
        self.packs[stage] = pack
        return True

    def stage_json(self, stage: str, rules: dict[str, Any]) -> dict[str, Any]:
        return {
            "stage": stage,
            "slots": int(rules["slots"]),
            "no_place": [list(s) for s in rules["no_place"]],
            "x_min": rules["x_min"],
            "x_max": rules["x_max"],
            "pieces": [p.to_json() for p in self.pieces(stage)],
            "pack": list(self.pack(stage)),
            "owned": dict(self.owned),
        }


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
                "price_cents": t["price_cents"],
                "half_x": round(float(t["half_x"]), 4),
                "range": dict(t.get("range", {})),
            }
            for k, t in TOYS.items()
        },
        "gap_m": TOY_GAP_M,
    }


# The wire (docs/PROTOCOL.md section 10.8): place, move and take back a toy on the stage that shows,
# strap a body toy on or off, and fire the rocket in flight.
TOY_COMMANDS = frozenset({"toy_place", "toy_move", "toy_take", "toy_pack", "toy_fire"})
