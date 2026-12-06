"""A small wrapper that builds and steps the vendored NeDO solver.

It uses released energies only (tet elasticity, self contact, collider
contact). ``GameEnergy`` (M1) is not part of this file.

Vertex order: the solver runs in Morton order for cache locality (as the
released ``infer.py`` does). Everything this wrapper takes or returns is in
the ORIGINAL order of the scene's mesh.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Callable

import numpy as np
import torch

from . import paths  # noqa: F401  (also puts third_party/nedo on sys.path)
from .meshes import TetMesh

from nedo.collision.topology import morton_mesh_permutation  # noqa: E402
from nedo.config import (  # noqa: E402
    PhysicsConfig, SolverConfig, TetMaterial, inference_weights, load_checkpoint,
)
from nedo.model import TetModelBuilder  # noqa: E402
from nedo.nn.network import LearnedOptimizer  # noqa: E402
from nedo.solver.solver import Solver  # noqa: E402
from nedo.state import Control, State  # noqa: E402

__all__ = ["SimSettings", "ColliderPart", "SceneSpec", "Sim", "FRAME_DT", "load_network", "box_part"]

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
        factor = (8 if self.predictor_gravity else 1) + self.iterations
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

    def with_(self, **changes) -> "SimSettings":
        return replace(self, **changes)

    def key(self) -> str:
        """A short stable name for result files."""
        import hashlib
        import json

        text = json.dumps(self.to_dict(), sort_keys=True, default=list)
        return hashlib.sha1(text.encode()).hexdigest()[:12]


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

        self.network = load_network(dev)
        self.solver = Solver(self.model, self.network, self.collider_faces, config=self.settings.solver_config())

        self.step_index = 0
        self.state = State(
            _tensor(scene.positions, dev)[perm].contiguous(),
            _tensor(scene.velocity, dev)[perm].contiguous(),
        )
        self._body_cache = (None, None)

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
        return self.state.positions[self.inv_perm]

    @property
    def velocity(self) -> torch.Tensor:
        return self.state.velocity[self.inv_perm]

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

    @torch.no_grad()
    def step(self, count: int = 1, *, energy: bool = False) -> dict:
        """Advance ``count`` substeps of ``dt``. Returns energy terms of the
        last substep when ``energy`` is True (that costs a host round trip)."""
        if count <= 0:
            return {}
        dt = self.settings.dt
        controls = []
        previous = self.body_at(self.step_index * dt)
        for index in range(self.step_index + 1, self.step_index + count + 1):
            body = self.body_at(index * dt)
            controls.append(Control(previous, body))
            previous = body
        terms = self.solver.step_many(self.state, controls, compute_last_energy=energy)
        self.step_index += count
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
        self.step_index = int(round(time / self.settings.dt))

    def is_finite(self) -> bool:
        return bool(torch.isfinite(self.state.positions).all() and torch.isfinite(self.state.velocity).all())

    def kinetic_energy(self) -> float:
        speed_sq = self.state.velocity.square().sum(-1)
        return float(0.5 * (self.model.vertex_mass * speed_sq).sum())

    def max_speed(self) -> float:
        return float(self.state.velocity.norm(dim=-1).max())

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
        graph = self.solver.iteration_graph
        if graph is not None:
            stats["graph_vt_capacity"] = len(graph.pairs.vertex_ids)
            stats["graph_ee_capacity"] = len(graph.pairs.edge_a)
            stats["graph_vt_count"] = int(graph.last_status[4])
            stats["graph_ee_count"] = int(graph.last_status[5])
        return stats
