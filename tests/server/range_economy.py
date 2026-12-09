"""The simulated player of the Range's economy (docs/RANGE.md section 7).

A plain model of a player, fast enough for a test. It does not fly the sim. It plays the real
wallet (server/range_wallet.py): the real pay rules, the real prices, the real card offers and the
real rule of kept damage (server/range_hit.py). Only the flight itself is a model:

- A stage has one force to give: the clear force with the kit that the stage was built for (the
  stage's ``tests["kit"]``). A try gives a share ``f`` of it. ``f`` is the player's aim
  (``aim`` on the first try of a stage, ``learn`` more on each next try) times the power of his
  launcher (its speed / the speed of the launcher that the stage was built for).
- A barrier keeps its damage (rhit.carry_after): a try clears when ``f >= 1 - carry``. A target
  (the bell) keeps none.
- Gear under the stage's kit lowers what his body takes: a try with ``f`` over ``HURT_AT`` x
  (his gear / the stage's gear) ends in a knock-out. A player who learns pulls softer after it.
- The launch itself can hurt him (server/range_launch.py: the launch load of the real sim against
  the limits of his gear). A try launches at ``f`` times the speed of the stage's clear launch.
  The gauge shows the hurt zone of his launcher, so he pulls to the zone's edge and not into it.
  ``gauge=False`` is the player before the gauge had the zone: he keeps his pull, and a launch in
  the zone knocks him out.
- The Open Field pays for the distance and the airtime of a flight. Both come from flights of
  the real sim for each kit (tests/server/measure_field_kits.py, FIELD below).
- The Brick Viaduct needs the Heavy Coil and wings to reach its wall (the same measure).

A buy must never make his next try worse (``Journey.buys`` keeps the try before and after each
buy on the stage that he plays, and the test holds the rule).

After each run he buys the card's first offer when the wallet holds its price. That offer is "the
next useful item": the answer to the failure, else the kit that the stage needs, else the cheapest.
When he fails STUCK times in a row and the wallet does not hold the offer, he flies the Open Field
for money (when it is open), and comes back after a buy.

Usage (the table of the report):
  python tests/server/range_economy.py [--persona new|average|no_growth] [--all]
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server import range_flight as rf  # noqa: E402
from server import range_hit as rhit  # noqa: E402
from server import range_launch as rlaunch  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server.range_wallet import RangeWallet  # noqa: E402

# The players. aim: the share of the clear force on the first try of a stage. learn: more on each
# next try. soft: he pulls softer after a knock-out that no buy answered.
PERSONAS: dict[str, dict[str, Any]] = {
    "new": {"aim": 0.55, "learn": 0.15, "soft": True},
    "average": {"aim": 0.70, "learn": 0.15, "soft": True},
    "no_growth": {"aim": 0.70, "learn": 0.0, "soft": False},
}
F_MAX = 1.1  # the most that a try gives (a full pull with a launcher over the stage's)
POWER_MAX = 1.5
HURT_AT = 1.2  # with the stage's gear, his body takes this share of the clear force
# A stage where the real sim hurts him at the wall under HURT_AT, with the stage's own kit and
# launcher (tests/server/measure_hurt_window.py --kits stage, 2026-12-08, the hurt window): the
# lowest pull that knocks him out at the goal over the pull of the clear launch. Stage 4: the
# Heavy Coil at 0.85 knocks him out at the bricks, the clear launch is 0.80. The other stages
# take a full pull of their own launcher with their own kit (s3 1.25, s5 1.25, s6 over 1.18 of the
# clear launch) or the gauge stops him first (the Sling on s1 and s2).
WALL_HURT: dict[str, float] = {"s4": 0.85 / 0.80}
SOFT = 0.95  # after a knock-out he pulls to this share of what his body takes
STUCK = 3  # failed tries in a row before he flies the Field for money
CLEAR_PULL = 0.8  # the pull of the clear launch of a stage that has none in its data (the Viaduct)
GAUGE_EDGE = 0.995  # he reads the gauge: he pulls to this share of the hurt zone's edge, not into it
RANK = {"ko": 0, "pop": 0, "weak": 1, "clear": 2}  # a try's result, from the worst
RUNS_MAX = 400

# A flight on the Open Field for each kit: (cannon tier, wings tier) -> (distance m, airtime s).
# The rows up to the Super Coil with Paper Wings are the mean of three whole flights of the real
# sim, 2026-12-08 (tests/server/measure_field_kits.py: the casual policy at pulls 0.70 and 0.85,
# and the skilled policy at 0.85). The distances of the three are in the comment. The Field's chain
# of fans and pads makes one flight differ much from the next, so the model uses the mean.
# The rows of the top kits (part 3) are the mean of 10 whole flights of the casual policy, at
# pulls from 0.60 to 1.00, with the third gear tiers (docs/worklog/prog.md, part 3). They replace
# the row of the Super Coil with the Stunt Glider, which was 897 m from three flights: the larger
# sample gives 464 m.
FIELD: dict[tuple[int, int], tuple[float, float]] = {
    (0, 0): (36.0, 4.0),  # no cannon: the Sling (36, 35)
    (1, 0): (68.0, 6.5),  # 29, 88, 88
    (1, 1): (459.0, 47.0),  # 28, 1175, 175
    (1, 2): (199.0, 23.0),  # 27, 481, 88
    (2, 0): (245.0, 20.0),  # 247, 243, 247
    (2, 1): (462.0, 45.0),  # 568, 567, 250
    (2, 2): (497.0, 48.0),  # 341, 740, 410
    (3, 0): (256.0, 21.0),  # 246, 246, 276
    (3, 1): (409.0, 34.0),  # 322, 339, 567
    (3, 2): (464.0, 47.0),  # 10 flights: 181 to 900, median 433
    (3, 3): (479.0, 47.0),  # 10 flights: 201 to 821, median 501
    (4, 2): (660.0, 74.0),  # 10 flights: 278 to 1139, median 664
    (4, 3): (753.0, 76.0),  # 10 flights: 272 to 1216, median 661
    # No flights of these kits (a player who buys in the card's order does not own them): the
    # row of the kit under them
    (1, 3): (199.0, 23.0),
    (2, 3): (497.0, 48.0),
    (4, 0): (256.0, 21.0),
    (4, 1): (409.0, 34.0),
}
# The Viaduct's wall: under this kit he does not reach it (measure_field_kits.py --course viaduct)
VIADUCT_REACH = {"cannon": 2, "glide": 1}

# What a whole run on a stage measures, for the goal ladders (server/range_goals.py): the distance
# (m), the time in the air (s) and the hardest hit (N). The median of the whole runs of the
# scripted players on the real sim, 2026-12-08 (41 stage runs, 3 Viaduct flights; docs/worklog/
# prog.md, part 4). Stage 1 has the first careful launch (the hard launches there gave 5,300 N).
STAGE_RUN: dict[str, tuple[float, float, float]] = {
    "s1": (8.0, 1.3, 1600.0),
    "s2": (13.0, 2.1, 3300.0),
    "s3": (15.0, 1.6, 1100.0),
    "s4": (12.0, 1.6, 8300.0),
    "s5": (22.0, 1.8, 11000.0),
    "s6": (32.0, 3.5, 6200.0),
    "viaduct": (117.0, 10.0, 12800.0),
}
# The hardest hit of a whole Field flight: 18 flights gave 3,700 to 16,800 N (the median 9,900 N)
FIELD_FORCE_N = 9900.0
# The Greenhouse (the toy box: a stage that needs a build) is a side stage: ``play(side=True)``
# plays it when it opens, until it clears. The model does not fly a build: a try clears on the try
# of BUILD_TRIES. The proof (tests/server/toybox_greenhouse_proof.py) gives a spring under the
# glass a clear at 6 of the 12 pulls that leave him whole: about one try in two once the spring
# stands right. A new player first tries a pull alone and a wrong place.
BUILD_TRIES: dict[str, int] = {"new": 4, "average": 2, "no_growth": 3}
GREENHOUSE_RUN = (14.0, 1.5, 1300.0)  # distance m, airtime s, the hit on the glass N (the proof)
# The model has no hurt flight on the Field (its rows are means of whole flights). The real sim
# hurt him in 2 of 18 flights of the lower kits at a full pull, and in none of 40 of the top
# kits. So the model's row of clean landings on the Field is the longest that a player can have.


@dataclass(slots=True)
class Row:
    run: int
    where: str
    result: str
    f: float
    pay: float
    money: float
    want: str
    want_price: float
    bought: list[str] = field(default_factory=list)
    medals: list[str] = field(default_factory=list)  # the medals of the run
    medal_pay: float = 0.0


@dataclass(slots=True)
class Journey:
    persona: str
    rows: list[Row] = field(default_factory=list)
    buys: list[dict[str, Any]] = field(default_factory=list)  # {run, key, level, price, gap, dream}
    cleared_at: dict[str, int] = field(default_factory=dict)  # stage key -> the run of its first clear
    track_runs: int = 0  # the run that cleared the last stage of the track (the Viaduct); 0: not reached
    all_bought_at: int = 0


def _value(key: str, level: int) -> float:
    return max(1e-6, rp.kit_value(key, level))


def _stage_kit(row: dict[str, Any]) -> dict[str, int]:
    kit = dict(row.get("tests", {}).get("kit", {}))
    kit.setdefault("cannon", 1 if row["tests"]["band"][0] == "cannon" else 0)
    return kit


def _has_barrier(row: dict[str, Any]) -> bool:
    return any(p.get("kind") == "barrier" for p in row.get("pieces", []))


def clear_launch(row: dict[str, Any]) -> tuple[float, float]:
    """The stage's clear launch: (its speed m/s, its angle deg). Its ``tests["clear"]`` pull with
    the launcher of the kit that the stage was built for."""
    band = row["tests"]["band"]
    clear = row["tests"].get("clear")
    pull, angle = (float(clear[1]), float(clear[2])) if clear else (CLEAR_PULL, float(band[1]))
    return pull * _value(band[0], _stage_kit(row).get(band[0], 0)), angle


def attempt(
    who: dict[str, Any],
    row: dict[str, Any],
    levels: dict[str, int],
    tries: int,
    *,
    soft_cap: float | None = None,
    carry: float = 0.0,
    gauge: bool = True,
) -> dict[str, Any]:
    """One try on a stage of the track with the kit ``levels``: {"result", "f", "part", "share",
    "launcher", "limit", "why", "pull", "angle_deg"}. It changes nothing (the journey and the rule
    of a buy both use it)."""
    kit = _stage_kit(row)
    band = row["tests"]["band"][0]
    lv = lambda key: int(levels.get(key, 0))  # noqa: E731
    launcher = band if lv(band) >= rp.wear_min(band) and _value(band, lv(band)) > 1.0 else "sling"
    v_need = _value(band, kit.get(band, 0))
    power = min(POWER_MAX, _value(launcher, lv(launcher)) / v_need)
    f = min(F_MAX, (who["aim"] + who["learn"] * tries) * power)
    if soft_cap is not None:
        f = min(f, soft_cap)
    # The launch itself: the fastest launch that leaves him whole with this launcher and this gear
    # He pulls the same share of the launcher's scale with each launcher (F_MAX caps the force of
    # the try, not his pull). The launch hurts him when that pull is in the hurt zone.
    v_clear, angle = clear_launch(row)
    top = _value(launcher, lv(launcher))
    pull = min(1.0, (who["aim"] + who["learn"] * tries) * v_clear / v_need)
    if soft_cap is not None:
        pull = min(pull, soft_cap * v_clear / top)
    zone = rlaunch.launch_zone(launcher, top, rp.gear_factors(levels), angle_deg=angle)
    launch_ko = False
    if zone is not None and zone["hurt"] < 1.0 and pull >= zone["hurt"] - 1e-9:
        if gauge:
            pull = GAUGE_EDGE * zone["hurt"]  # under the edge of the hurt zone on the gauge
            f = min(f, pull * top / v_clear)
        else:
            launch_ko = True
    # The body's limit at the goal, from the gear under the stage's kit
    worst, part = 1.0, ""
    for key, need_lv in kit.items():
        krow = rp.KIT[key]
        if krow["kind"] != "gear":
            continue
        ratio = _value(key, lv(key)) / _value(key, need_lv)
        if ratio < worst - 1e-9:
            worst, part = ratio, str(krow["parts"][0])
    limit = WALL_HURT.get(row["key"], HURT_AT) * worst
    out = {"result": "weak", "f": f, "part": "", "share": 0.0, "launcher": launcher, "limit": limit, "why": "",
           "pull": pull, "angle_deg": angle}
    if launch_ko:
        out.update({"result": "ko", "part": str(zone.get("part") or "torso"), "why": "launch"})
        return out
    if row["key"] == "viaduct" and not all(lv(k) >= v for k, v in VIADUCT_REACH.items()):
        return out
    need = 1.0 - (carry if _has_barrier(row) else 0.0)
    hurt = f > limit + 1e-9
    if f >= need - 1e-9 and not hurt:
        out.update({"result": "clear", "share": 1.0})
    else:
        out.update({"result": "ko" if hurt else "weak", "part": part if hurt else "", "share": min(1.0, f / need), "why": "goal" if hurt else ""})
    return out


def _next_stage(prog: rp.RangeProgress, track: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The stage of the track that he plays next (None: the track is done, or the stage is not open)."""
    goal = next((r for r in track if prog.cleared.get(r["key"], 0) <= 0), None)
    if goal is not None and goal["key"] in rf.LONG_COURSES and not prog.course_open(goal["key"]):
        return None
    return goal


def play(persona: str = "average", *, end_game: bool = True, runs_max: int = RUNS_MAX, side: bool = False, gauge: bool = True) -> Journey:
    """One player from a new save to the end of the track, then (``end_game``) to the last buy.
    ``side``: he also clears the Greenhouse when it opens (BUILD_TRIES). ``gauge``: he reads the
    hurt zone on the launcher's gauge (False: the player before the gauge had it)."""
    who = PERSONAS[persona]
    wal = RangeWallet()
    prog = wal.progress
    out = Journey(persona)
    tries_on: dict[str, int] = {}  # tries on each stage (his aim grows with them, and stays)
    fails = 0  # failed tries in a row since the last buy
    soft_cap: float | None = None
    last_buy_run = 0
    stage_key = ""
    track = [*rl.LEVELS, rf.LONG_COURSES["viaduct"]]
    while len(out.rows) < runs_max:
        goal = _next_stage(prog, track)
        if goal is None and not end_game:
            break
        offers = prog.next_buys(wal.cents / 100.0, n=1)
        if goal is None and not offers:
            break  # the track is done and all the kit is his
        want = offers[0] if offers else None
        field_open = prog.course_open("field")
        detour = goal is not None and field_open and fails >= STUCK and want is not None and want["price"] * 100 > wal.cents
        row = rf.LONG_COURSES["field"] if goal is None or detour else goal
        gh = rf.LONG_COURSES["greenhouse"]
        if side and prog.course_open("greenhouse") and prog.cleared.get("greenhouse", 0) <= 0:
            row = gh
        if row["key"] != stage_key:
            stage_key, soft_cap = row["key"], None
        tries = tries_on.get(row["key"], 0)
        launcher = "cannon" if prog.level("cannon") >= 1 else "sling"
        rec: dict[str, Any] = {"level": row["key"], "launcher": launcher, "result": "weak", "part": "", "share": 0.0,
                               "measures": {"distance_m": 10.0, "air_time_s": 1.0}}
        f = 0.0
        if row.get("endless"):
            dist, air = FIELD[(prog.level("cannon"), prog.level("glide"))]
            rec.update({"result": "field", "measures": {"distance_m": dist, "air_time_s": air, "peak_force_n": FIELD_FORCE_N}})
        elif row is gh:
            won = tries + 1 >= BUILD_TRIES[persona]
            d, air, force = GREENHOUSE_RUN
            rec.update({"launcher": "sling", "result": "clear" if won else "weak", "share": 1.0 if won else 0.0,
                        "measures": {"distance_m": d, "air_time_s": air, "peak_force_n": force if won else 0.0}})
            tries_on[row["key"]] = tries + 1
        else:
            carry = float(prog.damage_of(row["key"]).get("wall", {}).get("carry", 0.0)) if _has_barrier(row) else 0.0
            res = attempt(who, row, rp.kit_levels(prog.levels, prog.walls), tries, soft_cap=soft_cap, carry=carry, gauge=gauge)
            f, launcher = float(res["f"]), res["launcher"]
            need = 1.0 - carry
            rec.update({"launcher": launcher, "result": res["result"], "part": res["part"], "share": res["share"],
                        "launch": {"pull": res["pull"], "angle_deg": res["angle_deg"]}})
            mark = None
            if res["result"] != "clear" and res["why"] != "launch":
                if _has_barrier(row) and f >= rhit.CRACK_MIN_SHARE * need and res["share"] > 0.0:
                    mark = [0.0, min(0.99, f / need), 1.0]
            if res["result"] == "ko" and who["soft"]:
                soft_cap = SOFT * (float(res["limit"]) if res["why"] != "launch" else f)
            if _has_barrier(row):
                prog.note_damage(row["key"], [{"key": "wall", "force_n": f, "need_base": 1.0, "mark": mark}], rec["result"] == "clear")
            tries_on[row["key"]] = tries + 1
            # What the run measured: a weak run goes less far and hits less hard
            d, air, force = STAGE_RUN[row["key"]]
            k = 1.0 if rec["result"] != "weak" else max(0.3, float(rec["share"]))
            rec["measures"] = {"distance_m": d * (0.8 + 0.2 * k), "air_time_s": air, "peak_force_n": force * k}
        rec["gave"] = [] if rec["result"] not in ("ko", "pop") else [rec["part"] or "head"]
        money0 = wal.cents
        last = wal.settle(rec)
        medal_lines = [x for x in last["lines"] if x["kind"] == "medal"]
        n_run = len(out.rows) + 1
        if rec["result"] == "clear":
            out.cleared_at.setdefault(row["key"], n_run)
            fails = 0
            if row["key"] == track[-1]["key"]:
                out.track_runs = n_run
        elif rec["result"] != "field":
            fails += 1
        # The card: he buys its first offer while the wallet holds the price
        first = prog.next_buys(wal.cents / 100.0, n=1)
        entry = Row(n_run, row["key"], rec["result"], round(f, 2), (wal.cents - money0) / 100.0, 0.0,
                    f"{first[0]['key']} {first[0]['level']}" if first else "", float(first[0]["price"]) if first else 0.0)
        entry.medals = [str(x["text"]) for x in medal_lines]
        entry.medal_pay = sum(x["cents"] for x in medal_lines) / 100.0
        while True:
            offers = prog.next_buys(wal.cents / 100.0, n=1)
            if not offers or offers[0]["price"] * 100 > wal.cents:
                break
            o = offers[0]
            # The rule of a buy: his next try on the stage that he plays, before and after it
            nxt = _next_stage(prog, track)
            before = after = None
            if nxt is not None:
                n_tries = tries_on.get(nxt["key"], 0)
                cap = soft_cap if nxt["key"] == stage_key else None
                car = float(prog.damage_of(nxt["key"]).get("wall", {}).get("carry", 0.0))
                before = attempt(who, nxt, rp.kit_levels(prog.levels, prog.walls), n_tries, soft_cap=cap, carry=car, gauge=gauge)
            ok, _err, _res = wal.buy(o["key"])
            if not ok:
                break
            if nxt is not None:
                cap = None if rp.KIT[o["key"]]["kind"] == "gear" else cap
                after = attempt(who, nxt, rp.kit_levels(prog.levels, prog.walls), n_tries, soft_cap=cap, carry=car, gauge=gauge)
            dream = int(rp.KIT[o["key"]].get("dream", 0)) == int(o["level"])
            out.buys.append({"run": n_run, "key": o["key"], "level": int(o["level"]), "price": float(o["price"]),
                             "gap": n_run - last_buy_run, "dream": dream, "name": o["tier"] or o["name"],
                             "stage": nxt["key"] if nxt is not None else "", "before": before, "after": after})
            entry.bought.append(f"{o['tier'] or o['name']} ${o['price']:g}")
            last_buy_run = n_run
            fails = 0
            if rp.KIT[o["key"]]["kind"] == "gear":
                soft_cap = None  # new gear: he pulls as before
        entry.money = wal.cents / 100.0
        out.rows.append(entry)
    if not prog.next_buys(wal.cents / 100.0, n=1):
        out.all_bought_at = len(out.rows)
    return out


def worse_buys(j: Journey) -> list[str]:
    """The buys that made his next try worse on the stage that he plays: a lower result (a
    knock-out is under a weak try, a weak try under a clear), or less force with the same result.
    The rule of a buy: this list is empty."""
    out = []
    for b in j.buys:
        x, y = b.get("before"), b.get("after")
        if not x or not y:
            continue
        if (RANK[y["result"]], round(float(y["f"]), 6)) < (RANK[x["result"]], round(float(x["f"]), 6)):
            out.append(f"run {b['run']}: {b['name']} on {b['stage']}: {x['result']} {x['f']:.2f} -> {y['result']} {y['f']:.2f}")
    return out


def summary(j: Journey) -> dict[str, Any]:
    """The key numbers of a journey (the rules of the brief)."""
    track = [r for r in j.rows if not j.track_runs or r.run <= j.track_runs]
    buys_track = [b for b in j.buys if not j.track_runs or b["run"] <= j.track_runs]
    shares = [r.pay / r.want_price for r in track if r.want_price > 0]
    plain = [b for b in j.buys if not b["dream"]]
    dream = [b for b in j.buys if b["dream"]]
    return {
        "persona": j.persona,
        "first_buy_run": j.buys[0]["run"] if j.buys else 0,
        "track_runs": j.track_runs,
        "track_buys": len(buys_track),
        "runs_per_buy": round(len(track) / max(1, len(buys_track)), 2),
        "pay_share_mean": round(sum(shares) / max(1, len(shares)), 3),
        "pay_share_of_prices": round(sum(r.pay for r in track) / max(1.0, sum(b["price"] for b in buys_track)), 3),
        "gap_max": max((b["gap"] for b in plain), default=0),
        "gap_max_item": max(plain, key=lambda b: b["gap"])["name"] if plain else "",
        "dream_gaps": {b["name"]: b["gap"] for b in dream},
        "cleared_at": dict(j.cleared_at),
        "all_bought_at": j.all_bought_at,
        "runs": len(j.rows),
        # The goal ladders: the run of the first medal, the medals on the track and in all, their pay
        "first_medal_run": next((r.run for r in j.rows if r.medals), 0),
        "medals_track": sum(len(r.medals) for r in track),
        "medals": sum(len(r.medals) for r in j.rows),
        "medal_pay_track": sum(r.medal_pay for r in track),
        "medal_pay": sum(r.medal_pay for r in j.rows),
        "medal_gap_max": _medal_gap(j),
        # The rule of a buy, and the knock-outs of the journey (at the launcher, and all)
        "worse_buys": worse_buys(j),
        "ko_runs": sum(1 for r in j.rows if r.result == "ko"),
        "buy_order": [b["name"] for b in j.buys],
    }


def _medal_gap(j: Journey) -> int:
    """The longest row of runs with no new medal, up to the last medal of the journey."""
    runs = [r.run for r in j.rows if r.medals]
    return max((b - a for a, b in zip([0, *runs], runs)), default=0)


def table(j: Journey) -> str:
    lines = [f"{'run':>3s}  {'where':8s} {'result':6s} {'force':>5s} {'pay':>6s} {'wallet':>7s}  bought / next"]
    for r in j.rows:
        what = "; ".join(r.bought) if r.bought else (f"(saves for {r.want} ${r.want_price:g})" if r.want else "")
        if r.medals:
            what += "  + " + ", ".join(r.medals)
        lines.append(f"{r.run:3d}  {r.where:8s} {r.result:6s} {r.f:5.2f} {r.pay:6.0f} {r.money:7.0f}  {what}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--persona", default="average", choices=tuple(PERSONAS))
    ap.add_argument("--all", action="store_true", help="the key numbers of each persona")
    ap.add_argument("--no-gauge", action="store_true", help="the player before the gauge had the hurt zone")
    args = ap.parse_args()
    if args.all:
        for name in PERSONAS:
            print(summary(play(name, gauge=not args.no_gauge)))
        return 0
    j = play(args.persona, gauge=not args.no_gauge)
    print(table(j))
    print(summary(j))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
