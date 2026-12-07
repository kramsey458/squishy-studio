"""The ring time as a material constant: a modal velocity filter designed from the
integrator's exact step map.

Idea. A struck body rings, and in nature the material sets how long. In the
solver today the integrator sets it: backward Euler damps every mode by its
own numerical loss. A second-order integrator (``laws.time_stepping``) has
almost no numerical loss, so the damping can be designed. After each
application the filter scales the velocity of each of the lowest elastic
modes by a gain c_i:

    v <- v - Phi diag(1 - c_i) Phi^T M v                                     (1)

with Phi the M-orthonormal elastic modes (Phi^T M Phi = I). For a linear
model the modes decouple under every scheme of ``laws.time_stepping``, so the
one-substep map of mode i is a small matrix S_i (2 x 2 for one-step schemes,
4 x 4 with history). Integrator plus filter decays at the rate

    rate_i(c) = -ln rho(F_c S_i^m) / (m dt)                                  (2)

with rho the spectral radius, m the substeps between two applications and
F_c = diag(1, c, 1, 1) (m = 1) or diag(1, c, 1, c) (m > 1: the history
velocity is filtered too). The design picks c_i so that rate_i = zeta omega_i,
one loss factor zeta for each preset:

    zeta = ln(10) / (T omega_1)                                              (3)

with T the ring time of mode 1 (time to 10% amplitude). Higher modes then
ring for T omega_1 / omega_i. A filter only adds damping: where the integrator
alone already decays faster, c_i = 1 and the mode is marked ``limited``.
Where no gain reaches the target rate (a filter applied once in m > 1
substeps cannot damp a fast mode enough), the mode gets the gain of its
fastest decay and is marked ``unreachable``. Measured with 24 modes at
1/300 s: once a frame (m = 5) leaves 8 Dough modes unreachable (BDF2 and
SDIRK2) and 2 Rubber modes (SDIRK2). After each step (m = 1) every mode of
every preset reaches its target with BDF2 and with SDIRK2. Run it after each step.

Momentum. Elastic modes are M-orthogonal to the six rigid modes, so (1)
keeps linear and angular momentum at the rest shape. On a moved body the
online filter (a) turns the modes with the best-fit rotation of the body and
(b) removes the rigid part of the change about the current positions. Linear
and angular momentum are then kept to round-off in every configuration.

Papers (ideas and equations only): damping as a designed property in an
optimisation integrator, and the momentum lesson that a dissipation model
must damp only the non-rigid velocity: Brown, Overby, Forootaninia, Narain,
"Accurate Dissipative Forces in Optimization Integrators", ACM TOG 37(6),
2018. The filter from the exact step map is our construction (paper card 02
of the research lab).

Offline (NumPy, SciPy): ``boop_modal_basis``, ``step_matrix``,
``design_gains``, ``simulate_modes``. Online (PyTorch tensor operations only,
unchanged on a CUDA tensor): ``ModalFilter`` and ``filter_velocity``.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import fem
from .time_stepping import step as _step

# Target ring time of mode 1 for each preset (seconds to 10% amplitude).
PRESET_RING_TIME = {"jelly": 2.0, "gummy": 1.0, "rubber": 0.6, "dough": 0.2}
RING_LEVEL = 0.1


# ----------------------------------------------------------------------------- offline: modes

@dataclass(frozen=True)
class ModalBasis:
    """Boop's lowest elastic modes at a reference Young's modulus.

    The stiffness is linear in Young's modulus at a fixed Poisson ratio and density, so the mode
    shapes are the same for every preset and omega scales with sqrt(E / E_ref)."""

    rest: np.ndarray        # (n, 3) rest positions
    mass: np.ndarray        # (n,) lumped vertex masses
    modes: np.ndarray       # (3n, k) M-orthonormal, M-orthogonal to the rigid modes
    omega_ref: np.ndarray   # (k,) rad/s at young_ref
    young_ref: float

    def omega(self, young: float) -> np.ndarray:
        return self.omega_ref * math.sqrt(young / self.young_ref)

    def omega_of(self, preset: str) -> np.ndarray:
        return self.omega(fem.PRESET_YOUNG[preset])


def boop_modal_basis(n_modes: int = 24, *, young: float = 80.0e3, poisson: float = fem.POISSON,
                     density: float = fem.DENSITY, mesh: fem.Mesh | None = None,
                     cache_dir: Path | str | None = None) -> ModalBasis:
    """Compute (about 1 s on one CPU thread) or load from ``cache_dir`` (for example
    ``laws.fem.CACHE_DIR``, under the private .local folder)."""
    mesh = mesh or fem.load_boop()
    key = hashlib.sha1(mesh.verts.tobytes() + mesh.tets.tobytes()
                       + repr((n_modes, young, poisson, density)).encode()).hexdigest()[:16]
    path = Path(cache_dir) / f"boop_modes_{key}.npz" if cache_dir is not None else None
    if path is not None and path.exists():
        d = np.load(path)
        return ModalBasis(d["rest"], d["mass"], d["modes"], d["omega"], float(d["young"]))
    K, mass3 = fem.assemble(mesh.verts, mesh.tets, young, poisson, density)
    omega, modes = fem.elastic_modes(K, mass3, n_modes, verts=mesh.verts)
    basis = ModalBasis(mesh.verts.copy(), mass3[0::3].copy(), modes, omega, float(young))
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, rest=basis.rest, mass=basis.mass, modes=basis.modes, omega=basis.omega_ref,
                 young=basis.young_ref)
    return basis


# ----------------------------------------------------------------------------- offline: design

def _scalar_solve(omega):
    # Solve (1) of laws.time_stepping for a scalar mode q'' = -omega^2 q:
    # argmin (q - q~)^2 / (2 h^2) + omega^2 q^2 / 2  ->  q = q~ / (1 + h^2 omega^2).
    return lambda s: s.target / (1.0 + (s.h * omega) ** 2)


def step_matrix(scheme: str, omega, dt: float, theta: float = 0.0) -> np.ndarray:
    """Exact one-substep map of each mode, (k, 4, 4), on the state (q_n, v_n, q_{n-1}, v_{n-1}),
    built by running ``laws.time_stepping.step`` (with history) on the unit vectors."""
    omega = np.atleast_1d(np.asarray(omega, np.float64))
    solve = _scalar_solve(omega)
    cols = []
    for j in range(4):
        e = [np.full_like(omega, 1.0 if i == j else 0.0) for i in range(4)]
        x, v, (xp, vp) = _step(scheme, solve, e[0], e[1], dt, (e[2], e[3]), theta=theta)
        cols.append(np.stack([x, v, xp, vp], -1))
    return np.stack(cols, -1)


def _filter_rows(every: int) -> list[int]:
    return [1] if every == 1 else [1, 3]


def decay_rate(scheme: str, omega, dt: float, gain=1.0, *, theta: float = 0.0, every: int = 1) -> np.ndarray:
    """Amplitude decay rate (1/s) of integrator plus filter, from the spectral radius (2)."""
    S = np.linalg.matrix_power(step_matrix(scheme, omega, dt, theta), every)
    gain = np.broadcast_to(np.asarray(gain, np.float64), S.shape[:-2])
    S = S.copy()
    for r in _filter_rows(every):
        S[..., r, :] *= gain[..., None]
    rho = np.abs(np.linalg.eigvals(S)).max(-1)
    return -np.log(rho) / (every * dt)


@dataclass(frozen=True)
class FilterDesign:
    gains: np.ndarray          # (k,) factor c_i for each application of the filter
    target_rate: np.ndarray    # (k,) zeta * omega_i
    achieved_rate: np.ndarray  # (k,) rate of integrator plus filter, from (2)
    own_rate: np.ndarray       # (k,) rate of the integrator alone
    limited: np.ndarray        # (k,) bool: the integrator alone already decays faster
    unreachable: np.ndarray    # (k,) bool: no gain reaches the target rate (gain of fastest decay)
    zeta: float
    every: int

    def ring_time(self, level: float = RING_LEVEL) -> np.ndarray:
        return math.log(1.0 / level) / self.achieved_rate


def design_gains(scheme: str, omega, dt: float, ring_time: float, *, theta: float = 0.0, every: int = 1,
                 level: float = RING_LEVEL, grid: int = 401, bisections: int = 60) -> FilterDesign:
    """The gains c_i of (1) for a ring time ``ring_time`` of mode 1 (eq. 3).

    The decay rate is not monotone in c (past critical damping it falls again), so each mode is
    bracketed from c = 1 downwards on a grid, then bisected inside the first bracket."""
    omega = np.atleast_1d(np.asarray(omega, np.float64))
    zeta = math.log(1.0 / level) / (ring_time * omega[0])
    target = zeta * omega
    S = np.linalg.matrix_power(step_matrix(scheme, omega, dt, theta), every)
    rows = _filter_rows(every)

    def rate(c):  # c: (k, ...) gains -> (k, ...) rates
        M = np.broadcast_to(S[(slice(None),) + (None,) * (c.ndim - 1)], c.shape + (4, 4)).copy()
        for r in rows:
            M[..., r, :] *= c[..., None]
        return -np.log(np.abs(np.linalg.eigvals(M)).max(-1)) / (every * dt)

    own = rate(np.ones((len(omega), 1)))[:, 0]
    c_grid = np.linspace(1.0, 0.0, grid)[None, :].repeat(len(omega), 0)
    r_grid = rate(c_grid)
    ok = r_grid >= target[:, None]
    reachable = ok.any(1)
    first = np.where(reachable, ok.argmax(1), 0)
    limited = own >= target
    rows_k = np.arange(len(omega))
    lo = c_grid[rows_k, first]
    hi = c_grid[rows_k, np.maximum(first - 1, 0)]
    for _ in range(bisections):
        mid = 0.5 * (lo + hi)
        above = rate(mid[:, None])[:, 0] > target
        lo, hi = np.where(above, mid, lo), np.where(above, hi, mid)
    # A mode that no gain can bring to its target rate gets the gain of its fastest decay.
    best = c_grid[rows_k, r_grid.argmax(1)]
    gains = np.where(limited, 1.0, np.where(reachable, 0.5 * (lo + hi), best))
    achieved = rate(gains[:, None])[:, 0]
    return FilterDesign(gains, target, achieved, own, limited, ~reachable, zeta, every)


def simulate_modes(scheme: str, omega, dt: float, gains, t_end: float, q0, v0, *, theta: float = 0.0,
                   every: int = 1):
    """Run the scalar mode recurrences from (q0, v0) with no history (the first substep is a
    one-step substep, as after a reset). The filter scales v (and the history velocity when
    every > 1) after every ``every`` substeps. Returns (q, v) of shape (steps + 1, k)."""
    omega = np.atleast_1d(np.asarray(omega, np.float64))
    gains = np.broadcast_to(np.asarray(gains, np.float64), omega.shape)
    solve = _scalar_solve(omega)
    n = int(round(t_end / dt))
    q = np.broadcast_to(np.asarray(q0, np.float64), omega.shape).copy()
    v = np.broadcast_to(np.asarray(v0, np.float64), omega.shape).copy()
    hist = None
    qs, vs = [q], [v]
    for i in range(1, n + 1):
        q, v, hist = _step(scheme, solve, q, v, dt, hist, theta=theta)
        if i % every == 0:
            v = gains * v
            if every > 1 and hist is not None:
                hist = (hist[0], gains * hist[1])
        qs.append(q)
        vs.append(v)
    return np.array(qs), np.array(vs)


def ring_times(q, v, omega, dt: float, level: float = RING_LEVEL) -> np.ndarray:
    """First time the amplitude sqrt(q^2 + (v / omega)^2) of each mode is at or under ``level``
    of its start (the measure of the research prototype). NaN if never."""
    amp = np.hypot(q, v / np.asarray(omega)[None, :])
    hit = amp <= level * amp[0][None, :]
    first = hit.argmax(0).astype(float)
    first[~hit.any(0)] = np.nan
    return first * dt


# ----------------------------------------------------------------------------- online: the filter

@dataclass(frozen=True)
class ModalFilter:
    """Tensors of the online filter. Build once (``from_basis``), keep on the solver's device.

    Vertex order: the order of the basis. The solver runs in Morton order: permute ``rest``,
    ``mass`` and the rows of ``modes`` with the solver's permutation before use."""

    rest_offset: "torch.Tensor"  # (n, 3) rest positions minus the rest centre of mass
    mass: "torch.Tensor"         # (n,)
    modes: "torch.Tensor"        # (3n, k)
    gains: "torch.Tensor"        # (k,)
    corotate: bool = True
    keep_momentum: bool = True

    @classmethod
    def from_basis(cls, basis: ModalBasis, gains, *, device=None, dtype=None, corotate: bool = True,
                   keep_momentum: bool = True) -> "ModalFilter":
        import torch

        dtype = dtype or torch.float32
        c0 = (basis.rest * basis.mass[:, None]).sum(0) / basis.mass.sum()
        t = lambda a: torch.as_tensor(np.ascontiguousarray(a), dtype=dtype, device=device)  # noqa: E731
        return cls(t(basis.rest - c0), t(basis.mass), t(basis.modes), t(gains), corotate, keep_momentum)

    def with_gains(self, gains) -> "ModalFilter":
        import torch

        return replace(self, gains=torch.as_tensor(gains, dtype=self.modes.dtype, device=self.modes.device))


def filter_velocity(filt: ModalFilter, positions, velocity):
    """Apply (1) once. ``positions`` and ``velocity`` are (n, 3) tensors in the filter's vertex
    order; returns the new velocity (a new tensor). Tensor operations only (no host sync, no
    solver library), so it runs on a CUDA tensor and inside a captured graph."""
    import torch

    from .mat3 import polar_rotation, rigid_part

    m = filt.mass[:, None]
    n = positions.shape[0]
    if filt.corotate:
        c = (m * positions).sum(0) / filt.mass.sum()
        rot = polar_rotation(((m * (positions - c)).T @ filt.rest_offset)[None])[0]  # maps rest to now
        v_rest = velocity @ rot                                                     # rows: R^T v_i
    else:
        v_rest = velocity
    q = filt.modes.T @ (m * v_rest).reshape(3 * n, 1)                               # (k, 1) = Phi^T M v
    dv = (filt.modes @ ((1.0 - filt.gains)[:, None] * q)).reshape(n, 3)
    if filt.corotate:
        dv = dv @ rot.T
    if filt.keep_momentum:
        dv = dv - rigid_part(dv, positions, filt.mass)
    return velocity - dv


def operation_count(n_verts: int, n_modes: int, *, corotate: bool = True, keep_momentum: bool = True) -> dict:
    """Multiply-adds of one ``filter_velocity`` call (an upper count; constants of the 3 x 3
    algebra are left out). The modal part is 6 n k: two products with the (3n x k) mode matrix.
    For Boop (n = 3,004, k = 24): 432,576 for the modes, about 0.6 million in total. The mode
    matrix is read twice: 2 * 3n * k * 4 bytes = 1.7 MB in float32 for one call."""
    n, k = n_verts, n_modes
    count = {"modal": 6 * n * k, "mass_weight": 3 * n, "subtract": 3 * n}
    if corotate:
        # centre (3n), centred positions (3n), covariance (9n + 3n), two rotations of n vectors (18n)
        count["rotation"] = 36 * n
    if keep_momentum:
        # momentum (3n), angular momentum (9n), inertia (9n + 3n), rigid field (9n)
        count["momentum"] = 33 * n
    count["total"] = sum(count.values())
    count["matmul_flops"] = 2 * (6 * n * k + (27 * n if corotate else 0) + (9 * n if keep_momentum else 0))
    return count
