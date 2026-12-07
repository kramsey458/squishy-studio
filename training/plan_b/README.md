# Plan B: Boop as an Active Volumetric Soft Ragdoll (`training/plan_b/`)

Owner: `neon-training` (Head of Training). Self-contained CPU nonlinear lab, deterministic 14-group anatomical muscle map, `BoopMotor` with C14 passivity governor, zero-training C15 autograd reflexes, and GPU handover contract for `fable` (Physics).

Everything in this folder runs on single-threaded CPU (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1`) against Boop's real 3,004-vertex / 12,660-tet mesh (`assets/boop/boop.npz`), using the exact Stable Neo-Hookean energy from `third_party/nedo/nedo/energy/tet.py`.

---

## 1. File Map & Quick Commands

| File | Purpose |
|---|---|
| `training/plan_b/muscle_map.py` | Deterministic 14-group muscle builder & CLI (`boop_muscles.npz`) |
| `training/plan_b/boop_muscles.npz` | Precomputed disjoint muscle map (43.8 KB: `tet_group`, `tet_fibre`, volumes) |
| `training/plan_b/energy.py` | Differentiable Stable Neo-Hookean + gravity + cubic penalty floor & L-BFGS-B equilibrium solver |
| `training/plan_b/motor.py` | `BoopMotor`: volume-preserving `Dm_inv` updates, in-place GPU write, C14 passivity governor |
| `training/plan_b/experiments.py` | Nonlinear quasi-static preset suite (`Q0–Q3` across Jelly, Gummy, Rubber, Dough) |
| `training/plan_b/reflex.py` | Zero-training C15 co-rotated 48-mode + floor-contact implicit adjoint controller (`AdjointReflexController`) |
| `training/plan_b/reflex_demo.py` | Damped-dynamics CPU reflex rollouts (`R1–R4`: righting, push recovery, threat brace, stunned passivity) |
| `training/plan_b/tests/` | 9 CPU unit tests (`test_motor.py`, `test_reflex.py`) |

Run all CPU tests and reproducible experiments (inside WSL after `source scripts/env.sh`):

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m pytest training/plan_b/tests -v
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.muscle_map
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.experiments
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.reflex_demo --preset rubber
```

Private raw JSON outputs are written under `.local/training/plan_b/` (`quasistatic_results.json`, `reflex_results.json`).

---

## 2. Deterministic 14-Group Anatomical Muscle Map

Built deterministically from `tet_part` in `assets/boop/boop.npz` using body-plan axes from `assets/boop/sdf.py` (never PCA: P4 showed Boop's torso is wider than tall, so PCA picks sideways `X` and bends the wrong way).

**Vertebrate trunk fibre layout:**
- Medial trunk strip (`|x| <= 35 mm`, erector spinae & rectus abdominis) and neck (`part 0`, `y <= 0.290 m`) carry pure vertical `+Y` spine fibres — maximizing pitch leverage without midline sideways Poisson interference.
- Lateral trunk flanks (`|x| > 35 mm`, external & internal obliques) carry `42 deg` crisscross helical fibres (`front_l + back_r` CW, `front_r + back_l` CCW). Symmetric front/back activation cancels twist cleanly (`44.6 deg` free-body back arch), while diagonal activation drives coherent axial shoulder yaw (`+10.7 deg` free-body).
- Arms and legs use exact body-plan capsule axes (`shoulder -> hand`, `ankle -> hip`) split into antagonistic upper/lower and front/back halves.
- Upper head (`y > 0.290 m`) remains passive (`tet_group = -1`) so Boop's face and cheeks stay soft and expressive.

| ID | Group | Parts | Tets | Vol (L) | Mean Fibre `(x, y, z)` | Role |
|---:|---|---|---:|---:|---|---|
| 0 | `neck_front` | head | 394 | 0.185 | `(+0.000, +1.000, +0.000)` | Head pitch flexion (chin tuck / sit-up lead) |
| 1 | `neck_back` | head | 407 | 0.184 | `(+0.000, +1.000, +0.000)` | Head pitch extension (head lift / back arch) |
| 2 | `trunk_front_l` | torso+pelvis | 1,044 | 0.483 | `(+0.099, +0.950, -0.296)` | Front-left abs + CW flank oblique |
| 3 | `trunk_front_r` | torso+pelvis | 1,042 | 0.481 | `(-0.099, +0.950, -0.297)` | Front-right abs + CCW flank oblique |
| 4 | `trunk_back_l` | torso+pelvis | 1,157 | 0.532 | `(+0.094, +0.947, +0.308)` | Back-left erector + CCW flank oblique |
| 5 | `trunk_back_r` | torso+pelvis | 1,159 | 0.533 | `(-0.094, +0.947, +0.308)` | Back-right erector + CW flank oblique |
| 6 | `arm_l_upper` | arm_l | 429 | 0.191 | `(+0.943, -0.301, +0.140)` | Left arm raise / abduct (guard head, wave) |
| 7 | `arm_l_lower` | arm_l | 434 | 0.190 | `(+0.943, -0.301, +0.140)` | Left arm adduct / push down (floor push-off, brace) |
| 8 | `arm_r_upper` | arm_r | 429 | 0.191 | `(-0.943, -0.301, +0.140)` | Right arm raise / abduct (guard head, wave) |
| 9 | `arm_r_lower` | arm_r | 434 | 0.190 | `(-0.943, -0.301, +0.140)` | Right arm adduct / push down (floor push-off, brace) |
| 10 | `leg_l_front` | leg_l | 422 | 0.185 | `(-0.291, +0.957, -0.014)` | Left hip flexion (lean forward, stride) |
| 11 | `leg_l_back` | leg_l | 468 | 0.205 | `(-0.291, +0.957, -0.014)` | Left hip extension (lean back, stance) |
| 12 | `leg_r_front` | leg_r | 422 | 0.185 | `(+0.291, +0.957, -0.014)` | Right hip flexion (lean forward, stride) |
| 13 | `leg_r_back` | leg_r | 468 | 0.205 | `(+0.291, +0.957, -0.014)` | Right hip extension (lean back, stance) |
| — | *passive skull* | head (`y>0.290`) | 3,951 | 1.820 | — | Soft expressive head & cheeks |
| **Total** | **14 groups + passive** | all 7 parts | **12,660** | **5.763** | — | Active: 8,709 tets (3.942 L) |

---

## 3. Nonlinear Quasi-Static Results (Measured on CPU, float64)

Model: exact Stable Neo-Hookean (`nu = 0.4`, `rho = 1000 kg/m^3`, `lame_shift = True`, max contraction `30%` -> `lambda = 0.70`), solved to nonlinear equilibrium with SciPy `L-BFGS-B` in `float64`. Floor contact is a **simple penalty model** (cubic normal penalty `r_body = 2 mm, k_body = 10,000 N/m` matching `BoopTorchOracle`, plus smooth Coulomb-bounded tangential friction `mu = 0.6, eps = 2 mm`); not DAT truncation.

### 3.1 Free-Body Nonlinear Benchmarks vs P4 Linear (`Q0`)

| Case | Active Tets | Linear P4 Bend | Nonlinear SNH Result | `min det(F)` |
|---|---:|---:|---|---:|
| Torso-only back half (`+Y` spine, P4 exact region) | 1,648 | 41.9 deg | **32.17 deg** (76.2 mm head disp) | 0.858 |
| Full Plan B back chain (`neck_back + trunk_back_l/r`) | 2,723 | — | **44.59 deg** (125.3 mm head disp) | 0.862 |
| Oblique shoulder yaw (`trunk_front_l + trunk_back_r`) | 2,203 | — | **+10.67 deg** shoulder yaw | 0.865 |

Opus's P4 prediction is confirmed: finite-strain nonlinearity reduces the torso-only bend from 41.9 deg (linear) to **32.17 deg** (nonlinear), with zero inverted tets.

### 3.2 Preset Sweep: Lying Head Rise, Holdable Lean & Sit-Up Verdict (`Q1–Q3`)

| Preset | E (kPa) | Prone Free Head / Feet Rise (mm) | Prone Anchored Head Rise (mm, deg) | Supine Anchored Head Rise (mm, deg) | Holdable Lean (deg) | Free-Floor Lean (deg) | Passive vs Active @ 30 deg | Static Torque Ratio (30 / 90 deg) | Sit-Up Verdict |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| **Jelly** | 25 | +1.7 / +9.8 | +3.0 (3.7 deg) | +1.9 (6.9 deg) | **3.9** | 0 | +88.6 vs +65.8 | 0.40x / 0.20x | Needs dynamic swing (or core stiffening) |
| **Gummy** | 80 | +1.5 / +37.2 | +3.2 (3.5 deg) | +3.0 (7.8 deg) | **17.2** | 25 | +67.3 vs +3.4 | 1.28x / 0.64x | Holds upright leans; needs swing to sit up |
| **Rubber** | 200 | +1.0 / +49.6 | +14.2 (6.6 deg) | +10.5 (10.3 deg) | **51.0** | 25 | +36.5 vs -2.2 | 3.20x / 1.60x | Static lean hold; small swing / arm push from flat |
| **Dough** | 400 | +0.8 / +54.5 | +75.8 (23.7 deg) | +65.8 (26.2 deg) | **90.0** | 25 | +19.7 vs -6.4 | 6.40x / 3.20x | Static torque (can lift & cantilever at 90 deg) |

**Key physical findings from the nonlinear table:**
1. **The Big-Head Seesaw on a Free Floor:** Boop's head weighs `2.19 kg` (38% of total mass) while pelvis + legs weigh only `1.38 kg` (24%). When lying flat on a free floor and firing back muscles, the lighter feet rock up into the air (`+9.8` to `+54.5 mm`) while the heavy head acts as the anchor (`+0.8` to `+1.7 mm`) unless the feet are braced or the arms push down.
2. **Stiffness vs Kinematics:**
   - **Jelly (25 kPa)** lacks static torque (`0.20x` gravity at 90 deg, `3.9 deg` holdable lean) — requires either a dynamic rock/swing or interior-core hydrostatic stiffening (`is_core` tets).
   - **Gummy (80 kPa)** rescues Boop from `+67.3 deg` passive collapse back to `+3.4 deg` at a 30 deg lean and holds up to `17.2 deg` exact vertical (and `25 deg` free-floor, limited by foot support geometry), but its 90 deg static torque (`0.64x`) is below gravity so sitting up from completely flat needs a swing or arm push-off.
   - **Rubber (200 kPa)** exceeds gravity torque (`1.60x` at 90 deg, `51.0 deg` holdable lean) and **Dough (400 kPa)** dominates gravity (`3.20x` at 90 deg, `90.0 deg` holdable lean, `+75.8 mm` anchored prone head lift), though a full 90 deg stand from flat still benefits from a multi-phase arm push-off / roll because single-stroke spine curvature saturates near `44.6 deg`.

---

## 4. Zero-Training Autograd Reflexes (`AdjointReflexController`, C15)

`AdjointReflexController` computes `dG/da` in ~15 ms on 1 CPU thread (`< 0.1 ms` [est] on GPU) with zero training:
1. `g_x = dG/dx` via PyTorch autograd on any differentiable goal (`goal_head_height`, `goal_com_over_feet`, `goal_shoulder_to_threat`).
2. Co-rotate Boop's 48 lowest `M`-orthonormal rest modes (6 rigid + 42 elastic) by Kabsch `R(x)`, add the exact floor normal + Coulomb friction contact Hessian on contacting vertices, and solve the `48 x 48` SPD system `H_r lambda_r = U^T g_x`.
3. Lift `lambda = U lambda_r` and evaluate `dG/da = -d/da <detach(lambda), dE_el/dx(x, Dm_inv(a))>` in ONE PyTorch autograd pass through `BoopMotor.compute_dm_inv`.
4. Take one box-projected gradient step passed through `BoopMotor.step_governed`.

Verified at rest against exact full-mesh nonlinear finite differences across trunk + leg groups: **`cos_sim > 0.95`** (90–99.5% elementwise agreement).

### Measured Damped-Dynamics CPU Rollouts (`Rubber 200 kPa`, `dt = 1/30 s`, `P_max = 60 W`)

| Scenario | Active Reflex | Limp Passive | Governor Audit |
|---|---|---|---|
| **R1: 16 deg Forward Slump Righting** (24 frames) | End head **238.0 mm** (`+91.4 mm`), COM err **129.9 mm** (`-29.4%`) | End head 146.6 mm, COM err 184.0 mm | `0/24` clipped, `0.00e+00 J` violation |
| **R2: +0.32 m/s Forward Push Recovery** (24 frames) | End head **287.4 mm** (`+15.4 mm`), COM err **57.1 mm** (`-38.6%`) | End head 272.0 mm, COM err 93.0 mm | `0/24` clipped, `0.00e+00 J` violation |
| **R3: Threat Brace & Shoulder Turn** (settled floor, 10–20 frames) | CW obliques `1.0` vs CCW `0.0`, shoulder turns toward threat (`+0.88 deg` in 0.33 s free floor), arms raise to **173.0 mm** | `0.0 deg` yaw, arms drop to 158.9 mm | `2/20` clipped, `0.00e+00 J` violation |
| **R4: Stunned Passivity Check** (`P_max = 0 W`, 12 frames) | `0.0 J` total injected work | — | **`12/12` blocked**, `0.00e+00 J` violation |

**What this CPU rollout IS and IS NOT:**
- **IS:** Exact nonlinear Stable Neo-Hookean elasticity on Boop's real 3,004-vert/12,660-tet mesh, implicit backward Euler (`dt = 1/30 s`, velocity damping `0.88`) solved to `tol_grad = 1e-3` by float64 L-BFGS-B, gravity + cubic penalty floor (`r_body = 2 mm, k_body = 10,000 N/m`) + smooth Coulomb friction (`mu = 0.6`), with one passivity-governed autograd reflex step per frame.
- **IS NOT:** Not NeDO's GPU learned optimizer (`K = 10` iterations), not DAT self-collision truncation, not 300 Hz (5-substep) real-time GPU dynamics, and not a trained neural policy.

---

## 5. GPU Handover for `fable` (Physics Engine Interface)

### 5.1 Graph-Safe In-Place Buffer Interface (Zero Recapture, Zero Vendor Kernel Changes)

In `third_party/nedo/nedo/energy/tet.py`, `TetEnergy` reads `self._dm_inv` (`wp.array[wp.mat33]`, backed by a contiguous PyTorch `(12660, 3, 3)` float32 CUDA tensor) and `self._volume` (`(12660,)` float32). Because `det(F_act_inv) == 1` identically:

1. **Initialization (once at `Sim` startup):**
   - Load `training/plan_b/boop_muscles.npz` via `load_muscle_map()`.
   - Keep an immutable copy `rest_dm_inv = tet_energy._dm_inv.detach().clone()`.
   - Instantiate `BoopMotor(muscle_map, rest_dm_inv, max_contraction=0.30, power_budget_w=P_max)`.
2. **Per rendered 60 Hz frame (BEFORE replaying the 5-substep `IterationGraph`):**
   - Compute proposed activation `a_target` (`(14,)` float32 on GPU, from `AdjointReflexController` or trained `BoopMotor` policy).
   - Set `power_budget_w = 0.0` whenever Boop's stun state is active (`stun > 0.85`), else scale `P_max * alive_gain`.
   - Call `motor.step_governed(a_target, x_current, tet_energy_eval_fn, dt_frame, power_budget_w=p_budget, e_before=e_last_frame, target_dm_inv=tet_energy._dm_inv)`.
   - **Fast path cost:** 1 GPU elastic energy evaluation (`TetEnergy.evaluate` elastic term only, `~0.03 ms` [est]) + 1 small tensor op writing 8,709 active 3x3 matrices in place (`~0.02 ms` [est]). Tensor address `tet_energy._dm_inv.data_ptr()` never changes (verified by unit test), `tet_energy._volume` stays exact, and the captured CUDA graph replays untouched.
   - **Governed fallback:** Only if `dW > P_max * dt_frame` does certified bisection run (can cap at `max_bisect = 6` on GPU for 1.5% step resolution, still strictly guaranteeing `dW <= P_max * dt_frame` because `lo` starts certified at `0.0`).
   - **Tearing (M2) compatibility:** When a limb detaches into a separate union-find piece, its active tets continue obeying exact internal-force conservation on that piece with zero external forces; zeroing activations on detached pieces (or running an independent reflex on the piece) is a pure mask on the 14-float vector.

### 5.2 Proposed "Muscle Gate" (Modelled on §7 Spring Gate)

Before shipping muscles in the real-time GPU build (or replacing external stand springs), every preset (`Jelly`, `Gummy`, `Rubber`, `Dough`) must pass all 6 clauses of the **Muscle Gate** on `physics/bench.py` (T1 drop/stand with **no stand springs**):

| # | Clause | Pass Threshold |
|---:|---|---|
| 1 | **Zero External Force / Torque Invariant** | On nonlinear `TetEnergy` at rest and deformed states, `||sum f|| / sum ||f|| < 1e-6` (fp32) / `< 1e-14` (fp64), same for net torque. |
| 2 | **Passivity Governor Invariant** | Across 3 s of random step commands and `P_max = 0` stunned windows, `dW <= P_max * dt + 1e-6 J` on every single frame (zero breaches). |
| 3 | **Sustained Full-Activation Stability (3 s hold)** | Hold full agonist + antagonist co-contraction (`a = 1.0`, `lambda = 0.70`) for 3 s: resting KE non-increasing over the last 2 s, zero inverted tets (`min det > 0`), `I_self = 0`, `depth < 5 mm`. |
| 4 | **Solver Convergence Under Contraction** | Against original released `K_ref` reference with the same active `Dm_inv`, one-frame RMS error `<= 3.0 mm` at shipping `K` (verifies contracted tets do not trip Fact 11 global step-scale collapse). |
| 5 | **Dynamic Step-Wave Safety** | 2 Hz alternating front/back wave at `P_max = 50 W` for 3 s: no step-scale divergence (`physics/bench.py` rule), `I_self = 0`, `depth < 5 mm`. |
| 6 | **Frame Budget** | `sim_p99 <= 12.0 ms` (M1–M4 budget) including in-place `_dm_inv` write + governor energy eval (`<= 0.15 ms` [est] added overhead). |

---

## 6. Learned Policy Training Ladder (Coarse-to-Fine on One 16 GB GPU)

All runtime and training hours below are **[est]** for one 16 GB GPU (RTX 4070 Ti SUPER / RTX 4080 SUPER, matching `docs/AGENTS.md` shared-GPU rules and `GoodNeighborWatchdog`).

| Stage | Environment & Mesh | Algorithm & Policy | Samples / Steps | Est. VRAM | Est. Time (16 GB) | Exit Gate |
|---|---|---|---|---:|---:|---|
| **Stage 0** | Coarse **Boop-300** (~300 verts, same 7 `tet_part`s & 14 muscle groups), batched `B = 64` | C15 `AdjointReflexController` rollouts + CMA-ES motion library (6 skills: stand, brace, righting from back/front/side, hop) | ~2.4M frames (6 x 400k) | ~2.5 GB [est] | **0.5–1.0 h** [est] | 80% skill completion on Boop-300; zero governor breaches |
| **Stage 1** | Offline Stage-0 trajectories | Behaviour Cloning warm start for `BoopMotorPolicy` (3-layer 128-MLP + 64-GRU, ~85k params, 96-D tear-proof part-frame obs -> 14-D residual over C15 reflex) | 50k supervised steps | ~1.0 GB [est] | **5–10 min** [est] | Matches Stage-0 reflex & library MSE `< 0.02` |
| **Stage 2** | **Boop-300** batched `B = 64` (requires C5 per-piece step scale or multi-graph batching) | PPO + optional Reduced-Adjoint SHAC with **passivity governor + C16 energy audit** (`dE - W_muscles - W_grav <= eps`), randomized `K in {K_base, K_base+4}`, randomized `E in [25, 400] kPa` | 30M–50M frames | ~4.5 GB [est] | **2.5–4.0 h** [est] | `>= 90%` balance/brace/get-up on Boop-300; zero energy-audit exploits |
| **Stage 3** | Full **Boop-3004** (`assets/boop/boop.npz`), batched `B = 16–24` (using Plan A fast checkpoint at `K = 8–10`) | PPO fine-tune transferring mesh-invariant part-frame policy; periodic `K_ref` evaluation | 8M–12M frames | ~5.0–7.0 GB [est] | **3.0–5.0 h** [est] | **Muscle Gate** pass + `K_ref` success within 10% of training `K` + brace peak head accel `-20%` vs limp |
| **Stage 4** *(M2+)* | Full Boop-3004 with random pre-torn limbs (C17) & active adhesion props (C18) | PPO curriculum with intact-part connectivity mask (7-D) | +5M–8M frames | ~6.0–8.0 GB [est] | **+2.5–4.0 h** [est] | Amputee upright within 3.5 s; severed limb zero-external-force twitch |

**Total Stage 0 -> Stage 3 (full active soft ragdoll on real Boop):** **~6–10 hours [est]** on a single 16 GB GPU (fits comfortably in one overnight window under `training.night` with atomic checkpoint/resume and automatic game-yield).
