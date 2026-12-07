"""One rest-shape buffer, many laws: dents, healing and muscles as in-place writes of Dm^-1.

The solver's elastic energy reads the inverse rest edge matrix Dm^-1 of each
tet (F = Ds Dm^-1) and the rest volume of each tet. A captured CUDA graph
holds the addresses of these buffers, not their values, so a law that writes
new values in place needs no new kernel in the solve and no new capture.

The laws compose into one rest shape for each tet:

    Dm = g^(1/3) S F_a Dm0,    so    Dm^-1 = (Dm0^-1 F_a^-1) S^-1 g^(-1/3)     (1)

* Dm0: the original rest shape (from the mesh).
* F_a: the active stretch of a muscle (det 1). Its home is the muscle motor
  of plan B, ``training/plan_b/motor.py`` (``BoopMotor``), with the muscle map
  ``training/plan_b/muscle_map.py``. The motor gives the muscle part
  Dm0^-1 F_a^-1 (``BoopMotor.compute_dm_inv``) and owns the passivity
  governor (``BoopMotor.step_governed``). This module keeps no second map and
  no second governor.
* S: the plastic stretch (symmetric positive definite, det 1). An isotropic
  energy does not change when Dm is rotated on the left, so only the right
  stretch of the plastic map is kept: S = sqrt(Fp^T Fp).
* g: a volume ratio (growth or swelling). det Dm = g det Dm0, so the rest
  volume is volume0 * g. g = 1 unless a law sets it.

One buffer, one writer. ``RestShape.write`` is the only write into the
solver's buffers. The motor's own write (``write_dm_inv_inplace``, or
``step_governed`` with ``target_dm_inv``) writes Dm0^-1 F_a^-1 alone and so
erases the plastic part: never give it the solver's buffer when another law
is on. ``RestShape.drive`` runs the motor's governor with the work measured on
the whole rest shape (1), then writes once.

Plastic flow (Bargteil, Wojtan, Hodgins, Turk, "A Finite Element Method for
Animating Large Viscoplastic Flow", ACM TOG 26(3), 2007, eqs. 8 to 12, as we
read them; ideas and equations only). After a substep, for each tet:

    F = Ds Dm^-1 = U diag(f) V^T,   f* = f / (f1 f2 f3)^(1/3)
    |s| = mu |dev(F F^T)|            (deviatoric Kirchhoff stress of the solver's energy)
    gamma = clamp(flow_rate dt (|s| - yield) / |s|, 0, 1)
    P = V diag((f*)^gamma) V^T,      Dm <- P Dm,  so  S <- sqrt(S P^2 S)

det P = 1, so the rest volume does not change. At fixed positions the
elastic energy of each tet falls at each write (the deviatoric term
sum f_i^2 at fixed J is smallest for equal f_i, and gamma moves the f_i
towards it in log space; J is unchanged). No flow in inverted tets (det F <= 0).
The cap keeps the eigenvalues of S in [cap_lo, cap_hi] so that Dm^-1 stays
well conditioned (no remeshing is possible with fixed buffers): gamma is
bounded so that sigma_max(P) sigma_max(S) <= cap_hi and
sigma_min(P) sigma_min(S) >= cap_lo, an exact bound.

Healing (dents that come back, our construction from paper card 13):
S <- S^a with a = exp(-dt / tau). As t grows, S -> I and the rest shape
returns to Dm0 (times the muscle and growth parts).

PyTorch. ``RestShape`` writes into the solver's tensors in place.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import torch

from . import neo_hookean as nh
from .mat3 import inv3


@dataclass(frozen=True)
class PlasticParams:
    yield_stress: float          # Pa, norm of the deviatoric Kirchhoff stress
    flow_rate: float             # 1/s
    cap: tuple[float, float] = (0.5, 2.0)


def _sym_power(S: torch.Tensor, power) -> torch.Tensor:
    w, Q = torch.linalg.eigh(S)
    return (Q * w.clamp_min(torch.finfo(S.dtype).tiny).pow(power)[..., None, :]) @ Q.transpose(-1, -2)


class RestShape:
    """The rest-shape state of every tet and the writes into the solver's buffers.

    ``dm_inv`` (T, 3, 3) and ``volume`` (T,) are the solver's own tensors (on the GPU:
    ``model.tet_dm_inverse`` and the tet energy's volume buffer). They are written in place
    and never replaced. The original values are kept as Dm0^-1 and volume0.

    ``state_dtype`` keeps the state (Dm0^-1, volume0, S, g, the muscle part) in another
    dtype than the buffers. The solver's buffers are float32. With float64 state, each
    write rounds once into the buffer, and the rounding does not add up over many
    plastic writes (measured in tests/laws/test_rest_shape.py)."""

    def __init__(self, dm_inv: torch.Tensor, volume: torch.Tensor, state_dtype: torch.dtype | None = None):
        self.dm_inv = dm_inv
        self.volume = volume
        dtype = state_dtype or dm_inv.dtype
        self.dm_inv0 = dm_inv.to(dtype, copy=True)
        self.volume0 = volume.to(dtype, copy=True)
        T = len(dm_inv)
        eye = torch.eye(3, dtype=dtype, device=dm_inv.device)
        self.plastic = eye.expand(T, 3, 3).clone()                     # S
        self.growth = self.dm_inv0.new_ones(T)                          # g
        self.muscle = self.dm_inv0                                      # Dm0^-1 F_a^-1 (the motor's part)

    # -- composition --------------------------------------------------------

    def compose(self, *, plastic=None, growth=None, muscle=None):
        """Dm^-1 and volume of (1) for the given (or the current) state. Writes nothing."""
        plastic = self.plastic if plastic is None else plastic
        growth = self.growth if growth is None else growth
        muscle = self.muscle if muscle is None else muscle
        dm_inv = muscle @ inv3(plastic)
        return dm_inv * growth.pow(-1.0 / 3.0)[:, None, None], self.volume0 * growth

    def write(self):
        """Write (1) into the solver's buffers, in place."""
        dm_inv, volume = self.compose()
        self.dm_inv.copy_(dm_inv)
        self.volume.copy_(volume)

    def rest_volume(self) -> torch.Tensor:
        """Total rest volume from the buffer itself: sum |det Dm| / 6."""
        from .mat3 import det3

        return (1.0 / det3(self.dm_inv.double()).abs()).sum() / 6.0

    # -- plastic flow and healing ---------------------------------------------

    def plastic_flow(self, positions, tets, mu: float, lam: float, params: PlasticParams, dt: float) -> dict:
        """One plastic write after a substep (or a frame, with dt the frame time)."""
        F = nh.deformation_gradient(positions.to(self.plastic.dtype), tets, self.compose()[0])
        U, f, Vh = torch.linalg.svd(F)
        V = Vh.transpose(-1, -2)
        detF = torch.linalg.det(F)
        tiny = torch.finfo(F.dtype).tiny
        f = f.clamp_min(tiny)
        logf = f.log()
        l = logf - logf.mean(-1, keepdim=True)                         # log f*, sums to 0
        f2 = f * f
        snorm = mu * (f2 - f2.mean(-1, keepdim=True)).norm(dim=-1)     # |dev tau|
        gamma = (params.flow_rate * dt * (snorm - params.yield_stress) / snorm.clamp_min(tiny)).clamp(0.0, 1.0)
        gamma = torch.where(detF > 0, gamma, torch.zeros_like(gamma))
        # Cap: eigenvalues of S stay in [lo, hi] (exact bound by sub-multiplicativity).
        lo, hi = params.cap
        s_eig = torch.linalg.eigvalsh(self.plastic)
        lmax, lmin = l.max(-1).values, l.min(-1).values
        big = torch.full_like(gamma, math.inf)
        g_hi = torch.where(lmax > 0, torch.log(hi / s_eig[:, -1]).clamp_min(0.0) / lmax.clamp_min(tiny), big)
        g_lo = torch.where(lmin < 0, torch.log(s_eig[:, 0] / lo).clamp_min(0.0) / (-lmin).clamp_min(tiny), big)
        capped = torch.minimum(gamma, torch.minimum(g_hi, g_lo))
        P = (V * (capped[:, None] * l).exp()[:, None, :]) @ V.transpose(-1, -2)
        S = self.plastic
        self.plastic = _sym_power(S @ P @ P @ S, 0.5)
        self.write()
        return {"flowing": int((capped > 0).sum()), "gamma_max": float(capped.max()),
                "capped": int((capped < gamma).sum())}

    def heal(self, dt: float, tau: float):
        """S <- S^exp(-dt / tau): the plastic part relaxes back towards the original shape."""
        self.plastic = _sym_power(self.plastic, math.exp(-dt / tau))
        self.write()

    # -- muscles (the law's home: training/plan_b/motor.py) ----------------------

    def set_muscle_part(self, dm_inv_muscle: torch.Tensor):
        """Set the muscle part Dm0^-1 F_a^-1 of every tet (``BoopMotor.compute_dm_inv``) and write."""
        self.muscle = dm_inv_muscle.detach().to(self.dm_inv0.dtype, copy=True)
        self.write()

    def energy_fn(self, tets, mu: float, lam: float):
        """``energy_fn(x, dm_inv_muscle)`` for ``BoopMotor.step_governed``: the elastic energy of
        the whole rest shape (1) with the given muscle part and the current plastic and growth parts."""
        def energy(x, dm_inv_muscle):
            dm_inv, volume = self.compose(muscle=dm_inv_muscle.to(self.dm_inv0.dtype))
            return nh.energy(x.to(self.dm_inv0.dtype), tets, dm_inv, volume, mu, lam)
        return energy

    def drive(self, motor, target_activation, positions, tets, mu: float, lam: float, dt: float,
              energy_fn=None, **kwargs):
        """One governed muscle step: ``motor.step_governed`` (``BoopMotor``, built on ``dm_inv0``)
        with the work measured on the whole rest shape, then one write of (1). Returns the
        motor's ``GovernorResult``. The motor gets no buffer to write.

        ``energy_fn(x, dm_inv, volume)`` is optional: the caller's own elastic energy of a whole
        rest shape (for example the solver's energy on scratch buffers). The default is the
        stable Neo-Hookean energy of ``laws.neo_hookean`` with ``mu`` and ``lam``."""
        if "target_dm_inv" in kwargs:
            raise ValueError("RestShape is the only writer: do not pass target_dm_inv")
        if energy_fn is None:
            energy = self.energy_fn(tets, mu, lam)
        else:
            def energy(x, dm_inv_muscle):
                dm_inv, volume = self.compose(muscle=dm_inv_muscle.to(self.dm_inv0.dtype))
                return energy_fn(x, dm_inv, volume)
        result = motor.step_governed(target_activation, positions, energy, dt, **kwargs)
        self.set_muscle_part(result.dm_inv)
        return result
