"""The progress ramp (docs/GAME.md, version 1): the core loop around the force economy.

Pure module. No I/O, no clock, no randomness: the same rewards give the same
ramp, so a command-log replay gives the same ranks, goals and stars.

The ramp gives the player something near, something in the middle and
something far at all times, on three time scales:

- seconds: the hit itself (its pop grows with its size), combos;
- minutes: the next thing to buy (a tool or a level of an upgrade), three goals;
- sessions: the rank (from the lifetime push), the record book and its stars.

Parts, in the order the data flows:

1. ``UPGRADES``: levels with a rising price and effect. "Bigger pay" has no
   top level. A physical upgrade (heavier toys, faster throws, a stronger arm)
   scales a quantity of the physics, and the backend clamps it to its own
   limits (``HELLO.limits``): an upgrade never passes them. An upgrade is on
   sale only when the backend can apply it.
2. Ranks: rank r needs ``rank_base * r ** rank_power`` push points. A push
   point is ``impulse_ref_ns`` of impulse put into Boop while the player plays.
3. The record book (``BOOK``): the best of each measure, with stars at tiers.
   A star pays once and adds to the pay factor for good.
4. Goals (``GOALS``): three at a time, one per slot. The "try" slot picks the
   thing that the player has used least, so it pulls the player to parts of
   the physics that they have not tried.
5. The play log: one line per minute of active play (pay, hits, purchases,
   rank). It stays in the save and leaves the device only when the player
   copies the save text.
6. The pay factor: what all pay is multiplied by. It only goes up.
7. Measures (``MEASURES``): a mode that ends in a run (the Range) reports one
   record of named values with units (``distance_m``, ``air_time_s``...). Any
   name works with no code for it: it gets a book entry with stars on a
   1-2.5-5 scale with no end, goals ("reach the next star") and pay. The rows
   of ``MEASURES`` only give a better label, a first star or a pay weight.

Prices and pay are in dollars here. ``Economy`` (server/economy.py) owns the
money and calls this module.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

RAMP_FORMAT = 1

# ---------------------------------------------------------------------------
# Data. Change these, not the code.
# ---------------------------------------------------------------------------

# The pace of the ramp (whole-game numbers, not tied to the scale of force).
RAMP: dict[str, float] = {
    # Ranks: rank r needs rank_base * r ** rank_power push points in total.
    "rank_base": 60.0,
    "rank_power": 1.75,
    "rank_bonus": 0.25,  # each rank: +25 % on all pay, for good
    "star_bonus": 0.003,  # each star of the record book: +0.3 % on all pay, for good
    "star_dollars": 0.15,  # a new star pays this * the pay factor
    "rank_dollars": 0.5,  # a new rank pays this * the rank * the pay factor
    # Goals
    "goal_dollars": 1.0,  # a goal pays this * (1 + goal_growth * goals done) * the pay factor
    "goal_growth": 0.15,
    # The need of a counting goal: times (1 + goal_need_growth * goals done), at most goal_need_cap times
    "goal_need_growth": 0.08,
    "goal_need_cap": 3.0,
    "goal_slots": 3,
    # Play log: lines kept in the save (one line is one minute of active play).
    "log_max_lines": 720,
    # Runs (a mode that reports measures, MEASURES): a run pays run_dollars *
    # the sum of weight * (value / first star) ** run_power over its measures,
    # each term at most run_term_cap, times the pay factor. Push points of a
    # run: run_push times the same sum.
    "run_dollars": 2.0,
    "run_power": 0.75,
    "run_term_cap": 1000.0,
    "run_push": 1.0,
}

# key: name, icon, first price ($), price growth per level, top level (None = no end),
# effect step per level, the backend boost it drives ("" = a rule of the economy), hint.
# A boost is 1 + step * level ("dir": -1 makes it 1 - step * level, for less
# gravity or less drag). "limit" names a key of HELLO.limits and the words that
# tell it. A limit key that ends in "_scale_max" or "_scale_min" also clamps
# the boost here. The backend clamps every boost to its own limits too.
# An upgrade with a boost is on sale only when the backend lists that boost.
UPGRADES: dict[str, dict[str, Any]] = {
    "pay": {
        "name": "Bigger pay",
        "icon": "coin",
        "price": 50.0,
        "growth": 1.45,
        "top": None,
        "step": 0.35,
        "boost": "",
        "hint": "All pay is 35 % more for each level.",
    },
    "charge": {
        "name": "Quick charge",
        "icon": "charge",
        "price": 55.0,
        "growth": 1.9,
        "top": 6,
        "step": 0.1,
        "boost": "charge_ramp_s",
        # The slingshot (client/src/controls_logic.js) reads it as a shorter pull:
        # full power at charge_ramp_s / 0.9 of the whole pull.
        "hint": "A throw needs 11 % less pull for full power.",
    },
    "mass": {
        "name": "Heavier toys",
        "icon": "weight",
        "price": 80.0,
        "growth": 1.75,
        "top": 8,
        "step": 0.2,
        "boost": "prop_mass_scale",
        "hint": "Ball, crate and bowling ball are 20 % heavier.",
        "limit": ("prop_mass_max_kg", "Never more than {v:g} kg."),
    },
    "speed": {
        "name": "Faster throws",
        "icon": "speed",
        "price": 120.0,
        "growth": 1.75,
        "top": 8,
        "step": 0.12,
        "boost": "prop_speed_scale",
        "hint": "Thrown toys fly 12 % faster.",
        "limit": ("prop_speed_max_mps", "Never faster than {v:g} m/s."),
    },
    "arm": {
        "name": "Strong arm",
        "icon": "arm",
        "price": 160.0,
        "growth": 1.8,
        "top": 5,
        "step": 0.1,
        "boost": "fling_scale",
        "hint": "When you throw Boop, Boop flies 10 % faster.",
        "limit": ("body_speed_max_mps", "Never faster than {v:g} m/s."),
    },
    "combo": {
        "name": "Longer combos",
        "icon": "combo",
        "price": 200.0,
        "growth": 1.85,
        "top": 6,
        "step": 0.1,
        "boost": "",
        "hint": "Hits chain 0.1 s longer, and a combo pays more.",
    },
    # Places for the physics upgrades of the Range (its list is in docs/GAME.md).
    # Each is off sale until a backend lists its boost; the names of the boosts
    # follow that list. The prices are first guesses for the calibration tool.
    "spring": {
        "name": "Springier Boop",
        "icon": "spring",
        "price": 150.0,
        "growth": 1.8,
        "top": 6,
        "step": 0.1,
        "boost": "spring_scale",
        "hint": "Boop bounces back 10 % harder.",
        "limit": ("spring_scale_max", "Never more than {v:g} times."),
    },
    "pull": {
        "name": "Longer pull",
        "icon": "pull",
        "price": 180.0,
        "growth": 1.8,
        "top": 6,
        "step": 0.1,
        "boost": "pull_scale",
        "hint": "The slingshot pulls 10 % farther.",
        "limit": ("pull_scale_max", "Never more than {v:g} times."),
    },
    "gravity": {
        "name": "Lower gravity",
        "icon": "feather",
        "price": 250.0,
        "growth": 1.9,
        "top": 6,
        "step": 0.05,
        "dir": -1,
        "boost": "gravity_scale",
        "hint": "Gravity on the Range is 5 % less.",
        "limit": ("gravity_scale_min", "Never less than {v:g} times."),
    },
    "air": {
        "name": "Thinner air",
        "icon": "wind",
        "price": 220.0,
        "growth": 1.85,
        "top": 6,
        "step": 0.1,
        "dir": -1,
        "boost": "drag_scale",
        "hint": "Air slows Boop 10 % less.",
        "limit": ("drag_scale_min", "Never less than {v:g} times."),
    },
    "ice": {
        "name": "Ice floor",
        "icon": "ice",
        "price": 300.0,
        "growth": 1.9,
        "top": 5,
        "step": 0.15,
        "dir": -1,
        "boost": "floor_friction_scale",
        "hint": "The floor of the Range is 15 % more slippery.",
        "limit": ("floor_friction_scale_min", "Never less than {v:g} times."),
    },
}

# The record book. key: label, how the client shows the value, tiers.
# A tier list is ("ref", name of the calibration value, multiples) or ("abs", values)
# or ("geo", first, factor): a geometric list with no end.
# "needs" names what the backend must offer for the entry to show (see places()).
# The first star of an entry needs more than the first few hits, so the first
# minute gives a few stars and not the whole book (measured: 37 of 40 stars in
# the first minute with lower tiers). Bests stop growing after the first
# minutes; the lifetime totals ("s125": the 1-2.5-5 scale from a first value,
# with no end) give stars at the scale of minutes and sessions.
BOOK: dict[str, dict[str, Any]] = {
    "force_n": {"label": "Hardest hit", "unit": "N", "tiers": ("ref", "force_ref_n", (2, 5, 10, 15, 20, 30, 45))},
    "speed_ms": {"label": "Fastest hit", "unit": "m/s", "tiers": ("ref", "speed_cap_ms", (1.25, 1.65, 2.1, 2.5, 2.9, 3.3))},
    "impulse_ns": {"label": "Biggest single push", "unit": "N·s", "tiers": ("ref", "impulse_ref_ns", (8, 15, 20, 30, 40, 60))},
    "impulse_3s": {"label": "Most push in 3 s", "unit": "N·s", "tiers": ("ref", "impulse_ref_ns", (15, 25, 35, 50, 70, 100))},
    "impulse_10s": {"label": "Most push in 10 s", "unit": "N·s", "tiers": ("ref", "impulse_ref_ns", (40, 60, 80, 100, 130, 160))},
    "combo": {"label": "Longest combo", "unit": "hits", "tiers": ("abs", (4, 6, 8, 12, 16, 20))},
    "juggle": {"label": "Hits before Boop lands", "unit": "hits", "tiers": ("abs", (2, 3, 5, 8, 12))},
    "air_s": {"label": "Time in the air before a hit", "unit": "s", "tiers": ("abs", (1.0, 1.5, 2.0, 3.0))},
    "flight_s": {"label": "Longest time off the ground", "unit": "s", "tiers": ("abs", (1.5, 2.0, 3.0, 5.0, 8.0, 12.0))},
    "stretch": {"label": "Biggest stretch", "unit": "%", "tiers": ("abs", (0.9, 1.0))},
    "hits_60s": {"label": "Most hits in one minute", "unit": "hits", "tiers": ("abs", (40, 70, 100, 130, 160))},
    "ways_60s": {"label": "Most different hits in one minute", "unit": "ways", "tiers": ("abs", (20, 30, 40, 50, 60))},
    "pay_60s": {"label": "Best minute of pay", "unit": "$", "tiers": ("geo", 50.0, 2.5)},
    "total_hits": {"label": "Paid hits in all", "unit": "hits", "tiers": ("s125", 100.0)},
    "total_ways": {"label": "Ways found in all", "unit": "ways", "tiers": ("s125", 10.0)},
    "total_goals": {"label": "Goals done in all", "unit": "goals", "tiers": ("s125", 10.0)},
}

# Places for features that are on the way (docs/GAME.md §10.9). Each shows when the
# backend offers what it needs; until then it is not in play and not on screen.
PLANNED_BOOK: dict[str, dict[str, Any]] = {
    "stretch_m": {"label": "Longest stretch", "unit": "m", "needs": "measure:stretch_m", "tiers": ("abs", (0.5, 0.8, 1.2, 1.6, 2.0))},
    "sling_ms": {"label": "Fastest slingshot", "unit": "m/s", "needs": "measure:sling_ms", "tiers": ("ref", "speed_cap_ms", (0.4, 0.6, 0.8, 0.95))},
    "limbs_off": {"label": "Limbs broken off at once", "unit": "limbs", "needs": "tearing", "tiers": ("abs", (1, 2, 3, 4))},
    "nails_hang": {"label": "Nails holding Boop up", "unit": "nails", "needs": "measure:nails_hang", "tiers": ("abs", (2, 3, 4))},
}

# Measures of a run (a mode such as the Range reports them at the end of a run).
# A name with no row here works too: its unit comes from the record or from the
# end of its name (MEASURE_UNITS), its first star is 1, and it pays with
# MEASURE_DEFAULT["pays"]. Stars are on a 1-2.5-5 scale from "first", with no
# end (10, 25, 50, 100, 250, 500 m and on for distance_m).
MEASURE_UNITS: dict[str, str] = {"m": "m", "s": "s", "mps": "m/s", "n": "N", "ns": "N·s", "kg": "kg", "deg": "°", "hz": "Hz"}
MEASURE_DEFAULT: dict[str, Any] = {"first": 1.0, "pays": 0.25}
MEASURES: dict[str, dict[str, Any]] = {
    "distance_m": {"label": "Farthest flight", "first": 10.0, "pays": 1.0},
    "max_height_m": {"label": "Highest point", "first": 1.0, "pays": 0.3},
    "top_speed_mps": {"label": "Top speed", "first": 2.5, "pays": 0.3},
    "air_time_s": {"label": "Longest time in the air", "first": 1.0, "pays": 0.3},
    "bounces": {"label": "Most bounces", "first": 1.0, "pays": 0.2, "unit": "bounces"},
    "peak_force_n": {"label": "Hardest landing", "first": 500.0, "pays": 0.2},
}
MODE_NAMES: dict[str, str] = {"range": "The Range", "room": "The room"}

# Goals, by slot. "try": the least used thing (pulls to new physics). "skill": a
# feat of play. "long": a bigger count. "run": the next star of a measure of a
# run (only when a mode reports measures). Each family: text, base need, need
# step per goal of the family done, top need, and what counts. A family with
# "grows" counts things: its need also grows with all goals done (RAMP
# goal_need_growth), so goals do not come in a flood in the first minutes.
GOALS: dict[str, dict[str, Any]] = {
    "toy": {"slot": "try", "text": "Hit Boop with the {thing} {n} times", "need": 6, "step": 2, "top": 16, "grows": True},
    "plane": {"slot": "try", "text": "Throw Boop at {thing} {n} times", "need": 5, "step": 2, "top": 14, "grows": True},
    "ctx": {"slot": "try", "text": "Hit Boop {thing} {n} times", "need": 4, "step": 2, "top": 12, "grows": True},
    "part": {"slot": "try", "text": "Hit Boop on the {thing} {n} times", "need": 6, "step": 2, "top": 16, "grows": True},
    "from": {"slot": "try", "text": "Hit Boop from {thing} {n} times", "need": 4, "step": 2, "top": 12, "grows": True},
    "combo": {"slot": "skill", "text": "Make a combo of {n} hits", "need": 4, "step": 1, "top": 10},
    "air": {"slot": "skill", "text": "Hit Boop in mid-air {n} times", "need": 4, "step": 2, "top": 14, "grows": True},
    "big": {"slot": "skill", "text": "Make {n} hits of size {thing} or more", "need": 3, "step": 1, "top": 8, "grows": True},
    "ways": {"slot": "long", "text": "Find {n} new ways to hit Boop", "need": 2, "step": 1, "top": 6},
    "variety": {"slot": "long", "text": "Hit Boop {n} different ways in one minute", "need": 5, "step": 1, "top": 14},
    "hits": {"slot": "long", "text": "Make {n} hits that pay", "need": 40, "step": 10, "top": None, "grows": True},
    # need is the star to reach (1 = the first); the text comes from the measure
    "reach": {"slot": "run", "text": "{thing}: reach {n}", "need": 1, "step": 0, "top": None},
}
GOAL_SLOTS = ("try", "skill", "long", "run")

# Things a "try" goal can name. (key, the words in the goal, what the player must own)
GOAL_THINGS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "toy": (
        ("ball", "ball", "ball"),
        ("crate", "crate", "crate"),
        ("bowling_ball", "bowling ball", "bowling_ball"),
        ("bat", "bat", "bat"),
    ),
    "plane": (("wall", "a wall", ""), ("ceiling", "the ceiling", ""), ("floor", "the floor", "")),
    "ctx": (
        ("pinned", "while a nail holds it", "pin"),
        ("slow", "in slow motion", "slow_motion"),
        ("flipped", "with gravity upside down", "gravity_flip"),
        ("zero_g", "with gravity off", "zero_g"),
        ("frozen", "while a part is frozen", "freeze_ray"),
        ("held", "while you hold it", "grab"),
    ),
    "part": (("head", "head", ""), ("torso", "body", ""), ("pelvis", "bottom", ""), ("arm", "arm", ""), ("leg", "leg", "")),
    "from": (("above", "above", ""), ("below", "below", ""), ("left", "the left", ""), ("right", "the right", "")),
}

# Hit sizes: the pop grows with them. Multiples of force_ref_n (calibration).
HIT_SIZES: tuple[tuple[float, str], ...] = (
    (0.0, "Bump"),
    (0.25, "Hit"),
    (0.5, "Good hit"),
    (1.0, "Hard hit"),
    (2.0, "Big hit"),
    (4.0, "Huge hit"),
    (8.0, "Massive hit"),
    (15.0, "Mega hit"),
)


def short_number(v: float) -> str:
    """A number in short form, as the HUD shows it: 950, 1.2k, 34k, 5.6M, 1.2B, 3.4T, then 1.2e15."""
    if not math.isfinite(v):
        return "0"
    a = abs(v)
    if a < 1000.0:
        return f"{v:.3g}" if a < 10.0 else f"{round(v):d}"
    for div, suffix in ((1e3, "k"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
        x = v / div
        if abs(x) < 999.5:
            return (f"{x:.1f}".rstrip("0").rstrip(".") if abs(x) < 10 else f"{round(x):d}") + suffix
    return f"{v:.1e}".replace("e+", "e")


def hit_size(force_n: float, force_ref_n: float) -> int:
    """Size 0..7 of a hit of this force (the pop and the "big" goals use it)."""
    if not math.isfinite(force_n) or force_n <= 0.0 or force_ref_n <= 0.0:
        return 0
    x = force_n / force_ref_n
    size = 0
    for i, (mult, _word) in enumerate(HIT_SIZES):
        if x >= mult:
            size = i
    return size


def upgrade_price(key: str, level: int) -> float:
    """Price in whole dollars of the next level of an upgrade, from level ``level``."""
    u = UPGRADES[key]
    p = float(u["price"]) * float(u["growth"]) ** max(0, int(level))
    if p < 1000.0:
        return float(round(p))
    # Round big prices to 3 significant figures, so they read well short.
    mag = 10 ** (int(math.floor(math.log10(p))) - 2)
    return float(round(p / mag) * mag)


def measure_parts(key: str) -> tuple[str, str]:
    """("range", "distance_m") from "range.distance_m"; ("", key) for a book key."""
    mode, dot, name = key.partition(".")
    return (mode, name) if dot else ("", key)


def measure_row(name: str) -> dict[str, Any]:
    """The data of a measure: its row in MEASURES over MEASURE_DEFAULT, with a label and a unit."""
    row: dict[str, Any] = {**MEASURE_DEFAULT, **MEASURES.get(name, {})}
    tail = name.rsplit("_", 1)
    has_unit = len(tail) == 2 and tail[1].lower() in MEASURE_UNITS
    if "unit" not in row:
        row["unit"] = MEASURE_UNITS[tail[1].lower()] if has_unit else ""
    if "label" not in row:
        words = tail[0] if has_unit else name
        row["label"] = words.replace("_", " ").strip().capitalize() or name
    first = row.get("first")
    if isinstance(first, bool) or not isinstance(first, (int, float)) or not math.isfinite(first) or first <= 0.0:
        row["first"] = 1.0
    return row


def series_125(first: float, count: int) -> list[float]:
    """``count`` values of the 1-2.5-5 scale from ``first``: 10, 25, 50, 100, 250..."""
    out = []
    for i in range(max(0, count)):
        dec, step = divmod(i, 3)
        out.append(round(first * (1.0, 2.5, 5.0)[step] * 10.0**dec, 6))
    return out


def stars_125(first: float, value: float) -> int:
    """How many values of the 1-2.5-5 scale from ``first`` this value reaches."""
    if not math.isfinite(value) or first <= 0.0 or value < first * (1.0 - 1e-9):
        return 0
    dec = int(math.floor(math.log10(value / first) + 1e-9))
    base = first * 10.0**dec
    step = sum(1 for m in (1.0, 2.5, 5.0) if value >= base * m * (1.0 - 1e-9))
    return dec * 3 + step


def book_tier_values(key: str, cal: Mapping[str, float], count: int = 0) -> list[float]:
    """The tier values of a book entry with this calibration. A "geo" list gets ``count`` + 1 values."""
    mode, name = measure_parts(key)
    if mode:
        return series_125(float(measure_row(name)["first"]), count + 1)
    entry = BOOK.get(key) or PLANNED_BOOK.get(key)
    if entry is None:
        return []
    spec = entry["tiers"]
    if spec[0] == "s125":
        return series_125(float(spec[1]), count + 1)
    if spec[0] == "ref":
        ref = float(cal.get(spec[1], 1.0))
        return [round(ref * float(m), 4) for m in spec[2]]
    if spec[0] == "abs":
        return [float(v) for v in spec[1]]
    first, factor = float(spec[1]), float(spec[2])
    return [round(first * factor**i, 4) for i in range(max(1, count + 1))]


def stars_for(key: str, value: float, cal: Mapping[str, float]) -> int:
    """How many tiers of a book entry this value reaches."""
    if not math.isfinite(value) or value <= 0.0:
        return 0
    mode, name = measure_parts(key)
    if mode:
        return stars_125(float(measure_row(name)["first"]), value)
    entry = BOOK.get(key) or PLANNED_BOOK.get(key)
    if entry is None:
        return 0
    spec = entry["tiers"]
    if spec[0] == "s125":
        return stars_125(float(spec[1]), value)
    if spec[0] == "geo":
        first, factor = float(spec[1]), float(spec[2])
        if value < first:
            return 0
        return int(math.floor(math.log(value / first) / math.log(factor) + 1e-9)) + 1
    return sum(1 for v in book_tier_values(key, cal) if value >= v - 1e-9)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Goal:
    """One goal in a slot. ``have`` counts toward ``need``."""

    slot: str
    family: str
    thing: str  # the key of the thing it names, "" for none
    need: int
    have: float = 0.0
    # For "variety": the different ways seen in the current minute, and when it started
    seen: list[str] = field(default_factory=list)
    since: float = -1.0

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"slot": self.slot, "family": self.family, "thing": self.thing, "need": self.need, "have": round(self.have, 3)}
        return out

    @staticmethod
    def from_json(obj: Any) -> Goal | None:
        if not isinstance(obj, dict):
            return None
        fam = obj.get("family")
        slot = obj.get("slot")
        if fam not in GOALS or slot not in GOAL_SLOTS:
            return None
        need = obj.get("need")
        have = obj.get("have", 0.0)
        if not isinstance(need, int) or isinstance(need, bool) or need < 1:
            return None
        if not isinstance(have, (int, float)) or isinstance(have, bool) or not math.isfinite(have):
            have = 0.0
        thing = obj.get("thing", "")
        return Goal(slot=slot, family=fam, thing=thing if isinstance(thing, str) else "", need=need, have=max(0.0, float(have)))


@dataclass(slots=True)
class News:
    """Something new for the player: the HUD shows it, a gate counts it."""

    kind: str  # "goal" | "star" | "rank" | "record" | "buy"
    key: str
    text: str
    dollars: float = 0.0  # the prize (already times the pay factor)
    value: float = 0.0


@dataclass(slots=True)
class RampState:
    """What the save keeps of the ramp. ``extra`` keeps fields this version does not know."""

    push: float = 0.0  # lifetime push points
    levels: dict[str, int] = field(default_factory=dict)
    stars: dict[str, int] = field(default_factory=dict)  # stars already given (paid), per book entry
    best: dict[str, float] = field(default_factory=dict)  # book values the economy's records do not hold
    goals_done: int = 0
    family_done: dict[str, int] = field(default_factory=dict)
    goals: list[Goal] = field(default_factory=list)
    use: dict[str, float] = field(default_factory=dict)  # how often each thing was used (goal choice)
    hits: int = 0  # paid hits in total
    active_s: float = 0.0  # seconds of active play in total
    log: list[list[float]] = field(default_factory=list)  # [minute, pay $, hits, purchases, rank]
    units: dict[str, str] = field(default_factory=dict)  # the unit of each measure seen ("range.distance_m": "m")
    runs: int = 0  # runs that paid
    extra: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "f": RAMP_FORMAT,
                "push": round(self.push, 3),
                "levels": {k: int(v) for k, v in sorted(self.levels.items()) if v > 0},
                "stars": {k: int(v) for k, v in sorted(self.stars.items()) if v > 0},
                "best": {k: round(float(v), 4) for k, v in sorted(self.best.items())},
                "goals_done": int(self.goals_done),
                "family_done": {k: int(v) for k, v in sorted(self.family_done.items()) if v > 0},
                "goals": [g.to_json() for g in self.goals],
                "use": {k: round(float(v), 2) for k, v in sorted(self.use.items())},
                "hits": int(self.hits),
                "active_s": round(self.active_s, 2),
                "log": [list(line) for line in self.log],
                "units": dict(sorted(self.units.items())),
                "runs": int(self.runs),
            }
        )
        return out

    @staticmethod
    def from_json(obj: Any) -> RampState:
        st = RampState()
        if not isinstance(obj, dict):
            return st

        def num(v: Any, lo: float = 0.0) -> float | None:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                return None
            return max(lo, float(v))

        def int_map(v: Any) -> dict[str, int]:
            out: dict[str, int] = {}
            if isinstance(v, dict):
                for k, x in v.items():
                    if isinstance(k, str) and isinstance(x, int) and not isinstance(x, bool) and 0 <= x < 10**6:
                        out[k] = x
            return out

        def float_map(v: Any) -> dict[str, float]:
            out: dict[str, float] = {}
            if isinstance(v, dict):
                for k, x in v.items():
                    f = num(x)
                    if isinstance(k, str) and f is not None:
                        out[k] = f
            return out

        st.push = num(obj.get("push")) or 0.0
        st.levels = {k: v for k, v in int_map(obj.get("levels")).items() if k in UPGRADES}
        st.stars = int_map(obj.get("stars"))
        st.best = float_map(obj.get("best"))
        gd = obj.get("goals_done")
        st.goals_done = gd if isinstance(gd, int) and not isinstance(gd, bool) and gd >= 0 else 0
        st.family_done = int_map(obj.get("family_done"))
        goals = obj.get("goals")
        if isinstance(goals, list):
            for g in goals[:8]:
                gg = Goal.from_json(g)
                if gg is not None and all(x.slot != gg.slot for x in st.goals):
                    st.goals.append(gg)
        st.use = float_map(obj.get("use"))
        h = obj.get("hits")
        st.hits = h if isinstance(h, int) and not isinstance(h, bool) and h >= 0 else 0
        st.active_s = num(obj.get("active_s")) or 0.0
        log = obj.get("log")
        if isinstance(log, list):
            for line in log[-int(RAMP["log_max_lines"]) :]:
                if isinstance(line, list) and len(line) >= 5 and all(num(x) is not None for x in line[:5]):
                    st.log.append([float(x) for x in line[:5]])
        units = obj.get("units")
        if isinstance(units, dict):
            st.units = {k: v[:12] for k, v in units.items() if isinstance(k, str) and "." in k and isinstance(v, str)}
        runs = obj.get("runs")
        st.runs = runs if isinstance(runs, int) and not isinstance(runs, bool) and runs >= 0 else 0
        known = {"f", "push", "levels", "stars", "best", "goals_done", "family_done", "goals", "use", "hits", "active_s", "log", "units", "runs"}
        st.extra = {k: v for k, v in obj.items() if k not in known}
        return st


# ---------------------------------------------------------------------------
# The ramp
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Act:
    """What the ramp needs to know of one paid act (built by the economy)."""

    kind: str  # "hit" | "push" | "stretch" | "tear" | "flight"
    other: str = ""
    part: str = ""
    direction: str = ""
    contexts: tuple[str, ...] = ()
    force: float = 0.0
    impulse: float = 0.0
    combo: int = 0
    juggle: int = 0
    new_ways: int = 0
    weight: float = 1.0  # echo share times attention: how much of the act the player did
    dollars: float = 0.0  # what it paid, after the pay factor


class Ramp:
    """The ramp of one player. ``Economy`` calls it; it never touches money itself.

    ``cal`` is the calibration (the scale of force), ``limits`` the backend's
    limits (HELLO.limits), ``boosts`` the names of the boosts that the backend
    can apply (``set_boosts``), ``owned_names`` a callable that gives the names
    of the tools the player owns.
    """

    def __init__(
        self,
        cal: Mapping[str, float],
        *,
        limits: Mapping[str, Any] | None = None,
        boosts: Iterable[str] = (),
        offers: Iterable[str] = (),
        ramp: Mapping[str, float] | None = None,
    ) -> None:
        self.cal = cal
        self.limits = dict(limits or {})
        self.boosts = frozenset(boosts)
        self.offers = frozenset(offers)  # "tearing", "measure:<name>", tool names (for planned entries)
        self.r: dict[str, float] = {**RAMP, **(ramp or {})}
        self.state = RampState()
        self.reset_session()

    def reset_session(self) -> None:
        """Short-term state that a save does not keep."""
        self._window: list[tuple[float, float, str]] = []  # (time, dollars, way) of the last 60 s of acts
        self._minute_pay = 0.0
        self._minute_hits = 0
        self._minute_buys = 0
        self._minute_s = 0.0
        self._last_t: float | None = None

    # -- what is on sale ---------------------------------------------------

    def upgrade_on_sale(self, key: str) -> bool:
        u = UPGRADES[key]
        b = u["boost"]
        if not b:
            return True
        return b in self.boosts

    def upgrade_top(self, key: str) -> int | None:
        top = UPGRADES[key]["top"]
        return None if top is None else int(top)

    def level(self, key: str) -> int:
        return int(self.state.levels.get(key, 0))

    def upgrade_rows(self) -> list[dict[str, Any]]:
        rows = []
        for key, u in UPGRADES.items():
            if not self.upgrade_on_sale(key):
                continue
            lv = self.level(key)
            top = self.upgrade_top(key)
            maxed = top is not None and lv >= top
            rows.append(
                {
                    "key": key,
                    "name": u["name"],
                    "icon": u["icon"],
                    "hint": self.upgrade_hint(key),
                    "level": lv,
                    "top": top,
                    "price": None if maxed else upgrade_price(key, lv),
                    "now": self.upgrade_now(key),
                }
            )
        return rows

    def upgrade_hint(self, key: str) -> str:
        u = UPGRADES[key]
        hint = str(u["hint"])
        lim = u.get("limit")
        if lim:
            v = self.limits.get(lim[0])
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                hint += " " + str(lim[1]).format(v=float(v))
        return hint

    def upgrade_now(self, key: str) -> str:
        """What the upgrade does now, in short: "×2.4", "+40 %", "0.6 s"."""
        lv = self.level(key)
        step = float(UPGRADES[key]["step"])
        if key == "pay":
            return f"×{(1.0 + step) ** lv:.2f}".replace(".00", "")
        if key == "charge":
            return f"{100.0 * self.boosts_now().get('charge_ramp_s', 0.9) / 0.9:.0f} % pull"
        if key == "combo":
            return f"{self.combo_window():.1f} s"
        b = UPGRADES[key]["boost"]
        val = self.boosts_now().get(b, 1.0) if b else 1.0 + step * lv
        pct = round((val - 1.0) * 100)
        return f"+{pct} %" if pct >= 0 else f"−{-pct} %"

    # -- effects -------------------------------------------------------------

    def pay_factor(self) -> float:
        """What all pay is multiplied by: the pay upgrade, the rank and the stars."""
        up = (1.0 + float(UPGRADES["pay"]["step"])) ** self.level("pay")
        rank = 1.0 + float(self.r["rank_bonus"]) * self.rank()
        stars = 1.0 + float(self.r["star_bonus"]) * self.total_stars()
        return up * rank * stars

    def combo_window(self, base: float = 0.6) -> float:
        return base + float(UPGRADES["combo"]["step"]) * self.level("combo")

    def combo_step(self, base: float = 0.1) -> float:
        return base + 0.05 * self.level("combo")

    def combo_max(self, base: float = 1.5) -> float:
        return base + 0.25 * self.level("combo")

    def boosts_now(self) -> dict[str, float]:
        """The boosts for the backend (``set_boosts``). The backend clamps each to its limits."""
        out: dict[str, float] = {}
        for key, u in UPGRADES.items():
            b = u["boost"]
            if not b or b not in self.boosts:
                continue
            lv = self.level(key)
            if b == "charge_ramp_s":
                out[b] = round(max(0.3, 0.9 - float(u["step"]) * lv), 3)
                continue
            val = 1.0 + float(u.get("dir", 1)) * float(u["step"]) * lv
            lim = u.get("limit")
            if lim:
                v = self.limits.get(lim[0])
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                    if lim[0].endswith("_scale_max"):
                        val = min(val, float(v))
                    elif lim[0].endswith("_scale_min"):
                        val = max(val, float(v))
            out[b] = round(max(0.05, val), 4)
        return out

    # -- rank ------------------------------------------------------------------

    def rank_need(self, r: int) -> float:
        """Push points in total for rank ``r``."""
        if r <= 0:
            return 0.0
        return float(self.r["rank_base"]) * float(r) ** float(self.r["rank_power"])

    def rank(self) -> int:
        p = self.state.push
        base = float(self.r["rank_base"])
        power = float(self.r["rank_power"])
        if p < base:
            return 0
        r = int(math.floor((p / base) ** (1.0 / power) + 1e-9))
        while self.rank_need(r + 1) <= p:
            r += 1
        while r > 0 and self.rank_need(r) > p:
            r -= 1
        return r

    # -- the record book -----------------------------------------------------

    def book_keys(self) -> list[str]:
        keys = list(BOOK)
        for k, e in PLANNED_BOOK.items():
            if e["needs"] in self.offers:
                keys.append(k)
        keys += self.measure_keys()
        return keys

    def measure_keys(self) -> list[str]:
        """Book keys of run measures: seen in a record, or offered ("measure:range.distance_m")."""
        seen = set(self.state.units) | {k for k in self.state.best if "." in k}
        seen |= {o.split(":", 1)[1] for o in self.offers if o.startswith("measure:") and "." in o}
        order = {n: i for i, n in enumerate(MEASURES)}

        def sort_key(k: str) -> tuple[str, int, str]:
            mode, name = measure_parts(k)
            return (mode, order.get(name, len(order)), name)

        return sorted(seen, key=sort_key)

    def measure_unit(self, key: str) -> str:
        _mode, name = measure_parts(key)
        return self.state.units.get(key) or str(measure_row(name)["unit"])

    def book_label(self, key: str) -> str:
        mode, name = measure_parts(key)
        if mode:
            return str(measure_row(name)["label"])
        entry = BOOK.get(key) or PLANNED_BOOK.get(key) or {}
        return str(entry.get("label", key))

    def book_unit(self, key: str) -> str:
        mode, _name = measure_parts(key)
        if mode:
            return self.measure_unit(key)
        entry = BOOK.get(key) or PLANNED_BOOK.get(key) or {}
        return str(entry.get("unit", ""))

    def book_value(self, key: str, records: Mapping[str, float]) -> float:
        if key == "total_hits":
            return float(self.state.hits)
        if key == "total_goals":
            return float(self.state.goals_done)
        if key in records:
            return float(records[key])
        return float(self.state.best.get(key, 0.0))

    def total_stars(self) -> int:
        return sum(int(v) for v in self.state.stars.values())

    def book_rows(self, records: Mapping[str, float]) -> list[dict[str, Any]]:
        rows = []
        for key in self.book_keys():
            mode, _name = measure_parts(key)
            endless = bool(mode) or (BOOK.get(key) or PLANNED_BOOK[key])["tiers"][0] in ("geo", "s125")
            val = self.book_value(key, records)
            stars = stars_for(key, val, self.cal)
            tiers = book_tier_values(key, self.cal, stars)
            nxt = tiers[stars] if stars < len(tiers) else None
            rows.append(
                {
                    "key": key,
                    "label": self.book_label(key),
                    "unit": self.book_unit(key),
                    "group": mode or "room",
                    "best": round(val, 4),
                    "stars": stars,
                    "of": None if endless else len(tiers),
                    "next": nxt,
                    "prev": tiers[stars - 1] if stars >= 1 and stars - 1 < len(tiers) else 0.0,
                }
            )
        return rows

    def check_stars(self, records: Mapping[str, float]) -> list[News]:
        """New stars since the last check. Each pays once."""
        news: list[News] = []
        f = self.pay_factor()
        for key in self.book_keys():
            val = self.book_value(key, records)
            have = stars_for(key, val, self.cal)
            given = int(self.state.stars.get(key, 0))
            if have > given:
                dollars = float(self.r["star_dollars"]) * (have - given) * f
                self.state.stars[key] = have
                news.append(News("star", key, f"{self.book_label(key)}: star {have}", dollars=dollars, value=val))
        return news

    # -- goals -------------------------------------------------------------------

    def _owned_ok(self, need: str, owned: set[str]) -> bool:
        return not need or need in owned

    def _goal_need(self, family: str) -> int:
        g = GOALS[family]
        n = int(g["need"]) + int(g["step"]) * int(self.state.family_done.get(family, 0))
        top = g["top"]
        n = n if top is None else min(int(top), n)
        if g.get("grows"):
            k = min(float(self.r["goal_need_cap"]), 1.0 + float(self.r["goal_need_growth"]) * int(self.state.goals_done))
            n = int(math.ceil(n * k - 1e-9))
        return max(1, n)

    def _pick_goal(self, slot: str, owned: set[str], ways_left: int, avoid: set[tuple[str, str]]) -> Goal:
        """The goal for a slot: the least used option; ties go by a fixed order and the goals done."""
        if slot == "run":
            return self._pick_reach(avoid)
        cands: list[tuple[float, int, str, str]] = []
        order = 0
        for fam, g in GOALS.items():
            if g["slot"] != slot:
                continue
            if fam == "ways" and ways_left < self._goal_need("ways") + 2:
                continue
            things = GOAL_THINGS.get(fam)
            if things:
                for key, _words, need in things:
                    order += 1
                    if not self._owned_ok(need, owned) or (fam, key) in avoid:
                        continue
                    use = float(self.state.use.get(f"{fam}:{key}", 0.0))
                    cands.append((use, order, fam, key))
            else:
                order += 1
                if (fam, "") in avoid:
                    continue
                use = float(self.state.family_done.get(fam, 0))
                cands.append((use, order, fam, ""))
        if not cands:
            return Goal(slot=slot, family="hits", thing="", need=self._goal_need("hits"))
        # Rotate the ties with the number of goals done, so equal choices take turns.
        low = min(c[0] for c in cands)
        ties = [c for c in cands if c[0] <= low + 1e-9]
        pick = ties[self.state.goals_done % len(ties)]
        fam, thing = pick[2], pick[3]
        if fam == "big":
            thing = str(self._big_size())
        return Goal(slot=slot, family=fam, thing=thing, need=self._goal_need(fam))

    def _pick_reach(self, avoid: set[tuple[str, str]]) -> Goal:
        """The next star of the run measure with the fewest reach goals done (the best payer first)."""
        keys = self.measure_keys()
        cands = []
        for i, k in enumerate(keys):
            if ("reach", k) in avoid:
                continue
            done = float(self.state.use.get(f"reach:{k}", 0.0))
            pays = float(measure_row(measure_parts(k)[1])["pays"])
            cands.append((done, -pays, i, k))
        if not cands:
            return Goal(slot="run", family="reach", thing=keys[0] if keys else "", need=1)
        cands.sort()
        k = cands[0][3]
        star = stars_for(k, self.book_value(k, {}), self.cal) + 1
        return Goal(slot="run", family="reach", thing=k, need=star)

    def reach_target(self, g: Goal) -> float:
        """The value a reach goal asks for: its star on the 1-2.5-5 scale."""
        tiers = book_tier_values(g.thing, self.cal, max(0, g.need - 1))
        return tiers[g.need - 1] if 0 < g.need <= len(tiers) else float("inf")

    def _big_size(self) -> int:
        """The hit size a "big" goal asks for: one above the player's usual, at least "Hard hit"."""
        done = int(self.state.family_done.get("big", 0))
        return min(len(HIT_SIZES) - 2, 3 + done // 2)

    def goal_slots(self) -> tuple[str, ...]:
        """The slots in play: "run" only when a mode reports measures."""
        slots = tuple(s for s in GOAL_SLOTS if s != "run")[: int(self.r["goal_slots"])]
        if self.measure_keys():
            slots = slots + ("run",)
        return slots

    def fill_goals(self, owned: set[str], ways_left: int) -> None:
        have = {g.slot for g in self.state.goals}
        avoid = {(g.family, g.thing) for g in self.state.goals}
        for slot in self.goal_slots():
            if slot not in have:
                g = self._pick_goal(slot, owned, ways_left, avoid)
                avoid.add((g.family, g.thing))
                self.state.goals.append(g)
        order = {s: i for i, s in enumerate(GOAL_SLOTS)}
        self.state.goals.sort(key=lambda g: order[g.slot])

    def goal_text(self, g: Goal) -> str:
        if g.family == "reach":
            unit = self.measure_unit(g.thing)
            target = self.reach_target(g)
            return f"{self.book_label(g.thing)}: reach {short_number(target)}{(' ' + unit) if unit else ''}"
        words = g.thing
        for key, w, _need in GOAL_THINGS.get(g.family, ()):
            if key == g.thing:
                words = w
        if g.family == "big":
            try:
                words = HIT_SIZES[int(g.thing)][1]
            except (ValueError, IndexError):
                words = "Hard hit"
        return str(GOALS[g.family]["text"]).format(thing=words, n=g.need)

    def goal_prize(self) -> float:
        return float(self.r["goal_dollars"]) * (1.0 + float(self.r["goal_growth"]) * self.state.goals_done) * self.pay_factor()

    def _goal_progress(self, g: Goal, act: Act, now: float, new_way: str) -> None:
        w = 1.0 if act.weight >= 0.5 else act.weight
        fam = g.family
        if fam == "toy" and act.kind == "hit" and act.other == g.thing:
            g.have += w
        elif fam == "plane" and act.kind == "hit" and act.other == g.thing:
            g.have += w
        elif fam == "ctx" and act.kind in ("hit", "push") and g.thing in act.contexts:
            g.have += w
        elif fam == "part" and act.kind in ("hit", "push") and act.part == g.thing:
            g.have += w
        elif fam == "from" and act.kind in ("hit", "push") and act.direction == g.thing:
            g.have += w
        elif fam == "combo" and act.combo > 0:
            g.have = max(g.have, float(act.combo))
        elif fam == "air" and act.kind in ("hit", "push") and "air" in act.contexts:
            g.have += w
        elif fam == "big" and act.kind in ("hit", "push"):
            try:
                size = int(g.thing)
            except ValueError:
                size = 3
            if hit_size(act.force, float(self.cal.get("force_ref_n", 1000.0))) >= size:
                g.have += w
        elif fam == "ways" and act.new_ways > 0:
            g.have += act.new_ways
        elif fam == "variety" and act.kind in ("hit", "push") and new_way:
            if g.since < 0.0 or now - g.since > 60.0:
                g.since = now
                g.seen = []
            if new_way not in g.seen:
                g.seen.append(new_way)
            g.have = float(len(g.seen))
        elif fam == "hits" and act.kind in ("hit", "push"):
            g.have += w

    # -- the per-act step ------------------------------------------------------

    def on_act(self, act: Act, now: float, owned: set[str], ways_left: int, records: Mapping[str, float]) -> list[News]:
        """One paid act: push points, use counts, goals, the minute windows, stars and rank."""
        st = self.state
        news: list[News] = []
        rank_before = self.rank()
        ref = max(1e-6, float(self.cal.get("impulse_ref_ns", 10.0)))
        if act.kind in ("hit", "push"):
            st.push += max(0.0, act.impulse) / ref * max(0.0, min(1.0, act.weight))
            st.hits += 1
            self._minute_hits += 1
            # Use counts: what the "try" goals pick from (the least used first)
            if act.kind == "hit" and act.other:
                for fam in ("toy", "plane"):
                    st.use[f"{fam}:{act.other}"] = st.use.get(f"{fam}:{act.other}", 0.0) + 1.0
            if act.part:
                st.use[f"part:{act.part}"] = st.use.get(f"part:{act.part}", 0.0) + 1.0
            if act.direction:
                st.use[f"from:{act.direction}"] = st.use.get(f"from:{act.direction}", 0.0) + 1.0
            for c in act.contexts:
                st.use[f"ctx:{c}"] = st.use.get(f"ctx:{c}", 0.0) + 1.0
        if act.new_ways > 0:
            st.best["total_ways"] = st.best.get("total_ways", 0.0) + float(act.new_ways)
        way = f"{act.kind}:{act.other}:{act.part}" if act.kind in ("hit", "push") and act.weight >= 0.5 else ""
        self._window = [x for x in self._window if now - x[0] < 60.0]
        self._window.append((now, act.dollars, way))
        self._minute_pay += act.dollars
        # The one-minute book entries
        hits_60 = float(sum(1 for x in self._window if x[2]))
        ways_60 = float(len({x[2] for x in self._window if x[2]}))
        pay_60 = sum(x[1] for x in self._window)
        for key, val in (("hits_60s", hits_60), ("ways_60s", ways_60), ("pay_60s", pay_60)):
            if val > st.best.get(key, 0.0) + 1e-9:
                st.best[key] = round(val, 4)
        # Goals
        for g in list(st.goals):
            self._goal_progress(g, act, now, way)
            if g.have >= g.need - 1e-9:
                prize = self.goal_prize()
                st.goals.remove(g)
                st.goals_done += 1
                st.family_done[g.family] = st.family_done.get(g.family, 0) + 1
                if g.thing:
                    st.use[f"{g.family}:{g.thing}"] = st.use.get(f"{g.family}:{g.thing}", 0.0) + 5.0
                news.append(News("goal", g.family, self.goal_text(g), dollars=prize))
        if len(st.goals) < len(self.goal_slots()):
            self.fill_goals(owned, ways_left)
        news += self.check_stars(records)
        news += self._rank_news(rank_before)
        return news

    def _rank_news(self, rank_before: int) -> list[News]:
        return [
            News("rank", f"rank_{r}", f"Rank {r}", dollars=float(self.r["rank_dollars"]) * r * self.pay_factor(), value=r)
            for r in range(rank_before + 1, self.rank() + 1)
        ]

    # -- runs (a mode that reports measures) ------------------------------------

    def run_pay(self, measures: Mapping[str, float]) -> float:
        """The pay of one run before the pay factor (dollars), from its measures."""
        total = 0.0
        power = float(self.r["run_power"])
        cap = float(self.r["run_term_cap"])
        for key, v in measures.items():
            row = measure_row(measure_parts(key)[1])
            x = min(cap, max(0.0, float(v)) / float(row["first"]))
            total += float(row["pays"]) * x**power
        return float(self.r["run_dollars"]) * total

    def on_run(
        self, measures: Mapping[str, float], units: Mapping[str, str], now: float, owned: set[str], ways_left: int
    ) -> tuple[float, list[News]]:
        """One run with its measures (keys "<mode>.<name>"): records, goals, stars, rank. Gives (pay $, news)."""
        st = self.state
        news: list[News] = []
        rank_before = self.rank()
        for key, unit in units.items():
            if unit and key not in st.units:
                st.units[key] = unit[:12]
        for key, v in measures.items():
            old = st.best.get(key)
            if old is None or v > old + 1e-9:
                if old is not None and old > 0.0:
                    news.append(News("record", key, self.book_label(key), value=v))
                st.best[key] = round(v, 4)
        raw = self.run_pay(measures)
        pay = raw * self.pay_factor()
        st.push += raw / max(1e-9, float(self.r["run_dollars"])) * float(self.r["run_push"])
        st.runs += 1
        st.hits += 1
        self._minute_hits += 1
        self._minute_pay += pay
        self._window = [x for x in self._window if now - x[0] < 60.0]
        self._window.append((now, pay, ""))
        for g in list(st.goals):
            if g.family != "reach" or g.thing not in measures:
                continue
            g.have = max(g.have, float(measures[g.thing]))
            if g.have >= self.reach_target(g) * (1.0 - 1e-9):
                st.goals.remove(g)
                st.goals_done += 1
                st.family_done["reach"] = st.family_done.get("reach", 0) + 1
                st.use[f"reach:{g.thing}"] = st.use.get(f"reach:{g.thing}", 0.0) + 1.0
                news.append(News("goal", "reach", self.goal_text(g), dollars=self.goal_prize()))
        if len(st.goals) < len(self.goal_slots()):
            self.fill_goals(owned, ways_left)
        news += self.check_stars({})
        news += self._rank_news(rank_before)
        return pay, news

    def on_time(self, now: float, active: bool) -> None:
        """Count active play and close the minutes of the play log."""
        if self._last_t is None:
            self._last_t = now
            return
        dt = max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        if not active or dt <= 0.0:
            return
        self.state.active_s += dt
        self._minute_s += dt
        if self._minute_s >= 60.0:
            self._close_minute()

    def on_buy(self) -> None:
        self._minute_buys += 1

    def _close_minute(self) -> None:
        st = self.state
        minute = float(int(round(st.active_s / 60.0)))
        st.log.append([minute, round(self._minute_pay, 2), float(self._minute_hits), float(self._minute_buys), float(self.rank())])
        cap = int(self.r["log_max_lines"])
        if len(st.log) > cap:
            del st.log[: len(st.log) - cap]
        self._minute_pay = 0.0
        self._minute_hits = 0
        self._minute_buys = 0
        self._minute_s -= 60.0

    def pay_now_per_min(self) -> float:
        """Pay of the last 60 s of acts (dollars)."""
        return sum(x[1] for x in self._window)

    # -- the view ----------------------------------------------------------------

    def scene_payload(self, records: Mapping[str, float]) -> dict[str, Any]:
        r = self.rank()
        here = self.rank_need(r)
        nxt = self.rank_need(r + 1)
        return {
            "pay_factor": round(self.pay_factor(), 4),
            "rank": {"rank": r, "push": round(self.state.push, 2), "at": round(here, 2), "next_at": round(nxt, 2)},
            "upgrades": self.upgrade_rows(),
            "goals": [self._goal_row(g) for g in self.state.goals],
            "goal_prize_cents": int(round(self.goal_prize() * 100)),
            "goals_done": self.state.goals_done,
            "book": self.book_rows(records),
            "stars": self.total_stars(),
            "hits": self.state.hits,
            "active_s": round(self.state.active_s, 1),
            "boosts": self.boosts_now(),
            "sizes": [{"at": round(m * float(self.cal.get("force_ref_n", 1000.0)), 1), "word": w} for m, w in HIT_SIZES],
            "runs": self.state.runs,
            "modes": {m: MODE_NAMES.get(m, m.capitalize()) for m in sorted({measure_parts(k)[0] for k in self.measure_keys()})},
        }

    def _goal_row(self, g: Goal) -> dict[str, Any]:
        if g.family == "reach":
            target = self.reach_target(g)
            return {
                "slot": g.slot,
                "family": g.family,
                "text": self.goal_text(g),
                "have": round(min(g.have, target), 2),
                "need": round(target, 2),
                "unit": self.measure_unit(g.thing),
            }
        return {"slot": g.slot, "family": g.family, "text": self.goal_text(g), "have": min(g.need, int(math.floor(g.have + 1e-9))), "need": g.need}
