# Plan B: Boop as an Active Volumetric Soft Ragdoll (`training/plan_b/`)

Owner: `neon-training` (Head of Training). Self-contained CPU nonlinear lab, deterministic 14-group anatomical muscle map, `BoopMotor` with C14 passivity governor composed exclusively through `laws.rest_shape.RestShape`, zero-training C15 autograd reflexes, and GPU handover contract for `fable` (Physics).

Everything in this folder runs on single-threaded CPU (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1`) against Boop's real 3,004-vertex / 12,660-tet mesh (`assets/boop/boop.npz`), using the exact Stable Neo-Hookean energy from `third_party/nedo/nedo/energy/tet.py`.

---

## 1. File Map & Quick Commands

| File | Purpose |
|---|---|
| `training/plan_b/muscle_map.py` | Deterministic 14-group muscle builder & CLI (`boop_muscles.npz`) |
| `training/plan_b/boop_muscles.npz` | Precomputed disjoint muscle map (43.8 KB: `tet_group`, `tet_fibre`, volumes) |
| `training/plan_b/energy.py` | Differentiable Stable Neo-Hookean + gravity + cubic penalty floor & L-BFGS-B equilibrium solver |
| `training/plan_b/motor.py` | `BoopMotor`: volume-preserving active-strain law + C14 passivity governor; writes ONLY via `laws.rest_shape.RestShape` |
| `training/plan_b/experiments.py` | Nonlinear quasi-static preset suite (`Q0–Q3` across Jelly, Gummy, Rubber, Dough) |
| `training/plan_b/reflex.py` | Zero-training C15 co-rotated 48-mode + floor-contact implicit adjoint controller (`AdjointReflexController`, including `goal_pointer_cower` and `RestShape` support) |
| `training/plan_b/reflex_demo.py` | Damped-dynamics CPU reflex rollouts (`R1–R4`: righting, push recovery, threat brace, stunned passivity) |
| `training/plan_b/reflex_cower.py` | CPU experiment for Reflex #1: Pointer Fear / Cower + Slap Stun (`P_max = 0`) + Dented Re-Cower via `RestShape` |
| `training/plan_b/tests/` | 13 CPU unit tests (`test_motor.py`, `test_reflex.py`) covering invariants, `RestShape` coexistence, dents, and reflexes |

Run all CPU tests and reproducible experiments (inside WSL after `source scripts/env.sh`):

```bash
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m pytest training/plan_b/tests -v
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.muscle_map
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.experiments
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.reflex_demo --preset rubber
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m training.plan_b.reflex_cower --preset rubber
```

Private raw JSON outputs are written under `.local/training/plan_b/` (`quasistatic_results.json`, `reflex_results.json`, `reflex_cower_results.json`).

---

## 2. Deterministic 14-Group Anatomical Muscle Map

Built deterministically from `tet_part` in `assets/boop/boop.npz` using body-plan axes from `assets/boop/sdf.py` (never PCA: P4 showed Boop's torso is wider than tall, so PCA picks sideways `X` and bends the wrong way).

**Vertebrate trunk fibre layout:**
- Medial trunk strip (`|x| <= 35 mm`, erector spinae & rectus abdominis) and neck (`part 0`, `y <= 0.290 m`) carry pure vertical `+Y` spine fibres — maximizing pitch leverage without midline sideways Poisson interference.
- Lateral trunk flanks (`|x| > 35 mm`, external & internal obliques) carry `42 deg` crisscross helical fibres (`front_l + back_r` CW, `front_r + back_l` CCW). Symmetric front/back activation cancels twist cleanly, while diagonal activation drives coherent axial shoulder yaw (`+10.67 deg` free-body).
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

Model: exact Stable Neo-Hookean (`nu = 0.4`, `rho = 1000 kg/m^3`, `lame_shift = True`, max contraction `30%` -> `lambda = 0.70`), solved to nonlinear equilibrium with SciPy `L-BFGS-B` in `float64`. Floor contact is a **simple penalty model** (cubic normal penalty `r_body = 2 mm, k_body = 10,000 N/m`, plus smooth Coulomb-bounded tangential friction `mu = 0.6, eps = 2 mm`); not DAT truncation.

### 3.1 Free-Body Nonlinear Benchmarks vs P4 Linear (`Q0`)

| Case | Active Tets | Linear P4 Bend | Nonlinear SNH Result | `min det(F)` |
|---|---:|---:|---|---:|
| Torso-only back half (`+Y` spine, P4 exact region) | 1,648 | 41.85 deg | **32.17 deg** (76.2 mm head disp) | 0.858 |
| Plan B `trunk_back_l/r` only (converged free-body Kabsch) | 2,316 | 45.97 deg *(small-rot)* / 42.61 deg *(Kabsch)* | **38.81 deg** (`|g|=3.4e-6`) | 0.864 |
| Full Plan B back chain (`neck_back + trunk_back_l/r`) | 2,723 | 54.50 deg *(small-rot)* / 50.14 deg *(Kabsch)* | **44.12 deg** free / **43.38 deg** pinned (`|g|<=1.8e-5`; `44.59 deg` at `ftol=1e-12`) | 0.862 |
| Oblique shoulder yaw (`trunk_front_l + trunk_back_r`) | 2,203 | — | **+10.67 deg** shoulder yaw | 0.865 |

### 3.2 Exact Cause of the 1.38 deg Difference (Law Kit 45.97 deg vs Plan B 44.59 deg)

`tests/laws/test_rest_shape.py::test_plan_b_back_muscles_bend_the_torso_backwards` reported **45.97 deg**, whereas `training/plan_b/experiments.py::run_q0_free_body_bend` reported **44.59 deg** (`-1.38 deg` net). Isolating every factor on the identical `assets/boop/boop.npz` mesh (mesh order effect = **0.00 deg**) reveals that `-1.38 deg` is a **near-cancellation of two large opposing effects plus three smaller ones**:

| Step | Change Applied | Bend (deg) | Delta (deg) |
|---|---|---:|---:|
| 0 | **Law kit baseline:** Linear FEM (exact LU), free body, 2 groups (`trunk_back_l/r`), `_small_rotation` | **45.97** | — |
| 1 | **Energy model:** Linear FEM + log-strain load -> Nonlinear SNH (`|g|=3.4e-6`, same free 2-group `_small_rotation`) | 36.04 | **-9.93** |
| 2 | **Angle measure:** linearized `_small_rotation` -> mass-weighted finite SO(3) Kabsch (`head_kit=1064` vs `head_pb=1068` / mass-weight is only `+0.01 deg`) | 38.81 | **+2.77** |
| 3 | **Boundary condition:** free body -> 140 foot vertices pinned (`fixed_mask=foot_mask`) | 38.07 | **-0.74** |
| 4 | **Active muscle groups:** 2 groups (`trunk_back_l/r`) -> 3-group chain (`+neck_back`, 407 tets) | 43.38 | **+5.31** |
| 5 | **Solver tolerance:** converged `|g|=1.8e-5` (`ftol=1e-15`) -> `experiments.py` `ftol=1e-12` stopping early at `|g|=6.2e-2` | **44.59** | **+1.21** |
| **Net** | **Kit (45.97) -> Plan B `experiments.py` (44.59)** | **44.59** | **-1.38** |

Summary: On the exact same 2-group free-body test (`trunk_back_l/r`), finite-strain nonlinearity reduces the bend from **45.97 deg** (linear small-rot) / **42.61 deg** (linear Kabsch) to **38.81 deg** (nonlinear Kabsch). Plan B's `44.59 deg` only landed near `45.97 deg` because Plan B also fired `neck_back` (`+5.31 deg`) and measured exact SO(3) Kabsch (`+2.77 deg`, since `_small_rotation` underestimates large nonlinear rotations by `sin(theta)/theta`) with an earlier L-BFGS-B stop (`+1.21 deg`).

### 3.3 Preset Sweep: Lying Head Rise, Holdable Lean & Sit-Up Verdict (`Q1–Q3`)

| Preset | E (kPa) | Prone Free Head / Feet Rise (mm) | Prone Anchored Head Rise (mm, deg) | Supine Anchored Head Rise (mm, deg) | Holdable Lean (deg) | Free-Floor Lean (deg) | Passive vs Active @ 30 deg | Static Torque Ratio (30 / 90 deg) | Sit-Up Verdict |
|---|---:|---:|---:|---:|---:|---:|---|---|---|
| **Jelly** | 25 | +1.7 / +9.8 | +3.0 (3.7 deg) | +1.9 (6.9 deg) | **3.9** | 0 | +88.6 vs +65.8 | 0.40x / 0.20x | Needs dynamic swing (or core stiffening) |
| **Gummy** | 80 | +1.5 / +37.2 | +3.2 (3.5 deg) | +3.0 (7.8 deg) | **17.2** | 25 | +67.3 vs +3.4 | 1.28x / 0.64x | Holds upright leans; needs swing to sit up |
| **Rubber** | 200 | +1.0 / +49.6 | +14.2 (6.6 deg) | +10.5 (10.3 deg) | **51.0** | 25 | +36.5 vs -2.2 | 3.20x / 1.60x | Static lean hold; small swing / arm push from flat |
| **Dough** | 400 | +0.8 / +54.5 | +75.8 (23.7 deg) | +65.8 (26.2 deg) | **90.0** | 25 | +19.7 vs -6.4 | 6.40x / 3.20x | Static torque (can lift & cantilever at 90 deg) |

**Key physical findings:**
1. **The Big-Head Seesaw on a Free Floor:** Boop's head weighs `2.19 kg` (38% of total mass) while pelvis + legs weigh only `1.38 kg` (24%). Lying flat on a free floor and firing back muscles lifts the lighter feet (`+9.8` to `+54.5 mm`) while the head anchors (`+0.8` to `+1.7 mm`) unless feet are braced or arms push down.
2. **Stiffness vs Kinematics:** Jelly (`25 kPa`) needs a dynamic swing; Gummy (`80 kPa`) rescues `30 deg` leans (`+67.3 -> +3.4 deg`) and holds `17.2 deg` upright; Rubber (`200 kPa`) holds `51.0 deg` (`1.60x` gravity torque at 90 deg); Dough (`400 kPa`) cantilevers at `90.0 deg` (`3.20x` gravity torque).

---

## 4. Zero-Training Autograd Reflexes (`AdjointReflexController`, C15)

`AdjointReflexController` computes `dG/da` in ~15 ms on 1 CPU thread (`< 0.1 ms` [est] on GPU) with zero training:
1. `g_x = dG/dx` via PyTorch autograd on any differentiable goal (`goal_head_height`, `goal_com_over_feet`, `goal_shoulder_to_threat`, `goal_pointer_cower`).
2. Co-rotate Boop's 48 lowest `M`-orthonormal rest modes (6 rigid + 42 elastic) by Kabsch `R(x)`, add the exact floor normal + Coulomb friction contact Hessian on contacting vertices, and solve the `48 x 48` SPD system `H_r lambda_r = U^T g_x`.
3. Lift `lambda = U lambda_r` and evaluate `dG/da = -d/da <detach(lambda), dE_el/dx(x, Dm_composed(a))>` in ONE PyTorch autograd pass through `BoopMotor.compose_with_rest_shape` (when a `RestShape` is bound, differentiating cleanly through plastic dents!) or `BoopMotor.compute_dm_inv`.
4. Take one box-projected gradient step committed through `BoopMotor.step_rest_shape` (or `RestShape.drive`).

Verified at rest against exact full-mesh nonlinear finite differences across trunk + leg groups: **`cos_sim > 0.95`**.

### Measured Damped-Dynamics CPU Rollouts (`Rubber 200 kPa`, `dt = 1/30 s`, `P_max = 60 W`)

| Scenario | Active Reflex | Limp Passive | Governor Audit |
|---|---|---|---|
| **R1: 16 deg Forward Slump Righting** (24 frames) | End head **238.0 mm** (`+91.4 mm`), COM err **129.9 mm** (`-29.4%`) | End head 146.6 mm, COM err 184.0 mm | `0/24` clipped, `0.00e+00 J` violation |
| **R2: +0.32 m/s Forward Push Recovery** (24 frames) | End head **287.4 mm** (`+15.4 mm`), COM err **57.1 mm** (`-38.6%`) | End head 272.0 mm, COM err 93.0 mm | `0/24` clipped, `0.00e+00 J` violation |
| **R3: Threat Brace & Shoulder Turn** (settled floor, 20 frames) | CW obliques `1.0` vs CCW `0.0`, shoulder yaw `+0.88 deg`, arms raise to **173.0 mm** | `0.0 deg` yaw, arms drop to 158.9 mm | `2/20` clipped, `0.00e+00 J` violation |
| **R4: Stunned Passivity Check** (`P_max = 0 W`, 12 frames) | `0.0 J` total injected work | — | **`12/12` blocked**, `0.00e+00 J` violation |

**What CPU rollouts ARE and ARE NOT:**
- **ARE:** Exact nonlinear Stable Neo-Hookean FEM on Boop's real 3,004-vert/12,660-tet mesh, implicit backward Euler (`dt = 1/30 s`, velocity damping `0.88`) solved to `tol_grad = 1e-3` by float64 L-BFGS-B, gravity + cubic penalty floor (`r_body = 2 mm, k_body = 10,000 N/m`) + smooth Coulomb friction (`mu = 0.6`), driven through `RestShape` + C14 governor.
- **ARE NOT:** Not NeDO's GPU learned optimizer (`K = 10`), not DAT self-collision truncation, not 300 Hz / 5-substep GPU dynamics, and not a trained neural policy.

---

## 5. First-Minute Alive Reflexes (Design for GPU Solver + Measured CPU Experiment)

Players bond with a physics buddy in the **first 60 seconds** when Boop reacts to their mouse cursor, braces against violent hits, collapses dramatically when stunned, and hides or scrambles back up afterward (`docs/ROADMAP.md`, *"The game: force pays"*). All three reflexes below run zero-training on the 14-group map through `BoopMotor` + `RestShape` and read `BoopMind.bracingIntent` (`client/src/mind.js`).

### 5.1 Three Reflexes for the First Minute of Play

| Reflex | What It Senses | Muscles Fired (Autograd / Goal) | Power Budget & Stun Rule | CPU Experiment |
|---|---|---|---|---|
| **1. Pointer Fear: Duck, Evade & Face-Shield ("Cower")** *(built below)* | Cursor world ray `p_cursor`, closing speed `v_close > 0.4 m/s`, distance `< 0.55 m`, and `BoopMind.bracingIntent` (`leanAway`, `crouchBias`, `armGuard`, `stun`). | `goal_pointer_cower`: contralateral trunk (`trunk_back_r` / `trunk_back_l`) pulls head away from cursor; `neck_front + neck_back` co-contract to duck chin; near-side `arm_*_upper` raises hand to shield face; flank obliques angle shoulder toward cursor. | **`P_max = 45 W`** (`0.75 J/frame` at 60 Hz), scaled by fear level. Drops to **`0.0 W`** instantly when impact impulse `> 2.5 N*s` (violent ragdoll collapse). | **Built (`reflex_cower.py`):** 3-phase looming cursor -> `3.10 N*s` slap stun + plastic dent -> post-stun dented re-cower via `RestShape`. |
| **2. Pre-Impact Brace -> Violent Stun Collapse** | Time-to-impact `TTI = d_plane / v_close < 0.22 s` against wall/floor or looming prop (`v_close > 2.0 m/s`), closing normal `n_imp`, and impact impulse `J > 2.5 N*s`. | Symmetric 4-quadrant trunk co-contraction (`trunk_front_l/r + trunk_back_l/r -> 0.85`) stiffens core without net bend; `neck_front -> 0.8` tucks chin; `arm_l/r_upper` guard head. At contact `t_hit`, target snaps to `a = 0` with `P_max = 0 W` so stored tension releases passively (`dW < 0`) into a dramatic ragdoll crumple. | **`P_max = 60 W`** during the 150 ms pre-impact window (`<= 9 J` total pre-hit work); **`0.0 W`** for `clamp(0.25*J, 0.4, 1.5) s` stun window. Honest core stiffening boosts peak measured impact force in "force pays" without injecting energy on hit. | Launch/drop Boop at `3.0 m/s` into penalty wall/floor with 150 ms brace -> `P_max = 0` at contact vs always-limp: compare pre-hit chin tuck, peak impulse (`N*s`), and `0.0 J` post-hit work. |
| **3. Floor Scramble & Fetal Hide** | Floor contact count `n_contact_verts`, spine tilt `theta_spine`, core speed `< 0.25 m/s` (settled post-stun), cursor distance `d_cursor`, and `BoopMind.regime`. | *Cursor far (`> 0.7 m`):* `arm_l/r_lower` floor push-off (breaking the `2.19 kg` big-head seesaw) + `neck/trunk/leg` back (prone) or front (supine) righting via `goal_head_height + goal_com_over_feet`. *Cursor hovering close (`< 0.5 m`):* fetal hide curl (`neck_front + trunk_front_l/r + leg_l/r_front` pull chin toward knees while `arm_l/r_upper` cover face). | **`P_max = 35 W`** (`0.58 J/frame` at 60 Hz) during calm righting or fetal hide; drops to **`0.0 W`** immediately if re-grabbed hard or struck (`J > 2.5 N*s`). | Lying prone on penalty floor (`Rubber 200 kPa`), compare cursor-far righting (`head_y` rise) vs cursor-at-0.30 m fetal hide (bounding radius shrinks, face turns away) under `RestShape`. |

### 5.2 Measured CPU Experiment for Reflex #1 (`training/plan_b/reflex_cower.py`, Rubber 200 kPa, `dt = 1/30 s`, `P_max = 45 W`)

All writes compose plastic dents + muscles exclusively through `laws.rest_shape.RestShape` (`state_dtype=torch.float64`):

| Phase | Active Reflex (through `RestShape`) | Limp Passive Baseline | Audit / Invariant |
|---|---|---|---|
| **Phase 1: Looming Pointer** (frames 1–12, `+X, +Z` lunge) | Head evades **`+17.6 mm`** farther from pointer, ducks **`+19.1 mm`**, left guard hand rises **`+20.5 mm`** (`neck_front/back 1.0`, `trunk_back_r 0.99`, `arm_r/l_upper 1.0/0.73`), `7.814 J` total work | Static slump on floor (`0 mm` evasion/guard) | `0.00e+00 J` budget violation, `max |cert - true| = 0.00e+00 J` |
| **Phase 2: Violent Slap + Stun** (frames 13–20, `3.10 N*s` slap, `P_max = 0 W` + `plastic_flow`) | Instant stun: **`0.00e+00 J`** positive work injected; muscles dump tension passively; slap leaves **`3.2009 J`** real plastic dent in `RestShape` | Passive whip + plastic dent | `0.00e+00 J` positive work while stunned |
| **Phase 3: Dented Re-Cower** (frames 21–28, pointer returns from `-X, +Z`, `P_max = 45 W`) | Dented Boop evades **`+8.7 mm`** away from opposite pointer & raises right guard hand **`+8.5 mm`** | No evasion | **Dent kept `3.2009 -> 3.2009 J`** (`max |dS| = 0.0e+00`), **`max |cert - true| = 0.00e+00 J`**, `min_det = 0.7963`, buffer `data_ptr()` unchanged |

---

## 6. Precision & GPU Handover Contract for `fable` (Physics Engine Interface)

### 6.1 One Buffer, One Writer (`laws.rest_shape.RestShape` + `BoopMotor`)

By orchestrator decision (board issue 17, `docs/LAWS.md` §6–7):
- **`training/plan_b/`** is the ONE home of the 14-group muscle map (`MuscleMap`), the active-strain law (`BoopMotor.compute_dm_inv`), and the C14 passivity governor (`BoopMotor.step_governed`).
- **`laws/rest_shape.py::RestShape`** is the ONE writer of the solver's `_dm_inv` and `_volume` buffers. `BoopMotor` exposes **no** direct buffer-write path (no `write_dm_inv_inplace`, no `target_dm_inv` argument).
- Composition order (`docs/LAWS.md` eq. 1): `Dm = g^(1/3) S F_a Dm0`, so `Dm^-1 = (Dm0^-1 F_a^-1) S^-1 g^(-1/3)` and `volume = volume0 * g`.

Verified on a dented Boop (held at 75% height, 30 plastic writes, `trunk_back_l/r` to full, budget `1 W * 1/60 s = 0.016667 J`, `training/plan_b/tests/test_motor.py`):
- **Dents kept to round-off:** dent energy `20.314720 J -> 20.314720 J` (`rel_err = 0.000e+00`, `max |dS| = 0.0`), `RestShape.dm_inv` bit-exact after relaxation back to `a = 0`.
- **Certified work == real energy change:** `step_scale = 0.1022`, `certified = 0.016662 J`, `true_dE = 0.016662 J`, `|certified - true| = 0.000e+00 J` in float64 (`5.64e-7 J` on a float32 solver buffer with float64 `RestShape` state).
- **Stunned (`P_max = 0 W`) on dented Boop:** `0.000000 J` certified and `0.000000 J` real energy change at upright pose (`step_scale = 0.0`); `0.0 J` positive work injected at held squashed pose (`-3.79e-6 J <= 0.0 J` passive release) and across 10 random commands.

### 6.2 Precision of Motor State & What It Means for the GPU Write

Why plastic state and motor state have different numerical properties (measured on CPU):

| Quantity | Accumulation Behavior | Measured Precision | Requirement |
|---|---|---|---|
| **Plastic state `S`** (`RestShape.plastic`) | **Iterative & multiplicative** (`S_{k+1} = sqrt(S_k P_k^2 S_k)`): float32 rounding compounds every write | 60 writes in float32: `|det S - 1| = 1.7e-5`, vol drift `2.5e-6`; in float64: `6.2e-14`, `8.3e-10` (`docs/LAWS.md` §6) | **Must be `float64`** (`state_dtype=torch.float64`). |
| **Motor state `current_activation` & `F_a^-1(a)`** (`BoopMotor`) | **Memoryless in `Dm`:** only 14 scalar activations are stored; `F_a^-1(a)` is recomputed fresh from immutable `Dm0^-1` on every frame (zero multi-frame drift) | 600 random writes in float32: `max |det - 1| = 7.53e-7`, return-to-zero diff **`0.00e+00`**; in float64: `1.33e-15`, return-to-zero diff **`0.00e+00`** | **14 activations may be `float32` or `float64`**; compute `Dm0^-1 F_a^-1` in `RestShape`'s **`float64`** state dtype so composition with `S^-1` avoids double rounding. |
| **Single GPU cast `float64 -> float32`** (`RestShape.write()`) | One cast per frame into `TetEnergy._dm_inv` (`float32`) and `_volume` (`float32`) in place | Dented Boop (`E ~ 0.06 J`): `|true_f32_buf - cert_f64| = 5.64e-7 J` (0.003% of 0.0167 J budget). High-strain Dough 70% squash (`142.89 J`): `|E_f32 - E_f64| = 5.23e-6 J` to `1.44e-5 J` | **Negligible** for normal budgets; for GPU governor energy evals, **accumulate per-tet energies in `float64`** (`double` reduction) so atomic summation noise cannot spoof `P_max = 0` stun checks. |

**GPU memory & compute footprint of `float64` rest-shape state (12,660 tets):** `dm_inv0`, `plastic`, and `muscle` are `3 * 12,660 * 9 * 8 B = 2.73 MB` VRAM (0.017% of a 16 GB GPU). Composing and casting once per 60 Hz frame is memory-bandwidth bound (~`4 us` [est] at 736 GB/s; FP64 compute for 1.3 MFLOPs is `< 2 us` [est] even at 1/64 FP64 rate).

### 6.3 Graph-Safe GPU Integration Sequence (Zero Recapture, Zero Vendor Kernel Changes)

1. **Initialization (once at `Sim` startup):**
   - Load `training/plan_b/boop_muscles.npz` via `load_muscle_map()` and permute per-tet arrays into solver Morton order (`tet_order`, `docs/LAWS.md` §1 & §7).
   - Wrap the solver's live buffers in `rest = RestShape(sim.solver.energy._dm_inv, sim.solver.energy._volume, state_dtype=torch.float64)`.
   - Instantiate `motor = BoopMotor.from_rest_shape(muscle_map_solver, rest, max_contraction=0.30, power_budget_w=P_max)`.
2. **Per rendered 60 Hz frame (BEFORE replaying the 5-substep `IterationGraph`):**
   - Compute proposed activation `a_target` (`(14,)`, from `AdjointReflexController` or trained `BoopMotorPolicy`).
   - Set `power_budget_w = 0.0` whenever stunned (`stun > 0.85`), else scale `P_max * alive_gain`.
   - Call `motor.step_rest_shape(a_target, x_current, warp_scratch_energy_fn, dt_frame, power_budget_w=p_budget, e_before=e_last_frame)` (where `warp_scratch_energy_fn(x, dm_composed, vol_composed)` evaluates `TetEnergy` on **scratch** buffers with a `float64` sum — never mutating live `_dm_inv` during bisection; once `RestShape.drive` accepts a custom `energy_fn` per board issue 18, `rest.drive` can be used directly too).
   - `RestShape.write()` writes `sim.solver.energy._dm_inv` and `_volume` in place once, preserving `data_ptr()` so the captured CUDA graph replays untouched.
   - **Tearing (M2) compatibility:** detached pieces keep exact internal-force conservation (`net F = 0, net tau = 0`); zeroing or masking detached limbs is a pure mask on the 14-float vector.

### 6.4 Proposed "Muscle Gate" (Modelled on §7 Spring Gate)

Before shipping muscles in the real-time GPU build (or replacing external stand springs), every preset (`Jelly`, `Gummy`, `Rubber`, `Dough`) must pass all 7 clauses of the **Muscle Gate** on `physics/bench.py` (T1 drop/stand with **no stand springs**):

| # | Clause | Pass Threshold |
|---:|---|---|
| 1 | **Zero External Force / Torque Invariant** | On nonlinear `TetEnergy` at rest, deformed, and dented states, `||sum f|| / sum ||f|| < 1e-6` (fp32) / `< 1e-14` (fp64), same for net torque. |
| 2 | **Passivity Governor Invariant** | Across 3 s of random step commands and `P_max = 0` stunned windows, `dW <= P_max * dt + 1e-6 J` on every single frame (zero breaches). |
| 3 | **Rest-Shape Coexistence (Dents + Muscles)** | With plastic flow ON (`G11`), muscle writes through `RestShape` leave plastic stretch `S` untouched (`max |dS| == 0`), preserve `data_ptr()`, match `|certified_work - true_dE| <= 1e-5 J` (fp32 buffer) / `1e-12 J` (fp64), and inject `0.0 J` positive work when `P_max = 0`. |
| 4 | **Sustained Full-Activation Stability (3 s hold)** | Hold full agonist + antagonist co-contraction (`a = 1.0`, `lambda = 0.70`) for 3 s: resting KE non-increasing over the last 2 s, zero inverted tets (`min det > 0`), `I_self = 0`, `depth < 5 mm`. |
| 5 | **Solver Convergence Under Contraction** | Against original released `K_ref` reference with the same composed `Dm_inv`, one-frame RMS error `<= 3.0 mm` at shipping `K` (verifies contracted tets do not trip Fact 11 global step-scale collapse). |
| 6 | **Dynamic Step-Wave Safety** | 2 Hz alternating front/back wave at `P_max = 50 W` for 3 s: no step-scale divergence (`physics/bench.py` rule), `I_self = 0`, `depth < 5 mm`. |
| 7 | **Frame Budget** | `sim_p99 <= 12.0 ms` (M1–M4 budget) including `RestShape` float64->float32 in-place write + governor energy eval (`<= 0.15 ms` [est] added overhead). |

---

## 7. Learned Policy Training Ladder (Coarse-to-Fine on One 16 GB GPU)

All runtime and training hours below are **[est]** for one 16 GB GPU (matching `docs/AGENTS.md` shared-GPU rules and `GoodNeighborWatchdog`).

| Stage | Environment & Mesh | Algorithm & Policy | Samples / Steps | Est. VRAM | Est. Time (16 GB) | Exit Gate |
|---|---|---|---|---:|---:|---|
| **Stage 0** | Coarse **Boop-300** (~300 verts, same 7 `tet_part`s & 14 muscle groups), batched `B = 64` | C15 `AdjointReflexController` rollouts + CMA-ES motion library (6 skills: stand, pointer-cower, brace, righting from back/front/side, hop) | ~2.4M frames (6 x 400k) | ~2.5 GB [est] | **0.5–1.0 h** [est] | 80% skill completion on Boop-300; zero governor breaches |
| **Stage 1** | Offline Stage-0 trajectories | Behaviour Cloning warm start for `BoopMotorPolicy` (3-layer 128-MLP + 64-GRU, ~85k params, 96-D tear-proof part-frame obs -> 14-D residual over C15 reflex) | 50k supervised steps | ~1.0 GB [est] | **5–10 min** [est] | Matches Stage-0 reflex & library MSE `< 0.02` |
| **Stage 2** | **Boop-300** batched `B = 64` (requires C5 per-piece step scale or multi-graph batching) | PPO + optional Reduced-Adjoint SHAC with **passivity governor (`RestShape`) + C16 energy audit** (`dE - W_muscles - W_grav <= eps`), randomized `K in {K_base, K_base+4}`, randomized `E in [25, 400] kPa` | 30M–50M frames | ~4.5 GB [est] | **2.5–4.0 h** [est] | `>= 90%` balance/cower/get-up on Boop-300; zero energy-audit exploits |
| **Stage 3** | Full **Boop-3004** (`assets/boop/boop.npz`), batched `B = 16–24` (using Plan A fast checkpoint at `K = 8–10`) | PPO fine-tune transferring mesh-invariant part-frame policy; periodic `K_ref` evaluation | 8M–12M frames | ~5.0–7.0 GB [est] | **3.0–5.0 h** [est] | **Muscle Gate** pass + `K_ref` success within 10% of training `K` + brace peak head accel `-20%` vs limp |
| **Stage 4** *(M2+)* | Full Boop-3004 with random pre-torn limbs (C17) & active adhesion props (C18) | PPO curriculum with intact-part connectivity mask (7-D) | +5M–8M frames | ~6.0–8.0 GB [est] | **+2.5–4.0 h** [est] | Amputee upright within 3.5 s; severed limb zero-external-force twitch |

**Total Stage 0 -> Stage 3 (full active soft ragdoll on real Boop):** **~6–10 hours [est]** on a single 16 GB GPU (fits comfortably in one overnight window under `training.night` with atomic checkpoint/resume and automatic game-yield).
