"""The Range's progression (docs/RANGE.md sections 5 and 7): the kit, the clears, the pay.

Pure module. No I/O, no clock, no randomness. ``server/range_world.py`` reads the
kit in real units (``boosts``), ``server/range_wallet.py`` holds a ``RangeProgress`` in
the save, pays a run with ``settle`` and sells the kit with ``can_buy``.

1. ``KIT``: what money buys. Each row is a ladder of tiers with a value in real
   units and a price: the top speed of a launcher (m/s at a full pull) or the
   factor of a piece of gear on the limits of the parts that it covers.
2. ``run_pay``: every launch pays. A fail pays the stage's Test Pay rate times
   the share of the goal that it reached; a clear pays the Clear Prize.
3. ``RangeProgress``: the player's kit levels and clears (kept in the save), and the tier
   that the player wears of each row (the shop's equip; a buy wears the new tier).

All numbers are design values (dv) until ``tests/server/range_new_player.py``
measures a scripted player.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from . import range_far as rfar
from . import range_flight as rf
from . import range_goals as rg
from . import range_hit as rhit
from . import range_launch as rlaunch
from . import range_levels as rl
from . import toybox as tbx
from . import machine as mc
from . import track_picks as tpk

# ---------------------------------------------------------------------------
# Data. Change these, not the code.
# ---------------------------------------------------------------------------

# Gear factors (2026-12-07): Foam Pads x1.45, Spring Guards x2.1 and the Puffy Vest x1.43 hold the
# launch of the stage's cannon up to about 0.95 of a full charge, not the full charge: a full pull is
# always too hard (docs/RANGE.md section 5; the measures are in server/range_levels.py).
# Spring Guards x2.2 (was x2.1; Body 2 with no ring-out split, 2026-12-09, docs/worklog/opus-body-2.md):
#   his legs ring longer after the push and read up to 1.5 times the old crush at the top of the
#   cannon. x2.2 keeps the rule of a buy: with the Spring Guards the Super Coil is of use.
# Prices (the grin check, 2026-12-07): Hard Hat $15 (was 30), Foam Pads $55 (was 45) and Spring Guards
# $180 (was 190) put each buy 3 runs or fewer from the last one for the scripted new player
# (tests/server/range_proof.py; it had two gaps of 4 runs). The pay is as it was: the no-farm rule
# holds as before. Spring Guards $145 (was 180, the launcher decision, 2026-12-07): with stage 1
# clear from 0.60 the player reached stage 5 $5 short of it, a gap of 5 runs, and then 4 runs to
# Cannon 3 on stage 6. At $145 it comes before the Crash Helmet and each gap is 3 runs or fewer.
# Kit: key -> name, unit, the backend boost that it sets, its kind ("launcher" or "gear"), the parts
# that it covers (gear), tiers ((value, price $ or None), ...) from level 0, and the names of the tiers.
# A price of None is not for sale: the Spring Cannon's first tier comes free with the clear of
# stage FREE_CANNON_AT.
KIT: dict[str, dict[str, Any]] = {
    "sling": {
        "name": "Sling", "unit": "m/s", "boost": "range_sling_mps", "kind": "launcher",
        "tiers": ((18.0, 0.0), (22.0, 45.0), (26.0, 175.0), (rf.SLING_LONG_MPS, 450.0)),
        "tier_names": ("Sling", "Thick Band", "Giant Band", "Long Band"),
        "text": "A band and a pouch at his chest: high lobs. Pull too far and it hurts his chest.",
    },
    "cannon": {
        "name": "Spring Cannon", "unit": "m/s", "boost": "range_cannon_mps", "kind": "launcher",
        "tiers": ((0.0, 0.0), (18.0, None), (26.0, 115.0), (34.0, 375.0), (37.0, 495.0)),
        "tier_names": ("", "Spring Cannon", "Heavy Coil", "Super Coil", "Comet Coil"),
        "text": "A short hard stroke, head first and flat: fast, and hard on the hips.",
    },
    "helmet": {
        "dream": 3,
        "name": "Helmet", "unit": "x", "boost": "range_gear_head", "kind": "gear", "parts": ("head",),
        "tiers": ((1.0, 0.0), (1.6, 12.0), (2.4, 250.0), (3.2, 880.0)),
        "tier_names": ("", "Hard Hat", "Crash Helmet", "Dome Helmet"),
        "text": "The head takes a harder hit.",
    },
    "kneepads": {
        "dream": 3,
        "name": "Kneepads", "unit": "x", "boost": "range_gear_legs", "kind": "gear", "parts": ("leg_l", "leg_r"),
        "tiers": ((1.0, 0.0), (1.45, 60.0), (2.2, 290.0), (2.8, 900.0)),
        "tier_names": ("", "Foam Pads", "Spring Guards", "Piston Guards"),
        "text": "The legs take a harder landing and a harder stretch.",
    },
    "chestpad": {
        "dream": 3,
        "name": "Chest Pad", "unit": "x", "boost": "range_gear_body", "kind": "gear", "parts": ("torso", "pelvis"),
        "tiers": ((1.0, 0.0), (1.43, 125.0), (2.4, 345.0), (3.2, 950.0)),
        "tier_names": ("", "Puffy Vest", "Stunt Armor", "Shell Armor"),
        "text": "The chest takes a harder hit and a harder launch.",
    },
    # Flight gear (2026-12-08): the wings of server/range_flight.py GLIDE_TIERS, by their tier. They
    # open on the long courses only (the Brick Viaduct and the Open Field): the six short stages
    # keep the flight that their windows were measured with (server/range_world.py set_kit).
    "glide": {
        "name": "Glide Suit", "unit": "", "boost": "range_glide", "kind": "flight",
        "tiers": ((0.0, 0.0), (1.0, 355.0), (2.0, 480.0), (3.0, 620.0)),
        "tier_names": tuple(str(g["name"]) for g in rf.GLIDE_TIERS),
        "text": "Wings for the spread on the Brick Viaduct and on Your Track. More lift, less drag, and a nose that turns faster.",
        "lines": (
            "Arms and legs only: a short glide.",
            "Paper wings: twice the wing, and a quicker nose. He glides about twice as far.",
            "A full wing: three times the wing. Long swoops, a late stall, and climbs on each fan.",
            "A long thin wing. It holds its height the longest, and it turns the fastest.",
        ),
    },
    # The Far Field's machines (2026-12-09, server/range_far.py RAIL_GAIN): a rail after the launcher
    # that takes his whole body on to a multiple of the launch speed. It acts on the Far Field only.
    # The launcher's own push is as before, so the gauge's zones stay true.
    "rail": {
        "name": "Launch Rail", "unit": "", "boost": "range_rail", "kind": "flight",
        "tiers": ((0.0, 0.0), (1.0, 240.0), (2.0, 420.0), (3.0, 640.0)),
        "tier_names": ("No rail", "Hop Rail", "Zip Rail", "Sky Rail"),
        "text": "A ramp after the launcher on Your Track: it carries him up and on, much faster, with no harder push.",
        "lines": (
            "The launcher alone.",
            "A short rail of 120 m along your aim: he leaves it 1.4 times as fast, up into the wind.",
            "A rail of 240 m along your aim: he leaves it 2.4 times as fast. Aim up.",
            "A rail of 420 m into the sky: he leaves it 2.6 times as fast, up where the wind blows.",
        ),
    },
    # The booster (2026-12-10, the flight you steer: server/range_pilot.py BOOSTER_TIERS). A rocket on
    # his back on the Far Field: it burns while F or the Right arrow is held, and its fuel empties.
    # The push goes along his body, so his pitch aims it. Each tier has more fuel and more push.
    "booster": {
        "name": "Booster", "unit": "", "boost": "range_booster", "kind": "flight",
        "tiers": ((0.0, 0.0), (1.0, 150.0), (2.0, 400.0), (3.0, 600.0)),
        "tier_names": ("No booster", "Pocket Rocket", "Twin Rocket", "Comet Rocket"),
        "text": "A rocket on his back on Your Track. Hold F to burn. Point his nose where you want to go.",
        "lines": (
            "No booster.",
            "Two seconds of burn. Nose up and burn: he climbs into the wind.",
            "Three and a half seconds of burn, and a harder push.",
            "Six seconds of burn, and the hardest push.",
        ),
    },
    # The poses (2026-12-09, the owner: "the skill is the choice", and the poses are unlocks). A new
    # player has the pull and the aim, and nothing else. Each pose is one buy and one key ("hold").
    # They come one at a time: a pose is for sale when the stage that teaches the pose before it is
    # cleared ("after"; "" is for sale from the start). The stage that teaches a pose opens when
    # the player owns the pose (server/range_flight.py "needs"). The play room has each pose from
    # the start (server/range_world.py pose_ok).
    # The prices (tests/server/test_range_economy.py): the Spread is the first buy of a new player,
    # after one or two runs. Each later pose costs two times the one before it, or more. The prices
    # and the pay of the stages that teach (server/range_flight.py) keep each rule of the economy
    # with the poses on each player's way.
    "pose_spread": {
        "name": "Spread", "unit": "", "boost": "range_pose_spread", "kind": "pose", "hold": "Space", "after": "",
        "tiers": ((0.0, 0.0), (1.0, 8.0)), "tier_names": ("", "Spread"),
        "text": "Hold Space in flight: he spreads flat. The air carries him, and a fan lifts him.",
        "lines": ("", "Hold Space in flight: he spreads flat. The air carries him, and a fan lifts him."),
    },
    "pose_ball": {
        "name": "Ball", "unit": "", "boost": "range_pose_ball", "kind": "pose", "hold": "A", "after": "updraft",
        "tiers": ((0.0, 0.0), (1.0, 50.0)), "tier_names": ("", "Ball"),
        "text": "Hold A in flight: he is a ball. He bounces off each thing that he hits.",
        "lines": ("", "Hold A in flight: he is a ball. He bounces off each thing that he hits."),
    },
    "pose_brace": {
        "name": "Brace", "unit": "", "boost": "range_pose_brace", "kind": "pose", "hold": "S", "after": "wallkick",
        "tiers": ((0.0, 0.0), (1.0, 120.0)), "tier_names": ("", "Brace"),
        "text": "Hold S in flight: he is stiff. He smashes hard and does not bounce. His head takes the hit.",
        "lines": ("", "Hold S in flight: he is stiff. He smashes hard and does not bounce. His head takes the hit."),
    },
    "pose_air": {
        "name": "Balloon", "unit": "", "boost": "range_pose_air", "kind": "pose", "hold": "D", "after": "gong",
        "tiers": ((0.0, 0.0), (1.0, 240.0)), "tier_names": ("", "Balloon"),
        "text": "Hold D in flight: he puffs up and floats while his breath holds.",
        "lines": ("", "Hold D in flight: he puffs up and floats while his breath holds."),
    },
}
POSES: tuple[str, ...] = tuple(k for k, r in KIT.items() if r["kind"] == "pose")
# "dream": the first tier of a row that is a dream item (each tier above it is one too). A dream
# item is a far goal: 6 to 8 runs of saving at the end of the track. The Comet Coil and the Comet
# Wing (2026-12-08) are the top of the launch and of the glide: the kit for the far end of the
# Open Field. The body gear stops at its third tier: that tier takes the hardest launch that the
# body can take (docs/worklog/prog.md, part 3), so a fourth would show nothing in the next run. Each other tier takes 5 runs or less (tests/server/test_range_economy.py).
# Boosts that no row sets yet stay at these values (a later row: elbow pads, range_gear_arms).
FIXED_BOOSTS: dict[str, float] = {"range_gear_arms": 1.0}
# The clear of this stage (1-based) gives the Spring Cannon's first tier.
FREE_CANNON_AT = 2
# The launcher pick shows from this stage (1-based), the material swatches from this one.
LAUNCHER_PICK_FROM = 3
MATERIAL_FROM = 5

# Pay rules (docs/RANGE.md section 7)
# A failed run that left the launcher pays at least this share. RANGE.md section 7 gives 0.25, but its
# rule "a failed try on the newest stage always pays more than a repeat of an old one" then fails on
# every stage (stage 2: 0.25 x $16 = $4 < $5, the repeat of stage 1). 0.4 keeps the rule on all six.
SHARE_MIN = 0.4
VOID_RUN_M = 2.0  # a run shorter than this pays nothing
REPEAT_FAIL_SHARE = 0.5  # a failed run on a cleared stage pays this part of its repeat prize

# Fills: what is inside Boop. Slice 1 has air only.
FILLS: dict[str, dict[str, Any]] = {
    "air": {"name": "Air", "mass": 1.0, "opens": 0},
}

# The kit that answers a run that failed for each reason (the run card offers it first). A weak run's
# answer is the launcher that it used ("weak_sling", "weak_cannon").
ANSWER: dict[str, tuple[str, ...]] = {
    "weak": ("sling", "cannon"),
    "weak_viaduct": ("glide", "cannon"),  # a weak run on the Viaduct: wings first (no wings: the pier stops him)
    "weak_greenhouse": (),  # a weak run on the Greenhouse: its answer is a toy in the right place, not kit
    "far": ("glide", "cannon"),  # a whole flight on the Open Field: what flies farther
    "weak_sling": ("sling",),
    "weak_cannon": ("cannon",),
    "head": ("helmet",),
    "torso": ("chestpad",),
    "pelvis": ("chestpad",),
    "leg_l": ("kneepads",),
    "leg_r": ("kneepads",),
    "arm_l": (),
    "arm_r": (),
}


# ---------------------------------------------------------------------------
# The kit
# ---------------------------------------------------------------------------


def kit_top(key: str) -> int:
    return len(KIT[key]["tiers"]) - 1


def kit_value(key: str, level: int) -> float:
    lv = max(0, min(kit_top(key), int(level)))
    return float(KIT[key]["tiers"][lv][0])


def kit_price(key: str, level: int) -> float | None:
    """Price of the next level from ``level``; None at the top or when it is not for sale."""
    if level >= kit_top(key):
        return None
    p = KIT[key]["tiers"][level + 1][1]
    return None if p is None else float(p)


def tier_name(key: str, level: int) -> str:
    names = KIT[key].get("tier_names", ())
    lv = max(0, min(kit_top(key), int(level)))
    return str(names[lv]) if lv < len(names) else ""


def fill_open(name: str, _cleared: int = 0) -> bool:
    return name in FILLS


def kit_levels(levels: Mapping[str, int], cleared: int) -> dict[str, int]:
    """The levels of the kit, with the free Spring Cannon once its stage is cleared."""
    out = {key: max(0, min(kit_top(key), int(levels.get(key, 0)))) for key in KIT}
    if cleared >= FREE_CANNON_AT:
        out["cannon"] = max(1, out["cannon"])
    return out


def wear_min(key: str) -> int:
    """The lowest tier that the player can wear: a launcher's first real tier (the Sling's tier 0,
    the Spring Cannon's tier 1), gear's none (tier 0: taken off)."""
    tiers = KIT[key]["tiers"]
    if KIT[key]["kind"] == "launcher":
        return next((i for i, (v, _p) in enumerate(tiers) if float(v) > 0.0), 0)
    if KIT[key]["kind"] == "pose":
        return 1  # a pose that he owns stays his: there is nothing to take off
    return 0


def worn_levels(levels: Mapping[str, int], worn: Mapping[str, int], cleared: int) -> dict[str, int]:
    """The tier worn of each row: the owned tier (kit_levels), or a lower owned one that the player
    chose (``worn``; never under wear_min while the row is owned)."""
    own = kit_levels(levels, cleared)
    out = {}
    for key, lv in own.items():
        w = worn.get(key)
        if isinstance(w, int) and not isinstance(w, bool) and lv >= wear_min(key):
            lv = max(wear_min(key), min(lv, w))
        out[key] = lv
    return out


def boosts(levels: Mapping[str, int], cleared: int) -> dict[str, float]:
    """The physics of the kit, in real units, for the backend (``set_boosts``)."""
    lv = kit_levels(levels, cleared)
    out = {row["boost"]: kit_value(key, lv[key]) for key, row in KIT.items()}
    out.update(FIXED_BOOSTS)
    out["range_open"] = float(min(rl.level_count(), int(cleared) + 1))
    return out


def format_value(key: str, v: float) -> str:
    row = KIT[key]
    if row["kind"] == "pose":
        return "yes" if v >= 0.5 else "none"
    if row["kind"] == "flight":
        names = row.get("tier_names", ())
        return str(names[int(round(v))]) if 0 <= int(round(v)) < len(names) else "none"
    if row["kind"] == "gear":
        return "none" if v <= 1.0 else f"x{v:g}"
    if v <= 0.0:
        return "none"
    return f"{v:g} {row['unit']}"


# A launcher tier is held back by a gear when two things are true (server/range_launch.py):
# - the fastest launch that leaves him whole does not grow by this factor with the tier: the tier
#   only moves the hurt zone down the pull, and no launch is faster.
# - the pull that he used last is in the hurt zone of the tier: the pull that worked knocks him out.
# The card and the shop then put the gear first that lets him use the tier (2026-12-08, the
# play-through: the Super Coil before the Stunt Armor made the player worse). A tier that gives a
# faster whole launch, or more speed at his own pull, stays an offer: the gauge shows its zone.
USE_GAIN = 1.05


def gear_factors(levels: Mapping[str, int]) -> dict[str, float]:
    """The factor of each gear of a kit: {"head", "body", "legs"} (the names of range_launch)."""
    return {
        str(row["boost"]).removeprefix("range_gear_"): kit_value(key, int(levels.get(key, 0)))
        for key, row in KIT.items()
        if row["kind"] == "gear"
    }


def _gear_of_part(part: str) -> str:
    """The kit row that covers a part ("" for a part with no gear)."""
    return next((k for k, row in KIT.items() if row["kind"] == "gear" and part in row.get("parts", ())), "")


def launcher_use(levels: Mapping[str, int], key: str, last: Mapping[str, float] | None = None) -> dict[str, Any] | None:
    """What the next tier of a launcher gives him with the gear of ``levels``.

    ``last``: his last launch with this launcher, {"pull", "angle_deg"} (None: not known, and the
    rule takes a pull at the edge of his zone now). Returns {"safe_now", "safe_next": the fastest
    launch that leaves him whole at each aim, now and with the tier (m/s), "grows": the fastest
    whole launch grows by USE_GAIN at the usual aim, "pull_hurt": his last pull is in the tier's
    hurt zone, "use": the tier is of use now (it grows, or his pull stays whole), "held": the gear
    that holds it back ("" when it is of use, or when no gear for sale covers the part that gives
    out)}. None: the launcher has no next tier for sale, or the launch load is not measured.
    """
    row = KIT.get(key)
    lv = int(levels.get(key, 0))
    if row is None or row["kind"] != "launcher" or kit_price(key, lv) is None:
        return None
    gear = gear_factors(levels)
    v_now = kit_value(key, lv)
    v_next = float(row["tiers"][lv + 1][0])
    zone = rlaunch.launch_zone(key, v_next, gear)
    if zone is None:
        return None
    now = rlaunch.launch_zone(key, v_now, gear) if v_now > 0.0 else None
    if now is None and v_now > 0.0:
        return None
    safe_now = float(now["safe_mps"]) if now else 0.0
    # The gain at each measured aim, and the one in the middle: the usual aim
    gains = sorted(
        (h1 * v_next) / max(1e-6, h0 * v_now) for (_a0, _r0, h0), (_a1, _r1, h1) in zip(now["angles"], zone["angles"])
    ) if now else [math.inf]
    grows = gains[len(gains) // 2] >= USE_GAIN
    pull = float(last["pull"]) if last and last.get("pull") else None
    if pull is None:
        pull_hurt = True
    else:
        at = rlaunch.launch_zone(key, v_next, gear, angle_deg=float(last.get("angle_deg", 0.0)))
        pull_hurt = float(at["hurt"]) < 1.0 and pull >= float(at["hurt"])
    use = grows or not pull_hurt
    held = ""
    if not use:
        g = _gear_of_part(str(zone["part"]))
        if g and kit_price(g, int(levels.get(g, 0))) is not None:
            held = g
    return {
        "safe_now": round(safe_now, 1),
        "safe_next": round(float(zone["safe_mps"]), 1),
        "grows": grows,
        "pull_hurt": pull_hurt,
        "use": use,
        "held": held,
    }


def next_buys(
    levels: Mapping[str, int],
    money: float,
    pay_per_run: float,
    n: int = 2,
    *,
    answer: tuple[str, ...] = (),
    used: str = "",
    flight: bool = True,
    need: Mapping[str, int] | None = None,
    skip: tuple[str, ...] = (),
    pulls: Mapping[str, Mapping[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """The next ``n`` buys: what the card offers (the first one is its one click).

    ``answer``: the kit that answers the last run's failure comes first when the wallet holds its
    price, then the cheapest. Gear that answers a hurt part comes first also when the wallet does
    not hold its price yet: the card's read-out shows the hurt part and its cover, so the offer
    names that gear, with the money still to go (not a hat for a hurt chest). ``used``: the
    launcher of the last run; the other launcher comes after the gear and this launcher (a Sling
    buy does not help a cannon stage). ``flight``: False drops the flight gear (the last run was on
    a short stage: wings do not act there, so the card does not offer them). ``need``: the kit
    that the stage to play was built for (its ``tests["kit"]``): a row under it comes before the
    rows that the stage does not need, so the card names a buy that the next run shows. ``skip``:
    rows that the card does not offer on this stage (the stage's ``offer_skip``).

    The body comes before the power. A launcher that is of no use yet (``launcher_use``, with
    ``pulls``: his last launch with each launcher) comes right after the gear that holds it back,
    and that gear takes its place in the order: a buy never makes the pull that worked a knock-out
    with no gain. A launcher also comes after each gear tier of the stage's kit that he does not
    own. The launcher's row keeps ``held`` (the gear's key), ``use``, ``safe_now`` and
    ``safe_next``.
    """
    rows = []
    for key, row in KIT.items():
        lv = int(levels.get(key, 0))
        price = kit_price(key, lv)
        if price is None or (row["kind"] == "flight" and not flight) or key in skip:
            continue
        runs = 0 if money >= price else int(math.ceil((price - money) / max(0.01, pay_per_run)))
        rows.append(
            {
                "key": key,
                "name": row["name"],
                "tier": tier_name(key, lv + 1),
                "kind": row["kind"],
                "level": lv + 1,
                "now": format_value(key, kit_value(key, lv)),
                "next": format_value(key, float(row["tiers"][lv + 1][0])),
                # The numbers of the card's plain line (client/src/range_logic.js buyLine)
                "now_v": kit_value(key, lv),
                "next_v": float(row["tiers"][lv + 1][0]),
                "parts": list(row.get("parts", ())),
                "price": price,
                "runs": runs,
                "text": row["text"],
            }
        )
        if row["kind"] == "launcher":
            use = launcher_use(levels, key, (pulls or {}).get(key))
            if use is not None:
                rows[-1].update({"held": use["held"], "use": use["use"], "safe_now": use["safe_now"], "safe_next": use["safe_next"]})
    rank = {k: i for i, k in enumerate(answer)}

    def order(r: dict[str, Any]) -> tuple[int, int, int, int, float, str]:
        first = rank.get(r["key"], len(rank)) if r["price"] <= money or r["kind"] == "gear" else len(rank)
        other = 1 if used and r["kind"] == "launcher" and r["key"] != used else 0
        later = 0 if need and r["level"] <= int(need.get(r["key"], 0)) else 1
        return 0, first, later, other, r["price"], r["key"]

    base = {r["key"]: order(r) for r in rows}
    keys: dict[str, tuple[Any, ...]] = {k: (v, 0, k) for k, v in base.items()}
    # The body before the power. Two cases put gear before a launcher's next tier:
    # - the tier is of no use yet (launcher_use): the gear that holds it back comes first.
    # - the stage was built for a gear tier that he does not own: more power on less body than
    #   the stage takes for granted ends in a knock-out at the goal.
    # The gear takes the launcher's place in the order, and the launcher comes right after it. A
    # launcher of no use that no gear for sale can help goes last.
    lacking = [
        r["key"] for r in rows if r["kind"] == "gear" and need and int(levels.get(r["key"], 0)) < int(need.get(r["key"], 0))
    ]
    for r in rows:
        if r["kind"] != "launcher":
            continue
        mine = base[r["key"]]
        hold = list(lacking)
        if not r.get("use", True):
            if r.get("held", "") in base:
                hold.append(r["held"])
            elif not hold:
                keys[r["key"]] = ((1, *mine[1:]), 0, r["key"])
                continue
        if not hold:
            continue
        for g in hold:
            keys[g] = min(keys[g], (mine, 0, g))
        keys[r["key"]] = (max(mine, *(keys[g][0] for g in hold)), 1, r["key"])
    rows.sort(key=lambda r: keys[r["key"]])
    return rows[:n]


# ---------------------------------------------------------------------------
# Pay
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PayLine:
    # "test" | "first" | "clear" (the goal's pay), the key of a measure's term ("distance", "air"),
    # or "medal" (a new medal of a goal ladder, server/range_goals.py)
    kind: str
    key: str  # the stage key; a medal: the key of its track
    text: str
    dollars: float
    value: float = 0.0  # the share of the goal (test pay), the measure of a term, or a medal's tier (1 to 4)


@dataclass(slots=True)
class RunPay:
    lines: list[PayLine] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(x.dollars for x in self.lines)


def _level_row(key: str) -> dict[str, Any] | None:
    """The row of a stage or of a long course."""
    for row in rl.LEVELS:
        if row["key"] == key:
            return row
    return rf.LONG_COURSES.get(key)


def band_pay(value: float, bands: Any) -> float:
    """The pay of a measure in bands [[up to, $ for each unit], ...]: each band pays its own part."""
    paid = 0.0
    lo = 0.0
    for hi, rate in bands:
        if value <= lo:
            break
        paid += (min(float(value), float(hi)) - lo) * float(rate)
        lo = float(hi)
    return paid


def run_pay(record: Mapping[str, Any], clears_before: int) -> RunPay:
    """The pay of one launch (docs/RANGE.md section 7).

    record: {"level": key, "result": "clear" | "weak" | "ko" | "pop", "share": 0..1,
    "measures": {"distance_m": ...}} (server/range_world.py).

    - A clear pays the first-clear prize, or the repeat prize on a cleared stage.
    - A fail on a stage that is not cleared pays rate x share (share in [SHARE_MIN, 1]).
    - A fail on a cleared stage pays half of the repeat prize x share.
    - A run shorter than VOID_RUN_M pays nothing.
    - A course with no goal (the Open Field) pays for what the flight measured: each term of its
      ``pay["terms"]`` pays a measure in bands. A flight that ends in a knock-out or a lost limb
      pays ``hurt_share`` of it.
    """
    out = RunPay()
    key = str(record.get("level", ""))
    row = _level_row(key)
    if row is None:
        return out
    pay = row["pay"]
    res = str(record.get("result", ""))
    if pay.get("machine"):
        # His track (server/machine.py): the pay grows with each metre, and a little with the air time
        meas = record.get("measures", {})
        dist = float(meas.get("distance_m", 0.0) or 0.0)
        if dist < VOID_RUN_M:
            return out
        k = float(pay.get("hurt_share", 1.0)) if res in ("ko", "pop") else 1.0
        d_pay = float(round(k * mc.PAY_K * dist**mc.PAY_POW))
        a_pay = float(round(k * mc.PAY_AIR_PER_S * min(mc.PAY_AIR_MAX_S, float(meas.get("air_time_s", 0.0) or 0.0))))
        if d_pay > 0.0:
            out.lines.append(PayLine("distance", key, f"{row['name']}: distance", d_pay, dist))
        if a_pay > 0.0:
            out.lines.append(PayLine("air", key, f"{row['name']}: air", a_pay, float(meas.get("air_time_s", 0.0) or 0.0)))
        # What he smashed on his track (server/machine.py WRECK_K, server/wreck.py report): the
        # blocks that broke or fell, and the extra of the chains and the combo
        w = record.get("wreck") or {}
        for kind, fld, text in (("wreck", "pay_base", "smashed"), ("chain", "pay_chain", "chain"), ("combo", "pay_combo", "combo")):
            dollars = float(round(k * float(w.get(fld, 0.0) or 0.0)))
            if dollars > 0.0:
                out.lines.append(PayLine(kind, key, f"{row['name']}: {text}", dollars, float(w.get("share", 0.0) or 0.0)))
        return out
    if row.get("wreck"):
        return _wreck_pay(record, row, key, res, clears_before)
    if pay.get("terms"):
        meas = record.get("measures", {})
        if float(meas.get("distance_m", 0.0) or 0.0) < VOID_RUN_M:
            return out
        k = float(pay.get("hurt_share", 1.0)) if res in ("ko", "pop") else 1.0
        for term in pay["terms"]:
            v = float(meas.get(term["measure"], 0.0) or 0.0)
            dollars = float(round(k * band_pay(v, term["bands"])))
            if dollars > 0.0:
                out.lines.append(PayLine(str(term["key"]), key, f"{row['name']}: {term['key']}", dollars, v))
        return out
    if res == "clear":
        if clears_before <= 0:
            out.lines.append(PayLine("first", key, f"{row['name']}: first clear", float(pay["first"])))
        else:
            out.lines.append(PayLine("clear", key, f"{row['name']}: clear", float(pay["repeat"])))
        return out
    dist = float(record.get("measures", {}).get("distance_m", 0.0) or 0.0)
    if dist < VOID_RUN_M:
        return out
    share = max(SHARE_MIN, min(1.0, float(record.get("share", 0.0) or 0.0)))
    if clears_before <= 0:
        dollars = float(round(float(pay["rate"]) * share))
    else:
        dollars = float(round(REPEAT_FAIL_SHARE * float(pay["repeat"]) * share))
    if dollars > 0.0:
        out.lines.append(PayLine("test", key, f"{row['name']}: test pay", dollars, share))
    return out


def _wreck_pay(record: Mapping[str, Any], row: Mapping[str, Any], key: str, res: str, clears_before: int) -> RunPay:
    """The pay of a wrecking course (server/wreck.py report): what he broke and knocked down, the
    extra of the chains, the combo of the structures that he hit himself, and the clear's prize. A
    run that ends in a knock-out or a lost limb pays ``hurt_share`` of the wreck and no prize."""
    out = RunPay()
    pay = row["pay"]
    w = record.get("wreck") or {}
    k = float(pay.get("hurt_share", 0.5)) if res in ("ko", "pop") else 1.0
    name = str(row.get("name", key))
    for kind, field, text in (("wreck", "pay_base", "wrecked"), ("chain", "pay_chain", "chain"), ("combo", "pay_combo", "combo")):
        dollars = float(round(k * float(w.get(field, 0.0) or 0.0)))
        if dollars > 0.0:
            out.lines.append(PayLine(kind, key, f"{name}: {text}", dollars, float(w.get("share", 0.0) or 0.0)))
    if res == "clear":
        if clears_before <= 0:
            out.lines.append(PayLine("first", key, f"{name}: first clear", float(pay["first"])))
        else:
            out.lines.append(PayLine("clear", key, f"{name}: clear", float(pay["repeat"])))
    return out


# ---------------------------------------------------------------------------
# The player's progress (kept in the wallet's save, server/range_wallet.py)
# ---------------------------------------------------------------------------


def stage_keys() -> set[str]:
    """The key of each stage and each long course."""
    return {row["key"] for row in rl.LEVELS} | set(rf.LONG_COURSES)


def _num(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
        return float(v)
    return None


def _damage_row(key: Any, v: Any, stages: set[str]) -> dict[str, Any] | None:
    """One saved damage entry, checked: {"carry", "marks"}; None for a broken entry."""
    if not isinstance(key, str) or key.split("/")[0] not in stages or not isinstance(v, dict):
        return None
    carry = _num(v.get("carry"))
    if carry is None or carry <= 0.0:
        return None
    marks = []
    raw = v.get("marks")
    for m in raw if isinstance(raw, list) else []:
        if isinstance(m, list) and len(m) == 3 and all(_num(x) is not None for x in m):
            marks.append([max(-50.0, min(50.0, float(m[0]))), max(0.0, min(0.99, float(m[1]))), -1.0 if float(m[2]) < 0 else 1.0])
    return {"carry": round(min(rhit.CARRY_MAX, carry), 4), "marks": marks[: rhit.CARRY_MARKS_MAX]}


@dataclass(slots=True)
class RangeProgress:
    levels: dict[str, int] = field(default_factory=dict)  # kit key -> level bought
    cleared: dict[str, int] = field(default_factory=dict)  # stage key -> clears
    runs: int = 0  # every launch on the Range (the one score: launches for the whole track)
    last_pay: float = 0.0  # the pay of the last run
    last_fail: str = ""  # why the last run failed ("weak_<launcher>" or the part that gave out); not saved
    last_launcher: str = ""  # the launcher of the last run; not saved
    last_level: str = ""  # the stage or course of the last run; not saved
    last_dist: float = 0.0  # the distance of the last run (m); not saved
    # His last launch with each launcher: {launcher: {"pull", "angle_deg"}}. Not saved (launcher_use)
    last_pull: dict[str, dict[str, float]] = field(default_factory=dict)
    fill: str = "air"
    worn: dict[str, int] = field(default_factory=dict)  # kit key -> the tier worn, when under the owned one
    # Barriers keep their damage: "stage/piece" -> {"carry": share of the whole need (0 to
    # rhit.CARRY_MAX), "marks": [[t (m), share, side], ...]} (server/range_hit.py)
    damage: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The goal ladders: the best of each track and the medals paid (server/range_goals.py)
    goals: rg.GoalState = field(default_factory=rg.GoalState)
    # The Toys shelves: toy key -> the level bought (server/toybox.py TOY_TIERS; 0: the free set)
    toys: dict[str, int] = field(default_factory=dict)
    # His machine on his track (server/machine.py): the pieces that he owns and where they stand
    machine: mc.Machine = field(default_factory=mc.Machine)
    # His powers on his track and the marks that he passed (server/track_picks.py)
    tpicks: tpk.TrackPicks = field(default_factory=tpk.TrackPicks)

    @property
    def walls(self) -> int:
        """Stages cleared in order from the first (the next one is open). The wallet reads this name."""
        n = 0
        for row in rl.LEVELS:
            if self.cleared.get(row["key"], 0) <= 0:
                break
            n += 1
        return n

    def course_open(self, key: str) -> bool:
        """A long course opens when the stages of its ``opens_after`` are cleared, and the course
        of its ``opens_with`` too (a chain of courses), and when the player owns the pose that it
        teaches or asks for (``needs``, a pose row of the kit)."""
        row = rf.LONG_COURSES.get(key)
        if row is None or self.walls < int(row.get("opens_after", 0)):
            return False
        pose = str(row.get("needs") or "")
        if pose and self.level(pose) <= 0:
            return False
        prior = str(row.get("opens_with") or "")
        return not prior or self.cleared.get(prior, 0) > 0

    def level(self, key: str) -> int:
        if mc.Machine.is_shop_key(key):
            return self.machine.level(key)
        if key in tbx.TOYS:
            return max(0, min(tbx.toy_top(key), int(self.toys.get(key, 0))))
        return kit_levels(self.levels, self.walls)[key] if key in KIT else 0

    def toy_counts(self) -> dict[str, int]:
        """How many of each toy the player owns (the free set and his buys)."""
        return tbx.owned_counts(self.toys)

    def price_of(self, key: str) -> float | None:
        """The price of the next step of a kit row or of a toy; None at the top or not for sale."""
        if mc.Machine.is_shop_key(key):
            return self.machine.price(key)
        if key in tbx.TOYS:
            return tbx.toy_price(key, self.level(key))
        return kit_price(key, self.level(key)) if key in KIT else None

    def worn_level(self, key: str) -> int:
        """The tier that the player wears of a row (its owned tier unless he chose a lower one)."""
        return worn_levels(self.levels, self.worn, self.walls)[key] if key in KIT else 0

    def boosts(self) -> dict[str, float]:
        """The physics of the worn kit."""
        return boosts(worn_levels(self.levels, self.worn, self.walls), self.walls)

    def note_clear(self, key: str) -> None:
        """The clear of a training stage (a course with ``no_pay``): no pay and no run of the
        track, but the clear counts. It opens the course that waits for it (``opens_with``)."""
        if _level_row(key) is not None:
            self.cleared[key] = int(self.cleared.get(key, 0)) + 1

    def settle(self, record: Mapping[str, Any]) -> RunPay:
        """Pay one run and keep what it changed (clears, and the goal ladders). A new medal pays
        one time, with the run that earned it: one line of the kind "medal" for each."""
        key = str(record.get("level", ""))
        before = int(self.cleared.get(key, 0))
        pay = run_pay(record, before)
        run_dollars = pay.total  # without the medals: a medal comes one time, so it is not "a run's pay"
        if _level_row(key) is not None:
            # The Moves ladder (server/range_goals.py): the pose stages that he cleared, this run with them
            done = sum(1 for k, r in rf.LONG_COURSES.items()
                       if r.get("needs") and (self.cleared.get(k, 0) > 0 or (k == key and record.get("result") == "clear")))
            meas = record.get("measures")
            record = {**record, "measures": {**(meas if isinstance(meas, Mapping) else {}), "move_stages": float(done)}}
            for m in self.goals.note(record):
                pay.lines.append(PayLine("medal", str(m["track"]), str(m["text"]), float(m["dollars"]), float(m["tier"])))
            if key == "field":
                # The Far Field's odometer and the Band Crew (server/range_far.py): no money
                for c in self.goals.note_far(record):
                    pay.lines.append(PayLine("crew", "crew", str(c["text"]), 0.0, float(c["level"])))
        self.runs += 1
        self.last_launcher = str(record.get("launcher", ""))
        self.last_level = key
        launch = record.get("launch")
        if isinstance(launch, Mapping) and self.last_launcher and float(launch.get("pull", 0.0) or 0.0) > 0.0:
            self.last_pull[self.last_launcher] = {"pull": float(launch["pull"]), "angle_deg": float(launch.get("angle_deg", 0.0) or 0.0)}
        res = str(record.get("result", ""))
        if res == "clear" and _level_row(key) is not None:
            self.cleared[key] = before + 1
            self.last_fail = ""
        elif res in ("ko", "pop"):
            self.last_fail = str(record.get("part", "")) or "weak"
        elif res == "field":
            self.last_fail = "far"  # a whole flight on the Field: no failure. The card offers what flies farther
        else:
            launcher = str(record.get("launcher", ""))
            keys = (f"weak_{key}", f"weak_{launcher}")
            self.last_fail = next((k for k in keys if k in ANSWER), "weak")
        self.last_pay = run_dollars
        self.last_dist = float(record.get("measures", {}).get("distance_m", 0.0) or 0.0)
        return pay

    def damage_of(self, stage: str) -> dict[str, dict[str, Any]]:
        """The carried damage of a stage's barriers: {piece key: {"carry", "marks"}}."""
        pre = f"{stage}/"
        return {k[len(pre):]: v for k, v in self.damage.items() if k.startswith(pre)}

    def note_damage(self, stage: str, tries: list[dict[str, Any]], cleared: bool) -> None:
        """Keep what a run did to the barriers of ``stage`` (RangeRig.tries_json).

        A clear makes the stage whole: the next visit starts with no damage. A failed run adds the
        crack of each barrier's hardest hit, and the carried damage grows with the measured force
        (rhit.carry_after). A hit that left no crack changes nothing.
        """
        pre = f"{stage}/"
        if cleared:
            for k in [k for k in self.damage if k.startswith(pre)]:
                del self.damage[k]
            return
        for t in tries:
            mark = t.get("mark")
            if not mark:
                continue
            key = pre + str(t.get("key", ""))
            row = self.damage.get(key) or {"carry": 0.0, "marks": []}
            base = float(t.get("need_base", 0.0))
            carry0 = float(row.get("carry", 0.0))
            # The mark's own share was at least CRACK_MIN_SHARE of the need of that run
            force = max(float(t.get("force_n", 0.0)), rhit.CRACK_MIN_SHARE * rhit.need_with_carry(base, carry0))
            marks = [list(m) for m in row.get("marks", [])] + [[float(mark[0]), float(mark[1]), float(mark[2])]]
            if len(marks) > rhit.CARRY_MARKS_MAX:
                marks.remove(min(marks, key=lambda m: m[1]))  # the strongest cracks stay
            self.damage[key] = {"carry": round(rhit.carry_after(carry0, force, base), 4), "marks": marks}

    def pay_per_run(self) -> float:
        """What a failed run pays now, about: the Test Pay of the newest open stage at half its goal."""
        idx = min(rl.level_count() - 1, self.walls)
        row = rl.LEVELS[idx]
        return max(1.0, 0.5 * float(row["pay"]["rate"]))

    def goal_row(self) -> dict[str, Any] | None:
        """The row of the stage that the player works on: the newest open stage of the track,
        then the first long course with a goal that is open and not cleared. None: all cleared."""
        if self.walls < rl.level_count():
            return rl.LEVELS[self.walls]
        for key in rf.COURSE_ORDER:
            row = rf.LONG_COURSES[key]
            if row.get("no_pay"):
                continue  # a training stage is no goal of the track (it pays nothing)
            if not row.get("endless") and self.cleared.get(key, 0) <= 0 and self.course_open(key):
                return row
        return None

    def next_buys(self, money: float, n: int = 2) -> list[dict[str, Any]]:
        """The card's next buys for the wallet now (the first one is its one click)."""
        answer = ANSWER.get(self.last_fail, ())
        goal = self.goal_row() or {}
        tests = goal.get("tests", {})
        band = str((tests.get("band") or [""])[0])
        # The kit that the stage was built for, less the launcher that its window does not use
        need = {k: v for k, v in tests.get("kit", {}).items() if k in KIT and (KIT[k]["kind"] != "launcher" or k == band)}
        return next_buys(
            kit_levels(self.levels, self.walls),
            money,
            self.pay_per_run(),
            n,
            answer=answer,
            used=self.last_launcher,
            flight=self.last_level in rf.LONG_COURSES or goal.get("key") in rf.LONG_COURSES,
            need=need,
            # (a pose that is not for sale yet, and wings before the Spread, are no offer)
            skip=(*goal.get("offer_skip", ()), *(k for k in (*POSES, "glide") if self.level(k) < kit_top(k) and not self.can_buy(k))),
            pulls=self.last_pull,
        )

    def track_buys(self, money: float, n: int = 2) -> list[dict[str, Any]]:
        """The card's next buys after a run on his track (server/machine.py): the next steps of his
        machine. A run that hurt him offers the gear for that part first (the answer to the hurt)."""
        per_run = max(1.0, self.last_pay)
        out = []
        if self.last_fail in ANSWER and self.last_fail in rl.PARTS:
            out = [r for r in self.next_buys(money, n) if r.get("key") in ANSWER[self.last_fail]][:1]
        return (out + self.machine.next_buys(money, per_run, n, self.last_dist))[:n]

    def can_buy(self, key: str) -> bool:
        if mc.Machine.is_shop_key(key):
            return self.machine.price(key) is not None  # his machine: for sale from the start
        if key in tbx.TOYS:
            return self.price_of(key) is not None  # the Toys shelves: for sale from the start
        if key not in KIT or kit_price(key, self.level(key)) is None:
            return False
        if KIT[key]["kind"] == "pose":
            # One pose at a time: the stage that teaches the pose before it is cleared
            after = str(KIT[key].get("after") or "")
            return not after or self.cleared.get(after, 0) > 0
        if key == "glide" and self.level("pose_spread") <= 0:
            return False  # wings act in a spread: the Spread comes first
        # Flight gear is for sale when a long course is open (it acts there only)
        return KIT[key]["kind"] != "flight" or any(self.course_open(c) for c in rf.COURSE_ORDER)

    def buy(self, key: str) -> None:
        """The next tier, worn at once (a buy is also an equip). A toy: one more in the box."""
        if mc.Machine.is_shop_key(key):
            self.machine.buy(key)
            return
        if key in tbx.TOYS:
            self.toys[key] = self.level(key) + 1
            return
        self.levels[key] = self.level(key) + 1
        self.worn.pop(key, None)

    def can_wear(self, key: Any, level: Any) -> bool:
        """An owned tier of a row, not under its wear_min (the shop's equip)."""
        if not isinstance(key, str) or key not in KIT or not isinstance(level, int) or isinstance(level, bool):
            return False
        own = self.level(key)
        return wear_min(key) <= level <= own

    def wear(self, key: str, level: int) -> None:
        """Wear an owned tier (can_wear first). The owned top tier is the default: no entry kept."""
        if level >= self.level(key):
            self.worn.pop(key, None)
        else:
            self.worn[key] = int(level)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kit": {k: int(v) for k, v in sorted(self.levels.items()) if v > 0},
            "cleared": {k: int(v) for k, v in sorted(self.cleared.items()) if v > 0},
            "runs": int(self.runs),
        }
        if self.worn:
            out["worn"] = {k: int(v) for k, v in sorted(self.worn.items())}
        if self.damage:
            out["damage"] = {
                k: {"carry": float(v["carry"]), "marks": [list(m) for m in v.get("marks", [])]}
                for k, v in sorted(self.damage.items())
            }
        goals = self.goals.to_json()
        if goals["best"] or goals["medals"]:
            out["goals"] = goals
        toys = {k: int(v) for k, v in sorted(self.toys.items()) if v > 0}
        if toys:
            out["toys"] = toys
        if not self.machine.empty:
            out["machine"] = self.machine.to_json()
        if not self.tpicks.empty:
            out["tpicks"] = self.tpicks.save_json()
        return out

    @staticmethod
    def from_json(obj: Any) -> RangeProgress:
        p = RangeProgress()
        if not isinstance(obj, dict):
            return p

        def whole(v: Any, hi: int) -> int:
            return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else 0

        kit = obj.get("kit")
        if isinstance(kit, dict):
            p.levels = {k: whole(v, kit_top(k)) for k, v in kit.items() if k in KIT}
        keys = stage_keys()
        cl = obj.get("cleared")
        if isinstance(cl, dict):
            p.cleared = {k: whole(v, 10**9) for k, v in cl.items() if k in keys}
        p.runs = whole(obj.get("runs"), 10**9)
        worn = obj.get("worn")
        if isinstance(worn, dict):
            p.worn = {k: v for k, v in worn.items() if k in KIT and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= kit_top(k)}
        dmg = obj.get("damage")
        if isinstance(dmg, dict):
            for k, v in dmg.items():
                row = _damage_row(k, v, stage_keys())
                if row is not None:
                    p.damage[str(k)] = row
        p.goals = rg.GoalState.from_json(obj.get("goals"))
        toys = obj.get("toys")
        if isinstance(toys, dict):
            p.toys = {k: whole(v, tbx.toy_top(k)) for k, v in toys.items() if k in tbx.TOYS}
        p.machine = mc.Machine.from_json(obj.get("machine"))
        p.tpicks = tpk.TrackPicks.from_json(obj.get("tpicks"))
        return p

    @staticmethod
    def merge(a: RangeProgress, b: RangeProgress) -> RangeProgress:
        """Join two saves: nothing bought or cleared is lost."""
        out = RangeProgress()
        for k in set(a.levels) | set(b.levels):
            out.levels[k] = max(int(a.levels.get(k, 0)), int(b.levels.get(k, 0)))
        for k in set(a.cleared) | set(b.cleared):
            out.cleared[k] = max(a.cleared.get(k, 0), b.cleared.get(k, 0))
        out.runs = a.runs + b.runs
        out.worn = {**a.worn, **b.worn}
        # The damage: of each barrier, the more damaged of the two. A stage that one of them cleared
        # later than its last crack cannot be told apart here: the damage stays (it only helps).
        for k in set(a.damage) | set(b.damage):
            rows = [x[k] for x in (a.damage, b.damage) if k in x]
            out.damage[k] = max(rows, key=lambda r: float(r.get("carry", 0.0)))
        out.goals = rg.GoalState.merge(a.goals, b.goals)
        for k in set(a.toys) | set(b.toys):
            out.toys[k] = max(int(a.toys.get(k, 0)), int(b.toys.get(k, 0)))
        out.machine = mc.Machine.merge(a.machine, b.machine)
        out.tpicks = tpk.TrackPicks.merge(a.tpicks, b.tpicks)
        return out

    def payload(self, money: float) -> dict[str, Any]:
        """Part of ``SCENE.range.wallet``: the kit (with each row's whole ladder for the shop), the
        stages, the next two buys."""
        lvs = kit_levels(self.levels, self.walls)
        worn = worn_levels(self.levels, self.worn, self.walls)
        kit = []
        for key, row in KIT.items():
            lv = lvs[key]
            kit.append(
                {
                    "key": key,
                    "name": row["name"],
                    "tier": tier_name(key, lv),
                    "kind": row["kind"],
                    "parts": list(row.get("parts", ())),
                    "level": lv,
                    "worn": worn[key],
                    "wear_min": wear_min(key),
                    "top": kit_top(key),
                    "value": kit_value(key, lv),
                    "now": format_value(key, kit_value(key, lv)),
                    "price": kit_price(key, lv),
                    "text": row["text"],
                    # A pose: its key, and whether it is for sale now (one pose at a time)
                    "hold": str(row.get("hold", "")),
                    "for_sale": self.can_buy(key) if row["kind"] == "pose" else True,
                    "after": str(row.get("after", "")),
                    # The stage that teaches the pose (it opens with the buy): the shelf names it
                    "teach": next((c for c in rf.COURSE_ORDER if rf.LONG_COURSES[c].get("needs") == key and rf.LONG_COURSES[c].get("free_kit")), ""),
                    # A launcher's next tier with the gear that he owns: of use now, or held back
                    # by a gear (launcher_use). The shop's shelf says it
                    "use": launcher_use(lvs, key, self.last_pull.get(key)) if row["kind"] == "launcher" else None,
                    # The ladder (the shop shows each tier): a price of None is not for sale; the
                    # Spring Cannon's first tier comes free with the clear of stage ``free_at``
                    "tiers": [
                        {
                            "level": i,
                            "name": tier_name(key, i),
                            "value": float(v),
                            "now": format_value(key, float(v)),
                            "price": None if p is None or i == 0 else float(p),
                            "free_at": FREE_CANNON_AT if key == "cannon" and i == 1 else None,
                            # The tier's own plain line, when the row gives one (else the page writes it)
                            "line": str(row["lines"][i]) if i < len(row.get("lines", ())) else "",
                            "dream": 0 < int(row.get("dream", 0)) <= i,  # a far goal (the shop marks it)
                        }
                        for i, (v, p) in enumerate(row["tiers"])
                    ],
                }
            )
        open_n = min(rl.level_count(), self.walls + 1)
        levels = [
            {
                "key": row["key"],
                "name": row["name"],
                "cleared": int(self.cleared.get(row["key"], 0)),
                "open": i < open_n,
                "pay_rate": row["pay"]["rate"],
                "pay_first": row["pay"]["first"],
                "pay_repeat": row["pay"]["repeat"],
            }
            for i, row in enumerate(rl.LEVELS)
        ]
        courses = [
            {
                "key": ckey,
                "name": rf.LONG_COURSES[ckey]["name"],
                "cleared": int(self.cleared.get(ckey, 0)),
                "open": self.course_open(ckey),
                "opens_after": int(rf.LONG_COURSES[ckey].get("opens_after", 0)),
                "opens_with": str(rf.LONG_COURSES[ckey].get("opens_with") or ""),
                "needs": str(rf.LONG_COURSES[ckey].get("needs") or ""),  # the pose that he must own
            }
            for ckey in rf.COURSE_ORDER
        ]
        return {
            "kit": kit,
            # The Toys shelves of the Shop (server/toybox.py): rows in the form of a kit row
            "toys": tbx.shelf_rows(self.toys),
            # The Machine shelves of the Shop (server/machine.py): his track and each piece
            "machine": self.machine.shelf_rows(),
            "levels": levels,
            "courses": courses,
            "open": open_n,
            "walls_broken": self.walls,
            "runs": self.runs,
            "goals": self.goals.payload(),
            "last_fail": self.last_fail,
            # (after a run on his track the card offers the next step of his machine: server/machine.py)
            "next": self.track_buys(money) if self.last_level == "field" else self.next_buys(money),
            "launcher_pick_from": LAUNCHER_PICK_FROM,
            "material_from": MATERIAL_FROM,
            "fill": self.fill,
            "fills": [{"key": k, "name": f["name"], "mass": f["mass"], "open": True} for k, f in FILLS.items()],
        }
