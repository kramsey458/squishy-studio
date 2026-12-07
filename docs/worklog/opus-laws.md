# Work log: the law kit (`laws/`)

Agent: opus. Date: 2026-12-06. Task: turn the CPU prototypes of paper lab B into a tracked,
tested law kit for the physics engineer: `laws/`, `tests/laws/`, `docs/LAWS.md`.

All runs: CPU only, one thread (`OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`,
`MKL_NUM_THREADS=1`, `CUDA_VISIBLE_DEVICES=''`). No GPU. No change in `physics/`, `tools/`,
`third_party/`, `server/`, `client/` or `training/`. No code was copied from a paper's repository
or from the vendored solver. The vendored energy was written again from its equation
(`laws/neo_hookean.py`) and checked against the linear stiffness (tangent at rest, 3.8e-8).

## What was built

| File | Content |
|---|---|
| `laws/time_stepping.py` | BDF2, a two-step blend towards BE, SDIRK2, the event rule, the co-moving frame shift of the history; arrays in, arrays out, the solve is a function argument |
| `laws/ring_time.py` | the modal basis (cached under `.local/cache/laws/`), the step map of each scheme, the gain design, the online filter in plain PyTorch, the operation count |
| `laws/coarse_affine.py` | seven affine bodies (84 columns), restriction and prolongation (NumPy or PyTorch), the Galerkin matrix, co-rotation by one einsum, the coarse step with a solve or with a co-rotated inverse |
| `laws/part_volume.py` | seven part-volume terms: energy, exact gradient, Gauss-Newton blocks and diagonal, exact Hessian-vector product, the 7-part Newton step, the coarse term |
| `laws/rest_shape.py` | one rest-shape buffer and its one writer: plastic flow with a cap, healing, growth, float64 state, and the muscle part from plan B's motor (`drive`) |
| `laws/registry.py` | seven law records, each with a player-facing title and hint; every switch off by default |
| `laws/fem.py`, `laws/mat3.py`, `laws/neo_hookean.py` | helpers |
| `tests/laws/` | 60 tests (WSL with PyTorch: 60 pass; Windows `.venv` without PyTorch: 28 pass, 13 skip) |
| `docs/LAWS.md` | hooks, shapes, Warp or PyTorch, GPU item and what is not proven, for each law |

## Numbers against the prototypes

Every prototype number was reproduced by the law's own code:

| Law | Prototype | Kit |
|---|---|---|
| ring time, BDF2 1/300 s (s) | 2.04, 1.00, 0.62, 0.21 | 2.040, 1.000, 0.617, 0.213 |
| coarse space, stand-in iterations (none, start, every 5) | Gummy 28, 17, 16; Rubber 82, 41, 34; Dough 141, 84, 51 | the same |
| part volume, p04b squash | -0.441%, -0.070%, -0.031%, -0.032% | the same; top frequency 974 and 975 Hz |
| plastic block p13 | held energy falls, height kept | 2.2282 to 0.1013 J, height 74.6%, drift 1.1e-15 |
| muscle bend (lab's own back muscle) | 41.85 degrees about -x | 41.85 degrees (before the move to plan B's map) |

## Findings that were not in the prototypes

1. **The ring-time filter must run after each step.** Once a frame (5 steps at 1/300 s) leaves 8
   Dough modes unreachable (BDF2 and SDIRK2) and 2 Rubber modes (SDIRK2). After each step every
   mode of every preset reaches its target. The design now marks such modes `unreachable`.
2. **The part-volume coupling needs a remedy.** A step in the 7 part directions with the
   part-volume model alone overshoots 2.33 times and raises the energy (5.2546 to 5.4207 J,
   3% squash, Gummy). Remedies, measured: the exact 7-part Newton step (5.0428 J), the model
   direction with one exact step length (5.0467 J), or with the affine coarse space on, the
   part-volume coarse term in `A_c` (4.7928 J; frozen at the rest shape 4.7935 J). Without the
   term the affine step raises the energy to 8.4740 J. 87% of the part gradient sits on surface
   vertices, where the elastic stiffness is high: that is why the model step overshoots.
3. **The coarse inverse co-rotates.** T is orthogonal, so `A_c(R)^-1 = T^T A_c,rest^-1 T` (to
   8.9e-16). The GPU needs no factorization and no host sync.
4. **Float32 plastic state drifts.** 60 plastic writes into a float32 buffer: float32 state gives
   rest-volume drift 2.5e-6 and |det S - 1| 1.7e-5. Float64 state gives 8.3e-10 and 6.2e-14.
5. **The cheap coarse model works with one exact step length.** A diagonal coarse model plus one
   Hessian-vector product gives 16, 33, 50 stand-in iterations against 16, 34, 51.

## Plan B's muscles (orchestrator's message during the task)

Plan B (`training/plan_b/`, commit 5646033) has its own muscle map and motor with a governor. On
the orchestrator's instruction the kit keeps no second map and no second governor:

- Removed from `laws/rest_shape.py`: the kit's own 14-group map (`boop_muscle_plan`,
  `body_plan_axes`), the active-stretch functions and the kit's governor.
- Homes: the map and the activation law and the governor in `training/plan_b/`; the one writer
  of the buffer in `laws/rest_shape.py` (`RestShape.drive` runs `BoopMotor.step_governed` with
  the energy of the whole rest shape).
- The two active-strain matrices are the same: `dd/lambda + sqrt(lambda)(I - dd)` and the order
  `Dm0^-1 F_a^-1`. Plan B scales the activation (`lambda = 1 - 0.30 a`) and clamps lambda at 0.15.
- **Difference found, with numbers.** The motor's own write is `Dm0^-1 F_a^-1` alone. With dents
  in the buffer (Boop held at 75% height, 30 plastic writes, back trunk groups to full, budget
  0.0167 J): the motor alone certifies -0.0365 J of work, but the solver's energy rises by
  +18.7694 J, because the write erases the dents (20.315 J of dent energy at the start shape go to
  5.1e-15 J). Through `RestShape.drive`: step 0.102, certified and true work both +0.0167 J, dents
  kept. Plan B alone is correct when no other law writes the buffer.
- Cross-checks of plan B through the kit: the load at contraction 1e-4 equals the linear
  active-strain load to 1.0e-4; the back trunk groups bend the torso 45.97 degrees about -x on the
  linear model (plan B reports 44.6 degrees nonlinear); the governor on the driven block gives the
  same numbers as the kit's earlier governor (0.0167 J, 0.0073 J below the line).

## Failures on the way, and fixes

- First time-stepping orders were wrong (BE 0.83): the test model was too stiff for the step
  range. Softer springs fixed it. The integrators were not changed.
- Round-off bounds of 1e-12 were too tight for 3.1e-12 and 5.3e-12; now 1e-10, with the measured
  value printed.
- My first docstring said the part-volume model step overshoots "about 23%". Measured: 2.33 times,
  and the energy rises. The API and the docstring were changed.
- A governor test bound on momentum (1e-8) was below the L-BFGS tolerance (1.6e-7); it now checks
  momentum relative to the sum of m|v|.

## Not verified

- No GPU run, no run with the learned optimizer, no contact in any test.
- The coarse-space numbers use a damped-Jacobi stand-in, not NeDO.
- No GPU cost of any law was measured. The operation counts are counts, not times.
- The kit's lumped mass against the solver's `model.vertex_mass` was not compared (no GPU model
  was built). `docs/LAWS.md` asks for that check at start-up.
- The friction change for BDF2 (`current = r`, `epsilon = friction_eps * h`) is derived, not run.
