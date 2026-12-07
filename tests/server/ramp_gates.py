"""Gates of the progress ramp (docs/GAME.md §10.8 and §10.10): scripted players and the numbers R1 to R5.

Usage:
    python tests/server/ramp_gates.py run --player progressor --minutes 120 --out out/gates/prog.json
    python tests/server/ramp_gates.py run --player varied --minutes 10 --room 1.3,1.5 --out out/gates/v13.json
    python tests/server/ramp_gates.py run --player idle --minutes 10 --out out/gates/idle.json
    python tests/server/ramp_gates.py run --player progressor --sandbox --minutes 1 --out out/gates/sand.json
    python tests/server/ramp_gates.py report out/gates/*.json

Players (every action goes through the real INPUT and COMMAND messages):

- "progressor": plays like a player who wants the next thing. It varies its
  play over everything it owns, works on its goals every second action, and
  buys the cheapest next step (the one the HUD shows first) when it can.
- "varied": the 60 s script of measure_economy.py, again every minute.
- "idle": no input at all.

"run" writes a trace (JSON). "report" reads traces and prints the gates.
The numbers are those of the CPU stand-in.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from economy_sim import REPO_ROOT, Player, make_core  # noqa: E402
from measure_economy import SCRIPT  # noqa: E402

from server.economy import MAX_MONEY_CENTS  # noqa: E402
from server.protocol import room_box  # noqa: E402
from server.ramp import short_number  # noqa: E402

PARTS = ("head", "torso", "pelvis", "arm_l", "leg_r", "arm_r", "leg_l")
GOAL_PART = {"head": "head", "torso": "torso", "pelvis": "pelvis", "arm": "arm_l", "leg": "leg_r"}
FLING = {
    "right": (0.9, 0.35, 0.0),
    "left": (-0.9, 0.35, 0.0),
    "ceiling": (0.0, 0.95, 0.0),
    "diag": (0.7, 0.7, 0.0),
}
TOY_IDS = {"ball": 3, "crate": 4, "bowling_ball": 5}
# What a "something new" event is (gate R1). A plain new best ("record") is
# counted apart: it is shown, but it is not a step of the ramp.
NEW_KINDS = ("tool", "upgrade", "goal", "rank", "star")


@dataclass
class Progressor(Player):
    """A player who wants the next thing (see the module text)."""

    k: int = 0
    rot: int = 0
    toys_out: int = 0
    news: list[list[Any]] = field(default_factory=list)
    buys: list[list[Any]] = field(default_factory=list)
    first_input_t: float | None = None
    buy_on: bool = True

    # -- the wire, with the news of each tick --------------------------------

    def tick(self, n: int = 1) -> None:
        eco = self.core.economy
        for _ in range(n):
            Player.tick(self, 1)
            if eco.last_news:
                t = round(self.core.sim_time, 3)
                for item in eco.last_news:
                    self.news.append([t, item.kind, item.key])
                eco.last_news = []

    def send_input(self, target, *, buttons, tool, pick_vertex=0xFFFFFFFF):  # type: ignore[override]
        if self.first_input_t is None and buttons:
            self.first_input_t = round(self.core.sim_time, 3)
        Player.send_input(self, target, buttons=buttons, tool=tool, pick_vertex=pick_vertex)

    # -- what it owns --------------------------------------------------------

    def owned(self) -> set[str]:
        return self.core.economy.owned_names(self.core.unlocked_tools)

    def toy_ids(self) -> list[int]:
        own = self.owned()
        return [i for n, i in TOY_IDS.items() if n in own]

    # -- actions -------------------------------------------------------------

    def part(self) -> str:
        self.rot += 1
        return PARTS[self.rot % len(PARTS)]

    def do(self, action: tuple) -> None:
        kind = action[0]
        if kind == "fling":
            self.grab_fling(action[1], FLING[action[2]])
        elif kind == "toy":
            self.tap_toy(action[1], action[2])
            self.toys_out += 1
        elif kind == "charge":
            self.charge_toy(action[1], action[2], 0.9)
            self.toys_out += 1
        elif kind == "pokes":
            for p in action[1]:
                self.poke(p)
                self.wait(0.12)
        elif kind == "bat":
            self.press_hold(action[1], (0.35, 0.1, 0.0), 0.35, tool=6)
        elif kind == "held":
            self.press_hold(action[1], (0.9, 0.0, 0.0), 0.6, tool=0)
        elif kind == "airhit":
            self.grab_fling(action[1], FLING["ceiling"])
            self.wait(0.25)
            toys = self.toy_ids()
            if toys:
                self.tap_toy(toys[-1], action[1])
                self.toys_out += 1
            else:
                self.poke(action[1])
        elif kind == "pin":
            v, p = self.part_vertex(action[1])
            self.send_input(p, buttons=1, tool=2, pick_vertex=v)
            self.tick(1)
            self.send_input(p, buttons=0, tool=2)
            self.tick(2)
            self.grab_fling(action[2], FLING["right"])
            self.wait(0.6)
            toys = self.toy_ids()
            if toys:
                self.tap_toy(toys[0], action[2])
                self.toys_out += 1
            self.wait(0.4)
            self.command({"cmd": "clear_pins"})
        elif kind == "law":
            mode = action[1]
            if mode == "slow":
                self.command({"cmd": "set_time_scale", "value": 0.35})
            else:
                self.command({"cmd": "set_gravity", "mode": mode})
            self.wait(0.4)
            self.do(action[2])
            self.wait(1.0)
            if mode == "slow":
                self.command({"cmd": "set_time_scale", "value": 1.0})
            else:
                self.command({"cmd": "set_gravity", "mode": "normal"})
        elif kind == "ray":
            self.press_hold(action[2], (0.0, 0.0, 0.0), 0.4, tool=action[1])
            toys = self.toy_ids()
            if toys:
                self.tap_toy(toys[0], action[2])
                self.toys_out += 1
        elif kind == "place":
            c = self.last_pos.mean(axis=0) if self.last_pos is not None else (0.0, 0.4, 0.0)
            self.place_at(action[1], (float(c[0]) + 0.35, float(c[1]), float(c[2])))
            self.wait(2.0)
            self.command({"cmd": "clear_tools"})
        if self.toys_out >= 8:
            self.command({"cmd": "clear_props"})
            self.toys_out = 0

    def goal_action(self, g: Any) -> tuple | None:
        own = self.owned()
        toys = self.toy_ids()
        fam, thing = g.family, g.thing
        p = self.part()
        if fam == "toy":
            if thing in TOY_IDS and thing in own:
                return ("toy", TOY_IDS[thing], p)
            if thing == "bat" and "bat" in own:
                return ("bat", p)
        elif fam == "plane":
            return ("fling", p, {"wall": "right" if self.k % 4 else "left", "ceiling": "ceiling", "floor": "diag"}.get(thing, "right"))
        elif fam == "part":
            gp = GOAL_PART.get(thing, "head")
            return ("toy", toys[self.k % len(toys)], gp) if toys and self.k % 3 else ("fling", gp, "right")
        elif fam == "from":
            return ("fling", p, {"above": "ceiling", "below": "diag", "left": "left", "right": "right"}.get(thing, "right"))
        elif fam == "ctx":
            inner = ("toy", toys[0], p) if toys else ("fling", p, "right")
            if thing == "pinned" and "pin" in own:
                return ("pin", "torso", "head")
            if thing == "slow" and "slow_motion" in own:
                return ("law", "slow", inner)
            if thing == "flipped" and "gravity_flip" in own:
                return ("law", "flip", ("fling", p, "diag"))
            if thing == "zero_g" and "zero_g" in own:
                return ("law", "zero", ("fling", p, "right"))
            if thing == "frozen" and "freeze_ray" in own:
                return ("ray", 12, p)
            if thing == "held":
                return ("held", p)
        elif fam == "combo":
            return ("pokes", ("head", "torso", "head", "pelvis", "head", "torso")[: max(3, min(6, g.need + 1))])
        elif fam == "air":
            return ("airhit", p)
        elif fam == "big":
            if toys:
                return ("charge", toys[-1], "torso")
        return None

    def rotation(self) -> tuple:
        own = self.owned()
        toys = self.toy_ids()
        cat = ("fling", "toy", "pokes", "fling", "toy", "tool")[self.k % 6]
        p = self.part()
        if cat == "fling":
            dirs = list(FLING)
            return ("fling", p, dirs[(self.k // 6 + self.rot) % len(dirs)])
        if cat == "toy" and toys:
            t = toys[(self.k // 3) % len(toys)]
            return ("charge", t, p) if (self.k // 6) % 3 == 2 else ("toy", t, p)
        if cat == "pokes":
            return ("pokes", (p, "head", "torso"))
        tools: list[tuple] = [("held", p)]
        if "bat" in own:
            tools.append(("bat", p))
        if "pin" in own:
            tools.append(("pin", "torso", p))
        inner = ("toy", toys[0], p) if toys else ("fling", p, "right")
        if "slow_motion" in own:
            tools.append(("law", "slow", inner))
        if "gravity_flip" in own:
            tools.append(("law", "flip", ("fling", p, "diag")))
        if "zero_g" in own:
            tools.append(("law", "zero", ("fling", p, "right")))
        if "freeze_ray" in own:
            tools.append(("ray", 12, p))
        if "soften_ray" in own:
            tools.append(("ray", 13, p))
        if "fan" in own:
            tools.append(("place", 10))
        if "vortex" in own:
            tools.append(("place", 11))
        if "shockwave" in own:
            tools.append(("place", 16))
        return tools[(self.k // 6) % len(tools)]

    def choose(self) -> tuple:
        self.k += 1
        if self.k % 2 == 0:
            goals = sorted(self.core.economy.ramp.state.goals, key=lambda g: {"try": 0, "skill": 1, "long": 2, "run": 3}[g.slot])
            for g in goals:
                a = self.goal_action(g)
                if a is not None:
                    return a
        return self.rotation()

    # -- buying ----------------------------------------------------------------

    def buy_next(self) -> None:
        eco = self.core.economy
        for _ in range(4):
            steps = eco.steps(self.core.unlocked_tools)
            if not steps or eco.ledger.balance_cents < int(round(steps[0]["price"] * 100)):
                return
            s = steps[0]
            payload = {"cmd": "buy", "tool": s["id"]} if s["type"] == "tool" else {"cmd": "buy", "upgrade": s["key"]}
            rep = self.command(payload)
            if not rep.get("ok"):
                return
            t = round(self.core.sim_time, 3)
            self.buys.append([t, s["type"], s.get("name", ""), s["price"]])
            self.news.append([t, "tool" if s["type"] == "tool" else "upgrade", s.get("name", "")])


def run(player: str, minutes: float, *, room: tuple[float, float] | None, seed: int, sandbox: bool, progress: bool) -> dict:
    backend = None
    if room is not None:
        from server.toy_backend import ToyBackend

        lo, hi = room_box(room[0], room[1])
        backend = ToyBackend(repo_root=REPO_ROOT, seed=seed, room_min=lo, room_max=hi)
    core = make_core(backend, seed=seed)
    p = Progressor(core)
    if sandbox:
        p.command({"cmd": "set_sandbox", "on": True})
    end = minutes * 60.0
    p.wait(1.0)
    samples_bad = 0
    samples = 0
    steps_empty = 0
    two_steps_missing = 0
    goals_missing = 0
    max_short = 0
    nan_found = False
    next_sample = 0.0
    wall0 = time.time()
    next_print = 60.0
    lap = 0
    script_i = 0

    def sample() -> None:
        nonlocal samples, samples_bad, steps_empty, two_steps_missing, goals_missing, max_short, nan_found
        eco = core.economy
        samples += 1
        steps = eco.steps(core.unlocked_tools)
        goals = eco.ramp.state.goals
        if not steps:
            steps_empty += 1
        if len(steps) < 2:
            two_steps_missing += 1
        if len(goals) < 3 and not sandbox:
            goals_missing += 1
        nums = [eco.ledger.balance_cents / 100.0, eco.ramp.pay_now_per_min(), eco.ramp.state.push, eco.ramp.pay_factor()]
        nums += [s["price"] for s in steps[:2]]
        for x in nums:
            if not math.isfinite(float(x)):
                nan_found = True
            max_short = max(max_short, len(short_number(float(x))))
        if eco.ledger.balance_cents >= MAX_MONEY_CENTS:
            samples_bad += 1

    while core.sim_time < end:
        if core.sim_time >= next_sample:
            sample()
            next_sample += 5.0
        if progress and core.sim_time >= next_print:
            print(
                f"[{player}] {core.sim_time / 60:5.1f} min  ${core.economy.ledger.balance_cents / 100:,.2f}  "
                f"rank {core.economy.ramp.rank()}  wall {time.time() - wall0:5.0f} s",
                file=sys.stderr,
                flush=True,
            )
            next_print += 60.0
        if player == "idle":
            p.wait(min(5.0, end - core.sim_time))
            continue
        if player == "varied":
            start, action, args = SCRIPT[script_i]
            t0 = lap * 60.0 + start
            if core.sim_time < t0:
                p.wait(min(t0 - core.sim_time, end - core.sim_time))
                if core.sim_time >= end:
                    break
            if action == "fling":
                p.grab_fling(args[0], args[1])
            elif action == "poke":
                p.poke(args[0])
            elif action == "toy" and args[0] in core.unlocked_tools:
                p.tap_toy(args[0], args[1])
                p.toys_out += 1
            elif action == "buy":
                nxt = core.economy.scene_payload(core.unlocked_tools, core.sandbox)["next"]
                if nxt is not None and p.command({"cmd": "buy", "tool": nxt}).get("ok"):
                    item = core.economy.catalog.items[nxt]
                    p.buys.append([round(core.sim_time, 3), "tool", item.name, float(item.price)])
                    p.news.append([round(core.sim_time, 3), "tool", item.name])
            if p.toys_out >= 8:
                p.command({"cmd": "clear_props"})
                p.toys_out = 0
            script_i += 1
            if script_i >= len(SCRIPT):
                script_i = 0
                lap += 1
            continue
        # progressor
        p.do(p.choose())
        p.buy_next()
        p.wait(0.9)
    sample()

    eco = core.economy
    per_min = [0.0] * int(math.ceil(minutes))
    for t, ev in p.rewards:
        i = int(t // 60.0)
        if 0 <= i < len(per_min):
            per_min[i] += float(ev.magnitude)
    first_reward = next((t for t, ev in p.rewards if ev.magnitude > 0), None)
    trace = {
        "player": player,
        "room": list(room) if room else None,
        "room_hello": {"min": list(core.caps.room_min), "max": list(core.caps.room_max)},
        "seed": seed,
        "sandbox": sandbox,
        "minutes": minutes,
        "earned": round(eco.ledger.earned_cents / 100.0, 2),
        "balance": round(eco.ledger.balance_cents / 100.0, 2),
        "per_min": [round(x, 2) for x in per_min],
        "first_input_t": p.first_input_t,
        "first_reward_t": None if first_reward is None else round(float(first_reward), 3),
        "news": p.news,
        "buys": p.buys,
        "rank": eco.ramp.rank(),
        "stars": eco.ramp.total_stars(),
        "goals_done": eco.ramp.state.goals_done,
        "levels": dict(eco.ramp.state.levels),
        "owned": sorted(eco.owned_names(core.unlocked_tools)),
        "pay_factor": round(eco.ramp.pay_factor(), 3),
        "samples": samples,
        "steps_empty": steps_empty,
        "two_steps_missing": two_steps_missing,
        "goals_missing": goals_missing,
        "money_cap_hit": samples_bad,
        "nan_found": nan_found,
        "max_short_len": max_short,
        "economy_errors": eco.errors,
        "last_error": eco.last_error,
        "log": eco.ramp.state.log[-5:],
        "wall_s": round(time.time() - wall0, 1),
    }
    core.shutdown()
    return trace


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


def gaps(times: list[float], start: float, end: float) -> list[float]:
    pts = [start] + sorted(t for t in times if start <= t <= end) + [end]
    return [b - a for a, b in zip(pts, pts[1:])]


def report(traces: list[dict]) -> list[str]:
    lines: list[str] = []
    prog = [t for t in traces if t["player"] == "progressor" and not t["sandbox"]]
    for tr in prog:
        name = f"progressor {tr['minutes']:g} min, room {tr['room'] or 'default'}, seed {tr['seed']}"
        new = [n[0] for n in tr["news"] if n[1] in NEW_KINDS]
        t0 = tr["first_input_t"] or 1.0
        lines.append(f"== {name}: earned ${tr['earned']:,.2f}, rank {tr['rank']}, stars {tr['stars']}, goals {tr['goals_done']}")
        g10 = gaps(new, t0, min(600.0, tr["minutes"] * 60))
        g30 = gaps(new, t0, min(1800.0, tr["minutes"] * 60))
        lines.append(
            f"R1 gaps between new things: median {statistics.median(g10):.1f} s in the first 10 min (gate <= 45), "
            f"longest {max(g30):.1f} s in 30 min (gate <= 120)"
        )
        fr = None if tr["first_reward_t"] is None else tr["first_reward_t"] - t0
        first_buy = next((b[0] for b in tr["buys"]), None)
        first_tool = next((b[0] for b in tr["buys"] if b[1] == "tool"), None)
        lines.append(
            f"R1 first reward {fr if fr is None else round(fr, 2)} s after the first input (gate <= 5), "
            f"first purchase at {first_buy} s, first tool at {first_tool} s (gate <= 60); "
            f"two next steps missing in {tr['two_steps_missing']} of {tr['samples']} samples, "
            f"goals missing in {tr['goals_missing']} (gate 0)"
        )
        pm = tr["per_min"]
        if len(pm) >= 20:
            lines.append(f"R2 pay/min: minute 2 ${pm[1]:.2f}, minute 20 ${pm[19]:.2f}, ratio {pm[19] / max(0.01, pm[1]):.2f} (gate >= 3)")
        waits = [b[0] - a[0] for a, b in zip([[t0]] + tr["buys"], tr["buys"])]
        if waits:
            inside = sum(1 for w in waits if 20.0 <= w <= 240.0)
            lines.append(
                f"R2 time between purchases: min {min(waits):.1f} s, median {statistics.median(waits):.1f} s, "
                f"max {max(waits):.1f} s; {inside} of {len(waits)} inside 20 s..4 min"
            )
        if tr["minutes"] >= 120:
            g2 = gaps(new, 3600.0, 7200.0)
            lines.append(
                f"R3 2 h: longest gap in hour 2 {max(g2):.1f} s (gate <= 300); shop empty {tr['steps_empty']} times; "
                f"money cap {tr['money_cap_hit']}; NaN {tr['nan_found']}; longest short number {tr['max_short_len']} chars; "
                f"errors {tr['economy_errors']}"
            )
        recs = sum(1 for n in tr["news"] if n[1] == "record")
        kinds = {k: sum(1 for n in tr["news"] if n[1] == k) for k in NEW_KINDS}
        lines.append(f"   new things: {kinds}, plain new bests: {recs}; wall {tr['wall_s']} s")
    # R4: the same player and length in the rooms
    groups: dict[tuple[str, float], list[dict]] = {}
    for tr in traces:
        if tr["player"] in ("varied", "progressor") and not tr["sandbox"]:
            groups.setdefault((tr["player"], tr["minutes"]), []).append(tr)
    for (pl, mins), trs in sorted(groups.items()):
        by_room: dict[str, list[float]] = {}
        for tr in trs:
            by_room.setdefault(str(tr["room"] or "default"), []).append(tr["earned"])
        if len(by_room) < 2:
            continue
        means = {r: statistics.mean(v) for r, v in by_room.items()}
        mid = statistics.mean(means.values())
        spread = (max(means.values()) - min(means.values())) / max(0.01, mid) * 100.0
        worst = max(abs(m - mid) for m in means.values()) / max(0.01, mid) * 100.0
        body = ", ".join(f"{r}: ${m:,.2f} (n={len(by_room[r])})" for r, m in sorted(means.items()))
        lines.append(
            f"R4 {pl} {mins:g} min: {body}; farthest room {worst:.1f} % from the mean (gate <= 5), "
            f"highest to lowest {spread:.1f} %"
        )
    for tr in traces:
        if tr["player"] == "idle":
            lines.append(f"R5 idle {tr['minutes']:g} min: earned ${tr['earned']:.2f} (gate 0.00)")
        if tr["sandbox"]:
            lines.append(f"R5 sandbox {tr['player']} {tr['minutes']:g} min: earned ${tr['earned']:.2f} (gate 0.00)")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run")
    r.add_argument("--player", choices=("progressor", "varied", "idle"), default="progressor")
    r.add_argument("--minutes", type=float, default=10.0)
    r.add_argument("--room", default=None, metavar="WIDTH,HEIGHT")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--sandbox", action="store_true")
    r.add_argument("--out", required=True)
    r.add_argument("--quiet", action="store_true")
    q = sub.add_parser("report")
    q.add_argument("traces", nargs="+")
    args = ap.parse_args()
    if args.what == "run":
        room = None
        if args.room:
            w, h = (float(v) for v in args.room.split(","))
            room = (w, h)
        tr = run(args.player, args.minutes, room=room, seed=args.seed, sandbox=args.sandbox, progress=not args.quiet)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(tr, indent=1), encoding="utf-8", newline="\n")
        print(f"wrote {out}: earned ${tr['earned']:,.2f} in {tr['minutes']:g} min, rank {tr['rank']}")
        return 0
    traces = [json.loads(Path(f).read_text(encoding="utf-8")) for f in args.traces]
    print("\n".join(report(traces)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
