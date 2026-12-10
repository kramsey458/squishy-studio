"""Boop acts: the poses that the player holds in the air and at the hit, and the pop.

Pure simulation module (no I/O, no wall clock, no randomness): safe for the desktop server and for
Pyodide in the web preview.

The player holds a key and Boop takes a pose. A pose is a real state of the body. It changes the
goal shape of the solver's clusters (muscles: zero net force, bounded power, server/range_world.py
flight_pose), the stiffness of the whole body (the solver's own stiffness multiplier) and the part
that leads into a hit (a turn reflex). It is never a multiplier on a result. What a hit does comes
from the solver's contacts: the barrier counts the impulse that it gets, and each part of Boop is
hurt by the impulse that goes through it (docs/RANGE.md section 6).

Three poses, three keys (the measures: docs/RANGE.md section 12):

- CURL: a small ball. Head, arms and legs fold round the belly (the goal offsets of the room's
  floor curl). The ball is soft. No reflex steers it. A folded limb passes its hit to the part
  behind it (CURL_BACK), so a ball has no weak limb.
- SPREAD (server/range_world.py, as before): a star. It is the brake.
- BRACE: a rigid body, head first. No tuck, legs together, arms at his sides, the body stiff, and
  a reflex of his own body turns his head into the flight path. His head takes the hit.

A pose does not change the push on a wall by much: a soft body stops as a splat, and its whole
momentum arrives in each pose. The pose decides which part is hurt.

THE POP (squash to launch): a held CURL is a ball that bounces. At each surface that stops his body
he pops: for POP_S each cluster snaps back to its place in his own shape and his body is stiff.
Then he curls again, while the key is down. The energy comes from the squash alone: the work that
the squash put into the hold of his shape (the store), and the spring energy of the squash at its
deepest point, which his muscles add (POP_MAX_J at most). With no hit he gives nothing. There is no
timer on the contact and no number added to his speed. The player does not time a release (the
owner, 2026-12-09: a release window of a quarter second is not fun): the skill is the choice of
the pose, the aim and the order of poses.

A held BRACE is the other choice: a stiff, heavy body that does not come back from a surface
(BRACE_BACK). His whole hit goes into what he meets, and his head pays for it.

With no key the body does what it did before this module: the tuck (release) or the spread
(Space). ``Acts.idle`` is then True and no code of this module changes a number, so each launch
of before gives the same bits.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Any

import numpy as np

ACTS: tuple[str, ...] = ("curl", "brace")

# Muscle time constant of an act (as the flight pose's own, server/range_world.py POSE_TAU_S)
ACT_TAU_S = 0.10
# Below this level an act is off (the body is then bit for bit the body with no act)
ACT_EPS = 1e-3

# The stiffness of the whole body at the full level of each act (times the material's own; design
# values). The solver's explicit step is stable up to k dt^2 = 0.16 and clamps itself above that.
# Rubber (the stiffest material) is at 0.082, so 1.8 is the most that each material holds unclamped.
STIFF = {"curl": 0.7, "brace": 1.8}

# The damping of the ring of his body (times the material's own): a braced body is tense, so a
# wobble dies fast and he reads as one rigid piece.
DAMP = {"curl": 1.0, "brace": 3.0}
# Body 2 (server/body2.py, the room): a brace keeps the material's own damping. On Body 2 the bounce
# of a held brace comes from its stiffness (the firmness of server/body2_air.py), and the damping
# of 3.0 took 0.6 m/s of it. Measured, a throw at 12 m/s into the room's wall, Gummy, the speed
# back: no act 4.0 m/s, curl held 2.7 m/s, brace held 4.4 m/s with 3.0 and 5.0 m/s with 1.0, brace
# or curl with the release at the wall 6.7 m/s. The hold and the reflex change nothing (4.9 m/s
# with no hold), and a stiffness of 1.0 gives 4.1 m/s. The cost: a brace in the air wobbles longer
# (0.8 m/s of wobble 1 s after the key, 0.2 m/s with 3.0). Body 1 keeps 3.0: the Range's windows
# are measured with it (tests/server/test_range_acts.py, the test of the brace on Body 2).
DAMP_BODY2 = {"curl": 1.0, "brace": 1.0}

# The pop: the stiffness in the POP_S after the release of an act, then a fade (POP_FADE_S). In
# the pop the body rings freely (POP_DAMP), so the spring gives its energy back as speed.
POP_STIFF = 2.4
POP_DAMP = 0.5
POP_S = 0.10
POP_FADE_S = 0.04
POP_FROM = 0.5  # the act's level at the release must be at least this (a tap is no pop)

# The pop of a held curl starts at the end of the stop of his body: the first tick in which his
# centre moves away from the surface (along the sum of the pushes of this hit), or in which the
# push of the surface on him (the change of his centre's speed in one tick, m/s) is less than
# PUSH_PAST of the largest push of that hit. Before that tick his body still moves into the
# surface, and a limb that opens then takes the whole hit. A push of less than PUSH_MIN is no hit.
# He remembers a hit for PUSH_MEM_S. One hit gives one pop: the next pop waits POP_GAP_S after the
# end of this one (the ball is closed again by then).
PUSH_MIN = 0.6
PUSH_PAST = 0.5
PUSH_MEM_S = 0.06
POP_GAP_S = 0.12
# A braced body keeps this share of his speed back from a surface: he is dead weight
BRACE_BACK = 0.2
# The smash. A braced body is one stiff piece: his whole hit goes into the goal as one blow, where
# a soft body spreads it in time. The impulse of a braced body on a goal counts BRACE_SMASH times
# (server/range_pieces.py hit_gain). So a brace breaks glass and barriers that a ball bounces off.
# The solver alone does not show this: Body 2's skin spreads the hit of each pose (the wall
# launch: 4478 N with the brace, 4300 N with the ball, and a stiffer brace reads less).
# 2.0 (the Gong, server/range_flight.py): at 1.6 the brace at a pull of 0.7 read 4600 N and a soft
# body at a full pull 4362 N, a margin of 5 percent. At 2.0 the brace clears from a pull of 0.6
# with a need of 5200 N, 13 percent over the hardest hit of a soft body or of a ball.
BRACE_SMASH = 2.0

# CURL: the goal offsets of the room's floor curl (server/toy_backend.py _apply_body_reflexes C),
# as shares of the way from each cluster to its target.
CURL_BELLY_M = 0.055  # the point in front of his centre that the head and the knees fold to
CURL_GAIN = {"head": 0.40, "torso": 0.14, "pelvis": 0.16, "leg": 0.46, "arm_up": 0.48, "arm_low": 0.68}

# A curled limb lies folded on his body. A hit on it goes through it into the part behind it (an
# arm: his torso, a leg: his pelvis), so the hurt rules count CURL_BACK of that hit times the
# curl's level on that part (server/range_world.py contacts_end). An open limb takes its hit alone.
CURL_BACK = 1.0
FOLD_TO = {3: 1, 4: 1, 5: 2, 6: 2}  # range_levels.PARTS: arm_l, arm_r -> torso, leg_l, leg_r -> pelvis

# BRACE: cluster goal centres in Boop's frame (x left, y up, z front), as the spread's targets
# (server/range_world.py SPREAD_TARGETS): legs together and straight down, arms down at his sides.
BRACE_TARGETS: dict[int, tuple[float, float, float]] = {
    8: (0.036, 0.020, 0.0),
    9: (-0.036, 0.020, 0.0),
    4: (0.092, 0.172, 0.0),
    5: (0.104, 0.120, 0.0),
    6: (-0.092, 0.172, 0.0),
    7: (-0.104, 0.120, 0.0),
}
# A braced body is rigid: each cluster holds its place in the braced shape with a spring of
# BRACE_HOLD times the material's own. The body then stops as one piece, through the part that
# meets the wall. In the pop each cluster snaps to its place in his own shape (POP_HOLD).
BRACE_HOLD = 0.35
POP_HOLD = 1.0

# The spring of the hold. A hold that gives way under a squash takes in work (the store). While
# the key is down the hold gives nothing back: he soaks the hit and stays flat. In the pop the
# hold gives back STORE_RETURN of that work, and the muscles load the spring again by as much as
# he is squashed: the spring energy of the way of each cluster back to its place, up to the
# deepest point of the squash in the pop, at most POP_MAX_J. With no squash the pop has no energy.
# The store leaks (STORE_TAU_S). The flight pose's own small muscle power stays free
# (server/range_world.py POSE_POWER_MAX_W).
STORE_RETURN = 0.85
STORE_MAX_J = 400.0
STORE_TAU_S = 0.25
POP_MAX_J = 250.0

# The turn of a brace. A dart turns by the air alone (a small couple at low speed). A brace is a
# turn of his own body, as a diver's: the reflex may use this much couple. It is a spring on the
# line from his feet to his head and a brake on the spin of his whole body (LEAD_OMEGA rad/s,
# critically damped).
LEAD_TURN_NM = 14.0
LEAD_OMEGA = 22.0
LEAD_FROM = 0.2  # the reflex starts at this level of the act
LEAD_SMOOTH_S = 0.04  # the reflex reads his line and his spin through this memory (one ring of his body)

# What the page gets in each snapshot while an act is live, and ECHO_S after it (docs/PROTOCOL.md
# section 10.10): the levels, the pop, the store and the count of pops. The page shows them on his
# body (client/src/act_fx.js). 8 bytes.
EXT_RANGE_ACTS = 0x0104
ECHO_S = 0.5
SHOW_FULL_J = 150.0  # the store, and the energy that a pop gave back, show as full at this much
_EXT_FMT = "<8B"


@dataclass(slots=True)
class Acts:
    """The acts that the player wants (keys held), their levels now (0..1, eased) and the pop."""

    want: dict[str, bool] = field(default_factory=lambda: {k: False for k in ACTS})
    level: dict[str, float] = field(default_factory=lambda: {k: 0.0 for k in ACTS})
    pop_t: float = 0.0  # time left of the pop's full and fading stiffness (s)
    pop_j: float = 0.0  # the squash energy that this pop put in the store (J)
    store_j: float = 0.0  # the work that the hold took in and may give back (J)
    pops: int = 0  # count of pops (the page shows each one time)
    gap_t: float = 0.0  # time left before the next pop may start (s)
    push_peak: float = 0.0  # the largest push of the hit now (m/s in one tick), 0 with none
    push_age: float = 0.0  # time since that push (s)
    push_dv: np.ndarray | None = None  # the sum of the pushes of the hit now (m/s): it points away from the surface
    pop_out_j: float = 0.0  # the energy that the pop of now gave back (J): its strength on the page
    echo_t: float = 0.0  # the page gets the acts' state while this runs (ECHO_S after the last act)

    def set(self, name: str, on: bool) -> bool:
        if name not in self.want:
            return False
        self.want[name] = bool(on)
        return True

    def smash(self) -> float:
        """The gain of his hit on a goal now: BRACE_SMASH with a full brace, else 1."""
        return 1.0 + (BRACE_SMASH - 1.0) * self.level["brace"]

    @property
    def ball(self) -> bool:
        """The ball is ready: the curl is held and closed, so the next surface gives a pop."""
        return self.want["curl"] and self.level["curl"] >= POP_FROM and self.pop_t <= 0.0 and self.gap_t <= 0.0

    def feel(self, push_mps: float, dt_tick: float, dv: np.ndarray | None = None, vel: np.ndarray | None = None) -> np.ndarray | None:
        """Once per tick, before ``tick``: the push of the surfaces on his body in the last tick
        (the change of his centre's speed, m/s). It starts the pop of a held curl at the end of a
        stop. ``dv``: that change as a vector. ``vel``: his centre's velocity now. Returns the
        change of velocity that a held brace gives his whole body now (he does not come back
        from a surface), or None."""
        if self.push_peak > 0.0:
            self.push_age += dt_tick
            if self.push_age > PUSH_MEM_S:
                self.push_peak = 0.0
                self.push_dv = None
        if push_mps >= PUSH_MIN:
            if dv is not None:
                self.push_dv = dv.copy() if self.push_dv is None else self.push_dv + dv
            if push_mps > self.push_peak:
                self.push_peak = push_mps
                self.push_age = 0.0
        # His centre turned: it moves away from the surface, along the push of this hit
        back = float(vel @ self.push_dv) if (self.push_dv is not None and vel is not None) else 0.0
        if self.ball and self.push_peak > 0.0 and (back > 0.0 or push_mps < PUSH_PAST * self.push_peak):
            self.pop_t = POP_S + POP_FADE_S  # he snaps stiff, back to his shape
            self.gap_t = POP_S + POP_FADE_S + POP_GAP_S
            self.pop_j = 0.0
            self.pop_out_j = 0.0
            self.pops += 1
        if back > 0.0 and self.level["brace"] >= POP_FROM and self.push_dv is not None:
            # The brace: he keeps BRACE_BACK of his speed away from the surface
            n2 = float(self.push_dv @ self.push_dv)
            return self.push_dv * (-(1.0 - BRACE_BACK) * self.level["brace"] * back / n2)
        return None

    def clear(self) -> None:
        """All keys up and all levels 0 at once (a new body, a knock-out)."""
        for k in ACTS:
            self.want[k] = False
            self.level[k] = 0.0
        self.pop_t = 0.0
        self.pop_j = 0.0
        self.store_j = 0.0
        self.gap_t = 0.0
        self.push_peak = 0.0
        self.push_dv = None

    def relax(self) -> None:
        """The levels go to 0 at once. The keys stay (a key held through the launch holds)."""
        for k in ACTS:
            self.level[k] = 0.0
        self.pop_t = 0.0
        self.pop_j = 0.0
        self.store_j = 0.0
        self.gap_t = 0.0
        self.push_peak = 0.0
        self.push_dv = None

    @property
    def idle(self) -> bool:
        """True: no act has a level and no pop runs. The body is the body of before."""
        lv = self.level
        return lv["curl"] <= ACT_EPS and lv["brace"] <= ACT_EPS and self.pop_t <= 0.0

    @property
    def wanted(self) -> bool:
        return self.want["curl"] or self.want["brace"]

    def targets(self, spread: bool) -> dict[str, float]:
        """The level that each act goes to. One pose at a time: the spread wins, then the brace,
        then the curl."""
        w = self.want
        brace = w["brace"] and not spread
        curl = w["curl"] and not spread and not brace and self.pop_t <= 0.0  # (in the pop the ball is open)
        return {"curl": 1.0 if curl else 0.0, "brace": 1.0 if brace else 0.0}

    def tick(self, dt_tick: float, active: bool, spread: bool) -> None:
        """Once per tick: ease each level to its target. ``active`` False: the levels fade out."""
        if self.pop_t > 0.0:
            self.pop_t = max(0.0, self.pop_t - dt_tick)
        if self.gap_t > 0.0:
            self.gap_t = max(0.0, self.gap_t - dt_tick)
        if not active and self.idle:
            self.store_j = 0.0
            return
        tgt = self.targets(spread) if active else {k: 0.0 for k in ACTS}
        k = 1.0 - math.exp(-dt_tick / ACT_TAU_S)
        for name in ACTS:
            v = self.level[name] + (tgt[name] - self.level[name]) * k
            self.level[name] = 0.0 if v < ACT_EPS else v

    def pop_level(self) -> float:
        """The pop now: 1 for POP_S after a release, then a fade to 0."""
        if self.pop_t <= 0.0:
            return 0.0
        return min(1.0, self.pop_t / POP_FADE_S)

    def stiff(self) -> float:
        """The stiffness of the whole body now, times the material's own (1.0 with no act)."""
        lv = self.level
        s = 1.0
        s += (STIFF["curl"] - 1.0) * lv["curl"] + (STIFF["brace"] - 1.0) * lv["brace"]
        pop = self.pop_level()
        if pop > 0.0:
            s += (POP_STIFF - s) * pop
        return s

    def damp(self, body2: bool = False) -> float:
        """The damping of the ring of his body now, times the material's own (1.0 with no act).
        ``body2``: his body is Body 2 (DAMP_BODY2)."""
        lv = self.level
        tab = DAMP_BODY2 if body2 else DAMP
        d = 1.0 + (tab["curl"] - 1.0) * lv["curl"] + (tab["brace"] - 1.0) * lv["brace"]
        pop = self.pop_level()
        if pop > 0.0:
            d += (POP_DAMP - d) * pop
        return d

    def hold(self) -> float:
        """The hold of his shape now (0..1): the brace's, or the pop's snap."""
        return max(BRACE_HOLD * self.level["brace"], POP_HOLD * self.pop_level())

    def charge(self, e_squash_j: float) -> None:
        """In the pop: the spring energy of the squash now (J). The store gets what this pop did
        not yet put in, so one pop gives the energy of its deepest squash and no more."""
        add = min(POP_MAX_J, e_squash_j) - self.pop_j
        if add > 0.0:
            self.pop_j += add
            self.store_j = min(STORE_MAX_J, self.store_j + add)

    def govern(self, p_w: float, dt: float, free_w: float) -> float:
        """The spring's energy rule for one substep. ``p_w``: the power that the pose forces put
        into the body now (W, negative: the squash puts work into the hold). Returns the factor
        for the pose forces (1.0: all of them)."""
        self.store_j *= math.exp(-dt / STORE_TAU_S)
        if p_w <= 0.0:
            self.store_j = min(STORE_MAX_J, self.store_j - p_w * dt * STORE_RETURN)
            return 1.0
        lim = free_w + (self.store_j / dt if self.pop_t > 0.0 else 0.0)  # (a held pose soaks the hit)
        f = 1.0
        if p_w > lim:
            f = lim / p_w
            p_w = lim
        if p_w > free_w:
            gave = min(self.store_j, (p_w - free_w) * dt)
            self.store_j -= gave
            self.pop_out_j += gave
        return f

    def echo(self, dt_tick: float) -> None:
        """Once per tick: the page gets the state while an act is live, and ECHO_S after it."""
        if self.wanted or not self.idle:
            self.echo_t = ECHO_S
        elif self.echo_t > 0.0:
            self.echo_t = max(0.0, self.echo_t - dt_tick)

    def pack(self) -> bytes:
        """The SNAPSHOT extension's payload: curl, brace, pop and store (0..255), flags (1: the ball
        is ready, 2: the curl key, 4: the brace key), the count of pops (mod 256), the strength of
        the pop of now (0..255), 0."""
        u8 = lambda x: int(max(0.0, min(1.0, x)) * 255.0 + 0.5)  # noqa: E731
        flags = (1 if self.ball else 0) | (2 if self.want["curl"] else 0) | (4 if self.want["brace"] else 0)
        return struct.pack(_EXT_FMT, u8(self.level["curl"]), u8(self.level["brace"]), u8(self.pop_level()),
                           u8(self.store_j / SHOW_FULL_J), flags, self.pops & 0xFF, u8(self.pop_out_j / SHOW_FULL_J), 0)

    def to_json(self) -> dict[str, Any]:
        return {"curl": round(self.level["curl"], 3), "brace": round(self.level["brace"], 3),
                "pop": round(self.pop_level(), 3), "pops": self.pops}


def unpack_ext(payload: bytes) -> dict[str, Any]:
    """The payload of ``Acts.pack`` as numbers (the tests and the tools)."""
    curl, brace, pop, store, flags, pops, power, _ = struct.unpack(_EXT_FMT, payload[:8])
    return {"curl": curl / 255.0, "brace": brace / 255.0, "pop": pop / 255.0, "store": store / 255.0,
            "ball": bool(flags & 1), "keys": {"curl": bool(flags & 2), "brace": bool(flags & 4)}, "pops": pops, "power": power / 255.0}


def pack_acts_ext(acts: Acts) -> Any:
    """The acts' SNAPSHOT extension (EXT_RANGE_ACTS)."""
    from .protocol import ExtensionSection

    return ExtensionSection(ext_id=EXT_RANGE_ACTS, payload=acts.pack())


def fold_back(j: np.ndarray, share: float) -> np.ndarray:
    """The contact impulse of each part (rows of ``j``, N s) with ``share`` of each limb's impulse
    moved to the part behind it."""
    out = j.copy()
    for limb, core in FOLD_TO.items():
        mv = j[limb] * share
        out[limb] -= mv
        out[core] += mv
    return out


def bind(asset: Any) -> dict[str, Any]:
    """What the acts need from the asset: the place of each cluster in his own shape and in the
    braced shape (relative to his centre, in his frame)."""
    n_p = int(asset.n_part_clusters)
    rest_c = np.asarray(asset.cluster_rest_centers, dtype=np.float32)
    com = (np.asarray(asset.Wm_norm_T[n_p], dtype=np.float64) @ np.asarray(asset.tet_verts, dtype=np.float64)).astype(np.float32)
    shape = np.ascontiguousarray(rest_c[:n_p] - com[None, :], dtype=np.float32)
    braced = shape.copy()
    for k, tgt in BRACE_TARGETS.items():
        braced[k] = np.asarray(tgt, dtype=np.float32) - com
    return {"shape": shape, "braced": braced}


def curl_dc(dc: np.ndarray, level: float, c_goal: np.ndarray, com: np.ndarray, fwd: np.ndarray) -> None:
    """Add the curl's goal offsets to ``dc`` (clusters: 0 head, 1 chest, 2 belly, 3 pelvis, 4 to 7
    the arms, 8 and 9 the legs). ``com``: his centre. ``fwd``: his front (unit)."""
    g = CURL_GAIN
    s = np.float32(level)
    belly = com + fwd * np.float32(CURL_BELLY_M)
    dc[0] += (belly - c_goal[0]) * (np.float32(g["head"]) * s)
    dc[1] += (com - c_goal[1]) * (np.float32(g["torso"]) * s)
    dc[3] += (com - c_goal[3]) * (np.float32(g["pelvis"]) * s)
    dc[8] += (belly - c_goal[8]) * (np.float32(g["leg"]) * s)
    dc[9] += (belly - c_goal[9]) * (np.float32(g["leg"]) * s)
    cover = c_goal[0] * np.float32(0.45) + belly * np.float32(0.55) + fwd * np.float32(0.03)
    for k, name in ((4, "arm_up"), (5, "arm_low"), (6, "arm_up"), (7, "arm_low")):
        dc[k] += (cover - c_goal[k]) * (np.float32(g[name]) * s)


def shape_dc(
    dc: np.ndarray, hold: float, braced: float, c_goal: np.ndarray, com: np.ndarray, rot: np.ndarray, data: dict[str, Any]
) -> np.ndarray:
    """Add the hold of his shape to ``dc``: each cluster goes ``hold`` of the way to its place in
    his own shape (``braced`` 0) or in the braced shape (``braced`` 1), round his centre ``com``,
    in his frame ``rot`` (columns: left, up, front). Returns the way of each cluster to its place
    (m), before the hold: the squash that the pop lets go of."""
    off = data["shape"] if braced <= 0.0 else data["shape"] + (data["braced"] - data["shape"]) * np.float32(min(1.0, braced))
    away = com[None, :] + off @ rot.T - c_goal
    dc += away * np.float32(hold)
    return away
