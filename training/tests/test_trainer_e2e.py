"""Fast CPU E2E test for PlanATrainer on a tiny 20-vertex nonlinear mass-spring problem.

Proves in ~5-8 seconds on a single CPU thread:
  1. Start -> checkpoint -> kill -> resume reproduces the EXACT same loss curve
     and bit-identical model parameters (max_param_diff == 0.0).
  2. Training cuts iterations-to-3mm and K=8 RMS error dramatically on held-out states.
  3. Exported inference checkpoint + lineage .meta.json load cleanly via nedo.config.
  4. PlanATrainer refuses to start on fresh BENCH_ACTIVE and yields cleanly on TRAIN_YIELD
     (all inside tmp_path, never touching real runs/).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path

import numpy as np
import pytest
import torch
from torch import nn

from nedo.config import load_checkpoint as nedo_load_checkpoint
from training.core.config import DataSpec, LossSpec, ModelSpec, OptimSpec, PlanAConfig
from training.core.device import seed_everything
from training.core.neighbor import BenchActiveError, GoodNeighborWatchdog, NeighborPolicy
from training.plan_a.dataset import BoopStateBank, BoopStateBankWriter, StateBatch, StratifiedStateSampler
from training.plan_a.trainer import PlanATrainer


def _build_toy_truss():
    coords = [[x * 0.05, y * 0.05 + 0.02, z * 0.05] for z in range(5) for y in range(2) for x in range(2)]
    rest = torch.tensor(coords, dtype=torch.float32)
    n = len(rest)
    edges = [(i, j) for i in range(n) for j in range(i + 1, n) if float((rest[i] - rest[j]).norm()) <= 0.09]
    edges_t = torch.tensor(edges, dtype=torch.long)
    rest_len = (rest[edges_t[:, 1]] - rest[edges_t[:, 0]]).norm(dim=-1)
    masses = torch.linspace(0.05, 0.50, n)
    adj = torch.eye(n, dtype=torch.float32)
    for i, j in edges:
        adj[i, j] = adj[j, i] = 1.0
    adj = adj / adj.sum(dim=1, keepdim=True)
    return rest, edges_t, rest_len, masses, adj


class _ToyPhysics:
    STIFFNESS = torch.tensor([800.0, 2500.0, 6500.0, 14000.0], dtype=torch.float32)

    def __init__(self, dt: float = 1.0 / 60.0):
        self.dt = dt
        self.rest, self.edges, self.rest_len, self.masses, self.adj = _build_toy_truss()
        self.num_verts = len(self.rest)

    def energy_autograd(self, x: torch.Tensor, x_tilde: torch.Tensor, k: torch.Tensor) -> torch.Tensor:
        dx = x - x_tilde
        e_in = 0.5 * (self.masses[None, :, None] * dx.pow(2)).sum(dim=(1, 2)) / (self.dt * self.dt)
        e_g = (9.81 * self.masses[None, :] * x[:, :, 1]).sum(dim=1)
        diff = x[:, self.edges[:, 1]] - x[:, self.edges[:, 0]]
        dist = (diff.pow(2).sum(dim=-1) + 1.0e-10).sqrt()
        stretch = dist - self.rest_len[None, :]
        e_sp = (0.5 * k[:, None] * (stretch.pow(2) + 4.0 * stretch.pow(4))).sum(dim=1)
        pen = (0.005 - x[:, :, 1]).clamp_min(0.0)
        e_c = (5000.0 * pen.pow(3) / (3.0 * 0.005)).sum(dim=1)
        return e_in + e_g + e_sp + e_c

    @torch.no_grad()
    def oracle(self, batch: StateBatch, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        k = self.STIFFNESS[batch.material_id]
        dx = x - batch.x_tilde
        e_in = 0.5 * (self.masses[None, :, None] * dx.pow(2)).sum(dim=(1, 2)) / (self.dt * self.dt)
        g = self.masses[None, :, None] * dx / (self.dt * self.dt)
        g[:, :, 1] += 9.81 * self.masses[None, :]
        e_g = (9.81 * self.masses[None, :] * x[:, :, 1]).sum(dim=1)

        i_idx, j_idx = self.edges[:, 0], self.edges[:, 1]
        diff = x[:, j_idx] - x[:, i_idx]
        dist = (diff.pow(2).sum(dim=-1) + 1.0e-10).sqrt()
        stretch = dist - self.rest_len[None, :]
        e_sp = (0.5 * k[:, None] * (stretch.pow(2) + 4.0 * stretch.pow(4))).sum(dim=1)
        f_vec = (k[:, None] * (stretch + 8.0 * stretch.pow(3)) / dist).unsqueeze(-1) * diff
        g.index_add_(1, j_idx, f_vec)
        g.index_add_(1, i_idx, -f_vec)

        pen = (0.005 - x[:, :, 1]).clamp_min(0.0)
        load = 5000.0 * (pen / 0.005) * pen
        e_c = (load * pen / 3.0).sum(dim=1)
        g[:, :, 1] -= load
        return e_in + e_g + e_sp + e_c, g

    def solve_ref(self, x_init: torch.Tensor, x_tilde: torch.Tensor, mat_id: int) -> tuple[torch.Tensor, float]:
        k = self.STIFFNESS[mat_id : mat_id + 1]
        x = x_init.clone().unsqueeze(0).requires_grad_(True)
        opt = torch.optim.LBFGS([x], lr=1.0, max_iter=50, tolerance_grad=1e-8, line_search_fn="strong_wolfe")

        def closure():
            opt.zero_grad()
            e = self.energy_autograd(x, x_tilde.unsqueeze(0), k).sum()
            e.backward()
            return e

        opt.step(closure)
        with torch.no_grad():
            e_ref = float(self.energy_autograd(x, x_tilde.unsqueeze(0), k).item())
        return x[0].detach().clone(), e_ref


@dataclass
class _ToyHistory:
    last_grad: torch.Tensor
    last_update: torch.Tensor
    log_scale: torch.Tensor

    def detach(self) -> "_ToyHistory":
        return _ToyHistory(self.last_grad.detach(), self.last_update.detach(), self.log_scale.detach())


class _ToyNet(nn.Module):
    def __init__(self, adj: torch.Tensor, width: int = 24):
        super().__init__()
        self.register_buffer("adj", adj)
        self.min_log_scale = math.log(1.0e-6)
        self.enc = nn.Sequential(nn.Linear(9, width), nn.SiLU(), nn.Linear(width, width))
        self.n1 = nn.LayerNorm(width)
        self.msg = nn.Linear(width, width)
        self.n2 = nn.LayerNorm(width)
        self.dir_head = nn.Sequential(nn.Linear(width, width), nn.SiLU(), nn.Linear(width, 3))
        self.scale_head = nn.Sequential(nn.Linear(width, width), nn.SiLU(), nn.Linear(width, 3))
        nn.init.zeros_(self.scale_head[-1].weight)
        nn.init.constant_(self.scale_head[-1].bias, math.log(3.0))

    def forward(self, grad: torch.Tensor, history: _ToyHistory):
        raw_g = grad.detach()
        rms = raw_g.pow(2).mean(dim=(1, 2), keepdim=True).sqrt().clamp_min(1.0e-8)
        u_scale = history.log_scale.exp().clamp_min(1.0e-8)
        feats = torch.cat([
            10.0 * torch.tanh(raw_g / (10.0 * rms)),
            10.0 * torch.tanh(history.last_grad / (10.0 * rms)),
            10.0 * torch.tanh(history.last_update / (10.0 * u_scale)),
        ], dim=-1)
        h = self.enc(feats)
        h = self.n2(h + self.msg(torch.einsum("ij,bjc->bic", self.adj, self.n1(h))))
        direction = torch.tanh(self.dir_head(h))
        delta_ls = 2.0 * torch.tanh(self.scale_head(h.mean(dim=1, keepdim=True)) / 2.0) - 1.0
        log_scale = (history.log_scale + delta_ls).clamp_min(self.min_log_scale)
        update = log_scale.exp() * direction
        return update, _ToyHistory(raw_g, update, log_scale)


def _make_bank(physics: _ToyPhysics, out_dir: Path, n_states: int, seed: int) -> BoopStateBank:
    rng = np.random.default_rng(seed)
    mats = ["jelly", "gummy", "rubber", "dough"]
    regs = ["impact_floor", "squash_heavy"]
    w = BoopStateBankWriter(out_dir, num_verts=physics.num_verts, materials=mats, regimes=regs, shard_size=32)
    for i in range(n_states):
        mat_id = i % 4
        reg_id = (i // 4) % 2
        x0 = physics.rest.clone()
        x0[:, 1] += float(rng.uniform(-0.012, 0.02))
        x0 += torch.from_numpy(rng.normal(0.0, 0.003, size=x0.shape).astype(np.float32))
        v0 = torch.from_numpy(rng.normal(0.0, 0.4, size=x0.shape).astype(np.float32))
        if reg_id == 0:
            v0[:, 1] -= float(rng.uniform(2.0, 5.0))
        else:
            x0[:, 1] *= float(rng.uniform(0.70, 0.85))
        x_tilde = x0 + physics.dt * v0
        x_init = x_tilde.clone()
        x_init[:, 1] -= 9.81 * physics.dt * physics.dt
        x_ref, e_ref = physics.solve_ref(x_init, x_tilde, mat_id)
        w.add({
            "x0": x0.numpy(), "v0": v0.numpy(), "x_tilde": x_tilde.numpy(), "x_init": x_init.numpy(),
            "last_grad": np.zeros_like(x0.numpy()), "last_update": np.zeros_like(x0.numpy()),
            "log_scale": np.full((3,), math.log(1.0e-3), dtype=np.float32),
            "x_ref": x_ref.numpy(), "e_ref": np.array(e_ref, dtype=np.float32),
            "plate_y": np.array(1.0e6, dtype=np.float32),
            "material_id": np.array(mat_id, dtype=np.int32),
            "regime_id": np.array(reg_id, dtype=np.int32),
            "collider_id": np.array(1, dtype=np.int32),
            "time": np.array(0.0, dtype=np.float32),
        })
    w.close()
    return BoopStateBank(out_dir)


def _eval_toy(physics: _ToyPhysics, bank: BoopStateBank, model: _ToyNet | None, gd_lr: float = 2.5e-6):
    b = bank.get_batch(np.arange(len(bank)))
    x = b.x_init.clone()
    h = _ToyHistory(b.last_grad.clone(), b.last_update.clone(), b.log_scale.clone())
    iters = np.full(len(bank), 30, dtype=np.int32)
    rms8 = float("nan")
    with torch.no_grad():
        for k in range(1, 31):
            _, g = physics.oracle(b, x)
            if model is None:
                x = x - gd_lr * g
            else:
                u, h = model(g, h)
                x = x + u
            rms_mm = (x - b.x_ref).pow(2).sum(dim=-1).mean(dim=-1).sqrt().numpy() * 1.0e3
            if k == 8:
                rms8 = float(rms_mm.mean())
            iters[(rms_mm <= 3.0) & (iters == 30)] = k
    return float(iters.mean()), rms8


def test_trainer_start_checkpoint_kill_resume_identical_curve_and_yield(tmp_path):
    torch.set_num_threads(1)
    seed_everything(42)
    physics = _ToyPhysics()
    train_bank = _make_bank(physics, tmp_path / "train_bank", n_states=32, seed=11)
    val_bank = _make_bank(physics, tmp_path / "val_bank", n_states=16, seed=22)

    cfg = PlanAConfig(
        experiment_name="toy_e2e",
        variant="a0",
        seed=42,
        device="cpu",
        model=ModelSpec(width=24, depth=1, initial_scale=1.0e-3),
        data=DataSpec(batch_size=8, unroll_steps=8, tbptt_window=4, hard_example_alpha=0.5),
        loss=LossSpec(energy_weight=1.0, ref_rms_weight=120.0, intermediate_weight=0.25, descent_reg_weight=0.05),
        optim=OptimSpec(
            type="muon_adamw", lr_muon=8.0e-3, lr_adamw=4.0e-3, total_steps=220,
            warmup_steps=15, eval_every=110, checkpoint_every=110, checkpoint_every_seconds=3600.0,
            log_every=22, ema_decay=0.95,
        ),
    )

    init_model = _ToyNet(physics.adj, width=24)
    init_weights = {k: v.clone() for k, v in init_model.state_dict().items()}
    base_iters, base_rms8 = _eval_toy(physics, val_bank, init_model)
    gd_iters, _gd_rms8 = _eval_toy(physics, val_bank, None)

    def make_trainer(out_dir: Path, seed_val: int, watchdog=None) -> PlanATrainer:
        seed_everything(seed_val)
        m = _ToyNet(physics.adj, width=24)
        m.load_state_dict(init_weights)
        sampler = StratifiedStateSampler(train_bank, hard_alpha=0.5, seed=seed_val)
        return PlanATrainer(
            model=m, cfg=cfg, sampler=sampler,
            physics_oracle=physics.oracle,
            step_network=lambda net, g, h, _b: net(g, h),
            make_history=lambda b: _ToyHistory(b.last_grad.clone(), b.last_update.clone(), b.log_scale.clone()),
            detach_history=lambda h: h.detach(),
            get_log_scale=lambda h: h.log_scale,
            output_dir=out_dir,
            device="cpu",
            watchdog=watchdog,
            lineage={"dataset_manifest_sha256": "abc123def456"},
        )

    # 1. Uninterrupted run (220 steps)
    t_full = make_trainer(tmp_path / "full", 42)
    logs_full = t_full.run(max_steps=220, resume=False)

    # 2. Simulated crash at step 110 -> fresh process & trainer -> resume to 220
    t_part1 = make_trainer(tmp_path / "resumed", 42)
    logs_p1 = t_part1.run(max_steps=110, resume=False)

    # Different seed proves exact RNG + optimizer + sampler restoration from latest.pt!
    t_part2 = make_trainer(tmp_path / "resumed", 999)
    logs_p2 = t_part2.run(max_steps=220, resume=True)
    logs_resumed = logs_p1 + logs_p2

    assert [r["step"] for r in logs_full] == [r["step"] for r in logs_resumed]
    max_loss_diff = max(abs(a["loss"] - b["loss"]) for a, b in zip(logs_full, logs_resumed))
    max_param_diff = max(
        float((p1.detach() - p2.detach()).abs().max())
        for p1, p2 in zip(t_full.model.parameters(), t_part2.model.parameters())
    )
    assert max_loss_diff < 1.0e-5, f"resumed loss curve differed by {max_loss_diff}"
    assert max_param_diff == 0.0, f"resumed weights differed by {max_param_diff}"

    # 3. Verify real optimization gain on held-out states
    trained_iters, trained_rms8 = _eval_toy(physics, val_bank, t_full.ema_model)
    assert trained_rms8 < 0.40 * base_rms8
    assert trained_iters < 0.75 * min(base_iters, gd_iters)

    # 4. Verify exported NeDO-compatible checkpoint & lineage metadata
    best_ckpt = tmp_path / "full" / "best_inference.pt"
    best_meta = tmp_path / "full" / "best_inference.meta.json"
    assert best_ckpt.is_file() and best_meta.is_file()
    loaded = nedo_load_checkpoint(best_ckpt)
    assert "network" in loaded and "config" in loaded
    meta = json.loads(best_meta.read_text(encoding="utf-8"))
    assert meta["dataset_manifest_sha256"] == "abc123def456" and meta["checkpoint_sha256"]

    # 5. Verify trainer refuses fresh BENCH_ACTIVE and yields cleanly on TRAIN_YIELD (in tmp_path)
    fake_runs = tmp_path / "runs"
    fake_runs.mkdir()
    (fake_runs / "BENCH_ACTIVE").write_text("busy\n", encoding="utf-8")
    wd_busy = GoodNeighborWatchdog(
        NeighborPolicy(runs_dir=fake_runs, check_nvidia_smi=False),
        log_fn=lambda _m: None,
    )
    t_blocked = make_trainer(tmp_path / "blocked", 42, watchdog=wd_busy)
    with pytest.raises(BenchActiveError):
        t_blocked.run(max_steps=10, resume=False)
    assert not (fake_runs / "TRAIN_ACTIVE").exists()

    # Clear BENCH_ACTIVE, inject TRAIN_YIELD on step 0, verify trainer yields & finishes cleanly
    (fake_runs / "BENCH_ACTIVE").unlink()
    (fake_runs / "TRAIN_YIELD").write_text("pause\n", encoding="utf-8")
    polls = {"n": 0}

    def clear_yield(_sec):
        polls["n"] += 1
        assert not (fake_runs / "TRAIN_ACTIVE").exists()
        if polls["n"] == 1:
            (fake_runs / "TRAIN_YIELD").unlink()

    wd_yield = GoodNeighborWatchdog(
        NeighborPolicy(runs_dir=fake_runs, check_every_steps=1, poll_interval_seconds=0.0,
                       required_clean_polls=1, check_nvidia_smi=False),
        sleep_fn=clear_yield,
        log_fn=lambda _m: None,
    )
    t_yield = make_trainer(tmp_path / "yield_run", 42, watchdog=wd_yield)
    t_yield.run(max_steps=4, resume=False)
    assert wd_yield.yield_count == 1
    assert (tmp_path / "yield_run" / "latest.pt").is_file()
    assert not (fake_runs / "TRAIN_ACTIVE").exists()
