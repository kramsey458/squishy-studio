# Worklog — Visceral Matter, Physical Nail & Force-Sensitive Hand (`ToyBackend` CPU Stand-In)

> **Scope & Honesty Note:** All physics changes below live in `server/toy_backend.py`, which is the **CPU stand-in** (multi-cluster symplectic viscoelastic shape matching) used for preview, interaction prototyping, and regression tests — **not** the real NeDO GPU solver. No protocol v1 wire format changes were made, and the owner's standing still-camera rule (no default camera shake, kick, zoom, or tilt) is untouched.

## Summary of Changes

### 1. Goal 1 — Visceral, Violent Matter (`server/toy_backend.py`)
Replaced the previous 8-cluster 1st-order overdamped PBD step (which damped ~90% of elastic energy inside a single 16.7 ms frame and produced almost zero sideways bulge) with an **11-cluster (10 anatomical sub-clusters + 1 global cluster) second-order symplectic viscoelastic shape-matching solver**:

- **Fused single-SGEMM cluster projection (`W_fused_presets`):** Precomputed per-preset weight matrices combine the 10 anatomical sub-clusters (`head`, `torso`, `left/right ears`, `left/right arms`, `left/right legs`, `belly`, `back`) and global frame into one BLAS matrix multiply per substep, keeping single-threaded CPython tick cost within `+8.3%` of baseline.
- **Conservative Neo-Hookean Lamé volume preservation:** Singular values of each cluster's deformation gradient target `S_target = clip(1 + lame_nu * (1 - J) / S, 0.72, 1.36)`, derived from a scalar volumetric potential so flattening along an impact normal drives genuine sideways bulge with zero curl and zero energy pumping.
- **Per-preset material separation & calibrated ring times:**
  - Passive exponential deformation damping (`damp_mul * 2.3026 / ring_time`) preserves 100% of rigid translation and parallel-axis-bounded angular spin while tuning pure elastic ring times directly to the 4 presets: **Jelly 1.95 s**, **Gummy 0.92 s**, **Rubber 0.65 s**, **Dough 0.12 s** (with Dough viscoelastic plasticity memory `plastic_F` that holds dents and creeps back slowly).
- **Anatomical ragdoll whip, traveling wave & skin cohesion:**
  - Vectorized symmetric mass-weighted bone links (`bone_scatter`) couple head, torso, ears, arms, and legs so limbs trail on acceleration and whip past on abrupt stops.
  - Cluster-graph traveling wave (`wave_vel`) propagates impact ripples across the body (`16.7–33.3 ms` front-to-back lag).
  - Hydrostatic radial splat spread on floor/wall contacts + 1-pass `nbr4` deformation-field skin cohesion (engaged when `err_max > 0.055`) eliminates inverted skin creases during deep 65–80% wall splats.
  - Critically-damped standing leg-muscle support (`k_stand = 900`, `c_stand = 60`, active only when upright, grounded, and not dazed) holds idle Boop cleanly at `0.391 m` (2.1% gravity sag) with zero pogo-sticking.
- **Heavier props & real momentum transfer:** Raised `speed_cap` to `15.0 m/s`, tuned prop masses (`ball 0.85 kg`, `crate 2.4 kg`, `bowling_ball 7.5 kg`, `bat 3.2 kg`), and added reduced-mass 2-body collision impulses with bowling-ball body wrap and kinematic bat follow-through knockback. (Prop aim/spawn/release functions owned by the phone-preview session were left untouched.)

### 2. Goal 2 — Physical Nail (`server/toy_backend.py`, `client/src/gizmos.js`, `client/src/hud.js`)
- **Server (`server/toy_backend.py`):** Placing a nail pins a Gaussian flesh neighborhood (`r = 0.068 m`) to the clicked world point (snapping onto a room wall/floor/ceiling when within `6 cm`). Clicking near an existing nail head removes it. While pinned, Boop hangs under gravity and stretches taut; elastic tension load `||goal[v0] - pin.target|| / break_dist` drives vertex stress whitening (`vattr[:, 3]`) and `tear_progress`. Exceeding the preset break threshold (`0.38 / 0.42 / 0.40 / 0.34 m`) rips the nail out with a recoil wave and emits existing protocol v1 events (`EV_TOOL(tool=2, b=1)` + `EV_IMPACT(3.6 N·s)`).
- **Client (`client/src/gizmos.js`, `client/src/hud.js`):**
  - Replaced the generic pin dot with a zero-allocation 3D steel nail marker (head, crimson washer, tapered spike oriented to the nearest room plane), taut amber-to-crimson strain cord that thins under load, and quivering head + pulsing crimson stress ring above 35% tension.
  - Renamed the Pin tool label to **`Nail`** and added a concise one-line HUD hint pill when selected (`Nail: click Boop to nail to a spot · grab & yank hard to rip free · click nail to remove`).

### 3. Goal 3 — Force-Sensitive Hand (`server/toy_backend.py`)
- **World-space pointer velocity tracking (`_pointer_hist`, `_update_pointer_vel`):** Tracks pointer motion over the last 80–120 ms.
- **Speed-scaled Grab & Release:** Grab spring stiffness and velocity feedforward scale up smoothly with cursor speed (using an implicit denominator that stays unconditionally stable at 20/30/60 Hz). Body throws use a dedicated `_compute_body_release_vel` (80–120 ms window + flick gain up to `15 m/s`), so gentle drags stay precise while fast flicks launch Boop at `10–14+ m/s`.
- **Speed-scaled Poke / Slap, Bat & Fan:** Poke impulse scales with cursor speed at contact (plus hold-and-swipe slap), turning slow touches into gentle nudges (`0.20 m/s` COM, `2.3%` deform) and fast swipes into body-ripple slaps (`8.68 m/s` COM, `54.8%` deform). Kinematic bat swing and fan gust follow the same velocity scaling.

---

## Measured Before vs After (`tests/server/measure_visceral.py`)

Benchmarks executed in single-threaded CPython (`OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, 5 substeps/tick). Raw JSON artifacts: `tests/e2e/out/visceral_before.json` and `tests/e2e/out/visceral_after.json`.

### Tick Cost (Single-Threaded CPython, Active Body + Prop)
| Metric | Before | After | Delta | Budget |
|---|---:|---:|---:|---|
| Mean tick | `1.825 ms` | **`1.976 ms`** | `+8.3%` | `<= +15%` (`2.099 ms`) |
| Median (`p50`) | `1.763 ms` | **`1.858 ms`** | `+5.4%` | — |
| `p95` | `2.764 ms` | **`2.956 ms`** | `+6.9%` | — |

### Pure Material Elastic Ring Time (Zero-G Axial Squash Impulse, 10% Envelope)
| Preset | Comp % | Bulge % | Measured Ring (After) | Target Ring | Lowest Mode |
|---|---:|---:|---:|---:|---:|
| Jelly | `45.1%` | `20.9%` | **`1.95 s`** | `2.0 s` | `5.16 Hz` |
| Gummy | `30.2%` | `16.1%` | **`0.92 s`** | `1.0 s` | `6.68 Hz` |
| Rubber | `26.1%` | `10.3%` | **`0.65 s`** | `0.6 s` | `8.79 Hz` |
| Dough | `25.5%` | `5.5%` | **`0.12 s`** | `0.2 s` | `5.98 Hz` |

*(Before: 1st-order PBD damped `sqrt(1 - s)^5 = 0.10` in one 16.7 ms frame; drop ring time was `0.00 s` on Gummy and Dough.)*

### 10 m/s Wall Hit (Body-Local Co-Rotated Frame)
| Preset | Comp % (B -> A) | Bulge % (B -> A) | Limb Whip mm (B -> A) | Rebound (B -> A) | Wave Lag |
|---|---:|---:|---:|---:|---:|
| Jelly | `45.2 -> 64.7%` | `2.5 -> 51.2%` | `165.8 -> 279.6` | `0.44 -> 0.44` | `16.7 ms` |
| Gummy | `36.7 -> 66.1%` | `0.6 -> 45.0%` | `150.8 -> 242.7` | `0.36 -> 0.32` | `16.7 ms` |
| Rubber | `27.2 -> 62.7%` | `0.3 -> 31.9%` | `129.0 -> 264.3` | `0.28 -> 0.38` | `16.7 ms` |
| Dough | `27.3 -> 81.5%` | `0.3 -> 35.4%` | `119.3 -> 209.0` | `0.36 -> 0.18` | `16.7 ms` |

### 6 m/s Wall Hit, 1.2 m Drop, 8 m/s Bowling Ball, Hard Poke & Fast Shake
| Preset | Wall 6 m/s Comp / Bulge (B -> A) | Drop 1.2 m Comp / Bulge (B -> A) | Bowling 8 m/s Fold mm (B -> A) | Hard Poke COM m/s (B -> A) | Fast Shake Limb mm (B -> A) |
|---|---|---|---|---|---|
| Jelly | `35.7/2.3 -> 66.7/45.8%` | `7.4/0.0 -> 68.3/47.1%` | `17.5 -> 154.3` | `1.00 -> 5.22` | `6.8 -> 381.0` |
| Gummy | `27.7/1.1 -> 68.0/39.5%` | `4.6/0.1 -> 61.7/25.3%` | `8.0 -> 112.5` | `4.48 -> 5.22` | `3.6 -> 290.8` |
| Rubber | `26.6/0.3 -> 53.8/28.0%` | `3.3/0.0 -> 49.9/20.0%` | `7.2 -> 80.3` | `1.30 -> 5.24` | `1.6 -> 236.6` |
| Dough | `16.2/1.7 -> 68.5/31.8%` | `2.0/0.1 -> 60.2/15.8%` | `8.5 -> 107.0` | `0.81 -> 5.19` | `3.7 -> 238.9` |

### Goal 3 — Hand Power Response Curve (Gummy, World-Space Cursor Speed)
| Cursor Speed | Grab Release COM (B -> A) | Grab Peak Deform (B -> A) | Poke COM Speed (B -> A) | Poke Peak Deform (B -> A) |
|---:|---:|---:|---:|---:|
| `0.5 m/s` | `0.38 -> 0.45 m/s` | `0.5 -> 29.0%` | `4.48 -> 0.20 m/s` | `8.0 -> 2.3%` |
| `2.0 m/s` | `1.49 -> 2.11 m/s` | `6.0 -> 23.4%` | `4.48 -> 0.96 m/s` | `8.0 -> 8.3%` |
| `5.0 m/s` | `3.78 -> 6.94 m/s` | `0.6 -> 88.5%` | `4.48 -> 3.93 m/s` | `8.0 -> 24.1%` |
| `10.0 m/s` | `6.80 -> 14.02 m/s` | `5.0 -> 96.2%` | `4.48 -> 8.68 m/s` | `8.0 -> 54.8%` |

---

## Verification & Filmstrips

- **Server test suite (`pytest tests/server -q`):** **80 passed, 1 skipped** (includes `tests/server/test_visceral_and_nail.py` covering Goal 1 wall/drop/bowling/ring targets, Goal 2 nail hang + yank rip-out pop, Goal 3 cursor-speed scaling, and a 60 s / 3,600-tick / 18,000-substep random violent play soak with fast mouse shaking, hard throws, nails, bowling balls, and pokes — 0 NaN, 0 explosions, 0 wall penetration/sticking).
- **Client / E2E unit suite (`node --test tests/e2e/*.mjs`):** **116 passed, 0 failed**.
- **Headless WebGL filmstrips (0 console errors, visually inspected, captured via `tests/tools_mac/jobs/visceral_filmstrip.cjs`):**
  - 10 m/s wall slam before & after: `tests/e2e/out/filmstrip_wall10_before.png`, `tests/e2e/out/filmstrip_wall10_after.png`
  - 8 m/s bowling ball hit before & after: `tests/e2e/out/filmstrip_bowling8_before.png`, `tests/e2e/out/filmstrip_bowling8_after.png`
  - Physical Nail hang, stretch, stress-ring & yank rip-out: `tests/e2e/out/filmstrip_nail_after.png`

## Open / Not Verified Without Live Hand
- Live desktop mouse and mobile touch feel on the public preview (including interaction between client pseudo-haptics and server velocity scaling).
- Pyodide / WebAssembly tick time on mobile Safari/Chrome (measured on single-threaded desktop CPython only).
