#!/usr/bin/env python3
"""Measure the load of the launch itself on each part of Boop, in the real sim.

The launch is a real contact: the launcher's plate pushes Boop, and the solver gives the crush and
the stretch of each part (server/range_world.py). The sim has no formula for that load. This tool
launches the real sim at each pull, for each launcher tier, each material and three aim angles, and
records the top crush (J/kg) and the top stretch ratio of each part that the launch causes. It
writes ``server/range_launch_load.json``.

The window of a launch: from the release of the pull to AFTER_S after the launcher lets him go, or
to his first touch of the ground or of a piece after the sim's own launch window (``in_launch`` in
``RangeWorld._body_tick``), if that comes first. The window is longer than the sim's: the limbs of a
soft body whip after the push, and their load is at its top 0.05 to 0.1 s after the release, in
free air (measured 2026-12-08: a full pull of the Giant Band broke both arms 0.083 s after the
release, with the top gear on). The launches are on the Open Field: its launcher stands 5 m up,
so he touches nothing in the window.

``server/range_launch.py`` reads the file. It sets the load against the limits of the gear that he
wears, and gives the part of the pull where the launch itself hurts him (the gauge's hurt zone).

The load does not change with the gear (the gear changes the limits only), so the tool wears the
top gear: nothing gives out before the top of the pull, and the load stays clean.

Run it again after each change of the solver, of a launcher's speed or of its stroke. The test
``tests/server/test_range_launch.py`` launches the real sim at the edge of the zone and fails when
the file does not agree with the sim.

Usage:
  python tests/server/measure_launch_load.py            # write the file
  python tests/server/measure_launch_load.py --print    # the hurt pull of some kits, from the file
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import StageRig  # noqa: E402

from server import range_launch as rlaunch  # noqa: E402
from server import range_levels as rl  # noqa: E402
from server import range_progress as rp  # noqa: E402
from server import range_world as rwm  # noqa: E402

PRESETS = (0, 1, 2, 3)
PULL_STEP = 0.025
PULL_LO = 0.30
TOP_GEAR = {"helmet": 3, "kneepads": 3, "chestpad": 3}
# Three angles for each launcher: the two ends of its aim range and one between. The load changes
# by 3 percent or less over the range (measured 2026-12-08), but where the load is flat against
# the pull, 1 percent of load moves the zone's edge by 3 percent of the pull. The zone of an aim
# comes from the two angles next to it (server/range_launch.py).
ANGLES_DEG = {"sling": (0.0, 45.0, 85.0), "cannon": (-30.0, 10.0, 45.0)}
AFTER_S = rwm.LAUNCH_WINDOW_S  # the load of a launch is over by this time after the launcher lets him go (the sim's own window)
COURSE = "field"  # free air after the launcher


def pulls() -> list[float]:
    n = int(round((1.0 - PULL_LO) / PULL_STEP))
    return [round(PULL_LO + i * PULL_STEP, 4) for i in range(n + 1)]


def launch_load(rig: StageRig, launcher: str, pull: float, angle_deg: float, kit: dict[str, int]) -> dict[str, Any]:
    """One launch of the real sim on the Open Field, to the end of the launch's window. The top
    crush and the top stretch of each part in the window, and the parts that gave out in it."""
    rw = rig.rw
    if rw.phase != "room":
        rig.again()
    levels = {"sling": 0, "cannon": 0, "helmet": 0, "kneepads": 0, "chestpad": 0, "glide": 0, **kit}
    rig.kit = levels
    if rw.course != COURSE or rw.launcher != launcher:
        rig.p.command({"cmd": "range_kit", **levels, "open": 6})
        r = rig.p.command({"cmd": "range_level", "course": COURSE, "launcher": launcher})
        assert r.get("ok", True) is not False, r
        rig.p.wait(0.1)
    rig.p.command({"cmd": "range_kit", **levels, "open": 6})
    a = math.radians(angle_deg)
    rig.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
    crush = np.zeros(len(rl.PARTS))
    tear = np.zeros(len(rl.PARTS))
    gave: list[str] = []
    for _ in range(240):
        if rw.run is None or rw.phase != "flight":
            break
        rig.p.tick(1)
        run = rw.run
        if run is None:
            break
        since = run.time_s - run.launch_end_s if run.launch_end_s >= 0.0 else -1.0
        in_launch = run.launching or (run.launch_end_s >= 0.0 and since <= rwm.CRUSH_WINDOW_S + 1e-9)
        if not in_launch and (since > AFTER_S + 1e-9 or rw._touch_prev):
            break
        crush = np.maximum(crush, rw.part_crush)
        tear = np.maximum(tear, rw.part_tear)
        gave = [rl.PARTS[i] for i in run.gave]
    if rw.phase == "flight":
        rig.again()
    return {"crush": crush, "tear": tear, "gave": gave}


def set_preset(rig: StageRig, preset: int) -> None:
    rig.p.command({"cmd": "set_preset", "preset": int(preset)})
    rig.p.wait(0.2)


def measure() -> dict[str, Any]:
    """The rows of the file. No part may give out in a launch's window: a part that gives out ends
    the run and cuts its load short. The top gear covers the head, the body and the legs, but no
    gear covers the arms, and Body 2's arms go past their tear limit in the strongest launches
    (measured 2026-12-09). So the limits are out of reach while the tool measures."""
    crush_keep, tear_keep = dict(rl.PART_LIMIT_JKG), dict(rl.TEAR_LIMIT)
    rl.PART_LIMIT_JKG.update({k: v * 100.0 for k, v in crush_keep.items()})
    rl.TEAR_LIMIT.update({k: v * 100.0 for k, v in tear_keep.items()})
    try:
        return _measure()
    finally:
        rl.PART_LIMIT_JKG.update(crush_keep)
        rl.TEAR_LIMIT.update(tear_keep)


def _measure() -> dict[str, Any]:
    grid = pulls()
    rows = []
    t0 = time.time()
    for preset in PRESETS:
        rig = StageRig()
        set_preset(rig, preset)
        for launcher in ("sling", "cannon"):
            tiers = rp.KIT[launcher]["tiers"]
            for tier, (speed, _price) in enumerate(tiers):
                if float(speed) <= 0.0:
                    continue
                for ang in ANGLES_DEG[launcher]:
                    crush, tear = [], []
                    for pull in grid:
                        r = launch_load(rig, launcher, pull, ang, {**TOP_GEAR, launcher: tier})
                        crush.append([round(float(x), 1) for x in r["crush"]])
                        tear.append([round(float(x), 3) for x in r["tear"]])
                    rows.append({"preset": preset, "launcher": launcher, "speed_mps": float(speed), "angle_deg": float(ang),
                                 "crush": crush, "tear": tear})
                print(f"preset {preset} {launcher} {speed:g} m/s: done ({time.time() - t0:.0f} s)", flush=True)
    return {
        "about": "The top crush (J/kg) and the top stretch ratio of each part that a launch causes, by pull. "
                 "Made by tests/server/measure_launch_load.py from the real sim. Do not edit by hand.",
        "after_s": AFTER_S,
        "parts": list(rl.PARTS),
        "pull": grid,
        "rows": rows,
    }


def write(data: dict[str, Any], path: Path) -> None:
    head = {k: v for k, v in data.items() if k != "rows"}
    lines = ["{"]
    for k, v in head.items():
        lines.append(f" {json.dumps(k)}: {json.dumps(v)},")
    lines.append(' "rows": [')
    rows = data["rows"]
    for i, r in enumerate(rows):
        lines.append("  " + json.dumps(r, separators=(",", ":")) + ("," if i + 1 < len(rows) else ""))
    lines.append(" ]")
    lines.append("}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def show() -> None:
    """The zone of some kits, from the file (server/range_launch.py)."""
    for launcher in ("sling", "cannon"):
        for tier, (speed, _price) in enumerate(rp.KIT[launcher]["tiers"]):
            if float(speed) <= 0.0:
                continue
            for chest in range(4):
                gear = {"body": rp.kit_value("chestpad", chest), "legs": rp.kit_value("kneepads", min(chest, 3)),
                        "head": rp.kit_value("helmet", min(chest, 3))}
                z = rlaunch.launch_zone(launcher, float(speed), gear)
                if z is None:
                    print(f"{launcher} {speed:g}: no row")
                    continue
                by = " ".join(f"{a:g}:{h:.3f}" for a, _r, h in z["angles"])
                print(f"{launcher:6s} {speed:5g} m/s gear tier {chest}: risk from {z['risk']:.3f}, hurt from {z['hurt']:.3f} "
                      f"({z['part']}), safe speed {z['safe_mps']:.1f} m/s | hurt by angle {by}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--print", action="store_true", dest="show")
    args = ap.parse_args()
    if args.show:
        show()
        return 0
    data = measure()
    write(data, rlaunch.DATA_PATH)
    print(f"wrote {rlaunch.DATA_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
