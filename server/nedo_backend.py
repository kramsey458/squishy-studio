"""``NedoBackend``: the game on the real solver (``physics/game_sim.py``).

The server shell talks to it through ``server/backend.py``. Everything that
crosses that boundary is in world coordinates and in the order of the
``TOPOLOGY`` message (the surface vertices of Boop).

What M1 has, and how:

* One captured graph for every preset. A preset is three live values: the
  material, the damping and the iterations of a substep.
* The room is the six analytic planes of ``GameEnergy``. Its size is a
  parameter of the session (``room_min``, ``room_max``).
* The grab is one handle of ``GameEnergy``: a spring with a force cap between
  the cursor target and a neighbourhood of the picked vertex. A throw is what
  the body does when the spring lets go: no velocity is written into the
  body. The target of the grab moves no faster than the speed cap.
* A pin is a handle of the same kind (16 slots). No vertex is ever fixed.
* A kinematic prop (``test_spawn`` with ``kinematic``) is a rounded box of
  ``GameEnergy``: a sphere and a capsule are rounded boxes too. Dynamic props
  come with the rigid coupling of M3 and are refused here.
* The runtime policies of the specification, section 12: a ring of healthy
  states, the tangle check every 15 frames, and a restore on NaN, on a
  runaway speed and on a tangle that stays.
* A keep-warm thread (``physics/keepwarm.py``) holds the GPU at its full
  clock between two ticks.

What it does not have yet: pose springs and reflexes (M3), tearing (M2),
dynamic props and the other toys (M3). Their tools are absent from
``capabilities().tools``, so the shell refuses them.

No GPU library is imported before ``initialize()``.
"""
from __future__ import annotations

import collections
import json
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .backend import (
    BackendCapabilities,
    BackendSceneState,
    BusyCallback,
    ButtonEdges,
    CommandOutcome,
    PhysicsBackend,
    PickFrame,
    ProgressCallback,
    TickOutput,
    ValidatedInput,
)
from .protocol import (
    ALL_PRESETS,
    ALL_TOOLS,
    ANCHOR_ORDER,
    BODY_FLAG_GRABBED,
    BODY_FLAG_SUPPORT,
    DEFAULT_ROOM_MAX,
    DEFAULT_ROOM_MIN,
    EV_IMPACT,
    EV_PROP_REMOVE,
    EV_PROP_SPAWN,
    EV_ROLLBACK,
    EV_STATE,
    EV_TOOL,
    MARKER_ANCHOR,
    MARKER_GRAB,
    MARKER_PIN,
    MOD_SHIFT,
    PROP_FLAG_HELD,
    PROP_FLAG_NEW,
    ROLLBACK_NAN,
    ROLLBACK_RUNAWAY,
    ROLLBACK_TANGLE,
    STATE_AIRBORNE,
    STATE_HELD,
    STATE_LIMP,
    BodyRecord,
    EventRecord,
    MarkerRecord,
    PropRecord,
    TopologyMsg,
    VertexAttrMsg,
    check_room,
    plane_party,
    quant_for_room,
    soft_party,
)

__all__ = ["NedoBackend", "NedoCapabilities", "BoopAsset", "load_boop_asset"]

TOOL_GRAB, TOOL_PIN = 0, 2
NEDO_TOOL_IDS = (0, 2, 7, 8, 9)          # grab, pin, gravity flip, zero g, slow motion
NO_PICK = 0xFFFFFFFF
GRAB_SLOT = 16                           # handles 0 to 15 are the pins
PICK_RADIUS = 0.07                       # m: the pick cone of the pointer (docs/PROTOCOL.md section 3.1)
PIN_REMOVE_POINT, PIN_REMOVE_RAY = 0.085, 0.055
PIN_WALL_SNAP, PIN_WALL_INSET = 0.06, 0.008
TARGET_MARGIN = 0.03                     # m: a drag target stays this far inside the room
MIN_PROP_ROUND = 0.0143                  # m: the mean surface edge of Boop (specification section 7 item 2)
CHECK_EVERY = 15                         # frames between two tangle checks (section 12 item 2)
RING_SIZE = 8                            # healthy states kept
BURST_SUBSTEPS, HALVED_SUBSTEPS = 15, 10  # after a restore (section 12 item 3)
IMPACT_MIN_SPEED = 0.3                   # m/s into a plane: below it a contact is support, not an impact
AIRBORNE_SPEED = 1.2                     # m/s
# Room plane ids of docs/PROTOCOL.md section 2.9, by (axis, upper side).
PLANE_IDS = {(1, 0): 0, (1, 1): 1, (0, 0): 2, (0, 1): 3, (2, 0): 4, (2, 1): 5}
GRAVITY = {"normal": (0.0, -9.81, 0.0), "flip": (0.0, 9.81, 0.0), "zero": (0.0, 0.0, 0.0)}
PROP_DEFAULTS = {"shape": "box", "size": (0.2, 0.05, 0.2), "round": MIN_PROP_ROUND, "colour": "#8a8f98"}


# ----- Boop ---------------------------------------------------------------

@dataclass(slots=True)
class BoopAsset:
    """What the backend needs of ``assets/boop``. Host arrays only."""

    verts: np.ndarray                     # (N, 3) float32, rest shape, feet on y = 0
    tets: np.ndarray                      # (M, 4) int32
    tet_part: np.ndarray                  # (M,) int32
    surf_ids: np.ndarray                  # (S,) int32: the tet vertex of each surface vertex
    global_to_surf: np.ndarray            # (N,) int32, -1 for an inner vertex
    surf_tris: np.ndarray                 # (F, 3) uint32, surface indices
    surf_part: np.ndarray                 # (S,) uint8
    part_names: list
    vertex_sets: dict                     # name -> tet vertex ids
    anchor_tet_verts: np.ndarray          # (A, 4) int32
    anchor_bary: np.ndarray               # (A, 4) float32
    rest_volume: float
    rest_head_y: float
    rest_centre: np.ndarray               # (3,) float32, the centre of volume of the rest shape


def _signed_volumes(verts: np.ndarray, tets: np.ndarray) -> np.ndarray:
    a = verts[tets[:, 0]]
    b, c, d = verts[tets[:, 1]] - a, verts[tets[:, 2]] - a, verts[tets[:, 3]] - a
    return np.einsum("ij,ij->i", np.cross(b, c), d) / 6.0


def load_boop_asset(repo_root: Path) -> BoopAsset:
    folder = Path(repo_root) / "assets" / "boop"
    data = np.load(folder / "boop.npz")
    meta = json.loads((folder / "boop.json").read_text(encoding="utf-8"))
    verts = np.ascontiguousarray(data["verts"], dtype=np.float32)
    tets = np.ascontiguousarray(data["tets"], dtype=np.int32)
    tet_part = np.ascontiguousarray(data["tet_part"], dtype=np.int32)
    tris = np.ascontiguousarray(data["surf_tris"], dtype=np.int32)
    part_names = list(meta["part_names"])

    votes = np.zeros((len(verts), len(part_names)), dtype=np.float32)
    for column in range(4):
        np.add.at(votes, (tets[:, column], tet_part), 1.0)
    surf_ids = np.unique(tris.reshape(-1)).astype(np.int32)
    global_to_surf = np.full(len(verts), -1, dtype=np.int32)
    global_to_surf[surf_ids] = np.arange(len(surf_ids), dtype=np.int32)

    anchors = meta["face_anchors"]
    anchor_tet_verts = np.stack([tets[int(anchors[name]["tet"])] for name in ANCHOR_ORDER]).astype(np.int32)
    anchor_bary = np.stack([np.asarray(anchors[name]["bary"], dtype=np.float32) for name in ANCHOR_ORDER])
    rest_anchors = (verts[anchor_tet_verts] * anchor_bary[:, :, None]).sum(1)
    volumes = _signed_volumes(verts.astype(np.float64), tets)
    centre = (volumes[:, None] * verts[tets].astype(np.float64).mean(1)).sum(0) / volumes.sum()
    return BoopAsset(
        verts=verts, tets=tets, tet_part=tet_part, surf_ids=surf_ids, global_to_surf=global_to_surf,
        surf_tris=global_to_surf[tris].astype(np.uint32), surf_part=votes.argmax(1).astype(np.uint8)[surf_ids],
        part_names=part_names,
        vertex_sets={name: np.asarray(ids, dtype=np.int32) for name, ids in meta["vertex_sets"].items()},
        anchor_tet_verts=anchor_tet_verts, anchor_bary=anchor_bary, rest_volume=float(volumes.sum()),
        rest_head_y=float(rest_anchors[0, 1]), rest_centre=centre.astype(np.float32),
    )


# ----- small host helpers ---------------------------------------------------

def quat_to_matrix(quat) -> np.ndarray:
    """Rotation matrix (local to world) of a quaternion (x, y, z, w)."""
    x, y, z, w = (float(v) for v in quat)
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm < 1e-9:
        return np.eye(3)
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def gaussian_neighbourhood(rest: np.ndarray, vertex: int, radius: float) -> tuple:
    """Vertices within ``radius`` of ``vertex`` in rest space and their
    Gaussian weights (sigma = radius / 2), as ``GameSim.neighbourhood``."""
    distance_sq = ((rest - rest[int(vertex)]) ** 2).sum(1)
    ids = np.nonzero(distance_sq <= radius * radius)[0]
    weights = np.exp(-distance_sq[ids] / (2.0 * (0.5 * radius) ** 2))
    return ids.astype(np.int64), weights.astype(np.float32)


def box_of_shape(shape: str, size, rounding: float) -> tuple:
    """The rounded box (half size with the rounding included, rounding) of a
    prop shape of docs/PROTOCOL.md section 2.6."""
    if shape == "sphere":
        radius = float(size[0])
        return (radius, radius, radius), radius
    if shape == "capsule":
        radius, half_length = float(size[0]), float(size[1])
        return (radius, half_length + radius, radius), radius
    half = tuple(float(v) for v in size[:3])
    return half, min(max(float(rounding), MIN_PROP_ROUND), min(half))


@dataclass(frozen=True, slots=True)
class NedoCapabilities(BackendCapabilities):
    """The capabilities, with the measured limits of the solver in
    ``HELLO.limits``. A limit that is not measured is absent."""

    measured: tuple = ()                  # ((name, value), ...)

    def limits_dict(self) -> dict:
        return {**BackendCapabilities.limits_dict(self), **dict(self.measured)}


@dataclass(slots=True)
class _Handle:
    """A grab, a pin or an anchor: one handle of ``GameEnergy``."""

    slot: int
    kind: int
    surf_index: int                       # the surface vertex that the marker follows
    ids: np.ndarray                       # tet vertex ids of the neighbourhood
    weights: np.ndarray
    target: np.ndarray                    # where the marker points (the cursor, the nail), world
    offset: np.ndarray                    # handle target = target + offset (the centre is not the picked point)
    stiffness: float
    cap: float
    pick_point: np.ndarray = field(default_factory=lambda: np.zeros(3))
    cursor: np.ndarray | None = None      # the grab: where the pointer wants the target


@dataclass(slots=True)
class _Prop:
    prop_id: int
    slot: int
    kind: int
    shape: str
    size: tuple
    rounding: float
    colour: str
    pos: np.ndarray
    quat: np.ndarray
    vel: np.ndarray
    is_new: bool = True


class _Progress:
    """Progress during ``initialize``: the stages, and between two stages a
    share of the expected time, from a thread of its own. The first start
    compiles the GPU kernels inside one call that cannot report."""

    def __init__(self, callback: ProgressCallback, expected: float):
        self.callback, self.expected = callback, max(1.0, float(expected))
        self.detail = "Starting"
        self.started = time.perf_counter()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="nedo-progress", daemon=True)

    def _fraction(self) -> float:
        elapsed = time.perf_counter() - self.started
        return 0.02 + 0.96 * (1.0 - math.exp(-2.0 * elapsed / self.expected))

    def _run(self):
        while not self._stop.wait(0.5):
            elapsed = time.perf_counter() - self.started
            self.callback(self._fraction(), f"{self.detail} ({elapsed:.0f} s of about {self.expected:.0f} s)")

    def stage(self, detail: str) -> None:
        self.detail = detail
        self.callback(self._fraction(), detail)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=2.0)


class NedoBackend(PhysicsBackend):
    def __init__(self, *, repo_root: Path | None = None, seed: int = 1, build: str = "dev-nedo",
                 room_min=None, room_max=None, keep_warm: bool = True, pause_burst: float = 0.0) -> None:
        from physics import game_settings as G

        if room_min is None and room_max is None:
            room_lo, room_hi = DEFAULT_ROOM_MIN, DEFAULT_ROOM_MAX
        else:
            room_lo, room_hi = check_room(room_min if room_min is not None else DEFAULT_ROOM_MIN,
                                          room_max if room_max is not None else DEFAULT_ROOM_MAX)
        quant_lo, quant_hi = quant_for_room(room_lo, room_hi)
        self._repo_root = Path(repo_root).resolve() if repo_root is not None else Path(__file__).resolve().parent.parent
        self._seed = int(seed)
        self._settings_home = G
        self._presets = {int(p["id"]): str(p["name"]).lower() for p in ALL_PRESETS
                         if str(p["name"]).lower() in G.VALID_PRESETS}
        self._speed_cap = float(min(G.SPEED_CAP[name] for name in self._presets.values()))
        self._caps = NedoCapabilities(
            backend_name="nedo-gpu", backend_label="NedoBackend (NeDO solver on the GPU)", is_standin=False,
            build=build, tick_hz=60, dt=1.0 / 300.0, substeps_per_frame=5,
            room_min=tuple(room_lo), room_max=tuple(room_hi), quant_min=quant_lo, quant_max=quant_hi,
            tearing="none", presets=tuple(p for p in ALL_PRESETS if int(p["id"]) in self._presets),
            default_preset=1, tools=tuple(t for t in ALL_TOOLS if int(t["id"]) in NEDO_TOOL_IDS),
            anchors=ANCHOR_ORDER, max_verts=20000, max_tris=40000, max_props=4, max_pins=16, max_bodies=1,
            speed_cap=self._speed_cap, impact_min=0.02, charged_throw=None,
            measured=tuple((name, float(value)) for name, value in G.LIMITS.items() if value is not None),
        )
        self._room_min = np.asarray(room_lo, dtype=np.float64)
        self._room_max = np.asarray(room_hi, dtype=np.float64)
        self._keep_warm = bool(keep_warm)
        self._pause_burst = float(pause_burst)
        self._asset: BoopAsset | None = None
        self._sim = None
        self._warm = None
        self._counter = None
        self._torch = None
        self.start_seconds: dict = {}        # what initialize() measured (the kernel compile time is in it)
        self._topo_epoch = 1
        self._default_world()
        self._clear_world_state()

    # ----- lifecycle --------------------------------------------------------

    def capabilities(self) -> BackendCapabilities:
        return self._caps

    def _default_world(self) -> None:
        self._preset = self._caps.default_preset
        self._toughness = 1.0
        self._gravity_mode = "normal"
        self._time_scale = 1.0
        self._reflexes = True
        self._pose_on = True

    def _clear_world_state(self) -> None:
        self._handles: dict[int, _Handle] = {}         # slot -> pin or anchor
        self._grab: _Handle | None = None
        self._next_pin_slot = 0
        self._props: dict[int, _Prop] = {}
        self._next_prop_id = 1
        self._ring: collections.deque = collections.deque(maxlen=RING_SIZE)
        self._events: list[EventRecord] = []
        self._state = STATE_LIMP
        self._scene_dirty = self._topo_dirty = self._vattr_dirty = True
        self._discontinuity_next = True
        self._rollback_next, self._rollback_cause, self._rollback_restored = False, 0, 0
        self._rollback_count = 0
        self._tangled_checks = 0
        self._burst_left = 0
        self._halved_left = 0
        self._ticks = 0
        self._i_self = 0
        self._contact = {}
        self._gpu_mem_mb = 0.0
        self._last_input_seq = 0
        self._last_frame = 0
        self._touching: dict[int, np.ndarray] = {}

    def _start_seconds_file(self) -> Path:
        from physics.paths import cache_dir

        return cache_dir() / "nedo_backend_start.json"

    def _expected_start(self, warm_cache: bool) -> float:
        try:
            known = json.loads(self._start_seconds_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        return float(known.get("warm_cache" if warm_cache else "cold_cache", 20.0 if warm_cache else 150.0))

    def initialize(self, progress_cb: ProgressCallback) -> None:
        started = time.perf_counter()
        progress_cb(0.01, "Loading Boop")
        self._asset = load_boop_asset(self._repo_root)
        import warp as wp

        cache = Path(wp.config.kernel_cache_dir) if wp.config.kernel_cache_dir else None
        warm_cache = bool(cache and cache.is_dir() and any(cache.iterdir()))
        stages = {}
        with _Progress(progress_cb, self._expected_start(warm_cache)) as progress:
            progress.stage("Starting the GPU")
            import torch

            from physics.game_sim import GameSim
            from physics.keepwarm import KeepWarm
            from physics.meshes import load_boop
            from tools.intersections import IntersectionCounter

            self._torch = torch
            G = self._settings_home
            torch.zeros(1, device="cuda")
            stages["gpu"] = time.perf_counter() - started

            progress.stage("Building the solver for Boop")
            name = self._presets[self._preset]
            mesh = load_boop(self._repo_root)
            # Boop starts on the floor at the middle of the room, whatever room the session has.
            middle = 0.5 * (self._room_min + self._room_max)
            self._start_x = self._asset.verts.astype(np.float64) + np.array(
                [middle[0], self._room_min[1] + 0.003, middle[2]])
            self._sim = sim = GameSim(mesh, G.solver_settings(name), positions=self._start_x,
                                      room=(self._room_min, self._room_max))
            self._dt = sim.settings.dt
            self._mass = sim.vertex_mass.double().cpu().numpy()
            self._total_mass = float(self._mass.sum())
            self._radius = float(sim.settings.body_contact_radius)
            stages["build"] = time.perf_counter() - started

            progress.stage("Compiling the GPU kernels (the first start takes the longest)")
            substeps = self._caps.substeps_per_frame
            sim.step(substeps)                            # the kernels compile and the graph is captured here
            torch.cuda.synchronize()
            stages["first_frame"] = time.perf_counter() - started

            progress.stage("Warming up the solver")
            self._counter = IntersectionCounter(sim.surface_faces, mesh.num_verts)
            self._counter.count(sim.positions)
            # Every path that play uses runs once here, so no kernel loads in the first seconds of play.
            ids, weights = gaussian_neighbourhood(self._asset.verts, int(self._asset.surf_ids[0]), G.GRAB["radius"])
            sim.set_handle(GRAB_SLOT, ids, weights, self._start_x[ids[0]], stiffness=1.0, cap=1.0)
            sim.set_box(0, (0.0, 1.0, 0.0), (0.05, 0.05, 0.05), 0.02)
            sim.set_iterations(max(G.K_BURST.values()))
            sim.step(substeps)
            sim.handle_forces()
            sim.clear_handle(GRAB_SLOT)
            sim.clear_box(0)
            for _ in range(20):
                sim.step(substeps)
            sim.read_back()
            self._warm = KeepWarm(enabled=self._keep_warm)
            self._warm.burst(0.05)
            stages["warm_up"] = time.perf_counter() - started

        self._apply_preset()
        self._restore_start()
        total = time.perf_counter() - started
        self.start_seconds = {"total": total, "warm_kernel_cache": warm_cache, "stages": stages}
        try:
            path = self._start_seconds_file()
            known = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            known["warm_cache" if warm_cache else "cold_cache"] = round(total, 2)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(known), encoding="utf-8")
        except OSError:
            pass
        progress_cb(1.0, "Ready")

    def shutdown(self) -> None:
        if self._warm is not None:
            self._warm.close()
            self._warm = None
        self._grab = None
        self._sim = None
        self._counter = None

    def reset_for_seed(self, seed: int, *, busy_cb: BusyCallback) -> None:
        self._seed = int(seed)
        self._default_world()
        self._reset_world()

    # ----- the world --------------------------------------------------------

    def _require(self):
        if self._sim is None or self._asset is None:
            raise RuntimeError("NedoBackend.initialize() has not run")
        return self._sim, self._asset

    def _apply_preset(self) -> None:
        sim, _ = self._require()
        values = self._settings_home.preset_values(self._presets[self._preset])
        self._k_base, self._k_burst = int(values["iterations"]), int(values["burst"])
        sim.set_material(values["young_modulus"])
        sim.set_damping(values["damping_rate"])
        sim.set_iterations(self._k_burst if self._burst_left > 0 else self._k_base)
        sim.set_gravity(GRAVITY[self._gravity_mode])

    def _set_state(self, positions: np.ndarray, velocity: np.ndarray, *, keep_history: bool = False) -> None:
        """Put the body in a new state (world, tet vertex order). The time of the solver stays."""
        sim, _ = self._require()
        sim.set_state(positions, velocity, sim.time, keep_history=keep_history)
        self._x = np.asarray(positions, dtype=np.float32).copy()
        self._v = np.asarray(velocity, dtype=np.float32).copy()
        self._v_before = self._v.copy()
        self._mean_before = self._mean_velocity(self._v)

    def _restore_start(self) -> None:
        self._set_state(self._start_x, np.zeros_like(self._start_x))

    def _reset_world(self) -> None:
        sim, _ = self._require()
        for slot in list(self._handles) + [GRAB_SLOT]:
            sim.clear_handle(slot)
        for prop in self._props.values():
            sim.clear_box(prop.slot)
        self._clear_world_state()
        self._apply_preset()
        self._restore_start()

    def _mean_velocity(self, velocity: np.ndarray) -> np.ndarray:
        return (self._mass[:, None] * velocity).sum(0) / self._total_mass

    def _event(self, kind: int, a: int, b: int, pos, vec=(0.0, 1.0, 0.0), magnitude: float = 0.0,
               param: float = 0.0) -> None:
        self._events.append(EventRecord(type=kind, body=0, a=int(a), b=int(b),
                                        pos=tuple(float(v) for v in pos), vec=tuple(float(v) for v in vec),
                                        magnitude=float(magnitude), param=float(param)))

    def _centre(self) -> np.ndarray:
        return (self._mass[:, None] * self._x).sum(0) / self._total_mass

    def _set_body_state(self, new: int) -> None:
        if new != self._state:
            self._event(EV_STATE, new, self._state, self._centre())
            self._state = new

    # ----- handles: the grab and the pins ------------------------------------

    def _make_handle(self, slot: int, kind: int, surf_index: int, point: np.ndarray, target: np.ndarray,
                     spring: dict, *, ids=None, weights=None) -> _Handle:
        sim, asset = self._require()
        if ids is None:
            ids, weights = gaussian_neighbourhood(asset.verts, int(asset.surf_ids[surf_index]), spring["radius"])
        if len(ids) > 512:                                # the rows of a handle: keep the heaviest
            keep = np.argsort(-weights)[:512]
            ids, weights = ids[keep], weights[keep]
        centre = (weights[:, None] * self._x[ids]).sum(0) / weights.sum()
        handle = _Handle(slot=slot, kind=kind, surf_index=int(surf_index), ids=np.asarray(ids),
                         weights=np.asarray(weights, dtype=np.float32), target=np.asarray(target, dtype=np.float64),
                         offset=(centre - np.asarray(point, dtype=np.float64)),
                         stiffness=float(spring["stiffness"]), cap=float(spring["cap"]),
                         pick_point=np.asarray(point, dtype=np.float64))
        scale = 0.5 if self._halved_left > 0 else 1.0
        sim.set_handle(slot, handle.ids, handle.weights, handle.target + handle.offset,
                       stiffness=scale * handle.stiffness, cap=scale * handle.cap)
        return handle

    def _alloc_pin_slot(self) -> int | None:
        if len(self._handles) >= self._caps.max_pins:
            return None
        for _ in range(self._caps.max_pins):
            slot = self._next_pin_slot
            self._next_pin_slot = (self._next_pin_slot + 1) % self._caps.max_pins
            if slot not in self._handles:
                return slot
        return None

    def _remove_pin(self, slot: int) -> None:
        if self._handles.pop(slot, None) is not None:
            self._sim.clear_handle(slot)

    def _pick(self, inp: ValidatedInput, pick_frame: PickFrame) -> tuple:
        """The picked surface vertex and its position at ``view_frame``, or (None, None)."""
        pos = pick_frame.surf_pos
        if len(pos) == 0:
            return None, None
        if inp.pick_vertex != NO_PICK and inp.pick_epoch == pick_frame.topo_epoch and inp.pick_vertex < len(pos):
            return int(inp.pick_vertex), np.asarray(pos[inp.pick_vertex], dtype=np.float64)
        origin = np.asarray(inp.ray_origin, dtype=np.float64)
        direction = np.asarray(inp.ray_dir, dtype=np.float64)
        along = (pos - origin) @ direction
        apart_sq = ((pos - (origin + along[:, None] * direction)) ** 2).sum(1)
        hit = (along > 0.05) & (apart_sq < PICK_RADIUS * PICK_RADIUS)
        if not hit.any():
            return None, None
        best = int(np.argmin(np.where(hit, along + 4.0 * np.sqrt(apart_sq), 1e9)))
        return best, np.asarray(pos[best], dtype=np.float64)

    def _drag_target(self, inp: ValidatedInput, pick_point: np.ndarray) -> np.ndarray | None:
        origin = np.asarray(inp.ray_origin, dtype=np.float64)
        direction = np.asarray(inp.ray_dir, dtype=np.float64)
        forward = np.asarray(inp.cam_forward, dtype=np.float64)
        slope = float(direction @ forward)
        if abs(slope) < 1e-5:
            return None
        along = float((pick_point + float(inp.depth_offset) * forward - origin) @ forward) / slope
        if along <= 0.0:
            return None
        return np.clip(origin + along * direction, self._room_min + TARGET_MARGIN, self._room_max - TARGET_MARGIN)

    def _snap_pin_target(self, point: np.ndarray) -> np.ndarray:
        snapped = np.array(point, dtype=np.float64)
        for axis in range(3):
            if snapped[axis] - self._room_min[axis] < PIN_WALL_SNAP:
                snapped[axis] = self._room_min[axis] + PIN_WALL_INSET
            elif self._room_max[axis] - snapped[axis] < PIN_WALL_SNAP:
                snapped[axis] = self._room_max[axis] - PIN_WALL_INSET
        return snapped

    def _release_grab(self) -> None:
        if self._grab is not None:
            self._sim.clear_handle(GRAB_SLOT)
            self._grab = None

    def on_client_disconnect(self) -> None:
        if self._sim is not None:
            self._release_grab()

    def set_last_input_seq(self, seq: int) -> None:
        self._last_input_seq = max(self._last_input_seq, int(seq))

    def apply_input(self, inp: ValidatedInput, edges: ButtonEdges, pick_frame: PickFrame, *,
                    allowed_tool: bool) -> None:
        sim, asset = self._require()
        self._last_input_seq = max(self._last_input_seq, int(inp.seq))
        if edges.cancel_pressed:                          # no throw, no anchor
            self._release_grab()
            return
        G = self._settings_home
        if edges.act_pressed and allowed_tool:
            if inp.tool == TOOL_GRAB and self._grab is None:
                vertex, point = self._pick(inp, pick_frame)
                if vertex is not None and vertex < len(asset.surf_ids):
                    self._grab = self._make_handle(GRAB_SLOT, MARKER_GRAB, vertex, point, point, G.GRAB)
                    self._grab.cursor = point.copy()
            elif inp.tool == TOOL_PIN:
                self._toggle_pin(inp, pick_frame)
        if edges.act_held and self._grab is not None:
            target = self._drag_target(inp, self._grab.pick_point)
            if target is not None:
                self._grab.cursor = target
        if edges.act_released and self._grab is not None:
            grab = self._grab
            self._release_grab()
            if inp.modifiers & MOD_SHIFT:                 # an anchor where the grab was: no throw
                slot = self._alloc_pin_slot()
                if slot is not None:
                    anchor = self._make_handle(slot, MARKER_ANCHOR, grab.surf_index, grab.target, grab.target,
                                               G.PIN, ids=grab.ids, weights=grab.weights)
                    anchor.offset = grab.offset           # the anchor holds what the grab held, where it held it
                    sim.move_handle(slot, anchor.target + anchor.offset, snap=True)
                    self._handles[slot] = anchor
            else:                                         # the throw: the body keeps what the spring gave it
                speed = float(np.linalg.norm(self._mean_velocity(self._v)))
                if speed > self._speed_cap:
                    sim.scale_velocity(self._speed_cap / speed)

    def _toggle_pin(self, inp: ValidatedInput, pick_frame: PickFrame) -> None:
        _, asset = self._require()
        vertex, point = self._pick(inp, pick_frame)
        origin = np.asarray(inp.ray_origin, dtype=np.float64)
        direction = np.asarray(inp.ray_dir, dtype=np.float64)
        for slot, pin in list(self._handles.items()):
            if pin.kind != MARKER_PIN:
                continue
            apart = pin.target - origin
            along = float(apart @ direction)
            from_ray = float(np.linalg.norm(apart - along * direction)) if along > 0.05 else 1e9
            from_point = float(np.linalg.norm(pin.target - point)) if vertex is not None else 1e9
            if from_point < PIN_REMOVE_POINT or from_ray < PIN_REMOVE_RAY:
                self._remove_pin(slot)
                self._event(EV_TOOL, TOOL_PIN, 2, pin.target, magnitude=0.45)
                return
        if vertex is None or vertex >= len(asset.surf_ids):
            return
        slot = self._alloc_pin_slot()
        if slot is None:
            return
        target = self._snap_pin_target(point)
        self._handles[slot] = self._make_handle(slot, MARKER_PIN, vertex, point, target, self._settings_home.PIN)
        self._event(EV_TOOL, TOOL_PIN, 0, target, vec=-direction, magnitude=0.85)

    # ----- commands -----------------------------------------------------------

    def apply_command(self, cmd: str, args: dict[str, Any], *, frame: int, busy_cb: BusyCallback) -> CommandOutcome:
        sim, asset = self._require()
        bad = CommandOutcome(ok=False, error="range")
        if "body" in args and args["body"] is not None and int(args["body"]) != 0:
            return bad

        if cmd == "set_preset":
            preset = int(args["preset"])
            if preset not in self._presets:
                return bad
            self._preset = preset
            self._apply_preset()
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "set_toughness":
            value = float(args["value"])
            if not 0.7 <= value <= 1.2:
                return bad
            self._toughness = value
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "set_gravity":
            mode = str(args["mode"])
            if mode not in GRAVITY:
                return bad
            self._gravity_mode = mode
            sim.set_gravity(GRAVITY[mode])
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "set_time_scale":
            value = float(args["value"])
            if not 0.1 <= value <= 1.0:
                return bad
            self._time_scale = value
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "set_reflexes":
            self._reflexes = bool(args.get("on", True))
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "reset":
            self._reset_world()
            return CommandOutcome(ok=True, scene_changed=True, topology_changed=True, vertex_attr_changed=True,
                                  discontinuity=True)
        if cmd == "heal":
            return CommandOutcome(ok=False, error="locked")
        if cmd == "clear_props":
            for prop_id in list(self._props):
                self._remove_prop(prop_id)
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True)
        if cmd == "clear_pins":
            for slot in list(self._handles):
                self._remove_pin(slot)
            return CommandOutcome(ok=True)
        if cmd == "clear_tools":
            self._scene_dirty = True
            return CommandOutcome(ok=True, scene_changed=True, vertex_attr_changed=True)
        if cmd == "second_body":
            if bool(args.get("on", False)):
                return CommandOutcome(ok=False, error="locked")
            return CommandOutcome(ok=True, result={"on": False}, scene_changed=True)

        if cmd == "test_place":
            pos, vel = args.get("pos", [0.0, 0.0, 0.0]), args.get("vel", [0.0, 0.0, 0.0])
            orient = args.get("orient", [0.0, 0.0, 0.0, 1.0])
            if len(pos) != 3 or len(vel) != 3 or len(orient) != 4:
                return bad
            rotation = quat_to_matrix(orient)
            place = np.asarray(pos, dtype=np.float64)
            if bool(args.get("rest", True)):
                positions = asset.verts.astype(np.float64) @ rotation.T + place
            else:
                positions = (self._x.astype(np.float64) - self._centre()) @ rotation.T + place + asset.rest_centre
            velocity = np.tile(self._capped(vel), (len(positions), 1))
            self._set_state(positions, velocity)
            self._discontinuity_next = True
            return CommandOutcome(ok=True, discontinuity=True)
        if cmd == "test_launch":
            vel = args.get("vel", [0.0, 0.0, 0.0])
            if len(vel) != 3:
                return bad
            self._set_state(self._x.astype(np.float64), np.tile(self._capped(vel), (len(self._x), 1)),
                            keep_history=True)
            return CommandOutcome(ok=True)
        if cmd == "test_spawn":
            if not bool(args.get("kinematic", False)):
                return CommandOutcome(ok=False, error="locked")     # dynamic props: the rigid coupling of M3
            prop_id = self._spawn_prop(args)
            if prop_id is None:
                return bad
            return CommandOutcome(ok=True, result={"prop": prop_id}, scene_changed=True)
        if cmd == "test_move_prop":
            prop = self._props.get(int(args.get("prop", -1)))
            if prop is None:
                return bad
            for key, size in (("pos", 3), ("orient", 4), ("vel", 3)):
                if args.get(key) is not None and len(args[key]) != size:
                    return bad
            if args.get("pos") is not None:
                prop.pos = np.asarray(args["pos"], dtype=np.float64)
                sim.move_box(prop.slot, prop.pos)
            if args.get("orient") is not None:
                prop.quat = np.asarray(args["orient"], dtype=np.float64)
                half, rounding = box_of_shape(prop.shape, prop.size, prop.rounding)
                sim.game.set_box(prop.slot, half, rounding, quat_to_matrix(prop.quat).T)
            if args.get("vel") is not None:
                prop.vel = self._capped(args["vel"], self._settings_home.KINEMATIC_SPEED_CAP)
            return CommandOutcome(ok=True)
        if cmd == "test_pin":
            return self._test_pin(args)
        if cmd == "test_vertex_set":
            ids = self._vertex_set(str(args.get("set", "")))
            if len(ids) == 0:
                return bad
            surface = asset.global_to_surf[ids]
            centroid = self._x[ids].mean(0)
            return CommandOutcome(ok=True, result={"vertices": [int(v) for v in surface[surface >= 0]],
                                                   "centroid": [float(v) for v in centroid]})
        if cmd == "test_pose":
            self._pose_on = bool(args.get("on", True))             # no pose rig before M3: the body is limp
            return CommandOutcome(ok=True)
        if cmd == "test_rollback":
            cause = int(args.get("cause", 1))
            if cause not in (1, 2, 3, 4):
                return bad
            restored = self._rollback(cause, frame)
            return CommandOutcome(ok=True, result={"cause": cause, "restored_frame": restored}, discontinuity=True,
                                  rollback=True, rollback_cause=cause)
        return CommandOutcome(ok=False, error="unknown")

    def _capped(self, velocity, cap: float | None = None) -> np.ndarray:
        velocity = np.asarray(velocity, dtype=np.float64)
        cap = self._speed_cap if cap is None else cap
        speed = float(np.linalg.norm(velocity))
        return velocity * (cap / speed) if speed > cap else velocity

    def _vertex_set(self, name: str) -> np.ndarray:
        _, asset = self._require()
        if name in asset.vertex_sets:
            return asset.vertex_sets[name]
        if name in asset.part_names:
            return np.unique(asset.tets[asset.tet_part == asset.part_names.index(name)].reshape(-1)).astype(np.int32)
        return np.zeros(0, dtype=np.int32)

    def _test_pin(self, args: dict) -> CommandOutcome:
        _, asset = self._require()
        bad = CommandOutcome(ok=False, error="range")
        slot = int(args.get("slot", 0))
        weight = float(args.get("weight", 1.0))
        if not 0 <= slot < self._caps.max_pins or weight < 0.0:
            return bad
        if weight == 0.0:
            self._remove_pin(slot)
            return CommandOutcome(ok=True)
        target = args.get("target")
        if target is None or len(target) != 3:
            return bad
        target = np.asarray(target, dtype=np.float64)
        pin = self._settings_home.PIN
        spring = {**pin, "stiffness": pin["stiffness"] * min(1.0, weight)}
        self._remove_pin(slot)
        if args.get("set") is not None:
            ids = self._vertex_set(str(args["set"]))
            if len(ids) == 0:
                return bad
            surface = asset.global_to_surf[ids]
            surface = surface[surface >= 0]
            point = self._x[ids].mean(0).astype(np.float64)
            self._handles[slot] = self._make_handle(slot, MARKER_PIN, int(surface[0]) if len(surface) else 0, point,
                                                    target, spring, ids=ids.astype(np.int64),
                                                    weights=np.ones(len(ids), dtype=np.float32))
        elif args.get("vertex") is not None:
            vertex = int(args["vertex"])
            if not 0 <= vertex < len(asset.surf_ids):
                return bad
            point = self._x[asset.surf_ids[vertex]].astype(np.float64)
            self._handles[slot] = self._make_handle(slot, MARKER_PIN, vertex, point, target, spring)
        else:
            return bad
        return CommandOutcome(ok=True)

    # ----- kinematic props ------------------------------------------------------

    def _spawn_prop(self, args: dict) -> int | None:
        sim, _ = self._require()
        used = {prop.slot for prop in self._props.values()}
        free = [slot for slot in range(self._caps.max_props) if slot not in used]
        kind = int(args.get("kind", 4))
        if not free or not 0 <= kind <= 4:
            return None
        shape = args.get("shape") if args.get("shape") in ("sphere", "box", "capsule") else PROP_DEFAULTS["shape"]
        size = args.get("size")
        size = tuple(max(0.01, float(v)) for v in size[:3]) if size is not None else PROP_DEFAULTS["size"]
        size = size + (0.0,) * (3 - len(size))
        rounding = float(PROP_DEFAULTS["round"] if args.get("round") is None else max(0.0, args["round"]))
        half, rounding = box_of_shape(shape, size, rounding)
        orient = args.get("orient")
        quat = np.asarray(orient if orient is not None and len(orient) == 4 else [0.0, 0.0, 0.0, 1.0], dtype=np.float64)
        prop = _Prop(prop_id=self._next_prop_id, slot=free[0], kind=kind, shape=shape, size=size, rounding=rounding,
                     colour=PROP_DEFAULTS["colour"],
                     pos=np.asarray(args.get("pos") or [0.3, 0.4, 0.05], dtype=np.float64), quat=quat,
                     vel=self._capped(args.get("vel") or [0.0, 0.0, 0.0], self._settings_home.KINEMATIC_SPEED_CAP))
        self._next_prop_id = 1 if self._next_prop_id >= 65535 else self._next_prop_id + 1
        sim.set_box(prop.slot, prop.pos, half, rounding, quat_to_matrix(quat).T)
        self._props[prop.prop_id] = prop
        self._scene_dirty = True
        self._events.append(EventRecord(type=EV_PROP_SPAWN, body=0xFF, a=prop.prop_id, b=0,
                                        pos=tuple(float(v) for v in prop.pos), vec=(0.0, 1.0, 0.0), magnitude=0.0,
                                        param=0.0))
        return prop.prop_id

    def _remove_prop(self, prop_id: int) -> None:
        prop = self._props.pop(prop_id, None)
        if prop is not None:
            self._sim.clear_box(prop.slot)
            self._events.append(EventRecord(type=EV_PROP_REMOVE, body=0xFF, a=prop_id, b=0,
                                            pos=tuple(float(v) for v in prop.pos), vec=(0.0, 1.0, 0.0),
                                            magnitude=0.0, param=0.0))

    # ----- the runtime policies (specification section 12) ----------------------

    def _rollback(self, cause: int, frame: int) -> int:
        sim, _ = self._require()
        self._rollback_count += 1
        restored = max(0, int(frame) - 1)
        if self._ring:
            restored, positions, velocity = self._ring[-1]
            self._set_state(positions.astype(np.float64), 0.5 * velocity.astype(np.float64))
        elif np.isfinite(self._x).all() and np.isfinite(self._v).all():
            self._set_state(self._x.astype(np.float64), 0.5 * self._v.astype(np.float64))
        else:
            self._restore_start()
        self._burst_left, self._halved_left = BURST_SUBSTEPS, HALVED_SUBSTEPS
        sim.set_iterations(self._k_burst)
        self._scale_handles(0.5)
        self._tangled_checks = 0
        self._discontinuity_next = True
        self._rollback_next, self._rollback_cause, self._rollback_restored = True, int(cause), int(restored)
        self._event(EV_ROLLBACK, cause, restored, self._centre())
        return int(restored)

    def _scale_handles(self, scale: float) -> None:
        handles = list(self._handles.values()) + ([self._grab] if self._grab is not None else [])
        for handle in handles:
            self._sim.set_handle_strength(handle.slot, scale * handle.stiffness, scale * handle.cap)

    def _after_restore_countdown(self, substeps: int) -> None:
        if self._halved_left > 0:
            self._halved_left -= substeps
            if self._halved_left <= 0:
                self._halved_left = 0
                self._scale_handles(1.0)
        if self._burst_left > 0:
            self._burst_left -= substeps
            if self._burst_left <= 0:
                self._burst_left = 0
                self._sim.set_iterations(self._k_base)

    def _health(self, frame: int) -> None:
        """After a tick: NaN and runaway at once, the tangle check and the
        ring of healthy states every ``CHECK_EVERY`` ticks."""
        sim = self._sim
        finite = bool(np.isfinite(self._x).all() and np.isfinite(self._v).all())
        if not finite:
            self._rollback(ROLLBACK_NAN, frame)
            return
        if float(np.sqrt((self._v.astype(np.float64) ** 2).sum(1).max())) > self._settings_home.RUNAWAY_SPEED:
            self._rollback(ROLLBACK_RUNAWAY, frame)
            return
        if self._ticks % CHECK_EVERY:
            return
        self._i_self = int(self._counter.count(sim.positions))
        self._contact = sim.contact_stats()
        self._gpu_mem_mb = float(self._torch.cuda.memory_allocated()) / 2 ** 20
        if self._i_self == 0:
            self._tangled_checks = 0
            self._ring.append((int(frame), self._x.copy(), self._v.copy()))
            return
        self._tangled_checks += 1
        if self._tangled_checks >= 2:
            self._rollback(ROLLBACK_TANGLE, frame)

    def _impacts(self, tick_dt: float, handle_impulse: np.ndarray) -> None:
        """One impact event for each room plane that took an impulse in this
        tick: the change of the body's momentum that gravity and the handles
        do not explain, split by axis."""
        mean = self._mean_velocity(self._v)
        gravity = np.asarray(GRAVITY[self._gravity_mode])
        impulse = self._total_mass * (mean - self._mean_before - gravity * tick_dt) - handle_impulse
        self._touching = {}
        for (axis, upper), plane in PLANE_IDS.items():
            gap = (self._room_max[axis] - self._x[:, axis]) if upper else (self._x[:, axis] - self._room_min[axis])
            touching = np.nonzero(gap < self._radius + 0.001)[0]
            if len(touching) == 0:
                continue
            self._touching[plane] = touching
            inward = -1.0 if upper else 1.0
            pushed = float(impulse[axis]) * inward
            approach = float(max(0.0, (-inward * self._v_before[touching, axis]).max()))
            if pushed >= self._caps.impact_min and approach >= IMPACT_MIN_SPEED:
                normal = np.zeros(3)
                normal[axis] = inward
                self._events.append(EventRecord(
                    type=EV_IMPACT, body=0, a=soft_party(0, 0), b=plane_party(plane),
                    pos=tuple(float(v) for v in self._x[touching].mean(0)), vec=tuple(float(v) for v in normal),
                    magnitude=pushed, param=approach))
        self._mean_before = mean
        self._v_before = self._v.copy()

    # ----- the tick -----------------------------------------------------------

    def step(self, substeps: int, dt: float, frame: int, sim_time: float, *, busy_cb: BusyCallback) -> TickOutput:
        sim, asset = self._require()
        self._last_frame = int(frame)
        substeps = max(0, int(substeps))
        tick_dt = substeps * self._dt
        if substeps > 0:
            self._ticks += 1
            for prop in self._props.values():             # kinematic props move at their velocity
                if prop.vel.any():
                    prop.pos = prop.pos + prop.vel * tick_dt
                    sim.move_box(prop.slot, prop.pos)
            grab = self._grab
            if grab is not None and grab.cursor is not None:  # the target follows the cursor, no faster than the cap
                move = grab.cursor - grab.target
                reach = self._speed_cap * tick_dt
                distance = float(np.linalg.norm(move))
                grab.target = grab.target + (move if distance <= reach else move * (reach / distance))
                sim.move_handle(GRAB_SLOT, grab.target + grab.offset)
            warm = self._warm
            with warm.frame():
                if self._pause_burst > 0.0 and warm.last_gap > warm.idle_after:
                    busy_cb(True, "Waking the GPU", int(1000 * self._pause_burst))
                    warm.burst(self._pause_burst)
                    busy_cb(False, "Ready", 0)
                sim.step(substeps)
                self._x, self._v = sim.read_back()
                handles_on = bool(self._handles) or self._grab is not None
                handle_impulse = sim.handle_forces().sum(0) * tick_dt if handles_on else np.zeros(3)
                self._health(frame)
            self._after_restore_countdown(substeps)
            if not self._rollback_next:
                self._impacts(tick_dt, handle_impulse)
            speed = float(np.linalg.norm(self._mean_velocity(self._v)))
            if self._grab is not None:
                self._set_body_state(STATE_HELD)
            elif not self._touching and not self._handles and speed > AIRBORNE_SPEED:
                self._set_body_state(STATE_AIRBORNE)
            else:
                self._set_body_state(STATE_LIMP)
        return self._output()

    def _output(self) -> TickOutput:
        sim, asset = self._require()
        surface = np.ascontiguousarray(self._x[asset.surf_ids], dtype=np.float32)
        anchors = (self._x[asset.anchor_tet_verts] * asset.anchor_bary[:, :, None]).sum(1).astype(np.float32)
        support = 1 if self._gravity_mode == "flip" else 0
        flags = (BODY_FLAG_GRABBED if self._grab is not None else 0) | \
            (BODY_FLAG_SUPPORT if support in self._touching and self._gravity_mode != "zero" else 0)
        speed = float(np.linalg.norm(self._mean_velocity(self._v)))
        bodies = [BodyRecord(body=0, state=self._state, preset=self._preset, flags=flags, tear_progress=0.0,
                             core_speed=speed, n_pieces=1, core_piece=0)]
        props = []
        for prop in self._props.values():
            props.append(PropRecord(prop=prop.prop_id, kind=prop.kind,
                                    flags=PROP_FLAG_HELD | (PROP_FLAG_NEW if prop.is_new else 0),
                                    pos=tuple(float(v) for v in prop.pos), quat=tuple(float(v) for v in prop.quat)))
            prop.is_new = False
        markers = []
        handles = ([self._grab] if self._grab is not None else []) + list(self._handles.values())
        for handle in handles:
            point = surface[handle.surf_index]
            markers.append(MarkerRecord(slot=0 if handle.kind == MARKER_GRAB else handle.slot, kind=handle.kind,
                                        point=tuple(float(v) for v in point),
                                        target=tuple(float(v) for v in handle.target)))
        topology = self.get_topology() if self._topo_dirty else None
        vertex_attr = self.get_vertex_attr() if self._vattr_dirty else None
        out = TickOutput(
            topo_epoch=self._topo_epoch, pos=surface, anchors=anchors, bodies=bodies, props=props, markers=markers,
            events=self._events, topology=topology, topo_diff=None, vertex_attr=vertex_attr,
            scene_changed=self._scene_dirty, discontinuity=self._discontinuity_next, rollback=self._rollback_next,
            rollback_cause=self._rollback_cause, rollback_restored_frame=self._rollback_restored,
            k_iters=int(sim.iterations), k_burst=self._burst_left > 0, i_self=self._i_self,
            contact_pairs=int(self._contact.get("graph_vt_count", 0) + self._contact.get("graph_ee_count", 0)),
            contact_rows=int(self._contact.get("vt_total", 0) + self._contact.get("ee_total", 0)),
            dat_refreshes=0, overflows=0, grace_pairs=0, gpu_mem_mb=self._gpu_mem_mb,
        )
        self._events = []
        self._topo_dirty = self._vattr_dirty = self._scene_dirty = False
        self._discontinuity_next = False
        self._rollback_next, self._rollback_cause, self._rollback_restored = False, 0, 0
        return out

    # ----- messages -------------------------------------------------------------

    def get_topology(self, *, resync: bool = False) -> TopologyMsg:
        _, asset = self._require()
        count = len(asset.surf_ids)
        return TopologyMsg(
            topo_epoch=self._topo_epoch, n_bodies=1, tri=asset.surf_tris,
            rest_pos=np.ascontiguousarray(asset.verts[asset.surf_ids]), weld=np.arange(count, dtype=np.uint32),
            piece=np.zeros(count, dtype=np.uint16), body=np.zeros(count, dtype=np.uint8), part=asset.surf_part,
            tri_material=np.zeros(len(asset.surf_tris), dtype=np.uint8), flags=1 if resync else 0)

    def get_vertex_attr(self) -> VertexAttrMsg:
        _, asset = self._require()
        return VertexAttrMsg(topo_epoch=self._topo_epoch, attrs=np.zeros((len(asset.surf_ids), 4), dtype=np.uint8))

    def get_scene_state(self) -> BackendSceneState:
        asset = self._asset
        props = [{"id": p.prop_id, "kind": p.kind, "shape": p.shape, "size": [float(v) for v in p.size],
                  "round": float(p.rounding), "colour": p.colour} for p in self._props.values()]
        return BackendSceneState(
            preset=self._preset, toughness=self._toughness, gravity_mode=self._gravity_mode,
            time_scale=self._time_scale, gravity=GRAVITY[self._gravity_mode],
            bodies=[{"id": 0, "kind": "buddy", "anchor_first": 0}],
            parts=list(asset.part_names) if asset is not None else [], props=props, sticky_surfaces=[],
            reflexes=self._reflexes, mood=[])

    def compute_metrics(self, frame: int, sim_time: float, frame_ms: float) -> dict[str, Any]:
        sim, asset = self._require()
        x, v = self._x.astype(np.float64), self._v.astype(np.float64)
        finite = bool(np.isfinite(x).all() and np.isfinite(v).all())
        depth = max(0.0, float(np.maximum(self._room_min - x, x - self._room_max).max())) if finite else 0.0
        volumes = _signed_volumes(x, asset.tets) if finite else np.zeros(1)
        gravity = np.asarray(GRAVITY[self._gravity_mode])
        up = -gravity / np.linalg.norm(gravity) if gravity.any() else np.array([0.0, 1.0, 0.0])
        head = (x[asset.anchor_tet_verts[0]] * asset.anchor_bary[0][:, None]).sum(0)
        head_height = float(head[1] - self._room_min[1]) if up[1] >= 0 else float(self._room_max[1] - head[1])
        # The core's up axis: from the centre of the pelvis to the centre of the chest.
        spine = x[asset.vertex_sets["chest"]].mean(0) - x[asset.vertex_sets["pelvis"]].mean(0)
        spine = spine / max(1e-9, float(np.linalg.norm(spine)))
        upright = bool(head_height >= 0.85 * asset.rest_head_y and float(spine @ up) >= math.cos(math.radians(15.0)))
        speed_sq = (v * v).sum(1)
        i_self = int(self._counter.count(sim.positions)) if finite else 0
        stats = sim.contact_stats()
        return {
            "i_self": i_self, "i_self_grace": 0, "depth_mm": round(1000.0 * depth, 4), "depth_prop_mm": 0.0,
            "inverted": int((volumes <= 0.0).sum()),
            "volume_ratio": [round(float(volumes.sum()) / asset.rest_volume, 4)],
            "upright": [upright], "head_height": [round(head_height, 4)],
            "ke": [round(float(0.5 * (self._mass * speed_sq).sum()), 5)], "ke_props": {},
            "max_speed": round(float(np.sqrt(speed_sq.max())), 4), "tear_progress": 0.0, "seam_gap_max_mm": 0.0,
            "grace_pairs": 0, "grace_s_min_mm": 0.0, "n_pieces": 1,
            "contact_rows": int(stats.get("vt_total", 0) + stats.get("ee_total", 0)),
            "contact_pairs": int(stats.get("graph_vt_count", 0) + stats.get("graph_ee_count", 0)),
            "k_iters": int(sim.iterations), "rollbacks": self._rollback_count, "nan": not finite,
            "step_ratio": 1.0, "gpu_mem_mb": round(float(self._torch.cuda.memory_allocated()) / 2 ** 20, 1),
        }
