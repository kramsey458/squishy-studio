"""Read the play log of an exported save and print it as a table (docs/GAME.md §10.8).

Usage:
    python tests/server/read_play_log.py save.txt        # the text of the Save tab
    python tests/server/read_play_log.py -               # the text from stdin

The save keeps one line per minute of active play: the minute, the pay in
that minute, the paid hits, the purchases and the rank. It holds nothing
about the player. The table has the same columns as the calibration table
of measure_economy.py (pay per minute), so a real session and a scripted
player can be set side by side.
"""
from __future__ import annotations

import argparse
import base64
import json
import statistics
import sys
from pathlib import Path
from typing import Any

EXPORT_PREFIX = "SQUISHY-SAVE-1"


def parse_save_text(text: str) -> dict[str, Any]:
    """The save blob from the Save tab text (or plain JSON). Raises ValueError on bad text."""
    t = text.strip()
    if not t:
        raise ValueError("the text is empty")
    raw = t
    if t.startswith(EXPORT_PREFIX):
        b64 = "".join(t[len(EXPORT_PREFIX) :].split())
        try:
            raw = base64.b64decode(b64).decode("utf-8")
        except Exception as exc:  # noqa: BLE001 - any decode fault is a damaged text
            raise ValueError("the save text is damaged") from exc
    try:
        blob = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("this is not a save") from exc
    if not isinstance(blob, dict):
        raise ValueError("this is not a save")
    return blob


def log_rows(blob: dict[str, Any]) -> list[list[float]]:
    ramp = blob.get("ramp")
    log = ramp.get("log") if isinstance(ramp, dict) else None
    rows = []
    if isinstance(log, list):
        for line in log:
            if isinstance(line, list) and len(line) >= 5 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in line[:5]):
                rows.append([float(x) for x in line[:5]])
    return rows


def table(blob: dict[str, Any]) -> list[str]:
    rows = log_rows(blob)
    out = [f"{'minute':>6} {'pay $':>10} {'hits':>5} {'buys':>4} {'rank':>4}"]
    for m, pay, hits, buys, rank in rows:
        out.append(f"{int(m):6d} {pay:10.2f} {int(hits):5d} {int(buys):4d} {int(rank):4d}")
    if rows:
        pays = [r[1] for r in rows]
        by_min = {int(r[0]): r[1] for r in rows}
        out.append(
            f"minutes {len(rows)}, pay/min median ${statistics.median(pays):.2f}, "
            f"minute 2 ${by_min.get(2, 0.0):.2f}, minute 20 ${by_min.get(20, 0.0):.2f}, "
            f"purchases {int(sum(r[3] for r in rows))}, rank {int(rows[-1][4])}"
        )
    else:
        out.append("no play log in this save (a save of version 1, or less than one minute of play)")
    money = blob.get("money_cents")
    earned = blob.get("earned_cents")
    if isinstance(money, int) and isinstance(earned, int):
        out.append(f"money ${money / 100:,.2f}, earned ${earned / 100:,.2f}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("save", help="a file with the save text, or - for stdin")
    ap.add_argument("--json", action="store_true", help="print the log lines as JSON")
    args = ap.parse_args()
    text = sys.stdin.read() if args.save == "-" else Path(args.save).read_text(encoding="utf-8")
    try:
        blob = parse_save_text(text)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(log_rows(blob)))
    else:
        print("\n".join(table(blob)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
