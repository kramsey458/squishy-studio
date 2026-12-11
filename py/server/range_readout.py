"""The facts of a run's hurts, for the read-out on the run card (client/src/hurt_readout.js).

The owner (2026-12-09): "if things fail boop gets hurt it should be VERY clear and obvious whats
happening", and: "just have it be a info panel the player can determine how to proceed with the
info". So this module keeps facts only. It gives no advice.

It only reads. No number of a run changes: ``RangeWorld`` calls it in each tick of a run and puts
``record()`` in ``last_run["hurt"]`` at the end of the run. Pure Python, no I/O, no clock.

What it keeps:

- For each part of Boop, the largest share of its limit that a load took while he was whole, and
  the share at which a part gave out. The shares are those of ``RangeWorld._body_tick``: the crush
  over the crush limit, or the stretch past 1 over the tear limit past 1. The limit is the limit in
  force at that time (the gear's factor, and the launch's hold in the launch).
- What caused that load: the contact of the last ticks that took the most speed near the part (the
  solver's own force samples, ``ToyBackend._last_tick_force_samples``), the launcher's push, or his
  own stretch when no contact was near.
- His speed at the hit: his centre's speed in the last ticks before it.
- The pose that he held then.
- A coarse path of his centre, the farthest point of his body, and where he stopped. A miss with no
  hurt uses them: how far short he fell, or where he went past the goal.

The record (SCENE.range.last_run.hurt; docs/PROTOCOL.md section 10.2 has last_run):

    {"parts": {part: {"share", "how", "state"}},
     "hits": [{"part", "share", "how", "state", "t", "when", "by", "at", "n", "speed_mps", "pose"}],
     "cover": {part: {"row", "tier", "name", "factor"} or None},
     "path": [[x, y], ...], "stop": [x, y], "front_x": x}

Places are in rig coordinates: x from the launcher's x = 0, y from the floor (m).
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Callable, Iterable

# Room planes (server/toy_backend.py): 0 floor, 1 ceiling, 2 the wall behind the launcher, 3 the
# open right wall, 4 and 5 the sides of the lane.
ROOM_PLANE_KIND = {0: "floor", 1: "ceiling", 2: "wall", 3: "wall", 4: "side", 5: "side"}
PARTY_PLANE_TAG = 0x10000000
PIECE_PLANE_BASE = 256  # server/room_build.py: a piece's plane party is this plus its id
SLAB_PARTY_BASE = 1024  # server/range_hit.py: the chunks of a broken barrier
WRECK_PARTY_BASE = 0x2000  # server/wreck.py: the blocks of a wrecking course
# server/wreck.py WreckWorld.describe: what a block of a wrecking course is (set by range_world)
WRECK_DESCRIBE: Callable[[int], dict[str, Any]] | None = None

FROM_SHARE = 0.25  # a load under this share of the limit is not kept
STEP_SHARE = 0.01  # a load must pass the kept one by this much to be kept again
CAUSE_TICKS = 5  # the contacts of this many ticks can cause a load (the crush is a mean of 3 ticks)
SPEED_TICKS = 8  # his centre's speed into the surface: the fastest of this many ticks before the load
NEAR_M = 0.2  # the size of "near" for a contact and a part
MIN_IMPULSE_NS = 0.02  # a contact with less impulse in a tick is no cause (backend.impact_min)
PATH_EVERY = 3  # ticks between two points of the path (20 a second)
PATH_MAX = 160  # more points than this: every second point goes
HITS_MAX = 3  # the card shows this many hurts at most
HIT_FROM = 0.5  # a whole part is a hit of the record from this share (the part warms); the card picks from these


def describe_party(code: int, rig: Any = None, far_band: Callable[[float], str] | None = None, point_x: float = 0.0) -> dict[str, Any] | None:
    """What a contact party is, in the words of the read-out. None: not a surface of the Range.

    ``rig``: the stage's RangeRig (its space's pieces and their keys). ``far_band``: the Far Field's
    ground band at a rig x (server/range_far.py band_at), or None off the Far Field.
    """
    code = int(code)
    if (code & 0xF0000000) != PARTY_PLANE_TAG:
        return None
    plane = code & 0xFFFF
    if plane in ROOM_PLANE_KIND:
        kind = ROOM_PLANE_KIND[plane]
        out: dict[str, Any] = {"kind": kind}
        if kind == "floor" and far_band is not None:
            out["band"] = str(far_band(point_x))
        return out
    if plane >= WRECK_PARTY_BASE:
        return WRECK_DESCRIBE(plane - WRECK_PARTY_BASE) if WRECK_DESCRIBE is not None else {"kind": "piece", "piece": "block"}
    if plane >= SLAB_PARTY_BASE:
        return {"kind": "debris"}
    if plane >= PIECE_PLANE_BASE:
        pid = plane - PIECE_PLANE_BASE
        space = getattr(rig, "space", None)
        pc = space.pieces.get(pid) if space is not None else None
        if pc is None:
            return {"kind": "piece"}
        params = pc.params or {}
        return {
            "kind": "piece",
            "key": str(getattr(rig, "keys", {}).get(pid, "")),
            "piece": str(pc.kind),
            "mat": str(params.get("mat", "")),
            "toy": str(params.get("toy", "")),
            "goal": pc.kind in ("barrier", "target"),
        }
    return None


class _Peak:
    __slots__ = ("share", "how", "state", "t", "when", "by", "at", "n", "speed", "pose", "order")

    def __init__(self) -> None:
        self.share = 0.0
        self.how = ""
        self.state = ""
        self.t = -1.0
        self.when = ""
        self.by: dict[str, Any] | None = None
        self.at: tuple[float, float] | None = None
        self.n: tuple[float, float] | None = None
        self.speed = 0.0
        self.pose = ""
        self.order = -1


class HurtLog:
    """The facts of one run's hurts. ``RangeWorld`` feeds it; ``record`` gives the card's record."""

    def __init__(self, parts: Iterable[str]) -> None:
        self.parts = tuple(parts)
        self.start("", 0.0, (0.0, 0.0))

    def start(self, launcher: str, launch_mps: float, origin: tuple[float, float], far_band: Callable[[float], str] | None = None) -> None:
        """A new run. ``origin``: the world x and y of the rig's x = 0 and floor."""
        self.launcher = str(launcher)
        self.launch_mps = float(launch_mps)
        self.origin = (float(origin[0]), float(origin[1]))
        self.far_band = far_band
        self.off = (0.0, 0.0)  # the Far Field's origin: the solver's frame plus this is the world
        self.peaks = [_Peak() for _ in self.parts]
        self.n_gave = 0
        self._ring: deque[tuple[float, list[Any]]] = deque(maxlen=CAUSE_TICKS)
        self._vring: deque[tuple[float, float]] = deque(maxlen=SPEED_TICKS)
        self.path: list[tuple[float, float]] = []
        self._tick = 0
        self._path_every = PATH_EVERY
        self.stop: tuple[float, float] = (0.0, 0.0)
        self.front_x = -math.inf
        self.machine_key = ""  # a piece of his machine acts on him now, or did just now (server/machine.py)

    def set_launch_speed(self, mps: float) -> None:
        self.launch_mps = float(mps)

    # ------------------------------------------------------------------
    # Each tick
    # ------------------------------------------------------------------

    def rig_xy(self, x: float, y: float) -> tuple[float, float]:
        """A place in the solver's frame, in rig coordinates."""
        return float(x) + self.off[0] - self.origin[0], float(y) + self.off[1] - self.origin[1]

    def note_tick(self, samples: Iterable[Any], com: Any, vcom: Any, front_x: float, off: tuple[float, float] = (0.0, 0.0)) -> None:
        """One tick of the run, before the loads: this tick's contacts on Boop (ForceSample, body 0),
        his centre and its velocity, and the largest x of his body (the solver's frame). ``off``: the
        Far Field's origin now."""
        self.off = (float(off[0]), float(off[1]))
        self._ring.append((0.0, [s for s in samples if int(getattr(s, "body", 0)) == 0 and getattr(s, "other", "") != "push"]))
        self._vring.append((float(vcom[0]), float(vcom[1])))
        x, y = self.rig_xy(com[0], com[1])
        self.stop = (x, y)
        self.front_x = max(self.front_x, self.rig_xy(front_x, 0.0)[0])
        if self._tick % self._path_every == 0:
            self.path.append((x, y))
            if len(self.path) > PATH_MAX:
                self.path = self.path[::2]
                self._path_every *= 2
        self._tick += 1

    # ------------------------------------------------------------------
    # The loads
    # ------------------------------------------------------------------

    def wants(self, part: int, share: float) -> bool:
        """True when a load of ``share`` on a whole part is new to keep (a cheap test first)."""
        pk = self.peaks[part]
        return self.n_gave == 0 and not pk.state and share >= FROM_SHARE and share > pk.share + STEP_SHARE

    def note_load(
        self, part: int, share: float, how: str, t: float, *, in_launch: bool, launching: bool,
        place: tuple[float, float, float] | None, pose: str, rig: Any = None,
    ) -> None:
        """A new largest load on a whole part (``wants`` was True). ``place``: where the contacts
        last took speed from the part (world), or its centre when no contact did."""
        pk = self.peaks[part]
        pk.share = float(share)
        pk.how = str(how)
        self._cause(pk, t, in_launch=in_launch, launching=launching, place=place, pose=pose, rig=rig)

    def note_gave(
        self, part: int, share: float, how: str, state: str, t: float, *, in_launch: bool, launching: bool,
        place: tuple[float, float, float] | None, pose: str, rig: Any = None,
    ) -> None:
        """The part gave out: ``state`` is "ko", "broken" or "torn"."""
        pk = self.peaks[part]
        pk.share = float(share)
        pk.how = str(how)
        pk.state = str(state)
        pk.order = self.n_gave
        self.n_gave += 1
        self._cause(pk, t, in_launch=in_launch, launching=launching, place=place, pose=pose, rig=rig)

    def _cause(
        self, pk: _Peak, t: float, *, in_launch: bool, launching: bool,
        place: tuple[float, float, float] | None, pose: str, rig: Any,
    ) -> None:
        pk.t = float(t)
        pk.when = "launch" if in_launch else "flight"
        pk.pose = str(pose)
        best = None
        if self.machine_key and not in_launch:
            # A piece of his machine pushed, squeezed, pulled or spun him: it names the hurt
            pk.by = {"kind": "machine", "key": self.machine_key}
            pk.at = self.rig_xy(place[0], place[1]) if place is not None else None
            pk.n = None
            pk.speed = max([0.0] + [math.hypot(vx, vy) for vx, vy in self._vring])
            return
        if not launching:
            best = self._contact_near(place, rig)
        if best is not None:
            s, by = best
            nx, ny = float(s.normal[0]), float(s.normal[1])
            pk.by = by
            pk.at = self.rig_xy(s.point[0], s.point[1])
            pk.n = (round(nx, 3), round(ny, 3))
            # His speed at the hit: the fastest of the last ticks (the speed before the stop). The
            # live speed gauge shows the same speed (client/src/range_meters.js).
            pk.speed = max([0.0] + [math.hypot(vx, vy) for vx, vy in self._vring])
            return
        if in_launch:
            # The plate's push (the launch's window): the launcher itself
            pk.by = {"kind": "launcher", "key": self.launcher}
            pk.at = None
            pk.n = None
            pk.speed = self.launch_mps
            return
        # No contact near: a limb that his own motion stretched (a whip, a spin)
        pk.by = {"kind": "stretch"} if pk.how == "tear" else {"kind": "unknown"}
        pk.at = self.rig_xy(place[0], place[1]) if place is not None else None
        pk.n = None
        pk.speed = 0.0

    def _contact_near(self, place: tuple[float, float, float] | None, rig: Any) -> tuple[Any, dict[str, Any]] | None:
        """The contact of the last ticks that most likely loaded the part: its impulse, weighted by
        how near it is to the place where the part was hit. None: no contact of the Range."""
        best = None
        best_w = 0.0
        for _t, samples in self._ring:
            for s in samples:
                imp = float(s.impulse)
                if imp < MIN_IMPULSE_NS:
                    continue
                by = describe_party(int(s.other_code), rig, self.far_band, self.rig_xy(s.point[0], 0.0)[0])
                if by is None:
                    continue
                if place is not None:
                    d2 = sum((float(s.point[k]) - float(place[k])) ** 2 for k in range(3))
                    w = imp / (1.0 + d2 / (NEAR_M * NEAR_M))
                else:
                    w = imp
                if w > best_w:
                    best, best_w = (s, by), w
        return best

    # ------------------------------------------------------------------
    # The record
    # ------------------------------------------------------------------

    def record(self, cover: dict[str, Any], lead: str = "") -> dict[str, Any]:
        """The record of the run. ``cover``: the gear on each part (RangeWorld._cover). ``lead``: the
        part that the run names (last_run["part"]): its hit comes first, as on the card's line."""
        parts = {}
        for name, pk in zip(self.parts, self.peaks):
            parts[name] = {"share": round(pk.share, 3), "how": pk.how, "state": pk.state}
        gave = sorted(
            (i for i, pk in enumerate(self.peaks) if pk.state),
            key=lambda i: (self.parts[i] != lead, self.peaks[i].order, -self.peaks[i].share),
        )
        whole = sorted(
            (i for i, pk in enumerate(self.peaks) if not pk.state and pk.share >= HIT_FROM),
            key=lambda i: -self.peaks[i].share,
        )
        hits = []
        for i in (gave + whole)[:HITS_MAX]:
            pk = self.peaks[i]
            hits.append(
                {
                    "part": self.parts[i],
                    "share": round(pk.share, 3),
                    "how": pk.how,
                    "state": pk.state,
                    "t": round(pk.t, 3),
                    "when": pk.when,
                    "by": dict(pk.by) if pk.by else {"kind": "unknown"},
                    "at": [round(pk.at[0], 3), round(pk.at[1], 3)] if pk.at else None,
                    "n": list(pk.n) if pk.n else None,
                    "speed_mps": round(pk.speed, 2),
                    "pose": pk.pose,
                }
            )
        return {
            "parts": parts,
            "hits": hits,
            "cover": cover,
            "path": [[round(x, 2), round(y, 2)] for x, y in self.path] + [[round(self.stop[0], 2), round(self.stop[1], 2)]],
            "stop": [round(self.stop[0], 3), round(self.stop[1], 3)],
            "front_x": round(self.front_x, 3) if math.isfinite(self.front_x) else None,
        }
