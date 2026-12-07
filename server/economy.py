"""The force economy, version 1: money from measured physics (docs/GAME.md).

Pure module. No I/O, no clock, no randomness, no threads. The same force
reports give the same money. Every tuning constant is data: the scale of force
in ``CALIBRATION`` (one block, so a new solver is one measuring run and one
edit), the rest in ``TUNING``, every record in ``RECORDS`` and every price,
hint and icon in ``SHOP``, so a study can change them without a code change.
The progress ramp around the money (upgrades, ranks, goals, the record book,
the play log) is ``server/ramp.py``.

Parts, in the order the data flows:

1. The force report (``ForceSample``, ``BodySample``, ``TearSample``,
   ``ForceReport``): what one tick of physics did to the bodies, in real
   units. A backend may fill it itself (a method ``force_report(out, events)``
   that returns a ``ForceReport``). Otherwise ``ForceReportBuilder`` derives it
   from the protocol events and body records of the tick. The CPU stand-in uses
   the builder today.
2. The reward function (``RewardEngine``): money for each act of force. The
   same act again pays less. A new way, a combination, a record or a discovery
   pays more. The tool that caused the force is never an input.
3. The ledger (``Ledger``), the shop (``Catalog``) and the purchase rules.
4. ``Economy``: the one object that the server core holds.
5. Save and restore: a small versioned JSON blob. A load never drops a field.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from dataclasses import replace as dataclass_replace
from typing import Any

import numpy as np

from .protocol import (
    BODY_FLAG_GRABBED,
    BODY_FLAG_POSE_ACTIVE,
    BODY_FLAG_SUPPORT,
    EV_IMPACT,
    EV_PROP_IMPACT,
    EV_REWARD,
    EV_TEAR,
    EV_UNLOCK,
    MARKER_ANCHOR,
    MARKER_PIN,
    PARTY_PLANE_TAG,
    PARTY_PROP_TAG,
    PARTY_SOFT_TAG,
    REWARD_AIR,
    REWARD_COMBO,
    REWARD_COMBO_SHIFT,
    REWARD_FRESH_SHIFT,
    REWARD_GOAL,
    REWARD_HIT,
    REWARD_IDLE,
    REWARD_NEW_WAY,
    REWARD_PUSH,
    REWARD_RANK,
    REWARD_RECORD,
    REWARD_STAR,
    REWARD_STRETCH,
    REWARD_TEAR,
    REWARD_TIER_SHIFT,
    REWARD_TIRED,
    STATE_FROZEN,
    STATE_GET_UP,
    EventRecord,
)
from .ramp import RAMP, UPGRADES, Act, News, Ramp, RampState, hit_size, stars_for, upgrade_price
from .range_progress import FILLS, KIT, RangeProgress, fill_open, kit_price

Vec3 = tuple[float, float, float]

ECONOMY_VERSION = 2
SAVE_FORMAT = "squishy-economy"
# Money is exact in whole cents up to $10 trillion: under 2**53, so a browser
# reads it exactly. At the measured pace of 2 h of play the cap is far away
# (docs/GAME.md §7); a credit at the cap is kept at the cap.
MAX_MONEY_CENTS = 10**15
MAX_SAVED_DISCOVERIES = 500

# ---------------------------------------------------------------------------
# Data: tuning, records, shop. Change these, not the code.
# ---------------------------------------------------------------------------

# The scale of force of the backend. Every money constant that depends on how
# big the measured forces are reads this block, so the re-tune for another
# solver is one run of `python tests/server/measure_economy.py --table` and one
# edit here (docs/GAME.md §6, "Calibration"). Values of today: the CPU stand-in.
CALIBRATION: dict[str, float] = {
    # A solid hit: base pay is base_dollars * (F / force_ref_n) ** force_exponent.
    # The hit sizes of the pops, the force records and the force stars are
    # multiples of it. Stand-in: about the 80th percentile of paid hits.
    "force_ref_n": 1000.0,
    # A solid push: ranks, goals and the push stars count in this unit.
    # Stand-in: about the 70th percentile of the impulse of paid hits.
    "impulse_ref_ns": 10.0,
    "force_floor_n": 50.0,  # a hit under this peak force pays nothing
    "speed_floor_ms": 0.6,  # a hit under this closing speed pays nothing
    # A closing speed above this is noise of the estimate, not a hit. The
    # builder also bounds a prop's closing speed by the two parties' speeds.
    "speed_cap_ms": 12.0,
    # A squeeze: two different parties each push this hard in one tick.
    "squeeze_force_n": 150.0,
    # Pushes with no contact party, derived from the body's speed (stand-in only).
    "push_dv_min_ms": 1.5,
    "body_mass_kg": 5.76,  # Boop's mass when the backend does not report one
}

TUNING: dict[str, float] = {
    **CALIBRATION,
    # Base pay of one hit: base_dollars * (F / force_ref_n) ** force_exponent.
    "base_dollars": 1.5,
    "force_exponent": 0.75,
    # One hit: the contact of one pair of parties. Its impulse is summed over a
    # short window. A gap shorter than contact_gap_s joins two contacts.
    "hit_window_s": 0.10,
    "contact_gap_s": 0.08,
    # A contact with the plane that holds the body up (the floor, or the
    # ceiling when gravity is flipped) is a hit only after this long unsupported.
    "landing_air_min_s": 0.12,
    "release_guard_s": 0.15,  # no push is found this soon after a grab ends
    # Echoes: the player's act is a press, a release or a command. The first
    # echo_free hits after an act pay in full. Each later hit with no new act
    # (Boop bouncing on by itself) pays echo_share times the one before, finds
    # no new way and does not grow a combo. So a small room, where Boop bounces
    # more, does not pay more for the same play (docs/GAME.md §2).
    "echo_free": 1.0,
    "echo_share": 0.5,
    # Repetition. freshness = exp(-(w_other*n1 + w_part*n2 + w_exact*n3)).
    # n_l counts earlier acts at that level of likeness and halves every
    # repeat_half_life_s of game time.
    "repeat_weight_other": 0.03,
    "repeat_weight_part": 0.12,
    "repeat_weight_exact": 0.40,
    "repeat_half_life_s": 45.0,
    # Combo: hits less than combo_window_s apart chain. A landing on the plane
    # that holds the body up is not part of a combo.
    "combo_window_s": 0.6,
    "combo_step": 0.1,
    "combo_max": 1.5,
    "combo_fresh_min": 0.25,  # a tired hit keeps a chain alive but does not grow it
    # Airtime before a hit multiplies its pay.
    "air_min_s": 0.25,
    "air_rate_per_s": 0.5,
    "air_max_s": 2.0,
    # Attention: when no input came for attention_grace_s, pay halves every
    # attention_half_life_s. Any input brings full pay back at once.
    "attention_grace_s": 20.0,
    "attention_half_life_s": 10.0,
    # Stretch (BodyRecord.tear_progress: 1.0 = at the tear limit). The
    # stand-in reports about 0.2 at rest and 0.5 when Boop lands at the
    # start, and its single-edge value can pass 1.0 with no tear, so a peak
    # is capped at stretch_cap.
    "stretch_start": 0.60,
    "stretch_end": 0.40,
    "stretch_dollars": 2.0,
    "stretch_max_units": 1.0,
    "stretch_cap": 1.0,
    # Tears (only a solver with tearing reports them).
    "tear_dollars_per_cm2": 2.0,
    # Discoveries: one payment, the first time only.
    "discovery_hit_dollars": 0.15,
    "discovery_context_dollars": 0.3,
    "discovery_feat_dollars": 2.0,
    # Records: dollars per doubling over the old record (records table), and
    # at most this much from records in one act.
    "record_max_dollars_per_act": 0.3,
    # Records: the impulse of the hits in these windows is a measure.
    "impulse_window_s": 3.0,
    "impulse_long_window_s": 10.0,
    # A flight (off the ground and not held) shorter than this is not measured.
    "flight_min_s": 0.5,
    # SCENE: a records-only change is sent at most this often (game seconds).
    "records_scene_interval_s": 2.0,
}

# name: (unit, floor, dollars per doubling of max(old record, floor)).
# A record pays dollars * log2(new / max(old, floor)), so a better record pays
# by how much better it is, and a small gain pays a little. A floor of a
# measure of force is a multiple of the calibration (records_table()).
_RECORD_SPEC: dict[str, tuple[str, str, float, float]] = {
    # name: (unit, calibration key or "" for an absolute floor, floor, rate)
    "force_n": ("N", "force_ref_n", 0.5, 1.0),
    "impulse_ns": ("N·s", "impulse_ref_ns", 0.5, 1.0),
    "speed_ms": ("m/s", "", 2.0, 1.0),
    "air_s": ("s", "", 0.5, 2.0),
    "combo": ("hits", "", 2.0, 2.0),
    "juggle": ("hits", "", 1.0, 3.0),
    "stretch": ("of the tear limit", "", 0.6, 2.0),
    "impulse_3s": ("N·s in 3 s", "impulse_ref_ns", 5.0, 1.0),
    "impulse_10s": ("N·s in 10 s", "impulse_ref_ns", 10.0, 1.0),
    "flight_s": ("s off the ground", "", 1.0, 2.0),
}


def records_table(cal: Mapping[str, float]) -> dict[str, tuple[str, float, float]]:
    """The records table for a calibration: name -> (unit, floor, dollars per doubling)."""
    out: dict[str, tuple[str, float, float]] = {}
    for name, (unit, key, floor, rate) in _RECORD_SPEC.items():
        out[name] = (unit, float(floor) * (float(cal[key]) if key else 1.0), float(rate))
    return out


RECORDS: dict[str, tuple[str, float, float]] = records_table(CALIBRATION)

# Prices are whole dollars. A tool missing here gets the price of its tier.
TIER_PRICES: dict[int, int] = {1: 0, 2: 60, 3: 200, 4: 500, 5: 1000}

# category: "tool" acts on the body, "toy" is a thing in the room, "law"
# changes a rule of physics. Later: "material", "room", "cosmetic".
SHOP: dict[str, dict[str, Any]] = {
    "grab": {"price": 0, "category": "tool", "icon": "hand", "hint": "Drag Boop anywhere. Let go to throw."},
    "poke": {"price": 0, "category": "tool", "icon": "finger", "hint": "Swipe across Boop to slap it. A faster swipe hits harder."},
    "pin": {"price": 0, "category": "tool", "icon": "pin", "hint": "Tap Boop to pin that spot. Tap the pin again to free it."},
    "ball": {"price": 0, "category": "toy", "icon": "ball", "hint": "Pull back and let go to throw a bouncy ball."},
    "crate": {"price": 0, "category": "toy", "icon": "crate", "hint": "Pull back and let go to throw a heavy box."},
    "bowling_ball": {"price": 50, "category": "toy", "icon": "bowling", "hint": "Pull back and let go to throw a heavy bowling ball."},
    "bat": {"price": 60, "category": "toy", "icon": "bat", "hint": "Swipe across Boop to swing the bat. A faster swipe hits harder."},
    "slow_motion": {"price": 75, "category": "law", "icon": "slow", "hint": "Slow time down. Tap again for full speed."},
    "gravity_flip": {"price": 90, "category": "law", "icon": "flip", "hint": "Turn gravity upside down. Tap again to turn it back."},
    "zero_g": {"price": 110, "category": "law", "icon": "zero_g", "hint": "Switch gravity off. Tap again to switch it on."},
    "fan": {"price": 150, "category": "tool", "icon": "fan", "hint": "Place a fan that blows on Boop. Drag to aim it."},
    "sticky": {"price": 170, "category": "tool", "icon": "glue", "hint": "Tap a wall or the floor to make it sticky."},
    "vortex": {"price": 190, "category": "tool", "icon": "vortex", "hint": "Place a whirlwind that spins things round."},
    "soften_ray": {"price": 210, "category": "tool", "icon": "drop", "hint": "Hold on Boop to make that spot soft."},
    "freeze_ray": {"price": 240, "category": "tool", "icon": "snowflake", "hint": "Hold on Boop to make that spot stiff."},
    "heal": {"price": 300, "category": "tool", "icon": "heal", "hint": "Put Boop back together."},
    "shockwave": {"price": 400, "category": "tool", "icon": "blast", "hint": "Tap to send out a blast."},
    "blade": {"price": 450, "category": "tool", "icon": "blade", "hint": "Drag across Boop to cut."},
    "second_body": {"price": 600, "category": "toy", "icon": "buddy", "hint": "Add a second buddy."},
    # The top prize. A planned entry ("planned_id") is shown at the top of the
    # ladder and cannot be bought until a backend offers a tool of that name.
    "law_lab": {
        "price": 1500,
        "category": "law",
        "icon": "lab",
        "hint": "Set the laws of physics by hand.",
        "planned_id": 100,
        "tier": 5,
    },
}

# Names for the "ways found" list.
PART_GROUPS: dict[str, str] = {
    "head": "head",
    "torso": "torso",
    "pelvis": "pelvis",
    "arm_l": "arm",
    "arm_r": "arm",
    "leg_l": "leg",
    "leg_r": "leg",
}
PART_NAMES: dict[str, str] = {
    "head": "Head",
    "torso": "Torso",
    "pelvis": "Bottom",
    "arm": "Arm",
    "leg": "Leg",
    "body": "Body",
}
OTHER_NAMES: dict[str, str] = {
    "floor": "the floor",
    "ceiling": "the ceiling",
    "wall": "a wall",
    "ball": "a ball",
    "crate": "a crate",
    "bowling_ball": "a bowling ball",
    "bat": "the bat",
    "object": "an object",
    "buddy": "the other buddy",
    "piece": "a torn piece",
    "push": "a push",
}
PROP_KIND_NAMES: dict[int, str] = {0: "ball", 1: "crate", 2: "bowling_ball", 3: "bat", 4: "object"}
CONTEXT_NAMES: dict[str, str] = {
    "air": "A hit in mid-air",
    "held": "A hit while held",
    "pinned": "A hit while pinned",
    "frozen": "A hit while frozen",
    "zero_g": "A hit in zero gravity",
    "flipped": "A hit with gravity flipped",
    "slow": "A hit in slow motion",
}
# A hit in a context that a tool or a law made: "A ball while pinned".
CONTEXT_PHRASES: dict[str, str] = {
    "held": "while held",
    "pinned": "while pinned",
    "frozen": "while frozen",
    "zero_g": "in zero gravity",
    "flipped": "with gravity flipped",
    "slow": "in slow motion",
}
# The challenges of version 0. In version 1 the record book (server/ramp.py,
# BOOK) gives a star at each tier of a measure, and the stars replace these:
# a measure no longer pays a challenge. The table stays for the names of the
# "feat:<key>" entries in old saves. Two firsts that are not a measure still
# pay once as a new way: "feat:squeeze" and "feat:tear".
FEATS: dict[str, tuple[str, str, float]] = {
    # key: (name, measure, threshold)
    "force_2k": ("A hit over 2 kN", "force_n", 2000.0),
    "force_5k": ("A hit over 5 kN", "force_n", 5000.0),
    "force_10k": ("A hit over 10 kN", "force_n", 10000.0),
    "force_20k": ("A hit over 20 kN", "force_n", 20000.0),
    "speed_5": ("A hit at 5 m/s", "speed_ms", 5.0),
    "speed_8": ("A hit at 8 m/s", "speed_ms", 8.0),
    "combo_3": ("A combo of 3 hits", "combo", 3.0),
    "combo_5": ("A combo of 5 hits", "combo", 5.0),
    "combo_8": ("A combo of 8 hits", "combo", 8.0),
    "juggle_2": ("Two hits before landing", "juggle", 2.0),
    "juggle_3": ("Three hits before landing", "juggle", 3.0),
    "juggle_5": ("Five hits before landing", "juggle", 5.0),
    "air_1": ("One second in the air, then a hit", "air_s", 1.0),
    "air_2": ("Two seconds in the air, then a hit", "air_s", 2.0),
    "stretch_75": ("A stretch to three quarters of the tear limit", "stretch", 0.75),
    "stretch_100": ("A stretch to the tear limit", "stretch", 1.0),
    "impulse_150": ("Put 150 N·s into Boop in 3 s", "impulse_3s", 150.0),
    "impulse_300": ("Put 300 N·s into Boop in 3 s", "impulse_3s", 300.0),
    "impulse_600": ("Put 600 N·s into Boop in 3 s", "impulse_3s", 600.0),
    "flight_2": ("Keep Boop off the ground for 2 s", "flight_s", 2.0),
    "flight_5": ("Keep Boop off the ground for 5 s", "flight_s", 5.0),
    "squeeze": ("Squeezed between two things", "", 0.0),
    "tear": ("A tear", "", 0.0),
}
CHALLENGES = FEATS


# ---------------------------------------------------------------------------
# 1. The force report
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ForceSample:
    """One transfer of momentum into one body in one tick."""

    body: int
    other: str  # class of the other party: floor, ceiling, wall, ball, ..., buddy, push
    other_code: int  # exact party code (PROTOCOL.md §2.4); 0 for a push with no party
    impulse: float  # N·s in this tick
    force: float  # N: mean force over the tick, or the solver's true peak
    speed: float  # m/s: closing speed
    point: Vec3  # m, world
    normal: Vec3  # unit, into the body
    part: str = ""  # body part group at the point ("head", "arm", ...); "" if unknown


@dataclass(frozen=True, slots=True)
class BodySample:
    """The state of one body at the end of a tick."""

    body: int
    mass: float  # kg
    speed: float  # m/s, speed of the core
    centre: Vec3  # m, world
    grabbed: bool = False
    supported: bool = False
    frozen: bool = False
    pose_active: bool = False
    state: int = 0
    stretch: float = 0.0  # largest stretch over the tear limit (1.0 = at the limit)
    strain_energy: float | None = None  # J; None when the solver does not measure it


@dataclass(frozen=True, slots=True)
class TearSample:
    body: int
    area: float  # m², new surface
    point: Vec3


@dataclass(frozen=True, slots=True)
class ForceReport:
    """What one tick of physics did to the bodies. Backend-independent."""

    frame: int
    sim_time: float  # s, game time at the end of the tick
    dt: float  # s, game time simulated in this tick
    samples: tuple[ForceSample, ...] = ()
    bodies: tuple[BodySample, ...] = ()
    tears: tuple[TearSample, ...] = ()
    gravity: Vec3 = (0.0, -9.81, 0.0)
    time_scale: float = 1.0
    pinned: bool = False
    input_seq: int = 0  # highest applied INPUT or COMMAND seq: player activity
    discontinuity: bool = False
    # Count of the player's acts (presses, releases, commands). None: input_seq is used.
    act_seq: int | None = None
    estimated: tuple[str, ...] = ()  # fields that are estimates, for the HUD and the docs


def support_plane(gravity: Sequence[float]) -> int | None:
    """Room plane that holds a body up: 0 floor, 1 ceiling, None in zero gravity."""
    gx, gy, gz = (float(gravity[0]), float(gravity[1]), float(gravity[2]))
    if math.sqrt(gx * gx + gy * gy + gz * gz) < 2.0:
        return None
    return 1 if gy > 0.0 else 0


def classify_party(code: int, prop_kinds: Mapping[int, int], body: int) -> str:
    """Class of a party code (PROTOCOL.md §2.4) as seen from ``body``."""
    tag = code & 0xF0000000
    if code == 0:
        return "push"
    if tag == PARTY_PLANE_TAG:
        plane = code & 0xFFFF
        return "floor" if plane == 0 else ("ceiling" if plane == 1 else "wall")
    if tag == PARTY_PROP_TAG:
        return PROP_KIND_NAMES.get(prop_kinds.get(code & 0xFFFF, 4), "object")
    if tag == PARTY_SOFT_TAG:
        return "piece" if ((code >> 16) & 0xFFF) == body else "buddy"
    return "object"


def _soft_body_of(code: int) -> int | None:
    if (code & 0xF0000000) == PARTY_SOFT_TAG:
        return (code >> 16) & 0xFFF
    return None


class ForceReportBuilder:
    """Derives a ``ForceReport`` from the protocol output of one tick.

    Used when the backend does not fill the report itself. All numbers come
    from the tick's events (impulse, closing speed, point, normal) and body
    records (speed, flags, stretch). Estimates, stated in ``estimated``:

    - ``force``: impulse of the tick / game time of the tick (a mean over the
      tick, not the true peak).
    - ``speed`` of a hit on a room plane: the smaller of the event's closing
      speed and the core speed of the body on the tick before. The stand-in's
      event speed is the fastest single vertex, which is noisy at rest. A hit
      by a prop is bounded by the prop's speed (from its positions) plus the
      body's core speed. Every closing speed is capped at ``speed_cap_ms``.
    - pushes with no contact party: a jump of the core speed in one tick,
      times the body mass.
    """

    ESTIMATED = ("force", "plane_speed", "push", "mass")

    def __init__(
        self,
        tuning: Mapping[str, float],
        topology_fn: Callable[[], Any] | None = None,
    ) -> None:
        self.tuning = tuning
        self.topology_fn = topology_fn
        self.reset()

    def reset(self) -> None:
        self._epoch: int | None = None
        self._vbody: np.ndarray | None = None
        self._vpart: np.ndarray | None = None
        self._prev_speed: dict[int, float] = {}
        self._prev_centre: dict[int, np.ndarray] = {}
        self._prev_cvel: dict[int, np.ndarray] = {}
        self._prev_dt: float = 0.0
        self._prop_pos: dict[int, np.ndarray] = {}
        self._prop_speed: dict[int, float] = {}
        self._last_grabbed: dict[int, float] = {}

    def _refresh_topology(self, epoch: int, n_verts: int) -> None:
        if epoch == self._epoch and self._vbody is not None and len(self._vbody) == n_verts:
            return
        self._epoch = epoch
        self._vbody = None
        self._vpart = None
        if self.topology_fn is None:
            return
        try:
            topo = self.topology_fn()
        except Exception:  # a topology we cannot read only costs the part names
            return
        vbody = np.asarray(getattr(topo, "body", ()), dtype=np.int32).reshape(-1)
        vpart = np.asarray(getattr(topo, "part", ()), dtype=np.int32).reshape(-1)
        if len(vbody) == n_verts and len(vpart) == n_verts:
            self._vbody = vbody
            self._vpart = vpart

    def build(
        self,
        out: Any,
        events: Iterable[EventRecord],
        *,
        frame: int,
        sim_time: float,
        dt: float,
        gravity: Sequence[float],
        time_scale: float,
        parts: Sequence[str],
        input_seq: int,
        act_seq: int | None = None,
    ) -> ForceReport:
        tun = self.tuning
        pos = np.asarray(out.pos, dtype=np.float32).reshape(-1, 3)
        self._refresh_topology(int(out.topo_epoch), int(pos.shape[0]))
        prop_kinds = {int(p.prop): int(p.kind) for p in getattr(out, "props", ())}
        discontinuity = bool(getattr(out, "discontinuity", False))
        # Prop speeds: the larger of the last tick's and this tick's, from positions.
        prop_bound: dict[int, float] = {}
        prop_pos_now: dict[int, np.ndarray] = {}
        prop_speed_now: dict[int, float] = {}
        for pr in getattr(out, "props", ()):
            pid = int(pr.prop)
            pp = np.asarray(pr.pos, dtype=np.float64)
            prop_pos_now[pid] = pp
            if pid in self._prop_pos and dt > 0.0 and not discontinuity:
                v = float(np.linalg.norm(pp - self._prop_pos[pid])) / dt
                prop_speed_now[pid] = v
                prop_bound[pid] = max(v, self._prop_speed.get(pid, 0.0))
        speed_cap = float(tun["speed_cap_ms"])
        mass = float(tun["body_mass_kg"])

        # Bodies
        bodies: list[BodySample] = []
        centres: dict[int, np.ndarray] = {}
        records = {int(b.body): b for b in out.bodies}
        for bid, rec in records.items():
            if self._vbody is not None:
                mask = self._vbody == bid
                c = pos[mask].mean(axis=0) if np.any(mask) else np.zeros(3, dtype=np.float32)
            else:
                c = pos.mean(axis=0) if len(pos) else np.zeros(3, dtype=np.float32)
            centres[bid] = c.astype(np.float64)
            flags = int(rec.flags)
            bodies.append(
                BodySample(
                    body=bid,
                    mass=mass,
                    speed=float(rec.core_speed),
                    centre=(float(c[0]), float(c[1]), float(c[2])),
                    grabbed=bool(flags & BODY_FLAG_GRABBED),
                    supported=bool(flags & BODY_FLAG_SUPPORT),
                    frozen=int(rec.state) == STATE_FROZEN,
                    pose_active=bool(flags & BODY_FLAG_POSE_ACTIVE),
                    state=int(rec.state),
                    stretch=float(rec.tear_progress),
                )
            )

        # Contacts and pushes from events (one per body and party per tick)
        best: dict[tuple[int, int], ForceSample] = {}
        tears: list[TearSample] = []
        for ev in events:
            if ev.type == EV_TEAR:
                if ev.body in records:
                    tears.append(TearSample(body=int(ev.body), area=float(ev.magnitude), point=tuple(ev.pos)))  # type: ignore[arg-type]
                continue
            if ev.type not in (EV_IMPACT, EV_PROP_IMPACT):
                continue
            body = _soft_body_of(int(ev.a))
            other_code = int(ev.b)
            normal = tuple(float(x) for x in ev.vec)
            if body is None:  # a prop hit a soft body: the body is party b
                body = _soft_body_of(int(ev.b))
                other_code = int(ev.a)
                normal = tuple(-float(x) for x in ev.vec)
            if body is None or body not in records:
                continue
            impulse = float(ev.magnitude)
            if not math.isfinite(impulse) or impulse <= 0.0:
                continue
            other = classify_party(other_code, prop_kinds, body)
            speed = float(ev.param) if math.isfinite(ev.param) else 0.0
            if other in ("floor", "ceiling", "wall"):
                speed = min(speed, self._prev_speed.get(body, 0.0))
            elif (other_code & 0xF0000000) == PARTY_PROP_TAG and (other_code & 0xFFFF) in prop_bound:
                speed = min(speed, prop_bound[other_code & 0xFFFF] + self._prev_speed.get(body, 0.0))
            speed = min(speed, speed_cap)
            force = impulse / dt if dt > 0.0 else 0.0
            sample = ForceSample(
                body=body,
                other=other,
                other_code=other_code,
                impulse=impulse,
                force=force,
                speed=max(0.0, speed),
                point=(float(ev.pos[0]), float(ev.pos[1]), float(ev.pos[2])),
                normal=normal,  # type: ignore[arg-type]
                part=self._part_at(pos, body, ev.pos, parts),
            )
            key = (body, other_code)
            if key not in best or best[key].impulse < impulse:
                best[key] = sample

        # Pushes with no contact party: a jump of the core speed in one tick
        touched = {k[0] for k in best}
        dv_min = float(tun["push_dv_min_ms"])
        guard = float(tun["release_guard_s"])
        for b in bodies:
            if b.grabbed:
                self._last_grabbed[b.body] = float(sim_time)
            released_recently = float(sim_time) - self._last_grabbed.get(b.body, -1e9) <= guard + 1e-9
            prev = self._prev_speed.get(b.body)
            c_now = centres[b.body]
            cvel = None
            if b.body in self._prev_centre and dt > 0.0:
                cvel = (c_now - self._prev_centre[b.body]) / dt
            if (
                prev is not None
                and dt > 0.0
                and self._prev_dt > 0.0
                and not discontinuity
                and b.body not in touched
                and not b.grabbed
                and not released_recently
                and not b.pose_active
                and b.state != STATE_GET_UP
                and (b.speed - prev) >= dv_min
            ):
                dv = b.speed - prev
                n = np.array([0.0, 1.0, 0.0])
                if cvel is not None and b.body in self._prev_cvel:
                    d = cvel - self._prev_cvel[b.body]
                    dn = float(np.linalg.norm(d))
                    if dn > 1e-6:
                        n = d / dn
                best[(b.body, 0)] = ForceSample(
                    body=b.body,
                    other="push",
                    other_code=0,
                    impulse=b.mass * dv,
                    force=b.mass * dv / dt,
                    speed=dv,
                    point=b.centre,
                    normal=(float(n[0]), float(n[1]), float(n[2])),
                    part="torso",
                )
            if cvel is not None:
                self._prev_cvel[b.body] = cvel
            self._prev_centre[b.body] = c_now
            self._prev_speed[b.body] = b.speed
        if dt > 0.0:
            self._prev_dt = dt
        if discontinuity:
            self._prev_cvel.clear()
        self._prop_pos = prop_pos_now
        self._prop_speed = prop_speed_now

        pinned = any(int(m.kind) in (MARKER_PIN, MARKER_ANCHOR) for m in getattr(out, "markers", ()))
        return ForceReport(
            frame=int(frame),
            sim_time=float(sim_time),
            dt=float(dt),
            samples=tuple(best[k] for k in sorted(best)),
            bodies=tuple(bodies),
            tears=tuple(tears),
            gravity=(float(gravity[0]), float(gravity[1]), float(gravity[2])),
            time_scale=float(time_scale),
            pinned=pinned,
            input_seq=int(input_seq),
            discontinuity=discontinuity,
            estimated=self.ESTIMATED,
            act_seq=None if act_seq is None else int(act_seq),
        )

    def _part_at(self, pos: np.ndarray, body: int, point: Sequence[float], parts: Sequence[str]) -> str:
        if self._vbody is None or self._vpart is None or len(pos) == 0:
            return ""
        idx = np.nonzero(self._vbody == body)[0]
        if len(idx) == 0:
            return ""
        p = np.asarray(point, dtype=np.float32).reshape(1, 3)
        d2 = np.sum((pos[idx] - p) ** 2, axis=1)
        part_id = int(self._vpart[idx[int(np.argmin(d2))]])
        name = parts[part_id] if 0 <= part_id < len(parts) else ""
        return PART_GROUPS.get(name, name)


# ---------------------------------------------------------------------------
# 2. The reward function
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Reward:
    """Money for one act, with the physics numbers that earned it."""

    body: int
    reasons: int  # REWARD_* flags
    amount_cents: int
    point: Vec3
    force: float = 0.0  # N
    impulse: float = 0.0  # N·s
    speed: float = 0.0  # m/s
    energy: float = 0.0  # J
    stretch: float = 0.0
    area: float = 0.0  # m²
    combo: int = 0
    fresh: float = 1.0
    discoveries: tuple[str, ...] = ()
    records: tuple[str, ...] = ()
    label: str = ""  # the act's signature, for logs and tests
    # What the ramp needs (server/ramp.py): the parts of the act
    kind: str = "hit"  # "hit" | "push" | "stretch" | "tear" | "flight" | "goal" | "star" | "rank"
    other: str = ""
    part: str = ""
    direction: str = ""
    contexts: tuple[str, ...] = ()
    juggle: int = 0
    weight: float = 1.0  # echo share times attention: how much of this act the player did
    size: int = 0  # 0..7, the size of the hit (the pop grows with it)
    note: str = ""  # a goal's text, a book entry, a rank


@dataclass(slots=True)
class Profile:
    """What the player keeps: records, discoveries, owned items, unknown fields."""

    records: dict[str, float] = field(default_factory=dict)
    discoveries: list[str] = field(default_factory=list)
    owned: list[int] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)
    version: int = ECONOMY_VERSION  # the newest save version seen: a save is never written older

    def has(self, key: str) -> bool:
        return key in self.discoveries


@dataclass(slots=True)
class _Episode:
    body: int
    other: str
    other_code: int
    start: float
    last: float
    eligible: bool
    air: float  # free flight before the contact, s
    contexts: tuple[str, ...]
    impulse: float = 0.0
    force: float = 0.0
    speed: float = 0.0
    wsum: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    normal: Vec3 = (0.0, 1.0, 0.0)
    part: str = ""
    done: bool = False
    touched: bool = True


@dataclass(slots=True)
class _Stretch:
    start: float
    peak: float
    contexts: tuple[str, ...]
    point: Vec3


def direction_bucket(normal: Sequence[float]) -> str:
    """Where a push came from, by the main axis of the normal into the body."""
    x, y, z = (float(normal[0]), float(normal[1]), float(normal[2]))
    ax = max((abs(x), 0), (abs(y), 1), (abs(z), 2))[1]
    if ax == 1:
        return "below" if y > 0.0 else "above"
    if ax == 0:
        return "left" if x > 0.0 else "right"
    return "front" if z < 0.0 else "back"


def discovery_name(key: str) -> str:
    """Human name of a discovery key. Unknown keys keep their key as the name."""
    kind, _, rest = key.partition(":")
    if kind == "hit":
        other, _, part = rest.partition(":")
        if other == "push":
            return f"A push to the {PART_NAMES.get(part, part).lower()}"
        return f"{PART_NAMES.get(part, part.title())} vs {OTHER_NAMES.get(other, other)}"
    if kind == "ctx":
        return CONTEXT_NAMES.get(rest, rest)
    if kind == "with":
        other, _, ctx = rest.partition(":")
        name = f"{OTHER_NAMES.get(other, other)} {CONTEXT_PHRASES.get(ctx, ctx)}"
        return name[:1].upper() + name[1:]
    if kind == "feat":
        return FEATS[rest][0] if rest in FEATS else rest
    return key


def discovery_catalogue() -> list[str]:
    """Every discovery key known today. A new prop kind adds its own keys at play."""
    keys: list[str] = []
    others = ["floor", "ceiling", "wall", "ball", "crate", "bowling_ball", "bat", "buddy", "push"]
    parts = ["head", "torso", "pelvis", "arm", "leg"]
    for o in others:
        for p in parts:
            keys.append(f"hit:{o}:{p}")
    keys += [f"ctx:{c}" for c in CONTEXT_NAMES]
    keys += [f"with:{o}:{c}" for o in others for c in CONTEXT_PHRASES]
    return keys


def challenge_keys() -> list[str]:
    return [f"feat:{f}" for f in FEATS]


class RewardEngine:
    """The reward function and its short-term state (episodes, repeats, combos).

    ``step(report, profile)`` returns the rewards of one tick and updates the
    profile's records and discoveries. Deterministic.
    """

    def __init__(self, tuning: Mapping[str, float], records: Mapping[str, tuple[str, float, float]] | None = None) -> None:
        self.t = tuning
        self.record_table = records if records is not None else records_table(tuning)
        # The pay factor of the ramp and the combo rules of the "Longer combos" upgrade
        self.pay_factor = 1.0
        self.combo_window = float(tuning["combo_window_s"])
        self.combo_step = float(tuning["combo_step"])
        self.combo_max = float(tuning["combo_max"])
        self.reset()

    def reset(self) -> None:
        self._act: int | None = None
        self._echo: dict[int, int] = {}
        self._episodes: dict[tuple[int, int], _Episode] = {}
        self._repeat: dict[tuple[str, ...], tuple[float, float]] = {}
        self._combo: dict[int, tuple[int, float]] = {}
        self._juggle: dict[int, int] = {}
        self._last_supported: dict[int, float] = {}
        self._last_bound: dict[int, float] = {}
        self._stretch: dict[int, _Stretch] = {}
        self._flight: dict[int, float] = {}
        self._impulses: dict[int, list[tuple[float, float]]] = {}
        self._last_input_seq: int | None = None
        self._last_activity: float = 0.0
        self._now: float = 0.0

    # -- helpers ---------------------------------------------------------

    def attention(self, now: float) -> float:
        idle = now - self._last_activity - float(self.t["attention_grace_s"])
        if idle <= 0.0:
            return 1.0
        return 0.5 ** (idle / max(1e-6, float(self.t["attention_half_life_s"])))

    def _repeat_count(self, key: tuple[str, ...], now: float) -> float:
        entry = self._repeat.get(key)
        if entry is None:
            return 0.0
        count, last = entry
        half = max(1e-6, float(self.t["repeat_half_life_s"]))
        return count * 0.5 ** (max(0.0, now - last) / half)

    def _bump(self, key: tuple[str, ...], now: float) -> None:
        self._repeat[key] = (self._repeat_count(key, now) + 1.0, now)

    def freshness(self, levels: Sequence[tuple[str, ...]], now: float) -> float:
        w = (
            float(self.t["repeat_weight_other"]),
            float(self.t["repeat_weight_part"]),
            float(self.t["repeat_weight_exact"]),
        )
        s = sum(wi * self._repeat_count(k, now) for wi, k in zip(w, levels))
        return math.exp(-s)

    def _contexts(self, report: ForceReport, b: BodySample | None, air: float) -> tuple[str, ...]:
        ctx: list[str] = []
        if air >= float(self.t["air_min_s"]):
            ctx.append("air")
        if b is not None and b.grabbed:
            ctx.append("held")
        if report.pinned:
            ctx.append("pinned")
        if b is not None and b.frozen:
            ctx.append("frozen")
        g = report.gravity
        if support_plane(g) is None:
            ctx.append("zero_g")
        elif g[1] > 1.5:
            ctx.append("flipped")
        if report.time_scale < 0.95:
            ctx.append("slow")
        return tuple(ctx)

    def _discover(self, key: str, profile: Profile, found: list[str]) -> float:
        if profile.has(key):
            return 0.0
        profile.discoveries.append(key)
        found.append(key)
        kind = key.split(":", 1)[0]
        if kind in ("hit", "with"):
            return float(self.t["discovery_hit_dollars"])
        if kind == "ctx":
            return float(self.t["discovery_context_dollars"])
        return float(self.t["discovery_feat_dollars"])

    def _record(self, name: str, value: float, profile: Profile, beaten: list[str]) -> float:
        if name not in self.record_table or not math.isfinite(value):
            return 0.0
        _unit, floor, rate = self.record_table[name]
        old = float(profile.records.get(name, 0.0))
        if value <= old:
            return 0.0
        profile.records[name] = round(float(value), 4)
        beaten.append(name)
        ref = max(old, floor)
        if value <= ref or ref <= 0.0:
            return 0.0
        return math.log2(value / ref) * rate

    # -- the tick --------------------------------------------------------

    def step(self, report: ForceReport, profile: Profile) -> list[Reward]:
        t = self.t
        now = float(report.sim_time)
        self._now = now
        if self._last_input_seq is None or report.input_seq != self._last_input_seq:
            self._last_input_seq = report.input_seq
            self._last_activity = now
        act = report.input_seq if report.act_seq is None else report.act_seq
        if act != self._act:  # a new act of the player: hits pay in full again
            self._act = act
            self._echo.clear()
        if report.discontinuity:
            self._episodes.clear()
            self._stretch.clear()
        attention = self.attention(now)
        sp = support_plane(report.gravity)
        sp_name = None if sp is None else ("floor" if sp == 0 else "ceiling")
        bodies = {b.body: b for b in report.bodies}

        # Flight before this tick, then this tick's support and grab state.
        unsupported_before: dict[int, float] = {}
        free_before: dict[int, float] = {}
        for bid, b in bodies.items():
            # A body seen for the first time counts its flight from now.
            unsupported_before[bid] = now - self._last_supported.setdefault(bid, now)
            free_before[bid] = now - self._last_bound.setdefault(bid, now)
            if b.supported:
                self._last_supported[bid] = now
                self._juggle[bid] = 0
            if b.supported or b.grabbed:
                self._last_bound[bid] = now
            if b.grabbed:
                self._juggle[bid] = 0

        rewards: list[Reward] = []
        # Flights: off the ground and not held. A wall or a prop does not end one.
        for bid in sorted(bodies):
            b = bodies[bid]
            start = self._flight.get(bid)
            if b.supported or b.grabbed:
                if start is not None:
                    del self._flight[bid]
                    if now - start >= float(t["flight_min_s"]):
                        r = self._pay_flight(b, now - start, profile, attention)
                        if r is not None:
                            rewards.append(r)
            elif start is None:
                self._flight[bid] = now
        gap = float(t["contact_gap_s"])
        window = float(t["hit_window_s"])
        for ep in self._episodes.values():
            ep.touched = False

        # Contacts: open or extend one episode per (body, party).
        hard_others: dict[int, set[str]] = {}
        for s in report.samples:
            key = (s.body, s.other_code)
            ep = self._episodes.get(key)
            if ep is not None and now - ep.last > gap + 1e-9:
                ep = None
            if ep is None:
                b = bodies.get(s.body)
                eligible = True
                if s.other == sp_name and unsupported_before.get(s.body, 0.0) < float(t["landing_air_min_s"]):
                    eligible = False
                air = free_before.get(s.body, 0.0)
                ep = _Episode(
                    body=s.body,
                    other=s.other,
                    other_code=s.other_code,
                    start=now,
                    last=now,
                    eligible=eligible,
                    air=air,
                    contexts=self._contexts(report, b, air),
                    normal=s.normal,
                    part=s.part,
                )
                self._episodes[key] = ep
            ep.last = now
            ep.touched = True
            if not ep.done and now - ep.start <= window + 1e-9:
                ep.impulse += s.impulse
                ep.force = max(ep.force, s.force)
                ep.speed = max(ep.speed, s.speed)
                for i in range(3):
                    ep.wsum[i] += s.point[i] * s.impulse
                if s.impulse >= ep.impulse * 0.5:
                    ep.normal = s.normal
                    if s.part:
                        ep.part = s.part
            if s.force >= float(t["squeeze_force_n"]) and s.other != "push":
                hard_others.setdefault(s.body, set()).add(s.other if s.other != "wall" else f"wall{s.other_code}")
            self._last_bound[s.body] = now

        # Close the hits whose window ended or whose contact stopped.
        for key in sorted(self._episodes):
            ep = self._episodes[key]
            if not ep.done and (not ep.touched or now - ep.start >= window - 1e-9):
                ep.done = True
                r = self._pay_hit(ep, report, profile, sp_name, attention)
                if r is not None:
                    rewards.append(r)
        for key in [k for k, ep in self._episodes.items() if ep.done and now - ep.last > gap + 1e-9]:
            del self._episodes[key]

        # A squeeze: two different parties push hard on one body in one tick.
        for bid in sorted(hard_others):
            if len(hard_others[bid]) >= 2 and not profile.has("feat:squeeze"):
                found: list[str] = []
                bonus = self._discover("feat:squeeze", profile, found) * attention * self.pay_factor
                b = bodies.get(bid)
                if bonus > 0.0 and b is not None:
                    rewards.append(
                        Reward(
                            body=bid,
                            reasons=REWARD_HIT | REWARD_NEW_WAY,
                            amount_cents=int(round(bonus * 100)),
                            point=b.centre,
                            discoveries=tuple(found),
                            label="squeeze",
                            kind="hit",
                            weight=attention,
                            size=3,
                        )
                    )

        # Stretch episodes.
        for bid in sorted(bodies):
            r = self._step_stretch(bodies[bid], report, profile, attention)
            if r is not None:
                rewards.append(r)

        # Tears.
        for tear in report.tears:
            r = self._pay_tear(tear, report, profile, attention)
            if r is not None:
                rewards.append(r)
        return rewards

    def _pay_hit(
        self,
        ep: _Episode,
        report: ForceReport,
        profile: Profile,
        sp_name: str | None,
        attention: float,
    ) -> Reward | None:
        t = self.t
        now = self._now
        if not ep.eligible or ep.force < float(t["force_floor_n"]) or ep.speed < float(t["speed_floor_ms"]):
            return None
        kind = "push" if ep.other == "push" else "hit"
        part = ep.part or "body"
        direction = direction_bucket(ep.normal)
        levels = (
            (kind, ep.other),
            (kind, ep.other, part),
            (kind, ep.other, part, direction, *ep.contexts),
        )
        fresh = self.freshness(levels, now)
        base = float(t["base_dollars"]) * (ep.force / float(t["force_ref_n"])) ** float(t["force_exponent"])

        # Echo: a hit with no new act of the player since echo_free hits (Boop bouncing on by itself)
        n_echo = self._echo.get(ep.body, 0)
        self._echo[ep.body] = n_echo + 1
        free = int(t["echo_free"])
        echo = 1.0 if n_echo < free else float(t["echo_share"]) ** (n_echo - free + 1)

        # Combo (a landing on the support plane is not part of one; an echo keeps it, does not grow it)
        count = 1
        if ep.other != sp_name:
            count, last = self._combo.get(ep.body, (0, -1e9))
            if now - last <= self.combo_window:
                if fresh >= float(t["combo_fresh_min"]) and echo >= 1.0:
                    count += 1
            else:
                count = 1
            self._combo[ep.body] = (count, now)
        combo_mult = min(self.combo_max, 1.0 + self.combo_step * (count - 1))

        # Airtime and juggles (an echo is not a juggle)
        air_mult = 1.0
        if ep.air >= float(t["air_min_s"]):
            air_mult = 1.0 + float(t["air_rate_per_s"]) * min(ep.air, float(t["air_max_s"]))
        juggle = 0
        if "air" in ep.contexts and ep.other != sp_name and echo >= 1.0:
            juggle = self._juggle.get(ep.body, 0) + 1
            self._juggle[ep.body] = juggle

        amount = base * fresh * combo_mult * air_mult * echo

        found: list[str] = []
        beaten: list[str] = []
        bonus = 0.0
        if echo >= 1.0:  # an echo finds no new way: the room did it, not the player
            bonus += self._discover(f"hit:{ep.other}:{part if part != 'body' else 'torso'}", profile, found)
            for c in ep.contexts:
                bonus += self._discover(f"ctx:{c}", profile, found)
                if c in CONTEXT_PHRASES:  # two tools, or a tool and a law, together
                    bonus += self._discover(f"with:{ep.other}:{c}", profile, found)
        rec = 0.0
        rec += self._record("force_n", ep.force, profile, beaten)
        rec += self._record("impulse_ns", ep.impulse, profile, beaten)
        rec += self._record("speed_ms", ep.speed, profile, beaten)
        if ep.air >= float(t["air_min_s"]):
            rec += self._record("air_s", ep.air, profile, beaten)
        if count >= 2:
            rec += self._record("combo", float(count), profile, beaten)
        if juggle >= 2:
            rec += self._record("juggle", float(juggle), profile, beaten)
        keep = max(float(t["impulse_window_s"]), float(t["impulse_long_window_s"]))
        log = [(ts, j) for ts, j in self._impulses.get(ep.body, []) if now - ts < keep]
        log.append((now, ep.impulse * echo))
        self._impulses[ep.body] = log
        short = [j for ts, j in log if now - ts < float(t["impulse_window_s"])]
        if len(short) >= 2:
            rec += self._record("impulse_3s", sum(short), profile, beaten)
        if len(log) >= 2:
            rec += self._record("impulse_10s", sum(j for _ts, j in log), profile, beaten)
        bonus += min(rec, float(t["record_max_dollars_per_act"])) * echo

        for lv in levels:
            self._bump(lv, now)

        total = (amount + bonus) * attention * self.pay_factor
        cents = int(round(total * 100.0))
        if cents <= 0:
            return None
        reasons = REWARD_PUSH if kind == "push" else REWARD_HIT
        if found:
            reasons |= REWARD_NEW_WAY
        if beaten:
            reasons |= REWARD_RECORD
        if count >= 2:
            reasons |= REWARD_COMBO
        if air_mult > 1.0:
            reasons |= REWARD_AIR
        if fresh < 0.5:
            reasons |= REWARD_TIRED
        if attention < 0.999:
            reasons |= REWARD_IDLE
        w = ep.impulse if ep.impulse > 0.0 else 1.0
        point = (ep.wsum[0] / w, ep.wsum[1] / w, ep.wsum[2] / w)
        return Reward(
            body=ep.body,
            reasons=reasons,
            amount_cents=cents,
            point=point,
            force=ep.force,
            impulse=ep.impulse,
            speed=ep.speed,
            energy=0.5 * ep.impulse * ep.speed,
            combo=count,
            fresh=fresh,
            discoveries=tuple(found),
            records=tuple(beaten),
            label="/".join(levels[2]),
            kind=kind,
            other=ep.other,
            part=part if part != "body" else "torso",
            direction=direction,
            contexts=tuple(ep.contexts),
            juggle=juggle,
            weight=echo * attention,
            size=hit_size(ep.force, float(t["force_ref_n"])),
        )

    def _pay_flight(self, b: BodySample, seconds: float, profile: Profile, attention: float) -> Reward | None:
        """A flight ended: it pays only a record or a challenge, never by itself."""
        found: list[str] = []
        beaten: list[str] = []
        rec = self._record("flight_s", seconds, profile, beaten)
        bonus = min(rec, float(self.t["record_max_dollars_per_act"]))
        cents = int(round(bonus * attention * self.pay_factor * 100.0))
        if cents <= 0:
            return None
        reasons = REWARD_AIR
        if found:
            reasons |= REWARD_NEW_WAY
        if beaten:
            reasons |= REWARD_RECORD
        if attention < 0.999:
            reasons |= REWARD_IDLE
        return Reward(
            body=b.body,
            reasons=reasons,
            amount_cents=cents,
            point=b.centre,
            discoveries=tuple(found),
            records=tuple(beaten),
            label=f"flight/{seconds:.2f}",
            kind="flight",
            weight=attention,
        )

    def _step_stretch(self, b: BodySample, report: ForceReport, profile: Profile, attention: float) -> Reward | None:
        t = self.t
        now = self._now
        stretch = min(float(b.stretch), float(t["stretch_cap"])) if math.isfinite(b.stretch) else 0.0
        ep = self._stretch.get(b.body)
        if ep is None:
            if stretch >= float(t["stretch_start"]):
                self._stretch[b.body] = _Stretch(
                    start=now,
                    peak=stretch,
                    contexts=self._contexts(report, b, 0.0),
                    point=b.centre,
                )
            return None
        if stretch > ep.peak:
            ep.peak = stretch
            ep.point = b.centre
        if stretch >= float(t["stretch_end"]):
            return None
        del self._stretch[b.body]
        start = float(t["stretch_start"])
        units = min(float(t["stretch_max_units"]), max(0.0, (ep.peak - start) / max(1e-6, 1.0 - start)))
        bucket = f"{min(9, int(ep.peak * 10))}"
        levels = (("stretch",), ("stretch", *ep.contexts), ("stretch", *ep.contexts, bucket))
        fresh = self.freshness(levels, now)
        # Echo: a stretch with no new act of the player (a prop stuck inside Boop) pays like a hit echo
        n_echo = self._echo.get(b.body, 0)
        self._echo[b.body] = n_echo + 1
        free = int(t["echo_free"])
        echo = 1.0 if n_echo < free else float(t["echo_share"]) ** (n_echo - free + 1)
        amount = float(t["stretch_dollars"]) * units * fresh * echo
        found: list[str] = []
        beaten: list[str] = []
        bonus = self._record("stretch", ep.peak, profile, beaten) * echo
        for lv in levels:
            self._bump(lv, now)
        cents = int(round((amount + bonus) * attention * self.pay_factor * 100.0))
        if cents <= 0:
            return None
        reasons = REWARD_STRETCH
        if found:
            reasons |= REWARD_NEW_WAY
        if beaten:
            reasons |= REWARD_RECORD
        if fresh < 0.5:
            reasons |= REWARD_TIRED
        if attention < 0.999:
            reasons |= REWARD_IDLE
        return Reward(
            body=b.body,
            reasons=reasons,
            amount_cents=cents,
            point=ep.point,
            stretch=ep.peak,
            energy=float(b.strain_energy or 0.0),
            fresh=fresh,
            discoveries=tuple(found),
            records=tuple(beaten),
            label="/".join(levels[2]),
            kind="stretch",
            contexts=tuple(ep.contexts),
            weight=attention * echo,
            size=2,
        )

    def _pay_tear(self, tear: TearSample, report: ForceReport, profile: Profile, attention: float) -> Reward | None:
        now = self._now
        levels = (("tear",), ("tear",), ("tear",))
        fresh = self.freshness(levels[:1], now)
        area_cm2 = max(0.0, tear.area) * 1e4
        amount = float(self.t["tear_dollars_per_cm2"]) * area_cm2 * fresh
        found: list[str] = []
        bonus = self._discover("feat:tear", profile, found)
        self._bump(levels[0], now)
        cents = int(round((amount + bonus) * attention * self.pay_factor * 100.0))
        if cents <= 0:
            return None
        reasons = REWARD_TEAR | (REWARD_NEW_WAY if found else 0)
        return Reward(
            body=tear.body,
            reasons=reasons,
            amount_cents=cents,
            point=tear.point,
            area=tear.area,
            fresh=fresh,
            discoveries=tuple(found),
            label="tear",
            kind="tear",
            weight=attention,
            size=4,
        )


# ---------------------------------------------------------------------------
# 3. Ledger and shop
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Ledger:
    """Money in whole cents. Never negative."""

    balance_cents: int = 0
    earned_cents: int = 0
    spent_cents: int = 0

    def credit(self, cents: int) -> None:
        if cents > 0:
            self.balance_cents = min(MAX_MONEY_CENTS, self.balance_cents + cents)
            self.earned_cents = min(MAX_MONEY_CENTS, self.earned_cents + cents)

    def debit(self, cents: int) -> bool:
        if cents < 0 or cents > self.balance_cents:
            return False
        self.balance_cents -= cents
        self.spent_cents = min(MAX_MONEY_CENTS, self.spent_cents + cents)
        return True


@dataclass(frozen=True, slots=True)
class ShopItem:
    """One registry entry: a way to apply force that money can buy."""

    id: int
    name: str
    tier: int
    kind: str  # "pointer" | "command" (how it is used, PROTOCOL.md §2.9)
    category: str  # "tool" | "toy" | "law" (later: "material", "room", "cosmetic")
    price: int  # whole dollars; 0 = owned from the start
    hint: str
    icon: str
    available: bool = True  # False: planned, shown on the ladder, not for sale yet

    def to_json(self, owned: bool) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "tier": self.tier,
            "category": self.category,
            "price": self.price,
            "hint": self.hint,
            "icon": self.icon,
            "owned": bool(owned),
            "available": self.available,
        }


class Catalog:
    """The shop: one ``ShopItem`` for each tool the backend offers.

    A tool needs one record in the backend's tool list (``HELLO.tools``) to be
    in the shop, at the price of its tier. A record in ``SHOP`` sets its own
    price, hint, icon or category. No reward code knows any tool.
    """

    def __init__(self, items: Iterable[ShopItem]) -> None:
        self.items: dict[int, ShopItem] = {it.id: it for it in items}

    @classmethod
    def from_tools(
        cls,
        tools: Iterable[Mapping[str, Any]],
        shop: Mapping[str, Mapping[str, Any]] = SHOP,
        tier_prices: Mapping[int, int] = TIER_PRICES,
    ) -> Catalog:
        items: list[ShopItem] = []
        for t in tools:
            tid = int(t["id"])
            name = str(t.get("name", f"tool_{tid}"))
            tier = int(t.get("tier", 1))
            kind = str(t.get("kind", "pointer"))
            over = shop.get(name, {})
            price = int(over.get("price", t.get("price", tier_prices.get(tier, 1000 * tier))))
            items.append(
                ShopItem(
                    id=tid,
                    name=name,
                    tier=tier,
                    kind=kind,
                    category=str(over.get("category", t.get("category", "law" if kind == "command" else "tool"))),
                    price=max(0, price),
                    hint=str(over.get("hint", t.get("hint", ""))),
                    icon=str(over.get("icon", t.get("icon", name))),
                )
            )
        offered = {it.name for it in items}
        used = {it.id for it in items}
        for name, over in shop.items():
            pid = over.get("planned_id")
            if pid is None or name in offered or int(pid) in used:
                continue
            items.append(
                ShopItem(
                    id=int(pid),
                    name=name,
                    tier=int(over.get("tier", 5)),
                    kind="planned",
                    category=str(over.get("category", "tool")),
                    price=max(0, int(over.get("price", 0))),
                    hint=str(over.get("hint", "")),
                    icon=str(over.get("icon", name)),
                    available=False,
                )
            )
        return cls(items)

    def free_ids(self) -> set[int]:
        return {i for i, it in self.items.items() if it.price == 0 and it.available}

    def ordered(self) -> list[ShopItem]:
        return sorted(self.items.values(), key=lambda it: (it.price, it.tier, it.id))

    def next_to_buy(self, owned: set[int]) -> ShopItem | None:
        for it in self.ordered():
            if it.id not in owned and it.available:
                return it
        return None


# ---------------------------------------------------------------------------
# 4. The economy object the server core holds
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class TickEconomy:
    events: list[EventRecord]
    scene_dirty: bool
    rewards: list[Reward]  # the acts of physics that paid
    prizes: list[Reward] = field(default_factory=list)  # the ramp's prizes: goals, stars, ranks
    news: list[News] = field(default_factory=list)  # something new: goal, star, rank, record


@dataclass(slots=True)
class CommandResult:
    ok: bool
    error: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    events: list[EventRecord] = field(default_factory=list)
    scene_dirty: bool = False
    unlocked: list[int] | None = None  # the new unlock list, when it changed


ECONOMY_COMMANDS = frozenset({"buy", "restore_economy"})

# The u32 field `b` of a reward event holds the balance in cents up to this.
# Above it the field holds this value, and the client adds `magnitude` to the
# money of the last SCENE (docs/PROTOCOL.md §9).
BALANCE_FIELD_MAX = 0xFFFFFFFF


def reward_event(r: Reward, balance_cents: int) -> EventRecord:
    """Encode a reward as event type 12 (PROTOCOL.md §6.1 and §9)."""
    combo = max(0, min(255, int(r.combo)))
    fresh = max(0, min(255, int(round(r.fresh * 255.0))))
    size = max(0, min(7, int(r.size)))
    a = (r.reasons & 0x1FFF) | (size << REWARD_TIER_SHIFT) | (combo << REWARD_COMBO_SHIFT) | (fresh << REWARD_FRESH_SHIFT)
    if r.reasons & REWARD_STRETCH:
        vec = (float(r.stretch), 0.0, float(r.energy))
    elif r.reasons & REWARD_TEAR:
        vec = (float(r.area), 0.0, 0.0)
    else:
        vec = (float(r.impulse), float(r.speed), float(r.energy))
    return EventRecord(
        type=EV_REWARD,
        body=max(0, min(255, int(r.body))),
        a=a & 0xFFFFFFFF,
        b=max(0, min(BALANCE_FIELD_MAX, int(balance_cents))),
        pos=(float(r.point[0]), float(r.point[1]), float(r.point[2])),
        vec=vec,
        magnitude=r.amount_cents / 100.0,
        param=float(r.force),
    )


_NEWS_REASON = {"goal": REWARD_GOAL, "star": REWARD_STAR | REWARD_RECORD, "rank": REWARD_RANK}


class Economy:
    """Money earned from physics and spent on more ways to apply force, inside the ramp.

    The server owns this state (PROTOCOL.md §2.6: the server owns unlocks).
    ``limits`` is HELLO.limits of the backend, ``boosts`` the names of the
    boosts that the backend can apply (``set_boosts``), ``offers`` what the
    backend offers for the places of coming features (server/ramp.py).
    """

    def __init__(
        self,
        tools: Iterable[Mapping[str, Any]],
        *,
        tuning: Mapping[str, float] | None = None,
        shop: Mapping[str, Mapping[str, Any]] | None = None,
        topology_fn: Callable[[], Any] | None = None,
        report_fn: Callable[..., ForceReport | None] | None = None,
        limits: Mapping[str, Any] | None = None,
        boosts: Iterable[str] = (),
        offers: Iterable[str] = (),
        ramp: Mapping[str, float] | None = None,
    ) -> None:
        unknown = set(tuning or {}) - set(TUNING)
        if unknown:
            raise ValueError(f"unknown tuning keys: {sorted(unknown)}")
        self.tuning: dict[str, float] = {**TUNING, **(tuning or {})}
        self.records_table = records_table(self.tuning)
        self.catalog = Catalog.from_tools(tools, shop if shop is not None else SHOP)
        self.builder = ForceReportBuilder(self.tuning, topology_fn)
        self.report_fn = report_fn
        self.engine = RewardEngine(self.tuning, self.records_table)
        self.limits = dict(limits or {})
        self.boost_names = frozenset(boosts)
        self.offers = frozenset(offers)
        self.ramp_tuning = dict(ramp or {})
        self.reset()

    def reset(self) -> None:
        """Fresh player: no money, no records, no discoveries, rank 0 (``test_seed``)."""
        self.ledger = Ledger()
        self.profile = Profile()
        self.ramp = Ramp(self.tuning, limits=self.limits, boosts=self.boost_names, offers=self.offers, ramp=self.ramp_tuning)
        self.range = RangeProgress()  # the Range's kit, walls, feats and runs (server/range_progress.py)
        self.range_last: dict[str, Any] | None = None  # the pay lines of the last Range run (the card)
        self.engine.reset()
        self.builder.reset()
        self.restored = False
        self.sandbox_seen = False
        self._scene_pending = False
        self._last_scene_time = -1e9
        self.last_report: ForceReport | None = None
        self.last_news: list[News] = []
        self._last_run_act: int | None = None
        self.boosts_dirty = True
        self.errors = 0
        self.last_error = ""
        self._sync_engine()

    def _sync_engine(self) -> None:
        """The ramp's pay factor and combo rules into the reward function."""
        self.engine.pay_factor = self.ramp.pay_factor()
        self.engine.combo_window = self.ramp.combo_window(float(self.tuning["combo_window_s"]))
        self.engine.combo_step = self.ramp.combo_step(float(self.tuning["combo_step"]))
        self.engine.combo_max = self.ramp.combo_max(float(self.tuning["combo_max"]))

    def owned_names(self, unlocked: Iterable[int] = ()) -> set[str]:
        have = set(unlocked) | set(self.profile.owned) | self.catalog.free_ids()
        return {self.catalog.items[i].name for i in have if i in self.catalog.items}

    def ways_left(self) -> int:
        found = {d for d in self.profile.discoveries if not d.startswith("feat:")}
        return max(0, len(set(discovery_catalogue()) - found))

    def boosts(self) -> dict[str, float]:
        """What the backend applies (``set_boosts``): scales and times, clamped there to its limits."""
        return {**self.ramp.boosts_now(), **self.range.boosts()}

    # -- per tick --------------------------------------------------------

    def on_tick(
        self,
        out: Any,
        events: Sequence[EventRecord],
        *,
        frame: int,
        sim_time: float,
        dt: float,
        gravity: Sequence[float],
        time_scale: float,
        parts: Sequence[str],
        input_seq: int,
        sandbox: bool,
        act_seq: int | None = None,
        unlocked: Iterable[int] = (),
    ) -> TickEconomy:
        """Pay for one tick. A fault here never stops the physics: it is counted."""
        try:
            return self._on_tick(
                out,
                events,
                frame=frame,
                sim_time=sim_time,
                dt=dt,
                gravity=gravity,
                time_scale=time_scale,
                parts=parts,
                input_seq=input_seq,
                sandbox=sandbox,
                act_seq=act_seq,
                unlocked=unlocked,
            )
        except Exception as exc:  # the game layer must not break the simulation
            self.errors += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            return TickEconomy(events=[], scene_dirty=False, rewards=[])

    def _on_tick(
        self,
        out: Any,
        events: Sequence[EventRecord],
        *,
        frame: int,
        sim_time: float,
        dt: float,
        gravity: Sequence[float],
        time_scale: float,
        parts: Sequence[str],
        input_seq: int,
        sandbox: bool,
        act_seq: int | None,
        unlocked: Iterable[int],
    ) -> TickEconomy:
        report = None
        if self.report_fn is not None:
            report = self.report_fn(out, events)
            if report is not None and report.act_seq is None and act_seq is not None:
                report = dataclass_replace(report, act_seq=int(act_seq))
        if report is None:
            report = self.builder.build(
                out,
                events,
                frame=frame,
                sim_time=sim_time,
                dt=dt,
                gravity=gravity,
                time_scale=time_scale,
                parts=parts,
                input_seq=input_seq,
                act_seq=act_seq,
            )
        self.last_report = report
        if sandbox:
            # Sandbox is free play: no money, no records, no discoveries, no ramp.
            if not self.sandbox_seen:
                self.sandbox_seen = True
                self.engine.reset()
                self.ramp.reset_session()
            return TickEconomy(events=[], scene_dirty=False, rewards=[])
        if self.sandbox_seen:
            self.sandbox_seen = False
            self.engine.reset()
            self.ramp.reset_session()
        return self.apply_report(report, unlocked)

    def apply_report(self, report: ForceReport, unlocked: Iterable[int] = ()) -> TickEconomy:
        """Pay the rewards of one force report, then move the ramp. Pure function of the report stream."""
        n_disc = len(self.profile.discoveries)
        old_records = dict(self.profile.records)
        self._sync_engine()
        rewards = self.engine.step(report, self.profile)
        now = float(report.sim_time)
        self.ramp.on_time(now, self.engine.attention(now) >= 0.999)
        evs: list[EventRecord] = []
        news_all: list[News] = []
        owned: set[str] | None = None
        prizes: list[Reward] = []
        for r in rewards:
            self.ledger.credit(r.amount_cents)
            evs.append(reward_event(r, self.ledger.balance_cents))
            if owned is None:
                owned = self.owned_names(unlocked)
            act = Act(
                kind=r.kind,
                other=r.other,
                part=r.part,
                direction=r.direction,
                contexts=r.contexts,
                force=r.force,
                impulse=r.impulse,
                combo=r.combo,
                juggle=r.juggle,
                new_ways=sum(1 for d in r.discoveries if not d.startswith("feat:")),
                weight=r.weight,
                dollars=r.amount_cents / 100.0,
            )
            news = self.ramp.on_act(act, now, owned, self.ways_left(), self.profile.records)
            if r.records:
                news_all.append(News("record", r.records[0], ", ".join(r.records)))
            for n in news:
                news_all.append(n)
                prize = self._prize(n, r.point, r.body)
                if prize is not None:
                    self.ledger.credit(prize.amount_cents)
                    evs.append(reward_event(prize, self.ledger.balance_cents))
                    prizes.append(prize)
            self._sync_engine()
        self.last_news = news_all
        dirty = False
        if len(self.profile.discoveries) != n_disc or any(n.kind in ("goal", "star", "rank") for n in news_all):
            dirty = True
        elif self.profile.records != old_records or rewards:
            self._scene_pending = True
        if self._scene_pending and (
            report.sim_time - self._last_scene_time >= float(self.tuning["records_scene_interval_s"])
        ):
            dirty = True
        if dirty:
            self._scene_pending = False
            self._last_scene_time = report.sim_time
        return TickEconomy(events=evs, scene_dirty=dirty, rewards=rewards, prizes=prizes, news=news_all)

    def _prize(self, n: News, point: Vec3, body: int) -> Reward | None:
        reason = _NEWS_REASON.get(n.kind)
        if reason is None:
            return None
        cents = int(round(max(0.0, n.dollars) * 100.0))
        if cents <= 0:
            return None
        return Reward(
            body=body,
            reasons=reason,
            amount_cents=cents,
            point=point,
            kind=n.kind,
            note=n.text,
            size=7 if n.kind == "rank" else 5,
            label=f"{n.kind}/{n.key}",
        )

    # -- runs ------------------------------------------------------------

    def on_run(
        self,
        record: Any,
        *,
        sim_time: float,
        act_seq: int | None = None,
        sandbox: bool = False,
        unlocked: Iterable[int] = (),
    ) -> TickEconomy:
        """Pay one run of a mode such as the Range (PROTOCOL.md §9.6). A fault never stops the physics.

        ``record`` is ``{"mode": "range", "measures": {name: value | [value, unit]
        | {"value": v, "unit": u}}, "point": [x, y, z]}``. Any measure name works:
        server/ramp.py gives it a book entry, goals and pay with no code for it.
        One act pays one run: a second record with the same act pays nothing.
        """
        try:
            return self._on_run(record, sim_time=sim_time, act_seq=act_seq, sandbox=sandbox, unlocked=unlocked)
        except Exception as exc:  # the game layer must not break the simulation
            self.errors += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            return TickEconomy(events=[], scene_dirty=False, rewards=[])

    def _on_run(
        self, record: Any, *, sim_time: float, act_seq: int | None, sandbox: bool, unlocked: Iterable[int]
    ) -> TickEconomy:
        parsed = parse_run_record(record)
        if parsed is None or sandbox:
            return TickEconomy(events=[], scene_dirty=False, rewards=[])
        mode, measures, units, point = parsed
        if act_seq is not None:
            if act_seq == self._last_run_act:
                return TickEconomy(events=[], scene_dirty=False, rewards=[])
            self._last_run_act = act_seq
        if mode == "range":
            return self._on_range_run(record, point, measures, units, float(sim_time), unlocked)
        now = float(sim_time)
        self.ramp.on_time(now, True)
        dollars, news = self.ramp.on_run(measures, units, now, self.owned_names(unlocked), self.ways_left())
        evs: list[EventRecord] = []
        rewards: list[Reward] = []
        prizes: list[Reward] = []
        cents = int(round(max(0.0, dollars) * 100.0))
        if cents > 0:
            first = next(iter(measures.values()), 0.0)
            r = Reward(
                body=0,
                reasons=REWARD_AIR,
                amount_cents=cents,
                point=point,
                kind="run",
                other=mode,
                note=self.ramp.book_label(next(iter(measures), "")),
                size=3,
                label=f"run/{mode}",
                force=float(measures.get(f"{mode}.peak_force_n", 0.0)),
                speed=float(first),
            )
            self.ledger.credit(cents)
            evs.append(reward_event(r, self.ledger.balance_cents))
            rewards.append(r)
        for n in news:
            prize = self._prize(n, point, 0)
            if prize is not None:
                self.ledger.credit(prize.amount_cents)
                evs.append(reward_event(prize, self.ledger.balance_cents))
                prizes.append(prize)
        self._sync_engine()
        self.last_news = news
        self._scene_pending = False
        self._last_scene_time = now
        return TickEconomy(events=evs, scene_dirty=True, rewards=rewards, prizes=prizes, news=news)

    def _on_range_run(
        self,
        record: Mapping[str, Any],
        point: Vec3,
        measures: Mapping[str, float],
        units: Mapping[str, str],
        now: float,
        unlocked: Iterable[int],
    ) -> TickEconomy:
        """The Range's run pay (docs/GAME.md §11.3): meters by zone, wall hits, first breaks, first feats.

        No multiplier: the pay factor of the room does not touch it. The run also goes into
        the ramp's book, goals, stars and rank, but neither the ramp's run pay nor its prizes
        pay: this pay is all that a run earns.
        """
        self.ramp.on_time(now, True)
        _ramp_pay, news = self.ramp.on_run(measures, units, now, self.owned_names(unlocked), self.ways_left())
        walls_before = self.range.walls
        pay = self.range.settle(record)
        cents = int(round(max(0.0, pay.total) * 100.0))
        evs: list[EventRecord] = []
        rewards: list[Reward] = []
        if cents > 0:
            dist = float(record.get("measures", {}).get("distance_m", 0.0))
            r = Reward(
                body=0,
                reasons=REWARD_AIR,
                amount_cents=cents,
                point=point,
                kind="run",
                other="range",
                note=f"Run {self.range.runs}",
                size=3,
                label="run/range",
                force=0.0,
                speed=dist,
            )
            self.ledger.credit(cents)
            evs.append(reward_event(r, self.ledger.balance_cents))
            rewards.append(r)
        # The Range carries all pay (the owner, 2026-12-07): the ramp's goals and stars of a Range run
        # are news with no prize, so a player earns only by the runs themselves.
        prizes: list[Reward] = []
        self.range_last = {
            "run": self.range.runs,
            "lines": [{"kind": x.kind, "key": x.key, "text": x.text, "cents": int(round(x.dollars * 100))} for x in pay.lines],
            "total_cents": cents,
            "walls_before": walls_before,
        }
        if self.range.walls != walls_before:
            self.boosts_dirty = True  # a wall broke: the backend's wall count and the free levels
        self._sync_engine()
        self.last_news = news
        self._scene_pending = False
        self._last_scene_time = now
        return TickEconomy(events=evs, scene_dirty=True, rewards=rewards, prizes=prizes, news=news)

    def buy_range(self, key: Any) -> CommandResult:
        """Buy the next level of a Range kit category (open, below its top, and enough money)."""
        if not isinstance(key, str) or key not in KIT or not self.range.can_buy(key):
            return CommandResult(ok=False, error="range")
        lv = self.range.level(key)
        price = kit_price(key, lv)
        assert price is not None
        cents = int(round(price * 100))
        if not self.ledger.debit(cents):
            return CommandResult(
                ok=False,
                error="funds",
                result={"range": key, "level": lv, "price": price, "money_cents": self.ledger.balance_cents},
            )
        self.range.buy(key)
        self.ramp.on_buy()
        self.boosts_dirty = True
        return CommandResult(
            ok=True,
            result={"range": key, "level": lv + 1, "price": price, "money_cents": self.ledger.balance_cents},
            scene_dirty=True,
        )

    def set_fill(self, name: Any) -> CommandResult:
        """The Range's fill switch (free once its wall broke)."""
        if not isinstance(name, str) or name not in FILLS or not fill_open(name, self.range.walls):
            return CommandResult(ok=False, error="range")
        self.range.fill = name
        self.boosts_dirty = True
        return CommandResult(ok=True, result={"fill": name}, scene_dirty=True)

    # -- commands --------------------------------------------------------

    def handle_command(self, cmd: str, payload: Mapping[str, Any], unlocked: Iterable[int]) -> CommandResult:
        if cmd == "buy":
            if "range" in payload:
                return self.buy_range(payload.get("range"))
            if "fill" in payload:
                return self.set_fill(payload.get("fill"))
            if "upgrade" in payload:
                return self.buy_upgrade(payload.get("upgrade"))
            return self.buy(payload.get("tool"), unlocked)
        if cmd == "restore_economy":
            return self.restore(payload.get("save"), unlocked, replace=bool(payload.get("replace", False)))
        return CommandResult(ok=False, error="unknown")

    def buy(self, tool: Any, unlocked: Iterable[int]) -> CommandResult:
        """Purchase rule: a known item, not owned yet, and enough money."""
        if isinstance(tool, bool) or not isinstance(tool, int) or tool not in self.catalog.items:
            return CommandResult(ok=False, error="range")
        item = self.catalog.items[tool]
        if not item.available:
            return CommandResult(ok=False, error="range", result={"tool": tool, "planned": True})
        have = set(unlocked) | set(self.profile.owned)
        if tool in have:
            return CommandResult(ok=True, result={"tool": tool, "owned": True, "money_cents": self.ledger.balance_cents})
        price_cents = item.price * 100
        if not self.ledger.debit(price_cents):
            return CommandResult(
                ok=False,
                error="funds",
                result={"tool": tool, "price": item.price, "money_cents": self.ledger.balance_cents},
            )
        if tool not in self.profile.owned:
            self.profile.owned.append(tool)
        self.ramp.on_buy()
        unlock = EventRecord(
            type=EV_UNLOCK, body=0xFF, a=tool, b=0, pos=(0.0, 0.0, 0.0), vec=(0.0, 0.0, 0.0), magnitude=0.0, param=0.0
        )
        return CommandResult(
            ok=True,
            result={"tool": tool, "price": item.price, "money_cents": self.ledger.balance_cents},
            events=[unlock],
            scene_dirty=True,
            unlocked=sorted(have | {tool}),
        )

    def buy_upgrade(self, key: Any) -> CommandResult:
        """Buy the next level of an upgrade: on sale, below its top level, and enough money."""
        if not isinstance(key, str) or key not in UPGRADES or not self.ramp.upgrade_on_sale(key):
            return CommandResult(ok=False, error="range")
        lv = self.ramp.level(key)
        top = self.ramp.upgrade_top(key)
        if top is not None and lv >= top:
            return CommandResult(ok=False, error="range", result={"upgrade": key, "level": lv, "top": True})
        price = upgrade_price(key, lv)
        cents = int(round(price * 100))
        if not self.ledger.debit(cents):
            return CommandResult(
                ok=False,
                error="funds",
                result={"upgrade": key, "level": lv, "price": price, "money_cents": self.ledger.balance_cents},
            )
        self.ramp.state.levels[key] = lv + 1
        self.ramp.on_buy()
        self._sync_engine()
        self.boosts_dirty = True
        return CommandResult(
            ok=True,
            result={"upgrade": key, "level": lv + 1, "price": price, "money_cents": self.ledger.balance_cents},
            scene_dirty=True,
        )

    def restore(self, blob: Any, unlocked: Iterable[int], *, replace: bool = False) -> CommandResult:
        """Give back a save. Once per server run, unless ``replace`` (an import).

        The first restore adds the save to what this run has already earned,
        so nothing is lost. An import replaces the player's state. A bought
        thing (a tool or an upgrade level) is never taken away.
        """
        if not isinstance(blob, dict):
            return CommandResult(ok=False, error="range")
        if self.restored and not replace:
            return CommandResult(ok=True, result={"applied": False, "money_cents": self.ledger.balance_cents})
        loaded = load_save(blob)
        if loaded is None:
            return CommandResult(ok=False, error="range")
        ledger, profile = loaded
        ramp_state = RampState.from_json(profile.extra.pop("ramp", None))
        range_state = RangeProgress.from_json(profile.extra.pop("range", None))
        stars_from_records = bool(ramp_state.extra.pop("stars_from_records", False))
        if replace:
            # An import replaces money, records, discoveries and the ramp. A bought
            # thing is never taken away: the owned list is the union, levels the larger.
            profile.owned = sorted(set(profile.owned) | set(self.profile.owned))
            for k, v in self.ramp.state.levels.items():
                ramp_state.levels[k] = max(int(v), int(ramp_state.levels.get(k, 0)))
            self.ledger = ledger
            self.profile = profile
            self.ramp.state = ramp_state
            for k, v in self.range.levels.items():
                range_state.levels[k] = max(int(v), range_state.level(k))
            for k, v in self.range.cleared.items():
                range_state.cleared[k] = max(int(v), int(range_state.cleared.get(k, 0)))
            self.range = range_state
        else:
            self.profile.version = max(self.profile.version, profile.version)
            self.ledger.balance_cents = min(MAX_MONEY_CENTS, self.ledger.balance_cents + ledger.balance_cents)
            self.ledger.earned_cents = min(MAX_MONEY_CENTS, self.ledger.earned_cents + ledger.earned_cents)
            self.ledger.spent_cents = min(MAX_MONEY_CENTS, self.ledger.spent_cents + ledger.spent_cents)
            for k, v in profile.records.items():
                if v > float(self.profile.records.get(k, 0.0)):
                    self.profile.records[k] = v
            for d in profile.discoveries:
                if d not in self.profile.discoveries:
                    self.profile.discoveries.append(d)
            for o in profile.owned:
                if o not in self.profile.owned:
                    self.profile.owned.append(o)
            merged_extra = dict(profile.extra)
            merged_extra.update(self.profile.extra)
            self.profile.extra = merged_extra
            self.ramp.state = merge_ramp(self.ramp.state, ramp_state)
            self.range = RangeProgress.merge(range_state, self.range)
        if stars_from_records:
            # A save of version 1: the ways it found count, and the stars its records
            # already reach count as given (no second pay).
            found = sum(1 for d in self.profile.discoveries if not d.startswith("feat:"))
            self.ramp.state.best["total_ways"] = max(float(found), self.ramp.state.best.get("total_ways", 0.0))
            for key in self.ramp.book_keys():
                have = stars_for(key, self.ramp.book_value(key, self.profile.records), self.tuning)
                if have > int(self.ramp.state.stars.get(key, 0)):
                    self.ramp.state.stars[key] = have
        self.ramp.fill_goals(self.owned_names(unlocked), self.ways_left())
        self._sync_engine()
        self.boosts_dirty = True
        self.restored = True
        new_unlocked = sorted(
            set(unlocked) | {o for o in self.profile.owned if o in self.catalog.items and self.catalog.items[o].available}
        )
        return CommandResult(
            ok=True,
            result={"applied": True, "money_cents": self.ledger.balance_cents},
            scene_dirty=True,
            unlocked=new_unlocked,
        )

    # -- views -----------------------------------------------------------

    def save(self) -> dict[str, Any]:
        blob = make_save(self.ledger, self.profile)
        blob["ramp"] = self.ramp.state.to_json()
        blob["range"] = self.range.to_json()
        return blob

    def steps(self, unlocked: Iterable[int]) -> list[dict[str, Any]]:
        """Every thing on sale now, cheapest first: tools not owned and upgrade levels."""
        have = set(unlocked) | set(self.profile.owned)
        out: list[dict[str, Any]] = []
        for it in self.catalog.ordered():
            if it.id in have or not it.available:
                continue
            out.append({"type": "tool", "id": it.id, "name": it.name, "price": float(it.price)})
        for row in self.ramp.upgrade_rows():
            if row["price"] is None:
                continue
            out.append({"type": "upgrade", "key": row["key"], "name": row["name"], "price": float(row["price"]), "level": row["level"] + 1})
        # Cheapest first; at the same price a tool comes first (a new thing to try).
        out.sort(key=lambda s: (s["price"], 0 if s["type"] == "tool" else 1, str(s.get("id", s.get("key")))))
        return out

    def scene_payload(self, unlocked: Iterable[int], sandbox: bool) -> dict[str, Any]:
        """The ``economy`` object of ``SCENE`` (PROTOCOL.md §6.2 and §9)."""
        have = set(unlocked) | set(self.profile.owned)
        nxt = self.catalog.next_to_buy(have)
        found = [
            {"key": k, "name": discovery_name(k)} for k in self.profile.discoveries if not k.startswith("feat:")
        ]
        total = len(set(discovery_catalogue()) | {f["key"] for f in found})
        challenges = [
            {"key": k, "name": discovery_name(k), "done": self.profile.has(k)} for k in challenge_keys()
        ]
        if not self.ramp.state.goals and not sandbox:
            self.ramp.fill_goals(self.owned_names(unlocked), self.ways_left())
        ramp = self.ramp.scene_payload(self.profile.records)
        steps = self.steps(unlocked)
        ramp["next_steps"] = steps[:2]
        ramp["pay_per_min_cents"] = int(round(self.ramp.pay_now_per_min() * 100))
        ramp["calibration"] = {"force_ref_n": float(self.tuning["force_ref_n"]), "impulse_ref_ns": float(self.tuning["impulse_ref_ns"])}
        return {
            "version": ECONOMY_VERSION,
            "active": not sandbox,
            "currency": "$",
            "money_cents": self.ledger.balance_cents,
            "earned_cents": self.ledger.earned_cents,
            "shop": [it.to_json(it.id in have) for it in self.catalog.ordered()],
            "next": None if nxt is None else nxt.id,
            "records": dict(self.profile.records),
            "record_units": {k: v[0] for k, v in self.records_table.items()},
            "discoveries": {"found": found, "total": total},
            "challenges": challenges,
            "ramp": ramp,
            "range": {**self.range.payload(self.ledger.balance_cents / 100.0), "last": self.range_last},
            "restored": self.restored,
            "save": self.save(),
        }


_NAME_OK = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def _name_ok(v: Any, n: int) -> bool:
    return isinstance(v, str) and 0 < len(v) <= n and set(v) <= _NAME_OK


def parse_run_record(
    record: Any,
) -> tuple[str, dict[str, float], dict[str, str], Vec3] | None:
    """Check a run record. Gives (mode, {"mode.name": value}, {"mode.name": unit}, point) or None."""
    if not isinstance(record, Mapping):
        return None
    mode = record.get("mode")
    raw = record.get("measures")
    if not _name_ok(mode, 24) or not isinstance(raw, Mapping) or not raw or len(raw) > 32:
        return None
    measures: dict[str, float] = {}
    units: dict[str, str] = {}
    for name, v in raw.items():
        unit = ""
        if isinstance(v, (list, tuple)) and len(v) == 2:
            v, unit = v
        elif isinstance(v, Mapping):
            v, unit = v.get("value"), v.get("unit", "")
        if not _name_ok(name, 40) or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        key = f"{mode}.{name}"
        measures[key] = max(0.0, float(v))
        if isinstance(unit, str) and unit:
            units[key] = unit[:12]
    point: Vec3 = (0.0, 0.0, 0.0)
    pt = record.get("point")
    if isinstance(pt, (list, tuple)) and len(pt) == 3 and all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in pt
    ):
        point = (float(pt[0]), float(pt[1]), float(pt[2]))
    return str(mode), measures, units, point


def merge_ramp(a: RampState, b: RampState) -> RampState:
    """Join two ramp states (a restore at the start of a run): nothing is lost."""
    out = RampState()
    out.push = a.push + b.push
    for k in set(a.levels) | set(b.levels):
        out.levels[k] = max(int(a.levels.get(k, 0)), int(b.levels.get(k, 0)))
    for k in set(a.stars) | set(b.stars):
        out.stars[k] = max(int(a.stars.get(k, 0)), int(b.stars.get(k, 0)))
    for k in set(a.best) | set(b.best):
        out.best[k] = max(float(a.best.get(k, 0.0)), float(b.best.get(k, 0.0)))
    out.goals_done = a.goals_done + b.goals_done
    for k in set(a.family_done) | set(b.family_done):
        out.family_done[k] = int(a.family_done.get(k, 0)) + int(b.family_done.get(k, 0))
    out.goals = list(b.goals) if b.goals else list(a.goals)
    for k in set(a.use) | set(b.use):
        out.use[k] = float(a.use.get(k, 0.0)) + float(b.use.get(k, 0.0))
    out.hits = a.hits + b.hits
    out.active_s = a.active_s + b.active_s
    out.log = (list(b.log) + list(a.log))[-int(RAMP["log_max_lines"]) :]
    out.units = {**b.units, **a.units}
    out.runs = a.runs + b.runs
    out.extra = {**b.extra, **a.extra}
    return out


# ---------------------------------------------------------------------------
# 5. Save and restore
# ---------------------------------------------------------------------------

_SAVE_KEYS = frozenset(
    {"format", "v", "money_cents", "earned_cents", "spent_cents", "owned", "records", "discoveries"}
)


def _v1_to_v2(blob: dict[str, Any]) -> dict[str, Any]:
    """Version 1 -> 2: the ramp starts at rank 0; the stars that the records reach count as given."""
    if not isinstance(blob.get("ramp"), dict):
        blob["ramp"] = {"f": 1, "stars_from_records": True}
    return blob


# Save migrations: MIGRATIONS[n] turns a save of version n into version n+1.
# A migration must keep every field that it does not know.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {1: _v1_to_v2}

# Fields of the save that the server keeps but does not read. "buddy" is the
# place for Boop's own state (the mind and its memory, client/src/mind.js).
RESERVED_SAVE_FIELDS = ("buddy",)


def migrate_save(blob: Mapping[str, Any]) -> dict[str, Any]:
    """Bring a save of an older version up to ECONOMY_VERSION, step by step."""
    out = dict(blob)
    v = out.get("v", 1)
    while isinstance(v, int) and v < ECONOMY_VERSION:
        step = MIGRATIONS.get(v)
        if step is not None:
            out = step(dict(out))
        v += 1
        out["v"] = v
    return out


def make_save(ledger: Ledger, profile: Profile) -> dict[str, Any]:
    blob: dict[str, Any] = dict(profile.extra)
    blob.update(
        {
            "format": SAVE_FORMAT,
            "v": max(ECONOMY_VERSION, int(profile.version)),
            "money_cents": int(ledger.balance_cents),
            "earned_cents": int(ledger.earned_cents),
            "spent_cents": int(ledger.spent_cents),
            "owned": sorted(int(o) for o in profile.owned),
            "records": {k: float(v) for k, v in sorted(profile.records.items())},
            "discoveries": list(profile.discoveries[:MAX_SAVED_DISCOVERIES]),
        }
    )
    return blob


def _cents(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return int(max(0, min(MAX_MONEY_CENTS, int(v))))


def load_save(blob: Mapping[str, Any]) -> tuple[Ledger, Profile] | None:
    """Read a save of any version. Unknown fields are kept and written back."""
    if blob.get("format", SAVE_FORMAT) != SAVE_FORMAT:
        return None
    v = blob.get("v", 1)
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        return None
    blob = migrate_save(blob)
    v = int(blob.get("v", v))
    ledger = Ledger(
        balance_cents=_cents(blob.get("money_cents", 0)) or 0,
        earned_cents=_cents(blob.get("earned_cents", 0)) or 0,
        spent_cents=_cents(blob.get("spent_cents", 0)) or 0,
    )
    profile = Profile(version=max(ECONOMY_VERSION, v))
    owned = blob.get("owned", [])
    if isinstance(owned, list):
        profile.owned = sorted({int(o) for o in owned if isinstance(o, int) and not isinstance(o, bool) and 0 <= o < 65536})
    recs = blob.get("records", {})
    if isinstance(recs, dict):
        for k, val in recs.items():
            if isinstance(k, str) and isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                profile.records[k] = float(val)
    disc = blob.get("discoveries", [])
    if isinstance(disc, list):
        seen: set[str] = set()
        for d in disc[:MAX_SAVED_DISCOVERIES]:
            if isinstance(d, str) and d not in seen and len(d) <= 64:
                seen.add(d)
                profile.discoveries.append(d)
    profile.extra = {k: val for k, val in blob.items() if k not in _SAVE_KEYS}
    return ledger, profile
