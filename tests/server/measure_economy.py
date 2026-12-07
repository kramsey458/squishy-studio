"""Measure what a player earns in the first 60 s (CPU stand-in, scripted player).

Usage:
    python tests/server/measure_economy.py                    # the log and a summary
    python tests/server/measure_economy.py --json             # the summary as JSON
    python tests/server/measure_economy.py --player repeat    # one trick, again and again
    python tests/server/measure_economy.py --player idle      # no input at all
    python tests/server/measure_economy.py --room 1.3,1.5     # in another room (width,height in m)
    python tests/server/measure_economy.py --table            # the calibration table (docs/GAME.md §10.8)
    python tests/server/measure_economy.py --table --backend server.toy_backend:ToyBackend --seconds 600

The calibration table runs each scripted player (varied, charged_bowling,
repeat, progressor) on the backend and prints, per player: the force and
impulse of the paid hits (10th, 50th and 90th percentile and the top), the
pay per minute, and the time to each purchase. Any backend that gives a
``force_report`` (or none: the economy then builds one) works. Use it to
set the calibration block (server/economy.py, CALIBRATION) of a new backend.

The "varied" player does what a curious new player does in the web preview:
flings Boop at the walls and the ceiling, pokes, taps the ball and the crate
at Boop, and buys the next tool when it can. The "repeat" player flings the
head at the same wall every 3 s. The "idle" player does nothing. Every action goes through the real wire messages. The
numbers are those of the CPU stand-in (docs/GAME.md says which are estimates).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from economy_sim import REPO_ROOT, Player, make_core  # noqa: E402

from server.protocol import (  # noqa: E402
    REWARD_AIR,
    room_box,
    REWARD_COMBO,
    REWARD_COMBO_SHIFT,
    REWARD_FRESH_SHIFT,
    REWARD_NEW_WAY,
    REWARD_PUSH,
    REWARD_RECORD,
    REWARD_STRETCH,
    REWARD_TIRED,
)

# (start time in s, action, arguments)
SCRIPT: list[tuple[float, str, tuple]] = [
    (1.0, "fling", ("head", (0.9, 0.35, 0.0))),
    (4.0, "poke", ("torso",)),
    (4.6, "poke", ("head",)),
    (5.2, "poke", ("leg_l",)),
    (6.0, "toy", (3, "head")),
    (7.0, "toy", (3, "torso")),
    (8.0, "toy", (3, "torso")),
    (9.5, "toy", (4, "head")),
    (11.0, "toy", (4, "torso")),
    (13.0, "fling", ("torso", (-0.9, 0.3, 0.0))),
    (16.0, "fling", ("head", (0.0, 0.9, 0.0))),
    (19.0, "fling", ("arm_l", (0.9, 0.3, 0.0))),
    (22.0, "poke", ("head",)),
    (22.3, "poke", ("head",)),
    (22.6, "poke", ("head",)),
    (24.0, "fling", ("leg_l", (-0.8, 0.6, 0.0))),
    (27.0, "toy", (3, "head")),
    (28.0, "toy", (3, "head")),
    (30.0, "buy", ()),
    (31.0, "toy", (5, "torso")),
    (33.0, "toy", (5, "head")),
    (35.0, "fling", ("head", (0.9, 0.35, 0.0))),
    (38.0, "fling", ("head", (-0.9, 0.35, 0.0))),
    (41.0, "fling", ("torso", (0.0, 0.9, 0.0))),
    (44.0, "fling", ("pelvis", (0.7, 0.7, 0.0))),
    (47.0, "toy", (4, "head")),
    (48.5, "toy", (4, "leg_r")),
    (50.0, "poke", ("arm_r",)),
    (50.5, "poke", ("pelvis",)),
    (52.0, "toy", (5, "leg_l")),
    (54.0, "buy", ()),
    (55.0, "fling", ("head", (0.9, 0.35, 0.0))),
    (58.0, "toy", (3, "head")),
]


# A player who only throws the bowling ball at full charge: hold it still on
# Boop's torso for 1.1 s, let go, again every 1.6 s. The ball is unlocked at
# the start. The room is cleared after every 8 throws (the room holds 32 props).
CHARGED_BOWLING: list[tuple[float, str, tuple]] = [(0.0, "unlock", (5,))]
for _k in range(36):
    CHARGED_BOWLING.append((1.0 + 1.6 * _k, "charge", (5, "torso", 1.1)))
    if _k % 8 == 7:
        CHARGED_BOWLING.append((1.0 + 1.6 * _k + 1.5, "clear", ()))

SCRIPTS: dict[str, list[tuple[float, str, tuple]]] = {
    "varied": SCRIPT,
    "charged_bowling": CHARGED_BOWLING,
    "repeat": [(1.0 + 3.0 * k, "fling", ("head", (0.9, 0.35, 0.0))) for k in range(20)],
    "idle": [],
}


def flag_text(a: int) -> str:
    tags = []
    if a & REWARD_PUSH:
        tags.append("push")
    if a & REWARD_STRETCH:
        tags.append("stretch")
    if a & REWARD_NEW_WAY:
        tags.append("NEW")
    if a & REWARD_RECORD:
        tags.append("RECORD")
    if a & REWARD_COMBO:
        tags.append(f"combo{(a >> REWARD_COMBO_SHIFT) & 0xFF}")
    if a & REWARD_AIR:
        tags.append("air")
    if a & REWARD_TIRED:
        tags.append("tired")
    tags.append(f"fresh{((a >> REWARD_FRESH_SHIFT) & 0xFF) / 255:.2f}")
    return " ".join(tags)


def run(
    seconds: float = 60.0,
    verbose: bool = True,
    player: str = "varied",
    room: tuple[float, float] | None = None,
) -> dict:
    backend = None
    if room is not None:
        from server.toy_backend import ToyBackend

        room_min, room_max = room_box(room[0], room[1])
        backend = ToyBackend(repo_root=REPO_ROOT, seed=7, room_min=room_min, room_max=room_max)
    core = make_core(backend, seed=7)
    room_hello = {"min": list(core.caps.room_min), "max": list(core.caps.room_max)}
    p = Player(core)
    p.wait(1.0)
    bought: list[tuple[float, str, int]] = []
    for start, action, args in SCRIPTS[player]:
        if start >= seconds:
            break
        if core.sim_time < start:
            p.wait(start - core.sim_time)
        if action == "fling":
            p.grab_fling(args[0], args[1])
        elif action == "poke":
            p.poke(args[0])
        elif action == "toy":
            if args[0] in core.unlocked_tools:
                p.tap_toy(args[0], args[1])
        elif action == "unlock":
            p.command({"cmd": "restore_unlocks", "tools": list(args)})
        elif action == "charge":
            if args[0] in core.unlocked_tools:
                p.charge_toy(args[0], args[1], args[2])
        elif action == "clear":
            p.command({"cmd": "clear_props"})
        elif action == "buy":
            nxt = core.economy.scene_payload(core.unlocked_tools, core.sandbox)["next"]
            if nxt is not None:
                rep = p.command({"cmd": "buy", "tool": nxt})
                if rep.get("ok"):
                    item = core.economy.catalog.items[nxt]
                    bought.append((round(core.sim_time, 2), item.name, item.price))
    if core.sim_time < seconds:
        p.wait(seconds - core.sim_time)

    if verbose:
        for t, ev in p.rewards:
            print(
                f"t={t:6.2f}s  +${ev.magnitude:6.2f}  F={ev.param:7.0f} N  J={ev.vec[0]:6.2f} N·s  "
                f"v={ev.vec[1]:5.2f} m/s  bal=${ev.b / 100:7.2f}  {flag_text(ev.a)}"
            )
    marks = {}
    for m in (15, 30, 45, 60):
        if m <= seconds:
            marks[f"{m}s"] = round(p.earned_between(0.0, float(m)), 2)
    summary = {
        "player": player,
        "room": room_hello,
        "seconds": seconds,
        "earned_dollars": round(core.economy.ledger.earned_cents / 100, 2),
        "balance_dollars": round(core.economy.ledger.balance_cents / 100, 2),
        "earned_by_time": marks,
        "rewards": len(p.rewards),
        "discoveries": len(core.economy.profile.discoveries),
        "records": core.economy.profile.records,
        "bought": bought,
        "economy_errors": core.economy.errors,
    }
    core.shutdown()
    return summary


def make_backend(spec: str, *, seed: int, room: tuple[float, float] | None):
    """A backend from "package.module:Class" (default: the CPU stand-in)."""
    import importlib

    mod_name, _, cls_name = spec.partition(":")
    cls = getattr(importlib.import_module(mod_name), cls_name or "ToyBackend")
    kw: dict = {"repo_root": REPO_ROOT, "seed": seed}
    if room is not None:
        lo, hi = room_box(room[0], room[1])
        kw.update(room_min=lo, room_max=hi)
    return cls(**kw)


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))]


def calibration_table(seconds: float, backend_spec: str, room: tuple[float, float] | None, seed: int = 7) -> list[dict]:
    """One row per scripted player: force and impulse of paid hits, pay per minute, time to each purchase."""
    from ramp_gates import Progressor

    from server.protocol import REWARD_GOAL, REWARD_HIT, REWARD_RANK, REWARD_STAR

    rows = []
    for player in ("varied", "charged_bowling", "repeat", "progressor"):
        core = make_core(make_backend(backend_spec, seed=seed, room=room), seed=seed)
        p = Progressor(core)
        p.wait(1.0)
        bought: list[tuple[float, str]] = []
        if player == "progressor":
            while core.sim_time < seconds:
                p.do(p.choose())
                n = len(p.buys)
                p.buy_next()
                for b in p.buys[n:]:
                    bought.append((b[0], b[2]))
                p.wait(0.9)
        else:
            script = SCRIPTS[player]
            lap = 0
            while core.sim_time < seconds:
                if not script:
                    p.wait(seconds - core.sim_time)
                    break
                for start, action, args in script:
                    t0 = lap * 60.0 + start
                    if t0 >= seconds:
                        break
                    if core.sim_time < t0:
                        p.wait(t0 - core.sim_time)
                    if action == "fling":
                        p.grab_fling(args[0], args[1])
                    elif action == "poke":
                        p.poke(args[0])
                    elif action == "toy" and args[0] in core.unlocked_tools:
                        p.tap_toy(args[0], args[1])
                    elif action == "unlock":
                        p.command({"cmd": "restore_unlocks", "tools": list(args)})
                    elif action == "charge" and args[0] in core.unlocked_tools:
                        p.charge_toy(args[0], args[1], args[2])
                    elif action == "clear":
                        p.command({"cmd": "clear_props"})
                    elif action == "buy":
                        nxt = core.economy.scene_payload(core.unlocked_tools, core.sandbox)["next"]
                        if nxt is not None and p.command({"cmd": "buy", "tool": nxt}).get("ok"):
                            bought.append((round(core.sim_time, 1), core.economy.catalog.items[nxt].name))
                lap += 1
                if core.sim_time < min(seconds, lap * 60.0):
                    p.wait(min(seconds, lap * 60.0) - core.sim_time)
        hits = [ev for _t, ev in p.rewards if ev.a & REWARD_HIT and not ev.a & (REWARD_GOAL | REWARD_STAR | REWARD_RANK)]
        forces = [float(ev.param) for ev in hits]
        impulses = [float(ev.vec[0]) for ev in hits]
        minutes = max(1e-9, (core.sim_time - 1.0) / 60.0)
        rows.append(
            {
                "player": player,
                "seconds": round(core.sim_time, 1),
                "paid_hits": len(hits),
                "force_n": {q: round(pct(forces, v), 1) for q, v in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9))} | {"max": round(max(forces, default=0.0), 1)},
                "impulse_ns": {q: round(pct(impulses, v), 2) for q, v in (("p10", 0.1), ("p50", 0.5), ("p90", 0.9))} | {"max": round(max(impulses, default=0.0), 2)},
                "pay_per_min": round(core.economy.ledger.earned_cents / 100.0 / minutes, 2),
                "bought": [(round(t, 1), name) for t, name in bought],
            }
        )
        core.shutdown()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--player", choices=sorted(SCRIPTS), default="varied")
    ap.add_argument("--room", default=None, metavar="WIDTH,HEIGHT", help="room size in m (default: the default room)")
    ap.add_argument("--table", action="store_true", help="the calibration table of all scripted players")
    ap.add_argument("--backend", default="server.toy_backend:ToyBackend", help="package.module:Class of the backend")
    args = ap.parse_args()
    room = None
    if args.room:
        w, h = (float(v) for v in args.room.split(","))
        room = (w, h)
    if args.table:
        rows = calibration_table(args.seconds, args.backend, room)
        if args.json:
            print(json.dumps(rows, indent=1))
            return 0
        print(f"backend {args.backend}, {args.seconds:g} s, room {args.room or 'default'}")
        print(f"{'player':16} {'hits':>5} {'force N p10/p50/p90/max':>28} {'impulse N·s p10/p50/p90/max':>30} {'$/min':>8}")
        for r in rows:
            f, j = r["force_n"], r["impulse_ns"]
            print(
                f"{r['player']:16} {r['paid_hits']:5d} {f['p10']:6.0f}/{f['p50']:6.0f}/{f['p90']:6.0f}/{f['max']:7.0f} "
                f"{j['p10']:7.2f}/{j['p50']:6.2f}/{j['p90']:6.2f}/{j['max']:7.2f} {r['pay_per_min']:8.2f}"
            )
        for r in rows:
            if r["bought"]:
                print(f"{r['player']}: " + ", ".join(f"{name} at {t:g} s" for t, name in r["bought"]))
        return 0
    summary = run(args.seconds, verbose=not args.json, player=args.player, room=room)
    print(json.dumps(summary, indent=None if args.json else 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
