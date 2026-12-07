"""Device-agnostic, crash-proof TBPTT trainer for Plan A with shared-GPU citizenship."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import time
from typing import Any, Callable

import torch
from torch import nn

from ..core.checkpoint import (
    build_checkpoint_name,
    export_inference_checkpoint,
    load_checkpoint_resume,
    save_checkpoint_atomic,
)
from ..core.config import PlanAConfig
from ..core.device import empty_cache, resolve_device, synchronize
from ..core.neighbor import GoodNeighborWatchdog
from ..core.optim import build_optimizer_and_scheduler
from .dataset import StateBatch, StratifiedStateSampler
from .losses import PlanALoss, analytical_energy


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class PlanATrainer:
    """Truncated-BPTT trainer for NeDO-style iterative graph optimizers.

    Works on ``cuda``, ``mps``, and ``cpu``. Enforces:
      - Startup refusal on fresh ``runs/BENCH_ACTIVE`` (via watchdog),
      - ``runs/TRAIN_ACTIVE`` heartbeat while active,
      - Polite yield & GPU release on ``runs/TRAIN_YIELD`` / fresh ``BENCH_ACTIVE`` / game,
      - Step- AND wall-clock-bounded atomic checkpoints (never lose more than minutes).
    """

    def __init__(
        self,
        model: nn.Module,
        cfg: PlanAConfig,
        sampler: StratifiedStateSampler,
        physics_oracle: Callable[[StateBatch, torch.Tensor], tuple[torch.Tensor, torch.Tensor]],
        step_network: Callable[[nn.Module, torch.Tensor, Any, StateBatch], tuple[torch.Tensor, Any]],
        make_history: Callable[[StateBatch], Any],
        detach_history: Callable[[Any], Any],
        get_log_scale: Callable[[Any], torch.Tensor],
        *,
        output_dir: str | Path,
        device: torch.device | str | None = None,
        eval_fn: Callable[[nn.Module], dict[str, float]] | None = None,
        wakeup_fn: Callable[[StateBatch, torch.Tensor, Any], Any] | None = None,
        watchdog: GoodNeighborWatchdog | None = None,
        lineage: dict[str, Any] | None = None,
    ):
        self.cfg = cfg
        self.device = resolve_device(cfg.device if device is None else str(device))
        self.model = model.to(self.device)
        self.ema_model = copy.deepcopy(self.model).eval()
        self.sampler = sampler
        self.physics_oracle = physics_oracle
        self.step_network = step_network
        self.make_history = make_history
        self.detach_history = detach_history
        self.get_log_scale = get_log_scale
        self.loss_fn = PlanALoss(cfg.loss)
        self.optimizer, self.scheduler = build_optimizer_and_scheduler(self.model, cfg.optim)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.eval_fn = eval_fn
        self.wakeup_fn = wakeup_fn
        self.watchdog = watchdog
        self.lineage = dict(lineage or {})
        self.step_idx = 0
        self.best_metric = float("inf")
        self.last_eval_metrics: dict[str, float] = {}
        self.budget_stopped = False
        self.log_path = self.output_dir / "train_log.jsonl"
        self.eval_path = self.output_dir / "held_out_eval.json"
        self._last_ckpt_time = time.monotonic()

    @torch.no_grad()
    def _update_ema(self) -> None:
        decay = self.cfg.optim.ema_decay
        for p_ema, p in zip(self.ema_model.parameters(), self.model.parameters()):
            p_ema.mul_(decay).add_(p, alpha=1.0 - decay)

    def _move_optimizer_state(self, target_device: torch.device) -> None:
        for state in self.optimizer.state.values():
            for k, v in state.items():
                if isinstance(v, torch.Tensor):
                    state[k] = v.to(target_device)

    def release_accelerator(self) -> None:
        """Move model, EMA, and optimizer buffers off GPU and flush allocator cache."""
        if self.device.type == "cpu":
            return
        cpu = torch.device("cpu")
        self.model.to(cpu)
        self.ema_model.to(cpu)
        self._move_optimizer_state(cpu)
        synchronize(self.device)
        empty_cache(self.device)

    def reclaim_accelerator(self) -> None:
        if self.device.type == "cpu":
            return
        self.model.to(self.device)
        self.ema_model.to(self.device)
        self._move_optimizer_state(self.device)

    def train_one_step(self, batch: StateBatch) -> dict[str, float]:
        self.model.train()
        batch = batch.to(self.device)
        x = batch.x_init.clone()
        history = self.make_history(batch)
        with torch.no_grad():
            e_init, g_init = self.physics_oracle(batch, x)
            e_ref, _ = self.physics_oracle(batch, batch.x_ref)
            if self.wakeup_fn is not None:
                history = self.wakeup_fn(batch, g_init, history)

        k_total = self.cfg.data.unroll_steps
        window = max(1, min(self.cfg.data.tbptt_window, k_total))

        total_loss_val = 0.0
        last_metrics: dict[str, float] = {}

        for w_start in range(0, k_total, window):
            w_end = min(w_start + window, k_total)
            self.optimizer.zero_grad(set_to_none=True)
            x = x.detach()
            history = self.detach_history(history)
            window_loss = x.new_zeros(())

            for k in range(w_start, w_end):
                if k == 0:
                    g_k = g_init
                else:
                    with torch.no_grad():
                        _, g_k = self.physics_oracle(batch, x)
                update, history = self.step_network(self.model, g_k, history, batch)
                x = x + update

                e_next = analytical_energy(x, lambda pos: self.physics_oracle(batch, pos))
                step_l, m = self.loss_fn.step_loss(
                    x_next=x,
                    update=update,
                    grad_before=g_k,
                    log_scale=self.get_log_scale(history),
                    energy_next=e_next,
                    energy_init=e_init,
                    x_ref=batch.x_ref,
                    energy_ref=e_ref,
                    is_final=(k == k_total - 1),
                )
                window_loss = window_loss + step_l
                last_metrics = m

            window_loss.backward()
            torch.nn.utils.clip_grad_norm_(self.model.parameters(), self.cfg.optim.grad_clip_norm)
            self.optimizer.step()
            total_loss_val += float(window_loss.detach())

        self.scheduler.step()
        self._update_ema()

        with torch.no_grad():
            final_rms = (x - batch.x_ref).pow(2).sum(dim=-1).mean(dim=-1).sqrt().cpu().numpy()
        self.sampler.update_priorities(batch.indices, final_rms)

        self.step_idx += 1
        last_metrics["total_window_loss"] = total_loss_val
        last_metrics["lr"] = float(self.optimizer.param_groups[0]["lr"])
        last_metrics["step"] = self.step_idx
        return last_metrics

    def maybe_resume(self) -> bool:
        latest = self.output_dir / "latest.pt"
        if not latest.exists():
            return False
        self.step_idx, self.best_metric, sampler_state = load_checkpoint_resume(
            latest,
            model=self.model,
            ema_model=self.ema_model,
            optimizer=self.optimizer,
            scheduler=self.scheduler,
            device=self.device,
        )
        self.sampler.load_state_dict(sampler_state)
        self._last_ckpt_time = time.monotonic()
        return True

    def save_latest(self) -> Path:
        self._last_ckpt_time = time.monotonic()
        return save_checkpoint_atomic(
            self.output_dir / "latest.pt",
            step=self.step_idx,
            model=self.model,
            ema_model=self.ema_model,
            optimizer=self.optimizer,
            scheduler=self.scheduler,
            sampler_state=self.sampler.state_dict(),
            best_metric=self.best_metric,
            cfg=self.cfg,
            device=self.device,
        )

    def export_best(self, metrics: dict[str, Any] | None = None) -> tuple[Path, Path]:
        ds_hash = str(self.lineage.get("dataset_manifest_sha256") or "nodata")
        versioned = build_checkpoint_name(
            family="nedo-boop",
            variant=self.cfg.variant,
            step=self.step_idx,
            dataset_hash=ds_hash,
        )
        # Export both canonical best_inference.pt and versioned traceable copy
        export_inference_checkpoint(
            self.output_dir / versioned,
            self.ema_model,
            self.cfg,
            step=self.step_idx,
            metrics=metrics,
            parent_checkpoint_sha256=self.lineage.get("parent_checkpoint_sha256"),
            dataset_manifest_sha256=self.lineage.get("dataset_manifest_sha256"),
            mesh_sha256=self.lineage.get("mesh_sha256"),
            repo_root=self.lineage.get("repo_root"),
        )
        return export_inference_checkpoint(
            self.output_dir / "best_inference.pt",
            self.ema_model,
            self.cfg,
            step=self.step_idx,
            metrics=metrics,
            parent_checkpoint_sha256=self.lineage.get("parent_checkpoint_sha256"),
            dataset_manifest_sha256=self.lineage.get("dataset_manifest_sha256"),
            mesh_sha256=self.lineage.get("mesh_sha256"),
            repo_root=self.lineage.get("repo_root"),
        )

    def _save_eval_summary(self, eval_metrics: dict[str, float]) -> None:
        self.last_eval_metrics = dict(eval_metrics)
        payload = {
            "step": int(self.step_idx),
            "best_metric": float(self.best_metric),
            "metrics": dict(eval_metrics),
        }
        tmp = self.eval_path.with_name(self.eval_path.name + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, self.eval_path)

    def run(
        self,
        *,
        max_steps: int | None = None,
        resume: bool = True,
        max_wall_seconds: float | None = None,
    ) -> list[dict[str, float]]:
        if self.watchdog is not None:
            self.watchdog.assert_can_start()
        if resume:
            self.maybe_resume()
        target_steps = self.cfg.optim.total_steps if max_steps is None else int(max_steps)
        history_logs: list[dict[str, float]] = []
        t0 = time.monotonic()
        self.budget_stopped = False
        last_step_metrics: dict[str, float] = {}

        flag_ctx = self.watchdog.flag if self.watchdog is not None else _NullContext()
        with flag_ctx:
            while self.step_idx < target_steps:
                if max_wall_seconds is not None and (time.monotonic() - t0) >= float(max_wall_seconds):
                    self.budget_stopped = True
                    break

                if self.watchdog is not None and self.watchdog.should_check(self.step_idx):
                    def _on_yield():
                        self.save_latest()
                        self.release_accelerator()

                    self.watchdog.check_and_yield_if_needed(
                        on_before_yield=_on_yield,
                        on_after_resume=self.reclaim_accelerator,
                    )

                batch = self.sampler.sample_batch(self.cfg.data.batch_size)
                metrics = self.train_one_step(batch)
                last_step_metrics = metrics

                if self.step_idx % self.cfg.optim.log_every == 0 or self.step_idx == target_steps:
                    metrics["elapsed_s"] = round(time.monotonic() - t0, 2)
                    history_logs.append(metrics)
                    with self.log_path.open("a", encoding="utf-8", newline="\n") as fh:
                        fh.write(json.dumps(metrics) + "\n")

                if self.eval_fn is not None and (
                    self.step_idx % self.cfg.optim.eval_every == 0 or self.step_idx == target_steps
                ):
                    eval_metrics = self.eval_fn(self.ema_model)
                    score = float(eval_metrics.get("val_rms_mm", float("inf")))
                    if score < self.best_metric:
                        self.best_metric = score
                        self.export_best(metrics={**metrics, **eval_metrics})
                    self._save_eval_summary(eval_metrics)
                elif self.step_idx % self.cfg.optim.eval_every == 0 or self.step_idx == target_steps:
                    score = float(metrics.get("rms_mm", float("inf")))
                    if score < self.best_metric:
                        self.best_metric = score
                        self.export_best(metrics=metrics)

                time_due = (time.monotonic() - self._last_ckpt_time) >= self.cfg.optim.checkpoint_every_seconds
                step_due = (self.step_idx % self.cfg.optim.checkpoint_every == 0) or (self.step_idx == target_steps)
                if step_due or time_due:
                    self.save_latest()

            if self.budget_stopped and self.step_idx > 0:
                if self.eval_fn is not None:
                    eval_metrics = self.eval_fn(self.ema_model)
                    score = float(eval_metrics.get("val_rms_mm", float("inf")))
                    if score < self.best_metric or not (self.output_dir / "best_inference.pt").exists():
                        self.best_metric = min(self.best_metric, score)
                        self.export_best(metrics={**last_step_metrics, **eval_metrics})
                    self._save_eval_summary(eval_metrics)
                elif not (self.output_dir / "best_inference.pt").exists():
                    self.export_best(metrics=last_step_metrics)
                self.save_latest()
            elif self.eval_fn is not None and not self.eval_path.exists():
                eval_metrics = self.eval_fn(self.ema_model)
                score = float(eval_metrics.get("val_rms_mm", float("inf")))
                if score < self.best_metric or not (self.output_dir / "best_inference.pt").exists():
                    self.best_metric = min(self.best_metric, score)
                    self.export_best(metrics=eval_metrics)
                self._save_eval_summary(eval_metrics)

        return history_logs
