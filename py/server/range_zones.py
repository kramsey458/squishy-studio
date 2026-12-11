"""The world along his track: places that he reaches by distance (docs/worklog/world-1.md).

Past the yard the track was the same field for kilometres. Now it goes through six places. Each
one has its own look and its own things that act on his soft body in flight and on landing:

- Rooftown: rows of houses. Their tin roofs are springy and smooth: he bounces from roof to roof.
  Clotheslines between the roofs throw him on. Smoke from the chimneys lifts him a little.
- Skip Lake: the ground is water. Flat and fast (spread or ball) he skips like a stone, else the
  water takes him. Lily pads bounce him on, a geyser throws him up, an island stops him.
- Thermal Canyon: tall mesas of red rock (he lands on top, or hits a cliff). Hot air rises in each
  gap between them: spread, he climbs on it.
- Magnet Junkyard: cranes with big magnets pull him off his path, grab him and fling him on. Scrap
  heaps stop him, tyre stacks bounce him, a crusher slams him flat and shoots him out.
- Storm Front: a tailwind, cells of rising and falling air, and lightning rods. A bolt that finds
  him high up throws him on.
- Cloud Reef: soft clouds high up. He sinks into a cloud, it holds him and carries him along.

The places stand on the Far Field's own bands (server/range_far.py): Skip Lake is the pond of the
third lap. Nothing of a place stands in a stretch catcher or in the clear run after it, and only
the town's houses stand on the hills.

The first time that he reaches a place it is his (Machine.zones in the save). The page makes an
event of it, and the place's own piece comes into the Shop: he can put it on his track.

Pure simulation and rules: no I/O, no clock, no randomness (the layout is a fixed hash).
``server/range_world.py`` calls it through a few hooks, like the machine (server/machine.py):

- ``ZoneRun.tick`` once a tick: the first reach of a place, and the acts that start;
- ``ZoneRun.push`` once a substep: the acts, the clouds, the magnets' pull (even pushes);
- ``ZoneRun.wind_at``: the rising air and the storm's wind (the solver's own air model);
- ``zone_contacts``: the roofs, the rocks, the heaps and the pads (each vertex, like a platform).

Places are in track coordinates: ``d`` is the distance from the launcher (m), ``h`` the height
over the floor (m). All numbers are design values (dv).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import range_far as _rfar

# ---------------------------------------------------------------------------
# The places (data)
# ---------------------------------------------------------------------------

# id, name, the span on the track (m), the ground's kind there (server/range_far.py BANDS; None: the
# Far Field's own bands stay under the place), the
# piece that the first reach opens, and the page's colours (sky tint, ground tint, beacon)
ZONES: tuple[dict[str, Any], ...] = (
    {"id": "town", "name": "Rooftown", "x0": 190.0, "x1": 430.0, "ground": None, "piece": "z_line",
     "look": {"ground": 0x8fbf6a, "beacon": 0xffb03a, "sky": 0xffe2b8}},
    {"id": "lake", "name": "Skip Lake", "x0": 1320.0, "x1": 1576.0, "ground": None, "piece": "z_pad",
     "look": {"ground": 0x2f8fd6, "beacon": 0x4fd1ff, "sky": 0xcfeeff}},
    {"id": "canyon", "name": "Thermal Canyon", "x0": 1640.0, "x1": 2900.0, "ground": None, "piece": "z_vent",
     "look": {"ground": 0xd99a62, "beacon": 0xff6a3a, "sky": 0xffd2a8}},
    {"id": "junk", "name": "Magnet Junkyard", "x0": 3200.0, "x1": 4700.0, "ground": None, "piece": "z_magnet",
     "look": {"ground": 0x8d8272, "beacon": 0xe2433a, "sky": 0xd8d2c4}},
    {"id": "storm", "name": "Storm Front", "x0": 5800.0, "x1": 8600.0, "ground": None, "piece": "z_rod",
     "look": {"ground": 0x4f6b5a, "beacon": 0xb48cff, "sky": 0x5d6680}},
    {"id": "clouds", "name": "Cloud Reef", "x0": 10500.0, "x1": 16500.0, "ground": None, "piece": "z_cloud",
     "look": {"ground": 0x9fcf8a, "beacon": 0xffffff, "sky": 0xe6f4ff}},
)
ZONE_IDS = tuple(z["id"] for z in ZONES)

# The surfaces: (bounce of the top, share of the speed along the top that a contact keeps each
# substep, bounce of a side, a hit on it hurts like any hit, one way: only a fall from over the top)
SURF: dict[str, tuple[float, float, float, bool, bool]] = {
    "roof": (0.62, 0.985, 0.25, True, False),  # tin: springy and smooth
    "wood": (0.25, 0.95, 0.25, True, False),
    "pad": (0.95, 0.995, 0.0, False, True),  # a lily pad: soft and very springy
    "sand": (0.12, 0.75, 0.2, True, False),
    "rock": (0.30, 0.90, 0.25, True, False),
    "scrap": (0.15, 0.80, 0.2, True, True),  # a heap: he lands in it (no wall to hit)
    "tyres": (1.02, 0.97, 0.6, False, False),
}
PAD_KICK_MPS = 4.0
HEAP_UP_MPS = 9.0  # a body inside a heap's side rises at this speed (it climbs the scrap)  # a lily pad also pushes him on along the track
BOX_HALF_Z = 60.0  # the places are wide across the lane: he cannot pass beside them

# The acts (design values)
LINE_REACH_M = 1.6  # a clothesline takes his centre this near
LINE_S = 0.22  # it throws him over this time
LINE_DV_MPS = 12.0
LINE_DEG = 32.0
MAGNET_REACH_M = 26.0  # a crane's magnet pulls his centre from this far
MAGNET_PULL_MPS2 = 46.0  # at its face (it falls to 0 at the reach)
MAGNET_GRAB_M = 2.6
MAGNET_HOLD_S = 0.35  # it holds him, then lets go with a fling
MAGNET_FLING_MPS = 42.0
MAGNET_FLING_DEG = 32.0
MAGNET_FLING_S = 0.08
CRUSH_H_M = 5.0  # his centre lower than this under a crusher: it slams
CRUSH_HALF_M = 2.4
CRUSH_SLAM_S = 0.14
CRUSH_SQUEEZE_MPS2 = 70.0  # on the top half of his body: he goes flat
CRUSH_SHOT_MPS = 30.0
CRUSH_SHOT_DEG = 8.0
CRUSH_SHOT_S = 0.08
ROD_TOP_M = 30.0  # a storm rod's tip
ROD_REACH_M = 16.0  # a bolt finds him this near the rod, over BOLT_MIN_H_M
BOLT_MIN_H_M = 16.0
BOLT_DV_MPS = 24.0
BOLT_DEG = 24.0
BOLT_S = 0.07
# The storm's air
STORM_TAIL_MPS = 12.0
STORM_EDGE_M = 120.0
STORM_CELL_M = 280.0
STORM_UP_MPS = 14.0
STORM_DOWN_MPS = 9.0
STORM_CELL_FROM_H = 12.0
# The clouds: a soft layer that holds him and carries him along
CLOUD_SINK_M = 5.0  # he sinks this deep into the top
CLOUD_REST_M = 1.4  # the depth where he floats
CLOUD_K = 36.0  # the spring of the layer (1/s^2)
CLOUD_C = 8.5  # its damping (1/s)
CLOUD_CARRY_PER_S = 1.1  # the cloud takes his speed along to its own at this rate
CLOUD_LIFT_MPS = 14.0  # the rising air under a cloud
CLOUD_THICK_M = 10.0

# The pieces that the places open (server/machine.py PIECES takes them in)
PIECES: dict[str, dict[str, Any]] = {
    "z_line": {
        "name": "Clothesline", "does": "Catches him, throws him on", "where": "air", "turn": (0.0, 70.0, 35.0),
        "half_x": 2.5, "zone": "town",
        "mk": ({"dv": 12.0}, {"dv": 17.0}, {"dv": 24.0}),
    },
    "z_pad": {
        "name": "Lily pad", "does": "A very springy landing", "where": "ground", "turn": None,
        "half_x": 1.6, "zone": "lake",
        "mk": ({"e": 1.0, "kick": 3.0}, {"e": 1.1, "kick": 5.0}, {"e": 1.2, "kick": 8.0}),
    },
    "z_vent": {
        "name": "Thermal vent", "does": "Hot air: spread and he climbs", "where": "ground", "turn": None,
        "half_x": 1.2, "zone": "canyon",
        "mk": ({"radius": 3.0, "top": 40.0, "w0": 26.0}, {"radius": 4.0, "top": 70.0, "w0": 34.0}, {"radius": 5.0, "top": 110.0, "w0": 44.0}),
    },
    "z_magnet": {
        "name": "Magnet", "does": "Pulls him in, flings him", "where": "air", "turn": (0.0, 80.0, 30.0),
        "half_x": 1.0, "zone": "junk",
        "mk": ({"reach": 10.0, "fling": 30.0}, {"reach": 14.0, "fling": 40.0}, {"reach": 18.0, "fling": 52.0}),
    },
    "z_rod": {
        "name": "Lightning rod", "does": "A bolt throws him on", "where": "ground", "turn": None,
        "half_x": 0.4, "zone": "storm",
        "mk": ({"reach": 9.0, "dv": 18.0}, {"reach": 12.0, "dv": 26.0}, {"reach": 16.0, "dv": 36.0}),
    },
    "z_cloud": {
        "name": "Cloud", "does": "Holds him, carries him on", "where": "air", "turn": None,
        "half_x": 6.0, "zone": "clouds",
        "mk": ({"drift": 30.0}, {"drift": 42.0}, {"drift": 56.0}),
    },
}
ROD_PIECE_TOP_M = 14.0
# A piece of his own in the run's lists: this plus its id (its act sends its sparks: server/machine.py)
PIECE_FID = 100000
CLOUD_PIECE_THICK_M = 3.0


def _steps(*prices: float) -> tuple[tuple[int, int, float], ...]:
    """A piece that a new player owns none of: one, two, stronger, three, much stronger."""
    shape = ((0, 0), (1, 0), (2, 0), (2, 1), (3, 1), (3, 2))
    return tuple((c, s, 0.0 if i == 0 else float(prices[i - 1])) for i, (c, s) in enumerate(shape))


STEPS: dict[str, tuple[tuple[int, int, float], ...]] = {
    "z_line": _steps(120, 240, 450, 800, 1400),
    "z_pad": _steps(200, 380, 700, 1200, 2100),
    "z_vent": _steps(350, 650, 1200, 2100, 3600),
    "z_magnet": _steps(600, 1100, 2000, 3500, 6000),
    "z_rod": _steps(900, 1600, 2900, 5000, 8500),
    "z_cloud": _steps(1500, 2700, 4800, 8000, 13000),
}
PIECE_ZONE = {k: str(p["zone"]) for k, p in PIECES.items()}


def zone_of(d: float) -> dict[str, Any] | None:
    for z in ZONES:
        if z["x0"] <= d < z["x1"]:
            return z
    return None


# The spans of water that a downed set piece left (server/range_smash.py): the flooded street of
# Rooftown, the river past the dam. Set from the save at each launch and when one comes down.
FLOOD: list[tuple[float, float]] = []


def ground_at(d: float) -> str | None:
    """The ground's kind at a distance inside a place (server/range_far.py band_at), or None."""
    for a, b in FLOOD:
        if a <= d < b:
            return "pond"
    z = zone_of(d)
    return None if z is None or not z["ground"] else str(z["ground"])


def locked(key: str, seen: Any) -> bool:
    """A place's piece stays out of the Shop and the tray until he has reached the place."""
    zid = PIECE_ZONE.get(key)
    return zid is not None and zid not in seen


# ---------------------------------------------------------------------------
# The layout (a fixed hash: the same world for each player)
# ---------------------------------------------------------------------------


def _base_band(x: float) -> dict[str, Any] | None:
    """The Far Field's own band at a distance (no place over it), or None in the yard."""
    n, _start, _len = _rfar.lap_of(x)
    if n < 0:
        return None
    for bd in _rfar.lap_bands(n):
        if bd["x0"] <= x < bd["x1"]:
            return bd
    return None


def _hill_under(x0: float, x1: float) -> float:
    """The highest top of the Far Field's hills between two distances (0 off the hills)."""
    top = 0.0
    x = x0
    while x <= x1 + 1e-6:
        bd = _base_band(x)
        if bd is not None and bd["kind"] == "hills":
            top = max(top, _rfar.hill_height(x, bd["x0"], bd["x1"]))
        x += 1.0
    return top


def _h(i: int, salt: int) -> float:
    x = (i * 374761393 + salt * 668265263 + 1442695041) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((x ^ (x >> 16)) & 0xFFFFFF) / float(0x1000000)


def _build() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in ("boxes", "columns", "lines", "magnets", "crushers", "rods", "clouds", "props")}
    fid = [0]

    def nid() -> int:
        fid[0] += 1
        return fid[0]

    def box(zone: str, x0: float, x1: float, top: float, surf: str, look: str, bot: float = 0.0) -> dict[str, Any]:
        b = {"id": nid(), "zone": zone, "x0": round(x0, 2), "x1": round(x1, 2), "bot": round(bot, 2), "top": round(top, 2), "surf": surf, "look": look}
        out["boxes"].append(b)
        return b

    # The Far Field's stretch catchers stay clear (server/range_far.py lap_catchers): nothing stands in one
    catchers = [c for n in range(_rfar.CATCH_LAPS) for c in _rfar.lap_catchers(n)]

    def blocked(x0: float, x1: float, top: float, ground: bool = True, hills_ok: bool = False) -> float | None:
        """Where a thing from x0 to x1, this tall, may start again past a catcher that it would stand in,
        or (``ground``: it stands on the floor) past a hill or a pond under it. None: it may stand here."""
        for c in catchers:
            lo, hi = c["x"] - c["r"] - 4.0, c["x"] + c["r"] + 30.0  # (a catch flings him on: a clear run after it)
            if x1 > lo and x0 < hi and top > c["y"] - c["r"] - 2.0:
                return hi
        if ground:
            x = x0
            while x <= x1 + 1e-6:
                bd = _base_band(x)
                if bd is not None and (bd["kind"] == "pond" or (bd["kind"] == "hills" and not hills_ok)):
                    return bd["x1"] + 1.0  # (the hills raise the floor, and a heap in a pond is no heap)
                x += 2.0
        return None

    def column(zone: str, x0: float, x1: float, top: float, w0: float, look: str) -> None:
        out["columns"].append({"id": nid(), "zone": zone, "x0": round(x0, 2), "x1": round(x1, 2), "top": round(top, 2), "w0": w0, "look": look})

    # Rooftown: houses with springy roofs, clotheslines between them, smoke from some chimneys
    x = 196.0
    i = 0
    prev = None
    while x < 418.0:
        w = 9.0 + 6.0 * _h(i, 1)
        top = 5.0 + 8.0 * _h(i, 2)
        if i % 5 == 2:
            top += 4.0  # a tall one now and then: the roofs are a stair, up and down
        top += _hill_under(x, min(x + w, 426.0))  # (a house on the hills stands on their top)
        nxt = blocked(x, min(x + w, 426.0), top, hills_ok=True)
        if nxt is not None:
            x, prev, i = nxt + 1.0, None, i + 1
            continue
        hb = box("town", x, min(x + w, 426.0), top, "roof", "house")
        hb["tint"] = int(_h(i, 4) * 6)
        if prev is not None and i % 2 == 1:
            # A clothesline from roof to roof, a little over the higher one
            ha = max(prev["top"], hb["top"]) + 1.6
            out["lines"].append({"id": nid(), "zone": "town", "xa": prev["x1"] - 0.5, "xb": hb["x0"] + 0.5, "h": round(ha, 2),
                                 "dv": LINE_DV_MPS, "deg": LINE_DEG})
        if i % 3 == 0:
            cx = hb["x0"] + 0.7 * (hb["x1"] - hb["x0"])
            column("town", cx - 3.0, cx + 3.0, hb["top"] + 34.0, 15.0, "smoke")
        prev = hb
        x = hb["x1"] + 3.5 + 5.0 * _h(i, 3)
        i += 1
    out["props"].append({"zone": "town", "kind": "water_tower", "x": 300.0, "z": -26.0, "h": 34.0})

    # Skip Lake (the pond of the third lap, server/range_far.py): a pier, lily pads, an island with a
    # lighthouse, a geyser
    box("lake", 1320.0, 1340.0, 1.3, "wood", "pier")
    for k, px in enumerate((1370.0, 1400.0, 1430.0, 1512.0, 1546.0)):
        box("lake", px - 1.7, px + 1.7, 0.34, "pad", "pad", bot=0.0)
    box("lake", 1452.0, 1488.0, 2.6, "sand", "island")
    column("lake", 1527.0, 1532.0, 34.0, 48.0, "geyser")
    out["props"].append({"zone": "lake", "kind": "lighthouse", "x": 1470.0, "z": -12.0, "h": 30.0})

    # Thermal Canyon: mesas of red rock, hot air in each gap
    x = 1660.0
    i = 0
    while x < 2860.0:
        w = 28.0 + 50.0 * _h(i, 11)
        top = 16.0 + 40.0 * _h(i, 12)
        nxt = blocked(x, min(x + w, 2890.0), top)
        if nxt is not None:
            x, i = nxt + 10.0, i + 1
            continue
        m = box("canyon", x, min(x + w, 2890.0), top, "rock", "mesa")
        gap = 45.0 + 70.0 * _h(i, 13)
        if m["x1"] + gap < 2890.0:
            cw = min(0.6 * gap, 30.0)
            cx = m["x1"] + 0.5 * gap
            column("canyon", cx - 0.5 * cw, cx + 0.5 * cw, max(top, 30.0) + 70.0, 24.0 + 10.0 * _h(i, 14), "thermal")
        x = m["x1"] + gap
        i += 1
    out["props"].append({"zone": "canyon", "kind": "arch", "x": 2250.0, "z": -70.0, "h": 90.0})

    # Magnet Junkyard: heaps, tyre stacks, crushers, and cranes with magnets
    x = 3240.0
    i = 0
    while x < 4660.0:
        k = i % 4
        nxt = blocked(x, x + 22.0, 12.0)
        if nxt is not None:
            x, i = nxt + 5.0, i + 1
            continue
        if k == 3:
            out["crushers"].append({"id": nid(), "zone": "junk", "x": round(x + 3.0, 2), "top": 7.0})
            x += 6.0 + 30.0 + 40.0 * _h(i, 21)
        elif k == 1:
            box("junk", x, x + 4.0, 3.6, "tyres", "tyres")
            x += 4.0 + 25.0 + 30.0 * _h(i, 22)
        else:
            w = 10.0 + 12.0 * _h(i, 23)
            box("junk", x, x + w, 5.0 + 7.0 * _h(i, 24), "scrap", "heap")
            x += w + 30.0 + 50.0 * _h(i, 25)
        i += 1
    for k, (mx, mh) in enumerate(((3360.0, 22.0), (3640.0, 34.0), (3930.0, 46.0), (4230.0, 30.0), (4400.0, 48.0))):
        out["magnets"].append({"id": nid(), "zone": "junk", "x": mx, "h": mh, "reach": MAGNET_REACH_M, "fling": MAGNET_FLING_MPS, "deg": MAGNET_FLING_DEG})

    # Storm Front: lightning rods (the wind is a rule of the place: wind_at)
    for rx in (6000.0, 6450.0, 6900.0, 7400.0, 7900.0, 8300.0):
        out["rods"].append({"id": nid(), "zone": "storm", "x": rx, "top": ROD_TOP_M, "reach": ROD_REACH_M, "dv": BOLT_DV_MPS, "min_h": BOLT_MIN_H_M})

    # Cloud Reef: soft clouds, the first ones low enough to reach
    x = 10560.0
    i = 0
    while x < 16300.0:
        ln = 80.0 + 120.0 * _h(i, 31)
        top = (45.0, 85.0)[i] if i < 2 else 70.0 + 330.0 * _h(i, 32)
        nxt = blocked(x, x + ln, top + 2.0, ground=False)
        if nxt is not None:
            x, i = nxt + 20.0, i + 1
            continue
        out["clouds"].append({"id": nid(), "zone": "clouds", "x0": round(x, 2), "x1": round(x + ln, 2), "top": round(top, 2),
                              "thick": CLOUD_THICK_M, "drift": round(38.0 + 20.0 * _h(i, 33), 2)})
        column("clouds", x + 10.0, x + ln - 10.0, top - 2.0, CLOUD_LIFT_MPS, "lift")
        x += ln + 60.0 + 140.0 * _h(i, 34)
        i += 1
    for k in out:
        if k in ("boxes", "columns", "clouds"):
            out[k].sort(key=lambda f: f["x0"])
        elif k in ("magnets", "crushers", "rods", "props"):
            out[k].sort(key=lambda f: f["x"])
        else:
            out[k].sort(key=lambda f: f["xa"])
    return out


LAYOUT = _build()

# The places' solid things that stand on the ground: houses, heaps, tyres, mesas, the pier, the
# island. A lily pad is flat (0.34 m) and is not one. [x0, x1, top] each, by x0.
SOLID_MIN_TOP_M = 0.5
SOLIDS: tuple[tuple[float, float, float], ...] = tuple(
    (float(b["x0"]), float(b["x1"]), float(b["top"])) for b in LAYOUT["boxes"] if float(b["top"]) > SOLID_MIN_TOP_M
)
# A piece under this height over a solid thing would stand in it (server/machine.py Machine.fits)
SOLID_CLEAR_M = 0.5


def stand_top(x0: float, x1: float) -> float:
    """The highest top of a solid thing of a place between two distances (0 where none stands).
    A gold flag stands on it (server/track_picks.py)."""
    top = 0.0
    for a, b, t in SOLIDS:
        if b > x0 and a < x1 and t > top:
            top = t
    return top


def blocks(x0: float, x1: float, h: float) -> bool:
    """True when a piece from x0 to x1 at height h would stand in a solid thing of a place."""
    return any(b > x0 and a < x1 and h < t + SOLID_CLEAR_M for a, b, t in SOLIDS)


def hello_json() -> dict[str, Any]:
    """HELLO.range.far.zones: the places and all that stands in them, for the page."""
    from . import range_smash  # (it reads this module's layout)

    return {
        "smash": range_smash.hello_json(),  # the houses and the set pieces that break
        "zones": [{k: (dict(v) if isinstance(v, dict) else v) for k, v in z.items()} for z in ZONES],
        **{k: [dict(f) for f in v] for k, v in LAYOUT.items()},
        "surf": {k: {"e": v[0], "one_way": v[4]} for k, v in SURF.items()},
        "rod_piece_top": ROD_PIECE_TOP_M,
        "magnet_grab": MAGNET_GRAB_M,
        "crush_half": CRUSH_HALF_M,
    }


# ---------------------------------------------------------------------------
# One run through the places
# ---------------------------------------------------------------------------


@dataclass
class ZAct:
    kind: str
    fid: int
    t: float = 0.0
    dur: float = 0.1
    dv: tuple[float, float] = (0.0, 0.0)  # the even change of speed over the act (m/s)
    data: dict[str, float] = field(default_factory=dict)


def _seg_dist(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> float:
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
    return math.hypot(ax + t * vx - px, ay + t * vy - py)


class ZoneRun:
    """The places in one run: his first reach of each one, and the acts of what stands there."""

    def __init__(self) -> None:
        self.on = False
        self.seen: list[str] = []  # the save's list (Machine.zones): a first reach adds to it
        self.fresh: list[str] = []  # the places that he reached for the first time in this run
        self.spent: set[int] = set()
        self.acts: list[ZAct] = []
        self.changed = False
        self.last: tuple[float, float] | None = None
        self.vcom = (0.0, 0.0)
        self.d = 0.0
        self.h = 0.0
        self.event: dict[str, Any] | None = None  # the last act, for the page (fid, kind, place)
        self.n_event = 0
        self.went: list[int] = []  # his own pieces that acted (their ids): their sparks go (range_world)
        self.magnet: dict[str, Any] | None = None  # the magnet that pulls him now
        self.cloud: dict[str, Any] | None = None  # the cloud that holds him now
        self.boxes: list[dict[str, Any]] = list(LAYOUT["boxes"])
        self.columns: list[dict[str, Any]] = list(LAYOUT["columns"])
        self.lines: list[dict[str, Any]] = list(LAYOUT["lines"])
        self.magnets: list[dict[str, Any]] = list(LAYOUT["magnets"])
        self.crushers: list[dict[str, Any]] = list(LAYOUT["crushers"])
        self.rods: list[dict[str, Any]] = list(LAYOUT["rods"])
        self.clouds: list[dict[str, Any]] = list(LAYOUT["clouds"])
        self.near_boxes: list[dict[str, Any]] = []
        self.t = 0.0  # the run's time (s)
        self.pad_t: dict[int, float] = {}  # the last push of each pad
        self.hit_key = ""  # the thing that he hit last (its name on the hurt card: client/src/hurt_readout.js)
        self.hit_t = -9.0
        self._groups: dict[str, np.ndarray] | None = None
        self._vpart_id = 0
        self.smash: Any = None  # the world that breaks (server/range_smash.py WorldSmash), set by range_world

    # -- the run ---------------------------------------------------------

    def start(self, machine: Any, on: bool) -> None:
        """A new launch on his track. ``machine``: his Machine (its zones list is the save's)."""
        self.on = bool(on)
        self.seen = machine.zones if machine is not None else []
        self.fresh = []
        self.spent = set()
        self.acts = []
        self.last = None
        self.magnet = None
        self.cloud = None
        self.event = None
        self.changed = True
        self.t = 0.0
        self.pad_t = {}
        self.went = []
        self.hit_key = ""
        self.hit_t = -9.0
        self._take_pieces(machine)

    def _take_pieces(self, machine: Any) -> None:
        """The places' own pieces on his track join the world's things for this run."""
        L = LAYOUT
        boxes, columns, lines = list(L["boxes"]), list(L["columns"]), list(L["lines"])
        magnets, rods, clouds = list(L["magnets"]), list(L["rods"]), list(L["clouds"])
        for p in getattr(machine, "pieces", []) if machine is not None else []:
            if p.key not in PIECES:
                continue
            mk = dict(PIECES[p.key]["mk"][max(0, min(2, int(machine.strength(p.key))))])
            fid = PIECE_FID + int(p.pid)
            if p.key == "z_line":
                lines.append({"id": fid, "zone": "", "xa": p.x - 2.5, "xb": p.x + 2.5, "h": p.h, "dv": mk["dv"], "deg": p.a})
            elif p.key == "z_pad":
                boxes.append({"id": fid, "zone": "", "x0": p.x - 1.6, "x1": p.x + 1.6, "bot": p.h, "top": p.h + 0.34, "surf": "pad",
                              "look": "pad", "e": mk["e"], "kick": mk["kick"]})
            elif p.key == "z_vent":
                rad = float(mk["radius"])
                columns.append({"id": fid, "zone": "", "x0": p.x - rad, "x1": p.x + rad, "top": p.h + mk["top"], "w0": mk["w0"], "look": "vent",
                                "bot": p.h})
            elif p.key == "z_magnet":
                magnets.append({"id": fid, "zone": "", "x": p.x, "h": p.h, "reach": mk["reach"], "fling": mk["fling"], "deg": p.a})
            elif p.key == "z_rod":
                rods.append({"id": fid, "zone": "", "x": p.x, "top": p.h + ROD_PIECE_TOP_M, "reach": mk["reach"], "dv": mk["dv"], "min_h": p.h + 2.0})
            elif p.key == "z_cloud":
                clouds.append({"id": fid, "zone": "", "x0": p.x - 6.0, "x1": p.x + 6.0, "top": p.h, "thick": CLOUD_PIECE_THICK_M, "drift": mk["drift"]})
        boxes.sort(key=lambda f: f["x0"])
        columns.sort(key=lambda f: f["x0"])
        self.boxes, self.columns, self.lines, self.magnets, self.rods, self.clouds = boxes, columns, lines, magnets, rods, clouds
        if self.smash is not None:
            self.smash.extend(self)  # the set pieces that came down change their places

    def stop(self) -> None:
        self.acts = []
        self.magnet = None
        self.cloud = None

    def scene(self) -> dict[str, Any]:
        """SCENE.range.machine.world: the places that he has, those of this run, what acted."""
        return {"seen": list(self.seen), "fresh": list(self.fresh), "spent": sorted(self.spent), "event": self.event, "n": self.n_event,
                "smash": self.smash.scene() if self.smash is not None else None}

    def _went(self, fid: int) -> None:
        """A thing acted on him: when it is a piece of his own, its sparks go down its wires."""
        if fid >= PIECE_FID and fid - PIECE_FID not in self.went:
            self.went.append(fid - PIECE_FID)

    def take_went(self) -> list[int]:
        """His own pieces that acted since the last call (server/range_world.py sends their sparks)."""
        out, self.went = self.went, []
        return out

    def _note(self, kind: str, fid: int, x: float, h: float) -> None:
        self._went(fid)
        self.spent.add(fid)
        self.n_event += 1
        self.event = {"kind": kind, "id": fid, "x": round(x, 2), "h": round(h, 2), "n": self.n_event}
        self.changed = True

    # -- per tick ----------------------------------------------------------

    def tick(self, d: float, h: float, vx: float, vy: float, dt: float, flying: bool) -> bool:
        """Once a tick (true place and speed of his centre). True: the scene changed."""
        if not self.on:
            return False
        prev = self.last
        self.last = (d, h)
        self.t += dt
        self.d, self.h = d, h
        self.vcom = (vx, vy)
        self.near_boxes = [b for b in self.boxes if b["x0"] - 6.0 < d < b["x1"] + 6.0]
        if self.smash is not None and self.smash.on:
            self.near_boxes = self.smash.boxes(self.near_boxes)  # a house in the block world keeps only its roof
        z = zone_of(d)
        if z is not None and z["id"] not in self.seen and flying:
            self.seen.append(z["id"])
            self.fresh.append(z["id"])
            self.n_event += 1
            self.event = {"kind": "reach", "id": 0, "zone": z["id"], "x": round(d, 2), "h": round(h, 2), "n": self.n_event}
            self.changed = True
        if not flying or prev is None:
            self.magnet = None
            self.cloud = None
            return self._flush()
        pd, ph = prev
        lo, hi = min(pd, d) - 30.0, max(pd, d) + 30.0
        # Clotheslines: his path crosses the line (or comes this near)
        for ln in self.lines:
            if ln["id"] in self.spent or ln["xb"] < lo or ln["xa"] > hi:
                continue
            if _seg_dist(ln["xa"], ln["h"], ln["xb"], ln["h"], d, h) < LINE_REACH_M or (
                (ph - ln["h"]) * (h - ln["h"]) <= 0.0 and ln["xa"] <= d <= ln["xb"]
            ):
                r = math.radians(float(ln["deg"]))
                dv = float(ln["dv"])
                self.acts.append(ZAct("line", ln["id"], dur=LINE_S, dv=(dv * math.cos(r), dv * math.sin(r) - min(0.0, vy))))
                self._note("line", ln["id"], d, h)
        # Crushers: he passes low through the frame
        for c in self.crushers:
            if c["id"] in self.spent or not (lo < c["x"] < hi):
                continue
            if abs(d - c["x"]) < CRUSH_HALF_M and h < CRUSH_H_M:
                self.acts.append(ZAct("crush", c["id"], dur=CRUSH_SLAM_S + CRUSH_SHOT_S, data={"vx": vx, "vy": vy}))
                self._note("crush", c["id"], c["x"], h)
        # Lightning: a bolt finds him near a rod's tip, high enough
        for r in self.rods:
            if r["id"] in self.spent or not (lo < r["x"] < hi):
                continue
            if h > r["min_h"] and abs(d - r["x"]) < r["reach"] and abs(h - r["top"]) < r["reach"] + 12.0:
                a = math.radians(BOLT_DEG)
                sgn = 1.0 if vx >= 0.0 else -1.0
                dv = float(r["dv"])
                self.acts.append(ZAct("bolt", r["id"], dur=BOLT_S, dv=(sgn * dv * math.cos(a), dv * math.sin(a) - min(0.0, vy) * 0.5)))
                self._note("bolt", r["id"], d, h)
        # Magnets: the nearest one in reach pulls; near its face it grabs him
        self.magnet = None
        best = None
        for m in self.magnets:
            if m["id"] in self.spent or abs(m["x"] - d) > m["reach"]:
                continue
            dist = math.hypot(m["x"] - d, m["h"] - h)
            if dist < m["reach"] and (best is None or dist < best[0]):
                best = (dist, m)
        if best is not None and not any(a.kind == "grab" for a in self.acts):
            dist, m = best
            if dist < MAGNET_GRAB_M:
                r = math.radians(float(m["deg"]))
                sp = max(float(m["fling"]), 1.1 * math.hypot(vx, vy))
                self.acts.append(ZAct("grab", m["id"], dur=MAGNET_HOLD_S + MAGNET_FLING_S,
                                      data={"x": m["x"], "h": m["h"], "vx": sp * math.cos(r), "vy": sp * math.sin(r)}))
                self._note("grab", m["id"], m["x"], m["h"])
            else:
                self.magnet = {**m, "dist": dist}
        # Clouds: the one that holds him now
        self.cloud = None
        for c in self.clouds:
            if c["x0"] <= d <= c["x1"] and c["top"] - c["thick"] <= h <= c["top"] + 0.8:
                self.cloud = c
                self._went(int(c["id"]))
                break
        return self._flush()

    def _flush(self) -> bool:
        ch = self.changed
        self.changed = False
        return ch

    def hurt_key(self) -> str:
        """The thing of a place that acts on him now or hit him just now ("zone_mesa"), else ""."""
        if self.acts:
            return "zone_" + self.acts[-1].kind
        return self.hit_key if self.t - self.hit_t < 0.3 else ""

    @property
    def busy(self) -> bool:
        """A magnet holds him now (the run does not end while it holds him)."""
        return any(a.kind == "grab" for a in self.acts) or self.cloud is not None

    def _bind(self, vpart: np.ndarray | None, n: int) -> dict[str, np.ndarray]:
        if vpart is None:
            return {"top": np.arange(n, dtype=np.int64)}
        if self._groups is None or self._vpart_id != id(vpart):
            self._vpart_id = id(vpart)
            from .range_levels import PARTS

            want = [PARTS.index(p) for p in ("head", "torso", "arm_l", "arm_r")]
            idx = np.nonzero(np.isin(vpart, want))[0].astype(np.int64)
            self._groups = {"top": idx if len(idx) else np.arange(n, dtype=np.int64)}
        return self._groups

    # -- per substep -------------------------------------------------------

    def push(
        self, vel: np.ndarray, pos: np.ndarray, w_com: np.ndarray, vpart: np.ndarray | None, dt: float,
        to_d: float, to_h: float, flying: bool, g: float = 9.81,
    ) -> None:
        """The acts on his body before the substep moves it. Most are even pushes: the whole body
        moves and nothing strains. The crusher pushes his top half down: he goes flat for real."""
        if not self.on or not flying:
            return
        for b in self.near_boxes:
            if b["surf"] == "scrap" and b["x0"] < self.d < b["x1"] and self.h < b["top"] - 0.2:
                # Into the side of a heap: the scrap slows him and rolls him up onto its top
                vc = (w_com @ vel).astype(np.float64)
                vel[:, 0] *= np.float32(math.exp(-1.5 * dt))
                up = min(HEAP_UP_MPS, 3.0 * (b["top"] - self.h) + 1.0)
                vel[:, 1] += np.float32(max(0.0, up - vc[1]) * (1.0 - math.exp(-8.0 * dt)) + g * dt)
        if not self.acts and self.magnet is None and self.cloud is None:
            return
        if self.magnet is not None:
            m = self.magnet
            c = (w_com @ pos).astype(np.float64)
            dx, dy = m["x"] - (c[0] + to_d), m["h"] - (c[1] + to_h)
            dist = max(0.3, math.hypot(dx, dy))
            a = MAGNET_PULL_MPS2 * max(0.0, 1.0 - dist / float(m["reach"])) ** 0.7
            vel[:, 0] += np.float32(a * dx / dist * dt)
            vel[:, 1] += np.float32(a * dy / dist * dt + g * 0.35 * dt * (a > 0.0))
        if self.cloud is not None:
            cl = self.cloud
            c = (w_com @ pos).astype(np.float64)
            vc = (w_com @ vel).astype(np.float64)
            hh = c[1] + to_h
            rest = cl["top"] - min(CLOUD_REST_M, 0.4 * cl["thick"])
            if hh < cl["top"] + 0.2:
                ay = g + CLOUD_K * (rest - hh) - CLOUD_C * vc[1]
                vel[:, 1] += np.float32(max(-g, ay) * dt)
                k = 1.0 - math.exp(-CLOUD_CARRY_PER_S * dt)
                vel[:, 0] += np.float32((float(cl["drift"]) - vc[0]) * k)
                vel[:, 2] *= np.float32(1.0 - k)
        if not self.acts:
            return
        keep = []
        for a in self.acts:
            step = min(dt, max(0.0, a.dur - a.t))
            a.t += dt
            if a.kind in ("line", "bolt"):
                if step > 0.0:
                    vel[:, 0] += np.float32(a.dv[0] * step / a.dur)
                    vel[:, 1] += np.float32(a.dv[1] * step / a.dur)
            elif a.kind == "grab":
                vc = (w_com @ vel).astype(np.float64)
                c = (w_com @ pos).astype(np.float64)
                if a.t <= MAGNET_HOLD_S:
                    # It holds him at its face: his speed goes to zero, his centre to the magnet
                    k = 1.0 - math.exp(-dt / 0.05)
                    tx = (a.data["x"] - (c[0] + to_d)) * 6.0
                    ty = (a.data["h"] - 1.2 - (c[1] + to_h)) * 6.0
                    vel[:, 0] += np.float32((tx - vc[0]) * k)
                    vel[:, 1] += np.float32((ty - vc[1]) * k + g * dt)
                else:
                    if "dvx" not in a.data:
                        a.data["dvx"], a.data["dvy"] = a.data["vx"] - vc[0], a.data["vy"] - vc[1]
                    k = min(dt, max(0.0, a.dur - (a.t - dt))) / MAGNET_FLING_S
                    vel[:, 0] += np.float32(a.data["dvx"] * k)
                    vel[:, 1] += np.float32(a.data["dvy"] * k)
            elif a.kind == "crush":
                top = self._bind(vpart, len(vel))["top"]
                if a.t <= CRUSH_SLAM_S:
                    vel[top, 1] -= np.float32(CRUSH_SQUEEZE_MPS2 * dt)  # the plate: his top half goes down
                elif step > 0.0:
                    if "dvx" not in a.data:
                        vc = (w_com @ vel).astype(np.float64)
                        r = math.radians(CRUSH_SHOT_DEG)
                        a.data["dvx"] = CRUSH_SHOT_MPS * math.cos(r) - vc[0]
                        a.data["dvy"] = CRUSH_SHOT_MPS * math.sin(r) - vc[1]
                    vel[:, 0] += np.float32(a.data["dvx"] * step / CRUSH_SHOT_S)
                    vel[:, 1] += np.float32(a.data["dvy"] * step / CRUSH_SHOT_S)
            if a.t < a.dur:
                keep.append(a)
        self.acts = keep

    # -- the air -----------------------------------------------------------

    def wind_at(self, pts: np.ndarray, to_d: float, to_h: float) -> np.ndarray | None:
        """The rising air (chimneys, the geyser, thermals, vents, under the clouds) and the storm's
        wind at solver points (N, 3)."""
        if not self.on:
            return None
        d0 = float(pts[0, 0]) + to_d
        h0 = float(pts[0, 1]) + to_h
        w = None
        for c in self.columns:
            if c["x0"] - 3.0 > d0:
                break
            if d0 > c["x1"] + 3.0 or h0 > c["top"] + 2.0 or h0 < c.get("bot", 0.0) - 2.0:
                continue
            dx = pts[:, 0].astype(np.float64) + to_d
            hy = pts[:, 1].astype(np.float64) + (to_h - c.get("bot", 0.0))
            edge = np.clip(np.minimum(dx - c["x0"], c["x1"] - dx) / max(1.0, 0.25 * (c["x1"] - c["x0"])), 0.0, 1.0)
            prof = edge * np.clip(1.6 * (1.0 - hy / max(1.0, c["top"] - c.get("bot", 0.0))), 0.0, 1.0)
            if np.any(prof > 0.0):
                if w is None:
                    w = np.zeros_like(pts, dtype=np.float64)
                w[:, 1] += float(c["w0"]) * prof
                self._went(int(c["id"]))  # (a vent of his own sends its sparks)
        z = zone_of(d0)
        if z is not None and z["id"] == "storm":
            ramp = min(1.0, (d0 - z["x0"]) / STORM_EDGE_M, (z["x1"] - d0) / STORM_EDGE_M)
            if w is None:
                w = np.zeros_like(pts, dtype=np.float64)
            w[:, 0] += STORM_TAIL_MPS * ramp
            if h0 > STORM_CELL_FROM_H:
                cell = int((d0 - z["x0"]) // STORM_CELL_M)
                s = (d0 - z["x0"]) / STORM_CELL_M - cell
                shape = math.sin(math.pi * s)
                lift = (STORM_UP_MPS if cell % 2 == 0 else -STORM_DOWN_MPS) * shape * ramp
                fade = min(1.0, (h0 - STORM_CELL_FROM_H) / 15.0)
                w[:, 1] += lift * fade
        return w


# ---------------------------------------------------------------------------
# The solid things: each vertex meets them (a platform's rule, server/range_world.py _deck_contacts)
# ---------------------------------------------------------------------------


def zone_contacts(
    zr: ZoneRun, pos: np.ndarray, vel: np.ndarray, dt: float, com: tuple[float, float], to_d: float, to_h: float,
    vert_mass: np.ndarray, impact: Any,
) -> tuple[int, bool, float]:
    """The roofs, the rocks, the heaps, the pads. Returns (contact pairs, support, hardest close m/s).
    ``impact(total, w_pos, normal, v_close, dt)`` adds a hit like any other (the crush measures it)."""
    if not zr.on or not zr.near_boxes:
        return 0, False, 0.0
    cx, cy = com
    pairs = 0
    support = False
    hard = 0.0
    for b in zr.near_boxes:
        x0, x1 = b["x0"] - to_d, b["x1"] - to_d
        bot, top = b["bot"] - to_h, b["top"] - to_h
        if cx + 3.0 < x0 or cx - 3.0 > x1 or cy - 3.0 > top or cy + 3.0 < bot:
            continue
        e_top, keep_top, e_side, hurts, one_way = SURF[b["surf"]]
        e_top = float(b.get("e", e_top))
        px = pos[:, 0]
        cand = np.nonzero((px > x0) & (px < x1))[0]
        if len(cand) == 0:
            continue
        py = pos[cand, 1]
        idx = cand[(py < top) & (py > bot) & (np.abs(pos[cand, 2]) < BOX_HALF_Z)]
        if len(idx) == 0:
            continue
        if one_way:
            # A pad: only a body that comes down on it from over its top
            if cy < top - 0.15:
                continue
            idx = idx[vel[idx, 1] < 0.0]
            if len(idx) == 0:
                continue
        pairs += len(idx)
        d_top = top - pos[idx, 1]
        if one_way:
            faces = (("top", idx),)
        else:
            d_bot = pos[idx, 1] - bot if b["bot"] > 0.01 else np.full(len(idx), 1e9)  # (on the floor: no underside)
            d_l = pos[idx, 0] - x0
            d_r = x1 - pos[idx, 0]
            low = np.minimum(np.minimum(d_top, d_bot), np.minimum(d_l, d_r))
            faces = []
            for side, d_s in (("top", d_top), ("bot", d_bot), ("l", d_l), ("r", d_r)):
                sel = idx[d_s <= low]
                low = np.where(d_s <= low, -1.0, low)
                if len(sel):
                    faces.append((side, sel))
        for side, sel in faces:
            if side in ("top", "bot"):
                ax, sgn, wall = 1, (1.0 if side == "top" else -1.0), (top if side == "top" else bot)
            else:
                ax, sgn, wall = 0, (-1.0 if side == "l" else 1.0), (x0 if side == "l" else x1)
            pos[sel, ax] = wall
            vn = vel[sel, ax] * sgn
            closing = vn < 0.0
            if np.any(closing):
                c_idx = sel[closing]
                rel_v = -vn[closing]
                e = e_top if side == "top" else e_side
                new_vn = np.where(rel_v > 0.30, rel_v * e, 0.0)
                vel[c_idx, ax] = (new_vn * sgn).astype(vel.dtype)
                if hurts:
                    imp = vert_mass[c_idx] * (rel_v + new_vn)
                    total = float(imp.sum())
                    if total > 1e-6:
                        w_pos = (pos[c_idx] * imp[:, None]).sum(axis=0) / total
                        v_close = float(np.sum(imp * rel_v) / total)
                        hard = max(hard, v_close)
                        zr.hit_key, zr.hit_t = "zone_" + str(b.get("look", "")), zr.t
                        nrm = np.zeros(3, dtype=np.float32)
                        nrm[ax] = sgn
                        impact(total, w_pos.astype(np.float32), nrm, v_close, dt)
                if side == "top" and b["surf"] == "pad" and float(np.max(rel_v)) > 1.0 and zr.t - zr.pad_t.get(b["id"], -9.0) > 0.4:
                    # A pad also pushes him on (the whole body, once a landing)
                    zr.pad_t[b["id"]] = zr.t
                    zr._went(int(b["id"]))  # (a lily pad of his own sends its sparks)
                    vel[:, 0] += np.float32(float(b.get("kick", PAD_KICK_MPS)))
            if side == "top":
                support = True
                k = np.float32(keep_top)
                vel[sel, 0] *= k
                vel[sel, 2] *= k
    return pairs, support, hard
