"""The world along his track breaks (docs/worklog/smash-world-1.md).

The places of his track (server/range_zones.py) were solid scenery. Now Boop is a wrecking ball in
them, on the block world of the wreck yards (server/wreck.py, server/wreck_pieces.py):

- The houses of Rooftown are made of blocks: brick end walls with a big window in each storey,
  wood floors, things on each floor, a chimney and more on the roof. He can fly in through a
  window and out through the far one. That slows him and can hurt him (the brick and the things
  inside are hits like any other), and what breaks pays. When enough of a house is gone, it comes
  down: its walls and floors fall. Each house stands whole again at the next launch.
- Each place has one big set piece that he sees from far off: a water tower on a roof in
  Rooftown, a dam at the end of Skip Lake, a rock arch in Thermal Canyon, a scrap tower in the
  Magnet Junkyard, a radio mast in the Storm Front and a glass castle on a cloud of Cloud Reef.
  Its supports break one by one, and they stay broken from launch to launch (the save,
  ``Machine.smash``). When enough of them are gone the set piece comes down, and it changes its
  place for each later launch: the flooded street, the river past the dam, a giant updraft where
  the arch stood, a mountain of tyres, a downed lamp that throws bolts, a free cloud.

What breaks pays by the rule of the breakables on his track (server/machine.py WRECK_K), on the
same rows of the card: the structures are structures of the same block world.

Only what is near him is in the block world: a structure comes in when he comes near it and goes
when he has passed it whole. A structure that he touched stays until the launch ends. The page
draws the others from HELLO (client/src/smash_view.js), so nothing changes on the screen when a
structure comes in or goes.

Pure rules: no I/O, no clock, no randomness.
"""
from __future__ import annotations

import math
from typing import Any

from . import range_zones as rz
from . import wreck_pieces as wp

# A house comes into the block world when he is this near it (m, along the track), not higher than
# this over its roof; it goes when he is this far past it (or this far before it) and it is whole
SPAWN_AHEAD_M = 20.0
SPAWN_ABOVE_M = 24.0
DROP_BEHIND_M = 28.0
DROP_AHEAD_M = 45.0
DROP_ABOVE_M = 45.0
SET_AHEAD_M = 40.0  # a set piece is larger: it comes in sooner
SET_ABOVE_M = 40.0
# A house comes down when this share of its breakable value broke or fell (the windows, the
# things inside and on the roof)
HOUSE_DOWN_SHARE = 0.3
# The first push of a falling structure (m/s, rad/s): the walls lean out, the floors drop
FALL_OUT_MPS = 1.8
FALL_DROP_MPS = 1.4
FALL_TURN = 0.3
FALL_LEAN_MPS = 2.6  # a set piece leans to the side of its lost supports


def _houses() -> list[dict[str, Any]]:
    out = []
    for b in rz.LAYOUT["boxes"]:
        if b["zone"] != "town" or b["look"] != "house":
            continue
        base = round(rz._hill_under(float(b["x0"]), float(b["x1"])), 2)
        out.append({
            "type": "house", "wid": f"house{b['id']}", "fid": int(b["id"]), "x0": float(b["x0"]), "x1": float(b["x1"]),
            "top": float(b["top"]), "base": base, "seed": int(b["id"]), "name": "House",
        })
    return out


HOUSES: tuple[dict[str, Any], ...] = tuple(_houses())
_TOWER_HOUSE = max(HOUSES[:3], key=lambda r: r["x1"] - r["x0"]) if HOUSES else None  # the widest of the first houses
_FIRST_CLOUD = rz.LAYOUT["clouds"][0] if rz.LAYOUT["clouds"] else None

# The set pieces: where each one stands (track x of its left side, its foot's height), its
# builder (server/wreck_pieces.py WORLD_KINDS), its supports and how many must go, and how it
# changes its place when it comes down
SETS: tuple[dict[str, Any], ...] = tuple(s for s in (
    {
        "sid": "tower", "zone": "town", "kind": "water_tower", "name": "Water tower", "nsup": 3, "need": 2,
        "x": (_TOWER_HOUSE["x0"] + 3.4) if _TOWER_HOUSE else 236.0, "y": _TOWER_HOUSE["top"] if _TOWER_HOUSE else 10.0,
        "on": _TOWER_HOUSE["wid"] if _TOWER_HOUSE else "",
        "change": {"flood": [190.0, 430.0]}, "says": "The street is flooded.",
    },
    {
        "sid": "dam", "zone": "lake", "kind": "dam", "name": "Dam", "nsup": 4, "need": 2, "x": 1566.0, "y": 0.0,
        "change": {"flood": [1573.0, 1660.0]}, "says": "The lake runs on to the canyon.",
    },
    {
        "sid": "arch", "zone": "canyon", "kind": "rock_arch", "name": "Rock arch", "nsup": 4, "need": 3, "x": 2360.0, "y": 0.0,
        "change": {"column": {"x0": 2366.0, "x1": 2414.0, "top": 240.0, "w0": 46.0, "look": "thermal"}},
        "says": "Hot air comes up where it stood.",
    },
    {
        "sid": "scrap", "zone": "junk", "kind": "scrap_tower", "name": "Scrap tower", "nsup": 3, "need": 2, "x": 3685.0, "y": 0.0,
        "change": {"box": {"x0": 3681.0, "x1": 3714.0, "top": 5.5, "surf": "tyres", "look": "tyres"}},
        "says": "Its tyres make a bouncy hill.",
    },
    {
        "sid": "mast", "zone": "storm", "kind": "radio_mast", "name": "Radio mast", "nsup": 3, "need": 2, "x": 7600.0, "y": 0.0,
        "change": {"rod": {"x": 7640.0, "top": 6.0, "reach": 30.0, "dv": 34.0, "min_h": 2.0}},
        "says": "Its lamp lies in the grass and calls the lightning.",
    },
    {
        "sid": "castle", "zone": "clouds", "kind": "cloud_castle", "name": "Cloud castle", "nsup": 3, "need": 2,
        "x": (_FIRST_CLOUD["x0"] + 70.0) if _FIRST_CLOUD else 10630.0, "y": _FIRST_CLOUD["top"] if _FIRST_CLOUD else 45.0,
        "change": {"drift": {"cloud": int(_FIRST_CLOUD["id"]) if _FIRST_CLOUD else -1, "add": 30.0}},
        "says": "Its cloud is free and flies fast.",
    },
) if s)
SET_BY_ID: dict[str, dict[str, Any]] = {s["sid"]: s for s in SETS}
SET_IDS = tuple(s["sid"] for s in SETS)


def _piece(row: dict[str, Any], skip: set[int] | None = None) -> dict[str, Any]:
    """The server/wreck_pieces.py row of a house or a set piece (track coordinates)."""
    if row["type"] == "house":
        return {"kind": "town_house", "x": row["x0"], "y": row["base"], "w": row["x1"] - row["x0"], "h": row["top"] - row["base"],
                "seed": row["seed"], "bare_roof": row["wid"] == (_TOWER_HOUSE or {}).get("wid"), "world": True, "wid": row["wid"],
                "name": row["name"]}
    return {"kind": row["kind"], "x": row["x"], "y": row["y"], "world": True, "wid": row["wid"], "name": row["name"],
            "skip_sup": sorted(skip or ())}


def _set_rows() -> list[dict[str, Any]]:
    out = []
    for s in SETS:
        built = wp.build_piece({"kind": s["kind"], "x": s["x"], "y": s["y"]})
        out.append({**s, "type": "set", "wid": "set_" + s["sid"], "x0": float(built["x0"]), "x1": float(built["x1"]),
                    "top": float(built["y1"]), "base": float(s["y"])})
    return out


ROWS: dict[str, dict[str, Any]] = {r["wid"]: r for r in [*HOUSES, *_set_rows()]}
_ORDER = sorted(ROWS.values(), key=lambda r: r["x0"])


def _blocks_json(row: dict[str, Any]) -> list[list[float]]:
    """The blocks of a structure as the page draws them whole: [material, x, y, hx, hy, angle,
    flags (server/wreck.py REC_FLAG_WORLD, REC_FLAG_DEEP), support]. Hidden blocks are left out."""
    built = wp.build_piece(_piece(row))
    out = []
    for b in built["blocks"]:
        if b.get("hide"):
            continue
        fl = 32 | (64 if b.get("deep") else 0)
        out.append([wp.MAT_IDS[b["mat"]], round(b["x"], 3), round(b["y"], 3), round(b["hx"], 3), round(b["hy"], 3),
                    round(b["ang"], 4), fl, int(b.get("sup", -1)), 1 if b.get("rel") else 0])
    return out


def hello_json() -> dict[str, Any]:
    """HELLO.range.far.zones.smash: the houses and the set pieces, with the blocks of each one."""
    return {
        "houses": [{k: r[k] for k in ("wid", "fid", "x0", "x1", "top", "base")} | {"blocks": _blocks_json(r)} for r in HOUSES],
        "sets": [{k: r[k] for k in ("wid", "sid", "zone", "name", "x0", "x1", "top", "base", "nsup", "need", "change", "says")}
                 | {"on": r.get("on", ""), "blocks": _blocks_json(r)} for r in ROWS.values() if r["type"] == "set"],
        "wall": wp.HOUSE_WALL_M,
    }


def flood_spans(down: Any) -> list[tuple[float, float]]:
    return [tuple(SET_BY_ID[s]["change"]["flood"]) for s in sorted(down) if s in SET_BY_ID and "flood" in SET_BY_ID[s]["change"]]


def load_save(machine: Any) -> tuple[dict[str, set[int]], set[str]]:
    """The supports that are gone and the set pieces that are down (``Machine.smash``)."""
    st = getattr(machine, "smash", None) or {}
    gone = {sid: {int(k) for k in v.get("gone", [])} for sid, v in st.items() if sid in SET_BY_ID}
    down = {sid for sid, v in st.items() if sid in SET_BY_ID and v.get("down")}
    return gone, down


class WorldSmash:
    """The breakable world in one launch on his track."""

    def __init__(self) -> None:
        self.on = False
        self.gone: dict[str, set[int]] = {}  # the save's supports that are gone, by set piece
        self.down: set[str] = set()  # the set pieces that are down (the save's and this launch's)
        self.down_new: list[str] = []  # the set pieces that came down in this launch
        self.live: dict[str, int] = {}  # the structures in the block world now: wid -> its index there
        self.spawned: set[str] = set()  # each structure that came in during this launch
        self.house_down: set[int] = set()  # the houses (their box ids) that came down in this launch
        self.event: dict[str, Any] | None = None
        self.n_event = 0
        self.changed = False

    # -- the launch --------------------------------------------------------

    def load(self, machine: Any) -> None:
        """The save's set pieces (also between launches: the page draws them, the flood is water)."""
        self.gone, self.down = load_save(machine)
        rz.FLOOD[:] = flood_spans(self.down)

    def start(self, machine: Any, on: bool, wreck: Any) -> None:
        """A new launch. ``on``: a launch on his own track. ``wreck``: the block world."""
        self.load(machine)
        self.on = bool(on) and wreck is not None and wreck.on and wreck.live
        self.down_new = []
        self.live = {}
        self.spawned = set()
        self.house_down = set()
        self.event = None
        self.changed = True
        if wreck is not None:
            wreck.drop_world()

    def stop(self, wreck: Any) -> None:
        self.on = False

    def end(self, machine: Any, wreck: Any) -> list[dict[str, str]]:
        """The launch ends: the supports that went and the set pieces that came down go into the
        save. Returns the set pieces that came down in it (the card names them)."""
        if machine is None:
            return []
        st = dict(getattr(machine, "smash", None) or {})
        for wid, si in self.live.items():
            row = ROWS[wid]
            if row["type"] != "set":
                continue
            sid = row["sid"]
            g = set(self.gone.get(sid, set()))
            if wreck is not None:
                g |= wreck.supports_gone(si)
            if sid in self.down:
                g = set(range(int(row["nsup"])))
            if g:
                st[sid] = {"gone": sorted(g), **({"down": True} if sid in self.down else {})}
                self.gone[sid] = g
        for sid in self.down:
            st[sid] = {"gone": list(range(int(SET_BY_ID[sid]["nsup"]))), "down": True}
        machine.smash = st
        out = [{"sid": s, "name": SET_BY_ID[s]["name"], "says": SET_BY_ID[s]["says"]} for s in self.down_new]
        self.down_new = []
        return out

    # -- per tick ----------------------------------------------------------

    def tick(self, wreck: Any, d: float, h: float) -> bool:
        """Once a tick (his centre's true place). True: the scene changed."""
        if not self.on or wreck is None or not wreck.on:
            return False
        ch = self.changed
        self.changed = False
        for row in _ORDER:
            if row["x0"] - d > SET_AHEAD_M + 5.0:
                break
            wid = row["wid"]
            if wid in self.live:
                continue
            house = row["type"] == "house"
            ahead = SPAWN_AHEAD_M if house else SET_AHEAD_M
            above = SPAWN_ABOVE_M if house else SET_ABOVE_M
            if not (row["x0"] - ahead < d < row["x1"] + 8.0 and h < row["top"] + above):
                continue
            if house and row["fid"] in self.house_down:
                continue
            if not house and row["sid"] in self.down:
                continue
            si = wreck.add_piece(_piece(row, None if house else self.gone.get(row["sid"])))
            if si >= 0:
                self.live[wid] = si
                self.spawned.add(wid)
                ch = True
        for wid, si in list(self.live.items()):
            row = ROWS[wid]
            far = d > row["x1"] + DROP_BEHIND_M or d < row["x0"] - DROP_AHEAD_M or h > row["top"] + DROP_ABOVE_M
            if far and not wreck.touched(si):
                wreck.drop(si)
                del self.live[wid]
                ch = True
        for wid, si in list(self.live.items()):
            row = ROWS[wid]
            if row["type"] == "house":
                if row["fid"] not in self.house_down and wreck.wrecked_share(si) >= HOUSE_DOWN_SHARE:
                    self._house_down(wreck, row, si)
                    ch = True
            elif row["sid"] not in self.down:
                gone = self.gone.get(row["sid"], set()) | wreck.supports_gone(si)
                if len(gone) >= int(row["need"]):
                    self._set_down(wreck, row, si, gone)
                    ch = True
        return ch

    def _note(self, kind: str, row: dict[str, Any]) -> None:
        self.n_event += 1
        self.event = {"kind": kind, "wid": row["wid"], "sid": row.get("sid", ""), "x": round(0.5 * (row["x0"] + row["x1"]), 2),
                      "h": round(row["top"], 2), "base": round(row["base"], 2), "w": round(row["x1"] - row["x0"], 2), "n": self.n_event}

    def _house_down(self, wreck: Any, row: dict[str, Any], si: int) -> None:
        """Enough of a house is gone: its walls lean out and fall, its floors drop."""
        self.house_down.add(int(row["fid"]))
        ox, oy = wreck._origin
        x0, x1 = ox + row["x0"], ox + row["x1"]
        y0 = oy + row["base"]
        H = max(1.0, row["top"] - row["base"])
        wt = wp.HOUSE_WALL_M + 0.05

        def push(x: float, y: float) -> tuple[float, float, float]:
            up = max(0.0, min(1.0, (y - y0) / H))
            if x < x0 + wt:
                return -FALL_OUT_MPS * up, 0.0, FALL_TURN
            if x > x1 - wt:
                return FALL_OUT_MPS * up, 0.0, -FALL_TURN
            return 0.0, -FALL_DROP_MPS, 0.0

        wreck.release(si, push)
        self._note("house", row)
        for s in ROWS.values():
            ssi = self.live.get(s["wid"])
            if s["type"] != "set" or s.get("on") != row["wid"] or ssi is None:
                continue
            if s["sid"] not in self.down:
                self._set_down(wreck, s, ssi, set(range(int(s["nsup"]))))  # the tower on its roof comes down with it
            wreck.kill_hidden(ssi)  # (the roof that it stood on is gone)

    def _set_down(self, wreck: Any, row: dict[str, Any], si: int, gone: set[int]) -> None:
        """Enough supports are gone: the load leans to their side and comes down."""
        sid = row["sid"]
        self.down.add(sid)
        self.down_new.append(sid)
        n = int(row["nsup"])
        side = (sum(gone) / max(1, len(gone))) - 0.5 * (n - 1) if gone else 0.0
        sgn = -1.0 if side < 0.0 else 1.0
        ox, oy = wreck._origin
        y0 = oy + row["base"]
        H = max(1.0, row["top"] - row["base"])

        def push(x: float, y: float) -> tuple[float, float, float]:
            up = max(0.0, min(1.0, (y - y0) / H))
            return sgn * FALL_LEAN_MPS * up, 0.0, -sgn * FALL_TURN * 0.5

        wreck.release(si, push)
        rz.FLOOD[:] = flood_spans(self.down)
        self._note("set", row)

    # -- the places' things -------------------------------------------------

    def boxes(self, near: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The place's boxes near him, as they stand now: a house in the block world keeps only
        its springy roof (its walls are blocks), a house that came down keeps nothing but the
        ground it stood on (a plinth on the hills)."""
        live = {ROWS[w]["fid"] for w in self.live if ROWS[w]["type"] == "house"}
        if not live and not self.house_down:
            return near
        out = []
        for b in near:
            fid = int(b.get("id", -1))
            if fid not in live and fid not in self.house_down:
                out.append(b)
                continue
            row = ROWS.get(f"house{fid}")
            base = float(row["base"]) if row else 0.0
            if base > 0.3:
                out.append({**b, "top": base, "surf": "rock"})  # (a hit on it names "a rooftop", as before)
            if fid in live and fid not in self.house_down:
                out.append({**b, "bot": float(b["top"]) - 0.35})
        return out

    def extend(self, zr: Any) -> None:
        """The set pieces that are down change their places (server/range_zones.py ZoneRun lists)."""
        for sid in sorted(self.down):
            ch = SET_BY_ID[sid]["change"]
            fid = 90000 + SET_IDS.index(sid)
            if "box" in ch:
                zr.boxes.append({"id": fid, "zone": SET_BY_ID[sid]["zone"], "bot": 0.0, **ch["box"]})
                zr.boxes.sort(key=lambda f: f["x0"])
            if "column" in ch:
                zr.columns.append({"id": fid, "zone": SET_BY_ID[sid]["zone"], **ch["column"]})
                zr.columns.sort(key=lambda f: f["x0"])
            if "rod" in ch:
                zr.rods.append({"id": fid, "zone": SET_BY_ID[sid]["zone"], **ch["rod"]})
            if "drift" in ch:
                cid = int(ch["drift"]["cloud"])
                zr.clouds = [({**c, "drift": float(c["drift"]) + float(ch["drift"]["add"])} if int(c["id"]) == cid else c) for c in zr.clouds]

    def scene(self) -> dict[str, Any]:
        """SCENE.range.machine.world.smash: what the page draws from HELLO and what it hides."""
        return {
            "live": sorted(self.live),
            "down": sorted(self.down),
            "houses_down": sorted(self.house_down),
            "gone": {sid: sorted(v) for sid, v in self.gone.items() if v},
            "event": self.event,
            "n": self.n_event,
        }


def merge_saves(a: Any, b: Any) -> dict[str, Any]:
    """Two saves of ``Machine.smash``: what is gone in either one."""
    out: dict[str, Any] = {}
    for src in (a or {}, b or {}):
        for sid, v in src.items():
            if sid not in SET_BY_ID or not isinstance(v, dict):
                continue
            cur = out.setdefault(sid, {"gone": []})
            cur["gone"] = sorted(set(cur["gone"]) | {int(k) for k in v.get("gone", []) if isinstance(k, (int, float)) and math.isfinite(k)})
            if v.get("down"):
                cur["down"] = True
    return out
