"""Tests for YAML configs, device resolution, NeDO import wiring, and pure-PyTorch Boop oracle."""
from __future__ import annotations

import math

import numpy as np
import pytest
import torch

from physics import paths as project_paths
from training.core.config import PlanAConfig
from training.core.device import resolve_device
from training.plan_a.data_gen import NO_PLATE_Y
from training.plan_a.dataset import StateBatch
from training.plan_a.run import BoopTorchOracle, load_base_nedo_model, main as cli_main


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
