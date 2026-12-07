#!/usr/bin/env python3
"""Fast flight, landing, prop hits and recovery on the solver of the game.

Measured experiments for the speed limits that the backend reports
(``HELLO.limits``) and for the launch mode ("The Range", item G of M1):

    source scripts/env.sh
    python scripts/m1_range.py flight   --preset jelly     # the moving frame against the world frame
    python scripts/m1_range.py landing  --preset jelly     # 10 to 40 m/s along a floor, 3 to 15 m/s into it
    python scripts/m1_range.py prop     --preset jelly     # a kinematic bowling ball at 8.5 to 32 m/s
    python scripts/m1_range.py recovery --preset jelly     # volume and shape after one hard hit
    python scripts/m1_range.py report

Add ``--timed`` for the frame time (a quiet GPU, ``runs/BENCH_ACTIVE``): the
same cases at the pace of 60 Hz with the keep-warm rule, nothing but
``sim.step`` in a timed frame. Without it the tool checks the physics after
every substep and may share the GPU with the training.

The checks, after every substep (the rules of sections 10 and 11):

* the state is finite;
* ``I_self`` = 0;
* no inverted tet;
* depth into the floor, a wall or a prop under 5 mm ("no tunnelling");
* no energy gain: kinetic energy plus height energy is at most 1.01 times
  the value at the start (a case that starts at rest shape), or the bound
  that the case names.

"What breaks first" is the first check that fails, with its frame.

Results: ``runs/m1/range_<command>_<preset>.json`` (resumable: a case that
is in the file is not run again).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from physics import bench, benchenv  # noqa: E402
from physics import game_settings as G  # noqa: E402
from physics.paths import runs_dir  # noqa: E402

FRAME = 1.0 / 60.0
DEPTH_MAX = 5.0e-3
ENERGY_FACTOR = 1.01
LIMIT_MS = 12.0
NOT_CLEAN = 11
BALL_RADIUS = 0.109             # a bowling ball
VOLUME_BACK = 0.97
SHAPE_BACK = 0.03               # mean error of the principal stretches

FLIGHT_SPEEDS = (0.0, 20.0, 50.0)
FLIGHT_SECONDS = 2.0
FLIGHT_SPIN = (0.0, 0.0, 6.0)   # rad/s
FLIGHT_SQUASH = 0.8             # the height of the start shape over the rest height (the volume is kept)
LANDING_ALONG = (10.0, 20.0, 30.0, 40.0)
LANDING_INTO = (3.0, 6.0, 10.0, 15.0)
LANDING_SECONDS = 3.0
PROP_SPEEDS = (2.0, 4.0, 6.0, 8.5, 12.0, 16.0, 20.0, 26.0, 32.0)
RECOVERY_SPEEDS = (8.5, 19.0)
RECOVERY_DIRECTION = (0.80, 0.33, 0.50)   # the throw of T3: 0.80 of the speed goes into the wall
RECOVERY_SECONDS = 4.0
# The part of the body that reaches the wall first in a straight hit: a rotation (axis, degrees) of the rest
# shape (up +Y, front +Z, left +X) before the throw along +X.
LEADS = {"hand": None, "head": ("z", -90.0), "feet": ("z", 90.0), "front": ("y", 90.0), "back": ("y", -90.0)}


def out_path(name: str) -> Path:
    folder = runs_dir() / "m1"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{name}.json"


def far_room(*, floor: bool = False, wall_x: float | None = None) -> tuple:
    from physics.game_sim import FAR

    low = [-FAR, 0.0 if floor else -FAR, -FAR]
    high = [FAR if wall_x is None else float(wall_x), FAR, FAR]
    return tuple(low), tuple(high)


class Watch:
    """The checks after a substep, and the first one that fails."""

    def __init__(self, sim, mesh, *, energy_limit: float | None = None, gravity: float | None = None):
        from tools.intersections import IntersectionCounter
        from tools.inverted_tets import InvertedTetCounter

        self.sim = sim
        self.gravity = gravity                            # None: the gravity of the settings. 0: a case with none
        self.intersections = IntersectionCounter(sim.surface_faces, mesh.num_verts)
        self.inversions = InvertedTetCounter(mesh.verts, sim.tets)
        self.restart(energy_limit)

    def restart(self, energy_limit: float | None = None) -> None:
        start = self.sim.mechanical_energy(self.gravity)
        self.limit = ENERGY_FACTOR * start if energy_limit is None else float(energy_limit)
        self.track = {"finite": True, "i_self": 0, "i_self_substeps": 0, "inverted": 0, "inverted_substeps": 0,
                      "depth_mm": 0.0, "energy_start": start, "energy_max": start, "energy_limit": self.limit,
                      "speed": 0.0, "min_j": 1.0, "first_fail": None, "fails": {}}

    def _fail(self, name: str, frame: int, substep: int, value) -> None:
        if name not in self.track["fails"]:
            self.track["fails"][name] = {"frame": frame, "substep": substep, "value": float(value)}
        if self.track["first_fail"] is None:
            self.track["first_fail"] = {"check": name, "frame": frame, "substep": substep, "value": float(value)}

    def check(self, frame: int, substep: int, *, extra_depth: float = 0.0, energy: bool = True) -> bool:
        """Returns False when the state is not finite (the run stops)."""
        sim, track = self.sim, self.track
        if not sim.is_finite():
            track["finite"] = False
            self._fail("finite", frame, substep, float("nan"))
            return False
        crossing = int(self.intersections.count(sim.positions))
        if crossing:
            track["i_self"] = max(track["i_self"], crossing)
            track["i_self_substeps"] += 1
            self._fail("i_self", frame, substep, crossing)
        report = self.inversions.count(sim.positions)
        track["min_j"] = min(track["min_j"], float(report.min_j))
        if report.inverted:
            track["inverted"] = max(track["inverted"], int(report.inverted))
            track["inverted_substeps"] += 1
            self._fail("inverted", frame, substep, report.inverted)
        depth = max(sim.room_depth(), float(extra_depth))
        track["depth_mm"] = max(track["depth_mm"], 1000.0 * depth)
        if depth >= DEPTH_MAX:
            self._fail("depth", frame, substep, 1000.0 * depth)
        track["speed"] = max(track["speed"], sim.max_speed())
        if energy:
            value = sim.mechanical_energy(self.gravity)
            track["energy_max"] = max(track["energy_max"], value)
            if value > self.limit:
                self._fail("energy", frame, substep, value)
        return True

    def passed(self) -> bool:
        return self.track["first_fail"] is None


class Shape:
    """Read-outs of the shape: the centre, the positions about it, the volume and the stretch."""

    def __init__(self, sim):
        import torch

        self.sim, self.torch = sim, torch
        model = sim.model
        tets = model.tets.long()
        rest = model.rest.double()
        edges = torch.stack([rest[tets[:, k]] - rest[tets[:, 0]] for k in (1, 2, 3)], dim=-1)
        self.rest_inverse = torch.linalg.inv(edges)
        self.tets = tets
        self.volume = model.tet_volume.double()
        self.share = sim._mass_share

    def centre(self) -> np.ndarray:
        """World position of the centre of mass."""
        local = (self.share * self.sim.state.positions).sum(0).double().cpu().numpy()
        return local + np.asarray(self.sim.frame.offset, dtype=np.float64)

    def mean_velocity(self) -> np.ndarray:
        local = (self.share * self.sim.state.velocity).sum(0).double().cpu().numpy()
        return local + np.asarray(self.sim.frame.velocity, dtype=np.float64)

    def about_centre(self) -> np.ndarray:
        """Positions about the centre of mass, original vertex order, float32."""
        positions = self.sim.state.positions
        return (positions - (self.share * positions).sum(0))[self.sim.inv_perm].cpu().numpy()

    def inner_energy(self) -> float:
        """Kinetic energy in the frame of the centre of mass (J)."""
        velocity = self.sim.state.velocity
        relative = velocity - (self.share * velocity).sum(0)
        return float(0.5 * (self.sim.model.vertex_mass * relative.square().sum(-1)).sum())

    def stretch_error(self) -> float:
        """Volume-weighted RMS of (principal stretch - 1) over the tets: 0 at rest shape."""
        torch = self.torch
        x = self.sim.state.positions.double()
        edges = torch.stack([x[self.tets[:, k]] - x[self.tets[:, 0]] for k in (1, 2, 3)], dim=-1)
        stretch = torch.linalg.svdvals(edges @ self.rest_inverse)
        error = (stretch - 1.0).square().mean(-1)
        return float(torch.sqrt((self.volume * error).sum() / self.volume.sum()))


class PartLoads:
    """The peak load on each body part of Boop (``tet_part`` of the mesh file).

    The load on a part is the rate of change of its momentum, without its
    weight: the sum of everything that pushes the part (the wall, and the
    rest of the body through the part's joint). ``peak_n`` is the largest
    value over one substep. ``peak_frame_n`` is the largest mean over one
    rendered frame. ``peak_g`` is ``peak_frame_n`` over the weight of the part
    at 9.81 m/s^2. "body" is the whole body: the force of the room on it.

    The crush of a part is the measure of ``docs/RANGE.md``, section 6: the
    elastic energy of the part for each kilogram. ``peak_crush_j_per_kg`` is
    the largest mean over 3 rendered frames (50 ms). ``peak_energy_j_per_kg``
    is the largest value of one substep."""

    CRUSH_FRAMES = 3

    def __init__(self, sim, mesh, settings):
        import torch

        from physics.paths import repo_root
        from tools.inverted_tets import signed_volumes

        self.sim, self.torch = sim, torch
        self.names = []
        folder = repo_root() / "assets" / "boop"
        if mesh.name != "boop" or not (folder / "boop.npz").exists():
            return
        data = np.load(folder / "boop.npz")
        names = json.loads((folder / "boop.json").read_text(encoding="utf-8"))["part_names"]
        tets = np.asarray(data["tets"], dtype=np.int64)
        part = np.asarray(data["tet_part"], dtype=np.int64)
        volume = np.abs(signed_volumes(np.asarray(data["verts"], dtype=np.float64), tets))
        weights = np.zeros((len(names) + 1, mesh.num_verts))
        for corner in range(4):
            np.add.at(weights, (part, tets[:, corner]), settings.density * volume / 4.0)
        weights[-1] = weights[:-1].sum(0)
        self.names = [*names, "body"]
        self.mass = weights.sum(1)
        self.weights = torch.as_tensor(weights, dtype=torch.float64, device=sim.device)
        self.dt = settings.dt
        self.span = settings.substeps()
        self.peak = np.zeros(len(self.names))
        self.peak_frame = np.zeros(len(self.names))
        self.window = []
        self.last = self._momentum()
        # The crush: the parts in the tet order of the solver. Only when the tets of the scene are the tets of
        # the mesh file (a check of the order, row by row).
        self.part_rows = None
        self.energy_peak = np.zeros(len(self.names))
        self.crush_peak = np.zeros(len(self.names))
        self.energy_window = []
        order = sim.tet_order.cpu().numpy()
        if hasattr(sim, "tet_energies") and np.array_equal(np.sort(sim.tets.cpu().numpy(), axis=1),
                                                           np.sort(tets[order], axis=1)):
            rows = np.zeros((len(names) + 1, len(tets)))
            rows[part[order], np.arange(len(tets))] = 1.0
            rows[-1] = 1.0
            self.part_rows = torch.as_tensor(rows / self.mass[:, None], dtype=torch.float64, device=sim.device)

    def _momentum(self) -> np.ndarray:
        return (self.weights @ self.sim.velocity.double()).cpu().numpy()

    def update(self) -> None:
        """Call after every substep."""
        if not self.names:
            return
        now = self._momentum()
        force = (now - self.last) / self.dt - self.mass[:, None] * self.sim.gravity()[None, :]
        self.last = now
        if not np.isfinite(force).all():
            return
        self.peak = np.maximum(self.peak, np.linalg.norm(force, axis=1))
        self.window = [*self.window[-(self.span - 1):], force] if self.span > 1 else [force]
        if len(self.window) == self.span:
            self.peak_frame = np.maximum(self.peak_frame, np.linalg.norm(np.mean(self.window, axis=0), axis=1))
        if self.part_rows is None:
            return
        energy = (self.part_rows @ self.sim.tet_energies().double()).cpu().numpy()
        if not np.isfinite(energy).all():
            return
        self.energy_peak = np.maximum(self.energy_peak, energy)
        span = self.CRUSH_FRAMES * self.span
        self.energy_window = [*self.energy_window[-(span - 1):], energy]
        if len(self.energy_window) == span:
            self.crush_peak = np.maximum(self.crush_peak, np.mean(self.energy_window, axis=0))

    def report(self) -> dict:
        out = {name: {"mass_kg": round(float(self.mass[i]), 4), "peak_n": round(float(self.peak[i]), 1),
                      "peak_frame_n": round(float(self.peak_frame[i]), 1),
                      "peak_g": round(float(self.peak_frame[i] / (9.81 * self.mass[i])), 1)}
               for i, name in enumerate(self.names)}
        if self.part_rows is not None:
            for i, name in enumerate(self.names):
                out[name]["peak_crush_j_per_kg"] = round(float(self.crush_peak[i]), 2)
                out[name]["peak_energy_j_per_kg"] = round(float(self.energy_peak[i]), 2)
        return out


def turned(positions: np.ndarray, lead: str) -> np.ndarray:
    """``positions`` (about the origin) with the part ``lead`` toward +X."""
    turn = LEADS[lead]
    if turn is None:
        return positions
    axis, degrees = turn
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    matrix = (np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]) if axis == "z"
              else np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]))
    return positions @ matrix.T


def build(preset: str, mesh, positions, velocity, room, **changes):
    from physics.game_sim import GameSim

    settings = G.solver_settings(preset, **changes)
    return GameSim(mesh, settings, positions=positions, velocity=velocity, room=room), settings


def upright(mesh, lift: float) -> np.ndarray:
    rest = np.asarray(mesh.verts, dtype=np.float64)
    return rest + np.array([0.0, lift - rest[:, 1].min(), 0.0])


def timed_frames(sim, substeps: int, frames: int, before_frame=None) -> dict:
    """Frames at the pace of 60 Hz with the keep-warm rule. The first frame after a new state runs on the host
    and is left out."""
    from m1_measure import Pacer, _stats

    pacer = Pacer("warm")
    times = []
    for frame in range(frames):
        if before_frame is not None:
            before_frame(frame)
        times.append(pacer.frame(sim, substeps))
    pacer.close()
    return {**_stats(times[1:]), "frame_ms": [round(v, 3) for v in times], "finite": bool(sim.is_finite())}


# --------------------------------------------------------------------------
# flight: the moving frame against the world frame (item G, 1)
# --------------------------------------------------------------------------

def flight_start(mesh, speed: float):
    rest = np.asarray(mesh.verts, dtype=np.float64)
    centre = rest.mean(0)
    wide = 1.0 / np.sqrt(FLIGHT_SQUASH)
    positions = (rest - centre) * np.array([wide, FLIGHT_SQUASH, wide])
    velocity = np.cross(np.asarray(FLIGHT_SPIN), positions) + np.array([speed, 0.0, 0.0])
    return positions, velocity


def flight_case(args, mesh, speed: float, moving: bool, reference) -> tuple:
    positions, velocity = flight_start(mesh, speed)
    sim, settings = build(args.preset, mesh, positions, velocity, far_room(), **{**args.changes, "comoving": moving})
    if not args.gravity:
        sim.set_gravity((0.0, 0.0, 0.0))
    substeps = settings.substeps()
    frames = int(round(FLIGHT_SECONDS / FRAME))
    row = {"speed": speed, "frame": "moving" if moving else "world", "gravity": bool(args.gravity),
           "v_max": settings.v_max, "preset": args.preset}
    if args.timed:
        row["timing"] = timed_frames(sim, substeps, frames)
        row["passes_time"] = bool(row["timing"]["p99_ms"] <= LIMIT_MS)
        return row, None
    shape, watch = Shape(sim), Watch(sim, mesh, energy_limit=float("inf"), gravity=None if args.gravity else 0.0)
    shapes, drift, inner, alive = [], [], [], True
    gravity = np.array([0.0, -settings.gravity if args.gravity else 0.0, 0.0])
    for frame in range(frames):
        for substep in range(substeps):
            sim.step(1)
            alive = watch.check(frame, substep, energy=False)
            if not alive:
                break
        if not alive:
            break
        shapes.append(shape.about_centre())
        expected = np.array([speed, 0.0, 0.0]) + gravity * sim.time
        drift.append(float(np.linalg.norm(shape.mean_velocity() - expected)))
        inner.append(shape.inner_energy())
    shapes = np.asarray(shapes)
    row.update(frames=len(shapes), checks=watch.track, physics_ok=watch.passed(),
               mean_velocity_error_max=max(drift) if drift else None,
               inner_energy_j={"start": inner[0] if inner else None, "end": inner[-1] if inner else None},
               stretch_error_end=shape.stretch_error() if alive else None)
    if reference is not None and len(shapes):
        count = min(len(shapes), len(reference))
        delta = shapes[:count].astype(np.float64) - reference[:count].astype(np.float64)
        rms = np.sqrt((delta ** 2).sum(-1).mean(-1))
        row["shape_difference_mm"] = {"max": 1000.0 * float(rms.max()), "end": 1000.0 * float(rms[-1]),
                                      "at_frame": int(np.argmax(rms)), "frames": count,
                                      "by_half_second": [1000.0 * float(rms[min(i, count - 1)])
                                                         for i in range(29, frames, 30)]}
    return row, shapes


def command_flight(args, done, save) -> None:
    mesh = bench.load_mesh(args.mesh)
    reference = None
    speeds = (0.0, *(speed for speed in args.speeds if speed > 0.0)) if args.speeds else FLIGHT_SPEEDS
    for speed in speeds:
        for moving in (False, True):
            key = f"{speed:g}/{'moving' if moving else 'world'}/{'g' if args.gravity else '0g'}/{'t' if args.timed else 'p'}"
            if key in done and not (reference is None and not args.timed):
                continue
            row, shapes = flight_case(args, mesh, speed, moving, reference)
            if reference is None and not args.timed:        # the reference: no mean speed, the world frame
                reference = shapes
                row["reference"] = True
            if key not in done:
                save(key, row)
            if args.timed:
                print(f"flight {args.preset} {speed:g} m/s {row['frame']:6s}: median {row['timing']['median_ms']:.2f}, "
                      f"p99 {row['timing']['p99_ms']:.2f}, max {row['timing']['max_ms']:.2f} ms", flush=True)
            else:
                difference = row.get("shape_difference_mm", {})
                first = row["checks"]["first_fail"]
                print(f"flight {args.preset} {speed:g} m/s {row['frame']:6s}: shape difference max "
                      f"{difference.get('max', 0.0):.3f} mm, end {difference.get('end', 0.0):.3f} mm, mean velocity "
                      f"error {row['mean_velocity_error_max']}, "
                      f"{'ok' if first is None else 'FAIL: ' + first['check'] + ' at frame ' + str(first['frame'])}",
                      flush=True)


# --------------------------------------------------------------------------
# landing: a floor that moves fast under the body (item G, 2)
# --------------------------------------------------------------------------

def landing_case(args, mesh, along: float, into: float, **changes) -> dict:
    positions = upright(mesh, 0.10)
    velocity = np.tile(np.array([along, -into, 0.0]), (len(positions), 1))
    sim, settings = build(args.preset, mesh, positions, velocity, far_room(floor=True), **changes)
    substeps = settings.substeps()
    frames = int(round(LANDING_SECONDS / FRAME))
    row = {"along": along, "into": into, "preset": args.preset, "changes": {k: v for k, v in changes.items()}}
    if args.timed:
        row["timing"] = timed_frames(sim, substeps, frames)
        row["passes_time"] = bool(row["timing"]["p99_ms"] <= LIMIT_MS)
        return row
    shape, watch = Shape(sim), Watch(sim, mesh)
    volume, speed, alive = [], [], True
    for frame in range(frames):
        for substep in range(substeps):
            sim.step(1)
            alive = watch.check(frame, substep)
            if not alive:
                break
        if not alive:
            break
        volume.append(sim.volume_ratio())
        speed.append(float(np.linalg.norm(shape.mean_velocity())))
    low = [index for index, value in enumerate(volume) if value < VOLUME_BACK]
    volume_back = bool(alive and volume and volume[-1] >= VOLUME_BACK)
    row.update(frames=len(volume), checks=watch.track, volume_min=min(volume) if volume else None,
               volume_end=volume[-1] if volume else None, volume_back=volume_back,
               volume_low_last_frame=low[-1] if low else None,
               speed_end=speed[-1] if speed else None, distance=float(shape.centre()[0]) if alive else None,
               stretch_error_end=shape.stretch_error() if alive else None,
               passed=bool(watch.passed() and volume_back))
    return row


def command_landing(args, done, save) -> None:
    mesh = bench.load_mesh(args.mesh)
    alongs = args.along or LANDING_ALONG
    intos = args.into or LANDING_INTO
    for along in alongs:
        for into in intos:
            key = f"{along:g}/{into:g}/{'t' if args.timed else 'p'}{args.suffix}"
            if key in done:
                continue
            row = landing_case(args, mesh, float(along), float(into), **args.changes)
            save(key, row)
            if args.timed:
                print(f"landing {args.preset} {along:g} along, {into:g} into: median {row['timing']['median_ms']:.2f}, "
                      f"p99 {row['timing']['p99_ms']:.2f}, max {row['timing']['max_ms']:.2f} ms", flush=True)
            else:
                first = row["checks"]["first_fail"]
                print(f"landing {args.preset} {along:g} along, {into:g} into: depth {row['checks']['depth_mm']:.2f} mm, "
                      f"I_self {row['checks']['i_self']}, inverted {row['checks']['inverted']}, energy "
                      f"{row['checks']['energy_max'] / row['checks']['energy_start']:.3f} x, volume min "
                      f"{row['volume_min']}, end {row['volume_end']} | "
                      f"{'PASS' if row['passed'] else 'FAIL: ' + (first['check'] + ' at frame ' + str(first['frame']) if first else 'volume')}",
                      flush=True)


# --------------------------------------------------------------------------
# prop: a kinematic bowling ball through a Boop at rest (the parity target)
# --------------------------------------------------------------------------

def prop_case(args, mesh, speed: float, **changes) -> dict:
    import torch

    rest = np.asarray(mesh.verts, dtype=np.float64)
    positions = rest - rest.mean(0)
    sim, settings = build(args.preset, mesh, positions, np.zeros_like(positions), far_room(), **changes)
    sim.set_gravity((0.0, 0.0, 0.0))
    substeps = settings.substeps()
    chest = positions[np.asarray(mesh.vertex_sets["chest"], dtype=np.int64)].mean(0)
    # The ball comes from the front (the +z side of Boop at rest) at the height of the chest and flies along -z.
    reach = float(np.abs(positions[:, 2]).max())
    start = np.array([chest[0], chest[1], reach + BALL_RADIUS + 0.30])
    sim.set_box(0, start, (BALL_RADIUS,) * 3, BALL_RADIUS)
    travel = 2.0 * (reach + BALL_RADIUS) + 0.60
    frames = int(np.ceil(travel / speed / FRAME)) + 30          # the ball passes, then 0.5 s more
    row = {"speed": speed, "preset": args.preset, "radius": BALL_RADIUS, "changes": dict(changes),
           "thickness_rule": 2.0 * speed * settings.dt}

    def move(frame: int) -> None:
        sim.move_box(0, start - np.array([0.0, 0.0, speed * FRAME * (frame + 1)]))

    if args.timed:
        row["timing"] = timed_frames(sim, substeps, frames, before_frame=move)
        row["passes_time"] = bool(row["timing"]["p99_ms"] <= LIMIT_MS)
        return row
    shape = Shape(sim)
    mass = float(sim.vertex_mass.sum())
    # An elastic hit by a ball of unlimited mass gives the body at most twice the speed of the ball.
    watch = Watch(sim, mesh, energy_limit=ENERGY_FACTOR * 0.5 * mass * (2.0 * speed) ** 2, gravity=0.0)
    alive, body_speed, first_touch = True, [], None
    for frame in range(frames):
        move(frame)
        for substep in range(substeps):
            sim.step(1)
            centre = start - np.array([0.0, 0.0, speed * (frame * FRAME + (substep + 1) * settings.dt)])
            apart = (sim.positions - torch.as_tensor(centre, dtype=torch.float32, device=sim.device)).norm(dim=-1)
            inside = float(BALL_RADIUS - apart.min())
            if inside > -settings.body_contact_radius and first_touch is None:
                first_touch = frame
            alive = watch.check(frame, substep, extra_depth=max(0.0, inside))
            if not alive:
                break
        if not alive:
            break
        body_speed.append(float(np.linalg.norm(shape.mean_velocity())))
    row.update(frames=len(body_speed), first_touch_frame=first_touch, checks=watch.track,
               body_speed_max=max(body_speed) if body_speed else None,
               body_speed_end=body_speed[-1] if body_speed else None,
               volume_end=sim.volume_ratio() if alive else None,
               stretch_error_end=shape.stretch_error() if alive else None,
               passed=bool(watch.passed() and first_touch is not None))
    return row


def command_prop(args, done, save) -> None:
    mesh = bench.load_mesh(args.mesh)
    for speed in args.speeds or PROP_SPEEDS:
        key = f"{speed:g}/{'t' if args.timed else 'p'}{args.suffix}"
        if key in done:
            continue
        row = prop_case(args, mesh, float(speed), **args.changes)
        save(key, row)
        if args.timed:
            print(f"prop {args.preset} {speed:g} m/s: median {row['timing']['median_ms']:.2f}, p99 "
                  f"{row['timing']['p99_ms']:.2f}, max {row['timing']['max_ms']:.2f} ms", flush=True)
        else:
            first = row["checks"]["first_fail"]
            print(f"prop {args.preset} {speed:g} m/s: body speed {row['body_speed_end']}, depth "
                  f"{row['checks']['depth_mm']:.2f} mm, I_self {row['checks']['i_self']}, inverted "
                  f"{row['checks']['inverted']}, min J {row['checks']['min_j']:.3f} | "
                  f"{'PASS' if row['passed'] else 'FAIL: ' + (first['check'] + ' at frame ' + str(first['frame']) if first else 'no touch')}",
                  flush=True)


# --------------------------------------------------------------------------
# recovery: the volume and the shape after one hard hit
# --------------------------------------------------------------------------

def recovery_case(args, mesh, speed: float) -> dict:
    rest = np.asarray(mesh.verts, dtype=np.float64)
    positions = turned(rest - rest.mean(0), args.lead)
    reach = float(positions[:, 0].max())
    wall = reach + 0.10
    direction = np.array((1.0, 0.0, 0.0) if args.head_on else RECOVERY_DIRECTION)
    direction = direction / np.linalg.norm(direction)
    velocity = np.tile(speed * direction, (len(positions), 1))
    sim, settings = build(args.preset, mesh, positions, velocity, far_room(wall_x=wall), **args.changes)
    sim.set_gravity((0.0, 0.0, 0.0))
    substeps = settings.substeps()
    shape, watch, loads = Shape(sim), Watch(sim, mesh, gravity=0.0), PartLoads(sim, mesh, settings)
    frames = int(round(RECOVERY_SECONDS / FRAME))
    volume, stretch, touching, alive = [], [], [], True
    speed_back = 0.0
    for frame in range(frames):
        for substep in range(substeps):
            sim.step(1)
            loads.update()
            alive = watch.check(frame, substep)
            if not alive:
                break
        if not alive:
            break
        volume.append(sim.volume_ratio())
        stretch.append(shape.stretch_error())
        touching.append(bool(float(sim.positions[:, 0].max()) > wall - settings.body_contact_radius))
        speed_back = max(speed_back, -float(shape.mean_velocity()[0]))
    volume, stretch = np.asarray(volume), np.asarray(stretch)
    row = {"speed": speed, "preset": args.preset, "frames": len(volume), "checks": watch.track,
           "physics_ok": watch.passed(), "direction": direction.tolist(), "speed_into_wall": float(speed * direction[0]),
           "changes": dict(args.changes), "lead": args.lead, "part_loads": loads.report(),
           "speed_back": speed_back, "v_max": float(sim.v_max)}
    if alive and touching.count(True):
        hit = touching.index(True)
        squeezed = hit + int(np.argmax(stretch[hit:hit + 30]))
        low = np.nonzero(volume < VOLUME_BACK)[0]
        bent = np.nonzero(stretch[squeezed:] > SHAPE_BACK)[0]
        row.update(
            hit_frame=hit, most_squeezed_frame=squeezed, volume_min=float(volume.min()),
            stretch_error_max=float(stretch.max()), stretch_error_end=float(stretch[-1]),
            volume_back_s=0.0 if not len(low) else (None if low[-1] == len(volume) - 1
                                                    else float((low[-1] + 1 - hit) * FRAME)),
            shape_back_s=0.0 if not len(bent) else (None if bent[-1] == len(stretch) - squeezed - 1
                                                    else float((squeezed + bent[-1] + 1 - hit) * FRAME)),
            volume_by_tenth_s=[round(float(volume[min(hit + 6 * i, len(volume) - 1)]), 4) for i in range(0, 21)],
            stretch_by_tenth_s=[round(float(stretch[min(hit + 6 * i, len(stretch) - 1)]), 4) for i in range(0, 21)])
    return row


def command_recovery(args, done, save) -> None:
    mesh = bench.load_mesh(args.mesh)
    for speed in args.speeds or RECOVERY_SPEEDS:
        key = (f"{speed:g}{'/head-on' if args.head_on else ''}{'' if args.lead == 'hand' else '/lead=' + args.lead}"
               f"{args.suffix}")
        if key in done:
            continue
        row = recovery_case(args, mesh, float(speed))
        save(key, row)
        loads = row.get("part_loads") or {}
        if loads:
            print("  peak load of a frame, N (g): " + ", ".join(
                f"{name} {part['peak_frame_n']:.0f} ({part['peak_g']:.0f})" for name, part in loads.items()),
                flush=True)
            if "peak_crush_j_per_kg" in next(iter(loads.values())):
                print("  peak crush over 50 ms, J/kg: " + ", ".join(
                    f"{name} {part['peak_crush_j_per_kg']:.1f}" for name, part in loads.items()), flush=True)
        print(f"recovery {args.preset} {speed:g} m/s: volume min {row.get('volume_min')}, back to {VOLUME_BACK} after "
              f"{row.get('volume_back_s')} s; stretch error max {row.get('stretch_error_max')}, under {SHAPE_BACK} "
              f"after {row.get('shape_back_s')} s; physics {'ok' if row['physics_ok'] else row['checks']['first_fail']}",
              flush=True)


# --------------------------------------------------------------------------

def command_report(args) -> int:
    folder = runs_dir() / "m1"
    for path in sorted(folder.glob("range_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        print(f"\n### {data['command']} on {data['preset']} ({path.name})\n")
        for key, row in data["rows"].items():
            timing = row.get("timing")
            if timing:
                print(f"- {key}: median {timing['median_ms']:.2f}, p99 {timing['p99_ms']:.2f}, max {timing['max_ms']:.2f} ms, "
                      f"clean {row.get('clean')}")
                continue
            checks = row.get("checks", {})
            first = checks.get("first_fail")
            facts = {k: row[k] for k in ("shape_difference_mm", "mean_velocity_error_max", "volume_min", "volume_end",
                                         "body_speed_end", "volume_back_s", "shape_back_s", "stretch_error_max",
                                         "speed_end", "distance") if k in row}
            print(f"- {key}: depth {checks.get('depth_mm', 0.0):.2f} mm, I_self {checks.get('i_self')}, inverted "
                  f"{checks.get('inverted')}, energy {checks.get('energy_max', 0.0):.2f} of limit "
                  f"{checks.get('energy_limit', 0.0):.2f} J, first failure {first}, {facts}")
    return 0


COMMANDS = {"flight": command_flight, "landing": command_landing, "prop": command_prop, "recovery": command_recovery}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=[*COMMANDS, "report"])
    parser.add_argument("--preset", default="jelly", choices=list(G.VALID_PRESETS))
    parser.add_argument("--mesh", default="boop")
    parser.add_argument("--timed", action="store_true", help="the frame time at the pace of 60 Hz (a quiet GPU)")
    parser.add_argument("--gravity", action="store_true", help="flight: with gravity (the default has none)")
    parser.add_argument("--speeds", nargs="+", type=float, help="prop, recovery: the speeds, m/s")
    parser.add_argument("--along", nargs="+", type=float, help="landing: speeds along the floor, m/s")
    parser.add_argument("--into", nargs="+", type=float, help="landing: speeds into the floor, m/s")
    parser.add_argument("--wait", type=float, default=1800.0, help="seconds to wait for the GPU")
    parser.add_argument("--leave-flag", action="store_true")
    parser.add_argument("--name")
    parser.add_argument("--head-on", action="store_true",
                        help="recovery: straight into the wall, one hand first (default: the direction of T3)")
    parser.add_argument("--lead", default="hand", choices=list(LEADS),
                        help="recovery: the part that reaches the wall first in a straight hit")
    parser.add_argument("--set", nargs="+", default=[], metavar="KEY=VALUE",
                        help="changes of the settings of the game, for an attempt (JSON values: hard_room=true "
                             "tet_dat=true)")
    args = parser.parse_args(argv)
    args.changes = {}
    for item in args.set:
        key, _, value = item.partition("=")
        try:
            args.changes[key] = json.loads(value)
        except json.JSONDecodeError:
            args.changes[key] = value
    args.suffix = "".join(f"/{key}={value}" for key, value in sorted(args.changes.items()))
    if args.command == "report":
        return command_report(args)

    name = args.name or f"range_{args.command}_{args.preset}"
    path = out_path(name)
    result = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"tool": "m1-range-1", "rows": {}}
    result.update(command=args.command, preset=args.preset)

    benchenv.note_baseline()
    with benchenv.HostLoad() as host, benchenv.BenchFlag(f"m1_range {name}", active=bool(args.timed)) as flag,             benchenv.UntimedFlag(f"m1_range {name}", active=not args.timed):
        if args.timed and args.leave_flag:
            flag.leave()
        if args.timed:
            time.sleep(5.0)
        report = benchenv.wait_until_clean(host=host if args.timed else None, timeout=args.wait,
                                           share_with_training=not args.timed, flag=flag if args.timed else None,
                                           log=lambda line: print(line, flush=True))
        if not report["clean"]:
            print(f"PAUSED: needs GPU ({'; '.join(report.get('reasons', []))}). Owed: {name}", flush=True)
            return NOT_CLEAN
        result["gpu"] = bench.gpu_line()
        stopped = []

        def save(key: str, row: dict) -> None:
            if args.timed:
                time.sleep(bench.IDLE_BEFORE_READING)
                load = benchenv.load_report(host=host)
                row["clean"] = load["clean"]
                row["load"] = load
            result["rows"][key] = row
            bench._atomic_json(path, result)
            if benchenv.game_processes():
                stopped.append(key)
                raise KeyboardInterrupt

        try:
            COMMANDS[args.command](args, set(result["rows"]), save)
        except KeyboardInterrupt:
            if not stopped:
                raise
            print(f"PAUSED: needs GPU (a game runs). Owed: the rest of {name}", flush=True)
            return NOT_CLEAN
    print(f"wrote runs/m1/{path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
