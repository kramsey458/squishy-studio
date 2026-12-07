"""Atomic checkpointing, exact RNG resume, and traceable NeDO inference export."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any

import torch
from torch import nn

from .config import PlanAConfig
from .device import get_rng_state, set_rng_state


def _git_short_sha(cwd: Path | None = None) -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short=7", "HEAD"],
            cwd=cwd, capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except Exception:
        return "nogit00"


def file_sha256(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_checkpoint_name(
    *,
    family: str,
    variant: str,
    step: int,
    dataset_hash: str = "nodata",
    code_sha: str | None = None,
    date_tag: str | None = None,
) -> str:
    date_s = date_tag or time.strftime("%Y%m%d", time.gmtime())
    sha_s = (code_sha or _git_short_sha())[:7]
    ds_s = dataset_hash[:6]
    k_s = f"{step // 1000:03d}k" if step >= 1000 else f"{step:04d}s"
    return f"{family}-{variant}-{date_s}-{ds_s}-{sha_s}-{k_s}.pt"


def save_checkpoint_atomic(
    path: Path,
    *,
    step: int,
    model: nn.Module,
    ema_model: nn.Module,
    optimizer: torch.optim.Optimizer,
    scheduler: torch.optim.lr_scheduler._LRScheduler,
    sampler_state: dict[str, Any] | None,
    best_metric: float,
    cfg: PlanAConfig,
    device: torch.device,
) -> Path:
    """Write a resumable training checkpoint atomically via ``tmp -> os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "step": int(step),
        "saved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "network": {k: v.detach().cpu() for k, v in model.state_dict().items()},
        "ema_network": {k: v.detach().cpu() for k, v in ema_model.state_dict().items()},
        "optimizer": optimizer.state_dict(),
        "scheduler": scheduler.state_dict(),
        "sampler": sampler_state,
        "best_metric": float(best_metric),
        "config": {
            "network": {
                "width": cfg.model.width,
                "depth": cfg.model.depth,
                "initial_scale": cfg.model.initial_scale,
            }
        },
        "plan_a_config": cfg.to_dict(),
        "rng": get_rng_state(device),
    }
    tmp = path.with_name(path.name + ".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, path)
    return path


def load_checkpoint_resume(
    path: Path,
    *,
    model: nn.Module,
    ema_model: nn.Module,
    optimizer: torch.optim.Optimizer,
    scheduler: torch.optim.lr_scheduler._LRScheduler,
    device: torch.device,
) -> tuple[int, float, dict[str, Any] | None]:
    """Restore model, EMA, optimizer, scheduler, sampler state, and RNG state."""
    ckpt = torch.load(path, map_location=device, weights_only=False)
    model.load_state_dict(ckpt["network"])
    ema_model.load_state_dict(ckpt["ema_network"])
    optimizer.load_state_dict(ckpt["optimizer"])
    scheduler.load_state_dict(ckpt["scheduler"])
    set_rng_state(ckpt.get("rng"), device)
    return int(ckpt["step"]), float(ckpt.get("best_metric", float("inf"))), ckpt.get("sampler")


def export_inference_checkpoint(
    path: Path,
    model: nn.Module,
    cfg: PlanAConfig,
    *,
    step: int,
    metrics: dict[str, Any] | None = None,
    parent_checkpoint_sha256: str | None = None,
    dataset_manifest_sha256: str | None = None,
    mesh_sha256: str | None = None,
    repo_root: Path | None = None,
) -> tuple[Path, Path]:
    """Export a drop-in NeDO checkpoint (compatible with ``nedo.config.load_checkpoint``)
    plus a sidecar ``.meta.json`` lineage record.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "network": {k: v.detach().cpu().float() for k, v in model.state_dict().items()},
        "config": {
            "network": {
                "width": cfg.model.width,
                "depth": cfg.model.depth,
                "initial_scale": cfg.model.initial_scale,
            }
        },
    }
    tmp = path.with_name(path.name + ".tmp")
    torch.save(payload, tmp)
    os.replace(tmp, path)

    meta_path = path.with_suffix(".meta.json")
    meta = {
        "exported_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checkpoint_file": path.name,
        "checkpoint_sha256": file_sha256(path),
        "step": int(step),
        "experiment_name": cfg.experiment_name,
        "variant": cfg.variant,
        "seed": int(cfg.seed),
        "git_sha": _git_short_sha(repo_root),
        "parent_checkpoint_sha256": parent_checkpoint_sha256,
        "dataset_manifest_sha256": dataset_manifest_sha256,
        "mesh_sha256": mesh_sha256,
        "metrics": dict(metrics or {}),
        "config": cfg.to_dict(),
    }
    meta_tmp = meta_path.with_name(meta_path.name + ".tmp")
    meta_tmp.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(meta_tmp, meta_path)
    return path, meta_path
