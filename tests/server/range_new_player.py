"""A scripted new player on the Range for N minutes of game time (docs/GAME.md §11.3, the decisive test).

The plain rule:
- launch at a full pull at LAUNCH_DEG;
- hold (spread) from the top of the arc, so the skin glides;
- let go (tuck) when the next wall that stands is close below and a tucked dive
  reaches it (or when the wall is near): the dive turns height into speed, so
  it hits harder;
- after wall 1: Rubber, and stay spread for the landing, so Boop skips;
- puff when the kit has puffs: into a standing wall just before the hit, else on
  the way down;
- after the card: tap the card's one buy while the money is there (one buy is 2 s): the
  cheapest next level, or the Sling first after a stop at a standing wall.

Time model of one run: aim AIM_S + the simulated flight + the card CARD_S + BUY_S for each buy.
Prints one line per run and a short summary; --json writes all rows.

Usage: python tests/server/range_new_player.py [--minutes 10] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from economy_sim import Player, make_core  # noqa: E402
from server import range_progress as rp  # noqa: E402

TICK_HZ = 60
AIM_S = 1.5
CARD_S = 1.0
BUY_S = 2.0
LAUNCH_DEG = 35.0
TUCK_BEFORE_M = 7.0  # let go at least this far before a wall that stands
DIVE_REACH = 0.85  # the part of the drag-free reach that a tucked dive keeps (drag)
DIVE_SLOPE = 2.5  # tuck only when the wall is closer than this many times the height (a dive of 1 in 2.5)
PUFF_BEFORE_S = 0.35  # puff into a wall this long before the hit
G = 9.81
RUBBER = 2


class Pilot:
    """The plain rule in the air, one step at a time (the new player and measure_range_walls.py use it)."""

    def __init__(self) -> None:
        self.holding = False
        self.last_puff = -1.0
        self.t = 0.0

    def step(self, p: Any, rw: Any) -> None:
        com = rw._com
        v = rw._vcom
        x, h = float(com[0]), float(com[1]) - float(rw.room_min[1])
        vx, vy = float(v[0]), float(v[1])
        dive = False
        final = False  # the last moment before a standing wall: every puff now
        if rw.walls_broken < rp.wall_count():
            dx = rw.open_x + float(rp.WALLS[rw.walls_broken]["at_m"]) - x
            if dx > 0.0:
                # time to the ground on a drag-free arc from here, and how far that arc goes
                t_land = (vy + math.sqrt(max(0.0, vy * vy + 2.0 * G * max(0.0, h)))) / G
                reach = DIVE_REACH * max(0.0, vx) * t_land
                steep = dx < DIVE_SLOPE * max(0.0, h) + TUCK_BEFORE_M  # the wall is close below: a steep dive
                dive = dx < TUCK_BEFORE_M + 0.25 * max(0.0, vx) or (reach >= dx and steep)
                final = dive and dx < PUFF_BEFORE_S * max(1.0, vx)
        want_hold = (vy < 0.5 or self.holding) and not dive
        if want_hold != self.holding:
            p.command({"cmd": "range_hold", "on": want_hold})
            self.holding = want_hold
        # Puffs: into a standing wall, just before the hit (air drag takes a puff's speed back
        # within about a second); with no wall left, on the way down.
        if rw.puffs_left > 0:
            if final and self.t - self.last_puff > 0.04:
                p.command({"cmd": "range_puff"})
                self.last_puff = self.t
            elif rw.walls_broken >= rp.wall_count() and vy < 0.0 and h > 0.6 and self.t - self.last_puff > 0.4:
                p.command({"cmd": "range_puff"})
                self.last_puff = self.t
        p.tick(3)
        self.t += 3.0 / TICK_HZ


def run_session(minutes: float, *, quiet: bool = False) -> dict[str, Any]:
    core = make_core()
    p = Player(core)
    p.command({"cmd": "range", "on": True})
    p.wait(0.5)
    rw = core.backend._range
    eco = core.economy
    clock = 0.0
    rows: list[dict[str, Any]] = []
    rubber = False
    t_wall0 = time.time()
    while clock < minutes * 60.0:
        n = eco.range.runs + 1
        walls_before = eco.range.walls
        kit = {k: rp.format_value(k, rp.kit_value(k, eco.range.level(k), eco.range.walls)) for k in ("sling", "skin", "bounce")}
        if rp.kit_open("puff_count", eco.range.walls):  # closed in slice 1
            kit["puffs"] = f"{int(rp.kit_value('puff_count', eco.range.level('puff_count'), eco.range.walls))}x{rp.kit_value('puff_power', eco.range.level('puff_power'), eco.range.walls):g}"
        if eco.range.walls >= 1 and not rubber:
            p.command({"cmd": "set_preset", "preset": RUBBER})
            rubber = True
            p.wait(0.3)
        money0 = eco.ledger.balance_cents
        a = math.radians(LAUNCH_DEG)
        res = p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": 1.0})
        if not res.get("ok", True) and rw.phase != "flight":
            p.command({"cmd": "range_again"})
            p.wait(0.5)
            continue
        pilot = Pilot()
        while rw.phase == "flight" and pilot.t < 70.0:
            pilot.step(p, rw)
        flight_t = pilot.t
        if rw.phase == "flight":
            p.command({"cmd": "range_end"})
        p.tick(2)
        last = eco.range_last or {}
        lr = rw.last_run or {}
        meas = lr.get("measures", {})
        pay = (eco.ledger.balance_cents - money0) / 100.0
        clock += AIM_S + flight_t + CARD_S
        bought = []
        while True:
            # the card's one tap (server/range_progress.py next_buys: the Sling first after a stop at a wall)
            nxt = eco.range.next_buys(eco.ledger.balance_cents / 100.0, n=1)
            if not nxt or nxt[0]["price"] * 100 > eco.ledger.balance_cents:
                break
            r = p.command({"cmd": "buy", "range": nxt[0]["key"]})
            if not r.get("ok", False):
                break
            bought.append(f"{nxt[0]['name']} {nxt[0]['next']} (${nxt[0]['price']:g})")
            clock += BUY_S
        nxt = eco.range.next_buys(eco.ledger.balance_cents / 100.0, n=1)
        walls = lr.get("walls", [])
        row = {
            "run": n,
            "time_s": round(clock, 1),
            "kit": kit,
            "distance_m": round(float(meas.get("distance_m", 0.0)), 1),
            "air_s": round(float(meas.get("air_time_s", 0.0)), 2),
            "hits": {int(w["wall"]): float(w["force_n"]) for w in walls},
            "skips": int(meas.get("skips", 0)),
            "puffs": int(meas.get("puffs", 0)),
            "walls": [f"{w['wall']}:{w['force_n'] / 1000:.2f}kN{'!' if w['broke'] else ''}" for w in walls],
            "pay": round(pay, 2),
            "lines": [(x["kind"], x["key"], round(x["cents"] / 100, 2)) for x in last.get("lines", [])],
            "money": round(eco.ledger.balance_cents / 100.0, 2),
            "bought": bought,
            "next_in_runs": nxt[0]["runs"] if nxt else None,
            "walls_broken": eco.range.walls,
            "flight_s": round(flight_t, 2),
        }
        if walls_before != eco.range.walls:
            row["broke"] = eco.range.walls
        rows.append(row)
        if not quiet:
            print(
                f"run {n:3d} {clock / 60:5.2f} min  {row['distance_m']:6.1f} m  skips {row['skips']}  walls {' '.join(row['walls']) or '-':18s}"
                f" pay ${pay:7.2f}  money ${row['money']:8.2f}  next in {row['next_in_runs']}  kit {kit}  bought {bought}",
                flush=True,
            )
        p.command({"cmd": "range_again"})
        p.tick(2)
    return {
        "minutes": minutes,
        "runs": len(rows),
        "walls": eco.range.walls,
        "best_m": round(eco.range.best_m, 1),
        "money": round(eco.ledger.balance_cents / 100.0, 2),
        "buys": sum(len(r["bought"]) for r in rows),
        "max_runs_to_next_buy": _max_gap(rows),
        "buys_that_show": _shows(rows),
        "wall_runs": {f"wall{k}": next((r["run"] for r in rows if r.get("broke") == k), None) for k in range(1, rp.wall_count() + 1)},
        "compute_s": round(time.time() - t_wall0, 1),
        "rows": rows,
    }


SHOW_M = 1.0  # a flight this much longer shows
SHOW_HIT = 1.05  # a hit on the same wall this much harder shows (the wall's meter moves)


def _shows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Each buy must show on the next run (docs/MVP.md): a longer flight or a harder hit.

    The pilot flies the same plain rule at the same angle each run, so the run after a buy
    differs from the run before it only by what was bought. A run that breaks a wall shows.
    """
    seen = shown = 0
    misses: list[str] = []
    for a, b in zip(rows, rows[1:]):
        if not a["bought"]:
            continue
        seen += 1
        longer = b["distance_m"] >= a["distance_m"] + SHOW_M
        same = set(a["hits"]) & set(b["hits"])
        harder = any(b["hits"][w] >= SHOW_HIT * a["hits"][w] for w in same)
        broke = b["walls_broken"] > a["walls_broken"]
        if longer or harder or broke:
            shown += 1
        else:
            misses.append(f"run {b['run']} after {', '.join(a['bought'])}")
    return {"buys": seen, "shown": shown, "misses": misses}


def _max_gap(rows: list[dict[str, Any]]) -> int:
    """The most runs in a row with no buy (the test: never more than 3)."""
    gap = best = 0
    for r in rows:
        if r["bought"]:
            gap = 0
        else:
            gap += 1
            best = max(best, gap)
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--json", type=str, default="")
    args = ap.parse_args()
    rep = run_session(args.minutes)
    short = {k: v for k, v in rep.items() if k != "rows"}
    print(json.dumps(short, indent=1))
    if args.json:
        Path(args.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
