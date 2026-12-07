"""The force economy, version 0: money from measured physics (docs/GAME.md).

Pure module. No I/O, no clock, no randomness, no threads. The same force
reports give the same money. Every tuning constant is data in ``TUNING``,
every record in ``RECORDS`` and every price, hint and icon in ``SHOP``, so a
study can change them without a code change.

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
    REWARD_HIT,
    REWARD_IDLE,
    REWARD_NEW_WAY,
    REWARD_PUSH,
    REWARD_RECORD,
    REWARD_STRETCH,
    REWARD_TEAR,
    REWARD_TIRED,
    STATE_FROZEN,
    STATE_GET_UP,
    EventRecord,
)

Vec3 = tuple[float, float, float]

ECONOMY_VERSION = 1
SAVE_FORMAT = "squishy-economy"
MAX_MONEY_CENTS = 10**12
MAX_SAVED_DISCOVERIES = 500

# ---------------------------------------------------------------------------
# Data: tuning, records, shop. Change these, not the code.
# ---------------------------------------------------------------------------

TUNING: dict[str, float] = {
    # Base pay of one hit: base_dollars_per_kn * (F / 1 kN) ** force_exponent.
    "base_dollars_per_kn": 1.5,
    "force_exponent": 0.75,
    "force_floor_n": 50.0,  # a hit under this peak force pays nothing
    "speed_floor_ms": 0.6,  # a hit under this closing speed pays nothing
    # A closing speed above this is noise of the estimate, not a hit. The
    # builder also bounds a prop's closing speed by the two parties' speeds.
    "speed_cap_ms": 12.0,
    # One hit: the contact of one pair of parties. Its impulse is summed over a
    # short window. A gap shorter than contact_gap_s joins two contacts.
    "hit_window_s": 0.10,
    "contact_gap_s": 0.08,
    # A contact with the plane that holds the body up (the floor, or the
    # ceiling when gravity is flipped) is a hit only after this long unsupported.
    "landing_air_min_s": 0.12,
    # Pushes with no contact party, derived from the body's speed (stand-in only).
    "push_dv_min_ms": 1.5,
    "release_guard_s": 0.15,  # no push is found this soon after a grab ends
    "body_mass_kg": 5.76,  # Boop's mass when the backend does not report one
    # Repetition. freshness = exp(-(w_other*n1 + w_part*n2 + w_exact*n3)).
    # n_l counts earlier acts at that level of likeness and halves every
    # repeat_half_life_s of game time.
    "repeat_weight_other": 0.08,
    "repeat_weight_part": 0.20,
    "repeat_weight_exact": 0.50,
    "repeat_half_life_s": 90.0,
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
    "discovery_hit_dollars": 1.0,
    "discovery_context_dollars": 2.0,
    "discovery_feat_dollars": 2.0,
    # Records: dollars per doubling over the old record (records table), and
    # at most this much from records in one act.
    "record_max_dollars_per_act": 2.0,
    # A squeeze: two different parties each push this hard in one tick.
    "squeeze_force_n": 150.0,
    # Challenges: the impulse of the hits in this window is one measure.
    "impulse_window_s": 3.0,
    # A flight (off the ground and not held) shorter than this is not measured.
    "flight_min_s": 0.5,
    # SCENE: a records-only change is sent at most this often (game seconds).
    "records_scene_interval_s": 2.0,
}

# name: (unit, floor, dollars per doubling of max(old record, floor)).
# A record pays dollars * log2(new / max(old, floor)), so a better record pays
# by how much better it is, and a small gain pays a little.
RECORDS: dict[str, tuple[str, float, float]] = {
    "force_n": ("N", 500.0, 1.0),
    "impulse_ns": ("N·s", 5.0, 1.0),
    "speed_ms": ("m/s", 2.0, 1.0),
    "air_s": ("s", 0.5, 2.0),
    "combo": ("hits", 2.0, 2.0),
    "juggle": ("hits", 1.0, 3.0),
    "stretch": ("of the tear limit", 0.6, 2.0),
    "impulse_3s": ("N·s in 3 s", 50.0, 1.0),
    "flight_s": ("s off the ground", 1.0, 2.0),
}

# Prices are whole dollars. A tool missing here gets the price of its tier.
TIER_PRICES: dict[int, int] = {1: 0, 2: 60, 3: 200, 4: 500, 5: 1000}

# category: "tool" acts on the body, "toy" is a thing in the room, "law"
# changes a rule of physics. Later: "material", "room", "cosmetic".
SHOP: dict[str, dict[str, Any]] = {
    "grab": {"price": 0, "category": "tool", "icon": "hand", "hint": "Drag Boop anywhere. Let go to throw."},
    "poke": {"price": 0, "category": "tool", "icon": "finger", "hint": "Tap Boop for a quick push."},
    "pin": {"price": 0, "category": "tool", "icon": "pin", "hint": "Tap Boop to pin that spot. Tap the pin again to free it."},
    "ball": {"price": 0, "category": "toy", "icon": "ball", "hint": "Throw a bouncy ball. Drag to aim, let go to throw."},
    "crate": {"price": 0, "category": "toy", "icon": "crate", "hint": "Throw a heavy box."},
    "bowling_ball": {"price": 40, "category": "toy", "icon": "bowling", "hint": "Throw a heavy bowling ball."},
    "bat": {"price": 60, "category": "toy", "icon": "bat", "hint": "Hold to swing a bat. It goes away when you let go."},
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
# Challenges: optional goals that the measured physics judges. All are shown
# from the start, none is forced, none has a time limit on play, and each
# pays once (discovery_feat_dollars). Their keys are "feat:<key>" in the save.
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

    def __init__(self, tuning: Mapping[str, float], records: Mapping[str, tuple[str, float, float]] = RECORDS) -> None:
        self.t = tuning
        self.record_table = records
        self.reset()

    def reset(self) -> None:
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

    def _feats(self, measure: str, value: float, profile: Profile, found: list[str]) -> float:
        """Every feat of ``measure`` that ``value`` reaches is found. One act pays one feat of a measure."""
        bonus = 0.0
        for key, (_name, m, threshold) in FEATS.items():
            if m == measure and value >= threshold:
                bonus = max(bonus, self._discover(f"feat:{key}", profile, found))
        return bonus

    # -- the tick --------------------------------------------------------

    def step(self, report: ForceReport, profile: Profile) -> list[Reward]:
        t = self.t
        now = float(report.sim_time)
        self._now = now
        if self._last_input_seq is None or report.input_seq != self._last_input_seq:
            self._last_input_seq = report.input_seq
            self._last_activity = now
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
                bonus = self._discover("feat:squeeze", profile, found) * attention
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
        levels = (
            (kind, ep.other),
            (kind, ep.other, part),
            (kind, ep.other, part, direction_bucket(ep.normal), *ep.contexts),
        )
        fresh = self.freshness(levels, now)
        base = float(t["base_dollars_per_kn"]) * (ep.force / 1000.0) ** float(t["force_exponent"])

        # Combo (a landing on the support plane is not part of one)
        count = 1
        if ep.other != sp_name:
            count, last = self._combo.get(ep.body, (0, -1e9))
            if now - last <= float(t["combo_window_s"]):
                if fresh >= float(t["combo_fresh_min"]):
                    count += 1
            else:
                count = 1
            self._combo[ep.body] = (count, now)
        combo_mult = min(float(t["combo_max"]), 1.0 + float(t["combo_step"]) * (count - 1))

        # Airtime and juggles
        air_mult = 1.0
        if ep.air >= float(t["air_min_s"]):
            air_mult = 1.0 + float(t["air_rate_per_s"]) * min(ep.air, float(t["air_max_s"]))
        juggle = 0
        if "air" in ep.contexts and ep.other != sp_name:
            juggle = self._juggle.get(ep.body, 0) + 1
            self._juggle[ep.body] = juggle

        amount = base * fresh * combo_mult * air_mult

        found: list[str] = []
        beaten: list[str] = []
        bonus = 0.0
        bonus += self._discover(f"hit:{ep.other}:{part if part != 'body' else 'torso'}", profile, found)
        for c in ep.contexts:
            bonus += self._discover(f"ctx:{c}", profile, found)
            if c in CONTEXT_PHRASES:  # two tools, or a tool and a law, together
                bonus += self._discover(f"with:{ep.other}:{c}", profile, found)
        rec = 0.0
        rec += self._record("force_n", ep.force, profile, beaten)
        rec += self._record("impulse_ns", ep.impulse, profile, beaten)
        rec += self._record("speed_ms", ep.speed, profile, beaten)
        bonus += self._feats("force_n", ep.force, profile, found)
        bonus += self._feats("speed_ms", ep.speed, profile, found)
        if ep.air >= float(t["air_min_s"]):
            rec += self._record("air_s", ep.air, profile, beaten)
            bonus += self._feats("air_s", ep.air, profile, found)
        if count >= 2:
            rec += self._record("combo", float(count), profile, beaten)
            bonus += self._feats("combo", float(count), profile, found)
        if juggle >= 2:
            rec += self._record("juggle", float(juggle), profile, beaten)
            bonus += self._feats("juggle", float(juggle), profile, found)
        log = [(ts, j) for ts, j in self._impulses.get(ep.body, []) if now - ts < float(t["impulse_window_s"])]
        log.append((now, ep.impulse))
        self._impulses[ep.body] = log
        window_impulse = sum(j for _ts, j in log)
        if len(log) >= 2:
            rec += self._record("impulse_3s", window_impulse, profile, beaten)
            bonus += self._feats("impulse_3s", window_impulse, profile, found)
        bonus += min(rec, float(t["record_max_dollars_per_act"]))

        for lv in levels:
            self._bump(lv, now)

        total = (amount + bonus) * attention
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
        )

    def _pay_flight(self, b: BodySample, seconds: float, profile: Profile, attention: float) -> Reward | None:
        """A flight ended: it pays only a record or a challenge, never by itself."""
        found: list[str] = []
        beaten: list[str] = []
        rec = self._record("flight_s", seconds, profile, beaten)
        bonus = min(rec, float(self.t["record_max_dollars_per_act"]))
        bonus += self._feats("flight_s", seconds, profile, found)
        cents = int(round(bonus * attention * 100.0))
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
        amount = float(t["stretch_dollars"]) * units * fresh
        found: list[str] = []
        beaten: list[str] = []
        bonus = self._record("stretch", ep.peak, profile, beaten)
        bonus += self._feats("stretch", ep.peak, profile, found)
        for lv in levels:
            self._bump(lv, now)
        cents = int(round((amount + bonus) * attention * 100.0))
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
        cents = int(round((amount + bonus) * attention * 100.0))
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
    rewards: list[Reward]


@dataclass(slots=True)
class CommandResult:
    ok: bool
    error: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    events: list[EventRecord] = field(default_factory=list)
    scene_dirty: bool = False
    unlocked: list[int] | None = None  # the new unlock list, when it changed


ECONOMY_COMMANDS = frozenset({"buy", "restore_economy"})


def reward_event(r: Reward, balance_cents: int) -> EventRecord:
    """Encode a reward as event type 12 (PROTOCOL.md, additions for the force economy)."""
    combo = max(0, min(255, int(r.combo)))
    fresh = max(0, min(255, int(round(r.fresh * 255.0))))
    a = (r.reasons & 0xFFFF) | (combo << REWARD_COMBO_SHIFT) | (fresh << REWARD_FRESH_SHIFT)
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
        b=max(0, min(0xFFFFFFFF, int(balance_cents))),
        pos=(float(r.point[0]), float(r.point[1]), float(r.point[2])),
        vec=vec,
        magnitude=r.amount_cents / 100.0,
        param=float(r.force),
    )


class Economy:
    """Money earned from physics and spent on more ways to apply force.

    The server owns this state (PROTOCOL.md §2.6: the server owns unlocks).
    """

    def __init__(
        self,
        tools: Iterable[Mapping[str, Any]],
        *,
        tuning: Mapping[str, float] | None = None,
        shop: Mapping[str, Mapping[str, Any]] | None = None,
        topology_fn: Callable[[], Any] | None = None,
        report_fn: Callable[..., ForceReport | None] | None = None,
    ) -> None:
        unknown = set(tuning or {}) - set(TUNING)
        if unknown:
            raise ValueError(f"unknown tuning keys: {sorted(unknown)}")
        self.tuning: dict[str, float] = {**TUNING, **(tuning or {})}
        self.catalog = Catalog.from_tools(tools, shop if shop is not None else SHOP)
        self.builder = ForceReportBuilder(self.tuning, topology_fn)
        self.report_fn = report_fn
        self.engine = RewardEngine(self.tuning)
        self.reset()

    def reset(self) -> None:
        """Fresh player: no money, no records, no discoveries (``test_seed``)."""
        self.ledger = Ledger()
        self.profile = Profile()
        self.engine.reset()
        self.builder.reset()
        self.restored = False
        self.sandbox_seen = False
        self._scene_pending = False
        self._last_scene_time = -1e9
        self.last_report: ForceReport | None = None
        self.errors = 0
        self.last_error = ""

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
    ) -> TickEconomy:
        report = None
        if self.report_fn is not None:
            report = self.report_fn(out, events)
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
            )
        self.last_report = report
        if sandbox:
            # Sandbox is free play: no money, no records, no discoveries.
            if not self.sandbox_seen:
                self.sandbox_seen = True
                self.engine.reset()
            return TickEconomy(events=[], scene_dirty=False, rewards=[])
        if self.sandbox_seen:
            self.sandbox_seen = False
            self.engine.reset()
        return self.apply_report(report)

    def apply_report(self, report: ForceReport) -> TickEconomy:
        """Pay the rewards of one force report. Pure function of the report stream."""
        n_disc = len(self.profile.discoveries)
        old_records = dict(self.profile.records)
        rewards = self.engine.step(report, self.profile)
        evs: list[EventRecord] = []
        for r in rewards:
            self.ledger.credit(r.amount_cents)
            evs.append(reward_event(r, self.ledger.balance_cents))
        dirty = False
        if len(self.profile.discoveries) != n_disc:
            dirty = True
        elif self.profile.records != old_records:
            self._scene_pending = True
        if self._scene_pending and (
            report.sim_time - self._last_scene_time >= float(self.tuning["records_scene_interval_s"])
        ):
            dirty = True
        if dirty:
            self._scene_pending = False
            self._last_scene_time = report.sim_time
        return TickEconomy(events=evs, scene_dirty=dirty, rewards=rewards)

    # -- commands --------------------------------------------------------

    def handle_command(self, cmd: str, payload: Mapping[str, Any], unlocked: Iterable[int]) -> CommandResult:
        if cmd == "buy":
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

    def restore(self, blob: Any, unlocked: Iterable[int], *, replace: bool = False) -> CommandResult:
        """Give back a save. Once per server run, unless ``replace`` (an import).

        The first restore adds the save to what this run has already earned,
        so nothing is lost. An import replaces the player's state.
        """
        if not isinstance(blob, dict):
            return CommandResult(ok=False, error="range")
        if self.restored and not replace:
            return CommandResult(ok=True, result={"applied": False, "money_cents": self.ledger.balance_cents})
        loaded = load_save(blob)
        if loaded is None:
            return CommandResult(ok=False, error="range")
        ledger, profile = loaded
        if replace:
            # An import replaces money, records and discoveries. A bought thing
            # is never taken away: the owned list is the union.
            profile.owned = sorted(set(profile.owned) | set(self.profile.owned))
            self.ledger = ledger
            self.profile = profile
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
        return make_save(self.ledger, self.profile)

    def scene_payload(self, unlocked: Iterable[int], sandbox: bool) -> dict[str, Any]:
        """The ``economy`` object of ``SCENE`` (PROTOCOL.md, additions)."""
        have = set(unlocked) | set(self.profile.owned)
        nxt = self.catalog.next_to_buy(have)
        found = [
            {"key": k, "name": discovery_name(k)} for k in self.profile.discoveries if not k.startswith("feat:")
        ]
        total = len(set(discovery_catalogue()) | {f["key"] for f in found})
        challenges = [
            {"key": k, "name": discovery_name(k), "done": self.profile.has(k)} for k in challenge_keys()
        ]
        return {
            "version": ECONOMY_VERSION,
            "active": not sandbox,
            "currency": "$",
            "money_cents": self.ledger.balance_cents,
            "earned_cents": self.ledger.earned_cents,
            "shop": [it.to_json(it.id in have) for it in self.catalog.ordered()],
            "next": None if nxt is None else nxt.id,
            "records": dict(self.profile.records),
            "record_units": {k: v[0] for k, v in RECORDS.items()},
            "discoveries": {"found": found, "total": total},
            "challenges": challenges,
            "restored": self.restored,
            "save": self.save(),
        }


# ---------------------------------------------------------------------------
# 5. Save and restore
# ---------------------------------------------------------------------------

_SAVE_KEYS = frozenset(
    {"format", "v", "money_cents", "earned_cents", "spent_cents", "owned", "records", "discoveries"}
)


# Save migrations: MIGRATIONS[n] turns a save of version n into version n+1.
# A migration must keep every field that it does not know. None exist yet.
MIGRATIONS: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] = {}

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
