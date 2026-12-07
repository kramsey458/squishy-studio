"""Second-order time stepping through backward-Euler-type solves.

The solver (NeDO) minimises one incremental potential per substep:

    x_new = argmin_x  |x - target|_M^2 / (2 h^2) + U(x)                     (1)

with U the elastic, contact and gravity energy. Today ``target = x_n + dt v_n``
and ``h = dt`` (backward Euler). This module maps other integrators onto the
same problem (1): each step is one or more solves of (1), each with its own
``target`` and ``h``. The network, its weights and its kernels do not change.

Every solve here has the same three parts:

    reference  r        a point that the solve starts its velocity from
    velocity   w        the velocity that the target carries
    step       h        the effective step of (1)

    target = r + h w,   and after the solve   v = (x_new - r) / h.          (2)

``r`` is also the friction reference (the vendored friction measures slip as
``x - current``; pass ``current = r`` so that ``x - r = h v``).

Schemes (equations; derivations in the card notes of the research lab):

* Backward Euler (BE):  r = x_n, w = v_n, h = dt.
* Two-step blend, factor theta in [0, 1] (theta = 0: BDF2, theta = 1: BE).
  A linear two-step method x_{n+1} = a1 x_n + a0 x_{n-1} + beta dt v_{n+1},
  v_{n+1} = a1 v_n + a0 v_{n-1} + beta dt a(x_{n+1}) with
      a0 = -(1 - theta)/3,  a1 = 1 - a0,  beta = (2 + theta)/3.
  Then r = a1 x_n + a0 x_{n-1}, w = a1 v_n + a0 v_{n-1}, h = beta dt.
  BDF2 (theta = 0): target = (4 x_n - x_{n-1})/3 + (2 dt/9)(4 v_n - v_{n-1}),
  weight m / (2 h^2) with h = 2 dt/3, v_{n+1} = (3 x_{n+1} - 4 x_n + x_{n-1})/(2 dt).
  Brown, Overby, Forootaninia, Narain, "Accurate Dissipative Forces in
  Optimization Integrators", ACM TOG 37(6) 2018, eq. 12 and Table 1.
  Every theta is consistent (a1 + a0 = 1, 2 - a1 = beta) and Galilean
  invariant (beta - a0 = 1). Order 2 at theta = 0, order 1 otherwise.
* SDIRK2 (Alexander's two-stage, L-stable, order 2, gamma = 1 - 1/sqrt 2),
  recommended by Loeschner, Longva, Jeske, Kugelstadt, Bender, "Higher-Order
  Time Integration for Deformable Solids", CGF 39(8) 2020. For a mechanical
  system each stage is a solve (1) with h = gamma dt, and no force is
  evaluated between the stages:
      stage 1: r = x_n, w = v_n                       -> X1, V1 = (X1 - x_n)/(gamma dt)
      stage 2: r = x_n + (1 - gamma) dt V1,
               w = ((2 gamma - 1) v_n + (1 - gamma) V1) / gamma   -> x_{n+1}, v_{n+1} by (2).
  It is a one-step method: it needs no history, so it can take the substeps
  where BDF2 cannot (new contact, a reset, a teleport, a tear).

The event rule: a two-step scheme falls back to a one-step scheme (BE, or
SDIRK2 in the scheme "bdf2+sdirk2") on a substep with new contact, after a
reset, and when no history exists.

``window`` gives the part of the substep that a solve spans, as fractions
(begin, end): the colliders of a solve move from time t_n + begin dt to
t_n + end dt. end - begin = h / dt.

Functions take and return arrays (NumPy arrays or PyTorch tensors: only + - *
/ are used). No solver is inside: ``step`` takes the solve as a function.

Gravity is part of U in the vendored energy (a linear potential), so no target
holds a gravity term. The vendored ``damping_rate`` must be 0 with these
schemes: use ``laws.ring_time`` for damping.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

SDIRK2_GAMMA = 1.0 - 1.0 / math.sqrt(2.0)
SCHEMES = ("be", "bdf2", "sdirk2", "bdf2+sdirk2")


@dataclass(frozen=True)
class Solve:
    """One backward-Euler-type solve (1). ``target = reference + h * velocity``."""

    reference: Any            # (n, 3): velocity reference and friction reference
    velocity: Any             # (n, 3): velocity that the target carries
    h: float                  # effective step of (1): inertia weight m / (2 h^2)
    window: tuple[float, float]  # (begin, end) of the solve inside the substep, fractions of dt

    @property
    def target(self):
        return self.reference + self.h * self.velocity


def velocity_after(x_new, solve: Solve):
    """Velocity rule (2): v = (x_new - reference) / h."""
    return (x_new - solve.reference) / solve.h


def blend_coefficients(theta: float) -> tuple[float, float, float]:
    """(a1, a0, beta) of the two-step blend. theta = 0: BDF2; theta = 1: backward Euler."""
    if not 0.0 <= theta <= 1.0:
        raise ValueError(f"theta {theta} is outside [0, 1]")
    a0 = -(1.0 - theta) / 3.0
    return 1.0 - a0, a0, (2.0 + theta) / 3.0


def backward_euler(x_n, v_n, dt: float) -> Solve:
    return Solve(x_n, v_n, dt, (0.0, 1.0))


def two_step(x_n, v_n, x_prev, v_prev, dt: float, theta: float = 0.0) -> Solve:
    """The BDF2 / backward-Euler blend. theta = 0 is BDF2 exactly; theta = 1 is backward Euler."""
    a1, a0, beta = blend_coefficients(theta)
    if a0 == 0.0:
        return backward_euler(x_n, v_n, dt)
    reference = a1 * x_n + a0 * x_prev
    velocity = a1 * v_n + a0 * v_prev
    return Solve(reference, velocity, beta * dt, (1.0 - beta, 1.0))


def bdf2(x_n, v_n, x_prev, v_prev, dt: float) -> Solve:
    return two_step(x_n, v_n, x_prev, v_prev, dt, 0.0)


def sdirk2_stage1(x_n, v_n, dt: float) -> Solve:
    g = SDIRK2_GAMMA
    return Solve(x_n, v_n, g * dt, (0.0, g))


def sdirk2_stage2(x_n, v_n, v_stage1, dt: float) -> Solve:
    """``v_stage1`` is V1 = velocity_after(X1, stage 1)."""
    g = SDIRK2_GAMMA
    reference = x_n + ((1.0 - g) * dt) * v_stage1
    velocity = ((2.0 * g - 1.0) / g) * v_n + ((1.0 - g) / g) * v_stage1
    return Solve(reference, velocity, g * dt, (1.0 - g, 1.0))


def choose_theta(theta: float, *, new_contact: bool = False, after_reset: bool = False,
                 has_history: bool = True) -> float:
    """The event rule for the two-step blend: backward Euler (theta = 1) on a substep with new
    contact, after a reset, and when no history exists; ``theta`` otherwise."""
    if new_contact or after_reset or not has_history:
        return 1.0
    return theta


def shift_history(x_prev, v_prev, velocity_change, dt: float):
    """History (x_{n-1}, v_{n-1}) after the co-moving frame changes its velocity by
    ``velocity_change`` (new minus old) at t_n. The solver state's velocity then changes by
    ``-velocity_change`` (physics/sim.py ``_set_frame_velocity``) and its positions do not.
    The history must move as if the new frame had always moved:
    x_{n-1} += dt * change, v_{n-1} -= change. Every two-step scheme here is Galilean
    invariant (beta - a0 = 1), so the step is then the same motion seen from the new frame."""
    return x_prev + dt * velocity_change, v_prev - velocity_change


SolveFunction = Callable[[Solve], Any]


def step(scheme: str, solve: SolveFunction, x_n, v_n, dt: float, history=None, *, theta: float = 0.0,
         event: bool = False):
    """Advance one substep. ``solve(Solve) -> x_new`` is the caller's solver of (1).

    ``history`` is (x_{n-1}, v_{n-1}) or None. ``event`` is True on a substep with new contact or
    after a reset. Returns (x_{n+1}, v_{n+1}, new_history); new_history = (x_n, v_n).
    """
    if scheme not in SCHEMES:
        raise ValueError(f"scheme {scheme!r}: use one of {SCHEMES}")
    has_history = history is not None
    one_step = scheme == "sdirk2" or (scheme == "bdf2+sdirk2" and (event or not has_history))
    if one_step:
        s1 = sdirk2_stage1(x_n, v_n, dt)
        v1 = velocity_after(solve(s1), s1)
        s2 = sdirk2_stage2(x_n, v_n, v1, dt)
        x_new = solve(s2)
        return x_new, velocity_after(x_new, s2), (x_n, v_n)
    if scheme == "be":
        s = backward_euler(x_n, v_n, dt)
    else:
        t = choose_theta(theta, new_contact=event, has_history=has_history)
        s = backward_euler(x_n, v_n, dt) if t == 1.0 else two_step(x_n, v_n, history[0], history[1], dt, t)
    x_new = solve(s)
    return x_new, velocity_after(x_new, s), (x_n, v_n)


def solves_per_step(scheme: str) -> int:
    """Number of solves (1) per substep, without events."""
    return 2 if scheme == "sdirk2" else 1
