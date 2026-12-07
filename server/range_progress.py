"""The Range's progression (docs/GAME.md §11.3): data tables and one pure pay function.

Pure module. No I/O, no clock, no randomness. ``server/range_world.py`` reads the
walls and the kit (physics), ``server/economy.py`` reads the pay, the prizes and
the prices (money and the save).

Parts, in the order a run uses them:

1. ``WALLS``: walls across the range at fixed distances. A wall breaks when one
   hit reaches its need, stays broken and opens the next zone. The first break
   pays a prize and gives a new verb (``gives``).
2. ``ZONES``: the meters of a run pay by zone. Zone 1 is from the launch to
   wall 1, zone k from wall k-1 to wall k. The rate grows by ``zone_growth``
   for each zone, so pay grows because the flight grows.
3. ``KIT``: what money buys. Each category is a ladder of tiers with a value in
   real units and a price. A category with ``opens`` is closed until that
   wall breaks. ``free`` gives a level at a wall break.
4. ``FEATS``: firsts judged by the physics. Each pays once. A feat is one
   measure of the run record at or above a value.

New walls, kit categories and feats are new rows. The code reads the rows.
All numbers are design targets until a measured run sets them
(``tests/server/range_new_player.py``).
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Data. Change these, not the code.
# ---------------------------------------------------------------------------

PAY: dict[str, float] = {
    "zone_rate": 0.50,  # $ for each meter in zone 1
    "zone_growth": 1.5,  # each zone pays this many times the zone before it
    # A wall hit pays with the room's force formula (server/economy.py TUNING):
    # base_dollars * (F / force_ref_n) ** force_exponent, one hit for each wall in each run.
    "wall_hit_min_n": 50.0,  # a touch under this pays nothing
}

# key, distance from the open wall (m), need (N, one hit), prize at the first break ($),
# the verb it gives, and its hint (the edge pill shows it on the next runs).
# Needs: the midpoint of the median hits of the plain player's kit one Sling step before the wall
# should fall and of that kit with the next Sling, measured with tests/server/measure_range_walls.py;
# the 10-minute player checks the curve (docs/worklog/opus-range.md, section 11).
WALLS: tuple[dict[str, Any], ...] = (
    {"key": "wall1", "name": "Wall 1", "at_m": 25.0, "need_n": 2200.0, "prize": 20.0, "gives": "skip",
     "hint": "Land flat to skip"},
    {"key": "wall2", "name": "Wall 2", "at_m": 60.0, "need_n": 3750.0, "prize": 60.0, "gives": "", "hint": ""},
    # At 100 m, not 120 m: at 120 m the plain player arrives in a slow glide, and its hits (3.5 to
    # 3.8 kN with Sling 38 and 40) were no harder than at wall 2 (worklog, section 11.2).
    # The rule gave 4.46 kN (3 angles). The 10-minute player's hits at 35 deg were 4.48 kN (Sling 38)
    # and 4.61 kN (Sling 40), so the need is their midpoint: Sling 40 breaks it, Sling 38 does not.
    {"key": "wall3", "name": "Wall 3", "at_m": 100.0, "need_n": 4550.0, "prize": 150.0, "gives": "", "hint": ""},
    # Later rows (slice 2, not in the MVP): 220 m (gives the puff), 380 m (water fill), 600 m,
    # 900 m, 1,300 m, 2,000 m.
)
WALL_THICK_M = 0.4  # the slab that Boop hits (m)
WALL_HEIGHT_M = 120.0  # above any flight of a 40 m/s launch (40^2 / 2g = 82 m)
WALL_RESTITUTION = 0.15  # a dead hit: the wall takes the energy
WALL_SLIP_KEEP = 0.90  # tangential speed kept per substep in contact
WALL_THROUGH_KEEP = 0.5  # at a break, Boop keeps this part of its speed before the hit
# The force of a hit: its impulse into the wall in the first WALL_HIT_WINDOW_S of the contact
# over a standard contact time WALL_HIT_TAU_S (Boop's own squash lasts 2 to 3 ticks).
WALL_HIT_WINDOW_S = 0.10
WALL_HIT_TAU_S = 1.0 / 30.0

# Kit: key -> name, unit, the backend boost it sets, the wall that opens it (0 = open),
# free levels at a wall break ({wall number: level}), tiers ((value, price $), ...) from
# level 0, the value while closed, and its text.
# Prices: each tier costs about 3 runs of the pay where the plain player buys it, so a buy is
# never more than 3 runs away and slice 1 fills as much of ten minutes as it can (18 buys). The stages
# of the plain player (worklog, section 11): zone 1 at $9 to $15 a run (Sling 14 to 18); zone 2
# before wall 2 at $27 to $34 (Skin 0.22, Sling 20 and 22); stopped at wall 2 at about $42
# (Sling 24 to 30); stopped at wall 3 at about $87 (Sling 32 to 40); past wall 3 at about $270
# (Skin 0.27 and 0.33, and the bounce).
# Sling steps are 2 m/s: each one flies about 10 % farther or hits a wall 5 to 20 % harder, so
# each buy shows on the next run. Bounce steps are big (20 %): a small step is lost in the tumble
# of a soft landing. The skin stops at 0.33 m² in slice 1: a bigger skin made the plain
# player's flight no longer, or shorter, at Sling 40 (it sails down slowly and lands slowly).
# Bigger skins wait for a pilot that tucks. 0.27 and 0.33 are priced for the open lane past
# wall 3 (0.27 added only 0.6 m at Sling 20; 0.22 to 0.33 adds 18 m at Sling 40).
KIT: dict[str, dict[str, Any]] = {
    "sling": {
        "name": "Sling", "unit": "m/s", "boost": "range_sling_mps", "opens": 0,
        # No 28 m/s: at wall 2 it hit no harder than 26 m/s (the plain player arrives in a glide).
        "tiers": (
            (12.0, 0.0), (14.0, 25.0), (16.0, 40.0), (18.0, 45.0), (20.0, 95.0), (22.0, 100.0), (24.0, 115.0),
            (26.0, 120.0), (30.0, 125.0), (32.0, 245.0), (34.0, 250.0), (36.0, 255.0), (38.0, 258.0),
            (40.0, 262.0),
        ),
        "text": "Launch speed at a full pull.",
    },
    "skin": {
        "name": "Skin", "unit": "m²", "boost": "range_skin_m2", "opens": 0,
        "tiers": ((0.18, 0.0), (0.22, 75.0), (0.27, 700.0), (0.33, 750.0)),
        "text": "Area of the spread skin: more lift when you hold.",
    },
    "bounce": {
        "name": "Bounce", "unit": "%", "boost": "range_bounce", "opens": 0, "free": {1: 1},
        "tiers": ((0.0, 0.0), (0.20, 45.0), (0.40, 780.0), (0.60, 820.0)),
        "text": "Part of the speed that a landing loses comes back.",
    },
    # Slice 2 (built, closed: they open at wall 4, a later row). Not in the MVP until a puff shows
    # on Boop's body (the body inflates).
    "puff_count": {
        "name": "Puffs", "unit": "", "boost": "range_puffs", "opens": 4, "closed": 0.0,
        "tiers": ((1.0, 0.0), (2.0, 150.0), (3.0, 600.0), (4.0, 2400.0)),
        "text": "Puffs in each flight.",
    },
    "puff_power": {
        "name": "Puff power", "unit": "m/s", "boost": "range_puff_mps", "opens": 4, "closed": 0.0,
        "tiers": ((4.0, 0.0), (6.0, 100.0), (8.0, 250.0), (10.0, 600.0), (12.0, 1500.0)),
        "text": "Speed that one puff adds along the flight.",
    },
    # Later rows (not built): long sling, self-sling, build slots and strengths.
}

# Fills: what is inside Boop. A switch, not a level. Opens at a wall (0 = open).
FILLS: dict[str, dict[str, Any]] = {
    "air": {"name": "Air", "mass": 1.0, "opens": 0},
    # Slice 2 (built, closed): not in the MVP until the body shows it (heavy, sloshing).
    "water": {"name": "Water", "mass": 1.6, "opens": 5},
    # Later rows (not built): helium x0.7, sand x2.5.
}

# Feats: key -> text, the measure of the run record, the value to reach, the prize ($).
# None in the MVP. Rows for later: first glide (glide_s 1), 3 skips (skips 3), a wall dive
# (wall_dive_mps 20), height, air time, speed.
FEATS: dict[str, dict[str, Any]] = {}

# What a skip is: a landing that sends Boop back up while it keeps moving forward.
SKIP_MIN_FORWARD_MPS = 6.0  # forward speed when it leaves the ground again
SKIP_MIN_AIR_S = 0.35  # time in the air after the landing
GLIDE_MIN_SPREAD = 0.8  # the spread that counts as a glide

# Force formula of the room (server/economy.py TUNING), here so that this module stays pure.
FORCE_PAY = {"base_dollars": 1.5, "force_ref_n": 1000.0, "force_exponent": 0.75}


# ---------------------------------------------------------------------------
# The kit
# ---------------------------------------------------------------------------


def wall_count() -> int:
    return len(WALLS)


def kit_open(key: str, walls_broken: int) -> bool:
    return int(KIT[key].get("opens", 0)) <= int(walls_broken)


def kit_top(key: str) -> int:
    return len(KIT[key]["tiers"]) - 1


def kit_value(key: str, level: int, walls_broken: int) -> float:
    row = KIT[key]
    if not kit_open(key, walls_broken):
        return float(row.get("closed", row["tiers"][0][0]))
    lv = max(0, min(kit_top(key), int(level)))
    return float(row["tiers"][lv][0])


def kit_price(key: str, level: int) -> float | None:
    """Price of the next level from ``level``; None at the top."""
    if level >= kit_top(key):
        return None
    return float(KIT[key]["tiers"][level + 1][1])


def fill_open(name: str, walls_broken: int) -> bool:
    return name in FILLS and int(FILLS[name]["opens"]) <= int(walls_broken)


def boosts(levels: Mapping[str, int], walls_broken: int, fill: str) -> dict[str, float]:
    """The physics of the kit, in real units, for the backend (``set_boosts``)."""
    out = {row["boost"]: kit_value(key, int(levels.get(key, 0)), walls_broken) for key, row in KIT.items()}
    out["range_walls"] = float(walls_broken)
    out["range_fill_mass"] = float(FILLS[fill]["mass"] if fill_open(fill, walls_broken) else 1.0)
    return out


def format_value(key: str, v: float) -> str:
    unit = KIT[key]["unit"]
    if unit == "%":
        return f"{round(v * 100):d} %"
    s = f"{v:g}"
    return f"{s} {unit}" if unit else s


# The kit that makes a wall hit harder. When the last run hit a wall that still stands, the card offers
# this kit first: a wider skin or a livelier lane does not make that hit harder (a wider skin even
# arrives slower), so it would not show on the next run (docs/MVP.md: each buy shows on the next run).
HIT_KIT = ("sling",)


def next_buys(
    levels: Mapping[str, int], walls_broken: int, money: float, pay_per_run: float, n: int = 2, *, blocked: bool = False
) -> list[dict[str, Any]]:
    """The next ``n`` buys, cheapest first: what the card offers (the first one is its one tap).

    ``blocked``: the last run hit a wall that still stands, so the kit of HIT_KIT comes first.
    """
    rows = []
    for key, row in KIT.items():
        if not kit_open(key, walls_broken):
            continue
        lv = int(levels.get(key, 0))
        price = kit_price(key, lv)
        if price is None:
            continue
        runs = 0 if money >= price else int(math.ceil((price - money) / max(0.01, pay_per_run)))
        rows.append(
            {
                "key": key,
                "name": row["name"],
                "level": lv + 1,
                "now": format_value(key, kit_value(key, lv, walls_broken)),
                "next": format_value(key, float(row["tiers"][lv + 1][0])),
                "price": price,
                "runs": runs,
                "text": row["text"],
            }
        )
    rows.sort(key=lambda r: (0 if blocked and r["key"] in HIT_KIT else 1, r["price"], r["key"]))
    return rows[:n]


# ---------------------------------------------------------------------------
# Pay
# ---------------------------------------------------------------------------


def zone_bounds() -> list[tuple[float, float]]:
    """(start, end) of each zone in meters; the last zone has no end."""
    edges = [0.0] + [float(w["at_m"]) for w in WALLS]
    out = [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]
    out.append((edges[-1], math.inf))
    return out


def zone_rate(k: int) -> float:
    """$ a meter in zone ``k`` (1 = the first)."""
    return float(PAY["zone_rate"]) * float(PAY["zone_growth"]) ** (k - 1)


def wall_hit_dollars(force_n: float) -> float:
    if force_n < float(PAY["wall_hit_min_n"]):
        return 0.0
    f = FORCE_PAY
    return float(f["base_dollars"]) * (force_n / float(f["force_ref_n"])) ** float(f["force_exponent"])


@dataclass(slots=True)
class PayLine:
    kind: str  # "zone" | "wall_hit" | "wall_break" | "feat"
    key: str  # zone number, wall key or feat key
    text: str
    dollars: float
    value: float = 0.0  # meters, newtons


@dataclass(slots=True)
class RunPay:
    lines: list[PayLine] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(x.dollars for x in self.lines)


def run_pay(record: Mapping[str, Any], walls_broken_before: int, feats_done: frozenset[str] | set[str]) -> RunPay:
    """The pay of one run, line by line. ``record`` is the Range's run record.

    record["measures"]: distance_m, skips, glide_s, wall_dive_mps ...
    record["walls"]: [{"wall": number (1 = the first), "force_n": peak, "broke": bool}, ...]
    Terms: meters by zone, one hit pay for each wall hit, the prize of a first
    break, the prize of a first feat. No multiplier.
    """
    out = RunPay()
    meas = record.get("measures", {})
    dist = max(0.0, float(meas.get("distance_m", 0.0)))
    for k, (a, b) in enumerate(zone_bounds(), start=1):
        m = max(0.0, min(dist, b) - a)
        if m <= 0.0:
            break
        out.lines.append(PayLine("zone", str(k), f"Zone {k}: {m:.1f} m x ${zone_rate(k):.2f}", m * zone_rate(k), m))
    for hit in record.get("walls", []):
        n = int(hit.get("wall", 0))
        if not 1 <= n <= len(WALLS):
            continue
        w = WALLS[n - 1]
        f = float(hit.get("force_n", 0.0))
        d = wall_hit_dollars(f)
        out.lines.append(PayLine("wall_hit", w["key"], f"{w['name']}: hit {f / 1000.0:.2f} kN of {w['need_n'] / 1000.0:.2f}", d, f))
        if hit.get("broke") and n > walls_broken_before:
            out.lines.append(PayLine("wall_break", w["key"], f"{w['name']} broken!", float(w["prize"]), f))
    for key, feat in FEATS.items():
        if key in feats_done:
            continue
        v = meas.get(feat["measure"])
        if isinstance(v, (int, float)) and float(v) >= float(feat["at"]):
            out.lines.append(PayLine("feat", key, str(feat["text"]), float(feat["prize"]), float(v)))
    return out


# ---------------------------------------------------------------------------
# The player's progress (kept in the economy's save)
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RangeProgress:
    levels: dict[str, int] = field(default_factory=dict)
    walls: int = 0  # walls broken (in order: a wall stops Boop until it breaks)
    wall_best: dict[str, float] = field(default_factory=dict)  # the best hit on each wall (N)
    feats: set[str] = field(default_factory=set)
    fill: str = "air"
    runs: int = 0  # every run that pays (a run under 2 m is no run)
    best_m: float = 0.0
    last_pay: float = 0.0  # the pay of the last run (the strip's "about N runs")
    blocked: bool = False  # the last run hit the wall that still stands (not saved)

    def level(self, key: str) -> int:
        return int(self.levels.get(key, 0))

    def boosts(self) -> dict[str, float]:
        return boosts(self.levels, self.walls, self.fill)

    def settle(self, record: Mapping[str, Any]) -> RunPay:
        """Pay one run and keep what it changed (records, breaks, feats, free levels)."""
        pay = run_pay(record, self.walls, self.feats)
        self.runs += 1
        self.best_m = max(self.best_m, float(record.get("measures", {}).get("distance_m", 0.0)))
        for hit in record.get("walls", []):
            n = int(hit.get("wall", 0))
            if not 1 <= n <= len(WALLS):
                continue
            key = WALLS[n - 1]["key"]
            self.wall_best[key] = max(self.wall_best.get(key, 0.0), float(hit.get("force_n", 0.0)))
            if hit.get("broke") and n == self.walls + 1:
                self.walls = n
                for k, row in KIT.items():
                    lv = row.get("free", {}).get(n)
                    if lv is not None:
                        self.levels[k] = max(self.level(k), int(lv))
        for line in pay.lines:
            if line.kind == "feat":
                self.feats.add(line.key)
        self.last_pay = pay.total
        self.blocked = any(int(h.get("wall", 0)) == self.walls + 1 for h in record.get("walls", []))
        return pay

    def next_buys(self, money: float, n: int = 2) -> list[dict[str, Any]]:
        """The card's next buys for the wallet now (the first one is its one tap)."""
        return next_buys(self.levels, self.walls, money, max(1.0, self.last_pay), n, blocked=self.blocked)

    def can_buy(self, key: str) -> bool:
        return key in KIT and kit_open(key, self.walls) and kit_price(key, self.level(key)) is not None

    def to_json(self) -> dict[str, Any]:
        return {
            "levels": {k: int(v) for k, v in sorted(self.levels.items()) if v > 0},
            "walls": int(self.walls),
            "wall_best": {k: round(float(v), 1) for k, v in sorted(self.wall_best.items())},
            "feats": sorted(self.feats),
            "fill": self.fill,
            "runs": int(self.runs),
            "best_m": round(self.best_m, 3),
        }

    @staticmethod
    def from_json(obj: Any) -> RangeProgress:
        p = RangeProgress()
        if not isinstance(obj, dict):
            return p

        def whole(v: Any, hi: int) -> int:
            return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else 0

        lv = obj.get("levels")
        if isinstance(lv, dict):
            p.levels = {k: whole(v, kit_top(k)) for k, v in lv.items() if k in KIT}
        p.walls = whole(obj.get("walls"), len(WALLS))
        wb = obj.get("wall_best")
        if isinstance(wb, dict):
            p.wall_best = {
                k: float(v) for k, v in wb.items()
                if isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0
            }
        fe = obj.get("feats")
        if isinstance(fe, list):
            p.feats = {f for f in fe if f in FEATS}
        fill = obj.get("fill")
        p.fill = fill if isinstance(fill, str) and fill in FILLS else "air"
        p.runs = whole(obj.get("runs"), 10**9)
        bm = obj.get("best_m")
        p.best_m = float(bm) if isinstance(bm, (int, float)) and not isinstance(bm, bool) and math.isfinite(bm) and bm >= 0 else 0.0
        return p

    @staticmethod
    def merge(a: RangeProgress, b: RangeProgress) -> RangeProgress:
        """Join two saves: nothing bought or broken is lost."""
        out = RangeProgress()
        for k in set(a.levels) | set(b.levels):
            out.levels[k] = max(a.level(k), b.level(k))
        out.walls = max(a.walls, b.walls)
        for k in set(a.wall_best) | set(b.wall_best):
            out.wall_best[k] = max(a.wall_best.get(k, 0.0), b.wall_best.get(k, 0.0))
        out.feats = set(a.feats) | set(b.feats)
        out.fill = b.fill
        out.runs = a.runs + b.runs
        out.best_m = max(a.best_m, b.best_m)
        return out

    def payload(self, money: float) -> dict[str, Any]:
        """``SCENE.economy.range``: the kit, the walls, the strip of the next two buys."""
        kit = []
        for key, row in KIT.items():
            lv = self.level(key)
            kit.append(
                {
                    "key": key,
                    "name": row["name"],
                    "open": kit_open(key, self.walls),
                    "opens_at": int(row.get("opens", 0)),
                    "level": lv,
                    "top": kit_top(key),
                    "now": format_value(key, kit_value(key, lv, self.walls)),
                    "price": kit_price(key, lv),
                    "text": row["text"],
                }
            )
        walls = [
            {
                "key": w["key"],
                "name": w["name"],
                "at_m": w["at_m"],
                "need_n": w["need_n"],
                "best_n": round(self.wall_best.get(w["key"], 0.0), 1),
                "broken": i < self.walls,
                "prize": w["prize"],
                "gives": w["gives"],
                "hint": w["hint"],
            }
            for i, w in enumerate(WALLS)
        ]
        return {
            "kit": kit,
            "walls": walls,
            "walls_broken": self.walls,
            "fills": [{"key": k, "name": f["name"], "mass": f["mass"], "open": fill_open(k, self.walls)} for k, f in FILLS.items()],
            "fill": self.fill,
            "feats": [{"key": k, "text": f["text"], "prize": f["prize"], "done": k in self.feats} for k, f in FEATS.items()],
            "runs": self.runs,
            "best_m": round(self.best_m, 3),
            "next": self.next_buys(money),
            "zones": [{"from_m": a, "to_m": (None if math.isinf(b) else b), "rate": round(zone_rate(k), 4)} for k, (a, b) in enumerate(zone_bounds(), start=1)],
        }
