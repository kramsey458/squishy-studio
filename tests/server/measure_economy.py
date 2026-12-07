"""Measure what a player earns in the first 60 s (CPU stand-in, scripted player).

Usage:
    python tests/server/measure_economy.py                    # the log and a summary
    python tests/server/measure_economy.py --json             # the summary as JSON
    python tests/server/measure_economy.py --player repeat    # one trick, again and again
    python tests/server/measure_economy.py --player idle      # no input at all
    python tests/server/measure_economy.py --room 1.3,1.5     # in another room (width,height in m)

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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--player", choices=sorted(SCRIPTS), default="varied")
    ap.add_argument("--room", default=None, metavar="WIDTH,HEIGHT", help="room size in m (default: the default room)")
    args = ap.parse_args()
    room = None
    if args.room:
        w, h = (float(v) for v in args.room.split(","))
        room = (w, h)
    summary = run(args.seconds, verbose=not args.json, player=args.player, room=room)
    print(json.dumps(summary, indent=None if args.json else 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
