"""A small wrapper that builds and steps the vendored NeDO solver.

It uses released energies only (tet elasticity, self contact, collider
contact). ``GameEnergy`` (M1) is not part of this file.

Vertex order: the solver runs in Morton order for cache locality (as the
released ``infer.py`` does). Everything this wrapper takes or returns is in
the ORIGINAL order of the scene's mesh.
"""
from __future__ import annotations

import copy
import math
from dataclasses import asdict, dataclass, field, replace
from typing import Callable

import numpy as np
import torch

from . import paths  # noqa: F401  (also puts third_party/nedo on sys.path)
from .frame import FRAME_VELOCITIES, MovingFrame
from .meshes import TetMesh

from nedo.collision.topology import morton_mesh_permutation  # noqa: E402
from nedo.config import (  # noqa: E402
    PhysicsConfig, SolverConfig, TetMaterial, inference_weights, load_checkpoint,
)
from nedo.model import TetModelBuilder  # noqa: E402
from nedo.nn.network import LearnedOptimizer  # noqa: E402
from nedo.solver.solver import Solver  # noqa: E402
from nedo.state import Control, State  # noqa: E402

__all__ = ["SimSettings", "ColliderPart", "SceneSpec", "Sim", "FRAME_DT", "load_network", "box_part",
           "make_sim"]

FRAME_DT = 1.0 / 60.0


@dataclass(frozen=True)
class SimSettings:
    """Everything that is frozen when the CUDA graph is captured (fact 7)."""

    # time stepping
    dt: float = 1.0 / 300.0
    iterations: int = 15
    # contact detection and DAT
    dat: bool = True
    query_radius: float = 0.005
    dat_gamma: float = 0.85
    rest_exclusion_radius: float = 0.0025
    filter_rings: int = 2
    predictor_gravity: bool = True
    cuda_graph: bool = True
    reuse_contacts: bool = True
    # physics
    gravity: float = 9.81
    damping_rate: float = 0.0
    body_contact_radius: float = 0.002
    body_contact_stiffness: float = 1000.0
    self_contact_radius: float = 0.002
    self_contact_stiffness: float = 1000.0
    friction_eps: float = 0.01
    # material
    young_modulus: float = 100000.0
    poisson_ratio: float = 0.4
    density: float = 1000.0
    friction: float = 0.6
    lame_shift: bool = True
    # Floor of the optimizer's step scale, metres. None = upstream (exp(-20) m = 2e-9 m). That is below the
    # resolution of float32 at 1 m (1.2e-7 m): at the upstream floor an update changes no position, the
    # optimizer gets no answer to its step and stays at the floor (third_party/nedo/PATCHES.md).
    step_scale_floor: float | None = 1.0e-6
    # Solve in a frame that moves with the body (``physics/frame.py`` says what is exact in it and what is
    # not). A throw across the room then costs no contact re-detection for its rigid motion.
    comoving: bool = True
    # The velocity that the co-moving frame follows. "mean": the mass-weighted mean velocity. "midrange": the
    # middle of the range of the vertex velocities on each axis. "robust": the middle of their 2nd and 98th
    # percentile. In a wall hit a part of the body has stopped and a part still flies: the largest speed of a
    # vertex in the frame sets the number of DAT refreshes, and the middle of the range makes it smallest.
    frame_velocity: str = "mean"
    # The grid build of a self-contact refresh (third_party/nedo/PATCHES.md, attempt 4 of M1). The table has
    # grid_side^3 cells (a power of 2; upstream 64) and wraps, so its size changes no pair. "scatter" puts the
    # primitives in their cells with one kernel in place of the stable sort ("stable", upstream): the pairs
    # are the same sets, in another order inside a row.
    grid_side: int = 64
    grid_sort: str = "stable"
    # The solver of the game only (physics/game_sim.py, physics/game_dat.py): the planes of the room are hard.
    # The target of every step of a vertex is put inside the room before the truncation, so no vertex passes a
    # plane. The inertial position stays free. False: the room is a penalty only (M0).
    hard_room: bool = False
    # The solver of the game only: the 7 splits of each tet are DAT pairs, so no tet turns inside out in a step
    # (physics/game_dat.py). False: the truncation guards the surface only (the release).
    tet_dat: bool = False
    # The predictor of a substep: the cap of its rounds, and "go on while a cut vertex makes progress" (the
    # WebGPU port's rule). Both need the truncation of the game (``GameSim``).
    predictor_rounds: int = 8
    predictor_progress: bool = False
    # buffer reserves (None: the solver's defaults)
    grid_row_reserve: tuple | None = None
    graph_pair_reserve: tuple | None = None

    def substeps(self, frame_dt: float = FRAME_DT) -> int:
        count = frame_dt / self.dt
        if abs(count - round(count)) > 1e-6:
            raise ValueError(f"dt {self.dt} does not divide the frame {frame_dt}")
        return int(round(count))

    @property
    def refresh_speed(self) -> float:
        """Speed at which DAT refreshes begin (fact 4)."""
        return self.dat_gamma * self.query_radius / (2.0 * self.dt)

    @property
    def v_max(self) -> float:
        """Upper bound of vertex speed with DAT (fact 4)."""
        factor = (self.predictor_rounds if self.predictor_gravity else 1) + self.iterations
        return factor * self.refresh_speed

    def physics_config(self) -> PhysicsConfig:
        return PhysicsConfig(
            dt=self.dt, gravity=self.gravity, damping_rate=self.damping_rate,
            body_contact_radius=self.body_contact_radius,
            body_contact_stiffness=self.body_contact_stiffness,
            cloth_contact_radius=self.self_contact_radius,
            cloth_contact_stiffness=self.self_contact_stiffness,
            friction_eps=self.friction_eps,
        )

    def solver_config(self) -> SolverConfig:
        return SolverConfig(
            iterations=self.iterations, cuda_graph=self.cuda_graph, reuse_contacts=self.reuse_contacts,
            dat=self.dat, query_radius=self.query_radius, dat_gamma=self.dat_gamma,
            predictor_gravity=self.predictor_gravity, rest_exclusion_radius=self.rest_exclusion_radius,
            filter_rings=self.filter_rings, grid_row_reserve=self.grid_row_reserve,
            graph_pair_reserve=self.graph_pair_reserve,
        )

    def tet_material(self) -> TetMaterial:
        return TetMaterial(density=self.density, young_modulus=self.young_modulus,
                           poisson_ratio=self.poisson_ratio, friction=self.friction,
                           lame_shift=self.lame_shift)

    def to_dict(self) -> dict:
        return asdict(self)

    def keyed(self) -> dict:
        """``to_dict`` for a key of a result file. A setting of ``LATE_SETTINGS`` at its default is left out,
        so a setting that came after the first results changes no key of an old result."""
        body = self.to_dict()
        for name in LATE_SETTINGS:
            if body[name] == _DEFAULTS[name]:
                del body[name]
        return body

    def with_(self, **changes) -> "SimSettings":
        return replace(self, **changes)

    def key(self) -> str:
        """A short stable name for result files."""
        import hashlib
        import json

        text = json.dumps(self.keyed(), sort_keys=True, default=list)
        return hashlib.sha1(text.encode()).hexdigest()[:12]


# Settings that came after results were on disk, with their defaults (``SimSettings.keyed``).
LATE_SETTINGS = ("tet_dat", "predictor_rounds", "predictor_progress")
_DEFAULTS = {name: getattr(SimSettings(), name) for name in LATE_SETTINGS}


@dataclass
class ColliderPart:
    """One rigid collider mesh. ``offset_at(t)`` gives its translation (3,) at
    time ``t`` in seconds, or None for a static part. Each connected mesh is
    one contact component in the solver (fact 5)."""

    vertices: np.ndarray                      # (B, 3)
    faces: np.ndarray                         # (F, 3)
    offset_at: Callable[[float], np.ndarray] | None = None
    name: str = "collider"


def box_part(center, extents, *, name="box", offset_at=None) -> ColliderPart:
    """An axis-aligned box collider (8 vertices, 12 outward triangles), built
    the way the released examples build their ground."""
    import trimesh

    box = trimesh.creation.box(extents=[float(e) for e in extents])
    box.apply_translation([float(c) for c in center])
    return ColliderPart(np.asarray(box.vertices, dtype=np.float64), np.asarray(box.faces, dtype=np.int64),
                        offset_at, name)


@dataclass
class SceneSpec:
    name: str
    mesh: TetMesh                             # rest shape
    positions: np.ndarray                     # (N, 3) initial positions
    velocity: np.ndarray                      # (N, 3) initial velocity
    colliders: list = field(default_factory=list)
    duration: float = 1.0
    meta: dict = field(default_factory=dict)


_NETWORK_CACHE = {}


def load_network(device, checkpoint=None) -> LearnedOptimizer:
    """The released checkpoint, as ``infer.py`` loads it. No training."""
    path = paths.checkpoint_path() if checkpoint is None else checkpoint
    key = (str(path), str(device))
    if key not in _NETWORK_CACHE:
        weights = inference_weights(load_checkpoint(path))
        network = LearnedOptimizer(**weights["config"]["network"]).to(device).eval()
        network.load_state_dict(weights["network"])
        _NETWORK_CACHE[key] = network
    return _NETWORK_CACHE[key]


def _tensor(values, device, dtype=torch.float32):
    return torch.as_tensor(np.ascontiguousarray(values), dtype=dtype, device=device)


class Sim:
    """One solver, one scene, one state."""

    def __init__(self, scene: SceneSpec, settings: SimSettings | None = None, *, device=None, morton=True):
        if not torch.cuda.is_available():
            raise RuntimeError("the solver needs a CUDA GPU")
        self.scene = scene
        self.settings = settings or SimSettings()
        if self.settings.frame_velocity not in FRAME_VELOCITIES:
            raise ValueError(f"frame_velocity {self.settings.frame_velocity!r}: use one of {FRAME_VELOCITIES}")
        self.device = torch.device("cuda", torch.cuda.current_device()) if device is None else torch.device(device)
        dev = self.device

        rest = _tensor(scene.mesh.verts, dev)
        tets = _tensor(scene.mesh.tets, dev, torch.long)
        count = len(rest)
        if morton:
            perm, inv_perm, tet_order = morton_mesh_permutation(rest, tets)
            rest = rest[perm].contiguous()
            tets = inv_perm[tets][tet_order].contiguous()
        else:
            perm = torch.arange(count, device=dev)
            inv_perm = perm.clone()
            tet_order = torch.arange(len(tets), device=dev)
        self.perm, self.inv_perm, self.tet_order = perm, inv_perm, tet_order

        self.model = TetModelBuilder(rest, tets).build(
            self.settings.tet_material(), self.settings.physics_config(),
            filter_rings=self.settings.filter_rings,
        )

        # Colliders: one vertex buffer, one face buffer, a translation per part.
        base, faces, self._moving = [], [], []
        start = 0
        for part in scene.colliders:
            verts = np.asarray(part.vertices, dtype=np.float64)
            base.append(verts)
            faces.append(np.asarray(part.faces, dtype=np.int64) + start)
            if part.offset_at is not None:
                self._moving.append((slice(start, start + len(verts)), part.offset_at))
            start += len(verts)
        if base:
            self.collider_base = _tensor(np.concatenate(base), dev)
            self.collider_faces = _tensor(np.concatenate(faces), dev, torch.long)
        else:
            self.collider_base = torch.empty((0, 3), dtype=torch.float32, device=dev)
            self.collider_faces = torch.empty((0, 3), dtype=torch.long, device=dev)

        # A shallow copy for each Sim: the weights are shared, the floor of the step scale is this Sim's own.
        self.network = copy.copy(load_network(dev))
        if self.settings.step_scale_floor is not None:
            self.network.min_log_scale = math.log(self.settings.step_scale_floor)
        self.solver = Solver(self.model, self.network, self.collider_faces, config=self.settings.solver_config())
        # The grid build of a refresh: the detector carries it, and each contact query reads it when it is made.
        side = int(self.settings.grid_side)
        if side not in (8, 16, 32, 64) or self.settings.grid_sort not in ("stable", "scatter"):
            raise ValueError(f"grid_side {self.settings.grid_side} or grid_sort {self.settings.grid_sort!r}")
        self.solver.detector.grid_log_side = side.bit_length() - 1
        self.solver.detector.grid_scatter = self.settings.grid_sort == "scatter"

        self.step_index = 0
        self.state = State(
            _tensor(scene.positions, dev)[perm].contiguous(),
            _tensor(scene.velocity, dev)[perm].contiguous(),
        )
        self._body_cache = (None, None)
        # The co-moving frame: world position = solver position + offset, world velocity = solver velocity +
        # frame velocity. Both are zero when ``comoving`` is off or the body is slow. ``self.frame`` holds the
        # host values and the rules (when the frame is chosen, how fast it may move).
        self.frame = MovingFrame.for_settings(self.settings)
        self._offset_tensor = torch.zeros(3, dtype=torch.float32, device=dev)
        self._frame_velocity_tensor = torch.zeros(3, dtype=torch.float32, device=dev)
        self._mass_share = (self.model.vertex_mass / self.model.vertex_mass.sum())[:, None]

    # ----- geometry in the original vertex order ---------------------------

    @property
    def num_verts(self) -> int:
        return len(self.model.rest)

    @property
    def dt(self) -> float:
        return self.settings.dt

    @property
    def time(self) -> float:
        return self.step_index * self.settings.dt

    @property
    def positions(self) -> torch.Tensor:
        """World positions, original vertex order."""
        return self.state.positions[self.inv_perm] + self._offset_tensor

    @property
    def velocity(self) -> torch.Tensor:
        """World velocity, original vertex order."""
        return self.state.velocity[self.inv_perm] + self._frame_velocity_tensor

    @property
    def surface_faces(self) -> torch.Tensor:
        """Boundary triangles (F, 3), original vertex indices, outward winding."""
        return self.perm[self.model.faces]

    @property
    def tets(self) -> torch.Tensor:
        """Tets (M, 4) in original vertex indices (solver tet order)."""
        return self.perm[self.model.tets]

    @property
    def vertex_mass(self) -> torch.Tensor:
        return self.model.vertex_mass[self.inv_perm]

    # ----- colliders -------------------------------------------------------

    def body_at(self, time: float) -> torch.Tensor:
        if not self._moving:
            return self.collider_base
        cached_time, cached = self._body_cache
        if cached_time == time:
            return cached
        body = self.collider_base.clone()
        for rows, offset_at in self._moving:
            body[rows] += _tensor(np.asarray(offset_at(time), dtype=np.float64), self.device)
        self._body_cache = (time, body)
        return body

    # ----- stepping --------------------------------------------------------

    # ----- the co-moving frame -------------------------------------------
    #
    # DAT lets a vertex move a part of the query radius in one projection, and
    # each projection that reaches that bound detects the contacts again. A
    # body that flies across the room at 8.5 m/s pays about 20 detections a
    # frame for its rigid motion alone. So the solver gets the body in a frame
    # that moves with the body, and the room moves the other way: with
    # x = x' + c and v = v' + w, the inertia term, the elastic energy, self
    # contact, gravity, damping and friction (the solver gets the motion of
    # the colliders) are the same. With damping (inertial = x + dt * d * v,
    # d = exp(-rate * dt)) the frame slows down by the same factor:
    # c' = c + dt * d * w, w' = d * w.
    #
    # The collider query is the exception. The solver queries the collider at
    # the end of a substep from the vertex position at its start, so in the
    # moving frame the query runs from the start position plus the motion of
    # the frame. That is exact for large flat faces (the room of M0) and not
    # in general. ``physics/frame.py`` has the limits, the cap on the speed
    # of the frame that follows from them, and the rule for WHEN the frame is
    # chosen: only at the start of a rendered frame, so that ``step(5)`` and
    # five ``step(1)`` run the same dynamics.

    @property
    def _frame_offset(self) -> np.ndarray:
        return self.frame.offset

    @property
    def _frame_velocity(self) -> np.ndarray:
        return self.frame.velocity

    def _set_frame_velocity(self, new: np.ndarray):
        change = new - self.frame.velocity
        if not change.any():
            return
        delta = torch.as_tensor(change, dtype=torch.float32, device=self.device)
        self.state.velocity -= delta
        graph = self.solver.iteration_graph
        if graph is not None and graph.resident is not None and graph.resident[0] is self.state:
            graph.state.velocity -= delta                               # the copy that the captured graph steps
        self.frame.velocity = new
        self._frame_velocity_tensor = torch.as_tensor(new, dtype=torch.float32, device=self.device)

    def mean_velocity(self) -> np.ndarray:
        # Mass-weighted mean velocity in the world frame (one small read-back).
        mean = (self._mass_share * self.state.velocity).sum(0).double().cpu().numpy()
        return mean + self.frame.velocity

    def frame_target(self) -> np.ndarray:
        # The world velocity that the frame follows (``SimSettings.frame_velocity``; one small read-back).
        kind = self.settings.frame_velocity
        if kind == "mean":
            return self.mean_velocity()
        velocity = self.state.velocity
        if kind == "midrange":
            middle = 0.5 * (velocity.amin(0) + velocity.amax(0))
        else:                                                           # "robust": without the fastest 2% on each side
            ends = torch.quantile(velocity, torch.tensor([0.02, 0.98], dtype=velocity.dtype, device=velocity.device),
                                  dim=0)
            middle = ends.mean(0)
        return middle.double().cpu().numpy() + self.frame.velocity

    def _guard_frame(self, velocity: np.ndarray) -> np.ndarray:
        # A limit on the chosen frame velocity. None here; ``GameSim`` has one for its hard room.
        return velocity

    def _in_frame(self, body: torch.Tensor, shift) -> torch.Tensor:
        return body if shift is None else body - shift

    @torch.no_grad()
    def step(self, count: int = 1, *, energy: bool = False) -> dict:
        """Advance ``count`` substeps of ``dt``. Returns energy terms of the
        last substep when ``energy`` is True (that costs a host round trip).

        The co-moving frame is chosen at the start of a rendered frame only
        (``MovingFrame.schedule``), whatever ``count`` is: ``step(5)`` and
        five ``step(1)`` move the frame at the same moments."""
        if count <= 0:
            return {}
        if not self.settings.comoving:
            return self._advance(count, energy)
        terms = {}
        parts = self.frame.schedule(self.step_index, count)
        for index, (choose, substeps) in enumerate(parts):
            if choose:
                self._set_frame_velocity(self._guard_frame(self.frame.choose(self.frame_target())))
            terms = self._advance(substeps, energy and index == len(parts) - 1)
        return terms

    def _advance(self, count: int, energy: bool) -> dict:
        # ``count`` substeps with the frame velocity as it is.
        dt = self.settings.dt
        moving = self.frame.moving
        if moving:
            shifts = torch.as_tensor(self.frame.advance(count), dtype=torch.float32, device=self.device)
        elif self.frame.offset.any():
            shifts = [self._offset_tensor] * (count + 1)                # the frame stands still away from the origin
        else:
            shifts = [None] * (count + 1)
        start = self.body_at(self.step_index * dt)
        previous = self._in_frame(start, shifts[0])
        previous_source = start
        controls = []
        for row, index in enumerate(range(self.step_index + 1, self.step_index + count + 1), 1):
            source = self.body_at(index * dt)
            if source is previous_source and not moving:
                body = previous                                         # nothing moved: the same tensor
            else:
                body = self._in_frame(source, shifts[row])
            controls.append(Control(previous, body))
            previous, previous_source = body, source
        terms = self.solver.step_many(self.state, controls, compute_last_energy=energy)
        self.step_index += count
        if moving:
            self._offset_tensor = shifts[-1].clone()
            self._frame_velocity_tensor = torch.as_tensor(self.frame.velocity, dtype=torch.float32,
                                                          device=self.device)
        return terms

    def advance_frame(self, frame_dt: float = FRAME_DT, *, energy: bool = False) -> dict:
        return self.step(self.settings.substeps(frame_dt), energy=energy)

    # ----- state -----------------------------------------------------------

    def snapshot(self) -> dict:
        """Positions and velocity (original order, CPU float32) and the time."""
        torch.cuda.synchronize(self.device)
        return {
            "positions": self.positions.cpu().numpy().copy(),
            "velocity": self.velocity.cpu().numpy().copy(),
            "time": self.time,
        }

    def set_state(self, positions, velocity, time: float = 0.0, *, keep_history: bool = False):
        """Replace the state. ``time`` is rounded to a whole number of substeps.

        The optimizer history (last gradient, last update, step scale) is reset
        unless ``keep_history`` is True.
        """
        history = self.state.history.clone() if keep_history and self.state.history is not None else None
        self.state = State(
            _tensor(positions, self.device)[self.perm].contiguous(),
            _tensor(velocity, self.device)[self.perm].contiguous(),
            history=history,
        )
        self.frame.reset()                                              # the new state is in the world frame
        self._offset_tensor = torch.zeros(3, dtype=torch.float32, device=self.device)
        self._frame_velocity_tensor = torch.zeros(3, dtype=torch.float32, device=self.device)
        self.step_index = int(round(time / self.settings.dt))

    def is_finite(self) -> bool:
        return bool(torch.isfinite(self.state.positions).all() and torch.isfinite(self.state.velocity).all())

    def kinetic_energy(self) -> float:
        speed_sq = (self.state.velocity + self._frame_velocity_tensor).square().sum(-1)
        return float(0.5 * (self.model.vertex_mass * speed_sq).sum())

    def mechanical_energy(self, gravity: float | None = None) -> float:
        """Kinetic energy plus the potential energy of gravity over y = 0 (J),
        world frame. The elastic energy is not in it. It is never negative,
        so a value above that of a start at rest shape is energy that the
        solver made."""
        g = self.settings.gravity if gravity is None else float(gravity)
        height = float((self._mass_share[:, 0] * self.state.positions[:, 1]).sum() + self._offset_tensor[1])
        return self.kinetic_energy() + float(self.model.vertex_mass.sum()) * g * height

    def max_speed(self) -> float:
        return float((self.state.velocity + self._frame_velocity_tensor).norm(dim=-1).max())

    def step_scale(self) -> float:
        """Largest component of the optimizer's global step scale (metres)."""
        if self.state.history is None:
            return float("nan")
        return float(self.state.history.log_scale.exp().max())

    def contact_stats(self) -> dict:
        """Peak candidate counts of the last host-visible detection."""
        stats = {}
        detector = self.solver.detector
        for kind in ("vt", "ee"):
            if kind in detector.buffers:
                counts = detector.buffers[kind][1]
                stats[f"{kind}_max_row"] = int(counts.max())
                stats[f"{kind}_total"] = int(counts.sum())
        query = detector.captured_query
        if query is not None:
            stats["vt_row_capacity"], stats["ee_row_capacity"] = (int(c) for c in query.capacities)
        graph = self.solver.iteration_graph
        if graph is not None:
            stats["graph_vt_capacity"] = len(graph.pairs.vertex_ids)
            stats["graph_ee_capacity"] = len(graph.pairs.edge_a)
            stats["graph_vt_count"] = int(graph.last_status[4])
            stats["graph_ee_count"] = int(graph.last_status[5])
        return stats

    def primitive_extent(self) -> dict:
        """Largest axis-aligned extent (metres) of a surface triangle and of a
        surface edge in the current state. The broad phase sizes its hash cell
        from the largest one (fact 10): ``query_radius + extent / 2`` for
        vertex-triangle pairs and ``query_radius + extent`` for edge pairs."""
        x = self.state.positions
        faces = x[self.model.faces]
        edges = x[self.model.edges]
        face = float((faces.max(1).values - faces.min(1).values).max()) if len(faces) else 0.0
        edge = float((edges.max(1).values - edges.min(1).values).max()) if len(edges) else 0.0
        radius = self.settings.query_radius
        return {"face_extent": face, "edge_extent": edge,
                "vt_cell": (radius + 0.5 * face) * 1.001 + 1.0e-6, "ee_cell": (radius + edge) * 1.001 + 1.0e-6}

    def edge_stretch(self) -> float:
        """Largest ratio of a surface edge length to its rest length."""
        edges = self.model.edges
        now = (self.state.positions[edges[:, 0]] - self.state.positions[edges[:, 1]]).norm(dim=-1)
        rest = (self.model.rest[edges[:, 0]] - self.model.rest[edges[:, 1]]).norm(dim=-1)
        return float((now / rest.clamp_min(1e-12)).max())


def make_sim(scene: SceneSpec, settings: SimSettings | None = None, **options) -> Sim:
    """The solver for a scene: ``GameSim`` with the analytic room when the
    scene asks for it (``scene.meta["analytic"]``, the M1 path), or ``Sim``
    with the collider meshes of the scene (the M0 path)."""
    if scene.meta.get("analytic"):
        from .game_sim import GameSim

        return GameSim.from_scene(scene, settings, **options)
    return Sim(scene, settings, **options)
