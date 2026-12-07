/**
 * Integration & contract tests for the wired Boop Senses slice, Board Issue 8
 * (three game-feel talks), and Board Issue 12 (pseudo-haptics JND spacing).
 *
 * Also renders `tests/e2e/out/play_sequence_senses.wav` (complete pet -> tap ->
 * squeeze -> neck-pinch -> hard slam -> tear -> heal audio sequence routed
 * through the soft limiter ceiling) and reports peak dBFS, RMS, and bass boost.
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { buildSoftLimiterCurve, encodeWav16 } from "../../client/src/audio.js";
import { BUDDY_STATE, BuddyFaceController } from "../../client/src/face_logic.js";
import {
  CameraFeelRig,
  HitStopController,
  MAX_HITSTOP_MS,
  createDefaultFeelSettings,
  createDefaultSensesSettings,
  resolveEffectiveSenses,
  smoothNoise1D,
} from "../../client/src/feel_logic.js";
import { BoopMind, TOOL_ID } from "../../client/src/mind.js";
import { ModalSynthDSP, parseModesBinary } from "../../client/src/modal_synth_core.js";
import { BODY_FLAG, EVENT_TYPE } from "../../client/src/protocol.js";
import {
  PRESET_HAPTIC_PROFILE,
  PSEUDO_HAPTICS_DEFAULTS,
  PseudoHapticsController,
  STIFFNESS_JND,
  computeLoadGain,
} from "../../client/src/pseudo_haptics.js";
import { SkinWaves } from "../../client/src/skin_waves.js";
import { VocalTractAnatomy, VocalTractDSP } from "../../client/src/vocal_tract.js";
import { BoopVocalTractWorkletProcessor } from "../../client/src/vocal_tract_worklet.js";
import { MODES_BIN_PATH, loadBoopNpz } from "./render_senses_wavs.mjs";

function analyzeStereo(left, right) {
  let peak = 0;
  let sum2 = 0;
  let nanCount = 0;
  const n = left.length;
  for (let i = 0; i < n; i++) {
    const a = left[i];
    const b = right[i];
    if (!Number.isFinite(a) || !Number.isFinite(b)) {
      nanCount++;
      continue;
    }
    const m = Math.max(Math.abs(a), Math.abs(b));
    if (m > peak) peak = m;
    sum2 += 0.5 * (a * a + b * b);
  }
  const rms = Math.sqrt(sum2 / Math.max(1, n));
  const peakDbfs = 20 * Math.log10(peak + 1e-12);
  return { peak, peakDbfs, rms, nanCount };
}

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT_DIR = path.join(__dirname, "out");

// ============================================================================
// Board Issue 12: Pseudo-Haptics Preset Spacing (>= 13.4% JND, monotonic in E)
// ============================================================================

test("Issue 12: pseudo-haptic presets are monotonic in Young's modulus E and spaced > 2x JND (13.4%)", () => {
  const extensions = [0.02, 0.05, 0.1, 0.2];
  for (const ext of extensions) {
    const gains = [0, 1, 2, 3].map((p) => computeLoadGain(ext, 0, 0, p));
    // Strictly decreasing gain (= strictly increasing displayed stiffness 1/g) in E order:
    // Jelly (25 kPa) > Gummy (80 kPa) > Rubber (200 kPa) > Dough (400 kPa)
    for (let i = 1; i < gains.length; i++) {
      assert.ok(
        PRESET_HAPTIC_PROFILE[i].ePa > PRESET_HAPTIC_PROFILE[i - 1].ePa,
        `E order must increase for preset ${i}`
      );
      assert.ok(
        gains[i] < gains[i - 1],
        `at ext=${ext}m: preset ${i} gain (${gains[i].toFixed(4)}) must be stiffer (<) than preset ${i - 1} (${gains[i - 1].toFixed(4)})`
      );
      const stiffnessRatio = gains[i - 1] / gains[i] - 1.0;
      assert.ok(
        stiffnessRatio >= STIFFNESS_JND * 2.0,
        `at ext=${ext}m: preset ${i - 1}->${i} stiffness diff ${(stiffnessRatio * 100).toFixed(1)}% must be >= ${(STIFFNESS_JND * 200).toFixed(1)}% (2 JND)`
      );
    }
    for (let i = 0; i < gains.length; i++) {
      assert.ok(
        gains[i] >= PSEUDO_HAPTICS_DEFAULTS.minGain && gains[i] <= PSEUDO_HAPTIC_PROFILE_MAX_GAIN(),
        `preset ${i} gain ${gains[i]} must stay in safe bounds`
      );
    }
  }

  // Live body stiffnessRatio modulates loadGain monotonically & stays bounded
  const gSoft = computeLoadGain(0.1, 0, 0, 1, 0.82);
  const gBase = computeLoadGain(0.1, 0, 0, 1, 1.0);
  const gStiff = computeLoadGain(0.1, 0, 0, 1, 1.28);
  assert.ok(gSoft > gBase && gBase > gStiff, `stiffnessRatio must order gains: ${gSoft} > ${gBase} > ${gStiff}`);
});

function PSEUDO_HAPTIC_PROFILE_MAX_GAIN() {
  return PSEUDO_HAPTICS_DEFAULTS.maxGain;
}

// ============================================================================
// Board Issue 8: Trauma 3D rotational shake, ~20 ms hit pause, 10% easing, bass boost
// ============================================================================

test("Issue 8: CameraFeelRig trauma (0..1, +0.5 hard, linear decay, shake=trauma^2, 3D rotation-only smooth noise)", () => {
  const cam = new CameraFeelRig();
  const settings = { ...createDefaultFeelSettings(false), cameraShake: true }; // the rig is opt-in

  // Small hit adds ~0.1..0.2 trauma
  cam.onImpact([0, 1, 0], 0.15, settings, false);
  const smallT = cam.trauma;
  assert.ok(smallT >= 0.10 && smallT <= 0.22, `small hit trauma should be in [0.10, 0.22], got ${smallT}`);

  // Hard hit adds ~0.5 trauma
  cam.reset();
  cam.onImpact([0, 1, 0], 0.95, settings, false);
  const hardT = cam.trauma;
  assert.ok(hardT >= 0.45 && hardT <= 0.56, `hard hit trauma should be near 0.50, got ${hardT}`);

  // Trauma clamps to 1.0 on stacked hits
  cam.onImpact([-1, 0, 0], 1.0, settings, false);
  cam.onImpact([0, 1, 0], 1.0, settings, false);
  assert.equal(cam.trauma, 1.0);

  // Linear decay over fixed dt & smooth noise with distinct axis seeds
  const t0 = cam.trauma;
  cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, settings);
  const t1 = cam.trauma;
  cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, settings);
  const t2 = cam.trauma;
  const d1 = t0 - t1;
  const d2 = t1 - t2;
  assert.ok(Math.abs(d1 - d2) < 1e-6 && d1 > 0.01, `trauma decay must be linear: d1=${d1}, d2=${d2}`);

  // Distinct smooth noise per axis seed
  const nPitch = smoothNoise1D(1.37, 101);
  const nYaw = smoothNoise1D(1.37, 202);
  const nRoll = smoothNoise1D(1.37, 303);
  assert.ok(nPitch !== nYaw && nYaw !== nRoll && nPitch !== nRoll, "axis noise seeds must be independent");

  // Shake-off switch zeroes rotational shake & trauma immediately
  const offSettings = { intensity: 1.0, cameraShake: false, reducedMotion: false };
  cam.step(1 / 60, [0, 0.2, 0], [0, 0, 0], false, false, offSettings);
  assert.equal(cam.trauma, 0);
  assert.equal(cam.shakePitch, 0);
  assert.equal(cam.shakeYaw, 0);
  assert.equal(cam.shakeRoll, 0);

  // Time-step-scaled 10%-per-frame follow matches at 30 Hz, 60 Hz, and 120 Hz
  const runFollow = (hz) => {
    const c = new CameraFeelRig();
    const dt = 1 / hz;
    for (let i = 0; i < Math.round(0.3 * hz); i++) {
      c.step(dt, [0.5, 0.4, 0], [7.0, 0.5, 0], false, false, settings);
    }
    return c.targetOffset[0];
  };
  const f30 = runFollow(30);
  const f60 = runFollow(60);
  const f120 = runFollow(120);
  assert.ok(Math.abs(f30 - f60) < 1e-5 && Math.abs(f120 - f60) < 1e-5, `follow must be dt-invariant: ${f30}, ${f60}, ${f120}`);
});

test("Issue 8: HitStopController scales hit pause near 20 ms monotonically with impulse", () => {
  const settings = createDefaultFeelSettings(false);
  const hsLight = new HitStopController();
  const hsMed = new HitStopController();
  const hsHard = new HitStopController();
  assert.equal(hsLight.trigger(0.4, false, false, settings), 0);
  const dMed = hsMed.trigger(0.6, false, false, settings);
  const dHard = hsHard.trigger(0.95, false, false, settings);
  assert.ok(dMed >= 18 && dMed <= 24, `medium-hard hit pause should be near 20 ms, got ${dMed}`);
  assert.ok(dHard > dMed && dHard <= MAX_HITSTOP_MS, `hard slam pause (${dHard}) must exceed medium (${dMed}) and stay <= ${MAX_HITSTOP_MS}`);
});

// ============================================================================
// All-Senses-OFF == Exact Old Behaviour Contract
// ============================================================================

test("HUD Senses master OFF disables all senses and reproduces exact pre-senses behaviour", () => {
  const def = createDefaultSensesSettings();
  const effOn = resolveEffectiveSenses(def);
  for (const k of ["master", "pseudoHaptics", "modalAudio", "vocalTract", "mind", "strainWrinkles", "skinWaves"]) {
    assert.equal(effOn[k], true, `default sense ${k} must be ON`);
  }

  const effOff = resolveEffectiveSenses({ ...def, master: false });
  for (const k of ["master", "pseudoHaptics", "modalAudio", "vocalTract", "mind", "strainWrinkles", "skinWaves"]) {
    assert.equal(effOff[k], false, `master OFF must turn ${k} OFF`);
  }

  // 1. PseudoHaptics off = exact pass-through
  const ph = new PseudoHapticsController({ enabled: effOff.pseudoHaptics });
  const phOut = ph.step({ dx: 9.5, dy: -4.25, dt: 1 / 60, grabActive: true, extension: 0.3, tearProgress: 0.85 });
  assert.equal(phOut.dx, 9.5);
  assert.equal(phOut.dy, -4.25);
  assert.equal(phOut.gain, 1.0);

  // 2. BuddyFaceController with mind OFF (applyMindOutput(null)) matches fresh controller bit-for-bit
  const faceRef = new BuddyFaceController(777);
  const faceWired = new BuddyFaceController(777);
  faceWired.applyMindOutput(null);
  const bodyRec = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0.2, core_speed: 0.3 };
  const basisL = new Float32Array([0.03, 0.33, 0.08, 1, 0, 0, 0, 1, 0, 0, 0, 1]);
  const basisR = new Float32Array([-0.03, 0.33, 0.08, 1, 0, 0, 0, 1, 0, 0, 0, 1]);
  for (let i = 0; i < 30; i++) {
    const a = faceRef.update(1 / 60, bodyRec, i === 0, basisL, basisR, [0, 0.4, 1.3], [0.1, -0.05, -1], [0, 0.33, 0]);
    const b = faceWired.update(1 / 60, bodyRec, i === 0, basisL, basisR, [0, 0.4, 1.3], [0.1, -0.05, -1], [0, 0.33, 0]);
    assert.deepEqual(b, a, `frame ${i} expression must match bit-for-bit with mind OFF`);
    assert.deepEqual(Array.from(faceWired.gazeL), Array.from(faceRef.gazeL));
    assert.deepEqual(Array.from(faceWired.gazeR), Array.from(faceRef.gazeR));
  }

  // 3. SkinWaves off = zero displacement
  const sw = new SkinWaves(32, { enabled: effOff.skinWaves });
  sw.setSurface(32);
  const pos = new Float32Array(32 * 3);
  assert.equal(
    sw.addImpact({ pos: [0, 0, 0], vec: [0, 1, 0], magnitude: 5.0, param: 6.0 }, 0.1, pos),
    false
  );
  const d = sw.update(0.15);
  assert.equal(d.reduce((acc, v) => acc + Math.abs(v), 0), 0);
});

// ============================================================================
// C13 Mind -> Face gaze & expression + World-Reset Memory Survival
// ============================================================================

test("BoopMind drives face gaze/expressions and preserves episodic tool memory across world reset", () => {
  const mind = new BoopMind({ seed: 2026 });
  const face = new BuddyFaceController(2026);
  const basisL = new Float32Array([0.03, 0.33, 0.08, 1, 0, 0, 0, 1, 0, 0, 0, 1]);
  const basisR = new Float32Array([-0.03, 0.33, 0.08, 1, 0, 0, 0, 1, 0, 0, 0, 1]);

  // Tear Boop with the blade -> high toolThreat[BLADE], injury, sulk
  mind.step({
    dt: 1 / 60,
    headPos: [0, 0.33, 0],
    activeTool: TOOL_ID.BLADE,
    cursorActing: true,
    events: [{ type: EVENT_TYPE.TEAR, body: 0, a: 1, b: 0x30000001, magnitude: 0.008, param: 1.0 }],
  });
  assert.ok(mind.getToolThreat(TOOL_ID.BLADE) > 0.65);
  assert.equal(mind.injury, true);
  assert.ok(mind.sulkTimer > 0);

  // World reset clears acute physical shock/injury/sulk while preserving episodic blade fear!
  mind.onWorldReset();
  assert.equal(mind.injury, false);
  assert.equal(mind.sulkTimer, 0);
  assert.equal(mind.dizzy, 0);
  assert.equal(mind.flinchTimer, 0);
  assert.ok(mind.getToolThreat(TOOL_ID.BLADE) > 0.65, "episodic blade fear must survive world reset");
  assert.ok(mind.episodes.length > 0, "episode log must survive world reset");

  // Equipping BLADE after reset makes Boop cower & avert gaze; face controller applies gaze override!
  const outBlade = mind.step({
    dt: 1 / 60,
    headPos: [0, 0.33, 0],
    activeTool: TOOL_ID.BLADE,
    cursorWorldPos: [0.25, 0.35, 0.3],
  });
  assert.equal(outBlade.regime, "cower");
  assert.equal(outBlade.gazeTarget.active, true);
  assert.equal(outBlade.gazeTarget.reason, "avert");

  face.applyMindOutput(outBlade);
  const expr = face.update(1 / 60, { state: 0, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 }, true, basisL, basisR, null, null, [0, 0.33, 0]);
  assert.ok(expr.mouthCurve < -0.2, `cower bias should pull mouthCurve negative, got ${expr.mouthCurve}`);
  assert.ok(Math.hypot(face.gazeL[0], face.gazeL[1]) > 0.25, "mind gazeTarget must visibly steer Boop's eyes");
});

// ============================================================================
// C6 VocalTractWorkletProcessor variable quantum & onImpact slam grunt
// ============================================================================

test("C6: BoopVocalTractWorkletProcessor handles variable quanta (64, 128, 256) with 0 NaN & <0 dBFS", () => {
  const mesh = loadBoopNpz();
  const anat = new VocalTractAnatomy();
  anat.buildFromTopology({
    tri: mesh.surfTris,
    restPos: mesh.verts,
    part: mesh.vertPart,
    piece: mesh.piece,
    nTris: mesh.nTris,
    nVerts: mesh.nVerts,
  });

  // Heavy impact triggers slam grunt even before volume compression peaks
  assert.equal(anat.onImpact({ body: 0, magnitude: 5.0, param: 6.5 }), true);
  const vm = anat.measureFrame(mesh.verts, mesh.piece, 1 / 60, false);
  assert.ok(vm.gruntLevel > 0.5, `expected gruntLevel > 0.5 after heavy impact, got ${vm.gruntLevel}`);

  const proc = new BoopVocalTractWorkletProcessor();
  proc.port.onmessage({
    data: {
      type: "control",
      squeakLevel: 0.45,
      gruntLevel: vm.gruntLevel,
      gaspLevel: 0.1,
      neckAreaRatio: 0.65,
      pan: 0.1,
    },
  });

  let peak = 0;
  let energy = 0;
  for (const qLen of [64, 128, 256, 128, 64]) {
    const outL = new Float32Array(qLen);
    const outR = new Float32Array(qLen);
    assert.equal(proc.process([], [[outL, outR]]), true);
    for (let i = 0; i < qLen; i++) {
      assert.ok(Number.isFinite(outL[i]) && Number.isFinite(outR[i]));
      const m = Math.max(Math.abs(outL[i]), Math.abs(outR[i]));
      if (m > peak) peak = m;
      energy += outL[i] * outL[i];
    }
  }
  assert.ok(energy > 1e-4, "vocal worklet must output audible signal");
  assert.ok(peak < 0.95, `vocal worklet peak must stay < 0 dBFS, got ${peak}`);
});

// ============================================================================
// Full Play-Sequence WAV Render & Loudness / Low-Frequency Boost Measurement
// ============================================================================

/** Apply SoundSynth's exact smooth tanh ceiling curve (0.88) to a stereo mix. */
function applySoftLimiterStereo(left, right, ceiling = 0.88) {
  const curve = buildSoftLimiterCurve(ceiling, 2049);
  const last = curve.length - 1;
  const sampleCurve = (x) => {
    const clamped = Math.max(-1, Math.min(1, x));
    const idx = ((clamped + 1) * 0.5) * last;
    const i0 = Math.floor(idx);
    const i1 = Math.min(last, i0 + 1);
    const f = idx - i0;
    return curve[i0] * (1 - f) + curve[i1] * f;
  };
  for (let i = 0; i < left.length; i++) {
    left[i] = sampleCurve(left[i]);
    right[i] = sampleCurve(right[i]);
  }
}

/** Simple 1st-order 150 Hz low-pass RMS to verify hard-hit sub-bass boost (board issue 8). */
function measureLowBandRms(samples, startIdx, endIdx, sampleRate, cutoffHz = 150) {
  const alpha = (2 * Math.PI * cutoffHz) / (2 * Math.PI * cutoffHz + sampleRate);
  let y = 0;
  let sum2 = 0;
  const n = Math.max(1, endIdx - startIdx);
  for (let i = startIdx; i < endIdx; i++) {
    y += alpha * (samples[i] - y);
    sum2 += y * y;
  }
  return Math.sqrt(sum2 / n);
}

test("Play-sequence audio proof WAV: modal + vocal + mind cues through soft limiter, bass boost on hard slam, 0 clipping", () => {
  const sr = 48000;
  const durationSec = 7.5;
  const totalSamples = Math.ceil(durationSec * sr);
  const blockSize = 128;

  const modes = parseModesBinary(fs.readFileSync(MODES_BIN_PATH));
  const modal = new ModalSynthDSP(sr);
  modal.loadModes(modes);
  modal.setMaterial(1); // Gummy

  const vocal = new VocalTractDSP(sr);
  vocal.masterGain = 0.72;

  const left = new Float32Array(totalSamples);
  const right = new Float32Array(totalSamples);
  const mL = new Float32Array(blockSize);
  const mR = new Float32Array(blockSize);
  const vL = new Float32Array(blockSize);
  const vR = new Float32Array(blockSize);

  // Scripted play sequence:
  // 0.20 s: light belly tap (0.3 N*s)
  // 1.00 s: belly squeeze squeak (0.6 s)
  // 2.00 s: neck-pinch squeak (0.6 s)
  // 3.10 s: HARD wall slam (6.0 N*s, modal +12 dB sub-bass boost + vocal slam grunt)
  // 4.40 s: head tear (modal snap + vocal cutoff gasp)
  // 5.50 s: frozen chime tap (frost=0.9, 2.0 N*s)
  // 6.40 s: heal relief chirp (harmonic upward vocal/mind chime)
  let firedLight = false;
  let firedSlam = false;
  let firedTear = false;
  let firedFrost = false;

  for (let pos = 0; pos < totalSamples; pos += blockSize) {
    const len = Math.min(blockSize, totalSamples - pos);
    const t = pos / sr;

    if (!firedLight && t >= 0.2) {
      firedLight = true;
      modal.setFrost(0);
      modal.strike({ pos: [0, 0.2, 0.08], vec: [0, 0, -1], impulse: 0.3, speed: 1.2, presetId: 1 });
    }
    if (!firedSlam && t >= 3.1) {
      firedSlam = true;
      modal.setFrost(0);
      modal.strike({ pos: [0.1, 0.2, 0.05], vec: [-1, 0, 0], impulse: 6.0, speed: 7.8, presetId: 1 });
    }
    if (!firedTear && t >= 4.4) {
      firedTear = true;
      modal.setPieceVolume(0.38);
      modal.strike({ pos: [0, 0.33, 0.05], vec: [0, 1, 0], impulse: 2.2, speed: 4.5, presetId: 1 });
    }
    if (!firedFrost && t >= 5.5) {
      firedFrost = true;
      modal.setPieceVolume(1.0);
      modal.setFrost(0.92);
      modal.strike({ pos: [0, 0.2, 0.08], vec: [0, 0, -1], impulse: 2.0, speed: 3.5, presetId: 1 });
    }

    // Vocal tract timeline
    let squeak = 0;
    let grunt = 0;
    let gasp = 0;
    let neckR = 1.0;
    if (t >= 1.0 && t < 1.6) {
      squeak = 0.45 * Math.sin(((t - 1.0) / 0.6) * Math.PI);
    } else if (t >= 2.0 && t < 2.6) {
      squeak = 0.45 * Math.sin(((t - 2.0) / 0.6) * Math.PI);
      neckR = 0.32;
    } else if (t >= 3.1 && t < 3.32) {
      grunt = 0.9 * (1 - (t - 3.1) / 0.22);
    } else if (t >= 4.4 && t < 4.52) {
      gasp = 0.72 * (1 - (t - 4.4) / 0.12);
    }
    vocal.setControl({ squeakLevel: squeak, gruntLevel: grunt, gaspLevel: gasp, neckAreaRatio: neckR });

    modal.processBlock(mL, mR, len);
    vocal.processBlock(vL, vR, len);

    for (let i = 0; i < len; i++) {
      const ti = (pos + i) / sr;
      // Add gentle mind purr during 0.65..0.92 s and relief_chirp during 6.40..6.65 s
      let mindSig = 0;
      if (ti >= 0.65 && ti < 0.92) {
        const u = (ti - 0.65) / 0.27;
        const env = Math.sin(Math.PI * u);
        mindSig = 0.11 * env * (0.65 + 0.35 * Math.sin(2 * Math.PI * 24 * ti)) * Math.sin(2 * Math.PI * 72 * ti);
      } else if (ti >= 6.4 && ti < 6.66) {
        const u = (ti - 6.4) / 0.26;
        const env = Math.sin(Math.PI * u);
        const f = 480 + 260 * u;
        mindSig = 0.14 * env * Math.sin(2 * Math.PI * f * (ti - 6.4));
      }
      left[pos + i] = mL[i] * 0.88 + vL[i] * 0.68 + mindSig;
      right[pos + i] = mR[i] * 0.88 + vR[i] * 0.68 + mindSig;
    }
  }

  // Pass combined mix through SoundSynth's exact 0.88 soft ceiling limiter
  applySoftLimiterStereo(left, right, 0.88);

  const stats = analyzeStereo(left, right);
  const lightBass = measureLowBandRms(left, Math.floor(0.2 * sr), Math.floor(0.5 * sr), sr, 150);
  const hardBass = measureLowBandRms(left, Math.floor(3.1 * sr), Math.floor(3.4 * sr), sr, 150);
  const bassGainDb = 20 * Math.log10((hardBass + 1e-9) / (lightBass + 1e-9));

  assert.equal(stats.nanCount, 0, "play sequence must have 0 NaN");
  assert.ok(stats.peak < 0.90 && stats.peakDbfs < -0.9, `peak must stay < -0.9 dBFS (no clipping), got ${stats.peakDbfs} dBFS`);
  assert.ok(stats.rms > 0.02, `play sequence must be clearly audible, got RMS=${stats.rms}`);
  assert.ok(bassGainDb > 15.0, `hard slam low-band (<150 Hz) must jump strongly over light tap, got +${bassGainDb.toFixed(1)} dB`);

  fs.mkdirSync(OUT_DIR, { recursive: true });
  const wavPath = path.join(OUT_DIR, "play_sequence_senses.wav");
  fs.writeFileSync(wavPath, encodeWav16([left, right], sr));
  const summaryPath = path.join(OUT_DIR, "play_sequence_senses.json");
  fs.writeFileSync(
    summaryPath,
    JSON.stringify(
      {
        sampleRate: sr,
        durationSec,
        peakLinear: Number(stats.peak.toFixed(4)),
        peakDbfs: Number(stats.peakDbfs.toFixed(2)),
        rms: Number(stats.rms.toFixed(5)),
        rmsDbfs: Number((20 * Math.log10(stats.rms + 1e-12)).toFixed(2)),
        lightTapBassRms: Number(lightBass.toFixed(5)),
        hardSlamBassRms: Number(hardBass.toFixed(5)),
        hardSlamBassBoostDb: Number(bassGainDb.toFixed(2)),
        nanCount: stats.nanCount,
      },
      null,
      2
    ) + "\n"
  );
  console.log(
    `# Play-sequence WAV: peak=${stats.peakDbfs.toFixed(2)} dBFS, RMS=${stats.rms.toFixed(4)} (${(20 * Math.log10(stats.rms + 1e-12)).toFixed(2)} dBFS), hard-slam <150Hz boost=+${bassGainDb.toFixed(1)} dB`
  );
});
