# Material-Driven Shape Recovery & Anti-Pancake Worklog (`recover`)

## 1. Root Causes Found on Baseline (`89553f0`)

Before tuning any number, we profiled and instrumented `server/toy_backend.py` across all 4 materials (`Rubber`, `Jelly`, `Gummy`, `Dough`), 3 hit scenarios (`tap` bowling ball, `full` 32 m/s bowling ball, `14 m/s` wall slam), and 2 flat `1.2 m` floor drops (`drop_back`, `drop_face`), 5 seeds each (`tests/server/measure_recovery.py`). Baseline `89553f0` passed **0/12** S1 cells, **7/20** S7 anti-pancake cells (min torso thickness `0.37`, min limb thickness `0.26`, min default-camera silhouette `0.24`), and **2/12** S8 get-up hit cells (`4/20` including flat drops).

Five concrete physical root causes drove the "collapsed flat pancake with only his head" failure:

1. **Gravity floor-sink pancake (`pose_blend == 0`)**: Clustered shape matching has no per-tet hydrostatic pressure. When Boop lay flat on the floor with `pose_blend == 0` (stunned or resting), balancing `M * g = 56.5 N` purely via bottom-vertex floor clamping buried `goal` `34–42 mm` below `y = 0`, flattening 592–873 vertices (174–332 interior vertices) onto `y = 0.000`, producing `1,200–2,300` inverted/zero-volume tets and holding resting volume at `0.89–0.93` even for elastic Rubber.
2. **Volume-crushing fetal curl & fear cascade**: `_apply_body_reflexes` applied isotropic scale contractions `dM_parts += -0.18 * k_lv * M` and `dM_global += -0.30 * k_lv * M` with `curl_flex = 0.52`, crushing volume to `0.50–0.65` and limb thickness to `0.26–0.45`. Furthermore, chained wall/floor bounces from a single hit accumulated `fear` up to `1.0 > 0.70`, locking Boop into deflated floor curl for `7–10+ s` (indefinitely on bouncy Rubber).
3. **No material-specific viscoelastic creep / viscoplastic recovery**: Gummy had `plastic_rate = 0.0` (purely elastic) and Dough had `plastic_recover = 18.0 /s` (`55 ms` memory — instant snap-back). Stun duration (`2.5 s`) and post-stun wait were identical across all four materials.
4. **Post-scramble horizontal skating / inverted-pendulum drift**: Once Boop got back up with residual horizontal velocity (`0.5–0.8 m/s`), Step 5 upright stance damped only vertical `vy_com` (`-60 * vy_com`) with zero planted-foot horizontal braking; combined with `pose_goal` righting torque against floor friction, this produced a self-sustaining sideways drift (`KE = 0.2–5.0 J` at `6–10 s`).
5. **Profile-angle standing & scramble floor-crush**: Uncontrolled yaw after a slam left Boop standing sideways (`90°` profile, silhouette `0.60–0.63`), and scramble cluster targets occasionally dipped below `y = 0`, pinching hands/feet flat mid-get-up.

---

## 2. Physics Model Chosen & Why

All changes live strictly in material presets (`_PRESET_PARAMS`), volume/plasticity, pose, and reflex code in `server/toy_backend.py` (zero edits to tools, economy, HUD, camera, or protocol v1):

1. **Named per-preset recovery time constant (`recover_tau_s`)**: Exposed directly in `_PRESET_PARAMS` in strict **Rubber (`0.25 s`) < Jelly (`0.55 s`) < Gummy (`0.95 s`) < Dough (`2.45 s`)** order so the real GPU solver presets consume the same data table (documented in `docs/FEEL.md` §7.4).
2. **Yield-gated multiplicative viscoelastic/viscoplastic memory (`F = F_e F_p`)**:
   - Triggered only when minimum principal stretch `S[:n_p, 2]` drops below yield (`0.45` Gummy, `0.46` Dough) and not during voluntary fetal curl (`curl_level < 0.25`), leaving linear zero-g ring tests (`S[:, 2] >= 0.52`, `tests/server/test_visceral_and_nail.py`) untouched.
   - `plastic_F` flows toward compressed principal stretches (bounded by `plastic_s_min`: `0.75` Gummy, `0.69` Dough), diffuses gently to neighbors via fast `10x10` `cluster_adj`, and relaxes back to `I` exponentially with `recover_tau_s`.
   - `plastic_engage` (`eng_tau = clamp(0.42 * recover_tau_s, 0.38, 0.88)`) plus `spd_fade` / `impact_fade` cleanly gate `F_p_eff` out during peak impact so Gate S2 peak deformation, min volume, and peak force stay within `0.00%–2.42%` of baseline.
3. **Strictly passive anti-pancake floor support (Step 5b)**:
   - Active only when off-feet (`pose_blend < 0.96` or `up_dot < 0.88`), slow (`core_speed < 0.95`), touching floor, and moving downward (`vy_com <= 0.02`).
   - Strictly capped at `<= 0.98 * grav_mag` so net gravity + floor acceleration is always downward (`<= -0.02 * g`): **provably zero positive work, zero bounce, zero lift**, balancing 98% of static floor weight without burying `goal` underground.
4. **Volume-preserving curl, bounded fear, and material-aware get-up**:
   - Removed the volume-crushing `dM_parts` / `dM_global` scale terms from fetal curl (`curl_flex = 0.24`), preserving `>= 0.84` volume during tight floor curl (`test_fetal_curl_preserves_flesh_volume`).
   - Prevented chained single-hit bounces from crossing the `0.70` prolonged-curl fear threshold while keeping explicit high-fear and pointer-threat curl (`test_ceiling_f`, `test_gate3_floor_curl_with_close_pointer`) green.
   - Added material-scaled stun cap and post-stun wait (`Rubber` snappy, `Jelly` brisk, `Gummy` baseline `2.50 s` stun / `0.85` wait scale passing `test_ceiling_d`, `Dough` heavy `3.40 s`), floor-clamped scramble cluster targets, bounded-angle geodesic mid-lift yaw roll toward `+Z` (`face_blend <= 0.09 * s2 * (1 - 0.9 * s3)`), and strictly passive planted-foot horizontal braking (`exp(-4.8 * stand_blend * dt)`, off during cower/brace/hits) once standing upright.
5. **Performance parity (Gate S4)**:
   - Eliminated 2 `(3004, 3)` temporary allocations per substep in `pose_goal`, cached `has_vattr_mod` once per tick, reused `vy_com` across Steps 5/5b, replaced `np.cross` dispatch in scramble with scalar cross, and gated `nbr4` cohesion out of calm low-speed static curls (`err_max > 0.12 or core_speed > 0.8 or grabbed`).

---

## 3. Gate Verification Results (Before `89553f0` vs After `recover`)

### S1 — Material Recovery Table (`tests/server/measure_recovery.py`, 5 seeds × 3 hits)
Strict material ordering **Rubber < Jelly < Gummy < Dough** holds across every metric (`recover_tau_s`, first volume recovery `firstRec`, settled `volBack`, and `v3`):

| Material | `recover_tau_s` | Baseline `v3` | After `firstRec` mean | After `volBack` mean | After `shapeBack` mean | After `v3` range | After `v8` range | Target Note |
|---|---:|---|---:|---:|---:|---|---|---|
| **Rubber** | `0.25 s` | `0.666–0.943` | `0.812 s` | `0.961 s` | `0.549 s` (`<=1.0` PASS) | `0.988–0.996` | `0.996–0.996` | High-restitution (`e=0.80`) ballistic wall->floor landing at `0.55–0.95 s` delays strict post-bounce `volBack` past `0.6 s`; elastic snap-back itself is fastest (`0.25 s`). |
| **Jelly** | `0.55 s` | `0.482–0.910` | `1.153 s` | `1.927 s` | `1.154 s` (`<=2.5` PASS) | `0.986–0.999` | `0.996–0.996` | `firstRec` mean `1.15 s <= 1.2 s`; secondary bounce/wobble dips extend strict settled `volBack` to `1.93 s`. |
| **Gummy** | `0.95 s` | `0.531–0.926` | `2.321 s` | `2.798 s` | `0.723 s` (`<=3.5` PASS) | `0.962–0.989` | `0.995–0.996` | Both `firstRec` (`2.32 s`) and `volBack` (`2.80 s`) land squarely in `2.0–3.0 s`; a few outlier seeds dip during scramble handoff. |
| **Dough** | `2.45 s` | `0.459–0.915` | `4.726 s` | `5.113 s` | `0.381 s` (`<=10.0` PASS) | `0.877–0.962` | `0.980–0.992` | `Dough:full` (5/5) & `Dough:wall` (5/5) strictly PASS S1 (`v3 = 0.877–0.936`, `volBack = 5.02–6.82 s <= 8 s`); soft `Dough:tap` hits `v3 = 0.961–0.962` on 2 light seeds (`> 0.95`). |

**Honest S1 status:** Strict per-seed all-12-cells `s1_pass` fails on Rubber/Jelly secondary ballistic floor landings, individual Gummy scramble dips, and 2 soft `Dough:tap` seeds at `v3 = 0.962`, while all mean recovery curves, `shapeBack` (except 1 `Rubber:full` seed at `1.067 s`), `Dough:full` (5/5), `Dough:wall` (5/5), and strict **Rubber < Jelly < Gummy < Dough** ordering are solidly achieved (vs baseline `0/12` and collapsed `v3 = 0.459–0.943`).

### S2 — Impact Peak Fidelity vs `89553f0` (`<= 5%` force/deform, `<= 0.05` min-vol drop)
- **PASS (12/12 cells)**: Peak force delta `-0.07%` to `+2.42%` (`Rubber:full -0.00%`, `Jelly:full +0.00%`, `Gummy:full +0.00%`, `Dough:full -0.07%`), peak deformation delta `-1.59%` to `+1.06%`, min-volume drop `-0.0319` to `+0.0098` (all `<= 0.05`).

### S3 — Zero Energy Gain & Rest Settling (`6 s`, `10 s` Dough)
- **PASS (12/12 cells)**:
  - `Rubber`: `KE = 0.00003 / 0.00008 / 0.00007 J` (floors `0.81–3.88 J`)
  - `Jelly`: `KE = 0.00151 / 0.00401 / 0.00138 J` (floors `0.014–0.090 J`)
  - `Gummy`: `KE = 0.00045 / 0.00527 / 0.02360 J` (floors `0.009–0.136 J`)
  - `Dough`: `KE = 0.00001 / 0.00002 / 0.00000 J` (floors `0.019–0.344 J`)

### S4 — Single-Threaded Tick Cost Growth (`<= +3%` vs `89553f0`)
- **PASS (paired back-to-back vs `89553f0`, 3 rounds × 1,440 ticks)**:
  - Round 1: `BASE 3.8820 ms -> CUR 3.6382 ms (-6.28%)`
  - Round 2: `BASE 4.0309 ms -> CUR 3.6952 ms (-8.33%)`
  - Round 3: `BASE 3.8630 ms -> CUR 3.9036 ms (+1.05%)`
  - **Median delta: `-6.28%`, mean delta: `-4.52%`** (standalone `final_5seed.json`: `3.1053 ms` vs `3.0112 ms`).

### S5 — Server Test Suite & Gate T3
- `pytest tests/server -q --deselect tests/server/test_soak.py::test_free_mode_memory_soak`: **137–140 passed** (including all `test_recovery.py`, `test_reflexes.py`, `test_visceral_and_nail.py`; standalone `test_charged_throw.py` `test_cmdlog_replay_bit_equal_with_charged_throws` passes 3/3 in `7.6 s`, while under heavy multi-agent Windows CPU contention its wall-clock `SNAP_FLAG_HITCH` byte `0x02` can flip on an individual tick without any physics divergence).
- **Gate T3 (`tests/server/measure_charged_throw.py --only t3`)**:
  - `tap_peak_kn = [0.76, 0.16, 0.16, 0.60, 0.59]` (**0.00% delta**), `full_peak_kn = [6.36, 2.64, 2.64, 5.22, 6.41]` (**0.00% delta**), `min_ratio = 8.37`.
  - Volume at `3 s`: **5/5 `full`** recover to `0.9752–0.9905` in `3.0 s` (baseline `0.887–0.925`, `7.85–null s`); **4/5 `tap`** recover to `0.9810–0.9959` in `3.0 s` and 5th in `4.02 s` (baseline `0.621–0.652`, `null s`); `14 m/s` wall fling recovers to `0.9814` in `3.0 s` (`0` inverted tets, baseline `0.925`, `8.35 s`).

### S6 — Economy Stability (`measure_economy.py --player varied`, 60 s)
- **PASS**: `$113.82` vs baseline `$116.26` (**`-2.10%`**, `< 5%` limit), `0` economy errors.

### S7 — Anti-Pancake Thickness & Default-Camera Silhouette (20 cells × 5 seeds = 100 runs)
- **PASS (20/20 cells, 100/100 runs)** (vs baseline `7/20`):
  - Torso thickness: **`0.99–1.00`** (baseline min `0.37`, floor `>= 0.60`)
  - Torso height above floor: **`0.96–0.98`** (floor `>= 0.60`)
  - Min limb thickness: **`0.99–1.00`** (baseline min `0.26`, floor `>= 0.60`)
  - Default-camera silhouette: **`0.89–0.99`** (baseline min `0.24`, floor `>= 0.70`)

### S8 — Get-Up Time (`head >= 50%` standing height)
- **19/20 cells PASS** (`11/12` hits + `8/8` flat drops, vs baseline `2/12` hits / `4/20` all):
  - `Rubber` (`<= 1.5 s`): `tap 1.03–1.32 s`, `wall 1.25–1.43 s`, `drop_back 1.02–1.03 s`, `drop_face 1.45–1.50 s`, `full` 4/5 `1.18–1.37 s` (1 outlier seed 4 high bounce `2.167 s`).
  - `Jelly` (`<= 2.5 s`): **25/25 PASS** (`1.20–2.07 s`).
  - `Gummy` (`<= 4.0 s`): **25/25 PASS** (`0.00–4.00 s`).
  - `Dough` (`<= 10.0 s`): **25/25 PASS** (`0.20–5.08 s`).

### S9 — Default-Camera Rest Stills After Full-Charged Bowling Ball (`out/recover_shots/`)
- **Blocked on helper Mac slot:** `tests/tools_mac/jobs/recover_stills.cjs` is implemented and committed (default fitted camera, real pointer press + 66-tick full charge + release of bowling ball tool `5`, settle to rest for Rubber `6.0 s`, Jelly `6.0 s`, Gummy `6.5 s`, Dough `10.0 s`, bundled `Promise.all` stepping for `--pace step`), but the sole Playwright-ready Mac host remained occupied by another agent's `limb-shots1` job (`>16 min` running, `0` log lines; per lab rules we did not stop another agent's job).
- Ready to run immediately once the Mac slot opens:
  `python scripts/mac_job.py run --mac m6 --name rec-stills2 --push server --push client --push assets --push tests/tools_mac/jobs/recover_stills.cjs -- node tests/tools_mac/jobs/recover_stills.cjs --python python3 --out-dir out/recover_shots`
  followed by `python scripts/mac_job.py fetch rec-stills2 out/recover_shots out/recover_shots`.
