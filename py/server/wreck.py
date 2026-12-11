"""The wrecking courses' world: breakable blocks, their chains, and the pay for what broke.

``WreckWorld`` holds the blocks of one course (server/wreck_pieces.py builds them from pieces),
steps them on the compiled block world (wreckcore/, server/wreck_core.py), lets Boop's soft body
hit them, breaks the blocks whose load passes their strength, bursts the barrels, and keeps the
facts of the run: what broke, what fell, and the chains.

A chain: each block keeps a link number. Boop's own hit gives link 0. A block that a moving block
of another structure hits, wakes or loads takes the link of that block plus one (a block of the
same structure takes the same link). A wrecked block pays its value times (1 + link): a tower that
falls on a glass house pays the house twice, and the barrels that the glass sets off three times.

Pure simulation: no I/O, no clock, no randomness. The page and the desktop server run the same
code; the scatter of the fragments comes from each block's index.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from . import wreck_core
from . import wreck_pieces as wp
from .protocol import ExtensionSection

EXT_WRECK = 0x0111  # Protocol v1 additive SNAPSHOT extension (docs/PROTOCOL.md section 10)

# The block state (wreckcore/src/lib.rs): 16 floats a block.
BS = 16
X, Y, C, S, VX, VY, W, HX, HY, IM, II, FR, RE, SLP, JACC, JSTEP = range(16)
ALIVE, AWAKE, STATIC, NOBOOP, NOSELF = 1, 2, 4, 16, 32
SRC_NONE = 0xFFFFFFFF
SRC_BOOP = 0xFFFFFFFE

N_MAX = 900
C_MAX = 6000
H_CAP = 16384
R_MAX = 48
CU, CF, RF, RU = 3, 12, 8, 2

ITERS = 8
SLEEP_S = 0.45
TAU_S = 1.0 / 30.0  # a load is an impulse over this time: the same measure as a barrier's (range_pieces)
FELL_M = 0.35  # a block that moved this far, or turned FELL_TURN, fell
FELL_TURN = math.radians(35.0)
LINK_MAX = 4
# A block that a chain broke pays CHAIN_GAIN more for each link (at most CHAIN_MAX links): a chain
# pays more than its parts, and a long chain does not run away with the economy
CHAIN_GAIN = 0.5
CHAIN_MAX = 3
COMBO_GAIN = 0.15  # each structure past the first that Boop hits himself adds this share of the wreck's pay
COMBO_MAX = 0.45
DEBRIS_MAX = 420  # more fragments than this: a break makes fewer
ROPE_LOAD_N = 900.0  # a rope snaps over this load
WAKE_V = 0.5  # m/s: Boop wakes a sleeping block over this closing speed
BOOP_E = 0.15
BOOP_MU = 0.5
KICK_LATER = 0.3  # a structure with a kick (his track's barrels): each burst after its first gives this share
KILL_DROP_M = 30.0  # a block that fell this far under the floor (off its end) goes
WRECK_PARTY_BASE = 0x2000  # the contact party of block i is plane_party(WRECK_PARTY_BASE + i)

STATE_WHOLE, STATE_FELL, STATE_BROKE = 0, 1, 2
EV_BREAK, EV_BURST, EV_SNAP, EV_FELL = 1, 2, 3, 4

_REC = np.dtype([("id", "<u2"), ("mat", "u1"), ("fl", "u1"), ("x", "<f4"), ("y", "<f4"), ("a", "<f4"), ("hx", "<f4"), ("hy", "<f4")])
_ROPE = np.dtype([("ax", "<f4"), ("ay", "<f4"), ("bx", "<f4"), ("by", "<f4")])
_EV = np.dtype([("k", "u1"), ("mat", "u1"), ("link", "u1"), ("pad", "u1"), ("x", "<f4"), ("y", "<f4"), ("m", "<f4")])
_HDR = np.dtype([("n", "<u2"), ("nr", "<u2"), ("ne", "<u2"), ("epoch", "<u2")])
REC_FLAG_AWAKE, REC_FLAG_DEBRIS, REC_FLAG_FIXED, REC_FLAG_HIT, REC_FLAG_BACK = 1, 2, 4, 8, 16
REC_FLAG_WORLD, REC_FLAG_DEEP = 32, 64  # a block of the world along his track; a house's shell (drawn deep)
# The look of a block (Python only): of the world along his track, a house's shell, not drawn
LOOK_WORLD, LOOK_DEEP, LOOK_HIDE = 1, 2, 4
# A structure of the world that comes down: its fixed blocks fall, weaker than whole ones
RELEASE_WEAKEN = 0.35
# Fewer free places than this: the blocks of dropped structures and the dead fragments go
COMPACT_FREE = 260

MAT_NAMES = list(wp.MATERIALS)


def _hash01(i: int, k: int) -> float:
    """A fixed value in [0, 1) for block i and draw k (the scatter of the fragments)."""
    h = (i * 0x9E3779B1 + k * 0x85EBCA77 + 0x27D4EB2F) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x2C1B3C6D) & 0xFFFFFFFF
    h ^= h >> 12
    return (h & 0xFFFFFF) / float(0x1000000)


class WreckWorld:
    """The blocks of one wrecking course."""

    def __init__(self) -> None:
        self.st = np.zeros((N_MAX, BS), dtype=np.float32)
        self.fl = np.zeros(N_MAX, dtype=np.uint32)
        self.src = np.full(N_MAX, SRC_NONE, dtype=np.uint32)
        self.cu = np.zeros((C_MAX, CU), dtype=np.uint32)
        self.cf = np.zeros((C_MAX, CF), dtype=np.float32)
        self.nu = np.zeros((C_MAX, CU), dtype=np.uint32)
        self.nf = np.zeros((C_MAX, CF), dtype=np.float32)
        self.ncache = np.zeros(1, dtype=np.uint32)
        self.ht = np.zeros(H_CAP, dtype=np.uint32)
        self.ord = np.zeros(N_MAX, dtype=np.uint32)
        self.ab = np.zeros(4 * N_MAX, dtype=np.float32)
        self.par = np.zeros(N_MAX, dtype=np.uint32)
        self.isl = np.zeros(N_MAX, dtype=np.float32)
        self.rf = np.zeros((R_MAX, RF), dtype=np.float32)
        self.ru = np.zeros((R_MAX, RU), dtype=np.uint32)
        self.bout = np.zeros(4 * N_MAX + 2, dtype=np.float32)
        # per block (Python only)
        self.mat = np.zeros(N_MAX, dtype=np.int16)
        self.struct = np.full(N_MAX, -1, dtype=np.int16)
        self.strength = np.zeros(N_MAX, dtype=np.float32)  # N (0: never breaks)
        self.value = np.zeros(N_MAX, dtype=np.float32)  # $ units (0: pays nothing)
        self.link = np.full(N_MAX, -1, dtype=np.int16)
        self.cause = np.full(N_MAX, -1, dtype=np.int16)  # the structure that set it off
        self.state = np.zeros(N_MAX, dtype=np.uint8)
        self.debris = np.zeros(N_MAX, dtype=bool)
        self.hit = np.zeros(N_MAX, dtype=bool)  # Boop touched it in this run
        self.start = np.zeros((N_MAX, 4), dtype=np.float32)  # x, y, c, s at the build
        self.look = np.zeros(N_MAX, dtype=np.uint8)  # LOOK_* (the world along his track)
        self.sup = np.full(N_MAX, -1, dtype=np.int16)  # the support of a set piece that it is part of
        self.rel = np.zeros(N_MAX, dtype=bool)  # fixed until its structure comes down
        self.base_until = 0  # the blocks of the built pieces end here; the world's structures come after
        self.n = 0
        self.nr = 0
        self.epoch = 0
        self.on = False
        self.live = False
        self.pieces: list[dict[str, Any]] = []
        self.structs: list[dict[str, Any]] = []
        self.events: list[tuple[int, int, int, float, float, float]] = []
        self.bursts: list[tuple[float, float, float, float]] = []  # (x, y, strength 0..1, kick) of this tick for Boop's push
        self._origin = (0.0, 0.0)
        self._statics: list[tuple[float, float, float, float, float]] = []
        self._floor_y = 0.0
        self._floor: tuple[float, float] | None = None  # the floor's span (rig x), or the yards' floor
        self._slabs: list[tuple[float, ...]] = []  # fixed slabs (rig x, y, hx, hy): his platforms
        # The true place of the solver's origin (his track's moving origin, server/range_far.py): the
        # blocks are in the solver's frame, the scene and the report give true places
        self.frame = (0.0, 0.0)
        self.last_break_t = -1.0e9
        self.t = 0.0
        self.boop_structs: set[int] = set()
        self._vm32: np.ndarray | None = None
        self._vm_src: Any = None
        self.static_until = 0
        self.keep_on = False  # on with no piece: the world along his track puts its structures in it

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def clear(self) -> None:
        """No blocks (the pieces stay: ``reset`` builds them again)."""
        self.on = False
        self.n = 0
        self.nr = 0
        self.structs = []
        self.events.clear()
        self.bursts.clear()
        self.fl[:] = 0
        self.ncache[0] = 0
        self.base_until = 0
        self.epoch = (self.epoch + 1) & 0xFFFF

    def build(self, pieces: list[dict[str, Any]], ox: float, oy: float, statics: list[dict[str, Any]] | None = None,
              floor: tuple[float, float] | None = None, slabs: list[tuple[float, float, float, float]] | None = None,
              frame: tuple[float, float] = (0.0, 0.0)) -> None:
        """The blocks of ``pieces`` (wreck_pieces rows, rig coordinates), at the rig origin (ox, oy).
        ``statics``: the rig's solid pieces (seg rows) that the blocks lean on and fall against.
        ``floor``: the floor's span (rig x0, x1) (None: the yards' floor). ``slabs``: fixed slabs (rig
        x, y, hx, hy) that Boop passes (his platforms meet him on their own). ``frame``: the true
        place of the solver's origin."""
        self.pieces = [dict(p) for p in pieces]
        self._origin = (float(ox), float(oy))
        self._floor = (float(floor[0]), float(floor[1])) if floor else None
        self._slabs = [tuple(float(v) for v in sl) for sl in (slabs or [])]  # (x, y, hx, hy) or with an angle
        self.frame = (float(frame[0]), float(frame[1]))
        self._statics = []
        for row in statics or []:
            if row.get("kind") not in ("plank", "foam", "barrier", "target"):
                continue
            pos = row.get("pos", [0.0, 0.0])
            ang = float(row.get("angle", 0.0))
            half = 0.5 * float(row.get("length", 0.0))
            th = 0.5 * max(0.1, float((row.get("params") or {}).get("w", 0.1)))
            self._statics.append((float(pos[0]), float(pos[1]), ang, half, th))
        self.reset()

    def reset(self) -> None:
        """The course whole again (a new run)."""
        self.clear()
        ox, oy = self._origin
        self._floor_y = oy
        self.core = wreck_core.core()
        self.live = self.core is not None
        if not self.pieces and not self._slabs and not self.keep_on:
            return  # (his track's contraption parts alone also turn the world on: a weight falls in it)
        self.on = True
        self.t = 0.0
        self.last_break_t = -1.0e9
        self.boop_structs = set()
        # 0: the floor, then the rig's solid pieces and the slabs
        if self._floor is None:
            self._add(-1, "steel", ox + 200.0, oy - 0.5, 400.0, 0.5, 0.0, fixed=True, value=0.0)
        else:
            fx0, fx1 = self._floor
            self._add(-1, "steel", ox + 0.5 * (fx0 + fx1), oy - 0.5, 0.5 * (fx1 - fx0), 0.5, 0.0, fixed=True, value=0.0)
        for (px, py, ang, half, th) in self._statics:
            self._add(-1, "steel", ox + px, oy + py, half, th, ang, fixed=True, value=0.0)
        for sl in self._slabs:
            sx, sy, shx, shy = sl[:4]
            k = self._add(-1, "steel", ox + sx, oy + sy, shx, shy, sl[4] if len(sl) > 4 else 0.0, fixed=True, value=0.0)
            if k >= 0:
                self.fl[k] |= NOBOOP
        self.static_until = self.n
        for si, p in enumerate(self.pieces):
            self._add_piece(si, p, ox, oy)
        self.base_until = self.n
        self.events.clear()

    def _add_piece(self, si: int, p: dict[str, Any], ox: float, oy: float) -> dict[str, Any]:
        """The blocks and ropes of one piece, and its row in ``structs``."""
        built = wp.build_piece(p)
        first = self.n
        value = 0.0
        world = bool(p.get("world"))
        for bl in built["blocks"]:
            mat = bl["mat"]
            spec = wp.MATERIALS[mat]
            v = 0.0 if bl.get("fixed") else float(spec["value"])
            i = self._add(si, mat, ox + bl["x"], oy + bl["y"], bl["hx"], bl["hy"], bl["ang"], fixed=bool(bl.get("fixed")),
                          value=v, tough=float(bl.get("tough", 1.0)))
            if i < 0:
                continue
            if bl.get("back") or bl.get("noboop"):
                self.fl[i] |= NOBOOP  # behind the lane: Boop passes it, the page draws it at the back
            if world:
                self.look[i] = LOOK_WORLD | (LOOK_DEEP if bl.get("deep") else 0) | (LOOK_HIDE if bl.get("hide") else 0)
                self.sup[i] = int(bl.get("sup", -1))
                self.rel[i] = bool(bl.get("rel"))
            value += v
        for rp in built["ropes"]:
            if self.nr >= R_MAX:
                break
            k = self.nr
            self.rf[k] = (ox + rp["ax"], oy + rp["ay"], rp["lx"], rp["ly"], rp["len"], 0.0, 0.0, 0.0)
            self.ru[k] = (first + rp["block"], 1)
            self.nr += 1
        row = {
            "i": si, "kind": built["kind"], "name": built["name"], "x0": ox + built["x0"], "x1": ox + built["x1"],
            "y1": oy + built["y1"], "first": first, "end": self.n, "value": round(value, 3),
            "kick": float(p.get("kick", 0.0) or 0.0), "bursts": 0, "world": str(p.get("wid", "")) if world else "",
            "dropped": False,
        }
        self.structs.append(row)
        return row

    # ------------------------------------------------------------------
    # The world along his track (server/range_smash.py): structures that come and go with him
    # ------------------------------------------------------------------

    def add_piece(self, p: dict[str, Any]) -> int:
        """One more structure now, in track coordinates (x from the launcher's place, y over the
        floor): the world's house or set piece that he comes near. Returns its index, or -1 when
        there is no room. Its blocks stand asleep, as the page drew them."""
        if not self.on:
            return -1
        if N_MAX - self.n < COMPACT_FREE:
            self.compact()
        built = wp.build_piece(p)
        if self.n + len(built["blocks"]) + 8 > N_MAX:
            return -1
        si = len(self.structs)
        ox, oy = self._origin
        self._add_piece(si, p, ox, oy)
        return si

    def struct_blocks(self, si: int, debris: bool = False) -> np.ndarray:
        n = self.n
        m = self.struct[:n] == si
        if not debris:
            m &= ~self.debris[:n]
        return np.nonzero(m)[0]

    def drop(self, si: int) -> None:
        """A structure goes: he passed it and it stands whole (the page draws it again)."""
        if not (0 <= si < len(self.structs)):
            return
        idx = self.struct_blocks(si, debris=True)
        self.fl[idx] &= ~np.uint32(ALIVE)
        self.value[idx] = 0.0
        for k in range(self.nr):
            if int(self.ru[k, 0]) in set(idx.tolist()):
                self.ru[k, 1] = 0
        self.structs[si]["dropped"] = True
        self.structs[si]["value"] = 0.0

    def drop_world(self) -> None:
        """All the world's structures go (a new launch)."""
        for si, s in enumerate(self.structs):
            if s.get("world") and not s.get("dropped"):
                self.drop(si)
        if self.n > self.base_until:
            self.compact()

    def kill_hidden(self, si: int) -> None:
        """The hidden fixed slab of a structure goes (a water tower's roof: its house came down)."""
        idx = self.struct_blocks(si)
        idx = idx[((self.look[idx] & LOOK_HIDE) != 0) & ((self.fl[idx] & STATIC) != 0)]
        self.fl[idx] &= ~np.uint32(ALIVE)

    def touched(self, si: int) -> bool:
        """Something of the structure moved, broke or met Boop."""
        idx = self.struct_blocks(si, debris=True)
        if len(idx) == 0:
            return False
        return bool(np.any(self.hit[idx]) or np.any(self.state[idx] != STATE_WHOLE) or np.any(self.debris[idx]))

    def wrecked_share(self, si: int) -> float:
        """The share of the structure's breakable value that broke or fell (its fixed shell is not counted)."""
        idx = self.struct_blocks(si)
        idx = idx[(self.value[idx] > 0.0) & ~self.rel[idx]]
        tot = float(self.value[idx].sum())
        if tot <= 0.0:
            return 0.0
        w = np.where(self.state[idx] == STATE_BROKE, 1.0, np.where(self.state[idx] == STATE_FELL, wp.FELL_SHARE, 0.0))
        return float((self.value[idx] * w).sum()) / tot

    def supports_gone(self, si: int) -> set[int]:
        """The supports of a set piece that broke or fell."""
        idx = self.struct_blocks(si)
        idx = idx[self.sup[idx] >= 0]
        return {int(k) for k in self.sup[idx[self.state[idx] != STATE_WHOLE]].tolist()}

    def release(self, si: int, push: Any = None, link: int = 1) -> int:
        """The structure comes down: its fixed blocks (``rel``) fall, weaker than whole blocks, and
        pay as any block. ``push(x, y)`` gives each one its first (vx, vy, w). Returns the count."""
        n = self.n
        idx = np.nonzero((self.struct[:n] == si) & self.rel[:n] & ((self.fl[:n] & ALIVE) != 0))[0]
        st = self.st
        for i in idx.tolist():
            mat = MAT_NAMES[int(self.mat[i])]
            spec = wp.MATERIALS[mat]
            hx, hy = float(st[i, HX]), float(st[i, HY])
            m = wp.block_mass(mat, hx, hy)
            st[i, IM] = 1.0 / max(1e-3, m)
            st[i, II] = 1.0 / max(1e-6, m * (4.0 * hx * hx + 4.0 * hy * hy) / 12.0)
            st[i, SLP] = 0.0
            self.fl[i] = (self.fl[i] & ~np.uint32(STATIC | NOBOOP)) | np.uint32(AWAKE)
            self.look[i] &= np.uint8(~LOOK_HIDE & 0xFF)
            self.value[i] = float(spec["value"])
            self.strength[i] = float(spec["strength"]) * RELEASE_WEAKEN
            self.link[i] = max(int(self.link[i]), int(link))
            self.cause[i] = -1
            self.rel[i] = False
            self.start[i] = (st[i, X], st[i, Y], st[i, C], st[i, S])
            if push is not None:
                vx, vy, w = push(float(st[i, X]), float(st[i, Y]))
                st[i, VX], st[i, VY], st[i, W] = vx, vy, w
        self.ncache[0] = 0  # (the warm start held contacts of fixed blocks)
        self.last_break_t = self.t
        return len(idx)

    def compact(self) -> None:
        """Make room: the blocks of the dropped structures and the dead fragments go. The pieces of
        his track (before ``base_until``) keep their places."""
        n = self.n
        b0 = self.base_until
        if n <= b0:
            return
        alive = (self.fl[:n] & ALIVE) != 0
        gone = self.debris[:n] & ~alive
        for si, srow in enumerate(self.structs):
            if srow.get("dropped"):
                gone |= self.struct[:n] == si
        keep = np.ones(n, dtype=bool)
        keep[b0:] = ~gone[b0:]
        if keep.all():
            return
        new_of = np.full(n, -1, dtype=np.int64)
        m = int(keep.sum())
        new_of[keep] = np.arange(m)
        for arr in (self.st, self.fl, self.src, self.mat, self.struct, self.strength, self.value, self.link, self.cause,
                    self.state, self.debris, self.hit, self.start, self.look, self.sup, self.rel):
            arr[:m] = arr[:n][keep]
        src = self.src[:m].astype(np.int64)
        special = (src == SRC_NONE) | (src == SRC_BOOP)
        mapped = np.where((~special) & (src < n), new_of[np.clip(src, 0, n - 1)], -1)
        self.src[:m] = np.where(special, src, np.where(mapped >= 0, mapped, SRC_NONE)).astype(np.uint32)
        for k in range(self.nr):
            ni = int(new_of[int(self.ru[k, 0])]) if int(self.ru[k, 0]) < n else -1
            if ni < 0:
                self.ru[k] = (0, 0)
            else:
                self.ru[k, 0] = ni
        self.fl[m:n] = 0
        self.n = m
        self.ncache[0] = 0
        self.epoch = (self.epoch + 1) & 0xFFFF

    def _add(self, si: int, mat: str, x: float, y: float, hx: float, hy: float, ang: float, fixed: bool = False,
             value: float = 0.0, tough: float = 1.0, debris: bool = False) -> int:
        if self.n >= N_MAX:
            return -1
        i = self.n
        self.n += 1
        spec = wp.MATERIALS[mat]
        m = wp.block_mass(mat, hx, hy)
        inertia = m * (4.0 * hx * hx + 4.0 * hy * hy) / 12.0
        c, s = math.cos(ang), math.sin(ang)
        st = self.st[i]
        st[:] = 0.0
        st[X], st[Y], st[C], st[S] = x, y, c, s
        st[HX], st[HY] = hx, hy
        if fixed:
            st[IM] = 0.0
            st[II] = 0.0
        else:
            st[IM] = 1.0 / max(1e-3, m)
            st[II] = 1.0 / max(1e-6, inertia)
        st[FR] = float(spec["fric"])
        st[RE] = float(spec["rest"])
        f = ALIVE | (STATIC if fixed else 0)
        if debris:
            f |= NOSELF | AWAKE
        self.fl[i] = f
        self.src[i] = SRC_NONE
        self.mat[i] = wp.MAT_IDS[mat]
        self.struct[i] = si
        self.strength[i] = 0.0 if (fixed or debris) else float(spec["strength"]) * float(tough)
        self.value[i] = 0.0 if debris else float(value)
        self.link[i] = -1
        self.cause[i] = -1
        self.state[i] = STATE_WHOLE
        self.debris[i] = debris
        self.hit[i] = False
        self.start[i] = (x, y, c, s)
        self.look[i] = 0
        self.sup[i] = -1
        self.rel[i] = False
        return i

    # ------------------------------------------------------------------
    # Step
    # ------------------------------------------------------------------

    def step(self, dt: float, grav: np.ndarray) -> None:
        """One substep of the blocks (after Boop's)."""
        if not self.on or not self.live or self.n == 0 or dt <= 0.0:
            return
        core = self.core
        a = wreck_core.addr
        decay = math.exp(-dt / TAU_S)
        core.f["wk_step"](
            a(self.st), a(self.fl), a(self.src), self.n,
            a(self.cu), a(self.cf), a(self.ncache), C_MAX,
            a(self.nu), a(self.nf), a(self.ht), H_CAP,
            a(self.ord), a(self.ab), a(self.par), a(self.isl),
            a(self.rf), a(self.ru), self.nr,
            float(dt), float(grav[0]), float(grav[1]), ITERS, float(decay), SLEEP_S,
        )
        self.t += dt
        self._links()
        self._breaks()

    def _links(self) -> None:
        """Each block that something set moving takes its link (see the module's words)."""
        n = self.n
        fl = self.fl[:n]
        cand = np.nonzero((self.link[:n] < 0) & ((fl & (ALIVE | AWAKE | STATIC)) == (ALIVE | AWAKE)) & (self.src[:n] != SRC_NONE))[0]
        if len(cand) == 0:
            return
        for j in cand.tolist():
            s = int(self.src[j])
            if s == SRC_BOOP:
                self.link[j] = 0
                self.cause[j] = -1
            elif s < n and self.link[s] >= 0:
                cross = self.struct[s] >= 0 and self.struct[j] >= 0 and self.struct[s] != self.struct[j]
                self.link[j] = min(LINK_MAX, int(self.link[s]) + (1 if cross else 0))
                self.cause[j] = int(self.struct[s]) if cross else int(self.cause[s])

    def _breaks(self) -> None:
        n = self.n
        over = np.nonzero(((self.fl[:n] & ALIVE) != 0) & (self.strength[:n] > 0.0) & (self.st[:n, JACC] > self.strength[:n] * TAU_S))[0]
        for i in over.tolist():
            if self.fl[i] & ALIVE:
                self._break(int(i))

    def _break(self, i: int) -> None:
        st = self.st[i]
        mat = MAT_NAMES[int(self.mat[i])]
        spec = wp.MATERIALS[mat]
        self.fl[i] &= ~np.uint32(ALIVE)
        if self.link[i] < 0:
            s = int(self.src[i])
            self.link[i] = 0 if s == SRC_BOOP or s >= self.n else max(0, int(self.link[s]))
        if self.state[i] != STATE_BROKE and not self.debris[i]:
            self.state[i] = STATE_BROKE
        self.last_break_t = self.t
        x, y, c, s, vx, vy, w, hx, hy = (float(st[k]) for k in (X, Y, C, S, VX, VY, W, HX, HY))
        load = float(st[JACC]) / TAU_S
        self.events.append((EV_BURST if spec["style"] == "burst" else EV_BREAK, int(self.mat[i]), int(max(0, self.link[i])), x, y, load))
        # the ropes of a broken block go
        for k in range(self.nr):
            if int(self.ru[k, 0]) == i:
                self.ru[k, 1] = 0
        self._wake_near(i, 0.06)
        # fragments
        free = DEBRIS_MAX - int(np.count_nonzero(self.debris[: self.n] & ((self.fl[: self.n] & ALIVE) != 0)))
        style = spec["style"]
        pieces: list[tuple[float, float, float, float]] = []  # local cx, cy, hx, hy
        if style == "shatter":
            nx_, ny_ = (2, 2) if hx > 0.08 and hy > 0.08 else ((1, 3) if hy > hx else (3, 1))
            for a_ in range(nx_):
                for b_ in range(ny_):
                    pieces.append(((a_ + 0.5) / nx_ * 2 * hx - hx, (b_ + 0.5) / ny_ * 2 * hy - hy, 0.42 * hx / nx_ * 2, 0.42 * hy / ny_ * 2))
        elif style in ("crumble", "boards"):
            if style == "boards":
                pieces = [(-0.5 * hx, 0.0, 0.45 * hx, 0.12 * hy), (0.5 * hx, 0.0, 0.45 * hx, 0.12 * hy),
                          (0.0, -0.5 * hy, 0.12 * hx, 0.45 * hy), (0.0, 0.5 * hy, 0.12 * hx, 0.45 * hy)]
            elif hx >= hy:
                pieces = [(-0.5 * hx, 0.0, 0.48 * hx, 0.96 * hy), (0.5 * hx, 0.0, 0.48 * hx, 0.96 * hy)]
            else:
                pieces = [(0.0, -0.5 * hy, 0.96 * hx, 0.48 * hy), (0.0, 0.5 * hy, 0.96 * hx, 0.48 * hy)]
        elif style == "splinter":
            if hy >= hx:
                pieces = [(-0.5 * hx, 0.0, 0.42 * hx, 0.95 * hy), (0.5 * hx, 0.0, 0.42 * hx, 0.95 * hy)]
            else:
                pieces = [(0.0, -0.5 * hy, 0.95 * hx, 0.42 * hy), (0.0, 0.5 * hy, 0.95 * hx, 0.42 * hy)]
        elif style == "burst":
            pieces = [(-0.6 * hx, 0.0, 0.1, 0.8 * hy), (0.6 * hx, 0.0, 0.1, 0.8 * hy), (0.0, 0.7 * hy, 0.8 * hx, 0.08)]
        pieces = pieces[: max(0, free)]
        kick = 1.2 if style == "shatter" else (2.6 if style == "burst" else 0.6)
        for k, (lx, ly, phx, phy) in enumerate(pieces):
            px = x + c * lx - s * ly
            py = y + s * lx + c * ly
            j = self._add(int(self.struct[i]), mat, px, py, max(0.015, phx), max(0.015, phy), math.atan2(s, c), value=0.0, debris=True)
            if j < 0:
                break
            ang = 2.0 * math.pi * _hash01(i, k)
            spd = kick * (0.4 + 0.6 * _hash01(i, k + 7))
            rx, ry = px - x, py - y
            self.st[j, VX] = vx - w * ry + spd * math.cos(ang)
            self.st[j, VY] = vy + w * rx + spd * abs(math.sin(ang)) * 0.8
            self.st[j, W] = w + (6.0 * (_hash01(i, k + 13) - 0.5) if style == "shatter" else 2.0 * (_hash01(i, k + 13) - 0.5))
            self.link[j] = self.link[i]
            self.cause[j] = self.cause[i]
            self.src[j] = i
        if style == "burst":
            self._burst(i, x, y)

    def _burst(self, i: int, x: float, y: float) -> None:
        """A barrel's burst: a push and a load on each block near it, and a push on Boop."""
        n = self.n
        dx = self.st[:n, X] - x
        dy = self.st[:n, Y] - y
        d = np.sqrt(dx * dx + dy * dy)
        near = np.nonzero((d < wp.BURST_R_M) & ((self.fl[:n] & (ALIVE | STATIC)) == ALIVE) & (np.arange(n) != i))[0]
        for j in near.tolist():
            dj = float(d[j])
            fall = 1.0 - dj / wp.BURST_R_M
            if dj > 1e-4:
                ux, uy = float(dx[j]) / dj, float(dy[j]) / dj
            else:
                ux, uy = 0.0, 1.0
            uy = uy + 0.35  # the burst throws up a little
            jj = wp.BURST_J * fall
            im = float(self.st[j, IM])
            self.st[j, VX] += jj * ux * im
            self.st[j, VY] += jj * uy * im
            self.st[j, JACC] += wp.BURST_LOAD_N * TAU_S * fall * (1.0 if not self.debris[j] else 0.0)
            self.fl[j] |= np.uint32(AWAKE)
            self.st[j, SLP] = 0.0
            if self.link[j] < 0 or (self.struct[j] != self.struct[i] and self.link[j] > self.link[i] + 1):
                cross = self.struct[j] != self.struct[i]
                self.link[j] = min(LINK_MAX, int(self.link[i]) + (1 if cross else 0))
                self.cause[j] = int(self.struct[i]) if cross else int(self.cause[i])
        # (x, y, strength, kick): a structure with a kick (his track's barrels) throws him on with
        # its first burst, and less with each later one. kick 0: the push away from the barrel.
        si = int(self.struct[i])
        s = self.structs[si] if 0 <= si < len(self.structs) else None
        if s is not None and s["kick"] > 0.0:
            self.bursts.append((x, y, 1.0 if s["bursts"] == 0 else KICK_LATER, s["kick"]))
            s["bursts"] += 1
        else:
            self.bursts.append((x, y, 1.0, 0.0))

    def _wake_near(self, i: int, margin: float) -> None:
        """Wake the blocks round block i (it broke or it went): a block that it held falls."""
        n = self.n
        st = self.st
        r = math.hypot(float(st[i, HX]), float(st[i, HY])) + margin
        x, y = float(st[i, X]), float(st[i, Y])
        rr = np.sqrt(st[:n, HX] ** 2 + st[:n, HY] ** 2) + r
        near = np.nonzero((np.abs(st[:n, X] - x) < rr) & (np.abs(st[:n, Y] - y) < rr) & ((self.fl[:n] & (ALIVE | STATIC | AWAKE)) == ALIVE))[0]
        if len(near):
            self.fl[near] |= np.uint32(AWAKE)
            st[near, SLP] = 0.0
            for j in near.tolist():
                if self.src[j] == SRC_NONE:
                    self.src[j] = i

    # ------------------------------------------------------------------
    # Boop
    # ------------------------------------------------------------------

    def collide_boop(self, tb: Any, body: Any, asset: Any, pos: np.ndarray, vel: np.ndarray, dt: float,
                     impact_acc: Any, gain: float, party: Any, plane_party: Any) -> tuple[int, bool]:
        """Boop's vertices against the blocks (one substep split). Returns (contacts, support)."""
        if not self.on or not self.live or self.n == 0:
            return 0, False
        if self._vm_src is not asset.vert_mass:
            self._vm32 = np.ascontiguousarray(asset.vert_mass, dtype=np.float32)
            self._vm_src = asset.vert_mass
        hurt = body.hurt
        alive = None
        if hurt is not None and hurt.detached_parts:
            alive = np.ascontiguousarray(hurt.alive_mask, dtype=np.uint8)
        a = wreck_core.addr
        n = self.n
        cnt = int(self.core.f["wk_boop"](
            a(pos), a(vel), a(self._vm32), 0 if alive is None else a(alive), int(pos.shape[0]),
            a(self.st), a(self.fl), a(self.src), n,
            BOOP_E, BOOP_MU, WAKE_V, float(gain), a(self.bout),
        ))
        if cnt == 0:
            return 0, False
        out = self.bout
        jb = out[: 4 * n].reshape(n, 4)
        hit = np.nonzero(jb[:, 0] > 1e-4)[0]
        soft_p = party
        for i in hit.tolist():
            j = float(jb[i, 0])
            px = float(jb[i, 1]) / j
            py = float(jb[i, 2]) / j
            self.hit[i] = True
            si = int(self.struct[i])
            if si >= 0 and j > 0.3:
                self.boop_structs.add(si)
            nrm = np.array([px - float(self.st[i, X]), py - float(self.st[i, Y]), 0.0], dtype=np.float32)
            nn = float(np.linalg.norm(nrm))
            nrm = nrm / nn if nn > 1e-6 else np.array([-1.0, 0.0, 0.0], dtype=np.float32)
            v_close = j / max(1e-3, float(jb[i, 3]) * 0.002)
            tb._add_impact(
                impact_acc, soft_p, plane_party(WRECK_PARTY_BASE + (i & 0x1FFF)), body.body_id, j,
                np.array([px, py, 0.0], dtype=np.float32), nrm, min(40.0, v_close), False, peak_force=j / max(1e-5, dt),
            )
        sup = float(out[4 * n])
        if sup > -1.0e8:
            body.support_y = max(float(body.support_y), sup)
            return cnt, True
        return cnt, False

    # ------------------------------------------------------------------
    # Tick
    # ------------------------------------------------------------------

    def tick(self) -> None:
        """Once a tick: blocks that fell, ropes that snapped, and blocks that fell off the floor's end."""
        if not self.on or self.n == 0:
            return
        n = self.n
        gone = np.nonzero(((self.fl[:n] & (ALIVE | STATIC)) == ALIVE) & (self.st[:n, Y] < self._floor_y - KILL_DROP_M))[0]
        if len(gone):
            self.fl[gone] &= ~np.uint32(ALIVE)
        orig = np.nonzero((~self.debris[:n]) & (self.state[:n] == STATE_WHOLE) & ((self.fl[:n] & (ALIVE | STATIC)) == ALIVE)
                          & (self.value[:n] > 0.0))[0]
        if len(orig):
            st = self.st
            d = np.hypot(st[orig, X] - self.start[orig, 0], st[orig, Y] - self.start[orig, 1])
            cos_turn = st[orig, C] * self.start[orig, 2] + st[orig, S] * self.start[orig, 3]
            fell = orig[(d > FELL_M) | (cos_turn < math.cos(FELL_TURN))]
            for i in fell.tolist():
                self.state[i] = STATE_FELL
                if self.link[i] < 0:
                    self.link[i] = 0
                self.events.append((EV_FELL, int(self.mat[i]), int(self.link[i]), float(st[i, X]), float(st[i, Y]), 0.0))
        for k in range(self.nr):
            if self.ru[k, 1] and float(self.rf[k, 6]) / TAU_S > ROPE_LOAD_N:
                self.ru[k, 1] = 0
                i = int(self.ru[k, 0])
                self.fl[i] |= np.uint32(AWAKE)
                self.events.append((EV_SNAP, int(self.mat[i]), int(max(0, self.link[i])), float(self.rf[k, 0]), float(self.rf[k, 1]), 0.0))

    def take_bursts(self) -> list[tuple[float, float, float, float]]:
        out = self.bursts
        self.bursts = []
        return out

    def shift(self, dx: float, dy: float) -> None:
        """The solver's origin moved by (dx, dy) (his track's moving origin, server/range_far.py
        rebase): each block, rope and place goes back by it, and the true places stay."""
        if dx == 0.0 and dy == 0.0:
            return
        n = self.n
        self.st[:n, X] -= np.float32(dx)
        self.st[:n, Y] -= np.float32(dy)
        self.start[:n, 0] -= np.float32(dx)
        self.start[:n, 1] -= np.float32(dy)
        nr = self.nr
        self.rf[:nr, 0] -= np.float32(dx)
        self.rf[:nr, 1] -= np.float32(dy)
        self.ncache[0] = 0  # the contact cache has places in the old frame
        ox, oy = self._origin
        self._origin = (ox - dx, oy - dy)
        self._floor_y -= dy
        for s in self.structs:
            s["x0"] -= dx
            s["x1"] -= dx
            s["y1"] -= dy
        self.frame = (self.frame[0] + dx, self.frame[1] + dy)

    def busy(self, speed: float = 0.6) -> bool:
        """True while a structure still moves (the run waits for it)."""
        if not self.on or not self.live or self.n == 0:
            return False
        n = self.n
        aw = np.nonzero(((self.fl[:n] & (ALIVE | AWAKE | STATIC)) == (ALIVE | AWAKE)) & (~self.debris[:n]))[0]
        if len(aw) == 0:
            return False
        v2 = self.st[aw, VX] ** 2 + self.st[aw, VY] ** 2
        return bool(np.any(v2 > speed * speed))

    # ------------------------------------------------------------------
    # The facts and the pay
    # ------------------------------------------------------------------

    def report(self, k_dollars: float = 1.0, full: float | None = None) -> dict[str, Any]:
        """What broke and what fell, the chains, and the pay of it (in dollars, before the clear).
        ``full``: the pay of a whole wreck (it sets ``k_dollars`` from the course's total value)."""
        n = self.n
        orig = np.nonzero((~self.debris[:n]) & (self.value[:n] > 0.0))[0]
        mats: dict[str, dict[str, Any]] = {}
        total_v = float(self.value[orig].sum()) if len(orig) else 0.0
        if full is not None:
            k_dollars = float(full) / max(1e-6, total_v)
        wrecked_v = 0.0
        base = 0.0
        chain_extra = 0.0
        structs = []
        for s in self.structs:
            structs.append({"name": s["name"], "kind": s["kind"], "x": round(0.5 * (s["x0"] + s["x1"]) + self.frame[0], 2),
                            "y": round(s["y1"] + self.frame[1], 2),
                            "value": s["value"], "wrecked": 0.0, "link": -1, "cause": -1, "pay": 0.0, "hit": False})
        for i in orig.tolist():
            st = int(self.state[i])
            if st == STATE_WHOLE:
                continue
            share = 1.0 if st == STATE_BROKE else wp.FELL_SHARE
            v = float(self.value[i]) * share
            lk = max(0, int(self.link[i]))
            mult = 1.0 + CHAIN_GAIN * min(lk, CHAIN_MAX)
            wrecked_v += v
            base += v
            chain_extra += v * (mult - 1.0)
            mname = MAT_NAMES[int(self.mat[i])]
            m = mats.setdefault(mname, {"mat": mname, "broke": 0, "fell": 0, "value": 0.0})
            m["broke" if st == STATE_BROKE else "fell"] += 1
            m["value"] += v
            si = int(self.struct[i])
            if 0 <= si < len(structs):
                rs = structs[si]
                rs["wrecked"] += v
                rs["pay"] += v * mult
                if rs["link"] < 0 or lk < rs["link"]:
                    rs["link"] = lk
                    rs["cause"] = int(self.cause[i])
        for si in self.boop_structs:
            if 0 <= si < len(structs):
                structs[si]["hit"] = True
        for rs in structs:
            rs["share"] = round(rs["wrecked"] / max(1e-6, rs["value"]), 3) if rs["value"] > 0 else 0.0
        # the longest chain: from the structure with the highest link back along its causes
        chain: list[int] = []
        deep = max((k for k, rs in enumerate(structs) if rs["link"] >= 1 and rs["share"] >= 0.1), key=lambda k: (structs[k]["link"], structs[k]["wrecked"]), default=-1)
        k = deep
        seen = set()
        while k >= 0 and k not in seen:
            seen.add(k)
            chain.append(k)
            k = structs[k]["cause"]
        chain.reverse()
        n_hit = len(self.boop_structs)
        combo = min(COMBO_MAX, COMBO_GAIN * max(0, n_hit - 1))
        dollars_base = k_dollars * base
        dollars_chain = k_dollars * chain_extra
        dollars_combo = k_dollars * base * combo
        return {
            "total_value": round(total_v, 3),
            "wrecked_value": round(wrecked_v, 3),
            "share": round(wrecked_v / max(1e-6, total_v), 4) if total_v > 0 else 0.0,
            "mats": sorted(mats.values(), key=lambda m: -m["value"]),
            "structs": [{**rs, "wrecked": round(rs["wrecked"], 3), "pay": round(k_dollars * rs["pay"], 2)} for rs in structs],
            "chain": [structs[k]["name"] for k in chain],
            "chain_keys": chain,
            "chain_len": len(chain),
            "boop_hits": n_hit,
            "pay_base": round(dollars_base, 2),
            "pay_chain": round(dollars_chain, 2),
            "pay_combo": round(dollars_combo, 2),
            "pay": round(dollars_base + dollars_chain + dollars_combo, 2),
        }

    def share(self) -> float:
        """The share of the course's value that is wrecked now (the clear reads it)."""
        n = self.n
        if not self.on or n == 0:
            return 0.0
        v = self.value[:n]
        tot = float(v[~self.debris[:n]].sum())
        if tot <= 0.0:
            return 0.0
        w = np.where(self.state[:n] == STATE_BROKE, 1.0, np.where(self.state[:n] == STATE_FELL, wp.FELL_SHARE, 0.0))
        return float((v * w)[~self.debris[:n]].sum()) / tot

    def describe(self, i: int) -> dict[str, Any]:
        """What block i is, in the words of the read-out (server/range_readout.py)."""
        if not (0 <= i < self.n):
            return {"kind": "piece", "piece": "block"}
        si = int(self.struct[i])
        name = self.structs[si]["name"] if 0 <= si < len(self.structs) else ""
        return {"kind": "piece", "piece": "block", "mat": MAT_NAMES[int(self.mat[i])], "key": name, "goal": False}

    def scene(self) -> dict[str, Any]:
        """The course's structures for the page (their names and true places; the fall lines)."""
        fx, fy = self.frame
        return {
            "on": self.on,
            "live": self.live,
            "epoch": int(self.epoch),
            "structs": [{"name": s["name"], "kind": s["kind"], "x0": round(s["x0"] + fx, 3), "x1": round(s["x1"] + fx, 3),
                         "y1": round(s["y1"] + fy, 3), "value": s["value"]} for s in self.structs],
            "floor_y": round(self._floor_y + fy, 4),
        }

    # ------------------------------------------------------------------
    # The wire
    # ------------------------------------------------------------------

    def pack_ext(self) -> ExtensionSection | None:
        if not self.on or self.n == 0:
            return None
        n = self.n
        idx = np.nonzero(((self.fl[:n] & ALIVE) != 0) & (np.arange(n) >= self.static_until) & ((self.look[:n] & LOOK_HIDE) == 0))[0]
        rec = np.zeros(len(idx), dtype=_REC)
        st = self.st
        rec["id"] = idx.astype(np.uint16)
        rec["mat"] = self.mat[idx].astype(np.uint8)
        f = np.zeros(len(idx), dtype=np.uint8)
        f |= np.where((self.fl[idx] & AWAKE) != 0, REC_FLAG_AWAKE, 0).astype(np.uint8)
        f |= np.where(self.debris[idx], REC_FLAG_DEBRIS, 0).astype(np.uint8)
        f |= np.where((self.fl[idx] & STATIC) != 0, REC_FLAG_FIXED, 0).astype(np.uint8)
        f |= np.where(self.state[idx] != STATE_WHOLE, REC_FLAG_HIT, 0).astype(np.uint8)
        f |= np.where((self.fl[idx] & NOBOOP) != 0, REC_FLAG_BACK, 0).astype(np.uint8)
        f |= np.where((self.look[idx] & LOOK_WORLD) != 0, REC_FLAG_WORLD, 0).astype(np.uint8)
        f |= np.where((self.look[idx] & LOOK_DEEP) != 0, REC_FLAG_DEEP, 0).astype(np.uint8)
        rec["fl"] = f
        rec["x"] = st[idx, X]
        rec["y"] = st[idx, Y]
        rec["a"] = np.arctan2(st[idx, S], st[idx, C])
        rec["hx"] = st[idx, HX]
        rec["hy"] = st[idx, HY]
        ropes = []
        for k in range(self.nr):
            if not self.ru[k, 1]:
                continue
            i = int(self.ru[k, 0])
            if not (self.fl[i] & ALIVE):
                continue
            c, s = float(st[i, C]), float(st[i, S])
            lx, ly = float(self.rf[k, 2]), float(self.rf[k, 3])
            ropes.append((float(self.rf[k, 0]), float(self.rf[k, 1]), float(st[i, X]) + c * lx - s * ly, float(st[i, Y]) + s * lx + c * ly))
        rp = np.array(ropes, dtype=_ROPE) if ropes else np.zeros(0, dtype=_ROPE)
        evs = self.events[-64:]
        self.events = []
        ev = np.zeros(len(evs), dtype=_EV)
        for k, e in enumerate(evs):
            ev[k] = (e[0], e[1], min(255, e[2]), 0, e[3], e[4], e[5])
        hdr = np.array([(len(idx), len(rp), len(ev), self.epoch)], dtype=_HDR)
        return ExtensionSection(ext_id=EXT_WRECK, payload=hdr.tobytes() + rec.tobytes() + rp.tobytes() + ev.tobytes())


def unpack_ext(payload: bytes) -> dict[str, Any]:
    """Decode EXT_WRECK (tests and tools)."""
    hdr = np.frombuffer(payload, dtype=_HDR, count=1)[0]
    off = _HDR.itemsize
    n, nr, ne = int(hdr["n"]), int(hdr["nr"]), int(hdr["ne"])
    rec = np.frombuffer(payload, dtype=_REC, count=n, offset=off)
    off += n * _REC.itemsize
    rp = np.frombuffer(payload, dtype=_ROPE, count=nr, offset=off)
    off += nr * _ROPE.itemsize
    ev = np.frombuffer(payload, dtype=_EV, count=ne, offset=off)
    return {"epoch": int(hdr["epoch"]), "blocks": rec, "ropes": rp, "events": ev}
