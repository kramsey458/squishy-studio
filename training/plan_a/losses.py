"""First-order Warp-Torch energy bridge and composite loss for Plan A.

Because ``nedo.nn.network.LearnedOptimizer.forward`` explicitly detaches
``gradient`` at every iteration (``raw_gradient = gradient.detach()...``),
unrolled training never differentiates through the Hessian (d grad / d x).
``AnalyticalEnergyFn`` bridges any forward-only energy/gradient oracle (such as
``nedo.energy.TetEnergy`` with ``enable_backward=False``) into PyTorch autograd
using the exact analytical gradient dE/dx with zero Warp backward compilation.
"""
from __future__ import annotations

from typing import Callable

import torch
import torch.nn.functional as F

from ..core.config import LossSpec


class AnalyticalEnergyFn(torch.autograd.Function):
    """Differentiable energy scalar backed by an analytical forward+gradient oracle."""

    @staticmethod
    def forward(ctx, x: torch.Tensor, oracle: Callable[[torch.Tensor], tuple[torch.Tensor, torch.Tensor]]):
        with torch.no_grad():
            energy, grad_x = oracle(x.detach())
        ctx.save_for_backward(grad_x)
        return energy

    @staticmethod
    def backward(ctx, grad_output: torch.Tensor):
        (grad_x,) = ctx.saved_tensors
        scale = grad_output
        while scale.ndim < grad_x.ndim:
            scale = scale.unsqueeze(-1)
        return scale * grad_x, None


def analytical_energy(
    x: torch.Tensor,
    oracle: Callable[[torch.Tensor], tuple[torch.Tensor, torch.Tensor]],
) -> torch.Tensor:
    return AnalyticalEnergyFn.apply(x, oracle)


class PlanALoss:
    """Scale-invariant incremental potential + K_ref distillation + descent guard."""

    def __init__(self, spec: LossSpec):
        self.spec = spec

    def step_loss(
        self,
        *,
        x_next: torch.Tensor,
        update: torch.Tensor,
        grad_before: torch.Tensor,
        log_scale: torch.Tensor,
        energy_next: torch.Tensor,
        energy_init: torch.Tensor,
        x_ref: torch.Tensor | None = None,
        energy_ref: torch.Tensor | None = None,
        is_final: bool = True,
    ) -> tuple[torch.Tensor, dict[str, float]]:
        s = self.spec
        if energy_ref is not None:
            e_ref = energy_ref.detach()
            denom = (energy_init.detach() - e_ref).clamp_min(s.energy_scale_floor)
            l_energy = (F.relu(energy_next - e_ref) / denom).mean()
        else:
            denom = (grad_before.detach().pow(2).sum(dim=(-2, -1)).sqrt() * 1.0e-3).clamp_min(s.energy_scale_floor)
            l_energy = ((energy_next - energy_init.detach()) / denom).mean()

        if x_ref is not None:
            rms = ((x_next - x_ref).pow(2).sum(dim=-1).mean(dim=-1) + 1.0e-12).sqrt()
            l_ref = rms.mean()
        else:
            l_ref = x_next.new_zeros(())

        g_det = grad_before.detach()
        dot = (update * g_det).sum(dim=(-2, -1))
        u_norm = update.pow(2).sum(dim=(-2, -1)).sqrt().clamp_min(1.0e-12)
        g_norm = g_det.pow(2).sum(dim=(-2, -1)).sqrt().clamp_min(1.0e-12)
        cos_ug = dot / (u_norm * g_norm)
        l_desc = F.relu(cos_ug + s.descent_margin).mean()

        scale = log_scale.exp()
        l_scale = F.relu(scale - s.scale_soft_cap).pow(2).mean()

        step_mult = 1.0 if is_final else s.intermediate_weight
        total = step_mult * (
            s.energy_weight * l_energy
            + s.ref_rms_weight * l_ref
            + s.descent_reg_weight * l_desc
            + s.scale_reg_weight * l_scale
        )
        metrics = {
            "loss": float(total.detach()),
            "l_energy": float(l_energy.detach()),
            "rms_mm": float(l_ref.detach()) * 1.0e3,
            "cos_desc": float((-cos_ug).mean().detach()),
            "l_scale": float(l_scale.detach()),
        }
        return total, metrics
