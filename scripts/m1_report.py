#!/usr/bin/env python3
"""Tables of the M1 measurements, from the result files in ``runs/m1/``.

    python scripts/m1_report.py pace --prefix gate              # the gate of item A, by run
    python scripts/m1_report.py pace --prefix explore --rules   # every rule of every file

It prints Markdown. ``--into <file> --marker <name>`` writes the table
between ``<!-- name:begin -->`` and ``<!-- name:end -->`` of a document.
Host-only: it needs no GPU.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from physics.paths import runs_dir  # noqa: E402


def load(prefix: str) -> list:
    files = sorted((runs_dir() / "m1").glob(f"{prefix}*.json"))
    return [(path.stem, json.loads(path.read_text(encoding="utf-8"))) for path in files]


def pace_rows(prefix: str) -> list:
    rows = []
    for name, data in load(prefix):
        for rule, row in data.get("rules", {}).items():
            first = row["first"]
            hit = first.get("hit")
            first_gate = row.get("first_gate_ms", hit["max_ms"] if hit else first["p99_ms"])
            rows.append({
                "file": name, "preset": data["preset"], "test": data["test"], "rule": rule,
                "rest_median": row["rest"]["median_ms"], "first_gate": first_gate, "first_is_hit": hit is not None,
                "first_max": first["max_ms"], "median": row["play"]["median_ms"], "p99": row["play"]["p99_ms"],
                "max": row["play"]["max_ms"], "over": row["play"]["over_limit"], "frames": row["play"]["frames"],
                "hitches": row["play"]["over_hitch"], "clean": row["clean"], "limit": data.get("limit_ms", 12.0),
                "passes": row.get("passes", row["play"]["p99_ms"] <= 12.0 and first_gate <= 12.0),
            })
    return rows


def pace_table(rows: list) -> str:
    lines = ["| Preset | Test | Rule | Run | Rest, median ms | First run after the rest, ms | Play: median ms | "
             "Play: `sim_p99` ms | Play: max ms | Frames over 12 ms | Clean | Result |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        kind = "first hit" if row["first_is_hit"] else "p99"
        lines.append(
            f"| {row['preset']} | {row['test']} | {row['rule']} | {row['file']} | {row['rest_median']:.2f} | "
            f"{row['first_gate']:.2f} ({kind}) | {row['median']:.2f} | {row['p99']:.2f} | {row['max']:.2f} | "
            f"{row['over']} of {row['frames']} | {'yes' if row['clean'] else 'NO'} | "
            f"{'pass' if row['passes'] and row['clean'] else 'FAIL' if row['clean'] else 'not counted'} |")
    return "\n".join(lines)


def pace_worst(rows: list) -> str:
    """The worst of the runs for each preset, test and rule."""
    groups = {}
    for row in rows:
        groups.setdefault((row["preset"], row["test"], row["rule"]), []).append(row)
    lines = ["| Preset | Test | Rule | Clean runs | `sim_p99`, each run, ms | First run after the rest, each run, ms | "
             "Worst `sim_p99` | Worst first | Limit | Result |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for (preset, test, rule), group in sorted(groups.items()):
        clean = [row for row in group if row["clean"]]
        if not clean:
            lines.append(f"| {preset} | {test} | {rule} | 0 of {len(group)} | | | | | | not counted |")
            continue
        p99 = [row["p99"] for row in clean]
        first = [row["first_gate"] for row in clean]
        limit = clean[0]["limit"]
        passed = max(p99) <= limit and max(first) <= limit and len(clean) >= 3
        kind = "first hit" if clean[0]["first_is_hit"] else "p99 of the first run"
        lines.append(
            f"| {preset} | {test} | {rule} | {len(clean)} of {len(group)} | {', '.join(f'{v:.2f}' for v in p99)} | "
            f"{', '.join(f'{v:.2f}' for v in first)} ({kind}) | {max(p99):.2f} | {max(first):.2f} | {limit:g} | "
            f"{'pass' if passed else 'FAIL' if len(clean) >= 3 else 'fewer than 3 clean runs'} |")
    return "\n".join(lines)


def write_into(path: Path, marker: str, text: str) -> None:
    begin, end = f"<!-- {marker}:begin -->", f"<!-- {marker}:end -->"
    document = path.read_text(encoding="utf-8")
    if begin not in document or end not in document:
        raise SystemExit(f"{path}: markers {begin} and {end} not found")
    head, rest = document.split(begin, 1)
    _, tail = rest.split(end, 1)
    path.write_text(f"{head}{begin}\n{text}\n{end}{tail}", encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["pace"])
    parser.add_argument("--prefix", default="gate")
    parser.add_argument("--rules", action="store_true", help="every row, not the worst of each group")
    parser.add_argument("--into", type=Path)
    parser.add_argument("--marker")
    args = parser.parse_args(argv)
    rows = pace_rows(args.prefix)
    text = pace_table(rows) if args.rules else pace_worst(rows)
    if args.into:
        write_into(args.into, args.marker or f"pace_{args.prefix}", text)
        print(f"wrote {len(rows)} rows into {args.into}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
