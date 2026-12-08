"""Proof of the toy box, part 4: the Greenhouse needs a build (docs/worklog/toybox.md).

    python tests/server/toybox_greenhouse_proof.py [--json FILE] [--workers N]

The Greenhouse (server/range_flight.py LONG_COURSES["greenhouse"]) uses the player's own kit. The
proof flies three kits (KITS): the kit that the stage was built for (the plain Sling, the free
Spring Cannon, a hard hat and knee pads), a kit of the middle of the track, and the top kit. Each
kit flies with each launcher. Each build gets the same fair grid of pulls: the pull 0.5 to 1.0 in
steps of 0.1 (a full pull included) at 15, 25 and 35 degrees. Each try starts on a whole glass roof
(the rig's default: no carried damage). The checks:

- with no build, no pull of any kit or launcher touches the glass (the roof keeps each pull under
  3.2 m; the glass is 5.4 m up);
- with the stage's kit, each wrong build fails at each pull, with each launcher: a spring under
  the roof, a fan, a bounce pad or a mattress under the glass;
- with the stage's kit and the Sling (the stage's launcher), a spring under the glass clears at each
  angle, and at RIGHT_SHARE_MIN or more of the pulls that leave him whole with no build (a pull of
  0.9 or more knocks him out at the launch with no chest pad, as on the short stages: their
  "hard" test);
- with each kit, a spring under the glass clears at some pulls with some launcher (a better kit
  does not shut the stage);
- a run that clears is whole by its rule. The proof prints the pulls that hurt him with no build
  (the launch), and the hurt runs that a build adds.

A spring stands at one of three places (RIGHT_X): the proof keeps the best of each kit and launcher.
Each run must end. Each job runs in a process of its own. Exit code 0 when each check passes.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
for _p in (str(REPO_ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PULLS = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
ANGLES = (15.0, 25.0, 35.0)
MAX_S = 30.0
RIGHT_SHARE_MIN = 0.4
LAUNCHERS = ("sling", "cannon")
# The kits, as tiers (server/range_progress.py KIT). "stage": the Greenhouse's own kit (its
# tests["kit"]) with the plain Sling and the free Spring Cannon that a player has when it opens.
KITS: dict[str, dict[str, int]] = {
    "stage": {"sling": 0, "cannon": 1, "helmet": 1, "kneepads": 1, "chestpad": 0},
    "mid": {"sling": 1, "cannon": 2, "helmet": 1, "kneepads": 1, "chestpad": 1},
    "top": {"sling": 3, "cannon": 4, "helmet": 3, "kneepads": 3, "chestpad": 3},
}
RIGHT_X = (11.5, 12.5, 13.5)
BUILDS: dict[str, tuple[tuple[str, float], ...]] = {
    "none": (),
    **{f"spring_{x:g}": (("spring", x),) for x in RIGHT_X},
    "spring_under_roof": (("spring", 6.0),),
    "fan_under_glass": (("fan", 13.0),),
    "pad_under_glass": (("pad", 12.5),),
    "mattress_under_glass": (("mattress", 13.0),),
}
RIGHT = tuple(f"spring_{x:g}" for x in RIGHT_X)
WRONG = ("spring_under_roof", "fan_under_glass", "pad_under_glass", "mattress_under_glass")


def jobs() -> list[tuple[str, str, str]]:
    """(kit, launcher, build): each build on the stage's kit, and no build and the springs on the others."""
    out = []
    for kit in KITS:
        for launcher in LAUNCHERS:
            for build in BUILDS:
                if kit != "stage" and build in WRONG:
                    continue
                out.append((kit, launcher, build))
    return out


def run_job(job: tuple[str, str, str]) -> dict[str, Any]:
    """Each pull of the grid on one build: [{pull, angle, result, part, why, force_n, top_m}]."""
    from range_rig import StageRig

    kit, launcher, build = job
    r = StageRig()
    rw = r.rw
    r.p.command({"cmd": "range_kit", **KITS[kit], "open": 6})
    assert r.p.command({"cmd": "range_level", "course": "greenhouse", "launcher": launcher})["ok"], job
    r.p.wait(0.1)
    # More toys than the free set, for the proof's builds (the Toys shelf sells them)
    rw.toybox.set_owned({k: 3 for k in rw.toybox.owned})
    for toy, x in BUILDS[build]:
        res = r.p.command({"cmd": "toy_place", "toy": toy, "x": x})
        assert res["ok"], (job, toy, x, res)
    rows = []
    for ang in ANGLES:
        for pull in PULLS:
            if rw.phase == "tally":
                r.again()
            r.p.command({"cmd": "range_kit", **KITS[kit], "open": 6})
            a = math.radians(ang)
            r.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher})
            _ox, oy = rw.rig_origin()
            t = 0.0
            top = -1.0
            while rw.phase == "flight" and t < MAX_S:
                r.p.tick(1)
                t += 1.0 / 60.0
                top = max(top, float(rw._com[1] - oy))
            run = dict(rw.last_run or {})
            glass = [g for g in run.get("goals") or [] if g.get("key") == "glass"]
            rows.append(
                {
                    "pull": pull,
                    "angle": ang,
                    "result": run.get("result") if rw.phase == "tally" else "no_end",
                    "part": run.get("part") or "",
                    "why": run.get("why") or "",
                    "force_n": float(glass[0]["force_n"]) if glass else 0.0,
                    "top_m": round(top, 2),
                    "secs": round(t, 2),
                }
            )
    return {"kit": kit, "launcher": launcher, "build": build, "toys": [list(b) for b in BUILDS[build]], "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=14)
    args = ap.parse_args()
    from server import range_flight as rf

    need = float(rf.GREENHOUSE_NEED_N)
    todo = jobs()
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        out = {(res["kit"], res["launcher"], res["build"]): res for res in ex.map(run_job, todo)}
    n = len(PULLS) * len(ANGLES)

    def count(key: tuple[str, str, str], *results: str) -> int:
        return sum(1 for row in out[key]["rows"] if row["result"] in results)

    def best_right(kit: str, launcher: str) -> tuple[str, int]:
        b = max(RIGHT, key=lambda name: (count((kit, launcher, name), "clear"), -RIGHT.index(name)))
        return b, count((kit, launcher, b), "clear")

    checks: dict[str, Any] = {}
    checks["each_run_ends"] = all(row["result"] != "no_end" for res in out.values() for row in res["rows"])
    checks["no_pull_alone_touches_the_glass"] = all(
        row["force_n"] == 0.0 and row["result"] != "clear" for (kit, la, b), res in out.items() if b == "none" for row in res["rows"]
    )
    for w in WRONG:
        checks[f"{w}_never_clears"] = all(count(("stage", la, w), "clear") == 0 for la in LAUNCHERS)
    def hurt_set(key: tuple[str, str, str]) -> set[tuple[float, float]]:
        return {(r["pull"], r["angle"]) for r in out[key]["rows"] if r["result"] in ("ko", "pop")}

    b_stage, _n = best_right("stage", "sling")
    safe = [(r["pull"], r["angle"]) for r in out[("stage", "sling", "none")]["rows"] if r["result"] not in ("ko", "pop")]
    won = {(r["pull"], r["angle"]) for r in out[("stage", "sling", b_stage)]["rows"] if r["result"] == "clear"}
    stage_share = len(won & set(safe)) / max(1, len(safe))
    checks["a_spring_clears_at_each_angle_with_the_stage_kit"] = all(any(a == ang for _p, a in won) for ang in ANGLES)
    checks["a_spring_clears_over_a_fair_window_with_the_stage_kit"] = stage_share >= RIGHT_SHARE_MIN
    for kit in KITS:
        checks[f"a_spring_clears_with_the_{kit}_kit"] = any(best_right(kit, la)[1] > 0 for la in LAUNCHERS)

    print(f"{'kit':6s} {'launcher':8s} {'build':22s} clear  weak  hurt  glass max  (of {n})  the pulls that clear, by angle")
    for (kit, la, b), res in out.items():
        rows = res["rows"]
        by_ang = {a: [r["pull"] for r in rows if r["angle"] == a and r["result"] == "clear"] for a in ANGLES}
        win = "  ".join(f"{int(a)}: {','.join(f'{p:g}' for p in ps) or '-'}" for a, ps in by_ang.items())
        fmax = max((r["force_n"] for r in rows if r["result"] != "clear"), default=0.0)
        print(
            f"{kit:6s} {la:8s} {b:22s} {count((kit, la, b), 'clear'):5d} {count((kit, la, b), 'weak'):5d} "
            f"{count((kit, la, b), 'ko', 'pop'):5d}  {fmax / need:8.0%}  {win}"
        )
    for kit in KITS:
        for la in LAUNCHERS:
            b, c = best_right(kit, la)
            print(f"best spring, {kit} kit, {la}: {b} clears {c}/{n} ({c / n:.0%})")
    for kit in KITS:
        for la in LAUNCHERS:
            base = hurt_set((kit, la, "none"))
            parts = sorted({r["part"] for r in out[(kit, la, "none")]["rows"] if r["result"] in ("ko", "pop")})
            print(f"hurt with no build, {kit} kit, {la}: {sorted(base)} ({', '.join(parts) or '-'})")
            for b in BUILDS:
                key = (kit, la, b)
                if key in out and b != "none":
                    extra = [(r["pull"], r["angle"], r["result"], r["part"]) for r in out[key]["rows"]
                             if r["result"] in ("ko", "pop") and (r["pull"], r["angle"]) not in base]
                    if extra:
                        print(f"   more hurt with {b}: {extra}")
    print(f"stage kit, sling, {b_stage}: clears {len(won & set(safe))} of the {len(safe)} pulls that leave him whole with no build ({stage_share:.0%})")
    ok = all(checks.values())
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'} {k}")
    if args.json:
        blob = {"checks": checks, "jobs": [res for res in out.values()]}
        args.json.write_text(json.dumps(blob, indent=1), encoding="utf-8")
    print("GREENHOUSE PROOF", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
