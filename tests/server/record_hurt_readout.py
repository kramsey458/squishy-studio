"""Record real Range runs for the run card's read-out test.

Writes tests/e2e/fixtures/hurt_readout_runs.json: per run the stage's row as HELLO gives it to the
page (size, launch point, pieces) and the run's full record (SCENE.range.last_run, with its "hurt"
record: server/range_readout.py). tests/e2e/test_hurt_readout.mjs makes the card's read-out from
them and checks that each fact on it is a number of the record.

  python tests/server/record_hurt_readout.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
for _p in (str(REPO_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from range_rig import StageRig  # noqa: E402

OUT = REPO_ROOT / "tests" / "e2e" / "fixtures" / "hurt_readout_runs.json"

# (name, stage index, kit, launcher, pull, angle in degrees, held pose)
CASES = [
    # A knock-out at the launch: a full pull of the sling crushes his chest
    ("ko_launch", 0, {"helmet": 1}, "sling", 1.0, 20.0, ""),
    # A knock-out at a wall: the cannon throws him head first into the bricks
    ("ko_wall", 3, {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "cannon", 0.95, 12.0, ""),
    # A torn arm at the bricks: top gear, spread
    ("torn_arm", 3, {"helmet": 3, "kneepads": 3, "sling": 1, "cannon": 4, "chestpad": 3}, "cannon", 0.86, 20.0, "spread"),
    # Both legs torn at the launch: a low cannon shot with no kneepads
    ("torn_legs", 2, {"helmet": 3, "kneepads": 0, "sling": 1, "cannon": 3, "chestpad": 2}, "cannon", 0.8, -5.0, ""),
    # A miss: he stops short of the door
    ("short", 0, {}, "sling", 0.35, 10.0, ""),
    # A miss: he reaches the door with too little force
    ("soft", 0, {}, "sling", 0.45, 20.0, ""),
    # A miss: he flies high, hits the wall over the door and falls back
    ("over", 0, {}, "sling", 0.65, 50.0, ""),
    # A clear
    ("clear", 0, {}, "sling", 0.7, 20.0, ""),
]


def main() -> int:
    runs = []
    for name, lv, kit, launcher, pull, ang, hold in CASES:
        rig = StageRig(seed=7, preset=1)
        rig.stage(lv, kit)
        level = rig.rw.hello()["levels"][lv]
        run = rig.launch(launcher, pull, ang, hold)
        runs.append({"name": name, "kit": kit, "level": level, "run": json.loads(json.dumps(run))})
        h = run.get("hurt", {})
        print(name, run.get("result"), run.get("why"), run.get("part"), len(h.get("hits", [])), "hits", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"runs": runs}, fh, separators=(",", ":"))
        fh.write("\n")
    print("wrote", OUT.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
