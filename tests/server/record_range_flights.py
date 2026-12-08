"""Record Boop's centre at each tick of real Range launches, for the scroll camera's test.

Writes tests/e2e/fixtures/range_flights.json: per flight the stage's size, launch point and
pieces (the camera's frames come from them) and Boop's centre (x, y) at 60 Hz from the launch to
one second into the tally. tests/e2e/test_range_logic.mjs runs the page's scroll camera on them:
Boop stays in the frame, the acceleration stays under its bound, and the view does not shake.

  python tests/server/record_range_flights.py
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

from server import range_levels as rl  # noqa: E402

OUT = REPO_ROOT / "tests" / "e2e" / "fixtures" / "range_flights.json"

# (stage index, kit or None for the stage's test kit, launcher, pull, angle in degrees); the cannon
# shots use the best cannon (34 m/s), the hardest case for the camera
CASES = [
    (0, {}, "sling", 0.7, 20.0),
    (1, {"helmet": 1}, "sling", 0.7, 65.0),
    (1, {"helmet": 1}, "sling", 1.0, 85.0),
    (3, None, "cannon", 1.0, 12.0),
    (3, None, "cannon", 0.85, 12.0),
    (4, None, "cannon", 0.8, -6.0),
    (5, None, "cannon", 0.7, 5.0),
    (5, None, "cannon", 1.0, 5.0),
    (5, None, "cannon", 0.95, -30.0),
    # Stage 6's band (its test kit has Spring Cannon 3): the shots land on the floor pad, which
    # throws him up at once (proof 2 found a turn up and down of the view there)
    (5, None, "cannon", 0.8, 5.0),
    (5, None, "cannon", 0.85, 5.0),
    (5, None, "cannon", 0.9, 5.0),
    # Proof 2's own flights, each with the kit that proof 2 gives it (tests/e2e/range_page_proof.py).
    # Its stage 6 clear (above: Spring Cannon 3, 0.9 at 5 deg) shook the view in y on the page
    # (2026-12-07): at each barrier break Boop's drawn place held for two frames, then jumped.
    (0, {}, "sling", 0.45, 20.0),
    (0, {}, "sling", 0.5, 0.0),
    (0, {}, "sling", 0.5, 40.0),
    (2, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 1}, "cannon", 0.8, 20.0),
    (3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 0}, "cannon", 0.9, 12.0),
    (1, {"helmet": 1}, "sling", 1.0, 65.0),
]


def _level(row: dict) -> dict:
    pieces = [
        {
            "kind": p["kind"],
            "key": p.get("key", ""),
            "pos": [round(float(p["pos"][0]), 4), round(float(p["pos"][1]), 4)],
            "length": float(p.get("length", 0.0)),
            "angle": float(p.get("angle", 0.0)),
            "params": {"w": float(p["params"]["w"])} if "w" in (p.get("params") or {}) else {},
        }
        for p in row.get("pieces", [])
    ]
    return {"key": row["key"], "size": [float(v) for v in row["size"]], "launch": [float(v) for v in row.get("launch", [0.0, 0.0])], "pieces": pieces}


def main() -> int:
    rig = StageRig()
    flights = []
    for i, kit, launcher, pull, ang in CASES:
        row = rl.LEVELS[i]
        k = dict(row["tests"]["kit"]) if kit is None else dict(kit)
        if launcher == "cannon" and kit is None:  # the best cannon; a kit given here is kept as it is
            k["cannon"] = 3
        rig.stage(i, k)
        rw = rig.rw
        a = math.radians(ang)
        rig.p.command({"cmd": "range_launch", "dir": [math.cos(a), math.sin(a)], "pull": float(pull), "launcher": launcher})
        pts = []
        t = 0.0
        while rw.phase == "flight" and t < 12.0:
            pts.append([round(float(rw._com[0]), 4), round(float(rw._com[1]), 4)])
            rig.p.tick(1)
            t += TICK_S
        for _ in range(60):
            pts.append([round(float(rw._com[0]), 4), round(float(rw._com[1]), 4)])
            rig.p.tick(1)
        run = rw.last_run or {}
        rig.again()
        ox, oy = rw.rig_origin()
        flights.append(
            {
                "level": _level(row),
                "rig": [round(ox, 4), round(oy, 4)],
                "launcher": launcher,
                "pull": pull,
                "angle_deg": ang,
                "result": run.get("result", ""),
                "broken": list(run.get("broken", []) or []),
                "com": pts,
            }
        )
        print(row["key"], launcher, pull, ang, run.get("result", ""), len(pts), "frames", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"tick_s": TICK_S, "flights": flights}, fh, separators=(",", ":"))
        fh.write("\n")
    print("wrote", OUT.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
