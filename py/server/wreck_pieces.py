"""The breakable pieces of the wrecking courses: the materials, and the structures made of them.

One piece is one structure that a course (or a player's track) places: a kind, a position and a
size. ``build_piece`` turns it into blocks and ropes. The blocks are boxes in the plane of the
lane, on the compiled block world (server/wreck.py, wreckcore/).

    build_piece({"kind": "tower", "x": 12.0, "size": 1.5})

- ``kind``: a key of ``KINDS``.
- ``x``: the rig x of the piece's left side (m). ``y``: the rig y of its foot (0: the floor).
- ``size``: 0.5 to 3.0. It scales the piece (a taller tower, a longer fence, a wider house).
- ``tough`` (optional): the strength of each block is this many times its material's (1.0).
- ``name`` (optional): the name on the run card. Else the kind's name.

Pure data and geometry. No I/O, no clock, no randomness: the same piece gives the same blocks.

The materials break in their own ways (``MATERIALS``):
- glass shatters: a light hit breaks it into shards.
- brick crumbles: it holds a load, a hard hit splits it in two.
- wood splinters: planks and posts split along their length.
- crate: a wood box that breaks into boards.
- barrel bursts: a hard hit pops it, and the burst pushes and breaks the pieces round it.
- stone topples whole: it does not break, it falls, and it crushes what is under it.
- steel holds: a frame (a gantry, a beam) that does not move.
"""
from __future__ import annotations

import math
from typing import Any

# areal: kg for each m^2 of its side (the lane is a plane), strength: the load (N) that breaks a
# block (0: never), value: the pay ($) of the whole block when it breaks (a block that falls pays
# FELL_SHARE of it), fric, rest: friction and bounce, style: how it breaks, bits: the count of
# pieces it breaks into.
MATERIALS: dict[str, dict[str, Any]] = {
    "glass": {"areal": 7.0, "strength": 150.0, "value": 1.0, "fric": 0.4, "rest": 0.10, "style": "shatter", "bits": 4},
    "brick": {"areal": 10.0, "strength": 620.0, "value": 0.5, "fric": 0.8, "rest": 0.05, "style": "crumble", "bits": 2},
    "wood": {"areal": 6.0, "strength": 420.0, "value": 0.8, "fric": 0.7, "rest": 0.10, "style": "splinter", "bits": 2},
    "crate": {"areal": 4.5, "strength": 300.0, "value": 1.5, "fric": 0.7, "rest": 0.08, "style": "boards", "bits": 4},
    "barrel": {"areal": 7.0, "strength": 380.0, "value": 3.0, "fric": 0.6, "rest": 0.15, "style": "burst", "bits": 3},
    "stone": {"areal": 24.0, "strength": 0.0, "value": 6.0, "fric": 0.9, "rest": 0.02, "style": "none", "bits": 0},
    "steel": {"areal": 60.0, "strength": 0.0, "value": 0.0, "fric": 0.6, "rest": 0.05, "style": "none", "bits": 0},
    # The world along his track (server/range_smash.py): red rock that crumbles (the canyon's arch),
    # and water in a tank or behind a dam that bursts out at a hit
    "rock": {"areal": 18.0, "strength": 650.0, "value": 2.0, "fric": 0.9, "rest": 0.02, "style": "crumble", "bits": 2},
    "water": {"areal": 10.0, "strength": 140.0, "value": 0.5, "fric": 0.2, "rest": 0.0, "style": "burst", "bits": 3},
}
MAT_IDS: dict[str, int] = {k: i for i, k in enumerate(MATERIALS)}
FELL_SHARE = 0.6  # a block that fell (moved or turned far) and did not break pays this share
DEPTH_M = 0.7  # each block is this deep across the lane (the draw)

# A barrel's burst: the push on each block within BURST_R_M (N s at the centre, less with the
# distance), and the load that it gives them (it breaks glass and pops the next barrel).
BURST_R_M = 2.2
BURST_J = 12.0
BURST_LOAD_N = 700.0
BURST_BOOP_DV = 4.0  # m/s that a burst at his centre gives him (less with the distance)


class _Build:
    def __init__(self, x0: float, y0: float, tough: float) -> None:
        self.x0 = float(x0)
        self.y0 = float(y0)
        self.tough = float(tough)
        self.blocks: list[dict[str, Any]] = []
        self.ropes: list[dict[str, Any]] = []
        self.frames: list[dict[str, Any]] = []  # fixed parts that are not blocks (drawn only)

    def box(self, mat: str, cx: float, cy: float, w: float, h: float, ang: float = 0.0, fixed: bool = False, tough: float = 1.0,
            back: bool = False, **world: Any) -> int:
        """A block with its centre at (cx, cy) from the piece's foot, w wide and h high. ``tough``:
        this block is that many times as strong as the piece's other blocks (a deck under a load).
        ``back``: a fixed part that stands behind the lane (a crane's post): Boop passes it.
        ``world``: the marks of a block of the world along his track (server/range_smash.py): ``rel``
        (fixed until the structure comes down), ``sup`` (the index of the support that it is part
        of), ``deep`` (a house's shell: drawn as deep as the house), ``hide`` (not drawn) and
        ``noboop`` (Boop passes it: the place's own box meets him there)."""
        bl = {
            "mat": mat, "x": self.x0 + cx, "y": self.y0 + cy, "hx": 0.5 * w, "hy": 0.5 * h, "ang": float(ang),
            "tough": self.tough * float(tough), "fixed": bool(fixed), "back": bool(back),
        }
        bl.update(world)
        self.blocks.append(bl)
        return len(self.blocks) - 1

    def rope(self, block: int, ax: float, ay: float, lx: float, ly: float) -> None:
        """A rope from the fixed point (ax, ay) of the piece to the point (lx, ly) of a block (in the
        block's own frame). Its length is the distance now."""
        b = self.blocks[block]
        px = b["x"] + lx
        py = b["y"] + ly
        wx = self.x0 + ax
        wy = self.y0 + ay
        self.ropes.append({"block": block, "ax": wx, "ay": wy, "lx": lx, "ly": ly, "len": math.hypot(px - wx, py - wy)})


def _clamp_size(s: Any) -> float:
    try:
        v = float(s)
    except (TypeError, ValueError):
        v = 1.0
    return max(0.5, min(3.0, v)) if math.isfinite(v) else 1.0


# ---------------------------------------------------------------------------------------------
# The kinds
# ---------------------------------------------------------------------------------------------


def _tower(b: _Build, size: float, p: dict[str, Any]) -> float:
    """Bricks in a running bond: 2 bricks wide, 6 courses a unit of size. Tall and narrow: it falls
    whole when hit high, and crumbles where it is hit hard."""
    bw, bh = 0.5, 0.25
    cols = int(p.get("cols", 2))
    rows = max(2, int(round(6 * size)))
    mat = str(p.get("mat", "brick"))
    for r in range(rows):
        y = (r + 0.5) * bh
        if r % 2 == 0:
            for c in range(cols):
                b.box(mat, (c + 0.5) * bw, y, bw, bh)
        else:
            b.box(mat, 0.25 * bw, y, 0.5 * bw, bh)
            for c in range(cols - 1):
                b.box(mat, (c + 1.0) * bw, y, bw, bh)
            b.box(mat, cols * bw - 0.25 * bw, y, 0.5 * bw, bh)
    top = str(p.get("top", ""))
    if top:
        _cap(b, top, cols * bw, rows * bh)
    return cols * bw


def _cap(b: _Build, what: str, w: float, y: float) -> None:
    """Something on the top of a structure: a barrel, a crate or a glass block."""
    if what == "barrel":
        b.box("barrel", 0.5 * w, y + 0.35, 0.5, 0.7)
    elif what == "crate":
        b.box("crate", 0.5 * w, y + 0.3, 0.6, 0.6)
    elif what == "glass":
        b.box("glass", 0.5 * w, y + 0.25, 0.5, 0.5)
    elif what == "stone":
        b.box("stone", 0.5 * w, y + 0.3, 0.6, 0.6)


def _glass_house(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A glass house: wood posts at each end, glass panes between them, a glass roof on the posts,
    and glass blocks inside. Brittle all through: a light hit or a falling brick shatters it."""
    w = 2.0 * size
    h = 1.6 + 0.4 * size
    post = 0.12
    b.box("wood", 0.5 * post, 0.5 * h, post, h)
    b.box("wood", w - 0.5 * post, 0.5 * h, post, h)
    # walls: two panes, one on the other
    pane_t = 0.06
    for xw in (post + 0.5 * pane_t, w - post - 0.5 * pane_t):
        b.box("glass", xw, 0.25 * h, pane_t, 0.5 * h)
        b.box("glass", xw, 0.75 * h, pane_t, 0.5 * h)
    # the roof: a wood beam on the posts, and glass panes that lie on it
    b.box("wood", 0.5 * w, h + 0.04, w, 0.08)
    n_roof = max(1, int(round(w / 0.8)))
    seg = w / n_roof
    for k in range(n_roof):
        b.box("glass", (k + 0.5) * seg, h + 0.08 + 0.05, seg * 0.98, 0.1)
    # inside: glass blocks on a wood table
    inner = w - 2 * post - 2 * pane_t
    if inner > 0.8:
        b.box("wood", 0.5 * w, 0.25, min(1.2, inner - 0.2), 0.5)
        n_g = max(1, int((min(1.2, inner - 0.2)) / 0.4))
        for k in range(n_g):
            b.box("glass", 0.5 * w - 0.2 * (n_g - 1) + 0.4 * k, 0.5 + 0.2, 0.3, 0.4)
    return w


def _crates(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A pyramid of crates: a light stack that spills far."""
    c = 0.6
    base = max(2, int(round(3 * size)))
    for r in range(base):
        n = base - r
        x0 = 0.5 * r * c
        for k in range(n):
            b.box("crate", x0 + (k + 0.5) * c, (r + 0.5) * c, c, c)
    return base * c


def _barrels(b: _Build, size: float, p: dict[str, Any]) -> float:
    """Paint barrels: a hard hit bursts one, and its burst pops the ones next to it."""
    bw, bh = 0.5, 0.7
    base = max(1, int(round(3 * size)))
    rows = int(p.get("rows", 2 if base >= 2 else 1))
    for r in range(min(rows, base)):
        n = base - r
        x0 = 0.5 * r * bw
        for k in range(n):
            b.box("barrel", x0 + (k + 0.5) * bw, (r + 0.5) * bh, bw, bh)
    return base * bw


def _fence(b: _Build, size: float, p: dict[str, Any]) -> float:
    """Tall wood pickets in a row: the first one that falls knocks the next one down."""
    n = max(3, int(round(8 * size)))
    gap = float(p.get("gap", 0.55))
    h = float(p.get("height", 1.4))
    t = 0.12
    mat = str(p.get("mat", "wood"))
    for k in range(n):
        b.box(mat, k * gap + 0.5 * t, 0.5 * h, t, h)
    return (n - 1) * gap + t


def _pillar(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A stone pillar on a small plinth: it does not break, it topples whole onto what is near."""
    w = 0.55
    h = 2.4 * size
    b.box("stone", 0.5 * w, 0.5 * h, w, h)
    top = str(p.get("top", ""))
    if top:
        _cap(b, top, w, h)
    return w


def _scaffold(b: _Build, size: float, p: dict[str, Any]) -> float:
    """Wood posts and plank floors, with crates and barrels on the floors. Knock out a post and a
    floor drops its load."""
    levels = max(1, int(round(2 * size)))
    w = 2.4
    lh = 1.3
    post = 0.12
    deck = 0.1
    y = 0.0
    for lv in range(levels):
        b.box("wood", 0.5 * post, y + 0.5 * lh, post, lh)
        b.box("wood", 0.5 * w, y + 0.5 * lh, post, lh)
        b.box("wood", w - 0.5 * post, y + 0.5 * lh, post, lh)
        y += lh
        b.box("wood", 0.25 * w, y + 0.5 * deck, 0.5 * w, deck)
        b.box("wood", 0.75 * w, y + 0.5 * deck, 0.5 * w, deck)
        y += deck
        load = ("crate", "barrel", "glass")[lv % 3]
        if load == "crate":
            b.box("crate", 0.3 * w, y + 0.25, 0.5, 0.5)
            b.box("crate", 0.7 * w, y + 0.25, 0.5, 0.5)
        elif load == "barrel":
            b.box("barrel", 0.3 * w, y + 0.35, 0.5, 0.7)
            b.box("barrel", 0.7 * w, y + 0.35, 0.5, 0.7)
        else:
            b.box("glass", 0.3 * w, y + 0.25, 0.4, 0.5)
            b.box("glass", 0.7 * w, y + 0.25, 0.4, 0.5)
    return w


def _hanging(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A steel crane with loads that hang on ropes. A hit swings a load into the next one, a hard
    one breaks it, and a load that falls lands on what is under it. The crane's one post stands at
    its far (right) end, behind the lane: nothing stands in Boop's way."""
    n = max(2, int(round(4 * size)))
    gap = float(p.get("gap", 1.2))
    top = float(p.get("height", 4.6))
    rope = float(p.get("rope", 1.6))
    w = (n - 1) * gap + 1.0
    b.box("steel", w + 0.2, 0.5 * top, 0.2, top, fixed=True, back=True)
    b.box("steel", 0.5 * w + 0.15, top + 0.1, w + 0.3, 0.2, fixed=True)
    loads = list(p.get("loads", ["crate", "glass", "barrel"]))
    for k in range(n):
        what = loads[k % len(loads)]
        x = 0.5 + k * gap
        sz = {"crate": (0.6, 0.6), "glass": (0.5, 0.5), "barrel": (0.5, 0.7), "stone": (0.6, 0.6), "brick": (0.5, 0.5)}.get(what, (0.6, 0.6))
        cy = top - rope - 0.5 * sz[1]
        i = b.box(what, x, cy, sz[0], sz[1])
        b.rope(i, x, top, 0.0, 0.5 * sz[1])
    return w


def _shelf(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A wood plank on two brick legs, loaded with glass blocks: hit a leg low and the load drops."""
    w = 2.0 * size
    h = float(p.get("height", 1.0))
    leg = 0.3
    rows = max(1, int(round(h / 0.25)))
    for k in range(rows):
        b.box("brick", 0.5 * leg, (k + 0.5) * 0.25, leg, 0.25)
        b.box("brick", w - 0.5 * leg, (k + 0.5) * 0.25, leg, 0.25)
    y = rows * 0.25
    b.box("wood", 0.5 * w, y + 0.05, w, 0.1)
    load = str(p.get("load", "glass"))
    n = max(1, int(w / 0.5))
    for k in range(n):
        if load == "barrel":
            b.box("barrel", (k + 0.5) * (w / n), y + 0.1 + 0.35, 0.45, 0.7)
        else:
            b.box(load, (k + 0.5) * (w / n), y + 0.1 + 0.2, 0.36, 0.4)
    return w


def _wall(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A plain wall of blocks of one material (glass bricks, brick, stone), ``cols`` wide."""
    mat = str(p.get("mat", "glass"))
    cols = int(p.get("cols", 2))
    rows = max(2, int(round(6 * size)))
    bw, bh = float(p.get("bw", 0.4)), float(p.get("bh", 0.3))
    for r in range(rows):
        for c in range(cols):
            b.box(mat, (c + 0.5) * bw, (r + 0.5) * bh, bw, bh)
    return cols * bw


def _stilts(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A heavy stone load on wood stilts: the stone hurts a high hit. Knock the stilts out low and
    the whole load comes down on what is round it."""
    w = 1.8 * size
    h = float(p.get("height", 1.1))
    t = 0.14
    b.box("wood", 0.5 * t, 0.5 * h, t, h, tough=1.6)
    b.box("wood", w - 0.5 * t, 0.5 * h, t, h, tough=1.6)
    if w > 1.2:
        b.box("wood", 0.5 * w, 0.5 * h, t, h, tough=1.6)
    b.box("wood", 0.5 * w, h + 0.05, w, 0.1, tough=3.0)
    y = h + 0.1
    rows = max(1, int(round(1.2 * size)))
    for r in range(rows):
        n = max(1, int(w / 0.6) - r)
        x0 = 0.5 * (w - n * 0.6)
        for k in range(n):
            b.box("stone", x0 + (k + 0.5) * 0.6, y + 0.3, 0.6, 0.6)
        y += 0.6
    return w


# kind -> (the builder, the name on the card, the default footprint for a placer (m))
KINDS: dict[str, dict[str, Any]] = {
    "tower": {"build": _tower, "name": "Brick tower", "about": "Bricks in a tall stack. It falls whole or crumbles where it is hit."},
    "glass_house": {"build": _glass_house, "name": "Glass house", "about": "Glass walls and a glass roof. Anything breaks it."},
    "crates": {"build": _crates, "name": "Crate stack", "about": "A light pyramid of crates. It spills far."},
    "barrels": {"build": _barrels, "name": "Paint barrels", "about": "A hard hit bursts one. Its burst pops the next one."},
    "fence": {"build": _fence, "name": "Picket fence", "about": "Tall pickets in a row. Each one knocks the next one down."},
    "pillar": {"build": _pillar, "name": "Stone pillar", "about": "Heavy stone. It does not break. It topples onto what is near."},
    "scaffold": {"build": _scaffold, "name": "Scaffold", "about": "Posts and floors with a load on each floor."},
    "hanging": {"build": _hanging, "name": "Hanging loads", "about": "Loads on ropes under a steel crane. They swing and drop."},
    "shelf": {"build": _shelf, "name": "Loaded shelf", "about": "A plank on brick legs with glass on it. Hit a leg."},
    "wall": {"build": _wall, "name": "Block wall", "about": "A plain wall of one material."},
    "stilts": {"build": _stilts, "name": "Stone on stilts", "about": "Heavy stone on wood legs. Hit the legs low."},
}


def build_piece(piece: dict[str, Any]) -> dict[str, Any]:
    """The blocks and ropes of one piece, in rig coordinates.

    Returns {"kind", "name", "x0", "x1", "y1", "blocks": [...], "ropes": [...]}. Each block:
    {"mat", "x", "y" (its centre), "hx", "hy" (half sizes), "ang", "tough", "fixed"}. Each rope:
    {"block" (its index in blocks), "ax", "ay" (the fixed point), "lx", "ly" (the point on the
    block), "len"}.
    """
    kind = str(piece.get("kind", ""))
    spec = KINDS.get(kind) or WORLD_KINDS.get(kind)
    if spec is None:
        raise ValueError(f"wreck_pieces: no kind {kind!r}")
    size = _clamp_size(piece.get("size", 1.0))
    tough = float(piece.get("tough", 1.0) or 1.0)
    x = float(piece.get("x", 0.0))
    y = float(piece.get("y", 0.0))
    b = _Build(x, y, tough)
    width = float(spec["build"](b, size, piece))
    skip = piece.get("skip_sup")
    if skip:
        # A set piece of the world whose lost supports stay lost (server/range_smash.py)
        gone = {int(k) for k in skip}
        b.blocks = [bl for bl in b.blocks if int(bl.get("sup", -1)) not in gone]
    top = max((bl["y"] + abs(bl["hy"]) for bl in b.blocks), default=y)
    return {
        "kind": kind,
        "name": str(piece.get("name") or spec["name"]),
        "x0": x,
        "x1": x + width,
        "y1": top,
        "blocks": b.blocks,
        "ropes": b.ropes,
    }


# ---------------------------------------------------------------------------------------------
# The world along his track (server/range_smash.py): the houses of Rooftown and one big set piece
# in each place. They are larger than a yard's pieces. A house's shell and a set piece's load are
# fixed (``rel``) until the structure comes down. The supports of a set piece (``sup``) break one
# by one, and over several launches.
# ---------------------------------------------------------------------------------------------


def _h01(a: int, b: int) -> float:
    x = (a * 374761393 + b * 668265263 + 1442695041) & 0xFFFFFFFF
    x = ((x ^ (x >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((x ^ (x >> 16)) & 0xFFFFFF) / float(0x1000000)


HOUSE_WALL_M = 0.45  # the thickness of a house's end walls
HOUSE_FLOOR_M = 0.3


def _ground(b: _Build, x0: float, x1: float) -> None:
    """A fixed slab under a structure (the blocks land on it). Boop meets the ground of the Far
    Field there, so he passes it, and it is not drawn."""
    b.box("steel", 0.5 * (x0 + x1), -0.5, x1 - x0, 1.0, fixed=True, hide=True, noboop=True)


def _furnish(b: _Build, xa: float, xb: float, y: float, room: float, seed: int) -> None:
    """Two things on one floor of a house: what he bursts through inside."""
    span = xb - xa
    for j, f in enumerate((0.3, 0.68)):
        cx = xa + f * span
        kind = int(_h01(seed, j) * 5)
        if kind == 0:  # a shelf with glass on it
            b.box("brick", cx - 0.7, y + 0.4, 0.25, 0.8)
            b.box("brick", cx + 0.7, y + 0.4, 0.25, 0.8)
            b.box("wood", cx, y + 0.85, 1.7, 0.1)
            for k in (-0.5, 0.0, 0.5):
                b.box("glass", cx + k, y + 1.1, 0.32, 0.4)
        elif kind == 1:  # crates
            b.box("crate", cx - 0.38, y + 0.35, 0.7, 0.7)
            b.box("crate", cx + 0.38, y + 0.35, 0.7, 0.7)
            b.box("crate", cx, y + 1.05, 0.7, 0.7)
        elif kind == 2:  # paint barrels
            b.box("barrel", cx - 0.3, y + 0.4, 0.55, 0.8)
            b.box("barrel", cx + 0.3, y + 0.4, 0.55, 0.8)
            b.box("barrel", cx, y + 1.2, 0.55, 0.8)
        elif kind == 3:  # a table with a vase, a crate under it
            b.box("wood", cx - 0.75, y + 0.38, 0.12, 0.76)
            b.box("wood", cx + 0.75, y + 0.38, 0.12, 0.76)
            b.box("wood", cx, y + 0.81, 1.8, 0.1)
            b.box("glass", cx + 0.3, y + 1.06, 0.26, 0.4)
            b.box("crate", cx - 0.2, y + 0.25, 0.5, 0.5)
        else:  # a tall wardrobe with a mirror
            hh = min(1.9, room - 0.3)
            b.box("crate", cx, y + 0.5 * hh, 0.9, hh)
            b.box("glass", cx + 0.6, y + 0.6, 0.12, 1.2)


def _town_house(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A house of Rooftown, ``w`` wide and ``h`` tall. Brick end walls with a big window in each
    storey, wood floors, things on each floor, a chimney and one more thing on the roof. The end
    walls and the floors are fixed (``rel``) until enough of the house is gone: then it comes down.
    The roof that he lands on is the place's own springy box (server/range_zones.py): here it is a
    hidden slab that holds the things on the roof."""
    w = float(p.get("w", 10.0))
    H = float(p.get("h", 8.0))
    seed = int(p.get("seed", 0))
    WT = HOUSE_WALL_M
    n = max(2, int(round(H / 3.0)))
    hs = H / n
    _ground(b, -3.0, w + 3.0)
    b.box("wood", 0.5 * w, H - 0.2, w, 0.4, fixed=True, rel=True, hide=True, noboop=True, deep=True)
    for k in range(n):
        y0 = k * hs
        sill = 0.45 if k == 0 else 0.55
        lint = 0.5
        win = hs - sill - lint
        for side, xw in ((0, 0.5 * WT), (1, w - 0.5 * WT)):
            b.box("brick", xw, y0 + 0.5 * sill, WT, sill, fixed=True, rel=True, deep=True)
            if k == 0 and side == 0 and _h01(seed, 9) < 0.5:
                b.box("wood", xw, y0 + sill + 0.5 * win, 0.8 * WT, win, deep=True)  # a door
            else:
                b.box("glass", xw, y0 + sill + 0.5 * win, 0.9 * WT, win, deep=True)
            b.box("brick", xw, y0 + hs - 0.5 * lint, WT, lint, fixed=True, rel=True, deep=True)
        if k < n - 1:
            half = 0.5 * (w - 2.0 * WT)
            for j in range(2):
                b.box("wood", WT + (j + 0.5) * half, y0 + hs - 0.5 * HOUSE_FLOOR_M, half, HOUSE_FLOOR_M, fixed=True, rel=True, deep=True)
        _furnish(b, WT + 0.4, w - WT - 0.4, y0, hs - (HOUSE_FLOOR_M if k < n - 1 else 0.4), seed * 7 + k)
    if p.get("bare_roof"):
        return w  # (a water tower stands on this roof: server/range_smash.py)
    # On the roof: a chimney, and a rain barrel, a skylight or an aerial
    cx = 0.72 * w
    for k in range(4):
        b.box("brick", cx, H + 0.25 + 0.5 * k, 0.7, 0.5)
    b.box("brick", cx, H + 2.15, 0.9, 0.3)
    cx = 0.28 * w
    r = int(_h01(seed, 5) * 3)
    if r == 0:
        b.box("barrel", cx, H + 0.45, 0.65, 0.9)
        b.box("barrel", cx + 0.7, H + 0.45, 0.65, 0.9)
    elif r == 1:
        b.box("wood", cx - 0.7, H + 0.3, 0.12, 0.6)
        b.box("wood", cx + 0.7, H + 0.3, 0.12, 0.6)
        b.box("glass", cx, H + 0.75, 1.6, 0.3)
    else:
        b.box("wood", cx, H + 1.2, 0.14, 2.4)
        b.box("wood", cx, H + 2.45, 1.4, 0.1)
    return w


def _water_tower(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A water tower on a roof: three wood legs (the supports) under a tank full of water (the
    load). Two legs gone and it comes down: the tank bursts on the street."""
    w = 7.4
    leg = 5.4
    _ground(b, -1.0, w + 1.0)
    for k, x in enumerate((0.3, 0.5 * w, w - 0.3)):
        for j in range(3):
            b.box("wood", x, 0.9 + 1.8 * j, 0.45, 1.8, tough=2.2, sup=k)
    y = leg
    b.box("wood", 0.5 * w, y + 0.25, w, 0.5, fixed=True, rel=True)
    y += 0.5
    b.box("wood", 0.25, y + 2.25, 0.5, 4.5, fixed=True, rel=True)
    b.box("wood", w - 0.25, y + 2.25, 0.5, 4.5, fixed=True, rel=True)
    for r in range(2):
        for c in range(3):
            b.box("water", 0.5 + (c + 0.5) * (w - 1.0) / 3, y + 1.1 + 2.2 * r, (w - 1.0) / 3 - 0.02, 2.2 - 0.02, fixed=True, rel=True)
    y += 4.5
    for k, ww in enumerate((w + 0.6, 0.62 * w, 0.28 * w)):
        b.box("wood", 0.5 * w, y + 0.2 + 0.4 * k, ww, 0.4, fixed=True, rel=True)
    return w


def _dam(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A dam at the end of the lake: a stone wall that stands on four wood piles (the supports),
    with its gate and water on top. Skip in low and hit the piles: two gone and the wall comes
    down. (A support carries little weight: a block's own load must stay well under its strength.)"""
    w = 7.0
    pile = 2.0
    _ground(b, -6.0, w + 8.0)
    for k, x in enumerate((0.45, 2.48, 4.52, 6.55)):
        for j in range(2):
            b.box("wood", x, 0.5 + 1.0 * j, 0.9, 1.0, tough=2.6, sup=k)
    y = pile
    b.box("wood", 0.5 * w, y + 0.2, w, 0.4, fixed=True, rel=True)
    y += 0.4
    for r in range(5):
        for c in range(3):
            b.box("stone", (c + 0.5) * w / 3, y + 0.75 + 1.5 * r, w / 3 - 0.02, 1.48, fixed=True, rel=True)
    y += 7.5
    b.box("steel", 0.5 * w, y + 0.3, w + 0.4, 0.6, fixed=True, rel=True)
    y += 0.6
    for c in range(3):
        b.box("water", (c + 0.5) * w / 3, y + 0.8, w / 3 - 0.04, 1.6, fixed=True, rel=True)
    return w


def _rock_arch(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A rock arch over the canyon's floor: two legs of red rock and a span on them. Each leg
    stands on two feet of crumbly rock (the supports, as high as a low flight): three feet gone
    (server/range_smash.py) and the arch comes down."""
    w = 60.0
    H = 26.0
    _ground(b, -14.0, w + 14.0)
    rows = 8
    rh = H / rows
    for k, x in enumerate((1.5, 4.5, w - 4.5, w - 1.5)):
        for j in range(rows):
            if j < 2:
                # (a gap between the two feet of a leg; a foot that crumbles still drags the other one)
                fx = x + (-0.25 if k % 2 == 0 else 0.25)
                b.box("rock", fx, (j + 0.5) * rh, 2.4, rh - 0.02, tough=1.6, sup=k)
            else:
                b.box("rock", x, (j + 0.5) * rh, 2.98, rh - 0.02, fixed=True, rel=True)
    n = 6
    seg = (w + 4.0) / n
    for j in range(n):
        b.box("rock", -2.0 + (j + 0.5) * seg, H + 1.5, seg - 0.04, 3.0, fixed=True, rel=True)
    for j in range(3):
        b.box("rock", 0.5 * w + (j - 1) * 9.0, H + 4.0, 8.9, 2.0, fixed=True, rel=True)
    return w


def _scrap_tower(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A tower of scrap: three stacks of old car bodies (the supports) under a steel deck, and on
    it a tall stack of crates, barrels, beams and windscreens (the load)."""
    w = 10.0
    _ground(b, -12.0, w + 12.0)
    for k, x in enumerate((1.6, 0.5 * w, w - 1.6)):
        for j in range(3):
            b.box("crate", x, 0.7 + 1.4 * j, 3.0, 1.38, tough=3.5, sup=k)
    y = 4.2
    b.box("steel", 0.5 * w, y + 0.3, w + 0.6, 0.6, fixed=True, rel=True)
    y += 0.6
    lay = ("crate", "barrel", "steel", "glass", "crate", "barrel", "crate", "steel", "barrel", "crate", "glass", "crate")
    for k, mat in enumerate(lay):
        ww = w * (0.95 - 0.045 * k)
        if mat == "barrel":
            nb = max(2, int(ww / 1.4))
            for c in range(nb):
                b.box("barrel", 0.5 * w - 0.5 * ww + (c + 0.5) * ww / nb, y + 0.9, ww / nb - 0.05, 1.8, fixed=True, rel=True)
            y += 1.8
        elif mat == "steel":
            b.box("steel", 0.5 * w, y + 0.25, ww + 1.2, 0.5, fixed=True, rel=True)
            y += 0.5
        elif mat == "glass":
            b.box("glass", 0.5 * w, y + 0.5, 0.8 * ww, 1.0, fixed=True, rel=True)
            y += 1.0
        else:
            nc = max(1, int(ww / 3.0))
            for c in range(nc):
                b.box("crate", 0.5 * w - 0.5 * ww + (c + 0.5) * ww / nc, y + 1.0, ww / nc - 0.05, 2.0, fixed=True, rel=True)
            y += 2.0
    return w


def _radio_mast(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A radio mast in the storm: three wood feet (the supports) under a tall steel mast with a
    glass lamp at its top (the load)."""
    w = 6.0
    _ground(b, -40.0, w + 50.0)
    for k, x in enumerate((0.4, 0.5 * w, w - 0.4)):
        for j in range(4):
            b.box("wood", x, 1.0 + 2.0 * j, 0.8, 2.0, tough=2.4, sup=k)
    y = 8.0
    b.box("steel", 0.5 * w, y + 0.3, w + 0.4, 0.6, fixed=True, rel=True)
    y += 0.6
    for j in range(8):
        ww = 1.6 - 0.1 * j
        b.box("steel", 0.5 * w, y + 2.5, ww, 5.0, fixed=True, rel=True)
        y += 5.0
    b.box("glass", 0.5 * w, y + 1.0, 2.2, 2.0, fixed=True, rel=True)
    b.box("steel", 0.5 * w, y + 2.3, 0.3, 0.6, fixed=True, rel=True)
    return w


def _cloud_castle(b: _Build, size: float, p: dict[str, Any]) -> float:
    """A glass castle on a cloud: three glass pillars (the supports) under a wood floor, glass
    towers and a dome (the load)."""
    w = 16.0
    _ground(b, -2.0, w + 2.0)
    for k, x in enumerate((1.0, 0.5 * w, w - 1.0)):
        for j in range(3):
            b.box("glass", x, 1.0 + 2.0 * j, 1.2, 2.0, tough=4.0, sup=k)
    y = 6.0
    b.box("wood", 0.5 * w, y + 0.3, w + 1.0, 0.6, fixed=True, rel=True)
    y += 0.6
    for x in (2.0, 0.5 * w, w - 2.0):
        for j in range(3):
            b.box("glass", x, y + 1.25 + 2.5 * j, 2.4, 2.5, fixed=True, rel=True)
    b.box("wood", 0.5 * w, y + 7.8, w - 2.0, 0.6, fixed=True, rel=True)
    for k, ww in enumerate((10.0, 6.5, 3.0)):
        b.box("glass", 0.5 * w, y + 9.1 + 1.0 * k, ww, 1.0, fixed=True, rel=True)
    return w


WORLD_KINDS: dict[str, dict[str, Any]] = {
    "town_house": {"build": _town_house, "name": "House", "about": "A house of Rooftown."},
    "water_tower": {"build": _water_tower, "name": "Water tower", "about": "A tank of water on three legs."},
    "dam": {"build": _dam, "name": "Dam", "about": "Stone held by wood beams, water behind it."},
    "rock_arch": {"build": _rock_arch, "name": "Rock arch", "about": "A span of red rock on two legs."},
    "scrap_tower": {"build": _scrap_tower, "name": "Scrap tower", "about": "A tall stack of scrap on old cars."},
    "radio_mast": {"build": _radio_mast, "name": "Radio mast", "about": "A steel mast on wood feet."},
    "cloud_castle": {"build": _cloud_castle, "name": "Cloud castle", "about": "Glass towers on glass pillars."},
}


def catalog() -> list[dict[str, Any]]:
    """The kinds that a placer can use, with their words (for a toy shelf or a track editor)."""
    return [{"kind": k, "name": v["name"], "about": v["about"], "size": [0.5, 3.0]} for k, v in KINDS.items()]


def block_mass(mat: str, hx: float, hy: float) -> float:
    return float(MATERIALS[mat]["areal"]) * 4.0 * hx * hy
