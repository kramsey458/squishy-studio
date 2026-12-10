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
            back: bool = False) -> int:
        """A block with its centre at (cx, cy) from the piece's foot, w wide and h high. ``tough``:
        this block is that many times as strong as the piece's other blocks (a deck under a load).
        ``back``: a fixed part that stands behind the lane (a crane's post): Boop passes it."""
        self.blocks.append({
            "mat": mat, "x": self.x0 + cx, "y": self.y0 + cy, "hx": 0.5 * w, "hy": 0.5 * h, "ang": float(ang),
            "tough": self.tough * float(tough), "fixed": bool(fixed), "back": bool(back),
        })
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
    spec = KINDS.get(kind)
    if spec is None:
        raise ValueError(f"wreck_pieces: no kind {kind!r}")
    size = _clamp_size(piece.get("size", 1.0))
    tough = float(piece.get("tough", 1.0) or 1.0)
    x = float(piece.get("x", 0.0))
    y = float(piece.get("y", 0.0))
    b = _Build(x, y, tough)
    width = float(spec["build"](b, size, piece))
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


def catalog() -> list[dict[str, Any]]:
    """The kinds that a placer can use, with their words (for a toy shelf or a track editor)."""
    return [{"kind": k, "name": v["name"], "about": v["about"], "size": [0.5, 3.0]} for k, v in KINDS.items()]


def block_mass(mat: str, hx: float, hy: float) -> float:
    return float(MATERIALS[mat]["areal"]) * 4.0 * hx * hy
