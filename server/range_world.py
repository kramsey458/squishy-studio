"""The Range: the room's right wall opens onto a Stunt Track of six rigs (docs/RANGE.md).

The player launches Boop to break a barrier or to ring a target, and Boop must stay
whole: too weak fails the goal, too hard knocks Boop out or pops a limb. This module
holds everything of the Range that is not the stand-in solver itself.
``server/toy_backend.py`` calls it through a few small hooks:

- ``tick_begin`` / ``tick_end``: once per tick, before and after the substeps
  (air forces of the tick, flight pose levels, steering, the run, the crush and
  the tear of the parts, the goals).
- ``apply_air``: once per substep, adds the tick's air force and steering
  couple to the vertex velocities.
- ``flight_pose``: once per substep, adds the spread or tuck pose to the
  cluster goals (zero net force, bounded power, like the body reflexes).
- ``strain_sample``: once per substep, the elastic energy of each part (crush).
- ``room_plane_hits`` / ``prop_plane_active`` / ``contact_box``: the open
  right wall (the ceiling and the right wall are gone; the floor and the sides
  of the lane stay).
- ``object_contacts``: the launcher's moving surface and the rig's pieces
  (``server/range_pieces.py``).
- ``substep_split``: a fast body near a surface steps in smaller substeps.
- ``command`` / ``scene`` / ``hello``: the wire (docs/PROTOCOL.md section 10).

The measures of the body (docs/RANGE.md section 6):

    Crush of a part p: its mean elastic energy per kilogram, from the solver's own
    shape-matching error (goal - position) of each vertex i in p,

        u_p = 1/2 * omega0^2 * sum_i m_i |g_i - x_i|^2 / sum_i m_i     [J/kg]

    sampled in every substep, as a moving mean over 3 ticks (50 ms), so that a
    spike of one substep never knocks Boop out, plus the kinetic energy per
    kilogram that the contacts took from the part in the same 3 ticks:

        k_p = sum over the window of sum_i 1/2 m_i (|v_i|^2 before - after the contacts)+ / M_p

    (The stand-in's contacts stop a vertex at once and its stiff clusters keep a
    hit body nearly rigid, so a hit stores little elastic energy: a 22 m/s hit on
    a wall gives under 10 J/kg. A real soft body stores that energy as strain; the
    stand-in loses it at the contact, so it is counted there. A part that stops
    dead from v takes v^2 / 2 per kg: the head's 85 J/kg is a stop from 13 m/s.)
    Over its limit
    (range_levels.PART_LIMIT_JKG times the factor of its gear) the head, the
    torso or the pelvis knocks Boop out, and an arm or a leg pops off. In the
    launch's window (the plate's push, then up to LAUNCH_WINDOW_S or his first
    touch) each limit is range_levels.LAUNCH_HOLD times higher: the launch is
    gentle on the body, the stop at a wall is not.

    Tear of a limb: the stretch ratio of the limb (the distance from the cluster that it
    hangs on, the shoulder or the hip, to its last cluster, over its rest length), held
    for 2 ticks. (A short bone alone, the hand, doubles its length at every launch of the
    soft stand-in: the work log has the measures.) Over
    range_levels.TEAR_LIMIT (the legs' limit times the kneepads' factor) the limb
    pops off.

    The launch, the hits and the hard surfaces behind a barrier are all real
    contacts: nothing in these measures is a multiplier.

The air model (one honest model, its constants and sources in
``docs/worklog/opus-range.md``):

    For each surface triangle t of the real, deformed skin, with vector area
    c_t (outward normal times area) and velocity relative to the air v_t:

        F_t = -1/2 * rho * C_max * max(0, c_t . v_t) * |v_t| * c_t / |c_t|

    That is a pressure p = 1/2 rho |v|^2 C_max cos(phi) on each face that
    meets the air (the "sine law" of inclined flat plates), and nothing on the
    lee side or in the shadow of a face nearer the oncoming air (a depth
    buffer seen from the flow). The velocity of a triangle comes from the 11
    shape-matching clusters (v_t = A v_k), and its force goes back to them by
    the same weights (F_k = A^T F_t); each cluster spreads its force over its
    vertices by mass. So the power of the air on the body is
    sum_t F_t . v_t <= 0 exactly: the air never adds energy, and the thin skin
    is never pushed in alone.

    rho   = 1.225 kg/m^3  (ISA sea level, 15 C)
    C_max = 1.17          (square flat plate normal to the flow, Hoerner,
                           Fluid-Dynamic Drag, 1965)
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .backend import CommandOutcome
from . import body2_air
from . import range_acts as ract
from . import range_far as rfar
from . import range_flight as rf
from . import soft_core
from . import range_hit as rhit
from . import range_hurt as rh
from . import range_launch as rlaunch
from . import range_levels as rl
from . import range_pilot as rpil
from . import range_progress as rp
from . import range_meters as rmet
from . import range_readout as rro
from . import range_powers as rpw
from . import range_run as rrun
from . import range_smash as rsm
from . import wreck as rwk
from . import toybox as tbx
from . import machine as mc
from . import track_picks as tpk
from . import range_zones as rz
from .range_pieces import RangeRig, rows_json
from .range_seat import (
    CANNON_RIG,
    COM_H_REST_M,
    REST_DEG,
    SEAT_CANNON,
    SEAT_CLEAR_M,
    SEAT_SLING,
    SLING_FORK,
    SLING_POUCH,
    SeatDeformer,
    cannon_lift,
    cannon_rig_frame,
    seat_hello_spec,
    seat_pose,
    sling_rig_frame,
)
from .range_wallet import RangeWallet
from .protocol import EV_RANGE, EventRecord

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RHO_AIR = 1.225  # kg/m^3, ISA sea level, 15 C
CP_MAX = 1.17  # pressure coefficient of a face square to the flow (flat plate, Hoerner 1965)
AIR_MIN_SPEED = 0.6  # m/s: below this the air force is under 0.02 N and is skipped
AIR_EVERY_TICKS = 2  # the air force is computed at 30 Hz and held for 2 ticks (cost, see the worklog)
SHADOW_CELL_M = 0.025  # cell of the depth buffer seen from the oncoming air (surface edges are ~1.5 cm)
SHADOW_DEPTH_M = 0.03  # a face this far behind the front face of its cell is in its shadow

# Limits of the CPU stand-in (HELLO.limits, measured by tests/server/measure_range.py G4)
RANGE_RELATIVE_FROM_M = 64.0  # m: beyond this the cluster sums are relative to one vertex (float32 precision)
BODY_SPEED_MAX_MPS = 40.0  # the fastest whole-body speed that passes G4 (45 m/s into the floor leaves 25 tets flipped)
VERTEX_SPEED_LIMIT_MPS = 60.0  # safety clamp per vertex (spin adds to the body speed)
ROLLBACK_SPEED_MPS = 80.0  # a vertex faster than this is a runaway (rollback cause 3)
SPIN_KEEP_RADS = 14.0  # the spin of the whole body that the damping keeps (the room lifted it to 100)
SPLIT_STEP_M = 0.03  # a fast body near a surface moves at most this far per substep
SPLIT_FROM_MPS = 21.0  # below this speed (15 m/s x 1.4, the old vertex clamp) nothing changes
SPLIT_MAX = 8
# A long flight often grazes a side wall of the lane (z = +-0.8 m) at 0.5 to 2 m/s, and a low shot
# skids along the floor at 25 m/s: with a split from the flight speed each took 3 to 4 steps of the
# soft body for each substep. Below this speed toward the plane he slides along it (worklog perf2).
PLANE_SLIDE_MPS = 6.0

# Steering of a spread Boop (a flying squirrel's reflex): a couple from the air, bounded by
# q * S * c * Cm_max. Boop steers with its spread limbs; the panels above give the forces.
STEER_AREA_M2 = 0.12  # Boop's spread planform
STEER_CHORD_M = 0.40  # Boop's length head to feet
STEER_CM_MAX = 0.15  # control moment coefficient (order of an elevator's authority)
STEER_OMEGA = 9.0  # rad/s, natural frequency of the righting reflex (critically damped, settles in about 0.4 s)
GLIDE_PITCH_DEG = 20.0  # nose up from the horizontal that the reflex holds (measured, see the worklog)
STEER_MIN_SPEED = 3.0  # m/s

# The glide membrane of a spread Boop: skin between the arms and the legs, like a flying squirrel's
# patagium or a wing suit. Lift is square to the flight path (no work in still air); the membrane's
# own drag is lift / GLIDE_LD (always against the motion). Boop trims the membrane to its best angle
# to the flight path, so C_L is fixed while the belly faces down; on its back or side it gives no lift.
GLIDE_AREA_M2 = 0.18
GLIDE_CL = 0.9  # a cambered membrane at its best angle (wing suits: 0.6 to 1.0)
GLIDE_LD = 5.0  # lift to drag of the membrane alone (the body's own drag comes from the outline)
GLIDE_LOAD_MAX = 1.3  # the most lift, in Boop's weights: a gentle climb when fast, never a loop
G_MPS2 = 9.81

# Flight pose (cluster goal offsets in Boop's body frame: x left, y up, z front)
POSE_TAU_S = 0.10  # muscle time constant of a pose change
POSE_POWER_MAX_W = 40.0  # bounded active power, like the body reflexes
POSE_MAX_OFFSET_M = 0.15  # largest goal offset of one cluster
SPREAD_TARGETS: dict[int, tuple[float, float, float]] = {
    # cluster: rest centre in the body frame -> spread centre (arms up and out, legs apart)
    4: (0.135, 0.230, -0.010),
    5: (0.215, 0.265, -0.020),
    6: (-0.135, 0.230, -0.010),
    7: (-0.215, 0.265, -0.020),
    8: (0.115, 0.030, -0.010),
    9: (-0.115, 0.030, -0.010),
    0: (0.0, 0.340, 0.0),
}
SPREAD_GAIN = {0: 0.30, 4: 0.55, 5: 0.65, 6: 0.55, 7: 0.65, 8: 0.50, 9: 0.50}
TUCK_RELAX_MPS = 3.0  # slower than this, the tuck lets go
TUCK_FLEX = 0.25  # bones shorten by this part in a full tuck (the curl reflex goes to 0.52; at 0.3 two tets stay flipped)

# The run. It ends when Boop is slow on the ground (no long roll to a stop: the stop of a run to the
# next launch is 3 s or less), FAIL_END_S after a part gave out, or after RUN_MAX_S.
REST_SPEED_MPS = 1.5
REST_HOLD_S = 0.25
REST_LOW_M = 0.30  # a centre this low is on the floor in any pose (Boop stands at 0.21)
STILL_SPEED_MPS = 0.35  # truly at rest anywhere (including atop a fallen slab or foam mat)
STILL_END_S = 1.25  # run ends in < 2 s after Boop comes to rest anywhere
RUN_MAX_S = 30.0
# A wrecking course's run waits for its structures: until no block moves and nothing broke for
# WRECK_QUIET_S, and WRECK_WAIT_MAX_S after the launch at most (server/wreck.py).
WRECK_QUIET_S = 0.8
WRECK_WAIT_MAX_S = 14.0
FAIL_END_S = 1.2  # time to see the knock-out or the pop before the card
LIMP_HOLD_S = 0.5  # a knocked-out Boop stays dazed this long past each tick: limp until the next launch
# A stall ends a run too: no new distance for STALL_S while slower than STALL_SPEED_MPS on the ground,
# or no new distance for STALL_WALL_S after a hit on the goal that did not break it
STALL_S = 2.5
STALL_GAIN_M = 0.5
NEAR_GOAL_M = 0.7  # how far before a goal's far side his centre is when he comes to it (the card: too high)
STALL_SPEED_MPS = 3.0
STALL_WALL_S = 1.0
BOUNCE_MIN_AIR_S = 0.15
BOUNCE_MIN_SPEED_MPS = 1.0
MEASURES = ("distance_m", "max_height_m", "top_speed_mps", "air_time_s", "bounces", "peak_force_n")

# The crush of a part: the moving mean of its elastic energy per kilogram over CRUSH_TICKS ticks, plus
# half the square of the speed that the contacts took from Boop through that part over the same time:
# the contact impulse on the part's vertices over Boop's whole mass (the launcher's push and a pad's
# whole-body kick are no hit). A head-first stop from v puts about (1.15 v)^2 / 2 on the head; a flat
# landing shares it among the parts that touch; a slow stop in foam spreads it over more time.
CRUSH_TICKS = 3
CRUSH_WINDOW_S = CRUSH_TICKS / 60.0
# The tear of a limb: its bone's stretch ratio, held for TEAR_TICKS ticks.
TEAR_TICKS = 2
# The launch's window for the limits (range_levels.LAUNCH_HOLD): the plate's push, then up to this long
# after the plate stops, or to his first touch of the ground or a piece after the crush window. The
# limbs of a soft body whip after the push, and their load is at its top 0.05 to 0.1 s after the
# release. tests/server/measure_launch_load.py measures the launch's load over the same window.
LAUNCH_WINDOW_S = 0.25
# A part's strain passes these shares of its limit: an event (the part warms from 0.5, the gear
# sparks from 0.75). The client fades the warmth by itself.
LOAD_STEPS = (0.5, 0.6, 0.7, 0.75, 0.8, 0.9)

# Objects of the range (test toys that range_place puts on the track)
FAN = {
    "kind": "fan",
    "radius": 2.0,  # m, the column of rising air
    "height": 14.0,  # m
    "w0": 55.0,  # m/s at the vent, like a vertical wind tunnel that people fly in (50-80 m/s).
}
BOUNCER = {
    "kind": "bouncer",
    "half_x": 0.7,  # m
    "half_z": 0.8,  # m (the lane is 1.6 m wide)
    "top": 0.14,  # m, the membrane height
    "restitution": 0.90,  # membrane energy return 0.81 (trampoline)
    "slip_keep": 0.995,  # tangential speed kept per substep on the membrane
}
OBJECT_KINDS = {"fan": FAN, "bouncer": BOUNCER}

# Launchers (docs/RANGE.md section 5). The power of a launcher is its exit speed at a full pull
# (server/range_progress.py KIT). A launch is a real contact: a plate square to the launch line (the
# sling's pouch, the cannon's piston) pushes the vertices of its own parts of Boop (PUSHED_PARTS). It
# moves over its fixed stroke L like a released spring, a(s) = (v^2 / L)(1 - s / L), to the launch
# speed v = pull x its top speed, keeps v until Boop's centre is as fast, and stops. The rest of the
# body follows by its own elasticity (a squash and a stretch), so the push loads the pushed parts:
# their crush comes from the solver and grows with the square of the pull.
# Two identities (2026-12-07, the launcher decision): the Sling's pouch holds his chest (the torso
# only) over a band stroke of 0.45, 0.60 or 0.65 m, upright, aimed from 0 to 85 deg: the high lob,
# and an over-pull knocks him out through his chest. The Spring Cannon's piston pushes his trunk over
# 0.30 m, head first along the barrel, aimed from -30 to 45 deg: the flat breacher, and an overcharge
# crushes his hips or his legs.
LAUNCHERS = ("sling", "cannon")
PUSHED_PARTS: dict[str, tuple[str, ...]] = {"sling": ("torso",), "cannon": ("torso", "pelvis")}
SLING_STROKE_M = ((18.0, 0.45), (22.0, 0.60), (26.0, 0.65))  # (top speed, stroke) of each sling tier
CANNON_STROKE_M = 0.30
FOLLOW_SHARE = 0.97  # the plate keeps its speed until Boop's centre moves at this share of it
FOLLOW_MAX_S = 0.15  # and at most this long in all
LAUNCH_ANGLE_DEG: dict[str, tuple[float, float]] = {"sling": (0.0, 85.0), "cannon": (-30.0, 45.0)}
LAUNCH_ANGLE_MIN_DEG = min(a for a, _ in LAUNCH_ANGLE_DEG.values())  # the envelope of both
LAUNCH_ANGLE_MAX_DEG = max(b for _, b in LAUNCH_ANGLE_DEG.values())
PULL_MIN = 0.08  # a shorter pull is no launch
SOFT_MAX = 3.0  # range_launch "soft": the highest factor on the hurt limits (a new player's first launches)
# Seat constants (SEAT_SLING, SEAT_CANNON, SEAT_CLEAR_M, COM_H_REST_M, SLING_FORK, SLING_POUCH,
# CANNON_RIG) and geometry helpers (cannon_lift, seat_pose) live in server/range_seat.py so the
# quasi-static soft-body collider and the client's 3D launcher share one source of truth.
VOID_RUN_M = 2.0  # a run that went less far is no run (no pay, no card)
# The dart of a tucked Boop: head first along the flight, by the same bounded righting reflex as the
# spread, with the tucked planform. A ball has little aerodynamic moment, so it turns slowly when slow.
DART_AREA_M2 = 0.06
# The run leaves the rig: past its right end by this much, it ends
OUT_OF_RIG_M = 4.0

RANGE_EV_START = 1
RANGE_EV_END = 2
RANGE_EV_BOUNCE = 3
RANGE_EV_VOID = 4  # a run under VOID_RUN_M
RANGE_EV_HIT = 5  # a hit on a goal ended or met it: vec = [piece id, met 0/1, force N], magnitude = force / need
RANGE_EV_GAVE = 6  # a part gave out: vec = [part index, 1 knock-out / 0 pop, 1 crush / 2 tear], magnitude = strain / limit
RANGE_EV_LOAD = 7  # a part's strain passed a step of its limit: vec = [part index, strain, limit], magnitude = share
RANGE_EV_LAUNCHED = 8  # the launcher's plate stopped: vec = Boop's velocity, magnitude = the trunk's crush share
# Where a part was hit, sent just before the RANGE_EV_LOAD or the RANGE_EV_GAVE of that part (for the
# page's picture of the injury; it changes no result). The event's place is the contact point on the
# part. vec = [part index, x, y of the push's direction, from the thing into Boop]. magnitude = 1 with a
# contact in the last WHERE_WINDOW_S, 0 with none (a tear, the launcher's push): the place is then the
# part's centre and the direction is 0.
RANGE_EV_WHERE = 9
WHERE_WINDOW_S = 0.12
WHERE_MIN_MPS = 0.05  # a contact that takes less speed from the part is no hit

# The pose of the kit that each act of the body needs (range_progress.KIT, RangeWorld.pose_ok)
ACT_POSE = {"curl": "ball", "brace": "brace"}

RANGE_COMMANDS = frozenset({
    "range",
    "range_aim",
    "range_hold",
    "range_tense",
    "range_pitch",
    "range_burn",
    "range_act",
    "range_again",
    "range_end",
    "range_launch",
    "range_level",
    "range_kit",
    "range_place",
    "range_remove",
    "range_clear",
    "range_restore",
    "range_buy",
    "range_equip",
    "range_run",
}) | tbx.TOY_COMMANDS | mc.MACHINE_COMMANDS

# The boosts of the kit in real units (server/range_progress.py boosts, set_kit)
RANGE_BOOSTS = (*(row["boost"] for row in rp.KIT.values()), *rp.FIXED_BOOSTS, "range_open")

# Magnet's metals (server/range_powers.py): the piece materials that pull him
NET_FALL_MIN_G = 0.15  # a run's powers leave him at least this part of his weight (no rise for ever)
METALS = frozenset({"steel", "brass", "iron"})

# Room planes that the open range changes: 1 ceiling (open sky, also over the room), 3 right wall (gone).
# The floor, the left wall and the back and front walls (the sides of the lane) stay at every x.
OPEN_PLANES = frozenset({1, 3})


def plane_party(plane: int) -> int:
    return 0x10000000 | int(plane)


def soft_party(body: int, piece: int) -> int:
    return 0x30000000 | (int(body) << 16) | int(piece)


@dataclass(slots=True)
class RangeObject:
    oid: int
    kind: str
    x: float  # world x of the centre
    z: float = 0.0
    params: dict[str, float] | None = None

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.oid, "kind": self.kind, "x": round(self.x, 3), "z": round(self.z, 3)}
        if self.params:
            out["params"] = dict(self.params)
        return out


@dataclass(slots=True)
class RunState:
    run_id: int
    t_start: float
    start_x: float
    level: str = ""
    launcher: str = ""
    distance_m: float = 0.0
    max_height_m: float = 0.0
    top_speed_mps: float = 0.0
    air_time_s: float = 0.0
    bounces: int = 0
    peak_force_n: float = 0.0
    airborne_s: float = 0.0
    rest_s: float = 0.0
    clear_rest_s: float = 0.0
    still_s: float = 0.0
    time_s: float = 0.0
    end: str = ""
    final_x: float = 0.0
    cross_y: dict = field(default_factory=dict)  # goal key -> his height when he passed its far side (the card: over or under)
    near_y: dict = field(default_factory=dict)  # goal key -> his height when he came to it (NEAR_GOAL_M; the card: too high)
    prog_m: float = 0.0  # the distance at the last progress (stall rule)
    stall_s: float = 0.0
    pull: float = 0.0
    angle_deg: float = 0.0
    launch_mps: float = 0.0
    soft: float = 1.0  # a new player's first launches: his hurt limits are this many times higher
    # The goals
    goal_hits: int = 0
    goal_met: bool = False  # all the goals of the rig are met
    # The body
    crush: np.ndarray = field(default_factory=lambda: np.zeros(len(rl.PARTS)))  # the peak crush of each part (J/kg)
    crush_share: np.ndarray = field(default_factory=lambda: np.zeros(len(rl.PARTS)))  # peak crush / limit
    tear: np.ndarray = field(default_factory=lambda: np.ones(len(rl.PARTS)))  # the peak held stretch of each limb
    tear_share: np.ndarray = field(default_factory=lambda: np.zeros(len(rl.PARTS)))  # peak held stretch / limit
    load_step: np.ndarray = field(default_factory=lambda: np.zeros(len(rl.PARTS), dtype=np.int64))
    gave: list[int] = field(default_factory=list)  # parts that gave out, in order
    gave_share: dict[int, float] = field(default_factory=dict)  # strain / limit when it gave out
    gave_how: dict[int, str] = field(default_factory=dict)  # "crush" or "tear"
    gave_when: dict[int, str] = field(default_factory=dict)  # "launch" or "flight"
    gave_t: dict[int, float] = field(default_factory=dict)  # run.time_s when the part gave out
    launch_crush: float = 0.0  # the peak crush share of the trunk during the launch push
    launch_crush_jkg: float = 0.0  # the same in J/kg
    launching: bool = True  # the launcher's plate still pushes
    launch_end_s: float = -1.0  # run time when the plate stopped (the crush window still holds the push)
    left_launcher: bool = False  # the launch's window is over (LAUNCH_WINDOW_S): the limits are the plain ones
    ko: bool = False
    fail_s: float = -1.0  # time since the first part gave out (-1: none)

    def measures(self) -> dict[str, float]:
        return {
            "distance_m": round(self.distance_m, 3),
            "max_height_m": round(self.max_height_m, 3),
            "top_speed_mps": round(self.top_speed_mps, 3),
            "air_time_s": round(self.air_time_s, 3),
            "bounces": int(self.bounces),
            "peak_force_n": round(self.peak_force_n, 1),
        }


@dataclass(slots=True)
class AirReport:
    """The air force of the last tick (tests and the HUD read it)."""

    force: np.ndarray = field(default_factory=lambda: np.zeros(3))  # N, total
    drag_n: float = 0.0
    lift_n: float = 0.0
    speed_mps: float = 0.0  # speed of the centre relative to the air
    area_m2: float = 0.0  # windward area projected on the plane square to the flow
    steer_nm: float = 0.0
    glide_n: float = 0.0  # lift of the glide membrane
    flutter_mps: float = 0.0  # the speed of his limbs across the wing (server/range_flight.py)
    glide_force: np.ndarray = field(default_factory=lambda: np.zeros(3))  # N, the membrane's lift and drag (not in `force`)
    u: np.ndarray = field(default_factory=lambda: np.array([1.0, 0.0, 0.0]))  # flow direction (body vs air)


class RangeWorld:
    """State of the Range for one backend. All methods run on the simulation thread."""

    def __init__(
        self,
        room_min: np.ndarray,
        room_max: np.ndarray,
        preset_params: dict[int, dict[str, float]] | None = None,
    ) -> None:
        self.room_min = np.asarray(room_min, dtype=np.float32).copy()
        self.room_max = np.asarray(room_max, dtype=np.float32).copy()
        self.open_x = float(self.room_max[0])
        self.on = False
        self._preset: int = 1
        self._zone_key: tuple[Any, ...] | None = None  # the launch zones' cache (launch_zones)
        self._zone: dict[str, Any] = {}
        self._preset_params = preset_params
        self._seating: SeatDeformer | None = (
            SeatDeformer(preset_params) if preset_params is not None else None
        )
        self._seat_launcher = "sling"
        self._seat_ang = float(REST_DEG["sling"])
        self._seat_pull = 0.0
        self._seat_applied_key: tuple[Any, ...] | None = None
        # The part of each surface vertex as text (the client draws the gear and the warmth on it), and
        # whether a HELLO went out without it: a client that connects before the backend has loaded
        # Boop (the web preview always does) gets it in SCENE.range (docs/PROTOCOL.md 10.1)
        self._surf_text: str | None = None
        self._parts_late = False
        self.objects: dict[int, RangeObject] = {}  # the level's fans and bouncers, and test objects
        self._next_oid = 1
        self.hold = False
        self.spread = 0.0
        self.tuck = 0.0
        self.phase = "off"  # off | room | flight | tally
        self.run: RunState | None = None
        self.last_run: dict[str, Any] | None = None
        self.best: dict[str, float] = {}
        self.runs_done = 0
        self.kit: dict[str, float] = rp.boosts({}, 0)  # the kit in real units (set_kit)
        self.wallet = RangeWallet()  # the one money of the game (server/range_wallet.py)
        self.kit_levels: dict[str, int] = {}  # the test kit (range_kit)
        self.level_idx = 0
        self.course = ""  # "" for short stages 1..6; "viaduct" or "field" for long courses
        self.free_kit = False
        self.glide_tier = 0  # the wings that act now (server/range_flight.py GLIDE_TIERS)
        self._glide_hook: int | None = None  # the test hook range_kit glide: it wins over the kit
        self._crew_hook: int | None = None  # the test hook range_kit crew: it wins over the odometer
        self.test_open = False  # the test hook range_kit open: each long course is open
        self.field_best_m = 0.0
        self._field_sec = -999
        self.far = rfar.FarField()  # the Far Field (server/range_far.py): on while the course is the Field
        self.pilot = rpil.Pilot()  # the pitch keys and the burn key (server/range_pilot.py)
        self._flutter_lp = None  # the low-pass of his limbs' motion across the wing (range_flight.compute_wing_polar)
        self._rho_now = RHO_AIR  # the air's density at his height (the Far Field's thin air)
        self._wing_w: np.ndarray | None = None
        self._bouncer_kick = np.zeros(3)
        self.launcher = "sling"
        self.pieces = RangeRig()  # the rig on the shared piece engine (server/range_pieces.py)
        self.toybox = tbx.ToyBox()  # the player's toys and the build of each stage (server/toybox.py)
        self.toybox.set_owned(self.wallet.progress.toy_counts())
        self.body_toys = tbx.BodyToys()  # the balloons and the rocket on Boop now (a run, or the room)
        self.machine_run = mc.MachineRun()  # the player's machine on his track, in a run (server/machine.py)
        self.zones = rz.ZoneRun()  # the places along his track (server/range_zones.py)
        self.slabs = rhit.RangeSlabWorld()  # real physical barrier slabs (server/range_hit.py)
        # The wrecking courses' blocks (server/wreck.py): empty on every other stage
        self.wreck = rwk.WreckWorld()
        self.machine_run.wreck = self.wreck  # his contraption's weights and seesaws live in it (server/machine.py)
        # The world along his track breaks: its houses and set pieces in the same block world (server/range_smash.py)
        self.smash = rsm.WorldSmash()
        self.zones.smash = self.smash
        rro.WRECK_DESCRIBE = self.wreck.describe
        self._built_level_key: tuple[Any, ...] | None = None
        self._spread_pre: list[tuple[int, np.ndarray, np.float32]] = []
        self._pose_dc: np.ndarray | None = None
        self.best_goal: dict[str, float] = {}  # "stage/piece" -> the hardest hit (the bar's mark, N)
        self.limp = False  # knocked out: no flight pose
        self._t_sub = 0.0  # time of the substeps (the barriers' window)
        self._vcom_prev = np.zeros(3, dtype=np.float64)
        self._record: dict[str, Any] | None = None  # the record of the last run (take_run_record)
        self.hurt_log = rro.HurtLog(rl.PARTS)  # the facts of the run's hurts for the card (server/range_readout.py)
        # The meters of speed and force (server/range_meters.py): each hit of a run, and the marks
        self.hit_meter = rmet.HitMeter()
        self._shares_now = np.zeros(len(rl.PARTS))
        self._run_marks: dict[str, Any] | None = None
        # Barriers keep their damage between the tries of a stage (server/range_hit.py). False: each
        # try starts whole (the test hook range_kit carry: the stage proofs measure the whole window)
        self.carry_on = True
        self._void_reset = False
        self._mass_kg = 5.76  # Boop's mass; set from the asset
        self._w_com: np.ndarray | None = None
        # His centre over his feet at rest (m): measured on the body's asset when it is set up; until
        # then (a hello before the first body) the stand-in's value
        self.com_h = COM_H_REST_M
        self.rest_h = 0.40
        self._next_run_id = 1
        self.scene_dirty = False
        self.events: list[Any] = []
        self.air = AirReport()
        # Crush and tear (docs/RANGE.md section 6)
        self._vpart: np.ndarray | None = None  # (N,) part index of each vertex
        self._part_mass = np.ones(len(rl.PARTS))
        self._vmass64: np.ndarray | None = None
        self._u_sum = np.zeros(len(rl.PARTS))  # elastic energy per kg summed over the substeps of this tick
        self._u_n = 0
        self._u_ring: deque[tuple[np.ndarray, int]] = deque()
        # (time, contact impulse on each part) of each substep in the last CRUSH_WINDOW_S (N s)
        self._dv_ring: deque[tuple[float, np.ndarray]] = deque()
        self._dv_tick = np.zeros(len(rl.PARTS))  # the most speed taken through each part in this tick (m/s)
        self._local_dv_tick = np.zeros(len(rl.PARTS))  # local |J_p| / m_p in post-launch flight (m/s)
        self.part_local_dv = np.zeros(len(rl.PARTS))
        self._v_before: np.ndarray | None = None
        # Where the contacts last took speed from each part: the place, the push's direction, the time
        self._hit_at = np.zeros((len(rl.PARTS), 3))
        self._hit_dir = np.zeros((len(rl.PARTS), 3))
        self._hit_t = np.full(len(rl.PARTS), -1.0e9)
        self._kick_before = np.zeros(3)
        self.part_elastic = np.zeros(len(rl.PARTS))
        self.part_dv = np.zeros(len(rl.PARTS))
        self.part_crush = np.zeros(len(rl.PARTS))  # the crush of each part now (J/kg, moving mean)
        self._limb_bones: list[tuple[int, int, int, float]] = []  # (root cluster, end cluster, part, rest length)
        self._stretch_ring: deque[np.ndarray] = deque()
        self.part_tear = np.ones(len(rl.PARTS))  # the held stretch of each limb now (1 for the core)
        self._piston: dict[str, Any] | None = None  # the launch push in progress
        # Per-tick caches (allocated when the asset is known)
        self._asset: Any = None
        self._acc_air: np.ndarray | None = None  # (N, 3) m/s^2 of the air on every vertex
        self._air_active = False
        self._steer_dv: np.ndarray | None = None  # (n_tet, 3) m/s per substep (a pure rotation)
        self._steer_active = False
        self._touch_prev = True
        self._com = np.zeros(3, dtype=np.float64)
        self._vcom = np.zeros(3, dtype=np.float64)
        self.last_split = 1
        self.max_split = 1
        self._w_com32: np.ndarray | None = None
        self.muscle_work_j = 0.0  # positive work of the flight pose so far (tests read it)
        self.pose_enabled = True  # False: a passive Boop with no flight pose (measurements of the physics alone)
        self._lead_row: np.ndarray | None = None
        self._lead_inertia = 0.07
        self._vmass32: np.ndarray | None = None
        self._lead_mem: np.ndarray | None = None  # the smoothed line and spin of the brace's reflex
        self.acts = ract.Acts()  # the acts that the player holds: curl and brace (server/range_acts.py)
        self._act_v: np.ndarray | None = None  # his centre's velocity at the tick before (the push of a hit)
        self._act_data: dict[str, Any] | None = None
        self._air_tick = 0
        self._air_fresh = False
        self._split_clear_subs = 0
        self._wm_rows: dict[int, np.ndarray] = {}
        # Runs with picks (server/range_run.py): the run, and the sum of its powers now
        # (server/range_powers.py). With no run the sum changes nothing.
        self.runmode = rrun.RunMode()
        self.fx = rpw.fx_of([])
        self.tp_flight = tpk.Flight()  # his track's powers in this flight (server/track_picks.py)
        self._params_key: tuple[Any, ...] | None = None
        self._params_now: dict[str, float] | None = None
        self._pw_landings = 0  # the landings of this flight (Pogo)
        self._pw_apex = False  # the push at the top of the first arc is spent (Second Wind)
        self._pw_vy = 0.0
        self._pw_breaks = 0  # goals broken in this tick (the Snowball grows at the tick's end)
        self._pre_run: tuple[int, str, str] | None = None  # the stage before a run (the run ends there)
        self._build_level()

    # ------------------------------------------------------------------
    # Asset
    # ------------------------------------------------------------------

    def _warm_hurt(self) -> None:
        """Make the cache of the hurt physics (range_hurt.get_hurt_asset) at the choice of a stage.
        Else the first part that fails in a session makes it in the middle of a launch (about 20 ms
        of one tick in the page). It only reads the asset: no value of a run changes."""
        if self._asset is not None:
            rh.get_hurt_asset(self._asset)

    def bind_asset(self, asset: Any) -> None:
        if self._asset is asset:
            return
        self._asset = asset
        tris = np.asarray(asset.surf_tris, dtype=np.int32)
        self._t0 = tris[:, 0]
        self._t1 = tris[:, 1]
        self._t2 = tris[:, 2]
        self._tri_flat = tris.reshape(-1)
        self._tris = tris
        self._idx9 = (tris[:, :, None] * 3 + np.arange(3, dtype=np.int32)[None, None, :]).reshape(-1)
        self._n_surf = int(len(asset.surf_vert_ids))
        self._surf_ids = np.asarray(asset.surf_vert_ids, dtype=np.int32)
        # The air acts through the material: the force on a face goes to the shape-matching
        # clusters that the face belongs to (membership w, a partition of 1 at each vertex) and is
        # spread over each cluster's mass. A face moves with the velocity of its clusters.
        n_p = asset.n_part_clusters
        m64 = np.asarray(asset.vert_mass, dtype=np.float64)
        wn = np.asarray(asset.Wm_norm_T[:n_p], dtype=np.float64)  # (P, N): m_j w_jk / M_k
        w = wn * np.asarray(asset.cluster_mass, dtype=np.float64)[:, None] / m64[None, :]  # (P, N)
        w /= np.maximum(1e-12, w.sum(axis=0, keepdims=True))
        w_surf = w[:, self._surf_ids].T  # (n_surf, P)
        self._A_tri = np.ascontiguousarray(
            (w_surf[tris[:, 0]] + w_surf[tris[:, 1]] + w_surf[tris[:, 2]]) / 3.0, dtype=np.float32
        )  # (T, P)
        self._wn32 = np.ascontiguousarray(wn, dtype=np.float32)  # cluster velocity V_k = wn @ vel
        self._G = np.ascontiguousarray((wn / m64[None, :]).T, dtype=np.float32)  # (N, P): accel = G @ F_k
        self._acc_air = np.zeros((len(m64), 3), dtype=np.float32)
        self._w_com = np.asarray(asset.Wm_norm_T[asset.n_part_clusters], dtype=np.float64)
        rest = np.asarray(asset.tet_verts, dtype=np.float64)
        self.com_h = float((self._w_com @ rest)[1] - rest[:, 1].min())  # his centre over his feet at rest
        self.rest_h = float(rest[:, 1].max() - rest[:, 1].min())  # standing height at rest (m)
        self._mass_kg = float(np.sum(np.asarray(asset.vert_mass, dtype=np.float64)))
        self._w_com32 = np.ascontiguousarray(asset.Wm_norm_T[asset.n_part_clusters], dtype=np.float32)
        m = np.asarray(asset.vert_mass, dtype=np.float64)
        self._colw = {
            int(pid): (m @ np.asarray(W, dtype=np.float64)[:, :n_p]).astype(np.float32)
            for pid, W in asset.W_fused_presets.items()
        }
        self._wm_rows = {
            int(pid): np.ascontiguousarray((np.asarray(W, dtype=np.float64)[:, :n_p] * m[:, None]).T, dtype=np.float32)
            for pid, W in asset.W_fused_presets.items()
        }
        # The part of each vertex: the most common part of its tets (as the solver's own clusters)
        votes = np.zeros((len(m64), len(asset.part_names)), dtype=np.float32)
        tets = np.asarray(asset.tets)
        for col in range(4):
            np.add.at(votes, (tets[:, col], np.asarray(asset.tet_part)), 1.0)
        part_of_name = np.array([rl.PARTS.index(n) if n in rl.PARTS else 1 for n in asset.part_names], dtype=np.int64)
        self._vpart = part_of_name[votes.argmax(axis=1)]
        self.surf_part = self._vpart[self._surf_ids].astype(np.int64)
        self._pushed = {k: np.nonzero(np.isin(self._vpart, [rl.PARTS.index(p) for p in parts]))[0] for k, parts in PUSHED_PARTS.items()}
        self._vmass64 = m64
        self._part_mass = np.maximum(1e-6, np.bincount(self._vpart, weights=m64, minlength=len(rl.PARTS)))
        self._wc32 = np.ascontiguousarray(asset.Wm_norm_T[:n_p], dtype=np.float32)
        # The part of each cluster (by mass), and the limb bones: a bone whose child cluster is in an
        # arm or a leg (the upper arms, the hands and the legs)
        cl_part = [
            int(np.argmax(np.bincount(self._vpart, weights=np.asarray(asset.Wm_norm_T[k], dtype=np.float64), minlength=len(rl.PARTS))))
            for k in range(n_p)
        ]
        # A limb's chain: from the cluster it hangs on (the shoulder or the hip) to its last cluster
        rc = np.asarray(asset.cluster_rest_centers, dtype=np.float64)
        self._limb_bones = []
        bones = [(int(asset.bone_p[b]), int(asset.bone_c[b])) for b in range(len(asset.bone_p))]
        for part in range(len(rl.PARTS)):
            if rl.PARTS[part] not in rl.TEAR_LIMIT:
                continue
            limb = [(pa, ch) for pa, ch in bones if cl_part[ch] == part]
            if not limb:
                continue
            parents = {pa for pa, _ in limb}
            root = next(pa for pa, ch in limb if cl_part[pa] != part)
            end = next(ch for _, ch in limb if ch not in parents)
            self._limb_bones.append((root, end, part, float(np.linalg.norm(rc[end] - rc[root]))))
        self._wing_w = rf.wing_cluster_weights(asset)
        rest_c = asset.cluster_rest_centers
        sp_keys = list(SPREAD_TARGETS.keys())
        self._spread_idx = np.array(sp_keys, dtype=np.intp)
        self._spread_off = np.ascontiguousarray(
            np.stack([np.asarray(SPREAD_TARGETS[k], dtype=np.float32) - rest_c[1] for k in sp_keys], axis=0),
            dtype=np.float32,
        )
        self._spread_gain = np.array([SPREAD_GAIN[k] for k in sp_keys], dtype=np.float32)[:, None]
        self._pose_dc = np.zeros((n_p, 3), dtype=np.float32)
        self._act_data = ract.bind(asset)
        # The line from his feet to his head (the acts' turn reflex) and his inertia at rest
        self._lead_row = np.ascontiguousarray(self._wn32[0] - np.float32(0.5) * (self._wn32[8] + self._wn32[9]))
        r0 = rest - (self._w_com @ rest)[None, :]
        self._lead_inertia = float(m64 @ (r0 * r0).sum(axis=1)) * (2.0 / 3.0)
        self._vmass32 = np.ascontiguousarray(m64, dtype=np.float32)

    # ------------------------------------------------------------------
    # The level
    # ------------------------------------------------------------------

    @property
    def open(self) -> bool:
        return self.on

    def level_row(self) -> dict[str, Any]:
        if self.course and self.course in rf.LONG_COURSES:
            return rf.LONG_COURSES[self.course]
        return rl.level(self.level_idx)

    def levels_open(self) -> int:
        return max(1, min(rl.level_count(), int(self.kit.get("range_open", 1.0))))

    def rig_origin(self) -> tuple[float, float]:
        """World x and y of the rig's x = 0, y = 0."""
        return self.open_x + rl.RIG_GAP_M, float(self.room_min[1])

    def launch_point(self) -> np.ndarray:
        """World x, y of the launcher's x = 0 at the stage's ledge."""
        ox, oy = self.rig_origin()
        lp = self.level_row().get("launch", [0.0, 0.0])
        return np.array([ox + float(lp[0]), oy + float(lp[1])])

    def _build_field_window(self, sec_center: int) -> None:
        """Build or slide the active repeating-section physics window on the endless Open Field."""
        ox, oy = self.rig_origin()
        ox -= self.far.x0  # the Far Field's moving origin: the yard stays at its true place
        row = self.level_row()
        pieces, objs, x_lo, x_hi = rf.field_window(sec_center)
        self._field_sec = int(sec_center)
        w = max(300.0, x_hi - x_lo)
        self.pieces.build(
            pieces,
            ox,
            oy,
            [w, float(row.get("size", [2000.0, 32.0])[1])],
            x_lo=x_lo,
            pad_speed_max=float(row.get("pad_speed_max", rf.FIELD_PAD_SPEED_MAX)),
            length_max=float(row.get("length_max", 24.0)),
            width_max=max(600.0, w + 32.0),
        )
        # Keep player-placed test toys (oid > 0); replace course-owned objects (oid < 0)
        self.objects = {k: o for k, o in self.objects.items() if o.oid > 0}
        for spec in objs:
            params = {k: float(v) for k, v in spec.items() if k not in ("kind", "x", "z")}
            self._place(
                str(spec["kind"]),
                ox + float(spec["x"]),
                float(spec.get("z", 0.0)),
                level=True,
                params=params or None,
            )

    def _level_build_key(self) -> tuple[Any, ...]:
        ox, oy = self.rig_origin()
        return (self.on, self.course, int(self.level_idx), round(ox, 4), round(oy, 4), self.toybox.signature(self.stage_key()))

    def stage_key(self) -> str:
        """The key of the stage that shows: a course's key, or the short stage's key (s1 to s6)."""
        return self.course or str(self.level_row().get("key", f"s{self.level_idx + 1}"))

    def build_rules(self) -> dict[str, Any]:
        """Where the player may put toys on this stage, and how many (server/toybox.py)."""
        return tbx.build_rules(self.stage_key(), self.level_row())

    def _toy_rows(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The placed toys of this stage: rig rows for the stage's space, and objects (the fans)."""
        rows: list[dict[str, Any]] = []
        objs: list[dict[str, Any]] = []
        if not self.on or self.level_row().get("endless"):
            return rows, objs
        for p in self.toybox.pieces(self.stage_key()):
            r, o = tbx.range_rows(p.toy, p.x, p.tid)
            rows.extend(r)
            objs.extend(o)
        return rows, objs

    def _ensure_level_fresh(self) -> None:
        """Reset barriers and slabs without rebuilding the whole PieceSpace when unchanged (eliminates launch hitch)."""
        row = self.level_row()
        key = self._level_build_key()
        if (
            self.on
            and not row.get("endless")
            and self._built_level_key == key
            and self.pieces.space is not None
        ):
            self.pieces.reset()
            self.slabs.reset()
            if row.get("wreck"):
                self.wreck.reset()  # a wrecking course stands whole again for each run
            self._apply_damage()
            return
        self._build_level()

    def _apply_damage(self) -> None:
        """The barriers of this stage take the damage that the player's progress keeps for them."""
        keep = self.carry_on and self.on and not self.level_row().get("endless")
        # In a run the cracks stay only between the tries of its challenge (server/range_run.py)
        prog = self.runmode.dmg if self.runmode.active else self.wallet.progress
        self.pieces.set_damage(prog.damage_of(self.level_row()["key"]) if keep else None)
        self.scene_dirty = True

    def _build_level(self) -> None:
        """The rig of the stage, fresh (a broken barrier stands again)."""
        ox, oy = self.rig_origin()
        row = self.level_row()
        self._field_sec = -999
        self.slabs.reset()
        toy_rows, toy_objs = self._toy_rows()
        if self.on:
            if row.get("endless"):
                # His track: the breakables that he placed, whole again (no blocks of the last yard)
                self._build_track_wreck()
                self._build_field_window(0)
                self._built_level_key = self._level_build_key()
                return
            if self.course:
                self.pieces.build(
                    [*row.get("pieces", []), *toy_rows],
                    ox,
                    oy,
                    row.get("size", [20.0, 6.0]),
                    pad_speed_max=row.get("pad_speed_max"),
                    length_max=row.get("length_max"),
                )
            else:
                self.pieces.build([*row.get("pieces", []), *toy_rows], ox, oy, row.get("size", [20.0, 6.0]))
            self._apply_damage()
            self._build_wreck(row, ox, oy)
        else:
            self.pieces = RangeRig()  # no rig while the Range is off: the room keeps its own kinds only
            self._build_wreck({}, ox, oy)
        self._built_level_key = self._level_build_key()
        self.objects = {k: o for k, o in self.objects.items() if o.oid > 0}
        if self.on:
            for spec in [*(row.get("objects", []) if self.course else []), *toy_objs]:
                params = {k: float(v) for k, v in spec.items() if k not in ("kind", "x", "z")}
                self._place(
                    str(spec["kind"]),
                    ox + float(spec["x"]),
                    float(spec.get("z", 0.0)),
                    level=True,
                    params=params or None,
                )

    def _build_wreck(self, row: dict[str, Any], ox: float, oy: float) -> None:
        """The breakable pieces of a wrecking course (server/wreck.py), or none."""
        spec = row.get("wreck") if self.on else None
        if spec:
            self.wreck.build(list(spec.get("pieces", [])), ox, oy, statics=list(row.get("pieces", [])))
        else:
            self.wreck.pieces = []
            self.wreck.clear()

    def _build_track_wreck(self) -> None:
        """The breakables on his track (server/machine.py wreck_build), whole, in the solver's frame
        of now (the moving origin of server/range_far.py). A run's bare field has none."""
        spec = None
        track = bool(self.on and self.level_row().get("endless") and not self.runmode.active)
        if track:
            spec = mc.wreck_build(self.wallet.progress.machine)
            self.smash.load(self.wallet.progress.machine)  # the set pieces as the save has them (the page draws them)
        if spec is None and not track:
            self.wreck.pieces = []
            self.wreck.keep_on = False
            self.wreck.clear()
            return
        if spec is None:
            spec = {"pieces": [], "floor": (-1.0, 1.0), "slabs": []}  # no breakable of his own: the world's houses come in
        ox, oy = self.rig_origin()
        fx, fy = (self.far.x0, self.far.y0) if self.far.on else (0.0, 0.0)
        self.wreck.keep_on = True
        self.wreck.build(spec["pieces"], ox - fx, oy - fy, floor=spec["floor"], slabs=spec["slabs"], frame=(fx, fy))

    def track_wreck_on(self) -> bool:
        """Breakables stand on his track in this run."""
        return bool(self.on and self.wreck.on and self.level_row().get("endless") and not self.runmode.active)

    def wreck_on(self) -> bool:
        return bool(self.on and self.wreck.on and self.level_row().get("wreck"))

    def goal_next(self) -> Any:
        """The first goal that is not met (the run card names it)."""
        for pc in self.pieces.goals():
            if not pc.met:
                return pc
        return None

    def goal_share(self) -> float:
        """The share of the rig's goals reached: met goals, plus the best hit on the next over its need."""
        goals = self.pieces.goals()
        if not goals:
            return 0.0
        met = sum(1 for pc in goals if pc.met)
        nxt = self.goal_next()
        frac = 0.0 if nxt is None else min(1.0, nxt.best_n / max(1.0, nxt.need_n))
        return min(1.0, (met + frac) / len(goals))

    # ------------------------------------------------------------------
    # The kit in real units
    # ------------------------------------------------------------------

    def power_mps(self, launcher: str | None = None) -> float:
        """Exit speed (m/s) of a full pull with the launcher (0: not owned)."""
        key = {"sling": "range_sling_mps", "cannon": "range_cannon_mps"}.get(launcher or self.launcher, "range_sling_mps")
        v = float(self.kit.get(key, 0.0))
        if self._pw_on() and v > 0.0:
            # A run's powers (server/range_powers.py): the launcher's spring holds the same energy, so
            # a body k times as heavy leaves it 1/sqrt(k) as fast
            v *= self.fx.launch / math.sqrt(self.fx.mass)
        return max(0.0, min(BODY_SPEED_MAX_MPS, v))

    def launch_speed_max(self) -> float:
        return max(1.0, self.power_mps("sling"))

    def launchers(self) -> list[str]:
        return [k for k in LAUNCHERS if self.power_mps(k) > 0.0]

    def pull_length_m(self) -> float:
        """The sling's stroke (fixed for its tier): longer with a better band."""
        v = self.power_mps("sling")
        if v > SLING_STROKE_M[-1][0] + 1e-6:
            xs = [a for a, _ in SLING_STROKE_M] + [rf.SLING_LONG_MPS]
            ys = [b for _, b in SLING_STROKE_M] + [rf.SLING_LONG_STROKE_M]
            return float(np.interp(v, xs, ys))
        xs = [a for a, _ in SLING_STROKE_M]
        ys = [b for _, b in SLING_STROKE_M]
        return float(np.interp(v, xs, ys))

    def stroke_m(self, launcher: str, pull: float) -> float:
        """The launcher's stroke: fixed for its tier (the pull sets the speed, so the push grows with pull^2)."""
        return CANNON_STROKE_M if launcher == "cannon" else self.pull_length_m()

    def gear(self, part: str) -> float:
        return max(1.0, float(self.kit.get(rl.PART_GEAR[part], 1.0)))

    def limits(self) -> np.ndarray:
        """The crush limit of each part now (J/kg): its bare limit times the factor of its gear."""
        lim = self.fx.limit if self._pw_on() else {}
        return np.array([float(rl.PART_LIMIT_JKG[p]) * self.gear(p) * float(lim.get(p, 1.0)) for p in rl.PARTS])

    def tear_limits(self, preset: int | None = None) -> np.ndarray:
        """The tear limit of each part now (stretch ratio; no limit for the core), scaled by material and kneepads."""
        p_id = self._preset if preset is None else int(preset)
        mat_mul = float(rl.TEAR_MAT_MUL.get(p_id, 1.0))
        out = np.full(len(rl.PARTS), np.inf)
        for i, p in enumerate(rl.PARTS):
            if p in rl.TEAR_LIMIT:
                out[i] = float(rl.TEAR_LIMIT[p]) * mat_mul * (self.gear(p) if p.startswith("leg") else 1.0)
                if self._pw_on():
                    # A run's powers: a stretchy limb stretches further before it tears
                    out[i] = 1.0 + (out[i] - 1.0) * float(self.fx.tear.get(p, 1.0))
        return out

    def sync_kit(self) -> None:
        """The wallet's kit (a buy, a restore, a stage cleared). The test hook range_kit sets it in between.
        In a run the run lends the kit of its challenge (server/range_run.py)."""
        self.set_kit(self.wallet.boosts())
        if self.runmode.active:
            self._run_kit()
        else:
            self._lend_kit()
            tpk.lend_kit(self)  # the poses and wings of his track's powers
        self._sync_toys()

    def _run_kit(self) -> None:
        """The kit of a run's challenge: the challenge's own, the poses that he owns, the pose that the
        challenge needs, and the poses and wings of his powers (server/range_run.py kit_levels)."""
        boosts = self.wallet.boosts()
        owned = {k for k in rp.POSES if float(boosts.get(rp.KIT[k]["boost"], 0.0)) >= 0.5}
        for k, lv in self.runmode.kit_levels(owned).items():
            if k == "glide":
                self._glide_hook = int(lv)
                continue
            lvk = int(max(0, min(rp.kit_top(k), int(lv))))
            self.kit_levels[k] = lvk
            self.kit[rp.KIT[k]["boost"]] = rp.kit_value(k, lvk)
        if self.launcher not in self.launchers():
            self.launcher = "sling"
        self._sync_glide()
        self._zone_key = None

    def _lend_kit(self) -> None:
        """The lent kit of a course with a free loadout (a stage that teaches a pose): its rows
        take the place of the player's own. The rows that it does not name stay his (his poses)."""
        crow = rf.LONG_COURSES.get(self.course) if self.free_kit else None
        if crow is None:
            return
        for k, v in crow.get("default_kit", {}).items():
            if k == "glide":
                self._glide_hook = int(v)
            elif k in rp.KIT:
                lvk = int(max(0, min(rp.kit_top(k), int(v))))
                self.kit_levels[k] = lvk
                self.kit[rp.KIT[k]["boost"]] = rp.kit_value(k, lvk)
        self._sync_glide()

    def _sync_toys(self) -> None:
        """The toy counts of the wallet's Toys shelves (server/toybox.py). A save with fewer toys than a
        build gives the newest ones back, and the stage that shows is built again."""
        toybox = getattr(self, "toybox", None)
        if toybox is None:
            return
        if toybox.set_owned(self.wallet.progress.toy_counts()) and self.on and self.phase == "room":
            self._build_level()
        self.scene_dirty = True

    def set_kit(self, boosts: dict[str, float]) -> None:
        """A kit in real units, clamped to the stand-in's limits."""
        for k in RANGE_BOOSTS:
            v = boosts.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                if k.endswith("_mps"):
                    self.kit[k] = max(0.0, min(BODY_SPEED_MAX_MPS, float(v)))
                elif k == "range_rail":
                    self.kit[k] = float(max(0, min(len(rfar.RAIL_GAIN) - 1, round(float(v)))))
                elif k == "range_glide":
                    self.kit[k] = float(max(0, min(len(rf.GLIDE_TIERS) - 1, round(float(v)))))
                elif k == "range_booster":
                    self.kit[k] = float(max(0, min(len(rpil.BOOSTER_TIERS) - 1, round(float(v)))))
                elif k == "range_open":
                    self.kit[k] = max(1.0, min(float(rl.level_count()), float(v)))
                elif k.startswith("range_pose_"):
                    self.kit[k] = 1.0 if float(v) >= 0.5 else 0.0
                else:
                    self.kit[k] = max(1.0, min(10.0, float(v)))
        if self.launcher not in self.launchers():
            self.launcher = "sling"
        self._sync_glide()
        self.scene_dirty = True

    def pose_ok(self, pose: str) -> bool:
        """The player has this pose here ("spread", "ball", "brace" or "air"): each pose in the
        play room (the Range off), and on the Range the poses of his kit (range_progress.KIT, the
        rows of kind "pose")."""
        return (not self.on) or float(self.kit.get("range_pose_" + pose, 0.0)) >= 0.5

    def _sync_glide(self) -> None:
        """The wings that act now: the kit's Glide Suit on a long course, none on the six short
        stages (their windows were measured with no wings). The test hook wins."""
        if self._glide_hook is not None:
            self.glide_tier = int(self._glide_hook)
            if self.runmode.active and not self.course and not self.fx.glide:
                self.glide_tier = 0  # a run's short stage: wings only from a power
        else:
            self.glide_tier = int(self.kit.get("range_glide", 0.0)) if self.course else 0

    def course_open(self, key: str) -> bool:
        """A long course that the player can enter (his clears, or the test hook)."""
        return key in rf.LONG_COURSES and (self.test_open or self.wallet.progress.course_open(key))

    def surface_params(self, restitution: float, friction: float, com_x: float) -> tuple[float, float]:
        """Restitution and friction of the room planes (the track's floor is the room's own floor)."""
        if self.far.on:
            return self.far.surface(restitution, friction, com_x)
        return restitution, friction

    def kit_tiers(self) -> dict[str, int]:
        """The tier of each kit row that the kit's values match now (range_progress.KIT): the
        gear and the tier marks that the client shows. One home for the tier values."""
        out: dict[str, int] = {}
        for key, row in rp.KIT.items():
            v = float(self.kit.get(row["boost"], row["tiers"][0][0]))
            out[key] = max([i for i, (tv, _pr) in enumerate(row["tiers"]) if v >= float(tv) - 1e-6], default=0)
        return out

    def kit_json(self) -> dict[str, Any]:
        lim = self.limits()
        tl = self.tear_limits()
        tiers = self.kit_tiers()
        sling_lv = 3 if self.power_mps("sling") >= rf.SLING_LONG_MPS - 1e-3 else tiers["sling"]
        return {
            "levels": dict(self.kit_levels),
            "tiers": tiers,
            "sling_level": int(sling_lv),
            "glide": int(self.glide_tier),
            "launch_speed_max_mps": round(self.launch_speed_max(), 2),
            "power_mps": {k: round(self.power_mps(k), 2) for k in LAUNCHERS},
            "pull_length_m": round(self.pull_length_m(), 3),
            "gear": {k: round(float(v), 3) for k, v in self.kit.items() if k.startswith("range_gear_")},
            "limits": {p: round(float(lim[i]), 1) for i, p in enumerate(rl.PARTS)},
            "tear_limits": {p: round(float(tl[i]), 3) for i, p in enumerate(rl.PARTS) if math.isfinite(float(tl[i]))},
            "launch_zone": self.launch_zones(lim, tl),
        }

    def launch_zones(self, lim: np.ndarray | None = None, tl: np.ndarray | None = None) -> dict[str, Any]:
        """The hurt zone of each launcher that he owns: the part of the pull where the launch itself
        hurts him with the gear and the material now (server/range_launch.py). The page draws it on
        the launcher's gauge. A launcher with no measured load has no entry."""
        lim = self.limits() if lim is None else lim
        tl = self.tear_limits() if tl is None else tl
        key = (self._preset, tuple(round(self.power_mps(k), 3) for k in LAUNCHERS), tuple(float(x) for x in lim), tuple(float(x) for x in tl))
        if self._zone_key != key:
            out: dict[str, Any] = {}
            for k in LAUNCHERS:
                v = self.power_mps(k)
                z = rlaunch.launch_zone(k, v, preset=self._preset, limits=lim, tear_limits=tl) if v > 0.0 else None
                if z is not None:
                    out[k] = z
            self._zone_key, self._zone = key, out
        return dict(self._zone)

    # ------------------------------------------------------------------
    # Runs with picks: the hooks of the powers (server/range_run.py, server/range_powers.py)
    # ------------------------------------------------------------------

    def _set_fx(self, tb: Any = None) -> None:
        """The sum of the run's powers now, with the goals that he broke in this flight (Snowball).
        His air with no key follows it at once (Body 2's breath: server/body2_air.py)."""
        on = self.runmode.active
        if on:
            self.fx = rpw.fx_of(self.runmode.powers, self.runmode.breaks)
        else:
            # His track's powers (server/track_picks.py), with the Snowball's growth of this flight
            ids = tpk.active_ids(self)
            self.fx = rpw.fx_of(ids, self.tp_flight.grow)
            on = bool(ids)
        self._params_key = None
        self._zone_key = None
        if tb is not None:
            tb._air = float(self.fx.air) if on else 1.0
        self.scene_dirty = True

    def _pw_on(self) -> bool:
        """The powers act: a run, or his track with the powers that he picked there."""
        return self.runmode.active or (bool(self.wallet.progress.tpicks.owned) and tpk.on_track(self))

    def params_for(self, body: Any, base: dict[str, float]) -> dict[str, float]:
        """The material's numbers that the solver reads for ``body`` (server/toy_backend.py): the base,
        or in a run the base with the changes of his powers, and a held ball's bounce (Super Ball)."""
        if not (self.on and self._pw_on()) or body.body_id != 0:
            return base
        fx = self.fx
        ball = fx.ball_bounce > 0.0 and float(self.acts.level.get("curl", 0.0)) > 0.5
        if not fx.params and not ball:
            return base
        launching = self._piston is not None or (self.run is not None and not self.run.left_launcher)
        key = (id(base), id(fx), ball, launching)
        if key != self._params_key or self._params_now is None:
            out = rpw.apply_params(base, fx)
            if launching:
                # The launcher holds him with its own grip: his skin's grip and bounce act after it
                out["friction"] = base["friction"]
                out["restitution"] = base["restitution"]
            if ball:
                out["restitution"] = max(float(out["restitution"]), fx.ball_bounce)
            self._params_key, self._params_now = key, out
        return self._params_now

    def _power_body(self, tb: Any, body: Any) -> None:
        """A fresh body in a run: his breath at its goal now (his size at the launcher)."""
        self._pw_landings = 0
        self._pw_apex = False
        self._pw_vy = 0.0
        if not self._pw_on():
            return
        # A puffed Boop sits at his size. A flat one is held round in the launcher and goes flat
        # when he leaves it (_power_tick): a flat body in the cannon's barrel tears its legs
        air = max(1.0, float(self.fx.air))
        tb._air = air
        asset = tb._asset
        if asset is not None and body.body_id == 0:
            b2 = tb._b2_state(body, asset)
            if b2 is not None:
                b2.air_goal = air
                b2.air = air
        # (The paint of his skin, frost or glue, is the page's alone: the solver's own vertex marks
        # freeze and glue the skin. client/src/run_marks.js draws it.)

    def _power_seat(self, body: Any) -> None:
        """His seat in a run: a puffed Boop sits in the launcher at his puffed size (the breath's
        rest shape grows the same in each direction, server/body2.py goal_matrix)."""
        if not self._pw_on() or self.fx.air <= 1.0 or self._w_com32 is None:
            return
        k = np.float32(self.fx.air ** (1.0 / 3.0))
        com = (self._w_com32 @ body.pos).astype(np.float32)
        body.pos[:] = com[None, :] + (body.pos - com[None, :]) * k

    def _power_tick(self, tb: Any, body: Any, dt_tick: float) -> None:
        """Once per tick in a run's flight: the pulls and pushes of his powers on the whole body.
        Each is a change of the velocity of each vertex (a force on his mass), so the solver carries it
        like any other force: Moon Air and Anvil Boots (a part of gravity), the lift of a heavy
        balloon (the breath's lift is for his own mass: server/body2_air.py lift), Magnet, Sticky and
        the push of Second Wind."""
        fx = self.fx
        if self.phase != "flight" or self._piston is not None or self._w_com32 is None:
            return
        if fx.air < 1.0 and tb._air != fx.air and self.run is not None and self.run.left_launcher:
            tb._air = float(fx.air)  # out of the launcher: the pancake goes flat
        vel = body.vel
        if not self.limp:
            g_up = fx.lift_g
            b2 = getattr(body, "b2", None)
            buoy = 0.0
            if b2 is not None and b2.air > 1.0:
                k = min(1.0, (float(b2.air) - 1.0) / (body2_air.PUFF_AIR - 1.0))
                buoy = body2_air.BUOY_G * k
                if fx.mass != 1.0:
                    g_up -= buoy * (1.0 - 1.0 / fx.mass)
                    buoy /= fx.mass
            # A float, never a rise for ever: the breath's lift and Moon Air leave him a part of his weight
            over = buoy + g_up - (1.0 - NET_FALL_MIN_G)
            if over > 0.0:
                g_up -= over
            if g_up != 0.0:
                vel[:, 1] += np.float32(g_up * G_MPS2 * dt_tick)
        if fx.magnet > 0.0 and not self.limp:
            pull = self._metal_pull(fx.magnet)
            if pull is not None:
                vel[:, 0] += np.float32(pull[0] * dt_tick)
                vel[:, 1] += np.float32(pull[1] * dt_tick)
        if fx.sticky > 0.0 and int(getattr(body, "prev_contact_pairs", 0)) > 30:
            sp = float(np.linalg.norm(self._vcom))
            if sp < 7.0:
                vel *= np.float32(math.exp(-fx.sticky * dt_tick))
        if fx.lung_k > 1.0 and tb._air_play.puffing:
            # Big Lungs: the balloon's lung lasts lung_k times longer (server/body2_air.py LUNG_S)
            tb._air_play.lung = min(1.0, tb._air_play.lung + dt_tick / body2_air.LUNG_S * (1.0 - 1.0 / fx.lung_k))
        vy = float(self._vcom[1])
        if fx.apex_kick > 0.0 and not self._pw_apex and not self.limp and self._pw_vy > 0.0 >= vy and not body.touching_support:
            self._pw_apex = True
            vx = float(self._vcom[0])
            d = np.array([1.0 if vx >= 0.0 else -1.0, 0.35])
            d /= float(np.linalg.norm(d))
            vel[:, 0] += np.float32(d[0] * fx.apex_kick)
            vel[:, 1] += np.float32(d[1] * fx.apex_kick)
            self.scene_dirty = True
        self._pw_vy = vy

    def _metal_pull(self, k: float) -> np.ndarray | None:
        """Magnet: the pull (m/s^2, x and y) toward the nearest metal piece of the stage (steel and
        brass: a beam, a bell, a drum, a gong), k / d at d metres (k at 1 m and nearer), out to 10 m."""
        ox, oy = self.rig_origin()
        best: tuple[float, float, float] | None = None
        cx, cy = float(self._com[0]), float(self._com[1])
        for pr in self.level_row().get("pieces", []):
            if (pr.get("params") or {}).get("mat") not in METALS:
                continue
            if pr.get("key") and any(g.key == pr["key"] and g.met for g in self.pieces.goals()):
                continue  # a bell that rang pulls no more
            px, py = ox + float(pr["pos"][0]), oy + float(pr["pos"][1])
            ux, uy = math.cos(float(pr.get("angle", 0.0))), math.sin(float(pr.get("angle", 0.0)))
            hl = 0.5 * float(pr.get("length", 0.0))
            t = max(-hl, min(hl, (cx - px) * ux + (cy - py) * uy))
            dx, dy = px + t * ux - cx, py + t * uy - cy
            d = math.hypot(dx, dy)
            if d < 10.0 and (best is None or d < best[0]):
                best = (d, dx, dy)
        if best is None or best[0] < 1e-3:
            return None
        d, dx, dy = best
        a = k / max(1.0, d)
        return np.array([a * dx / d, a * dy / d])

    def _power_landing(self, body: Any) -> None:
        """A landing of a run's flight (the bounce rule of tick_end): Pogo kicks him up again, and
        each kick is bigger. The kick goes to each vertex, like a spring under his feet."""
        kicks = self.fx.pogo
        if not kicks or self.limp or self._pw_landings >= len(kicks):
            self._pw_landings += 1
            return
        kick = float(kicks[self._pw_landings])
        self._pw_landings += 1
        body.vel[:, 1] += np.float32(kick)
        self.scene_dirty = True

    def _power_break(self, tb: Any) -> None:
        """A goal broke in a run's flight: Snowball makes him bigger and heavier for the rest of it."""
        if not self.runmode.active or (self.fx.grow_air <= 0.0 and self.fx.grow_mass <= 0.0):
            return
        self.runmode.breaks += 1
        self._set_fx(tb)
        body = tb._bodies[0] if tb._bodies else None
        if body is not None and getattr(body, "b2", None) is not None:
            body.b2.air_goal = float(self.fx.air)
            body.b2.air_rate = 6.0

    # ------------------------------------------------------------------
    # Geometry of the open room
    # ------------------------------------------------------------------

    def room_plane_hits(self, plane_id: int, pos: np.ndarray, hit_idx: np.ndarray) -> np.ndarray:
        """The vertices that a room plane still holds when the right wall is open."""
        if plane_id in OPEN_PLANES:
            return hit_idx[:0]
        return hit_idx

    def prop_plane_active(self, plane_id: int, prop_pos: np.ndarray) -> bool:
        return plane_id not in OPEN_PLANES

    def contact_box(self, room_min: np.ndarray, room_max: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The safety box of positions (open to +x and up when the Range is on)."""
        if not self.on:
            return room_min, room_max
        lo = np.array([room_min[0], room_min[1], room_min[2]], dtype=np.float32)
        hi = np.array([1e7, 1e6, room_max[2]], dtype=np.float32)
        return lo, hi

    # ------------------------------------------------------------------
    # Crush and tear
    # ------------------------------------------------------------------

    def strain_sample(self, body: Any, err: np.ndarray, omega0: float, err2: np.ndarray | None = None) -> None:
        """Hook of the solver, once per substep: err = goal - position of every vertex (the
        shape-matching error). Adds the elastic energy per kilogram of each part to the tick's sum."""
        if not self.on or body.body_id != 0 or self.phase != "flight" or self._vpart is None or self._vmass64 is None:
            return
        core = soft_core.CORE
        if core is not None and err2 is not None:
            e_part = core.part_energy(err2, self._vpart, self._vmass64, len(rl.PARTS))  # the same sums
        else:
            if err2 is None:
                e2 = np.einsum("ij,ij->i", err, err).astype(np.float64)
            else:
                e2 = err2.astype(np.float64, copy=False)
            e_part = np.bincount(self._vpart, weights=self._vmass64 * e2, minlength=len(rl.PARTS))
        self._u_sum += (0.5 * float(omega0) * float(omega0)) * e_part / self._part_mass
        self._u_n += 1

    def contacts_begin(self, body: Any, vel: np.ndarray) -> None:
        """Hook of the solver, once per substep before the contacts: the velocity of every vertex."""
        if not self.on or body.body_id != 0 or self.phase != "flight" or self._vpart is None:
            self._v_before = None
            return
        if self._v_before is None or self._v_before.shape != vel.shape:
            self._v_before = vel.copy()
        else:
            np.copyto(self._v_before, vel)
        self._kick_before = self.pieces.kick_total() + self._bouncer_kick

    def contacts_end(self, body: Any, vel: np.ndarray) -> None:
        """Hook of the solver, once per substep after the contacts (room planes, the rig's pieces, the
        room's pieces): the contact impulse on each part, less the launcher's push and the pads' kicks."""
        vb = self._v_before
        if vb is None or body.body_id != 0 or self._vpart is None or self._vmass64 is None:
            return
        self._v_before = None
        ring = self._dv_ring
        kick = (self.pieces.kick_total() + self._bouncer_kick) - self._kick_before
        t = self._t_sub
        has_kick = bool(np.any(kick))
        n_p = len(rl.PARTS)
        hurt = body.hurt
        core = soft_core.CORE
        sums = None
        if core is not None:
            # The compiled core: the check below, j and the sums of _note_hits in one pass, the
            # same float64 sums in the same order (server/soft_core.py contact_sums).
            alive = hurt.alive_mask if (hurt is not None and hurt.detached_parts) else None
            sums = core.contact_sums(
                vel, vb, self._vpart, self._vmass64, alive, body.pos, WHERE_MIN_MPS * self._part_mass, n_p, has_kick
            )
            same = sums is None
        else:
            same = (not has_kick) and np.array_equal(vel, vb)
        # Bit-exact fast path: when no vertex velocity changed and no pad kicked this substep,
        # j is identically zero; skip dv/bincount/_note_hits completely and only expire old ring entries.
        if same:
            if not ring:
                return
            popped = False
            cutoff = t - CRUSH_WINDOW_S
            while ring and ring[0][0] <= cutoff:
                ring.popleft()
                popped = True
            if (not popped) or (not ring):
                return
            tot = np.zeros((n_p, 3))
            for _, jj in ring:
                tot += jj
            tot_mag = np.sqrt(tot[:, 0] * tot[:, 0] + tot[:, 1] * tot[:, 1] + tot[:, 2] * tot[:, 2])
            mass_eff = hurt.alive_mass if (hurt is not None and hurt.detached_parts) else self._mass_kg
            took = tot_mag / max(1e-6, mass_eff)
            np.maximum(self._dv_tick, took, out=self._dv_tick)
            if self._piston is None:
                local_took = tot_mag / self._part_mass
                np.maximum(self._local_dv_tick, local_took, out=self._local_dv_tick)
            return
        if sums is not None:
            j, den, num = sums
            if has_kick:
                j -= self._part_mass[:, None] * kick[None, :]
            self._note_hits(body, None, j, t, den, num)
        else:
            m = self._vmass64
            dv = (vel - vb).astype(np.float64)
            if hurt is not None and hurt.detached_parts:
                dv[~hurt.alive_mask] = 0.0
            j = np.empty((n_p, 3))
            for k in range(3):
                j[:, k] = np.bincount(self._vpart, weights=m * dv[:, k], minlength=n_p)
            if has_kick:
                j -= self._part_mass[:, None] * kick[None, :]
            self._note_hits(body, dv, j, t)
        back = self.acts.level["curl"] * ract.CURL_BACK
        if back > ract.ACT_EPS:
            j = ract.fold_back(j, min(1.0, back))  # a folded limb passes its hit to the part behind it
        ring.append((t, j))
        cutoff = t - CRUSH_WINDOW_S
        while ring and ring[0][0] <= cutoff:
            ring.popleft()
        tot = np.zeros((n_p, 3))
        for _, jj in ring:
            tot += jj
        tot_mag = np.sqrt(tot[:, 0] * tot[:, 0] + tot[:, 1] * tot[:, 1] + tot[:, 2] * tot[:, 2])
        mass_eff = hurt.alive_mass if (hurt is not None and hurt.detached_parts) else self._mass_kg
        took = tot_mag / max(1e-6, mass_eff)
        np.maximum(self._dv_tick, took, out=self._dv_tick)
        if self._piston is None:
            local_took = tot_mag / self._part_mass
            np.maximum(self._local_dv_tick, local_took, out=self._local_dv_tick)

    def _strain_tick(self, body: Any) -> None:
        """The crush (moving mean over CRUSH_TICKS ticks) and the held tear of each part now."""
        self._u_ring.append((self._u_sum.copy(), self._u_n))
        while len(self._u_ring) > CRUSH_TICKS:
            self._u_ring.popleft()
        tot = np.zeros(len(rl.PARTS))
        n = 0
        for s, k in self._u_ring:
            tot += s
            n += k
        # Elastic energy per kg (moving mean) plus half the square of the hardest speed change in the window
        self.part_elastic = tot / max(1, n)
        self.part_dv = self._dv_tick.copy()
        self.part_local_dv = self._local_dv_tick.copy()
        self.part_crush = self.part_elastic + 0.5 * self.part_dv * self.part_dv
        self._u_sum[:] = 0.0
        self._u_n = 0
        self._dv_tick[:] = 0.0
        self._local_dv_tick[:] = 0.0
        # Tear: the stretch of each limb's chain from the cluster centres (relative to one vertex: exact far away)
        x_ref = body.pos[0]
        c = (self._wc32 @ (body.pos - x_ref[None, :])).astype(np.float64)
        st = np.ones(len(rl.PARTS))
        for pa, ch, part, l0 in self._limb_bones:
            lam = float(np.linalg.norm(c[ch] - c[pa])) / max(1e-6, l0)
            st[part] = max(st[part], lam)
        self._stretch_ring.append(st)
        while len(self._stretch_ring) > TEAR_TICKS:
            self._stretch_ring.popleft()
        held = self._stretch_ring[0].copy()
        for s in self._stretch_ring:
            held = np.minimum(held, s)
        self.part_tear = held if len(self._stretch_ring) >= TEAR_TICKS else np.ones(len(rl.PARTS))

    def _note_hits(
        self, body: Any, dv: np.ndarray | None, j: np.ndarray, t: float,
        den: np.ndarray | None = None, num: np.ndarray | None = None,
    ) -> None:
        """Where the contacts of this substep took speed from each part (RANGE_EV_WHERE). A measure
        for the picture only: nothing reads it for a result. ``den`` and ``num``: the sums below,
        made by the compiled core (``num`` is None when no part has a hit)."""
        m = self._vmass64
        n_p = len(rl.PARTS)
        if den is None:
            assert dv is not None
            w = m * np.sqrt(np.einsum("ij,ij->i", dv, dv))
            den = np.bincount(self._vpart, weights=w, minlength=n_p)
        hit = den > WHERE_MIN_MPS * self._part_mass
        if not np.any(hit):
            return
        if num is None:
            if dv is None:  # the core found no hit (the same test as above)
                return
            pos = body.pos.astype(np.float64)
            for k in range(3):
                num_k = np.bincount(self._vpart, weights=w * pos[:, k], minlength=n_p)
                self._hit_at[hit, k] = num_k[hit] / den[hit]
        else:
            for k in range(3):
                self._hit_at[hit, k] = num[hit, k] / den[hit]
        jn = np.sqrt(np.einsum("ij,ij->i", j, j))
        self._hit_dir[hit] = j[hit] / np.maximum(1e-9, jn[hit])[:, None]
        self._hit_t[hit] = t

    def _where(self, body: Any, run: RunState, part: int, share: float) -> None:
        """Send where ``part`` was hit (RANGE_EV_WHERE), or its centre with no contact."""
        if self._t_sub - float(self._hit_t[part]) <= WHERE_WINDOW_S:
            d = self._hit_dir[part]
            self._event(RANGE_EV_WHERE, run.run_id, self._hit_at[part], np.array([float(part), float(d[0]), float(d[1])]), 1.0)
            return
        at = body.pos[self._vpart == part].mean(axis=0).astype(np.float64) if self._vpart is not None else self._com
        self._event(RANGE_EV_WHERE, run.run_id, at, np.array([float(part), 0.0, 0.0]), 0.0)

    def _reset_loads(self) -> None:
        self._hit_t[:] = -1.0e9
        self._u_sum[:] = 0.0
        self._u_n = 0
        self._dv_tick[:] = 0.0
        self._local_dv_tick[:] = 0.0
        self.part_local_dv = np.zeros(len(rl.PARTS))
        self._dv_ring.clear()
        self._v_before = None
        self._u_ring.clear()
        self._stretch_ring.clear()
        self.part_crush = np.zeros(len(rl.PARTS))
        self.part_tear = np.ones(len(rl.PARTS))

    # ------------------------------------------------------------------
    # Wind of the objects
    # ------------------------------------------------------------------

    def wind_at(self, pts: np.ndarray) -> np.ndarray | None:
        """Air velocity (m/s) at points (N, 3), or None when the air is still everywhere."""
        fans = [o for o in self.objects.values() if o.kind == "fan"]
        w = self.far.wind_at(pts) if self.far.on else None  # the Far Field's updrafts
        if self.far.on and self.machine_run.on and not self.runmode.active:
            wm = self.machine_run.wind_at(pts, self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y)  # his fans
            if wm is not None:
                w = wm if w is None else w + wm
            wz = self.zones.wind_at(pts, self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y)  # the places' air
            if wz is not None:
                w = wz if w is None else w + wz
        if self._pw_on() and self.fx.wind != 0.0:
            # Tailwind (server/range_powers.py): the air of the whole track moves along it
            w = np.zeros_like(pts) if w is None else np.array(w, copy=True)
            w[:, 0] += self.fx.wind
        if not fans:
            return w
        y0 = float(self.room_min[1])
        for o in fans:
            p = o.params
            rad = float(p["radius"]) if p and "radius" in p else FAN["radius"]
            dx = pts[:, 0] - o.x
            if float(np.min(np.abs(dx))) > rad:
                continue
            hgt = float(p["height"]) if p and "height" in p else FAN["height"]
            w0 = float(p["w0"]) if p and "w0" in p else FAN["w0"]
            base_y = y0 + float(p["y"]) if p and "y" in p else y0
            dz = pts[:, 2] - o.z
            r2 = (dx * dx + dz * dz) / (rad * rad)
            if p and p.get("flat"):
                # A toy fan (server/toybox.py): a jet with a full core and a soft edge, as strong up
                # to half its height, then fading to its top. Small, so it must lift in a short pass.
                edge = np.clip((1.0 - r2) * 3.0, 0.0, 1.0)
                prof = edge * np.clip(2.0 * (1.0 - (pts[:, 1] - base_y) / hgt), 0.0, 1.0)
            else:
                prof = np.clip(1.0 - r2, 0.0, None) * np.clip(1.0 - (pts[:, 1] - base_y) / hgt, 0.0, 1.0)
            if base_y != y0:
                prof = np.where(pts[:, 1] >= base_y, prof, 0.0)
            if not np.any(prof > 0.0):
                continue
            if w is None:
                w = np.zeros_like(pts)
            w[:, 1] += w0 * prof
        return w

    # ------------------------------------------------------------------
    # The air force of one tick
    # ------------------------------------------------------------------

    def cluster_vel(self, vel: np.ndarray) -> np.ndarray:
        """Velocity of each part cluster (P, 3) from the vertex velocities (N, 3)."""
        return self._wn32 @ np.asarray(vel, dtype=np.float32)

    def air_forces(
        self, spos: np.ndarray, vel: np.ndarray, *, tri_mask: np.ndarray | None = None
    ) -> tuple[np.ndarray, AirReport]:
        """Air force (N) on each part cluster (P, 3) for the surface positions and the vertex velocities.

        Positions may be far from the origin: the sums use positions relative to the first
        surface vertex, in float32 (the solver's own precision).
        """
        x_ref = np.asarray(spos[0], dtype=np.float64)
        if abs(float(x_ref[0])) < 64.0 and spos.dtype == np.float32:
            rel = spos - spos[0:1]
        else:
            rel = (np.asarray(spos, dtype=np.float64) - x_ref[None, :]).astype(np.float32)
        p0 = rel[self._t0]
        e1 = rel[self._t1] - p0
        e2 = rel[self._t2] - p0
        c = np.empty_like(e1)
        c[:, 0] = (e1[:, 1] * e2[:, 2] - e1[:, 2] * e2[:, 1]) * np.float32(0.5)
        c[:, 1] = (e1[:, 2] * e2[:, 0] - e1[:, 0] * e2[:, 2]) * np.float32(0.5)
        c[:, 2] = (e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) * np.float32(0.5)
        if tri_mask is not None:
            c[~tri_mask] = np.float32(0.0)
        v = self._A_tri @ self.cluster_vel(vel)  # (T, 3) face velocity
        cent = p0 + (e1 + e2) * np.float32(1.0 / 3.0)
        if self.objects or self.far.on or (self.fx.wind != 0.0 and self._pw_on()):
            wind = self.wind_at(cent.astype(np.float64) + x_ref[None, :])
            if wind is not None:
                if self.limp:
                    # A limp, knocked-out body cannot brace a canopy or drive its wings: it drapes
                    # lengthwise in an updraft (effective upward catch well below weight) and spills
                    # off-axis under radial shear, so it tumbles and sinks through the fan to the ground.
                    wy = wind[:, 1]
                    up = wy > 1.0
                    if np.any(up):
                        wind = wind.copy()
                        wind[up, 1] = np.minimum(wy[up] * 0.30, 16.0)
                        for o in self.objects.values():
                            if o.kind == "fan":
                                dx_c = float(self._com[0]) - o.x
                                rad = float((o.params or {}).get("radius", FAN["radius"]))
                                if abs(dx_c) < rad:
                                    spill_dir = 1.0 if dx_c >= 0.0 else -1.0
                                    wind[up, 0] += spill_dir * 4.5
                v = v - wind.astype(np.float32)
        cv = c[:, 0] * v[:, 0] + c[:, 1] * v[:, 1] + c[:, 2] * v[:, 2]
        np.maximum(cv, 0.0, out=cv)
        vmag = np.sqrt(v[:, 0] * v[:, 0] + v[:, 1] * v[:, 1] + v[:, 2] * v[:, 2])
        cmag = np.sqrt(c[:, 0] * c[:, 0] + c[:, 1] * c[:, 1] + c[:, 2] * c[:, 2])
        np.maximum(cmag, np.float32(1e-12), out=cmag)
        # Relative velocity of the body as a whole (area-weighted mean of the faces)
        vb = (cmag @ v).astype(np.float64) / max(1e-12, float(cmag.sum()))
        sp = float(np.linalg.norm(vb))
        u = vb / sp if sp > 1e-6 else None
        if u is not None:
            cv *= self._exposed(cent, cv, u)  # faces behind other faces get no pressure
        s = cv * vmag / cmag
        s *= np.float32(-0.5 * self._rho_now * CP_MAX)
        F = c * s[:, None]  # (T, 3) N
        f_k = self._A_tri.T @ F  # (P, 3)
        rep = AirReport()
        ftot = F.sum(axis=0).astype(np.float64)
        rep.force = ftot
        rep.speed_mps = sp
        if u is not None:
            rep.u = u
            rep.drag_n = float(-np.dot(ftot, u))
            rep.lift_n = float(np.linalg.norm(ftot + rep.drag_n * u))
            rep.area_m2 = float(np.sum(cv)) / max(sp, 1e-9)
        return f_k, rep

    def _exposed(self, cent: np.ndarray, cv: np.ndarray, u: np.ndarray) -> np.ndarray:
        """1 for a windward face that the oncoming air reaches, 0 for a face in the shadow of another."""
        out = np.zeros(len(cv), dtype=np.float32)
        wi = np.nonzero(cv > 0.0)[0]
        if len(wi) == 0:
            return out
        ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
        if abs(ux) < 0.9:
            b1x, b1y, b1z = 0.0, uz, -uy
        else:
            b1x, b1y, b1z = -uz, 0.0, ux
        b1n = math.sqrt(b1x * b1x + b1y * b1y + b1z * b1z) or 1.0
        b1x /= b1n
        b1y /= b1n
        b1z /= b1n
        b2x = uy * b1z - uz * b1y
        b2y = uz * b1x - ux * b1z
        b2z = ux * b1y - uy * b1x
        basis = np.array([[b1x, b2x, ux], [b1y, b2y, uy], [b1z, b2z, uz]], dtype=np.float32)  # (3, 3)
        q = cent[wi] @ basis  # (k, 3): plane coordinates and depth (larger = farther upstream)
        inv = np.float32(1.0 / SHADOW_CELL_M)
        i1 = ((q[:, 0] - q[:, 0].min()) * inv).astype(np.int32)
        i2 = ((q[:, 1] - q[:, 1].min()) * inv).astype(np.int32)
        key = i1 * (int(i2.max()) + 1) + i2
        dmax = np.full(int(key.max()) + 1, -np.inf, dtype=np.float32)
        np.maximum.at(dmax, key, q[:, 2])
        out[wi] = q[:, 2] >= dmax[key] - np.float32(SHADOW_DEPTH_M)
        return out

    # ------------------------------------------------------------------
    # Hooks: per tick
    # ------------------------------------------------------------------

    def tick_begin(self, tb: Any, asset: Any, dt_tick: float, sim_time: float) -> None:
        """Pose levels, the tick's air force and the steering couple (Range on only)."""
        self.events = []
        self.acts.echo(dt_tick)
        self.pieces.hit_gain = self.acts.smash()
        if self._pw_on():
            # A run's powers: a heavy body's hit carries its momentum (m v), and Battering Ram makes
            # the brace's smash larger
            g = self.pieces.hit_gain
            if g > 1.0:
                g = 1.0 + (g - 1.0) * self.fx.brace_k
            self.pieces.hit_gain = g * self.fx.mass
        self.set_room(tb._room_min, tb._room_max)
        self.pieces.tick(tb, dt_tick, sim_time)
        if self._void_reset:
            self._void_reset = False
            if self.on:
                self.reset_body(tb)
                self.spread = 0.0
                self.tuck = 0.0
        self._steer_active = False
        self.last_split = 1
        self._split_clear_subs = 0
        if not self.on or not tb._bodies or dt_tick <= 0.0:
            self._air_active = False
            self._air_fresh = False
            if not self.on and tb._bodies and dt_tick > 0.0 and (self.acts.wanted or not self.acts.idle):
                # The play room: a held act poses him there too (shape and stiffness, no reflex of the air)
                self.bind_asset(asset)
                # The key holds the pose through a hit and its stun: the player plays his body, and a pop
                # needs the pose at the hit
                self._act_feel((self._w_com32 @ tb._bodies[0].vel).astype(np.float64), dt_tick, True, tb._bodies[0])
                self.acts.tick(dt_tick, True, False)
            else:
                self._act_v = None
            return
        self.bind_asset(asset)
        body = tb._bodies[0]
        self._preset = int(body.preset)
        hurt = body.hurt
        # Centre and its velocity, summed relative to one vertex (exact far from the origin)
        if hurt is not None and hurt.detached_parts:
            x_ref = body.pos[hurt.cache.ref_vert]
            self._com = (hurt.w_com_alive @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
            self._vcom = (hurt.w_com_alive @ body.vel).astype(np.float64)
        else:
            x_ref = body.pos[0]
            self._com = (self._w_com32 @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
            self._vcom = (self._w_com32 @ body.vel).astype(np.float64)

        # Pose levels: during a run the player picks the pose (not while the launcher pushes);
        # otherwise the pose fades out
        if self.phase == "flight" and self.pose_enabled and not self.limp and self._piston is None:
            # The tuck is for the air and the bounce: slow (on the ground or at the top of an arc),
            # Boop lets go, so that a tumbled body can take its shape back
            settled = float(np.linalg.norm(self._vcom)) < TUCK_RELAX_MPS and (
                body.touching_support or float(self._com[1]) - float(self.room_min[1]) < REST_LOW_M + 0.15
            )
            spread_tgt = 1.0 if self.hold else 0.0
            tuck_tgt = 0.0 if (self.hold or settled) else 1.0
            if self.far.on and self.far.stiff:
                spread_tgt = 0.0  # TENSE: a stiff, straight body (server/range_far.py)
                tuck_tgt = 0.0
            acting = not self.far.on  # the acts (server/range_acts.py): the Far Field keeps its own moves
            if acting and not self.hold and self.acts.want["brace"]:
                tuck_tgt = 0.0  # a braced body is straight (a curl keeps the tuck's flex)
        else:
            spread_tgt = 0.0
            tuck_tgt = 0.0
            acting = False
        self._act_feel(self._vcom, dt_tick, self._piston is None, tb._bodies[0])
        if acting or not self.acts.idle:
            self.acts.tick(dt_tick, acting, self.hold)
        if self.far.on:
            self.far.tick(self._com, self._vcom, dt_tick, self.phase == "flight" and self._piston is None, self.limp)
            self._rho_now = RHO_AIR * self.far.rho
            if self.machine_run.on:
                # His machine (server/machine.py): the piece that he meets starts its act
                self.machine_run.tick(
                    self.far.dist(float(self._com[0])), self.far.height(float(self._com[1])), float(self._vcom[0]), float(self._vcom[1]),
                    dt_tick, self.phase == "flight" and self._piston is None, self.limp,
                )
                if self.machine_run.changed:
                    self.machine_run.changed = False
                    self.scene_dirty = True
                if self.zones.tick(
                    self.far.dist(float(self._com[0])), self.far.height(float(self._com[1])), float(self._vcom[0]), float(self._vcom[1]),
                    dt_tick, self.phase == "flight" and self._piston is None,
                ):
                    self.scene_dirty = True  # a first reach of a place, or a thing there acted (server/range_zones.py)
                for pid in self.zones.take_went():
                    self.machine_run._send(pid)  # a place's piece of his own acted: its sparks go down its wires
                mr = self.machine_run
                live = mr.act is not None or bool(mr.carry) or mr.time_s - mr.hit_t < 0.3
                self.hurt_log.machine_key = (mr.hit_piece if live else "") or self.zones.hurt_key()  # (or a place's thing)
            if spread_tgt > 0.0:
                share = self.far.spread_share(self._vcom)  # the wind pins his arms at speed
                if self.pilot.pitch_in != 0.0 and self.far.rail_left <= 0.0:
                    # A tip key sweeps his arms half open at any speed: he can pull out of a fast dive
                    share = max(share, rpil.SWEPT_SHARE)
                spread_tgt *= share
        else:
            self._rho_now = RHO_AIR
        k = 1.0 - math.exp(-dt_tick / POSE_TAU_S)
        self.spread += (spread_tgt - self.spread) * k
        self.tuck += (tuck_tgt - self.tuck) * k
        if self.spread < 1e-3:
            self.spread = 0.0
        if self.tuck < 1e-3:
            self.tuck = 0.0
        # The pilot (server/range_pilot.py): the pitch level follows the keys while he is spread, and
        # the booster burns while its key is down (not on the rail, not while the launcher pushes)
        flying = self.phase == "flight" and self._piston is None and not self.limp
        self.pilot.tick(dt_tick, self.spread if flying else 0.0)
        was = self.body_toys.rocket
        self.body_toys.hold(self.pilot.burn_on and flying and not (self.far.on and self.far.rail_left > 0.0))
        if self.body_toys.rocket != was:
            self.scene_dirty = True
            tb._scene_dirty = True

        # Endless Open Field: slide the active repeating-section physics window as Boop advances
        # (after the run too: a body that still moves in the tally never leaves the window)
        if self.phase in ("flight", "tally") and self.course and self.level_row().get("endless"):
            sec = rf.field_section_for_x(float(self._com[0]) + self.far.x0 - self.rig_origin()[0])
            if self.far.on:
                sec = min(sec, 1)  # past the yard the ground is the Far Field's bands: one window
            if sec != self._field_sec:
                self._build_field_window(sec)

        # Air force on the surface: 60 Hz when wings are open or on any long course; 30 Hz on tucked short stages
        air_every = 1 if (self.spread > 0.05 or bool(self.course)) else AIR_EVERY_TICKS
        moving = float(np.linalg.norm(self._vcom)) > AIR_MIN_SPEED or (
            self.objects and any(o.kind == "fan" for o in self.objects.values())
        )
        if not moving:
            self._air_active = False
            self._air_fresh = False
            self.air = AirReport()
        else:
            self._air_tick += 1
            if self._air_tick >= air_every or not self._air_fresh:
                self._air_tick = 0
                self._air_fresh = True
                tri_mask = hurt.tri_alive_mask if (hurt is not None and hurt.detached_parts) else None
                f_k, rep = self.air_forces(body.pos[self._surf_ids], body.vel, tri_mask=tri_mask)
                self.air = rep
                self._air_active = rep.speed_mps > AIR_MIN_SPEED or float(np.abs(rep.force).max()) > 0.02
                if self._air_active:
                    assert self._acc_air is not None
                    np.matmul(self._G, f_k.astype(np.float32), out=self._acc_air)
                    if hurt is not None and hurt.detached_parts:
                        self._acc_air[~hurt.alive_mask] = np.float32(0.0)
                    if self.phase == "flight" and self.spread > 0.05 and not body.touching_support:
                        self._add_glide(body, asset)
                    if self.fx.mass != 1.0 and self._pw_on():
                        self._acc_air *= np.float32(1.0 / self.fx.mass)  # the same air moves a heavy body less

        # Grounded low-speed turf brake on long courses so landings settle briskly instead of creeping
        if (
            self.course
            and self.phase == "flight"
            and self._piston is None
            and not self.hold
            and (body.touching_support or float(self._com[1]) - float(self.room_min[1]) < rf.LONG_REST_LOW_M)
        ):
            sp_g = float(np.linalg.norm(self._vcom))
            if 0.05 < sp_g < rf.LONG_TURF_BRAKE_SPEED_MPS:
                body.vel[:, 0] *= np.float32(math.exp(-rf.LONG_TURF_BRAKE_RATE * dt_tick))

        if self._pw_on():
            self._power_tick(tb, body, dt_tick)  # the pulls and pushes of a run's powers
            if not self.runmode.active:
                tpk.tick(self, tb, body, dt_tick)  # his track's powers: Homing, Smash Rush, Kaboom

        # Steering in the air: a spread Boop trims belly-down (glide & flare), a tucked one darts head first
        led = False
        if (
            self.phase == "flight"
            and self._piston is None
            and not self.limp
            and not body.touching_support
            and self.air.speed_mps > STEER_MIN_SPEED
        ):
            if self.spread > 0.20:
                self._compute_steer(body, asset, dt_tick)
            elif self.acts.level["brace"] > ract.LEAD_FROM:
                self._compute_lead(body, dt_tick, self.acts.level["brace"])  # a brace: his head leads
                led = True
            elif self.tuck > 0.5 and self.acts.level["curl"] <= ract.LEAD_FROM:  # (a curled ball spins free)
                self._compute_steer(body, asset, dt_tick, dart=True)
        if not led:
            self._lead_mem = None

    def _add_glide(self, body: Any, asset: Any) -> None:
        """Pose-Coupled Airfoil Polar (server/range_flight.py): scales bluff drag and adds lift + wing drag."""
        assert self._wing_w is not None
        rf.compute_wing_polar(self, body, asset, self._rho_now, G_MPS2, self._wing_w)

    def _compute_steer(self, body: Any, asset: Any, dt_tick: float, dart: bool = False) -> None:
        """The righting reflex in the air: airflow-trimmed glide/flare when spread, head-first dart when tucked."""
        if dart:
            self._compute_dart(body, asset, dt_tick)
            return
        rf.compute_glide_steer(self, body, asset, dt_tick, self._rho_now, STEER_MIN_SPEED, _rotvec)

    def _compute_dart(self, body: Any, asset: Any, dt_tick: float) -> None:
        wind = self.wind_at(self._com[None, :])
        va = self._vcom - (wind[0] if wind is not None else 0.0)
        sp = float(np.linalg.norm(va))
        if sp < STEER_MIN_SPEED:
            return
        r = body.pos.astype(np.float64) - self._com[None, :]
        m = self._vmass64 if self._vmass64 is not None else np.asarray(asset.vert_mass, dtype=np.float64)
        vrel = body.vel.astype(np.float64) - self._vcom[None, :]
        rx, ry, rz = r[:, 0], r[:, 1], r[:, 2]
        vx, vy, vz = vrel[:, 0], vrel[:, 1], vrel[:, 2]
        L = np.array(
            [
                float(np.dot(m, ry * vz - rz * vy)),
                float(np.dot(m, rz * vx - rx * vz)),
                float(np.dot(m, rx * vy - ry * vx)),
            ],
            dtype=np.float64,
        )
        inertia = float(np.dot(m, rx * rx + ry * ry + rz * rz)) * (2.0 / 3.0) + 1e-4
        omega = L / inertia
        u = va / sp
        head = np.asarray(body.core_rot, dtype=np.float64)[:, 1]
        hx, hy, hz = float(head[0]), float(head[1]), float(head[2])
        ux, uy, uz = float(u[0]), float(u[1]), float(u[2])
        ax, ay, az = hy * uz - hz * uy, hz * ux - hx * uz, hx * uy - hy * ux
        sn = math.sqrt(ax * ax + ay * ay + az * az)
        cs = hx * ux + hy * uy + hz * uz
        ang = math.atan2(sn, cs)
        if sn < 1e-6:
            theta = np.zeros(3) if cs > 0.0 else np.array([0.0, 0.0, math.pi])
        else:
            s_inv = ang / sn
            theta = np.array([ax * s_inv, ay * s_inv, az * s_inv], dtype=np.float64)
        # Damp only the turn of the head axis (the roll about the flight path stays free)
        omega_t = omega - float(omega @ head) * head
        tau = inertia * (STEER_OMEGA * STEER_OMEGA * theta - 2.0 * STEER_OMEGA * omega_t)
        q = 0.5 * self._rho_now * sp * sp
        tau_max = q * DART_AREA_M2 * STEER_CHORD_M * STEER_CM_MAX
        tn = float(np.linalg.norm(tau))
        if tn > tau_max:
            tau *= tau_max / tn
        self.air.steer_nm = float(np.linalg.norm(tau))
        n_sub = max(1, int(round(dt_tick / (1.0 / 300.0))))
        d_omega = tau / inertia * (dt_tick / n_sub)
        ox, oy, oz = float(d_omega[0]), float(d_omega[1]), float(d_omega[2])
        skew_T = np.array([[0.0, oz, -oy], [-oz, 0.0, ox], [oy, -ox, 0.0]], dtype=np.float32)
        self._steer_dv = r.astype(np.float32) @ skew_T
        self._steer_active = True

    def _act_feel(self, vcom: np.ndarray, dt_tick: float, free: bool, body: Any = None) -> None:
        """The push of the surfaces on his body in the last tick, for an armed pop
        (range_acts.Acts.feel): the change of his centre's velocity. ``free`` False: the launcher
        pushes him, which is no hit."""
        prev = self._act_v
        self._act_v = np.array(vcom, dtype=np.float64) if free else None
        dv = self._act_v - prev if (free and prev is not None) else None
        dead = self.acts.feel(float(np.linalg.norm(dv)) if dv is not None else 0.0, dt_tick, dv, self._act_v)
        if dead is not None and body is not None:
            # A held brace: his whole body loses its speed back from the surface (range_acts.BRACE_BACK)
            body.vel += dead.astype(body.vel.dtype)[None, :]
            self._act_v = self._act_v + dead

    def act_placed(self) -> None:
        """His body was placed with a new speed (a test's place, a reset): that change is no hit."""
        self._act_v = None
        self.acts.push_peak = 0.0
        self.acts.push_dv = None

    def _compute_lead(self, body: Any, dt_tick: float, level: float) -> None:
        """The reflex of a brace (server/range_acts.py): the line from his feet to his head turns
        into the flight path, head first.

        The line comes from the centres of his head and his legs, and the brake uses the spin of
        his whole body (its angular momentum), so a wobble of his soft body does not drive the
        reflex. The turn is a couple of his own body (a diver's turn), bounded by
        range_acts.LEAD_TURN_NM. It adds no force on his centre."""
        row = self._lead_row
        hurt = body.hurt
        if row is None or (hurt is not None and hurt.detached_parts):
            return
        sp = float(np.linalg.norm(self._vcom))
        if sp < STEER_MIN_SPEED:
            return
        u = self._vcom / sp
        a_vec = (row @ body.pos).astype(np.float64)
        ln = float(np.linalg.norm(a_vec))
        if ln < 1e-4:
            return
        r = body.pos - self._com.astype(np.float32)[None, :]
        vrel = body.vel - self._vcom.astype(np.float32)[None, :]
        m = self._vmass32
        L = np.array(
            [
                float(m @ (r[:, 1] * vrel[:, 2] - r[:, 2] * vrel[:, 1])),
                float(m @ (r[:, 2] * vrel[:, 0] - r[:, 0] * vrel[:, 2])),
                float(m @ (r[:, 0] * vrel[:, 1] - r[:, 1] * vrel[:, 0])),
            ],
            dtype=np.float64,
        )
        inertia = self._lead_inertia
        # His soft body rings (about 15 Hz after a hard launch). The reflex reads the line and the
        # spin through a short memory (range_acts.LEAD_SMOOTH_S), so it turns him and does not
        # fight the ring.
        mem = self._lead_mem
        if mem is None:
            mem = np.concatenate([a_vec / ln, L / inertia])
            self._lead_mem = mem
        else:
            k = 1.0 - math.exp(-dt_tick / ract.LEAD_SMOOTH_S)
            mem[:3] += (a_vec / ln - mem[:3]) * k
            mem[3:] += (L / inertia - mem[3:]) * k
        a = mem[:3] / max(1e-6, float(np.linalg.norm(mem[:3])))
        omega = mem[3:]
        omega_t = omega - a * float(omega @ a)  # the roll about his own line stays free
        ax = np.cross(a, u)
        sn = float(np.linalg.norm(ax))
        cs = float(a @ u)
        if sn < 1e-6:
            theta = np.zeros(3) if cs > 0.0 else np.array([0.0, 0.0, math.pi])
        else:
            theta = ax * (math.atan2(sn, cs) / sn)
        w0 = ract.LEAD_OMEGA
        tau = inertia * (w0 * w0 * theta - 2.0 * w0 * omega_t)
        tau_max = ract.LEAD_TURN_NM * level
        tn = float(np.linalg.norm(tau))
        if tn > tau_max:
            tau *= tau_max / tn
        self.air.steer_nm = float(np.linalg.norm(tau))
        n_sub = max(1, int(round(dt_tick / (1.0 / 300.0))))
        d_omega = tau / inertia * (dt_tick / n_sub)
        ox, oy, oz = float(d_omega[0]), float(d_omega[1]), float(d_omega[2])
        skew_T = np.array([[0.0, oz, -oy], [-oz, 0.0, ox], [oy, -ox, 0.0]], dtype=np.float32)
        self._steer_dv = r @ skew_T
        self._steer_active = True

    # ------------------------------------------------------------------
    # Hooks: per substep
    # ------------------------------------------------------------------

    # The Range keeps its own measured limits (docs/worklog/opus-range.md). The room's lifted
    # limits (server/limits.py, 400 m/s) come in as ``room`` and never change a Range launch.

    def vertex_speed_limit(self, room: float) -> float:
        """Safety clamp of one vertex: the Range's own, else the room's."""
        if self.on and self.far.v_lim > 0.0:
            return self.far.v_lim  # the Far Field: the limit follows the body's own speed
        return VERTEX_SPEED_LIMIT_MPS if self.on else room

    def rollback_speed(self, room: float) -> float:
        if self.on and self.far.v_rollback > 0.0:
            return self.far.v_rollback
        return ROLLBACK_SPEED_MPS if self.on else room

    def test_speed_cap(self, room: float) -> float:
        """Cap of test_launch and test_place (docs/PROTOCOL.md section 3.2 and 10)."""
        return BODY_SPEED_MAX_MPS if self.on else room

    def spin_limit(self, room: float) -> float:
        """The whole-body spin that the damping keeps, rad/s: the Range keeps the 14 rad/s it was measured with."""
        return SPIN_KEEP_RADS if self.on else room

    def keep_air(self, dt: float) -> float:
        """Velocity kept per substep by the old uniform air damping; 1 when the real air is on."""
        return 1.0 if self.on else math.exp(-0.14 * dt)

    def air_body(self, tb: Any, body: Any, asset: Any, dt: float, force_scale: float) -> None:
        """Hook of the solver before the substep moves the body: the rig's space keeps the start positions.

        The body toys (server/toybox.py BodyToys) push Boop here, on the Range and in the room.
        """
        if body.body_id == 0 and self.body_toys.active and (self.phase == "flight" or not self.on):
            if self.body_toys.step(body, asset, dt):
                self.scene_dirty = True
                tb._scene_dirty = True
        sp = self.pieces.space
        if sp is not None and sp.spent_new:
            sp.spent_new = False  # a toy spring fired (it shows pressed down until the next launch)
            self.scene_dirty = True
            tb._scene_dirty = True
        if self.on and body.body_id == 0:
            self.pieces.air_body(tb, body, asset, dt, force_scale)

    def machine_air(self) -> tuple[float, float] | None:
        """The air (Body 2's target and rate) that his machine's pump or press sets now, or None."""
        if not self.on or not self.machine_run.on:
            return None
        return self.machine_run.air_override

    def apply_air(self, body: Any, vel: np.ndarray, dt: float) -> None:
        if not self.on or body.body_id != 0:
            return
        if self.far.on:
            self.far.push(vel, dt, self._vcom, self._com, self.phase == "flight" and self._piston is None, self._w_com32)
            if (self.machine_run.active or self.machine_run.has_fan) and self._vpart is not None:
                hurt = body.hurt
                w_com = hurt.w_com_alive if (hurt is not None and hurt.detached_parts) else self._w_com32
                self.machine_run.push(
                    vel, body.pos, w_com, self._vpart, dt, self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y,
                    self.phase == "flight" and self._piston is None,
                )
            if self.zones.on and self._w_com32 is not None:
                self.zones.push(  # the places' acts (server/range_zones.py)
                    vel, body.pos, self._w_com32, self._vpart, dt, self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y,
                    self.phase == "flight" and self._piston is None, G_MPS2,
                )
        if self._air_active and self._acc_air is not None and not (self.far.on and self.far.rail_left > 0.0):
            vel += self._acc_air * np.float32(dt)  # (on the Far Field's rail he sits behind its wind shield)
        if self._steer_active and self._steer_dv is not None:
            vel += self._steer_dv * np.float32(dt * 300.0)

    def air_terms(
        self, body: Any, dt: float
    ) -> tuple[np.ndarray | None, np.float32, np.ndarray | None, np.float32]:
        """What apply_air adds, for the compiled core (server/soft_core.py ext_vel): the air's
        acceleration of each vertex and its factor, then the steering and its factor (None: off)."""
        if not self.on or body.body_id != 0:
            return None, np.float32(0.0), None, np.float32(0.0)
        air = self._acc_air if self._air_active else None
        steer = self._steer_dv if self._steer_active else None
        return air, np.float32(dt), steer, np.float32(dt * 300.0)

    def internal_begin(self, body: Any, vel: np.ndarray, grabbed: bool) -> np.ndarray | None:
        """Mean velocity before the solver's internal step, in free flight in the Range.

        In free flight only gravity and the air act from outside. internal_end removes the net
        change of the solver's internal step, so the internal forces obey Newton's third law.
        """
        # During a whole run too (the launch push, the hits, the landings): the contacts come after
        # this step, so the internal forces of the stand-in (whose stiffness differs from vertex to
        # vertex) never push Boop as a whole. Otherwise a launch that leaves the floor a tick later
        # gains a speed that does not grow with the pull.
        on_ground = body.touching_support and self.phase != "flight"
        if not self.on or body.body_id != 0 or on_ground or grabbed or self._w_com32 is None:
            return None
        hurt = body.hurt
        w_com = hurt.w_com_alive if (hurt is not None and hurt.detached_parts) else self._w_com32
        core = soft_core.CORE
        if core is not None:
            return core.row_dot(core.ptr(w_com), vel)  # the same sum (server/soft_core.py)
        return w_com @ vel

    def internal_end(self, body: Any, vel: np.ndarray, v_mark: np.ndarray | None) -> None:
        if v_mark is None or self._w_com32 is None:
            return
        hurt = body.hurt
        if hurt is not None and hurt.detached_parts:
            dv_err = hurt.w_com_alive @ vel - v_mark
            vel[hurt.alive_mask] -= dv_err[None, :]
            return
        vel -= (self._w_com32 @ vel - v_mark)[None, :]

    def internal_end_rows(self, body: Any, v_mark: np.ndarray | None) -> tuple[np.ndarray | None, np.ndarray | None]:
        """What internal_end uses, for the compiled core (server/soft_core.py step_tail): the mass
        row of the mean velocity and the mask of the vertices that it moves (None: all of them), or
        (None, None) when internal_end does nothing."""
        if v_mark is None or self._w_com32 is None:
            return None, None
        hurt = body.hurt
        if hurt is not None and hurt.detached_parts:
            return hurt.w_com_alive, hurt.alive_mask
        return self._w_com32, None

    def flight_pose(
        self,
        body: Any,
        asset: Any,
        dt: float,
        centers: np.ndarray,
        prev_centers: np.ndarray,
        c_goal: np.ndarray,
        k_base: float,
        R: np.ndarray | None = None,
        params: dict[str, float] | None = None,
    ) -> np.ndarray:
        """Spread or tuck goal offsets of the clusters (zero net force, bounded power).

        Spread: the arms and legs go out to a star (cluster goal centres in Boop's frame).
        Tuck: the joints flex as in the body's own curl reflex (the bones shorten to
        1 - TUCK_FLEX of their length and the joint angles relax), so Boop rolls into a ball.
        """
        acts = self.acts
        if body.body_id != 0:
            return c_goal
        if acts.idle:
            if not self.on or (self.spread <= 1e-3 and self.tuck <= 1e-3):
                return c_goal
        elif self._act_data is None:
            return c_goal
        n_p = asset.n_part_clusters
        cm = asset.cluster_mass
        R1 = body.core_rot
        c1 = c_goal[1]
        dc = self._pose_dc
        if dc is None or dc.shape != (n_p, 3):
            dc = np.zeros((n_p, 3), dtype=np.float32)
            self._pose_dc = dc
        else:
            dc.fill(np.float32(0.0))
        if self.spread > 1e-3:
            sp32 = np.float32(self.spread)
            tgt = c1[None, :] + self._spread_off @ R1.T
            dc[self._spread_idx] += (tgt - c_goal[self._spread_idx]) * (self._spread_gain * sp32)
            flail = self.pilot.flail() if self.on else 0.0
            if flail != 0.0 and n_p >= 10:
                # A stall shows on his body: his arms flap and his legs kick across the wing
                fr = R1[:, 2] * np.float32(flail * min(1.0, self.spread))
                dc[5] += fr
                dc[7] += fr
                dc[4] += fr * np.float32(0.5)
                dc[6] += fr * np.float32(0.5)
                dc[8] -= fr * np.float32(0.6)
                dc[9] -= fr * np.float32(0.6)
        if self.tuck > 1e-3 and R is not None and params is not None:
            s = np.float32(self.tuck)
            bp = asset.bone_p
            bc = asset.bone_c
            v_cur = centers[bc] - centers[bp]
            l_cur = np.maximum(
                np.float32(1e-4),
                np.sqrt(v_cur[:, 0] * v_cur[:, 0] + v_cur[:, 1] * v_cur[:, 1] + v_cur[:, 2] * v_cur[:, 2]),
            )
            d_len = v_cur * (asset.bone_l_rest * np.float32(-TUCK_FLEX) * s / l_cur)[:, None]
            r_mid = np.float32(0.5) * (R[bp] + R[bc])
            d_ang = (r_mid @ asset.bone_d_rest[:, :, None])[:, :, 0] - v_cur
            corr = d_len * np.float32(params["joint_len"]) - d_ang * np.float32(params["joint_ang"] * 0.85) * s
            dc += asset.bone_scatter @ corr
        if not acts.idle:
            # The acts (server/range_acts.py): the curl's fold, the brace's rigid shape and the pop's snap
            if acts.level["curl"] > ract.ACT_EPS:
                ract.curl_dc(dc, acts.level["curl"], c_goal, centers[n_p], R1[:, 2])
            hold = acts.hold()
            if hold > ract.ACT_EPS:
                away = ract.shape_dc(dc, hold, acts.level["brace"], c_goal, centers[n_p], R1, self._act_data)
                if acts.pop_t > ract.POP_FADE_S:
                    # The pop: the spring energy of the squash goes in the store, up to its deepest point
                    cw = self._colw.get(int(body.preset), cm)[:n_p]
                    # Body 2: the squeezed gas behind his skin adds its energy (server/body2.py gas_j)
                    b2_gas = body.b2.gas_j if getattr(body, "b2", None) is not None else 0.0
                    acts.charge(0.5 * float(k_base) * float(cw @ (away * away).sum(axis=1)) + b2_gas)
        hurt = body.hurt
        if hurt is not None:
            for k in hurt.disabled_clusters():
                dc[k] = np.float32(0.0)
        # Zero net force on the vertices: internal muscles only (see bind_asset)
        colw = self._colw.get(int(body.preset))
        if colw is None:
            colw = cm
        dc -= ((colw @ dc) / float(colw.sum()))[None, :]
        dn = np.sqrt(dc[:, 0] * dc[:, 0] + dc[:, 1] * dc[:, 1] + dc[:, 2] * dc[:, 2])
        over = dn > POSE_MAX_OFFSET_M
        if np.any(over):
            dc[over] *= (np.float32(POSE_MAX_OFFSET_M) / dn[over])[:, None]
        # Muscle power governor: the exact power of the pose forces on the vertices
        rows = self._wm_rows.get(int(body.preset))
        if rows is not None:
            J = rows @ body.vel  # (P, 3)
            p = float(k_base) * float(np.sum(dc * J))
            if not acts.idle:
                # An act: the hold is a spring. It gives back the work that the squash put in.
                f = acts.govern(p, dt, POSE_POWER_MAX_W)
                if f < 1.0:
                    dc *= np.float32(f)
                    p *= f
            elif p > POSE_POWER_MAX_W:
                dc *= np.float32(POSE_POWER_MAX_W / p)
                p = POSE_POWER_MAX_W
            if p > 0.0:
                self.muscle_work_j += p * dt
        return c_goal + dc

    def pilot_payload(self) -> bytes | None:
        """The pilot's SNAPSHOT extension (server/range_pilot.py) while it has something to show, or None."""
        bt = self.body_toys
        p = self.pilot
        shows = self.on and self.phase == "flight" and (self.spread > 0.05 or p.pitch_in != 0.0 or p.stall > 0.01)
        if not (shows or bt.rocket):
            return None  # (a rocket on his back shows in the play room too: its fuel)
        tier = int(self.kit.get("range_booster", 0.0)) if self.far.on else (1 if bt.rocket else 0)
        return self.pilot.pack(bt.fuel_share, bt.rocket == "burn", bt.rocket != "", tier, self.spread)

    def act_body(self, body: Any) -> tuple[float, float] | None:
        """Hook of the solver: the stiffness and the ring damping of the whole body with a held act
        or its pop, each times the material's own. None with no act (the body of before)."""
        if body.body_id != 0 or self.acts.idle:
            return None
        return self.acts.stiff(), self.acts.damp(getattr(body, "b2", None) is not None)

    def object_contacts(
        self,
        tb: Any,
        body: Any,
        asset: Any,
        pos: np.ndarray,
        vel: np.ndarray,
        dt: float,
        impact_acc: Any,
        params: dict[str, float],
        grabbed: bool,
        up_vec: np.ndarray,
        com: np.ndarray,
        v_lim: float,
    ) -> tuple[int, bool]:
        """The launcher's plate, the rig's pieces and the bouncer pads. Returns (contact pairs, support)."""
        if not self.on:
            return 0, False
        pairs = 0
        support = False
        soft_p = soft_party(body.body_id, body.piece_id)
        if body.body_id == 0:
            self._t_sub += dt
            if self._piston is not None:
                pairs += self._piston_step(body, pos, vel, dt)
            # A run that ended in a knock-out or a pop hits no goal: the barriers stay whole and rigid,
            # the bell stays quiet (a failed shot reads at once)
            counting = self.phase == "flight" and self.run is not None and not self.run.gave
            cp, sup, met_now = self.pieces.collide(
                tb, body, asset, dt, impact_acc, params, grabbed, up_vec, com, v_lim, self._t_sub, counting
            )
            pairs += cp
            support = support or sup
            for pc in met_now:
                self._goal_met_now(pc)
            if self.slabs.slabs:
                cp_s, sup_s = self.slabs.collide_body(
                    tb, body, asset, pos, vel, dt, impact_acc, up_vec
                )
                pairs += cp_s
                support = support or sup_s
            if self.wreck.on:
                # The blocks of a wrecking course: a braced hit loads them as it loads a goal
                gain = float(self.pieces.hit_gain) if counting else 1.0
                cp_w, sup_w = self.wreck.collide_boop(tb, body, asset, pos, vel, dt, impact_acc, gain, soft_p, plane_party)
                pairs += cp_w
                support = support or sup_w
        b = BOUNCER
        y0 = float(self.room_min[1])
        cx_com = float(com[0])
        cy_com = float(com[1])
        for o in self.objects.values():
            if o.kind != "bouncer":
                continue
            p = o.params
            half_x = float(p["half_x"]) if p and "half_x" in p else b["half_x"]
            half_z = float(p["half_z"]) if p and "half_z" in p else b["half_z"]
            top = y0 + (float(p["top"]) if p and "top" in p else b["top"])
            x0, x1 = o.x - half_x, o.x + half_x
            # O(1) AABB cull skips all 3004-vert masks whenever Boop is airborne or away from this bouncer
            if cy_com - 1.15 > top or cx_com + 1.15 < x0 or cx_com - 1.15 > x1:
                continue
            restit = float(p["restitution"]) if p and "restitution" in p else b["restitution"]
            slip_keep = float(p["slip_keep"]) if p and "slip_keep" in p else b["slip_keep"]
            z0, z1 = o.z - half_z, o.z + half_z
            px = pos[:, 0]
            cand = np.nonzero((px > x0) & (px < x1))[0]
            if len(cand) == 0:
                continue
            pz = pos[cand, 2]
            py = pos[cand, 1]
            inside = (pz > z0) & (pz < z1) & (py < top)
            idx = cand[inside]
            if len(idx) == 0:
                continue
            pairs += len(idx)
            depth_top = top - pos[idx, 1]
            depth_x = np.minimum(pos[idx, 0] - x0, x1 - pos[idx, 0])
            from_top = depth_top <= depth_x
            top_idx = idx[from_top]
            side_idx = idx[~from_top]
            if len(top_idx):
                support = True
                pos[top_idx, 1] = top
                vn = vel[top_idx, 1]
                closing = vn < 0.0
                if np.any(closing):
                    v_com_pre = (self._w_com32 @ vel).astype(np.float64) if (p is not None and body.body_id == 0 and self._w_com32 is not None) else None
                    c_idx = top_idx[closing]
                    rel_v = -vn[closing]
                    new_vn = np.where(rel_v > 0.30, rel_v * restit, 0.0)
                    vel[c_idx, 1] = new_vn
                    # Soft field cushions give Boop a clean trampoline skip (extra upward lift + crush exemption)
                    if p is not None and body.body_id == 0:
                        min_up = float(p.get("min_up_mps", 10.5))
                        cur_vy = float((self._w_com32 @ vel)[1]) if self._w_com32 is not None else 0.0
                        if cur_vy < min_up and float(np.max(rel_v)) > 2.0:
                            vel[:, 1] += np.float32(min_up - cur_vy)
                        if v_com_pre is not None and self._w_com32 is not None:
                            self._bouncer_kick += (self._w_com32 @ vel).astype(np.float64) - v_com_pre
                    imp = asset.vert_mass[c_idx] * (rel_v + new_vn)
                    total = float(imp.sum())
                    if total > 1e-6:
                        w_pos = (pos[c_idx] * imp[:, None]).sum(axis=0) / total
                        v_close = float(np.sum(imp * rel_v) / total)
                        tb._add_impact(
                            impact_acc, soft_p, plane_party(0), body.body_id, total,
                            w_pos.astype(np.float32), np.array([0.0, 1.0, 0.0], dtype=np.float32),
                            v_close, False, peak_force=total / dt,
                        )
                keep = np.float32(slip_keep)
                vel[top_idx, 0] *= keep
                vel[top_idx, 2] *= keep
            if len(side_idx):
                left = (pos[side_idx, 0] - x0) < (x1 - pos[side_idx, 0])
                li = side_idx[left]
                ri = side_idx[~left]
                if len(li):
                    pos[li, 0] = x0
                    vel[li, 0] = np.minimum(vel[li, 0], 0.0) * np.float32(-0.5) * -1.0
                if len(ri):
                    pos[ri, 0] = x1
                    vel[ri, 0] = np.maximum(vel[ri, 0], 0.0) * np.float32(-0.5) * -1.0
        if self.far.on and body.body_id == 0 and self.phase in ("flight", "tally") and self._w_com32 is not None:
            # The Far Field's bands: the answer of the ground to the whole body (server/range_far.py)
            if self.far.ground(pos, vel, self._v_before, self._w_com32, dt, params, self.spread, self.tuck, self.limp, G_MPS2,
                               b2=getattr(body, "b2", None)):
                support = True
            self._bouncer_kick += self.far.kick
            if self.machine_run.on and self.machine_run.decks:
                cp_d, sup_d = self._deck_contacts(tb, body, asset, pos, vel, dt, impact_acc, soft_p)
                pairs += cp_d
                support = support or sup_d
            if self.zones.on and self.zones.near_boxes:
                # The places' roofs, rocks and pads (server/range_zones.py): each vertex, like a platform
                cp_z, sup_z, _hard = rz.zone_contacts(
                    self.zones, pos, vel, dt, (float(self._com[0]), float(self._com[1])),
                    self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y, asset.vert_mass,
                    lambda total, w_pos, nrm, v_close, dt_: tb._add_impact(
                        impact_acc, soft_p, plane_party(0), body.body_id, total, w_pos, nrm, v_close, False, peak_force=total / dt_),
                )
                pairs += cp_z
                support = support or sup_z
        return pairs, support

    def _deck_contacts(
        self, tb: Any, body: Any, asset: Any, pos: np.ndarray, vel: np.ndarray, dt: float, impact_acc: Any, soft_p: int,
    ) -> tuple[int, bool]:
        """His platforms (server/machine.py): the top holds him (a little bounce, smooth wood), and the
        slab's ends and its underside push him out. Each change of speed here is a contact like any
        other: a hard hit on a deck hurts him through the same crush."""
        mr = self.machine_run
        boxes = mr.deck_boxes(self.far.x0 - self.far.rig_x, self.far.y0 - self.far.floor_y)
        cx, cy = float(self._com[0]), float(self._com[1])
        b2 = getattr(body, "b2", None)
        e = body2_air.bounce(mc.DECK_E, b2) if b2 is not None else mc.DECK_E
        pairs = 0
        support = False
        hard = 0.0
        for x0, x1, bot, top, *belt in boxes:
            if cx + 3.0 < x0 or cx - 3.0 > x1 or cy - 3.0 > top or cy + 3.0 < bot:
                continue
            px = pos[:, 0]
            cand = np.nonzero((px > x0) & (px < x1))[0]
            if len(cand) == 0:
                continue
            py = pos[cand, 1]
            idx = cand[(py < top) & (py > bot) & (np.abs(pos[cand, 2]) < mc.DECK_HALF_Z)]
            if len(idx) == 0:
                continue
            pairs += len(idx)
            d_top = top - pos[idx, 1]
            d_bot = pos[idx, 1] - bot
            d_l = pos[idx, 0] - x0
            d_r = x1 - pos[idx, 0]
            low = np.minimum(np.minimum(d_top, d_bot), np.minimum(d_l, d_r))
            for side in ("top", "bot", "l", "r"):
                d_s = {"top": d_top, "bot": d_bot, "l": d_l, "r": d_r}[side]
                sel = idx[d_s <= low]
                low = np.where(d_s <= low, -1.0, low)  # each vertex goes to one face
                if len(sel) == 0:
                    continue
                if side in ("top", "bot"):
                    ax, sgn, wall = 1, (1.0 if side == "top" else -1.0), (top if side == "top" else bot)
                else:
                    ax, sgn, wall = 0, (-1.0 if side == "l" else 1.0), (x0 if side == "l" else x1)
                pos[sel, ax] = wall
                vn = vel[sel, ax] * sgn  # the speed out of the face
                closing = vn < 0.0
                if np.any(closing):
                    c_idx = sel[closing]
                    rel_v = -vn[closing]
                    new_vn = np.where(rel_v > 0.30, rel_v * (e if side == "top" else 0.3), 0.0)
                    vel[c_idx, ax] = (new_vn * sgn).astype(vel.dtype)
                    imp = asset.vert_mass[c_idx] * (rel_v + new_vn)
                    total = float(imp.sum())
                    if total > 1e-6:
                        w_pos = (pos[c_idx] * imp[:, None]).sum(axis=0) / total
                        v_close = float(np.sum(imp * rel_v) / total)
                        hard = max(hard, v_close)
                        nrm = np.zeros(3, dtype=np.float32)
                        nrm[ax] = sgn
                        tb._add_impact(impact_acc, soft_p, plane_party(0), body.body_id, total, w_pos.astype(np.float32), nrm, v_close, False, peak_force=total / dt)
                if side == "top":
                    support = True
                    if belt:
                        # A conveyor's belt (server/machine.py): it takes him along at its speed
                        bv, bk = np.float32(belt[0]), np.float32(belt[1])
                        vel[sel, 0] = bv + (vel[sel, 0] - bv) * bk
                        vel[sel, 2] *= bk
                        continue
                    keep = np.float32(mc.DECK_KEEP)
                    vel[sel, 0] *= keep
                    vel[sel, 2] *= keep
        if hard > mc.DECK_HIT_NAME_MPS:
            mr.hit_piece = "deck"  # the read-out names his platform for a hard hit on it
            mr.hit_t = mr.time_s
        return pairs, support

    def _piston_step(self, body: Any, pos: np.ndarray, vel: np.ndarray, dt: float) -> int:
        """One substep of the launcher's plate: it moves like a released spring and pushes the trunk."""
        pst = self._piston
        assert pst is not None
        d = pst["d"]
        L = pst["L"]
        if pst["s"] < L:
            # A released spring (the cannon's coil, the sling's band): a(s) = a0 (1 - s / L), a0 = v^2 / L
            a = pst["a0"] * max(0.0, 1.0 - pst["s"] / L)
            pst["v"] = min(pst["v_end"], pst["v"] + a * dt)
            if pst["v"] >= pst["v_end"] - 1e-9 or pst["s"] + pst["v"] * dt >= L:
                pst["v"] = pst["v_end"]
        pst["s"] += pst["v"] * dt
        pst["t"] = pst.get("t", 0.0) + dt
        plane = pst["s0"] + pst["s"]
        idx = self._pushed[pst["launcher"]]
        core = soft_core.CORE
        if core is not None and pos.dtype == np.float32 and vel.dtype == np.float32:
            # The compiled core: the lines below in one pass, the same float64 values and the same
            # float32 sums (server/soft_core.py piston_push, row_dot).
            hurt = body.hurt
            w_com = hurt.w_com_alive if (hurt is not None and hurt.detached_parts) else self._w_com32
            mass_eff = hurt.alive_mass if (hurt is not None and hurt.detached_parts) else self._mass_kg
            vc = core.row_dot(core.ptr(w_com), vel) if w_com is not None else np.zeros(3)
            v_com = float(vc[0]) * d[0] + float(vc[1]) * d[1]
            room = (pst["v_end"] - v_com) * mass_eff
            n = core.piston_push(pos, vel, self._v_before, idx, d, plane, pst["v"], self._vmass64, room)
            if pst["s"] >= L - 1e-9 and w_com is not None:
                vc = core.row_dot(core.ptr(w_com), vel)
                if float(vc[0]) * d[0] + float(vc[1]) * d[1] >= FOLLOW_SHARE * pst["v_end"] or pst["t"] >= pst["t_max"]:
                    pst["done"] = True
            return n
        proj = pos[idx, 0].astype(np.float64) * d[0] + pos[idx, 1].astype(np.float64) * d[1]
        behind = proj < plane
        n = int(np.count_nonzero(behind))
        m = self._vmass64
        hurt = body.hurt
        w_com = hurt.w_com_alive if (hurt is not None and hurt.detached_parts) else self._w_com32
        mass_eff = hurt.alive_mass if (hurt is not None and hurt.detached_parts) else self._mass_kg
        vc = w_com @ vel if w_com is not None else np.zeros(3)
        v_com = float(vc[0]) * d[0] + float(vc[1]) * d[1]
        if n:
            bi = idx[behind]
            gap = plane - proj[behind]
            pos[bi, 0] += (gap * d[0]).astype(pos.dtype)
            pos[bi, 1] += (gap * d[1]).astype(pos.dtype)
            vn = vel[bi, 0].astype(np.float64) * d[0] + vel[bi, 1].astype(np.float64) * d[1]
            dv = np.maximum(0.0, pst["v"] - vn)
            # The plate gives Boop no more momentum than his rated exit speed needs: a compressed trunk
            # that springs back against it is not pushed on past that speed (a pouch lets go)
            if m is not None:
                p_add = float(np.dot(m[bi], dv))
                room = (pst["v_end"] - v_com) * mass_eff
                if p_add > 1e-9 and p_add > room:
                    dv *= max(0.0, room) / p_add
            vel[bi, 0] += (dv * d[0]).astype(vel.dtype)
            vel[bi, 1] += (dv * d[1]).astype(vel.dtype)
            if self._v_before is not None:  # the plate's push is no hit (the crush measure)
                self._v_before[bi, 0] += (dv * d[0]).astype(vel.dtype)
                self._v_before[bi, 1] += (dv * d[1]).astype(vel.dtype)
        # Follow-through: past its stroke the plate keeps its speed until Boop's centre moves as fast
        # (the head and the limbs catch up through the body), as a pouch that Boop leaves
        if pst["s"] >= L - 1e-9 and w_com is not None:
            vc = w_com @ vel
            if float(vc[0]) * d[0] + float(vc[1]) * d[1] >= FOLLOW_SHARE * pst["v_end"] or pst["t"] >= pst["t_max"]:
                pst["done"] = True
        return n

    def _goal_met_now(self, pc: Any) -> None:
        """A barrier broke or a target rang in this substep."""
        run = self.run
        if run is None:
            return
        self.scene_dirty = True
        key = f"{self.level_row()['key']}/{pc.key}"
        self.best_goal[key] = max(self.best_goal.get(key, 0.0), pc.best_n)
        if pc.kind == "barrier" and pc.broken and pc.broken_pc is not None:
            self.slabs.spawn_from_barrier(
                pc.broken_pc,
                pc.j_transfer,
                pc.hit_at,
                (float(self._com[0]), float(self._com[1]), float(self._com[2])),
                (float(self._vcom[0]), float(self._vcom[1]), float(self._vcom[2])),
            )
        self._event(RANGE_EV_HIT, run.run_id, self._com, np.array([float(pc.pid), 1.0, pc.best_n]), pc.best_n / max(1.0, pc.need_n))
        if self.runmode.active and pc.kind == "barrier":
            self._pw_breaks += 1

    def substep_split(self, body: Any, dt: float, ringout: bool = True) -> int:
        """Smaller substeps for a fast body near a surface (Range only).

        Near the rig's pieces (thin capsules) no vertex moves more than SPLIT_STEP_M in one substep,
        so none passes through a piece. Near the room's planes (half spaces) only above SPLIT_FROM_MPS
        and only when the body actually closes on that plane within two ticks of travel.
        During violent post-launch/post-impact elastic ring-out (strain_energy > 25 J), keeps a
        3x split for ~0.2 s so launch decompression rings out identically to main.
        ``ringout`` False drops that ring-out split: Body 2 takes the split only near a surface
        (2026-12-09: its skin rings at 28 to 37 m/s after the push, so the ring-out split gave
        35 substeps a tick in open air and the stage 1 flight held frames).
        """
        if not self.on or body.body_id != 0:
            return 1
        ring_thr = 8.0 if (self.course or self.spread > 0.05) else 12.0
        in_ringout = (
            ringout
            and self._piston is None
            and self.run is not None
            and self.run.time_s < 0.55
            and body.strain_energy > ring_thr
        )
        if self._piston is None and (not in_ringout) and self._split_clear_subs > 0:
            self._split_clear_subs -= 1
            return 1
        vel = body.vel
        v_axis_max = max(float(vel.max()), -float(vel.min()))
        if self._piston is None and (not in_ringout) and v_axis_max * 1.7321 * dt <= SPLIT_STEP_M:
            return 1
        vx = vel[:, 0]
        vy = vel[:, 1]
        vz = vel[:, 2]
        vmax = math.sqrt(float((vx * vx + vy * vy + vz * vz).max()))
        if self._piston is not None:
            vmax = max(vmax, float(self._piston["v_end"]))
        if (not in_ringout) and vmax * dt <= SPLIT_STEP_M:
            return 1
        # During post-launch elastic ring-out (time_s < 0.55 s while strain > 12 J), keep main's
        # exact substep split so launch crush & release spin match main identically, then switch
        # cleanly to fast open-sky flight once strain rings down.
        if in_ringout:
            self._split_clear_subs = 0
            n_hi = max(1, min(SPLIT_MAX, int(math.ceil(vmax * dt / SPLIT_STEP_M))))
            self.last_split = max(self.last_split, n_hi)
            self.max_split = max(self.max_split, n_hi)
            return n_hi
        dt_reach = dt * 10.0  # two ticks of travel
        pos = body.pos
        near = self._piston is not None or self.pieces.near_body(pos, vel, dt_reach)
        if not near:
            lo = pos.min(axis=0)
            hi = pos.max(axis=0)
            vy_down = max(0.0, -float(vy.min()))
            if vmax >= SPLIT_FROM_MPS:
                # Directional plane reach: a high-speed X flight in open sky must not trigger
                # phantom Z-wall or floor splits when velocity toward those walls is near zero.
                # The floor or a side wall that he closes on slower than PLANE_SLIDE_MPS gives no
                # split: he slides along it, and a half space stops a vertex at any depth.
                vx_left = max(0.0, -float(vx.min()))
                vz_lo = max(0.0, -float(vz.min()))
                vz_hi = max(0.0, float(vz.max()))
                near = (
                    (vy_down >= PLANE_SLIDE_MPS and float(lo[1]) - float(self.room_min[1]) < vy_down * dt_reach + 0.06)
                    or (float(lo[0]) - float(self.room_min[0]) < vx_left * dt_reach + 0.06)
                    or (vz_lo >= PLANE_SLIDE_MPS and float(lo[2]) - float(self.room_min[2]) < vz_lo * dt_reach + 0.05)
                    or (vz_hi >= PLANE_SLIDE_MPS and float(self.room_max[2]) - float(hi[2]) < vz_hi * dt_reach + 0.05)
                )
            if not near and self.objects:
                reach_x = vmax * dt_reach + 0.05
                reach_y = vy_down * dt_reach + 0.08
                lo_x, hi_x, lo_y = float(lo[0]), float(hi[0]), float(lo[1])
                y0 = float(self.room_min[1])
                for o in self.objects.values():
                    if o.kind == "bouncer":
                        p = o.params
                        hx = float(p["half_x"]) if p and "half_x" in p else BOUNCER["half_x"]
                        tp = y0 + (float(p["top"]) if p and "top" in p else BOUNCER["top"])
                        if lo_y < tp + reach_y and lo_x < o.x + hx + reach_x and hi_x > o.x - hx - reach_x:
                            near = True
                            break
        if not near:
            # Confirmed > 2 full ticks (10 substeps) clear of all pieces, planes, and bouncers:
            # safe to skip redundant checks for the remaining substeps of this 5-substep tick.
            self._split_clear_subs = 4
            return 1
        n = int(math.ceil(vmax * dt / SPLIT_STEP_M))
        n = max(1, min(SPLIT_MAX, n))
        self.last_split = max(self.last_split, n)
        self.max_split = max(self.max_split, n)
        return n

    # ------------------------------------------------------------------
    # The run
    # ------------------------------------------------------------------

    def tick_end(self, tb: Any, asset: Any, dt_tick: float, sim_time: float) -> None:
        if not self.on or not tb._bodies or dt_tick <= 0.0:
            return
        body = tb._bodies[0]
        if self.limp:
            # Knocked out: he stays limp until the next launch or the seat (no reflex gets him up
            # while the player looks at what broke). The run's result is already set.
            body.dazed_timer = max(float(body.dazed_timer), LIMP_HOLD_S)
        hurt = body.hurt
        if hurt is not None and hurt.detached_parts:
            x_ref = body.pos[hurt.cache.ref_vert]
            com = (hurt.w_com_alive @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
            vcom = (hurt.w_com_alive @ body.vel).astype(np.float64)
        else:
            x_ref = body.pos[0]
            com = (self._w_com32 @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
            vcom = (self._w_com32 @ body.vel).astype(np.float64)
        far_x = 0.0
        far_y = 0.0
        if self.far.on:
            # The Far Field's moving origin: the body goes back toward the solver's origin
            dx_far, dy_far = self.far.rebase(body, com)
            if dx_far or dy_far:
                com = com - np.array([dx_far, dy_far, 0.0])
                if dx_far:
                    self._build_field_window(self._field_sec)
                if self.wreck.on:
                    self.wreck.shift(dx_far, dy_far)  # his track's breakables stay at their true places
                tb._discontinuity_next = True
            far_x = self.far.x0
            far_y = self.far.y0
        self._com = com
        speed = float(np.linalg.norm(vcom))
        touching = bool(body.touching_support)
        is_long = bool(self.course)
        row = self.level_row()
        endless = bool(row.get("endless"))
        rest_low = rf.LONG_REST_LOW_M if is_long else REST_LOW_M
        rest_speed = rf.LONG_REST_SPEED_MPS if is_long else REST_SPEED_MPS
        rest_hold = rf.LONG_REST_HOLD_S if is_long else REST_HOLD_S
        stall_s = rf.LONG_STALL_S if is_long else STALL_S
        stall_wall_s = rf.LONG_STALL_WALL_S if is_long else STALL_WALL_S
        fail_end_s = rf.LONG_FAIL_END_S if is_long else FAIL_END_S
        run_max_s = rf.FIELD_RUN_MAX_S if endless else RUN_MAX_S
        grounded = far_y == 0.0 and (touching or float(com[1]) - float(self.room_min[1]) < rest_low)
        run = self.run
        ended = self.pieces.end_tick(self._t_sub)
        while self._pw_breaks > 0:
            self._pw_breaks -= 1
            self._power_break(tb)  # Snowball
        if self.wreck.on:
            self.wreck.tick()
            for (bx, by, k, kick) in self.wreck.take_bursts():
                # A barrel's burst pushes him away from it (a push of the whole body: no crush)
                dx, dy = float(com[0]) - bx, float(com[1]) - by
                d = math.hypot(dx, dy)
                if kick > 0.0 and d < rwk.wp.BURST_R_M * 1.6 and not self.limp:
                    # His track's blast barrels throw him on along the track and up (the same way
                    # each time: he chose where they stand), less from farther away
                    f = k * kick * max(0.5, 1.0 - d / (rwk.wp.BURST_R_M * 1.6)) * (self.fx.blast_k if self._pw_on() else 1.0)
                    a = math.radians(mc.WRECK_KICK_DEG)
                    body.vel[:, 0] += np.float32(f * math.cos(a))
                    body.vel[:, 1] += np.float32(f * math.sin(a))
                    continue
                if d < rwk.wp.BURST_R_M * 1.4 and not self.limp:
                    f = k * rwk.wp.BURST_BOOP_DV * (1.0 - d / (rwk.wp.BURST_R_M * 1.4))
                    ux, uy = (dx / d, dy / d) if d > 1e-4 else (0.0, 1.0)
                    body.vel[:, 0] += np.float32(f * ux)
                    body.vel[:, 1] += np.float32(f * (uy + 0.3))
        if self.pieces.take_damaged():
            self.scene_dirty = True
        if self.smash.on and self.far.on and self.smash.tick(self.wreck, self.far.dist(float(com[0])), self.far.height(float(com[1]))):
            self.scene_dirty = True  # a house or a set piece came in, went, or came down (server/range_smash.py)
        if self.phase != "flight" or run is None:
            self._touch_prev = touching
            return
        if self._piston is not None and self._piston.get("done"):
            self._piston = None
            run.launching = False
            run.launch_end_s = run.time_s
            self.far.start_rail(vcom)  # the Far Field's rail takes him on (tier 0: nothing)
            share = float(run.launch_crush)
            self._event(RANGE_EV_LAUNCHED, run.run_id, com, vcom, share)
        x0 = float(self.launch_point()[0])
        run.time_s += dt_tick
        run.distance_m = max(run.distance_m, float(com[0]) + far_x - x0)
        run.final_x = float(com[0]) + far_x
        nxt = self.goal_next()
        if nxt is not None and nxt.key not in run.cross_y and float(com[0]) > nxt.x1:
            run.cross_y[nxt.key] = float(com[1])
        if nxt is not None and nxt.key not in run.near_y and float(com[0]) > nxt.x1 - NEAR_GOAL_M:
            run.near_y[nxt.key] = float(com[1])
        run.max_height_m = max(run.max_height_m, float(com[1]) + far_y - float(self.room_min[1]))
        run.top_speed_mps = max(run.top_speed_mps, speed)
        if not touching:
            run.air_time_s += dt_tick
            run.airborne_s += dt_tick
        else:
            if (not self._touch_prev) and run.airborne_s >= BOUNCE_MIN_AIR_S and speed >= BOUNCE_MIN_SPEED_MPS:
                run.bounces += 1
                self._event(RANGE_EV_BOUNCE, run.run_id, com, vcom, speed)
                if self._pw_on():
                    self._power_landing(body)  # Pogo
                    if not self.runmode.active:
                        tpk.landing(self, body, speed)  # Echo, Quake
            run.airborne_s = 0.0
        self._goal_tick(run, com, ended)
        # The read-out's facts (server/range_readout.py): this tick's contacts, before the loads
        self.hurt_log.note_tick(tb._last_tick_force_samples, com, vcom, float(body.pos[:, 0].max()), (far_x, far_y))
        if not run.left_launcher and not run.launching and run.launch_end_s >= 0.0:
            since = run.time_s - run.launch_end_s
            if since > CRUSH_WINDOW_S + 1e-9 and (since > LAUNCH_WINDOW_S + 1e-9 or touching):
                run.left_launcher = True
        self._body_tick(body, run, com)
        # The meters' hits (server/range_meters.py): this tick's contacts and each part's share now,
        # with the pose that he holds (a hit keeps the pose of its first touch: its marks are its pose's)
        self.hit_meter.pose = self._meter_pose(tb)
        self.hit_meter.note_tick(
            run.time_s, tb._last_tick_force_samples, self._shares_now, self._goal_of_party, self.pieces,
            self._far_band(), lambda x: self.hurt_log.rig_xy(x, 0.0)[0],
        )
        if self.hit_meter.take_changed():
            self.scene_dirty = True
        for fs in tb._last_tick_force_samples:
            if fs.body == 0 and fs.other != "push":
                run.peak_force_n = max(run.peak_force_n, float(fs.force))
        self._touch_prev = touching
        if self.machine_run.busy or self.zones.busy:
            # A piece of his machine holds him (a cannon, the whirler), or a magnet or a cloud: the run goes on
            run.rest_s = run.still_s = run.stall_s = 0.0
            run.prog_m = run.distance_m
        if speed < rest_speed and grounded and not self.machine_run.busy:
            run.rest_s += dt_tick
        else:
            run.rest_s = 0.0
        if speed < STILL_SPEED_MPS and not self.machine_run.busy:
            run.still_s += dt_tick
        else:
            run.still_s = 0.0
        if is_long and run.goal_met and not run.gave and grounded and speed < rf.LONG_CLEAR_SPEED_MPS:
            run.clear_rest_s += dt_tick
        else:
            run.clear_rest_s = 0.0
        if run.distance_m > run.prog_m + STALL_GAIN_M:
            run.prog_m = run.distance_m
            run.stall_s = 0.0
        else:
            run.stall_s += dt_tick
        nxt = self.goal_next()
        stalled = (run.stall_s >= stall_s and speed < STALL_SPEED_MPS and grounded) or (
            run.stall_s >= stall_wall_s and nxt is not None and nxt.hits > 0 and speed < STALL_SPEED_MPS
        )
        size = row.get("size", [20.0, 6.0])
        out = (not endless) and (float(com[0]) > self.rig_origin()[0] + float(size[0]) + OUT_OF_RIG_M)
        if run.fail_s >= 0.0:
            run.fail_s += dt_tick
        if self.wreck_on() and run.time_s < WRECK_WAIT_MAX_S and (self.wreck.busy() or self.wreck.t - self.wreck.last_break_t < WRECK_QUIET_S):
            # A wrecking course waits until its structures stop falling (the chain is the show)
            if run.fail_s >= 0.0:
                run.fail_s = min(run.fail_s, fail_end_s - 0.5)
            run.rest_s = min(run.rest_s, rest_hold * 0.5)
            run.still_s = min(run.still_s, STILL_END_S * 0.5)
            run.stall_s = min(run.stall_s, 0.0)
            run.clear_rest_s = 0.0
        if run.fail_s >= fail_end_s or (run.fail_s >= 0.0 and (run.rest_s >= rest_hold or run.still_s >= STILL_END_S)):
            self._finish_run("gave", com, vcom)
        elif run.launching:
            return
        elif run.rest_s >= rest_hold or run.still_s >= STILL_END_S or run.clear_rest_s >= rf.LONG_CLEAR_HOLD_S or stalled:
            self._finish_run("rest", com, vcom)
        elif out:
            self._finish_run("out", com, vcom)
        elif run.time_s >= run_max_s:
            self._finish_run("time", com, vcom)

    def _goal_tick(self, run: RunState, com: np.ndarray, ended: list[Any]) -> None:
        """Hits on the goals that ended this tick under their need (a soft hit). None after a knock-out or a pop."""
        for pc in [] if run.gave else ended:
            if pc.met:
                continue
            run.goal_hits += 1
            key = f"{self.level_row()['key']}/{pc.key}"
            self.best_goal[key] = max(self.best_goal.get(key, 0.0), pc.best_n)
            self.scene_dirty = True
            self._event(RANGE_EV_HIT, run.run_id, com, np.array([float(pc.pid), 0.0, pc.best_n]), pc.best_n / max(1.0, pc.need_n))
        goals = self.pieces.goals()
        run.goal_met = bool(goals) and all(pc.met for pc in goals)
        if self.wreck_on():
            # A wrecking course is cleared by the share of its value that he wrecked
            run.goal_met = self.wreck.share() >= float(self.level_row()["wreck"].get("clear", 0.5))

    def _body_tick(self, body: Any, run: RunState, com: np.ndarray) -> None:
        """The crush and the tear of each part against its limits: a knock-out or a pop above them."""
        self._strain_tick(body)
        preset = int(body.preset)
        self._preset = preset
        lim = self.limits()
        tlim = self.tear_limits(preset)
        if run.soft > 1.0:
            # A new player's first launches (range_launch "soft"): a hard landing does not knock him out
            lim = lim * run.soft
            tlim = 1.0 + (tlim - 1.0) * run.soft
        if not run.left_launcher:
            # The launch is gentle on the body (range_levels.LAUNCH_HOLD): the gauge's red zone has the same rule
            lim = lim * rl.LAUNCH_HOLD
            tlim = 1.0 + (tlim - 1.0) * rl.LAUNCH_HOLD
        crush = self.part_crush
        tear = self.part_tear
        c_share = crush / np.maximum(1e-6, lim)
        t_share = np.where(np.isfinite(tlim), (tear - 1.0) / np.maximum(1e-6, tlim - 1.0), 0.0)
        run.crush = np.maximum(run.crush, crush)
        run.crush_share = np.maximum(run.crush_share, c_share)
        run.tear = np.maximum(run.tear, tear)
        run.tear_share = np.maximum(run.tear_share, t_share)
        # Each part's share now, for the meters (a part that gave out keeps the share at which it gave)
        sh = np.maximum(c_share, t_share)
        for i in run.gave:
            sh[i] = float(run.gave_share.get(i, sh[i]))
        self._shares_now = sh
        # The crush is a mean over CRUSH_WINDOW_S: for that long after the plate stops, it still holds the push
        in_launch = run.launching or (run.launch_end_s >= 0.0 and run.time_s - run.launch_end_s <= CRUSH_WINDOW_S + 1e-9)
        if in_launch:
            run.launch_crush = max(run.launch_crush, float(max(c_share[1], c_share[2])))
            run.launch_crush_jkg = max(run.launch_crush_jkg, float(max(crush[1], crush[2])))
        # Snapshot ko before iterating parts so simultaneous same-tick limb tears are never masked by loop index order
        ko_prev = run.ko
        log = self.hurt_log
        for i in range(len(rl.PARTS)):
            if i in run.gave:
                continue
            share = max(float(c_share[i]), float(t_share[i]))
            if log.wants(i, share):
                log.note_load(
                    i, share, "crush" if c_share[i] >= t_share[i] else "tear", run.time_s,
                    in_launch=in_launch, launching=run.launching, place=self._hurt_place(body, i),
                    pose=self._pose_now(), rig=self.pieces,
                )
            step = int(sum(1 for x in LOAD_STEPS if share >= x))
            if step > run.load_step[i]:
                run.load_step[i] = step
                self._where(body, run, i, share)
                if c_share[i] >= t_share[i]:
                    self._event(RANGE_EV_LOAD, run.run_id, com, np.array([float(i), float(crush[i]), float(lim[i])]), share)
                else:
                    self._event(RANGE_EV_LOAD, run.run_id, com, np.array([float(i), float(tear[i]), float(tlim[i])]), share)
            crushed = crush[i] > lim[i]
            torn = tear[i] > tlim[i]
            f_hit = False
            f_tear = False
            f_share = 0.0
            if not (crushed or torn) and (not in_launch) and self._piston is None and i in rh.LIMB_PARTS:
                f_hit, f_tear, f_share = rh.eval_flight_limb_impact(
                    i, self.part_local_dv, self.gear(rl.PARTS[i]), preset=preset
                )
                if f_hit and run.soft > 1.0:
                    f_hit = f_tear = False  # (a new player's first launches: no limb breaks in flight)
            if not (crushed or torn or f_hit):
                continue
            core = rl.PARTS[i] in rl.CORE_PARTS
            if (not core) and ko_prev and (not f_hit):
                # Once already knocked out on an earlier tick, limp softening should not trigger secondary stretch fails
                continue
            if core:
                is_detach = False
                how = "crush"
            elif in_launch:
                is_detach = True
                how = "tear"
            elif torn or f_tear:
                is_detach = True
                how = "tear"
            else:
                is_detach = False
                how = "crush"
            share_val = (
                float(c_share[i])
                if crushed
                else (float(tear[i] / tlim[i]) if torn else float(f_share))
            )
            run.gave.append(i)
            run.gave_how[i] = how
            run.gave_share[i] = share_val
            run.gave_when[i] = "launch" if in_launch else "flight"
            run.gave_t[i] = float(run.time_s)
            log.note_gave(
                i, share_val, how, "ko" if core else ("torn" if is_detach else "broken"), run.time_s,
                in_launch=in_launch, launching=run.launching, place=self._hurt_place(body, i),
                pose=self._pose_now(), rig=self.pieces,
            )
            if run.fail_s < 0.0:
                run.fail_s = 0.0
            if core and not run.ko:
                run.ko = True
                self.limp = True
                self.hold = False
                body.dazed_timer = max(body.dazed_timer, 4.0)
            # Engage real soft-body injury physics on the body (lazy init: zero overhead on clean runs)
            if self._asset is not None:
                if body.hurt is None:
                    if self._preset_params is None:
                        from .toy_backend import _PRESET_PARAMS
                        self._preset_params = _PRESET_PARAMS
                    body.hurt = rh.BodyHurtState(body, self._asset, self._preset_params)
                has_hit = (self._t_sub - float(self._hit_t[i])) <= WHERE_WINDOW_S
                hdir = self._hit_dir[i] if has_hit else None
                if is_detach:
                    pull_d = None
                    if in_launch and self._piston is not None:
                        d2 = self._piston["d"]
                        pull_d = np.array([-float(d2[0]), -float(d2[1]), 0.0], dtype=np.float32)
                    elif hdir is not None:
                        pull_d = hdir.astype(np.float32)
                    body.hurt.start_tear(body, i, pull_d)
                else:
                    body.hurt.mark_hurt(body, i, hdir, severity=share_val, is_ko=core)
            self.scene_dirty = True
            self._where(body, run, i, run.gave_share[i])
            self._event(
                RANGE_EV_GAVE, run.run_id, com,
                np.array([float(i), 1.0 if core else 0.0, 2.0 if is_detach else 1.0]), run.gave_share[i],
            )

    def _start_run(self, com: np.ndarray, vcom: np.ndarray, sim_time: float, launcher: str) -> None:
        run_id = self._next_run_id
        self._next_run_id += 1
        self.run = RunState(run_id=run_id, t_start=sim_time, start_x=float(com[0]), level=self.level_row()["key"], launcher=launcher)
        self.run.top_speed_mps = float(np.linalg.norm(vcom))
        self._vcom_prev = np.asarray(vcom, dtype=np.float64).copy()
        self.pieces.reset()
        self.slabs.reset()
        self._reset_loads()
        self.limp = False
        self._far_home()
        self.phase = "flight"
        self._touch_prev = False
        self.body_toys.start(self.toybox.pack(self.stage_key()))  # the strapped toys go on this run
        # His machine on his track. A run lends a bare field: his own machine stays out of it
        self.machine_run.start(self.wallet.progress.machine, self.far.on and not self.runmode.active)
        tpk.start_flight(self)  # his track's powers on his pieces (server/track_picks.py)
        # The world's houses and set pieces (server/range_smash.py): before the places, whose things they change
        self.smash.start(self.wallet.progress.machine, self.far.on and not self.runmode.active and self.track_wreck_on(), self.wreck)
        self.zones.start(self.wallet.progress.machine, self.far.on and not self.runmode.active)
        self.pilot.reset()
        self._flutter_lp = None  # (the wing's flutter filter starts again: the same pull gives the same run)
        bt = int(self.kit.get("range_booster", 0.0))
        if self.far.on and bt > 0 and self.body_toys.rocket == "":
            # The booster of the kit: on his back on each flight of the Far Field (server/range_pilot.py)
            fuel_s, accel = rpil.booster_spec(bt)
            self.body_toys.strap_booster(fuel_s, accel, keep=True)
        self.hurt_log.start(launcher, float(np.linalg.norm(vcom)), self.rig_origin(), self._far_band())
        self.hit_meter.start()
        self._run_marks = self.meter_marks()
        self.scene_dirty = True
        self._event(RANGE_EV_START, run_id, com, vcom, float(np.linalg.norm(vcom)))

    def _far_band(self) -> Any:
        """The Far Field's ground band at a rig x (the read-out names the band he hit), or None."""
        if not self.far.on:
            return None
        launch_x = float(self.level_row().get("launch", [0.0, 0.0])[0])
        return lambda rx: rfar.band_at(float(rx) - launch_x)

    def _meter_pose(self, tb: Any = None) -> str:
        """The pose that he holds now, by the meters' names (range_meters.POSES): "spread", "brace",
        "ball", "air" or "". One pose at a time, as range_acts.Acts.targets: the spread wins, then
        the brace, then the ball. The balloon is his air (server/body2_air.py), with any of them."""
        if self.spread > 0.5:
            return "spread"
        if not self.far.on:
            lv = self.acts.level
            if float(lv.get("brace", 0.0)) > 0.5:
                return "brace"
            if float(lv.get("curl", 0.0)) > 0.5:
                return "ball"
        ap = getattr(tb, "_air_play", None) if tb is not None else None
        if ap is not None and bool(getattr(ap, "puffing", False)):
            return "air"
        return ""

    def _meter_poses(self) -> tuple[str, ...]:
        """The poses whose marks the page may show here: the poses that he has (pose_ok). On the Far
        Field his moves are its own (the ball there is TENSE, server/range_far.py): the spread and
        the balloon have their marks there."""
        out = []
        for p in rmet.POSES:
            if self.far.on and p in ("ball", "brace"):
                continue
            if self.pose_ok(p):
                out.append(p)
        return tuple(out)

    def _pose_now(self) -> str:
        """The pose that he holds now, for the read-out: "spread", "brace", "curl" or ""."""
        if self.spread > 0.5:
            return "spread"
        lv = self.acts.level
        for name in ("brace", "curl"):
            if float(lv.get(name, 0.0)) > 0.5:
                return name
        return ""

    def _hurt_place(self, body: Any, part: int) -> tuple[float, float, float] | None:
        """Where the contacts last took speed from a part (solver frame), or its centre."""
        if self._t_sub - float(self._hit_t[part]) <= WHERE_WINDOW_S:
            return (float(self._hit_at[part][0]), float(self._hit_at[part][1]), float(self._hit_at[part][2]))
        if self._vpart is None:
            return None
        c = body.pos[self._vpart == part].mean(axis=0)
        return (float(c[0]), float(c[1]), float(c[2]))

    def _result(self, run: RunState) -> tuple[str, str, str, str]:
        """(result, part, why, piece): clear | weak | ko | pop, the part that gave out, why (one short
        key), and the key of the goal piece that the card names."""
        if run.gave:
            # Report the chronological primary failure wave so a later secondary wall hit
            # never masks a launch tear (e.g. missing kneepads or soft-material arm tear).
            t0 = min(run.gave_t.get(i, 0.0) for i in run.gave)
            wave = [i for i in run.gave if run.gave_t.get(i, 0.0) <= t0 + 1e-6]
            core = [i for i in wave if rl.PARTS[i] in rl.CORE_PARTS]
            limbs = [i for i in wave if i not in core]
            stretch_tears = [
                i for i in limbs
                if run.gave_how.get(i) == "tear" and float(run.tear_share[i]) > 1.0
            ]
            best_core_sh = max((run.gave_share.get(i, 0.0) for i in core), default=0.0)
            best_tear = max(stretch_tears, key=lambda i: run.gave_share.get(i, 0.0)) if stretch_tears else None
            if core and (best_tear is None or run.gave_share.get(best_tear, 0.0) <= best_core_sh):
                first = core[0]
                kind = "ko"
            else:
                first = best_tear if best_tear is not None else max(limbs, key=lambda i: run.gave_share.get(i, 0.0))
                kind = "pop"
            how = run.gave_how.get(first, "crush")
            when = run.gave_when.get(first, "flight")
            return kind, rl.PARTS[first], (f"{how}_launch" if when == "launch" else how), ""
        if run.goal_met:
            return "clear", "", "", ""
        if self.wreck_on():
            return "weak", "", "wreck", ""
        if self.level_row().get("mode") == "field":
            return "field", "", "", ""
        nxt = self.goal_next()
        if nxt is None:
            return "weak", "", "short", ""
        if nxt.hits == 0:
            past = run.final_x > nxt.x1 or run.distance_m + float(self.launch_point()[0]) > nxt.x1
            return "weak", "", ("over" if past else "short"), nxt.key
        if nxt.kind == "target":
            return "weak", "", "soft", nxt.key
        return "weak", "", "soft", nxt.key

    def _passed(self, run: RunState, why: str, piece: str) -> str:
        """How he went past a goal that he did not hit: "over" or "under" it (the card's line).
        "": he did not pass it. ``why`` keeps "over" for both (the scripted players read it).
        "high": he came to the goal over its top, did not hit it and did not pass it (stage 1: he
        hit the wall over the door). ``why`` stays "short"."""
        near = getattr(run, "near_y", {})
        if why == "short" and piece in near:
            goal = next((g for g in self.pieces.goals() if g.key == piece), None)
            return "high" if goal is not None and near[piece] > goal.y1 else ""
        if why != "over" or piece not in run.cross_y:
            return ""
        goal = next((g for g in self.pieces.goals() if g.key == piece), None)
        if goal is None:
            return ""
        return "under" if run.cross_y[piece] < 0.5 * (goal.y0 + goal.y1) else "over"

    def _finish_run(self, why: str, com: np.ndarray, vcom: np.ndarray) -> None:
        run = self.run
        if run is None:
            return
        self.body_toys.clear()
        self.machine_run.stop()
        self.zones.stop()
        self.smash.stop(self.wreck)  # (what he wrecked stays for the card; nothing more comes in)
        self.pilot.release()
        run.end = why
        meas = run.measures()
        if meas["distance_m"] < VOID_RUN_M and not run.gave and not run.goal_met and why != "tap":
            # No run: no card. Boop goes back to the launcher at the start of the next tick.
            self.phase = "room"
            self.hold = False
            self.run = None
            self._piston = None
            self._void_reset = True
            self.scene_dirty = True
            self._event(RANGE_EV_VOID, run.run_id, com, vcom, meas["distance_m"])
            return
        result, part, reason, piece = self._result(run)
        records = []
        for k, v in meas.items():
            if v > self.best.get(k, -1.0):
                if k in self.best or v > 0:
                    records.append(k)
                self.best[k] = v
        row = self.level_row()
        lim = self.limits()
        tlim = self.tear_limits()
        goals = []
        for pc in self.pieces.goals():
            key = f"{row['key']}/{pc.key}"
            self.best_goal[key] = max(self.best_goal.get(key, 0.0), pc.best_n)
            goals.append(
                {
                    "key": pc.key, "kind": pc.kind, "need_n": round(pc.need_n, 1), "force_n": round(pc.best_n, 1),
                    "met": bool(pc.met), "hits": int(pc.hits),
                }
            )
        share = 1.0 if run.goal_met else self.goal_share()
        pi = rl.PARTS.index(part) if part else -1
        gave = [rl.PARTS[i] for i in run.gave]
        self.last_run = {
            "id": run.run_id,
            "end": why,
            "level": row["key"],
            "level_index": int(self.level_idx),
            "launcher": run.launcher,
            "launch": {"pull": round(run.pull, 4), "angle_deg": round(run.angle_deg, 2), "speed_mps": round(run.launch_mps, 3)},
            "result": result,
            "part": part,
            "why": reason,
            "passed": self._passed(run, reason, piece),
            "piece": piece,
            "share": round(share, 4),
            "part_share": round(float(run.gave_share.get(pi, 0.0)), 3) if part else 0.0,
            "gave": gave,
            "goals": goals,
            "crush": {p: round(float(run.crush[i]), 2) for i, p in enumerate(rl.PARTS)},
            "crush_share": {p: round(float(run.crush_share[i]), 3) for i, p in enumerate(rl.PARTS)},
            "tear": {p: round(float(run.tear[i]), 3) for i, p in enumerate(rl.PARTS) if p in rl.TEAR_LIMIT},
            "tear_share": {p: round(float(run.tear_share[i]), 3) for i, p in enumerate(rl.PARTS) if p in rl.TEAR_LIMIT},
            "launch_crush": round(float(run.launch_crush), 3),
            "launch_crush_jkg": round(float(run.launch_crush_jkg), 2),
            "limits": {p: round(float(lim[i]), 1) for i, p in enumerate(rl.PARTS)},
            "tear_limits": {p: round(float(tlim[i]), 3) for i, p in enumerate(rl.PARTS) if p in rl.TEAR_LIMIT},
            "measures": meas,
            "records": records,
            "time_s": round(run.time_s, 3),
            # The read-out's facts: each part's load against its limit, what hurt it, its cover
            # (server/range_readout.py, client/src/hurt_readout.js)
            "hurt": self.hurt_log.record(self._cover(), lead=part),
            # The meters' facts of the run (server/range_meters.py): its top speed and the hit that
            # decided it (HitMeter.run_hit), on the marks of its start
            "meters": {
                "top_speed_mps": round(float(run.top_speed_mps), 2),
                "hit": self.hit_meter.run_hit(),
                "marks": self._run_marks or self.meter_marks(),
            },
        }
        self._record = {
            "mode": "range",
            "level": row["key"],
            "launcher": run.launcher,
            "result": result,
            "part": part,
            "share": share,
            "gave": gave,  # the goal ladders read it (server/range_goals.py): a hurt run sets no force record
            "measures": meas,
            "goals": goals,
            "point": [float(com[0]) + self.far.x0, float(com[1]) + self.far.y0, float(com[2])],
            # His pull: the card's offers hold a launcher back that hurts him at it (range_progress.launcher_use)
            "launch": {"pull": float(run.pull), "angle_deg": float(run.angle_deg)},
        }
        if self.zones.fresh and not self.runmode.active:
            self.last_run["zones_new"] = list(self.zones.fresh)  # the places that he reached for the first time
        if self.wreck_on():
            # What he wrecked and the chains (server/wreck.py): the card's rows and the pay
            wrep = self.wreck.report(full=float(row["pay"].get("wreck_full", 3.0 * float(row["pay"]["rate"]))))
            wrep["clear_share"] = float(row["wreck"].get("clear", 0.5))
            self.last_run["wreck"] = wrep
            self._record["wreck"] = wrep
        elif self.track_wreck_on() and (self.wreck.pieces or self.smash.spawned):
            # What he smashed on his track and in the world along it (a machine with only the contraption's parts smashes
            # nothing): the same rows, and its pay beside the distance's
            wrep = self.wreck.report(k_dollars=mc.WRECK_K)
            wrep["track"] = True
            self.last_run["wreck"] = wrep
            self._record["wreck"] = wrep
        if self.smash.spawned and not self.runmode.active:
            # The set pieces' lost supports and the ones that came down go into the save (server/range_smash.py)
            downs = self.smash.end(self.wallet.progress.machine, self.wreck)
            if downs:
                self.last_run["smash_down"] = downs
        if self.carry_on and not row.get("endless"):
            # The barriers keep the cracks of a failed run. A clear makes the stage whole again
            prog = self.runmode.dmg if self.runmode.active else self.wallet.progress
            prog.note_damage(row["key"], self.pieces.tries_json(result == "clear"), result == "clear")
        # The Field's best is a whole flight's, set when it ends: a knocked-out or torn Boop sets
        # none (2026-12-08: a best that rose in the flight kept the distance at the break)
        # A run's flight is not a flight of his track: it sets no best there
        if row.get("endless") and not run.gave and not self.runmode.active:
            self.field_best_m = max(self.field_best_m, float(meas["distance_m"]))
        if row.get("endless") and not self.runmode.active:
            # The gold marks of his track: a mark passed for the first time is a pick (server/track_picks.py)
            self.last_run["tpicks_new"] = tpk.finish(self, float(meas["distance_m"]), self.last_run.get("wreck"))
        if self.runmode.active:
            # A run pays when it ends, by how far it got (server/range_run.py)
            self.last_run["pay"] = None
            if self.runmode.state == "play":
                self.last_run["runmode"] = self.runmode.judge(self._record)
                if self.runmode.state == "over":
                    self.last_run["pay"] = self._run_pay()
                elif self.runmode.state == "pick":
                    self.runmode.dmg = rp.RangeProgress()  # the next challenge starts whole
        elif row.get("no_pay"):
            self.last_run["pay"] = None
            if result == "clear":
                self.wallet.progress.note_clear(row["key"])  # (a training stage: the clear counts with no pay)
        else:
            # The wallet pays the run (docs/RANGE.md section 7); a cleared stage opens the next and its kit
            walls_before = self.wallet.walls
            self.last_run["pay"] = self.wallet.settle(self._record)
            if self.wallet.walls != walls_before:
                self.sync_kit()
        self.runs_done += 1
        self.phase = "tally"
        self.hold = False
        self._piston = None
        self.scene_dirty = True
        self._event(RANGE_EV_END, run.run_id, com, vcom, meas["distance_m"])
        self.run = None

    def _goal_of_party(self, code: int) -> Any:
        """The goal of a contact party (a piece's plane), or None."""
        code = int(code)
        if (code & 0xF0000000) != rro.PARTY_PLANE_TAG:
            return None
        pid = (code & 0xFFFF) - rro.PIECE_PLANE_BASE
        return self.pieces._goals.get(pid) if 0 <= pid < rro.SLAB_PARTY_BASE - rro.PIECE_PLANE_BASE else None

    def meter_marks(self) -> dict[str, Any]:
        """The marks of the meters now (server/range_meters.py): SCENE.range.meters.marks."""
        preset = int(self._preset)
        mat_mul = float(rl.TEAR_MAT_MUL.get(preset, 1.0))
        bare = [float(rl.PART_LIMIT_JKG[p]) for p in rl.PARTS]
        bare_t = [float(rl.TEAR_LIMIT[p]) * mat_mul if p in rl.TEAR_LIMIT else math.inf for p in rl.PARTS]
        goal = self.goal_next() if self.on else None
        # The brace counts more on a goal (range_acts.BRACE_SMASH): while its key is down, the mark of
        # the goal's speed is the speed of a braced hit. The player sees what the pose does
        gain = self.acts.smash()
        if self.acts.want["brace"] and self.pose_ok("brace") and not self.far.on:
            gain = max(gain, ract.BRACE_SMASH)
        # Each pose's own marks (the page takes them while its key is down): the brace counts more on a goal
        return rmet.marks(self.limits(), self.tear_limits(preset), bare, bare_t, preset, goal, gain, self._meter_poses(),
                          {"brace": ract.BRACE_SMASH})

    def _cover(self) -> dict[str, Any]:
        """The gear on each part now, as a fact for the read-out: its kit row, tier, name and factor
        (None: no gear covers the part)."""
        tiers = self.kit_tiers()
        out: dict[str, Any] = {}
        for p in rl.PARTS:
            row = next((k for k, r in rp.KIT.items() if r["kind"] == "gear" and p in r.get("parts", ())), "")
            tier = int(tiers.get(row, 0)) if row else 0
            out[p] = {"row": row, "tier": tier, "name": rp.tier_name(row, tier), "factor": round(self.gear(p), 3)} if row else None
        return out

    def take_run_record(self) -> dict[str, Any] | None:
        """The record of the run that just ended, once (the wallet has paid it already)."""
        rec = self._record
        self._record = None
        return rec

    def _event(self, kind: int, run_id: int, com: np.ndarray, vcom: np.ndarray, mag: float) -> None:
        # An event's place is in the solver's frame, as each place of its snapshot. The page adds
        # the Far Field's origin of that snapshot (EXT_RANGE_FAR).
        self.events.append((kind, run_id, com.copy(), vcom.copy(), float(mag)))

    # ------------------------------------------------------------------
    # Wire
    # ------------------------------------------------------------------

    def hello(self) -> dict[str, Any]:
        levels = []
        for row in rl.LEVELS:
            levels.append(
                {
                    "key": row["key"],
                    "name": row["name"],
                    "goal_text": row.get("goal_text", ""),
                    "size": list(row.get("size", [20.0, 6.0])),
                    "launch": list(row.get("launch", [0.0, 0.0])),
                    "pieces": rows_json(row.get("pieces", [])),
                    "pay": dict(row["pay"]),
                }
            )
        courses = []
        for ckey in rf.COURSE_ORDER:
            crow = rf.LONG_COURSES[ckey]
            citem: dict[str, Any] = {
                "key": crow["key"],
                "name": crow["name"],
                "goal_text": crow.get("goal_text", ""),
                "mode": crow.get("mode", "stage"),
                "size": list(crow.get("size", [165.0, 26.0])),
                "launch": list(crow.get("launch", [0.0, 0.0])),
                "free_kit": bool(crow.get("free_kit")),
                "no_pay": bool(crow.get("no_pay")),
                "goal_card": bool(crow.get("goal_card") or crow.get("no_pay")),
                "opens_with": str(crow.get("opens_with") or ""),
                "opens_after": int(crow.get("opens_after", 0)),
                "needs": str(crow.get("needs") or ""),
                "endless": bool(crow.get("endless")),
                "course_map": bool(crow.get("course_map")),
                "board_every_m": float(crow.get("board_every_m", 25.0)),
                "pieces": rows_json(crow.get("pieces", []), length_max=crow.get("length_max")),
                "objects": [dict(o) for o in crow.get("objects", [])],
                "landmarks": [dict(x) for x in crow.get("landmarks", [])],
                "ground_marks": [dict(x) for x in crow.get("ground_marks", [])],
            }
            if crow.get("start_target"):
                citem["start_target"] = [float(v) for v in crow["start_target"]]
            if crow.get("wreck"):
                citem["wreck"] = {"clear": float(crow["wreck"].get("clear", 0.5)), "pieces": [dict(p) for p in crow["wreck"]["pieces"]]}
            if crow.get("endless"):
                citem["field_section_m"] = float(crow["field_section_m"])
                citem["field_start_x_m"] = float(crow["field_start_x_m"])
                citem["field_sections"] = int(crow.get("field_sections", 0))
                citem["field_templates"] = [
                    {
                        "pieces": rows_json(t["pieces"], length_max=crow.get("length_max")),
                        "objects": [dict(o) for o in t["objects"]],
                    }
                    for t in crow["field_templates"]
                ]
            courses.append(citem)
        surf = self.surf_part_text()
        # Once late, always: another client may connect after the load before the first one has it
        self._parts_late = self._parts_late or not surf
        return {
            "open_x": round(self.open_x, 4),
            "rig_gap_m": rl.RIG_GAP_M,
            "stand_x_m": rl.STAND_X_M,
            "view_m": list(rl.VIEW_M),
            "measures": list(MEASURES),
            "objects": {
                "fan": {"radius": FAN["radius"], "height": FAN["height"], "w0": FAN["w0"]},
                "bouncer": {
                    "half_x": BOUNCER["half_x"],
                    "half_z": BOUNCER["half_z"],
                    "top": BOUNCER["top"],
                    "restitution": BOUNCER["restitution"],
                },
            },
            "air": {"rho": RHO_AIR, "cp_max": CP_MAX},
            "levels": levels,
            "courses": courses,
            "glide_tiers": [dict(g) for g in rf.GLIDE_TIERS],
            "pilot": rpil.hello_json(),
            "sling_long": {"mps": rf.SLING_LONG_MPS, "stroke_m": rf.SLING_LONG_STROKE_M},
            "launchers": list(LAUNCHERS),
            "cannon": {"stroke_m": CANNON_STROKE_M},
            "seat": seat_hello_spec(self.com_h, self.rest_h),
            "sling_stroke_m": [list(x) for x in SLING_STROKE_M],
            "pushed_parts": {k: list(v) for k, v in PUSHED_PARTS.items()},
            "pull_min": PULL_MIN,
            "angle_deg": [LAUNCH_ANGLE_MIN_DEG, LAUNCH_ANGLE_MAX_DEG],
            "angle_deg_by_launcher": {k: list(v) for k, v in LAUNCH_ANGLE_DEG.items()},
            "launcher_pick_from": rp.LAUNCHER_PICK_FROM,
            "material_from": rp.MATERIAL_FROM,
            "parts": {
                "names": list(rl.PARTS),
                "core": sorted(rl.CORE_PARTS),
                "limit_jkg": dict(rl.PART_LIMIT_JKG),
                "tear_limit": dict(rl.TEAR_LIMIT),
                "gear": dict(rl.PART_GEAR),
                "surf_part": surf,
            },
            "load": {"crush_ticks": CRUSH_TICKS, "tear_ticks": TEAR_TICKS, "steps": list(LOAD_STEPS)},
            "fail_end_s": FAIL_END_S,
            "toybox": tbx.hello_json(),
            "far": rfar.hello_json(),
            "machine": mc.hello_json(),
        }

    def surf_part_text(self) -> str:
        """The part of each surface vertex, one digit each, or "" before Boop's asset is bound."""
        sp = getattr(self, "surf_part", None)
        if sp is None:
            return ""
        if self._surf_text is None or len(self._surf_text) != len(sp):
            self._surf_text = "".join(str(int(x)) for x in sp)
        return self._surf_text

    def scene(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "on": self.on,
            "phase": self.phase,
            "open_x": round(self.open_x, 4),
            "rig_x": round(self.rig_origin()[0], 4),
            "hold": bool(self.hold),
            "objects": [o.to_json() for o in sorted(self.objects.values(), key=lambda o: o.oid) if o.oid > 0],
            "best": dict(self.best),
            "runs": self.runs_done,
            "level": int(self.level_idx),
            "course": self.course,
            "courses_open": [k for k in rf.COURSE_ORDER if self.course_open(k)],
            "free_kit": bool(self.free_kit),
            "glide": int(self.glide_tier),
            "field_best_m": round(self.field_best_m, 2),
            "levels_open": int(self.levels_open()),
            "launcher": self.launcher,
            "launchers": self.launchers(),
            "seat_aim": {
                "launcher": self._seat_launcher,
                "angle_deg": round(float(self._seat_ang), 2),
                "pull": round(float(self._seat_pull), 4),
            },
            "kit": self.kit_json(),
            "broken": [g.key for g in self.pieces.goals() if g.broken],
            "met": [g.key for g in self.pieces.goals() if g.met],
            "damage": self.pieces.damage_json(),
            "best_goal": {k: round(v, 1) for k, v in self.best_goal.items()},
            "wallet": self.wallet.payload(),
            "toybox": {
                **self.toybox.stage_json(self.stage_key(), self.build_rules()),
                "body": self.body_toys.state_json(),
                "spent": self._spent_springs(),
            },
            # The meters of speed and force (server/range_meters.py, client/src/range_meters.js)
            "meters": {"marks": self.meter_marks(), "hit": self.hit_meter.last},
            # His machine on his track (server/machine.py): the pieces, what he owns, and the pieces
            # that acted in this run (they show dark until the next launch)
            "machine": self._machine_scene(),
            # Runs with picks (server/range_run.py): the run, its powers and the meta
            "runmode": self.runmode.to_json(),
            "tpicks": self.wallet.progress.tpicks.to_json(tpk.placed_keys(self)),
            "tpfx": tpk.flight_json(self),
            "wreck": self.wreck.scene(),
        }
        if self.run is not None:
            # hurt: a part gave out in this run (the page: R starts again, no best for the bar)
            out["run"] = {"id": self.run.run_id, "launcher": self.run.launcher, "hurt": bool(self.run.gave)}
        if self.last_run is not None:
            out["last_run"] = self.last_run
        if self._parts_late:
            surf = self.surf_part_text()
            if surf:
                out["surf_part"] = surf  # HELLO.range.parts.surf_part was empty (an early connect)
        return out

    def set_room(self, room_min: np.ndarray, room_max: np.ndarray) -> None:
        if float(room_max[0]) != self.open_x or float(room_min[1]) != float(self.room_min[1]):
            self.room_min = np.asarray(room_min, dtype=np.float32).copy()
            self.room_max = np.asarray(room_max, dtype=np.float32).copy()
            self.open_x = float(self.room_max[0])
            self._build_level()

    def flush(self, tb: Any) -> None:
        """Hand this tick's Range events (type 13) and the scene flag to the backend."""
        for kind, run_id, com, vcom, mag in self.events:
            tb._pending_events.append(
                EventRecord(
                    type=EV_RANGE,
                    body=0,
                    a=int(kind),
                    b=int(run_id),
                    pos=(float(com[0]), float(com[1]), float(com[2])),
                    vec=(float(vcom[0]), float(vcom[1]), float(vcom[2])),
                    magnitude=float(mag),
                    param=float(self.runs_done),
                )
            )
        self.events = []
        if self.scene_dirty:
            tb._scene_dirty = True
            self.scene_dirty = False

    def on_world_reset(self, tb: Any) -> None:
        """The Reset button: Boop is back in the room, the run ends with no tally."""
        self.run = None
        self.hold = False
        self.spread = 0.0
        self.tuck = 0.0
        self.acts.clear()
        self._act_v = None
        self.limp = False
        self._piston = None
        self.phase = "room" if self.on else "off"
        self.body_toys.clear()
        self._build_level()
        if self.on and tb._bodies:
            self._fresh_body(tb)
        self.scene_dirty = True

    def _ensure_seating(self) -> SeatDeformer:
        if self._seating is None:
            if self._preset_params is None:
                from .toy_backend import _PRESET_PARAMS
                self._preset_params = _PRESET_PARAMS
            self._seating = SeatDeformer(self._preset_params)
        return self._seating

    def _gear_levels(self) -> tuple[int, int, int]:
        tiers = self.kit_tiers()
        return (int(tiers.get("helmet", 0)), int(tiers.get("chest", 0)), int(tiers.get("knees", 0)))

    def _seat_cache_key(self, body: Any, launcher: str, ang: float, pull: float) -> tuple[Any, ...]:
        lp = self.launch_point()
        return (
            launcher,
            round(float(ang), 4),
            round(float(pull), 5),
            int(body.preset),
            self._gear_levels(),
            round(float(self.stroke_m(launcher, 1.0)), 4),
            round(float(lp[0]), 4),
            round(float(lp[1]), 4),
        )

    def _seat_apply(self, body: Any, asset: Any, launcher: str, ang: float, pull: float) -> dict[str, Any]:
        """Place Boop into his exact stateless soft-body seated shape (zero velocity, zero swap)."""
        self.bind_asset(asset)
        assert self._vpart is not None
        seating = self._ensure_seating()
        draw_m = self.stroke_m(launcher, 1.0)
        lp = self.launch_point()
        pos, frame = seating.seat_deform(
            asset=asset,
            vpart=self._vpart,
            com_h=self.com_h,
            launcher=launcher,
            angle_deg=ang,
            pull=pull,
            preset=int(body.preset),
            gear_levels=self._gear_levels(),
            draw_m=draw_m,
            launch_pt=lp,
        )
        body.pos[:] = pos
        self._power_seat(body)  # a run's puffed Boop sits at his size
        pos = body.pos
        body.vel[:] = 0.0
        x_ref = pos[0]
        rel = pos - x_ref[None, :]
        centers = (asset.Wm_norm_T @ rel) + x_ref[None, :]
        body.cluster_centers[:] = centers[: asset.n_part_clusters]
        A_all = (rel.T @ asset.WQ_flat).reshape(3, asset.n_clusters, 3).transpose(1, 0, 2)
        F1 = A_all[1] @ asset.A_qq_inv[1]
        U1, _, Vt1 = np.linalg.svd(F1)
        R1 = U1 @ Vt1
        if float(np.linalg.det(R1)) < 0.0:
            U1[:, 2] *= -1.0
            R1 = U1 @ Vt1
        body.core_rot = R1.astype(np.float32)
        body.core_speed = 0.0
        body.touching_support = True
        body.dazed_timer = 0.0
        body.flinch_timer = 0.0
        body.pose_blend = 0.0
        body.state = 0  # STATE_IDLE
        self._seat_applied_key = self._seat_cache_key(body, launcher, ang, pull)
        return frame

    def is_seated_idle(self) -> bool:
        """True while Boop sits in the launcher waiting to aim/launch (skips stand-in idle tick)."""
        return bool(self.on and self.phase == "room" and self._piston is None)

    def step_seat(self, tb: Any, body: Any, asset: Any) -> None:
        """Maintain Boop's stateless soft-body seated shape while aiming, warming 1 grid knot per idle tick."""
        if not self.is_seated_idle() or body.body_id != 0:
            return
        self.bind_asset(asset)
        assert self._vpart is not None
        launcher = self._seat_launcher if self._seat_launcher in self.launchers() else self.launcher
        if launcher != self._seat_launcher:
            self._seat_launcher = launcher
            self._seat_ang = float(REST_DEG[launcher])
            self._seat_pull = 0.0
        key = self._seat_cache_key(body, launcher, self._seat_ang, self._seat_pull)
        if key != self._seat_applied_key:
            self._seat_apply(body, asset, launcher, self._seat_ang, self._seat_pull)
        else:
            body.vel[:] = 0.0
            self._ensure_seating().warm_one(
                asset=asset,
                vpart=self._vpart,
                com_h=self.com_h,
                launcher=launcher,
                preset=int(body.preset),
                gear_levels=self._gear_levels(),
                draw_m=self.stroke_m(launcher, 1.0),
            )

    def on_preset_changed(self, tb: Any) -> None:
        """Immediately refresh the seated soft-body shape when the player switches material."""
        self._seat_applied_key = None
        if self.is_seated_idle() and tb._bodies and tb._asset is not None:
            self.step_seat(tb, tb._bodies[0], tb._asset)

    def _fresh_body(self, tb: Any, seat: bool = True) -> Any:
        """A new Boop at the launcher, seated, at rest, calm: the same body for every launch.

        A stage is a force window, so the same launch must give the same flight: no mood, no
        sag, no wobble and no random draw of an earlier run carries over (docs/worklog/opus-range.md,
        "Repeatable launch").
        """
        b0 = tb._bodies[0]
        lp = self.launch_point()
        body = tb._make_body(0, 0.0, b0.preset)
        dx = float(lp[0]) + rl.STAND_X_M
        dy = float(lp[1]) - float(self.room_min[1])
        body.pos[:, 0] += np.float32(dx)
        body.pos[:, 1] += np.float32(dy)
        body.cluster_centers[:, 0] += np.float32(dx)
        body.cluster_centers[:, 1] += np.float32(dy)
        tb._bodies[0] = body
        tb._rng = np.random.default_rng(tb._seed)
        if tb._grab is not None and tb._grab.body_id == 0:
            tb._grab = None
        for slot in [s for s, p in tb._pins.items() if p.body_id == 0]:
            tb._pins.pop(slot, None)
        tb._healthy_ring.clear()
        tb._tet_stuck.pop(0, None)
        tb._heal_clock = 0.0
        tb._vattr_dirty = True
        tb._scene_dirty = True
        tb._air_play = body2_air.AirPlay()  # a full lung and his own size (server/body2_air.py)
        self.spread = 0.0
        self.tuck = 0.0
        self.acts.relax()
        self._act_v = None
        self.hold = False
        self.limp = False
        self._piston = None
        self._air_tick = 0
        self._air_fresh = False
        self._air_active = False
        self._steer_active = False
        self._t_sub = 0.0
        self._bouncer_kick[:] = 0.0
        self._reset_loads()
        self._far_home()
        self._seat_applied_key = None
        if self.runmode.breaks:
            self.runmode.breaks = 0  # a new flight: Snowball's growth starts again
            self._set_fx(tb)
        elif not self.runmode.active:
            self.tp_flight.reset()
            self._set_fx(tb)  # his track's powers (they change between launches)
        self._power_body(tb, body)  # a run's powers: his size and his skin
        if self.on and seat and tb._asset is not None:
            self._seat_launcher = self.launcher
            self._seat_ang = float(REST_DEG[self.launcher])
            self._seat_pull = 0.0
            self._seat_apply(body, tb._asset, self._seat_launcher, self._seat_ang, 0.0)
        return body

    def crew_level(self) -> int:
        """The Band Crew's level now (server/range_far.py): the odometer's, or the test hook's."""
        if self._crew_hook is not None:
            return int(self._crew_hook)
        return rfar.crew_level(self.wallet.progress.goals.odo_m)

    def _far_home(self) -> None:
        """A new body at the launcher: the Far Field's origin goes home, and its run state clears."""
        moved = self.far.x0 != 0.0
        tier = int(round(self.kit.get("range_rail", 0.0))) if self.course == "field" else 0
        self.far.reset(self.course == "field", self.rig_origin()[0], float(self.room_min[1]))
        self.far.rail_tier = tier
        # The Band Crew's level comes from the odometer of the wallet's goals (server/range_goals.py)
        self.far.crew = self.crew_level()
        self._rho_now = RHO_AIR
        if moved and self.course == "field":
            self._build_field_window(0)
            self._build_track_wreck()

    def reset_body(self, tb: Any) -> None:
        """Put Boop back at the launcher (Again, a new stage, or the Range on). Props out on the range go."""
        if not tb._bodies:
            return
        self._fresh_body(tb)
        gone = [pid for pid, ps in tb._props.items() if float(ps.pos[0]) > self.open_x and not ps.held]
        for pid in gone:
            tb._props.pop(pid, None)
        tb._discontinuity_next = True

    def room_body(self, tb: Any) -> None:
        """Back in the room: Boop as the room's own Reset Boop makes him, standing at rest at the
        room's spawn. (The Range's fresh body is for the launcher's seat. With no seat in the room
        it started 1.2 m out with vertex speeds of 10 m/s and crashed across the floor, dazed: the
        play-through of 2026-12-09.) Props out on the range go."""
        if not tb._bodies:
            return
        ox = -0.22 if len(tb._bodies) > 1 else 0.0
        tb._bodies[0] = tb._make_body(0, ox, tb._bodies[0].preset)
        if tb._grab is not None and tb._grab.body_id == 0:
            tb._grab = None
        for slot in [s for s, p in tb._pins.items() if p.body_id == 0]:
            tb._pins.pop(slot, None)
        tb._healthy_ring.clear()
        tb._tet_stuck.pop(0, None)
        tb._heal_clock = 0.0
        self._reset_loads()
        self._far_home()
        gone = [pid for pid, ps in tb._props.items() if float(ps.pos[0]) > self.open_x and not ps.held]
        for pid in gone:
            tb._props.pop(pid, None)
        tb._vattr_dirty = True
        tb._scene_dirty = True
        tb._discontinuity_next = True

    def apply(self, tb: Any, cmd: str, args: dict[str, Any]) -> CommandOutcome:
        ok, err, result, disc = self.command(tb, cmd, args)
        if not ok:
            return CommandOutcome(ok=False, error=err)
        if disc:
            if self.on:
                self.reset_body(tb)
            else:
                self.room_body(tb)
        changed = self.scene_dirty
        if changed:
            tb._scene_dirty = True
            self.scene_dirty = False
        return CommandOutcome(
            ok=True,
            result=result,
            scene_changed=changed or disc,
            discontinuity=disc,
            vertex_attr_changed=disc,
        )

    def _spent_springs(self) -> list[int]:
        """The ids of the toy springs that fired in this run (server/range_pieces.py RangeSpace.spent)."""
        sp = self.pieces.space
        if sp is None or not sp.spent:
            return []
        out = []
        for pid in sp.spent:
            key = self.pieces.keys.get(pid, "")
            if key.startswith("toy_") and key[4:].isdigit():
                out.append(int(key[4:]))
        return sorted(out)

    def _toy_command(self, tb: Any, cmd: str, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """The toy box on the Range (server/toybox.py): place, move, take back and strap on toys.

        The build changes only before a launch (the phase "room"): the stage's space is built again
        with the toys in it, and the same build gives the same run.
        """
        stage = self.stage_key()
        rules = self.build_rules()
        if cmd == "toy_fire":
            # The rocket's burn: in a run, or in the room (once for each strap)
            if (self.on and self.phase != "flight") or not self.body_toys.fire():
                return True, None, {"fired": False}, False
            self.scene_dirty = True
            tb._scene_dirty = True
            return True, None, {"fired": True}, False
        if not self.on:
            # The play room: a body toy goes on Boop at once (the balloons lift now, the rocket waits
            # for the key). The other toys go in the room through the room builder (place_piece).
            toy = str(args.get("toy", ""))
            if cmd != "toy_pack" or toy not in tbx.BODY_TOYS or int(self.toybox.owned.get(toy, 0)) <= 0:
                return False, "range", {}, False
            if bool(args.get("on", True)):
                self.body_toys.strap(toy)
            elif toy == "balloons":
                self.body_toys.balloons = 0.0
            elif self.body_toys.rocket == "ready":
                self.body_toys.rocket = ""
            self.scene_dirty = True
            tb._scene_dirty = True
            return True, None, {"body": self.body_toys.state_json()}, False
        if self.phase != "room":
            return False, "range", {}, False
        tid = args.get("id")
        if cmd == "toy_place":
            x = args.get("x")
            if not isinstance(x, (int, float)) or isinstance(x, bool):
                return False, "range", {}, False
            p = self.toybox.place(stage, str(args.get("toy", "")), float(x), rules)
            if p is None:
                return False, "range", {}, False
            res: dict[str, Any] = {"piece": p.to_json()}
        elif cmd == "toy_move":
            x = args.get("x")
            if not isinstance(tid, int) or isinstance(tid, bool) or not isinstance(x, (int, float)) or isinstance(x, bool):
                return False, "range", {}, False
            p = self.toybox.move(stage, tid, float(x), rules)
            if p is None:
                return False, "range", {}, False
            res = {"piece": p.to_json()}
        elif cmd == "toy_take":
            if not isinstance(tid, int) or isinstance(tid, bool) or not self.toybox.take(stage, tid):
                return False, "range", {}, False
            res = {"taken": tid}
        elif cmd == "toy_pack":
            if not self.toybox.set_pack(stage, str(args.get("toy", "")), bool(args.get("on", False)), rules):
                return False, "range", {}, False
            res = {"pack": list(self.toybox.pack(stage))}
        else:
            return False, "unknown", {}, False
        if cmd != "toy_pack":
            self._build_level()
        self.scene_dirty = True
        return True, None, res, False

    def _machine_scene(self) -> dict[str, Any]:
        """His machine for the page. A run's field is bare: no pieces and no trace of his track."""
        out = {
            **self.wallet.progress.machine.scene_json(), "spent": sorted(self.machine_run.spent),
            "trace": self.machine_run.last_trace,  # his last flight on the track (server/machine.py)
            "world": self.zones.scene(),  # the places along it (server/range_zones.py)
        }
        if self.runmode.active:
            out["pieces"] = []
            out["trace"] = None
        return out

    def _machine_command(self, cmd: str, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """His machine on his track (server/machine.py): put a piece down, move or turn it, take it back.
        Not in flight: the machine of a run does not change under him. Not in a run with picks: its field is bare."""
        m = self.wallet.progress.machine
        if self.phase == "flight":
            return False, "range", {"flight": True}, False
        if self.runmode.active:
            return False, "range", {"run": True}, False
        if cmd == "machine_place":
            p = m.place(str(args.get("key", "")), args.get("x"), args.get("h", 0.0), args.get("a"))
            if p is None:
                return False, "range", {}, False
            res: dict[str, Any] = {"piece": p.to_json()}
        elif cmd == "machine_move":
            p = m.move(args.get("id"), args.get("x"), args.get("h"), args.get("a"))
            if p is None:
                return False, "range", {}, False
            res = {"piece": p.to_json()}
        elif cmd == "machine_link":
            p = m.link(args.get("id"), args.get("to"))  # a wire, or a second time: no wire
            if p is None:
                return False, "range", {}, False
            res = {"piece": p.to_json()}
        else:
            if not m.take(args.get("id")):
                return False, "range", {}, False
            res = {"taken": args.get("id")}
        self.machine_run.spent = set()
        if self.level_row().get("endless"):
            self._build_track_wreck()  # the breakables stand where he put them
        self.scene_dirty = True
        return True, None, res, False

    def _place(
        self,
        kind: str,
        x: float,
        z: float = 0.0,
        level: bool = False,
        params: dict[str, float] | None = None,
    ) -> RangeObject | None:
        if kind not in OBJECT_KINDS:
            return None
        if not (math.isfinite(x) and math.isfinite(z)):
            return None
        if not level and (len(self.objects) >= 16 or not (self.open_x + 1.0 <= x <= self.open_x + 2000.0)):
            return None
        z = max(float(self.room_min[2]), min(float(self.room_max[2]), z))
        oid = self._next_oid
        self._next_oid += 1
        o = RangeObject(oid=-oid if level else oid, kind=kind, x=float(x), z=float(z), params=params)
        self.objects[o.oid] = o
        return o

    def _launch(self, tb: Any, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """range_launch: dir = [x, y] (toward +x, up or down), pull = 0..1 of the full stretch, launcher.

        Boop starts from the exact rest pose at the launcher (a fresh body). The launcher's plate then
        pushes its own parts (PUSHED_PARTS) over its stroke (``_piston_step``): the launch is a real contact.
        """
        d = args.get("dir")
        pull = args.get("pull")
        launcher = args.get("launcher", self.launcher)
        if (
            self.phase not in ("room",)
            or not tb._bodies
            or self._w_com is None
            or not isinstance(d, list)
            or len(d) != 2
            or not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in d)
            or not isinstance(pull, (int, float))
            or isinstance(pull, bool)
            or launcher not in LAUNCHERS
            or self.power_mps(launcher) <= 0.0
        ):
            return False, "range", {}, False
        pull = float(pull)
        if not math.isfinite(pull) or pull < PULL_MIN:
            return True, None, {"launched": False}, False
        pull = min(1.0, pull)
        ang = math.degrees(math.atan2(float(d[1]), float(d[0])))
        if not math.isfinite(ang):
            return False, "range", {}, False
        lo, hi = LAUNCH_ANGLE_DEG[launcher]
        ang = max(lo, min(hi, ang))
        self.launcher = launcher
        speed = self.power_mps(launcher) * pull  # a linear band or charge: the exit speed grows with the pull
        a = math.radians(ang)
        u = np.array([math.cos(a), math.sin(a), 0.0])
        same_aim = (
            self._seat_applied_key is not None
            and launcher == self._seat_launcher
            and abs(ang - self._seat_ang) < 2.0
            and abs(pull - self._seat_pull) < 0.04
        )
        self._ensure_level_fresh()
        body = self._fresh_body(tb, seat=False)
        # One-motion release: the launch starts from the exact same stateless soft-body seat shape
        # that step_seat() drew while aiming (zero swap, 0.000 m / 0.000 deg hand-off, bit-repeatable).
        self._seat_launcher = launcher
        self._seat_ang = ang
        self._seat_pull = pull
        self._seat_apply(body, tb._asset, launcher, ang, pull)
        pos = body.pos.astype(np.float64)
        com = self._w_com @ pos
        L = self.stroke_m(launcher, pull)
        d2 = np.array([u[0], u[1]])
        pushed = self._pushed[launcher]
        proj = pos[pushed, 0] * d2[0] + pos[pushed, 1] * d2[1]
        self._piston = {
            "d": d2,
            "L": float(L),
            "a0": float(speed * speed / max(1e-6, L)),
            "launcher": launcher,
            "s0": float(proj.min()),
            "s": 0.0,
            "v": 0.0,
            "v_end": float(speed),
            "t": 0.0,
            "t_max": 1.6 * float(L) / max(0.5, float(speed)) + FOLLOW_MAX_S,
            "done": False,
        }
        body.dazed_timer = max(body.dazed_timer, 0.4)
        tb._last_external_action_time = tb._last_sim_time
        tb._discontinuity_next = not same_aim
        self._start_run(com, np.zeros(3), float(tb._last_sim_time), launcher)
        assert self.run is not None
        self.run.pull = pull
        self.run.angle_deg = ang
        self.run.launch_mps = speed
        soft = args.get("soft", 1.0)
        if isinstance(soft, (int, float)) and not isinstance(soft, bool) and math.isfinite(soft):
            self.run.soft = max(1.0, min(SOFT_MAX, float(soft)))
        self.hurt_log.set_launch_speed(speed)
        if bool(args.get("hold", False)) and self.pose_ok("spread"):
            self.hold = True
        return (
            True,
            None,
            {
                "launched": True,
                "speed_mps": round(speed, 2),
                "angle_deg": round(ang, 1),
                "launcher": launcher,
                "stroke_m": round(L, 3),
                "seat_com": [round(float(com[0]), 4), round(float(com[1]), 4)],
            },
            False,
        )

    # ------------------------------------------------------------------
    # Runs with picks: the commands (docs/PROTOCOL.md section 10.11)
    # ------------------------------------------------------------------

    def _run_command(self, tb: Any, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """range_run: op "start" (a new run), "pick" (id: a power of the offer), "quit" (end the run
        now: it pays what it cleared), "close" (back to the Range after the summary), "restore"
        (meta: the saved meta of the browser)."""
        op = args.get("op")
        rm = self.runmode
        if op in ("tpick", "ttoggle"):
            return tpk.command(self, tb, args)  # his track's picks (server/track_picks.py)
        if op == "restore":
            ok = rm.restore(args.get("meta"))
            self.scene_dirty = True
            return True, None, {"restored": ok, "meta": rm.meta_json()}, False
        if not self.on or self.phase == "flight":
            return False, "run", {}, False
        if op == "start":
            if rm.state in ("play", "pick"):
                return False, "run", {}, False
            if not rm.active:
                self._pre_run = (int(self.level_idx), str(self.course), str(self.launcher))
            seed = args.get("seed")
            rm.begin(int(seed) if isinstance(seed, int) and not isinstance(seed, bool) else rm.runs * 7919 + 17)
            self._set_fx(tb)
            disc = self._run_goto(tb)
            return True, None, {"runmode": rm.to_json()}, disc
        if op == "test":
            # The test hook (as range_kit): a run with this chain and these powers, at its first challenge
            chain = [k for k in args.get("chain", []) if isinstance(k, str) and k in rrun.CHALLENGE]
            powers = [k for k in args.get("powers", []) if isinstance(k, str) and k in rpw.POWER]
            if not chain:
                return False, "run", {}, False
            if not rm.active:
                self._pre_run = (int(self.level_idx), str(self.course), str(self.launcher))
            rm.begin(rm.runs * 7919 + 17)
            rm.chain, rm.powers, rm.offer, rm.offer_start, rm.state = chain, powers, [], False, "play"
            rm.fx = rpw.fx_of(powers)
            self._set_fx(tb)
            disc = self._run_goto(tb)
            return True, None, {"runmode": rm.to_json()}, disc
        if op == "pick":
            if not rm.pick(args.get("id")):
                return False, "run", {}, False
            self._set_fx(tb)
            disc = self._run_goto(tb)
            return True, None, {"runmode": rm.to_json()}, disc
        if op == "quit":
            if rm.state not in ("play", "pick"):
                return False, "run", {}, False
            rm.quit()
            pay = self._run_pay()
            self.scene_dirty = True
            return True, None, {"runmode": rm.to_json(), "pay": pay}, False
        if op == "close":
            if not rm.active:
                return True, None, {}, False
            disc = self._run_close(tb, back=True)
            return True, None, {"runmode": rm.to_json()}, disc
        return False, "run", {}, False

    def _run_goto(self, tb: Any) -> bool:
        """Open the run's challenge now: its stage or course, the kit that the run lends there, and a
        fresh Boop at its launcher. With no challenge (the start pick) the stage stays."""
        ch = self.runmode.challenge()
        if ch is None or self.runmode.state != "play":
            self.scene_dirty = True
            return False
        self.course = str(ch["course"] or "")
        if not self.course:
            self.level_idx = int(ch["level"])
        self.free_kit = False
        self._glide_hook = None
        self._crew_hook = None
        self.kit_levels.clear()
        self.runmode.dmg = rp.RangeProgress()
        self.sync_kit()
        if ch.get("launcher") in self.launchers():
            self.launcher = str(ch["launcher"])
        self.run = None
        self.phase = "room"
        self.hold = False
        self.limp = False
        self._piston = None
        self._build_level()
        self._warm_hurt()
        self.scene_dirty = True
        return True

    def _run_pay(self) -> dict[str, Any] | None:
        """The pay of a run that ended: into the wallet, as the wallet's pay block (the card's motes)."""
        cents = int(self.runmode.pay_cents)
        if cents <= 0:
            self.wallet.last = None
            return None
        self.wallet._credit(cents)
        self.wallet.last = {
            "run": self.wallet.progress.runs,
            "lines": self.runmode.pay_lines(),
            "total_cents": cents,
            "walls_before": self.wallet.walls,
            "money_cents": self.wallet.cents,
        }
        return self.wallet.last

    def _run_close(self, tb: Any, back: bool) -> bool:
        """The run is over: his own kit, his own body and (``back``) the stage that he left for it."""
        if self.runmode.state in ("play", "pick"):
            self.runmode.quit()
            self._run_pay()
        self.runmode.close()
        self._set_fx(tb)
        self._glide_hook = None
        self.kit_levels.clear()
        self.runmode.dmg = rp.RangeProgress()
        pre = self._pre_run
        self._pre_run = None
        if back and pre is not None:
            lv, course, launcher = pre
            self.course = course if (course == "" or self.course_open(course)) else ""
            self.level_idx = int(max(0, min(self.levels_open() - 1, lv)))
            self.free_kit = bool(rf.LONG_COURSES.get(self.course, {}).get("free_kit")) if self.course else False
            self.sync_kit()
            if launcher in self.launchers():
                self.launcher = launcher
        else:
            self.sync_kit()
        if self.on:
            self.run = None
            self.phase = "room"
            self.hold = False
            self._build_level()
        self.scene_dirty = True
        return bool(self.on)

    def command(self, tb: Any, cmd: str, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """Returns (ok, error, result, discontinuity). The caller marks the scene dirty."""
        if cmd == "range":
            on = bool(args.get("on", False))
            if on and not self.on:
                self.on = True
                self.phase = "room"
                self.hold = False
                self.run = None
                self.body_toys.clear()  # the room's balloons and rocket stay in the room
                self._build_level()
                self.scene_dirty = True
                return True, None, {"on": True}, True
            if (not on) and self.on:
                if self.runmode.active:
                    self._run_close(tb, back=False)  # leaving the Range ends a run (it pays what it cleared)
                self.on = False
                self.phase = "off"
                self.hold = False
                self.run = None
                self.body_toys.clear()
                self.spread = 0.0
                self.tuck = 0.0
                self.limp = False
                self._piston = None
                self.slabs.reset()
                self._built_level_key = None
                if self.free_kit:
                    self.course = ""
                    self.free_kit = False
                    self._glide_hook = None
                    self._crew_hook = None
                    self.kit_levels.clear()
                    self.sync_kit()
                return True, None, {"on": False}, True
            self.scene_dirty = True
            return True, None, {"on": self.on}, False
        if cmd == "range_kit":
            # Test hook & free-course loadout picker: kit by tier + optional glide (0..2) and open
            for k in rp.KIT:
                v = args.get(k)
                if v is None:
                    continue
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
                    return False, "range", {}, False
                if k == "glide":
                    continue  # below: the hook's wings
                lv = int(max(0, min(rp.kit_top(k), round(float(v)))))
                self.kit_levels[k] = lv
                self.kit[rp.KIT[k]["boost"]] = rp.kit_value(k, lv)
            # The test kit has each pose, unless the command names the pose's row (0: not owned)
            for k in rp.POSES:
                if args.get(k) is None:
                    self.kit[rp.KIT[k]["boost"]] = 1.0
            cr = args.get("crew")
            if isinstance(cr, int) and not isinstance(cr, bool):
                self._crew_hook = int(max(0, min(len(rfar.CREW_AT_KM), cr)))
                self.far.crew = self._crew_hook
            gl = args.get("glide")
            if gl is not None:
                if not isinstance(gl, (int, float)) or isinstance(gl, bool) or not math.isfinite(float(gl)):
                    return False, "range", {}, False
                self._glide_hook = int(max(0, min(len(rf.GLIDE_TIERS) - 1, round(float(gl)))))
                self._sync_glide()
            op = args.get("open")
            if isinstance(op, int) and not isinstance(op, bool):
                self.kit["range_open"] = float(max(1, min(rl.level_count(), op)))
                self.test_open = True
            if isinstance(args.get("carry"), bool):
                # A test hook: False makes each try start on whole barriers (the stage proofs)
                self.carry_on = bool(args["carry"])
                self._apply_damage()
            if self.launcher not in self.launchers():
                self.launcher = "sling"
            self._seat_applied_key = None
            if self.is_seated_idle() and tb._bodies and tb._asset is not None:
                self.step_seat(tb, tb._bodies[0], tb._asset)
            self.scene_dirty = True
            return True, None, {"kit": self.kit_json()}, False
        if cmd in ("range_buy", "range_equip"):
            if cmd == "range_buy":
                ok, err, res = self.wallet.buy(args.get("key"))
            else:
                ok, err, res = self.wallet.equip(args.get("key"), args.get("level"))
            if not ok:
                return False, err or "range", res, False
            self.sync_kit()
            self._seat_applied_key = None
            if self.on and self.phase != "flight" and self.level_row().get("endless") and mc.Machine.is_shop_key(args.get("key")):
                self._build_track_wreck()  # a bigger breakable stands at once
                self.scene_dirty = True
            if self.is_seated_idle() and tb._bodies and tb._asset is not None:
                self.step_seat(tb, tb._bodies[0], tb._asset)
            return True, None, res, False
        if not self.on and cmd not in ("range_restore", "range_place", "range_remove", "range_clear", "range_level", "toy_pack", "toy_fire", "range_act", "range_run", "range_burn"):
            return False, "range", {}, False
        if cmd == "range_aim":
            if self.phase != "room" or not tb._bodies:
                return True, None, {"ignored": True}, False
            launcher = str(args.get("launcher", self.launcher))
            if launcher not in LAUNCHERS or self.power_mps(launcher) <= 0.0:
                return False, "range", {}, False
            ang_in = args.get("angle_deg")
            d_in = args.get("dir")
            if isinstance(ang_in, (int, float)) and not isinstance(ang_in, bool):
                ang = float(ang_in)
            elif (
                isinstance(d_in, list)
                and len(d_in) == 2
                and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in d_in)
            ):
                ang = math.degrees(math.atan2(float(d_in[1]), float(d_in[0])))
            else:
                ang = float(self._seat_ang if launcher == self._seat_launcher else REST_DEG[launcher])
            pull_in = args.get("pull", 0.0)
            if not isinstance(pull_in, (int, float)) or isinstance(pull_in, bool):
                return False, "range", {}, False
            pull = float(pull_in)
            if not (math.isfinite(ang) and math.isfinite(pull)):
                return False, "range", {}, False
            lo, hi = LAUNCH_ANGLE_DEG[launcher]
            ang = max(lo, min(hi, ang))
            pull = max(0.0, min(1.0, pull))
            switched = launcher != self.launcher
            self.launcher = launcher
            self._seat_launcher = launcher
            self._seat_ang = ang
            self._seat_pull = pull
            if tb._asset is not None:
                key = self._seat_cache_key(tb._bodies[0], launcher, ang, pull)
                if key != self._seat_applied_key:
                    self._seat_apply(tb._bodies[0], tb._asset, launcher, ang, pull)
            if switched:
                self.scene_dirty = True
            return (
                True,
                None,
                {"launcher": launcher, "angle_deg": round(ang, 3), "pull": round(pull, 5)},
                False,
            )
        if cmd == "range_tense":
            # TENSE, the Far Field's third body move (server/range_far.py): hold to go stiff and springy
            on = bool(args.get("on", False)) and self.far.on and self.phase == "flight" and not self.limp and self.pose_ok("ball")
            self.far.set_tense(on)
            return True, None, {"tense": on}, False
        if cmd == "range_hold":
            self.hold = bool(args.get("on", False)) and self.phase == "flight" and not self.limp and self.pose_ok("spread")
            return True, None, {"hold": self.hold}, False
        if cmd == "range_pitch":
            # The pitch keys (server/range_pilot.py): -1 nose down, 0 none, +1 nose up. They tip a spread Boop
            v = args.get("v", 0.0)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return False, "range", {}, False
            self.pilot.set_pitch(float(v) if self.pose_ok("spread") else 0.0)
            return True, None, {"pitch": self.pilot.pitch_in}, False
        if cmd == "range_burn":
            # The burn key: the rocket on his back burns while it is down (server/range_pilot.py)
            on = bool(args.get("on", False))
            self.pilot.burn_on = on
            if not self.on:
                self.body_toys.hold(on)  # the play room: the rocket on his back burns at once
                self.scene_dirty = True
                tb._scene_dirty = True
            return True, None, {"burn": on, "fuel_s": round(self.body_toys.burn, 3)}, False
        if cmd == "range_act":
            # An act of the body (server/range_acts.py): curl or brace while its key is down. A key
            # that is down through the launch holds: the pose comes when he leaves the launcher.
            name = str(args.get("act", ""))
            if not self.acts.set(name, bool(args.get("on", False)) and self.pose_ok(ACT_POSE.get(name, ""))):
                return False, "no such act", {}, False
            return True, None, {"act": name, "on": self.acts.want[name]}, False
        if cmd == "range_launch":
            return self._launch(tb, args)
        if cmd == "range_run":
            return self._run_command(tb, args)
        if cmd == "range_level":
            lv = args.get("level")
            course = args.get("course")
            launcher = args.get("launcher")
            if self.runmode.active and (lv is not None or course is not None):
                return False, "run", {}, False  # a run chooses its own stages (range_run)
            if course is not None:
                if not isinstance(course, str) or (course != "" and course not in rf.LONG_COURSES):
                    return False, "range", {}, False
                if course and not self.course_open(course):
                    return False, "range", {"locked": course}, False  # its stages are not cleared yet
                was_free = self.free_kit
                self.course = course
                if course:
                    crow = rf.LONG_COURSES[course]
                    self.free_kit = bool(crow.get("free_kit"))
                    if was_free:  # the kit of the course before was lent: his own kit comes back first
                        self._glide_hook = None
                        self.kit_levels.clear()
                        self.sync_kit()
                    self._lend_kit()  # a course with a free loadout: a stage that teaches a pose
                    if launcher is None and crow.get("default_launcher") in self.launchers():
                        self.launcher = str(crow["default_launcher"])
                elif was_free:
                    self.free_kit = False
                    self._glide_hook = None
                    self._crew_hook = None
                    self.kit_levels.clear()
                    self.sync_kit()
                self._sync_glide()
                if launcher is not None:
                    if launcher not in self.launchers():
                        return False, "range", {}, False
                    self.launcher = str(launcher)
                self.run = None
                self.phase = "room" if self.on else "off"
                self.hold = False
                self._build_level()
                self._warm_hurt()
                self.scene_dirty = True
                return True, None, {"level": self.level_idx, "course": self.course, "launcher": self.launcher}, self.on
            if launcher is not None:
                if launcher not in self.launchers():
                    return False, "range", {}, False
                self.launcher = str(launcher)
            if lv is None:
                self._seat_launcher = self.launcher
                self._seat_ang = float(REST_DEG[self.launcher])
                self._seat_pull = 0.0
                self._seat_applied_key = None
                if self.is_seated_idle() and tb._bodies and tb._asset is not None:
                    self._seat_apply(tb._bodies[0], tb._asset, self._seat_launcher, self._seat_ang, 0.0)
                self.scene_dirty = True
                return True, None, {"level": self.level_idx, "course": self.course, "launcher": self.launcher}, False
            if not isinstance(lv, int) or isinstance(lv, bool) or not 0 <= lv < self.levels_open():
                return False, "range", {}, False
            if self.free_kit:
                self.course = ""
                self.free_kit = False
                self._glide_hook = None
                self._crew_hook = None
                self.kit_levels.clear()
                self.sync_kit()
            else:
                self.course = ""
            self._sync_glide()
            self.level_idx = lv
            self.run = None
            self.phase = "room" if self.on else "off"
            self.hold = False
            self._build_level()
            self._warm_hurt()
            self.scene_dirty = True
            return True, None, {"level": lv, "course": "", "launcher": self.launcher}, self.on
        if cmd == "range_end":
            if self.phase == "flight" and self.run is not None:
                body = tb._bodies[0]
                self._finish_run("tap", self._w_com @ body.pos.astype(np.float64), self._w_com @ body.vel.astype(np.float64))
                return True, None, {"ended": True}, False
            return True, None, {"ended": False}, False
        if cmd == "range_again":
            nxt = bool(args.get("next", False)) and not self.runmode.active
            if self.runmode.active and self.runmode.state != "play":
                return False, "run", {}, False  # between challenges the run waits for the pick
            if self.runmode.active and self.phase == "flight" and self.run is not None:
                # In a run, Again in flight ends the launch: it is a try, and it is judged (no free retry)
                body = tb._bodies[0]
                self._finish_run("tap", self._w_com @ body.pos.astype(np.float64), self._w_com @ body.vel.astype(np.float64))
                return True, None, {"ended": True}, False
            if nxt and not self.course and self.level_idx + 1 < self.levels_open():
                self.level_idx += 1
            self.run = None
            self.phase = "room"
            self.hold = False
            self.spread = 0.0
            self.tuck = 0.0
            self.limp = False
            self._piston = None
            self.slabs.reset()
            self._ensure_level_fresh()
            self.scene_dirty = True
            return True, None, {"phase": "room", "level": self.level_idx}, True
        if cmd in tbx.TOY_COMMANDS:
            return self._toy_command(tb, cmd, args)
        if cmd in mc.MACHINE_COMMANDS:
            return self._machine_command(cmd, args)
        if cmd == "range_place":
            kind = str(args.get("kind", ""))
            x = args.get("x")
            z = args.get("z", 0.0)
            if not isinstance(x, (int, float)) or isinstance(x, bool) or not isinstance(z, (int, float)):
                return False, "range", {}, False
            o = self._place(kind, float(x), float(z))
            if o is None:
                return False, "range", {}, False
            self.scene_dirty = True
            return True, None, {"object": o.to_json()}, False
        if cmd == "range_remove":
            oid = args.get("id")
            if not isinstance(oid, int) or isinstance(oid, bool) or oid not in self.objects or oid < 0:
                return False, "range", {}, False
            del self.objects[oid]
            self.scene_dirty = True
            return True, None, {"removed": oid}, False
        if cmd == "range_clear":
            self.objects = {k: o for k, o in self.objects.items() if o.oid < 0}
            self.scene_dirty = True
            return True, None, {}, False
        if cmd == "range_restore":
            best = args.get("best", {})
            goals = args.get("best_goal", {})
            if not isinstance(best, dict) or not isinstance(goals, dict):
                return False, "range", {}, False
            applied = False
            if "wallet" in args:  # the saved wallet (server/range_wallet.py), once per server session
                applied = self.wallet.restore(args.get("wallet"))
                if applied:
                    self.sync_kit()  # (a lent kit stays: sync_kit lends it again)
                if applied:
                    self._sync_toys()  # the toys also on a course with a lent kit (the Field)
                if applied and self.phase in ("room", "off"):
                    self._apply_damage()  # the saved cracks, before the first launch
            fb = args.get("field_best_m")
            if isinstance(fb, (int, float)) and not isinstance(fb, bool) and math.isfinite(float(fb)) and float(fb) >= 0:
                self.field_best_m = max(self.field_best_m, float(fb))
            for k in MEASURES:
                v = best.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and v >= 0:
                    self.best[k] = max(self.best.get(k, 0.0), float(v))
            keys = {row["key"] for row in rl.LEVELS}
            for k, v in goals.items():
                if str(k).split("/")[0] in keys and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and v >= 0:
                    self.best_goal[k] = max(self.best_goal.get(k, 0.0), float(v))
            self.scene_dirty = True
            return True, None, {"restored": True, "wallet": applied, "money_cents": self.wallet.cents}, False
        return False, "unknown", {}, False


def _rotvec(R: np.ndarray) -> np.ndarray:
    """Rotation vector (axis times angle, radians) of a 3x3 rotation matrix."""
    c = max(-1.0, min(1.0, (float(np.trace(R)) - 1.0) * 0.5))
    ang = math.acos(c)
    v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    if ang < 1e-6:
        return 0.5 * v
    if math.pi - ang < 1e-3:
        # Near 180 degrees: axis from the largest diagonal entry
        i = int(np.argmax(np.diag(R)))
        axis = np.zeros(3)
        axis[i] = math.sqrt(max(0.0, (R[i, i] + 1.0) * 0.5))
        j, k = (i + 1) % 3, (i + 2) % 3
        if axis[i] > 1e-6:
            axis[j] = R[i, j] / (2.0 * axis[i])
            axis[k] = R[i, k] / (2.0 * axis[i])
        n = float(np.linalg.norm(axis))
        return axis / max(1e-9, n) * ang
    return v * (ang / (2.0 * math.sin(ang)))
