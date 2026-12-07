# Squishy Studio Training Package (`training/`)

Owned by `neon-training` (see `docs/AGENTS.md`). Trains drop-in specialized neural networks for Boop without modifying `third_party/nedo/` or weakening any physics gate.

## One Command for the Night (at `GO GPU`)

Start **only** after the orchestrator gives `GO GPU` and `runs/BENCH_ACTIVE` is clear. Launch from the repository root in Windows PowerShell through the detached holder (`scripts/run_detached.ps1`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 `
    -Name night_1 `
    -Command "python -m training.night --ladder training/configs/night_1.yaml"
```

- **Check live progress (non-blocking):**
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 -Name night_1 -Status
  ```
- **Where to read the morning result:** `.local/training/night_1/SUMMARY.md` (rewritten atomically after every stage and yield, alongside resumable state in `.local/training/night_1/state.json`).
- **Resume after a kill or PC reboot:** run the exact same launch command again. Completed stages are skipped, the interrupted stage resumes bit-exact from `latest.pt` or `manifest.json`, and a failed stage is recorded without stopping later stages.

### What Night 1 Runs (375 min active GPU budget, `stop_by_local: 07:00`)

| # | Stage ID | What Runs | Budget | Output |
|---:|---|---|---:|---|
| 1 | `stage1_plan_a_fast` | Plan A-0 proof of life (`plan_a_fast.yaml`: ~1,200 `K_ref` states + 8k steps, `K=10`, drop-in) | 35 min | `.local/training/runs/plan_a_fast_v1/best_inference.pt` |
| 2 | `stage2_full_bank` | Full multi-regime Boop `K_ref` state bank (`plan_a_full.yaml --mode generate --full-scenarios`: ~8,000 states across T1/T2/T3 + spin/corner/headfirst/upright/deep squash) | 120 min | `$SQUISHY_CACHE/datasets/plan_a_full_v1/` |
| 3 | `stage3_plan_a_full` | Plan A-0 full drop-in fine-tune (`plan_a_full.yaml`: 60k steps, `K=10`, zero solver patch) | 75 min | `.local/training/runs/plan_a_full_v1/best_inference.pt` |
| 4 | `stage4_ablation_wakeup` | Ablation: Plan A-W with Appendix A.1 Cauchy step-scale wake-up (`plan_a_wakeup.yaml`: 40k steps, `s_cap=5e-4 m`, identical 8k bank & held-out split) | 55 min | `.local/training/runs/plan_a_wakeup_v1/best_inference.pt` |
| 5 | `stage5_plan_a_k8_polish` | Tight-`K=8` hard-example polish (`plan_a_k8_polish.yaml`: 35k steps warm-started from Stage 3, `hard_alpha=0.85`, stiff Rubber/Dough focus) | 50 min | `.local/training/runs/plan_a_k8_polish_v1/best_inference.pt` |
| 6 | `stage6_plan_b_episodes` | Plan B & Senses 60 Hz episode bank (64 seeded Boop trajectories: surface pos/vel, 7-part COM/vel, floor contact) | 40 min | `$SQUISHY_CACHE/datasets/boop_episodes_v1/` |

All stages stop cleanly before local `07:00` (`stop_by_local: "07:00"`), leaving generous room for an evening game session.

---

## How Game Detection, Yielding & Auto-Resume Work

Every stage obeys `docs/AGENTS.md` and aligns its quiet-GPU limits with `physics/benchenv.py:CLEAN_LIMITS` (calibrated on this PC where the idle desktop uses 2.2–3.4 GB VRAM and 2–33% GPU):

- **Signal:** `nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader,nounits` (WSL2 exposes aggregate GPU VRAM and utilization, not per-Windows-process memory).
- **How trainer VRAM is told apart from a game's VRAM:**
  1. Before creating a CUDA context, `GoodNeighborWatchdog.note_pre_cuda_baseline()` records the desktop VRAM (`pre_cuda_mib`).
  2. Immediately after CUDA + Warp initialization, `calibrate_self_overhead()` measures the static CUDA/Warp context footprint outside PyTorch's allocator as `clamp(post_init_total - pre_cuda_mib - torch.cuda.memory_reserved(), 0, 1500 MiB)`. The `1,500 MiB` cap ensures a game launching during init can never inflate `own_mib`.
  3. During training, `own_mib = torch.cuda.memory_reserved() + static_overhead_mib`, and `other_mib = max(0, total_mib - own_mib)`.
- **Exact yield & quiet thresholds:**
  - **While training (active):** yields within seconds (checked every 5 steps or 5 s) if `runs/TRAIN_YIELD` appears, a fresh `runs/BENCH_ACTIVE` (< 5 min) appears, or `other_mib > 4,300 MiB`.
  - **While idle (before starting any stage or while waiting to resume):** requires **all** of: no `runs/TRAIN_YIELD`, no fresh `runs/BENCH_ACTIVE`, `other_mib <= 4,300 MiB`, `utilization.gpu <= 35%`, and a valid `nvidia-smi` reading (sensor failure counts as busy) for **3 consecutive clean polls** (15 s between busy polls, 2 s between clean confirmations).
- **100% VRAM release & automatic resume under `training.night`:**
  - The `training.night` supervisor stays **pure CPU** (zero CUDA context, `own_mib = 0`).
  - Child stages run with `--exit-on-yield`: on yield, the child saves an atomic checkpoint (`latest.pt` / `manifest.json`), deletes `runs/TRAIN_ACTIVE`, and exits with code `13`, freeing **100% of VRAM (0 MiB)** for the game.
  - The supervisor polls quietly on CPU until the game is gone for 3 consecutive clean readings, then automatically relaunches the same stage, resuming bit-exact from its checkpoint.
  - Standalone `training.plan_a.run` (without `--exit-on-yield`) also auto-resumes in-process: saves checkpoint, moves model/EMA/optimizer to CPU + `empty_cache()`, deletes `runs/TRAIN_ACTIVE`, waits for 3 consecutive clean readings (`other_mib <= 4,300 MiB` and `util <= 35%`), reclaims `runs/TRAIN_ACTIVE`, and resumes.

---

## How to Pause or Stop Cleanly

- **Pause temporarily (and auto-resume later):**
  - Just start playing a game — or create `runs/TRAIN_YIELD`:
    ```bash
    touch runs/TRAIN_YIELD
    ```
  - The active stage saves an atomic checkpoint, frees 100% of VRAM, and removes `runs/TRAIN_ACTIVE` within one minute. Remove `runs/TRAIN_YIELD` (or close the game) and the ladder resumes by itself.
- **Stop cleanly for the night (no resume):**
  ```bash
  touch runs/TRAIN_STOP runs/TRAIN_YIELD
  ```
  The active stage saves its checkpoint and exits with code `13`; `training.night` sees `runs/TRAIN_STOP`, writes `.local/training/night_1/SUMMARY.md`, leaves no `runs/TRAIN_ACTIVE`, and exits `0`. Remove `runs/TRAIN_STOP` and `runs/TRAIN_YIELD` before the next run.

---

## Key Design Properties

- **Zero Warp backward kernels required:** `third_party/nedo/nedo/nn/network.py` detaches `gradient` at every iteration. `training/plan_a/losses.py::AnalyticalEnergyFn` bridges forward-only analytical energy + force gradients into PyTorch autograd with exact first-order derivatives (`< 1e-5` max relative error on CPU).
- **Device-agnostic (`cuda`, `mps`, `cpu`):** All training, optimization (`HybridMuonAdamW`), held-out evaluation, checkpointing, and tests run on CUDA, Apple Silicon MPS, or CPU (`--device auto|cuda|mps|cpu`). Data and episode generation use `physics.sim.Sim` (CUDA).
- **Reboot-safe:** Atomic `tmp -> os.replace` checkpoints every 500–1,000 steps **and** every 180 seconds; sharded state/episode generation flushes and marks each completed key in `manifest.json`; the ladder persists `state.json` and `SUMMARY.md` atomically after every stage.

---

## CPU Tests (Safe While Benchmarks Run)

Run gently on one CPU thread (zero CUDA, touches only temporary directories, never real `runs/` flags or `.local/`):

```bash
source scripts/env.sh
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m pytest training/tests -q
```

Dry-run ladder and stage configs on CPU:

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m training.night \
    --ladder training/configs/night_1.yaml --dry-run
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python -m training.plan_a.run \
    --config training/configs/plan_a_fast.yaml --mode dry-run
```

---

## Standalone Stage Commands & Private Outputs

```powershell
# Run Stage 1 standalone (resumes automatically after reboot or yield)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_detached.ps1 `
    -Name plan_a_fast `
    -Command "python -m training.plan_a.run --config training/configs/plan_a_fast.yaml --mode all"
```

All outputs stay **private** (never committed to git):
- **Morning summary & ladder state:** `.local/training/night_1/SUMMARY.md` and `state.json`
- **Datasets (WSL fast disk):** `$SQUISHY_CACHE/datasets/plan_a_fast_v1/`, `plan_a_full_v1/`, `boop_episodes_v1/`
- **Per-stage checkpoints & logs:** `.local/training/runs/<run_name>/`
  - `latest.pt` — resumable training state (model, EMA, optimizer, scheduler, sampler, RNG)
  - `best_inference.pt` + `nedo-boop-<variant>-<date>-<ds6>-<sha7>-<step>k.pt` — drop-in NeDO checkpoints
  - `*.meta.json` — SHA-256 lineage (parent checkpoint, dataset manifest, Boop mesh, git SHA, metrics)
  - `train_log.jsonl` & `held_out_eval.json` — loss curve and deterministic 10% held-out validation metrics

---

## Acceptance Rule (Never Weakened)

Every stage in `SUMMARY.md` carries **`accepted by the M0 gate tools: not yet run`** until Fable's M0 gate tools (`physics/bench.py`) pass **every** gate on T1, T2, and T3 at a **strictly lower iteration count `K`** than the released checkpoint needs:

1. **Original-reference convergence:** One-frame RMS error $\le 3.0\text{ mm}$ on every sampled state against references computed with the **original released checkpoint (`2026-12-05.pt`) at `K_ref`**, plus T1 trajectory statistics within 20%.
2. **Hard physical safety:** `I_self = 0` and `depth < 5 mm` after **every substep**, zero NaN, no step-scale divergence, and non-growing resting kinetic energy.
3. **Frame budget:** `sim_p99 <= 10 ms` (M0) / `<= 12 ms` (M1–M4) on a quiet GPU.

Gate evaluation runs via:
```bash
python -m training.plan_a.run --config training/configs/plan_a_full.yaml --mode eval
```
*(Requires `SimSettings.checkpoint` from board issue `#4`.)* **The gates never move; our checkpoint rises to meet them.**
