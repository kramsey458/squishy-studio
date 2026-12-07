"""Core device, configuration, optimizer, checkpointing, and GPU-sharing utilities."""
from __future__ import annotations

from .checkpoint import (
    build_checkpoint_name,
    export_inference_checkpoint,
    load_checkpoint_resume,
    save_checkpoint_atomic,
)
from .config import DataSpec, LossSpec, MaterialSpec, ModelSpec, NeighborSpec, OptimSpec, PlanAConfig
from .device import (
    allocated_memory_mib,
    empty_cache,
    get_rng_state,
    resolve_device,
    seed_everything,
    set_rng_state,
    synchronize,
)
from .neighbor import BenchActiveError, GoodNeighborWatchdog, NeighborPolicy, TrainFlag, query_gpu_memory_mib
from .optim import HybridMuonAdamW, build_optimizer_and_scheduler

__all__ = [
    "BenchActiveError",
    "DataSpec",
    "GoodNeighborWatchdog",
    "HybridMuonAdamW",
    "LossSpec",
    "MaterialSpec",
    "ModelSpec",
    "NeighborPolicy",
    "NeighborSpec",
    "OptimSpec",
    "PlanAConfig",
    "TrainFlag",
    "allocated_memory_mib",
    "build_checkpoint_name",
    "build_optimizer_and_scheduler",
    "empty_cache",
    "export_inference_checkpoint",
    "get_rng_state",
    "load_checkpoint_resume",
    "query_gpu_memory_mib",
    "resolve_device",
    "save_checkpoint_atomic",
    "seed_everything",
    "set_rng_state",
    "synchronize",
]
