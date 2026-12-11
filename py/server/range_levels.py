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
- ``tests``: the launches that prove the window (``tests/server/test_range_stages.py`` and
  ``tests/server/range_proof.py``). ``kit`` is the kit of the stage's tests (the kit a new player
  has there), ``band`` the launcher, angle and hold of the pull sweep, ``weak`` a launch that is
  too soft, ``clear`` one that clears ([launcher, pull, angle_deg, hold]) and ``hard`` one that is
  too hard or unarmoured (a knock-out or a limb pop), with the kit changes of that launch.
  hold: ``""`` (a tuck all the way) or ``"spread"``.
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

# Crush: the bare limit of each part (J/kg). The crush of a part is its elastic energy per kilogram
# plus half the square of the speed that contacts took from Boop through that part, over 3 ticks
# (server/range_world.py). Set from the stand-in's measured key hits (tests/server/measure_range_hits.py,
# docs/worklog/opus-range.md "Limits from the key hits"): each stage's clear launches stay under the
# limit with that stage's gear, and the too hard launches of each stage go over it.
# - head 25 (was 40; the hurt window, 2026-12-08, docs/worklog/opus-hurt-window.md): the stop at a
#   wall comes through his head (the cannon fires him head first, and the head leads in 12 of the 16
#   kits and stages of tests/server/measure_hurt_window.py). At 40 no pull of a stage's launcher hurt
#   him at the wall: each too-hard pull knocked him out in the launcher. 25 is 40 / 1.6, so the Hard
#   Hat gives the old bare limit back, and each helmet tier widens the band that he survives at the
#   wall.
# - torso 56 (was 70 for Body 1; Body 2 on the Range, 2026-12-09, docs/worklog/opus-body-2.md): the
#   sling's pouch pushes it. Body 2's soft trunk takes the push: a full pull of Sling 1 reaches 80
#   (Body 1: 97), 0.9 of it 65, 0.85 of it 57-60. The rule of before holds with 56: the launch holds
#   70 (LAUNCH_HOLD), so a full pull is a knock-out through his chest at launch and 0.9 leaves him
#   whole. Sling 2 full reaches 119-123 (the Puffy Vest x1.43 holds 100). The stage 6 clears reach
#   106 in the barrel with Chest 2 (x2.4 holds 168).
# - pelvis 56: the cannon's plate pushes it. A full charge is always too hard (docs/RANGE.md section
#   5, 2026-12-07): Cannon 1 full reaches 58 at every angle (a knock-out in the barrel on stage 3;
#   0.9 of the charge reaches 55), Cannon 2 full with the Puffy Vest (x1.43: 80) reaches 84 to 86
#   on stages 4 and 5, Cannon 3 full reaches 133 (Stunt Armor x2.4: 134).
# - legs 26: a spread landing on stages 2 and 3 reaches 26 to 29 (a pop; Kneepads 1 hold it). The
#   cannon's launch loads the legs: Cannon 2 full reaches 39 (Foam Pads x1.45: 37.7, a pop on stage
#   4; 0.9 of the charge reaches 32), Cannon 3 full 58 (Spring Guards x2.1: 54.6, a pop on stage 6;
#   Spring Guards are x2.2 since 2026-12-09, server/range_progress.py).
# - arms 55: no clear goes over it (stage 6 at full pull reaches 49).
PART_LIMIT_JKG: dict[str, float] = {
    "head": 25.0,
    "torso": 56.0,
    "pelvis": 56.0,
    "arm_l": 55.0,
    "arm_r": 55.0,
    "leg_l": 26.0,
    "leg_r": 26.0,
}
# Tear: the bare limit of a limb's stretch ratio (shoulder or hip to its end) held for 2 ticks. A leg's
# limit grows with the kneepads' factor, and material scaling reflects elastic stretchability (taut
# Rubber stretches 15% further before snapping; soft Jelly naturally hits 4.2-5.0x on hard pulls).
# - arms 3.8 (was 3.4 for Body 1; Body 2 on the Range, 2026-12-09, docs/worklog/opus-body-2.md): the
#   rule of before is that a Gummy or Dough arm holds the launch of each launcher and a Jelly arm
#   tears at the top of the Super Coil. Body 1's Gummy and Dough arms stretched to 3.2-3.4 in a
#   launch. Body 2's whip further: the Super Coil's full pull stretches them to 4.37 (Gummy) and 4.16
#   (Dough), and 3.4 (4.0 in the launch) tore Gummy's arms from 0.9 of the pull. 3.8 holds 4.5 in
#   the launch. Jelly reaches 4.6 at 0.95 and 4.9 at a full pull: it tears there.
# - legs 3.0: Body 2's legs stretch as Body 1's in a launch (tests/server/measure_launch_load.py).
TEAR_LIMIT: dict[str, float] = {"arm_l": 3.8, "arm_r": 3.8, "leg_l": 3.0, "leg_r": 3.0}
TEAR_MAT_MUL: dict[int, float] = {0: 1.00, 1: 1.00, 2: 1.15, 3: 1.00}
# The launch is gentle on the body, the stop at a wall is not (the owner, 2026-12-08: "if i fail because
# boop breaks something i should see and feel it"). In the launch (the plate's push and the whip of his
# limbs after it: range_world.LAUNCH_WINDOW_S) each part holds this much more than its limit: the crush
# limit times LAUNCH_HOLD, the stretch past 1 times LAUNCH_HOLD. The gauge's red zone uses the same rule
# (server/range_launch.py). At 1.0 each too-hard pull of each stage knocked him out in the launcher
# (tests/server/measure_hurt_window.py, docs/worklog/opus-hurt-window.md). At 1.25 the cannon's zone
# leaves the gauge with each stage's own gear (its push plateaus at 1.0 to 1.12 of the hip's limit),
# and the Sling's starts at about 0.9 of the pull: a too-fast arrival meets the wall. A coil that is
# strong for the body's gear still has a zone (the Super Coil with no chest pad: 0.6).
LAUNCH_HOLD = 1.25

RIG_GAP_M = 2.0  # from the room's open wall to the rig's x = 0
# The play view at 16:9 (the owner, 2026-12-07: "camera needs zooming out"). 10 m wide, with the launcher
# 1.6 m from the left edge, shows the goal of stages 1 and 2 (8 m out) from the launcher. Boop (0.39 m)
# stands about 75 px tall at 1920x1080, 58 px in a window 1500 px wide (it was 6.8 m: 110 px)
VIEW_M = (10.0, 5.625)
STAND_X_M = -0.80  # the server keeps Boop's rest body this far behind the launcher's x = 0; the page draws him in the seat

LEVELS: tuple[dict[str, Any], ...] = (
    {
        "key": "s1",
        "name": "Cardboard Door",
        "goal_text": "Break the door. Stay whole.",
        "size": [12.0, 5.5],
        "launch": [0.0, 0.0],
        "pieces": [
            # A doorway 2.3 m high under a concrete lintel: aim counts (2026-12-07)
            seg("barrier", (8.0, 0.0), (8.0, 2.3), key="door", need_n=1200.0, mat="cardboard"),
            seg("plank", (8.0, 2.46), (8.0, 6.0), key="lintel", mat="concrete", w=0.3),
            seg("foam", (12.6, 0.0), (12.6, 6.0), key="foam", soft=0.7, mat="foam"),
        ],
        "pay": {"rate": 12.0, "first": 50.0, "repeat": 5.0},
        "tests": {"kit": {}, "band": ["sling", 20.0, ""], "weak": ["sling", 0.5, 20.0, ""], "clear": ["sling", 0.7, 20.0, ""], "hard": ["sling", 1.0, 20.0, "", {}]},
    },
    {
        "key": "s2",
        "name": "Skylight Drop",
        "goal_text": "Lob over the divider, dive through the glass, survive the floor.",
        "size": [18.0, 8.5],
        "launch": [0.0, 0.0],
        "pieces": [
            # Closer divider (3.6 m, 1.9 m) + horizontal skylight (4.2..16.0 m at 2.5 m, 1500 N):
            # soft lobs (0.44..0.58) clear the divider and crack the glass (45..99% -> 0.14 pull band,
            # matching S4 brick), while strong dives (0.60..0.80) shatter cleanly (0.20 clear band).
            seg("plank", (3.6, 0.0), (3.6, 1.9), key="divider", mat="concrete", w=0.25),
            seg("barrier", (4.2, 2.5), (16.0, 2.5), key="glass", need_n=1500.0, mat="glass"),
            seg("plank", (18.025, 0.0), (18.025, 8.5), key="end", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 16.0, "first": 80.0, "repeat": 8.0},
        # The card does not offer these rows while this is the stage to play (the Shop still sells
        # them). A stronger band flies over the skylight at the pull that cleared before, and knocks
        # him out at the launch one step higher: the scripted new player bought the Thick Band here
        # and then failed 119 times (tests/server/range_proof.py, 2026-12-08).
        "offer_skip": ["sling"],
        "tests": {"kit": {"helmet": 1}, "band": ["sling", 65.0, ""], "weak": ["sling", 0.5, 65.0, ""], "clear": ["sling", 0.7, 65.0, ""], "hard": ["sling", 1.0, 65.0, "", {}]},
    },
    {
        "key": "s3",
        "name": "Bullseye Bell",
        "goal_text": "Pass under the beam, ring the bell, survive the stop.",
        "size": [18.0, 5.5],
        "launch": [0.0, 0.0],
        "pieces": [
            seg("plank", (9.0, 2.825), (9.0, 5.5), key="beam", mat="steel", w=0.3),
            seg("target", (15.5, 0.3), (15.5, 2.1), key="bell", need_n=420.0, mat="brass"),
            seg("plank", (17.725, 0.0), (17.725, 5.5), key="backstop", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 26.0, "first": 130.0, "repeat": 14.0},
        "tests": {"kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 1}, "band": ["cannon", 20.0, ""], "weak": ["cannon", 0.55, 20.0, ""], "clear": ["cannon", 0.8, 20.0, ""], "hard": ["cannon", 0.8, 10.0, "", {"cannon": 3}]},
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
        "tests": {"kit": {"helmet": 1, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "band": ["cannon", 12.0, ""], "weak": ["cannon", 0.55, 12.0, ""], "clear": ["cannon", 0.8, 12.0, ""], "hard": ["cannon", 0.95, 12.0, "", {"chestpad": 0}]},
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
            # Wider skip pad (6.5..15.0 m) + lower shelf (1.40 m) + reinforced timber shutter (2900 N):
            # medium skips (0.42..0.64) reach and split the wood shutter (0.22 pull near-miss crack band,
            # >= S4 brick's 0.14) while fast skips (0.65..0.90) smash straight through (0.25 clear band).
            seg("pad", (6.5, 0.035), (15.0, 0.035), key="pad", mat="rubber"),
            seg("plank", (22.0, 1.40), (26.0, 1.40), key="shelf", mat="wood", w=0.15, side=-1),
            seg("plank", (22.1, 0.0), (22.1, 1.375), key="shelf_post", mat="wood", w=0.15),
            seg("barrier", (24.0, 1.55), (24.0, 6.5), key="shutter", need_n=2900.0, mat="wood"),
            seg("plank", (26.225, 0.0), (26.225, 6.5), key="end", mat="concrete", w=0.4, side=-1),
        ],
        "pay": {"rate": 66.0, "first": 330.0, "repeat": 35.0},
        "tests": {"kit": {"helmet": 2, "kneepads": 1, "sling": 1, "cannon": 2, "chestpad": 1}, "band": ["cannon", -6.0, ""], "weak": ["cannon", 0.6, -6.0, ""], "clear": ["cannon", 0.8, -6.0, ""], "hard": ["cannon", 1.0, -6.0, "", {"kneepads": 0}]},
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
            # Widened clear window (2026-12-08): lower sill + shifted glass avoid low-pull sill KOs and
            # mid-band glass grazes; forward bounce pad catches 0.75-0.95 pulls while blocking full-pull Sling 1/2.
            seg("plank", (9.2, 0.0), (9.2, 1.85), key="sill", mat="concrete", w=0.3),
            seg("barrier", (9.2, 2.10), (9.2, 9.0), key="glass", need_n=550.0, mat="glass"),
            seg("pad", (18.5, 0.035), (23.2, 0.035), key="pad", mat="rubber"),
            seg("barrier", (24.0, 0.0), (24.0, 9.0), key="timber", need_n=1150.0, mat="wood"),
            seg("barrier", (29.2, 0.0), (29.2, 9.0), key="bricks", need_n=1800.0, mat="brick"),
            seg("foam", (34.2, 0.0), (34.2, 6.0), key="foam", soft=1.2, mat="foam"),
        ],
        "pay": {"rate": 100.0, "first": 500.0, "repeat": 55.0},
        "tests": {"kit": {"helmet": 2, "kneepads": 2, "sling": 1, "cannon": 3, "chestpad": 2}, "band": ["cannon", 5.0, ""], "weak": ["cannon", 0.65, 5.0, ""], "clear": ["cannon", 0.85, 5.0, ""], "hard": ["cannon", 0.95, 5.0, "", {"chestpad": 1}]},
    },
)


def level_count() -> int:
    return len(LEVELS)


def level(index: int) -> dict[str, Any]:
    return LEVELS[max(0, min(len(LEVELS) - 1, int(index)))]


def part_index(name: str) -> int:
    return PARTS.index(name)
