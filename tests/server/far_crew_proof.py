"""The proof of the Band Crew over many flights (server/range_far.py, CREW_GAIN_FROM_LAP).

The fault (the play-through of 2026-12-09): a flight at a higher crew level was shorter than the
same flight at the level under it. The cause: the crew made each band fling harder, so the first
band of a flight threw him over the next ones. The repair: only the bands from lap
CREW_GAIN_FROM_LAP on fling harder. Before that lap, a flight is the same at each level.

This tool flies the same launches at each level and prints one row for each launch. A flight is a
chain of band hits, and a small change early makes a large change late: a higher level can still
fly shorter in one launch. The proof is the set of all launches: the mean and the median of each
level, and the count of launches where a higher level is shorter.

Usage:
  python tests/server/far_crew_proof.py [--levels 0,1,2,3] [--pulls 0.7,0.85,1.0] [--rail 3]
      [--only TEXT] [--json out.json]
  python tests/server/far_crew_proof.py --sum a.json b.json ...     (the table of saved runs)
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (REPO_ROOT, REPO_ROOT / "tests" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import measure_far as mf  # noqa: E402
from range_flight_proof import DirectRunner  # noqa: E402

KITS = ("c3 w2 g3", "c4 w3 g2", "c4 w3 g3")  # the kits of a player who has the crew
POLICIES = ("casual", "sailor")
SHORTER = 0.97  # a flight under this share of the level below counts as shorter


def fly_all(levels: list[int], pulls: list[float], rail: int, only: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, kit in mf.KITS:
        if name not in KITS or (only and only not in name):
            continue
        for pol in POLICIES:
            for pull in pulls:
                for lvl in levels:
                    r = mf.fly(DirectRunner(seed=7), kit, rail, mf.POLICIES[pol], pull=pull, crew=lvl)
                    r.update({"kit": name, "rail": rail, "policy": pol, "pull": pull, "crew": lvl})
                    rows.append(r)
                    print(f"{name} rail {rail} {pol:6s} pull {pull:.2f} crew {lvl}  {r['res']:5s} {r['part']:6s} d {r['d'] / 1000.0:6.2f} km  "
                          f"t {r['t']:5.0f} s  catches {r['catches']}", flush=True)
    return rows


def table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """One row for each launch, one column for each level, and the totals."""
    by: dict[tuple, dict[int, dict[str, Any]]] = {}
    for r in rows:
        by.setdefault((r["kit"], r["rail"], r["policy"], r["pull"]), {})[int(r["crew"])] = r
    levels = sorted({int(r["crew"]) for r in rows})
    dist: dict[int, list[float]] = {lvl: [] for lvl in levels}
    pairs = shorter = under0 = 0
    worst = 1.0
    for key, got in sorted(by.items()):
        cells = []
        for lvl in levels:
            r = got.get(lvl)
            if r is None:
                cells.append("     -")
                continue
            dist[lvl].append(r["d"])
            cells.append(f"{r['d'] / 1000.0:6.2f} km c{r['catches']}{'' if r['res'] == 'field' else ' ' + r['res']}")
        for a, b in zip(levels, levels[1:]):
            if a in got and b in got:
                pairs += 1
                share = got[b]["d"] / max(1.0, got[a]["d"])
                shorter += share < SHORTER
                worst = min(worst, share)
        if levels[0] in got:
            under0 += any(got[lvl]["d"] < SHORTER * got[levels[0]]["d"] for lvl in levels[1:] if lvl in got)
        print(f"{key[0]} rail {key[1]} {key[2]:6s} {key[3]:.2f} | " + " | ".join(cells))
    out = {
        "levels": levels,
        "launches": len(by),
        "mean_km": [round(statistics.fmean(dist[lvl]) / 1000.0, 2) for lvl in levels],
        "median_km": [round(statistics.median(dist[lvl]) / 1000.0, 2) for lvl in levels],
        "min_km": [round(min(dist[lvl]) / 1000.0, 2) for lvl in levels],
        "max_km": [round(max(dist[lvl]) / 1000.0, 2) for lvl in levels],
        "pairs": pairs,
        "shorter_pairs": shorter,
        "worst_share": round(worst, 2),
        "launches_under_level_0": under0,
    }
    for k, v in out.items():
        print(f"{k}: {v}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default="0,1,2,3")
    ap.add_argument("--pulls", default="0.7,0.85,1.0")
    ap.add_argument("--rail", type=int, default=3)
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--sum", nargs="*", default=None, help="print the table of saved runs and fly nothing")
    args = ap.parse_args()
    if args.sum is not None:
        rows: list[dict[str, Any]] = []
        for path in args.sum:
            rows.extend(json.loads(Path(path).read_text(encoding="utf-8")))
        table(rows)
        return 0
    rows = fly_all([int(v) for v in args.levels.split(",")], [float(v) for v in args.pulls.split(",")], args.rail, args.only)
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    table(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
