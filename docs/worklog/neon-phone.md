# Worklog: phone & slow-device web preview, prop aiming, and fast-flick passthrough

**Owner:** `neon-client` (with `server/core.py`, `server/web_entry.py`, and prop-aim/dt-scaling updates in `server/toy_backend.py`)
**Date:** 2026-12-06
**Status:** done. All Node tests pass, all server real-time & prop-aim tests pass, built preview verified in Chromium on a helper GPU machine across 390x844, 844x390, and 768x1024 viewports with 1x, 4x, 6x, and 12x slowdown (0 console errors). Playwright WebKit is not installed on the helper machine.

## What was built

### 1. Real-time speed on slow devices (no slow motion)
- **`server/core.py`**: `ServerCore.step_tick_bundle(wall_dt=..., max_substeps=...)` accepts optional elapsed wall time `wall_dt` (clamped to `<= 0.10 s` so background pauses never burst). When supplied, `sim_time` advances by `wall_dt * time_scale` with `n_substeps <= max_substeps` and scaled `step_dt = consumed / n_substeps`. When `wall_dt is None`, behavior is byte-for-byte unchanged for the live server and all existing tests.
- **`server/toy_backend.py`**: Substep integration scales per-substep damping, shape-matching stiffness, pose gain, friction, and semi-implicit grab/pin spring denominators consistently when `dt != caps.dt` (while staying bit-exact at nominal `dt = 1/300 s`). Also precomputes `surf_edge_inv_rest_len2` to skip 4,578 per-tick `sqrt` calls.
- **`server/web_entry.py`**: `WebSession.tick(wall_dt, max_substeps)` and `tick_packed(wall_dt, max_substeps)` forward adaptive pacing and expose `sim_time` and `last_substeps`.
- **`client/src/preview_worker.js`**: Three adaptive pacing tiers driven by EWMA tick cost with hysteresis:
  - Tier 0 (fast): 60 Hz, 5 substeps
  - Tier 1 (moderate): 45 Hz, 3 substeps
  - Tier 2 (slow/mobile CPU): 30 Hz, 2 substeps
  Worker passes actual elapsed `wall_dt` each tick and reports `realtime_ratio`, `sim_time`, `effective_tick_hz`, `substeps_mean`, and `adapt_tier` in `perf` messages. Client `ClientState` interpolates smoothly at 60 FPS across 45/30/20 Hz snapshots.

### 2. Finger play, fast-flick power, and gentle trauma-synced vibration
- **`client/src/touch_haptics.js`**: Pure zero-DOM module implementing:
  - `computeTouchPickRadiusPx(w, h)`: screen-scaled forgiving touch radius (`clamp(min(w, h) * 0.11, 32, 64)` px — 42.9 px on 390x844/844x390, 64 px on 768x1024).
  - `pickNearestTouchVertex(...)`: zero-allocation camera-projected vertex picker preferring the front-most vertex on direct hits and falling back to the nearest live surface vertex within the forgiving touch radius.
  - `computeTouchFlickVelocity(...)`: estimates swipe speed right before liftoff.
  - `HitVibrationController`: `navigator.vibrate` gated behind Boop Senses (`effectiveSenses.master && effectiveSenses.pseudoHaptics`), `reducedMotion`, feel `intensity`, user gesture, and a 65 ms rate-limit cooldown. Follows the `CameraFeelRig` trauma rule (`trauma^2`, linear decay `1.35/s`) with short, gentle pulses (`8..26 ms` single tap; `[14..24, 22, 9..16] ms` on heavy slams/tears).
- **`client/src/input.js`**:
  - Native multi-touch: one finger grabs/acts with forgiving `pick_vertex` (protocol v1 §3.1); a **second finger never breaks an active grab or held prop**; two fingers on empty space orbit and pinch-zoom the camera (zero automatic camera motion on single touch).
  - Processes every `ev.getCoalescedEvents()` sample so 120/240 Hz mice and touchscreens deliver full pointer speed.
  - `releaseAll()` releases active grabs cleanly on `visibilitychange` (hidden), `pagehide`, `blur`, and matching `lostpointercapture`.
- **`client/src/pseudo_haptics.js`**: Added smooth `flickBypass` (`450..1400 px/s` or `0.8..2.5 m/s`): resistance remains for slow careful pulls while high-speed mouse/finger yanks shrink virtual cursor lag to ~0 so >= 90% of real pointer speed reaches the server.

### 3. Effortless Ball / Crate / Bowling aiming (protocol v1, zero wire changes)
- **`server/toy_backend.py`**: On `tool in (3, 4, 5)` press without picking an existing prop, spawns the prop on the camera side inside room bounds along the ray to the aimed point (`_prop_aim_point`, `_prop_camera_side_spawn`). On release with almost no drag (`< 0.06 m`, `< 1.2 m/s`), launches the prop with gravity-compensated ballistic velocity (`_compute_tap_throw_vel`, honoring normal/flipped/zero gravity) straight into the clicked/tapped spot on Boop. Dragging still flings along the drag velocity.
- **`client/src/input.js` + `client/index.html` + `client/src/main.js`**: Transparent 2D `<canvas id="aim-overlay">` draws a live dashed ballistic arc and target reticle (hover preview on mouse, locked-on tap arc or blue drag-fling parabolic arc while holding) without modifying `scene.js` or moving the camera.
- **`client/src/hud.js`**: One-line `#tool-hint-pill` above the tool bar when Ball, Crate, or Bowling is selected (`"Tap Boop to throw, or drag to fling"` on touch, `"Click Boop to throw, or drag to fling"` on mouse).

### 4. Phone & tablet layout, audio unlock, and clean background resume
- **`client/styles.css` + `client/preview.css` + `client/index.html`**:
  - `viewport-fit=cover` and `env(safe-area-inset-*)` padding.
  - Responsive single-row top bar on `<= 900 px` / short landscape (`<= 460 px` height), hiding desktop duplicates already in Settings; all visible buttons `>= 44x44 px`; horizontally scrollable tool bar; scrollable `#settings-panel` (`100dvh`, `touch-action: pan-y`, `overscroll-behavior: contain`); `#preview-standin` always visible with clear breathing room below the dock.
  - Preserved camera-still-by-default (`#set-camera-shake` unchecked in `client/index.html`).
- **`client/src/main.js` + `client/src/preview_boot.js` + `client/src/local_socket.js`**:
  - Capture-phase `touchstart`/`pointerdown`/`touchend` audio unlock + resume (including iOS `"interrupted"` state and silent 1-sample iOS wake buffer) without modifying `audio.js`.
  - Backgrounding (`visibilitychange` / `pagehide`) pauses worker ticks and releases grabs; returning refreshes watchdog timestamps and resumes cleanly with zero burst.
  - Responsive camera framing on load and orientation change only (never moves the camera during play).

## Measurements

### Python CPU real-time & prop-aim proof (`tests/server/test_realtime_and_prop_aim.py`)
- Falling Boop over `0.30 s` wall time: `sim_time` within 2% of `0.30 s` and vertical drop within 10% of the 60 Hz reference at **60 Hz (5 substeps)**, **30 Hz (3 substeps)**, and **20 Hz (2 substeps)**, with 0 rollbacks and 0 NaN.
- Slow-motion `0.25x` at 30 Hz and grab+flick throw at 20 Hz pass cleanly.
- Ball (3), Crate (4), and Bowling (5) click/tap throws spawn on the camera side and produce `EV_IMPACT` collisions with Boop; drag-fling throws along the drag vector.

### Node unit tests (`tests/e2e/test_phone_touch_and_aim.mjs` + full `tests/e2e/*.mjs`)
- 7 new tests covering forgiving touch pick, flick velocity, trauma-synced gentle vibration, prop ballistic aim math (normal/flipped/zero-G), `LocalHub.setVisibility`, multi-touch grab protection, and fast mouse flicks at **5 and 10 world units/s** with senses ON + 240 Hz coalesced events delivering **>= 90%** of real pointer speed.

### Built preview on helper GPU machine (`tests/tools_mac/jobs/preview_phone.cjs`, Chromium Metal GPU)
Ready wall time: `2,072 ms`. Console errors: **0**. Failed requests: **0**.

| Condition (page CDP + worker slowdown) | Ticks/s | Tier (substeps) | Tick mean / p95 | Real-time ratio (worker / wall) | Frame time p50 / p95 / p99 | Errors |
|---|---:|---|---:|---:|---:|---:|
| 1x (baseline) | 59.97 | T0 (4.76) | 5.95 / 6.57 ms | 1.000 / 1.006 | 16.7 / 16.7 / 16.8 ms | 0 |
| 4x | 45.00 | T1 (3.00) | 12.30 / 12.92 ms | 1.000 / 1.014 | 16.7 / 16.8 / 16.8 ms | 0 |
| 6x | 29.96 | T2 (2.00) | 13.01 / 13.62 ms | 1.000 / 1.017 | 16.7 / 16.7 / 16.8 ms | 0 |
| 6x page + 12x worker | 29.99 | T2 (2.00) | 25.99 / 27.30 ms | 1.000 / 1.022 | 16.7 / 16.8 / 16.8 ms | 0 |

*(Note: Chromium CDP `Emulation.setCPUThrottlingRate` throttles the main renderer thread and does not throttle dedicated Web Workers; the job applies CDP throttling to the page and mirrors the slowdown inside the worker via `setWorkerSlowdown` so the adaptive worker pacing is genuinely exercised.)*

| Viewport | Boop HUD overlaps | Min button size (W x H) | Small buttons (<44 px) | Settings scrolls | Stand-in label visible |
|---|---:|---|---:|---|---|
| 390 x 844 (phone portrait) | 0 | 46 x 44 px | 0 | yes | yes |
| 844 x 390 (phone landscape) | 0 | 46 x 44 px | 0 | yes | yes |
| 768 x 1024 (tablet portrait) | 0 | 46 x 44 px | 0 | yes | yes |

Finger-play & lifecycle checks on 390 x 844:
- Audio locked before first touch (`true`), unlocked on first touch (`true`).
- Fat-finger grab 20 px outside Boop's silhouette (`true`), second finger down/move/up kept Finger 1's grab (`true`).
- Flick throw: `max_core_speed = 2.63 m/s`, `max_disp = 440 px`.
- Ball tap-to-throw: hint `"Tap Boop to throw, or drag to fling"`, prop spawned (`true`), hit Boop (`true`).
- Background/resume (1.2 s hidden while grabbing): `hidden_snapshots_delta = 0`, `resume_snapshots_300ms = 18` (zero burst), no stuck grab (`true`), `connectionState = "ready"`.

## Not verified
- **Playwright WebKit / iOS Safari**: WebKit browser binary is not installed on the helper machine (`webkit_available: false`, missing `pw_run.sh`). Real iPhone hardware (iOS Safari audio unlock, AudioWorklets, notch safe areas, real `navigator.vibrate` on Android) was not tested.
- **Real phone touch latency & thermal throttling** over cellular/Wi-Fi cold CDN fetch (helper machine had warm cache and fast Ethernet).

## Safe to ship first
- All changes in `client/src/touch_haptics.js`, `client/src/input.js`, `client/src/pseudo_haptics.js`, `client/src/hud.js`, `client/src/preview_*.js`, `client/src/local_socket.js`, `client/index.html`, `client/styles.css`, `client/preview.css`, `client/src/main.js`, `server/core.py`, `server/web_entry.py`, and the prop-aim / dt-scaling helpers in `server/toy_backend.py` are ready to rebuild and redeploy immediately (once the sibling Visceral physics session lands its `toy_backend.py` body pass).
