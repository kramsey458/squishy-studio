"""Proof of the toy box, part 4: the Skylight needs a build (docs/worklog/toybox.md).

    python tests/server/toybox_skylight_proof.py [--json FILE]

The Skylight (server/range_flight.py LONG_COURSES["skylight"]) with its own kit (the sling at tier 0,
a helmet, kneepads and a chest pad). Each build gets the same fair grid of pulls: the pull 0.5 to
1.0 in steps of 0.1 (a full pull included) at 15, 25 and 35 degrees. The checks:

- no build: no pull clears (the roof keeps each pull under 3.2 m; the skylight is 5.4 m up);
- each wrong build fails at each pull: a spring under the roof, a fan, a bounce pad or a mattress
  under the skylight;
- the right build (a spring under the skylight) clears at RIGHT_SHARE_MIN of the grid or more, and no
  part of Boop gives out on it.

Each run must end (a spring fires once in a run: under the roof it no longer throws Boop up and
down until the time runs out). Each build runs in a process of its own. Exit code 0 when each check
passes.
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
RIGHT = (("spring", 12.5),)
BUILDS: dict[str, tuple[tuple[str, float], ...]] = {
    "none": (),
    "spring_under_roof": (("spring", 6.0),),
    "fan_under_skylight": (("fan", 13.0),),
    "pad_under_skylight": (("pad", 12.5),),
    "mattress_under_skylight": (("mattress", 13.0),),
    "right": RIGHT,
}
WRONG = ("spring_under_roof", "fan_under_skylight", "pad_under_skylight", "mattress_under_skylight")


def run_build(name: str) -> dict[str, Any]:
    """Each pull of the grid on one build: [{pull, angle, result, part, why, force_n, top_m}]."""
    from range_rig import StageRig

    r = StageRig()
    rw = r.rw
    assert r.p.command({"cmd": "range_level", "course": "skylight", "launcher": "sling"})["ok"]
    r.p.wait(0.1)
    for toy, x in BUILDS[name]:
        res = r.p.command({"cmd": "toy_place", "toy": toy, "x": x})
        assert res["ok"], (name, toy, x, res)
    rows = []
    for ang in ANGLES:
        for pull in PULLS:
            if rw.phase == "tally":
                r.again()
            a = math.radians(ang)
            r.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": "sling"})
            _ox, oy = rw.rig_origin()
            t = 0.0
            top = -1.0
            while rw.phase == "flight" and t < MAX_S:
                r.p.tick(1)
                t += 1.0 / 60.0
                top = max(top, float(rw._com[1] - oy))
            run = dict(rw.last_run or {})
            sky = [g for g in run.get("goals") or [] if g.get("key") == "skylight"]
            rows.append(
                {
                    "pull": pull,
                    "angle": ang,
                    "result": run.get("result") if rw.phase == "tally" else "no_end",
                    "part": run.get("part") or "",
                    "why": run.get("why") or "",
                    "force_n": float(sky[0]["force_n"]) if sky else 0.0,
                    "top_m": round(top, 2),
                    "secs": round(t, 2),
                }
            )
    return {"name": name, "build": [list(b) for b in BUILDS[name]], "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    with ProcessPoolExecutor(max_workers=len(BUILDS)) as ex:
        out = {res["name"]: res for res in ex.map(run_build, BUILDS)}
    n = len(PULLS) * len(ANGLES)
    checks: dict[str, Any] = {}

    def count(name: str, *results: str) -> int:
        return sum(1 for row in out[name]["rows"] if row["result"] in results)

    checks["each_run_ends"] = all(row["result"] != "no_end" for res in out.values() for row in res["rows"])
    checks["no_build_never_clears"] = count("none", "clear") == 0
    checks["no_pull_alone_touches_the_skylight"] = all(row["force_n"] == 0.0 for row in out["none"]["rows"])
    for w in WRONG:
        checks[f"{w}_never_clears"] = count(w, "clear") == 0
    right_share = count("right", "clear") / n
    checks["right_clears_over_a_fair_window"] = right_share >= RIGHT_SHARE_MIN
    checks["right_keeps_him_whole"] = count("right", "ko", "pop") == 0
    print(f"{'build':26s} clear  weak  hurt  (of {n})   the pulls that clear, by angle")
    for name, res in out.items():
        rows = res["rows"]
        by_ang = {a: [r["pull"] for r in rows if r["angle"] == a and r["result"] == "clear"] for a in ANGLES}
        win = "  ".join(f"{int(a)} deg: {','.join(str(p) for p in ps) or '-'}" for a, ps in by_ang.items())
        print(f"{name:26s} {count(name, 'clear'):5d} {count(name, 'weak'):5d} {count(name, 'ko', 'pop'):5d}            {win}")
    hurt = [(name, r["pull"], r["angle"], r["result"], r["part"], r["why"]) for name, res in out.items() for r in res["rows"] if r["result"] in ("ko", "pop")]
    if hurt:
        print("hurt:", hurt)
    ok = all(checks.values())
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'} {k}")
    print(f"right build clears {right_share:.0%} of the grid (the floor is {RIGHT_SHARE_MIN:.0%})")
    if args.json:
        args.json.write_text(json.dumps({"checks": checks, "builds": out}, indent=1), encoding="utf-8")
    print("SKYLIGHT PROOF", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
