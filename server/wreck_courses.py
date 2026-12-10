"""The wrecking courses: Boop is a wrecking ball (docs/worklog/wreck-1.md).

Each course is a row of LONG_COURSES (server/range_flight.py adds them) with a ``wreck`` block:
the breakable pieces (server/wreck_pieces.py: a kind, a place and a size) and the share of the
course's value that clears it. The course pays for what broke on every run, and a chain pays more
than its parts (server/wreck.py). The first clear opens the next course.

The six courses differ in kind, and each has more than one good way to wreck it:

1. Tower Row: towers that fall on a glass house and on paint barrels.
2. Glass Street: glass houses between stone pillars. Topple a pillar onto a house.
3. Hanging Yard: loads on ropes over crates and glass. Swing them, snap them, drop them.
4. Low Blow: heavy stone on wood stilts under a low beam. Only a low hit takes the stilts out.
5. Bounce Alley: structures far apart with pads between them. A bounce path hits them all.
6. Chaos Yard: a fence that falls into a tower, a scaffold, barrels, loads and houses.

The ramp: each course has more and tougher blocks (``tough``), a higher clear share and more
stone, which hurts a bare Boop. Numbers are design values (dv).

The pay follows the other courses' rule (server/range_flight.py): a course has a ``rate``, its
first clear pays 5 times it, a later clear half of it. A run that wrecks the whole yard pays
``wreck_full`` (3 times the rate) before the chains and the combo: the pay of a run is its share.
"""
from __future__ import annotations

from typing import Any

from . import wreck_pieces as wp
from .range_pieces import seg

_CONC = {"mat": "concrete", "w": 0.4, "side": -1}


def _row(key: str, name: str, goal: str, size: tuple[float, float], pieces: list[dict[str, Any]], rig: list[dict[str, Any]],
         pay: dict[str, float], clear: float, angle: float, *, opens_with: str = "", kit: dict[str, int] | None = None,
         launcher: str = "sling", launch: tuple[float, float] = (0.0, 0.0), course_map: bool = False) -> dict[str, Any]:
    # The start view shows the first two structures (the page's start zoom, range_logic firstGoalBox):
    # a new player sees a tower and what it falls on before the first shot
    first = [wp.build_piece(p) for p in pieces[:2]]
    target = [min(f["x0"] for f in first), max(f["x1"] for f in first), 0.0, max(f["y1"] for f in first)]
    return {
        "key": key, "name": name, "goal_text": goal, "mode": "stage", "size": [size[0], size[1]],
        "launch": [launch[0], launch[1]], "free_kit": False, "no_pay": False, "endless": False,
        "course_map": course_map, "open": False, "opens_after": 0, "opens_with": opens_with, "needs": "",
        "default_launcher": launcher, "pieces": rig, "objects": [], "pay": pay,
        "wreck": {"pieces": pieces, "clear": clear},
        "start_target": [round(v, 3) for v in target],
        "tests": {"kit": dict(kit or {}), "band": [launcher, angle, ""]},
    }


def _end(x: float, h: float) -> list[dict[str, Any]]:
    return [seg("plank", (x, 0.0), (x, h), key="backstop", **_CONC)]


WRECK_COURSES: dict[str, dict[str, Any]] = {}

# 1. Tower Row. The first tower stands 1.2 m before a glass house and is 2.25 m tall: hit it and
#    it falls on the house. The tall tower behind falls on the barrels. Ways: a low hit on the
#    first tower (the chain), a lob onto the tall one, or a ball that bounces through both.
WRECK_COURSES["w1"] = _row(
    "w1", "Tower Row", "Knock the towers down. A tower that falls on the next thing pays more.",
    (26.0, 7.0),
    [
        {"kind": "tower", "x": 8.0, "size": 1.5, "name": "Short tower"},
        {"kind": "glass_house", "x": 9.6, "size": 1.0},
        {"kind": "tower", "x": 13.6, "size": 2.4, "name": "Tall tower"},
        {"kind": "barrels", "x": 15.4, "size": 1.0},
        {"kind": "crates", "x": 19.0, "size": 1.0},
    ],
    _end(25.6, 7.0),
    {"rate": 10.0, "first": 50.0, "repeat": 5.0, "wreck_full": 30.0, "hurt_share": 0.5},
    0.15, 20.0,
)

# 2. Glass Street. Stone pillars stand between glass houses. A pillar does not break: hit it and
#    it topples onto the house next to it. Ways: a brace into a pillar, a spread skim over the
#    roofs, a lob that drops into a house.
WRECK_COURSES["w2"] = _row(
    "w2", "Glass Street", "Topple the stone pillars onto the glass houses.",
    (32.0, 8.0),
    [
        {"kind": "pillar", "x": 8.0, "size": 1.1, "name": "First pillar"},
        {"kind": "glass_house", "x": 9.0, "size": 1.2, "name": "Green house"},
        {"kind": "pillar", "x": 12.6, "size": 1.35, "name": "Tall pillar"},
        {"kind": "glass_house", "x": 13.6, "size": 1.5, "name": "Long house"},
        {"kind": "barrels", "x": 17.4, "size": 1.0},
        {"kind": "glass_house", "x": 19.4, "size": 1.0, "name": "Small house"},
        {"kind": "pillar", "x": 22.6, "size": 1.6, "top": "barrel", "name": "Big pillar"},
        {"kind": "wall", "x": 24.2, "size": 1.0, "mat": "glass", "cols": 2, "name": "Glass wall"},
    ],
    _end(31.6, 8.0),
    {"rate": 16.0, "first": 80.0, "repeat": 8.0, "wreck_full": 48.0, "hurt_share": 0.5},
    0.3, 22.0, opens_with="w1",
)

# 3. Hanging Yard. Two steel frames hold crates, glass and barrels on ropes over a crate stack
#    and a glass house. A hit swings a load into the next one, a hard one snaps a rope, and a
#    load that falls breaks what is under it. Ways: a lob into the loads, a balloon float up
#    into them, a flat hit on the things under them.
WRECK_COURSES["w3"] = _row(
    "w3", "Hanging Yard", "Swing the hanging loads into each other. Drop them on what is under them.",
    (30.0, 8.0),
    [
        {"kind": "hanging", "x": 7.0, "size": 1.25, "height": 4.6, "rope": 1.4, "loads": ["crate", "glass", "barrel", "glass", "crate"]},
        {"kind": "crates", "x": 8.2, "size": 0.8},
        {"kind": "hanging", "x": 15.0, "size": 1.0, "height": 5.0, "rope": 1.2, "loads": ["barrel", "stone", "barrel", "glass"], "name": "Big frame"},
        {"kind": "glass_house", "x": 15.8, "size": 1.2},
        {"kind": "shelf", "x": 21.0, "size": 1.2, "load": "glass"},
        {"kind": "tower", "x": 24.0, "size": 1.6, "top": "barrel"},
    ],
    _end(29.6, 8.0),
    {"rate": 22.0, "first": 110.0, "repeat": 11.0, "wreck_full": 66.0, "hurt_share": 0.5},
    0.35, 30.0, opens_with="w2",
)

# 4. Low Blow. A concrete beam hangs low over the yard. Behind it a heavy stone load stands on
#    wood stilts, with glass houses at both sides. A high hit meets the stone (it hurts him); a
#    low hit under the beam takes the stilts out and the stone comes down on the houses. Ways: a
#    flat cannon shot, a ball that skips under the beam, a low lob that lands before the stilts.
WRECK_COURSES["w4"] = _row(
    "w4", "Low Blow", "The stone stands on wood legs. Hit the legs low. The stone hurts a high hit.",
    (28.0, 7.0),
    [
        {"kind": "glass_house", "x": 9.2, "size": 0.9, "name": "Front house"},
        {"kind": "stilts", "x": 11.6, "size": 1.5, "height": 1.2, "tough": 1.25},
        {"kind": "glass_house", "x": 14.6, "size": 1.1, "name": "Back house"},
        {"kind": "barrels", "x": 17.2, "size": 0.7},
        {"kind": "tower", "x": 19.0, "size": 2.0, "tough": 1.25},
        {"kind": "glass_house", "x": 20.6, "size": 1.0, "name": "End house"},
    ],
    [
        seg("plank", (5.0, 1.55), (12.0, 1.55), key="beam", mat="concrete", w=0.3),
        *_end(27.6, 7.0),
    ],
    {"rate": 28.0, "first": 140.0, "repeat": 14.0, "wreck_full": 84.0, "hurt_share": 0.5},
    0.4, 8.0, opens_with="w3", launcher="cannon",
)

# 5. Bounce Alley. Four structures stand far apart, each on its own; pads lie between them. No
#    structure can fall on the next, so the pay is in the path: each structure that Boop hits
#    himself adds a quarter to the pay (the combo). Ways: a ball that bounces from pad to
#    structure, a spread that skims, or one hard hit on the richest one.
WRECK_COURSES["w5"] = _row(
    "w5", "Bounce Alley", "Each thing that Boop hits himself adds to the pay. Bounce from one to the next.",
    (40.0, 7.0),
    [
        {"kind": "wall", "x": 8.0, "size": 0.8, "mat": "glass", "cols": 1, "bw": 0.35, "bh": 0.35, "name": "Glass post", "tough": 1.3},
        {"kind": "crates", "x": 14.6, "size": 0.9, "tough": 1.3},
        {"kind": "barrels", "x": 22.0, "size": 0.8, "tough": 1.3},
        {"kind": "glass_house", "x": 29.0, "size": 1.3, "tough": 1.3},
        {"kind": "tower", "x": 34.0, "size": 2.2, "tough": 1.35, "top": "barrel"},
    ],
    [
        seg("pad", (9.6, 0.035), (13.8, 0.035), key="pad1", mat="rubber"),
        seg("pad", (17.0, 0.035), (21.2, 0.035), key="pad2", mat="rubber"),
        seg("pad", (24.0, 0.035), (28.2, 0.035), key="pad3", mat="rubber"),
        *_end(39.6, 7.0),
    ],
    {"rate": 34.0, "first": 170.0, "repeat": 17.0, "wreck_full": 102.0, "hurt_share": 0.5},
    0.35, 18.0, opens_with="w4", course_map=True,
)

# 6. Chaos Yard. A picket fence falls into a tower, the tower into a glass house and barrels,
#    the barrels into a scaffold, and loads hang over the end. Tough blocks: it asks for a strong
#    launcher and gear. Ways: the fence (the long chain), the tower, the barrels, or the scaffold.
WRECK_COURSES["w6"] = _row(
    "w6", "Chaos Yard", "Start the chain anywhere. Everything here falls on something.",
    (44.0, 9.0),
    [
        {"kind": "fence", "x": 7.0, "size": 1.0, "gap": 0.6, "height": 1.7, "tough": 1.4},
        {"kind": "glass_house", "x": 11.6, "size": 1.0, "tough": 1.2, "name": "Fence house"},
        {"kind": "tower", "x": 14.2, "size": 2.2, "tough": 1.5, "name": "Big tower"},
        {"kind": "barrels", "x": 15.8, "size": 1.0, "tough": 1.3},
        {"kind": "scaffold", "x": 17.8, "size": 1.0, "tough": 1.4},
        {"kind": "pillar", "x": 20.8, "size": 1.5, "top": "barrel"},
        {"kind": "glass_house", "x": 21.6, "size": 1.3, "tough": 1.4},
        {"kind": "hanging", "x": 26.0, "size": 1.0, "height": 4.8, "rope": 1.3, "loads": ["barrel", "crate", "stone", "barrel"], "tough": 1.3},
        {"kind": "crates", "x": 27.0, "size": 0.8, "tough": 1.4},
        {"kind": "stilts", "x": 31.0, "size": 1.2, "height": 1.0, "tough": 1.5},
        {"kind": "glass_house", "x": 33.6, "size": 1.0, "tough": 1.4},
        {"kind": "tower", "x": 36.0, "size": 2.0, "tough": 1.5, "top": "barrel"},
    ],
    _end(43.6, 9.0),
    {"rate": 40.0, "first": 200.0, "repeat": 20.0, "wreck_full": 120.0, "hurt_share": 0.5},
    0.3, 15.0, opens_with="w5", launcher="cannon", course_map=True,
)

WRECK_ORDER: tuple[str, ...] = ("w1", "w2", "w3", "w4", "w5", "w6")
