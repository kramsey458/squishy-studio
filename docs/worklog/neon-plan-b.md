# Neon Plan B Work Log (`training/plan_b/`)

Owner: `neon-training` (Head of Training). All paths are repository-relative; private experiment JSONs live under `.local/training/plan_b/`. All runs used single-threaded CPU only (`CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`, `torch.set_num_threads(1)`) while `runs/BENCH_ACTIVE` / GPU benchmark window held this PC.

## Summary (2026-12-06)

Built and verified the complete CPU nonlinear foundation for Plan B (Boop as an active volumetric soft ragdoll with zero joints, zero motors, and zero external stand springs) entirely inside `training/plan_b/` without modifying any file outside `training/plan_b/`, `.local/training/plan_b/`, and this work log.

### Files Created
- `training/plan_b/__init__.py`
- `training/plan_b/muscle_map.py` + generated deterministic `training/plan_b/boop_muscles.npz` (43,786 bytes)
- `training/plan_b/energy.py` (`BoopNonlinearEnergy` matching `nedo/energy/tet.py` + SciPy float64 `L-BFGS-B` equilibrium solver)
- `training/plan_b/motor.py` (`BoopMotor`: exact volume-preserving active-strain `Dm_inv` updates, zero-exact identity at `a = 0`, graph-safe `write_dm_inv_inplace`, and C14 passivity governor with certified bisection)
- `training/plan_b/experiments.py` (nonlinear quasi-static preset suite `Q0–Q3`)
- `training/plan_b/reflex.py` (`AdjointReflexController`: C15 co-rotated 48-mode + floor-contact Hessian implicit adjoint with PyTorch autograd through `BoopMotor`, plus `step_damped_dynamics`)
- `training/plan_b/reflex_demo.py` (`R1–R4` damped-dynamics CPU rollouts)
- `training/plan_b/tests/test_motor.py`, `training/plan_b/tests/test_reflex.py`, `training/plan_b/tests/__init__.py`
- `training/plan_b/README.md` (GPU handover for `fable`, proposed Muscle Gate, and 16 GB coarse-to-fine training ladder)
- Private outputs: `.local/training/plan_b/quasistatic_results.json`, `.local/training/plan_b/reflex_results.json`

## Key Measured Results (CPU, float64, Single-Threaded)

1. **Muscle Map (`boop_muscles.npz`, 43.8 KB, 14 disjoint groups, 8,709 active tets + 3,951 passive skull tets = 12,660 tets, 5.763 L):**
   - Body-plan axes only (avoiding P4's sideways PCA failure). Medial trunk (`|x| <= 35 mm`) and neck (`y <= 0.290 m`) use pure `+Y` spine fibres; lateral flanks (`|x| > 35 mm`) use `42 deg` crisscross helical obliques so symmetric firing cancels twist while diagonal firing turns the shoulders.
   - Left/right symmetry balanced cleanly (including deterministic tie-breaking on exact `x = 0` BCC midline tets).

2. **`BoopMotor` & Governor Tests (`pytest training/plan_b/tests -v`: 9 passed, 0 failed in 15.5 s):**
   - Zero activation: bit-exact `torch.equal(compute_dm_inv(0), rest_dm_inv)` and zero energy/force at rest.
   - Volume preservation: `max |det(F_act_inv) - 1| < 1e-14` and `max |det(Dm_eff)/det(Dm_rest) - 1| < 1e-13` across all 12,660 tets.
   - Zero external force & torque on nonlinear Stable Neo-Hookean energy (both rest and strongly twisted/rotated/bent states): `|net_F| / sum|f| < 1e-14`, `|net_tau| / scale < 1e-14`.
   - Passivity governor: fast path takes 1 energy eval when `e_before` is supplied; large commands bisect strictly under budget (`0.95x–1.00x W_budget`); stunned `P_max = 0 W` allows relaxation (`dW < 0`) while blocking every positive energy injection (`dW <= 0` over 20 random steps).
   - Graph-safe in-place write preserves `target_dm_inv.data_ptr()`.

3. **Nonlinear Quasi-Static Experiments (`experiments.py`, cubic penalty floor `r_body=2 mm, k_body=10,000 N/m`, smooth Coulomb friction `mu=0.6`):**
   - **Q0 Free-body nonlinear vs P4 linear (41.9 deg):** exact P4 torso-back region bends **32.17 deg** (76.2 mm head disp, `min det = 0.858`), confirming Opus's prediction that finite-strain nonlinearity reduces the bend. Full Plan B back chain bends **44.59 deg** (125.3 mm, `min det = 0.862`); diagonal flank obliques drive **+10.67 deg** shoulder yaw (`min det = 0.865`).
   - **Big-Head Seesaw Finding:** Head mass is `2.19 kg` (38% of Boop) vs pelvis+legs `1.38 kg` (24%). Lying flat on a free floor and firing back muscles lifts the lighter feet `+9.8 / +37.2 / +49.6 / +54.5 mm` across Jelly/Gummy/Rubber/Dough while the head rises only `+0.8–1.7 mm`.
   - **Presets (`Jelly / Gummy / Rubber / Dough`):**
     - **Jelly (25 kPa):** anchored prone head rise `+3.0 mm (3.7 deg)`, holdable lean `3.9 deg`, static torque `0.40x @ 30 deg / 0.20x @ 90 deg` -> needs dynamic swing (or interior core stiffening).
     - **Gummy (80 kPa):** anchored prone head rise `+3.2 mm (3.5 deg)`, holdable lean `17.2 deg` (active `+3.4 deg` vs passive `+67.3 deg` collapse at `30 deg`!), free-floor lean `25 deg`, static torque `1.28x / 0.64x` -> holds upright leans statically, needs swing/arm push to sit up from flat.
     - **Rubber (200 kPa):** anchored prone head rise `+14.2 mm (6.6 deg)`, holdable lean `51.0 deg` (active `-2.2 deg` vs passive `+36.5 deg` at `30 deg`), static torque `3.20x / 1.60x` -> strong static balance; small swing/arm push clears the 44.6 deg single-stroke curvature limit.
     - **Dough (400 kPa):** anchored prone head rise `+75.8 mm (23.7 deg)`, supine `+65.8 mm (26.2 deg)`, holdable lean `90.0 deg`, static torque `6.40x / 3.20x` -> static torque sit-up / cantilever capable.

4. **Zero-Training Autograd Reflexes (`reflex.py`, `reflex_demo.py`, `Rubber 200 kPa`, `dt = 1/30 s`, `P_max = 60 W`):**
   - Co-rotated 48-mode + floor-contact Hessian adjoint matches exact full-mesh nonlinear finite differences at rest (`cos_sim > 0.95` across trunk & leg groups, ~15 ms/frame on 1 CPU thread).
   - **R1 (16 deg forward slump):** active holds head at `238.0 mm` vs limp `146.6 mm` (`+91.4 mm`), COM-over-feet error `129.9 mm` vs `184.0 mm` (`-29.4%`).
   - **R2 (+0.32 m/s forward shove):** active holds head at `287.4 mm` vs limp `272.0 mm`, COM-over-feet error `57.1 mm` vs `93.0 mm` (`-38.6%`).
   - **R3 (threat brace):** autograd selects CW obliques (`1.0`) over CCW (`0.0`), turns left shoulder toward threat (`+0.88 deg` in 0.33 s free floor), raises arms (`173.0 mm` vs `158.9 mm`).
   - **R4 (stunned `P_max = 0 W`):** governor blocks `12/12` frames, `0.0 J` injected, `0.00e+00 J` violation.

## Design Iterations & Lessons Learned
- **Float32 L-BFGS stalling:** PyTorch L-BFGS in `float32` stalled around `grad_norm ~ 2–6` on 9,012 DOFs; switching `solve_quasistatic` to SciPy `L-BFGS-B` in `float64` with exact analytical gradients converged cleanly to `grad_norm ~ 0.01–0.05` with zero inverted tets.
- **PyTorch `clamp` boundary zero-gradient:** `torch.clamp(0.0, 0.0, 1.0)` zeroes derivatives at `a = 0.0`, freezing reflex startup; fixed with straight-through boundary preservation `a + (clamped - a).detach()` in `BoopMotor._prepare_activation`.
- **Midline vs flank obliques:** Tilting outer torso fibres across the back midline reintroduced P4's sideways-back Poisson penalty (`full_back_chain` dropped `38 -> 17 deg`); restricting helical obliques to lateral flanks (`|x| > 35 mm`) restored **44.59 deg** back arch while keeping **+10.67 deg** free-body yaw.
- **Reward-hacking via volumetric bulging:** Measuring guard-arm height against world `head_y` or `torso_y` caused autograd to shrink the neck/trunk; detaching the shoulder reference (`hl_y - sl[1].detach()`) isolated pure upward hand lift.

## What Could Not Be Verified on CPU
- Live GPU CUDA-graph replay with in-place `TetEnergy._dm_inv` writes (`third_party/nedo/nedo/energy/tet.py`).
- NeDO `K = 10` learned-optimizer convergence under full muscle contraction (Muscle Gate Clause 4 / Fact 11 global step-scale check).
- Real 300 Hz / 5-substep dynamics with DAT self-collision truncation (`I_self = 0`, `depth < 5 mm`, `sim_p99 <= 12 ms`).
- Dynamic multi-stroke swing sit-ups and Stage 0–3 RL policy training on a 16 GB GPU.

## Next Step
Hand `training/plan_b/README.md` to `fable` to wire `RestShape` + `BoopMotor.step_rest_shape` into M1 `GameEnergy` and run the first GPU **Muscle Gate** check (open-loop sine, dented coexistence, and T1 without stand springs), then launch Stage 0 (Boop-300 CMA-ES + C15 reflex demonstrations) once GPU time is free.

---

## Update 2 (2026-12-06 — Board Issue 17: One Rest-Shape Writer, 1.4 deg Audit, Precision & Pointer-Fear Reflex)

### Changes Made (All in `training/plan_b/` + this worklog; `laws/`, `physics/`, `server/`, `client/`, `third_party/` untouched)
- **`training/plan_b/motor.py`:** Removed all direct `_dm_inv` write paths (`write_dm_inv_inplace` removed; `target_dm_inv` removed from `step_governed`). Added `BoopMotor.from_rest_shape`, `compose_with_rest_shape`, `apply_to_rest_shape`, and `step_rest_shape` so every buffer write goes exclusively through `laws.rest_shape.RestShape.set_muscle_part` -> `RestShape.write()` in `docs/LAWS.md` order `Dm^-1 = (Dm0^-1 F_a^-1) S^-1 g^(-1/3)`. Kept bit-exact identity at `a = 0` (`max_diff = 0.0` in both float64 and float32), in-place `data_ptr()` preservation, and certified governor bisection.
- **`training/plan_b/energy.py`:** Added optional `tet_volume` parameter to `elastic_energy` and `elastic_energy_and_grad` so `RestShape` composed `(dm_inv, volume)` pairs evaluate directly (including growth `g != 1`).
- **`training/plan_b/reflex.py`:** Added optional `rest_shape` binding to `AdjointReflexController` (differentiating through `compose_with_rest_shape` and committing through `step_rest_shape`) and added `goal_pointer_cower`.
- **`training/plan_b/reflex_cower.py`:** Built standalone 3-phase CPU experiment for Reflex #1 (Pointer Fear / Cower + `3.10 N*s` slap stun + plastic denting + post-stun dented re-cower through `RestShape`).
- **`training/plan_b/tests/test_motor.py` & `test_reflex.py`:** Updated buffer-address test to assert no direct-write path remains on `BoopMotor` and added 4 new tests (dents kept through contraction/relaxation, certified work == true energy change on dented Boop, stunned `P_max = 0` injects `0.0 J` positive work on dented Boop, and pointer-cower reflex on a dented Boop).
- **`training/plan_b/README.md`:** Updated physics handover contract & 7-clause Muscle Gate, added exact 5-step decomposition of `45.97 vs 44.59 deg`, float64/float32 precision analysis for GPU writes, and 1-page design of the 3 first-minute alive reflexes with measured CPU results.

### Measured Results (CPU, Single-Threaded, float64 unless noted)
1. **Dented Boop Coexistence (`training/plan_b/tests/test_motor.py`, 75% height, 30 plastic writes, `1 W * 1/60 s = 0.016667 J` budget):**
   - Dents preserved through contraction + relaxation: **`20.314720 J -> 20.314720 J`** (`rel_err = 0.000e+00`, `max |dS| = 0.0`, bit-exact `torch.equal` on `rest.dm_inv`).
   - Certified work vs true solver-buffer energy change: **`step_scale = 0.1022`**, **`certified = 0.016662 J`**, **`true_dE = 0.016662 J`**, **`|cert - true| = 0.000e+00 J`** (float64) / **`5.64e-07 J`** (`float64` state -> `float32` solver buffer).
   - Stunned (`P_max = 0 W`) on dented Boop: **`0.000000 J`** certified and **`0.000000 J`** real change at upright pose (`step_scale = 0.0`); **`0.0 J`** positive work injected at held squashed pose (`-3.79e-6 J <= 0.0 J` passive release along residual compression) and across 10 random commands.
2. **Exact Decomposition of `45.97 deg` (kit) vs `44.59 deg` (Plan B `experiments.py`), net `-1.38 deg`:**
   - Start (kit: Linear FEM, free, 2 groups `trunk_back_l/r`, `_small_rotation`): `45.97 deg`
   - Energy model (Linear -> Nonlinear SNH, free, 2 groups, `_small_rotation`): `-9.93 deg` (`36.04 deg`)
   - Angle metric (`_small_rotation` -> mass-weighted SO(3) Kabsch; 4-vert head mask/weight is `+0.01 deg`): `+2.77 deg` (`38.81 deg`)
   - Boundary condition (free -> 140 pinned foot verts): `-0.74 deg` (`38.07 deg`)
   - Active muscle groups (2 trunk groups -> `+neck_back` 3-group chain): `+5.31 deg` (`43.38 deg`)
   - Solver convergence (`ftol=1e-15`, `|g|=1.8e-5` vs `experiments.py` `ftol=1e-12`, `|g|=6.2e-2`): `+1.21 deg` (`44.59 deg`)
   - Mesh order: `0.00 deg` (both use original `assets/boop/boop.npz` order).
3. **Motor Precision & GPU Write:**
   - 600 random muscle writes (memoryless `F_a^-1(a)`): `float32` motor gives `max |det - 1| = 7.53e-7`, return-to-zero diff `0.00e+00`; `float64` motor gives `1.33e-15`, return-to-zero diff `0.00e+00`.
   - Keeping `RestShape` state (`dm_inv0`, `S`, `g`, `muscle`, ~2.73 MB) in `float64` and casting once into the `float32` GPU solver buffer yields `5.64e-7 J` quantization error on the dented Boop and `5.23e-6` to `1.44e-5 J` at `142.89 J` (Dough 70% squash); GPU governor reductions should sum tet energies in `float64`.
4. **Reflex #1 CPU Experiment (`python -m training.plan_b.reflex_cower --preset rubber`, 22.2 s, `P_max = 45 W`):**
   - Phase 1 (looming pointer): **`+17.6 mm`** head evasion vs limp, **`+19.1 mm`** head duck, **`+20.5 mm`** left guard hand rise (`neck_front/back 1.0`, `trunk_back_r 0.99`, `arm_r/l_upper 1.0/0.73`), `7.814 J` work.
   - Phase 2 (`3.10 N*s` slap -> `P_max = 0 W` stun + `plastic_flow`): **`0.00e+00 J`** positive work injected; **`3.2009 J`** plastic dent formed.
   - Phase 3 (dented re-cower from opposite side): **`+8.7 mm`** evasion, **`+8.5 mm`** right guard hand rise, dent preserved **`3.2009 -> 3.2009 J`** (`max |dS| = 0.0`), **`max |cert - true| = 0.00e+00 J`**, `min_det = 0.7963`.

### Board Follow-Up Opened for `opus`
Opened **board issue 18** to `opus` requesting: (1) update `tests/laws/test_rest_shape.py::test_the_motor_alone_erases_dents_and_misses_their_work` (lines 399, 408) which invokes the now-removed `target_dm_inv=buffer` direct-write bug on `BoopMotor.step_governed`, and (2) add optional `energy_fn` support to `RestShape.drive` for GPU Warp scratch-buffer energy evaluators (matching `docs/LAWS.md` §7 line 445).

### Still Not Verified on GPU
Live CUDA-graph replay with `RestShape` float64->float32 in-place `_dm_inv` writes, Warp `TetEnergy.evaluate` scratch-buffer governor timing, NeDO `K = 10` convergence under composed muscle + plastic rest shapes, DAT self-collision (`I_self = 0`, `depth < 5 mm`), and 60 Hz / 300 Hz reflex dynamics.
