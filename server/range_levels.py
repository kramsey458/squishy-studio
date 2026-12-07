"""The Range's six stages and Boop's part limits (docs/RANGE.md sections 4 and 6).

Pure data, made by hand. No I/O, no clock, no randomness. ``server/range_world.py``
builds a stage's world from these rows, and ``server/range_progress.py`` pays a
run. A new stage is a new row. A number marked (dv) is a design value until a
script measures it (``tests/server/measure_range_stages.py``); the work log
(``docs/worklog/opus-range.md``) records which ones are measured.

Units: metres, newtons, J/kg. Rig coordinates: ``x`` from the launcher, ``y``
from the floor. The rig's x = 0 is ``RIG_GAP_M`` to the right of the room's open
wall.

A stage has:

- ``size``: [width, height] of the rig, for the still overview (dv).
- ``launch``: [x, y] where Boop stands at the launcher (y: the top of a ledge).
- ``pieces``: the rig in the piece schema of the room builder (kind, pos, angle,
  length, params; ``server/range_pieces.py``). Barriers and targets are goals. The
  thickness of a piece is its kind's (a plank is 5 cm): each face sits where the design
  puts it. ``w`` and ``side`` only draw a block behind a face (side 1: along the piece's
  normal, -1: against it).
- ``pay``: the Test Pay rate, the first-clear prize, the repeat prize ($, dv).
- ``tests``: the launches that prove the window (``tests/server/test_range_stages.py``).
  ``kit`` is the kit of the test, ``clear`` the launch that clears
  ([launcher, pull, angle_deg, hold]), ``hard`` a launch that is too hard
  (a knock-out or a limb pop). hold: ``""`` (a tuck all the way) or ``"spread"``.
"""
from __future__ import annotations

from typing import Any

from .range_pieces import seg

# Boop's parts (assets/boop/boop.json part_names), in the order of the asset.
PARTS: tuple[str, ...] = ("head", "torso", "pelvis", "arm_l", "arm_r", "leg_l", "leg_r")
# Over its limit, a part in CORE knocks Boop out; any other part pops off.
CORE_PARTS = frozenset({"head", "torso", "pelvis"})
# The gear that covers each part (server/range_progress.py KIT: the boost that holds its factor).
PART_GEAR: dict[str, str] = {
    "head": "range_gear_head",
    "torso": "range_gear_body",
    "pelvis": "range_gear_body",
    "arm_l": "range_gear_arms",
    "arm_r": "range_gear_arms",
    "leg_l": "range_gear_legs",
    "leg_r": "range_gear_legs",
}

# Crush: the bare limit of each part's mean elastic energy per kilogram over 3 ticks (J/kg).
# The pelvis's limit is measured, not the design value (95): the cannon's plate pushes the pelvis, and
# at 56 J/kg a near-full charge of the first Spring Cannon knocks a bare Boop out in the barrel while no
# Sling launch does (docs/worklog/opus-range.md, "Launch loads"). The others are design values (dv).
PART_LIMIT_JKG: dict[str, float] = {
    "head": 85.0,
    "torso": 95.0,
    "pelvis": 56.0,
    "arm_l": 55.0,
    "arm_r": 55.0,
    "leg_l": 65.0,
    "leg_r": 65.0,
}
# Tear: the bare limit of a limb's stretch ratio (shoulder or hip to its end) held for 2 ticks. A leg's
# limit grows with the kneepads' factor. Measured scale: launches stretch a limb 1.9 to 3.2 times in the
# soft stand-in, so the limits sit above that (the design's 1.70 and 1.75 were for one bone).
TEAR_LIMIT: dict[str, float] = {"arm_l": 3.4, "arm_r": 3.4, "leg_l": 3.0, "leg_r": 3.0}

RIG_GAP_M = 2.0  # from the room's open wall to the rig's x = 0
VIEW_M = (9.6, 5.4)  # the play view (dv): Boop 0.40 m is 53 px tall at 720p
STAND_X_M = -0.35  # Boop stands this far behind the launcher's x = 0

LEVELS: tuple[dict[str, Any], ...] = (
    {
        "key": "s1",
        "name": "Cardboard Door",
        "goal_text": "Break the door. Stay whole.",
        "size": [12.0, 5.5],
        "launch": [0.0, 0.0],
        "pieces": [
            seg("barrier", (8.0, 0.0), (8.0, 6.0), key="door", need_n=1200.0, mat="cardboard"),
            seg("foam", (12.6, 0.0), (12.6, 6.0), key="foam", soft=0.7, mat="foam"),
        ],
        "pay": {"rate": 10.0, "first": 50.0, "repeat": 5.0},
        "tests": {"kit": {}, "weak": ["sling", 0.30, 20.0, ""], "clear": ["sling", 0.75, 20.0, ""], "hard": ["sling", 1.0, 10.0, ""]},
    },
    {
        "key": "s2",
        "name": "Skylight Drop",
        "goal_text": "Lob over the divider, dive through the glass, survive the floor.",
        "size": [18.0, 8.5],
        "launch": [0.0, 0.0],
        "pieces": [
            seg("plank", (8.0, 0.0), (8.0, 4.5), key="divider", mat="concrete", w=0.25),
            seg("barrier", (10.0, 3.5), (15.0, 3.5), key="glass", need_n=1800.0, mat="glass"),
            seg("plank", (18.025, 0.0), (18.025, 8.5), key="end", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 16.0, "first": 80.0, "repeat": 8.0},
        "tests": {"kit": {"helmet": 1}, "weak": ["sling", 0.6, 60.0, ""], "clear": ["sling", 1.0, 65.0, ""], "hard": ["sling", 1.0, 65.0, ""]},
    },
    {
        "key": "s3",
        "name": "Bullseye Bell",
        "goal_text": "Pass under the beam, ring the bell, survive the stop.",
        "size": [18.0, 5.5],
        "launch": [0.0, 0.0],
        "pieces": [
            seg("plank", (9.0, 2.825), (9.0, 5.5), key="beam", mat="steel", w=0.3),
            seg("target", (15.5, 1.3), (15.5, 1.9), key="bell", need_n=500.0, mat="brass"),
            seg("plank", (17.725, 0.0), (17.725, 5.5), key="backstop", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 26.0, "first": 130.0, "repeat": 14.0},
        "tests": {"kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 1}, "weak": ["sling", 0.4, 15.0, ""], "clear": ["sling", 0.8, 15.0, ""], "hard": ["cannon", 1.0, 8.0, ""]},
    },
    {
        "key": "s4",
        "name": "Brick Wall",
        "goal_text": "Break the bricks, brake before the backstop.",
        "size": [20.0, 6.0],
        "launch": [0.0, 0.0],
        "pieces": [
            seg("barrier", (12.0, 0.0), (12.0, 6.5), key="bricks", need_n=3000.0, mat="brick"),
            seg("plank", (19.225, 0.0), (19.225, 6.5), key="backstop", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 42.0, "first": 210.0, "repeat": 22.0},
        "tests": {"kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "weak": ["sling", 0.5, 15.0, ""], "clear": ["cannon", 0.9, 12.0, ""], "hard": ["cannon", 1.0, 8.0, ""]},
    },
    {
        "key": "s5",
        "name": "Skip and Dunk",
        "goal_text": "Stay low, skip off the pad, break the shutter, land whole.",
        "size": [26.0, 6.5],
        "launch": [0.0, 3.0],
        "pieces": [
            seg("plank", (-1.6, 2.975), (0.6, 2.975), key="ledge", mat="concrete", w=0.3, side=-1),
            seg("plank", (-0.5, 0.0), (-0.5, 2.95), key="ledge_post", mat="concrete", w=0.5),
            seg("plank", (4.0, 4.35), (18.0, 4.35), key="ceiling", mat="concrete", w=0.3, side=1),
            seg("pad", (10.5, 0.035), (13.5, 0.035), key="pad", mat="rubber"),
            seg("plank", (22.0, 2.35), (26.0, 2.35), key="shelf", mat="wood", w=0.15, side=-1),
            seg("plank", (22.1, 0.0), (22.1, 2.325), key="shelf_post", mat="wood", w=0.15),
            seg("barrier", (24.0, 2.5), (24.0, 6.5), key="shutter", need_n=2400.0, mat="wood"),
            seg("plank", (26.225, 0.0), (26.225, 6.5), key="end", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 66.0, "first": 330.0, "repeat": 35.0},
        "tests": {"kit": {"helmet": 2, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "weak": ["cannon", 0.5, -5.0, ""], "clear": ["cannon", 0.9, -5.0, ""], "hard": ["cannon", 1.0, -10.0, ""]},
    },
    {
        "key": "s6",
        "name": "The Big Wall",
        "goal_text": "Break all three in one launch, land whole.",
        "size": [36.0, 9.0],
        "launch": [0.0, 4.0],
        "pieces": [
            seg("plank", (-1.6, 3.975), (0.6, 3.975), key="tower", mat="concrete", w=0.3, side=-1),
            seg("plank", (-0.5, 0.0), (-0.5, 3.95), key="tower_post", mat="concrete", w=0.6),
            seg("plank", (10.0, 0.0), (10.0, 2.35), key="sill", mat="concrete", w=0.3),
            seg("barrier", (10.0, 2.6), (10.0, 9.0), key="glass", need_n=1600.0, mat="glass"),
            seg("pad", (15.5, 0.035), (18.5, 0.035), key="pad", mat="rubber"),
            seg("barrier", (24.0, 0.0), (24.0, 9.0), key="timber", need_n=2800.0, mat="wood"),
            seg("barrier", (31.0, 0.0), (31.0, 9.0), key="bricks", need_n=3800.0, mat="brick"),
            seg("foam", (35.6, 0.0), (35.6, 6.0), key="foam", soft=1.2, mat="foam"),
        ],
        "pay": {"rate": 100.0, "first": 500.0, "repeat": 55.0},
        "tests": {"kit": {"helmet": 2, "kneepads": 2, "sling": 2, "cannon": 3, "chestpad": 2}, "weak": ["cannon", 0.5, 5.0, ""], "clear": ["cannon", 1.0, 5.0, ""], "hard": ["cannon", 1.0, 5.0, ""]},
    },
)


def level_count() -> int:
    return len(LEVELS)


def level(index: int) -> dict[str, Any]:
    return LEVELS[max(0, min(len(LEVELS) - 1, int(index)))]


def part_index(name: str) -> int:
    return PARTS.index(name)
