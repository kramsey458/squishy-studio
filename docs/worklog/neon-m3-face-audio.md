# Neon M3/M4 Work Log — Reactive Face & Procedural Web Audio

## Overview

Built two client features ahead of their milestones against the locked wire
protocol (`docs/PROTOCOL.md` v1) and verified them strictly on CPU against the
mock server and `OfflineAudioContext`:

1. **Boop's reactive face (M3):** `client/src/face_logic.js` + `client/src/face_rig.js`,
   wired into `client/src/scene.js`, `client/src/state.js`, `client/src/input.js`,
   and `client/src/main.js`.
2. **Procedural Web Audio synthesiser (M4):** `client/src/audio.js`, wired into
   `client/src/main.js`, `client/src/hud.js`, `client/index.html`, and
   `client/styles.css`, with an `OfflineAudioContext` self-test and 16-bit PCM
   WAV export integrated into `tests/e2e/harness.py` (both `--smoke` and gate
   modes).

No new vendored libraries were added. No files outside Neon-owned directories
were modified, and no state-changing git commands were run.

## Key Design Decisions

### A. Reactive Face (`client/src/face_logic.js`, `client/src/face_rig.js`)
- **Pure logic / visual separation:** `face_logic.js` has zero DOM or Three.js
  dependencies so Node v24 tests the state machine, blending, discontinuity
  snapping, blinking, cursor gaze, continuous signal layering, and 3-anchor
  frame math directly.
- **3-anchor affine feature frames (no rigid head transform):**
  `computeAnchorFrame()` builds a column-major 4×4 affine matrix directly from
  each feature's `(origin, rightPt, upPt)` anchors plus `head_centre`
  (`HELLO.anchors` order, ~12 mm rest spacing). Basis scale is clamped to
  `[0.45, 2.0]` and shear dot product to `[-0.55, 0.55]` so eyes and mouth
  squash, stretch, and shear flush with heavily deformed skin without collapsing
  or detaching. If the outward normal ever points toward `head_centre`, both
  normal and right axis flip together so the determinant stays strictly positive
  (never inside-out/backface-culled).
- **Zero per-frame heap allocations:** All scratch matrices, gaze vectors,
  expression parameter objects, curved ellipsoid-hugging eyelid patches, and
  17-station parametric mouth ribbons (upper lip, lower lip, rosy cavity,
  clenched/chattering teeth + dividers, tongue) are pre-allocated once per rig.
- **Distinct expressions for all 11 protocol states (`0..10`):**
  - `0 idle`: relaxed warm oval eyes, soft smile, gentle cursor tracking.
  - `1 look`: widened curious eyes, asymmetric raised brow, small inquisitive grin.
  - `2 lean`: alert narrowed side-glance, asymmetric angled brows, tense slanted mouth.
  - `3 flinch`: crisp `> <` chevron wince eyes, hard V-brows, wavy clenched grimace.
  - `4 dazed`: counter-rotating 2.4-turn 3D spiral eyes with dizzy wobble, lopsided brows, wavy `~` mouth.
  - `5 get_up`: focused half-squint eyelids, strong determined V-brows, tight gritted mouth.
  - `6 limp`: heavy droopy curved eyelids, flat low brows, slack open mouth with tongue peek.
  - `7 held`: wide startled eyes, high worried brows, rounded open "O" mouth.
  - `8 airborne`: super-wide eyes with pinprick pupils, very high brows, tall panicked "AAH!" mouth.
  - `9 frozen`: frost-tinted pale-cyan sclera/iris/teeth, locked gaze, blink suppressed, chattering micro-shiver.
  - `10 happy`: joyful `^ ^` crescent arc eyes, rosy cheek blushes, big beaming D-shaped open smile.
- **Smooth blending & discontinuity:** Exponential damping (`tau = 90 ms`,
  fast `35 ms` on impact wince) blends all 23 numeric parameters continuously.
  `ClientState.sampleFrame()` forwards `SNAP_FLAG.DISCONTINUITY` so resets,
  heals, rollbacks, and `test_place` snap expression parameters immediately.
- **Natural irregular blinking & local cursor gaze:** Deterministic PRNG
  irregular intervals (2.1–5.2 s) with ~18% quick double-blinks, suppressed when
  frozen/flinching/dazed/happy/limp. Local pointer rays from `InputController`
  intersect a plane 8 cm in front of `head_centre` and shift pupils smoothly
  with zero server round-trip.
- **Continuous & transient overlays:** `tear_progress` ramps worried brows,
  squint, mouth wave/grit, and shiver; `core_speed` widens eyes and opens mouth;
  `BODY_FLAG.GRABBED`, `TORN`, and `!POSE_ACTIVE` layer corresponding accents;
  `impact`, `tear`, and `heal` events trigger decaying flinch/wince/joy pulses.
- **Multi-buddy support:** Pre-allocated `BoopFaceRig` pool up to
  `HELLO.limits.max_bodies`, keyed by `SCENE.bodies[].id` and reading each
  buddy's `anchor_first` offset independently.

### B. Procedural Web Audio (`client/src/audio.js`, `client/src/hud.js`)
- **Zero audio files & shared graph:** `SoundSynth` accepts either a live
  `AudioContext` or an `OfflineAudioContext` and constructs the identical master
  chain: `mixBus -> DynamicsCompressorNode (-12 dB, 12:1, 1.5 ms attack) -> WaveShaperNode (smooth tanh ceiling at 0.88, 2x oversample) -> masterGain -> destination`.
- **Physics-driven synthesis:**
  - `impact` & `prop_impact`: loudness and brightness scaled by impulse
    (`magnitude`) and relative speed (`param`), material character from body
    preset (`0 Jelly` wet resonant pitch-drop, `1 Gummy` soft chewy thump,
    `2 Rubber` tonal pitch-rebound boing, `3 Dough` heavy damped thud), and
    party surface modifiers for `floor`/`ceiling`, `wall`, `prop`, and `soft`.
  - Continuous **stretch creak** voice: looping seeded bandpass noise +
    LFO-modulated rubbery resonant oscillator driven by `tear_progress` and
    `|d(tear_progress)/dt|`; completely silent below threshold.
  - `tear` (area-scaled AM-flutter bandpass rip + wet snap pop) and `sliver`
    (volume-scaled small wet plink).
  - Charming original formant-filtered voice-like state chirps (`flinch`,
    `dazed`, `get_up`, `limp`, `held`, `airborne`, `frozen`, `happy`), plus
    `tool`, `heal`, `unlock`, `rollback`, `prop_spawn`, and `prop_remove` cues.
- **Safety & HUD controls:** Hard cap of 16 simultaneous voices with
  lowest-priority/oldest voice stealing; per-event rate limiting (32–80 ms);
  autoplay unlock strictly on first user gesture (`pointerdown`/`keydown`/click)
  with a visible `"Click for sound"` pill in the top bar until unlocked; compact
  mute button (`M` shortcut) and volume slider persisted in `localStorage`
  (`squishy_studio_audio_v1`).
- **Honest audit note:** Nobody on this build can hear. Subjective audio quality
  is not claimed; only objective offline PCM measurements are reported below.

### C. Mock Server & Test Extensions (`tests/e2e/`)
- `tests/e2e/mock_server.py`: added real `second_body` support (two buddies in
  `SCENE.bodies`, `TOPOLOGY`, and `SNAPSHOT.anchors` with `anchor_first` 0 and
  10), `test_face_scenario` (per-body state 0..10, `tear_progress`, `core_speed`,
  flags, discontinuity, and `squash`/`stretch`/`shear`/`head_squash` tet
  deformations), `test_emit_event` (types 1..11), and organic `state`/`tool`/
  `prop_impact` events on live mock interactions.
- `tests/e2e/test_face_and_audio.mjs`: 7 new Node test groups covering all
  11 state presets, blending + discontinuity snap, irregular blink + suppression,
  cursor gaze + freeze lock, continuous signal/event overlays, 3-anchor frame
  math under squash/stretch/shear/inversion/degeneracy, and `SoundSynth`
  graph/rate-limit/voice-stealing/limiter/WAV encoding.
- `tests/e2e/harness.py`: wired the M4 `OfflineAudioContext` render test (saving
  `tests/e2e/out/audio_offline_render.wav`) into **both smoke and gate modes**,
  verified autoplay lock/unlock and `localStorage` persistence, and added
  expression (`filmstrip_expressions.png`) and deformation/gaze/second-buddy
  (`filmstrip_face_deform.png`) filmstrips when `test_face_scenario` is available.

## Attempt Log

| Check | Attempt | Hypothesis | Change | Result |
|---|---:|---|---|---|
| Smoke E2E `face_cursor_gaze_tracks` | 1 | `computeEyeGazeFromRay` intersected the cursor ray 28 cm in front of `head_centre`, which sat only 8 cm from the `face_closeup` camera, clamping ray `t` so `eye_l`'s outward-angled tangent basis stayed slightly negative on right-side cursor moves. | Moved the gaze look plane to 8 cm in front of `head_centre` (matching the cursor depth plane) and widened pupil excursion slightly (`0.44 rx`, `0.40 ry`). | **Pass** (17/17 smoke checks on `f32` and `u16`; visual gaze left/right clearly distinct). |

## How to Run Tests

```powershell
# 1. Node unit tests (protocol cross-codec, client state, reactive face, audio synth)
node --test tests/e2e/test_protocol_js.mjs tests/e2e/test_client_state.mjs tests/e2e/test_face_and_audio.mjs

# 2. Python protocol reference codec, mock server contract, launcher restart & face scenarios
.venv\Scripts\python.exe -m pytest tests/e2e/test_protocol_ref.py tests/e2e/test_mock_and_launcher.py -v

# 3. CPU-only smoke E2E (f32 and u16; software-rendered, NOT valid for GPU gate; runs offline audio test)
.venv\Scripts\python.exe tests/e2e/harness.py --smoke
.venv\Scripts\python.exe tests/e2e/harness.py --smoke --position-encoding u16

# 4. Real-GPU gate E2E (run only when GPU is free and runs/BENCH_ACTIVE is absent)
.venv\Scripts\python.exe tests/e2e/harness.py --headed --url http://127.0.0.1:47800/

# 5. Public-repo hygiene scan
python scripts/prepush_scan.py --all
```

## Measured Test Results

### Unit & Contract Tests
- **Node (`node --test`):** 19/19 passed (0 failed, ~0.38 s).
- **Python (`pytest`):** 14/14 passed (0 failed, ~9.7 s).

### Smoke E2E (Software-Rendered — NOT Valid for GPU Gate)
Renderer: `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)`

| Run | Status | Checks | Console Errors | Frame p50 / p95 (SW) | Latency p50 / p95 (SW) |
|---|---|---:|---:|---:|---:|
| `f32` smoke | pass | 17/17 | 0 | 50.0 / 83.4 ms | 49.2 / 90.4 ms (n=46) |
| `u16` smoke | pass | 17/17 | 0 | 50.0 / 100.0 ms | 45.6 / 90.7 ms (n=46) |

### M4 Offline Audio Render Measurements (`OfflineAudioContext`, 44.1 kHz stereo, 9.0 s)
Saved WAV for owner listening: `tests/e2e/out/audio_offline_render.wav` (1,587,644 bytes, gitignored).

- **Global peak:** `0.66641` (`-3.53 dBFS`), **clipping margin below 1.0:** `0.33359` (asserted `< 0.95`, margin `>= 0.05`).
- **NaN / Inf samples:** `0` / `0`.
- **Initial silence peak (0.00–0.14 s):** `0.00000`.
- **Voice cap & stealing:** `38` voices started, `4` stolen during 20-event simultaneous burst stress window; active voices stayed within `MAX_SIMULTANEOUS_VOICES = 16`.
- **Event windows non-silent:** **20 / 20**:
  - `impact_jelly_floor` (peak `0.545`, rms `0.116`)
  - `impact_gummy_wall` (peak `0.539`, rms `0.080`)
  - `impact_rubber_prop` (peak `0.580`, rms `0.114`)
  - `impact_dough_soft` (peak `0.511`, rms `0.083`)
  - `prop_impact` (peak `0.473`, rms `0.052`)
  - `tear_rip` (peak `0.563`, rms `0.072`)
  - `sliver_pop` (peak `0.327`, rms `0.045`)
  - `state_flinch` (peak `0.285`, rms `0.079`)
  - `state_dazed` (peak `0.269`, rms `0.097`)
  - `state_get_up` (peak `0.271`, rms `0.089`)
  - `state_held` (peak `0.270`, rms `0.080`)
  - `state_happy` (peak `0.286`, rms `0.100`)
  - `tool_cue` (peak `0.433`, rms `0.086`)
  - `heal_cue` (peak `0.419`, rms `0.109`)
  - `unlock_cue` (peak `0.443`, rms `0.094`)
  - `rollback_cue` (peak `0.408`, rms `0.056`)
  - `prop_spawn` (peak `0.370`, rms `0.053`)
  - `prop_remove` (peak `0.373`, rms `0.053`)
  - `stretch_creak_ramp` (peak `0.106`, rms `0.022`)
  - `limiter_burst_stress` (peak `0.666`, rms `0.163`)

### Visual Filmstrip Checklist (Inspected Directly)
- **All 11 protocol expressions + strain readable and distinct (`filmstrip_expressions.png`):** **Yes** — `idle`, `look`, `lean`, `flinch` (`> <`), `dazed` (spirals), `get_up`, `limp` (droopy lids + tongue), `held`, `airborne`, `frozen` (frost tint + chattering teeth), `happy` (`^ ^` + rosy cheeks + D-smile), and `tear=0.94` strain are each immediately distinguishable.
- **Cursor gaze tracks pointer left/right (`filmstrip_face_deform.png`):** **Yes** — pupils clearly track the cursor ring left and right.
- **Face stays attached and readable under heavy squash, stretch, and shear (`filmstrip_face_deform.png`):** **Yes** — eyes and mouth squash flat on the 0.56Y/1.34XZ head, elongate cleanly on the 1.48Y/0.82XZ head, and shear flush on the leaning head with zero detachment or inside-out culling.
- **Second buddy independent face (`filmstrip_face_deform.png`):** **Yes** — both buddies render simultaneously with independent expressions (dazed + happy) via `SCENE.bodies[].anchor_first`.
- **HUD legible with sound controls & autoplay hint (`filmstrip_session.png`, `filmstrip_tear_and_ui.png`):** **Yes** — top bar stays single-row, `"Click for sound"` appears before first gesture and disappears immediately after interaction.

## What Remains for the Real Server
1. Real-server integration in M1/M3/M4: drive `BodyRecord.state`, `tear_progress`, `core_speed`, body flags, `HELLO.anchors`, and protocol events (`impact`, `prop_impact`, `tear`, `sliver`, `state`, `tool`, `heal`, `unlock`, `rollback`) from Fable's CUDA/MuJoCo server.
2. Real-GPU E2E gate run (`harness.py --headed --url http://127.0.0.1:<port>/`) on the RTX 4080 SUPER when `runs/BENCH_ACTIVE` is absent, which will also execute the M4 offline audio render check in gate mode.
3. Owner subjective listening check of `tests/e2e/out/audio_offline_render.wav` and live sound feel.
