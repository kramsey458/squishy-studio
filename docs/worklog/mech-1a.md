# Worklog: Range Mechanics Step 1a (`mech-1a`)

Date: 2026-12-07 (repaired 2026-12-08 after independent check)
Base commits: `d35d425` -> merged `main` (`c8ba077`) via `ce42f7e`

## Scope and Post-Check Repairs

Repaired the measured physics faults on the six-stage Range without adding the Step 1b/2 flight model, Brick Viaduct, tearing, or camera changes, and addressed all nine findings from the independent check:

1. **Pyodide `JsNull` crash on leaving Range (repaired)**: `client/src/preview_worker.js` (`tickOnce`) now passes `undefined, undefined` (Python `None`) instead of `null, null` (`pyodide.ffi.JsNull`), and both `server/web_entry.py` (`WebSession.tick`) and `server/core.py` (`ServerCore.step_tick_bundle`) defensively coerce non-numeric `wall_dt`/`max_substeps` (including `JsNull` and `bool`) to `None`. Added `tests/server/test_web_entry.py::test_jsnull_tick_across_range_exit_and_reset`.
2. **Local-only stuck-tet recovery (repaired)**: Removed whole-body Kabsch unfolding (`inv_fold_s`) and all velocity/wave wipes from `ToyBackend._heal_stuck_tets`. Recovery now uses local 1-ring Kabsch only (`HEAL_AFTER_S = 0.70`, `HEAL_RATE = 0.25`, `HEAL_MAX_STEP_M = 0.012` per `0.10 s` check, strict continuous stuck timer `stuck[~inv] = 0.0`, zero edits to `body.vel` or `body.wave_vel`, Range-safe `contact_box` clip, and skips whenever grabbed, pinned, curled `> 0.25`, or tucked `> 0.25`). Kept wide bone angle cones (`_BONE_CONE_DEG`, skipped during active Range piston).
3. **Range determinism across `Again` and waits (repaired)**: `RangeWorld._fresh_body` now resets `tb._tet_stuck.pop(0, None)` and `tb._heal_clock = 0.0` so no stuck-tet timer or heal-clock phase leaks across `Again`, KO, mid-flight aborts, or variable pre-launch waits. Added `tests/server/test_range.py::test_launch_bit_equal_across_again_and_waits`.
4. **Rest velocity deadband (repaired)**: Tightened `ToyBackend._step_soft_body` deadband (`REST_DEADBAND_SPEED = 0.012 m/s`, `core_speed < 0.005 m/s` in Play Room; `0.030 / 0.008 m/s` in Range idle; `err_max < 0.012`, `REST_DEADBAND_HOLD_S = 0.35 s`, `REST_WAKE_JUMP = 0.006 m/s`) with guards for recent external input (`< 0.35 s`), contact count changes (`> 8`), grabs, pins, emitters, and immediate wake-up whenever `vmax > sleep_vmax + REST_WAKE_JUMP`.
5. **Gameplay / hit forces / swept contacts (repaired)**: Removed the `rebound_d` position teleport from `ToyBackend._step_soft_body` room planes and `RangeWorld.object_contacts` (kept swept bouncer top-crossing detection clamping cleanly to `top` without double-counting impulse) and removed `step_pad` from room-plane `reach`. In `RangeWorld.substep_split`, restored `SPLIT_MAX = 8` during active piston launch (`_piston is not None`) and near thin rig pieces (`near_pieces`), capping only open floor/wall/bouncer flight at `SPLIT_FLOOR_MAX = 2` (plus the zero-contact fast path in `RangeWorld.contacts_end`).
6. **Slow machines & Pyodide pacing (repaired & documented)**: Range always runs fixed `5 x 1/300 s` physics on every machine so trajectories, forces, and knockouts never vary by device. `client/src/preview_worker.js` (`tickOnce`, `reportPerf`) now runs `updateAdaptTier(cost)` in Range too and reports honest `adapt_tier` and `effective_tick_hz` (no fake `adapt_tier = 0`), yielding `>= 1 ms` when overrunning so input messages are never starved. Reaching `<= 24 ms` at launch in Pyodide WASM (where 1 NumPy substep costs `~1.5–1.9 ms`, so `25–35` substeps at `split = 5–7` costs `~38–65 ms`) is not achievable by substeps alone without changing launch loads; it requires either dt-invariant launch strain/piston integration allowing `split <= 2` (Step 1b) or moving the hot substep kernel out of Pyodide NumPy into WASM/WebGPU.
7. **Play Room absurd-speed & peak inversions (repaired)**: Removing `rebound_d` and `step_pad` restored Play Room 40 m/s peak inverted cells to base and restored `measure_absurd.py --boop` to `140/140 passed` (Rubber ball wall 120 m/s `vol_back_s = 0.0 s`).
8. **Withdrawn prior "before" numbers**:
   - The earlier `86–104 ms` cold launch numbers came from un-warmed single-session runs under background load (warm baseline was `36.85 ms`, quiet arm64 cold max was `15.1 ms`, Pyodide was `37–73 ms`) and are withdrawn.
   - The earlier `835 / 298 / 394` staying inverted-cell counts came from a scratch harness that forced `phase = "flight"` with `run = None` (keeping `tuck = 1.0` permanently) and sampled at `1.5 s` mid-bounce rather than at rest. In realistic 40 m/s wall scenes (`m_wall.py`), base already ended at `0` (11/12) and `1` (`room/Dough`). Those numbers are withdrawn.
9. **Platform note (`range_proof.py`)**: On arm64 Mac, `S6` pull `0.75` lands slightly below the `1850 N` bricks threshold (`1667 N`, band `0.80–0.95 = 0.15 < 0.20`), whereas `main` (`c8ba077`) also fails `range_proof.py` on arm64 (`buy gaps: OVER 3`). Physics is intentionally not tuned for one architecture.

## Verification Results (arm64 lab `mech1a-fix2`, post-merge `c8ba077`)

| Check | Result |
| --- | --- |
| `m_jsnull.py` (`JsNull` across `range off` & `reset`) | Pass: both stay `phase = ready`, `can_tick = True` |
| `m_det.py` (`fresh`, `again`, `after_ko`, `after_other_stage`, `wait 0..301`, `worker_path`) | 100% `(True, 0.0)` bit-equal across S1, S3, S6 |
| `m_det2.py` (S4/S6 `tally` & mid-flight `Again`, `gap 0..30`) | 40/40 `bit_equal = True`, `com_diff_m = 0.0` |
| `m_grab.py` (4 grab poses x 4 materials) | 16/16 `heals_in_hold = 0`, `heal_max_move_mm = 0.0` |
| `m_wall.py` (40 m/s `room`, `range_plane`, `range_run` x 4 materials) | `heal_moves_over_20mm = 0/12` (max `12.0 mm`), `ke0 == ke1`, `ki0 == ki1`, `dv_max = 0.0`, `L` preserved to 4 digits; `inv_end = 0` on 11/12 (`1` on `room/Dough`, matching base); Play Room `inv_max`: Jelly `4606` (base `4632`), Gummy `3857` (`3827`), Rubber `4935` (`4937`), Dough `782` (`782`) |
| `m_cone.py` (16 violent limb/head throws) | All 16 match base `L_end` & `ke_end` within `~0.5%` |
| `m_room.py` (4 materials: idle, pokes, drop, drag, 24 whispers/nudges) | All 24 whispers/nudges within `0.0% to -2.0%` of base (Jelly `0.02`: `9.48 mm` vs `9.67` base); `drag_3cm` within `0.0% to -1.8%`; Jelly drop `turns = 74` (base `70`), `env_1-2 = 145.6`; `idle_room`: `0.011–0.151 mm` (`vmax = 0.0`); `idle_range`: Jelly `0.209`, Gummy `0.190`, Dough `0.202` (`vmax = 0.0`), Rubber `5.61 mm` (`vmax_max = 0.241` due to foot micro-bounce with `keep_air = 1`) |
| `a_gameplay.py` (S1–S6 bands, clears, full pulls, 4 materials) | S6 `0.90`: `glass = 668.6 N`, `timber = 1439.5 N`, `bricks = 1977.5 N`, `dist = 34.19 m` (base `34.19 m`); S6 Dough `1.00: clear` restored (`32.33 m`); S6 full pull `ko head/crush` matches `main` (`c8ba077`) |
| `m_launch.py warm 4` (arm64 native Python) | `0/36` launches over 24 ms (`S1: 5.87 ms`, `S2: 7.05 ms`, `S3: 8.93 ms`, `S3 full: 8.10 ms` vs `22.8 ms` base, `S4: 10.46 ms`, `S5: 13.33 ms`, `S6: 18.32–18.59 ms`) |
| `tests/server/measure_absurd.py --boop` (30–400 m/s, 4 materials) | `140/140 passed` (`0` tunnelling, `0` NaN, `0` rollbacks, `inverted_end = 0` on all 140; Rubber ball wall 120 m/s `vol_back_s = 0.0 s`) |
| `tests/server/range_proof.py` (arm64) | S1–S5 bands & aim ok, player 19 runs / 8.55 min, buy gaps/stuck/full-pull checks ok, S6 Dough `1.00:clear` ok; fails only S6 arm64 band (`0.80–0.95 = 0.15 < 0.20`, Point 9) |

## Changed Files and Functions

- `client/src/preview_worker.js`: `reportPerf`, `tickOnce`.
- `server/core.py`: `ServerCore.step_tick_bundle`.
- `server/web_entry.py`: `WebSession.range_active`, `WebSession.tick`.
- `server/range_world.py`: constants `SPLIT_MAX`, `SPLIT_FLOOR_MAX`; `RangeWorld.contacts_end`, `RangeWorld.object_contacts`, `RangeWorld.substep_split`, `RangeWorld._fresh_body`.
- `server/toy_backend.py`: constants `HEAL_AFTER_S`, `HEAL_RATE`, `HEAL_CHECK_S`, `HEAL_MAX_STEP_M`, `_BONE_CONE_DEG`, `_BONE_CONE_COS`, `_BONE_CONE_SIN`, `REST_DEADBAND_SPEED`, `REST_DEADBAND_HOLD_S`, `REST_WAKE_JUMP`; `_SoftBody` fields `rest_sleep_s`, `sleep_vmax`, `prev_contact_pairs`; `ToyBackend._heal_stuck_tets`, `ToyBackend._step_soft_body`.
- `tests/server/test_web_entry.py`: `test_jsnull_tick_across_range_exit_and_reset`.
- `tests/server/test_range.py`: `test_launch_bit_equal_across_again_and_waits`.

## Not Yet Proved (Pending PC Hold Lift)

- Real Pyodide WASM execution (`web_pyodide.mjs <tree> null` and `undef`) for `JsNull` and Pyodide tick timing.
- PC `pytest`, `node --test`, and PC `tests/server/range_proof.py` (deferred while PC game hold is active; arm64 verification completed above).
- `tests/physics/` and `training/` (require `torch`).
