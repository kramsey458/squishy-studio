# Neon Work Log — Impact Feel Layer & Feel Specification

## Overview

Delivered the first answer to the owner's feel order (*"make the physics tangible and visceral ... the physics must feel impactful and really WOW the user with Boop"*), strictly inside the locked wire protocol (`docs/PROTOCOL.md` v1), strictly honoring the **honesty rule** (zero client-side vertex displacement — Boop's rendered shape is always the simulated shape), with zero new dependencies, zero per-frame heap allocations, and strictly CPU-only verification (SwiftShader software rendering + Node/Python unit tests + `OfflineAudioContext`).

Deliverables:
1. **`docs/FEEL.md`** — 9 visceral soft-body moments, script-measurable physics and client targets, 7 ranked requests for the physics/server milestone, and 5 orchestrator notes/decisions.
2. **Client Impact Feel Layer** — `client/src/feel_logic.js` (pure logic), `client/src/normals.js` (honest surface strain & bounds), `client/src/vfx_logic.js` + `client/src/vfx.js` (contact matter, decals, starbursts, shadows, throw trail, dizzy stars), `client/src/scene.js` (strain/wobble shading, room shock ripple, impact light, camera springs, hit-stop, slow-mo replay), `client/src/face_logic.js` + `client/src/face_rig.js` (anticipation & dazed recovery), `client/src/audio.js` (sub-bass thump, speed-scaled wet slap, material/size pitch, wobble modulation, room resonance, throw whoosh), `client/index.html` + `client/styles.css` + `client/src/hud.js` + `client/src/input.js` + `client/src/main.js` (peripheral vignette, Settings feel controls, `prefers-reduced-motion`, `L` slow-mo replay).
3. **Mock Server Feel Reel & Automated Proof** — `tests/e2e/mock_server.py` (`test_feel_reel` with 5 realistic moments), `tests/e2e/test_feel_layer.mjs` (9 new Node unit test suites), extended `tests/e2e/test_mock_and_launcher.py`, extended `OfflineAudioContext` loudness-ladder test, and Feel ON vs. Feel OFF 15-tile E2E filmstrips in `tests/e2e/harness.py`.

---

## Effects Built, Tuning Numbers & Cost

Every impact effect is driven by real Protocol v1 `impact` / `prop_impact` / `tear` event data (`magnitude` in N·s, `param` relative speed in m/s, `pos`, unit `vec`) normalized through a smooth monotonic logarithmic curve:
`strength = clamp(0.72 * log1p(impulse * 1.45) / log1p(18) + 0.28 * clamp(speed / 8.5, 0, 1.15), 0, 1)`.

| Effect | Where | Tuning Numbers | Runtime Cost |
|---|---|---|---|
| **Directional camera spring kick + FOV punch + Dutch roll + throw lead-follow** | `feel_logic.js` (`CameraFeelRig`), `scene.js` | Recoil velocity along `-normal` (`0.14..0.86 m/s`), spring `k=270, c=24.5`, cap `±55 mm`; FOV pull-in on `strength >= 0.42` (`k=190, c=22`, cap `-2.8°`); lateral Dutch roll on wall hits (`|nx| > 0.25`, cap `±1.8°`); throw lead-follow above `1.8 m/s` (cap `±15 cm`, disabled during drag/grab). | **0 draw calls**, ~30 scalar ops/frame, 0 allocations. |
| **Latency-safe impact hit-stop** | `feel_logic.js` (`HitStopController`), `scene.js` | Triggers ONLY when `strength >= 0.62`, `!isPointerActing`, `!isAnyBodyGrabbed`, `!reducedMotion`. Draws the impact frame (peak squash) **first**, then holds `20..42 ms` (1–2 frames at 60 Hz) with `350 ms` cooldown; cancels immediately on pointer press. | **0 draw calls**, saves 1 normal/strain upload on held frame. |
| **Local 0.25× slow-motion replay of last heavy hit** | `feel_logic.js` (`ImpactReplayBuffer`), `scene.js`, `hud.js` | Pre-allocated 48-frame ring (capped at 6,144 verts, ~3.5 MB once), triggered on `strength >= 0.55` + 18 post frames, opt-in via `L` or Settings button, cancels instantly on any pointer click. | **0 draw calls**, 1 typed-array `.set()`/frame (~36 KB), 0 heap allocations. |
| **Honest strain & wobble sheen shading** | `normals.js`, `scene.js` (`skinMaterial`) | Per-triangle `log(area / restArea)` computed inside the existing normal pass; compression deepens/saturates core (`×0.44`), stretch thins/brightens (`×0.36`), strain-rate (`tau = 140 ms`) drives preset-scaled glossy roughness & Fresnel rim sheen; localized 220 ms contact pressure bloom around `uImpactPos`. **Zero vertex displacement.** | **0 extra draw calls**, 1 `vec2` dynamic attribute (`aStrain`), ~12 fragment ALU ops. |
| **Room-wide impact resonance ("the room noticed")** | `feel_logic.js` (`RoomShockState`), `scene.js` | Floor & wall shader radial pressure wave traveling from `uImpactPos` at `2.95 m/s` over `0.34..0.58 s`; 1 non-shadow dynamic bounce `PointLight` flashing at `pos + 0.10 n` (`tau = 85 ms`); ceiling softbox micro-flicker on extreme slams (`strength >= 0.70`). | **0 extra draw calls**, 1 non-shadow point light, ~8 fragment ALU ops on room planes. |
| **Grounding contact shadows (bodies + props)** | `feel_logic.js`, `vfx.js` | 16-slot pooled `InstancedMesh` with radial soft shadow texture & per-instance `aAlpha`. Opacity `0.07` at 1.05 m -> `0.57` (+ `0.14` impact pulse) at contact; radius hugs squashed XZ footprint; flips to ceiling in flipped gravity, hides in zero-g. | **1 draw call** total for all bodies + props. |
| **Normal-oriented dust skirt, velocity-stretched droplets, double shock rings & starburst flash** | `vfx_logic.js`, `vfx.js`, `feel_logic.js` | `ParticlePool` raised to 256 slots (single `InstancedMesh`, count `4..40` by impulse, preset droplet/dust mix, velocity-stretched drops/streaks); `ShockwavePool` raised to 14 slots (double concentric ring on `strength >= 0.60`); `ImpactStarPool` 8-slot 70–110 ms starburst flash (single `InstancedMesh`, 0 count at rest). | **+1 draw call** at peak hit (`starMesh`), **0 extra** for particles (reuses pool). |
| **Short-lived surface splat / dent decals** | `feel_logic.js` (`ImpactDecalPool`), `vfx.js` | 16-slot pooled `InstancedMesh` oriented by room-plane normal (`+2.8 mm` lift), scaled `6.5..23 cm` by strength, preset-tinted splat/scuff/dent fading over `1.35..2.5 s`. | **1 draw call** when decals active, **0** at rest. |
| **Fast-throw motion wake trail & speed streaks** | `feel_logic.js` (`MotionTrailBuffer`), `vfx.js` | 24-point pre-allocated dynamic camera-facing ribbon active when derived COM speed `> 2.0 m/s` (`maxAge = 0.24 s`) + velocity-stretched air streak particles above `3.2 m/s`. | **1 draw call** only during fast flight, **0** at rest. |
| **Visceral layered impact audio + throw whoosh** | `audio.js` | Sub-bass body thump (`54..155 -> 28..72 Hz`, gain scales with impulse), wet slap / crack (`1.8 ms` attack, gain & cutoff scale with relative speed & wetness), material + piece-size pitch scaling, jelly/gummy wobble pitch LFO, heavy-slam room bass tail (`34..74 Hz` on `impulse >= 2.2 N·s`), continuous speed whoosh (`> 2.0 m/s`). Limiter ceiling `< 0.88`, 16-voice cap preserved. | AudioWorklet/Web Audio graph, 0 GPU cost; offline peak `-3.71 dBFS`, 0 NaN. |
| **Face anticipation, crisp wince, dazed recovery & orbiting stars** | `face_logic.js`, `vfx.js` | Predicts TTI against all 6 room planes (`0 < tti < 0.24 s`, speed `> 1.8 m/s`, ungrabbed) -> braced wide eyes, tiny pupils, gaze snaps toward incoming plane; `22 ms` impact wince attack; heavy slam (`>= 0.62`) blooms dizzy spiral tail (`0.65 s` decay) + 3 golden orbiting stars (`InstancedMesh`, 6 slots, 0 at rest). | **+1 draw call** only while dazed, **0** otherwise. |
| **Restrained peripheral hit vignette & Settings UI** | `index.html`, `styles.css`, `hud.js` | Pointer-events-none radial edge-only vignette (`opacity <= 0.32`, clear center, `tau = 130 ms`, crimson on tear); Settings controls for Feel Intensity (`0..150%`, default `100%`), Camera Shake toggle (default ON), Reduced Motion toggle (auto-synced with `prefers-reduced-motion`), and `Replay Last Hit (L)`. | CSS opacity update only when changed (0 DOM thrash at rest). |

---

## What We Chose NOT to Build (and Why)

1. **Full-screen post-processing bloom / chromatic aberration / motion-blur render targets:** Requires extra full-screen WebGL render passes (`EffectComposer` / ping-pong FBOs), which noticeably hurt SwiftShader smoke runs and risk pushing real-GPU p95 frame time or input latency near the 16.7 ms / 60 ms budget. Localized contact-light + additive starburst + shader rim sheen achieved 90% of the punch at a fraction of the cost.
2. **Vertex-displaced fake squash/stretch or screen-space shockwave mesh distortion:** Forbidden by the honesty rule ("the shape Boop has on screen is the simulated shape") and would risk visual floor/wall penetration on filmstrip gates.
3. **Permanent or high-count floor decals / persistent fluid puddles:** Unbounded decals would violate fixed-memory pooling and clutter the Toy Lab grid floor that helps players judge depth. Capped at 16 short-lived fading decals (`1.35..2.5 s`).
4. **Server-side slow-motion auto-toggle on impacts:** Changing `set_time_scale` from the client on every hit would add a round-trip latency delay and fight the user's manual Slow-Mo toy. Client-side 20–42 ms hit-stop (draw-first, disabled during drag) plus opt-in local 0.25× replay gives crisp timing with zero server round-trips.

---

## Attempt Log

| Check | Attempt | Hypothesis | Change | Result |
|---|---:|---|---|---|
| `test_feel_layer.mjs` dazed recovery timing | 1 | `impactPulse` (`tau = 0.26 s`) lingered too long before handing off to `dazedPulse`, leaving `spiralMix = 0.265` at 0.40 s. | Tightened `impactPulse` decay to `tau = 0.21 s`, `_dazedDelay = 0.16 s`, and widened handoff gate to `wince < 0.46`. | **Pass** — 35/35 Node tests pass. |
| Smoke E2E visual audit of `filmstrip_feel_reel.png` | 1 | `HitStopController.trigger()` ran in `applySnapshot()` before `updateFromFrame()`, so the first `step()` froze tick 11 (airborne!) instead of tick 12 (peak pancake squash!). Also PIL bitmap font rendered Unicode `·`/`—` as boxes, skin contact bloom was slightly hot (`0.55`), and throw trail was faint. | Added `_drawImpactFirst` arming to `HitStopController` so peak squash ALWAYS renders first and holds on `t+1`; toned skin bloom to `0.32`; strengthened throw wake ribbon (`opacity 0.62`) + 2 streaks; switched PIL labels to clean ASCII. | **Pass** — re-inspected all 15 tiles: `Hard slam` and `Wall hit` now freeze crisply right at peak squash with zero visual defects. |
| Impact feel fix pass (pre-preview polish) | 2 | Two orchestrator visual findings: (1) additive billboard starburst (`renderOrder 17`), dome shockwave, front-side `2.4` bounce light, and un-masked skin bloom washed Boop out at impact, while hit-stop could lock before deepest squash (partial `alpha` or multi-tick compression / 120 Hz duplicate rAFs); (2) hit-stop froze mesh vertices while `_updateFaces()` kept reading newer `frame.anchors`, detaching face from head during holds. | (a) **Deepest-squash hit-stop:** `ClientState` snaps `alpha = 1.0` on impact snapshots; `HitStopController` tracks body thickness along `impactNormal` (`computeBodySpanAlongNormal`) and `simFrame` (waiting up to 24 ms on 120 Hz duplicate frames, sweeping deeper whenever span shrinks `> 0.5 mm`, locking immediately on rebound, and holding only full frames `remainingMs >= dt * 0.5` so total hold stays strictly 1–2 frames `<= 42 ms`). (b) **Silhouette-preserving flash limits:** `MAX_IMPACT_LIGHT_INTENSITY = 0.78` placed behind/under contact (`z - 0.16`); skin contact glow rim-masked (`(1 - \|N·V\|)^3.2`) and hard-capped at `MAX_SKIN_FEEL_EMISSIVE = 0.22` (front pixels `\|N·V\| >= 0.65` stay `<= MAX_SKIN_FRONT_EMISSIVE = 0.05`); hollow-center `NormalBlending` depth-tested starburst lying flush on floor/wall (`billboard = 0`, monotonic `curAlpha <= MAX_IMPACT_STAR_ALPHA = 0.78`); shockwave dome disabled on impacts; `setFeelSettings(intensity=0)` clears shockwaves & particles cleanly. (c) **Atomic mesh+face pose hold:** `AtomicPoseHold` in `feel_logic.js` latches mesh snapshot frame and `heldAnchors` together in `scene.js` so face and head always come from the exact same snapshot (`0.000 mm` drift). (d) **Board issue 6:** exposed `window.__squishy.hello`, gated `fake_tear_interior_tris` on `HELLO.tearing != 'none'`, added `SQUISHY_SERVER_CMD` fallback and `--feel-closeup-only` in `harness.py`. | **Pass** — **71 / 71** Node tests pass (0 failed); `filmstrip_feel_impact_closeup.png` captured at true 60 Hz on Apple Metal GPU via `scripts/mac_job.py` (`0` console errors): Wall hit ON locks `t+1` & `t+2` at deepest `w = 0.200 m` (`mF == aF == 35`, `sameSnapshot = True`, `headD <= 6.92 mm`, `surfD <= 5.35 mm`, `white <= 0.02%`) and releases cleanly on `t+3` (`w = 0.371 m`) vs Feel OFF rebounding immediately on `t+1` (`w = 0.283 m`). |

---

## Impact Feel Fix Pass — Flash Ceilings & Closeup Proof

- **Flash / bloom ceilings over Boop (justified):**
  - `MAX_IMPACT_LIGHT_INTENSITY = 0.78` (positioned behind/below contact at `z - 0.16` to rim the silhouette and illuminate the floor/wall without saturating front coral/orange albedo).
  - `MAX_SKIN_FEEL_EMISSIVE = 0.22` linear radiance on grazing silhouette edges (`|N·V| -> 0`), with `(1 - |N·V|)^3.2` rim masking keeping front-facing body/face pixels (`|N·V| >= 0.65`) at `<= MAX_SKIN_FRONT_EMISSIVE = 0.05` even at maximum slam and 150% intensity.
  - `MAX_IMPACT_STAR_ALPHA = 0.78` on a hollow-center `NormalBlending`, depth-tested kinetic starburst lying flush on the floor/wall (`billboard = 0`), with shockwave domes disabled on impacts so zero white haze sits in front of Boop.
- **Closeup filmstrip (`tests/e2e/out/filmstrip_feel_impact_closeup.png`):** Captured at true 60 Hz cadence via `scripts/mac_job.py` (`tests/e2e/capture_feel_closeup.cjs`, 12 frames: Wall hit Feel ON vs Feel OFF, `t-2..t+3`, 0 console errors):
  - **Feel ON:** `t-2 (0.421 m)` -> `t-1 (0.421 m)` -> `t=0 impact (0.200 m)` -> `t+1 [HOLD] (0.200 m)` -> `t+2 [HOLD] (0.200 m)` -> `t+3 (0.371 m)`. All 6 frames `sameSnapshot = True`, `white <= 0.02%`, `headCenterDelta <= 6.92 mm`, `maxFeatureSurfaceDist <= 5.35 mm`.
  - **Feel OFF:** `t-2 (0.421 m)` -> `t-1 (0.421 m)` -> `t=0 impact (0.200 m)` -> `t+1 (0.283 m)` -> `t+2 (0.316 m)` -> `t+3 (0.378 m)`, `white = 0.00%`, zero residual VFX.
- **Local command to regenerate `filmstrip_feel_impact_closeup.png`:** `python tests/e2e/harness.py --smoke --feel-closeup-only` (or full `python tests/e2e/harness.py --smoke`).

---

## Measured Results

### Unit & Contract Tests
- **Node (`node --test`):** **35 / 35 passed** (9 new feel-layer test groups + 26 existing; 0 failed, ~0.27 s).
- **Python (`pytest`):** **16 / 16 passed** (1 new feel-reel contract test + 15 existing; 0 failed, ~9.3 s).

### Offline Audio Render Test (`OfflineAudioContext`, 44.1 kHz stereo, 11.5 s)
Saved WAV: `tests/e2e/out/audio_offline_render.wav` (2,028,644 bytes, gitignored).
- **Global peak:** `0.65254` (**`-3.71 dBFS`**, margin `0.34746` below 0 dBFS; no clipping).
- **NaN / Inf samples:** `0` / `0`.
- **Voice cap honored:** `42` started, `5` stolen under 20-event simultaneous burst stress, active voices `<= 16`.
- **All windows non-silent:** **25 / 25** (including `throw_whoosh_ramp`: peak `0.11926`, rms `0.02153`).
- **Impulse loudness ladder (same preset & floor party, strictly monotonic):**
  - `impact_ladder_tap` (`0.15 N·s`, `0.8 m/s`): peak `0.22602`, **RMS `0.02522`**
  - `impact_ladder_medium` (`0.80 N·s`, `2.2 m/s`): peak `0.32775`, **RMS `0.04444`** (+4.9 dB)
  - `impact_ladder_drop` (`3.00 N·s`, `4.4 m/s`): peak `0.51366`, **RMS `0.08210`** (+10.3 dB)
  - `impact_ladder_slam` (`10.0 N·s`, `7.6 m/s`): peak `0.59957`, **RMS `0.09631`** (+11.6 dB)

### Software-Rendered Smoke E2E (SwiftShader — NOT Valid for Any GPU Gate)
Renderer: `ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)`

| Run (same full E2E scenario) | Status | Checks | Console Errors | Frame p50 / p95 (SW) | Latency p50 / p95 (SW) |
|---|---|---:|---:|---:|---:|
| **Before feel layer (`f32`, M2–M4 baseline)** | pass | 26/26 | 0 | **50.0 / 100.0 ms** | 44.6 / 85.1 ms |
| **Before feel layer (`u16`, M2–M4 baseline)** | pass | 26/26 | 0 | **50.0 / 100.0 ms** | 72.3 / 143.9 ms |
| **After feel layer (`f32`, defaults ON)** | pass | **29/29** | **0** | **50.0 / 100.0 ms** | 52.4 / 76.5 ms |
| **After feel layer (`u16`, defaults ON)** | pass | **29/29** | **0** | **50.0 / 100.0 ms** | 57.3 / 184.0 ms |

### Draw Calls & Particles at Heaviest Moment (Feel Reel)
- **Feel OFF (`prop_hit`):** `28` draw calls (`6,746` tris), `0` active particles, `0` decals, `0` shockwaves, `0` camera kick.
- **Feel ON (`prop_hit` / `hard_slam` peak):** `39–41` draw calls (`7,902` tris, session peak `61` during multi-toy chaos), `44` active impact particles at impact instant (session peak `73` out of `256` cap), `1–2` active decals, `2` shockwaves, `2` contact shadows.
- **Software frame-time delta:** **0.0 ms regression** (`50.0 / 100.0 ms` before and after on SwiftShader).
- **What we would cut first on the real GPU if frame time ever neared 16.7 ms:**
  1. Disable the room floor/wall shock-ripple fragment shader injection (`_injectRoomShockShader`) — saves per-pixel world-space distance math across full-screen background planes (0 visual loss on Boop itself).
  2. Disable the dynamic non-shadow `impactLight` (`PointLight`) — removes 1 dynamic light evaluation from every lit PBR pixel.
  3. Reduce `ParticlePool` max impact burst count from `40` to `24` and turn off secondary concentric shock rings.
  4. Keep directional camera springs, hit-stop, contact shadows, audio, and face anticipation (essentially free: `< 0.1 ms` CPU).

---

## Honest Limitations — What Could NOT Be Verified Here

1. **Nobody can hear the sound in this environment.** All audio claims are objective offline PCM measurements (no clipping, zero NaN, non-silent windows, monotonic loudness vs. impulse, voice stealing). Subjective punch, bass balance, wetness, and stretch-creak tone require human listening on `tests/e2e/out/audio_offline_render.wav` and live play.
2. **Nobody can feel the mouse-to-screen tactility or live 60 fps cadence here.** SwiftShader software rendering runs at 50–100 ms/frame (~10–20 fps), so camera spring snappiness, 20–42 ms hit-stop feel, throw lead-follow comfort, and 0.25× slow-mo replay cadence cannot be judged subjectively until played on the real GPU.
3. **Real physics impulses are not connected yet.** The Feel Reel uses believable scripted impulses (`0.24..11.8 N·s`) and volume-preserving mock deformations. Real NeDO/MuJoCo impulse magnitudes may need a final scaling constant adjustment in `classifyImpactStrength()` once Fable's real server streams `impact` events.

---

## What Must Be Checked on the Real GPU Later

1. **Real-GPU E2E Gate Run (`harness.py --headed --url http://127.0.0.1:<port>/`):** With Feel Layer defaults ON (`intensity = 1.0`, `cameraShake = true`), verify NVIDIA RTX 4080 SUPER renderer, client frame time **p95 <= 16.7 ms**, input latency **p50 <= 60 ms / p95 <= 90 ms**, and **0 console errors**.
2. **Impulse Calibration on Real Solver:** Measure real `impact` / `prop_impact` impulse distribution from Fable's server across light taps, 1 m drops, bowling-ball hits, and 8.5 m/s wall slams; verify `classifyImpactStrength()` spans `[0.1, 1.0]` without saturating early or under-firing.
3. **Owner Subjective Playtest & Listening Pass:** Playtest grab-throw-slam loops across Jelly and Gummy, listen to `audio_offline_render.wav` and live impacts, confirm hit-stop duration (`20–42 ms`) and camera kick feel awesome rather than distracting, and test `L` slow-mo replay.
