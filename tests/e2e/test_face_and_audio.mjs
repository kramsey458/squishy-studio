import test from "node:test";
import assert from "node:assert/strict";

import {
  BUDDY_STATE,
  BuddyFaceController,
  DEFAULT_ANCHOR_REST_SPACING,
  EXPR_KEYS,
  STATE_PRESETS,
  TENSE_FACE,
  computeAnchorFrame,
  computeEyeGazeFromRay,
} from "../../client/src/face_logic.js";
import {
  AUDIO_STORAGE_KEY,
  AudioManager,
  MAX_SIMULTANEOUS_VOICES,
  PRESET_ACOUSTICS,
  SoundSynth,
  buildSoftLimiterCurve,
  classifyParty,
  encodeWav16,
} from "../../client/src/audio.js";
import { BODY_FLAG, EVENT_TYPE } from "../../client/src/protocol.js";

function det3FromColMajorMat4(m) {
  const a = m[0], b = m[4], c = m[8];
  const d = m[1], e = m[5], f = m[9];
  const g = m[2], h = m[6], i = m[10];
  return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
}

/** Minimal synchronous Web Audio mock context for Node unit testing of SoundSynth. */
function createMockAudioContext(sampleRate = 44100) {
  function makeParam(initial = 0) {
    const ops = [];
    return {
      value: initial,
      ops,
      setValueAtTime(v, t) {
        this.value = v;
        ops.push(["set", v, t]);
      },
      linearRampToValueAtTime(v, t) {
        this.value = v;
        ops.push(["lin", v, t]);
      },
      exponentialRampToValueAtTime(v, t) {
        assert.ok(v > 0, `exponentialRampToValueAtTime requires > 0, got ${v}`);
        this.value = v;
        ops.push(["exp", v, t]);
      },
      setTargetAtTime(v, t, tc) {
        this.value = v;
        ops.push(["target", v, t, tc]);
      },
      cancelScheduledValues(t) {
        ops.push(["cancel", t]);
      },
    };
  }

  function makeNode(kind, extra = {}) {
    return {
      kind,
      connections: [],
      startedAt: null,
      stoppedAt: null,
      connect(dst) {
        this.connections.push(dst);
        return dst;
      },
      start(t = 0) {
        this.startedAt = t;
      },
      stop(t = 0) {
        this.stoppedAt = t;
      },
      ...extra,
    };
  }

  const created = [];
  const ctx = {
    sampleRate,
    currentTime: 0,
    state: "running",
    destination: { kind: "destination" },
    created,
    createGain() {
      const n = makeNode("gain", { gain: makeParam(1) });
      created.push(n);
      return n;
    },
    createOscillator() {
      const n = makeNode("osc", { type: "sine", frequency: makeParam(440) });
      created.push(n);
      return n;
    },
    createBiquadFilter() {
      const n = makeNode("biquad", { type: "lowpass", frequency: makeParam(350), Q: makeParam(1) });
      created.push(n);
      return n;
    },
    createDynamicsCompressor() {
      const n = makeNode("compressor", {
        threshold: makeParam(-24),
        knee: makeParam(30),
        ratio: makeParam(12),
        attack: makeParam(0.003),
        release: makeParam(0.25),
      });
      created.push(n);
      return n;
    },
    createWaveShaper() {
      const n = makeNode("waveshaper", { curve: null, oversample: "none" });
      created.push(n);
      return n;
    },
    createBuffer(channels, length, sr) {
      const data = Array.from({ length: channels }, () => new Float32Array(length));
      return {
        numberOfChannels: channels,
        length,
        sampleRate: sr,
        getChannelData(c) {
          return data[c];
        },
      };
    },
    createBufferSource() {
      const n = makeNode("bufferSource", { buffer: null, loop: false });
      created.push(n);
      return n;
    },
  };
  return ctx;
}

test("All 11 protocol buddy states (0..10) have distinct expression presets", () => {
  for (let s = 0; s <= 10; s++) {
    assert.ok(STATE_PRESETS[s], `Missing preset for buddy state ${s}`);
    for (const k of EXPR_KEYS) {
      assert.ok(Number.isFinite(STATE_PRESETS[s][k]), `Non-finite key ${k} in state ${s}`);
    }
  }
  for (let a = 0; a <= 10; a++) {
    for (let b = a + 1; b <= 10; b++) {
      let l1 = 0;
      for (const k of EXPR_KEYS) {
        l1 += Math.abs(STATE_PRESETS[a][k] - STATE_PRESETS[b][k]);
      }
      assert.ok(l1 > 1.2, `States ${a} and ${b} are not sufficiently distinct (L1=${l1.toFixed(3)})`);
    }
  }
});

test("BuddyFaceController blends smoothly and snaps immediately on discontinuity", () => {
  const ctrl = new BuddyFaceController(42);
  const idle = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  const happy = { state: BUDDY_STATE.HAPPY, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };

  // First frame initializes to idle
  let p = ctrl.update(1 / 60, idle, false, null, null, null, null, null);
  assert.ok(Math.abs(p.happyArc - 0.0) < 1e-5);

  // Switch to happy without discontinuity -> should blend gradually, NOT snap in one tick
  p = ctrl.update(1 / 60, happy, false, null, null, null, null, null);
  assert.ok(p.happyArc > 0.05 && p.happyArc < 0.6, `Expected blended happyArc, got ${p.happyArc}`);

  // After ~0.5s it should converge near 1.0
  for (let i = 0; i < 35; i++) {
    p = ctrl.update(1 / 60, happy, false, null, null, null, null, null);
  }
  assert.ok(p.happyArc > 0.95);

  // Discontinuity back to DAZED snaps immediately in 1 tick
  const dazed = { state: BUDDY_STATE.DAZED, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  p = ctrl.update(1 / 60, dazed, true, null, null, null, null, null);
  assert.ok(Math.abs(p.spiralMix - 1.0) < 1e-5);
  assert.ok(Math.abs(p.happyArc - 0.0) < 1e-5);
});

test("BuddyFaceController blinks on an irregular timer and suppresses blink when frozen/flinching", () => {
  const ctrl = new BuddyFaceController(999);
  const idle = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  const blinkStarts = [];
  let wasBlinking = false;
  let maxBlink = 0;
  for (let step = 0; step < 900; step++) {
    ctrl.update(1 / 60, idle, false, null, null, null, null, null);
    if (ctrl.blinkPhase > maxBlink) maxBlink = ctrl.blinkPhase;
    const blinking = ctrl.blinkPhase > 0.1;
    if (blinking && !wasBlinking) blinkStarts.push(step / 60);
    wasBlinking = blinking;
  }
  assert.ok(maxBlink > 0.9, `Expected full blink closure, got maxBlink=${maxBlink}`);
  assert.ok(blinkStarts.length >= 2, `Expected multiple blinks over 15s, got ${blinkStarts.length}`);
  if (blinkStarts.length >= 3) {
    const dt1 = blinkStarts[1] - blinkStarts[0];
    const dt2 = blinkStarts[2] - blinkStarts[1];
    assert.ok(Math.abs(dt1 - dt2) > 0.02, "Expected irregular blink intervals");
  }

  // Frozen suppresses blink completely
  const frozen = { state: BUDDY_STATE.FROZEN, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  ctrl.update(1 / 60, frozen, true, null, null, null, null, null);
  for (let step = 0; step < 400; step++) {
    ctrl.update(1 / 60, frozen, false, null, null, null, null, null);
    assert.equal(ctrl.blinkPhase, 0);
  }
});

test("Cursor gaze tracks pointer ray locally and locks when frozen", () => {
  const eyeBasis = new Float32Array([
    0.027, 0.337, 0.073, // origin
    1, 0, 0,             // right (+X)
    0, 1, 0,             // up (+Y)
    0, 0, 1,             // forward (+Z)
  ]);
  const headCentre = [0, 0.326, 0.003];
  const out = new Float32Array(2);

  // Ray pointing to viewer's right (+X) and up (+Y)
  computeEyeGazeFromRay(eyeBasis, [0, 0.34, 1.0], [0.42, 0.28, -0.86], headCentre, out);
  assert.ok(out[0] > 0.25, `Expected positive X gaze, got ${out[0]}`);
  assert.ok(out[1] > 0.15, `Expected positive Y gaze, got ${out[1]}`);

  // Ray pointing to viewer's left (-X) and down (-Y)
  computeEyeGazeFromRay(eyeBasis, [0, 0.34, 1.0], [-0.45, -0.32, -0.83], headCentre, out);
  assert.ok(out[0] < -0.25, `Expected negative X gaze, got ${out[0]}`);
  assert.ok(out[1] < -0.15, `Expected negative Y gaze, got ${out[1]}`);

  // Frozen state holds locked gaze even when ray moves to opposite side
  const ctrl = new BuddyFaceController(7);
  const idle = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  for (let i = 0; i < 20; i++) {
    ctrl.update(1 / 60, idle, false, eyeBasis, eyeBasis, [0, 0.34, 1.0], [0.42, 0.1, -0.9], headCentre);
  }
  const gazeBeforeFreeze = ctrl.gazeL[0];
  assert.ok(gazeBeforeFreeze > 0.2);

  const frozen = { state: BUDDY_STATE.FROZEN, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  ctrl.update(1 / 60, frozen, true, eyeBasis, eyeBasis, [0, 0.34, 1.0], [-0.5, -0.3, -0.8], headCentre);
  assert.ok(Math.abs(ctrl.gazeL[0] - gazeBeforeFreeze) < 1e-4);
});

test("Continuous signals (tear_progress, core_speed, flags, impact/tear/heal events) layer onto face", () => {
  const ctrl = new BuddyFaceController(11);
  const baseRec = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  const pCalm = { ...ctrl.update(1 / 60, baseRec, true, null, null, null, null, null) };

  // High tear_progress adds worry/strain/grit/shiver
  const strainedRec = { state: BUDDY_STATE.IDLE, flags: BODY_FLAG.GRABBED | BODY_FLAG.POSE_ACTIVE, tear_progress: 0.92, core_speed: 0 };
  const pStrain = { ...ctrl.update(1 / 60, strainedRec, true, null, null, null, null, null) };
  assert.ok(pStrain.mouthGrit > pCalm.mouthGrit + 0.4);
  assert.ok(pStrain.mouthWave > pCalm.mouthWave + 0.3);
  assert.ok(pStrain.shiverAmp > pCalm.shiverAmp + 0.3);
  assert.ok(pStrain.browFurrow < pCalm.browFurrow - 0.3);

  // Impact event triggers brief flinch pulse that decays over time
  ctrl.update(1 / 60, baseRec, true, null, null, null, null, null);
  ctrl.handleEvent({ type: EVENT_TYPE.IMPACT, body: 0, magnitude: 1.8, param: 3.5 });
  assert.ok(ctrl.impactPulse > 0.7);
  const pHit = { ...ctrl.update(1 / 60, baseRec, false, null, null, null, null, null) };
  assert.ok(pHit.upperLid > pCalm.upperLid + 0.15);
  for (let i = 0; i < 60; i++) {
    ctrl.update(1 / 60, baseRec, false, null, null, null, null, null);
  }
  assert.ok(ctrl.impactPulse < 0.05, "Expected impactPulse to decay smoothly");

  // Heal event triggers brief joy pulse
  ctrl.handleEvent({ type: EVENT_TYPE.HEAL, body: 0 });
  assert.equal(ctrl.healPulse, 1.0);
  const pHeal = { ...ctrl.update(0.05, baseRec, false, null, null, null, null, null) };
  assert.ok(pHeal.happyArc > 0.25);
});

test("TENSE shows on his face: eyes shut tight, a small shut mouth, puffed cheeks, and it goes with the release", () => {
  const ctrl = new BuddyFaceController(11);
  // In flight his face has the wide eyes and the open mouth of speed
  const flying = { state: BUDDY_STATE.AIRBORNE, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 9 };
  let p = null;
  for (let i = 0; i < 60; i++) p = ctrl.update(1 / 60, flying, false, null, null, null, null, null);
  const before = { ...p };
  assert.ok(before.squintX < 0.05 && ctrl.tense === 0);
  // The press: the look is there in a tenth of a second
  ctrl.setTense(1);
  for (let i = 0; i < 9; i++) p = ctrl.update(1 / 60, flying, false, null, null, null, null, null);
  assert.ok(ctrl.tense > 0.9, String(ctrl.tense));
  for (let i = 0; i < 30; i++) p = ctrl.update(1 / 60, flying, false, null, null, null, null, null);
  assert.ok(p.squintX > 0.9, "eyes shut tight");
  assert.ok(p.mouthOpen < 0.05 && p.mouthWidth < 0.52, "a small shut mouth");
  assert.ok(p.cheekBlush > 0.9, "red cheeks");
  assert.ok(p.browHeight < -0.4 && p.browFurrow > 0.7, "low, hard brows");
  assert.ok(p.mouthOpen < before.mouthOpen - 0.1 && p.browHeight < before.browHeight - 0.3, "not the face of the flight");
  assert.equal(ctrl.blinkPhase, 0);
  // A half TENSE is a half look, with no jump
  assert.ok(TENSE_FACE.cheekPuff > 0.3);
  // The release: the face of the flight comes back
  ctrl.setTense(0);
  for (let i = 0; i < 60; i++) p = ctrl.update(1 / 60, flying, false, null, null, null, null, null);
  assert.equal(ctrl.tense, 0);
  for (const k of ["squintX", "mouthOpen", "mouthWidth", "browHeight", "browFurrow", "cheekBlush"]) assert.ok(Math.abs(p[k] - before[k]) < 0.02, k);
  // No TENSE: each value is the value of before (a second controller that never heard of it)
  const plain = new BuddyFaceController(11);
  const other = new BuddyFaceController(11);
  other.setTense(0);
  for (let i = 0; i < 40; i++) {
    const x = plain.update(1 / 60, flying, false, null, null, null, null, null);
    const y = other.update(1 / 60, flying, false, null, null, null, null, null);
    for (const k of EXPR_KEYS) assert.equal(x[k], y[k], k);
  }
  // The frost wins over TENSE
  const frozen = { state: BUDDY_STATE.FROZEN, flags: BODY_FLAG.POSE_ACTIVE, tear_progress: 0, core_speed: 0 };
  const ice = new BuddyFaceController(3);
  ice.setTense(1);
  for (let i = 0; i < 40; i++) p = ice.update(1 / 60, frozen, false, null, null, null, null, null);
  assert.ok(Math.abs(p.squintX - STATE_PRESETS[BUDDY_STATE.FROZEN].squintX) < 0.02);
});

test("computeAnchorFrame preserves squash, stretch, bounded shear, outward normal, and det > 0", () => {
  const mat = new Float32Array(16);
  const basis = new Float32Array(12);
  const s = DEFAULT_ANCHOR_REST_SPACING;

  // 1. Rest anchors: head_centre at (0,0,0), eye at (0,0,0.07), right at (+s,0,0.07), up at (0,+s,0.07)
  const rest = new Float32Array([
    0, 0, 0,
    0, 0, 0.07,
    s, 0, 0.07,
    0, s, 0.07,
  ]);
  assert.equal(computeAnchorFrame(rest, 1, 2, 3, 0, 0.0025, s, mat, basis), true);
  assert.ok(Math.abs(det3FromColMajorMat4(mat) - 1.0) < 1e-4);
  assert.ok(basis[11] > 0.99, "Outward normal should point +Z");

  // 2. Heavy squash: Y compressed 0.55x, X widened 1.4x
  const squashed = new Float32Array([
    0, 0, 0,
    0, 0, 0.07,
    s * 1.4, 0, 0.07,
    0, s * 0.55, 0.07,
  ]);
  assert.equal(computeAnchorFrame(squashed, 1, 2, 3, 0, 0.0025, s, mat, basis), true);
  assert.ok(Math.abs(Math.hypot(mat[0], mat[1], mat[2]) - 1.4) < 1e-4);
  assert.ok(Math.abs(Math.hypot(mat[4], mat[5], mat[6]) - 0.55) < 1e-4);
  assert.ok(det3FromColMajorMat4(mat) > 0.4);

  // 3. Strong shear: up vector tilted 45 deg toward +X
  const sheared = new Float32Array([
    0, 0, 0,
    0, 0, 0.07,
    s, 0, 0.07,
    s * 0.9, s * 0.9, 0.07,
  ]);
  assert.equal(computeAnchorFrame(sheared, 1, 2, 3, 0, 0.0025, s, mat, basis), true);
  assert.ok(det3FromColMajorMat4(mat) > 0.5, "Sheared frame must stay non-degenerate and det > 0");
  assert.ok(mat[4] > 0.3, "Shear component along X should be preserved");

  // 4. Inverted winding (right & up crossed inward) still yields outward normal AND det > 0
  const flipped = new Float32Array([
    0, 0, 0,
    0, 0, 0.07,
    -s, 0, 0.07,
    0, s, 0.07,
  ]);
  assert.equal(computeAnchorFrame(flipped, 1, 2, 3, 0, 0.0025, s, mat, basis), true);
  assert.ok(basis[11] > 0.99, "Normal must flip outward away from head_centre");
  assert.ok(det3FromColMajorMat4(mat) > 0.5, "Flipped frame must preserve positive determinant");

  // 5. Degenerate zero-length anchors return false cleanly
  const degen = new Float32Array([0, 0, 0, 0, 0, 0.07, 0, 0, 0.07, 0, 0, 0.07]);
  assert.equal(computeAnchorFrame(degen, 1, 2, 3, 0, 0.0025, s, mat, basis), false);
});

test("SoundSynth graph, rate limiting, voice stealing, limiter curve, and WAV encoder", () => {
  // Limiter curve strictly below 0.90 with no NaN
  const curve = buildSoftLimiterCurve(0.88);
  let maxAbs = 0;
  for (let i = 0; i < curve.length; i++) {
    assert.ok(Number.isFinite(curve[i]));
    if (Math.abs(curve[i]) > maxAbs) maxAbs = Math.abs(curve[i]);
  }
  assert.ok(maxAbs <= 0.8801 && maxAbs > 0.75);

  // Party classifier
  assert.equal(classifyParty(0x10000000), "floor");
  assert.equal(classifyParty(0x10000003), "wall");
  assert.equal(classifyParty(0x20000005), "prop");
  assert.equal(classifyParty(0x30000001), "soft");
  assert.equal(classifyParty(0), "none");

  // All 4 presets exist
  for (let p = 0; p < 4; p++) {
    assert.ok(PRESET_ACOUSTICS[p]);
  }

  // Mock AudioContext test: trigger every event type across time ("More sounds" on, spaced
  // so that the budget of 6 starts a second and the STATE spacing of 0.4 s let all through)
  const ctx = createMockAudioContext(44100);
  const synth = new SoundSynth(ctx, { maxVoices: 6, volume: 0.8, muted: false, extraSounds: true });

  const events = [
    { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 1.2, param: 3.0 },
    { type: EVENT_TYPE.PROP_IMPACT, body: 0xff, a: 0x20000001, b: 0x10000002, magnitude: 0.8, param: 2.0 },
    { type: EVENT_TYPE.TEAR, body: 0, a: 1, b: 0x30000001, magnitude: 0.005, param: 1.0 },
    { type: EVENT_TYPE.SLIVER, body: 0, a: 2, b: 0, magnitude: 0.0001, param: 0 },
    { type: EVENT_TYPE.STATE, body: 0, a: BUDDY_STATE.FLINCH, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.STATE, body: 0, a: BUDDY_STATE.DAZED, b: 3, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.STATE, body: 0, a: BUDDY_STATE.GET_UP, b: 4, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.STATE, body: 0, a: BUDDY_STATE.HELD, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.STATE, body: 0, a: BUDDY_STATE.HAPPY, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.TOOL, body: 0, a: 16, b: 0, magnitude: 0.9, param: 0 },
    { type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.UNLOCK, body: 0xff, a: 15, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.ROLLBACK, body: 0, a: 1, b: 50, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.PROP_SPAWN, body: 0xff, a: 1, b: 0, magnitude: 0, param: 0 },
    { type: EVENT_TYPE.PROP_REMOVE, body: 0xff, a: 1, b: 0, magnitude: 0, param: 0 },
  ];

  let t = 0.1;
  for (let i = 0; i < events.length; i++) {
    const ok = synth.triggerEvent(events[i], i % 4, t);
    assert.equal(ok, true, `Expected event index ${i} (type ${events[i].type}) to trigger`);
    t += 0.45;
  }

  // Rate limiting blocks immediate duplicate impact at same timestamp
  const first = synth.triggerEvent(events[0], 1, 8.0);
  const blocked = synth.triggerEvent(events[0], 1, 8.005);
  assert.equal(first, true);
  assert.equal(blocked, false);
  assert.ok(synth.rateLimitedCount >= 1);

  // Voice stealing enforces hard cap (maxVoices = 6)
  synth.bypassRateLimit = true;
  for (let k = 0; k < 12; k++) {
    synth.triggerEvent(events[0], k % 4, 9.0 + k * 0.001);
  }
  assert.ok(synth.activeVoices.length <= 6);
  assert.ok(synth.voicesStolen >= 6);

  // Stretch creak responds to a high, changing tear_progress and silences at rest
  synth.updateStretch(0.85, 1.2, 10.0);
  assert.ok(synth._stretchNodes.noiseGain.gain.value > 0.05);
  synth.updateStretch(0.0, 0.0, 10.5);
  assert.equal(synth._stretchNodes.noiseGain.gain.value, 0.0);

  // WAV encoder produces valid RIFF/WAVE header and exact byte size
  const chL = new Float32Array(100);
  const chR = new Float32Array(100);
  chL[10] = 0.5;
  chR[10] = -0.5;
  const wav = encodeWav16([chL, chR], 44100);
  assert.equal(wav.byteLength, 44 + 100 * 4);
  assert.equal(String.fromCharCode(wav[0], wav[1], wav[2], wav[3]), "RIFF");
  assert.equal(String.fromCharCode(wav[8], wav[9], wav[10], wav[11]), "WAVE");

  // AudioManager works safely in headless Node (starts locked, respects mute/volume)
  const mgr = new AudioManager();
  assert.equal(mgr.unlocked, false);
  assert.equal(AUDIO_STORAGE_KEY, "squishy_studio_audio_v2");
  mgr.setVolume(0.4);
  assert.equal(mgr.volume, 0.4);
  mgr.toggleMute();
  assert.equal(mgr.muted, true);
});
