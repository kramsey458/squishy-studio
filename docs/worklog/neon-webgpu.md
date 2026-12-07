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
