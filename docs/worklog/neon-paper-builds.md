# Worklog: Neon Paper Builds (Paper 15 FoleyAutomatic & Paper 17 Phong Deformation)

Date: 2026-12-06
Owner: `neon-client`

---

## Summary

Implemented both paper-program client builds from first principles (equations only, zero copied code):

1. **Build 1 — Boop's Voice of Matter, Complete (Paper 15: FoleyAutomatic, van den Doel, Kry & Pai 2001)**
   - Exact triangle-barycentric mode-shape blending ("audio-texture") over Boop's surface (`client/src/modal_gains.js`).
   - Continuous sliding & rolling contact sound (`client/src/contact_sound.js` + `client/src/modal_synth_core.js`): synthetic `1/f^beta` fractal noise through a speed-scaled 2-pole reson bandpass and rolling low-pass filter, fed through the exact same coupled-form modal resonator bank with click-free audio-rate gain slewing (`tau = 12 ms`).
   - Two-rate dynamics-force vs audio-force split (`ContactSoundTracker`): suppresses 60 Hz per-tick resting/sliding `impact` re-strikes while deriving tangential slip speed, rolling speed, and normal force from protocol v1 data (`SNAPSHOT.pos` local patch velocity + `impact` events + room planes).
   - Hard-hit micro-collision bursts within `15 ms` on Rubber and frosted surfaces (Paper 15 §4.1) and dynamic active mode budget (`setActiveModes`, Paper 15 §2).

2. **Build 2 — High-Resolution Phong Embedded Skin (Paper 17: Doug L. James 2020)**
   - Offline generator `assets/boop/build_phong_skin.py` produces a 2-level Loop-subdivided fine skin (**48,832 triangles, 24,418 vertices**) embedded in Boop's **12,660 rest tetrahedra** with exact affine barycentric weights (`max_rest_recon_err = 1.12e-16 m`), Chandrashekar-Garg linear-reproducing cell-to-vertex weights (`w_nnz = 65,920`, adaptive regularisation on boundary vertices, zero NaN), and strictly positive `K = 24` Maximum-Entropy barycentric interior reconstruction weights (`1,528` protocol v1 surface vertices -> `1,476` interior vertices, convex-hull guaranteed so sharp floor contact kinks never invert boundary tets). Packed into `client/assets/boop_phong_skin.bin` (**2.44 MB**, well under the 20 MB limit).
   - Pure zero-allocation engine `client/src/phong_skin.js` + WebGL2 GPU vertex shader in `client/src/scene.js` packing `uPhongRestTex` (`64x48 RGBA32F`, static), `uPhongPosTex` (`64x48 RGBA32F`), `uPhongGradTex` (`192x48 RGBA32F`), and `uPhongVAttrTex` (`64x48 RGBA8`) — `196 KB` dynamic upload per frame — plus a matching `customDepthMaterial` for high-res soft shadows, a positive-determinant neighbor guard (`det(F_e) > 0.08`) preventing inverted-tet dark patches during extreme stand-in folds, and the **Paper 17 + Paper 01 twist**: `SKIN_WAVES_GLSL` runs directly per fine 48k vertex with a sharper `1.2 cm` regularisation radius (`0.48x` coarse `2.5 cm`).
   - **Tear & multi-body solution:** Live protocol v1 scenes seamlessly fall back to the coarse `skinMesh` whenever topology changes (`nVerts !== 1528`, `interiorIndexCount > 0`, `n_pieces > 1`, `BODY_FLAG.TORN`) or `n_bodies > 1`, and automatically re-engage Phong fine skin after `heal` or `reset`. `PhongSkinDeformer.updateFromFullPositions()` also tracks per-tet tear masks when volumetric piece IDs are provided.
   - Shipped behind `#set-sense-phong` ("High-Res Phong Skin") in the Settings panel (**ON by default** after helper-computer real-GPU run held 60.00 FPS with 0 console errors; gated by `sensesSettings.phongSkin` and URL `?phong=0|1`).

---

## Build 1 Gate Measurements (Node, Offline 48 kHz)

Test suite: `tests/e2e/test_contact_sound.mjs` (7/7 pass).
Playable WAV proofs written to `tests/e2e/out/`:
- `contact_gummy_slide.wav` (2 s 60 Hz per-tick drag on Gummy)
- `contact_dough_drag.wav` (2 s 60 Hz per-tick drag on Dough)
- `contact_roll_rumble.wav` (slow roll rumble across modes)
- `contact_all_senses_mix.wav` (all senses on simultaneously through soft limiter)

| Gate | Requirement | Measured Result | Status |
|---|---|---|---|
| Barycentric gain continuity | Exact on vertices/edges, smoother than nearest-vertex | Edge midpoint err `< 1e-4`; max step jump `< 0.25x` nearest-vertex | **PASS** |
| Click-free contact jump | No clicks on abrupt position jump | Steady `max\|dx\| = 0.00276`, teleport jump (foot->belly->head->hand) `max\|dx\| = 0.00449` (`< 0.05` bound) | **PASS** |
| Monotonic speed scaling | RMS & centroid rise with speed | Speed `[0.1, 0.3, 1.0, 2.0] m/s` -> RMS `[0.0124, 0.0160, 0.0165, 0.0171]`; centroid `[212.2, 259.0, 286.6] Hz` over `[0.1, 0.3, 1.0]` | **PASS** |
| Monotonic force scaling | RMS rises with normal force | Force `[10, 30, 60, 120] N` -> RMS `[0.0054, 0.0113, 0.0176, 0.0264]` | **PASS** |
| Resting contact silence | Silent for `v < 0.02 m/s` | `v = 0.015 m/s` -> `peak = 0.0`, `0 NaN` | **PASS** |
| Post-contact silence (100 ms) | Silent within 100 ms after contact ends | Tail `[+100..+250 ms]` RMS: Jelly `-144.8`, Gummy `-173.6`, Rubber `-159.7`, Dough `-184.5 dBFS` | **PASS** |
| 60 Hz per-tick buzz check | `60 Hz +- 2 Hz < -40 dB` of total | Gummy `-46.43 dB` (`centroid 358.3 Hz`), Dough `-41.12 dB` (`centroid 280.0 Hz`); rolling rumble `73.6 Hz` | **PASS** |
| All senses + soft limiter | Peak `< 0 dBFS`, `0 NaN` | Peak `0.7829` (`-2.13 dBFS`), RMS `0.3269`, `0 NaN` | **PASS** |
| AudioWorklet CPU cost | `< 10%` of 48 kHz quantum (`266.7 us`) | Best of 5 (2,000 quanta active contact + strikes): **34.66 us / quantum (1.30%)** | **PASS** |

---

## Build 2 Gate Measurements (Node CPU + Helper Computer GPU)

Test suite: `tests/e2e/test_phong_skin.mjs` (5/5 pass).

### CPU Gates (Node)

| Gate | Requirement | Measured Result | Status |
|---|---|---|---|
| Fine skin geometry & size | 30k–60k tris, `< 20 MB` | `48,832` tris, `24,418` verts, `2.44 MB` (`client/assets/boop_phong_skin.bin`) | **PASS** |
| Linear/affine reproduction | Round-off error | Full 3,004: `maxErr = 8.46e-8 m`, `normErr = 3.33e-6`; surface-only Max-Entropy recon: `L2 = 2.83e-6 m` | **PASS** |
| Smooth bend L2 vs linear | `>= 2x` better than linear | Linear `0.0249 mm` vs Phong `0.0049 mm` (**5.11x better**) | **PASS** |
| Smooth twist L2 vs linear | `>= 2x` better than linear | Linear `0.0455 mm` vs Phong `0.0106 mm` (**4.29x better**) | **PASS** |
| Pinch Kelvinlet L2 vs linear | `>= 2x` better than linear | Linear `0.0969 mm` vs Phong `0.0215 mm` (**4.50x better**) | **PASS** |
| Normal continuity across tet faces | Continuous across tet faces | Shared-tet-face `F_bar` normal jump: `2.54e-16`; shader vs geometric Phong normal: `0.18 deg` mean | **PASS** |
| Per-frame CPU cost | `< 1.0 ms` in Node (best of 5), `0 NaN` | Full-3004: **0.328 ms**; surface-1528 + Max-Entropy recon + GPU texture pack: **0.389 ms** | **PASS** |

### Real-GPU Verification (Helper Computer, Metal Chromium WebGL2)

Script: `tests/e2e/verify_phong_skin_mac.cjs` against live `python -m server --backend toy`.
Artifacts fetched to `tests/e2e/out/phong_gpu_report.json` and `tests/e2e/out/filmstrip_phong_squash.png`.

| Metric | Coarse Skin OFF (3,052 Boop tris) | Phong Fine Skin ON (48,832 Boop tris) | Status |
|---|---|---|---|
| Scene triangles rendered | `12,506` | `56,518` | **PASS** |
| Draw calls | `49` | `44` | **PASS** |
| Frame time mean / p50 / p95 (120 frames) | `16.666 / 16.7 / 16.7 ms` | `16.667 / 16.7 / 16.8 ms` | **PASS (60.00 FPS)** |
| Phong JS CPU update mean / p95 | `0.0 ms` | `0.865 / 1.1 ms` | **PASS** |
| Multi-body fallback & reset recovery | — | `multiBodyActive: false` (`multi_body`) -> `recoveredActive: true` | **PASS** |
| Paper 15 AudioWorklet live load | — | `modalWorkletLoaded: true`, `modalReady: true`, `restingEventsSuppressed: 17` | **PASS** |
| Console / page / client errors | `0` | `0` | **PASS** |
| Close-up squash filmstrip (5 panels) | Panel 4 coarse peak squash | Panels 1–3 & 5 Phong (rest, drop, peak squash, rebound + waves): zero black/inverted normals, glassy smooth silhouettes | **PASS** |

**Bugs caught and fixed during real-GPU verification:**
1. **`AudioWorkletGlobalScope` top-level `TextEncoder` crash:** `contact_sound.js` originally imported `protocol.js`, which instantiates `TextEncoder`/`TextDecoder` at module scope (absent in Chromium `AudioWorkletGlobalScope`), silently causing `modalWorkletLoaded: false`. Fixed by removing the `protocol.js` import from `contact_sound.js` (using local constants), verified `modalWorkletLoaded: true` on the next Metal Chromium run.
2. **Inverted-tet dark patches under extreme floor squash:** Negative quadratic-MLS interior weights + discontinuous `detF < 0` normal sign flip produced sharp brown/black normal patches on Boop's squashed belly/hips. Fixed by switching interior reconstruction to strictly positive Maximum-Entropy barycentric weights (`w_j > 0`, convex-hull guaranteed) and skipping `det(F_e) <= 0.08` collapsed tets when averaging `F_i` on the CPU; verified visually on the 5-panel squash filmstrip (zero dark artifacts).

---

## Protocol v1 Gap & Board Issues

- **Opened board issue #16 to `fable`**: exact v1-compatible trailing `EventRecord` / extension fields requested for future solver fidelity:
  - `EVENT_TYPE.IMPACT`: separate `v_normal`, `v_tangent`, `roll_speed`, `impulse_tangent`, `contact_area`.
  - Optional `SNAPSHOT` extension section: interior vertex positions (650 layer-1 or 1,476 all interior) to upgrade live Phong deformation from `1.34–1.37x` (surface-only) to full `4.29–5.85x`.
- **Addressed board issue #14** (owner's still-camera rule): verified commit `bbd655a` defaults stay intact (`cameraShake: false`, `#set-camera-shake` unchecked) and documented the standing rule in `docs/FEEL.md` §6.1.
- **Web preview verification**: `python scripts/build_preview.py` -> `53 files, 5.05 MB -> dist/preview`, including `boop_phong_skin.bin`, `modal_gains.js`, `contact_sound.js`, and `phong_skin.js`.
