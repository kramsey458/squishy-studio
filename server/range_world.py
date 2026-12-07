"""The Range: the room's right wall opens onto a long flat range (docs/GAME.md, "The Range").

This module holds everything of the Range that is not the stand-in solver
itself. ``server/toy_backend.py`` calls it through a few small hooks:

- ``tick_begin`` / ``tick_end``: once per tick, before and after the substeps
  (air forces of the tick, flight pose levels, steering, the run and its
  measures).
- ``apply_air``: once per substep, adds the tick's air force and steering
  couple to the vertex velocities.
- ``flight_pose``: once per substep, adds the spread or tuck pose to the
  cluster goals (zero net force, bounded power, like the body reflexes).
- ``room_plane_hits`` / ``prop_plane_active`` / ``contact_box``: the open
  right wall (the ceiling and the side walls exist only over the room).
- ``object_contacts``: the bouncer pads that the player places.
- ``substep_split``: a fast body near a surface steps in smaller substeps.
- ``command`` / ``scene`` / ``hello``: the wire (docs/PROTOCOL.md section 10).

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
    is never pushed in alone. Drag is the part of the total force against the
    motion, lift the part across it.

    rho   = 1.225 kg/m^3  (ISA sea level, 15 C)
    C_max = 1.17          (square flat plate normal to the flow, Hoerner,
                           Fluid-Dynamic Drag, 1965)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .backend import CommandOutcome
from . import range_progress as rp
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
SPLIT_STEP_M = 0.03  # a fast body near a surface moves at most this far per substep
SPLIT_FROM_MPS = 21.0  # below this speed (15 m/s x 1.4, the old vertex clamp) nothing changes
SPLIT_MAX = 8

# Steering of a spread Boop (a flying squirrel's reflex): a couple from the air, bounded by
# q * S * c * Cm_max. Boop steers with its spread limbs; the panels above give the forces.
STEER_AREA_M2 = 0.12  # Boop's spread planform
STEER_CHORD_M = 0.40  # Boop's length head to feet
STEER_CM_MAX = 0.15  # control moment coefficient (order of an elevator's authority)
STEER_OMEGA = 9.0  # rad/s, natural frequency of the righting reflex (critically damped, settles in about 0.4 s)
GLIDE_PITCH_DEG = 20.0  # nose up from the horizontal that the reflex holds (measured, see the worklog)
STEER_MIN_SPEED = 3.0  # m/s

# The glide membrane of a spread Boop: skin between the arms and the legs, like a flying squirrel's
# patagium or a wing suit. Boop's wing loading with it (56.5 N on 0.18 m^2, about 310 N/m^2) is that of a
# wing-suit pilot, so it glides at about 25 m/s. Lift is square to the flight path (no work in still
# air); the membrane's own drag is lift / GLIDE_LD (always against the motion).
# Boop trims the membrane to its best angle to the flight path (as gliding animals do), so C_L is
# fixed while the belly faces down; on its back or side the membrane gives no lift.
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

# The run
# The run ends when Boop is slow on the ground: no long roll to a stop (the stop of a run to the
# next launch is 3 s or less). A roll at this speed adds well under a meter.
REST_SPEED_MPS = 1.5
REST_HOLD_S = 0.25
REST_LOW_M = 0.30  # a centre this low is on the floor in any pose (Boop stands at 0.21)
RUN_MAX_S = 60.0
# A stall ends a run too: no new distance for STALL_S while slower than STALL_SPEED_MPS on the ground
# (a bouncy lane can keep Boop moving in place), or no new distance for STALL_WALL_S after a wall hit
# at any speed (a standing wall throws Boop back; the run is over)
STALL_S = 2.5
STALL_GAIN_M = 0.5
STALL_SPEED_MPS = 3.0
STALL_WALL_S = 1.0
BOUNCE_MIN_AIR_S = 0.15
BOUNCE_MIN_SPEED_MPS = 1.0
MEASURES = (
    "distance_m", "max_height_m", "top_speed_mps", "air_time_s", "bounces", "peak_force_n",
    "skips", "glide_s", "wall_dive_mps", "puffs",
)

# Objects that the player places on the range
MAX_OBJECTS = 16
OBJECT_MIN_GAP_M = 1.0  # from the open wall
OBJECT_MAX_X_M = 2000.0  # from the open wall
FAN = {
    "kind": "fan",
    "radius": 2.0,  # m, the column of rising air
    "height": 14.0,  # m
    "w0": 55.0,  # m/s at the vent, like a vertical wind tunnel that people fly in (50-80 m/s).
    # A belly-down spread Boop (about 0.074 m2) balances its 56.5 N where the air is about 41 m/s
    # (3.6 m up); a tucked ball (about 0.035 m2) needs about 57 m/s and falls through.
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

# The kit (docs/GAME.md §11.3): the economy sets it with set_boosts, in real units (server/range_progress.py
# KIT). The command `range_levels` sets it by level for tests (docs/PROTOCOL.md section 10.3).
# Launch: a slingshot band. A linear band that pulls with F at its full stretch L stores F * L / 2 and
# gives it to Boop: v = sqrt(F * L / m). A better Sling is a longer band: the full stretch grows from
# PULL_LENGTH_M (the first Sling) to PULL_LENGTH_MAX_M (the top Sling), so the player pulls Boop
# farther back on the screen (client/src/range_mode.js scales the pull by it).
PULL_LENGTH_M = 0.5
PULL_LENGTH_MAX_M = 1.0
LAUNCH_V1_MPS = float(rp.KIT["sling"]["tiers"][0][0])
LAUNCH_VTOP_MPS = float(rp.KIT["sling"]["tiers"][-1][0])
# The release: the band pushes Boop's back, so the back leaves faster than the front. The body squashes
# along the launch line, then springs out into a stretch in the first part of the flight. The centre
# of mass leaves at exactly the launch speed. The front-to-back speed difference is this share of the
# launch speed, up to LAUNCH_SQUASH_MAX_MPS.
LAUNCH_SQUASH_SHARE = 0.15
LAUNCH_SQUASH_MAX_MPS = 2.5
LAUNCH_ANGLE_MIN_DEG = 5.0
LAUNCH_ANGLE_MAX_DEG = 80.0
PULL_MIN = 0.08  # a shorter pull is no launch
# Skin: a bigger skin is also a better-made one: the membrane's lift to drag grows with its area.
GLIDE_LD_PER_M2 = 12.5
# Bounce: a sprung lane surface (like a sprung gym floor). The lane gives back this share of the speed
# that Boop's own material loses at a hit, and its friction drops by the same share (longer skips).
BOUNCE_SHARE_MAX = 0.8
VOID_RUN_M = 2.0  # a run shorter than this is no run: no card, no best, Boop goes back at once

RANGE_EV_START = 1
RANGE_EV_END = 2
RANGE_EV_BOUNCE = 3
RANGE_EV_VOID = 4  # a run under VOID_RUN_M: Boop goes back
RANGE_EV_WALL = 5  # a wall hit ended or a wall broke: vec = [wall number, broke 0/1, peak force N]
RANGE_EV_PUFF = 6  # a puff: magnitude = the speed it added, vec = [puffs left, 0, 0]

RANGE_COMMANDS = frozenset({
    "range",
    "range_hold",
    "range_again",
    "range_end",
    "range_place",
    "range_remove",
    "range_clear",
    "range_restore",
    "range_launch",
    "range_levels",
    "range_puff",
})

# The boosts of the kit that set_boosts gives to the Range (server/range_progress.py)
RANGE_BOOSTS = (*(row["boost"] for row in rp.KIT.values()), "range_walls", "range_fill_mass")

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

    def to_json(self) -> dict[str, Any]:
        return {"id": self.oid, "kind": self.kind, "x": round(self.x, 3), "z": round(self.z, 3)}


@dataclass(slots=True)
class RunState:
    run_id: int
    t_start: float
    start_x: float
    distance_m: float = 0.0
    max_height_m: float = 0.0
    top_speed_mps: float = 0.0
    air_time_s: float = 0.0
    bounces: int = 0
    peak_force_n: float = 0.0
    airborne_s: float = 0.0
    rest_s: float = 0.0
    time_s: float = 0.0
    end: str = ""
    final_x: float = 0.0
    skips: int = 0
    glide_s: float = 0.0
    puffs: int = 0
    wall_dive_mps: float = 0.0
    wall_hits: dict[int, float] = field(default_factory=dict)  # wall index -> peak force of this run (N)
    wall_broke: set[int] = field(default_factory=set)
    prog_m: float = 0.0  # the distance at the last progress (stall rule)
    stall_s: float = 0.0
    takeoff_vx: float = 0.0  # forward speed at the last take-off from the ground
    skip_air_s: float = -1.0  # air time since that take-off (-1: no take-off to judge)

    def measures(self) -> dict[str, float]:
        return {
            "distance_m": round(self.distance_m, 3),
            "max_height_m": round(self.max_height_m, 3),
            "top_speed_mps": round(self.top_speed_mps, 3),
            "air_time_s": round(self.air_time_s, 3),
            "bounces": int(self.bounces),
            "peak_force_n": round(self.peak_force_n, 1),
            "skips": int(self.skips),
            "glide_s": round(self.glide_s, 3),
            "wall_dive_mps": round(self.wall_dive_mps, 3),
            "puffs": int(self.puffs),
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
    glide_force: np.ndarray = field(default_factory=lambda: np.zeros(3))  # N, the membrane's lift and drag (not in `force`)
    u: np.ndarray = field(default_factory=lambda: np.array([1.0, 0.0, 0.0]))  # flow direction (body vs air)


class RangeWorld:
    """State of the Range for one backend. All methods run on the simulation thread."""

    def __init__(self, room_min: np.ndarray, room_max: np.ndarray) -> None:
        self.room_min = np.asarray(room_min, dtype=np.float32).copy()
        self.room_max = np.asarray(room_max, dtype=np.float32).copy()
        self.open_x = float(self.room_max[0])
        self.on = False
        self.objects: dict[int, RangeObject] = {}
        self._next_oid = 1
        self.hold = False
        self.spread = 0.0
        self.tuck = 0.0
        self.phase = "off"  # off | room | flight | tally
        self.run: RunState | None = None
        self.last_run: dict[str, Any] | None = None
        self.best: dict[str, float] = {}
        self.runs_done = 0
        self.levels: dict[str, int] = {k: 0 for k in rp.KIT}  # the test levels (range_levels)
        self.kit: dict[str, float] = rp.boosts({}, 0, "air")  # the kit in real units (set_boosts)
        self.walls_broken = 0  # walls broken in order (a wall stops Boop until it breaks)
        self.puffs_left = 0
        self._wall_imp = [0.0] * len(rp.WALLS)  # impulse into each wall this tick (N s)
        self._wall_in = [False] * len(rp.WALLS)  # a vertex inside the wall's face this tick
        self._wall_touch = [False] * len(rp.WALLS)
        self._wall_vin = [0.0] * len(rp.WALLS)  # forward speed when the contact began
        self._wall_j = [0.0] * len(rp.WALLS)  # impulse of the hit in progress, in its window (N s)
        self._wall_age = [0.0] * len(rp.WALLS)  # time since the hit in progress began (s)
        self._wall_peak = [0.0] * len(rp.WALLS)  # force of the hit in progress (N)
        self._vcom_prev = np.zeros(3, dtype=np.float64)
        self._record: dict[str, Any] | None = None  # the run record for the economy (take_run_record)
        self._void_reset = False
        self._mass_kg = 5.76  # Boop's mass; set from the asset
        self._w_com: np.ndarray | None = None
        self._next_run_id = 1
        self.scene_dirty = False
        self.events: list[Any] = []
        self.air = AirReport()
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
        self._air_tick = 0
        self._air_fresh = False
        self._wm_rows: dict[int, np.ndarray] = {}

    # ------------------------------------------------------------------
    # Asset
    # ------------------------------------------------------------------

    def bind_asset(self, asset: Any) -> None:
        if self._asset is asset:
            return
        self._asset = asset
        tris = np.asarray(asset.surf_tris, dtype=np.int64)
        self._t0 = tris[:, 0]
        self._t1 = tris[:, 1]
        self._t2 = tris[:, 2]
        self._tri_flat = tris.reshape(-1)
        self._tris = tris
        self._idx9 = (tris[:, :, None] * 3 + np.arange(3)[None, None, :]).reshape(-1)
        # Scatter of the triangle forces to the vertices: one bincount over (vertex, axis) slots
        self._scatter_idx = (tris.reshape(-1)[:, None] * 3 + np.arange(3)[None, :]).reshape(-1)
        self._n_surf = int(len(asset.surf_vert_ids))
        self._surf_ids = np.asarray(asset.surf_vert_ids, dtype=np.int64)
        # The air acts through the material: the force on a face goes to the shape-matching
        # clusters that the face belongs to (membership w, a partition of 1 at each vertex) and is
        # spread over each cluster's mass. A face moves with the velocity of its clusters. So the
        # skin is not pushed in by itself (a light skin vertex would cave in), and the air stays
        # exactly dissipative: its power is sum_t F_t . v_t over the same face velocities.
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
        self._mass_kg = float(np.sum(np.asarray(asset.vert_mass, dtype=np.float64)))
        self._w_com32 = np.ascontiguousarray(asset.Wm_norm_T[asset.n_part_clusters], dtype=np.float32)
        # Mass of the vertex goals that follow each cluster goal centre (per preset). A pose offset
        # dc gives the net force k * (colw @ dc); colw is not the cluster mass (the goals blend clusters
        # and the global cluster), so the pose cancels colw @ dc, not cluster_mass @ dc.
        m = np.asarray(asset.vert_mass, dtype=np.float64)
        n_p = asset.n_part_clusters
        self._colw = {
            int(pid): (m @ np.asarray(W, dtype=np.float64)[:, :n_p]).astype(np.float32)
            for pid, W in asset.W_fused_presets.items()
        }
        # (P, n) rows m_i * W[i, k]: J = rows @ vel is the momentum that follows each cluster goal,
        # and k * sum(dc * J) is the exact power of the pose forces (the muscle power).
        self._wm_rows = {
            int(pid): np.ascontiguousarray((np.asarray(W, dtype=np.float64)[:, :n_p] * m[:, None]).T, dtype=np.float32)
            for pid, W in asset.W_fused_presets.items()
        }

    # ------------------------------------------------------------------
    # Geometry of the open room
    # ------------------------------------------------------------------

    @property
    def open(self) -> bool:
        return self.on

    # ------------------------------------------------------------------
    # Upgrade levels in real units
    # ------------------------------------------------------------------

    def launch_speed_max(self) -> float:
        """Exit speed (m/s) of a full pull with the Sling of the kit."""
        return max(1.0, min(BODY_SPEED_MAX_MPS, float(self.kit["range_sling_mps"])))

    def pull_length_m(self) -> float:
        """The band's full stretch with the Sling of the kit (longer with a better Sling)."""
        span = max(1e-6, LAUNCH_VTOP_MPS - LAUNCH_V1_MPS)
        k = max(0.0, min(1.0, (self.launch_speed_max() - LAUNCH_V1_MPS) / span))
        return PULL_LENGTH_M + (PULL_LENGTH_MAX_M - PULL_LENGTH_M) * k

    def band_force_n(self, mass_kg: float) -> float:
        """The band's pull at full stretch that gives that exit speed: F = m v^2 / L."""
        v = self.launch_speed_max()
        return mass_kg * self.fill_mass() * v * v / self.pull_length_m()

    def glide_area_m2(self) -> float:
        return float(self.kit["range_skin_m2"])

    def glide_ld(self) -> float:
        return GLIDE_LD + GLIDE_LD_PER_M2 * max(0.0, self.glide_area_m2() - GLIDE_AREA_M2)

    def lane_spring_share(self) -> float:
        return float(self.kit["range_bounce"])

    def fill_mass(self) -> float:
        """Boop's mass over its own (1 with air, 1.6 with water)."""
        return float(self.kit["range_fill_mass"])

    def set_kit(self, boosts: dict[str, float]) -> None:
        """The economy's kit in real units, clamped to the stand-in's limits."""
        lim = {
            "range_sling_mps": (1.0, BODY_SPEED_MAX_MPS),
            "range_skin_m2": (0.05, 1.0),
            "range_bounce": (0.0, BOUNCE_SHARE_MAX),
            "range_puffs": (0.0, 8.0),
            "range_puff_mps": (0.0, 20.0),
            "range_walls": (0.0, float(len(rp.WALLS))),
            "range_fill_mass": (0.5, 3.0),
        }
        for k, (lo, hi) in lim.items():
            v = boosts.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                self.kit[k] = max(lo, min(hi, float(v)))
        walls = int(self.kit["range_walls"])
        # A wall that broke in this flight stays broken until the economy has the run
        self.walls_broken = max(self.walls_broken, walls) if self.phase == "flight" else walls
        self.scene_dirty = True

    def surface_params(self, restitution: float, friction: float, com_x: float) -> tuple[float, float]:
        """Restitution and friction of the room planes for a body whose centre is at com_x.

        On the lane (past the open wall) a sprung surface gives back part of the speed that the
        material loses, and slides better. In the room, and at bounce level 1, nothing changes.
        """
        s = self.lane_spring_share()
        if not self.on or s <= 0.0 or com_x <= self.open_x:
            return restitution, friction
        return restitution + (1.0 - restitution) * s, friction * (1.0 - s)

    def levels_json(self, mass_kg: float) -> dict[str, Any]:
        return {
            "levels": dict(self.levels),
            "launch_speed_max_mps": round(self.launch_speed_max(), 2),
            "band_force_n": round(self.band_force_n(mass_kg), 1),
            "pull_length_m": round(self.pull_length_m(), 3),
            "pull_length_max_m": PULL_LENGTH_MAX_M,
            "glide_area_m2": round(self.glide_area_m2(), 4),
            "glide_lift_to_drag": round(self.glide_ld(), 2),
            "lane_spring_share": round(self.lane_spring_share(), 3),
            "puffs": int(self.kit["range_puffs"]),
            "puff_mps": round(float(self.kit["range_puff_mps"]), 2),
            "fill_mass": round(self.fill_mass(), 3),
            "walls_broken": int(self.walls_broken),
        }

    def room_plane_hits(self, plane_id: int, pos: np.ndarray, hit_idx: np.ndarray) -> np.ndarray:
        """The vertices that a room plane still holds when the right wall is open."""
        if plane_id == 3:
            return hit_idx[:0]
        if plane_id == 1:  # open sky: a launch from the room may go higher than the room
            return hit_idx[:0]
        return hit_idx

    def prop_plane_active(self, plane_id: int, prop_pos: np.ndarray) -> bool:
        if plane_id == 3:
            return False
        if plane_id == 1:
            return False
        return True

    def contact_box(self, room_min: np.ndarray, room_max: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The safety box of positions (open to +x and up when the Range is on)."""
        if not self.on:
            return room_min, room_max
        lo = np.array([room_min[0], room_min[1], room_min[2]], dtype=np.float32)
        hi = np.array([1e7, 1e6, room_max[2]], dtype=np.float32)
        return lo, hi

    # ------------------------------------------------------------------
    # Wind of the objects
    # ------------------------------------------------------------------

    def wind_at(self, pts: np.ndarray) -> np.ndarray | None:
        """Air velocity (m/s) at points (N, 3), or None when the air is still everywhere."""
        fans = [o for o in self.objects.values() if o.kind == "fan"]
        if not fans:
            return None
        w = None
        for o in fans:
            dx = pts[:, 0] - o.x
            if float(np.min(np.abs(dx))) > FAN["radius"]:
                continue
            dz = pts[:, 2] - o.z
            r2 = (dx * dx + dz * dz) / (FAN["radius"] ** 2)
            prof = np.clip(1.0 - r2, 0.0, None) * np.clip(1.0 - pts[:, 1] / FAN["height"], 0.0, 1.0)
            if not np.any(prof > 0.0):
                continue
            if w is None:
                w = np.zeros_like(pts)
            w[:, 1] += FAN["w0"] * prof
        return w

    # ------------------------------------------------------------------
    # The air force of one tick
    # ------------------------------------------------------------------

    def cluster_vel(self, vel: np.ndarray) -> np.ndarray:
        """Velocity of each part cluster (P, 3) from the vertex velocities (N, 3)."""
        return self._wn32 @ np.asarray(vel, dtype=np.float32)

    def air_forces(self, spos: np.ndarray, vel: np.ndarray) -> tuple[np.ndarray, AirReport]:
        """Air force (N) on each part cluster (P, 3) for the surface positions and the vertex velocities.

        Positions may be far from the origin: the sums use positions relative to the first
        surface vertex, in float32 (the solver's own precision).
        """
        x_ref = np.asarray(spos[0], dtype=np.float64)
        rel = (np.asarray(spos, dtype=np.float64) - x_ref[None, :]).astype(np.float32)
        P = np.take(rel.reshape(-1), self._idx9).reshape(-1, 3, 3)  # (T, 3, 3)
        p0 = P[:, 0]
        e1 = P[:, 1] - p0
        e2 = P[:, 2] - p0
        c = np.cross(e1, e2)
        c *= np.float32(0.5)  # outward vector area
        v = self._A_tri @ self.cluster_vel(vel)  # (T, 3) face velocity
        cent = p0 + (e1 + e2) * np.float32(1.0 / 3.0)
        if self.objects:
            wind = self.wind_at(cent.astype(np.float64) + x_ref[None, :])
            if wind is not None:
                v = v - wind.astype(np.float32)
        cv = np.einsum("ij,ij->i", c, v)
        np.maximum(cv, 0.0, out=cv)
        vmag = np.sqrt(np.einsum("ij,ij->i", v, v))
        cmag = np.sqrt(np.einsum("ij,ij->i", c, c))
        np.maximum(cmag, np.float32(1e-12), out=cmag)
        # Relative velocity of the body as a whole (area-weighted mean of the faces)
        vb = (cmag @ v).astype(np.float64) / max(1e-12, float(cmag.sum()))
        sp = float(np.linalg.norm(vb))
        u = vb / sp if sp > 1e-6 else None
        if u is not None:
            cv *= self._exposed(cent, cv, u)  # faces behind other faces get no pressure
        s = cv * vmag / cmag
        s *= np.float32(-0.5 * RHO_AIR * CP_MAX)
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
            # The outline: projected area of the exposed windward faces
            rep.area_m2 = float(np.sum(cv)) / max(sp, 1e-9)
        return f_k, rep

    def _exposed(self, cent: np.ndarray, cv: np.ndarray, u: np.ndarray) -> np.ndarray:
        """1 for a windward face that the oncoming air reaches, 0 for a face in the shadow of another.

        A coarse depth buffer seen from the oncoming air: the faces are put in cells of
        SHADOW_CELL_M on the plane square to the flow. In each cell the face farthest
        upstream is hit, and faces more than SHADOW_DEPTH_M behind it are in its shadow
        (a folded arm behind the belly, the far side of a tuck).
        """
        out = np.zeros(len(cv), dtype=np.float32)
        wi = np.nonzero(cv > 0.0)[0]
        if len(wi) == 0:
            return out
        a = np.array([1.0, 0.0, 0.0]) if abs(u[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        b1 = np.cross(u, a)
        b1 /= np.linalg.norm(b1)
        b2 = np.cross(u, b1)
        basis = np.stack([b1, b2, u], axis=1).astype(np.float32)  # (3, 3)
        q = cent[wi] @ basis  # (k, 3): plane coordinates and depth (larger = farther upstream)
        inv = np.float32(1.0 / SHADOW_CELL_M)
        i1 = ((q[:, 0] - q[:, 0].min()) * inv).astype(np.int64)
        i2 = ((q[:, 1] - q[:, 1].min()) * inv).astype(np.int64)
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
        self.set_room(tb._room_min, tb._room_max)
        for n in range(len(self._wall_imp)):
            self._wall_imp[n] = 0.0
            self._wall_in[n] = False
        if self._void_reset:
            self._void_reset = False
            if self.on:
                self.reset_body(tb)
                self.spread = 0.0
                self.tuck = 0.0
        self._steer_active = False
        self.last_split = 1
        if not self.on or not tb._bodies or dt_tick <= 0.0:
            self._air_active = False
            self._air_fresh = False
            return
        self.bind_asset(asset)
        body = tb._bodies[0]
        # Centre and its velocity, summed relative to one vertex (exact far from the origin)
        x_ref = body.pos[0]
        self._com = (self._w_com32 @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
        self._vcom = (self._w_com32 @ body.vel).astype(np.float64)

        # Pose levels: during a run the finger picks the pose; otherwise the pose fades out
        if self.phase == "flight" and self.pose_enabled:
            # The tuck is for the air and the bounce: slow (on the ground or at the top of an arc),
            # Boop lets go, so that a tumbled body can take its shape back
            settled = float(np.linalg.norm(self._vcom)) < TUCK_RELAX_MPS and (
                body.touching_support or float(self._com[1]) - float(self.room_min[1]) < REST_LOW_M + 0.15
            )
            spread_tgt = 1.0 if self.hold else 0.0
            tuck_tgt = 0.0 if (self.hold or settled) else 1.0
        else:
            spread_tgt = 0.0
            tuck_tgt = 0.0
        k = 1.0 - math.exp(-dt_tick / POSE_TAU_S)
        self.spread += (spread_tgt - self.spread) * k
        self.tuck += (tuck_tgt - self.tuck) * k
        if self.spread < 1e-3:
            self.spread = 0.0
        if self.tuck < 1e-3:
            self.tuck = 0.0

        # Air force on the surface: computed every AIR_EVERY_TICKS ticks, held in between
        moving = float(np.linalg.norm(self._vcom)) > AIR_MIN_SPEED or (
            self.objects and any(o.kind == "fan" for o in self.objects.values())
        )
        if not moving:
            self._air_active = False
            self._air_fresh = False
            self.air = AirReport()
        else:
            self._air_tick += 1
            if self._air_tick >= AIR_EVERY_TICKS or not self._air_fresh:
                self._air_tick = 0
                self._air_fresh = True
                f_k, rep = self.air_forces(body.pos[self._surf_ids], body.vel)
                self.air = rep
                self._air_active = rep.speed_mps > AIR_MIN_SPEED or float(np.abs(rep.force).max()) > 0.02
                if self._air_active:
                    assert self._acc_air is not None
                    np.matmul(self._G, f_k.astype(np.float32), out=self._acc_air)
                    if self.phase == "flight" and self.spread > 0.05 and not body.touching_support:
                        self._add_glide(body, asset)
                    if self.fill_mass() != 1.0:  # the same air force on a heavier Boop (water fill)
                        self._acc_air *= np.float32(1.0 / self.fill_mass())

        # Steering of a spread Boop in the air
        if (
            self.phase == "flight"
            and self.spread > 0.5
            and not body.touching_support
            and self.air.speed_mps > STEER_MIN_SPEED
        ):
            self._compute_steer(body, asset, dt_tick)

    def _add_glide(self, body: Any, asset: Any) -> None:
        """Add the glide membrane's lift and drag to the air acceleration (same on every vertex)."""
        wind = self.wind_at(self._com[None, :])
        va = self._vcom - (wind[0] if wind is not None else 0.0)
        sp = float(np.linalg.norm(va))
        if sp < STEER_MIN_SPEED:
            return
        u = va / sp
        up = np.array([0.0, 1.0, 0.0])
        front = np.asarray(body.core_rot, dtype=np.float64)[:, 2]  # Boop's front (face and belly)
        belly_down = min(1.0, max(0.0, -float(front @ up)) / 0.7)  # full lift within 45 deg of belly down
        ldir = up - float(up @ u) * u  # square to the flight path, in the vertical plane
        ln = float(np.linalg.norm(ldir))
        mass = float(np.sum(asset.vert_mass))
        # Trim: when fast, Boop flattens the skin to the flight path (as gliders do), so the lift
        # never passes GLIDE_LOAD_MAX x its weight. Without it a big skin at 30 m/s pulls 3.5 g,
        # loops up and stalls at the top.
        lift_cap = GLIDE_LOAD_MAX * mass * self.fill_mass() * G_MPS2
        lift = min(0.5 * RHO_AIR * sp * sp * self.glide_area_m2() * GLIDE_CL, lift_cap)
        lift *= float(self.spread) * belly_down
        if ln < 0.2 or lift <= 0.0:  # flying straight up or down: no glide
            return
        f = lift * (ldir / ln) - (lift / self.glide_ld()) * u
        assert self._acc_air is not None
        self._acc_air += (f / mass).astype(np.float32)[None, :]
        self.air.glide_n = lift
        self.air.glide_force = f

    def _compute_steer(self, body: Any, asset: Any, dt_tick: float) -> None:
        pos = body.pos.astype(np.float64)
        r = pos - self._com[None, :]
        m = np.asarray(asset.vert_mass, dtype=np.float64)
        vrel = body.vel.astype(np.float64) - self._vcom[None, :]
        L = (m[:, None] * np.cross(r, vrel)).sum(axis=0)
        inertia = float(np.dot(m, np.einsum("ij,ij->i", r, r))) * (2.0 / 3.0) + 1e-4
        omega = L / inertia
        # Air direction: the centre's velocity relative to the air at the centre
        wind = self.wind_at(self._com[None, :])
        va = self._vcom - (wind[0] if wind is not None else 0.0)
        sp = float(np.linalg.norm(va))
        if sp < STEER_MIN_SPEED:
            return
        up = np.array([0.0, 1.0, 0.0])
        R = np.asarray(body.core_rot, dtype=np.float64)
        # The righting reflex of gliders and skydivers: belly down, head along the horizontal
        # heading, nose up by GLIDE_PITCH_DEG. Climbing steeper than that, the belly is on the lee
        # side; after the top of the arc the belly meets the air (lift and drag); in an updraft
        # the whole belly meets the rising air.
        h = np.array([va[0], 0.0, va[2]])
        hn = float(np.linalg.norm(h))
        if hn < 0.3 * sp:  # the air is mostly vertical: keep the head's own heading
            h = R[:, 1] - float(R[:, 1] @ up) * up
            hn = float(np.linalg.norm(h))
            if hn < 1e-3:
                h = np.array([1.0, 0.0, 0.0])
                hn = 1.0
        h = h / hn
        th = math.radians(GLIDE_PITCH_DEG)
        e_head = math.cos(th) * h + math.sin(th) * up
        e_front = math.sin(th) * h - math.cos(th) * up  # Boop's front (face and belly) faces down
        e_left = np.cross(e_head, e_front)
        R_t = np.stack([e_left, e_head, e_front], axis=1)
        R_err = R_t @ R.T
        theta = _rotvec(R_err)
        tau = inertia * (STEER_OMEGA * STEER_OMEGA * theta - 2.0 * STEER_OMEGA * omega)
        q = 0.5 * RHO_AIR * sp * sp
        tau_max = q * STEER_AREA_M2 * STEER_CHORD_M * STEER_CM_MAX
        tn = float(np.linalg.norm(tau))
        if tn > tau_max:
            tau *= tau_max / tn
        self.air.steer_nm = float(np.linalg.norm(tau))
        n_sub = max(1, int(round(dt_tick / (1.0 / 300.0))))
        d_omega = tau / inertia * (dt_tick / n_sub)
        self._steer_dv = np.cross(np.broadcast_to(d_omega, r.shape), r).astype(np.float32)
        self._steer_active = True

    # ------------------------------------------------------------------
    # Hooks: per substep
    # ------------------------------------------------------------------

    def vertex_speed_limit(self, speed_cap: float) -> float:
        """Safety clamp of one vertex: raised in the Range, as before in the room (1.4 x the cap)."""
        return VERTEX_SPEED_LIMIT_MPS if self.on else speed_cap * 1.40

    def rollback_speed(self, speed_cap: float) -> float:
        return ROLLBACK_SPEED_MPS if self.on else speed_cap * 2.5

    def test_speed_cap(self, speed_cap: float) -> float:
        """Cap of test_launch and test_place (docs/PROTOCOL.md section 3.2 and 9)."""
        return BODY_SPEED_MAX_MPS if self.on else speed_cap

    def keep_air(self, dt: float) -> float:
        """Velocity kept per substep by the old uniform air damping; 1 when the real air is on."""
        return 1.0 if self.on else math.exp(-0.14 * dt)

    def apply_air(self, body: Any, vel: np.ndarray, dt: float) -> None:
        if not self.on or body.body_id != 0:
            return
        if self._air_active and self._acc_air is not None:
            vel += self._acc_air * np.float32(dt)
        if self._steer_active and self._steer_dv is not None:
            vel += self._steer_dv * np.float32(dt * 300.0)

    def internal_begin(self, body: Any, vel: np.ndarray, grabbed: bool) -> np.ndarray | None:
        """Mean velocity before the solver's internal step, in free flight in the Range.

        In free flight only gravity and the air act from outside. The stand-in's internal step
        (shape matching with per-vertex hardening and limiters) does not sum to exactly zero when
        a pose bends the limbs, and a body that holds its pose against the air would push itself.
        internal_end removes the net change, so the internal forces obey Newton's third law.
        """
        if not self.on or body.body_id != 0 or body.touching_support or grabbed or self._w_com32 is None:
            return None
        return self._w_com32 @ vel

    def internal_end(self, vel: np.ndarray, v_mark: np.ndarray | None) -> None:
        if v_mark is None or self._w_com32 is None:
            return
        vel -= (self._w_com32 @ vel - v_mark)[None, :]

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
        if not self.on or body.body_id != 0 or (self.spread <= 1e-3 and self.tuck <= 1e-3):
            return c_goal
        n_p = asset.n_part_clusters
        cm = asset.cluster_mass
        cm_sum = float(cm.sum())
        R1 = body.core_rot
        c1 = c_goal[1]
        rest = asset.cluster_rest_centers
        dc = np.zeros((n_p, 3), dtype=np.float32)
        if self.spread > 1e-3:
            for k, tgt_b in SPREAD_TARGETS.items():
                off = np.asarray(tgt_b, dtype=np.float32) - rest[1]
                tgt = c1 + R1 @ off
                dc[k] += (tgt - c_goal[k]) * np.float32(SPREAD_GAIN[k] * self.spread)
        if self.tuck > 1e-3 and R is not None and params is not None:
            s = np.float32(self.tuck)
            bp = asset.bone_p
            bc = asset.bone_c
            v_cur = centers[bc] - centers[bp]
            l_cur = np.maximum(np.float32(1e-4), np.sqrt(np.einsum("ij,ij->i", v_cur, v_cur)))
            d_len = v_cur * (asset.bone_l_rest * np.float32(-TUCK_FLEX) * s / l_cur)[:, None]
            r_mid = np.float32(0.5) * (R[bp] + R[bc])
            d_ang = np.einsum("bij,bj->bi", r_mid, asset.bone_d_rest) - v_cur
            corr = d_len * np.float32(params["joint_len"]) - d_ang * np.float32(params["joint_ang"] * 0.85) * s
            dc += asset.bone_scatter @ corr
        # Zero net force on the vertices: internal muscles only (see bind_asset)
        colw = self._colw.get(int(body.preset))
        if colw is None:
            colw = cm
        dc -= ((colw @ dc) / float(colw.sum()))[None, :]
        dn = np.linalg.norm(dc, axis=1)
        over = dn > POSE_MAX_OFFSET_M
        if np.any(over):
            dc[over] *= (np.float32(POSE_MAX_OFFSET_M) / dn[over])[:, None]
        # Muscle power governor: the exact power of the pose forces on the vertices
        rows = self._wm_rows.get(int(body.preset))
        if rows is not None:
            J = rows @ body.vel  # (P, 3)
            p = float(k_base) * float(np.sum(dc * J))
            if p > POSE_POWER_MAX_W:
                dc *= np.float32(POSE_POWER_MAX_W / p)
                p = POSE_POWER_MAX_W
            if p > 0.0:
                self.muscle_work_j += p * dt
        return c_goal + dc

    def object_contacts(
        self,
        tb: Any,
        body: Any,
        asset: Any,
        pos: np.ndarray,
        vel: np.ndarray,
        dt: float,
        impact_acc: Any,
    ) -> tuple[int, bool]:
        """Bouncer pads (a box with a springy top) and the walls. Returns (contact pairs, touching support)."""
        if not self.on:
            return 0, False
        pairs = 0
        support = False
        b = BOUNCER
        soft_p = soft_party(body.body_id, body.piece_id)
        if body.body_id == 0 and self.walls_broken < len(rp.WALLS):
            pairs += self._wall_contacts(tb, body, asset, pos, vel, dt, impact_acc, soft_p)
        for o in self.objects.values():
            if o.kind != "bouncer":
                continue
            x0, x1 = o.x - b["half_x"], o.x + b["half_x"]
            z0, z1 = o.z - b["half_z"], o.z + b["half_z"]
            top = b["top"]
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
                    c_idx = top_idx[closing]
                    rel_v = -vn[closing]
                    new_vn = np.where(rel_v > 0.30, rel_v * b["restitution"], 0.0)
                    vel[c_idx, 1] = new_vn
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
                keep = np.float32(b["slip_keep"])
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
        return pairs, support

    def _wall_contacts(
        self, tb: Any, body: Any, asset: Any, pos: np.ndarray, vel: np.ndarray, dt: float, impact_acc: Any, soft_p: int
    ) -> int:
        """The first wall that stands: a slab across the lane, from the floor to above any flight.

        A dead hit: the wall takes most of the energy (restitution WALL_RESTITUTION). The impulse
        into the wall, with the fill's mass, gives the hit's force (_wall_tick).
        """
        n = self.walls_broken
        w = rp.WALLS[n]
        x0 = self.open_x + float(w["at_m"])
        px = pos[:, 0]
        idx = np.nonzero((px > x0) & (px < x0 + rp.WALL_THICK_M))[0]
        if len(idx) == 0:
            return 0
        self._wall_in[n] = True
        pos[idx, 0] = x0
        vx = vel[idx, 0]
        closing = vx > 0.0
        if np.any(closing):
            c_idx = idx[closing]
            v_in = vx[closing]
            v_out = np.where(v_in > 0.30, -v_in * rp.WALL_RESTITUTION, 0.0).astype(np.float32)
            vel[c_idx, 0] = v_out
            imp = asset.vert_mass[c_idx] * (v_in - v_out)
            total = float(imp.sum())
            if total > 1e-6:
                self._wall_imp[n] += total * self.fill_mass()
                w_pos = (pos[c_idx] * imp[:, None]).sum(axis=0) / total
                v_close = float(np.sum(imp * v_in) / total)
                tb._add_impact(
                    impact_acc, soft_p, plane_party(3), body.body_id, total,
                    w_pos.astype(np.float32), np.array([-1.0, 0.0, 0.0], dtype=np.float32),
                    v_close, False, peak_force=total / dt,
                )
        keep = np.float32(rp.WALL_SLIP_KEEP)
        vel[idx, 1] *= keep
        vel[idx, 2] *= keep
        return len(idx)

    def substep_split(self, body: Any, dt: float) -> int:
        """Smaller substeps for a body faster than SPLIT_FROM_MPS near a surface (Range only).

        The room clamps every vertex at 1.4 x the speed cap (21 m/s), so the room never needs it,
        and the room's behaviour stays exactly as before.
        """
        if not self.on:
            return 1
        vmax_axis = max(float(body.vel.max()), -float(body.vel.min()))
        if vmax_axis * 1.7321 < SPLIT_FROM_MPS:
            return 1
        sp2 = np.einsum("ij,ij->i", body.vel, body.vel)
        vmax = math.sqrt(float(sp2.max()))
        if vmax < SPLIT_FROM_MPS:
            return 1
        reach = vmax * dt * 5.0 * 2.0 + 0.05  # two ticks of travel
        lo = body.pos.min(axis=0)
        hi = body.pos.max(axis=0)
        near = float(lo[1]) - float(self.room_min[1]) < reach or float(lo[0]) - float(self.room_min[0]) < reach
        if not near:
            near = float(lo[2]) - float(self.room_min[2]) < reach or float(self.room_max[2]) - float(hi[2]) < reach
        inside = float(lo[0]) <= self.open_x or not self.on
        if inside and not near:
            near = float(self.room_max[1]) - float(hi[1]) < reach or (
                not self.on and float(self.room_max[0]) - float(hi[0]) < reach
            )
        if not near and self.on and self.walls_broken < len(rp.WALLS):
            x0 = self.open_x + float(rp.WALLS[self.walls_broken]["at_m"])
            near = float(hi[0]) > x0 - reach and float(lo[0]) < x0 + rp.WALL_THICK_M
        if not near and self.on:
            for o in self.objects.values():
                if o.kind == "bouncer" and float(lo[1]) < BOUNCER["top"] + reach and (
                    float(lo[0]) < o.x + BOUNCER["half_x"] + reach and float(hi[0]) > o.x - BOUNCER["half_x"] - reach
                ):
                    near = True
                    break
        if not near:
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
        x_ref = body.pos[0]
        com = (self._w_com32 @ (body.pos - x_ref[None, :])).astype(np.float64) + x_ref.astype(np.float64)
        vcom = (self._w_com32 @ body.vel).astype(np.float64)
        speed = float(np.linalg.norm(vcom))
        touching = bool(body.touching_support)
        # Down on the floor: standing on its feet, or lying low in any pose
        grounded = touching or float(com[1]) - float(self.room_min[1]) < REST_LOW_M
        if self.phase == "room":
            if float(com[0]) > self.open_x:
                self._start_run(com, vcom, sim_time)
        run = self.run
        if self.phase != "flight" or run is None:
            self._touch_prev = touching
            return
        run.time_s += dt_tick
        run.distance_m = max(run.distance_m, float(com[0]) - self.open_x)
        run.final_x = float(com[0])
        run.max_height_m = max(run.max_height_m, float(com[1]))
        run.top_speed_mps = max(run.top_speed_mps, speed)
        if not touching:
            run.air_time_s += dt_tick
            run.airborne_s += dt_tick
            if self._touch_prev:  # a take-off from the ground: judge it as a skip
                run.takeoff_vx = float(vcom[0])
                run.skip_air_s = 0.0
            if run.skip_air_s >= 0.0:
                run.skip_air_s += dt_tick
                if run.skip_air_s >= rp.SKIP_MIN_AIR_S:
                    if run.takeoff_vx >= rp.SKIP_MIN_FORWARD_MPS:
                        run.skips += 1
                    run.skip_air_s = -1.0
            if self.spread >= rp.GLIDE_MIN_SPREAD:
                run.glide_s += dt_tick
        else:
            if (not self._touch_prev) and run.airborne_s >= BOUNCE_MIN_AIR_S and speed >= BOUNCE_MIN_SPEED_MPS:
                run.bounces += 1
                self._event(RANGE_EV_BOUNCE, run.run_id, com, vcom, speed)
            run.airborne_s = 0.0
            run.skip_air_s = -1.0
        self._wall_tick(tb, body, run, com, vcom, dt_tick)
        for fs in tb._last_tick_force_samples:
            if fs.body == 0 and fs.other != "push":
                run.peak_force_n = max(run.peak_force_n, float(fs.force))
        self._touch_prev = touching
        if speed < REST_SPEED_MPS and grounded:
            run.rest_s += dt_tick
        else:
            run.rest_s = 0.0
        if run.distance_m > run.prog_m + STALL_GAIN_M:
            run.prog_m = run.distance_m
            run.stall_s = 0.0
        else:
            run.stall_s += dt_tick
        stalled = (run.stall_s >= STALL_S and speed < STALL_SPEED_MPS and grounded) or (
            run.stall_s >= STALL_WALL_S and any(n not in run.wall_broke for n in run.wall_hits)
        )
        if run.rest_s >= REST_HOLD_S or stalled:
            self._finish_run("rest", com, vcom)
        elif run.time_s >= RUN_MAX_S:
            self._finish_run("time", com, vcom)

    def _wall_tick(self, tb: Any, body: Any, run: RunState, com: np.ndarray, vcom: np.ndarray, dt_tick: float) -> None:
        """The hit on a wall: its force, a break at the need, a punch through.

        The force of a hit is its impulse into the wall over the first WALL_HIT_WINDOW_S of the
        contact, divided by a standard contact time WALL_HIT_TAU_S: the mean force of a hit
        that lasts that long. A soft body squashes over a few ticks, so the largest impulse of
        one tick is noisy (+-50 % between like hits); the whole hit's impulse is m * dv, so a
        faster or heavier Boop always hits harder.
        """
        for n in range(len(rp.WALLS)):
            imp = self._wall_imp[n]
            touching = self._wall_in[n] or imp > 0.0
            if touching:
                if not self._wall_touch[n]:  # the hit begins: Boop's speed before it, and the pose
                    self._wall_vin[n] = max(0.0, float(self._vcom_prev[0]))
                    self._wall_peak[n] = 0.0
                    self._wall_j[n] = 0.0
                    self._wall_age[n] = 0.0
                    if self.tuck >= 0.5:
                        run.wall_dive_mps = max(run.wall_dive_mps, self._wall_vin[n])
                if self._wall_age[n] < rp.WALL_HIT_WINDOW_S:
                    self._wall_j[n] += imp
                self._wall_age[n] += dt_tick
                force = self._wall_j[n] / rp.WALL_HIT_TAU_S
                self._wall_peak[n] = max(self._wall_peak[n], force)
                run.wall_hits[n] = max(run.wall_hits.get(n, 0.0), force)
                need = float(rp.WALLS[n]["need_n"])
                if force >= need and n == self.walls_broken:
                    self.walls_broken = n + 1
                    run.wall_broke.add(n)
                    # Through the wall: Boop keeps part of its speed before the hit (one shift of all
                    # vertices, so the body's own motion stays)
                    keep = rp.WALL_THROUGH_KEEP * self._wall_vin[n]
                    if keep > float(vcom[0]):
                        body.vel[:, 0] += np.float32(keep - float(vcom[0]))
                    self._wall_touch[n] = False
                    self.scene_dirty = True
                    self._event(RANGE_EV_WALL, run.run_id, com, np.array([n + 1, 1.0, self._wall_peak[n]]), self._wall_peak[n])
                    continue
            elif self._wall_touch[n]:  # the hit ended under the need
                self._event(RANGE_EV_WALL, run.run_id, com, np.array([n + 1, 0.0, self._wall_peak[n]]), self._wall_peak[n])
            self._wall_touch[n] = touching
        self._vcom_prev = vcom.copy()

    def _start_run(self, com: np.ndarray, vcom: np.ndarray, sim_time: float) -> None:
        run_id = self._next_run_id
        self._next_run_id += 1
        self.run = RunState(run_id=run_id, t_start=sim_time, start_x=float(com[0]))
        self.run.top_speed_mps = float(np.linalg.norm(vcom))
        self.puffs_left = int(self.kit["range_puffs"])
        self._vcom_prev = np.asarray(vcom, dtype=np.float64).copy()
        self._wall_touch = [False] * len(rp.WALLS)
        self.phase = "flight"
        self._touch_prev = False
        self.scene_dirty = True
        self._event(RANGE_EV_START, run_id, com, vcom, float(np.linalg.norm(vcom)))

    def _finish_run(self, why: str, com: np.ndarray, vcom: np.ndarray) -> None:
        run = self.run
        if run is None:
            return
        run.end = why
        meas = run.measures()
        if meas["distance_m"] < VOID_RUN_M and why != "tap":
            # No run: no card, no best. Boop goes back to the room at the start of the next tick.
            self.phase = "room"
            self.hold = False
            self.run = None
            self._void_reset = True
            self.scene_dirty = True
            self._event(RANGE_EV_VOID, run.run_id, com, vcom, meas["distance_m"])
            return
        records = []
        for k, v in meas.items():
            if v > self.best.get(k, -1.0):
                if k in self.best or v > 0:
                    records.append(k)
                self.best[k] = v
        walls = [
            {"wall": n + 1, "force_n": round(f, 1), "broke": n in run.wall_broke} for n, f in sorted(run.wall_hits.items())
        ]
        self.last_run = {
            "id": run.run_id,
            "end": why,
            "measures": meas,
            "records": records,
            "time_s": round(run.time_s, 3),
            "walls": walls,
        }
        self._record = {
            "mode": "range",
            "measures": meas,
            "walls": walls,
            "point": [float(com[0]), float(com[1]), float(com[2])],
        }
        self.runs_done += 1
        self.phase = "tally"
        self.hold = False
        self.scene_dirty = True
        self._event(RANGE_EV_END, run.run_id, com, vcom, meas["distance_m"])
        self.run = None

    def take_run_record(self) -> dict[str, Any] | None:
        """The record of the run that just ended, once (the economy pays it, PROTOCOL.md §9.6)."""
        rec = self._record
        self._record = None
        return rec

    def _event(self, kind: int, run_id: int, com: np.ndarray, vcom: np.ndarray, mag: float) -> None:
        self.events.append((kind, run_id, com.copy(), vcom.copy(), float(mag)))

    # ------------------------------------------------------------------
    # Wire
    # ------------------------------------------------------------------

    def hello(self) -> dict[str, Any]:
        return {
            "open_x": round(self.open_x, 4),
            "signs_m": [10, 25, 50, 100, 150, 250, 400, 600, 1000],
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
            "max_objects": MAX_OBJECTS,
            "air": {"rho": RHO_AIR, "cp_max": CP_MAX},
            "walls": [
                {"key": w["key"], "name": w["name"], "at_m": w["at_m"], "need_n": w["need_n"]} for w in rp.WALLS
            ],
            "wall": {"thick_m": rp.WALL_THICK_M, "height_m": rp.WALL_HEIGHT_M},
        }

    def scene(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "on": self.on,
            "phase": self.phase,
            "open_x": round(self.open_x, 4),
            "hold": bool(self.hold),
            "objects": [o.to_json() for o in sorted(self.objects.values(), key=lambda o: o.oid)],
            "best": dict(self.best),
            "runs": self.runs_done,
            "levels": self.levels_json(self._mass_kg),
            "walls_broken": int(self.walls_broken),
            "puffs_left": int(self.puffs_left),
        }
        if self.run is not None:
            out["run"] = {"id": self.run.run_id}
        if self.last_run is not None:
            out["last_run"] = self.last_run
        return out

    def set_room(self, room_min: np.ndarray, room_max: np.ndarray) -> None:
        if float(room_max[0]) != self.open_x or float(room_min[1]) != float(self.room_min[1]):
            self.room_min = np.asarray(room_min, dtype=np.float32).copy()
            self.room_max = np.asarray(room_max, dtype=np.float32).copy()
            self.open_x = float(self.room_max[0])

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
        self.phase = "room" if self.on else "off"
        self.scene_dirty = True

    def reset_body(self, tb: Any) -> None:
        """Put Boop back in the room (Again, or leaving the Range). Props out on the range go."""
        if not tb._bodies:
            return
        b0 = tb._bodies[0]
        ox = -0.22 if len(tb._bodies) > 1 else 0.0
        tb._bodies[0] = tb._make_body(0, ox, b0.preset)
        if tb._grab is not None and tb._grab.body_id == 0:
            tb._grab = None
        for slot in [s for s, p in tb._pins.items() if p.body_id == 0]:
            tb._pins.pop(slot, None)
        gone = [pid for pid, ps in tb._props.items() if float(ps.pos[0]) > self.open_x and not ps.held]
        for pid in gone:
            tb._props.pop(pid, None)
        tb._healthy_ring.clear()
        tb._vattr_dirty = True
        tb._scene_dirty = True
        tb._discontinuity_next = True

    def apply(self, tb: Any, cmd: str, args: dict[str, Any]) -> CommandOutcome:
        ok, err, result, disc = self.command(tb, cmd, args)
        if not ok:
            return CommandOutcome(ok=False, error=err)
        if disc:
            self.reset_body(tb)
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

    def _place(self, kind: str, x: float, z: float = 0.0) -> RangeObject | None:
        if kind not in OBJECT_KINDS or len(self.objects) >= MAX_OBJECTS:
            return None
        if not (math.isfinite(x) and math.isfinite(z)):
            return None
        if not (self.open_x + OBJECT_MIN_GAP_M <= x <= self.open_x + OBJECT_MAX_X_M):
            return None
        z = max(float(self.room_min[2]), min(float(self.room_max[2]), z))
        o = RangeObject(oid=self._next_oid, kind=kind, x=float(x), z=float(z))
        self._next_oid += 1
        self.objects[o.oid] = o
        return o

    def command(self, tb: Any, cmd: str, args: dict[str, Any]) -> tuple[bool, str | None, dict[str, Any], bool]:
        """Returns (ok, error, result, discontinuity). The caller marks the scene dirty."""
        if cmd == "range":
            on = bool(args.get("on", False))
            if on and not self.on:
                self.on = True
                self.phase = "room"
                self.hold = False
                self.run = None
            elif (not on) and self.on:
                self.on = False
                self.phase = "off"
                self.hold = False
                self.run = None
                self.spread = 0.0
                self.tuck = 0.0
                return True, None, {"on": False}, True
            self.scene_dirty = True
            return True, None, {"on": self.on}, False
        if not self.on and cmd not in ("range_restore", "range_place", "range_remove", "range_clear", "range_levels"):
            return False, "range", {}, False
        if cmd == "range_hold":
            self.hold = bool(args.get("on", False)) and self.phase == "flight"
            return True, None, {"hold": self.hold}, False
        if cmd == "range_launch":
            # The slingshot: dir = [x, y] (any length, toward +x and up), pull = 0..1 of the full stretch
            d = args.get("dir")
            pull = args.get("pull")
            if (
                self.phase != "room"
                or not tb._bodies
                or self._w_com is None
                or not isinstance(d, list)
                or len(d) != 2
                or not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in d)
                or not isinstance(pull, (int, float))
                or isinstance(pull, bool)
            ):
                return False, "range", {}, False
            pull = float(pull)
            if not math.isfinite(pull) or pull < PULL_MIN:
                return True, None, {"launched": False}, False
            pull = min(1.0, pull)
            ang = math.degrees(math.atan2(float(d[1]), float(d[0])))
            if not math.isfinite(ang):
                return False, "range", {}, False
            ang = max(LAUNCH_ANGLE_MIN_DEG, min(LAUNCH_ANGLE_MAX_DEG, ang))
            speed = self.launch_speed_max() * pull  # a linear band: the exit speed grows with the pull
            a = math.radians(ang)
            v = np.array([speed * math.cos(a), speed * math.sin(a), 0.0], dtype=np.float32)
            body = tb._bodies[0]
            pos = body.pos.astype(np.float64)
            com = self._w_com @ pos
            # The back leaves faster than the front (LAUNCH_SQUASH_*). The added speed is linear in the
            # position along the launch line, measured from the centre of mass, so its mass-weighted
            # mean is zero: the centre of mass leaves at exactly v.
            u = np.array([math.cos(a), math.sin(a), 0.0])
            s_along = (pos - com) @ u
            reach = float(np.max(np.abs(s_along)))
            dv = min(LAUNCH_SQUASH_SHARE * speed, LAUNCH_SQUASH_MAX_MPS)
            if reach > 1e-6 and dv > 0.0:
                extra = (-0.5 * dv / reach) * s_along
                extra -= float(self._w_com @ extra)
                body.vel[:] = (v[None, :].astype(np.float64) + extra[:, None] * u[None, :]).astype(body.vel.dtype)
            else:
                body.vel[:] = v[None, :]
            body.dazed_timer = max(body.dazed_timer, 0.4)
            tb._last_external_action_time = tb._last_sim_time
            self._start_run(com, v.astype(np.float64), float(tb._last_sim_time))
            return True, None, {"launched": True, "speed_mps": round(speed, 2), "angle_deg": round(ang, 1)}, False
        if cmd == "range_levels":
            # Test hook: the kit by level ({"sling": 3, ...}), and "walls" (broken) and "fill" ("water")
            for k in rp.KIT:
                v = args.get(k)
                if v is None:
                    continue
                if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
                    return False, "range", {}, False
                lv = int(max(0, min(rp.kit_top(k), round(float(v)))))
                self.levels[k] = lv
                self.kit[rp.KIT[k]["boost"]] = rp.kit_value(k, lv, len(rp.WALLS))
            walls = args.get("walls")
            if isinstance(walls, int) and not isinstance(walls, bool):
                self.walls_broken = max(0, min(len(rp.WALLS), walls))
                self.kit["range_walls"] = float(self.walls_broken)
            fill = args.get("fill")
            if isinstance(fill, str) and fill in rp.FILLS:
                self.kit["range_fill_mass"] = float(rp.FILLS[fill]["mass"])
            self.scene_dirty = True
            return True, None, {"levels": self.levels_json(self._mass_kg)}, False
        if cmd == "range_puff":
            # Boop blows out air: a push along the flight (reaction), once for each puff of the kit
            if self.phase != "flight" or self.run is None or self.puffs_left <= 0 or not tb._bodies:
                return True, None, {"puffed": False, "puffs_left": int(self.puffs_left)}, False
            body = tb._bodies[0]
            v = self._w_com @ body.vel.astype(np.float64)
            sp = float(np.linalg.norm(v))
            u = v / sp if sp > 1.0 else np.array([math.cos(math.radians(30.0)), math.sin(math.radians(30.0)), 0.0])
            dv = float(self.kit["range_puff_mps"])
            body.vel += (u * dv).astype(np.float32)[None, :]
            self.puffs_left -= 1
            self.run.puffs += 1
            self.scene_dirty = True
            com = self._w_com @ body.pos.astype(np.float64)
            self._event(RANGE_EV_PUFF, self.run.run_id, com, np.array([float(self.puffs_left), 0.0, 0.0]), dv)
            return True, None, {"puffed": True, "puffs_left": int(self.puffs_left)}, False
        if cmd == "range_end":
            if self.phase == "flight" and self.run is not None:
                body = tb._bodies[0]
                self._finish_run("tap", self._w_com @ body.pos.astype(np.float64), self._w_com @ body.vel.astype(np.float64))
                return True, None, {"ended": True}, False
            return True, None, {"ended": False}, False
        if cmd == "range_again":
            self.run = None
            self.phase = "room"
            self.hold = False
            self.spread = 0.0
            self.tuck = 0.0
            self.scene_dirty = True
            return True, None, {"phase": "room"}, True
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
            if not isinstance(oid, int) or isinstance(oid, bool) or oid not in self.objects:
                return False, "range", {}, False
            del self.objects[oid]
            self.scene_dirty = True
            return True, None, {"removed": oid}, False
        if cmd == "range_clear":
            self.objects.clear()
            self.scene_dirty = True
            return True, None, {}, False
        if cmd == "range_restore":
            objs = args.get("objects", [])
            best = args.get("best", {})
            if not isinstance(objs, list) or not isinstance(best, dict):
                return False, "range", {}, False
            placed = 0
            if not self.objects:
                for item in objs[:MAX_OBJECTS]:
                    if not isinstance(item, dict):
                        continue
                    x = item.get("x")
                    z = item.get("z", 0.0)
                    if isinstance(x, (int, float)) and not isinstance(x, bool) and isinstance(z, (int, float)):
                        if self._place(str(item.get("kind", "")), float(x), float(z)) is not None:
                            placed += 1
            for k in MEASURES:
                v = best.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and v >= 0:
                    self.best[k] = max(self.best.get(k, 0.0), float(v))
            self.scene_dirty = True
            return True, None, {"placed": placed}, False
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
