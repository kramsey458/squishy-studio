"""Picks on his track (docs/worklog/track-picks-1.md).

The powers of a run (server/range_powers.py) come to Your Track, the main game. His track has gold
marks along it. When a flight passes a mark for the first time, or one launch smashes more than a
smash mark, the card offers a pick: one power of three. The powers stay on Boop for all later
launches, and they stack. A power can pair with another power (range_powers.COMBOS) or with a piece
of his machine (``PIECE_PAIRS``: a heavy Boop loads a spring deep, a balloon Boop rides a fan). So
each new power asks for a new machine. He can switch a power off and on between launches.

Some powers act only on his track: they change his machine's pieces and his breakables (``rush``,
``echo``, ``overdrive``, ``pinball``, ``homing``, ``blast_k``, ``quake``, ``kaboom`` in
range_powers.Fx). ``server/range_world.py`` calls the hooks at the end of this file.

The state (``TrackPicks``) is in the save (server/range_progress.py ``tpicks``). Pure rules and
small pushes on the body's velocity: no I/O, no clock. The draws come from a seeded generator.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from . import machine as mc
from . import range_powers as pw

# The gold marks along his track (m). A flight past one for the first time gives a pick.
DIST_MARKS: tuple[float, ...] = (
    25.0, 50.0, 85.0, 130.0, 190.0, 270.0, 380.0, 520.0, 700.0, 950.0, 1300.0, 1800.0, 2500.0,
    3500.0, 5000.0, 7000.0, 10000.0, 14000.0, 20000.0, 30000.0, 45000.0, 70000.0, 100000.0,
)
# A gold flag over a house, a heap or a mesa of a place stands on its top (m over the floor)
MARK_H: tuple[float, ...] = tuple(round(mc.rz.stand_top(m - 0.5, m + 0.5), 2) for m in DIST_MARKS)
# The smash marks: what one launch smashed ($ of the breakables' pay). Past one for the first time: a pick.
SMASH_MARKS: tuple[float, ...] = (5.0, 15.0, 35.0, 70.0, 140.0, 280.0, 560.0, 1100.0)
OFFER = 3
PAIR_WEIGHT = 3.0  # a power that pairs with one that he has comes this many times as often
PIECE_WEIGHT = 2.5  # a power that pairs with a piece on his track
TRACK_WEIGHT = 1.5  # a power of the track (it acts on the machine)
# A run's powers that mean nothing on his track
NOT_ON_TRACK = frozenset({"spare"})
TRACK_POOL: tuple[str, ...] = tuple(p["id"] for p in pw.POWERS if p["id"] not in NOT_ON_TRACK)

# A power and a piece of his machine: the piece acts ``k`` times harder while he has both.
PIECE_PAIRS: tuple[dict[str, Any], ...] = (
    {"power": "lead", "piece": "spring", "name": "Catapult", "words": "A heavy Boop loads the spring deep", "k": 1.5},
    {"power": "lead", "piece": "kicker", "name": "Battering Pad", "words": "Pads throw a heavy Boop hard", "k": 1.35},
    {"power": "anvil", "piece": "spring", "name": "Stomp Spring", "words": "He falls hard, the spring fires hard", "k": 1.4},
    {"power": "helium", "piece": "fan", "name": "Hot Air", "words": "Fans carry a balloon Boop high", "k": 1.7},
    {"power": "puffed", "piece": "fan", "name": "Sail", "words": "A big Boop catches the fan's air", "k": 1.4},
    {"power": "feather", "piece": "fan", "name": "Leaf", "words": "A light Boop rides the fans", "k": 1.5},
    {"power": "bouncy", "piece": "tramp", "name": "Moon Bounce", "words": "Trampolines bounce him huge", "k": 1.25},
    {"power": "pogo", "piece": "tramp", "name": "Pogo Park", "words": "Trampolines kick him higher", "k": 1.2},
    {"power": "pancake", "piece": "rollers", "name": "Flatbread", "words": "Rollers shoot a flat Boop", "k": 1.5},
    {"power": "pancake", "piece": "press", "name": "Crepe", "words": "The press makes him skid far", "k": 1.5},
    {"power": "icy", "piece": "ramp", "name": "Ski Jump", "words": "Ramps throw an icy Boop", "k": 1.4},
    {"power": "icy", "piece": "press", "name": "Curling Stone", "words": "Flat and icy: he skids on", "k": 1.4},
    {"power": "ironhead", "piece": "cannon", "name": "Human Cannonball", "words": "Cannons fire him harder", "k": 1.4},
    {"power": "sticky", "piece": "balloons", "name": "Party Boop", "words": "He holds the balloons longer", "k": 1.7},
    {"power": "stretchy", "piece": "stretcher", "name": "Rubber Band", "words": "The stretcher snaps him far", "k": 1.6},
    {"power": "feather", "piece": "rocket", "name": "Bottle Rocket", "words": "Rockets throw a light Boop", "k": 1.5},
    {"power": "rocket", "piece": "rocket", "name": "Twin Boosters", "words": "His rockets burn harder", "k": 1.4},
    {"power": "wobbly", "piece": "wobbler", "name": "Jelly Quake", "words": "The wobbler throws him far", "k": 1.6},
    {"power": "lungs", "piece": "pump", "name": "Zeppelin", "words": "The pump fills him more", "k": 1.5},
    {"power": "helium", "piece": "pump", "name": "Weather Balloon", "words": "The pump's zip goes far", "k": 1.3},
    {"power": "feather", "piece": "tube", "name": "Pea Shooter", "words": "Tubes shoot a light Boop", "k": 1.4},
    {"power": "stiff", "piece": "whirler", "name": "Propeller", "words": "The whirler flings him", "k": 1.4},
    {"power": "superball", "piece": "kicker", "name": "Bumper", "words": "Pads throw a ball Boop", "k": 1.3},
    {"power": "magnet", "piece": "cannon", "name": "Railgun", "words": "Cannons fire a magnet Boop", "k": 1.35},
    {"power": "wings", "piece": "fan", "name": "Thermal", "words": "Fans lift his wings", "k": 1.5},
)

# The numbers of each piece that a factor makes larger, and how (the power of the factor: a
# trampoline's bounce grows slower than a pad's kick). Size and time numbers stay.
BOOST_FIELDS: dict[str, dict[str, float]] = {
    "kicker": {"kick": 1.0},
    "spring": {"kick": 1.0},
    "ramp": {"gain": 0.5},
    "fan": {"up": 1.0, "lift": 1.0, "height": 1.0, "w0": 0.5},
    "tramp": {"e": 0.5},
    "balloons": {"rise": 1.0, "secs": 1.0},
    "rocket": {"accel": 1.0, "secs": 0.5},
    "cannon": {"speed": 1.0},
    "rollers": {"rim": 1.0},
    "stretcher": {"fling": 1.0},
    "whirler": {"speed": 1.0},
    "pump": {"zip": 1.0, "float_s": 1.0},
    "press": {"skid": 1.0},
    "wobbler": {"up": 1.0},
    "tube": {"speed": 1.0, "gain": 0.5},
}
TRAMP_E_MAX = 1.4
SPEED_MAX_MPS = 95.0  # a boosted piece's speed number stays under this


def boost_mk(key: str, mk: dict[str, float], k: float) -> dict[str, float]:
    """A piece's numbers ``mk`` with the factor ``k`` (BOOST_FIELDS). A new dict."""
    out = dict(mk)
    for name, e in BOOST_FIELDS.get(key, {}).items():
        if name in out:
            v = float(out[name]) * (k ** e)
            out[name] = min(v, SPEED_MAX_MPS)
    if key == "tramp" and "e" in out:
        out["e"] = min(TRAMP_E_MAX, float(out["e"]))
    return out


def piece_pairs_of(ids: Iterable[str], keys: Iterable[str]) -> list[dict[str, Any]]:
    """The pairs of a power that he has with a piece on his track."""
    have, there = set(ids), set(keys)
    return [r for r in PIECE_PAIRS if r["power"] in have and r["piece"] in there]


def piece_boost(ids: Iterable[str], keys: Iterable[str]) -> dict[str, float]:
    """The factor on each piece from his piece pairs (two pairs on one piece multiply)."""
    out: dict[str, float] = {}
    for r in piece_pairs_of(ids, keys):
        out[r["piece"]] = out.get(r["piece"], 1.0) * float(r["k"])
    return out


def _mark_text(m: float) -> str:
    return f"{m / 1000.0:g} km" if m >= 1000.0 else f"{int(m)} m"


@dataclass
class TrackPicks:
    """His powers on his track, the marks that he passed, and the picks that wait."""

    owned: list[str] = field(default_factory=list)  # in the order of the picks
    off: set[str] = field(default_factory=set)  # owned powers that he switched off
    dist_i: int = 0  # the distance marks passed
    smash_i: int = 0  # the smash marks passed
    queue: list[dict[str, Any]] = field(default_factory=list)  # the picks that wait: {"kind", "mark"}
    offer: list[str] = field(default_factory=list)  # the three powers of the first pick that waits
    draws: int = 0

    # -- what he has ----------------------------------------------------

    def active(self) -> list[str]:
        return [p for p in self.owned if p not in self.off]

    @property
    def empty(self) -> bool:
        return not self.owned and self.dist_i == 0 and self.smash_i == 0 and not self.queue

    # -- the marks ------------------------------------------------------

    def earn(self, dist_m: float, smash_usd: float, keys: Iterable[str] = ()) -> list[dict[str, Any]]:
        """A launch on his track ended: the marks that it passed for the first time. Each one is a
        pick that waits. Returns the new ones."""
        new: list[dict[str, Any]] = []
        while self.dist_i < len(DIST_MARKS) and float(dist_m) >= DIST_MARKS[self.dist_i]:
            new.append({"kind": "dist", "mark": DIST_MARKS[self.dist_i]})
            self.dist_i += 1
        while self.smash_i < len(SMASH_MARKS) and float(smash_usd) >= SMASH_MARKS[self.smash_i]:
            new.append({"kind": "smash", "mark": SMASH_MARKS[self.smash_i]})
            self.smash_i += 1
        self.queue.extend(new)
        if self.queue and not self.offer:
            self.offer = self._draw(keys)
        return new

    def next_dist(self) -> float | None:
        return DIST_MARKS[self.dist_i] if self.dist_i < len(DIST_MARKS) else None

    def next_smash(self) -> float | None:
        return SMASH_MARKS[self.smash_i] if self.smash_i < len(SMASH_MARKS) else None

    # -- the pick -------------------------------------------------------

    def _draw(self, keys: Iterable[str]) -> list[str]:
        have = set(self.owned)
        there = set(keys)
        cand = [p for p in TRACK_POOL if p not in have]
        rng = random.Random(f"track:{self.draws}:{len(self.owned)}")
        self.draws += 1
        partners = {c["b"] if c["a"] in have else c["a"] for c in pw.COMBOS if (c["a"] in have) != (c["b"] in have)}
        with_piece = {r["power"] for r in PIECE_PAIRS if r["piece"] in there}
        out: list[str] = []
        while cand and len(out) < OFFER:
            w = []
            for p in cand:
                k = 1.0
                if p in partners:
                    k *= PAIR_WEIGHT
                if p in with_piece:
                    k *= PIECE_WEIGHT
                if pw.POWER[p].get("track"):
                    k *= TRACK_WEIGHT
                w.append(k)
            p = rng.choices(cand, weights=w)[0]
            out.append(p)
            cand.remove(p)
        return out

    def pick(self, pid: Any, keys: Iterable[str] = ()) -> bool:
        """Take one power of the offer. The next pick that waits draws its own three."""
        if not self.queue or not isinstance(pid, str) or pid not in self.offer:
            return False
        self.owned.append(pid)
        self.off.discard(pid)
        self.queue.pop(0)
        self.offer = self._draw(keys) if self.queue else []
        return True

    def toggle(self, pid: Any) -> bool:
        """Switch an owned power off or on (between launches)."""
        if not isinstance(pid, str) or pid not in self.owned:
            return False
        if pid in self.off:
            self.off.discard(pid)
        else:
            self.off.add(pid)
        return True

    # -- the wire -------------------------------------------------------

    def _card(self, pid: str, keys: set[str]) -> dict[str, Any]:
        out = pw.card_json(pid)
        out["pairs"] = [c["name"] for c in pw.combos_of([*self.active(), pid]) if pid in (c["a"], c["b"])]
        out["pieces"] = [
            {"piece": r["piece"], "piece_name": mc.PIECES[r["piece"]]["name"], "name": r["name"], "words": r["words"],
             "has": r["piece"] in keys}
            for r in PIECE_PAIRS if r["power"] == pid
        ]
        out["track"] = bool(pw.POWER[pid].get("track"))
        return out

    def to_json(self, keys: Iterable[str] = ()) -> dict[str, Any]:
        """SCENE.range.tpicks: his powers (on or off), the pairs that act now, the marks, the pick."""
        there = set(keys)
        act = self.active()
        why = None
        if self.queue:
            q = self.queue[0]
            why = {"kind": q["kind"], "mark": q["mark"],
                   "text": (f"You passed {_mark_text(q['mark'])}" if q["kind"] == "dist" else f"You smashed ${int(q['mark'])} in one launch")}
        return {
            "owned": [{**pw.card_json(p), "on": p not in self.off} for p in self.owned],
            "combos": [{"name": c["name"], "words": c["words"], "a": c["a"], "b": c["b"]} for c in pw.combos_of(act)],
            "piece_pairs": [{"name": r["name"], "words": r["words"], "power": r["power"], "piece": r["piece"]}
                            for r in piece_pairs_of(act, there)],
            "marks": list(DIST_MARKS),
            "mark_h": list(MARK_H),
            "passed": self.dist_i,
            "next": self.next_dist(),
            "smash_next": self.next_smash(),
            "pending": len(self.queue),
            "offer": [self._card(p, there) for p in self.offer] if self.queue else [],
            "why": why,
            "name": pw.run_name(act) if act else "",
            "pool": len(TRACK_POOL),
        }

    def save_json(self) -> dict[str, Any]:
        return {"owned": list(self.owned), "off": sorted(self.off), "dist_i": self.dist_i, "smash_i": self.smash_i,
                "queue": [dict(q) for q in self.queue], "offer": list(self.offer), "draws": self.draws}

    @staticmethod
    def from_json(obj: Any) -> TrackPicks:
        t = TrackPicks()
        if not isinstance(obj, dict):
            return t
        ow = obj.get("owned")
        if isinstance(ow, list):
            for p in ow:
                if isinstance(p, str) and p in pw.POWER and p not in t.owned and p not in NOT_ON_TRACK:
                    t.owned.append(p)
        off = obj.get("off")
        if isinstance(off, list):
            t.off = {p for p in off if isinstance(p, str) and p in t.owned}

        def whole(v: Any, hi: int) -> int:
            return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= hi else 0

        t.dist_i = whole(obj.get("dist_i"), len(DIST_MARKS))
        t.smash_i = whole(obj.get("smash_i"), len(SMASH_MARKS))
        t.draws = whole(obj.get("draws"), 10**9)
        q = obj.get("queue")
        if isinstance(q, list):
            for row in q[:40]:
                if isinstance(row, dict) and row.get("kind") in ("dist", "smash") and isinstance(row.get("mark"), (int, float)):
                    t.queue.append({"kind": row["kind"], "mark": float(row["mark"])})
        of = obj.get("offer")
        if t.queue and isinstance(of, list):
            t.offer = [p for p in of if isinstance(p, str) and p in TRACK_POOL and p not in t.owned][:OFFER]
        if t.queue and not t.offer:
            t.offer = t._draw(())
        return t

    @staticmethod
    def merge(a: TrackPicks, b: TrackPicks) -> TrackPicks:
        """Two saves: the one that went farther, with the powers of both."""
        src = a if (a.dist_i + a.smash_i, len(a.owned)) >= (b.dist_i + b.smash_i, len(b.owned)) else b
        out = TrackPicks.from_json(src.save_json())
        for p in [*a.owned, *b.owned]:
            if p not in out.owned:
                out.owned.append(p)
        return out


# ---------------------------------------------------------------------------
# The hooks of a flight on his track (server/range_world.py calls them)
# ---------------------------------------------------------------------------

RUSH_MAX_MPS = 30.0  # Smash Rush adds at most this much in one flight
GROW_PER_BLOCK = 0.25  # Snowball on his track: a smashed block is a quarter of a run's goal
GROW_MAX = 6.0
KABOOM_R_M = 3.6
KABOOM_DEG = 35.0
QUAKE_MIN_MPS = 5.0  # a landing at this speed or more shakes the ground
QUAKE_R0_M = 1.2
QUAKE_R_PER = 0.18  # m of reach for each m/s of the landing
ECHO_SHARE = 0.85  # an echo gives back this share of the piece's throw
HOMING_REACH_M = 18.0
BLAST_PUSH_MPS = 9.0


@dataclass
class Flight:
    """What his track's powers keep in one flight."""

    smashed: int = 0
    rush: float = 0.0
    kaboom: bool = False
    grow: float = 0.0
    events: list[tuple[str, float, float]] = field(default_factory=list)  # (kind, x, y): the page's puffs

    def reset(self) -> None:
        self.smashed = 0
        self.rush = 0.0
        self.kaboom = False
        self.grow = 0.0
        self.events = []


def on_track(w: Any) -> bool:
    """Your Track, out of a run: his track's powers act."""
    return bool(w.on and w.far.on and w.level_row().get("endless") and not w.runmode.active)


def active_ids(w: Any) -> list[str]:
    return w.wallet.progress.tpicks.active() if on_track(w) else []


def placed_keys(w: Any) -> set[str]:
    return {p.key for p in w.wallet.progress.machine.pieces}


def start_flight(w: Any) -> None:
    """At each launch on his track: the factors of his pieces (his powers and his piece pairs)."""
    w.tp_flight.reset()
    mr = w.machine_run
    if not mr.on or not on_track(w):
        return
    ids = active_ids(w)
    fx = w.fx
    mr.boost = piece_boost(ids, {p.key for p in mr.pieces})
    mr.boost_all = float(fx.overdrive)
    mr.pinball = float(fx.pinball)
    mr.echo = int(fx.echo)
    mr.echo_q = []


def lend_kit(w: Any) -> None:
    """The poses and the wings that his track's powers lend (Web Wings, Super Ball, Battering Ram,
    Big Lungs): on his kit while he has them on."""
    if not active_ids(w):
        return
    from . import range_progress as rp

    fx = w.fx
    for k in fx.lend:
        if k in rp.KIT:
            w.kit[rp.KIT[k]["boost"]] = rp.kit_value(k, 1)
    if fx.glide:
        w.kit["range_glide"] = float(max(int(w.kit.get("range_glide", 0.0)), int(fx.glide)))
    w._sync_glide()


def _push(body: Any, dvx: float, dvy: float) -> None:
    body.vel[:, 0] += np.float32(dvx)
    body.vel[:, 1] += np.float32(dvy)


def blast(wk: Any, x: float, y: float, r: float) -> int:
    """A blast at (x, y) in the solver's frame: each block within 0.7 r breaks, the rest are thrown.
    Returns the blocks that broke."""
    from . import wreck as wr

    n = int(wk.n)
    if not wk.on or not wk.live or n == 0 or r <= 0.0:
        return 0
    st = wk.st
    dx = st[:n, wr.X] - np.float32(x)
    dy = st[:n, wr.Y] - np.float32(y)
    d = np.sqrt(dx * dx + dy * dy)
    near = np.nonzero((d < r) & ((wk.fl[:n] & (wr.ALIVE | wr.STATIC)) == wr.ALIVE))[0]
    broke = 0
    for j in near.tolist():
        if not (wk.fl[j] & wr.ALIVE):
            continue  # a burst in this loop took it
        dj = float(d[j])
        fall = 1.0 - dj / r
        ux, uy = (float(dx[j]) / dj, float(dy[j]) / dj) if dj > 1e-4 else (0.0, 1.0)
        st[j, wr.VX] += np.float32(BLAST_PUSH_MPS * fall * ux)
        st[j, wr.VY] += np.float32(BLAST_PUSH_MPS * fall * (uy + 0.4))
        wk.fl[j] |= np.uint32(wr.AWAKE)
        st[j, wr.SLP] = 0.0
        if wk.src[j] == wr.SRC_NONE:
            wk.src[j] = wr.SRC_BOOP
        if dj < 0.7 * r and float(wk.strength[j]) > 0.0 and not wk.debris[j]:
            wk._break(int(j))
            broke += 1
    return broke


def tick(w: Any, tb: Any, body: Any, dt: float) -> None:
    """Once a tick of a flight on his track: Homing's pull, and what each smash does (Smash Rush,
    Kaboom, Snowball)."""
    fx = w.fx
    fl = w.tp_flight
    com, vcom = w._com, w._vcom
    if w.phase != "flight" or w._piston is not None:
        return
    if fx.homing > 0.0 and not w.limp and w.machine_run.on:
        _homing(w, body, dt, fx.homing)
    wk = w.wreck
    if not wk.on or wk.n == 0 or not (fx.rush > 0.0 or fx.kaboom > 0.0 or fx.grow_air > 0.0 or fx.grow_mass > 0.0):
        return
    from . import wreck as wr

    n = int(wk.n)
    broke = int(np.count_nonzero((wk.state[:n] == wr.STATE_BROKE) & (~wk.debris[:n]) & (wk.value[:n] > 0.0)))
    new = broke - fl.smashed
    if new <= 0:
        return
    fl.smashed = broke
    if not w.limp:
        if fx.kaboom > 0.0 and not fl.kaboom:
            # Kaboom: his first smash blows up round him, and the blast throws him on
            fl.kaboom = True
            blast(wk, float(com[0]), float(com[1]), KABOOM_R_M)
            a = math.radians(KABOOM_DEG)
            _push(body, fx.kaboom * math.cos(a), fx.kaboom * math.sin(a))
            fl.events.append(("kaboom", float(com[0]), float(com[1])))
            w.scene_dirty = True
        if fx.rush > 0.0 and fl.rush < RUSH_MAX_MPS:
            dv = min(fx.rush * new, RUSH_MAX_MPS - fl.rush)
            fl.rush += dv
            sp = math.hypot(float(vcom[0]), float(vcom[1]))
            ux, uy = (float(vcom[0]) / sp, float(vcom[1]) / sp) if sp > 1.0 else (1.0, 0.0)
            ux = max(ux, 0.3)  # on along the track, never back
            _push(body, dv * ux, dv * max(uy, 0.0) + 0.15 * dv)
    if fx.grow_air > 0.0 or fx.grow_mass > 0.0:
        g = min(GROW_MAX, broke * GROW_PER_BLOCK)
        if g > fl.grow + 0.24:
            fl.grow = g
            w._set_fx(tb)
            b2 = getattr(body, "b2", None)
            if b2 is not None:
                b2.air_goal = float(w.fx.air)
                b2.air_rate = 6.0


def _homing(w: Any, body: Any, dt: float, pull: float) -> None:
    """Homing: a pull toward the next piece of his machine ahead (a breakable too)."""
    mr = w.machine_run
    far = w.far
    d = far.dist(float(w._com[0]))
    h = far.height(float(w._com[1]))
    best = None
    for p in mr.pieces:
        if p.pid in mr.spent or p.key in ("fan", "deck"):
            continue
        if p.x <= d + 0.8 or p.x - d > HOMING_REACH_M:
            continue
        if best is None or p.x < best.x:
            best = p
    if best is None:
        return
    where = mc.PIECES[best.key]["where"]
    th = best.h + (0.7 if where == "ground" else 0.0)
    dx, dh = best.x - d, th - h
    dist = math.hypot(dx, dh)
    if dist < 0.3:
        return
    a = pull * min(1.0, dist / 2.0)  # soft near it: the piece takes him
    _push(body, a * dx / dist * dt, a * dh / dist * dt)


def landing(w: Any, body: Any, speed: float) -> None:
    """A landing of a flight on his track: Echo throws him again as his last piece did, and Quake
    breaks the blocks round him."""
    fx = w.fx
    mr = w.machine_run
    if w.limp:
        return
    if mr.echo_q:
        vx, vy = mr.echo_q.pop(0)
        sp = math.hypot(vx, vy)
        if sp > 3.0:
            ux, uy = vx / sp, vy / sp
            along = float(w._vcom[0]) * ux + float(w._vcom[1]) * uy
            dv = max(0.0, ECHO_SHARE * sp - along)
            if dv > 0.0:
                _push(body, dv * ux, dv * uy)
                w.tp_flight.events.append(("echo", float(w._com[0]), float(w._com[1])))
                w.scene_dirty = True
    if fx.quake > 0.0 and speed >= QUAKE_MIN_MPS and w.wreck.on:
        r = fx.quake * (QUAKE_R0_M + QUAKE_R_PER * speed)
        if blast(w.wreck, float(w._com[0]), float(w._com[1]) - 0.3, r) > 0:
            w.tp_flight.events.append(("quake", float(w._com[0]), float(w._com[1])))
            w.scene_dirty = True


def finish(w: Any, dist_m: float, wrep: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A launch on his track ended: the marks that it passed give picks."""
    smash = float(wrep.get("pay", 0.0)) if isinstance(wrep, dict) else 0.0
    return w.wallet.progress.tpicks.earn(dist_m, smash, placed_keys(w))


def command(w: Any, tb: Any, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
    """range_run op "tpick" (id: a power of the offer) or "ttoggle" (id: an owned power)."""
    tp = w.wallet.progress.tpicks
    if w.phase == "flight":
        return False, "range", {"flight": True}, False
    pid = args.get("id")
    ok = tp.pick(pid, placed_keys(w)) if args.get("op") == "tpick" else tp.toggle(pid)
    if not ok:
        return False, "range", {}, False
    w._set_fx(tb)
    w.sync_kit()
    w.scene_dirty = True
    return True, None, {"tpicks": tp.to_json(placed_keys(w))}, False


def flight_json(w: Any) -> list[list[Any]]:
    """The power puffs of this flight (Kaboom, Echo, Quake) for the page: [kind, true x, true y]."""
    fx0, fy0 = (w.far.x0, w.far.y0) if w.far.on else (0.0, 0.0)
    return [[k, round(x + fx0, 2), round(y + fy0, 2)] for k, x, y in w.tp_flight.events[-12:]]
