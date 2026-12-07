"""The co-moving frame of the solver: when it is chosen and how fast it moves.

Host arithmetic only (NumPy, no GPU), so the rules can be tested without one.
``physics.sim.Sim`` applies them to the solver state.

The frame. The solver gets the body in a frame that moves with the body:
world position = solver position + ``offset``, world velocity = solver
velocity + ``velocity``. The room moves the other way. It exists because DAT
bounds the motion of a vertex per projection relative to the last detection,
and a body that flies across the room would pay for its rigid motion with
contact detections.

What is exact and what is not:

* Inertia, elasticity, self contact, gravity, damping and friction are the
  same in every such frame (a Galilean change of frame; with damping
  ``d = exp(-rate * dt)`` the frame slows down with the body:
  ``offset' = offset + dt * d * w``, ``w' = d * w``).
* The collider query is NOT the same in general. The solver looks for the
  closest collider point from the position at the START of a substep against
  the collider at the END of it. In a moving frame that is a query from the
  start position plus the motion of the frame over the substep. It finds the
  same plane on a large flat face (the room of M0: each wall reaches 0.5 m
  past every corner). It can find another point at an edge, at a corner or on
  a curved collider.
* The query culls a vertex that is farther than ``COLLIDER_CULL_RADIUS`` from
  a collider. A frame that moves away from a surface that a vertex still
  touches would cull that vertex when the frame moves more than the cull
  radius minus the contact radius in one substep. ``speed_cap`` keeps the
  frame below that speed (14.4 m/s at dt 1/300 s). The body then moves in the
  frame at the rest of its speed.

When it is chosen. The frame velocity is chosen only at the start of a
rendered frame: at substep indices that are a multiple of ``period``. One
call of ``Sim.step(5)`` and five calls of ``Sim.step(1)`` therefore move the
frame at the same moments and run the same dynamics. That is binding for
every path that measures or plays (the pass with a check after every substep,
the timed pass, the one-frame measurement, the reference rollouts and
``Sim.advance_frame``).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

__all__ = ["MovingFrame", "COLLIDER_CULL_RADIUS", "FRAME_VELOCITIES"]

# third_party/nedo/nedo/solver/graph.py: cull_radius = max(0.05, body_contact_radius + query_radius)
COLLIDER_CULL_RADIUS = 0.05

# SimSettings.frame_velocity: the world velocity that the frame follows.
#   "mean"      the mass-weighted mean velocity
#   "midrange"  the middle of the range of the vertex velocities on each axis
#   "robust"    the middle of the 2nd and the 98th percentile on each axis
FRAME_VELOCITIES = ("mean", "midrange", "robust")


def _zeros() -> np.ndarray:
    return np.zeros(3)


@dataclass
class MovingFrame:
    dt: float                          # substep, seconds
    damping_rate: float = 0.0          # 1/s, the damping of the settings
    refresh_speed: float = 0.0         # m/s, the speed at which DAT refreshes begin
    period: int = 1                    # substeps between two choices of the frame velocity
    speed_cap: float | None = None     # m/s, the largest speed of the frame (None: no cap)
    offset: np.ndarray = field(default_factory=_zeros)       # world = solver + offset
    velocity: np.ndarray = field(default_factory=_zeros)     # world = solver + velocity

    @classmethod
    def for_settings(cls, settings, frame_dt: float = 1.0 / 60.0) -> "MovingFrame":
        """The frame of a ``SimSettings``. The period is one rendered frame;
        when dt does not divide it, the frame is chosen on every substep."""
        try:
            period = settings.substeps(frame_dt)
        except ValueError:
            period = 1
        cull = max(COLLIDER_CULL_RADIUS, settings.body_contact_radius + settings.query_radius)
        cap = (cull - settings.body_contact_radius) / settings.dt
        return cls(dt=settings.dt, damping_rate=settings.damping_rate, refresh_speed=settings.refresh_speed,
                   period=period, speed_cap=cap)

    def reset(self) -> None:
        self.offset, self.velocity = _zeros(), _zeros()

    @property
    def moving(self) -> bool:
        return bool(self.velocity.any())

    def due(self, step_index: int) -> bool:
        """True at the substep indices where the frame velocity is chosen."""
        return int(step_index) % self.period == 0

    def schedule(self, step_index: int, count: int) -> list:
        """Cut ``count`` substeps from ``step_index`` at the moments where the
        frame is chosen. Returns ``[(choose, substeps), ...]``: choose the
        frame velocity first when ``choose`` is True, then advance."""
        parts = []
        index, left = int(step_index), int(count)
        while left > 0:
            chunk = min(left, self.period - index % self.period)
            parts.append((self.due(index), chunk))
            index, left = index + chunk, left - chunk
        return parts

    def choose(self, target) -> np.ndarray:
        """The frame velocity for a body whose world velocity (mean or
        midrange) is ``target``: zero when the motion alone would start no DAT
        refresh, and never faster than ``speed_cap``."""
        target = np.asarray(target, dtype=np.float64)
        speed = float(np.linalg.norm(target))
        if not np.isfinite(speed) or speed < 0.5 * self.refresh_speed:
            return _zeros()
        if self.speed_cap is not None and speed > self.speed_cap:
            target = target * (self.speed_cap / speed)
        return target.copy()

    def advance(self, count: int) -> np.ndarray:
        """Move the frame over ``count`` substeps. Returns the offsets at the
        start and after each substep, shape (count + 1, 3)."""
        damping = float(np.exp(-self.damping_rate * self.dt))
        offsets = [self.offset]
        offset, velocity = self.offset, self.velocity
        for _ in range(int(count)):
            offset = offset + self.dt * damping * velocity
            velocity = damping * velocity
            offsets.append(offset)
        self.offset, self.velocity = offset, velocity
        return np.asarray(offsets, dtype=np.float64)
