"""Tests for YAML configs, device resolution, NeDO import wiring, and pure-PyTorch Boop oracle."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest
import torch

from physics import paths as project_paths
from training.core.config import PlanAConfig
from training.core.device import resolve_device
from training.plan_a.data_gen import NO_PLATE_Y
from training.plan_a.dataset import BoopStateBank, BoopStateBankWriter, StateBatch
from training.plan_a.losses import PlanALoss
from training.plan_a.run import (
    BoopTorchOracle,
    _build_boop_graph,
    batch_mesh_graph,
    load_base_nedo_model,
    main as cli_main,
    make_batched_step_network,
    run_train_mode,
)


@pytest.mark.parametrize("cfg_name", ["plan_a_fast.yaml", "plan_a_full.yaml", "plan_a_wakeup.yaml", "plan_a_k8_polish.yaml"])
def test_yaml_configs_load_cleanly(cfg_name: str):
    cfg_path = project_paths.repo_root() / "training" / "configs" / cfg_name
    cfg = PlanAConfig.from_yaml(cfg_path)
    assert set(cfg.materials.keys()) == {"jelly", "gummy", "rubber", "dough"}
    assert cfg.model.width == 96 and cfg.model.depth == 1
    assert cfg.neighbor.train_refresh_seconds <= 60.0
    assert cfg.optim.checkpoint_every_seconds <= 300.0


def test_device_resolution():
    assert resolve_device("cpu") == torch.device("cpu")
    auto_dev = resolve_device("auto")
    assert auto_dev.type in ("cuda", "mps", "cpu")


def test_dry_run_loads_vendored_nedo_checkpoint(capsys):
    torch.set_num_threads(1)
    cfg_path = project_paths.repo_root() / "training" / "configs" / "plan_a_fast.yaml"
    rc = cli_main(["--config", str(cfg_path), "--mode", "dry-run", "--device", "cpu"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "DRY-RUN OK" in out and "113,574" in out

    cfg = PlanAConfig.from_yaml(cfg_path)
    net, ckpt_path = load_base_nedo_model(cfg, project_paths.repo_root(), torch.device("cpu"))
    assert ckpt_path.is_file()
    assert sum(p.numel() for p in net.parameters()) == 113574
    assert math.isclose(net.min_log_scale, math.log(1.0e-6), rel_tol=1e-6)


def test_boop_torch_oracle_runs_on_cpu():
    """Verify the device-agnostic pure-PyTorch Boop oracle (used on MPS/CPU) returns finite E & g."""
    torch.set_num_threads(1)
    from physics.meshes import load_boop

    cfg = PlanAConfig.from_yaml(project_paths.repo_root() / "training" / "configs" / "plan_a_fast.yaml")
    mesh = load_boop()
    rest = torch.as_tensor(mesh.verts, dtype=torch.float32)
    tets = torch.as_tensor(mesh.tets, dtype=torch.long)
    oracle = BoopTorchOracle(rest, tets, cfg, torch.device("cpu"))

    x0 = rest.unsqueeze(0).clone()
    zeros = torch.zeros_like(x0)
    batch = StateBatch(
        indices=np.array([0], dtype=np.int64),
        x0=x0, v0=zeros, x_tilde=x0, x_init=x0,
        last_grad=zeros, last_update=zeros,
        log_scale=torch.full((1, 1, 3), math.log(1.0e-4)),
        x_ref=x0, e_ref=torch.zeros(1),
        plate_y=torch.tensor([NO_PLATE_Y], dtype=torch.float32),
        material_id=torch.tensor([1], dtype=torch.long),
        regime_id=torch.tensor([0], dtype=torch.long),
        collider_id=torch.tensor([0], dtype=torch.long),
        time=torch.zeros(1),
    )
    e, g = oracle(batch, x0)
    assert e.shape == (1,) and g.shape == (1, mesh.num_verts, 3)
    assert torch.isfinite(e).all() and torch.isfinite(g).all()


def test_batched_mesh_graph_matches_single_mesh_learned_optimizer():
    """Verify batched MeshGraph produces exact per-item LearnedOptimizer outputs and gradients."""
    torch.set_num_threads(1)
    torch.manual_seed(0)
    from nedo.nn.network import LearnedOptimizer
    from nedo.state import History

    rest = torch.tensor(
        [
            [0.0, 0.0, 0.0],
            [0.04, 0.0, 0.0],
            [0.0, 0.04, 0.0],
            [0.0, 0.0, 0.04],
            [0.04, 0.04, 0.04],
        ],
        dtype=torch.float32,
    )
    tets = torch.tensor([[0, 1, 2, 3], [1, 2, 3, 4]], dtype=torch.long)
    base_graph, pinned = _build_boop_graph(rest, tets, torch.device("cpu"))
    step_net = make_batched_step_network(base_graph, len(rest), pinned)

    net = LearnedOptimizer(width=16, depth=1, initial_scale=1e-4).eval()
    g_batched = torch.randn(4, len(rest), 3)
    h_batched = History(
        torch.randn(4, len(rest), 3),
        torch.randn(4, len(rest), 3) * 1e-4,
        torch.full((4, 1, 3), math.log(1e-4)),
    )

    u_batched, h_next = step_net(net, g_batched, h_batched, None)
    assert u_batched.shape == (4, len(rest), 3)
    assert h_next.log_scale.shape == (4, 1, 3)

    # Compare every item against independent single-mesh forward calls
    for b in range(4):
        hb = History(
            h_batched.last_gradient[b : b + 1],
            h_batched.last_update[b : b + 1],
            h_batched.log_scale[b : b + 1],
        )
        u_single, h_single = net(gradient=g_batched[b : b + 1], history=hb, pinned=pinned, graph=base_graph)
        assert torch.allclose(u_batched[b : b + 1], u_single, atol=1e-6, rtol=1e-5)
        assert torch.allclose(h_next.log_scale[b : b + 1], h_single.log_scale, atol=1e-6, rtol=1e-5)

    # Also verify tail mini-batch sizes (e.g. batch=3 during held-out eval)
    bg3 = batch_mesh_graph(base_graph, len(rest), 3)
    assert bg3.row_ptr.shape == (3 * len(rest) + 1,)
    u3, _ = step_net(net, g_batched[:3], History(h_batched.last_gradient[:3], h_batched.last_update[:3], h_batched.log_scale[:3]), None)
    assert torch.allclose(u3, u_batched[:3], atol=1e-6, rtol=1e-5)


@pytest.mark.parametrize(
    "cfg_name",
    ["plan_a_fast.yaml", "plan_a_full.yaml", "plan_a_wakeup.yaml", "plan_a_k8_polish.yaml"],
)
def test_all_four_plan_a_configs_run_short_train_and_eval_on_cpu(tmp_path, cfg_name: str):
    """Short CPU smoke test of all 4 Plan A training stages with real Boop mesh and batch_size=4."""
    torch.set_num_threads(1)
    from physics.meshes import load_boop

    repo_root = project_paths.repo_root()
    mesh = load_boop()
    x0 = np.asarray(mesh.verts, dtype=np.float32)
    zeros = np.zeros_like(x0)

    # 10 states -> 1 held-out val state (tests non-divisible tail batch B=1 in evaluate_held_out)
    # and 9 train states (tests B=4 batched MeshGraph in PlanATrainer).
    ds_dir = tmp_path / "bank"
    writer = BoopStateBankWriter(
        ds_dir,
        num_verts=mesh.num_verts,
        materials=["jelly", "gummy", "rubber", "dough"],
        regimes=["impact_wall", "impact_floor", "squash_heavy", "rest_flight"],
        shard_size=16,
    )
    for i in range(10):
        shifted = x0.copy()
        shifted[:, 1] += 0.25
        x_init = shifted.copy()
        x_init[:, 1] -= 0.0005 * (1 + (i % 3))
        writer.add({
            "x0": shifted,
            "v0": zeros,
            "x_tilde": shifted,
            "x_init": x_init,
            "last_grad": zeros,
            "last_update": zeros,
            "log_scale": np.full((3,), math.log(1.0e-4), dtype=np.float32),
            "x_ref": shifted,
            # Deliberately poison saved e_ref above oracle(x_init) to verify trainer uses oracle(x_ref).
            "e_ref": np.array(9999.0, dtype=np.float32),
            "plate_y": np.array(NO_PLATE_Y, dtype=np.float32),
            "material_id": np.array(i % 4, dtype=np.int32),
            "regime_id": np.array(i % 2, dtype=np.int32),
            "collider_id": np.array(1, dtype=np.int32),
            "time": np.array(0.0, dtype=np.float32),
        })
    writer.close()

    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    out_dir = tmp_path / f"out_{cfg_name}"
    cfg = PlanAConfig.from_yaml(repo_root / "training" / "configs" / cfg_name)
    cfg.device = "cpu"
    cfg.paths["dataset_dir"] = str(ds_dir)
    cfg.paths["output_dir"] = str(out_dir)
    cfg.data.batch_size = 4
    cfg.data.unroll_steps = 2
    cfg.data.tbptt_window = 2
    cfg.optim.total_steps = 2
    cfg.optim.eval_every = 2
    cfg.optim.checkpoint_every = 2
    cfg.optim.log_every = 1
    cfg.neighbor.check_nvidia_smi = False

    run_train_mode(cfg, repo_root, max_steps=2, runs_dir=runs_dir)

    assert (out_dir / "latest.pt").is_file()
    assert (out_dir / "best_inference.pt").is_file()
    assert (out_dir / "held_out_eval.json").is_file()
    assert (out_dir / "train_log.jsonl").is_file()
    rows = [json.loads(ln) for ln in (out_dir / "train_log.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert rows and all(r["l_energy"] >= 0.0 and r["loss"] >= 0.0 and r["total_window_loss"] >= 0.0 for r in rows)
    ev = json.loads((out_dir / "held_out_eval.json").read_text(encoding="utf-8"))["metrics"]
    assert ev["val_l_energy"] >= 0.0
    # Verify Stage 5 warm-start can load an exported best_inference.pt cleanly
    if cfg_name == "plan_a_k8_polish.yaml":
        out_warm = tmp_path / "out_warm"
        cfg.paths["output_dir"] = str(out_warm)
        run_train_mode(cfg, repo_root, max_steps=1, runs_dir=runs_dir, init_checkpoint=out_dir / "best_inference.pt")
        assert (out_warm / "latest.pt").is_file()


def test_oracle_ref_energy_loss_nonnegative_on_boop_and_real_bank_batch():
    """Verify l_energy == 0 at x_ref and >= 0 on real bank states (including saved_eref > e_init)."""
    torch.set_num_threads(1)
    from physics.meshes import load_boop

    repo_root = project_paths.repo_root()
    cfg = PlanAConfig.from_yaml(repo_root / "training" / "configs" / "plan_a_fast.yaml")
    mesh = load_boop()
    rest = torch.as_tensor(mesh.verts, dtype=torch.float32)
    tets = torch.as_tensor(mesh.tets, dtype=torch.long)
    oracle = BoopTorchOracle(rest, tets, cfg, torch.device("cpu"))
    loss_fn = PlanALoss(cfg.loss)

    cache_bank = project_paths.cache_dir() / "datasets" / "plan_a_fast_v1"
    if (cache_bank / "manifest.json").is_file():
        bank = BoopStateBank(cache_bank)
        # Include states across the bank, including free-fall/impact states where saved e_ref differed.
        indices = np.linspace(0, len(bank) - 1, min(16, len(bank)), dtype=np.int64)
        batch = bank.get_batch(indices)
    else:
        x0 = rest.unsqueeze(0).repeat(4, 1, 1)
        x0[:, :, 1] += 0.25
        x_init = x0.clone()
        x_init[:, :, 1] -= 0.001
        zeros = torch.zeros_like(x0)
        batch = StateBatch(
            indices=np.arange(4, dtype=np.int64),
            x0=x0, v0=zeros, x_tilde=x0, x_init=x_init,
            last_grad=zeros, last_update=zeros,
            log_scale=torch.full((4, 1, 3), math.log(1.0e-4)),
            x_ref=x0, e_ref=torch.full((4,), 999.0),
            plate_y=torch.full((4,), NO_PLATE_Y),
            material_id=torch.tensor([0, 1, 2, 3], dtype=torch.long),
            regime_id=torch.zeros(4, dtype=torch.long),
            collider_id=torch.ones(4, dtype=torch.long),
            time=torch.zeros(4),
        )

    e_init, g_init = oracle(batch, batch.x_init)
    e_ref, _ = oracle(batch, batch.x_ref)

    # At x_next == x_ref: l_energy must be exact 0.0 and total loss >= 0.0
    l_at_ref, m_at_ref = loss_fn.step_loss(
        x_next=batch.x_ref,
        update=batch.x_ref - batch.x_init,
        grad_before=g_init,
        log_scale=batch.log_scale,
        energy_next=e_ref,
        energy_init=e_init,
        x_ref=batch.x_ref,
        energy_ref=e_ref,
    )
    assert m_at_ref["l_energy"] == 0.0
    assert float(l_at_ref) >= 0.0

    # At x_next == x_init: l_energy must be >= 0.0 and well-scaled (<= 1.0 + eps)
    l_at_init, m_at_init = loss_fn.step_loss(
        x_next=batch.x_init,
        update=-1.0e-4 * g_init,
        grad_before=g_init,
        log_scale=batch.log_scale,
        energy_next=e_init,
        energy_init=e_init,
        x_ref=batch.x_ref,
        energy_ref=e_ref,
    )
    assert 0.0 <= m_at_init["l_energy"] <= 1.0 + 1.0e-5
    assert float(l_at_init) >= 0.0
