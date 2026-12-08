# Worklog: Step 1b — Flight Model, Brick Viaduct & Endless Open Field (`fly`)

Date: 2026-12-08  
Branch: `fly` (from `main` at `910393c`)  
Worktree: `wt-fly` (zero edits to live checkout)

## 1. What Was Built

1. **Flight Model (`server/range_flight.py`, wired via `server/range_world.py`)**
   - **60 Hz outline drag** (`air_every = 1` whenever `spread > 0.05` or on any long course; 30 Hz retained on tucked S1–S6 flights so all 132 existing short-stage launches remain bit-identical to `main`).
   - **Pose-Coupled Circulation Wing Polar (`compute_wing_polar`)**: reads Boop's real deformed hand span (`||c[5] - c[7]||`) + pose blend, live angle of attack $\alpha$ vs relative airflow $v_a = v_{\text{com}} - w(\text{com})$, cambered pre-stall + smooth post-stall polar, fairing bluff-drag cut (`Bare` `S=0.14 / AR=3.2 / fair=0.38`, `Paper Wings` `S=0.28 / AR=5.0 / fair=0.62`, `Stunt Glider` `S=0.42 / AR=6.5 / cd0=0.035 / fair=0.76`), `1.9 g` lift cap, and flutter-free cluster force distribution (`wing_cluster_weights`: `1.5×` on `upper_arm_l/r`, `0` on `hand_l/r`).
   - **Airflow-Trimmed Glider Righting Reflex (`compute_glide_steer`)**: trims pitch to $\operatorname{clamp}(\max(\gamma + 8.5^\circ, +2.0^\circ), -20^\circ, +18^\circ)$ at $\omega_n = 11\text{ rad/s}$ — peak-$L/D$ glide in cruise and automatic airbrake flare in a dive, on **one input only** (Hold = spread/glide/flare, Release = tuck/dive; no booster button).
   - **Far-from-origin numerical stability (`server/toy_backend.py::_step_soft_body`)**: inside `if use_rel:` (`range.on and |x| > 64 m`), shifts `c_goal`, `centers[n_p]`, and `pg_center` by `[x_ref[0], 0, 0]` before `W_fused @ goal_rhs` and subtracts `(pos - x_shift)`, eliminating float32 SGEMM cancellation jitter at 1–1.5 km with 0-bit change for $|x| \le 64\text{ m}$.

2. **Brick Viaduct (`165 m × 26 m`, free loadout, no pay)**
   - Launch pier at `y = 5.0 m` (`pier` + grounded `pier_post`), updraft fan at `x = 62 m` (`r = 5.5 m, h = 26 m, w0 = 58 m/s`), mid-viaduct concrete pier at `x = 78 m` (`y = 0..16.2 m`, making riding the `62 m` fan structurally essential for both launchers), brick wall at `x = 120 m` (`y = 0..11.0 m, need_n = 1900 N, slab_mass_kg = 3.2 kg`) under concrete cap (`y = 11.2..24.0 m`), and backstop at `x = 136 m` (flare helps, not mandatory).
   - Default free loadout (Cannon T3, Stunt Glider T2, Armor T2, Gummy) clears out of the box; Sling gets the free-course Long Band (`32 m/s, 1.02 m` stroke) so both launchers clear via distinct lines (Cannon flat/fast `24°`, Sling high/steep `34°`). Wallet/pay stays intact behind the free-course flag; S1–S6 (`rl.LEVELS`, `rp.KIT`) are untouched.

3. **Endless Open Field (`"field"`, separate top-bar entry beside Stages, no goal, no pay)**
   - Repeating `80 m` sections starting at `x = 40 m`, dynamically streamed around Boop in `RangeWorld._build_field_window` and rendered via a 3-section rolling pool in `RangeFlightView` (plus seamless lane continuation past `650 m`).
   - Alternates tall smooth updraft fans (`r = 6.5 m, h = 32 m, w0 = 52 m/s`), `10 m` bounce pads (`pad_speed_max = 25 m/s`), forward-canted speed kicker pads (normal pointing up-and-right to restore forward speed + height), and `10 m` soft skip cushions (`restitution = 0.97, slip_keep = 0.998`).
   - Top bar shows live `Distance` and `Best` (persisted via `range_restore` / `localStorage`) and a rolling `180 m` ahead-scanner; physical `50 m` distance signboards line the deck (`z = -1.35 m`).

4. **Speed Readability, Quiet Top Bar & Fast Retry (`client/src/range_flight_view.js`, `client/src/range_flight_ui.js`)**
   - 3-band slipstream air streaks around Boop (`7–14 / 14–21 / >21 m/s`), swept dihedral Glide Suit wings on Boop's back, feathered rising wind wisps on fans, midground terracotta viaduct archway (`x = 120, z = -58`) and fan beacon (`x = 62, z = -22`), red deck dive chevrons (`x = 85, 95, 105`), distance boards (`25 m` Viaduct / `50 m` Field), and quiet top-bar side Course Map / Ahead-Scanner.
   - Zero camera zoom, shake, or roll; zero DOM text over the play space; compact launcher-only Free Loadout strip hidden during flight; fast landing settle (`LONG_TURF_BRAKE_RATE`, fast rest/clear holds) and one-key `Again` (`R`), including mid-flight.

---

## 2. Measured Proofs (All Run on Mac Lab `m6`, Apple M6)

### A. Flight Model Table (`tests/server/range_flight_proof.py`, Cannon T3 `0.85 @ 28°`, pier `5 m`, open air, Glide T2)

| Technique (Hold / Release only) | Air Dist | Total Dist | Max H | Time | Rollbacks |
|---|---:|---:|---:|---:|---:|
| Tuck all the way | `90.3 m` | `105.6 m` | `14.2 m` | `6.3 s` | `0` |
| Spread early (`t >= 0.2 s`) | `107.5 m` | `114.8 m` | `15.7 m` | `8.2 s` | `0` |
| Apex glide (`t >= 1.7 s`) | `171.4 m` | `181.4 m` | `15.1 m` | `11.4 s` | `0` |
| **Swoop-pump (1 dip)** | **`189.9 m` (`+18.5 m`)** | **`202.0 m`** | `14.2 m` | `12.4 s` | `0` |
| Sloppy pump (2 deep dips) | `102.0 m` (`-69.5 m`) | `123.2 m` | `14.2 m` | `6.8 s` | `0` |

- **First-second divergence (`t = 1.0 s`):**
  - `10°` flat launch (Glide T2): `dy = +0.99 m`, `dv = -8.76 m/s`.
  - `28°` climb (Glide T0 / T1 / T2): `dv = -1.21 / -2.71 / -4.24 m/s`, `dx = -0.84 / -1.78 / -2.64 m`, live lift `26.3 / 39.0 / 53.3 N`.
- **Glide Suit progression (`t >= 1.3 s`):** Bare T0 `115.6 m` < Paper T1 `131.8 m` < Stunt Glider T2 `147.0 m` (and `171.4 m` at optimal `1.7 s` apex opening).

### B. Brick Viaduct Proof — Both Launchers (`tests/server/range_flight_proof.py`)

| Check | Cannon T3 (`24°`, sweet `0.85`) | Sling Long (`32 m/s, 1.02 m`, `34°`, sweet `0.85`) |
|---|---|---|
| Weak (`0.50`) | `weak/short` (`39.3 m`, `0 N`) | `weak/short` (`44.8 m`, `0 N`) |
| Full pull (`1.00`, all angles) | `pop leg_l/crush_launch`, **`0` clears** | `ko torso/crush_launch`, **`0` clears** |
| No glide (tuck all way) | `weak/short` (`77.9 m`, `0 N`) | `weak/short` (`77.9 m`, `0 N`) |
| No dive (hold over cap) | `weak/short` (`119.9 m`, `0 N` on cap) | `weak/short` (`119.9 m`, `0 N` on cap) |
| No fan (`fan` removed) | `weak/short` (`77.9 m`, `0 N` on mid-pier) | `weak/short` (`77.9 m`, `0 N` on mid-pier) |
| Skill clear (`0.85`) | **`clear`** (`135.9 m`, `1933/1900 N`, `vW=20.7 m/s`, land `1.78 s`) | **`clear`** (`134.6 m`, `1909/1900 N`, `vW=20.9 m/s`, land `2.07 s`) |
| No flare (`0.85`) | `clear` (`133.8 m`) — flare helps, not mandatory | `clear` (`134.5 m`) — flare helps, not mandatory |
| **Fair pull band** | **`0.70–0.90` (`0.20`)** | **`0.70–0.85` (`0.15`)** |
| **Open timing window** | **`1.60 s` (`0.4–2.0 s`)** | **`2.40 s` (`0.2–2.6 s`)** |
| **Dive timing window** | **`2.00 s` (`2.6–4.6 s`)** | **`2.80 s` (`3.0–5.8 s`)** |

*(Reference: paid Sling T3 `26 m/s / 0.65 m` stops at `77.9 m` on Viaduct — the free-course Long Band is what unlocks Sling's high viaduct line without altering S1–S6 Sling tiers.)*

### C. Endless Open Field & Far-Origin Soundness (`tests/server/range_flight_proof.py`)

- Passive tuck: `128.0 m` (`8.9 s`, `0` rollbacks)
- Skilled Cannon swoop-chain (`0.85 @ 26°`): **`657.5 m`** (`55.7 s`, `6` bounces, `0` rollbacks)
- Skilled Sling Long swoop-chain (`0.85 @ 38°`): **`657.8 m`** (`58.1 s`, `7` bounces, `0` rollbacks)
- Live 1920x1080 real-GPU browser Space-controlled runs: `500.0 m` (`fly-gpu2`) and `338.0 m` (`fly-gpu4`, zero camera shake/roll/zoom over 1,640–2,757 flight frames)
- Numerical soundness after 120 ticks at rest:
  - `@20 m`: `vmax = 0.03955 m/s`, `vol = 0.99554`, `inv = 0`
  - `@1000 m`: `vmax = 0.00800 m/s`, `vol = 0.99597`, `inv = 0`
  - `@1500 m`: `vmax = 0.01602 m/s`, `vol = 0.99597`, `inv = 0`

### D. Tick Cost, Determinism & Regression Suites

- **Desktop native tick cost in active 60 Hz glide flight (Apple M6):** `3.26–3.95 ms` mean, `2.68–3.02 ms` p50, `6.6–7.9 ms` p95, `0` rollbacks.
- **Real Pyodide web preview (`scripts/build_preview.py`, Apple M6 Chromium):** `ready = 1.83 s`, active Viaduct glide flight `tick_ms_mean = 11.82 ms`, `tick_ms_p50 = 11.09 ms`, `tick_ms_p95 = 35.3 ms` (2-tick `substep_split` spike on launch/breach), `py_tick_ms_mean = 11.75 ms`, `51.7` ticks/s (`0.86×` realtime), `0` console/page errors.
- **Determinism after `Again` (`R`):**
  - Native Python: **bit-exact** vertex positions & velocities (`np.array_equal`) after both mid-flight `Again` and post-other-flight `Again` on both Viaduct and Open Field.
  - Real Pyodide browser: identical `lastRun` measures (`77.917 m`, `11.994 m`, `28.903 m/s`, `3.9 s`, `11482.8 N`) across `KeyR` retries.
- **132-launch comparison vs `main` (`910393c`, `tests/server/range_compare_132.py`):** **`0` diffs, `132/132` bit-equal**, `max_dist_diff = 0.0 m`, `max_force_diff = 0.0 N`.
- **Six short stages (`tests/server/range_proof.py`):** every weak/clear/band/aim/full-pull/stuck/old-stage check passed; `PROOF 1` reported the single pre-existing arm64 `main` gap (`runs 10-13: 4 runs to buy Helmet x2.4 $150`, bit-identical to `main`).
- **`pytest tests/server -q`:** **`269 passed, 1 skipped, 2 failed`** (only pre-existing Mac failures: `test_touch_controls_ergonomics.py::test_gate_h1_drag_nail_hang_and_four_limbs_hold_10s` five-nails & `test_soak.py::test_free_mode_memory_soak` `40 >= 50` under guard nice 10; `test_far_from_the_origin_boop_rests_like_at_home` now **PASSES**).
- **`node --test tests/e2e/*.mjs`:** **`259/260 passed`** (only pre-existing Mac failure: `test_protocol_js.mjs` `.venv/Scripts/python.exe`).

---

## 3. Visual Inspection & Real-GPU Captures (1920×1080 Metal Chromium, Apple M6)

All captures entered through the play room (`#btn-range`) on `ANGLE Metal Renderer: Apple M6` with real pointer drags & `Space` input (`tests/e2e/out/fly_proof_final/`):
- **Brick Viaduct (6 stills + clip):** `viaduct_01_pull.png`, `viaduct_02_climb.png`, `viaduct_03_fan_glide.png`, `viaduct_04_dive.png`, `viaduct_05_hit.png`, `viaduct_06_stop.png`, `viaduct_clear.mp4` (`7.36 MB`, `max_abs_roll = 0`, `fov_span = 0`, `z_span_m = 0`, `0` text violations, mid-flight `R` verified).
- **Open Field (4 stills + clip):** `field_01_launch.png`, `field_02_fan_soar.png`, `field_03_pad_chain.png`, `field_04_far_run.png`, `field_run.mp4` (`14.61 MB`, `338 m`, `max_abs_roll = 0`, `fov_span = 0`, `z_span_m = 0`, `0` text violations).
- **Bugs caught and fixed via visual inspection of frames:**
  1. `.rg-stage` wrapped vertically onto the play space and clipped `Dough` -> fixed with `white-space: nowrap; flex-shrink: 0;` and hiding `stageGoal` on free courses.
  2. `#range-money` (`$0.00`) remained visible because `.rm-pill{display:flex}` overrode `[hidden]` -> fixed with `#range-money[hidden]{display:none !important}`.
  3. Duplicate `Open Field` label at launcher -> hid `stageBox` when `course === "field"`.
  4. Glide Suit wings initially rendered vertical (`±Y`) in side view -> rebuilt as swept `±Z` wings with upward dihedral folding backward along Boop's back.
  5. Updraft fan ribbons looked like solid stripes -> replaced with staggered translucent feathered wind wisps + soft upward chevrons, and added atmospheric fog haze to the viaduct archway.

---

## 4. Changed Existing Functions & New Files

**New files:** `server/range_flight.py`, `client/src/range_flight_view.js`, `client/src/range_flight_ui.js`, `tests/server/range_flight_proof.py`, `tests/server/range_compare_132.py`, `tests/server/test_range_flight.py`, `tests/server/run_fly_phys_mac.py`, `tests/server/run_fly_all_mac.py`, `tests/e2e/range_fly_proof_mac.cjs`, `docs/worklog/fly.md`.

**Existing functions modified (zero edits to seat/pouch/band/launch-stroke, `range_logic.js`, or `range_look/*`):**
- `server/room_build.py`: `PieceSpace.set_bounds` (use `self.height_max`).
- `server/range_pieces.py`: `RangeSpace.__init__`, `RangeRig.build`, `RangeRig._goal_hook`, `rows_json`.
- `server/toy_backend.py`: `ToyBackend._step_soft_body` (far-origin float32 shift inside `if use_rel:`).
- `server/range_world.py`: `RangeObject.to_json`, `RangeWorld.__init__`, `bind_asset`, `level_row`, `_build_field_window` (new), `_build_level`, `pull_length_m`, `kit_json`, `contacts_begin`, `contacts_end`, `wind_at`, `tick_begin`, `_add_glide`, `_compute_steer`, `object_contacts`, `substep_split`, `tick_end`, `_result`, `_finish_run`, `hello`, `scene`, `_fresh_body`, `_place`, `command`.
- `client/src/range_view.js`: `RangeView.constructor`, `configure`, `setLevel`, `clearFx`, `update`.
- `client/src/range_mode.js`: `mountRange` (CSS/DOM/`onHello`/`onScene`/`keydown`), `levelRow`, `frames`, `launcherLevels`, `renderCard`, `refreshUi`, `renderDrawer`, `fire`, `update`, `api.getState`.

**Hand-off notes for sibling branches:**
- `range`: `ScrollTarget.update` currently clamps `xMax` using `level.size[0]` (`2000 m` on Open Field); uncapping `xMax` when `level.endless` is true lets runs go beyond `2 km`.
- `look`: `RangeFlightView._buildEndlessLane` extends the wooden deck past `650 m` without touching `range_look/*`; `range_look` can later dress the fan, kicker, bouncer, archway, and wings via `view.flight`.

---

## 5. What Is Not Proved Yet

1. **Real no-GPU laptop hardware timing:** Pyodide WASM on Apple M6 measured `11.82 ms` mean / `11.09 ms` p50 / `35.3 ms` p95 (`51.7` ticks/s, `0.86×` realtime) with 60 Hz 3,052-tri outline drag + legacy `SPLIT_MAX = 8` launch/hit spikes. Real timing on a slower integrated-GPU laptop is not yet measured; if over budget there, all machines should switch together to the 10-cluster ellipsoid drag model + `SPLIT_MAX = 2` (Condition 5).
2. **Human feel tuning:** Viaduct backstop/flare necessity (`136 m` currently makes flare optional) and Open Field feature rhythm are proved by scripts and visual review, awaiting owner hands-on playtest.
3. **Pre-existing Mac suite failures (unchanged from `main`):** `range_proof.py` S5 4-run buy gap (identical to `main`, 132/132 bit-equal), `test_touch_controls_ergonomics.py` five nails, `test_soak.py` guard nice-10 tick count, `test_protocol_js.mjs` hardcoded Windows `.venv` path.

---

## 6. Post-Merge Update (`origin/main` `a934afa` + `b3c79a6` Seat + `c63124e` Pan / Aim Gauge / Shop)

Merged `origin/main` through `c63124e` onto `fly` while keeping every `main` and `fly` feature intact:

1. **Camera, Pan & Aim Gauge on Long Courses (`client/src/range_logic.js`, `client/src/range_pan.js`, `client/src/range_mode.js`, `server/range_flight.py`)**
   - Uncapped `ScrollTarget.update`, `PlanView.limits`, and `LookPan.limits` to `Infinity` when `level.endless` is true so endless flight follow and post-run look pan smoothly past `2000 m` (verified past `2300 m` / `2500 m` in `test_range_logic.mjs`).
   - Added `start_target` on Brick Viaduct (`[58.5, 67.5, 0, 12]`, `startZoom = 9.766`, `w = 97.7 m`) and Open Field (`[39.0, 46.5, 0, 12]`, `startZoom = 6.719`, `w = 67.2 m`) so both open framing Boop (`BOOP_MARK` ring), launcher, and first updraft fan; player wheel-zoom stays their own in flight with zero shake, roll, or auto-zoom.
   - Edge pan tabs (`#range-pan-left` / `#range-pan-right`), keyboard/drag pan, `Back to Boop`, post-run `LookPan`, and the Aim Gauge (dial + power meter + top-bar readout) all work on Viaduct and Open Field.

2. **Shop & Flight Gear (`client/src/range_shop.js`, `client/src/range_mode.js`)**
   - Added `Glide Suit` (`Bare`, `Paper Wings`, `Stunt Glider`) and `Long Band` (`Standard Sling`, `Long Band`) to `SHOP` (`classes[2]` `"Flight gear"`, `SHOP.flight`), synced with `HELLO.range.glide_tiers` / `sling_long`.
   - On Brick Viaduct & Open Field (`freeKit`): Shop opens in `"Free loadout"` mode with all 3 classes unlocked and interactive (`Use`, `Fit`, `Wear` -> `range_level` / `range_kit`), and the free-kit run card hides `#btn-range-shop-offer`.
   - On paid S1–S6 stages: Flight gear rows render with a `"Long courses"` badge (`"Included free on Brick Viaduct & Open Field."`), leaving S1–S6 economy, offers, and physics untouched.

3. **Soft-Body Seat Number Shifts & Retunes (`server/range_flight.py`)**
   - Viaduct and Field launches now start from the real seated soft body (`_seat_apply` in `_launch`).
   - Seat softened launch velocity ~2–3%: flight table shifted (`tuck` `90.3 -> 88.3 m`, `apex_glide` `171.4 -> 166.0 m`, `1-dip swoop` `189.9 (+18.5 m) -> 179.7 m (+13.7 m)`, `10°` 1 s flat `dy +0.99 -> +0.70 m, dv -8.76 -> -3.63 m/s`).
   - Adjusted free-course-only parameters to match seated launches across ARM64 & x86_64: `SLING_LONG_MPS = 32.6` (stroke `1.02 m`), Viaduct `bricks` `need_n = 1800 N` (still 50% above paid Sling T3 `1213 N`), and `mid_pier` height `16.2 -> 17.5 m` (5.5 m under fan-glide peak `23–24 m`, cleanly blocking `no_fan` on both launchers).

4. **Final Verified Proofs**
   - **`range_compare_132.py` vs `origin/main` (`c63124e`):** **`132/132` bit-equal**, `0` diffs (`0.0 m` / `0.0 N`).
   - **`range_flight_proof.py`:** **ALL PASS** — Flight Table PASS; Brick Viaduct Cannon T3 PASS (`pull_band 0.70–0.85 = 0.15`, `open 1.20 s`, `dive 3.00 s`, `135.9 m / 1861 N`, `0` full-pull clears); Brick Viaduct Sling Long PASS (`pull_band 0.70–0.85 = 0.15`, `open 1.80 s`, `dive 2.80 s`, `135.9 m / 1914 N`, `0` full-pull clears); Open Field **`730.5 m`** (`7` bounces, `0` rollbacks; `20/1000/1500 m` soundness `vmax=0.00000`, `inv=0`); bit-exact `Again` determinism PASS.
   - **`range_page_proof.py` (Proof 2 + Shop + camera check, `1280x720` & `1920x1080`):** **PASS** (`0` errors, `0` shakes/roll/pan/text hits, `shop` PASS, `seat` PASS).
   - **`range_shop_shots.py` & `range_pan_shots.py` (1920×1080 real RTX 4080 SUPER GPU):** **BOTH PASS** (`0` errors).
   - **`test_range_logic.mjs`:** **`64/64` pass**; `pytest tests/server/test_range.py tests/server/test_range_flight.py`: **`38/38` pass**.
   - **Real 1920×1080 Metal GPU Captures & Pyodide (`Apple M6`, entered through Room, Rubber material, `tests/e2e/out/fly_proof_final/`):**
     - All 12 inspected stills (`viaduct_00_start.png`, `viaduct_00b_shop.png`, `viaduct_00c_pan.png`, `viaduct_01_full_pull.png`, `viaduct_02_fan_glide.png`, `viaduct_03_dive.png`, `viaduct_04_hit.png`, `viaduct_05_stop.png`, `field_00_start.png`, `field_00b_pan.png`, `field_01_pad_chain.png`, `field_02_far_run.png` past `557 m` -> `567.9 m` finish) + both clips (`viaduct_clear.mp4` 10.96 MB, `field_run.mp4` 24.58 MB), `0` console/page errors, `0` shakes/roll/zoom/text violations.
     - Pyodide web preview (with seat + pan + gauge + shop): `13.34 ms` mean / `13.06 ms` p50 / `63.1 ms` p95 (`50.1` ticks/s), bit-equal `Again` determinism (`det: true`), `0` errors.
