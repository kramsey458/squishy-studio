"""Proof 1 of docs/RANGE.md section 9: the window, the fairness and the wallet, by script.

Three parts (all by default):

``stages``: on each stage, with the kit of its ``tests`` row (server/range_levels.py):
  - the ``weak`` launch fails safely (a weak result, no part gives out) and pays;
  - the ``clear`` launch clears;
  - a sweep of the pull (0.30 to 1.00 in steps of 0.05) at the ``band`` launcher, angle and hold
    measures the band of pull that clears (the longest run of clears; target 0.20 or more);
  - the ``hard`` launch (with its own kit changes) gives a real knock-out or limb pop and pays.

``materials``: on stages 5 and 6 (the swatches open on stage 5), each material (Jelly, Gummy,
  Rubber, Dough) with the stage's kit: the clear launch and a band sweep in steps of 0.10. A
  stage must clear with each material (a band of 0.20 or more, or the clear launch).

``player``: a scripted new player with no test hook: it buys with its own money from the run card.
  The plain rule:
  - the launcher: the stage's band launcher when it has one, else the Sling;
  - the aim: the first launch of a stage at START_DEG, a middle angle (a person sets the angle by
    the drag; the launcher's rest angle is only its picture before the drag); after each run
    that missed the goal the player corrects LEARN of the error to the stage's band angle (the goal
    and the ghost of the last pull are on the screen), and snaps to it within SNAP_DEG;
  - the pull: FIRST_PULL on a new stage; a run that hit the goal too softly or fell short of it
    pulls PULL_UP more; a knock-out or a pop pulls PULL_DOWN less unless a buy on the card
    answered it;
  - the card: it taps each buy that the wallet holds (2 at most, the answer first).
  It checks: the six stages clear in about 7 to 10 minutes (the time model is below); the next
  buy is never more than 3 runs away (the design's stuck-player check, 04-big-dawg-round2.md
  section 2: on each stage that needs a buy the player does not own on arrival, the buy is at
  most 3 failed runs at 75 percent of the goal away from the wallet of arrival); and a failed try
  on the newest stage always pays more than a repeat of an old one. The runs from one buy to the
  next are measured and printed too.

Usage:
  python tests/server/range_proof.py [--part stages|materials|player|all] [--json out.json] [--quick]

``--quick``: a band sweep in steps of 0.10 (the fast test in tests/server/test_range.py uses it).
Exit code 0 when every check holds.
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
from range_rig import TICK_S, StageRig  # noqa: E402

from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402

BAND_TARGET = 0.20
PULL_LO = 0.30

# The scripted new player's time model (seconds): the stage's opening shot (the still frame of the
# whole rig and the cross-fade), the aim of each launch (a new player drags, looks at the ghost and
# lets go), the flight (simulated, up to the run card), the read of the card (one line, the pay,
# the buys), the reset to the next launch (RANGE.md: 2 s or less), each buy (one click), and the
# Next. The design's own trace (17 runs in about 7 to 9 minutes) gives about 27 s for each run.
STAGE_OPEN_S = 1.25
AIM_S = 5.0
CARD_S = 3.0
RESET_S = 1.5
BUY_S = 1.5
NEXT_S = 0.5
STUCK_SHARE = 0.75
FIRST_PULL = 0.5
PULL_UP = 0.1
PULL_DOWN = 0.1
START_DEG = 30.0  # the first try on a stage, with either launcher
LEARN = 0.5
SNAP_DEG = 3.0
RUNS_MAX = 120


# ---------------------------------------------------------------------------
# Part 1: the stages
# ---------------------------------------------------------------------------


def _short(run: dict[str, Any]) -> str:
    if not run:
        return "no launch"
    if run.get("_void"):
        return "void"
    res = run.get("result", "")
    if run.get("part"):
        res += f" {run['part']}/{run.get('why', '')}"
    elif run.get("why"):
        res += f" {run['why']}"
    return res


def _pays(run: dict[str, Any]) -> float:
    rec = {"level": run.get("level", ""), "result": run.get("result", ""), "share": run.get("share", 0.0),
           "measures": run.get("measures", {})}
    return rp.run_pay(rec, 0).total


def _band(rows: list[tuple[float, str]], step: float) -> tuple[float, float, float]:
    """The longest run of clears in the sweep: (low pull, high pull, width)."""
    best = (0.0, 0.0, 0.0)
    lo = None
    prev = None
    for pull, res in rows + [(9.0, "end")]:
        if res == "clear":
            if lo is None:
                lo = pull
            prev = pull
            continue
        if lo is not None and prev is not None:
            width = round(prev - lo, 4)
            if width > best[2] or (best[2] == 0.0 and best[0] == 0.0):
                best = (lo, prev, width)
        lo = None
    return best


def prove_stages(step: float, out: dict[str, Any]) -> bool:
    ok_all = True
    rig = StageRig()
    for i, row in enumerate(rl.LEVELS):
        t0 = time.time()
        tests = row["tests"]
        kit = dict(tests["kit"])
        rep: dict[str, Any] = {"key": row["key"], "name": row["name"], "kit": kit}
        # weak
        rig.stage(i, kit)
        launcher, pull, ang, hold = tests["weak"][:4]
        run = rig.launch(launcher, pull, ang, hold)
        weak_ok = run.get("result") == "weak" and not run.get("gave") and _pays(run) > 0.0
        rep["weak"] = {"launch": [launcher, pull, ang, hold], "result": _short(run), "pay": _pays(run), "ok": weak_ok}
        # clear
        rig.stage(i, kit)
        launcher, pull, ang, hold = tests["clear"][:4]
        run = rig.launch(launcher, pull, ang, hold)
        clear_ok = run.get("result") == "clear"
        rep["clear"] = {"launch": [launcher, pull, ang, hold], "result": _short(run), "pay": rp.run_pay({**run, "level": row["key"]}, 0).total if run else 0.0, "ok": clear_ok}
        # band
        launcher, band_ang, hold = tests["band"]
        ang = band_ang
        sweep: list[tuple[float, str]] = []
        n = int(round((1.0 - PULL_LO) / step))
        for k in range(n + 1):
            pull = round(PULL_LO + k * step, 4)
            rig.stage(i, kit)
            run = rig.launch(launcher, pull, ang, hold)
            sweep.append((pull, _short(run)))
        lo, hi, width = _band(sweep, step)
        band_ok = width >= BAND_TARGET - 1e-9
        rep["band"] = {"launcher": launcher, "angle_deg": ang, "hold": hold, "step": step, "sweep": sweep,
                       "low": lo, "high": hi, "width": width, "ok": band_ok}
        # hard
        launcher, pull, ang, hold, change = tests["hard"]
        hard_kit = {**kit, **change}
        rig.stage(i, hard_kit)
        run = rig.launch(launcher, pull, ang, hold)
        hard_ok = run.get("result") in ("ko", "pop") and _pays(run) > 0.0
        rep["hard"] = {"launch": [launcher, pull, ang, hold], "kit": hard_kit, "result": _short(run), "pay": _pays(run),
                       "goals_met": [g["key"] for g in run.get("goals", []) if g.get("met")], "ok": hard_ok}
        rep["ok"] = weak_ok and clear_ok and band_ok and hard_ok
        rep["seconds"] = round(time.time() - t0, 1)
        ok_all = ok_all and rep["ok"]
        out.setdefault("stages", []).append(rep)
        print(
            f"{row['key']} {row['name']:16s} weak {rep['weak']['result']:12s} ${rep['weak']['pay']:<5g}| "
            f"clear {rep['clear']['result']:8s}| band {tests['band'][0]} {band_ang:g}deg {lo:.2f}-{hi:.2f} = {width:.2f} "
            f"{'ok' if band_ok else 'UNDER 0.20'} | hard {rep['hard']['result']} ${rep['hard']['pay']:g} "
            f"{'ok' if hard_ok else 'FAIL'}",
            flush=True,
        )
        print("    sweep: " + " ".join(f"{p:.2f}:{r.split()[0]}" for p, r in sweep), flush=True)
    return ok_all


# ---------------------------------------------------------------------------
# Part 1b: the materials (the swatches open on stage 5)
# ---------------------------------------------------------------------------

MATERIAL_NAMES = ("Jelly", "Gummy", "Rubber", "Dough")  # the presets 0..3 (client/src/range_mode.js)


def prove_materials(step: float, out: dict[str, Any], stages: tuple[int, ...] = (4, 5)) -> bool:
    """Each material on the stages where the swatches show: the clear launch and the band.

    Stage 5 (where the swatches first show) must clear with each material at its band angle and
    kit: some pull of the sweep clears, or the clear launch. The later stages are reported only:
    a material may not hold there (the card then says "A firmer material holds together").
    """
    ok_all = True
    rows = []
    for i in stages:
        row = rl.LEVELS[i]
        tests = row["tests"]
        kit = dict(tests["kit"])
        for preset, name in enumerate(MATERIAL_NAMES):
            t0 = time.time()
            rig = StageRig()
            rig.p.command({"cmd": "set_preset", "preset": preset})
            rig.p.wait(0.2)
            rig.stage(i, kit)
            launcher, pull, ang, hold = tests["clear"][:4]
            run = rig.launch(launcher, pull, ang, hold)
            clear = _short(run)
            launcher, band_ang, hold = tests["band"]
            sweep: list[tuple[float, str]] = []
            n = int(round((1.0 - PULL_LO) / step))
            for k in range(n + 1):
                pl = round(PULL_LO + k * step, 4)
                rig.stage(i, kit)
                sweep.append((pl, _short(rig.launch(launcher, pl, band_ang, hold))))
            lo, hi, width = _band(sweep, step)
            clears = clear.startswith("clear") or any(x.startswith("clear") for _p, x in sweep)
            ok = clears or i != rp.MATERIAL_FROM - 1
            ok_all = ok_all and ok
            r = {"stage": row["key"], "material": name, "clear": clear, "band": [lo, hi, width], "sweep": sweep,
                 "ok": ok, "seconds": round(time.time() - t0, 1)}
            rows.append(r)
            print(f"{row['key']} {name:7s} clear launch {clear:24s} band {lo:.2f}-{hi:.2f} = {width:.2f} "
                  f"{('clears' if clears else 'NO CLEAR') + ('' if ok else ' (FAIL)')} | " + " ".join(f"{p:.2f}:{x.split()[0]}" for p, x in sweep), flush=True)
    out["materials"] = rows
    return ok_all


# ---------------------------------------------------------------------------
# Part 2: the scripted new player
# ---------------------------------------------------------------------------


def _hold_at(hold: Any, t: float) -> bool:
    return StageRig._hold_at(hold, t)


def play(out: dict[str, Any], quiet: bool = False, persona: str = "steady") -> bool:
    """The scripted new player. ``persona``: "steady" (the rule above), or "full": the same
    aim, but each launch at a full pull, less by PULL_DOWN only after a knock-out, a pop or an
    overshoot near the right angle (a player who always pulls as far as the launcher goes)."""
    first_pull = 1.0 if persona == "full" else FIRST_PULL
    core = make_core(seed=11)
    p = Player(core)
    rw = core.backend._range
    eco = rw.wallet  # the Range's wallet (server/range_wallet.py)
    p.command({"cmd": "range", "on": True})
    p.wait(0.3)
    clock = 0.0
    rows: list[dict[str, Any]] = []
    stage_runs: dict[str, int] = {}
    stage_time: dict[str, float] = {}
    far_buys: list[str] = []
    pull = first_pull
    aim: float | None = None
    new_stage = True
    answered = False
    flight_total = 0.0
    last_buy_run = 0
    stuck: list[dict[str, Any]] = []
    while eco.walls < rl.level_count() and len(rows) < RUNS_MAX:
        idx = rw.level_idx
        row = rl.LEVELS[idx]
        if new_stage:
            stuck.append(_stuck_check(eco, row))
        launcher, band_ang, hold = row["tests"]["band"]
        if launcher not in rw.launchers():
            launcher = "sling"
        if aim is None:
            aim = START_DEG
        ang = aim
        if rw.launcher != launcher:
            p.command({"cmd": "range_level", "launcher": launcher})
        t_run = (STAGE_OPEN_S if new_stage else 0.0) + AIM_S
        new_stage = False
        money0 = eco.cents
        a = math.radians(ang)
        r = p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        if not r.get("ok", True):
            raise RuntimeError(f"launch refused: {r}")
        t = 0.0
        held = False
        while rw.phase == "flight" and t < 40.0:
            want = _hold_at(hold, t)
            if want != held:
                p.command({"cmd": "range_hold", "on": bool(want)})
                held = want
            p.tick(1)
            t += TICK_S
        p.tick(2)
        flight_total += t
        t_run += t + CARD_S + RESET_S
        lr = dict(rw.last_run or {})
        pay = (eco.cents - money0) / 100.0
        res = lr.get("result", "void") if rw.phase == "tally" else "void"
        # The card: up to two buys, the answer first; the player taps each one that the wallet holds.
        bought = []
        offers = eco.progress.next_buys(eco.cents / 100.0, n=2)
        first_runs = offers[0]["runs"] if offers else 0
        answer_keys = rp.ANSWER.get(eco.progress.last_fail, ())
        answered = False
        for _ in range(2):
            offers = eco.progress.next_buys(eco.cents / 100.0, n=2)
            if not offers or offers[0]["price"] * 100 > eco.cents:
                break
            rb = p.command({"cmd": "range_buy", "key": offers[0]["key"]})
            if not rb.get("ok", False):
                break
            bought.append(f"{offers[0]['name']} {offers[0]['next']} ${offers[0]['price']:g}")
            answered = answered or offers[0]["key"] in answer_keys
            t_run += BUY_S
        if bought:
            gap = len(rows) + 1 - last_buy_run
            if gap > 3:
                far_buys.append(f"runs {last_buy_run + 1}-{len(rows) + 1}: {gap} runs to the buy of {bought[0]}")
            last_buy_run = len(rows) + 1
        clock += t_run
        stage_runs[row["key"]] = stage_runs.get(row["key"], 0) + 1
        stage_time[row["key"]] = stage_time.get(row["key"], 0.0) + t_run
        entry = {
            "run": len(rows) + 1, "clock_s": round(clock, 1), "stage": row["key"], "launcher": launcher,
            "pull": round(pull, 3), "angle_deg": ang, "result": _short(lr) if res != "void" else "void",
            "share": lr.get("share", 0.0), "pay": pay, "money": eco.cents / 100.0,
            "bought": bought, "next_runs": first_runs, "flight_s": round(t, 2),
        }
        rows.append(entry)
        if not quiet:
            print(
                f"{entry['run']:3d} {clock / 60:5.2f} min {row['key']} {launcher:6s} p {pull:.2f} a {ang:5.1f} "
                f"{entry['result']:22s} +${pay:<5g} ${entry['money']:<6g} next {first_runs} {'; '.join(bought)}",
                flush=True,
            )
        # The next launch
        if res == "clear":
            p.command({"cmd": "range_again", "next": True})
            clock += NEXT_S
            pull = first_pull
            aim = None
            new_stage = True
        else:
            p.command({"cmd": "range_again"})
            why = lr.get("why", "")
            near = abs(aim - band_ang) <= SNAP_DEG
            if persona == "full":
                if res in ("ko", "pop") or (why == "over" and near):
                    pull = max(PULL_LO, pull - PULL_DOWN)
                if res in ("weak", "void") and not near:
                    aim += LEARN * (band_ang - aim)
                    if abs(aim - band_ang) <= SNAP_DEG:
                        aim = band_ang
            elif res in ("weak", "void"):
                if not (why == "over" and not near):
                    pull = min(1.0, pull + PULL_UP)  # too soft, or short: pull more
                if not near:
                    aim += LEARN * (band_ang - aim)  # the goal and the ghost show the miss: aim better
                    if abs(aim - band_ang) <= SNAP_DEG:
                        aim = band_ang
            elif not answered:
                pull = max(PULL_LO, pull - PULL_DOWN)
        p.tick(2)
    # The rule of no gain from an old stage, on the table and on the player's own fails.
    stuck_bad = [x for x in stuck if not x["ok"]]
    table = []
    for n in range(1, rl.level_count()):
        newest = rl.LEVELS[n]["pay"]["rate"] * rp.SHARE_MIN
        old = max(r["pay"]["repeat"] for r in rl.LEVELS[:n])
        table.append({"stage": rl.LEVELS[n]["key"], "min_fail": newest, "best_repeat": old, "ok": newest > old})
    fails = [r for r in rows if r["result"].split(" ")[0] in ("weak", "ko", "pop")]
    lowest = {}
    for r in fails:
        lowest[r["stage"]] = min(lowest.get(r["stage"], 1e9), r["pay"])
    played = {
        "rows": rows,
        "minutes": round(clock / 60.0, 2),
        "runs": len(rows),
        "stage_runs": stage_runs,
        "stage_minutes": {k: round(v / 60.0, 2) for k, v in stage_time.items()},
        "cleared": eco.walls,
        "far_buys": far_buys,
        "stuck": stuck,
        "old_stage_rule": table,
        "lowest_fail_pay": lowest,
        "kit": {k: eco.progress.level(k) for k in rp.KIT},
        "persona": persona,
        # Where the time goes: the flights are simulated; the rest is the time model (a person)
        "time_s": {
            "flight": round(flight_total, 1),
            "aim": round(AIM_S * len(rows), 1),
            "card": round(CARD_S * len(rows), 1),
            "reset": round(RESET_S * len(rows), 1),
            "buys": round(BUY_S * sum(len(r["bought"]) for r in rows), 1),
            "stage_open_and_next": round(STAGE_OPEN_S * len(stage_runs) + NEXT_S * max(0, len(stage_runs) - 1), 1),
        },
        "seconds_per_run": round(clock / max(1, len(rows)), 1),
    }
    out["player" if persona == "steady" else f"player_{persona}"] = played
    time_ok = 7.0 <= played["minutes"] <= 10.0
    print(f"time ({persona}): {played['seconds_per_run']} s a run; " + ", ".join(f"{k} {v:g} s" for k, v in played["time_s"].items()), flush=True)
    if persona != "steady":
        print(f"player ({persona}): {played['cleared']} stages in {played['minutes']:.2f} min, {len(rows)} runs, "
              f"runs by stage {stage_runs}", flush=True)
        return played["cleared"] == rl.level_count()
    ok = played["cleared"] == rl.level_count() and not stuck_bad and all(x["ok"] for x in table)
    print(
        f"player: {played['cleared']} stages in {played['minutes']:.2f} min ({len(rows)} runs; "
        f"{'in' if time_ok else 'OUT OF'} the 7 to 10 min target) | runs by stage {stage_runs} | "
        f"stuck-player check: {'ok' if not stuck_bad else 'FAIL'} | old-stage rule: "
        f"{'ok' if all(x['ok'] for x in table) else 'FAIL'}",
        flush=True,
    )
    for x in stuck:
        print(f"    stuck check {x['stage']}: wallet ${x['wallet']:g}, needs {x['needs'] or 'nothing'} "
              f"(${x['price']:g}): {x['fails']} fails at {STUCK_SHARE:.0%} {'ok' if x['ok'] else 'OVER 3'}")
    for f in far_buys:
        print("    gap between buys: " + f)
    if eco.walls >= rl.level_count() and len(rows) - last_buy_run > 3:
        print(f"    (after the last buy: {len(rows) - last_buy_run} runs; the track ended)")
    return ok and time_ok


def _stuck_check(eco: Any, row: dict[str, Any]) -> dict[str, Any]:
    """On arrival at a stage: the buys of the stage's kit that the player does not own yet, and how
    many failed runs at STUCK_SHARE of the goal pay for them from the wallet of arrival."""
    wallet = eco.cents / 100.0
    need = []
    price = 0.0
    for key, lv in row["tests"]["kit"].items():
        have = eco.progress.level(key)
        for k in range(have, int(lv)):
            pr = rp.kit_price(key, k)
            if pr is None:
                continue
            need.append(f"{rp.KIT[key]['name']} {k + 1}")
            price += pr
    fail_pay = round(float(row["pay"]["rate"]) * STUCK_SHARE)
    fails = 0 if price <= wallet else int(math.ceil((price - wallet) / max(1.0, fail_pay)))
    return {"stage": row["key"], "wallet": wallet, "needs": ", ".join(need), "price": price, "fails": fails, "ok": fails <= 3}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="all", choices=("stages", "materials", "player", "all"))
    ap.add_argument("--persona", default="steady", choices=("steady", "full", "both"))
    ap.add_argument("--json", default="")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    out: dict[str, Any] = {}
    ok = True
    if args.part in ("stages", "all"):
        ok = prove_stages(0.10 if args.quick else 0.05, out) and ok
    if args.part in ("materials", "all"):
        ok = prove_materials(0.10, out) and ok
    if args.part in ("player", "all"):
        if args.persona in ("steady", "both"):
            ok = play(out) and ok
        if args.persona in ("full", "both"):
            play(out, persona="full")  # a measure: it does not decide the proof
    out["ok"] = ok
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("PROOF 1:", "ok" if ok else "FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
