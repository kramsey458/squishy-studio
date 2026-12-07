# Neon Training Work Log (`training/`)

Owner: `neon-training` (Head of Training). Read this file on resume. All paths are repository-relative or environment-driven (`$SQUISHY_CACHE`, `.local/`).

## Status (2026-12-06)

- **State:** Ready for `GO GPU`. Zero CUDA used during this build (Fable's M0 timing runs held `runs/BENCH_ACTIVE`).
- **Package promoted from `.local/lab/neon/` to tracked `training/`:**
  - `training/core/`: `device.py` (`cuda`/`mps`/`cpu`), `config.py`, `neighbor.py` (`BENCH_ACTIVE` start refusal, `TRAIN_ACTIVE` 30 s heartbeat, `TRAIN_YIELD` + other-GPU-process yield/resume), `optim.py` (`HybridMuonAdamW` + cosine LR), `checkpoint.py` (atomic `tmp -> os.replace` save/resume, NeDO-compatible export + `.meta.json` SHA-256 lineage).
  - `training/plan_a/`: `dataset.py` (crash-resumable sharded `BoopStateBank` + `StratifiedStateSampler`), `losses.py` (`AnalyticalEnergyFn` first-order Warp-Torch bridge + `PlanALoss`), `data_gen.py` (resumable Boop `K_ref` state generator), `trainer.py` (step- AND 180 s time-bounded atomic checkpoints, watchdog-aware TBPTT), `eval_gates.py` (M0 gate verifier against original `K_ref`), `run.py` (single CLI with CUDA Warp oracle + pure-PyTorch `mps`/`cpu` fallback oracle).
  - `training/configs/`: `plan_a_fast.yaml` (first `GO GPU` run: 1,200 states, 8k steps, ~1.4 GB VRAM, ~25 min) and `plan_a_full.yaml` (8,000 states, 60k steps, ~1.5 GB VRAM, ~2.5–3.5 h).
  - `training/README.md`: operator runbook, memory/time expectations, private output paths, and strict M0 acceptance rule.
  - `training/tests/`: 15 gentle single-thread CPU tests (`test_config_device.py`, `test_dataset.py`, `test_losses.py`, `test_neighbor.py`, `test_trainer_e2e.py`), never touching real `runs/` flags.

## Verified Measurements (CPU-Only, `CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1`)

- `python -m pytest training/tests -q`: **15 passed, 0 failed** (updated below after final run).
- `AnalyticalEnergyFn` exact first-order gradient check vs PyTorch autograd: `< 1e-5` max relative error (`1.15e-7` in prototype).
- Start → checkpoint → kill → resume E2E on 20-vertex nonlinear mass-spring truss: identical loss curve (`max_loss_diff < 1e-5`), bit-exact weights (`max_param_diff == 0.0`), >65% drop in held-out `K=8` RMS error.
- Shared-GPU citizen tests (in `tmp_path`): fresh `BENCH_ACTIVE` raises `BenchActiveError` and CLI exits `12` without creating `TRAIN_ACTIVE`; stale `BENCH_ACTIVE` (>300 s) allows start; `TRAIN_ACTIVE` refreshes and cleans up on exception; `TRAIN_YIELD` and mocked high-VRAM game process trigger save → GPU release → remove `TRAIN_ACTIVE` → wait → reclaim `TRAIN_ACTIVE` → resume.
- `python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode dry-run --device cpu`: loads vendored `third_party/nedo/checkpoints/2026-12-05.pt` (113,574 params, width=96, depth=1) cleanly with zero copied vendor code.
- `python scripts/prepush_scan.py --all`: **clean** (zero path/name/size/token hits).

## What Could Not Be Verified Without GPU

- Live CUDA execution of `data_gen.py` (`physics.sim.Sim` / `get_reference`) and `_build_cuda_warp_oracle` (`nedo.energy.TetEnergy` inside `PlanATrainer`).
- Live `nvidia-smi` interaction under real Windows game load and real `scripts/run_detached.ps1` end-to-end launch.
- Real Boop M0 gate validation (`eval_gates.py`) — awaits `GO GPU` and board issue `#4`.

## Board Status (`neon-training`)

- Inbox (`--to neon-training`): `#1` (`orchestrator -> all`, read).
- Open outgoing issues to `fable`:
  - `#4`: Add `SimSettings.checkpoint: str | None = None` in `physics/sim.py` (orchestrator routed to M1; required for `eval_gates.py` M0 acceptance check).
  - `#5`: Cauchy step-scale wake-up finding (orchestrator routed as GPU experiment #1 after M0 gate!) + future `GameEnergy` data/muscle hooks.

## First Command at `GO GPU`

From repository root in Windows PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 `
    -Name plan_a_fast `
    -Command "python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode all"
```
