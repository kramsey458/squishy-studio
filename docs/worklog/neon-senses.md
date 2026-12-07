# Worklog — Boop's Frontier Senses Slice (`neon-senses`)

**Date:** 2026-12-06  
**Scope:** Self-contained, protocol-v1-compliant new modules implementing the first sensory slice of Boop: **C1** viscoelastic pseudo-haptics, **C4** real-FEM dual-band modal synthesis, **C6** physical lung-volume & neck-pinch vocal tract, **C13** `BoopMind` affective/anticipatory/episodic-memory brain, and bonus **C10/C21** collision-safe principal-strain micro-wrinkles & Maxwell photoelastic math. Zero existing files edited; zero new dependencies; plain ES modules + NumPy/SciPy.

---

## 1. Modules Built & Interfaces

### C1 — Touch Through a Plain Mouse: `client/src/pseudo_haptics.js`
- **Exports:** `PSEUDO_HAPTICS_DEFAULTS`, `PRESET_HAPTIC_PROFILE`, `computeLoadGain(ext, rate, tearProg, preset)`, `computeDetentFactor(tearProg)`, `computeMaterialFactor(frost, glue)`, `computeStickSlipEnvelope(tearProg)`, `computeInstantGain(params)`, `PseudoHapticsController`.
- **Interface:**
  - `new PseudoHapticsController({ enabled, intensity, pointerLockPreferred })`
  - `step({ dx, dy, dt, grabActive, extension, extensionRate?, pullDirX?, pullDirY?, tearProgress, frost, glue, preset }) -> { dx, dy, gain, loadGain, detentFactor, materialFactor, snapGain, jitterX, jitterY, recoilX, recoilY, ghostOffsetX, ghostOffsetY, isSnapping, isLoading }`
  - `onTear({ pullDirX, pullDirY, preset, strength })`, `onGrabEnd()`, `onBlur()`, `onEscape()`, `reset()`, `setEnabled(on)`, `setIntensity(val)`.
- **Pull curve script:** `tests/e2e/pseudo_haptics_curve.mjs` -> writes `tests/e2e/out/pseudo_haptics_curve.txt` (table + ASCII plot) and `tests/e2e/out/pseudo_haptics_curve.csv`.

### C4 — Boop's Own Body as an Instrument
- **FEM builder:** `assets/boop/build_modes.py` -> outputs `client/assets/boop_modes.bin` (320,956 bytes, deterministic BMOD v1 with embedded JSON header + 4-byte-aligned arrays for 1,528 surface vertices × 64 modes: 24 Band-A low wobble + 40 Band-B log-spaced audible modes, quantized 3D mode vectors `phi_i8`).
- **DSP core:** `client/src/modal_synth_core.js` — `parseModesBinary(buf)`, `findNearestSurfaceVertex(modes, pos3)`, `MODAL_PRESETS`, `ModalSynthDSP(sampleRate)` with `loadModes`, `strike`, `setMaterial`, `setFrost`, `setStretch`, `setPieceVolume`, `setPan`, `processBlock(outL, outR, numFrames)`, `reset`. Strictly zero allocations inside `processBlock()` and `strike()`.
- **Worklet:** `client/src/modal_synth_worklet.js` — `BoopModalWorkletProcessor` registered as `"boop-modal-synth"`, importing `ModalSynthDSP`, honoring dynamic quantum sizes (`outL.length`).
- **Main-thread wrapper:** `client/src/modal_synth.js` — `ModalSynth` with `init(audioCtx, workletUrl?)`, `loadModes(urlOrBuffer)`, `strike(params)`, `setMaterial(id)`, `setFrost(v)`, `setStretch(v)`, `setPieceVolume(ratio)`, `setPan(p)`, `setGain(g)`, `connect(dest)`, `disconnect()`, `reset()`, `renderOffline(events, durationSec, sampleRate)`.

### C6 — Physical Lung-Volume & Neck-Pinch Vocal Tract: `client/src/vocal_tract.js`
- **Exports:** `VocalTractAnatomy`, `VocalTractDSP`, `VocalTractController`.
- **Interface:**
  - `anatomy.buildFromTopology({ tri, restPos, part, piece, triMaterial?, body?, nTris, nVerts, bodyId })` -> caches torso surface tris, seam-centroid cap loops (neck, pelvis, shoulders), and neck ring vertices.
  - `anatomy.measureFrame(pos, piece, dt, discontinuity) -> { volume, volumeRatio, compressionRate, neckArea, neckAreaRatio, intact, airflow, squeakLevel, gruntLevel, gaspLevel, detachedJustNow }` (zero heap allocations).
  - `dsp.setControl({ squeakLevel, gruntLevel, gaspLevel, neckAreaRatio, wobbleMod, pan })`, `dsp.processBlock(outL, outR, numFrames)` (3-formant parallel coupled-form resonators + glottal-reed + deterministic breath noise + soft `tanh` ceiling).

### C13 — A Mind: `client/src/mind.js`
- **Exports:** `MIND_FACE_STATE`, `TOOL_ID`, `MIND_DEFAULTS`, `BoopMind`.
- **Interface:**
  - `new BoopMind({ seed, bodyId, ... })` (100% deterministic xorshift32 PRNG).
  - `handleEvent(ev, ctx, voiceOut)` and `step({ dt, body, headPos, headForward?, headAngVel?, props, events, activeTool, cursorWorldPos?, cursorVel?, cursorActing?, gentlePet?, petIntensity?, discontinuity? })`
  - Returns `{ regime, state, faceRequest, gazeTarget, voiceTriggers, bracingIntent }` where `bracingIntent` exposes `{ level, direction, crouchBias, armGuard, stiffnessBoost, leanAway, stun, clingToHand }` ready for C14 active-ragdoll muscles.

### Bonus (C10 + C21) — Collision-Safe Principal-Strain Micro-Wrinkles & Photoelasticity: `client/src/strain_wrinkles.js`
- **Exports:** `WRINKLE_COMPRESS_THRESHOLD`, `MAX_INWARD_RELIEF_M`, `STRESS_OPTIC_C`, `HERO_WAVELENGTHS_M`, `evaluatePhotoelasticRGB(devStrain, thicknessM, angle, fwidthPhi)`, `PrincipalStrainField`.
- **Interface:** `field.buildFromTopology(topo)` once on `topoDirty`, `field.update(pos, vattr, flinchLevel)` allocation-free per frame, writing WebGL2-ready `Float32Array` buffers `vertexStrain` `[lam1, lam2, cos2Theta, sin2Theta]` and `vertexWrinkle` `[inwardReliefM (<= 0), wrinkleAmp, goosebumpAmp, devStrain]`.

---

## 2. Measured Numbers

### Test Suites
- `pytest tests/e2e/test_modes.py`: **4 / 4 passed** (16.70 s).
- `node --test tests/e2e/test_senses.mjs`: **15 / 15 passed** (260 ms).
- `python scripts/prepush_scan.py --all`: verified clean (see final check).

### C1 — Pseudo-Haptics (`pseudo_haptics.js`)
- **Hard gain bounds:** `[0.18x, 2.20x]` (strictly enforced even on extreme/NaN inputs).
- **Material multipliers:** Neutral `1.00x`, full frost `1.25x`, full glue `0.45x`.
- **Yield detent:** unique minimum `0.62x` at `tear_progress = 0.850`.
- **Slow pull-to-failure curve (Gummy, 60 Hz, 240 px/s, tear at `t = 1.20 s`):**
  - Minimum gain before tear: **`0.2351x`** at `tear_progress = 0.861`.
  - Peak tear-snap gain: **`1.8167x`** decaying cleanly to `1.000x` over `90 ms`.
  - Ballistic snap-release overshoot: **`+17.90 px`** over `90 ms` (frame-rate identical across 30 / 60 / 120 Hz within `< 1e-5 px`).
- **JS cost:** **`0.462 µs / frame`**.

### C4 — FEM Modes (`boop_modes.bin`) & Dual-Band Modal Synth
- **Mesh & build (`assets/boop/boop.npz`):** 3,004 verts (1,528 surface), 12,660 tets, total mass **5.7626 kg**. Binary size **320,956 B** (313.4 KiB), `sha256=b9ae7f0bb2898267...`, byte-identical across repeated builds. Build time: **6.68 s** single-core (assemble 249 ms, Band A 1.04 s, 10 shift-invert Band B bands 5.39 s).
- **Rigid modes (6):** `[0.0, 0.0, 0.0, 0.0, 1e-6, 1e-6] Hz`.
- **First elastic mode (Gummy 80 kPa, $\nu = 0.40$, $\rho = 1000\text{ kg/m}^3$):** **`3.0279 Hz`** (exact `3.03 Hz`), Band A spans `3.03–18.18 Hz` (24 modes), Band B spans `64.8–839.1 Hz` (40 log-spaced modes). Exact $\sqrt{E/E_0}$ scaling verified across 25 / 80 / 200 / 400 kPa (`max_rel_err < 1e-5`).
- **DSP CPU cost:** **`15.66 µs / 128-sample block`** at 48 kHz (**0.59%** of the 2,667 µs audio-thread budget). Zero NaN/Inf across all renders.
- **Offline renders (48 kHz, 16-bit stereo WAVs under `tests/e2e/out/`):**

| Test Case | Peak (dBFS) | RMS | Spectral Centroid (Hz) | Decay T20 (ms) | WAV File |
|---|---:|---:|---:|---:|---|
| Head strike `0.3 / 1.5 / 6.0 N·s` | `-34.92 / -24.13 / -17.64` | `0.00158 / 0.00544 / 0.01128` | `83.0 / 85.3 / 85.8` | `55 / 60 / 60` | `tests/e2e/out/modal_head_impulses.wav` |
| Belly strike `0.3 / 1.5 / 6.0 N·s` | `-35.02 / -24.44 / -18.22` | `0.00226 / 0.00768 / 0.01581` | `77.2 / 79.7 / 80.0` | `70 / 65 / 70` | `tests/e2e/out/modal_belly_impulses.wav` |
| Hand strike `0.3 / 1.5 / 6.0 N·s` | `-22.62 / -11.98 / -6.18` | `0.00543 / 0.01815 / 0.03571` | `80.6 / 82.9 / 83.4` | `60 / 60 / 65` | `tests/e2e/out/modal_hand_impulses.wav` |
| Jelly / Gummy / Rubber / Dough (`2 N·s` belly) | `-19.82 / -22.93 / -18.86 / -35.01` | `0.01577 / 0.00851 / 0.01011 / 0.00121` | **`47.3 / 78.6 / 126.2 / 108.9`** | `130 / 70 / 75 / 30` | `tests/e2e/out/modal_materials_and_frost.wav` |
| Frozen Gummy (`frost=0.95`, `2 N·s` belly) | `-13.94` | `0.01510` | **`303.3`** | **`125`** | `tests/e2e/out/modal_materials_and_frost.wav` |
| Piece size: Full / Head (`0.38x`) / Arm (`0.066x`) | `-22.93 / -22.54 / -23.27` | `0.00910 / 0.00773 / 0.00491` | **`78.1 / 104.3 / 159.6`** | `70 / 50 / 30` | `tests/e2e/out/modal_piece_sizes.wav` |

### C6 — Vocal Tract (`vocal_tract.js`)
- **Real mesh anatomy (`boop.npz`):** 632 torso surface tris, 36 neck seam verts, capped rest torso volume **`1.428 L`** (within 0.2% of exact `1.431 L` tet volume; invariant to `< 1e-4` under rigid translation/rotation), rest neck area **`60.45 cm²`**.
- **CPU cost:** Anatomy **`8.52 µs / frame`**, DSP **`22.67 µs / 128-sample block`** (**0.85%** of audio budget). Zero NaN/Inf.

| Scenario | Peak (dBFS) | RMS | Spectral Centroid (Hz) | Decay T20 (ms) | Notes | WAV File |
|---|---:|---:|---:|---:|---|---|
| Belly squeeze squeak | `-6.64` | `0.1876` | **`768.0`** | `830` | `minVolRatio=0.536`, `peakSqueak=0.367` | `tests/e2e/out/vocal_belly_squeak.wav` |
| Neck-pinch squeak | `-8.76` | `0.1439` | **`1203.1`** | `865` | `minNeckRatio=0.297` (+56.6% pitch shift) | `tests/e2e/out/vocal_neck_pinch_squeak.wav` |
| Floor slam grunt | `-1.75` | `0.1856` | **`414.0`** | `175` | `peakGrunt=0.913` (lower chesty formant) | `tests/e2e/out/vocal_slam_grunt.wav` |
| Head-tear cutoff gasp | `-8.78` | `0.1267` | `919.7` | `310` | `airflowAfterDetach=0`, post-gasp RMS `0.0002` (`-51.58 dBFS`) | `tests/e2e/out/vocal_head_tear_gasp.wav` |

### C13 — `BoopMind` (`mind.js`)
- **JS cost:** **`1.99 µs / frame`**.
- **Verified narrative trajectories:**
  - *Pet -> Slap -> Sulk -> Heal -> Forgive:* petting lifts trust `> 0.85` & valence `> 0.55` (`affectionate`, `"purr"`); 4 slaps drop trust to `0.00` (`flinch` -> `sulk`); `heal` + reassurance emits `"relief_chirp"` and transitions into `forgiving`.
  - *Looming bowling ball (4 m/s from 1.40 m):* enters `brace` (`bracingIntent.level > 0.4`, `stiffnessBoost > 1.4`, `gazeTarget.reason = "threat"`) **`>= 150 ms` before impact** (peak `level > 0.75`).
  - *Three slams OR 10 rad/s spin:* pushes `dizzy > 0.55` -> regime `"dizzy"`, `stateOverride = MIND_FACE_STATE.DAZED`.
  - *Episodic blade tear:* remembers `toolThreat[BLADE] > 0.45` even after heal -> equipping blade triggers `"cower"`, `"avert"` gaze, and `leanAway`; switching to safe `grab` does not cower.

### Bonus C10/C21 — Principal-Strain Wrinkles (`strain_wrinkles.js`)
- **JS cost on all 3,052 surface tris:** **`145.0 µs (0.145 ms) / frame`**.
- **Rest pose:** $\lambda_1 = \lambda_2 = 1.000$, `0` wrinkle tris, `0.00` photoelastic fringes.
- **45% squash + 2.2× left-arm pull:** `2,006 / 3,052` tris wrinkle-active (**65.7%**), $\lambda_{1,\max} = 2.200$, $\lambda_{2,\min} = 0.550$, $\Delta\lambda_{\max} = 1.648$, **`maxOutwardRelief = 0.0`** (strict collision-safe inward-only invariant), peak Maxwell green fringe order **`7.20`** (calibrated $C_{\text{opt}} = 2.869\times 10^{-5}$).

---

## 3. Wiring (Ready-to-Apply Snippets for Existing Files)

All existing files were left untouched. Below are the exact insertion points against the current files in `client/src/`.

### 3.1 `client/src/input.js` — Wire C1 Pseudo-Haptics
1. **Imports (after line 13):**
```javascript
import { MARKER_KIND } from "./protocol.js";
import { PseudoHapticsController } from "./pseudo_haptics.js";
```
2. **Constructor (after line 45):**
```javascript
    this.pseudoHaptics = new PseudoHapticsController({ enabled: true, intensity: 1.0 });
    this._virtualClientX = this.lastClientX;
    this._virtualClientY = this.lastClientY;
    this._lastMoveMs = performance.now();
```
3. **`pointerdown` (line 91, inside `ev.button === 0`):**
```javascript
        this._virtualClientX = ev.clientX;
        this._virtualClientY = ev.clientY;
        this._lastMoveMs = performance.now();
```
4. **`pointermove` (replace lines 112–113 and 130–131 when not in `camDragMode`):**
```javascript
      const nowMs = performance.now();
      const dt = Math.min(0.1, Math.max(1e-3, (nowMs - this._lastMoveMs) * 0.001));
      this._lastMoveMs = nowMs;
      const rawDx = ev.clientX - this.lastClientX;
      const rawDy = ev.clientY - this.lastClientY;
      this.lastClientX = ev.clientX;
      this.lastClientY = ev.clientY;
      // Compute active grab marker stretch & local frost/glue
      const grabMarker = (this.state.interpMarkers || []).find((m) => m.kind === MARKER_KIND.GRAB);
      const body0 = this.state.currSnap?.bodies?.[0];
      let ext = 0;
      let pullDirX = 0;
      let pullDirY = 0;
      if (grabMarker) {
        ext = Math.hypot(
          grabMarker.target[0] - grabMarker.point[0],
          grabMarker.target[1] - grabMarker.point[1],
          grabMarker.target[2] - grabMarker.point[2]
        );
        const sp = this.scene.projectToScreen(grabMarker.point[0], grabMarker.point[1], grabMarker.point[2]);
        const st = this.scene.projectToScreen(grabMarker.target[0], grabMarker.target[1], grabMarker.target[2]);
        pullDirX = st.x - sp.x;
        pullDirY = st.y - sp.y;
      }
      const ph = this.pseudoHaptics.step({
        dx: rawDx,
        dy: rawDy,
        dt,
        grabActive: Boolean(grabMarker && (this.buttons & BTN.ACT)),
        extension: ext,
        pullDirX,
        pullDirY,
        tearProgress: body0?.tear_progress || 0,
        preset: body0?.preset ?? 1,
      });
      this._virtualClientX = (this.buttons & BTN.ACT) ? this._virtualClientX + ph.dx : ev.clientX;
      this._virtualClientY = (this.buttons & BTN.ACT) ? this._virtualClientY + ph.dy : ev.clientY;
```
   *(And in `_sendNow()` / `_updateLocalCursor()`, pass `this._virtualClientX, this._virtualClientY` when `(this.buttons & BTN.ACT) || this.pseudoHaptics.snapTimer > 0`, falling back to `this.lastClientX, this.lastClientY` otherwise.)*
5. **Safety hooks:**
   - Inside `handlePointerUp` (after line 155): `this.pseudoHaptics.onGrabEnd();`
   - Inside `lostpointercapture` (after line 178): `this.pseudoHaptics.onBlur();`
   - Inside `window.addEventListener("blur", ...)` (after line 207): `this.pseudoHaptics.onBlur();`
   - Inside `Escape` key handler (after line 241): `this.pseudoHaptics.onEscape();`
   - Expose `onTearEvent(ev)`: `this.pseudoHaptics.onTear({ preset: this.state.currSnap?.bodies?.[0]?.preset ?? 1 });`

### 3.2 `client/src/audio.js` — Wire C4 Modal Synth (and C6 Vocal Hook)
1. **Imports (after line 12):**
```javascript
import { ModalSynth } from "./modal_synth.js";
```
2. **In `AudioManager.constructor` (after line 1202):**
```javascript
    this.modalSynth = new ModalSynth();
    this.modalSynth.loadModes("./assets/boop_modes.bin").catch(() => {});
```
3. **In `AudioManager.unlockFromGesture()` (after line 1261, once `this.ctx` and `this.synth` exist):**
```javascript
        this.modalSynth.init(this.ctx).then((ok) => {
          if (ok && this.synth) this.modalSynth.connect(this.synth.mixBus);
        }).catch(() => {});
```
4. **In `AudioManager.handleEvent(ev)` (after line 1309):**
```javascript
    if (ev.type === EVENT_TYPE.IMPACT && this.modalSynth.ready) {
      this.modalSynth.strike({
        pos: ev.pos,
        vec: ev.vec,
        impulse: ev.magnitude,
        speed: ev.param,
        presetId,
        pieceVolumeRatio: sizeScale * sizeScale * sizeScale,
      });
    }
```
5. **In `AudioManager.updateBodies(bodies, dt, derivedSpeed)` (after line 1337):**
```javascript
      if (this.modalSynth.ready) {
        const b0 = bodies[0];
        this.modalSynth.setMaterial(b0.preset);
        this.modalSynth.setStretch(b0.tear_progress || 0);
      }
```

### 3.3 `client/src/face_logic.js` — Wire C13 `BoopMind` Output
1. **In `BuddyFaceController` (add helper method after `onEvent`, around line 768):**
```javascript
  /**
   * Apply per-tick emotional & anticipatory overrides from BoopMind (C13).
   * @param {ReturnType<import("./mind.js").BoopMind["step"]>} mindOut
   */
  applyMindOutput(mindOut) {
    if (!mindOut) return;
    const fr = mindOut.faceRequest;
    if (fr.anticipationLevel > this.anticipationLevel) {
      this.anticipationLevel = fr.anticipationLevel;
      this.anticipationDir[0] = fr.anticipationDir[0];
      this.anticipationDir[1] = fr.anticipationDir[1];
      this.anticipationDir[2] = fr.anticipationDir[2];
    }
    this._mindBias = fr.expressionBias || null;
    this._mindStateOverride = fr.stateOverride;
  }
```
2. **In `BuddyFaceController.update()` (line 786, and after line 931):**
   - On line 786: `const rawState = this._mindStateOverride ?? (bodyRec ? bodyRec.state : BUDDY_STATE.IDLE);`
   - After line 931, add the subtle `this._mindBias` offsets (`browFurrow`, `mouthCurve`, `cheekBlush`, `upperLid`, `shiverAmp`, `happyArc`, `spiralMix`) clamped to each key's range.

### 3.4 `client/src/main.js` — Connect `BoopMind`, `VocalTractAnatomy`, and Tear-Snap
1. **Imports (after line 17):**
```javascript
import { BoopMind } from "./mind.js";
import { VocalTractAnatomy } from "./vocal_tract.js";
```
2. **Instantiate (after line 57):**
```javascript
const boopMind = new BoopMind();
const vocalAnatomy = new VocalTractAnatomy();
```
3. **In `studioScene.onFeelChange` (after line 136):**
```javascript
  inputCtrl?.pseudoHaptics.setIntensity(info.reducedMotion ? 0 : info.intensity);
```
4. **In `state.onEvent` (after line 177):**
```javascript
  if (ev.type === EVENT_TYPE.TEAR) {
    inputCtrl?.pseudoHaptics.onTear({ preset: state.currSnap?.bodies?.[0]?.preset ?? 1 });
  }
  boopMind.handleEvent(ev, { activeTool: inputCtrl?.activeTool ?? 0 });
```
5. **In `animate(nowMs)` (inside `if (frame)` around lines 390–395):**
```javascript
    if (state.topoDirty && state.nTris > 0) {
      vocalAnatomy.buildFromTopology({
        tri: state.tri, restPos: state.restPos, part: state.part,
        piece: state.piece, triMaterial: state.triMaterial, body: state.body,
        nTris: state.nTris, nVerts: state.nVerts, bodyId: 0,
      });
    }
    const mindOut = boopMind.step({
      dt: frame.dtSec,
      body: frame.bodies?.[0] || null,
      headPos: frame.anchors && frame.anchors.length >= 3 ? [frame.anchors[0], frame.anchors[1], frame.anchors[2]] : null,
      props: frame.props,
      activeTool: inputCtrl.activeTool,
      cursorActing: (inputCtrl.buttons & 1) !== 0,
      discontinuity: Boolean(frame.discontinuity),
    });
    studioScene.faceControllers?.get(0)?.applyMindOutput?.(mindOut);
```

### 3.5 `client/src/hud.js` — Tactile Grab Intensity & Toggle
1. **Constructor (after line 120):** cache `this.tactileGrabCheck = document.getElementById("set-tactile-grab");` and `this.tactileIntensitySlider = document.getElementById("set-tactile-intensity");`.
2. **`_bindButtons()` (after line 255):**
```javascript
    this.tactileGrabCheck?.addEventListener("change", (ev) => {
      this.cb.onTactileGrab?.(Boolean(ev.target.checked));
    });
    this.tactileIntensitySlider?.addEventListener("input", (ev) => {
      this.cb.onTactileIntensity?.(Number(ev.target.value) / 100);
    });
```

---

## 4. What Could Not Be Verified Here

1. **Perceptual listening & physical mouse feel:** Nobody can hear the rendered WAV files or physically feel the mouse C/D gain, yield detent, stick-slip jitter, or tear-snap recoil in this headless CPU session. Measurable physical proxies (peak dBFS, RMS, spectral centroids, decay T20, exact pull-to-failure curve table/plot, and WAV files under `tests/e2e/out/`) were produced instead so the owner can listen and inspect directly.
2. **Live browser `AudioWorklet` & WebGL2 integration:** No browser or GPU session was started (GPU reserved for physics benchmarks; existing client files owned by `neon-client`). `BoopModalWorkletProcessor` was verified in Node across variable quantum lengths (64, 128, 256) against the exact shared DSP core, not inside Chromium's audio thread.
3. **Live NeDO physics stream coupling:** `VocalTractAnatomy`, `BoopMind`, and `PrincipalStrainField` were verified on Boop's real `assets/boop/boop.npz` mesh with synthetic squashes/stretches/tears and scripted protocol streams, not yet on live NeDO server trajectories.

---

## 5. What I Would Do Next

1. Once `neon-client` lands the feel layer, apply the five Wiring snippets above (plus a thin `AudioWorkletProcessor` wrapper around `VocalTractDSP` so C6 streams live alongside C4 in the audio thread) and do an interactive mouse + headphones tuning pass with the owner.
2. Pair `PrincipalStrainField` (`strain_wrinkles.js`) with a half-res additive-depth thickness pass in `scene.js` to unlock both collision-safe inward micro-wrinkles (C10) and the toggleable Maxwell Photoelastic Polariscope X-Ray mode (C21).
3. Wire `BoopMind.bracingIntent` to the server-side C14 `BoopMotor` active-ragdoll muscle controller once M1/M3 muscle `GameEnergy` lands.

---

## 6. Wiring Pass, Issue 8 & Issue 12, and Mac Metal GPU Verification (2026-12-06)

All senses modules (C1 pseudo-haptics, C4 modal synth, C6 vocal tract, C10 strain wrinkles, C13 `BoopMind`, and Paper 01 `skin_waves.js`) are now wired live into the client with HUD switches and verified in Chromium on Metal GPU against both `mock_server.py` and `python -m server --backend toy`.

### Key Engineering Fixes Made During Wiring
1. **Chromium `AudioWorkletGlobalScope` `TextDecoder` bug caught & fixed:** In real Chromium, `TextDecoder` is not exposed inside `AudioWorkletGlobalScope`, which prevented `modal_synth_worklet.js` from loading. Replaced `new TextDecoder("utf-8")` in `client/src/modal_synth_core.js` with a pure-JS `decodeUtf8()` fallback. Both `boop-modal-synth` and the new `boop-vocal-tract` (`client/src/vocal_tract_worklet.js`) now load cleanly via relative module URLs (`new URL(..., import.meta.url).href`) after user gesture and route through `SoundSynth.mixBus -> compressor -> 0.88 WaveShaper limiter`.
2. **Board Issue 12 (Pseudo-Haptics JND):** Spaced `PRESET_HAPTIC_PROFILE` monotonically in Young's modulus $E$ order (Jelly 25, Gummy 80, Rubber 200, Dough 400 kPa) by **+30.7% to +36.4%** (>2.3× the 13.4% JND) at 2–20 cm extensions, plus bounded live grab-point stiffness modulation `[0.82, 1.28]`.
3. **Board Issue 8 (Three Game-Feel Talks):** Added trauma-driven 3D rotational camera shake (`0..1`, `+0.5` hard hit, linear decay `1.35/s`, `shake = trauma^2`, smooth Hermite noise with distinct axis seeds `101/202/303`, rotation-only), tuned hit pause around `~20 ms` scaled with impulse (`16..42 ms`), switched follow easing to time-step-scaled `10%` per 60 Hz frame, added up to `+12 dB` sub-bass boost on hard hits in `ModalSynthDSP`, and measured pointer-to-grab latency (`15.9–25.2 ms p50`, `2` sim frames).
4. **Skin Waves (`client/src/skin_waves.js`) + Strain Wrinkles (`client/src/strain_wrinkles.js`):** Wired `SkinWaves` with automatic switching between CPU evaluation (`1..4` waves, affine complementary projection, `0.2 ms` browser) and GPU `SKIN_WAVES_GLSL` vertex shader (`>4` active waves), plus collision-safe C10 anisotropic wrinkle shading (`0.2–0.6 ms` browser).
5. **World-Reset Memory Policy:** `BoopMind.onWorldReset()` clears acute physical shock (`injury`, `dizzy`, `stun`, `flinchTimer`, `sulkTimer`) while retaining episodic tool threats/affinities, episode log, and 70% of learned trust.

### Verification Summary
- **Node tests:** `76 / 76` passing (`test_protocol_js`, `test_client_state`, `test_face_and_audio`, `test_vfx_and_ui`, `test_feel_layer`, `test_senses`, `test_skin_waves`, `test_senses_wiring`).
- **Play-sequence WAV (`tests/e2e/out/play_sequence_senses.wav`):** `48 kHz` stereo 16-bit PCM, peak **`-4.09 dBFS`**, RMS **`-20.54 dBFS`** (`0.0940`), hard-slam `<150 Hz` boost **`+34.9 dB`** over light tap, `0` NaN, `0` clipping.
- **Mac Metal GPU E2E (`tests/e2e/verify_senses_e2e.cjs`, `tests/e2e/out/senses_e2e_report.json`):**
  - `mock_server`: `0` console errors; both AudioWorklets loaded (`modalStrikesSent=1`, `vocalUpdatesSent=52`, `mindCuesPlayed=1`); frame time BEFORE (Senses OFF) `16.7 / 16.8 ms` (p50/p95) vs AFTER (Senses ON) `16.7 / 16.7 ms`; grab latency `15.9 ms p50 / 25.8 ms p95` (`2` sim frames, `minGain=0.609`).
  - `real_server` (`python -m server --backend toy`): `0` console errors; both AudioWorklets loaded (`modalStrikesSent=1`, `vocalUpdatesSent=32`); frame time BEFORE `16.7 / 16.8 ms` vs AFTER `16.7 / 16.7 ms` (`wrinkle=0.2 ms`, `skinWave=0.2 ms` CPU); grab latency `25.2 ms p50 / 26.7 ms p95` (`2` sim frames p50 / `3` p95, `minGain=0.429`).
- **Mind Filmstrip (`tests/e2e/out/filmstrip_mind_story.png`):** 5 close-up panels (`idle` -> `affectionate` -> `flinch` -> `sulk` with averted gaze `[-0.37, -0.29]` -> `forgiving`), plus post-reset blade-fear cower verified (`toolThreat[BLADE]=0.719`).
