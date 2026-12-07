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
Hand `training/plan_b/README.md` to `fable` (open a board issue if needed) to wire `BoopMotor.write_dm_inv_inplace` + governor into M1 `GameEnergy` and run the first GPU **Muscle Gate** check (open-loop sine + T1 without stand springs), then launch Stage 0 (Boop-300 CMA-ES + C15 reflex demonstrations) once GPU time is free.
