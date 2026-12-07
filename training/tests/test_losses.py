"""Tests for AnalyticalEnergyFn exact first-order gradient bridge and PlanALoss."""
from __future__ import annotations

import math

import torch

from training.core.config import LossSpec
from training.plan_a.losses import PlanALoss, analytical_energy


def test_analytical_energy_matches_exact_autograd():
    torch.set_num_threads(1)
    torch.manual_seed(0)
    target = torch.randn(3, 12, 3)
    k = torch.tensor([10.0, 200.0, 5000.0])[:, None, None]

    def true_energy(x: torch.Tensor) -> torch.Tensor:
        d = x - target
        return (0.5 * k * d.pow(2) + 0.25 * d.pow(4)).sum(dim=(1, 2))

    def oracle(x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        d = x - target
        e = (0.5 * k * d.pow(2) + 0.25 * d.pow(4)).sum(dim=(1, 2))
        g = k * d + d.pow(3)
        return e, g

    x_a = torch.randn(3, 12, 3, requires_grad=True)
    x_b = x_a.detach().clone().requires_grad_(True)

    analytical_energy(x_a, oracle).sum().backward()
    true_energy(x_b).sum().backward()

    max_rel = float((x_a.grad - x_b.grad).abs().max() / x_b.grad.abs().max().clamp_min(1.0))
    assert max_rel < 1.0e-5


def test_plan_a_loss_descent_and_scale_guards():
    loss_fn = PlanALoss(LossSpec(
        energy_weight=1.0, ref_rms_weight=10.0, descent_reg_weight=1.0,
        descent_margin=0.1, scale_reg_weight=1.0, scale_soft_cap=0.05,
    ))
    x = torch.zeros(2, 5, 3)
    g = torch.ones(2, 5, 3)
    e0 = torch.tensor([10.0, 10.0])
    eref = torch.tensor([0.0, 0.0])
    e1 = torch.tensor([2.0, 2.0])

    # Good descent update (-g) with small scale
    l_good, m_good = loss_fn.step_loss(
        x_next=x, update=-0.01 * g, grad_before=g,
        log_scale=torch.full((2, 1, 3), math.log(0.01)),
        energy_next=e1, energy_init=e0, x_ref=x, energy_ref=eref,
    )
    # Bad ascent update (+g) with excessive scale (0.2 > 0.05)
    l_bad, m_bad = loss_fn.step_loss(
        x_next=x, update=+0.01 * g, grad_before=g,
        log_scale=torch.full((2, 1, 3), math.log(0.20)),
        energy_next=e1, energy_init=e0, x_ref=x, energy_ref=eref,
    )
    assert m_good["cos_desc"] > 0.99 and m_good["l_scale"] == 0.0
    assert m_bad["cos_desc"] < -0.99 and m_bad["l_scale"] > 0.0
    assert float(l_bad) > float(l_good) + 1.0
