"""Record the first metres of real Range launches, for the test of the aim's arc of dots.

Writes tests/e2e/fixtures/range_aim_paths.json: per launch the launcher, the aim (angle, pull),
the launch speed and the stroke the server used, Boop's seat (his centre at the launch), the
height of the launch floor, and his centre at each tick (60 Hz) for the first 0.6 s.
tests/e2e/test_range_logic.mjs draws the page's arc (``aimArc``) for each and checks that the
real path stays on it.

  python tests/server/record_range_aim_paths.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import TICK_S, StageRig  # noqa: E402

OUT = REPO_ROOT / "tests" / "e2e" / "fixtures" / "range_aim_paths.json"

# The angles of the repair brief (2026-12-07): the sling at 0, 20, 45, 70 and 85 deg, the cannon at
# -30, 0 and 45 deg (Spring Cannon 1 and 3), each at a light, a middle and a full pull. Stage 1 for
# the sling and stage 4 for the cannon: open floor for the first metres.
CASES = [("sling", 0, {"sling": 0}, a) for a in (0, 20, 45, 70, 85)]
CASES += [("cannon", 3, {"cannon": c}, a) for c in (1, 3) for a in (-30, 0, 45)]
PULLS = (0.3, 0.6, 1.0)
GEAR = {"helmet": 2, "kneepads": 2, "chestpad": 2}  # no knock-out at launch: the path is the point


def main() -> int:
    rig = StageRig()
    rw = rig.rw
    paths = []
    for launcher, stage, kit, ang in CASES:
        for pull in PULLS:
            rig.stage(stage, {**GEAR, **kit})
            a = math.radians(ang)
            r = rig.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": pull, "launcher": launcher})
            res = r.get("result", {})
            seat = [round(float(rw._com[0]), 4), round(float(rw._com[1]), 4)]
            pts = []
            for _ in range(36):
                rig.p.tick(1)
                pts.append([round(float(rw._com[0]), 4), round(float(rw._com[1]), 4)])
            lp = rw.launch_point()
            paths.append(
                {
                    "launcher": launcher,
                    "kit": kit,
                    "angle_deg": ang,
                    "pull": pull,
                    "speed_mps": float(res["speed_mps"]),
                    "stroke_m": float(res["stroke_m"]),
                    "seat": seat,
                    "floor_y": round(float(lp[1]), 4),
                    "com": pts,
                }
            )
            print(launcher, kit, ang, pull, res["speed_mps"], flush=True)
            rig.p.command({"cmd": "range_end"})
            rig.p.tick(3)
            rig.again()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"tick_s": TICK_S, "paths": paths}, fh, separators=(",", ":"))
        fh.write("\n")
    print("wrote", OUT.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
