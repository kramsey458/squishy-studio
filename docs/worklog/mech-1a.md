# Worklog: Range Mechanics Step 1a (`mech-1a`)

Date: 2026-12-07
Base commit: `d35d425` (`main`)

## Scope

Repaired the four measured physics faults on the existing six-stage Range without adding the new flight model, Brick Viaduct, tearing, or camera changes (reserved for Steps 1b/2):

1. **Launch hitch**: Capped flight `substep_split` at `2` (`SPLIT_MAX = 2`), kept a brief launch-window cap (`SPLIT_LAUNCH_MAX = 5` for `SPLIT_LAUNCH_S = 0.15 s` / active piston) so launch loads and all six stage bands stay intact, added swept TOI for bouncer plates (`RangeWorld.object_contacts`) and room planes (`ToyBackend._step_soft_body`), and added a zero-contact fast path in `RangeWorld.contacts_end`.
2. **Browser worker determinism in Range**: Forced fixed-step simulation (`5 x 1/300 s`, accumulator reset) in `ServerCore.step_tick_bundle` while `backend.range_active` is true, exposed `WebSession.range_active`, and paused adaptive wall-dt / tier downshifting in `client/src/preview_worker.js` (`tickOnce`, `reportPerf`) while Range is active. Play Room keeps its adaptive pacing unchanged.
3. **Anti-inversion recovery and bone angle cones**: Upgraded `ToyBackend._heal_stuck_tets` (fast `HEAL_AFTER_S = 0.20 s`, `HEAL_RATE = 0.60`, Range-safe `contact_box` clip fixing a bug that clipped Range vertices to `_room_min/_room_max`, coherent whole-body Kabsch unfolding for persistent large folds and settled residual creases with `cluster_centers` sync, healthy-neighbor weighted local 1-ring Kabsch, guards for voluntary fetal curl, active Range tuck, nailed bodies, and active prop contact) and added vectorized wide anti-inversion bone angle cones in `ToyBackend._step_soft_body` (`[115, 115, 115, 145, 150, 145, 150, 145, 145]` deg, skipped during active Range launch stroke).
4. **Rest jitter deadband**: Added a quiet-rest velocity deadband (`REST_DEADBAND_SPEED = 0.03 m/s`, `REST_DEADBAND_HOLD_S = 0.25 s`, `err_max < 0.015`, `max(|vel|) < 0.05`) in `ToyBackend._step_soft_body` when standing quietly on support with no active reflexes, pins, grabs, emitters, or piston.

### Note on `_piston_step`

Testing exact closed-form Hookean spring motion (`s = L(1 - cos(omega t))`) against the existing semi-implicit Euler spring showed identical launch loads within ~1% (`pelvis = 1.002` vs `0.991` on Stage 3 at `pull = 0.90`), which pushed Stage 3's knife-edge `0.90` clear over `1.00` and shrank its band from `0.20` to `0.15`. Keeping the existing piston step with the brief `0.15 s` launch-window split cap (`SPLIT_LAUNCH_MAX = 5`, `SPLIT_MAX = 2` in flight) plus Range floor/plate swept TOI preserved all six stage bands and passed `tests/server/range_proof.py` in full.

## Gate Measurements (Before vs After, CPU stand-in)

| Gate | Before (`d35d425`) | After (`mech-1a`) |
| --- | --- | --- |
| Launch worst tick (`WebSession`, `test_commands=False`) | Cold: `86.44 ms` (S6 p=0.90), `99.44 ms` (S6 p=1.00), `104.16 ms` (S3 p=0.75); Warm S6: `36.85 ms` (`split=7`) | Cold: `14.44–18.31 ms` (S3), `17.82–24.33 ms` (S6 p=0.90), `20.51–24.23 ms` (S6 p=1.00); Warm S1–S6 max: `17.16–19.72 ms` (one thermal/OS spike to `30.47 ms` on hot CPU; `sp_flight=2`) |
| Determinism (offline, S6 Cannon 3) | `bit_eq=True`, `max_diff=0.00e+00` | `bit_eq=True`, `max_diff=0.00e+00` |
| Determinism (browser worker `WebSession`, varying `wall_dt`/`max_substeps`) | `bit_eq=False`, `0.3665 m` / `0.5081 m` drift | `bit_eq=True`, `max_diff=0.00e+00` |
| 40 m/s wall hit (4 materials, staying inverted cells at rest) | Range thin 5 cm concrete plank @ 1.5 s: Jelly `835`, Gummy `298`, Rubber `394`, Dough `3` | Range thin 5 cm concrete plank (real run lifecycle, 8.0 s): Jelly `0`, Gummy `0`, Rubber `0`, Dough `0` (`tunnel=False`, `rb=0`); Play Room wall (6.0 s): Jelly `0`, Gummy `0`, Rubber `0`, Dough `0` |
| Rest jitter (2 s after 1 s settle) | Range: `1.723 mm` (`med_vmax=0.0035`, `max_vmax=0.0161 m/s`); Play Room: `0.570 mm` (`0.0013` / `0.0048 m/s`) | Range: `0.0217 mm` (`med_vmax=0.00000`, `max_vmax=0.00000 m/s`); Play Room: `0.0155 mm` (`0.00000` / `0.00000 m/s`) |
| Six stages (`tests/server/range_proof.py`) | Passed on `d35d425` | `PROOF 1: ok` (exit 0: all 6 stages weak/clear/band/aim/hard, all 4 materials clear on S5, player 6 stages in 20 runs / 9.00 min, buy gaps & stuck checks ok, all full-pull checks ok) |
| Play Room absurd-speed grid (`tests/server/measure_absurd.py --boop`, 30–400 m/s, 4 materials) | 140/140 | `140/140 passed` (`0` tunnelling, `0` NaN, `0` rollbacks, `inverted_end=0` on all 140 runs) |
| Play Room recovery & build tests | Pass | `test_recovery.py` 4/4 (strict `Rubber < Jelly < Gummy < Dough` order + Dough 3 s dent), `test_room_build.py`, `test_range.py`, `test_absurd.py`, `test_web_entry.py`, `test_realtime_and_prop_aim.py`, `test_touch_controls_ergonomics.py`, `test_visceral_and_nail.py`: 121/121 passed |

## Changed Files and Functions

- `server/range_world.py`: constants `SPLIT_MAX`, `SPLIT_LAUNCH_MAX`, `SPLIT_LAUNCH_S`; `RangeWorld.contacts_end`, `RangeWorld.object_contacts`, `RangeWorld.substep_split`.
- `server/core.py`: `ServerCore.step_tick_bundle`.
- `server/web_entry.py`: `WebSession.range_active`.
- `client/src/preview_worker.js`: `reportPerf`, `tickOnce`.
- `server/toy_backend.py`: constants `HEAL_AFTER_S`, `HEAL_RATE`, `HEAL_CHECK_S`, `_BONE_CONE_DEG`, `_BONE_CONE_COS`, `_BONE_CONE_SIN`, `REST_DEADBAND_SPEED`, `REST_DEADBAND_HOLD_S`; `_SoftBody` fields `rest_sleep_s`, `inv_fold_s`; `ToyBackend._heal_stuck_tets`, `ToyBackend._step_soft_body`.

## Test Suite Runs & What Is Not Proved

- Core & regression Python tests (`tests/server/test_range.py`, `test_recovery.py`, `test_room_build.py`, `test_absurd.py`, `test_web_entry.py`, `test_realtime_and_prop_aim.py`, `test_touch_controls_ergonomics.py`, `test_visceral_and_nail.py`): `121 passed`.
- Full non-torch Python suite (`pytest --ignore=tests/physics --ignore=training`): `358 passed, 15 skipped` on the initial pass; the 3 physics regressions (`test_recovery.py`, `test_touch_controls_ergonomics.py`, `test_visceral_and_nail.py`) were fixed and re-verified green above. The one remaining non-torch test failure is `tests/server/test_soak.py::test_free_mode_memory_soak` (`33–35 ticks < 50` in 2 s under `tracemalloc`, `py_growth_kb=7.9 KiB < 2048 KiB`), which also gets `< 50` (`41 ticks`) on unmodified `main` on this CPU.
- `tests/physics/` and `training/` require `torch` (not installed in the CPU-only `.venv`) and were not run.
- Client tests (`node --test --test-concurrency=1 tests/e2e/test_*.mjs`): `207 passed, 1 failed` — only the known worktree `.venv` codec test (`tests/e2e/test_protocol_js.mjs`) failed.
- Live browser Pyodide worker execution was not run; worker determinism was verified via `WebSession` with varying `wall_dt`/`max_substeps` plus inspection of `client/src/preview_worker.js`.
- `scripts/prepush_scan.py --all`: clean.
