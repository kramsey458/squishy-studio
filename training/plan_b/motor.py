"""BoopMotor: volume-preserving active-strain muscles + C14 passivity governor.

Activations ``a`` in ``[min_activation, max_activation]^G`` (default ``[0, 1]^14``,
where ``a_g = 0`` is fully relaxed and ``a_g = 1`` is ``max_contraction = 0.30``
shortening along the group's body-plan fibre direction ``d_e``) map directly to
the muscle active-strain factor and muscle rest-shape part:

    lambda_e      = 1 - max_contraction * a_{g(e)}
    F_act_inv_e   = I + (lambda_e^(-1) - 1) * d_e d_e^T
                      + (lambda_e^(1/2) - 1) * (I - d_e d_e^T)
    Dm_inv_mus_e  = Dm0_inv_e @ F_act_inv_e

**One buffer, one writer (docs/LAWS.md section 6-7, board issue 17):**
``BoopMotor`` NEVER writes a solver's ``_dm_inv`` buffer directly. All writes
compose plastic stretch ``S``, muscle strain ``F_a``, and growth ``g`` in
``laws.rest_shape.RestShape``:

    Dm = g^(1/3) S F_a Dm0,    Dm^-1 = (Dm0^-1 F_a^-1) S^-1 g^(-1/3)

``RestShape.write()`` (invoked via ``RestShape.drive()``,
``RestShape.set_muscle_part()``, ``BoopMotor.apply_to_rest_shape()``, or
``BoopMotor.step_rest_shape()``) is the sole in-place writer of the solver's
rest-shape buffers, keeping ``data_ptr()`` invariant for captured CUDA graphs
while preserving plastic dents and certifying exact work on the composed shape.

Exact properties:
  1. ``det(F_act_inv_e) == 1`` identically (volume preserved).
  2. ``a == 0`` yields ``F_act_inv_e == I`` bit-exactly, so ``Dm_inv_mus == Dm0_inv``
     and composed ``RestShape.compose()`` is bit-exact at zero activation.
  3. Because ``Dm_inv`` enters only inside the frame-invariant Stable Neo-Hookean
     elastic potential ``E_el(x, Dm_inv)``, net muscle force and net muscle torque
     over the whole body (with or without dents) are identically zero to round-off.
  4. C14 Passivity Governor: changing activation at fixed ``x`` injects work
     ``dW = E_el(x, Dm_composed(a_new)) - E_el(x, Dm_composed(a_old))``. If
     ``dW > P_max * dt``, certified bisection on ``s in [0, 1]`` guarantees
     ``dW_accepted <= P_max * dt`` ALWAYS (and ``<= 0`` when stunned with
     ``P_max = 0``), including on a dented body.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import torch

from laws.rest_shape import RestShape

from .muscle_map import MuscleMap


EnergyEvaluator = Callable[[torch.Tensor, torch.Tensor], torch.Tensor]
ComposedEnergyEvaluator = Callable[[torch.Tensor, torch.Tensor, torch.Tensor], torch.Tensor]


@dataclass(frozen=True)
class GovernorResult:
    """Audit record returned by ``BoopMotor.step_governed`` and ``step_rest_shape``."""

    activation: torch.Tensor
    dm_inv: torch.Tensor
    step_scale: float
    energy_before: float
    energy_after: float
    injected_work_j: float
    raw_work_j: float
    work_budget_j: float
    governed: bool
    num_energy_evals: int


class BoopMotor:
    """Volumetric active-strain muscle driver with C14 passivity governor.

    Owns the muscle activation law (``compute_f_act_inv``, ``compute_dm_inv``)
    and the C14 passivity governor (``step_governed``). Never writes a solver
    ``_dm_inv`` buffer directly; all buffer writes go through ``RestShape``.
    """

    def __init__(
        self,
        muscle_map: MuscleMap,
        rest_dm_inv: torch.Tensor,
        *,
        max_contraction: float = 0.30,
        min_activation: float = 0.0,
        max_activation: float = 1.0,
        power_budget_w: float = 50.0,
        max_slew_rate: float | None = None,
        max_bisect: int = 16,
        rest_shape: RestShape | None = None,
    ) -> None:
        if not (0.0 < max_contraction < 0.85):
            raise ValueError(f"max_contraction must be in (0, 0.85), got {max_contraction}")
        if rest_dm_inv.ndim != 3 or rest_dm_inv.shape[1:] != (3, 3):
            raise ValueError(f"Expected rest_dm_inv shape (T, 3, 3), got {tuple(rest_dm_inv.shape)}")
        if len(rest_dm_inv) != muscle_map.num_tets:
            raise ValueError(
                f"Mesh tet count ({len(rest_dm_inv)}) != muscle_map tet count ({muscle_map.num_tets})"
            )
        if rest_shape is not None:
            if not isinstance(rest_shape, RestShape):
                raise TypeError(f"rest_shape must be a laws.rest_shape.RestShape, got {type(rest_shape).__name__}")
            if rest_shape.dm_inv0.shape != rest_dm_inv.shape:
                raise ValueError(
                    f"rest_shape.dm_inv0 shape {tuple(rest_shape.dm_inv0.shape)} != {tuple(rest_dm_inv.shape)}"
                )

        self.muscle_map = muscle_map
        self.rest_shape = rest_shape
        self.device = rest_dm_inv.device
        self.dtype = rest_dm_inv.dtype
        self.num_groups = muscle_map.num_groups
        self.num_tets = muscle_map.num_tets

        self.max_contraction = float(max_contraction)
        self.min_activation = float(min_activation)
        self.max_activation = float(max_activation)
        self.power_budget_w = float(power_budget_w)
        self.max_slew_rate = None if max_slew_rate is None else float(max_slew_rate)
        self.max_bisect = int(max_bisect)

        self.rest_dm_inv = rest_dm_inv.detach().clone()
        tet_group = torch.tensor(muscle_map.tet_group, device=self.device, dtype=torch.long)
        tet_fibre = torch.tensor(muscle_map.tet_fibre, device=self.device, dtype=self.dtype)
        # Re-normalize in target dtype (important in float64 tests!).
        tet_fibre = tet_fibre / tet_fibre.norm(dim=-1, keepdim=True).clamp_min(1.0e-12)

        self.active_mask = tet_group >= 0
        self.active_tet_idx = torch.where(self.active_mask)[0]
        self.active_group_idx = tet_group[self.active_mask]

        d_act = tet_fibre[self.active_mask]  # (T_act, 3)
        eye3 = torch.eye(3, device=self.device, dtype=self.dtype).unsqueeze(0)
        ddt = d_act.unsqueeze(2) * d_act.unsqueeze(1)  # (T_act, 3, 3)
        self._active_rest_dm_inv = self.rest_dm_inv[self.active_mask]
        self._active_ddt = ddt
        self._active_orth = eye3 - ddt
        self._eye3 = eye3

        self.current_activation = torch.zeros(self.num_groups, device=self.device, dtype=self.dtype)

    @classmethod
    def from_rest_shape(
        cls,
        muscle_map: MuscleMap,
        rest_shape: RestShape,
        **kwargs,
    ) -> "BoopMotor":
        """Build a ``BoopMotor`` bound to ``rest_shape`` using ``rest_shape.dm_inv0``."""
        if not isinstance(rest_shape, RestShape):
            raise TypeError(f"rest_shape must be a laws.rest_shape.RestShape, got {type(rest_shape).__name__}")
        return cls(muscle_map, rest_shape.dm_inv0, rest_shape=rest_shape, **kwargs)

    def _resolve_rest_shape(self, rest_shape: RestShape | None) -> RestShape:
        rs = self.rest_shape if rest_shape is None else rest_shape
        if rs is None:
            raise ValueError(
                "A laws.rest_shape.RestShape is required: BoopMotor never writes _dm_inv directly."
            )
        if not isinstance(rs, RestShape):
            raise TypeError(f"Expected laws.rest_shape.RestShape, got {type(rs).__name__}")
        if rs.dm_inv0.shape != self.rest_dm_inv.shape:
            raise ValueError(
                f"rest_shape.dm_inv0 shape {tuple(rs.dm_inv0.shape)} != {tuple(self.rest_dm_inv.shape)}"
            )
        return rs

    def reset(self, activation: torch.Tensor | None = None) -> None:
        """Reset stored muscle activation (defaults to relaxed zeros)."""
        if activation is None:
            self.current_activation = torch.zeros(
                self.num_groups, device=self.device, dtype=self.dtype
            )
        else:
            self.current_activation = self._prepare_activation(activation).detach().clone()

    def _prepare_activation(self, activation: torch.Tensor) -> torch.Tensor:
        a = torch.as_tensor(activation, device=self.device, dtype=self.dtype)
        if a.shape != (self.num_groups,):
            raise ValueError(f"Expected activation shape ({self.num_groups},), got {tuple(a.shape)}")
        clamped = a.clamp(self.min_activation, self.max_activation)
        # Preserve exact derivatives at the [min_activation, max_activation] boundaries
        # (PyTorch clamp zeroes gradients when a == 0.0).
        return a + (clamped - a).detach()

    def active_stretch(self, activation: torch.Tensor) -> torch.Tensor:
        """Return per-active-tet fibre stretch ``lambda_e = 1 - max_contraction * a_g``."""
        a = self._prepare_activation(activation)
        a_tet = a[self.active_group_idx]
        return (1.0 - self.max_contraction * a_tet).clamp_min(0.15)

    def compute_f_act_inv(self, activation: torch.Tensor) -> torch.Tensor:
        """Return volume-preserving ``F_act_inv`` of shape ``(T_act, 3, 3)`` for active tets.

        Uses the zero-exact identity form:
          ``F_act_inv = I + (1/lam - 1) d d^T + (sqrt(lam) - 1) (I - d d^T)``
        so ``activation == 0`` gives exact ``I`` with zero floating-point drift.
        """
        lam = self.active_stretch(activation)
        c_par = (1.0 / lam) - 1.0
        c_perp = torch.sqrt(lam) - 1.0
        return (
            self._eye3
            + c_par[:, None, None] * self._active_ddt
            + c_perp[:, None, None] * self._active_orth
        )

    def compute_dm_inv(self, activation: torch.Tensor) -> torch.Tensor:
        """Differentiable muscle part ``activation (G,) -> Dm0^-1 F_a^-1 (T, 3, 3)``.

        Preserves autograd through ``activation`` so reflex controllers can
        differentiate goals directly with respect to muscle activations.
        Does not include plastic stretch ``S`` or growth ``g``; compose through
        ``RestShape`` (``compose_with_rest_shape`` / ``RestShape.compose``)
        before evaluating energy or writing buffers.
        """
        f_act_inv = self.compute_f_act_inv(activation)
        dm_act = self._active_rest_dm_inv @ f_act_inv
        dm_out = self.rest_dm_inv.clone()
        dm_out[self.active_tet_idx] = dm_act
        return dm_out

    def compose_with_rest_shape(
        self,
        activation: torch.Tensor,
        rest_shape: RestShape | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Differentiably compose ``(Dm0^-1 F_a^-1) S^-1 g^(-1/3)`` and volume via ``RestShape``.

        Writes nothing to the solver buffers; preserves autograd through ``activation``.
        """
        rs = self._resolve_rest_shape(rest_shape)
        dm_muscle = self.compute_dm_inv(activation)
        return rs.compose(muscle=dm_muscle.to(device=rs.dm_inv0.device, dtype=rs.dm_inv0.dtype))

    @torch.no_grad()
    def apply_to_rest_shape(
        self,
        activation: torch.Tensor,
        rest_shape: RestShape | None = None,
    ) -> None:
        """Commit muscle part to ``RestShape`` so ``RestShape.write()`` updates buffers in place.

        Preserves ``rest_shape.dm_inv.data_ptr()`` and ``rest_shape.volume.data_ptr()``
        as well as plastic stretch ``S`` and growth ``g``.
        """
        rs = self._resolve_rest_shape(rest_shape)
        rs.set_muscle_part(self.compute_dm_inv(activation))

    @torch.no_grad()
    def step_governed(
        self,
        target_activation: torch.Tensor,
        x: torch.Tensor,
        energy_fn: EnergyEvaluator,
        dt: float,
        *,
        power_budget_w: float | None = None,
        e_before: float | None = None,
    ) -> GovernorResult:
        """Apply one C14 passivity-governed activation step at fixed positions ``x``.

        Computes injected elastic work ``dW = energy_fn(x, dm_mus_new) - energy_fn(x, dm_mus_old)``.
        When called via ``RestShape.drive`` or ``step_rest_shape``, ``energy_fn``
        evaluates the elastic potential on the composed rest shape
        ``(Dm0^-1 F_a^-1) S^-1 g^(-1/3)``.

        If ``dW <= P_max * dt``, accepts ``a_prop`` in one evaluation (fast path).
        Otherwise uses certified bisection on ``s in [0, 1]`` with
        ``a(s) = a_old + s * (a_prop - a_old)`` keeping a certified lower bound
        ``lo`` where ``dW(lo) <= P_max * dt``, guaranteeing the budget is NEVER
        exceeded (including ``P_max == 0`` for a stunned Boop).

        This method NEVER writes a solver buffer directly; commit ``result.dm_inv``
        through ``RestShape.set_muscle_part`` (or call ``RestShape.drive`` /
        ``step_rest_shape``).
        """
        a_old = self.current_activation.detach().clone()
        a_prop = self._prepare_activation(target_activation).detach()

        if self.max_slew_rate is not None and dt > 0.0:
            max_da = self.max_slew_rate * dt
            a_prop = a_old + (a_prop - a_old).clamp(-max_da, max_da)

        p_max = self.power_budget_w if power_budget_w is None else float(power_budget_w)
        work_budget = max(0.0, p_max) * max(0.0, float(dt))

        evals = 0
        if e_before is None:
            dm_old = self.compute_dm_inv(a_old)
            e0 = float(energy_fn(x, dm_old).item())
            evals += 1
        else:
            dm_old = None
            e0 = float(e_before)

        dm_prop = self.compute_dm_inv(a_prop)
        e_prop = float(energy_fn(x, dm_prop).item())
        evals += 1
        raw_work = e_prop - e0

        if raw_work <= work_budget:
            a_acc = a_prop
            dm_acc = dm_prop
            e_acc = e_prop
            s_acc = 1.0
            governed = False
        else:
            # Certified bisection: lo is ALWAYS feasible (starts at 0.0 with dW = 0 <= work_budget).
            lo = 0.0
            hi = 1.0
            a_best = a_old
            dm_best = self.compute_dm_inv(a_old) if dm_old is None else dm_old
            e_best = e0
            delta = a_prop - a_old
            for _ in range(self.max_bisect):
                mid = 0.5 * (lo + hi)
                a_mid = a_old + mid * delta
                dm_mid = self.compute_dm_inv(a_mid)
                e_mid = float(energy_fn(x, dm_mid).item())
                evals += 1
                if (e_mid - e0) <= work_budget:
                    lo = mid
                    a_best = a_mid
                    dm_best = dm_mid
                    e_best = e_mid
                else:
                    hi = mid
            a_acc = a_best
            dm_acc = dm_best
            e_acc = e_best
            s_acc = lo
            governed = True

        self.current_activation = a_acc.detach().clone()

        return GovernorResult(
            activation=a_acc,
            dm_inv=dm_acc,
            step_scale=s_acc,
            energy_before=e0,
            energy_after=e_acc,
            injected_work_j=e_acc - e0,
            raw_work_j=raw_work,
            work_budget_j=work_budget,
            governed=governed,
            num_energy_evals=evals,
        )

    @torch.no_grad()
    def step_rest_shape(
        self,
        target_activation: torch.Tensor,
        x: torch.Tensor,
        energy_fn: ComposedEnergyEvaluator,
        dt: float,
        *,
        rest_shape: RestShape | None = None,
        power_budget_w: float | None = None,
        e_before: float | None = None,
    ) -> GovernorResult:
        """Governed step composed through ``RestShape`` with a caller-supplied energy evaluator.

        Works with any ``energy_fn(x, dm_inv_composed, volume_composed)`` — for
        example ``BoopNonlinearEnergy.elastic_energy`` on CPU or a GPU Warp
        ``TetEnergy.evaluate`` scratch-buffer evaluator — while keeping
        ``RestShape.write()`` as the sole in-place writer of the solver buffers.
        """
        rs = self._resolve_rest_shape(rest_shape)

        def composed_energy(pos: torch.Tensor, dm_muscle: torch.Tensor) -> torch.Tensor:
            dm_eff, vol_eff = rs.compose(
                muscle=dm_muscle.to(device=rs.dm_inv0.device, dtype=rs.dm_inv0.dtype)
            )
            return energy_fn(pos, dm_eff, vol_eff)

        result = self.step_governed(
            target_activation,
            x,
            composed_energy,
            dt,
            power_budget_w=power_budget_w,
            e_before=e_before,
        )
        rs.set_muscle_part(result.dm_inv)
        return result
