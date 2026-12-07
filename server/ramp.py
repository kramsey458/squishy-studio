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
    "rank_base": 40.0,
    "rank_power": 1.75,
    "rank_bonus": 0.10,  # each rank: +10 % on all pay, for good
    "star_bonus": 0.02,  # each star of the record book: +2 % on all pay, for good
    "star_dollars": 1.0,  # a new star pays this * the pay factor
    "rank_dollars": 5.0,  # a new rank pays this * the rank * the pay factor
    # Goals
    "goal_dollars": 8.0,  # a goal pays this * (1 + goal_growth * goals done) * the pay factor
    "goal_growth": 0.15,
    "goal_slots": 3,
    # Play log: lines kept in the save (one line is one minute of active play).
    "log_max_lines": 720,
}

# key: name, icon, first price ($), price growth per level, top level (None = no end),
# effect step per level, the backend boost it drives ("" = a rule of the economy), hint.
UPGRADES: dict[str, dict[str, Any]] = {
    "pay": {
        "name": "Bigger pay",
        "icon": "coin",
        "price": 30.0,
        "growth": 1.55,
        "top": None,
        "step": 0.25,
        "boost": "",
        "hint": "All pay is 25 % more for each level.",
    },
    "charge": {
        "name": "Quick charge",
        "icon": "charge",
        "price": 55.0,
        "growth": 1.9,
        "top": 6,
        "step": 0.1,
        "boost": "charge_ramp_s",
        "hint": "A held throw is at full power 0.1 s sooner.",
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
}

# The record book. key: label, how the client shows the value, tiers.
# A tier list is ("ref", name of the calibration value, multiples) or ("abs", values)
# or ("geo", first, factor): a geometric list with no end.
# "needs" names what the backend must offer for the entry to show (see places()).
BOOK: dict[str, dict[str, Any]] = {
    "force_n": {"label": "Hardest hit", "tiers": ("ref", "force_ref_n", (0.5, 1, 2, 5, 10, 15, 20, 30))},
    "speed_ms": {"label": "Fastest hit", "tiers": ("ref", "speed_cap_ms", (0.25, 0.4, 0.55, 0.7, 0.85, 0.97))},
    "impulse_ns": {"label": "Biggest single push", "tiers": ("ref", "impulse_ref_ns", (1, 2, 4, 6, 8, 10))},
    "impulse_3s": {"label": "Most push in 3 s", "tiers": ("ref", "impulse_ref_ns", (5, 10, 15, 30, 45, 60))},
    "impulse_10s": {"label": "Most push in 10 s", "tiers": ("ref", "impulse_ref_ns", (10, 20, 35, 60, 90, 130))},
    "combo": {"label": "Longest combo", "tiers": ("abs", (3, 5, 8, 12, 16, 20))},
    "juggle": {"label": "Hits before Boop lands", "tiers": ("abs", (2, 3, 5, 8, 12))},
    "air_s": {"label": "Time in the air before a hit", "tiers": ("abs", (0.5, 1.0, 1.5, 2.0, 3.0))},
    "flight_s": {"label": "Longest time off the ground", "tiers": ("abs", (1.0, 2.0, 3.0, 5.0, 8.0, 12.0))},
    "stretch": {"label": "Biggest stretch", "tiers": ("abs", (0.7, 0.8, 0.9, 1.0))},
    "hits_60s": {"label": "Most hits in one minute", "tiers": ("abs", (10, 20, 30, 45, 60, 80))},
    "ways_60s": {"label": "Most different hits in one minute", "tiers": ("abs", (3, 5, 8, 12, 16, 20, 25))},
    "pay_60s": {"label": "Best minute of pay", "tiers": ("geo", 25.0, 2.5)},
}

# Places for features that are on the way (docs/GAME.md §9). Each shows when the
# backend offers what it needs; until then it is not in play and not on screen.
PLANNED_BOOK: dict[str, dict[str, Any]] = {
    "stretch_m": {"label": "Longest stretch", "needs": "measure:stretch_m", "tiers": ("abs", (0.5, 0.8, 1.2, 1.6, 2.0))},
    "sling_ms": {"label": "Fastest slingshot", "needs": "measure:sling_ms", "tiers": ("ref", "speed_cap_ms", (0.4, 0.6, 0.8, 0.95))},
    "limbs_off": {"label": "Limbs broken off at once", "needs": "tearing", "tiers": ("abs", (1, 2, 3, 4))},
    "nails_hang": {"label": "Nails holding Boop up", "needs": "measure:nails_hang", "tiers": ("abs", (2, 3, 4))},
}

# Goals, by slot. "try": the least used thing (pulls to new physics). "skill": a
# feat of play. "long": a bigger count. Each family: text, base need, need step
# per goal of the family done, top need, and what counts.
GOALS: dict[str, dict[str, Any]] = {
    "toy": {"slot": "try", "text": "Hit Boop with the {thing} {n} times", "need": 3, "step": 1, "top": 10},
    "plane": {"slot": "try", "text": "Throw Boop at {thing} {n} times", "need": 3, "step": 1, "top": 10},
    "ctx": {"slot": "try", "text": "Hit Boop {thing} {n} times", "need": 2, "step": 1, "top": 8},
    "part": {"slot": "try", "text": "Hit Boop on the {thing} {n} times", "need": 3, "step": 1, "top": 10},
    "from": {"slot": "try", "text": "Hit Boop from {thing} {n} times", "need": 2, "step": 1, "top": 8},
    "combo": {"slot": "skill", "text": "Make a combo of {n} hits", "need": 3, "step": 1, "top": 10},
    "air": {"slot": "skill", "text": "Hit Boop in mid-air {n} times", "need": 2, "step": 1, "top": 10},
    "big": {"slot": "skill", "text": "Make {n} hits of size {thing} or more", "need": 2, "step": 1, "top": 8},
    "ways": {"slot": "long", "text": "Find {n} new ways to hit Boop", "need": 2, "step": 1, "top": 6},
    "variety": {"slot": "long", "text": "Hit Boop {n} different ways in one minute", "need": 4, "step": 1, "top": 14},
    "hits": {"slot": "long", "text": "Make {n} hits that pay", "need": 15, "step": 5, "top": None},
}
GOAL_SLOTS = ("try", "skill", "long")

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


def book_tier_values(key: str, cal: Mapping[str, float], count: int = 0) -> list[float]:
    """The tier values of a book entry with this calibration. A "geo" list gets ``count`` + 1 values."""
    entry = BOOK.get(key) or PLANNED_BOOK.get(key)
    if entry is None:
        return []
    spec = entry["tiers"]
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
    entry = BOOK.get(key) or PLANNED_BOOK.get(key)
    if entry is None:
        return 0
    spec = entry["tiers"]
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
        known = {"f", "push", "levels", "stars", "best", "goals_done", "family_done", "goals", "use", "hits", "active_s", "log"}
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
        lim = None
        if u["boost"] == "prop_mass_scale":
            lim = self.limits.get("prop_mass_max_kg")
            if lim:
                hint += f" Never more than {float(lim):g} kg."
        elif u["boost"] in ("prop_speed_scale",):
            lim = self.limits.get("prop_speed_max_mps")
            if lim:
                hint += f" Never faster than {float(lim):g} m/s."
        elif u["boost"] == "fling_scale":
            lim = self.limits.get("body_speed_max_mps")
            if lim:
                hint += f" Never faster than {float(lim):g} m/s."
        return hint

    def upgrade_now(self, key: str) -> str:
        """What the upgrade does now, in short: "×2.4", "+40 %", "0.6 s"."""
        lv = self.level(key)
        step = float(UPGRADES[key]["step"])
        if key == "pay":
            return f"×{(1.0 + step) ** lv:.2f}".replace(".00", "")
        if key == "charge":
            return f"{self.boosts_now().get('charge_ramp_s', 0.9):.1f} s"
        if key == "combo":
            return f"{self.combo_window():.1f} s"
        return f"+{round(step * lv * 100)} %"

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
            else:
                out[b] = round(1.0 + float(u["step"]) * lv, 4)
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
        return keys

    def book_value(self, key: str, records: Mapping[str, float]) -> float:
        if key in records:
            return float(records[key])
        return float(self.state.best.get(key, 0.0))

    def total_stars(self) -> int:
        return sum(int(v) for v in self.state.stars.values())

    def book_rows(self, records: Mapping[str, float]) -> list[dict[str, Any]]:
        rows = []
        for key in self.book_keys():
            entry = BOOK.get(key) or PLANNED_BOOK[key]
            val = self.book_value(key, records)
            stars = stars_for(key, val, self.cal)
            tiers = book_tier_values(key, self.cal, stars)
            nxt = tiers[stars] if stars < len(tiers) else None
            rows.append(
                {
                    "key": key,
                    "label": entry["label"],
                    "best": round(val, 4),
                    "stars": stars,
                    "of": None if entry["tiers"][0] == "geo" else len(tiers),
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
                entry = BOOK.get(key) or PLANNED_BOOK[key]
                dollars = float(self.r["star_dollars"]) * (have - given) * f
                self.state.stars[key] = have
                news.append(News("star", key, f"{entry['label']}: star {have}", dollars=dollars, value=val))
        return news

    # -- goals -------------------------------------------------------------------

    def _owned_ok(self, need: str, owned: set[str]) -> bool:
        return not need or need in owned

    def _goal_need(self, family: str) -> int:
        g = GOALS[family]
        n = int(g["need"]) + int(g["step"]) * int(self.state.family_done.get(family, 0))
        top = g["top"]
        return n if top is None else min(int(top), n)

    def _pick_goal(self, slot: str, owned: set[str], ways_left: int, avoid: set[tuple[str, str]]) -> Goal:
        """The goal for a slot: the least used option; ties go by a fixed order and the goals done."""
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

    def _big_size(self) -> int:
        """The hit size a "big" goal asks for: one above the player's usual, at least "Hard hit"."""
        done = int(self.state.family_done.get("big", 0))
        return min(len(HIT_SIZES) - 2, 3 + done // 2)

    def fill_goals(self, owned: set[str], ways_left: int) -> None:
        have = {g.slot for g in self.state.goals}
        avoid = {(g.family, g.thing) for g in self.state.goals}
        for slot in GOAL_SLOTS[: int(self.r["goal_slots"])]:
            if slot not in have:
                g = self._pick_goal(slot, owned, ways_left, avoid)
                avoid.add((g.family, g.thing))
                self.state.goals.append(g)
        order = {s: i for i, s in enumerate(GOAL_SLOTS)}
        self.state.goals.sort(key=lambda g: order[g.slot])

    def goal_text(self, g: Goal) -> str:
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
        if len(st.goals) < int(self.r["goal_slots"]):
            self.fill_goals(owned, ways_left)
        news += self.check_stars(records)
        rank_after = self.rank()
        for r in range(rank_before + 1, rank_after + 1):
            news.append(News("rank", f"rank_{r}", f"Rank {r}", dollars=float(self.r["rank_dollars"]) * r * self.pay_factor(), value=r))
        return news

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
            "goals": [
                {"slot": g.slot, "family": g.family, "text": self.goal_text(g), "have": min(g.need, int(math.floor(g.have + 1e-9))), "need": g.need}
                for g in self.state.goals
            ],
            "goal_prize_cents": int(round(self.goal_prize() * 100)),
            "goals_done": self.state.goals_done,
            "book": self.book_rows(records),
            "stars": self.total_stars(),
            "hits": self.state.hits,
            "active_s": round(self.state.active_s, 1),
            "boosts": self.boosts_now(),
            "sizes": [{"at": round(m * float(self.cal.get("force_ref_n", 1000.0)), 1), "word": w} for m, w in HIT_SIZES],
        }
