"""Typed YAML configuration schema for Plan A training runs."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class MaterialSpec:
    young_modulus: float
    poisson_ratio: float = 0.4
    density: float = 1000.0
    sample_weight: float = 0.25


@dataclass
class ModelSpec:
    width: int = 96
    depth: int = 1
    initial_scale: float = 1.0e-4
    use_diagonal_precond: bool = False
    use_cauchy_wakeup: bool = False


@dataclass
class LossSpec:
    energy_weight: float = 1.0
    ref_rms_weight: float = 50.0
    intermediate_weight: float = 0.25
    descent_reg_weight: float = 0.05
    descent_margin: float = 0.05
    scale_reg_weight: float = 1.0e-3
    scale_soft_cap: float = 0.05
    # Physical energy denominator floor (J): ~0.5 * M_boop * (0.1 mm)^2 / dt^2 ~= 2.6e-3 J.
    energy_scale_floor: float = 2.5e-3


@dataclass
class OptimSpec:
    type: str = "muon_adamw"  # "muon_adamw" | "adamw"
    lr_muon: float = 3.0e-4
    lr_adamw: float = 1.0e-4
    min_lr_ratio: float = 0.01
    weight_decay: float = 1.0e-4
    grad_clip_norm: float = 1.0
    ema_decay: float = 0.995
    total_steps: int = 8000
    warmup_steps: int = 400
    eval_every: int = 1000
    checkpoint_every: int = 500
    checkpoint_every_seconds: float = 180.0  # crash-safe bound: lose at most ~3 minutes
    log_every: int = 50


@dataclass
class DataSpec:
    batch_size: int = 4
    unroll_steps: int = 10
    tbptt_window: int = 5
    states_per_preset: int = 300
    shard_size: int = 256
    regime_weights: dict[str, float] = field(default_factory=lambda: {
        "impact_wall": 0.40,
        "impact_floor": 0.25,
        "squash_heavy": 0.25,
        "rest_flight": 0.10,
    })
    hard_example_alpha: float = 0.6


@dataclass
class NeighborSpec:
    bench_stale_seconds: float = 300.0
    train_refresh_seconds: float = 30.0
    check_every_steps: int = 5
    check_every_seconds: float = 5.0
    poll_interval_seconds: float = 15.0
    clean_poll_interval_seconds: float = 2.0
    required_clean_polls: int = 3
    other_gpu_mem_limit_mib: float = 4300.0
    idle_gpu_util_limit_pct: float = 35.0
    check_nvidia_smi: bool = True


@dataclass
class PlanAConfig:
    experiment_name: str = "boop_nedo_plan_a_v1"
    variant: str = "a0"
    seed: int = 42
    device: str = "auto"  # "auto" | "cuda" | "mps" | "cpu"
    paths: dict[str, str] = field(default_factory=dict)
    mesh: dict[str, Any] = field(default_factory=dict)
    materials: dict[str, MaterialSpec] = field(default_factory=dict)
    model: ModelSpec = field(default_factory=ModelSpec)
    data: DataSpec = field(default_factory=DataSpec)
    loss: LossSpec = field(default_factory=LossSpec)
    optim: OptimSpec = field(default_factory=OptimSpec)
    neighbor: NeighborSpec = field(default_factory=NeighborSpec)
    gates: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "PlanAConfig":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        mats = {k: MaterialSpec(**v) for k, v in (raw.get("materials") or {}).items()}
        return cls(
            experiment_name=str(raw.get("experiment_name", "plan_a")),
            variant=str(raw.get("variant", "a0")),
            seed=int(raw.get("seed", 42)),
            device=str(raw.get("device", "auto")),
            paths=dict(raw.get("paths") or {}),
            mesh=dict(raw.get("mesh") or {}),
            materials=mats,
            model=ModelSpec(**(raw.get("model") or {})),
            data=DataSpec(**(raw.get("data") or {})),
            loss=LossSpec(**(raw.get("loss") or {})),
            optim=OptimSpec(**(raw.get("optim") or {})),
            neighbor=NeighborSpec(**(raw.get("neighbor") or {})),
            gates=dict(raw.get("gates") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
