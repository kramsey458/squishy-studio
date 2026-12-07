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
