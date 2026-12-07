// The sound rules of docs/FEEL.md ("Sound"): the budget against spam, the default switches,
// the compressed loudness curve, the gates for resting contacts, and old saved settings.
import test from "node:test";
import assert from "node:assert/strict";

import {
  AUDIO_STORAGE_KEY,
  AudioManager,
  DEFAULT_VOLUME,
  LEGACY_AUDIO_STORAGE_KEY,
  MASTER_CEILING,
  MASTER_TRIM,
  MAX_SIMULTANEOUS_VOICES,
  PropContactGate,
  SOUND_BUDGET,
  SoundSynth,
  buildSoftKneeCurve,
  computeHitSizeDb,
  computeImpactLoudness,
  dbToGain,
} from "../../client/src/audio.js";
import { EVENT_TYPE } from "../../client/src/protocol.js";

/** Small stand-in for a Web Audio context: params keep their last value. */
function mockCtx(sampleRate = 48000) {
  const param = (v = 0) => ({
    value: v,
    setValueAtTime(x) { this.value = x; },
    linearRampToValueAtTime(x) { this.value = x; },
    exponentialRampToValueAtTime(x) {
      assert.ok(x > 0, `exponential ramp needs a value > 0, got ${x}`);
      this.value = x;
    },
    setTargetAtTime(x) { this.value = x; },
    cancelScheduledValues() {},
  });
  const node = (extra = {}) => ({
    connect(d) { return d; },
    disconnect() {},
    start() {},
    stop() {},
    ...extra,
  });
  return {
    sampleRate,
    currentTime: 0,
    state: "running",
    destination: {},
    createGain: () => node({ gain: param(1) }),
    createOscillator: () => node({ type: "sine", frequency: param(440) }),
    createBiquadFilter: () => node({ type: "lowpass", frequency: param(350), Q: param(1) }),
    createDynamicsCompressor: () =>
      node({ threshold: param(-24), knee: param(30), ratio: param(12), attack: param(0.003), release: param(0.25) }),
    createWaveShaper: () => node({ curve: null, oversample: "none" }),
    createBuffer: (ch, len) => {
      const data = Array.from({ length: ch }, () => new Float32Array(len));
      return { numberOfChannels: ch, length: len, getChannelData: (i) => data[i] };
    },
    createBufferSource: () => node({ buffer: null, loop: false }),
  };
}

/** Largest count of times in any window of `w` seconds. */
function worstWindow(times, w = 1.0) {
  const ts = [...times].sort((a, b) => a - b);
  let best = 0;
  let j = 0;
  for (let i = 0; i < ts.length; i++) {
    while (ts[i] - ts[j] >= w) j++;
    best = Math.max(best, i - j + 1);
  }
  return best;
}

const IMPACT = (mag, spd, b = 0x10000000) => ({
  type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b, pos: [0, 0.1, 0], vec: [0, 1, 0], magnitude: mag, param: spd,
});

test("budget: 6 or fewer one-shot starts in any second, over all families", () => {
  const synth = new SoundSynth(mockCtx(), { extraSounds: true });
  const started = [];
  // 200 sounds over 5 s from every family, big and small, kinds mixed (25 ms apart)
  const kinds = [EVENT_TYPE.IMPACT, EVENT_TYPE.PROP_IMPACT];
  for (let i = 0; i < 200; i++) {
    const t = 0.1 + i * 0.025;
    let ok;
    if (i % 5 === 4) {
      ok = synth.playMindCue("purr", t);
    } else if (i % 7 === 6) {
      ok = synth.triggerEvent({ type: EVENT_TYPE.TOOL, a: 1, magnitude: 0.6 }, 1, t);
    } else {
      ok = synth.playContact({ kind: kinds[i % 2], isProp: i % 2 === 1, sizeDb: (i % 9) - 6, speed: 2, impulse: 1 }, t);
    }
    if (ok) started.push(t);
  }
  assert.ok(started.length >= 20, `the budget must still let sounds through, got ${started.length}`);
  assert.ok(worstWindow(started) <= SOUND_BUDGET.maxStartsPerSecond, `worst second ${worstWindow(started)}`);
  assert.equal(SOUND_BUDGET.maxStartsPerSecond, 6);
  assert.ok(synth.budgetRejectedCount > 0);
});

test("budget: the same kind of sound never starts twice in 90 ms", () => {
  const synth = new SoundSynth(mockCtx());
  assert.equal(SOUND_BUDGET.sameKindGapSec, 0.09);
  assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: 0, speed: 2, impulse: 1 }, 1.0), true);
  assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: 5, speed: 6, impulse: 9 }, 1.08), false);
  // Another kind may start in the gap
  assert.equal(synth.playContact({ kind: EVENT_TYPE.PROP_IMPACT, isProp: true, sizeDb: 0, speed: 2, impulse: 1 }, 1.05), true);
  assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: 0, speed: 2, impulse: 1 }, 1.095), true);
});

test("budget: when the second fills up, only bigger hits start", () => {
  const synth = new SoundSynth(mockCtx());
  for (let i = 0; i < 3; i++) {
    assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: 0, speed: 2, impulse: 1 }, 1 + i * 0.1), true);
  }
  // A small hit after 3 starts in the same second waits; a big hit starts
  assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: -15, speed: 0.4, impulse: 0.05 }, 1.3), false);
  assert.equal(synth.playContact({ kind: EVENT_TYPE.IMPACT, sizeDb: 4, speed: 8, impulse: 9 }, 1.4), true);
});

test("voices: 6 or fewer sound at once, also when the budget is bypassed", () => {
  assert.equal(MAX_SIMULTANEOUS_VOICES, 6);
  const synth = new SoundSynth(mockCtx(), { bypassRateLimit: true, extraSounds: true });
  for (let k = 0; k < 24; k++) {
    synth.triggerEvent(IMPACT(3, 7), k % 4, 2 + k * 0.001);
    synth.triggerEvent({ type: EVENT_TYPE.TEAR, magnitude: 0.006 }, 1, 2 + k * 0.001);
    assert.ok(synth.activeVoices.length <= 6, `${synth.activeVoices.length} voices`);
  }
  assert.ok(synth.voicesStolen > 0);
});

test("default switches: only contact, stretch, air and reward sound until More sounds is on", () => {
  const off = new SoundSynth(mockCtx());
  assert.equal(off.extraEnabled, false);
  assert.equal(off.extraBus.gain.value, 0);
  const extras = [
    { type: EVENT_TYPE.STATE, a: 3 },
    { type: EVENT_TYPE.TOOL, a: 16, magnitude: 0.9 },
    { type: EVENT_TYPE.HEAL },
    { type: EVENT_TYPE.ROLLBACK },
    { type: EVENT_TYPE.SLIVER, magnitude: 1e-4 },
    { type: EVENT_TYPE.PROP_SPAWN },
    { type: EVENT_TYPE.PROP_REMOVE },
  ];
  let t = 1;
  for (const ev of extras) {
    assert.equal(off.triggerEvent(ev, 1, t), false, `type ${ev.type} must be off by default`);
    t += 0.5;
  }
  assert.equal(off.playMindCue("gasp", t), false);
  // The four default families
  assert.equal(off.triggerEvent(IMPACT(1, 2), 1, 10), true);
  assert.equal(off.triggerEvent({ type: EVENT_TYPE.PROP_IMPACT, a: 0x20000001, b: 0x10000000, magnitude: 1, param: 2 }, 1, 10.5), true);
  assert.equal(off.triggerEvent({ type: EVENT_TYPE.TEAR, magnitude: 0.005 }, 1, 11), true);
  assert.equal(off.triggerEvent({ type: EVENT_TYPE.UNLOCK, a: 3 }, 1, 11.5), true);
  assert.equal(off.playRewardTick(0.5, 12), true);

  const on = new SoundSynth(mockCtx(), { extraSounds: true });
  t = 1;
  for (const ev of extras) {
    assert.equal(on.triggerEvent(ev, 1, t), true, `type ${ev.type} must sound with More sounds`);
    t += 0.5;
  }
  assert.equal(on.playMindCue("gasp", t), true);

  // AudioManager: More sounds is off for a new player; the switch keeps its meaning
  const am = new AudioManager();
  assert.equal(am.extraSounds, false);
  am.setExtraSounds(true);
  assert.equal(am.extraSounds, true);
  am.setExtraSounds(false);
  assert.equal(am.extraSounds, false);
});

test("loudness: a huge hit is at most twice a middle one; a small hit stays audible", () => {
  const middle = computeImpactLoudness(1.0, 1.5);
  const huge = computeImpactLoudness(47, 16.8);
  const small = computeImpactLoudness(0.03, 0.3);
  assert.ok(Math.abs(computeHitSizeDb(1.0, 1.5)) < 1e-9);
  assert.ok(huge / middle <= 2.0 + 1e-9, `huge/middle ${huge / middle}`);
  assert.ok(small / middle >= dbToGain(-20) - 1e-9 && small / middle < dbToGain(-8), `small/middle ${small / middle}`);
  // Size rises with force over the whole range
  let prev = -Infinity;
  for (const [imp, spd] of [[0.02, 0.2], [0.1, 0.5], [0.5, 1], [1, 1.5], [3, 3], [10, 6], [40, 15]]) {
    const db = computeHitSizeDb(imp, spd);
    assert.ok(db > prev, `size must rise: ${db} after ${prev}`);
    prev = db;
  }
});

test("master: 6.5 dB under the old master, a soft ceiling under -3 dBFS, mute and volume keep their meaning", () => {
  // Measured small-signal gain of the old chain at 75 %: +3.0 dB (compressor make-up gain
  // and limiter drive). New chain: volume * MASTER_TRIM plus +0.45 dB of make-up gain.
  const oldDb = 3.0;
  const newDb = 20 * Math.log10(DEFAULT_VOLUME * MASTER_TRIM) + 0.45;
  assert.ok(newDb <= oldDb - 6.0, `new master ${newDb.toFixed(2)} dB, old ${oldDb} dB`);
  const curve = buildSoftKneeCurve(0.4, MASTER_CEILING);
  let maxAbs = 0;
  for (const v of curve) maxAbs = Math.max(maxAbs, Math.abs(v));
  assert.ok(maxAbs <= MASTER_CEILING && 20 * Math.log10(MASTER_CEILING) < -3.0);
  // Exactly linear below the knee (no distortion in normal play)
  const n = curve.length;
  const at = (x) => curve[Math.round(((x + 1) / 2) * (n - 1))];
  assert.ok(Math.abs(at(0.25) - 0.25) < 1e-3 && Math.abs(at(-0.3) + 0.3) < 1e-3);

  const synth = new SoundSynth(mockCtx(), { volume: 0.6 });
  assert.ok(Math.abs(synth.masterGain.gain.value - 0.6 * MASTER_TRIM) < 1e-9);
  synth.setMaster(0.6, true);
  assert.equal(synth.masterGain.gain.value, 0);
  synth.setMaster(1.0, false);
  assert.ok(Math.abs(synth.masterGain.gain.value - MASTER_TRIM) < 1e-9);
});

test("old saved settings never make the new mix louder than its default", () => {
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  try {
    store.set(LEGACY_AUDIO_STORAGE_KEY, JSON.stringify({ volume: 1.0, muted: false }));
    let am = new AudioManager();
    assert.equal(am.volume, DEFAULT_VOLUME);
    assert.equal(am.muted, false);
    assert.equal(am.extraSounds, false);

    store.set(LEGACY_AUDIO_STORAGE_KEY, JSON.stringify({ volume: 0.3, muted: true }));
    am = new AudioManager();
    assert.equal(am.volume, 0.3);
    assert.equal(am.muted, true);

    // A new save is read back as it is (the player chose it in the new mix)
    am.setVolume(0.9);
    am.setExtraSounds(true);
    const saved = JSON.parse(store.get(AUDIO_STORAGE_KEY));
    assert.deepEqual(saved, { volume: 0.9, muted: false, extraSounds: true });
    am = new AudioManager();
    assert.equal(am.volume, 0.9);
    assert.equal(am.extraSounds, true);
  } finally {
    delete globalThis.localStorage;
  }
});

test("a resting, rolling or sliding prop makes no stream of hits", () => {
  const gate = new PropContactGate();
  const ev = (mag, spd) => ({ type: EVENT_TYPE.PROP_IMPACT, a: 0x20000001, b: 0x10000000, magnitude: mag, param: spd });
  // A real drop: one hit
  let hits = gate.ingest(ev(6, 4), 0) ? 1 : 0;
  // Then it lies on the floor for 3 s: the stand-in sends its weight every tick
  for (let i = 1; i <= 180; i++) if (gate.ingest(ev(1.22, 0.02), i / 60)) hits++;
  // It rolls and slides slowly
  for (let i = 181; i <= 300; i++) if (gate.ingest(ev(1.3, 0.5), i / 60)) hits++;
  assert.equal(hits, 1);
  // A new slam while in contact still sounds
  assert.ok(gate.ingest(ev(9, 3), 301 / 60));
});

test("a resting Boop is silent, and one tick of contacts gives one sound sized by the largest", () => {
  const am = new AudioManager();
  const ctx = mockCtx();
  am.synth = new SoundSynth(ctx);
  am.unlocked = true;
  const played = [];
  const orig = am.synth.playContact.bind(am.synth);
  am.synth.playContact = (spec, t) => {
    const ok = orig(spec, t);
    if (ok) played.push(spec);
    return ok;
  };
  // Boop rests on the floor: its weight every tick, at almost no speed
  for (let i = 0; i < 180; i++) {
    ctx.currentTime = 1 + i / 60;
    am.handleEvent(IMPACT(0.7, 0.03), { timeSec: ctx.currentTime });
    am.flushContacts();
  }
  // Same contact pair: no stream of hits after the first touch
  assert.ok(played.length <= 1, `${played.length} sounds from a resting Boop`);
  const before = played.length;

  // One tick with five contacts (parts on floor, wall and prop): one sound, sized by the largest
  const tTick = 10;
  ctx.currentTime = tTick;
  const evs = [
    { ...IMPACT(0.4, 1.0, 0x10000000), a: 0x30000011 },
    { ...IMPACT(3.0, 5.0, 0x10000003), a: 0x30000012 },
    { ...IMPACT(0.2, 0.8, 0x20000001), a: 0x30000013 },
    { ...IMPACT(1.0, 2.0, 0x10000000), a: 0x30000014 },
    { ...IMPACT(0.6, 1.2, 0x10000002), a: 0x30000015 },
  ];
  for (const e of evs) am.handleEvent(e, { timeSec: tTick });
  am.flushContacts();
  assert.equal(played.length - before, 1);
  const spec = played[played.length - 1];
  assert.ok(Math.abs(spec.sizeDb - computeHitSizeDb(3.0, 5.0)) < 1e-9, `size ${spec.sizeDb}`);
});

test("stretch creak: silent at rest and while a strain is held still; it sounds while a high strain changes", () => {
  const synth = new SoundSynth(mockCtx());
  const g = () => synth._stretchNodes.out.gain.value;
  synth.updateStretch(0.0, 0.0, 1);
  assert.equal(g(), 0);
  synth.updateStretch(1.5, 0.0, 2); // held still: no steady tone
  assert.equal(g(), 0);
  synth.updateStretch(0.3, 4.0, 3); // low strain: no creak
  assert.equal(g(), 0);
  synth.updateStretch(1.2, 3.0, 4);
  assert.ok(g() > 0.05);
});
