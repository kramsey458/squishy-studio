"""Wall needs from measured hits (docs/GAME.md §11.3, the tuning rule).

For each wall, two kits fly into it at a full pull at three angles, with the
walls before it broken: the expected kit (EXPECTED below: the plain player's kit
one Sling level before the wall should fall, from the 10-minute player's run
rows) and the same kit with the next Sling level. They fly like the new player
(range_new_player.Pilot): glide, then tuck when a dive reaches the wall.

need = the midpoint of the two median forces, so the next Sling breaks the wall
and the kit before it does not. Prints the forces and the rule's need.

Usage: python tests/server/measure_range_walls.py [wall number ...]
"""
from __future__ import annotations

import math
import statistics
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from economy_sim import Player, make_core  # noqa: E402
from range_new_player import Pilot  # noqa: E402
from server import range_progress as rp  # noqa: E402

# wall number -> (kit levels, preset, fill): the plain player's kit one Sling level before the wall
# should fall (session F of the 10-minute player, worklog section 11). The next Sling breaks it.
EXPECTED: dict[int, tuple[dict[str, int], int, str]] = {
    1: ({"sling": 2, "skin": 0, "bounce": 0}, 1, "air"),  # Sling 16, Gummy: Sling 18 breaks it
    2: ({"sling": 7, "skin": 1, "bounce": 1}, 2, "air"),  # Sling 26, Skin 0.22, Rubber: Sling 30 breaks it
    3: ({"sling": 12, "skin": 1, "bounce": 1}, 2, "air"),  # Sling 38, Skin 0.22: Sling 40 breaks it
}
ANGLES = (30.0, 35.0, 40.0)


def one_hit(wall: int, angle: float, expected: tuple[dict[str, int], int, str] | None = None) -> float | None:
    """The peak force of one flight into ``wall`` (None if it does not reach it)."""
    kit, preset, fill = expected or EXPECTED[wall]
    core = make_core()
    p = Player(core)
    p.command({"cmd": "set_preset", "preset": preset})
    p.command({"cmd": "range", "on": True})
    p.command({"cmd": "range_levels", **kit, "walls": wall - 1, "fill": fill})
    p.wait(0.5)
    rw = core.backend._range
    a = math.radians(angle)
    p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": 1.0})
    pilot = Pilot()  # the new player's plain rule: glide, then a tuck dive that reaches the wall
    while rw.phase == "flight" and pilot.t < 60.0:
        pilot.step(p, rw)
    hits = [w for w in (rw.last_run or {}).get("walls", []) if w["wall"] == wall]
    return float(hits[0]["force_n"]) if hits else None


def _median_hit(wall: int, expected: tuple[dict[str, int], int, str], label: str) -> float | None:
    forces: list[float] = []
    for ang in ANGLES:
        f = one_hit(wall, ang, expected)
        print(f"wall {wall} {label} angle {ang:4.0f}: " + ("did not reach" if f is None else f"{f / 1000:.2f} kN"), flush=True)
        if f is not None:
            forces.append(f)
    return statistics.median(forces) if forces else None


def main() -> int:
    for wall in [int(a) for a in sys.argv[1:]] or sorted(EXPECTED):
        kit, preset, fill = EXPECTED[wall]
        nxt = {**kit, "sling": min(rp.kit_top("sling"), kit["sling"] + 1)}
        before = _median_hit(wall, (kit, preset, fill), f"sling {kit['sling']}")
        after = _median_hit(wall, (nxt, preset, fill), f"sling {nxt['sling']}")
        if before is not None and after is not None:
            need = 0.5 * (before + after)
            print(
                f"wall {wall}: median {before / 1000:.2f} kN, next Sling {after / 1000:.2f} kN -> need {need / 1000:.2f} kN"
                f" (table now {rp.WALLS[wall - 1]['need_n'] / 1000:.2f})",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
