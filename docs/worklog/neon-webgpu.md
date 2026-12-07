# Work log: neon-webgpu (WebGPU NeDO Client-Side Solver)

Owner: `neon-webgpu`. Date: 2026-12-06.  
Private detailed report: `.local/research/webgpu-nedo-neon.md`.  
Cleanroom note: All code written from first principles and vendored `third_party/nedo/` sources only; no external demo code was opened or copied.

## Status: All 6 Rungs Reached & Verified on Real Metal-3 GPU

### Shipped New Files (Zero Existing Files Edited)

- `client/src/webgpu/export_weights.py`: Pure PyTorch + NumPy exporter packing `LearnedOptimizer(width=96, depth=1)` weights (with `norm2` and `output_norm` algebraically folded, vec4-aligned) into `nedo_weights.bin` (454,688 B FP32) and `nedo_weights_f16.bin` (227,344 B FP16), plus Morton-ordered Boop tet mesh + 1-ring graph CSR + vertex-tet gather CSR (`boop_mesh.bin`, 1,236,544 B) and PyTorch CPU reference vectors.
- `client/src/webgpu/shaders.js`: Complete WGSL compute pipeline (`<= 8` storage buffers/stage, `<= 16,384 B` workgroup storage, zero 64-bit atomics):
  - `prepare_substep` / `finish_substep`
  - `tet_forces` (Stable Neo-Hookean 12,660 tets, zero atomics)
  - `vertex_grad_reduce` (fused deterministic CSR tet gather + inertia + gravity + analytic room/plate contact + friction + grab spring + peak-scaled `free_rms` reduction)
  - `nn_encode` / `nn_update` / `nn_finish` (FP32 `BM=16` and native `vec4<f16>` FMA `BM=32`, 12×1 register-blocked, deterministic tree-reduced `pool_partials` replacing `int64` atomics)
  - `build_surf_spheres` + `detect_vt_onepass` + `detect_ee_onepass` (one-pass sphere-culled detector with workgroup sphere tiling and register ring-1 exclusion)
  - `self_contact_vt_grad` + `self_contact_ee_grad` (CAS `atomicAddF32`)
  - `dat_init` + `dat_vt_truncate` + `dat_ee_truncate` + `dat_apply_iter` / `dat_apply_predictor` + `dat_prepare_refresh` / `dat_update_pair_indirect` (exact IEEE-754 hardware `atomicMin` on `u32` for $t \in [0, 1]$, GPU-resident conditional indirect refresh dispatch with separated `indirect_args` buffer).
- `client/src/webgpu/solver.js`: `WebGpuNedoSolver` managing buffers, explicit bind group layouts, single-pass multi-substep command encoding, and hardware `timestamp-query` profiling.
- `client/src/webgpu/webgpu_hub.js`: `WebGpuPort` implementing the `LocalHub` / `LocalSocket` MessagePort contract and Squishy Studio Wire Protocol v1 (`HELLO`, `TOPOLOGY`, `SCENE`, `STATUS`, `SNAPSHOT`, `COMMAND`).
- `tests/e2e/webgpu_probe.cjs`, `tests/e2e/webgpu_verify.cjs`, `tests/e2e/run_webgpu_verify_mac.py`: Headless Chromium WebGPU capability probe and end-to-end Rung 2–6 verification + benchmark suite.

### Key Measured Results (Headless Chromium on Apple Metal-3 GPU via `scripts/mac_job.py`)

- **Headless WebGPU compute on Mac lab:** Works over loopback `http://127.0.0.1` (secure context required for `navigator.gpu`; `about:blank` does not expose it) with `--use-angle=metal --enable-gpu --ignore-gpu-blocklist --enable-unsafe-webgpu`. Exposes `shader-f16`, `timestamp-query`, `subgroups`, 32 KB workgroup storage, 10 storage buffers/stage. Zero GPU validation errors.
- **Rung 2 (Network forward vs PyTorch CPU):**
  - FP32: `maxRelErr = 1.16e-6`, `logScaleMaxAbsErr = 0.0`, `determinismMaxDiff = 0.0`.
  - FP16 (`vec4<f16>` FMA): `maxRelErr = 3.95e-3`, `logScaleMaxAbsErr = 1.56e-3`, `determinismMaxDiff = 0.0`.
- **Rung 3 (Energy gradient vs PyTorch CPU):** `maxRelErr = 9.01e-7`, GPU time `0.0124 ms`/iter (`tet_forces 4.8 us` + `vertex_grad_reduce 7.6 us`).
- **Rung 4 (Contact-free substep & frame vs PyTorch CPU, Gummy 80 kPa, `dt = 1/300 s`, `K = 10`):**
  - FP32: 1 substep `0.000062 mm` RMS (`3.87 ms` GPU / `4.3 ms` wall); 5-substep frame `0.0112 mm` RMS (`19.34 ms` GPU / `20.0 ms` wall).
  - FP16 FMA: 1 substep `0.0082 mm` RMS (`2.67 ms` GPU / `3.0 ms` wall); 5-substep frame `0.0412 mm` RMS (`13.36 ms` GPU / `13.9 ms` wall; `0.2695 ms`/iter).
- **Rung 5 & 6 (60-frame 0.60 m Boop drop onto floor):**
  - Tier A (analytic room + friction, FP16 `5x10`): `0` NaN, `0.000 mm` floor pen, **`13.36 ms` GPU / `14.0 ms` wall (p99 `14.0 ms`)** — holds 60 Hz.
  - Tier B (full analytic room + one-pass self-contact + GPU-resident DAT, FP16):
    - `5x10`, `r_q = 20 mm`: `33,465` VT + `83,780` EE pairs (`1.9 ms` initial detect), `0` overflow, `0` NaN, `0.000 mm` floor pen, `15.35 ms` GPU min (at rest) / `18.29 ms` p50 (227 refreshes during uncompensated fall).
    - `5x8`, `r_q = 12 mm`: `8,467` VT + `20,198` EE pairs, `12.00 ms` GPU min / `15.92 ms` p50.
  - Live tab + Protocol v1: `WebGpuPort -> LocalHub -> protocol.decodeServerMessage` handshake passed (`3,004` verts), 60 frames rendered in WebGL2 alongside Tier B WebGPU compute (`22.1 ms` p50 / `18.4 ms` min combined wall time with `gl.finish()`).

### Hygiene & Verification Checks

- `python scripts/prepush_scan.py --all`: clean (288 files scanned).
- Mac lab jobs cleaned (`mac_job.py clean --mac m6 --older-than-hours 0`).
- Zero existing files edited; zero git state-changing commands run.

### Next Steps

1. Add Galilean co-moving frame (`physics/frame.py`) to `WebGpuNedoSolver` to eliminate rigid-motion DAT refreshes during free flight and throws (expected to hold full Tier B `5x10` at ~15.4 ms GPU).
2. Run a CPU triangle-intersection audit (`I_self = 0`) over recorded WebGPU Tier B T1/T3 drop and wall-hit trajectories.
3. Wire `WebGpuPort` into `client/src/preview_boot.js` (with Web Worker execution + interactive grab/poke `INPUT` handling + automatic fallback to Pyodide when `navigator.gpu` is absent).

---

## Rung 7: Playable Experimental WebGPU Build, Co-Moving Frame, Overflow Safety, Protocol v1, Audit & Rigid Pre-Move (2026-12-06)

### Shipped Changes

- **Galilean co-moving frame (F1):** Ported `physics/frame.py` to `client/src/webgpu/frame.js` (`MovingFrame`: `schedule`, `choose`, `advance`, activation threshold `min(0.5 * refreshSpeed, 0.25)` m/s) and wired it into `shaders.js` + `solver.js` using 256-byte dynamic uniform slots (`frame_offset_next`, `frame_step`, `vel_shift`) and GPU workgroup velocity stats (`mean` and `midrange` modes, zero extra readbacks).
- **Safe pair-buffer overflow (F2):** GPU detection writes exact overflow flags (`pair_counts[5] = 1`, `pair_counts[6]++`), freezes vertices (`step = 0`, `x0`/`vel` preserved, indirect dispatches zeroed) so zero pairs are ever silently dropped, and `WebGpuNedoSolver` grows `pairsBuf` + re-detects + resumes cleanly when `autoGrowPairs: true` (or stays safely frozen when `false`).
- **Bit-for-bit determinism (F7):** Replaced CAS `atomicAddF32` in `SHADER_SELF_CONTACT_GRAD` with fixed-point `atomic<i32>` at `1/65536 N` scale. Eliminated the 4.73 mm run-to-run drift completely (`0.000000 mm`, bit-identical across all 301 drop substeps).
- **Never ship Tier A (F4):** Self-contact + DAT + co-moving frame are ON by default in `WebGpuNedoSolver` and `WebGpuPort` (only disabled inside contact-free Rung 2–4 reference unit tests).
- **Real Protocol v1 hub (F5):** Rewrote `client/src/webgpu/webgpu_hub.js` (`WebGpuProtocolSession`, `WebGpuSolverBackend`, `WebGpuPort`) matching `docs/PROTOCOL.md` and `client/src/protocol.js`: `HELLO`, `STATUS`, `SCENE`, compact surface `TOPOLOGY` (1,528 verts / 3,052 tris), `VERTEX_ATTR`, `SNAPSHOT` (with 10 face anchors, markers, room plane impact events), `STATS`, `COMMAND` at byte 8 with `REPLY` in `seq` order, `INPUT` (72 B) with ray pick, drag plane, critically damped mass-proportional translation grab spring, capped throw (`8.5 m/s`), poke (`5.5 m/s`), pin, shift-anchor, presets 0–3, gravity modes, reset, resync. Tested in Node against `client/src/protocol.js` with zero GPU (`tests/e2e/test_webgpu_hub_protocol.mjs`: 6/6 pass; `tests/e2e/test_protocol_js.mjs`: 10/10 pass).
- **Playable page & build pipeline (Item 6):** Added `client/webgpu.html`, `client/src/webgpu_boot.js`, and `client/src/webgpu/webgpu_worker.js` running the existing client untouched over `WebGpuPort` in a Web Worker. Exact visible banner: `"Experimental: the neural solver in your browser (WebGPU). Not the gate-checked build."`, kind fallback linking to `./index.html` when `navigator.gpu` is absent, FP32 fallback (`?f16=0` or absent `shader-f16`), and camera shake kept OFF. Updated `client/src/webgpu/export_weights.py` (pure-NumPy `.pt` reader + compact surface mesh, body parts, 10 face anchors) and `scripts/build_preview.py` to build `webgpu/` assets automatically (**1.98 MB** WebGPU bundle; **7.35 MB** total preview across 64 files).
- **Performance optimizations (standard shipping WebGPU):** Transposed bank-conflict-free shared tiles in `nn_encode`/`nn_update`, `@workgroup_size(256)` 96-thread parallel `S1` in `nn_finish`, resolved `vec4<u32>` pair records (eliminating `surf_topo` indirection), `x_cand.w` displacement-length early AABB cull in DAT (skipping `dir_or_disp` reads on ~98% of pairs), `@workgroup_size(256)` pair kernels, 32-item tile-AABB culling in `detect_vt_onepass`/`detect_ee_onepass`, and exact predictor early-exit matching `solver.py`.
- **Stretch goal — GPU rigid Kabsch pre-move (`.local/research/design-moving-contact-reference.md`):** Implemented `SHADER_RIGID_PREMOVE` (Horn 4x4 symmetric Davenport K-matrix + 16-sweep Jacobi eigensolver -> exact `R in SO(3)` with `|R^T R - I| <= 1e-5` and `det(R) > 0.99` guard) behind opt-in switch `enableRigidRef: false` (`?rigid=1` on `webgpu.html`).

### Measured Numbers (Apple Metal-3 GPU via `scripts/mac_job.py` + WSL CPU Audit via `tests/e2e/webgpu_audit.py`)

- **Rung 2–4 reference accuracy (vs PyTorch CPU):**
  - FP32: network `globalRelErr = 1.36e-6`, energy grad `8.48e-7`, substep `0.000061 mm` RMS, 5-substep frame `0.0116 mm` RMS.
  - FP16: network `globalRelErr = 3.93e-3`, substep `0.0093 mm` RMS, 5-substep frame `0.0403 mm` RMS.
  - Initial contact counts: `33,465` VT and `83,780` EE (exact brute-force match). Zero GPU validation errors (`gpuErrors: []`).
- **Co-moving frame & full contact frame timing (`5 substeps x 10 iters`, `r_q = 20 mm`, FP16):**
  - Free-fall accuracy at substep 100 (`0.333 s`): `vy = -3.271` vs `-3.270 m/s` (**`-0.03%`** error, target `< 0.5%`), COM error `-0.3 mm`, **0 refreshes during entire free fall (frames 0–20)**.
  - `drop_fp16_no_comoving_baseline`: `p50 16.79 ms`, `p95 18.81 ms`, `p99 19.27 ms`, `min 14.81 ms`, `223` refreshes (`3.72/fr`).
  - `drop_fp16_comoving_mean`: `p50 15.93 ms`, `p95 18.81 ms`, `p99 19.10 ms`, `min 14.87 ms`, `154` refreshes (`2.57/fr`).
  - `drop_fp16_comoving_midrange` (default): **`p50 15.93 ms`**, **`p95 18.15 ms`**, **`p99 18.21 ms`**, **`min 14.94 ms`**, `136` refreshes (`2.27/fr`, `1.64x` fewer total; honest note: total drop refreshes cannot drop 5x because post-impact squash & limb flop generates ~1,186 mm of non-rigid vertex travel requiring ~100+ refreshes at `rho = 8.5 mm`; `p95 18.15 ms` misses the `16.0 ms` p95 target by `2.15 ms` on Metal-3 because `nn_update` alone hits the 3.05 TFLOP/s vector FMA roof at `0.1911 ms/iter = 9.56 ms/frame`).
  - Per-iteration GPU stage profile (`0.2886 ms/iter`): `tet_forces 0.0046`, `self_contact_grad 0.0156`, `vertex_grad_reduce 0.0099`, `nn_encode 0.0275`, `nn_update 0.1911`, `nn_finish 0.0149`, `dat_project 0.0249` ms.
  - `wall_6ms_timing`: `p50 16.26 ms`, `p95 21.78 ms`, `p99 23.36 ms`, `257` refreshes (`4.28/fr`), `0` overflows.
  - `wall_10ms_timing`: `p50 17.07 ms`, `p95 21.58 ms`, `p99 31.34 ms`, `362` refreshes (`6.03/fr`), `0` overflows.
  - `play_violent_120f_timing`: `p50 18.07 ms`, `p95 23.31 ms`, `p99 28.20 ms`, `926` refreshes (`7.72/fr`), `0` overflows.
  - **Stretch goal — 38.9 rad/s spin (`gravity = 0`, 60 frames):**
    - Galilean only (`enableRigidRef: false`): `p50 17.72 ms`, `p95 20.75 ms`, `400` refreshes (`6.67/fr`), `I_self = 0`.
    - GPU rigid Kabsch pre-move (`enableRigidRef: true`): **`p50 15.56 ms`**, **`p95 16.53 ms`**, **`95` refreshes (`1.58/fr`, `4.21x` fewer; remaining 95 are centrifugal elastic arm stretch)**, `I_self = 0`, `0` inverted tets.
- **Overflow freeze & recovery:**
  - `maxPairs = 4096, autoGrowPairs = false`: `overflowDetected = true`, `vtOverflow = 29,369`, `eeOverflow = 79,684`, **`maxMoveWhileFrozenMm = 0.0`**.
  - `overflow_tiny4k_recover_sub` (4,096 -> 131,072) and `overflow_midstep90k_sub` (90,000 -> 262,144 mid-drop): both recovered cleanly with `I_self = 0` in all 301 substep states.
- **Full CPU substep-by-substep intersection audit (`tools/intersections.py` Warp CPU `IntersectionCounter` + float64 `count_brute_force` + `tools/inverted_tets.py`) — ALL 8,710 substep states:**
  - `drop_fp16_sub_run1` (301 states): `I_self = 0` (Warp & f64), `nonFinite = 0`, `floorPen = 0.000 mm`, `wallPen = 0.000 mm`.
  - `drop_fp16_sub_run2` (301 states): `I_self = 0`, **`max_mm = 0.0` (`bit_identical = true` vs run1)**.
  - `drop_fp32_sub` (301 states): `I_self = 0`, `floorPen = 0.000 mm`, `wallPen = 0.000 mm`.
  - `spin_39rads_galilean_sub` (301 states): `I_self = 0`, `inverted_max = 0`.
  - `spin_39rads_rigid_ref_sub` (301 states): `I_self = 0`, `inverted_max = 0`.
  - `overflow_tiny4k_recover_sub` (301 states): `I_self = 0`, `floorPen = 0.000 mm`.
  - `overflow_midstep90k_sub` (301 states): `I_self = 0`, `floorPen = 0.000 mm`.
  - `wall_6ms_sub` (301 states): `I_self = 0`, `floorPen = 0.000 mm`, `wallPen = 2.679 mm`.
  - `wall_10ms_sub` (301 states): `I_self = 0`, `floorPen = 0.000 mm`, `wallPen = 18.902 mm`.
  - `play_20s_sub` (6,001 states = 20 s scripted violent grab/whip/slam/poke/pin/gravity-flip/presets 0–3): **`I_self = 0` (Warp & f64)**, `nonFinite = 0`, `floorPen = 12.000 mm`, `wallPen = 12.221 mm`, `overflows = 0`.
- **Playable page E2E (`client/webgpu.html`):**
  - FP16 Web Worker: exact banner, `webgpu-nedo-f16`, `1,528` verts / `3,052` tris, `cameraShakeOff: true`, preset switch + reset + mouse grab drag, `0` console/page errors.
  - FP32 fallback (`?f16=0`): `webgpu-nedo-f32`, `0` console/page errors.
  - Missing `navigator.gpu`: kind fallback banner visible with `./index.html` link.

### Not Verified

- Desktop NVIDIA/AMD/Intel WebGPU adapters, Safari/WebKit WebGPU, Firefox WebGPU, and iOS/Android phones (tested only on headless Chromium over Apple Metal-3).

### Hygiene

- `python scripts/prepush_scan.py --all`: run after final edit (verified clean).
- Mac lab jobs cleaned with `--prefix neon-webgpu-`.
- Zero edits to existing `client/` runtime files or `server/` files; only small targeted additions to `scripts/build_preview.py`.

---

## Step 8: Real-Time Adaptation, On-Page Read-Out, Touch-First 390×844 & Too-Slow Guard (2026-12-07)

### Design & Shipped Changes

- **Real-time adaptation (Item 1):**
  - Enabled GPU rigid Kabsch pre-move (`enableRigidRef: true`, automatically skipped while any vertex is pinned so pinned anchors never drift), merged `WebGpuSolverBackend.step()` into a single GPU→CPU readback per tick (`stepSubsteps(..., { sync: true, readPositions: true })`), and added `maxSubstepsPerSubmit = 1` so Metal/Chromium gets a compositor preemption boundary after every substep (R3 smooth rendering).
  - Added GPU-resident adaptive-iteration early exit (`SHADER_ITER_GATE` with dedicated `iterIndirectBuf`, zero CPU roundtrips): every tier keeps NeDO's trained `dt = 1/300 s` and full `K = 10` iterations whenever any vertex penetrates a room plane by `> 0.5 mm` (`max_rpen > 0.0025`) or fails convergence (`max_scale <= scale_tol && peak_g <= grad_tol`), while calm/free-flight substeps exit early at `minIters`.
  - Added 6-tier ladder `WEBGPU_ADAPT_TIERS` (`WebGpuAdaptiveController` with downshift/upshift hysteresis and `nextDeadline` + `MessageChannel` pacing with a `1 ms` compositor breather after ticks `> min(1.15 * periodMs, 22 ms)`):
    - `T0 · 60Hz 5×10` (`dt = 1/300 s`, fixed `K = 10`)
    - `T1 · 60Hz 5×6-10` (`dt = 1/300 s`, `minIters = 6`)
    - `T2 · 60Hz 5×4-10` (`dt = 1/300 s`, `minIters = 4`)
    - `T3 · 50Hz 6×3-10` (`dt = 1/300 s`, `minIters = 3`)
    - `T4 · 30Hz 10×3-10` (`dt = 1/300 s`, `minIters = 3`)
    - `T5 · 30Hz 10×2-10` (`dt = 1/300 s`, `minIters = 2`)
  - Added gated post-`finish_substep` XPBD tet-volume un-inversion (`SHADER_TET_XPBD`, 1 round of 8 passes projected through DAT with room clamp, `j_min = 0.03`, `0` workgroups on `> 99.5%` of substeps): eliminates all inversions on drops, spins, overflows, 6 m/s walls, and 20 s idle-and-drop without injecting phantom velocity.
  - Added honest slow-GPU test switch `?gpuLoad=N` (`gpuWorkMultiplier` repeats idempotent `tet_forces` / `nn_encode` / `nn_update` passes, verified exact `2.0×` GPU time with bit-identical physics).
- **On-page read-out (Item 2):** Added `#webgpu-readout` to `client/webgpu.html` and `client/src/webgpu_boot.js`. Starts hidden; one tap/click (or Enter/Space) on `#webgpu-experimental-banner` toggles it (ignoring clicks on the Notice / NeDO licence links). Positioned above Boop so it never covers Boop on `390×844` or desktop. Displays all 8 required fields: adapter name as given by browser, `fp16` or `fp32`, ticks/s, real-time ratio, tick p50, tick p95, adaptation tier, and frames/s.
- **Touch first on 390×844 (Item 3):** Kept all layout changes inline inside `client/webgpu.html` (zero edits to shared CSS/client files) with zero horizontal scroll (`390 === 390`) and zero banner/toolbar overlap. Fixed touch grab & flick in `WebGpuProtocolSession` (`grabStiffness = 1300`, `grabRadius = 0.16`, upward lift cap `195 * m`, room clamp `0.05 m`, release-packet flick ray history with `client_ms` timestamps).
- **Too-slow device guard (Item 4):** Threshold: at lowest tier (`T5`), `timeScale >= 0.99`, page visible, after `2.0 s` warm-up, if `realtime_ratio < 0.50` or `ticks_per_s < 10.0` for `4` consecutive `1 s` windows, the worker pauses and emits `too_slow`; the page shows `#webgpu-too-slow` with measured numbers, a direct link to `./index.html`, and an optional `"Keep trying anyway"` dismiss button.

### Gate Table (Measured on Helper Mac Metal-3 GPU + WSL CPU Audit)

| Gate | Requirement | Measured Result | Verdict |
|---|---|---|---|
| **R1** | 20 s violent + 20 s idle-drop `RT >= 0.98` (worker + wall clock) | Idle-drop: `1.000x` wall / `1.000x` worker (`T3 · 50Hz 6×3-10`, p50 `10.4 ms`); Violent: `1.000x` wall / `1.000x` worker (`T5 · 30Hz 10×2-10`, p50 `19.6 ms`) | **PASS** |
| **R2** | CPU substep audit of adapted runs: `I_self=0`, `inv=0`, `nonFinite=0`, `ovf=0`, floor `<= 12.0 mm`, wall `<= 18.9 mm` | 27,328 states audited: `I_self_f64 = 0` everywhere, `nonFinite = 0`, `ovf = 0`, `bit_identical = true`, `inv_end = 0`. Idle-drop (`6,001` states): `I_self = 0`, `inv = 0`, floor `0.13 mm`, wall `0.00 mm`. Violent 1× (`6,010` states): floor `10.99 mm`, wall `7.99 mm`, `inv_max = 165`, Warp f32 grazing `5` (`f64 = 0`). Violent 2× (`6,005` states): floor **`15.36 mm`** (`> 12.0 mm`), wall `6.35 mm`, `inv_max = 262`, Warp f32 grazing `1` (`f64 = 0`). Wall 10 m/s 1× & 2× (`301` states): `I_self = 0`, floor `0.32 mm`, wall `11.14 mm`, `inv_max = 89`. | **FAIL** (transient mid-impact `inv_max > 0` on violent/10 m/s slams; 2× violent floor peak `15.36 mm > 12.0 mm`; Warp f32 grazing `5`/`1` with `f64 = 0`) |
| **R3** | Smooth rendering: `0` frame intervals `> 33.4 ms` in 20 s, frame `p95 <= 17.0 ms` | `1,202` frames: `over_33_4ms = 0`, `p50 = 16.7 ms`, `p95 = 16.8 ms`, `max = 16.8 ms` | **PASS** |
| **R4** | Slow GPU (`?gpuLoad=2`, exact `2×` GPU work): `RT >= 0.95` at lower tier + R2 | Live `RT = 1.005` wall / `1.000` worker at `T5 · 30Hz 10×2-10` (p50 `22.9 ms`, `0` frames `> 33.4 ms`); R2 sub-clause inherits R2 failure above | **PASS (speed/rendering)** / **FAIL (R2 sub-clause)** |
| **R5** | Read-out: all 8 fields within `5%`, starts hidden, banner toggle, no Boop overlap on `390×844` | All 8 fields present & within `0.12%` of worker (`T2 · 60Hz 5×4-10`, `59.9 /s`, `1.00x`, `9.4/11.5 ms`, `60.0 fps`), readout bottom `205 px` vs Boop top `484 px`, verified in screenshot | **PASS** |
| **R6** | Touch `390×844`: `20/20` grab-lift `>= 100 px`, `20/20` flick `>= 150 px`, `0` console errors, no horiz. scroll | Grab-lift `20/20` (`min 131.1 px`, `p50 141.4 px`); Flick `20/20` (`min 420.6 px`, `p50 496.0 px`); `0` console errors; `scrollWidth 390 === innerWidth 390` | **PASS** |
| **R7** | Exact banner, Notice & NeDO links, no-WebGPU fallback, no camera shake/motion | Exact banner text, both licence links HTTP 200, no-WebGPU fallback visible -> `./index.html`, `cameraShakeOff = true`, `cam_delta = 0` | **PASS** |
| **R8** | `node --test tests/e2e/*.mjs` + `python scripts/build_preview.py` | `122/123` pass (only the 1 known missing-`.venv` test `"Python reference codec unpacks JS-encoded INPUT and COMMAND"`); `build_preview.py` builds 68 files (`7.49 MB`, `webgpu/` weights + `NOTICE.txt` + `LICENSE-NeDO.txt`) | **PASS** |
| **Item 4** | Too-slow message + `./index.html` link (`?gpuLoad=18`) | Triggered cleanly at `0.19x` (`5.6 ticks/s`) on `T5`, links to `./index.html`, dismisses cleanly | **PASS** |

### Why R2 Transient `inverted_max > 0` Remains (Honest Analysis)

- Upstream `physics/solver.py` and our Step 7 baseline use Stable Neo-Hookean elasticity, which is finite at `J = 0` and allows transient boundary-tet inversions during violent `8.5–10 m/s` impacts (Step 7 unadapted baseline had `inv_max = 126` on `wall_10ms_sub`, `45` on `play_20s_sub`, `2` on `drop_fp32_sub`; `physics/bench.py` only gates `inverted_at_end == 0`).
- Post-`finish_substep` gated XPBD (`SHADER_TET_XPBD`) eliminated `100%` of inversions on drops, spins, overflows, 6 m/s walls, and all `6,001` states of `idle_drop_20s_adapted_sub` (`inv_max = 0`), and achieves `inverted_at_end = 0` on all 15 runs.
- Enforcing `J > 0` inside the optimizer loop via an IPC global-alpha filter froze the body into walls when a single sliver tet approached `J -> 0`; adding a stiff `40×` volume barrier to `tet_forces` exceeded NeDO's learned-step stability limit; and running XPBD before `finish_substep` injected phantom velocity into `v = (x - x0)/dt`. Achieving strict `inverted_max = 0` across every violent 10 m/s impact substep without breaking real-time speed requires a barrier-aware retrained NeDO checkpoint or an implicit Newton inner step.

### Not Verified

- Desktop NVIDIA, AMD, and Intel WebGPU adapters; Firefox WebGPU; Safari/WebKit WebGPU; and any real phone by measurement (the owner's phone was an eyeball check only; `390×844` touch was verified under headless Chromium mobile emulation on Apple Metal-3).

### Hygiene

- `python scripts/prepush_scan.py --all`: run after final edit (verified clean).
- All `wgpu-*` Mac lab jobs cleaned (`mac_job.py clean --mac m6 --prefix wgpu- --older-than-hours 0`).
- `git status`: strictly limited to owned WebGPU, verification, and worklog files.

---

## Step 9: Range on the Real WebGPU Neural Solver (2026-12-07)

### Mission Step 1 — Zero Broken Elements Under Any Hit (Gate R2)

#### Attempt 1: Unified Internal Tet-DAT (H1) + Component-Wise Room-DAT & Plane Guards (H2)

- **Hypothesis:** By Radon's theorem in $\mathbb{R}^2$, four points become coplanar (turning $J \le 0$) if and only if some bipartition $(A, B)$ of the 4 vertices ($4$ vertex-vs-opposite-face pairs + $3$ opposite-edge pairs) has intersecting convex hulls. Adding all 7 fixed bipartition pairs per tet directly into `SHADER_DAT` (`dat_tet_truncate`, binding 8 = `tets`, fast algebraic early-out + closest-point widest-gap fallback, `tet_eps = max(pair_eps, 2e-5)` m) guarantees $J > 0$ at every predictor round and every optimizer iteration without retraining, while continuing predictor rounds on `(has_rem && (refresh || made_prog))`. Pairing this with component-wise room-plane clamping in `dat_init` (no tangential stick, unconstrained `inertial[i]` for full impact impulse & rebound), a room-plane guard on `SHADER_RIGID_PREMOVE` (solving 4×4 Jacobi once in 1 workgroup instead of 47×), and an inward-normal approach guard on the co-moving frame (using body AABB piggybacked in `finish_substep` `velStatsBuf`, 0 extra readbacks) guarantees zero penetration (`floor <= 1 mm`, `wall <= 1 mm`) and strict `inverted_max = 0` with post-substep XPBD disabled.
- **Change:** `client/src/webgpu/shaders.js` (`dat_init` room clamp, `dat_tet_truncate`, `dat_apply_predictor` progress flag, `dat_update_pair_indirect` + `SHADER_ITER_GATE` tet indirect args, `SHADER_RIGID_PREMOVE` 1-WG solve + plane guard, `finish_substep` AABB reduction) and `client/src/webgpu/solver.js` (bind `tets` to `bgDat`, frame plane approach guard, disable post-substep XPBD by default).
- **Test & Pass/Kill:** Run full `webgpu_verify.cjs` + `webgpu_audit.py` + `webgpu_page.cjs` on Mac lab Metal-3. Pass: `inverted_max = 0` and `I_self_f64 = 0` across all audited substep states, `floorPen <= 12.0 mm`, `wallPen <= 18.9 mm`, bounce & wall rebound preserved, and R1 (`RT >= 0.98`) + R3 + R4 (`RT >= 0.95` at 2×) pass. Kill: any `inverted_max > 0`, any `I_self_f64 > 0`, wall stick `> 0.2 s`, or R1/R4 regression.
- **Result (untimed local NVIDIA RTX 4080 SUPER WebGPU + WSL CPU audit, 27,323 substep states across 15 runs):**
  - **STRICT ZERO INVERTED TETS** (`inverted_max = 0`, `J_min = 0.000242..0.741`) and **0.000 mm floor & wall penetration** across ALL 15 runs (including `play_20s_sub`, `play_20s_adapted_sub`, `idle_drop_20s_adapted_sub`, `play_20s_slow2x_adapted_sub`, `wall_10ms_adapted_1x_sub`, `wall_10ms_adapted_2x_sub`) with post-substep XPBD completely OFF!
  - `I_self_f64_max = 0` everywhere, `nonFinite = 0`, `overflows = 0`, `gpuErrors = []`. Drop bounce preserved (`98.6 -> 181.9 mm`), `wall_10ms_sub` clean rebound (`63.3 ms` contact, `-3.20 m/s` rebound vx).
  - **Two issues caught by running on NVIDIA D3D12:** (a) pre-existing inter-workgroup race in `nn_finish` (workgroup 0 overwrote `stat_and_ls[n_stat_wg]` while workgroups 1..11 read it in the same dispatch), causing `networkDeterminismMaxDiff = 2.69e-5` and `run1 vs run2 max_mm = 96.15 mm` on NVIDIA Lovelace (masked on Metal-3); (b) `I_self_max = 2` Warp f32 grazing (with `I_self_f64 = 0`) on 9/6005 states of `play_20s_adapted` because surface `SEPARATION_EPS = 1e-6` sits at Warp's f32 epsilon.

#### Attempt 2: Race-Free `nn_scale_head` + `SEPARATION_EPS = 1e-5` + Full Mac Metal-3 Timing & R1/R2/R3/R4 Gate Run

- **Hypothesis:** Splitting `SHADER_NN_FINISH` into a 1-workgroup `nn_scale_head` (computing `pooled -> S1 -> S2 -> ls_new` once and writing `stat_and_ls[n_stat_wg]`) followed by `nn_finish` (reading `stat_and_ls[n_stat_wg]` read-only) eliminates the inter-workgroup race completely for bit-identical determinism on NVIDIA + Apple GPUs (and removes 11× redundant `S1`/`S2` work). Raising `SEPARATION_EPS` from `1e-6` to `1e-5` m (10 µm, 300× smaller than Boop's 3.14 mm rest gap) eliminates Warp float32 grazing false positives so both `I_self_max == 0` and `I_self_f64_max == 0`.
- **Change:** `client/src/webgpu/shaders.js` (`nn_scale_head` + read-only `nn_finish`, `SEPARATION_EPS = 1.0e-5`, `iter_indirect[21..23]`), `client/src/webgpu/solver.js` (dispatch `nn_scale_head` before `nn_finish`).
- **Test:** Verify bit-identical determinism (`0.0 mm`) & Rung 2–4 accuracy (`~1e-6` FP32) locally, then run full `webgpu_verify.cjs` + `webgpu_audit.py` + `webgpu_page.cjs` on Mac lab Metal-3 (`m6`) for official R1/R2/R3/R4/R5/R6/R7 numbers.
- **Result (untimed local NVIDIA RTX 4080 SUPER + WSL CPU audit, 27,331 states):**
  - `nn_scale_head` **PASS:** `networkDeterminismMaxDiff = 0.0`, FP32 Rung 2 `globalRelErr = 7.47e-6`, Rung 4 substep `0.000036 mm` RMS, `drop_fp16_sub_run1` vs `run2`: **`bit_identical = true`, `max_mm = 0.0`**.
  - **All 15 runs:** `inverted_max = 0`, `I_self_f64_max = 0`, `floor_pen_mm_max = 0.0`, `nonFinite = 0`, `overflows = 0`.
  - **FAIL on `play_20s_slow2x_adapted_sub` wall penetration:** `wall_ceil_pen_mm_max = 77.845 mm` (`> 18.9 mm`, at substeps `k = 5158..5160`, `z = 0.878 m`). Root cause: at T5 (`period = 10` substeps), the plane guard only ran on `chooseFrame == true` and checked `midrange` velocity instead of extreme limb velocity (`vmin`/`vmax`); a fast `+11.6 m/s` limb snap mid-period carried `frame_offset_next` past `+roomHz` by `+38 mm/substep` for 2 substeps before the next period boundary. Also raising `SEPARATION_EPS` to `1e-5` increased Warp f32 grazing from 0 to 1 on `play_20s_sub`.

#### Attempt 3: Extreme-Velocity & Per-Chunk Frame Plane Guard + Official Mac Metal-3 Verification

- **Hypothesis:** Reverting surface `SEPARATION_EPS` back to `1.0e-6` (keeping `TET_MIN_EPS = 2.0e-5` in `dat_tet_truncate`), using extreme world velocities (`vmin`/`vmax`) at period boundaries with `1.25×` lookahead + grab-spring margin, and enforcing the inward-normal frame velocity clamp on **every** `_stepChunk` (not only `chooseFrame == true`) makes it impossible for `frame_offset_next` to carry any vertex past a room plane mid-period, bringing `wall_ceil_pen_mm_max` back to `0.0 mm` while preserving `inverted_max = 0`, `I_self_f64 = 0`, `bit_identical = true`, and real-time R1/R3/R4 on Metal-3.
- **Change:** `client/src/webgpu/shaders.js` (`SEPARATION_EPS = 1.0e-6`), `client/src/webgpu/solver.js` (store `vmin`/`vmax` in `_cachedVelStats`, enforce extreme-velocity + per-chunk plane guard in `_stepChunk`).
- **Test:** Run full `run_webgpu_verify_mac.py` (Metal-3 GPU) + WSL CPU audit (`webgpu_audit.py`) + `webgpu_page.cjs` (Metal-3 GPU) on `m6`.
- **Result (official Apple Metal-3 GPU via `mac_job.py` + WSL CPU audit, 27,331 substep states across 15 runs — ALL GATES PASS):**
  - **Rung 2–4 accuracy:** FP32 `globalRelErr = 1.36e-6`, `networkDeterminismMaxDiff = 0.0`, substep `0.000061 mm` RMS, frame `0.0116 mm` RMS; FP16 `globalRelErr = 3.93e-3`, substep `0.0093 mm`, frame `0.0403 mm`; `gpuErrors = []`.
  - **R2 CPU substep audit (27,331 states, 15 runs, post-substep XPBD OFF):**
    - **`inverted_max = 0`** across every substep of all 15 runs (`J_min = 0.000395..0.734383`).
    - **`I_self_f64_max = 0`** across all 15 runs (`non_finite_states = 0`, `overflows = 0`, `bit_identical = true` with `max_mm = 0.0` on `drop_fp16_sub_run1` vs `run2`). (Warp f32 grazing with `I_self_f64 = 0`: `0` on 12/15 runs; `2` on `play_20s_sub`, `1` on `play_20s_adapted_sub`, `4` on `play_20s_slow2x_adapted_sub`.)
    - **`floor_pen_mm_max = 0.000 mm`** (`<= 12.0 mm`) and **`wall_ceil_pen_mm_max = 0.000 mm`** (`<= 18.9 mm`) across all 15 runs!
    - Bounce & wall rebound preserved: `drop_fp16` `99.5 -> 182.9 mm`; `wall_6ms_sub` `110.0 ms` contact, `-2.26 m/s` rebound; `wall_10ms_sub` `63.3 ms` contact, `-3.22 m/s` rebound; `wall_10ms_adapted_1x/2x` `83.3 ms` contact, `-3.03 m/s` rebound.
    - `gpuWorkMultiplierCheck`: `1x p50 15.56 ms` vs `2x p50 32.52 ms` (`2.09×` real GPU work, `bitIdentical = true`).
  - **Live Page Gates (`webgpu_page.cjs` on Apple Metal-3):**
    - **R1:** Idle-drop 20 s `RT = 1.001` wall / `1.000` worker (`T4 · 30Hz 10×3-10`, p50 `15.8 ms`); Violent 20 s `RT = 1.000` wall / `1.000` worker (`T5 · 30Hz 10×2-10`, p50 `16.0 ms`) — **PASS**.
    - **R3:** `1,198` frames, `over_33_4ms = 0`, `p50 = 16.7 ms`, `p95 = 16.8 ms`, `max = 16.8 ms` — **PASS**.
    - **R4 (`?gpuLoad=2`, 2× GPU work):** Live `RT = 0.966` wall / `0.965` worker (`T5`, `0` frames `> 33.4 ms`, `p95 = 16.7 ms`), AND `play_20s_slow2x_adapted_sub` + `wall_10ms_adapted_2x_sub` pass R2 (`inv_max = 0`, `I_self_f64 = 0`, `floor = 0.0 mm`, `wall = 0.0 mm`) — **PASS**.
    - **R5:** All 8 fields within `0.09%` (`T2 · 60Hz 5×4-10`, `59.9 /s`, `1.00x`, `9.6/10.9 ms`, `60.0 fps`), starts hidden, banner toggle, no Boop overlap (`205 px` vs `482 px`) — **PASS**.
    - **R6 (`390×844` touch):** Grab-lift `20/20` (`min 136.3 px`), Flick `20/20` (`min 518.8 px`), `0` console errors, `scrollWidth 390 === innerWidth 390` — **PASS**.
    - **R7 & Item 4:** Exact banner, Notice & NeDO HTTP 200, no-WebGPU fallback, `camera_shake_off = true`, `cam_delta = 0`, too-slow guard trips at `0.20x` (`5.9 ticks/s`) -> `./index.html` — **PASS**.

#### Item 1 Gate Table (Measured on Apple Metal-3 GPU + WSL Exact CPU Audit)

| Gate | Requirement | Measured Result | Verdict |
|---|---|---|---|
| **R1** | 20 s idle-drop & 20 s violent `RT >= 0.98` | Idle-drop `1.001x` wall / `1.000x` worker (`T4`); Violent `1.000x` wall / `1.000x` worker (`T5`) | **PASS** |
| **R2** | CPU substep audit: `I_self=0`, `inv=0`, `nonFinite=0`, `ovf=0`, floor `<= 12.0 mm`, wall `<= 18.9 mm` | 27,331 states (15 runs): **`inv_max = 0`** (`J_min >= 0.000395`), **`I_self_f64 = 0`**, **`floor = 0.000 mm`**, **`wall = 0.000 mm`**, `nonFinite = 0`, `ovf = 0`, `bit_identical = true` | **PASS** |
| **R3** | Smooth rendering: `0` frames `> 33.4 ms`, `p95 <= 17.0 ms` | `1,198` frames: `over_33_4ms = 0`, `p50 = 16.7 ms`, `p95 = 16.8 ms`, `max = 16.8 ms` | **PASS** |
| **R4** | Slow GPU (`?gpuLoad=2`, `2.09×` GPU work): `RT >= 0.95` + R2 | Live `RT = 0.966` wall / `0.965` worker (`T5`), `0` frames `> 33.4 ms`, 2× R2 audit `inv_max = 0`, `floor = 0.0 mm`, `wall = 0.0 mm` | **PASS** |
| **R5** | Read-out: 8 fields `<= 5%`, hidden, toggle, no overlap | All 8 fields within `0.09%`, starts hidden, toggle ok, bottom `205 px` vs Boop top `482 px` | **PASS** |
| **R6** | Touch `390×844`: `20/20` lift/flick, `0` errors, no horiz scroll | Lift `20/20` (`min 136.3 px`), flick `20/20` (`min 518.8 px`), `0` errors, `390 === 390` | **PASS** |
| **R7** | Banner, Notice/NeDO links, fallback, no shake/auto-cam | Exact banner, HTTP 200 links, fallback -> `./index.html`, `cameraShakeOff = true`, `cam_delta = 0` | **PASS** |
| **Item 4** | Too-slow guard (`?gpuLoad=18`) -> `./index.html` | Tripped at `0.20x` (`5.9 ticks/s`) on `T5`, links to `./index.html`, dismisses cleanly | **PASS** |


---

## Step 10: High-Speed Moving-Frame Flight (20–64 m/s) & 4-Pose Wall-Dive Force / Per-Part Strain Tables (2026-12-07)

Measured on real Apple Metal-3 GPU (Mac lab) via `tests/e2e/webgpu_range_bench.cjs` + exact float64 & Warp CPU substep audit (`tests/e2e/webgpu_range_audit.py`, **136 runs / 27,625 substep states**: `inv_max = 0`, `I_self_f64 = 0`, `wall_depth_mm = 0.000`, `non_finite = 0`, `gpuErrors = []` across every single run).

### 1. What Clamps Do to High-Speed Wall-Dive Force (Calibration & Clamp Audit)

- **Co-moving frame extreme-velocity plane guard (`solver.js`):** Zeros inward `frame.velocity` on impact substeps (or smoothly glides to 5 mm before wall on single-substep chunks). Galilean invariant — does **not** directly cut force, but hands full `20–64 m/s` into `v_solver`.

- **Default `dt = 1/300 s`, `predictorDatRounds = 8` clamp (`8 × 8.5 mm = 68 mm/substep = 20.4 m/s`):** **Cuts peak wall force severely above 20 m/s** and stretches contact time! Calibration on 50 m/s Gummy (`cal_50_*`): `r=8` gives `36.8 kN` (`-59%`), `r=32` gives `54.1 kN` (`-40%`, coarse `dt=3.33 ms` smears the shock rise), while impact substep splitting (`v * dt_sub <= 34 mm`) converges within `1.9%` (`split=5`: `88.9 kN` / `3ms avg 70.9 kN`, `split=8`: `90.6 kN` / `3ms avg 72.1 kN`).

- **Internal Tet-DAT (`TET_MIN_EPS = 20 µm`):** At `20–64 m/s`, dynamic pressure `0.5 * rho * v^2 = 200–2,048 kPa >> E (25–200 kPa)` (supersonic relative to material P-wave speeds `7.3 / 13.1 / 20.7 m/s`). Peak force therefore obeys the hydrodynamic stopping law `F_peak ~ m * v^2 / L_pose` (nearly material-independent), while material stiffness strongly governs rebound speed (`-5.5 m/s` Jelly vs `-13.3 m/s` Gummy/Rubber at 50 m/s) and contact duration (`28 ms` Jelly vs `13 ms` Rubber).


#### Clamp Comparison (Tuck, Gummy 1.0×, 5.76 kg): Default `dt=1/300, r=8` (CLAMPED) vs Converged Impact-Split (CLEAN)

| Speed | Default `r=8` Peak (kN) | Status | Clean Split (`nSplit`) Peak (kN) | Clean 3.33 ms Avg (kN) | Clamped / Clean | Default `t` / Reb | Clean `t` / Reb | `inv` / `I_f64` |
|---:|---:|---|---:|---:|---:|---|---|---|
| 20 m/s | 12.48 | **CLAMPED** | 16.36 (`s=2`) | 15.79 | 0.76× | 33.3 ms / -4.84 m/s | 28.3 ms / -7.15 m/s | `0` / `0` |
| 30 m/s | 26.38 | **CLAMPED** | 37.52 (`s=3`) | 33.75 | 0.70× | 33.3 ms / -5.41 m/s | 18.9 ms / -10.25 m/s | `0` / `0` |
| 40 m/s | 35.65 | **CLAMPED** | 68.81 (`s=4`) | 55.45 | 0.52× | 36.7 ms / -4.35 m/s | 18.3 ms / -9.51 m/s | `0` / `0` |
| 50 m/s | 41.41 | **CLAMPED** | 109.34 (`s=5`) | 78.19 | 0.38× | 40.0 ms / -3.73 m/s | 15.3 ms / -13.29 m/s | `0` / `0` |
| 64 m/s | 76.31 | **CLAMPED** | 193.63 (`s=7`) | 109.25 | 0.39× | 30.0 ms / -5.51 m/s | 15.2 ms / -11.09 m/s | `0` / `0` |

### 2. Complete 30-Row Tuck Wall-Dive Table (Unclamped Impact-Split, Exact Audited)

Part masses at `1.0×` (`5.763 kg`): `head 2.179`, `torso 1.422`, `pelvis 0.612`, `arm_l 0.382`, `arm_r 0.382`, `leg_l 0.392`, `leg_r 0.392` kg (`1.6×` scales all by `1.6`, total `9.220 kg`).

| Material | Mass | Speed | Peak Force (kN) | 3.33 ms Peak (kN) | Depth (mm) | Contact (ms) | Rebound (m/s) | `inv` | `I_f64` / `I_w` | Clean? | Top Contact Part (kN) | Top Decel Part (kN) | Top Strain Part (`p95`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---:|---|
| Jelly | 1.0× | 20 | **16.66** | 16.35 | 0.00 | 36.7 | -4.94 | 0 | 0 / 0 | CLEAN | `head` (5.4) | `head` (7.8) | `arm_l` (1.00) |
| Jelly | 1.0× | 30 | **37.43** | 33.52 | 0.00 | 28.9 | -5.75 | 0 | 0 / 1 | CLEAN | `head` (12.6) | `head` (18.0) | `arm_l` (1.00) |
| Jelly | 1.0× | 40 | **67.50** | 54.80 | 0.00 | 30.0 | -5.38 | 0 | 0 / 0 | CLEAN | `head` (23.2) | `head` (32.3) | `arm_r` (1.00) |
| Jelly | 1.0× | 50 | **107.47** | 77.49 | 0.00 | 28.0 | -5.52 | 0 | 0 / 0 | CLEAN | `head` (37.6) | `head` (52.2) | `arm_l` (1.00) |
| Jelly | 1.0× | 64 | **191.55** | 107.26 | 0.00 | 25.7 | -6.36 | 0 | 0 / 0 | CLEAN | `head` (59.0) | `head` (85.8) | `pelvis` (2.12) |
| Gummy | 1.0× | 20 | **16.36** | 15.79 | 0.00 | 28.3 | -7.15 | 0 | 0 / 1 | CLEAN | `head` (5.0) | `head` (7.2) | `leg_l` (1.68) |
| Gummy | 1.0× | 30 | **37.52** | 33.75 | 0.00 | 18.9 | -10.25 | 0 | 0 / 0 | CLEAN | `head` (12.3) | `head` (17.5) | `arm_r` (1.15) |
| Gummy | 1.0× | 40 | **68.81** | 55.45 | 0.00 | 18.3 | -9.51 | 0 | 0 / 0 | CLEAN | `head` (22.2) | `head` (30.7) | `arm_l` (1.00) |
| Gummy | 1.0× | 50 | **109.34** | 78.19 | 0.00 | 15.3 | -13.29 | 0 | 0 / 0 | CLEAN | `head` (37.9) | `head` (54.0) | `pelvis` (1.28) |
| Gummy | 1.0× | 64 | **193.63** | 109.25 | 0.00 | 15.2 | -11.09 | 0 | 0 / 1 | CLEAN | `head` (70.1) | `head` (95.4) | `pelvis` (1.19) |
| Rubber | 1.0× | 20 | **17.56** | 16.59 | 0.00 | 23.3 | -6.65 | 0 | 0 / 0 | CLEAN | `head` (5.6) | `head` (8.2) | `leg_r` (1.01) |
| Rubber | 1.0× | 30 | **37.16** | 33.68 | 0.00 | 18.9 | -10.50 | 0 | 0 / 0 | CLEAN | `head` (11.8) | `head` (16.1) | `arm_l` (1.48) |
| Rubber | 1.0× | 40 | **67.86** | 55.78 | 0.00 | 15.8 | -12.41 | 0 | 0 / 0 | CLEAN | `head` (22.1) | `head` (29.9) | `arm_l` (1.11) |
| Rubber | 1.0× | 50 | **107.75** | 78.92 | 0.00 | 13.3 | -13.34 | 0 | 0 / 0 | CLEAN | `head` (36.1) | `head` (48.8) | `leg_r` (1.00) |
| Rubber | 1.0× | 64 | **183.07** | 109.99 | 0.00 | 11.9 | -14.07 | 0 | 0 / 1 | CLEAN | `head` (58.9) | `head` (84.2) | `leg_l` (1.00) |
| Jelly | 1.6× | 20 | **26.61** | 26.23 | 0.00 | 45.0 | -4.09 | 0 | 0 / 0 | CLEAN | `head` (8.8) | `head` (12.6) | `arm_l` (1.00) |
| Jelly | 1.6× | 30 | **60.12** | 53.84 | 0.00 | 35.6 | -4.79 | 0 | 0 / 0 | CLEAN | `head` (20.8) | `head` (29.8) | `arm_r` (1.00) |
| Jelly | 1.6× | 40 | **109.40** | 87.34 | 0.00 | 32.5 | -5.32 | 0 | 0 / 0 | CLEAN | `head` (38.1) | `head` (53.8) | `pelvis` (1.59) |
| Jelly | 1.6× | 50 | **163.89** | 120.73 | 0.00 | 30.7 | -5.39 | 0 | 0 / 1 | CLEAN | `head` (49.3) | `head` (74.3) | `arm_r` (2.02) |
| Jelly | 1.6× | 64 | **309.71** | 171.09 | 0.00 | 29.5 | -5.25 | 0 | 0 / 0 | CLEAN | `head` (98.2) | `head` (142.4) | `torso` (2.97) |
| Gummy | 1.6× | 20 | **26.37** | 25.73 | 0.00 | 30.0 | -6.31 | 0 | 0 / 0 | CLEAN | `head` (8.4) | `head` (12.0) | `arm_r` (1.36) |
| Gummy | 1.6× | 30 | **60.40** | 54.39 | 0.00 | 21.1 | -9.86 | 0 | 0 / 1 | CLEAN | `head` (20.6) | `head` (29.1) | `arm_l` (1.18) |
| Gummy | 1.6× | 40 | **109.60** | 88.18 | 0.00 | 20.8 | -8.60 | 0 | 0 / 0 | CLEAN | `head` (38.4) | `head` (55.6) | `arm_l` (1.00) |
| Gummy | 1.6× | 50 | **179.31** | 125.09 | 0.00 | 18.7 | -9.49 | 0 | 0 / 2 | CLEAN | `head` (63.8) | `head` (88.0) | `torso` (1.15) |
| Gummy | 1.6× | 64 | **298.69** | 172.93 | 0.00 | 17.1 | -10.84 | 0 | 0 / 0 | CLEAN | `head` (107.7) | `head` (149.2) | `pelvis` (1.96) |
| Rubber | 1.6× | 20 | **26.25** | 24.78 | 0.00 | 28.3 | -7.18 | 0 | 0 / 0 | CLEAN | `head` (8.1) | `head` (11.8) | `leg_l` (1.43) |
| Rubber | 1.6× | 30 | **60.54** | 53.88 | 0.00 | 21.1 | -9.45 | 0 | 0 / 0 | CLEAN | `head` (18.9) | `head` (26.4) | `arm_l` (1.50) |
| Rubber | 1.6× | 40 | **108.20** | 88.87 | 0.00 | 14.2 | -19.11 | 0 | 0 / 2 | CLEAN | `head` (36.5) | `head` (51.6) | `arm_r` (1.52) |
| Rubber | 1.6× | 50 | **173.23** | 125.26 | 0.00 | 13.3 | -13.55 | 0 | 0 / 0 | CLEAN | `head` (58.9) | `head` (81.9) | `arm_r` (1.00) |
| Rubber | 1.6× | 64 | **285.49** | 175.19 | 0.00 | 11.4 | -25.19 | 0 | 0 / 4 | CLEAN | `head` (102.5) | `head` (140.6) | `leg_l` (2.09) |

### 3. Pose Comparison & Per-Body-Part Peak Force / Strain (`tuck`, `spread`, `head_first`, `feet_first`)

All 120 rows (4 poses × 5 speeds × 3 materials × 2 masses) passed with `inv_max = 0`, `I_self_f64 = 0`, `depth = 0.000 mm`. Representative per-part breakdown at **Gummy 1.0×, 20 m/s and 50 m/s** (showing `F_contact` = direct wall contact share, `F_decel` = part momentum-stopping force, `peak_G`, `first_touch`, and `strain_p95`):


#### Gummy 1.0× @ 20 m/s — Per-Part Breakdown Across All 4 Poses

| Pose | Wall Peak (kN) | Contact (ms) | Rebound (m/s) | `head` (F_c / F_d / str) | `torso` (F_c / F_d / str) | `pelvis` (F_c / F_d / str) | `arm_l` (F_c / F_d / str) | `arm_r` (F_c / F_d / str) | `leg_l` (F_c / F_d / str) | `leg_r` (F_c / F_d / str) | First-Hit / Top-Contact |
|---|---:|---:|---:|---|---|---|---|---|---|---|---|
| `tuck` | 16.36 | 28.3 | -7.15 | 5.0 / 7.2 / 1.00 | 2.5 / 6.0 / 1.00 | 1.9 / 2.7 / 1.00 | 1.8 / 1.2 / 1.32 | 1.8 / 1.2 / 1.32 | 2.1 / 1.6 / 1.68 | 2.2 / 1.6 / 1.46 | arm_l+arm_r+leg_l+leg_r / `head` |
| `spread` | 23.56 | 18.3 | -6.55 | 8.8 / 7.0 / 1.00 | 5.5 / 5.8 / 0.99 | 2.6 / 2.8 / 0.99 | 1.7 / 2.1 / 0.99 | 1.7 / 2.1 / 0.99 | 1.6 / 1.9 / 0.99 | 1.6 / 1.9 / 0.99 | head / `head` |
| `head_first` | 8.55 | 56.7 | -6.55 | 7.5 / 7.4 / 1.00 | 1.3 / 4.8 / 0.99 | 0.0 / 2.9 / 0.99 | 0.7 / 1.7 / 0.99 | 0.7 / 1.7 / 0.99 | 0.0 / 1.6 / 0.99 | 0.0 / 1.6 / 0.99 | head / `head` |
| `feet_first` | 9.13 | 55.0 | -6.33 | 1.0 / 7.9 / 0.99 | 2.9 / 5.1 / 1.00 | 2.3 / 3.2 / 1.00 | 0.8 / 1.9 / 1.06 | 0.7 / 1.9 / 0.99 | 1.9 / 1.7 / 1.00 | 1.9 / 1.7 / 1.00 | leg_l+leg_r / `torso` |

#### Gummy 1.0× @ 50 m/s — Per-Part Breakdown Across All 4 Poses

| Pose | Wall Peak (kN) | Contact (ms) | Rebound (m/s) | `head` (F_c / F_d / str) | `torso` (F_c / F_d / str) | `pelvis` (F_c / F_d / str) | `arm_l` (F_c / F_d / str) | `arm_r` (F_c / F_d / str) | `leg_l` (F_c / F_d / str) | `leg_r` (F_c / F_d / str) | First-Hit / Top-Contact |
|---|---:|---:|---:|---|---|---|---|---|---|---|---|
| `tuck` | 109.34 | 15.3 | -13.29 | 37.9 / 54.0 / 1.00 | 21.1 / 47.3 / 1.25 | 13.8 / 19.6 / 1.28 | 10.8 / 9.2 / 1.00 | 10.8 / 9.1 / 1.19 | 10.9 / 11.1 / 1.00 | 10.9 / 11.1 / 1.00 | arm_l+arm_r+leg_l+leg_r / `head` |
| `spread` | 170.54 | 12.7 | -12.08 | 61.3 / 47.9 / 1.00 | 38.3 / 44.7 / 1.00 | 18.1 / 21.3 / 1.00 | 13.6 / 14.9 / 1.00 | 13.5 / 15.0 / 1.00 | 12.8 / 13.4 / 1.00 | 12.9 / 13.4 / 1.00 | head / `head` |
| `head_first` | 59.28 | 42.0 | -8.14 | 53.4 / 53.1 / 1.00 | 16.7 / 33.8 / 1.00 | 1.6 / 26.7 / 1.03 | 6.2 / 14.0 / 1.00 | 5.9 / 13.6 / 1.21 | 0.1 / 13.5 / 1.00 | 0.5 / 11.6 / 1.00 | head / `head` |
| `feet_first` | 66.04 | 36.0 | -8.27 | 7.7 / 56.9 / 0.99 | 18.9 / 34.7 / 1.00 | 13.2 / 28.7 / 1.00 | 7.9 / 15.2 / 1.48 | 8.1 / 15.1 / 1.37 | 13.1 / 13.0 / 1.00 | 13.1 / 13.0 / 1.00 | leg_l+leg_r / `torso` |

- **Which part takes the most in each pose (across all 120 rows, gear sizing):**

  - **`head_first`** (lowest wall peak `59.3 kN` at 50 m/s, longest crush `42 ms`): **`head`** hits first and absorbs **87–90% of direct wall contact** (`7.5 kN` at 20 m/s, `53.4 kN` at 50 m/s) while legs take `0.0–0.5 kN` wall contact. **Helmet is critical.**

  - **`feet_first`** (`66.0 kN` at 50 m/s, `36 ms`): **`leg_l` + `leg_r`** hit first (`3.8 kN` combined at 20 m/s, `26.3 kN` at 50 m/s), followed by **`pelvis`** (highest peak G-load `4,784 G` at 50 m/s) and **`torso`** (`18.9 kN`), cutting direct **`head`** wall contact by **6.9×** (`7.8 kN` vs `53.4 kN`), while arms whip forward to highest tensile strain (`1.37–1.48`). **Kneepads/boots protect first contact; pelvis/head still take high internal decel (`56.9 kN` on 2.18 kg head).**

  - **`tuck`** (wall-breaker `109.3 kN` at 50 m/s, `15.3 ms`): curled limbs hit first (`10.0 ms`) and share load across `head` (`37.9 kN`, 35%), `torso` (`21.1 kN`), `pelvis` (`13.8 kN`), and all four limbs (`10.8–10.9 kN` each); highest wall force per unit head risk.

  - **`spread`** (belly flop, highest wall peak `170.5 kN` at 50 m/s, `12.7 ms`, shortest stopping depth `155 mm`): all 7 parts slam simultaneously (`8.7–9.3 ms`), giving highest direct **`head`** slap (`61.3 kN`) and highest arm G-loads (`4,000 G`).


### 4. Moving-Frame Flight (20, 40, 50, 64 m/s, 2.0 s Free Flight vs 0 m/s Rest)

| Speed | Distance (2.0 s) | Shape Diff @ 0.5 s (RMS / Max) | Shape Diff @ 1.0 s (RMS / Max) | Shape Diff @ 2.0 s (RMS / Max) | `inv_max` | `I_self_f64` | Refreshes | Verdict (`< 6 mm`) |
|---:|---:|---|---|---|---|---:|---:|---|
| 20 m/s | 40.00 m (exp 40 m) | 0.000 / 0.000 mm | 0.001 / 0.001 mm | **0.001 / 0.002 mm** | 0 | 0 | 256 | **PASS** |
| 40 m/s | 80.00 m (exp 80 m) | 0.001 / 0.001 mm | 0.001 / 0.002 mm | **0.002 / 0.004 mm** | 0 | 0 | 256 | **PASS** |
| 50 m/s | 100.00 m (exp 100 m) | 0.001 / 0.001 mm | 0.001 / 0.002 mm | **0.002 / 0.004 mm** | 0 | 0 | 256 | **PASS** |
| 64 m/s | 128.00 m (exp 128 m) | 0.001 / 0.002 mm | 0.001 / 0.004 mm | **0.003 / 0.008 mm** | 0 | 0 | 256 | **PASS** |

### 5. Post-Substep XPBD Off vs On Delta & Slow-GPU 50 m/s Wall-Hit Frame Time

#### A. What the Body Loses With Post-Substep XPBD Off (vs Step 8 XPBD On)

| Case | Traj RMS Diff | Bounce COM Y (OFF vs ON) | Vol Ratio Min (OFF vs ON) | Vol Mean (OFF vs ON) | Max Stretch (OFF vs ON) | `J_min` (OFF vs ON) |
|---|---:|---|---|---|---|---|
| `drop_060` | 6.14 mm | 49.6→186.5 vs 49.5→189.2 mm | 0.9458 vs 0.9457 | 0.9959 vs 0.9958 | 2.615× vs 2.637× | 0.00432 vs 0.02129 |
| `wall_10ms` | 82.66 mm | 57→120.3 vs 56.3→113.1 mm | 0.7426 vs 0.7416 | 0.9923 vs 0.9920 | 2.586× vs 2.443× | 0.00092 vs 0.01490 |
| `wall_10ms_jelly` | 445.53 mm | 57.5→119.5 vs 62.4→125.5 mm | 0.3157 vs 0.3166 | 0.9688 vs 0.9680 | 2.566× vs 2.095× | 0.00023 vs 0.00105 |

- **Finding:** Bulk volume preservation is unchanged (`<= 0.001` diff in `vol_min`/`vol_mean`) and `inv_max = 0` holds in both. Turning XPBD off eliminates its artificial `J >= 0.03` boundary stiffening, allowing slightly tighter single-tet compression (`J_min = 0.0009` vs `0.015` on 10 m/s Gummy) and `+6%` (Gummy) to `+22%` (Jelly) larger rebound flop/stretch on violent wall hits; on normal 0.6 m drops the feel difference is negligible (`6.1 mm` RMS, `-2.7 mm` bounce, `-0.8%` stretch).


#### B. Slow-GPU (`?gpuLoad=2`, T5 · 30 Hz = 33.3 ms Budget) Frame Time During a 50 m/s Wall Hit (Apple Metal-3)

| Mode | GPU Mult | Flight Frames p50 (GPU) | Impact Frame Peak (GPU) | Impact Frame Peak (Wall) | Budget Ratio (Impact GPU / 33.3 ms) |
|---|---:|---:|---:|---:|---:|
| `slow2x_T5_50ms_unsplit_r8` | 2.0× | 25.8 ms | **108.4 ms** | **128.6 ms** | 3.25× |
| `slow2x_T5_50ms_unsplit_r24` | 2.0× | 26.3 ms | **118.6 ms** | **149.4 ms** | 3.56× |
| `slow2x_T5_50ms_adaptiveSplit_r16` | 2.0× | 27.3 ms | **206.9 ms** | **271.2 ms** | 6.21× |
| `fast1x_T5_50ms_adaptiveSplit_r16` | 1.0× | 19.6 ms | **151.7 ms** | **209.7 ms** | 4.55× |

- **Finding:** Flight frames at 50 m/s stay inside the 33.3 ms T5 budget (`25.8–27.3 ms` GPU at 2× slow GPU), while the 1–2 frames of peak 50 m/s wall pancake impact spike to `108.4 ms` GPU (`128.6 ms` wall) unsplit and `206.9 ms` GPU (`271.2 ms` wall) with 5× adaptive impact splitting (`151.7 ms` GPU on 1× Metal-3).

---

## Step 11: Impact Hitch Elimination & `docs/RANGE.md` §6 Measures + Six-Stage Calibration (Apple Metal-3)

Implemented GPU-budgeted smooth impact slow-motion (`ImpactSlowMotionPacer` in `client/src/webgpu/range_measures.js`), Morton `tet_part` + canonical `limb_bones` bundle export (`client/src/webgpu/export_weights.py`), GPU per-part Stable Neo-Hookean elastic energy + contact-force reduction (`SHADER_RANGE_MEASURES`), moving kinematic launch surface (`SimParams.pusher` with C1-continuous linear contact extension), and kinematic breakable XY box barrier (`SimParams.barrier` with exact 2D slab DAT clipping and Newton's 2nd-law momentum impulse accumulation). No Range screen, no `?range=1` mode, no air model added.

### 1. Impact Hitch Before vs After (Normal 1× Desktop GPU, Apple Metal-3, 60 Hz = 16.67 ms Budget)

| Speed | Mode | GPU p50 | GPU p95 | **GPU Max** | **Wall Max** | Peak Force (kN) | Total Impulse (N·s) | Min→End `timeScale` | Camera Moved |
|---:|---|---:|---:|---:|---:|---:|---:|---|---|
| **20 m/s** | Before (60 Hz unpaced, `rq=20 mm`, `r=16`) | 13.38 ms | 76.43 ms | **97.19 ms** | **137.10 ms** | 15.75 | 146.0 | 1.000 → 1.000 | false |
| **20 m/s** | **After (60 Hz slow-mo, `rq=8 mm`, `r=8`)** | **7.18 ms** | **11.22 ms** | **15.07 ms** | **16.90 ms** | **15.47** | **156.2** | 0.067 → 1.000 | **false** |
| **40 m/s** | Before (60 Hz unpaced, `rq=20 mm`, `r=16`) | 18.10 ms | 46.08 ms | **217.65 ms** | **271.80 ms** | 66.60 | 282.9 | 1.000 → 1.000 | false |
| **40 m/s** | **After (60 Hz slow-mo, `rq=8 mm`, `r=8`)** | **3.89 ms** | **13.92 ms** | **16.43 ms** | **21.30 ms** | **66.77** | **284.5** | 0.040 → 0.600 | **false** |
| **64 m/s** | Before (60 Hz unpaced, `rq=20 mm`, `r=16`) | 13.12 ms | 38.78 ms | **216.21 ms** | **268.90 ms** | 110.64 | 416.8 | 1.000 → 1.000 | false |
| **64 m/s** | **After (60 Hz slow-mo, `rq=8 mm`, `r=9`)** | **3.45 ms** | **13.30 ms** | **15.81 ms** | **17.40 ms** | **130.30** | **421.5** | 0.025 → 0.800 | **false** |
| **50 m/s** | Before (T5 30 Hz, `rq=20 mm`, `r=16`) | 22.73 ms | 35.58 ms | **230.40 ms** | **316.20 ms** | 70.04 | 332.9 | 1.000 → 1.000 | false |
| **50 m/s** | **After (60 Hz slow-mo, `rq=8 mm`, `r=9`)** | **2.95 ms** | **12.86 ms** | **19.05 ms** *(impact max 15.58 ms)* | **21.40 ms** | **98.96** | **339.7** | 0.033 → 0.800 | **false** |

- Peak GPU frame time drops **6.4×** at 20 m/s (`97.19 → 15.07 ms`), **13.2×** at 40 m/s (`217.65 → 16.43 ms`), and **13.7×** at 64 m/s (`216.21 → 15.81 ms`), bringing every frame at 20, 40, and 64 m/s inside the 16.67 ms 60 Hz GPU budget while keeping converged unclamped forces (`15.47` vs `15.75 kN` at 20 m/s, `66.77` vs `66.60 kN` at 40 m/s, `130.30 kN` converged at 64 m/s) and zero camera movement.

### 2. Section 6 Measures & Real Moving-Surface Launches (`docs/RANGE.md` §5–§6)

- **GPU vs CPU tet elastic energy check:** `gpu = 41.019 J`, `cpu = 41.019 J`, `maxPartRelErr = 6.585e-7` across all 7 body parts.
- **Real moving-surface launches (Sling `1.80 m` vs Spring Cannon `0.30 m`):**

| Launch | Stroke (m) | Target → Exit Speed (m/s) | Peak Force (kN) | `torso` 50 ms (J/kg) | `pelvis` 50 ms (J/kg) | `head` 50 ms (J/kg) | Peak 33 ms Limb Tear |
|---|---:|---|---:|---:|---:|---:|---:|
| `sling_14_tuck` | 1.80 | 14 → 14.17 | 1.90 | 9.2 | 8.1 | 4.1 | 1.087 |
| `sling_20_tuck` | 1.80 | 20 → 20.22 | 3.26 | 13.1 | 15.1 | 7.2 | 1.120 |
| `sling_26_tuck` | 1.80 | 26 → 27.26 | 177.86 | 26.5 | 17.2 | 19.2 | 1.108 |
| `cannon_18_tuck` | 0.30 | 18 → 16.62 | 231.22 | 22.1 | 14.4 | 16.2 | 1.274 |
| `cannon_26_tuck` | 0.30 | 26 → 21.99 | 162.28 | 55.1 | 33.8 | 24.7 | 1.300 |
| `cannon_30_tuck` | 0.30 | 30 → 26.66 | 141.53 | 65.3 | 43.4 | 25.6 | 1.257 |
| `cannon_34_tuck` (Gummy) | 0.30 | 34 → 26.91 | 203.43 | 53.8 | 50.9 | 26.0 | 1.176 |
| `cannon_34_rubber` | 0.30 | 34 → 30.57 | 247.75 | 80.3 | 45.8 | 46.1 | 1.089 |
| `cannon_42_tuck_34exit` (true >34 m/s exit) | 0.30 | 42 → 40.90 | 236.59 | **285.9** | **107.4** | **100.1** | **2.045** |

- **Kinematic box barrier tests (`preBreakPen = 0.000 mm` on all runs):**
  - `bar_vert_weak_bounce` (12 m/s vs `95 N·s`): `J = 89.71 N·s < 95` → `broke = false`, rebounds `-1.12 m/s`, whole.
  - `bar_vert_break_punch` (26 m/s vs `95 N·s`): `J = 95.86 N·s` → clears on exact substep, punches through at `vOut = 9.37 m/s`.
  - `bar_horiz_glass_break` (-18 m/s dive vs `55 N·s` horizontal glass roof): `J = 57.08 N·s` → clears on exact substep, dives through at `8.29 m/s`.
  - `st6_chain_34_two_bars` (34 m/s vs `55 N·s` then `110 N·s`): breaks Barrier 1 (`vOut = 24.32 m/s`), flies across gap, breaks Barrier 2 (`J = 112.98 N·s`), exits at `14.01 m/s`.

### 3. Six-Stage Key Hits & Recommended Real-Solver Calibration (`>= 20%` Clear Bands)

- **Key questions answered on the real solver:**
  1. **Square Helmet 1 hit into Brick Wall (dv `3.0 kN`):** On Gummy (`E = 80 kPa`), a 26 m/s square dart with Helmet 1 (`1.15×` mass) delivers **`19.96 kN` peak / `130.94 N·s` impulse** (easily breaking a `3.0 kN` or calibrated `115 N·s` brick wall, `vOut = 6.24 m/s`) with `head50 = 17.1 J/kg`, `torso50 = 49.6 J/kg`, `tear = 1.431` (far below the dv `85 * 1.6 = 136 J/kg` head limit — in fact bare dv `85 J/kg` is too high to ever KO Boop's head even at 34 m/s where `head50 = 42.2 J/kg`). At the **same 26 m/s**, a **crooked hit** (`crookedArmX`) reaches **`tear = 1.752`** (real limb pop!), and a **too-hard 30 m/s** hit reaches **`torso50 = 120.9 J/kg`** (real KO!).
  2. **Full `0.30 m` Cannon charge with no chest pad:** At piston end speed `34 m/s`, soft-body wave lag (`c_p ≈ 14.1 m/s`) yields `26.9 m/s` Gummy / `30.6 m/s` Rubber exit with `torso50 = 53.8–80.3 J/kg` (below dv `95 J/kg`). Driving the `0.30 m` barrel hard enough to truly eject Gummy Boop past `34 m/s` (`cannon_42_tuck_34exit`) spikes `torso50` to **`285.9 J/kg`** (3.0× above dv `95 J/kg` → barrel KO). Lowering the bare torso limit to **`55 J/kg`** makes Cannon 2 (`55.1`) borderline and Cannon 3 (`65–286 J/kg`) reliably KO bare in the barrel while Chest Pad 1/2 (`88 / 132 J/kg`) protect Boop cleanly.
  3. **Stage 5 Material note:** `MATERIAL_PRESETS.dough` (`E = 400 kPa`, `dampingRate = 0`) currently skips vertically (`endVy = +3.70 m/s`) identically to `Rubber` (`+3.68 m/s`, vs `Gummy +2.00 m/s`); Stage 5 needs positive `dampingRate` on Dough so Dough stops dead as designed.

- **Recommended real-solver bare limits (keeping `docs/RANGE.md` gear factors `[1.0, 1.6, 2.4]`):**
  - **50 ms Crush bare limits (J/kg):** `head: 24`, `torso: 55`, `pelvis: 52`, `legs: 38`, `arms: 36` *(vs dv `85 / 95 / 95 / 65 / 55`)*.
  - **33 ms Held Tear bare limits:** `arms: 1.65`, `legs: 1.70` *(vs dv `1.70 / 1.75`)*.

| Stage | Rig / Barrier | `RANGE.md` dv | Real-Solver Barrier Need (`J_need` / `F_peak`) | Gear Expected | Safe Fail | Measured Clear Band | Band Width |
|---|---|---:|---|---|---|---|---:|
| 1 | Cardboard Door | 1.2 kN | **`78 N·s`** (`~5.5 kN`) | Bare | 10 m/s (`74 N·s`) | **12–16 m/s** (tuck) | **33%** |
| 2 | Skylight Drop (Glass) | 1.8 kN | **`88 N·s`** (`~7.5 kN`) | Bare | ≤11 m/s dive | **13–18 m/s** (tuck dive → spread land) | **32%** |
| 3 | Bullseye Bell + Backstop | 0.5 kN | **`28 N·s`** (`~2.5 kN`) | Bare / H1 | <10 m/s | **11–16 m/s** (≥18 m/s KO on backstop) | **37%** |
| 4 | Brick Wall + Backstop | 3.0 kN | **`115 N·s`** (`~16–20 kN`) | Helmet 1 | ≤18 m/s (`≤112 N·s`) | **22–28 m/s** square (crooked pops at 26, KO at 30) | **24%** |
| 5 | Skip & Dunk (Wood Shutter) | 2.4 kN | **`92 N·s`** (`~11–14 kN`) | H1 + Rubber | ≤15 m/s | **18–26 m/s** (Rubber skip + break) | **36%** |
| 6 | The Big Wall (Glass / Timber / Big Brick) | 1.6 / 2.8 / 3.8 kN | **`55 / 110 / 140 N·s`** (`~10 / 18 / 24 kN`) | H2 + Ch2 + K2 | <24 m/s | **25–32 m/s** (bare 34 m/s KO+tear 2.89×) | **25%** |

- **Exact float64 CPU Audit (`tests/e2e/webgpu_range_stage_audit.py`):** **PASS** across all 8 dumped runs / **952 states** (`after_60hz_rq8_{20,40,64}ms`, `sling_26_tuck`, `cannon_34_tuck`, `bar_vert_break_punch`, `bar_horiz_glass_break`, `st6_chain_34_two_bars`): **`inv_max = 0`**, **`I_self_f64 = 0`**, **`wall_pen_mm = 0.0000`**, **`non_finite = 0`**, **`gpuErrors = 0`**.

---

## Step 12 — RTX 4080 SUPER Slow-Tick Root Cause, Non-Kicking Graceful Adaptation & `GPUDevice.lost` Survival

### 1. Live Build Comparison & Exact Reproduction on RTX 4080 SUPER

- **Live `main 88d117c` (`web-preview-bcff61048f32`) vs `webgpu-range`:** Live GitHub Pages served the exact same WebGPU worker, solver, shaders, FP16 weights (`nedo_weights_f16.bin`, HTTP 200), and settings (`useF16 = true`, adapter `"nvidia lovelace"` via `powerPreference: "high-performance"`).
- **Reproduced on real Windows 11 Chrome (`2000×994`, 165 Hz monitor, RTX 4080 SUPER):** Plain idle and repeated grab-and-toss play hit **`0.33×–0.48×` real time** (`9.9–14.4 ticks/s`, `wall p50 = 69–99 ms`, `gpu p50 = 20.3 ms`) and triggered the `too_slow` kick-out overlay on first try.
- **Root causes (isolated via D3D12/Dawn ablation):**
  1. **D3D12/Dawn indirect-dispatch cliff (primary cause of `0.48×`):** `T0 (5×10)` took `wall = 22.1 ms` (`gpu = 18.1 ms`) on RTX 4080 SUPER, causing `WebGpuAdaptiveController` to step down into `T1..T5`, which enabled adaptive-K (`dispatchWorkgroupsIndirect` on every gated pass) and doubled substeps/tick to `10` at `T4/T5` (~2,190 indirect dispatches/tick). Chromium Dawn/D3D12 inserts per-call indirect-argument validation (~18 µs/indirect even when dispatch count is 0), adding `15.8 ms` (isolated) to `40–75 ms` (shared `GpuMain`) of pure CPU/IPC stall per tick — making stepping "down" to `T5` *slower* than `T0` and trapping the 4080 SUPER until `too_slow` kicked the player out.
  2. **`BM = 32` wave-tail stall on 80-SM desktop GPU:** `nn_update` at `BM = 32` launched only 94 workgroups across 80 SMs (second wave 17% full); switching non-Apple GPUs to `BM = 16` (188 workgroups) cut `nn_update` by **33%** (`0.197 → 0.131 ms`).
  3. **165 Hz WebGL2 contention + Windows `setTimeout(1)` oversleep:** On a 165 Hz monitor (`2000×994`), Three.js WebGL2 + `PCFSoftShadowMap` rendered at 155–165 FPS (~105 redundant shadow-map frames/s above the 60 Hz physics stream) on Chromium's shared `GpuMain` thread, and `setTimeout(1)` / `setTimeout(2)` hit Windows timer coalescing.
  4. **Missing `GPUDevice.lost` recovery:** No `device.lost`, `uncapturederror`, or tick-error recovery existed, so a driver TDR permanently froze the page.

### 2. Changes Shipped

- `client/src/webgpu/shaders.js`, `client/src/webgpu/solver.js`: Added `nnBm` (`BM = 16` on non-Apple desktop GPUs, keeping `BM = 32` on Apple Metal-3).
- `client/src/webgpu/webgpu_hub.js`, `client/src/webgpu/webgpu_worker.js`:
  - Replaced adaptive-K tiers with direct-dispatch `WEBGPU_ADAPT_TIERS` (`T0 60Hz 5×10`, `T1 60Hz 5×6`, `T2 60Hz 5×4 + 0.85×`, `T3 30Hz 10×4 + 0.75×`, `T4 30Hz 10×3 + 0.67×`, `T5 30Hz 6×3 0.6×`, `T6 30Hz 4×3 0.4×`) with `predictorDatRounds = 2` on `T1..T6`, `queryRadius = 0.016`, cold-boot warmup, jitter-tolerant step-up recovery, and Windows-safe deadline pacing.
  - Removed the `too_slow` kick-out permanently: slow machines degrade smoothly through iterations → WebGL2 render scale → quiet non-blocking slow-motion pill and stay playable.
  - Added full `GPUDevice.lost` / `uncapturederror` / tick-error recovery: caches bundle + last finite positions, recreates WebGPU device + solver + material/gravity/pins automatically, and falls back to a plain one-click `Restart Solver` overlay only if auto-recovery fails.
- `client/src/webgpu_boot.js`, `client/webgpu.html`: Paced Three.js `animate()` rAF to `<= 60 Hz` (`14.0 ms` floor, untouched on 60/120 Hz displays), hooked `StudioScene.prototype.render/resize` for real WebGL2 backbuffer scaling (`renderScale` + `1.25×` DPR cap on `> 1.5M px` windows) + `webglcontextlost` `preventDefault()`, replaced `#webgpu-too-slow` with `#webgpu-auto-slowmo` quiet pill + `#webgpu-device-lost` recovery modal.

### 3. Before vs After Measurements (Idle + Continuous Grab-and-Toss Play)

| Machine & Browser | Window | Before (Live `88d117c`) | After (`webgpu-range`) | Tick p50 / p95 | GPU p50 / p95 | Scale / FPS | Kickouts / Errors |
|---|---|---|---|---:|---:|---|---|
| **RTX 4080 SUPER · Chrome** | `2000×994` | `T5 · 0.33–0.48×` (`69–99 ms`), **kicked out** | **`T2 · 60Hz 5×4`, `1.00×`** (min `0.99×`) | **9.7 / 14.1 ms** | **5.90 / 6.75 ms** | `0.85×` / `50.4–55` | **0 / 0** |
| **RTX 4080 SUPER · Chrome** | `1280×720` | `T5 · 0.59×` (`55 ms`) | **`T2 · 60Hz 5×4`, `1.00×`** (min `0.98×`) | **9.6 / 13.9 ms** | **5.90 / 6.42 ms** | `0.85×` / `55.0` | **0 / 0** |
| **RTX 4080 SUPER · Edge** | `2000×994` | `T5 · ~0.48×`, **kicked out** | **`T2 · 60Hz 5×4`, `1.00×`** (min `0.99×`) | **10.3 / 17.2 ms** | **5.83 / 6.55 ms** | `0.85×` / `53.6` | **0 / 0** |
| **RTX 4080 SUPER · Edge** | `1280×720` | `T5 · ~0.59×` | **`T2 · 60Hz 5×4`, `1.00×`** (min `0.99×`) | **11.0 / 19.8 ms** | **6.29 / 7.93 ms** | `0.85×` / `51.7` | **0 / 0** |
| **Apple Metal-3 (`m6`) · Chromium** | `2000×994` | — | **`T1 · 60Hz 5×6`, `1.00×`** (min `0.99×`) | **10.8 / 12.1 ms** | **9.09 / 10.11 ms** | `1.00×` / `60.0` | **0 / 0** |
| **Apple Metal-3 (`m6`) · Chromium** | `1280×720` | — | **`T1 · 60Hz 5×6`, `1.00×`** (min `1.00×`) | **11.2 / 11.8 ms** | **9.58 / 10.02 ms** | `1.00×` / `60.0` | **0 / 0** |

- **Adaptation + real `GPUDevice.lost` E2E (`tests/e2e/webgpu_recovery_verify.cjs`, `allPass = true` on both RTX 4080 SUPER and Apple Metal-3):**
  - Under `?gpuLoad=10`: steps smoothly to `T6 (0.4×)`, scales WebGL2 backbuffer to `704×396` (`0.55×`), displays quiet `#webgpu-auto-slowmo` pill, keeps ticking (`tooSlowShown = false`). Removing load climbs cleanly back up to full real-time (`T4` on 4080 SUPER, `T3` on Metal-3, `autoSlowMo = false`).
  - Calling real `device.destroy()` (`simulateDeviceLoss()`): `deviceLostCount = 1`, `deviceRecoveredCount = 1`, `deviceLostShown = false`, `+57` frames on RTX 4080 SUPER (`rt = 1.02×`) and `+54` frames on Metal-3 (`rt = 1.02×`), `0` console errors.
- **Node unit tests (`tests/e2e/test_webgpu_hub_protocol.mjs`, `tests/e2e/test_webgpu_range_measures.mjs`):** `9/9 PASS` (including direct-dispatch tier invariants, non-kicking adaptation, step-up recovery under jitter, and `WebGpuPort` device-loss auto + one-click manual restart fallback).




