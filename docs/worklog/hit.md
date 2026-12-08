# Worklog: Range Hit, Pyodide Flight Speed, Stage 6 Window, Natural Tears & Follow-Up Findings (`hit`)

Branch: `hit` (merged `origin/main` `c1395f5`).
Real-GPU 1920×1080 proof pictures & MP4s: `tests/e2e/out/hit_proof/` (`ANGLE NVIDIA GeForce RTX 4080 SUPER Direct3D11`, 0 console/page errors).

---

## 1. Live-Play Finding #1 — Full-Speed Flight in Pyodide WASM (Highest Priority)

### Root Causes Found
1. **Phantom Z-wall substep splits in `server/range_world.py:substep_split`:** The room's Z depth is only `1.4 m` (`0.45 m` clearance on each side). Checking `lo[2] - room_min[2] < reach` using 3D `vmax` (`28 m/s` along `+X` → `reach = 0.98 m > 0.45 m`) caused **96.9% of Viaduct splits (1,006/1,038)** and **97.3% of Open Field splits (920/946)** to be phantom Z-wall splits in open sky (15–35 substeps/tick instead of 5).
   - **Fix:** Directional closing-velocity reach per plane (`vy_down`, `vx_left`, `vz_lo`, `vz_hi`), a 4-substep per-tick clear cache (`_split_clear_subs`), and a post-launch elastic ring-out guard (`time_s < 0.55` and `strain_energy > 8.0` on long/spread flights, `> 12.0` on tucked short stages) so launch decompression matches baseline while open-sky flight runs at pure 5 substeps/tick (zero integrator coarsening).
2. **Open-plane `np.nonzero` scans in `server/toy_backend.py:_step_soft_body`:** In Range mode, ceiling and right wall (`plane_id in (1, 3)`) are open, yet `_step_soft_body` scanned all 3,004 verts every substep only to discard the hits. Guarded with `if not range_on:`.
3. **Open-sky 3,004-vert scans & hot-loop allocations:** Moved O(1) spatial hash `_query()` before `dx/dy/step2/nonzero` in `server/room_build.py:collide_body`; added O(1) AABB cull for bouncers in `server/range_world.py:object_contacts`; guarded `vmax_now` behind `if touching_support:` in `toy_backend.py`; replaced `np.cross`/`np.einsum` in `air_forces`, `_exposed`, `_compute_dart`, `compute_glide_steer`, `flight_pose`, and `_step_soft_body` bones; vectorized `flight_pose` spread into one `(8,3) @ R1.T` matmul; switched `_exposed` / `_t0,_t1,_t2` to `int32` for WASM; preallocated `_goal_rhs_buf`, `_goal_buf`, `_tmp3_buf`.
4. **Smooth 2-tick pacing catch-up in `client/src/preview_worker.js`:** Only reset `nextDeadline = t1` when lag exceeds `2 * nextPeriod`, preventing single launch spikes from permanently slipping behind 60 Hz.

### Real Pyodide WASM Benchmark (`preview_before` → `preview_final`, 0 errors)
| Scenario | Metric | Before | After | Gain |
|---|---|---:|---:|---:|
| **Viaduct clear (`129.4 m`)** | `p50` tick ms | 8.9 ms | **6.4 ms** | 2.6× under 16.67 ms budget |
| | `mean` tick ms | 13.07 ms | **8.06 ms** | **1.62× faster** |
| | first-2s `mean` ms | 24.87 ms | **11.70 ms** | **2.13× faster** |
| | effective sim FPS | 50.3 fps | **57.9 fps** | `0.965×` realtime |
| **Open Field (14 s flight)** | `p50` tick ms | 10.1 ms | **6.0 ms** | 2.8× under 16.67 ms budget |
| | `p95` tick ms | 31.1 ms | **8.1 ms** | **3.84× faster** |
| | `mean` tick ms | 14.37 ms | **6.93 ms** | **2.07× faster** |
| | first-2s `mean` ms | 23.42 ms | **11.36 ms** | **2.06× faster** |
| | effective sim FPS | 48.8 fps | **58.5 fps** | `0.975×` realtime |
| **Short stages (Launch/Hit)** | `S1_door` mean / max | 11.71 / 33.2 ms | **8.95 / 17.9 ms** | max **-46%** |
| | `S4_brick_clear` p50 / max | 16.8 / 64.7 ms | **8.3 / 27.8 ms** | p50 **2.02×**, max **-57%** |
| | `S6_triple` p50 / max | 22.7 / 50.4 ms | **10.5 / 39.9 ms** | p50 **2.16×** |

---

## 2. Live-Play Finding #2 — Widened Stage 6 Window & Honest Card Advice

- **Root Cause:** On Stage 6 (`The Big Wall`), (a) the bounce pad (`15.5–18.5 m`) only caught `pull=0.55`, letting `0.60–0.75` fly past it onto flat floor, and `glass` at `10.0 m` grazed `arm_l` at `0.85` leaving only a `0.05` contiguous Gummy band and 0 Rubber clears; (b) when arriving without Spring Guards (`kneepads=1`), Boop tore his legs at `t=0.033 s`, bounced off locked `glass` at `9.8 m`, crushed his `head` at `t=0.433 s`, and `_result()` overwrote the primary launch tear with secondary `head crush`, causing the card (with `helmet=2` maxed) to say only `"Pull less."` instead of `"Pull less, or wear better kneepads."`.
- **Stage Design Fix (`server/range_levels.py` Stage 6):** Lowered concrete `sill` (`2.35 → 1.85 m`), shifted `glass` (`10.0 → 9.2 m`, `y=2.10..9.0`, `need_n=550`), moved `pad` forward to `18.5–23.2 m` (catching `0.75–0.95` Cannon 3 pulls while blocking full-pull Sling 1/2), `timber` `24.0 m / 1150 N`, `bricks` `29.2 m / 1800 N`, `foam` `34.2 m`.
- **Before / After Stage 6 (`range_proof.py`):**
  - Gummy pull band: `0.05` contiguous (hole at `0.85`) → **`0.75–0.95 = 0.20` contiguous (`ok`)**, aim `7/16 = 44%` (`[-30, -10, 0, 5, 10, 15, 20]`).
  - Rubber: `0` clears → **`0.80` clear**; Dough: `1.00` only → **`0.70` and `0.95` clear**.
  - Arriving without Spring Guards (`kneepads=1`): reports `pop leg_l tear_launch` → `"Pull less, or wear better kneepads."` with Spring Guards offered first.
  - Full `range_proof.py`: **All 6 stages `PROOF 1: ok`** (`s1 0.20`, `s2 0.20`, `s3 0.20`, `s4 0.25`, `s5 0.20`, `s6 0.20`), `materials` PASS, `player` **19 runs / 8.55 min (`ok 7–10`)**, `full` **0 full-pull clears across all launchers on S1–S6**.
- **Card Advice (`client/src/range_logic.js:causeLine`):** Uses actual worn `SCENE.range.kit.tiers`; on free courses (`Viaduct`/`Field`) with lowered armor directs to `"pick more armor in the Loadout."` (live-play item 10), with top armor advises `"Flare before impact, or pull less."`; on paid stages with maxed gear advises `"Aim cleaner, or pull less."` on flight crush and appends `"A firmer material holds together."` on tears when materials are open.

---

## 3. Live-Play Finding #3 — Natural Material Tears & Reachable Injuries

- **Root Cause:** Jelly full pulls on Stage 6 (5°, 12°, 20°) already tore `arm_l`/`arm_r` at `4.99–5.00x` at `t=0.050 s`, but `_body_tick` masked same-tick limb tears when a core part failed earlier in loop order, and `_result()` unconditionally overwrote earlier launch tears with a later `t=0.350 s` `head crush` against locked glass.
- **Fix (`server/range_world.py`, `server/range_levels.py`, `server/range_hurt.py`):**
  - Snapshotted `ko_prev = run.ko` before iterating parts in `_body_tick` and recorded `run.gave_t[i] = run.time_s`.
  - `_result()` now evaluates the **chronological earliest failure wave** (`t0 = min(run.gave_t)`), preferring a genuine stretch tear (`tear_share > 1.0`) when its share beats a simultaneous core crush.
  - Added material scaling `TEAR_MAT_MUL = {0: 1.00, 1: 1.00, 2: 1.15, 3: 1.00}` and `MATERIAL_IMPACT_MUL = {0: 0.90, 1: 1.00, 2: 1.15, 3: 1.00}` (`Gummy` stays `1.00` for baseline parity; `Rubber` resists higher stretch/bounce; `Jelly` tears sooner on high-shear angled hits).
  - Verified all injuries occur naturally on S1–S6: core KO (S1–S6 full pull), launch leg tear (S4 bare legs / S6 `kneepads=1`), flight arm tear (S4 outstretched arm / Jelly angled hits), soft-material arm tear (Jelly S5 `1.00` and S6 `0.80–1.00` at 5°, 12°, 20° → `pop arm_l tear_launch` + `"Pull less. A firmer material holds together."`), and attached broken dragging leg (S3/S5 bare-leg landing roll).

---

## 4. Step 2 Hit Deliverables (`.local/research/range-mechanics/BRIEF.md` §§5, 6, 8)

1. **Physical Barrier Slabs (`server/range_hit.py`, `client/src/range_slabs.js`, `EXT_RANGE_SLABS = 0x0102`):**
   - `cardboard`: 4 hinged 2-leaf folded tan kraft panels (`SLAB_FLAG_FOLDED`) bending along their central crease.
   - `glass`: 4 translucent icy panes + 4 sharp tumbling shards (`SLAB_FLAG_SHARD`).
   - `wood`: 4 splintered grain-banded timber/shutter planks.
   - `brick`: 4 staggered multi-brick mortar courses + 6 individual loose tumbling bricks.
   - Exact momentum transfer (`sum m_k v_k · s_dir == J_transfer`), floor/wall/backstop/piece collisions, and two-way momentum-conserving slab↔Boop re-collisions (`SLAB_BOOP_GRACE_S = 0.10 s`, `SLAB_FLAG_HIT_BOOP = 1 << 3`). Zero extension bytes when no slabs exist.
2. **Near-Miss Barrier Cracks (`SCENE.range.damage`):**
   - Non-breaking hits `>= 45%` of `need_n` record exact `share`, `t` (metres along barrier), and `side`, rendering stepped mortar cracks + dislodged bricks / wood splits / glass spiderwebs / cardboard creases right at the impact point.
   - **Damage resets on `Again`:** Every launch in the Range is a deterministic skill test of one pull/aim/kit choice (carrying damage across retries would let repeated weak taps chip down a barrier and undermine the `need_n` band & economy proofs).
3. **Fast Run End & Instant `R` Reset:**
   - Settled runs end in `< 2.0 s` (`STILL_END_S`, `REST_HOLD_S`); pressing `KeyR` mid-flight or mid-replay resets immediately (`32.6 ms` / `33.8 ms` measured on real GPU) with bit-exact `Again` determinism.
4. **Deterministic Half-Speed Still-Camera Replay (`client/src/range_replay.js`, `KeyV`):**
   - Buffers the last `2.0 s` of rendered frames/events/slabs/limbs/damage and replays at `0.5×` (`4.0 s`) with the camera locked completely still (`max_cam_delta == 0.000000` measured over 196 frames), card cleanly suppressed during replay and restored on finish.

---

## 5. Follow-Up Findings `(a)–(d)`

- **(a) Viaduct Reliable Clear & Honest Card:** Widened Viaduct landing zone by stage design (`server/range_flight.py`: `bricks need_n=1450 y=12.2`, `cap y=12.4`, `catch_pad (119.8,-0.02)->(143.5,-0.02) soft=0.32`, `foam (144,0)->(144,18)`, `backstop (145,0)`, `fan w0=61`). Verified **17/17** Gummy + Rubber clears with 0 backstop KOs; `causeLine` checks actual worn kit tiers.
- **(b) Cross-Platform Broken-Leg Consistency:** Root cause was room-width-dependent `open_x` shifting `S3` landing `g_dv` across `23.1–26.6 m/s` vs `24.0` threshold plus non-atomic `hold` timing. Added pure single-leg rule `LEG_FLIGHT_PURE_GDV = 22.8` at `LEG_FLIGHT_PURE_ASYM = 16.0` + atomic `hold` on `range_launch`. Verified identical `pop leg_l crush` across `room_w = 1.5, 1.8, 2.0, 2.4 m`, Native x86_64 (`11.395 m`), and Pyodide WASM (`11.358 m`).
- **(c) Dead `_tear` Removed:** Deleted unused 112-line `_tear` method from `client/src/range_look/hurt.js`.
- **(d) Limp KO Boop Sinks Through Fan:** Gated glide wing polar and updraft lift area when `self.limp` is true (`server/range_world.py`) so a knocked-out Boop sinks through the fan column to the ground well before the 14 s timeout (verified on both Viaduct `x=62 m` and Open Field `x=40 m`, final `y < 0.75 m`, `< 9 s`).

---

## 6. Verification Summary

- **Server pytest:** `58/58 PASSED` (`test_range.py`, `test_range_hurt.py`, `test_range_flight.py`, `test_range_hit.py`).
- **JS unit tests:** `99/99 PASSED` (`test_range_hit.mjs`, `test_range_logic.mjs`, `test_range_look_hurt.mjs`, `test_range_look_flight.mjs`, `test_range_look_ui.mjs`, `test_range_money.mjs`).
- **Proof 1 (`range_proof.py`):** `stages` (0.05 step) `PROOF 1: ok`; `materials`, `player` (19 runs / 8.55 min), and `full` (0 full-pull clears) all PASS.
- **Flight proofs (`range_flight_proof.py`):** Flight Table (`+17.4 m` pump, `+0.66 m` flat 1s dy), Viaduct Cannon (`band 0.25`), Viaduct Sling (`band 0.20`), Open Field (`729.8 m` chain, 1.5 km soundness), and bit-exact `Again` ALL PASS.
- **Proof 2 (`range_page_proof.py`):** `PROOF 2: ok` at `1280x720` and `1920x1080` (0 errors, 0 shakes, 0 play-space text).
- **132-launch parity (`inspect_132.py`):** 38/38 clean non-breaking launches keep identical `weak` outcomes (sub-meter float32 ULP roll deltas from air/pose vectorizations, 0 result flips); breaking runs show real post-break slab physics; Jelly S4–S6 full pulls now report primary `pop arm_l/arm_r` tears.
- **Real-GPU 1920×1080 Capture (`tests/e2e/range_hit_shots.py` → `tests/e2e/out/hit_proof/`):** 8 scenarios × 6 frames + 30 fps H.264 MP4s (`break_cardboard`, `break_glass`, `break_wood`, `break_brick`, `near_miss_cracks`, `slab_hits_boop`, `jelly_tear_s6`, `replay_v`) + `room_entry.png`, every frame visually inspected.
- **Exact Client Lines Touched vs `origin/main`:** `+279 / -143` lines across 8 existing client files (`range_mode.js +137/-11`, `protocol.js +54/-2`, `state.js +35`, `range_logic.js +24/-7`, `range_view.js +24/-2`, `preview_worker.js +5/-4`, `main.js +4/-1`, `range_look/hurt.js -112`), plus 2 new self-contained modules (`range_slabs.js +454`, `range_replay.js +272`).
