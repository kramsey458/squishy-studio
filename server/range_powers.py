"""The powers of a run (docs/RANGE.md section 15, "Runs with picks").

A run is a chain of short challenges (server/range_run.py). After each clear the player takes one
of three powers. A power changes Boop's real body or the real rules of his world, and the powers
stack. Pure data and pure sums here: no I/O, no clock, no randomness.

The interface (one home for each effect):

- ``POWERS``: one row for each power: its id, its name, its few words, the word that it gives to the
  run's name, and what it does (``fx``, a dict of the fields of ``Fx``).
- ``fx_of(ids)``: the sum of the powers of a run, as one ``Fx``. ``server/range_world.py`` reads it
  through small hooks:

  - the body: ``air`` (Body 2's breath: his size, his gas spring and his lift, server/body2_air.py),
    ``mass`` (his mass: the launcher's spring gives a heavy body less speed, the air moves it less,
    and its hits carry more momentum), ``params`` (the material's numbers that the solver reads:
    bounce, grip, stiffness, joints), ``limit`` and ``tear`` (what each part can take), ``paint``
    (frost or glue on his skin, Body 2's vertex marks);
  - the world: ``lift_g`` (a pull up or down in flight, a part of gravity), ``wind`` (the air of the
    Range moves at this speed along the track), ``magnet`` (a pull to metal pieces);
  - the hooks of a flight: ``pogo`` (a kick up at each landing), ``apex_kick`` (one push at the top
    of his first arc), ``sticky`` (his skin holds what it touches), ``grow_air`` and ``grow_mass``
    (each goal that he breaks makes him bigger and heavier);
  - the poses that he has: ``lend`` (a power may give a pose for the run) and the changes of a pose
    (``ball_bounce``, ``brace_k``, ``lung_k``);
  - the rules of the run: ``tries`` (more tries at each challenge), ``launch`` (the launcher's speed).

A new power is a new row. A new kind of effect is a new field of ``Fx`` and one hook.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from . import range_levels as rl

# The parts of Boop (range_levels.PARTS) by group, for the limits
CORE = ("head", "torso", "pelvis")
LIMBS = ("arm_l", "arm_r", "leg_l", "leg_r")
ALL_PARTS = rl.PARTS

# Body 2's air: the breath's own limits (server/body2.py AIR_MIN, AIR_MAX)
AIR_LO = 0.45
AIR_HI = 2.0
MASS_LO = 0.4
MASS_HI = 4.0


@dataclass
class Fx:
    """The sum of a run's powers. The defaults change nothing (a run with no power is the Range)."""

    air: float = 1.0  # Body 2's air with no key: his size and his gas (1: his own)
    mass: float = 1.0  # his mass, a factor
    launch: float = 1.0  # the launcher's speed at a full pull, a factor (before the mass)
    limit: dict[str, float] = field(default_factory=dict)  # part -> factor on its crush limit
    tear: dict[str, float] = field(default_factory=dict)  # limb -> factor on its tear limit
    params: dict[str, tuple[str, float]] = field(default_factory=dict)  # material number -> (op, value)
    paint: dict[str, float] = field(default_factory=dict)  # "frost" or "glue" -> 0..1 on his skin
    lift_g: float = 0.0  # a pull up in flight (a part of gravity; below 0: down)
    wind: float = 0.0  # the air's speed along the track (m/s)
    magnet: float = 0.0  # the pull to a metal piece at 1 m (m/s^2)
    pogo: tuple[float, ...] = ()  # the kick up at the 1st, 2nd... landing of a flight (m/s)
    apex_kick: float = 0.0  # a push at the top of his first arc (m/s)
    sticky: float = 0.0  # the rate at which a touch stops him (1/s)
    grow_air: float = 0.0  # air that he gains with each goal that he breaks
    grow_mass: float = 0.0  # mass that he gains with each goal that he breaks (a factor step)
    glide: int = 0  # the wings that act on each stage (server/range_flight.py GLIDE_TIERS)
    lend: set[str] = field(default_factory=set)  # poses that the run lends ("pose_ball"...)
    ball_bounce: float = 0.0  # the bounce of a held ball (0: the material's own)
    brace_k: float = 1.0  # the brace's smash, a factor on its extra (BRACE_SMASH 2 -> 1 + (2-1) k)
    lung_k: float = 1.0  # the balloon's lung lasts this many times longer
    tries: int = 0  # more tries at each challenge
    # The powers of his track (server/track_picks.py): they act on his machine and his breakables
    rush: float = 0.0  # each block that he smashes pushes him on by this (m/s)
    echo: int = 0  # each piece's throw comes again at his next landings (this many)
    overdrive: float = 1.0  # his pieces act this many times harder
    pinball: float = 0.0  # each piece acts this share harder for each piece before it in a flight
    homing: float = 0.0  # the pull to the next piece of his machine ahead (m/s^2)
    blast_k: float = 1.0  # his blast barrels throw him this many times harder
    quake: float = 0.0  # a hard landing breaks the blocks round him (a factor on its reach)
    kaboom: float = 0.0  # his first smash in a flight blows up: it throws him on at this speed (m/s)

    def to_json(self) -> dict[str, Any]:
        return {
            "air": round(self.air, 3),
            "mass": round(self.mass, 3),
            "launch": round(self.launch, 3),
            "lift_g": round(self.lift_g, 3),
            "wind": round(self.wind, 2),
            "tries": int(self.tries),
            "glide": int(self.glide),
            "lend": sorted(self.lend),
            "overdrive": round(self.overdrive, 3),
            "blast_k": round(self.blast_k, 3),
        }


def _all(k: float) -> dict[str, float]:
    return {p: k for p in ALL_PARTS}


# One row for each power. ``fx``: the changes, added to Fx in fx_of (a number field adds its value,
# except mass, launch, limit and tear, which multiply; params set or scale a material number).
# ``words``: four words or fewer, the card's line. ``adj``: the run's name ("the Sticky Giant run").
# ``tags``: what it helps and what it costs ("break", "reach", "far", "tough"; "-break" costs a break).
# ``look``: the mark on his body (client/src/run_marks.js draws it).
POWERS: tuple[dict[str, Any], ...] = (
    {
        "id": "puffed", "name": "Puffed", "words": "Bigger, a bit floaty", "adj": "Puffy",
        "fx": {"air": 0.4}, "tags": ["reach", "far", "-break"], "look": "puff",
    },
    {
        "id": "helium", "name": "Helium", "words": "Floats like a balloon", "adj": "Floating",
        "fx": {"air": 0.8}, "tags": ["far", "-reach"], "look": "balloon",
    },
    {
        "id": "pancake", "name": "Pancake", "words": "Flat, slides, no bounce", "adj": "Flat",
        "fx": {"air": -0.42}, "tags": ["far", "tough", "-reach"], "look": "flat",
    },
    {
        "id": "lead", "name": "Lead", "words": "Heavy: slow, hits hard", "adj": "Lead",
        "fx": {"mass": 2.0}, "tags": ["break", "-far"], "look": "weight",
    },
    {
        "id": "feather", "name": "Feather", "words": "Light: fast, soft hits", "adj": "Feather",
        "fx": {"mass": 0.6}, "tags": ["far", "reach", "-break"], "look": "feather",
    },
    {
        "id": "bouncy", "name": "Super Bounce", "words": "Bounces off everything", "adj": "Bouncy",
        "fx": {"params": {"restitution": ("max", 0.94), "splat_k": ("mul", 0.3)}}, "tags": ["far", "reach", "-tough"],
        "look": "spring",
    },
    {
        "id": "sticky", "name": "Sticky", "words": "Sticks where he lands", "adj": "Sticky",
        "fx": {"params": {"restitution": ("mul", 0.1), "friction": ("set", 2.4)}, "sticky": 9.0, "paint": {"glue": 0.85}},
        "tags": ["reach", "tough", "-far"], "look": "glue",
    },
    {
        "id": "icy", "name": "Ice Skin", "words": "Slides, never grips", "adj": "Icy",
        "fx": {"params": {"friction": ("set", 0.0)}, "paint": {"frost": 0.8}}, "tags": ["far", "-reach"], "look": "frost",
    },
    {
        "id": "wobbly", "name": "Wobbly", "words": "Soft and loose", "adj": "Wobbly",
        "fx": {"params": {"omega0": ("mul", 0.55), "joint_len": ("mul", 0.6), "ring_time": ("mul", 1.6)}, "limit": {"torso": 1.25, "pelvis": 1.25}},
        "tags": ["tough", "-break"], "look": "wobble",
    },
    {
        "id": "stiff", "name": "Hard Shell", "words": "Stiff as a board", "adj": "Stiff",
        "fx": {"params": {"omega0": ("mul", 1.6), "plastic_rate": ("set", 0.0), "splat_k": ("mul", 0.2), "joint_len": ("mul", 1.2)}, "limit": {"arm_l": 0.85, "arm_r": 0.85}},
        "tags": ["break", "far", "-tough"], "look": "shell",
    },
    {
        "id": "ironhead", "name": "Iron Head", "words": "His head takes anything", "adj": "Iron",
        "fx": {"limit": {"head": 3.0, "torso": 0.85, "pelvis": 0.85, "leg_l": 0.85, "leg_r": 0.85}}, "tags": ["break", "tough"],
        "look": "ironhead",
    },
    {
        "id": "stretchy", "name": "Stretchy", "words": "Limbs stretch, never tear", "adj": "Stretchy",
        "fx": {"tear": {p: 2.2 for p in LIMBS}, "limit": {p: 1.3 for p in LIMBS}, "params": {"joint_len": ("mul", 0.45)}},
        "tags": ["tough"], "look": "stripes",
    },
    {
        "id": "daredevil", "name": "Daredevil", "words": "Faster launch, frailer body", "adj": "Daredevil",
        "fx": {"launch": 1.25, "limit": _all(0.75)}, "tags": ["break", "far", "-tough"], "look": "flames",
    },
    {
        "id": "padded", "name": "Padded", "words": "Tougher but heavier", "adj": "Padded",
        "fx": {"limit": _all(1.5), "mass": 1.3}, "tags": ["tough", "-far"], "look": "pillow",
    },
    {
        "id": "pogo", "name": "Pogo", "words": "Landings kick him up", "adj": "Pogo",
        "fx": {"pogo": (3.5, 5.5, 7.5)}, "tags": ["far", "reach"], "look": "pogo",
    },
    {
        "id": "rocket", "name": "Second Wind", "words": "A push at the top", "adj": "Rocket",
        "fx": {"apex_kick": 7.0}, "tags": ["far", "reach", "break"], "look": "rocket",
    },
    {
        "id": "magnet", "name": "Magnet", "words": "Pulled to metal", "adj": "Magnetic",
        "fx": {"magnet": 40.0}, "tags": ["reach"], "look": "magnet",
    },
    {
        "id": "snowball", "name": "Snowball", "words": "Grows with each break", "adj": "Snowball",
        "fx": {"grow_air": 0.3, "grow_mass": 0.5}, "tags": ["break"], "look": "crown",
    },
    {
        "id": "moon", "name": "Moon Air", "words": "Low gravity", "adj": "Moon",
        "fx": {"lift_g": 0.45}, "tags": ["far", "reach", "-break"], "look": "planet",
    },
    {
        "id": "anvil", "name": "Anvil Boots", "words": "Falls fast, stays low", "adj": "Anvil",
        "fx": {"lift_g": -0.6, "limit": {"leg_l": 1.4, "leg_r": 1.4}}, "tags": ["break", "-far"], "look": "boots",
    },
    {
        "id": "wings", "name": "Web Wings", "words": "Glides when spread", "adj": "Winged",
        "fx": {"glide": 2, "lend": {"pose_spread"}}, "tags": ["far", "reach"], "look": "wings",
    },
    {
        "id": "tailwind", "name": "Tailwind", "words": "Wind at his back", "adj": "Windy",
        "fx": {"wind": 26.0}, "tags": ["far", "break"], "look": "pinwheel",
    },
    {
        "id": "superball", "name": "Super Ball", "words": "Ball pose bounces huge", "adj": "Superball",
        "fx": {"ball_bounce": 0.97, "lend": {"pose_ball"}}, "tags": ["far", "reach"], "look": "ballmark",
    },
    {
        "id": "ram", "name": "Battering Ram", "words": "Brace hits 3 times", "adj": "Ram",
        "fx": {"brace_k": 2.0, "lend": {"pose_brace"}}, "tags": ["break"], "look": "horns",
    },
    {
        "id": "lungs", "name": "Big Lungs", "words": "Balloon pose lasts", "adj": "Gasbag",
        "fx": {"lung_k": 3.0, "lend": {"pose_air"}}, "tags": ["reach", "far"], "look": "snorkel",
    },
    {
        "id": "spare", "name": "Spare Boop", "words": "One more try each", "adj": "Lucky",
        "fx": {"tries": 1}, "tags": ["tough"], "look": "halo",
    },
    # The powers of his track (server/track_picks.py): they act on his machine and what he smashes.
    # A run's stages have no machine, so these are not in a run's pool.
    {
        "id": "rush", "name": "Smash Rush", "words": "Each smash speeds him", "adj": "Rushing",
        "fx": {"rush": 1.5}, "tags": ["far", "break"], "look": "rush", "track": True,
    },
    {
        "id": "echo", "name": "Echo", "words": "Pieces throw him twice", "adj": "Echo",
        "fx": {"echo": 1}, "tags": ["far"], "look": "echo", "track": True,
    },
    {
        "id": "overdrive", "name": "Overdrive", "words": "His pieces hit harder", "adj": "Overdrive",
        "fx": {"overdrive": 1.3, "limit": _all(0.9)}, "tags": ["far", "-tough"], "look": "bolt", "track": True,
    },
    {
        "id": "pinball", "name": "Pinball", "words": "Each piece beats the last", "adj": "Pinball",
        "fx": {"pinball": 0.25}, "tags": ["far", "reach"], "look": "pinball", "track": True,
    },
    {
        "id": "homing", "name": "Homing", "words": "Pulled to his pieces", "adj": "Homing",
        "fx": {"homing": 30.0}, "tags": ["reach"], "look": "target", "track": True,
    },
    {
        "id": "bigboom", "name": "Big Boom", "words": "Barrels throw him farther", "adj": "Booming",
        "fx": {"blast_k": 1.8}, "tags": ["far", "break"], "look": "boom", "track": True,
    },
    {
        "id": "quake", "name": "Quake", "words": "Landings smash things", "adj": "Quaking",
        "fx": {"quake": 1.0, "limit": {"leg_l": 1.3, "leg_r": 1.3}}, "tags": ["break"], "look": "quake", "track": True,
    },
    {
        "id": "kaboom", "name": "Kaboom", "words": "His first smash explodes", "adj": "Explosive",
        "fx": {"kaboom": 14.0}, "tags": ["break", "far"], "look": "bomb", "track": True,
    },
)
POWER = {p["id"]: p for p in POWERS}

# The powers of a first run. The rest come one or two at a time, in this order, as runs go on
# (server/range_run.py UNLOCK_EVERY).
START_POOL: tuple[str, ...] = (
    "puffed", "helium", "pancake", "lead", "feather", "bouncy", "sticky", "icy", "pogo", "daredevil",
    "padded", "ironhead", "rocket", "tailwind",
)
UNLOCK_ORDER: tuple[str, ...] = (
    "snowball", "moon", "stretchy", "wings", "magnet", "anvil", "superball", "wobbly", "ram", "stiff",
    "lungs", "spare",
)

# Pairs that do together what neither does alone. Each is real physics of the two powers; the name
# shows in the run's bar and in its name when he has both. ``fx``: a small extra of the pair.
COMBOS: tuple[dict[str, Any], ...] = (
    {"a": "pancake", "b": "icy", "name": "Hockey Puck", "words": "Skims for ever", "fx": {}},
    {"a": "bouncy", "b": "pogo", "name": "Superball", "words": "Each bounce grows", "fx": {"pogo": (1.5, 2.5, 3.5, 4.5)}},
    {"a": "snowball", "b": "lead", "name": "Wrecking Ball", "words": "Heavier at each break", "fx": {}},
    {"a": "helium", "b": "tailwind", "name": "Kite", "words": "Rides the wind", "fx": {"wind": 16.0}},
    {"a": "moon", "b": "wings", "name": "Moon Glider", "words": "Glides for ever", "fx": {}},
    {"a": "helium", "b": "lead", "name": "Blimp", "words": "Heavy and floating", "fx": {}},
    {"a": "ironhead", "b": "ram", "name": "Drill", "words": "Head first through all", "fx": {}},
    {"a": "sticky", "b": "rocket", "name": "Grapple", "words": "Push, then grab", "fx": {}},
    # The pairs of his track's powers (server/track_picks.py)
    {"a": "echo", "b": "pinball", "name": "Pinball Wizard", "words": "Each echo grows", "fx": {"pinball": 0.15, "echo": 1}},
    {"a": "rush", "b": "snowball", "name": "Avalanche", "words": "Bigger, faster each smash", "fx": {"rush": 1.0}},
    {"a": "homing", "b": "rocket", "name": "Heat Seeker", "words": "Locks onto his pieces", "fx": {"homing": 20.0}},
    {"a": "quake", "b": "anvil", "name": "Meteor", "words": "Lands like a bomb", "fx": {"quake": 1.0}},
    {"a": "kaboom", "b": "bigboom", "name": "Fireworks", "words": "Blasts on blasts", "fx": {"blast_k": 1.3, "kaboom": 6.0}},
    {"a": "overdrive", "b": "daredevil", "name": "Redline", "words": "Everything flat out", "fx": {"overdrive": 1.15}},
    {"a": "rush", "b": "lead", "name": "Freight Train", "words": "Heavy and never stops", "fx": {"rush": 0.8}},
)

# The ops on a material number (params): "set" a value, "mul" by a factor, "max"/"min" with a value
_OPS = ("set", "mul", "max", "min")


def combos_of(ids: Iterable[str]) -> list[dict[str, Any]]:
    """The pairs that a run has (each both of its powers)."""
    have = set(ids)
    return [c for c in COMBOS if c["a"] in have and c["b"] in have]


def _add(fx: Fx, d: dict[str, Any]) -> None:
    for k, v in d.items():
        if k == "air":
            fx.air += float(v)
        elif k in ("mass", "launch", "overdrive", "blast_k"):
            setattr(fx, k, getattr(fx, k) * float(v))
        elif k in ("limit", "tear"):
            tab = getattr(fx, k)
            for p, f in v.items():
                tab[p] = tab.get(p, 1.0) * float(f)
        elif k == "params":
            for name, (op, val) in v.items():
                old = fx.params.get(name)
                if old is None or op == "set":
                    fx.params[name] = (op, float(val))
                elif old[0] == "mul" and op == "mul":
                    fx.params[name] = ("mul", old[1] * float(val))
                else:
                    fx.params[name] = (op, float(val))  # the newer power's rule wins
        elif k == "paint":
            for ch, a in v.items():
                fx.paint[ch] = max(fx.paint.get(ch, 0.0), float(a))
        elif k == "pogo":
            # Two pogo sources stack kick by kick
            a = list(fx.pogo)
            for i, kick in enumerate(v):
                if i < len(a):
                    a[i] += float(kick)
                else:
                    a.append(float(kick))
            fx.pogo = tuple(a)
        elif k == "lend":
            fx.lend |= set(v)
        elif k == "glide":
            fx.glide = max(fx.glide, int(v))
        elif k in ("brace_k", "lung_k"):
            setattr(fx, k, getattr(fx, k) * float(v))
        elif k == "ball_bounce":
            fx.ball_bounce = max(fx.ball_bounce, float(v))
        elif k in ("tries", "echo"):
            setattr(fx, k, getattr(fx, k) + int(v))
        else:
            setattr(fx, k, getattr(fx, k) + float(v))


def fx_of(ids: Iterable[str], breaks: float = 0) -> Fx:
    """The sum of the powers ``ids`` (unknown ids are skipped). ``breaks``: the goals that he broke
    in this flight (the Snowball's growth)."""
    ids = [i for i in ids if i in POWER]
    fx = Fx()
    for i in ids:
        _add(fx, POWER[i]["fx"])
    for c in combos_of(ids):
        _add(fx, c["fx"])
    if breaks > 0:
        fx.air += fx.grow_air * breaks
        fx.mass *= (1.0 + fx.grow_mass) ** breaks
    fx.air = max(AIR_LO, min(AIR_HI, fx.air))
    fx.mass = max(MASS_LO, min(MASS_HI, fx.mass))
    return fx


def apply_params(base: dict[str, float], fx: Fx) -> dict[str, float]:
    """The material's numbers with the powers' changes (a new dict; ``base`` stays)."""
    out = dict(base)
    for name, (op, val) in fx.params.items():
        if name not in out:
            continue
        v = float(out[name])
        if op == "set":
            v = val
        elif op == "mul":
            v = v * val
        elif op == "max":
            v = max(v, val)
        elif op == "min":
            v = min(v, val)
        out[name] = v
    return out


def card_json(pid: str) -> dict[str, Any]:
    """One power as the page shows it (the pick's card, the run's bar)."""
    p = POWER[pid]
    return {"id": pid, "name": p["name"], "words": p["words"], "look": p["look"], "tags": list(p["tags"])}


def run_name(ids: list[str]) -> str:
    """The run's name from its powers: a pair's name first, then the newest two words ("the Sticky
    Lead run"). No power: "a plain run"."""
    combos = combos_of(ids)
    if combos:
        rest = [POWER[i]["adj"] for i in ids if i not in (combos[-1]["a"], combos[-1]["b"])][-1:]
        return " ".join([*rest, combos[-1]["name"]])
    adj = [POWER[i]["adj"] for i in ids if i in POWER][-2:]
    return " ".join(adj) if adj else "Plain"
