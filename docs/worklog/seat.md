# Range Seat: True 3D Soft-Body Seating & 3D Launchers

Branch: `seat` (base: `910393c`)

## 1. Problem & Goal

Previously, Boop in the Range launcher was a 2D picture trick:
- `server/range_world.py:seat_pose()` returned only a point and a 2D angle, while Boop stood idle at `STAND_X_M = -0.80` on the server (~5 ms/tick wasted in Pyodide).
- `client/src/range_view.js` moved Boop's rest mesh with a single 4x4 matrix (`bodyMatrix` + `pullSquash`) and swapped the fake picture for the real body after release (`handoffM = 0.25 m`).
- The Sling fork sat flat behind Boop (`SLING_FORK_Z = -0.24`) with two rigid boxes for straps and a small behind-Boop pouch box.

Goal: put Boop's real 3,004-vertex soft-body mesh physically inside a real 3D curved leather cradle (Sling) and open half-pipe barrel on the rubber piston plate (Spring Cannon), stateless and bit-repeatable, with zero swap at release and locked-60 FPS drag in browser Pyodide.

## 2. Design & Architecture

### 2.1 Shared 3D Geometry Single Source of Truth (`server/range_seat.py` <-> `client/src/range_logic.js`)

All 3D launcher dimensions and parametric surfaces live in `server/range_seat.py`, are exported in `HELLO.range.seat` (`seat_hello_spec()`), and are mirrored verbatim in `client/src/range_logic.js`:

- **Sling 3D Twin-Post Fork (`SLING_FORK`)**:
  - Two depth-straddling oak/iron/brass posts at `tip_z = ±0.27 m` (`base_z = ±0.29 m`, recessed floor cross-tie at `y = 0.024 m`, tips forward at `x = +0.24 m, y = 0.72 m`).
  - No central stem in Boop's draw corridor at steep angles (up to `85°`), and +24 cm forward clearance from the rest pouch so Boop's full silhouette reads cleanly even at `pull = 0.0` and `0.3`.
- **Sling 3D Curved Cradle Pouch (`SLING_POUCH`, `pouch_inner_u` / `pouchInnerU`)**:
  - Parametric local `(u, v, z)` inner surface:
    `u_inner(v, z) = cz*(z/w_z)^2 + cbot*(max(0,-v)/h_bot)^2 + ctop*(max(0,v)/h_top)^2 - sag*cos(pi*v/(2*H))*cos(pi*z/(2*w_z))`
  - Cradles Boop's pelvis and back (`h_bot = 0.126 m`, `h_top = 0.088 m`, `spine_off = -0.046 m`, `w_z = 0.138 m`), leaving his head rising freely above the upper rim to tip naturally and keep his worried face fully readable (`body_yaw_deg = 74°`, `head_turn_deg = -16°`).
  - Leather thickness (`14 mm`) lies strictly on the outer `-u` side of the collider surface; the rendered inner surface sits `1.5 mm` behind the exact collider so Boop's back hugs the leather with zero pass-through or Z-fighting.
  - Curvature (`cz: 0.048 -> 0.080`, `cbot: 0.054 -> 0.076`, `ctop: 0.010 -> 0.020`) and center pocket bulge (`sag: 0.016 -> 0.058`) deepen smoothly with `pull` as the stretched depth bands cinch the cradle around him.
- **Spring Cannon (`CANNON_RIG`, `cannon_rig_frame` / `cannonRigFrame`)**:
  - Head-first along the open half-pipe barrel (`inner_r = 0.228 m`, rendered steel trough `radius_m = 0.24 m`), feet pressed flush against the rubber piston plate whose front contact face sits at exact `plate_x = seat_r - 0.200 m` in both collider and renderer (plain and `range_look`).

### 2.2 Stateless Quasi-Static Soft-Body Seat Solver (`server/range_seat.py`)

- `SeatDeformer.seat_deform(...)` evaluates Boop's seated shape as a pure deterministic function of `(launcher, angle_deg, pull, preset, gear_levels, draw_m, launch_pt)` with zero velocity, zero RNG, and zero mutable physics history.
- Each knot on a `5 (angle) x 4 (pull)` grid is solved independently from Boop's clean rest mesh (`3,004` tet verts, `11` shape-matching clusters, `9` articulated bones, per-material `_PRESET_PARAMS`: `omega0`, `lame_nu`, `joint_len`, `joint_ang`, `hardening`, `friction`, `W_fused_presets`, plus per-part gear stiffness & mass) against the exact 3D pouch/barrel collider (`_project_sling` / `_project_cannon`), followed by a 5-pass vectorized anti-inversion polish (`_uninvert_tets`) and final exact zero-penetration projection.
- **Material differentiation**: Real gravity (`g_mult_c` on head/arms/hands/legs) + pull press against real `omega0^2` stiffness (`Jelly 56^2 = 3136` vs `Rubber 86^2 = 7396`, `2.36x` ratio) and `lame_nu` bulge (`1.45` vs `1.05`) makes Jelly sink `2.37 cm` deeper into the Sling pouch (`2.35 cm` lower limb drape) and compress `1.87 cm` shorter in the Cannon than Rubber.
- **Zero-lag Pyodide runtime**:
  - While `phase == "room"`, `ToyBackend.step()` skips the ~5 ms stand-in idle substeps for Boop and calls `RangeWorld.step_seat()`.
  - During idle ticks (e.g., the 1.25 s stage intro), `SeatDeformer.warm_one()` pre-solves 1 uncached grid knot per tick (~0.35 s for all 20 knots).
  - Live drag queries bilinearly blend up to 4 bracketing poses in pouch/barrel-local `(u, v, z)` space, transform to world space, and run 1 exact collider pass.

### 2.3 Seamless One-Motion Release & Snapshot-Locked Sync

- `range_aim` command (`server/range_world.py`) updates Boop's real seated mesh immediately on the server without emitting heavy JSON `SCENE` frames.
- `client/src/range_mode.js` coalesces `range_aim` (max 1 in-flight, latest pointer queued -> zero Pyodide backlog) and maps `SNAPSHOT.last_input_seq` through a 64-entry ring buffer using `state.js`'s exact interpolation `alpha`, locking the 3D leather pouch, 3D depth bands, and Cannon plate 1:1 to `state.interpPos`.
- `view.seatNow(true)` cleanly clears leftover release/whip/recoil state on room re-entry (`Again`, stage change, void reset) while `resetSeatSync` preserves any newer in-flight `aimHistory` entries.
- At release (`_launch`), the server starts from the exact same `_seat_apply(...)` call as `step_seat()` (`0.000000 m / 0.028°` hand-off, `view.bodyM === null`, discontinuity suppressed when launching from the live aim).
- **Life before launch (render-only)**: `studio.bodyBrace` ramps smoothly with pull (`0.12 -> 0.92`) to drive Boop's worried brows, wide eyes, and downrange gaze via `face_logic.js` with zero impact on physics repeatability.

## 3. Verification Results (Mac Lab `m6`, Final Run `seat-all-3` at `156240e`)

### 3.1 Unit Suites, Hand-off Accuracy & Bit-Exact Repeatability
- `node --test tests/e2e/test_range_logic.mjs`: **50 / 50 pass** (`0.44 s`).
- `tests/server/test_range.py`: **31 / 31 pass** (including zero-penetration, Jelly-vs-Rubber sag & compression, gear stiffness, hand-off accuracy, and `Again` + waits + drag repeatability).
- **160-aim hand-off matrix** (4 materials x 2 launchers x 5 angles x 4 pulls):
  - `max_pos_err_m = 0.000000 m` (spec `<= 0.02 m`).
  - `max_rot_err_deg = 0.0280°` (spec `<= 3.0°`; float32 identity-trace floor).
  - `bit_equal_again_waits_drags = true` (bit-identical `pos` and `vel` 45 ticks after launch across `Again`, 18-tick waits, and random `range_aim` drag noise).

### 3.2 Full `tests/server/range_proof.py` (All 4 Parts: `PROOF 1: ok`)
| Stage | Launcher & Angle | Pull Clear Band | Aim Share | Hard (Full Pull) | Status |
| --- | --- | --- | --- | --- | --- |
| s1 Cardboard Door | sling 20° | `0.55–0.80 = 0.25` | 7/18 (39%) | `ko torso/crush_launch` | **ok** |
| s2 Skylight Drop | sling 65° | `0.60–0.80 = 0.20` | 7/18 (39%) | `ko torso/crush_launch` | **ok** |
| s3 Bullseye Bell | cannon 20° | `0.65–0.85 = 0.20` | 5/16 (31%) | `ko pelvis/crush_launch` | **ok** |
| s4 Brick Wall | cannon 12° | `0.65–0.90 = 0.25` | 7/16 (44%) | `ko pelvis/crush_launch` | **ok** |
| s5 Skip and Dunk | cannon -6° | `0.75–0.95 = 0.20` | 3/16 (19%) | `ko pelvis/crush_launch` | **ok** |
| s6 The Big Wall | cannon 5° | `0.75–0.95 = 0.20` | 6/16 (38%) | `ko pelvis/crush_launch` | **ok** |

- **Materials (Stage 5)**: Jelly (`0.70–0.90`), Gummy (`0.80–0.90`), Rubber (`0.70`), and Dough (`0.70–0.90`) all clear.
- **Scripted New Player**: clears all 6 stages in **19 runs** (`8.55 min` at 27 s/run, spec `7–10 min`; runs by stage `s1:1, s2:2, s3:3, s4:4, s5:5, s6:4`); buy gaps `ok`, stuck-player check `ok`, old-stage pay rule `ok`.
- **Full Pull Check**: every launcher & tier on every stage clears at **0 angles** (`clears at no angle ok`) and produces a named KO/part at best tier.

### 3.3 132-Launch Comparison vs `main` (`910393c`)
- **125 / 132 identical result classes** (`7` class changes, `10` total field diffs; zero broken stages, zero weakened proofs):
  1. `S1 sling pull=0.85 a=20°` (`p=0`): `clear (lc=0.946)` -> `ko torso/crush_launch (lc=1.028)` — seated soft-body compression in the Sling cradle raises high-pull chest strain by ~8% (band stays `0.55–0.80 = 0.25`).
  2. `S2 sling pull=0.85 a=65°` (`p=0`): `weak/soft (lc=0.926)` -> `ko torso/crush_launch (lc=1.059)` — same Sling cradle pre-compression at high pull (`0.60–0.80 = 0.20`).
  3. `S3 cannon pull=0.65 a=20°` (`p=0`): `weak/soft` -> `clear` — Cannon seated compression aligns launch trajectory cleanly into the bell (`429 N / 420 N`).
  4. `S3 cannon pull=0.90 a=20°` (`p=0`): `clear (lc=0.993)` -> `ko pelvis/crush_launch (lc=1.017)` — +2.4% pelvis launch strain shifts S3 band cleanly from `0.70–0.90` to `0.65–0.85 = 0.20`.
  5. `S4 cannon pull=0.95 a=12°` (`p=0`): `clear (lc=0.966)` -> `ko pelvis/crush_launch (lc=1.003)` — +3.7% pelvis strain at 95% pull (band stays `0.65–0.90 = 0.25`).
  6. `S5 cannon pull=0.70 a=-6°` (`p=0`): `clear (d=26.16 m)` -> `weak/short (d=22.04 m)` — slight launch height/bounce change at lower band edge (band shifts cleanly to `0.75–0.95 = 0.20`).
  7. `S5 materials (Jelly) cannon pull=0.80 a=-6°`: `pop arm_r/tear_launch` -> `clear` — snug Cannon arm alignment prevents spurious shoulder tear on Jelly at clear pull.

### 3.4 Real Apple Metal GPU & Fresh Pyodide Web Preview (`seat-all-3`)
- **Renderer**: `ANGLE (Apple, ANGLE Metal Renderer: Apple M6, Unspecified Version)` (`real_gpu = true`).
- **Errors**: `console_errors = 0`, `page_errors = 0`, `failed_requests = 0`, `bad_responses = 0`.
- **Pyodide Performance**:
  - Play Room ready: `1820 ms`.
  - Seated idle tick (steady): **`0.47–1.33 ms mean`** (`0.50–1.40 ms p50`, `60.0 Hz`, `1.00x realtime`) — **4–10x cheaper** than the old ~5 ms standing idle tick.
  - Cold uncached `range_aim` RTT (immediately after preset switch before background warmer finishes): `53.7–142.7 ms` (one-time per uncached knot; `warm_one()` pre-warms all 20 knots during the 1.25 s stage intro).
  - Warm live pointer drag Pyodide tick: **`1.46–1.85 ms mean`** (`1.30–1.40 ms p50`, `3.20 ms p95`, **`60.0 Hz / 1.00x realtime`**).
  - Warm live pointer drag browser frame intervals (`n = 151` frames across full drag + 30°->75° angle sweep): **`p50 = 16.7 ms, p95 = 16.7 ms, p99 = 16.8 ms, over_33ms = 0`** (locked 60 FPS).
  - Warm `range_aim` RTT (20 off-knot queries): **`p50 = 16.1 ms, p95 = 21.8 ms, mean = 16.64 ms`**.
  - Verified `view.bodyM === null` (`bodyMatrixNull: true`), live Sling band pixel stretch (`rest 45.6/37.0 px -> full 102.4/94.8 px`), and live Pyodide Jelly-vs-Rubber sag (`sling_jelly_full` COM `y = 0.3139` vs `rubber y = 0.3345`).

### 3.5 Visual Inspection & Iteration Log
Three full Mac GPU + balance iterations were run and every contact sheet inspected by eye:
1. **`seat-all-1` -> `46bf597`**:
   - Caught near wooden fork post visually overlapping Boop's outstretched knees/hands at `pull = 0.0` & `0.3` -> moved `SLING_FORK` `+0.08 m` forward (`tip_x: 0.16 -> 0.24`, `tip_z: 0.25 -> 0.27`).
   - Caught limbs sticking forward too stiffly in Sling, softening the visual contrast between Jelly and Rubber -> removed artificial forward-sticking limb offsets so real gravity + `omega0^2` stiffness drives deep Jelly drape vs perky Rubber posture.
   - Caught `s3` Cannon band under `0.20` and `s6 Jelly` `arm_l/tear_launch` -> switched Cannon preload to accordion head/torso compression with relaxed pelvis (`cw[3]=0.42`, zero leg pre-flex).
   - Fixed `test_range_logic.mjs` float64 ULP tolerance and `test_range.py` upright rest-mesh air-drag test.
2. **`seat-all-2` -> `156240e`**:
   - Caught a real quick-`Again` client sync bug on `sheet_release_sling.png` (`3/4 f0`) and `sheet_release_cannon.png` (`f0/f1`): `view.seatNow()` left `b.mode === "release"` active for 1.0 s across a reset, holding the pouch/plate at rest/whip while Boop was already pulled back -> fixed with `view.seatNow(true)` on room re-entry.
   - Tuned `CANNON_RIG.plate_off` from `0.196 -> 0.200` (4 mm) to restore `s6` `0.75–0.95 = 0.20` while keeping `s3` at `0.65–0.85 = 0.20`.
3. **`seat-all-3`**:
   - **Exit 0 across every check** (`PROOF 1: ok`, 50/50 Node, 31/31 server, 160/160 hand-off, 128 Metal GPU PNGs, 0 console/page errors).
   - Visually verified every release strip (`sheet_release_sling.png`, `sheet_release_cannon.png`): 1:1 pouch/plate contact on `f0` in both Side and 3/4 views, smooth one-motion launch stretch, clean 3D band whip, and clear Jelly-vs-Rubber silhouette difference.

### 3.6 Final Proof PNG Paths (128 individual PNGs + 11 labeled contact sheets)
Root directory: `C:/Users/Kyler/.t3/userdata/providers/antigravity/f0c2c5383ab98cb67e593048a7ed5ac9e7d120465fb38e1787aa9d6caec2fcc7/antigravity-acp/brain/9afca592-f766-4499-8b3b-6a2e324ac573/scratch/out_final/seat_shots/`
- Hero full game-view shots: `game_stage1_sling_rest.png`, `game_sling_jelly_live_drag.png`, `game_sling_jelly_rest.png`, `game_sling_jelly_full.png`, `game_sling_rubber_full.png`, `game_cannon_jelly_rest.png`, `game_cannon_jelly_full.png`, `game_cannon_rubber_full.png`.
- Contact sheets (`sheets/`): `sheet_material_compare.png`, `sheet_release_sling.png`, `sheet_release_cannon.png`, `sheet_sling_jelly_side.png`, `sheet_sling_jelly_3q.png`, `sheet_sling_rubber_side.png`, `sheet_sling_rubber_3q.png`, `sheet_cannon_jelly_side.png`, `sheet_cannon_jelly_3q.png`, `sheet_cannon_rubber_side.png`, `sheet_cannon_rubber_3q.png`.

### 3.7 Not Proved
- Native Windows/Linux desktop WebGPU rendering path (all GPU shots & Pyodide timings ran on Apple M6 Metal via Chromium WebGL2 preview; WebGPU assets built cleanly into `dist/preview`).
- Headed `tests/e2e/range_seat_proof.py` pixel-mask harness (Node Playwright ran equivalent live drag, band-stretch, `bodyMatrixNull`, and Metal GPU visual checks on `m6`, where Python `playwright` is not installed).
- Human play-test timing & tactile feel (scripted player timing uses the design value `27 s/run`).

## 4. Modified Files & Functions

- `server/range_seat.py` (new): `pouch_params_at`, `pouch_inner_u`, `sling_rig_frame`, `cannon_rig_frame`, `cannon_lift`, `seat_pose`, `seat_hello_spec`, `_project_sling`, `_project_cannon`, `_initial_seated_pos`, `_tet_vols`, `_uninvert_tets`, `_solve_seat_knot`, `SeatDeformer` (`clear`, `_rest_tet_data`, `_angle_knots`, `_table`, `_ensure_knot`, `warm_one`, `seat_deform`).
- `server/range_world.py`: `RangeWorld.__init__`, `_ensure_seating`, `_gear_levels`, `_seat_cache_key`, `_seat_apply`, `is_seated_idle`, `step_seat`, `on_preset_changed`, `_fresh_body`, `_launch`, `command` (`range_aim`, `range_level`, `range_kit`, `range_buy`), `hello`, `scene`.
- `server/toy_backend.py`: `ToyBackend.__init__`, `apply_command` (`set_preset`), `step` (seated idle path).
- `client/src/range_logic.js`: `SLING_FORK`, `SLING_POUCH`, `CANNON_RIG`, `seatOf`, `pouchParamsAt`, `pouchInnerU`, `slingRigFrame`, `cannonRigFrame`, `bandCurvePoints`.
- `client/src/range_view.js`: `configure`, `_buildPouchGeometry`, `_updatePouchGeometry`, `_buildBandGeometry`, `_updateBandGeometry`, `_buildLaunchers`, `getLauncherRigData`, `setSeatSync`, `launcherPoints`, `_setCharge`, `seatNow`, `release`, `_seatBeats`, `_placeCannon`, `_placePouch`.
- `client/src/range_look/rigs.js`: `_dressLaunchers` (3D twin-post oak/iron/brass fork, adopt live parametric pouch & curved depth bands, align Cannon rubber plate face to `plateX`).
- `client/src/range_mode.js`: `override.apply`, `onScene`, `resetSeatSync`, `sendAim`, `aimAtSeq`, `seatSyncNow`, `aimUpdate`, `cancelAim`, `up`, `update`, `window.__squishyRange` (`getLauncherRigData`, `setDebugCamera`, `captureCanvasDataUrl`, `setAimState`).
- `tests/server/test_range.py`, `tests/e2e/test_range_logic.mjs`: upright rest-mesh air-drag test update, seat solver zero-penetration / material sag / gear / hand-off / drag-repeatability tests, and 3D rig contract unit tests.

## 5. Commits on Branch `seat`
- `40c97ea` — `range seat: stateless 3D soft-body seat solver and shared launcher geometry`
- `78e74fb` — `range seat: wire server seated state, range_aim, and zero-swap release`
- `a1fe868` — `range seat: 3D twin-post fork, curved pouch, depth bands, and synced release`
- `46bf597` — `Tune 3D fork clearance, Jelly vs Rubber drape, Cannon balance, and seat sync`
- `156240e` — `Reset release beat on room re-entry and tune Cannon plate_off for s6 band`
- `286e06e` — `Add seat worklog documenting 3D soft-body seat implementation and M6 verification`

## 6. Merge with `origin/main` (`a934afa`, incl. `7c1ae50` & `62b4b63`)

Merged `origin/main` (`a934afa`: 3rd art pass of `range_look`, launch layout/aim overhaul with 400 px pull, wheel zoom during aim, `BOOP_MARK` ring, solid scaled aim arrow, per-stage `startZoom`, lower ground line `seatUp`, and flight camera fix) cleanly into `seat` while preserving 100% of our 3D soft-body seat and every `main` feature:

- **Semantic merge fixes (`bee6564`)**:
  - Exported standing height `rest_h_m` in `seat_hello_spec()` (`server/range_seat.py`, `server/range_world.py`) and read it in `range_mode.js:boopScalePx()` so Proof 2's standing-height scale check uses Boop's standing height (`0.400 m`) rather than curled/horizontal seated Y-span.
  - Cleared `camera.view` (`LENS.liftFrac` offset) inside `range_mode.js:override.apply` when `debugCam` is active.
  - Tracked `s.testAim` alongside `s.aim` in `range_mode.js` so `setAimState()` arrows persist and rescale with zoom without interfering with real pointer drags.
- **Seat proof updated for 3D soft-body seat & 3rd look pass (`bee6564`, `bc7ad0c`, `c3bbb40`)**:
  - Fixed `range_seat_proof.py:band_share` dead-code occlusion bug (`best = max(0, -1)` never triggered `-1`, causing `main`'s solid white aim arrow to fail the 50% band floor) and sampled our 3D curved bands cleanly (`share = [1.0, 1.0]`, `tip_gap = 0.0 px`).
  - Filtered wind-animated grass diffs in `measure()` while keeping Boop's adjacent solid body blobs across the foreground 3D red sling band.
- **Mac `m6` (Apple M6 Metal) verification (`seat-merge-1`, `seat-merge-2`, `seat-merge-3`)**:
  - `node --test tests/e2e/test_range_logic.mjs tests/e2e/test_range_look_shade.mjs`: **60/60 pass**.
  - `tests/server/test_range.py`: **31/31 pass**.
  - Hand-off & repeatability audit (160 aims across Sling/Cannon, all 4 materials): **`max_pos_err = 0.000000 m`, `max_rot_err = 0.0000 deg`, `bit_equal = true`**.
  - Proof 1 (`tests/server/range_proof.py`): **`PROOF 1: ok`** (all 6 stages clear inside `0.20–0.25` bands, Stage 5 all 4 materials clear, full pull fails on every stage, 6 stages in 19 runs / 8.55 min; 7-of-132 class changes unchanged from `3.3`, all acceptable).
  - Proof 2 with camera check (`tests/e2e/range_page_proof.py`, `1280x720` & `1920x1080`): **`PROOF 2: ok`** (`0` console/page errors, `60.0 fps`, `fov [22]`, `roll 0`, `distance_span_m 0.0`, `pan 0.0`, `shakes 0`, `accel_max 150.9`, `seat/frame/drags/boop_size/no_text/debris` all PASS).
  - Seat Proof (`tests/e2e/range_seat_proof.py`, `server`, `1920x1080`, all 4 materials): **`SEAT PROOF PASS`** — Sling drag errors `3.7–7.3 px` (tol `19.0`), bands `[1.0, 1.0]`, tip gap `0.0 px`; Cannon drag errors `1.6–6.1 px` (tol `14.6`), plate ok; zero-jump release.
  - Pull & Start-View Shots (`tests/e2e/range_pull_shots.py`, `1920x1080`, Rubber): **`PULL SHOTS PASS`** (all 6 start zooms `1.273–3.773`, full pull margins `>= 50.7 px`, zoom during aim & widest-zoom release ok).
  - Dedicated `1920x1080` Metal GPU shots (entered through Room, non-default Rubber `preset=2`, `0` console/page errors, all 23 PNGs visually verified): `C:/Users/Kyler/.t3/userdata/providers/antigravity/f0c2c5383ab98cb67e593048a7ed5ac9e7d120465fb38e1787aa9d6caec2fcc7/antigravity-acp/brain/9afca592-f766-4499-8b3b-6a2e324ac573/scratch/out_merge2/merge_shots/`.
