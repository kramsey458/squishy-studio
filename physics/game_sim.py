"""``GameSim``: the solver of the game. ``Sim`` with ``GameEnergy``.

Everything this class takes or returns is in WORLD coordinates and in the
ORIGINAL vertex order of the mesh. The solver itself works in a frame that
moves with the body and in Morton order: this class does both conversions.

What can change in play, with no new graph (specification section 7):

* the room (``set_room``), gravity (``set_gravity``), the material
  (``set_material``), the damping (``set_damping``), the contact stiffness
  and friction (``set_contact``), the stiffness of each tet (``set_tet_scale``);
* handles: the grab and the pins (``set_handle``, ``move_handle``,
  ``clear_handle``). A handle is a spring with a force cap between a target
  and the weighted centre of a neighbourhood of vertices in rest space;
* kinematic boxes (``set_box``, ``move_box``, ``clear_box``);
* the number of iterations of a substep (``set_iterations``; item 9).

Targets and boxes move in a straight line over the substeps of a frame, from
where they were at the end of the frame before to where the game put them:
a stiff spring then gets five small moves, not one large one.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import torch

from .game_energy import (
    BOXES, HANDLES, P_BOX_FRICTION, P_BOX_K, P_ROOM_FRICTION, P_ROOM_K, P_SELF_FRICTION, P_SELF_K, S_BOXES,
    S_FRAME_MOVE, S_HANDLES, S_ROOM_MAX, S_ROOM_MIN, STEP_SIZE, GameControl, GameEnergy,
)
from .game_dat import GameDAT
from .meshes import TetMesh
from .sim import SceneSpec, Sim, SimSettings

from nedo.config import TetMaterial  # noqa: E402

__all__ = ["GameSim", "DEFAULT_ROOM", "room_of"]

DEFAULT_ROOM = ((-1.2, 0.0, -0.8), (1.2, 1.5, 0.8))     # docs/PROTOCOL.md: the M0 room
FAR = 1.0e3                                             # metres: a plane that a scene does not have
# The hard room and the moving frame. A frame that moves toward a plane carries the vertices at that plane
# past it, where the clamp of the truncation does not bring them back. So the frame stops its motion toward
# a plane at the substep where the nearest vertex is one carry (plus the margin) from that plane. The stop is
# planned when the frame is chosen, from the gap of the nearest vertex, the speed of the frame and the speed
# of the fastest vertex in the frame times the lookahead (a vertex can gain speed inside the period).
FRAME_LOOKAHEAD = 1.25
FRAME_MARGIN = 0.005                                    # metres
# The box colliders of a proxy scene that are a plane of the room: name -> (axis, 0 lower or 1 upper).
ROOM_PARTS = {"floor": (1, 0), "ceiling": (1, 1), "wall-x-": (0, 0), "wall-x+": (0, 1),
              "wall-z-": (2, 0), "wall-z+": (2, 1)}


def room_of(scene: SceneSpec) -> tuple:
    """The room of a proxy scene as two corners, from its box colliders by
    their names (``physics/scenes.py``). A plane that the scene does not have
    is ``FAR`` away."""
    low, high = np.full(3, -FAR), np.full(3, FAR)
    for part in scene.colliders:
        if part.name in ROOM_PARTS and part.offset_at is None:
            axis, upper = ROOM_PARTS[part.name]
            values = np.asarray(part.vertices, dtype=np.float64)[:, axis]
            if upper:
                high[axis] = values.min()
            else:
                low[axis] = values.max()
    return low, high


class GameSim(Sim):
    def __init__(self, mesh: TetMesh, settings: SimSettings | None = None, *, positions=None, velocity=None,
                 room=DEFAULT_ROOM, device=None):
        positions = np.asarray(mesh.verts if positions is None else positions, dtype=np.float64)
        velocity = np.zeros_like(positions) if velocity is None else np.asarray(velocity, dtype=np.float64)
        scene = SceneSpec("game", mesh, positions, velocity, colliders=[], duration=0.0)
        super().__init__(scene, settings, device=device)
        self.game = GameEnergy(self.model, self.solver.config, self.solver.energy)
        self.solver.energy = self.game
        own_predictor = self.settings.predictor_rounds != 8 or self.settings.predictor_progress
        if (self.settings.hard_room or self.settings.tet_dat or own_predictor) and self.solver.dat is not None:
            # The truncation of the game: the room and the tets in the DAT pass (physics/game_dat.py).
            self.solver.dat = GameDAT(self.model, self.game.step, query_radius=self.settings.query_radius,
                                      gamma=self.settings.dat_gamma, room=self.settings.hard_room,
                                      tets=self.settings.tet_dat, predictor_rounds=self.settings.predictor_rounds,
                                      progress=self.settings.predictor_progress)
        # The analytic room is the same in every frame of reference, so the frame needs no cap on its speed
        # (the cap of physics/frame.py comes from the collider query of the release).
        self.frame.speed_cap = None
        self._empty = torch.empty((0, 3), dtype=torch.float32, device=self.device)
        self.room_min = np.zeros(3)
        self.room_max = np.zeros(3)
        self.set_room(*room)
        # Targets of the handles and centres of the boxes, world frame: at the end of the frame before, and now.
        self._target_from = np.zeros((HANDLES, 3))
        self._target_to = np.zeros((HANDLES, 3))
        self._box_from = np.zeros((BOXES, 3))
        self._box_to = np.zeros((BOXES, 3))
        self._box_script = {}                           # slot -> (centre at rest, offset_at(time)): a scripted box
        self.iterations = int(self.settings.iterations)
        self._frame_stops = {}                          # substep index -> axes on which the frame stops there

    @classmethod
    def from_scene(cls, scene: SceneSpec, settings: SimSettings | None = None, *, device=None) -> "GameSim":
        """The solver of the game for a proxy scene. The room comes from the
        box colliders that are named as a plane of the room. Every other box
        collider is a kinematic box: one that moves (the plate of T2) follows
        its ``offset_at`` exactly, at every substep."""
        sim = cls(scene.mesh, settings, positions=scene.positions, velocity=scene.velocity, room=room_of(scene),
                  device=device)
        sim.scene = scene                               # the measurements read the boxes of the scene
        slot = 0
        for part in scene.colliders:
            if part.name in ROOM_PARTS and part.offset_at is None:
                continue
            if slot >= BOXES:
                raise ValueError(f"scene {scene.name}: more than {BOXES} kinematic boxes")
            verts = np.asarray(part.vertices, dtype=np.float64)
            low, high = verts.min(0), verts.max(0)
            centre = 0.5 * (low + high)
            sim.set_box(slot, centre, 0.5 * (high - low), 0.0)
            if part.offset_at is not None:
                sim._box_script[slot] = (centre, part.offset_at)
            slot += 1
        return sim

    # ----- live settings ---------------------------------------------------

    def set_room(self, room_min, room_max) -> None:
        self.room_min = np.asarray(room_min, dtype=np.float64).copy()
        self.room_max = np.asarray(room_max, dtype=np.float64).copy()

    def set_gravity(self, vector) -> None:
        """Gravity as a world vector, m/s^2: (0, -9.81, 0) by default."""
        self.game.set_gravity(vector)

    def set_damping(self, rate: float) -> None:
        self.game.set_damping(rate)
        self.frame.damping_rate = float(rate)             # the frame slows down with the body

    def set_material(self, young_modulus: float, poisson_ratio: float | None = None) -> None:
        nu = self.settings.poisson_ratio if poisson_ratio is None else poisson_ratio
        mu, lam = TetMaterial(young_modulus=float(young_modulus), poisson_ratio=float(nu),
                              lame_shift=self.settings.lame_shift).lame
        self.game.set_material(mu, lam)

    def set_contact(self, *, room_stiffness=None, room_friction=None, self_stiffness=None, self_friction=None,
                    box_stiffness=None, box_friction=None) -> None:
        names = {P_ROOM_K: room_stiffness, P_ROOM_FRICTION: room_friction, P_SELF_K: self_stiffness,
                 P_SELF_FRICTION: self_friction, P_BOX_K: box_stiffness, P_BOX_FRICTION: box_friction}
        self.game.set_params({index: value for index, value in names.items() if value is not None})

    def tet_energies(self) -> torch.Tensor:
        """The elastic energy of each tet in joules, in the tet order of ``Sim.tets`` (a read-out)."""
        return self.game.tet_energies(self.state.positions)

    def set_tet_scale(self, scale) -> None:
        """Stiffness scale of each tet, in the tet order of ``Sim.tets``."""
        values = torch.as_tensor(scale, dtype=torch.float32, device=self.device)
        self.game.tet_scale.copy_(values.expand_as(self.game.tet_scale))

    def set_iterations(self, count: int) -> None:
        """Iterations of each substep from now on (K_base or K_burst). The
        captured graph reads the number from a GPU buffer on every substep."""
        count = int(count)
        if count != self.iterations:
            self.solver.config = replace(self.solver.config, iterations=count)
            self.iterations = count

    @property
    def v_max(self) -> float:
        """Upper bound of the vertex speed in the solver's frame at the current iterations (fact 4)."""
        factor = (8 if self.settings.predictor_gravity else 1) + self.iterations
        return factor * self.settings.refresh_speed

    # ----- handles ---------------------------------------------------------

    def neighbourhood(self, vertex: int, radius: float):
        """Vertices within ``radius`` of ``vertex`` in rest space, with
        Gaussian weights (sigma = radius / 2). Original vertex indices."""
        rest = self.model.rest
        centre = rest[int(self.inv_perm[int(vertex)])]
        distance_sq = (rest - centre).square().sum(-1)
        inside = (distance_sq <= radius * radius).nonzero().flatten()
        weights = torch.exp(-distance_sq[inside] / (2.0 * (0.5 * radius) ** 2))
        return self.perm[inside], weights

    def set_handle(self, slot: int, vertices, weights, target, *, stiffness: float, cap: float) -> None:
        """A handle on ``vertices`` (original indices) with ``weights``, pulled
        to the world point ``target`` by a spring of ``stiffness`` N/m with a
        force of at most ``cap`` N."""
        ids = self.inv_perm[torch.as_tensor(vertices, dtype=torch.long, device=self.device)]
        self.game.set_handle(slot, ids, weights, stiffness, cap)
        target = np.asarray(target, dtype=np.float64)
        self._target_from[slot] = target
        self._target_to[slot] = target

    def grab(self, slot: int, vertex: int, radius: float, target, *, stiffness: float, cap: float) -> None:
        vertices, weights = self.neighbourhood(vertex, radius)
        self.set_handle(slot, vertices, weights, target, stiffness=stiffness, cap=cap)

    def move_handle(self, slot: int, target, *, snap: bool = False) -> None:
        self._target_to[slot] = np.asarray(target, dtype=np.float64)
        if snap:
            self._target_from[slot] = self._target_to[slot]

    def set_handle_strength(self, slot: int, stiffness: float, cap: float | None = None) -> None:
        self.game.set_handle_strength(slot, stiffness, cap)

    def clear_handle(self, slot: int) -> None:
        self.game.clear_handle(slot)

    def handle_centre(self, slot: int) -> np.ndarray:
        """World position of the weighted centre of a handle's vertices."""
        count = int(self.game.handle_counts[slot])
        ids = self.game.handle_ids[slot, :count].long()
        weights = self.game.handle_weights[slot, :count]
        centre = (weights[:, None] * self.state.positions[ids]).sum(0)
        return centre.double().cpu().numpy() + self.frame.offset

    def handle_forces(self) -> np.ndarray:
        """The force (N) of each handle on the body now, shape (HANDLES, 3)."""
        offset = torch.as_tensor(self.frame.offset, dtype=torch.float32, device=self.device)
        row = torch.zeros(STEP_SIZE, dtype=torch.float32, device=self.device)
        row[S_HANDLES:S_HANDLES + 3 * HANDLES] = (
            torch.as_tensor(self._target_to, dtype=torch.float32, device=self.device) - offset).flatten()
        saved = self.game.step.clone()
        self.game.step.copy_(row)
        pull = self.game.handle_pull(self.state.positions)
        self.game.step.copy_(saved)
        return pull.double().cpu().numpy()

    # ----- kinematic boxes -------------------------------------------------

    def set_box(self, slot: int, centre, half, rounding: float, axes=None) -> None:
        self.game.set_box(slot, half, rounding, axes)
        self._box_from[slot] = self._box_to[slot] = np.asarray(centre, dtype=np.float64)

    def move_box(self, slot: int, centre, *, snap: bool = False) -> None:
        self._box_to[slot] = np.asarray(centre, dtype=np.float64)
        if snap:
            self._box_from[slot] = self._box_to[slot]

    def clear_box(self, slot: int) -> None:
        self.game.clear_box(slot)

    # ----- state -----------------------------------------------------------

    def add_velocity(self, delta) -> None:
        """Add a world velocity to every vertex with no new state (the graph
        stays resident). ``delta``: (3,) or (N, 3) in the original order."""
        change = torch.as_tensor(np.asarray(delta, dtype=np.float32), device=self.device)
        if change.ndim == 2:
            change = change[self.perm]
        self.state.velocity += change
        graph = self.solver.iteration_graph
        if graph is not None and graph.resident is not None and graph.resident[0] is self.state:
            graph.state.velocity += change

    def scale_velocity(self, factor: float) -> None:
        """Scale the WORLD velocity of every vertex (the damped restart of the runtime policies)."""
        frame = self._frame_velocity_tensor
        for velocity in self._velocity_tensors():
            velocity.copy_(float(factor) * (velocity + frame) - frame)

    def _velocity_tensors(self):
        tensors = [self.state.velocity]
        graph = self.solver.iteration_graph
        if graph is not None and graph.resident is not None and graph.resident[0] is self.state:
            tensors.append(graph.state.velocity)
        return tensors

    # ----- stepping --------------------------------------------------------

    def _guard_frame(self, velocity: np.ndarray) -> np.ndarray:
        """The chosen frame velocity with the rule of the hard room: on each axis the frame moves toward a
        plane only while no vertex is within one carry of it. Returns the velocity for now and plans the
        stops inside this period (``_frame_stops``). One small read-back, only when the frame moves."""
        self._frame_stops = {}
        if not self.settings.hard_room or not velocity.any():
            return velocity
        x, v = self.state.positions, self.state.velocity
        ends = torch.stack((x.amin(0), x.amax(0), v.amin(0), v.amax(0))).double().cpu().numpy()
        low, high = ends[0] + self.frame.offset, ends[1] + self.frame.offset
        slowest, fastest = ends[2] + self.frame.velocity, ends[3] + self.frame.velocity
        dt = self.settings.dt
        out = np.array(velocity, dtype=np.float64)
        for axis in range(3):
            speed = abs(out[axis])
            if speed == 0.0:
                continue
            if out[axis] < 0.0:
                gap, ahead = low[axis] - self.room_min[axis], max(-slowest[axis] - speed, 0.0)
            else:
                gap, ahead = self.room_max[axis] - high[axis], max(fastest[axis] - speed, 0.0)
            # At substep k the nearest vertex is at least gap - k * dt * closing from the plane. The frame
            # may carry it by speed * dt when that is at least the carry plus the margin.
            closing = speed + FRAME_LOOKAHEAD * ahead
            room = gap - FRAME_MARGIN - speed * dt
            safe = 0 if room < 0.0 else int(room / (dt * closing)) + 1
            if safe == 0:
                out[axis] = 0.0
            elif safe < self.frame.period:
                self._frame_stops.setdefault(self.step_index + safe, []).append(axis)
        return out

    def _step_rows(self, offsets: np.ndarray) -> torch.Tensor:
        """One row of ``GameEnergy.step`` for each substep. ``offsets``: the
        world offset of the frame at the start and after each substep."""
        count = len(offsets) - 1
        rows = np.zeros((count, STEP_SIZE))
        end = offsets[1:]
        rows[:, S_ROOM_MIN:S_ROOM_MIN + 3] = self.room_min - end
        rows[:, S_ROOM_MAX:S_ROOM_MAX + 3] = self.room_max - end
        rows[:, S_FRAME_MOVE:S_FRAME_MOVE + 3] = end - offsets[:-1]
        # The share of the frame that is over at the end of each substep, by the frame of 1/60 s.
        period = self.frame.period
        first = self.step_index % period
        steps = first + np.arange(count)
        share_start = (steps / period).clip(max=1.0)[:, None, None]
        share_end = ((steps + 1) / period).clip(max=1.0)[:, None, None]
        targets = self._target_from[None] + share_end * (self._target_to - self._target_from)[None]
        rows[:, S_HANDLES:S_HANDLES + 3 * HANDLES] = (targets - end[:, None, :]).reshape(count, -1)
        travel = (self._box_to - self._box_from)[None]
        boxes = self._box_from[None] + share_end * travel
        motion = (share_end - share_start) * travel
        for slot, (centre, offset_at) in self._box_script.items():
            path = np.stack([centre + np.asarray(offset_at((self.step_index + index) * self.settings.dt),
                                                 dtype=np.float64) for index in range(count + 1)])
            boxes[:, slot] = path[1:]
            motion[:, slot] = path[1:] - path[:-1]
            self._box_from[slot] = self._box_to[slot] = path[-1]
        packed = np.concatenate([boxes - end[:, None, :], motion], axis=2)
        rows[:, S_BOXES:S_BOXES + 6 * BOXES] = packed.reshape(count, -1)
        return torch.as_tensor(rows, dtype=torch.float32, device=self.device)

    def _advance(self, count: int, energy: bool) -> dict:
        # ``count`` substeps, cut where the frame has a planned stop (``_guard_frame``).
        terms = {}
        left = int(count)
        while left > 0:
            axes = self._frame_stops.pop(self.step_index, None)
            if axes:
                velocity = np.array(self.frame.velocity, dtype=np.float64)
                velocity[axes] = 0.0
                self._set_frame_velocity(velocity)
            ahead = [index - self.step_index for index in self._frame_stops if index > self.step_index]
            chunk = min([left, *ahead])
            terms = self._advance_chunk(chunk, energy and chunk == left)
            left -= chunk
        return terms

    def _advance_chunk(self, count: int, energy: bool) -> dict:
        moving = self.frame.moving
        if moving:
            offsets = self.frame.advance(count)
        else:
            offsets = np.repeat(self.frame.offset[None], count + 1, axis=0)
        rows = self._step_rows(offsets)
        controls = [GameControl(self._empty, self._empty, game=rows[index]) for index in range(count)]
        self.game.load_controls(controls[0])              # the host path of the solver reads the live buffers too
        terms = self.solver.step_many(self.state, controls, compute_last_energy=energy)
        self.step_index += count
        if moving:
            self._offset_tensor = torch.as_tensor(offsets[-1], dtype=torch.float32, device=self.device)
            self._frame_velocity_tensor = torch.as_tensor(self.frame.velocity, dtype=torch.float32,
                                                          device=self.device)
        if self.step_index % self.frame.period == 0:      # the frame of 1/60 s is over: the targets are reached
            self._target_from[:] = self._target_to
            self._box_from[:] = self._box_to
        return terms

    # ----- read-outs -------------------------------------------------------

    def read_back(self) -> tuple:
        """World positions and world velocity on the host, original vertex
        order, float32, in ONE read-back (the backend calls it once a tick)."""
        torch.cuda.synchronize(self.device)
        both = torch.cat((self.state.positions + self._offset_tensor,
                          self.state.velocity + self._frame_velocity_tensor), dim=1)[self.inv_perm]
        host = both.cpu().numpy()
        return host[:, :3], host[:, 3:]

    def room_depth(self) -> float:
        """Deepest penetration (metres) of a vertex into a wall of the room."""
        world = self.state.positions + self._offset_tensor
        low = torch.as_tensor(self.room_min, dtype=torch.float32, device=self.device) - world
        high = world - torch.as_tensor(self.room_max, dtype=torch.float32, device=self.device)
        return max(0.0, float(torch.maximum(low, high).max()))

    def volume_ratio(self) -> float:
        """Volume of the body over its rest volume."""
        x = self.state.positions
        tets = self.model.tets
        a, b, c, d = (x[tets[:, index]] for index in range(4))
        volume = torch.linalg.det(torch.stack((b - a, c - a, d - a), dim=-1)).sum() / 6.0
        return abs(float(volume / self.model.tet_volume.sum()))

    def gravity(self) -> np.ndarray:
        return self.game.params[:3].double().cpu().numpy()

    def damping_factor(self) -> float:
        return math.exp(-self.game.damping_rate * self.settings.dt)
