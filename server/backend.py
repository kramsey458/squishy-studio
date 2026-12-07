"""Physics backend contract between the server shell and a physics engine.

This file is the boundary between ``server/`` (transport, pacing, protocol
encoding, security, command log, unlocks, mailbox) and any simulation engine
(``ToyBackend`` today, Fable's ``NedoBackend`` over ``physics/sim.py`` +
``GameEnergy`` + MuJoCo next).

Units & Coordinate Frame
------------------------
- Units: metres (m), seconds (s), kilograms (kg), newtons (N), impulses (N·s).
- Coordinate system: right-handed, **+Y up**, room centred on ``x = z = 0``
  with floor at ``y = 0``: ``x in [-1.2, 1.2]``, ``y in [0, 1.5]``,
  ``z in [-0.8, 0.8]``.
- **WORLD coordinates everywhere.** Neither the shell nor the client ever sees
  solver-local coordinates or the co-moving frame of ``physics/sim.py``.
  ``NedoBackend`` converts via ``Sim.positions``, ``Sim.velocity``,
  ``Sim.set_state``, and shifts ``GameEnergy`` targets/planes/props by
  ``Sim.frame`` inside each substep (see ``docs/M0_BENCHMARKS.md`` §13).
- Quaternions: ``(x, y, z, w)`` unit length, local-to-world, shape frame at
  the geometric centre, capsule axis along local **+Y**. (MuJoCo uses w-first
  quaternions and Z-axis capsules; the backend converts before returning.)

Threading Contract
------------------
- ``capabilities()`` returns an immutable ``BackendCapabilities`` descriptor
  and is safe to read from any thread after construction.
- **Every other method** (``initialize``, ``apply_input``, ``apply_command``,
  ``on_client_disconnect``, ``reset_for_seed``, ``step``, ``get_topology``,
  ``get_vertex_attr``, ``get_scene_state``, ``compute_metrics``, ``shutdown``)
  is called exclusively from **ONE dedicated simulation thread** (or the caller
  thread in synchronous in-process ``ServerCore`` tests).
- CUDA contexts, Warp modules, and captured CUDA graphs created inside
  ``initialize()`` therefore stay bound to the exact thread that calls
  ``step()``.
- The network/asyncio event loop NEVER calls into the backend directly and
  NEVER blocks waiting on a GPU frame.

Array Ownership
---------------
- Arrays returned in ``TickOutput``, ``TopologyMsg``, ``TopoDiffMsg``, and
  ``VertexAttrMsg`` MUST remain valid and unmodified until the next call to
  ``step()`` or a mutating command on the simulation thread.
- The server shell immediately copies or serialises any array that crosses
  threads (into the 1-slot snapshot mailbox or the 16-frame pick history ring),
  so the backend is free to reuse its host staging buffers on the next tick.
- Conversely, ``PickFrame.surf_pos`` passed into ``apply_input()`` is owned by
  the shell and MUST be treated as read-only by the backend.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .protocol import (
    ALL_PRESETS,
    ALL_TOOLS,
    ANCHOR_ORDER,
    DEFAULT_QUANT_MAX,
    DEFAULT_QUANT_MIN,
    DEFAULT_ROOM_MAX,
    DEFAULT_ROOM_MIN,
    BodyRecord,
    EventRecord,
    MarkerRecord,
    PropRecord,
    TopoDiffMsg,
    TopologyMsg,
    VertexAttrMsg,
)

# Called during initialize() to stream loading progress (0.0 .. 1.0, detail text)
ProgressCallback = Callable[[float, str], None]

# Called before/after any pause > 100 ms during play (graph recapture, buffer growth).
# Pass (True, detail, expected_ms) before the pause and (False, "Ready", 0) after.
BusyCallback = Callable[[bool, str, int], None]


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    """Immutable metadata published in ``HELLO`` and ``/healthz``."""

    backend_name: str  # e.g. "toy-cpu" or "nedo-gpu"
    backend_label: str  # human-readable description
    is_standin: bool  # True for ToyBackend, False for real GPU solver
    build: str = "dev"
    tick_hz: int = 60
    dt: float = 1.0 / 300.0
    substeps_per_frame: int = 5
    room_min: tuple[float, float, float] = DEFAULT_ROOM_MIN
    room_max: tuple[float, float, float] = DEFAULT_ROOM_MAX
    quant_min: tuple[float, float, float] = DEFAULT_QUANT_MIN
    quant_max: tuple[float, float, float] = DEFAULT_QUANT_MAX
    tearing: str = "none"  # "none" | "A" | "B-fine" | "B"
    presets: tuple[dict[str, Any], ...] = ALL_PRESETS
    default_preset: int = 1
    tools: tuple[dict[str, Any], ...] = ALL_TOOLS
    anchors: tuple[str, ...] = ANCHOR_ORDER
    max_verts: int = 20000
    max_tris: int = 40000
    max_props: int = 32
    max_pins: int = 16
    max_bodies: int = 4
    speed_cap: float = 8.5
    impact_min: float = 0.02
    # Charged throw constants for HELLO.charged_throw (docs/PROTOCOL.md section 8), or None
    charged_throw: dict[str, Any] | None = None
    # Limits of the physics for the progress ramp (HELLO.limits, docs/PROTOCOL.md section 9).
    # A physical upgrade never passes them. None: the backend does not say (the upgrade is off).
    prop_speed_max_mps: float | None = None  # fastest a thrown toy may fly
    body_speed_max_mps: float | None = None  # fastest Boop may fly after a throw
    prop_mass_max_kg: float | None = None  # heaviest a toy may be
    range_launch_max_mps: float | None = None  # fastest launch of the Range's slingshot (passes gate G4)

    @property
    def tool_ids(self) -> frozenset[int]:
        return frozenset(int(t["id"]) for t in self.tools)

    @property
    def preset_ids(self) -> frozenset[int]:
        return frozenset(int(p["id"]) for p in self.presets)

    def limits_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "max_verts": self.max_verts,
            "max_tris": self.max_tris,
            "max_props": self.max_props,
            "max_pins": self.max_pins,
            "max_bodies": self.max_bodies,
        }
        for key in ("prop_speed_max_mps", "body_speed_max_mps", "prop_mass_max_kg", "range_launch_max_mps"):
            val = getattr(self, key)
            if val is not None:
                out[key] = float(val)
        return out


@dataclass(frozen=True, slots=True)
class ValidatedInput:
    """Sanitised ``INPUT`` message (§1.1, §3.1) in world coordinates.

    Guaranteed by the shell before reaching ``apply_input()``:
    - All floats are finite.
    - ``ray_dir`` and ``cam_forward`` are unit vectors (length == 1).
    - ``depth_offset`` is clamped to ``[-3.0, +3.0]`` metres.
    """

    seq: int
    client_ms: int
    ray_origin: tuple[float, float, float]
    ray_dir: tuple[float, float, float]
    cam_forward: tuple[float, float, float]
    depth_offset: float
    buttons: int
    modifiers: int
    tool: int
    view_frame: int
    pick_vertex: int
    pick_epoch: int


@dataclass(frozen=True, slots=True)
class ButtonEdges:
    """Rising/falling button edges computed against the previous ``INPUT`` (§3.1)."""

    act_pressed: bool
    act_held: bool
    act_released: bool
    cancel_pressed: bool


@dataclass(frozen=True, slots=True)
class PropPose:
    """Stored world-space prop pose for ``view_frame`` ray-picking (§3.1)."""

    prop_id: int
    kind: int
    shape: str
    size: tuple[float, float, float]
    pos: tuple[float, float, float]
    quat: tuple[float, float, float, float]  # (x, y, z, w)


@dataclass(frozen=True, slots=True)
class PickFrame:
    """Historical surface positions and prop poses at ``INPUT.view_frame`` (§3.1).

    The shell keeps at least the last 16 frames. If ``view_frame`` is older
    than the ring buffer or from another topology epoch, ``PickFrame`` holds
    the latest tick's state instead. Read-only.
    """

    frame: int
    topo_epoch: int
    surf_pos: np.ndarray  # (n_verts, 3) float32, world metres, read-only
    props: tuple[PropPose, ...]


@dataclass(slots=True)
class CommandOutcome:
    """Result of a backend-handled ``COMMAND``."""

    ok: bool = True
    error: str | None = None  # "locked" | "range" | "unknown" | "busy"
    result: dict[str, Any] = field(default_factory=dict)
    scene_changed: bool = False
    topology_changed: bool = False
    vertex_attr_changed: bool = False
    discontinuity: bool = False
    rollback: bool = False
    rollback_cause: int = 0
    events: list[EventRecord] = field(default_factory=list)


@dataclass(slots=True)
class BackendSceneState:
    """Backend-owned portion of ``SCENE`` (§2.6) plus live physics settings."""

    preset: int
    toughness: float
    gravity_mode: str  # "normal" | "flip" | "zero"
    time_scale: float
    gravity: tuple[float, float, float]
    bodies: list[dict[str, Any]]  # [{"id": 0, "kind": "buddy", "anchor_first": 0}, ...]
    parts: list[str]
    props: list[dict[str, Any]]  # [{"id", "kind", "shape", "size", "round", "colour"}, ...]
    sticky_surfaces: list[int]
    reflexes: bool = True
    mood: list[dict[str, Any]] = field(default_factory=list)
    # The room builder (docs/PROTOCOL.md section 11): the live room box and the placed pieces
    room: dict[str, Any] | None = None
    pieces: list[dict[str, Any]] | None = None


@dataclass(slots=True)
class TickOutput:
    """Everything produced by one ``backend.step(...)`` call in world space."""

    topo_epoch: int
    pos: np.ndarray  # (n_verts, 3) float32, world metres, topology order
    anchors: np.ndarray  # (n_anchors, 3) float32, world metres
    bodies: list[BodyRecord]
    props: list[PropRecord] = field(default_factory=list)
    markers: list[MarkerRecord] = field(default_factory=list)
    events: list[EventRecord] = field(default_factory=list)

    # Optional structural updates produced during this tick
    topology: TopologyMsg | None = None
    topo_diff: TopoDiffMsg | None = None
    vertex_attr: VertexAttrMsg | None = None
    scene_changed: bool = False

    # Tick-level flags
    discontinuity: bool = False
    rollback: bool = False
    rollback_cause: int = 0  # 1 tangle, 2 NaN, 3 runaway, 4 stretch
    rollback_restored_frame: int = 0

    # Per-tick solver telemetry (aggregated by the shell for STATS & METRICS)
    k_iters: int = 0
    k_burst: bool = False
    i_self: int = 0
    contact_pairs: int = 0
    contact_rows: int = 0
    dat_refreshes: int = 0
    overflows: int = 0
    grace_pairs: int = 0
    gpu_mem_mb: float = 0.0


class PhysicsBackend(ABC):
    """Minimal complete contract between the server shell and a physics engine."""

    @abstractmethod
    def capabilities(self) -> BackendCapabilities:
        """Return immutable backend capabilities. Safe to call from any thread."""

    @abstractmethod
    def initialize(self, progress_cb: ProgressCallback) -> None:
        """Build solver state, compile kernels, capture CUDA graphs.

        Runs once on the dedicated simulation thread while HTTP/WS are already
        serving ``phase: "loading"``. Call ``progress_cb(fraction, detail)`` as
        stages complete.
        """

    @abstractmethod
    def shutdown(self) -> None:
        """Release GPU/native resources on the dedicated simulation thread."""

    @abstractmethod
    def apply_input(
        self,
        inp: ValidatedInput,
        edges: ButtonEdges,
        pick_frame: PickFrame,
        *,
        allowed_tool: bool,
    ) -> None:
        """Apply one sanitised ``INPUT`` before the next tick starts.

        - Called in exact ``seq`` order on the simulation thread.
        - If ``edges.cancel_pressed`` is True, cancel any active grab/prop/ray/
          blade with zero throw velocity and no anchor (§3.1).
        - If ``allowed_tool`` is False, ignore new ``act_pressed`` starts for
          ``inp.tool``; ongoing holds/releases for an already-active action and
          ``cancel_pressed`` still apply.
        - All picking MUST use ``pick_frame`` (positions/props at ``view_frame``).
        """

    @abstractmethod
    def apply_command(
        self,
        cmd: str,
        args: dict[str, Any],
        *,
        frame: int,
        busy_cb: BusyCallback,
    ) -> CommandOutcome:
        """Execute one physics/world command on the simulation thread.

        Shell-level commands (``set_debug``, ``resync``, ``client_stats``,
        ``set_sandbox``, ``restore_unlocks``, ``test_pause``, ``test_step``,
        ``test_metrics``, ``test_shutdown``, ``test_seed``) are handled by the
        shell (with ``test_seed`` invoking ``reset_for_seed``).

        The backend handles:
        - Normal: ``set_preset``, ``set_toughness``, ``set_gravity``,
          ``set_time_scale``, ``reset``, ``heal``, ``clear_props``,
          ``clear_pins``, ``clear_tools``, ``second_body``.
        - Test (already gated by ``--test-commands`` in the shell):
          ``test_place``, ``test_launch``, ``test_spawn``, ``test_move_prop``,
          ``test_pin``, ``test_vertex_set``, ``test_pose``, ``test_rollback``.
        """

    @abstractmethod
    def on_client_disconnect(self) -> None:
        """Release all client-held controls on disconnect or replacement (§1.6).

        Must release: grab (no anchor, no throw), held prop or bat (zero
        velocity; bat removed), active rays, blade path. Pins, anchors,
        emitters and sticky planes MUST remain.
        """

    @abstractmethod
    def reset_for_seed(self, seed: int, *, busy_cb: BusyCallback) -> None:
        """Reseed all backend RNGs and reset world + physics settings to defaults."""

    @abstractmethod
    def step(
        self,
        substeps: int,
        dt: float,
        frame: int,
        sim_time: float,
        *,
        busy_cb: BusyCallback,
    ) -> TickOutput:
        """Advance ``substeps`` substeps of ``dt`` seconds on the sim thread.

        - ``substeps == 0`` is legal (deep slow motion) and must return a valid
          ``TickOutput`` reflecting the current state without stepping physics.
        - Must never mutate ``PickFrame`` or raise on recoverable physics
          faults (NaN/runaway/tangle should trigger rollback per §12).
        - Uncaught exceptions are caught by the shell and reported to the
          client as ``STATUS {"phase": "error"}``.
        """

    @abstractmethod
    def get_topology(self, *, resync: bool = False) -> TopologyMsg:
        """Return the current full ``TOPOLOGY`` message."""

    @abstractmethod
    def get_vertex_attr(self) -> VertexAttrMsg:
        """Return the current ``VERTEX_ATTR`` message."""

    @abstractmethod
    def get_scene_state(self) -> BackendSceneState:
        """Return the current backend-owned ``SCENE`` fields."""

    @abstractmethod
    def compute_metrics(
        self, frame: int, sim_time: float, frame_ms: float
    ) -> dict[str, Any]:
        """Compute §2.8 ``METRICS`` dictionary (test mode only).

        Timed separately by the shell so its wall time goes in ``metrics_ms``
        and never pollutes ``frame_ms``.
        """
