"""Device-agnostic Hybrid Muon + AdamW optimizer and cosine LR schedule."""
from __future__ import annotations

import math

import torch
from torch import nn

from .config import OptimSpec


def _zeropower_via_newtonschulz5(g: torch.Tensor, steps: int = 5) -> torch.Tensor:
    """Orthogonalize a 2D gradient matrix via 5-step quintic Newton-Schulz iteration."""
    if g.ndim != 2:
        raise ValueError(f"expected 2D tensor, got shape {tuple(g.shape)}")
    a, b, c = (3.4445, -4.7750, 2.0315)
    x = g.float()
    transposed = x.size(0) > x.size(1)
    if transposed:
        x = x.T
    x = x / (x.norm() + 1.0e-7)
    for _ in range(steps):
        gram = x @ x.T
        x = a * x + (b * gram + c * (gram @ gram)) @ x
    if transposed:
        x = x.T
    return x.to(g.dtype)


class HybridMuonAdamW(torch.optim.Optimizer):
    """Muon on 2D hidden matrices, AdamW on biases, norms, and small/head tensors."""

    def __init__(
        self,
        model: nn.Module,
        *,
        lr_muon: float = 3.0e-4,
        lr_adamw: float = 1.0e-4,
        momentum: float = 0.95,
        betas: tuple[float, float] = (0.9, 0.999),
        eps: float = 1.0e-8,
        weight_decay: float = 1.0e-4,
    ):
        muon_params, adam_params = [], []
        for name, p in model.named_parameters():
            if not p.requires_grad:
                continue
            if p.ndim == 2 and min(p.shape) >= 16 and "norm" not in name:
                muon_params.append(p)
            else:
                adam_params.append(p)
        groups = [
            {"params": muon_params, "lr": lr_muon, "use_muon": True, "momentum": momentum, "weight_decay": weight_decay},
            {"params": adam_params, "lr": lr_adamw, "use_muon": False, "betas": betas, "eps": eps, "weight_decay": weight_decay},
        ]
        super().__init__(groups, {})

    @torch.no_grad()
    def step(self, closure=None):
        loss = None if closure is None else closure()
        for group in self.param_groups:
            lr = group["lr"]
            wd = group["weight_decay"]
            if group["use_muon"]:
                mom = group["momentum"]
                for p in group["params"]:
                    if p.grad is None:
                        continue
                    g = p.grad
                    st = self.state[p]
                    if "buf" not in st:
                        st["buf"] = torch.zeros_like(g)
                    buf = st["buf"]
                    buf.mul_(mom).add_(g)
                    g_nest = g + mom * buf
                    ortho = _zeropower_via_newtonschulz5(g_nest, steps=5)
                    scale = max(1.0, p.size(0) / p.size(1)) ** 0.5
                    if wd > 0.0:
                        p.mul_(1.0 - lr * wd)
                    p.add_(ortho, alpha=-lr * scale)
            else:
                b1, b2 = group["betas"]
                eps = group["eps"]
                for p in group["params"]:
                    if p.grad is None:
                        continue
                    g = p.grad
                    st = self.state[p]
                    if "step" not in st:
                        st["step"] = 0
                        st["m"] = torch.zeros_like(g)
                        st["v"] = torch.zeros_like(g)
                    st["step"] += 1
                    m, v = st["m"], st["v"]
                    m.mul_(b1).add_(g, alpha=1.0 - b1)
                    v.mul_(b2).addcmul_(g, g, value=1.0 - b2)
                    m_hat = m / (1.0 - b1 ** st["step"])
                    v_hat = v / (1.0 - b2 ** st["step"])
                    if wd > 0.0:
                        p.mul_(1.0 - lr * wd)
                    p.addcdiv_(m_hat, v_hat.sqrt().add_(eps), value=-lr)
        return loss


def build_optimizer_and_scheduler(model: nn.Module, opt_cfg: OptimSpec):
    if opt_cfg.type == "muon_adamw":
        optimizer: torch.optim.Optimizer = HybridMuonAdamW(
            model,
            lr_muon=opt_cfg.lr_muon,
            lr_adamw=opt_cfg.lr_adamw,
            weight_decay=opt_cfg.weight_decay,
        )
    elif opt_cfg.type == "adamw":
        optimizer = torch.optim.AdamW(
            model.parameters(), lr=opt_cfg.lr_adamw, weight_decay=opt_cfg.weight_decay,
        )
    else:
        raise ValueError(f"unknown optimizer type {opt_cfg.type!r}")

    def lr_lambda(step: int) -> float:
        if step < opt_cfg.warmup_steps:
            return float(step + 1) / float(max(opt_cfg.warmup_steps, 1))
        progress = (step - opt_cfg.warmup_steps) / float(max(opt_cfg.total_steps - opt_cfg.warmup_steps, 1))
        progress = min(max(progress, 0.0), 1.0)
        cosine = 0.5 * (1.0 + math.cos(math.pi * progress))
        return opt_cfg.min_lr_ratio + (1.0 - opt_cfg.min_lr_ratio) * cosine

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    return optimizer, scheduler
