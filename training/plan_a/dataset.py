"""Sharded, crash-resumable Boop state bank and stratified hard-example sampler.

Storage layout (lives privately under ``$SQUISHY_CACHE`` or ``.local/training/``,
never tracked in git):
    <dataset_dir>/
      manifest.json          # schema_version, num_verts, shards, completed_keys, tables
      shard_0000.npz         # S states x N vertices (original Boop vertex order, world frame)

Per-state fields:
  - x0:          (N, 3) float32  substep start positions (world frame, original order)
  - v0:          (N, 3) float32  substep start velocities (world frame, original order)
  - x_tilde:     (N, 3) float32  inertial target x0 + dt * d * v0
  - x_init:      (N, 3) float32  post-predictor candidate (x_tilde - [0, g*dt^2, 0])
  - last_grad:   (N, 3) float32  optimizer history gradient from previous frame (original order)
  - last_update: (N, 3) float32  optimizer history update from previous frame (original order)
  - log_scale:   (3,)   float32  optimizer log step scale at substep start
  - x_ref:       (N, 3) float32  converged K_ref target position after 1 substep (world frame)
  - e_ref:       ()     float32  converged incremental potential E(x_ref)
  - plate_y:     ()     float32  lower face Y of moving T2 squash plate at t+dt (+1e6 if absent)
  - material_id: ()     int32    index into manifest['materials']
  - regime_id:   ()     int32    index into manifest['regimes']
  - collider_id: ()     int32    scene collider descriptor id (0=room, 1=floor, 2=floor+plate)
  - time:        ()     float32  simulation time (s)
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Sequence

import numpy as np
import torch

SCHEMA_VERSION = 2

FLOAT_ARRAYS = (
    "x0", "v0", "x_tilde", "x_init", "last_grad", "last_update",
    "log_scale", "x_ref", "e_ref", "plate_y", "time",
)
INT_ARRAYS = ("material_id", "regime_id", "collider_id")
REQUIRED_ARRAYS = FLOAT_ARRAYS + INT_ARRAYS


@dataclass
class StateBatch:
    indices: np.ndarray        # (B,) global state indices for priority updates
    x0: torch.Tensor           # (B, N, 3)
    v0: torch.Tensor           # (B, N, 3)
    x_tilde: torch.Tensor      # (B, N, 3)
    x_init: torch.Tensor       # (B, N, 3)
    last_grad: torch.Tensor    # (B, N, 3)
    last_update: torch.Tensor  # (B, N, 3)
    log_scale: torch.Tensor    # (B, 1, 3)
    x_ref: torch.Tensor        # (B, N, 3)
    e_ref: torch.Tensor        # (B,)
    plate_y: torch.Tensor      # (B,)
    material_id: torch.Tensor  # (B,) int64
    regime_id: torch.Tensor    # (B,) int64
    collider_id: torch.Tensor  # (B,) int64
    time: torch.Tensor         # (B,) float32

    def to(self, device: torch.device | str) -> "StateBatch":
        return StateBatch(
            indices=self.indices,
            x0=self.x0.to(device),
            v0=self.v0.to(device),
            x_tilde=self.x_tilde.to(device),
            x_init=self.x_init.to(device),
            last_grad=self.last_grad.to(device),
            last_update=self.last_update.to(device),
            log_scale=self.log_scale.to(device),
            x_ref=self.x_ref.to(device),
            e_ref=self.e_ref.to(device),
            plate_y=self.plate_y.to(device),
            material_id=self.material_id.to(device),
            regime_id=self.regime_id.to(device),
            collider_id=self.collider_id.to(device),
            time=self.time.to(device),
        )


class BoopStateBankWriter:
    """Atomic, crash-resumable sharded writer for Boop training states."""

    def __init__(
        self,
        root: str | Path,
        *,
        num_verts: int,
        materials: list[str],
        regimes: list[str],
        shard_size: int = 256,
        meta: dict | None = None,
        resume: bool = True,
    ):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.num_verts = int(num_verts)
        self.materials = list(materials)
        self.regimes = list(regimes)
        self.shard_size = int(shard_size)
        self.meta = dict(meta or {})
        self._buffer: list[dict[str, np.ndarray]] = []
        self._shards: list[dict] = []
        self.completed_keys: list[str] = []

        manifest_path = self.root / "manifest.json"
        if resume and manifest_path.exists():
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if existing.get("schema_version") != SCHEMA_VERSION:
                raise ValueError(
                    f"existing dataset has schema_version={existing.get('schema_version')}, expected {SCHEMA_VERSION}"
                )
            if int(existing["num_verts"]) != self.num_verts:
                raise ValueError(
                    f"existing dataset has num_verts={existing['num_verts']}, expected {self.num_verts}"
                )
            self.materials = list(existing["materials"])
            self.regimes = list(existing["regimes"])
            self._shards = list(existing.get("shards", []))
            self.completed_keys = list(existing.get("completed_keys", []))
            self.meta = {**existing.get("meta", {}), **self.meta}

    def is_completed(self, key: str) -> bool:
        return key in self.completed_keys

    def mark_completed(self, key: str) -> None:
        self.flush()
        if key not in self.completed_keys:
            self.completed_keys.append(key)
        self._write_manifest()

    def add(self, record: dict[str, np.ndarray]) -> None:
        for key in REQUIRED_ARRAYS:
            if key not in record:
                raise KeyError(f"missing required state field {key!r}")
        self._buffer.append(record)
        if len(self._buffer) >= self.shard_size:
            self.flush()

    def flush(self) -> Path | None:
        if not self._buffer:
            return None
        shard_idx = len(self._shards)
        name = f"shard_{shard_idx:04d}.npz"
        path = self.root / name
        tmp = self.root / f"{name}.tmp.npz"
        stacked: dict[str, np.ndarray] = {}
        for k in FLOAT_ARRAYS:
            stacked[k] = np.stack([r[k] for r in self._buffer], axis=0).astype(np.float32, copy=False)
        for k in INT_ARRAYS:
            stacked[k] = np.stack([r[k] for r in self._buffer], axis=0).astype(np.int32, copy=False)
        np.savez(tmp, **stacked)
        os.replace(tmp, path)
        self._shards.append({"file": name, "count": len(self._buffer)})
        self._buffer.clear()
        self._write_manifest()
        return path

    def close(self) -> Path:
        self.flush()
        return self._write_manifest()

    def _write_manifest(self) -> Path:
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "vertex_order": "original",
            "frame": "world",
            "num_verts": self.num_verts,
            "materials": self.materials,
            "regimes": self.regimes,
            "total_states": sum(int(s["count"]) for s in self._shards),
            "shards": self._shards,
            "completed_keys": self.completed_keys,
            "meta": self.meta,
        }
        path = self.root / "manifest.json"
        tmp = self.root / "manifest.json.tmp"
        tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)
        return path


class BoopStateBank:
    """Reader for sharded Boop training state banks."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.manifest_path = self.root / "manifest.json"
        self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        if self.manifest.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version {self.manifest.get('schema_version')}")
        self.num_verts: int = int(self.manifest["num_verts"])
        self.materials: list[str] = list(self.manifest["materials"])
        self.regimes: list[str] = list(self.manifest["regimes"])
        chunks: dict[str, list[np.ndarray]] = {k: [] for k in REQUIRED_ARRAYS}
        for shard in self.manifest["shards"]:
            with np.load(self.root / shard["file"]) as npz:
                for k in REQUIRED_ARRAYS:
                    chunks[k].append(npz[k])
        self.data: dict[str, np.ndarray] = {}
        for k in REQUIRED_ARRAYS:
            self.data[k] = np.concatenate(chunks[k], axis=0) if chunks[k] else np.empty((0,), dtype=np.float32)
        self.size = int(len(self.data["e_ref"]))

    def __len__(self) -> int:
        return self.size

    def get_batch(self, indices: Sequence[int] | np.ndarray) -> StateBatch:
        idx = np.asarray(indices, dtype=np.int64)
        return StateBatch(
            indices=idx,
            x0=torch.from_numpy(self.data["x0"][idx].copy()),
            v0=torch.from_numpy(self.data["v0"][idx].copy()),
            x_tilde=torch.from_numpy(self.data["x_tilde"][idx].copy()),
            x_init=torch.from_numpy(self.data["x_init"][idx].copy()),
            last_grad=torch.from_numpy(self.data["last_grad"][idx].copy()),
            last_update=torch.from_numpy(self.data["last_update"][idx].copy()),
            log_scale=torch.from_numpy(self.data["log_scale"][idx].copy()).unsqueeze(1),
            x_ref=torch.from_numpy(self.data["x_ref"][idx].copy()),
            e_ref=torch.from_numpy(self.data["e_ref"][idx].copy()),
            plate_y=torch.from_numpy(self.data["plate_y"][idx].copy()),
            material_id=torch.from_numpy(self.data["material_id"][idx].astype(np.int64)),
            regime_id=torch.from_numpy(self.data["regime_id"][idx].astype(np.int64)),
            collider_id=torch.from_numpy(self.data["collider_id"][idx].astype(np.int64)),
            time=torch.from_numpy(self.data["time"][idx].copy()),
        )


def split_train_val_indices(
    bank: BoopStateBank,
    *,
    val_fraction: float = 0.10,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Deterministic stratified split by (material_id, regime_id) with zero leakage."""
    n = len(bank)
    if n < 2 or val_fraction <= 0.0:
        return np.arange(n, dtype=np.int64), np.empty((0,), dtype=np.int64)

    rng = np.random.default_rng(seed)
    mat_ids = bank.data["material_id"]
    reg_ids = bank.data["regime_id"]
    buckets: dict[tuple[int, int], list[int]] = {}
    for i in range(n):
        buckets.setdefault((int(mat_ids[i]), int(reg_ids[i])), []).append(i)

    train_idx: list[int] = []
    val_idx: list[int] = []
    for key in sorted(buckets.keys()):
        idxs = np.asarray(buckets[key], dtype=np.int64)
        rng.shuffle(idxs)
        n_val = max(1, int(round(len(idxs) * val_fraction))) if len(idxs) >= 4 else 0
        val_idx.extend(idxs[:n_val].tolist())
        train_idx.extend(idxs[n_val:].tolist())

    if not val_idx:
        # Tiny bank fallback: hold out 1 state deterministically
        all_idx = np.arange(n, dtype=np.int64)
        rng.shuffle(all_idx)
        return np.sort(all_idx[1:]), np.sort(all_idx[:1])
    return np.sort(np.asarray(train_idx, dtype=np.int64)), np.sort(np.asarray(val_idx, dtype=np.int64))


class StratifiedStateSampler:
    """Balanced (material, regime) sampler with prioritized hard-example mining."""

    def __init__(
        self,
        bank: BoopStateBank,
        *,
        material_weights: dict[str, float] | None = None,
        regime_weights: dict[str, float] | None = None,
        hard_alpha: float = 0.6,
        seed: int = 42,
        allowed_indices: Sequence[int] | np.ndarray | None = None,
    ):
        if len(bank) == 0:
            raise ValueError("cannot sample from an empty BoopStateBank")
        self.bank = bank
        self.hard_alpha = float(hard_alpha)
        self.rng = np.random.default_rng(seed)
        self.base_weights = np.ones(len(bank), dtype=np.float64)

        allowed_mask = np.ones(len(bank), dtype=bool)
        if allowed_indices is not None:
            allowed_mask[:] = False
            allowed_mask[np.asarray(allowed_indices, dtype=np.int64)] = True
            if not allowed_mask.any():
                raise ValueError("allowed_indices is empty")
        self.allowed_mask = allowed_mask
        self.base_weights[~allowed_mask] = 0.0

        mat_ids = bank.data["material_id"]
        reg_ids = bank.data["regime_id"]
        for m_idx, m_name in enumerate(bank.materials):
            mask = (mat_ids == m_idx) & allowed_mask
            if mask.any():
                w = (material_weights or {}).get(m_name, 1.0)
                self.base_weights[mask] *= w / mask.sum()
        for r_idx, r_name in enumerate(bank.regimes):
            mask = (reg_ids == r_idx) & allowed_mask
            if mask.any():
                w = (regime_weights or {}).get(r_name, 1.0)
                self.base_weights[mask] *= w / mask.sum()
        if self.base_weights.sum() <= 0.0:
            self.base_weights[allowed_mask] = 1.0
        self.base_weights /= self.base_weights.sum()
        self.priorities = np.ones(len(bank), dtype=np.float64)

    def update_priorities(self, indices: np.ndarray, errors: np.ndarray, *, eps: float = 1.0e-4) -> None:
        errors = np.asarray(errors, dtype=np.float64)
        self.priorities[indices] = np.clip(errors, eps, 1.0)

    def sample_indices(self, batch_size: int) -> np.ndarray:
        weights = self.base_weights * np.power(self.priorities, self.hard_alpha)
        probs = weights / weights.sum()
        active_count = int(self.allowed_mask.sum())
        replace = batch_size > active_count
        return self.rng.choice(len(self.bank), size=batch_size, replace=replace, p=probs)

    def sample_batch(self, batch_size: int) -> StateBatch:
        return self.bank.get_batch(self.sample_indices(batch_size))

    def state_dict(self) -> dict:
        return {
            "priorities": self.priorities.tolist(),
            "rng_state": self.rng.bit_generator.state,
        }

    def load_state_dict(self, state: dict | None) -> None:
        if not state:
            return
        priorities = np.asarray(state["priorities"], dtype=np.float64)
        if priorities.shape == self.priorities.shape:
            self.priorities = priorities
        if "rng_state" in state:
            self.rng.bit_generator.state = state["rng_state"]
