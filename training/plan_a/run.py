"""Single CLI entrypoint for Plan A (Boop-specialized NeDO data gen, training & eval).

Examples (inside WSL after ``source scripts/env.sh``):
  # CPU sanity dry-run (zero CUDA, touches no runs/ flags):
  CUDA_VISIBLE_DEVICES="" python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode dry-run

  # One-command GO GPU launch (generate state bank + fine-tune with watchdog & resume):
  python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode all

  # Separate stages:
  python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode generate
  python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode train

Exit codes:
  0  - success
  12 - refused to start because runs/BENCH_ACTIVE is fresh (docs/AGENTS.md)
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import numpy as np
import torch

from physics import paths as project_paths

from ..core.checkpoint import file_sha256
from ..core.config import PlanAConfig
from ..core.device import reserved_memory_mib, resolve_device, seed_everything
from ..core.neighbor import BenchActiveError, GoodNeighborWatchdog, NeighborPolicy, YieldRequestedError
from .data_gen import NO_PLATE_Y, generate_boop_state_bank
from .dataset import BoopStateBank, StateBatch, StratifiedStateSampler, split_train_val_indices
from .episode_gen import generate_boop_episode_bank
from .eval_gates import evaluate_checkpoint_gates, save_gate_report
from .losses import PlanALoss
from .trainer import PlanATrainer

EXIT_BENCH_ACTIVE = 12
EXIT_YIELDED = 13


def _resolve_path(raw: str, *, base: Path, cache_root: Path) -> Path:
    text = str(raw)
    if text.startswith("$SQUISHY_CACHE/"):
        return cache_root / text[len("$SQUISHY_CACHE/"):]
    p = Path(text).expanduser()
    return p if p.is_absolute() else (base / p)


def _make_watchdog(
    cfg: PlanAConfig,
    device: torch.device,
    runs_dir: Path,
    label: str,
    *,
    exit_on_yield: bool = False,
) -> GoodNeighborWatchdog:
    ns = cfg.neighbor
    policy = NeighborPolicy(
        runs_dir=runs_dir,
        bench_stale_seconds=ns.bench_stale_seconds,
        train_refresh_seconds=ns.train_refresh_seconds,
        check_every_steps=ns.check_every_steps,
        check_every_seconds=ns.check_every_seconds,
        poll_interval_seconds=ns.poll_interval_seconds,
        clean_poll_interval_seconds=ns.clean_poll_interval_seconds,
        required_clean_polls=ns.required_clean_polls,
        other_gpu_mem_limit_mib=ns.other_gpu_mem_limit_mib,
        idle_gpu_util_limit_pct=ns.idle_gpu_util_limit_pct,
        check_nvidia_smi=ns.check_nvidia_smi and device.type == "cuda",
        exit_on_yield=exit_on_yield,
    )
    return GoodNeighborWatchdog(
        policy,
        label=label,
        self_mem_mib_fn=(lambda: reserved_memory_mib(device)) if device.type == "cuda" else None,
    )


def load_base_nedo_model(
    cfg: PlanAConfig,
    repo_root: Path,
    device: torch.device,
    *,
    checkpoint_override: str | Path | None = None,
):
    """Import and initialize ``LearnedOptimizer`` directly from ``third_party/nedo``."""
    from nedo.config import inference_weights, load_checkpoint
    from nedo.nn.network import LearnedOptimizer

    raw_ckpt = checkpoint_override or cfg.paths.get("base_checkpoint", "third_party/nedo/checkpoints/2026-12-05.pt")
    ckpt_path = _resolve_path(
        str(raw_ckpt),
        base=repo_root,
        cache_root=project_paths.cache_dir(),
    )
    weights = inference_weights(load_checkpoint(ckpt_path))
    net = LearnedOptimizer(**weights["config"]["network"])
    net.load_state_dict(weights["network"])
    floor = cfg.mesh.get("step_scale_floor", 1.0e-6)
    if floor is not None:
        net.min_log_scale = math.log(float(floor))
    return net.to(device), ckpt_path


def compute_rest_diag_stiffness(
    rest: torch.Tensor,
    tets: torch.Tensor,
    cfg: PlanAConfig,
    device: torch.device,
) -> torch.Tensor:
    """Compute exact per-material diagonal Hessian ``D[m, v, a] = m_v/dt^2 + K_{vv,aa}`` at rest."""
    rest_d = rest.detach().cpu().double()
    tets_l = tets.detach().cpu().long()
    corners = rest_d[tets_l]
    dm = (corners[:, 1:] - corners[:, :1]).transpose(1, 2)
    vol = (torch.linalg.det(dm) / 6.0).clamp_min(1.0e-12)
    dm_inv = torch.linalg.inv(dm)  # rows 0,1,2 are shape gradients b1,b2,b3
    b1, b2, b3 = dm_inv[:, 0, :], dm_inv[:, 1, :], dm_inv[:, 2, :]
    b0 = -(b1 + b2 + b3)
    b_all = (b0, b1, b2, b3)
    dt = float(cfg.mesh.get("dt", 1.0 / 300.0))
    inv_dt2 = 1.0 / (dt * dt)

    n_verts = len(rest_d)
    diags = []
    for ms in cfg.materials.values():
        e, nu, rho = ms.young_modulus, ms.poisson_ratio, ms.density
        mu = e / (2.0 * (1.0 + nu))
        lam = e * nu / ((1.0 + nu) * (1.0 - 2.0 * nu)) + mu  # shifted lambda
        vmass = torch.zeros(n_verts, dtype=torch.float64)
        diag = torch.zeros((n_verts, 3), dtype=torch.float64)
        for c in range(4):
            idx = tets_l[:, c]
            vmass.index_add_(0, idx, vol * (rho / 4.0))
            bc = b_all[c]
            b_norm2 = (bc * bc).sum(dim=-1, keepdim=True)
            k_diag = vol[:, None] * (mu * b_norm2 + lam * (bc * bc))
            diag.index_add_(0, idx, k_diag)
        diag = diag + (vmass * inv_dt2)[:, None]
        diags.append(diag.clamp_min(1.0).float())
    return torch.stack(diags, dim=0).to(device)  # (M, N, 3)


def make_cauchy_wakeup_fn(
    diag_by_mat: torch.Tensor,
    *,
    s_min: float = 1.0e-6,
    s_cap: float = 5.0e-4,
):
    """Build the Appendix A.1 analytical Cauchy step-scale wake-up hook."""
    from nedo.state import History

    def _wakeup(batch: StateBatch, g0: torch.Tensor, history: History) -> History:
        diag = diag_by_mat[batch.material_id]  # (B, N, 3)
        cauchy = g0 / diag
        rms = cauchy.pow(2).mean(dim=(1, 2)).sqrt().clamp(min=s_min, max=s_cap)  # (B,)
        log_wake = torch.log(rms)[:, None, None].expand_as(history.log_scale)
        new_ls = torch.maximum(history.log_scale, log_wake)
        return History(history.last_gradient, history.last_update, new_ls)

    return _wakeup


@torch.no_grad()
def evaluate_held_out(
    model,
    bank: BoopStateBank,
    val_indices: np.ndarray,
    oracle,
    *,
    cfg: PlanAConfig,
    step_network,
    make_history,
    get_log_scale,
    device: torch.device,
    wakeup_fn=None,
    max_val_states: int = 256,
) -> dict[str, float]:
    """Evaluate EMA model on deterministic held-out validation states."""
    if len(val_indices) == 0:
        return {}
    was_training = model.training
    model.eval()
    loss_fn = PlanALoss(cfg.loss)

    eval_idx = val_indices[:max_val_states]
    bsz = max(1, int(cfg.data.batch_size))
    k_total = int(cfg.data.unroll_steps)

    all_rms_mm: list[np.ndarray] = []
    all_mat_ids: list[np.ndarray] = []
    l_energies: list[float] = []
    cos_descs: list[float] = []

    for start in range(0, len(eval_idx), bsz):
        batch = bank.get_batch(eval_idx[start : start + bsz]).to(device)
        x = batch.x_init.clone()
        history = make_history(batch)
        e_init, g_k = oracle(batch, x)
        e_ref, _ = oracle(batch, batch.x_ref)
        if wakeup_fn is not None:
            history = wakeup_fn(batch, g_k, history)

        last_m: dict[str, float] = {}
        for k in range(k_total):
            if k > 0:
                _, g_k = oracle(batch, x)
            update, history = step_network(model, g_k, history, batch)
            x = x + update
            if k == k_total - 1:
                e_next, _ = oracle(batch, x)
                _, last_m = loss_fn.step_loss(
                    x_next=x, update=update, grad_before=g_k,
                    log_scale=get_log_scale(history),
                    energy_next=e_next, energy_init=e_init,
                    x_ref=batch.x_ref, energy_ref=e_ref, is_final=True,
                )
        rms_mm = (x - batch.x_ref).pow(2).sum(dim=-1).mean(dim=-1).sqrt().cpu().numpy() * 1.0e3
        all_rms_mm.append(rms_mm)
        all_mat_ids.append(batch.material_id.cpu().numpy())
        if last_m:
            l_energies.append(float(last_m["l_energy"]))
            cos_descs.append(float(last_m["cos_desc"]))

    if was_training:
        model.train()

    rms_cat = np.concatenate(all_rms_mm, axis=0)
    mat_cat = np.concatenate(all_mat_ids, axis=0)
    out: dict[str, float] = {
        "val_states": float(len(rms_cat)),
        "val_rms_mm": float(rms_cat.mean()),
        "val_max_rms_mm": float(rms_cat.max()),
        "val_pct_le_3mm": float((rms_cat <= 3.0).mean() * 100.0),
        "val_l_energy": float(np.mean(l_energies)) if l_energies else float("nan"),
        "val_cos_desc": float(np.mean(cos_descs)) if cos_descs else float("nan"),
    }
    for m_idx, m_name in enumerate(bank.materials):
        mask = mat_cat == m_idx
        if mask.any():
            out[f"val_rms_mm_{m_name}"] = float(rms_cat[mask].mean())
    return out


class BoopTorchOracle:
    """Pure-PyTorch Stable Neo-Hookean + room/plate contact oracle (works on CPU, MPS, and CUDA)."""

    def __init__(self, rest: torch.Tensor, tets: torch.Tensor, cfg: PlanAConfig, device: torch.device):
        self.device = device
        self.tets = tets.to(device=device, dtype=torch.long)
        rest_d = rest.to(device=device, dtype=torch.float32)
        corners = rest_d[self.tets]
        dm = (corners[:, 1:] - corners[:, :1]).transpose(1, 2)
        # Compute rest volume & inverse in double on CPU (MPS lacks float64)
        dm_cpu = dm.detach().cpu().double()
        self.vol = (torch.linalg.det(dm_cpu) / 6.0).to(device=device, dtype=torch.float32)
        self.dm_inv = torch.linalg.inv(dm_cpu).to(device=device, dtype=torch.float32)

        self.dt = float(cfg.mesh.get("dt", 1.0 / 300.0))
        self.gravity = float(cfg.mesh.get("gravity", 9.81))
        self.r_body = float(cfg.mesh.get("body_contact_radius", 0.002))
        self.k_body = float(cfg.mesh.get("body_contact_stiffness", 10000.0))

        self.mat_params = []
        self.vmass_by_mat = []
        for ms in cfg.materials.values():
            e, nu, rho = ms.young_modulus, ms.poisson_ratio, ms.density
            mu = e / (2.0 * (1.0 + nu))
            lam = e * nu / ((1.0 + nu) * (1.0 - 2.0 * nu)) + mu  # lame_shift=True
            self.mat_params.append((mu, lam))
            vm = torch.zeros(len(rest_d), dtype=torch.float32, device=device)
            for c in range(4):
                vm.index_add_(0, self.tets[:, c], self.vol * (rho / 4.0))
            self.vmass_by_mat.append(vm)

        self.room_planes = [
            (torch.tensor([0.0, 0.0, 0.0], device=device), torch.tensor([0.0, 1.0, 0.0], device=device)),
            (torch.tensor([0.0, 1.5, 0.0], device=device), torch.tensor([0.0, -1.0, 0.0], device=device)),
            (torch.tensor([-1.2, 0.0, 0.0], device=device), torch.tensor([1.0, 0.0, 0.0], device=device)),
            (torch.tensor([1.2, 0.0, 0.0], device=device), torch.tensor([-1.0, 0.0, 0.0], device=device)),
            (torch.tensor([0.0, 0.0, -0.8], device=device), torch.tensor([0.0, 0.0, 1.0], device=device)),
            (torch.tensor([0.0, 0.0, 0.8], device=device), torch.tensor([0.0, 0.0, -1.0], device=device)),
        ]

    @torch.no_grad()
    def __call__(self, batch: StateBatch, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        bsz = x.shape[0]
        energies, grads = [], []
        t0, t1, t2, t3 = self.tets[:, 0], self.tets[:, 1], self.tets[:, 2], self.tets[:, 3]
        dm_inv_t = self.dm_inv.transpose(1, 2)

        for b in range(bsz):
            m_id = int(batch.material_id[b].item())
            mu, lam = self.mat_params[m_id]
            vmass = self.vmass_by_mat[m_id]
            xb = x[b]
            dx = xb - batch.x_tilde[b]
            e_val = 0.5 * (vmass[:, None] * (dx * dx)).sum() / (self.dt * self.dt)
            e_val = e_val + (self.gravity * vmass * xb[:, 1]).sum()
            g_val = vmass[:, None] * dx / (self.dt * self.dt)
            g_val[:, 1] += self.gravity * vmass

            p0 = xb[t0]
            ds = torch.stack((xb[t1] - p0, xb[t2] - p0, xb[t3] - p0), dim=-1)
            f_mat = ds @ self.dm_inv
            f0, f1, f2 = f_mat[:, :, 0], f_mat[:, :, 1], f_mat[:, :, 2]
            c0 = torch.linalg.cross(f1, f2, dim=-1)
            c1 = torch.linalg.cross(f2, f0, dim=-1)
            c2 = torch.linalg.cross(f0, f1, dim=-1)
            j_det = (f0 * c0).sum(-1)
            i2 = (f_mat * f_mat).sum(dim=(1, 2))
            stretch = j_det - 1.0 - mu / lam
            e_el = (self.vol * (0.5 * mu * (i2 - 3.0) + 0.5 * lam * stretch * stretch - 0.5 * mu * mu / lam)).sum()
            e_val = e_val + e_el

            pressure = lam * stretch
            p_mat = torch.stack((
                mu * f0 + pressure[:, None] * c0,
                mu * f1 + pressure[:, None] * c1,
                mu * f2 + pressure[:, None] * c2,
            ), dim=-1)
            h_mat = self.vol[:, None, None] * (p_mat @ dm_inv_t)
            gj, gk, gl = h_mat[:, :, 0], h_mat[:, :, 1], h_mat[:, :, 2]
            g_val.index_add_(0, t0, -gj - gk - gl)
            g_val.index_add_(0, t1, gj)
            g_val.index_add_(0, t2, gk)
            g_val.index_add_(0, t3, gl)

            # Room planes (collider_id == 0 -> all 6 planes; else floor plane only)
            planes = self.room_planes if int(batch.collider_id[b].item()) == 0 else self.room_planes[:1]
            for pt, nrm in planes:
                gap = ((xb - pt) * nrm).sum(dim=-1)
                pen = (self.r_body - gap).clamp_min(0.0)
                load = self.k_body * (pen / self.r_body) * pen
                e_val = e_val + (load * pen / 3.0).sum()
                g_val = g_val - load.unsqueeze(-1) * nrm

            # Moving T2 squash plate (normal = (0, -1, 0), gap = plate_y - y)
            py = float(batch.plate_y[b].item())
            if py < 0.5 * NO_PLATE_Y:
                gap = py - xb[:, 1]
                pen = (self.r_body - gap).clamp_min(0.0)
                load = self.k_body * (pen / self.r_body) * pen
                e_val = e_val + (load * pen / 3.0).sum()
                g_val[:, 1] += load

            energies.append(e_val)
            grads.append(g_val)
        return torch.stack(energies), torch.stack(grads)


def _build_cuda_warp_oracle(cfg: PlanAConfig, rest: torch.Tensor, tets: torch.Tensor, device: torch.device):
    """Fast Warp TetEnergy oracle reusing vendored ``nedo.energy`` on CUDA."""
    from nedo.config import PhysicsConfig, SolverConfig, TetMaterial
    from nedo.energy import Energy, TetEnergy
    from nedo.model import TetModelBuilder
    from nedo.state import ContactPairs

    mcfg = cfg.mesh
    phys_cfg = PhysicsConfig(
        dt=float(mcfg.get("dt", 1.0 / 300.0)),
        gravity=float(mcfg.get("gravity", 9.81)),
        damping_rate=0.0,
        body_contact_radius=float(mcfg.get("body_contact_radius", 0.002)),
        body_contact_stiffness=float(mcfg.get("body_contact_stiffness", 10000.0)),
        cloth_contact_radius=float(mcfg.get("self_contact_radius", 0.002)),
        cloth_contact_stiffness=float(mcfg.get("self_contact_stiffness", 1000.0)),
    )
    sol_cfg = SolverConfig(
        iterations=int(cfg.data.unroll_steps),
        dat=True,
        query_radius=float(mcfg.get("query_radius", 0.02)),
        filter_rings=int(mcfg.get("filter_rings", 1)),
    )
    builder = TetModelBuilder(rest.to(device), tets.to(device=device, dtype=torch.long))
    energies = []
    for ms in cfg.materials.values():
        tm = TetMaterial(density=ms.density, young_modulus=ms.young_modulus, poisson_ratio=ms.poisson_ratio)
        model = builder.build(tm, phys_cfg, filter_rings=sol_cfg.filter_rings)
        energies.append(TetEnergy(Energy(model, sol_cfg)))

    empty_pairs = ContactPairs(*(torch.empty(0, dtype=torch.int32, device=device) for _ in range(4)))
    room_planes = [
        (torch.tensor([0.0, 0.0, 0.0], device=device), torch.tensor([0.0, 1.0, 0.0], device=device)),
        (torch.tensor([0.0, 1.5, 0.0], device=device), torch.tensor([0.0, -1.0, 0.0], device=device)),
        (torch.tensor([-1.2, 0.0, 0.0], device=device), torch.tensor([1.0, 0.0, 0.0], device=device)),
        (torch.tensor([1.2, 0.0, 0.0], device=device), torch.tensor([-1.0, 0.0, 0.0], device=device)),
        (torch.tensor([0.0, 0.0, -0.8], device=device), torch.tensor([0.0, 0.0, 1.0], device=device)),
        (torch.tensor([0.0, 0.0, 0.8], device=device), torch.tensor([0.0, 0.0, -1.0], device=device)),
    ]
    r_body = phys_cfg.body_contact_radius
    k_body = phys_cfg.body_contact_stiffness

    @torch.no_grad()
    def oracle(batch: StateBatch, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        out_e, out_g = [], []
        for b in range(x.shape[0]):
            eng = energies[int(batch.material_id[b].item())]
            xb = x[b].contiguous()
            xt = batch.x_tilde[b].contiguous()
            x0 = batch.x0[b].contiguous()
            e_val, _ = eng.evaluate(xb, xt, x0, None, cloth_pairs=empty_pairs)
            g_val = eng.gradient(xb, xt, x0, None, cloth_pairs=empty_pairs)
            planes = room_planes if int(batch.collider_id[b].item()) == 0 else room_planes[:1]
            for pt, nrm in planes:
                gap = ((xb - pt) * nrm).sum(dim=-1)
                pen = (r_body - gap).clamp_min(0.0)
                load = k_body * (pen / r_body) * pen
                e_val = e_val + (load * pen / 3.0).sum()
                g_val = g_val - load.unsqueeze(-1) * nrm
            py = float(batch.plate_y[b].item())
            if py < 0.5 * NO_PLATE_Y:
                gap = py - xb[:, 1]
                pen = (r_body - gap).clamp_min(0.0)
                load = k_body * (pen / r_body) * pen
                e_val = e_val + (load * pen / 3.0).sum()
                g_val[:, 1] += load
            out_e.append(e_val)
            out_g.append(g_val)
        return torch.stack(out_e), torch.stack(out_g)

    return oracle


def _build_boop_graph(rest: torch.Tensor, tets: torch.Tensor, device: torch.device):
    from nedo.nn.network import MeshGraph

    tets_d = tets.to(device=device, dtype=torch.long)
    pairs = torch.cat([tets_d[:, [i, j]] for i in range(4) for j in range(i + 1, 4)])
    graph_edges = pairs.sort(dim=1).values.unique(dim=0)
    loops = torch.arange(len(rest), device=device).expand(2, -1)
    edges = torch.cat((graph_edges.T, graph_edges.T.flip(0), loops), dim=1)
    graph = MeshGraph.build(edges, len(rest))
    pinned = torch.zeros(len(rest), dtype=torch.bool, device=device)
    return graph, pinned


def batch_mesh_graph(base_graph, num_verts: int, batch_size: int):
    """Build a block-diagonal ``MeshGraph`` repeating ``base_graph`` for ``batch_size`` meshes.

    ``nedo.nn.network.LearnedOptimizer.forward`` flattens ``(B, V, C)`` into
    ``(B * V, C)`` before calling ``graph.neighbor_mean(...)``. Repeating the
    single-mesh adjacency ``B`` times with disjoint vertex offsets keeps every
    batch item isolated and avoids modifying ``third_party/nedo/``.
    """
    from nedo.nn.network import MeshGraph

    bsz = int(batch_size)
    if bsz <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")
    if bsz == 1:
        return base_graph
    n_verts = int(num_verts)
    n_edges = int(base_graph.neighbors.numel())
    v_offsets = torch.arange(bsz, device=base_graph.neighbors.device, dtype=base_graph.neighbors.dtype) * n_verts
    neighbors = (base_graph.neighbors.unsqueeze(0) + v_offsets.unsqueeze(1)).reshape(-1).contiguous()
    e_offsets = torch.arange(bsz, device=base_graph.row_ptr.device, dtype=base_graph.row_ptr.dtype) * n_edges
    prefix = (base_graph.row_ptr[:-1].unsqueeze(0) + e_offsets.unsqueeze(1)).reshape(-1)
    end = base_graph.row_ptr.new_tensor([bsz * n_edges])
    row_ptr = torch.cat((prefix, end), dim=0).contiguous()
    return MeshGraph(neighbors=neighbors, row_ptr=row_ptr)


def make_batched_step_network(base_graph, num_verts: int, pinned: torch.Tensor):
    """Return a ``step_network`` callable that caches batched ``MeshGraph`` objects by batch size."""
    graph_cache: dict[int, object] = {1: base_graph}

    def _step_net(model, gradient: torch.Tensor, history, _batch):
        bsz = int(gradient.shape[0])
        batched_graph = graph_cache.get(bsz)
        if batched_graph is None:
            batched_graph = batch_mesh_graph(base_graph, num_verts, bsz)
            graph_cache[bsz] = batched_graph
        return model(gradient=gradient, history=history, pinned=pinned, graph=batched_graph)

    return _step_net


def run_train_mode(
    cfg: PlanAConfig,
    repo_root: Path,
    *,
    max_steps: int | None = None,
    max_wall_seconds: float | None = None,
    runs_dir: Path | None = None,
    exit_on_yield: bool = False,
    wait_for_gpu: bool = False,
    init_checkpoint: str | Path | None = None,
):
    from nedo.state import History
    from physics.meshes import load_boop

    seed_everything(cfg.seed)
    device = resolve_device(cfg.device)
    cache_root = project_paths.cache_dir()
    runs_root = runs_dir or project_paths.runs_dir()

    # Check BENCH_ACTIVE / quiet GPU *before* creating CUDA contexts or loading Warp kernels
    watchdog = _make_watchdog(cfg, device, runs_root, label=cfg.experiment_name, exit_on_yield=exit_on_yield)
    if wait_for_gpu:
        watchdog.wait_until_clear(has_context=False)
    watchdog.assert_can_start()
    watchdog.note_pre_cuda_baseline()

    ds_dir = _resolve_path(cfg.paths.get("dataset_dir", "$SQUISHY_CACHE/datasets/plan_a_v1"), base=repo_root, cache_root=cache_root)
    out_dir = _resolve_path(cfg.paths.get("output_dir", ".local/training/runs/plan_a_v1"), base=repo_root, cache_root=cache_root)

    bank = BoopStateBank(ds_dir)
    train_idx, val_idx = split_train_val_indices(bank, val_fraction=0.10, seed=cfg.seed)
    mat_weights = {k: v.sample_weight for k, v in cfg.materials.items()}
    sampler = StratifiedStateSampler(
        bank,
        material_weights=mat_weights,
        regime_weights=cfg.data.regime_weights,
        hard_alpha=cfg.data.hard_example_alpha,
        seed=cfg.seed,
        allowed_indices=train_idx,
    )

    mesh = load_boop()
    rest = torch.as_tensor(mesh.verts, dtype=torch.float32)
    tets = torch.as_tensor(mesh.tets, dtype=torch.long)
    ckpt_override = init_checkpoint
    if ckpt_override is not None and not _resolve_path(str(ckpt_override), base=repo_root, cache_root=cache_root).is_file():
        ckpt_override = None
    model, base_ckpt_path = load_base_nedo_model(cfg, repo_root, device, checkpoint_override=ckpt_override)
    graph, pinned = _build_boop_graph(rest, tets, device)

    if device.type == "cuda":
        oracle = _build_cuda_warp_oracle(cfg, rest, tets, device)
        watchdog.calibrate_self_overhead()
    else:
        oracle = BoopTorchOracle(rest, tets, cfg, device)

    wakeup_fn = None
    if cfg.model.use_cauchy_wakeup:
        diag_by_mat = compute_rest_diag_stiffness(rest, tets, cfg, device)
        floor = float(cfg.mesh.get("step_scale_floor", 1.0e-6))
        wakeup_fn = make_cauchy_wakeup_fn(diag_by_mat, s_min=floor, s_cap=5.0e-4)

    step_net = make_batched_step_network(graph, len(rest), pinned)
    mk_hist = lambda b: History(b.last_grad.clone(), b.last_update.clone(), b.log_scale.clone())
    get_ls = lambda h: h.log_scale

    eval_fn = None
    if len(val_idx) > 0:
        eval_fn = lambda ema_m: evaluate_held_out(
            ema_m, bank, val_idx, oracle,
            cfg=cfg, step_network=step_net, make_history=mk_hist, get_log_scale=get_ls,
            device=device, wakeup_fn=wakeup_fn,
        )

    lineage = {
        "parent_checkpoint_sha256": file_sha256(base_ckpt_path),
        "dataset_manifest_sha256": file_sha256(bank.manifest_path),
        "mesh_sha256": file_sha256(repo_root / "assets" / "boop" / "boop.npz"),
        "repo_root": repo_root,
    }

    trainer = PlanATrainer(
        model=model,
        cfg=cfg,
        sampler=sampler,
        physics_oracle=oracle,
        step_network=step_net,
        make_history=mk_hist,
        detach_history=lambda h: h.detach(),
        get_log_scale=get_ls,
        output_dir=out_dir,
        device=device,
        eval_fn=eval_fn,
        wakeup_fn=wakeup_fn,
        watchdog=watchdog,
        lineage=lineage,
    )
    trainer.run(max_steps=max_steps, resume=True, max_wall_seconds=max_wall_seconds)
    return out_dir


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Plan A Boop-specialized NeDO training CLI")
    parser.add_argument("--config", type=str, required=True, help="Path to YAML config under training/configs/")
    parser.add_argument("--mode", choices=("dry-run", "generate", "train", "all", "eval", "episodes"), default="dry-run")
    parser.add_argument("--device", type=str, default=None, help="Override config device: auto|cuda|mps|cpu")
    parser.add_argument("--states-per-preset", type=int, default=None)
    parser.add_argument("--episodes-per-preset", type=int, default=12)
    parser.add_argument("--full-scenarios", action="store_true", help="Include multi-angle spin/corner/upright scenarios")
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--max-wall-seconds", type=float, default=None, help="Clean wall-clock budget for this invocation")
    parser.add_argument("--init-checkpoint", type=str, default=None, help="Warm-start checkpoint override for training")
    parser.add_argument("--checkpoint", type=str, default=None, help="Checkpoint path for --mode eval")
    parser.add_argument("--exit-on-yield", action="store_true", help="Exit with code 13 on yield to free all CUDA VRAM")
    parser.add_argument("--wait-for-gpu", action="store_true", help="Wait on CPU for quiet GPU before starting CUDA")
    args = parser.parse_args(argv)

    repo_root = project_paths.repo_root()
    cfg = PlanAConfig.from_yaml(args.config)
    if args.device is not None:
        cfg.device = args.device

    try:
        if args.mode == "dry-run":
            dev = resolve_device("cpu" if args.device is None else args.device)
            net, ckpt_path = load_base_nedo_model(cfg, repo_root, dev)
            n_params = sum(p.numel() for p in net.parameters())
            print(f"[DRY-RUN OK] experiment={cfg.experiment_name} device={dev} params={n_params:,} "
                  f"width={net.width} depth={net.depth} wakeup={cfg.model.use_cauchy_wakeup} base={ckpt_path.name}", flush=True)
            print(f"  materials={list(cfg.materials.keys())} K={cfg.data.unroll_steps} W={cfg.data.tbptt_window} "
                  f"batch={cfg.data.batch_size} steps={cfg.optim.total_steps}", flush=True)
            return 0

        cache_root = project_paths.cache_dir()
        runs_root = project_paths.runs_dir()

        if args.mode in ("generate", "all"):
            dev = resolve_device(cfg.device)
            watchdog = _make_watchdog(
                cfg, dev, runs_root, label=f"{cfg.experiment_name}:gen", exit_on_yield=args.exit_on_yield,
            )
            if args.wait_for_gpu:
                watchdog.wait_until_clear(has_context=False)
            ds_dir = _resolve_path(
                cfg.paths.get("dataset_dir", "$SQUISHY_CACHE/datasets/plan_a_v1"),
                base=repo_root,
                cache_root=cache_root,
            )
            generate_boop_state_bank(
                cfg,
                ds_dir,
                watchdog=watchdog,
                states_per_preset=args.states_per_preset,
                full_scenarios=args.full_scenarios,
                max_wall_seconds=args.max_wall_seconds,
            )

        if args.mode in ("train", "all"):
            run_train_mode(
                cfg,
                repo_root,
                max_steps=args.max_steps,
                max_wall_seconds=args.max_wall_seconds,
                runs_dir=runs_root,
                exit_on_yield=args.exit_on_yield,
                wait_for_gpu=args.wait_for_gpu,
                init_checkpoint=args.init_checkpoint,
            )

        if args.mode == "episodes":
            dev = resolve_device(cfg.device)
            watchdog = _make_watchdog(
                cfg, dev, runs_root, label=f"{cfg.experiment_name}:episodes", exit_on_yield=args.exit_on_yield,
            )
            if args.wait_for_gpu:
                watchdog.wait_until_clear(has_context=False)
            ep_dir = _resolve_path(
                cfg.paths.get("episodes_dir", "$SQUISHY_CACHE/datasets/boop_episodes_v1"),
                base=repo_root,
                cache_root=cache_root,
            )
            generate_boop_episode_bank(
                cfg,
                ep_dir,
                watchdog=watchdog,
                episodes_per_preset=args.episodes_per_preset,
                max_wall_seconds=args.max_wall_seconds,
            )

        if args.mode == "eval":
            out_dir = _resolve_path(
                cfg.paths.get("output_dir", ".local/training/runs/plan_a_v1"),
                base=repo_root,
                cache_root=cache_root,
            )
            ckpt = Path(args.checkpoint) if args.checkpoint else (out_dir / "best_inference.pt")
            report = evaluate_checkpoint_gates(ckpt)
            report_path = save_gate_report(report, out_dir / "eval_gates.json")
            print(f"[EVAL] all_passed={report['all_passed']} report={report_path}", flush=True)
            return 0 if report["all_passed"] else 1

        return 0
    except BenchActiveError as err:
        print(f"[REFUSED] {err}", file=sys.stderr, flush=True)
        return EXIT_BENCH_ACTIVE
    except YieldRequestedError as err:
        print(f"[YIELDED] {err}", file=sys.stderr, flush=True)
        return EXIT_YIELDED


if __name__ == "__main__":
    sys.exit(main())
