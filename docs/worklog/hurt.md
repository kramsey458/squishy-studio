# Worklog: Visceral Soft-Body Injury Physics (`hurt`)

Date: 2026-12-08  
Branch: `hurt` (from `origin/main` at `5db0d9f`)  
Worktree: `wt-fly` (zero edits to live checkout)

## 1. What Was Built

### 1.1 True Limb Detachment & Material-Dependent Pre-Snap Stretch (`server/range_hurt.py`)
- **4-Material Pre-Snap Stretch (`MATERIAL_TEAR_PARAMS`, `TearingLimb`)**:
  - Before severing, a tearing limb splits its cluster partition-of-unity weights (`W_all`) across the seam, skips inter-part `nbr4` smoothing while tearing, applies Newton's 3rd-law tether pull along the outward seam direction, and necks radially inward until reaching the material's snap stretch ratio:
    - **Dough (preset 3)**: `1.40×` peak stretch, `0.35 m/s` snap recoil (short brittle rip).
    - **Jelly (preset 0)**: `1.94×` peak stretch, `2.40 m/s` snap recoil (wobbly gel snap).
    - **Gummy (preset 1)**: `2.52×` peak stretch, `1.25 m/s` snap recoil (chewy taffy pull & necking).
    - **Rubber (preset 2)**: `3.05×` peak stretch, `4.80 m/s` snap recoil (long elastic stretch & whip-back).
- **Independent Soft-Body Detached Limb (`DetachedLimb`, `LimbAsset`)**:
  - Upon snapping, the limb spawns as its own simulated 3-cluster soft body (`141` surface verts/leg, `144` surface verts/arm) seeded with the limb's exact live positions, velocities, and snap recoil.
  - Simulates every substep with gravity, shape-matching elasticity, floor friction, left wall, lane Z walls, bouncers, and collisions against every enabled `RangeRig` capsule piece until coming to rest.
  - **Main Boop mass/pull/shadow shedding (`BodyHurtState`)**:
    - Rebuilds cached masked operators (`Wm_norm_T_alive`, `WQ_flat_alive`, `A_qq_inv_alive`, `W_fused_alive`, `w_com_alive`, `tri_alive_mask`), reducing Main Boop's active mass, COM, air drag, and collision mask to only surviving vertices.
    - Collapses Main Boop's detached vertices onto the trunk-side seam ring centroid each substep, eliminating ghost shadow, ghost pull, and ghost contacts on Main Boop.
- **How the Detached Limb Is Drawn — Real Soft-Body Vertex Stream (`EXT_DETACHED_LIMBS = 0x0101`)**:
  - Additive Protocol v1 `SNAPSHOT` `ExtensionSection` (`pack_detached_limbs_ext` / `unpack_detached_limbs_ext`): `<HH` header + per limb `<BBH7f` (`body_id, part_id, n_surf, seam_end[3], seam_axis[3], seam_radius`) + `f32[3*n_surf]` world positions (`~1.7 KB/limb`, **`0` bytes** when no limbs are detached).
  - Decoded in `client/src/protocol.js`, zero-alloc interpolated in `client/src/state.js` (`ClientState.detachedLimbs`), and bound directly to a live `THREE.BufferGeometry` mesh in `client/src/range_look/hurt.js` (`HurtLook._syncSimLimbs`) with matching raw inner stump, torn cap, and capped snapping strands (`<= 0.28 m` retracting in `0.08 s` to short ragged stubs). Also supported in `client/src/range_view.js` when `?look=off`.

### 1.2 Hurt-Part Structural Failure (`HurtPartState`, `BodyHurtState`)
- **Knocked-Out Torso (`ko`)**:
  - Drops core elastic stiffness (`stiff_mul = 0.38`, healthy limbs `0.76`, `a_fl *= 0.80`), locks `pose_blend = 0.0`, keeps `dazed_timer` held until `Again`, and applies bounded persistent `crumple_F` (`<= 0.16`) so Boop crumples and lands visibly limp and plump (`y_com ~ 0.068 m`) without pancaking or shedding limbs spontaneously.
- **Broken Attached Limb (e.g. Broken Leg on Landing Roll)**:
  - Crush-broken limbs stay visibly attached (`v[2] = 1.0` in `RANGE_EV_GAVE`), drop local stiffness (`< 0.5×`) while leaving the opposite healthy leg intact (`1.0×`), disable stand-up muscle (`pose_blend = 0.0`), apply a wrong-way hinge kink (`kink_R`, `> 70°` measured, up to `133°` on hard rolls), and add asymmetric floor-drag friction while rolling and dragging until `Again`.

### 1.3 Single-Limb Break / Tear in Flight (`eval_flight_limb_impact`)
- Evaluates per-limb peak contact impulse & asymmetry (`g_dv`, `asym`) during post-launch flight strictly above all clean S1–S6 / Viaduct / Field baselines:
  - **Single Arm Shear/Tear at Barrier**: `(g_dv >= 26.5 and asym >= 12.0) or g_dv >= 32.0` tears **one arm alone** (`arm_l` or `arm_r`) with `RANGE_EV_WHERE` followed by `RANGE_EV_GAVE`.
  - **Single Leg Break / Tear on Landing**: bare leg breaks attached at `(g_dv >= 24.0 and asym >= 10.0) or g_dv >= 28.0` and tears off at `(g_dv >= 34.0 and asym >= 16.0)`.
- Preserves `RANGE_EV_WHERE` (event 9) & `RANGE_EV_GAVE` ordering for `HurtLook`.

---

## 2. Verification & Parity Results

### 2.1 Zero-Injury Bit-Equality & Which Injuring Runs Moved (`tests/server/range_compare_132.py` vs `origin/main` `5db0d9f`)
- **Clean (non-injuring) launches**: **`93 / 93` (100%) BIT-EQUAL** (`max_dist_diff = 0.000 m`, `max_force_diff = 0.0 N`, zero `EXT_DETACHED_LIMBS` bytes, `body.hurt is None`).
- **Injuring launches**: all **`39 / 39`** diffs are strictly the 39 injuring runs (`ko` and `pop` across S1–S6 where a torso KO'd or limb broke/tore) diverging **only after their injury onset** (`max_dist_diff = 1.893 m` due to real detached-limb mass/drag loss, KO torso crumpling/softening, and broken-leg floor drag).
- **Flight Proof (`tests/server/range_flight_proof.py`)**: **ALL PASS** — Flight Table PASS, Brick Viaduct Cannon PASS (`135.9 m`), Viaduct Sling Long PASS (`135.9 m`), Open Field PASS (`730.5 m`, `0` inverted tets at `1000 m` & `1500 m`), bit-exact `Again` PASS.

### 2.2 Unit & Page Suites
- `python -m pytest tests/server/test_range_hurt.py tests/server/test_range.py tests/server/test_range_flight.py -q`: **45 / 45 PASS** (including true detach + mass/seam/wire, 4-material stretch ordering, torso KO limp, broken leg wrong-way bend `> 70°` & `> 3 m` roll, single arm barrier tear with `WHERE+GAVE`, and bit-exact `Again` determinism).
- `node --test tests/e2e/test_range_logic.mjs tests/e2e/test_range_look_hurt.mjs`: **72 / 72 PASS** (including `partVerts`/`partLocalTriangles` alignment, `EXT_DETACHED_LIMBS` decode, and `ClientState` interpolation).
- `tests/e2e/range_page_proof.py` (Proof 2 at `1280×720` & `1920×1080`): **`PROOF 2: ok`** (0 errors, 0 camera shakes, 0 play-space text).
- `scripts/build_preview.py`: **PASS** (`111 files, 9.04 MB`, zero forbidden imports).

### 2.3 Pyodide Web Preview Tick Cost (Real Chromium WASM Worker, `frame_ms`)
Measured via `window.__squishy.getMetrics().lastFrameMs` (server/Pyodide worker tick time per snapshot) on built `web-preview` bundle (`0` console/page errors, `detachedLimbsCount == 0` after `Again` on every run):

| Scenario | Active Detached Limbs | Samples (`n`) | p50 `frame_ms` | p95 `frame_ms` | Delta vs Clean p50 |
|---|---:|---:|---:|---:|---:|
| Clean flight (`S4` armored cannon) | `0` | `144` | `7.9 ms` | `33.0 ms` | `0.0 ms` |
| Broken attached leg (`broken_leg_roll`) | `0` | `151` | `9.6 ms` | `37.6 ms` | `+1.7 ms` |
| Single arm tear (`arm_tear_barrier`) | `1` | `120` | `11.0 ms` | `36.9 ms` | `+3.1 ms` |
| Dual leg tear (`leg_tear_launcher`) | `2` | `138` | `11.3 ms` | `35.0 ms` | `+3.4 ms` |

### 2.4 Real-GPU 1920×1080 Visual Proof (`tests/e2e/range_hurt_shots.py` -> `tests/e2e/out/hurt_proof/`)
- **GPU**: `NVIDIA GeForce RTX 4080 SUPER` (`D3D11`), `look: "high"`, entered via Room (`#btn-range`, `room_entry.png`), `0` console/page errors, `0` camera shake, `0` text over play space.
- **4 scenarios × 6 full 1920×1080 frames (`01..06`) + 30 fps H.264 MP4 clip**, all 24 frames visually read and verified:
  1. `leg_tear_launcher` (`S4` bare cannon `0.80 @ 12°`): pre-snap stretch out of barrel -> snap with short stumps -> 2 real soft-body legs tumbling/landing separately -> rest with zero ghost shadow (`simLimbs=2`).
  2. `arm_tear_barrier` (`S4` armored cannon `0.85 @ 12°`, hold): single bare `arm_r` shearing off ALONE at the shattering Brick Wall -> detached arm arcing up-left while 1-armed Boop flies on -> both resting separately with zero floating smear (`simLimbs=1`).
  3. `torso_ko_limp` (`S1` bare sling `1.0 @ 20°`): torso KO at sling -> limp folded flight -> rebounding limp off Cardboard Door -> slumped flat in a puddle on planks (`simLimbs=0`).
  4. `broken_leg_roll` (`S3` bare-leg cannon `0.62 @ -5°`, hold): single bare `leg_l` breaking on landing -> bending visibly the wrong way -> rolling & dragging across `7.8 m` of open planks with red drag trail -> slumped flat on his side/back at rest in the open with zero stand-up scramble (`simLimbs=0`).
- **Visual & physics defects caught during frame inspection & fixed**:
  - Capped `s.snapLen` and pre-snap strand length in `client/src/range_look/hurt.js` (`_stepStrands`) to `<= 0.28 m` with `0.08 s` snap-back, eliminating long protruding red strand sticks on high-speed launcher detach.
  - Cleared wall smears in `client/src/range_look/hurt.js` (`_smear`, `_stepSmears`) whenever a nearby barrier in `view.items` has `broken === true`, eliminating floating mid-air smears after brick wall shatters.
  - Disabled floor-scramble get-up reflexes in `server/toy_backend.py` (`_update_body_mood_and_reflexes`, `_apply_body_reflexes`) whenever `body.hurt.ko` or `body.hurt.has_broken_leg` is active, preventing a broken-legged Boop from scrambling back onto his feet after impact stun expires.
  - Aligned CDP screencast frame timestamps directly against browser/Python wall-clock offset in `tests/e2e/range_hurt_shots.py` and switched `broken_leg_roll` to an open-planks forward roll on Stage 3 (`0.62 @ -5°`).
