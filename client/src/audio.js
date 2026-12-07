/**
 * Procedural Web Audio sound for Squishy Studio.
 *
 * Restraint first (docs/FEEL.md, "Sound"): fewer, shorter, lower, softer sounds, each one
 * tied to something the player did or felt.
 *
 * - Four families sound by default:
 *   contact  one short hit for each real impact: a body of 80..400 Hz and a crisp transient
 *            of 1..3 kHz, 120 ms or shorter for small hits, a low tail only for big ones;
 *   stretch  a quiet, low creak only while a high strain changes (no tone, no squeal),
 *            and a short low rip when Boop tears;
 *   air      a quiet low whoosh when Boop flies fast;
 *   reward   one short note for an unlock, and a tick that other sessions may use.
 * - "More sounds" (off by default, one switch in Settings) adds the rest: Boop's voice
 *   (vocal tract), mind cues, state chirps, tool cues, arpeggios, slivers, prop pops, the
 *   rollback cue and the sliding/rolling contact texture of the modal synth.
 * - A budget against spam: 6 or fewer one-shot sounds start in any second over all families,
 *   the same kind never starts twice in 90 ms, the contacts of one tick give one sound sized
 *   by the largest, a body that rests, rolls slowly or slides makes no stream of hits, and
 *   6 voices or fewer sound at once.
 * - Loudness follows the force through a compressed curve (a huge hit is at most +6 dB over
 *   a middle one). The master is 6 dB under the old master, with a gentle low-pass and a soft
 *   ceiling, so no sample clips.
 *
 * Zero audio files: every sound is synthesised. The same SoundSynth graph runs in a live
 * AudioContext and in an OfflineAudioContext (tests/e2e/sound_measure.py renders recorded
 * play sessions through it).
 */

import { ContactSoundTracker } from "./contact_sound.js";
import { ModalSynth } from "./modal_synth.js";
import { EVENT_TYPE } from "./protocol.js";
import { VocalTractSynth } from "./vocal_tract.js";

/** Saved volume, mute and "More sounds" (version 2: the new, quieter mix). */
export const AUDIO_STORAGE_KEY = "squishy_studio_audio_v2";
/** Version 1 key (the old, louder mix). Read once; its volume can only go down. */
export const LEGACY_AUDIO_STORAGE_KEY = "squishy_studio_audio_v1";
/** Hard cap of one-shot voices that sound at once. */
export const MAX_SIMULTANEOUS_VOICES = 6;
/** Default position of the volume slider (75 %), as before. */
export const DEFAULT_VOLUME = 0.75;
/**
 * Fixed trim after the volume slider. The slider keeps its meaning (0..100 % of the master).
 * Measured gain of the master chain for normal signals at 75 %: old chain +3.0 dB (its
 * compressor added make-up gain and its limiter +1.9 dB), new chain -3.5 dB. So the master
 * is 6.5 dB under the old one at every slider position (tests/e2e/test_sound_budget.mjs).
 */
export const MASTER_TRIM = 0.85;

/** The budget against spam (rule 3 of docs/FEEL.md, "Sound"). */
export const SOUND_BUDGET = Object.freeze({
  /** One-shot sounds that may start in any 1 s window, over all families. */
  maxStartsPerSecond: 6,
  windowSec: 1.0,
  /** The same kind of sound never starts twice within this time. */
  sameKindGapSec: 0.09,
});

/** Sound families. Only `extra` waits for "More sounds". */
export const SOUND_FAMILY = Object.freeze({
  CONTACT: "contact",
  STRETCH: "stretch",
  AIR: "air",
  REWARD: "reward",
  EXTRA: "extra",
});

/** The family of each protocol event type. */
export const EVENT_FAMILY = Object.freeze({
  [EVENT_TYPE.IMPACT]: SOUND_FAMILY.CONTACT,
  [EVENT_TYPE.PROP_IMPACT]: SOUND_FAMILY.CONTACT,
  [EVENT_TYPE.TEAR]: SOUND_FAMILY.STRETCH,
  [EVENT_TYPE.UNLOCK]: SOUND_FAMILY.REWARD,
  [EVENT_TYPE.STATE]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.TOOL]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.HEAL]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.ROLLBACK]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.PROP_SPAWN]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.PROP_REMOVE]: SOUND_FAMILY.EXTRA,
  [EVENT_TYPE.SLIVER]: SOUND_FAMILY.EXTRA,
});

/**
 * Smallest spacing (s) between two starts of the same kind. Never under
 * SOUND_BUDGET.sameKindGapSec. Kinds are event types, plus "mind" and "reward_tick".
 */
export const EVENT_RATE_LIMITS = Object.freeze({
  [EVENT_TYPE.IMPACT]: 0.09,
  [EVENT_TYPE.PROP_IMPACT]: 0.09,
  [EVENT_TYPE.TEAR]: 0.12,
  [EVENT_TYPE.STATE]: 0.4,
  [EVENT_TYPE.TOOL]: 0.12,
  [EVENT_TYPE.HEAL]: 0.3,
  [EVENT_TYPE.ROLLBACK]: 0.3,
  [EVENT_TYPE.UNLOCK]: 0.3,
  [EVENT_TYPE.PROP_SPAWN]: 0.12,
  [EVENT_TYPE.PROP_REMOVE]: 0.12,
  [EVENT_TYPE.SLIVER]: 0.12,
  mind: 0.25,
  reward_tick: 0.12,
});

// Family levels at the mix bus (before the master trim and the volume slider).
const CONTACT_LEVEL = 0.42;
const PROP_LEVEL = 0.3;
const TEAR_LEVEL = 0.22;
const STRETCH_LEVEL = 0.24;
const AIR_LEVEL = 0.3;
const REWARD_LEVEL = 0.14;
const EXTRA_LEVEL = 0.5;
/** Modal synth strike gain (the location-dependent body under each Boop hit). */
export const MODAL_STRIKE_GAIN = 1.0;
/** Vocal tract gain (only with "More sounds"). */
export const VOCAL_GAIN = 0.2;
/**
 * Linear level of the modal synth's sliding/rolling texture (only with "More sounds"): at
 * full level it droned at about 100 Hz for most of every session (-15 LUFS). 0.15 is -16.5 dB.
 */
export const CONTACT_TEXTURE_LEVEL = 0.15;

/** Contact timbre per material preset (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough). */
export const PRESET_ACOUSTICS = Object.freeze({
  0: Object.freeze({
    name: "Jelly",
    bodyHz: 150,
    bodyEndHz: 80,
    bodyDecaySec: 0.09,
    clickHz: 1150,
    clickDecaySec: 0.011,
    wetness: 0.85,
  }),
  1: Object.freeze({
    name: "Gummy",
    bodyHz: 185,
    bodyEndHz: 92,
    bodyDecaySec: 0.075,
    clickHz: 1600,
    clickDecaySec: 0.008,
    wetness: 0.35,
  }),
  2: Object.freeze({
    name: "Rubber",
    bodyHz: 240,
    bodyEndHz: 138,
    bodyDecaySec: 0.065,
    clickHz: 2200,
    clickDecaySec: 0.006,
    wetness: 0.1,
  }),
  3: Object.freeze({
    name: "Dough",
    bodyHz: 120,
    bodyEndHz: 72,
    bodyDecaySec: 0.06,
    clickHz: 950,
    clickDecaySec: 0.012,
    wetness: 0.05,
  }),
});

/** Pitch and transient factors for the other party of a contact. */
const PARTY_TIMBRE = Object.freeze({
  floor: { pitch: 0.92, click: 0.95 },
  wall: { pitch: 1.08, click: 1.12 },
  prop: { pitch: 1.12, click: 1.2 },
  soft: { pitch: 0.88, click: 0.8 },
  none: { pitch: 1.0, click: 1.0 },
});

/** STATE event values that have a chirp (only with "More sounds"). */
const STATE_CHIRP_STATES = new Set([3, 4, 5, 6, 7, 8, 9, 10]);

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function smoothstep(e0, e1, x) {
  const u = clamp((x - e0) / (e1 - e0), 0, 1);
  return u * u * (3 - 2 * u);
}

/** @param {number} db */
export function dbToGain(db) {
  return Math.pow(10, db / 20);
}

/**
 * Size of a hit in dB relative to a middle hit (1 N*s at 1.5 m/s): the compressed
 * force-to-loudness curve. Below the middle: 12 dB per decade, down to -20 dB (a small hit
 * is quiet but can be heard). Above the middle: a soft knee to +6 dB at most, so a huge hit
 * is at most twice the amplitude of a middle one. Speed weighs more than impulse, because
 * the first contact tick of a soft body carries only part of the impulse.
 * @param {number} impulse N*s
 * @param {number} speed m/s
 */
export function computeHitSizeDb(impulse, speed) {
  const imp = Math.max(0.005, Number.isFinite(impulse) ? impulse : 0.25);
  const spd = Math.max(0.05, Number.isFinite(speed) ? speed : 1.0);
  const decades = 0.7 * Math.log10(spd / 1.5) + 0.3 * Math.log10(imp / 1.0);
  return decades < 0 ? Math.max(-20, 12 * decades) : 6 * Math.tanh(decades / 0.8);
}

/**
 * Peak gain of the contact sound for a hit (0.05 .. 1.0; a middle hit is 0.5).
 * Rises strictly with impulse and speed. Exported for unit tests.
 * @param {number} impulse N*s
 * @param {number} speed m/s
 */
export function computeImpactLoudness(impulse, speed) {
  return 0.5 * dbToGain(computeHitSizeDb(impulse, speed));
}

/**
 * Relative gain of the low tail (only big hits use it). Rises with impulse.
 * @param {number} impulse N*s
 */
export function computeImpactSubGain(impulse) {
  const imp = Math.max(0, Number.isFinite(impulse) ? impulse : 0.25);
  return 0.6 * (1 - Math.exp(-imp / 4));
}

/**
 * Relative gain of the transient (click or slap). Rises with contact speed; wetter
 * materials slap a little more.
 * @param {number} speed m/s
 * @param {number} wetness [0, 1]
 */
export function computeImpactSlapGain(speed, wetness = 0.35) {
  const spd = Math.max(0, Number.isFinite(speed) ? speed : 1.0);
  return (0.3 + 0.4 * (1 - Math.exp(-spd / 4))) * (0.85 + 0.3 * clamp(wetness, 0, 1));
}

/**
 * Pitch multiplier from body piece size (smaller pieces / props pitch higher than full-body Boop).
 * @param {number} [sizeScale=1.0] 1.0 = full Boop, < 1 = smaller piece
 */
export function computeSizePitchScale(sizeScale = 1.0) {
  const s = clamp(Number.isFinite(sizeScale) ? sizeScale : 1.0, 0.35, 1.5);
  return clamp(1.0 / Math.pow(s, 0.45), 0.78, 1.65);
}

/**
 * Smallest hit size (dB) that the budget still lets start when `n` sounds already started
 * in the last second: room stays free for big hits when the second fills up.
 * @param {number} n
 */
export function budgetSizeFloorDb(n) {
  if (n < 3) return -Infinity;
  if (n === 3) return -12;
  if (n === 4) return -6;
  return 0;
}

/**
 * Classify a protocol party code (§2.4) into floor | wall | prop | soft | none.
 * @param {number} partyCode
 */
export function classifyParty(partyCode) {
  const tag = (partyCode >>> 28) & 0xf;
  const sub = partyCode & 0x0fffffff;
  if (tag === 1) {
    // Room planes: 0 floor, 1 ceiling, 2..5 walls
    return sub === 0 || sub === 1 ? "floor" : "wall";
  }
  if (tag === 2) return "prop";
  if (tag === 3) return "soft";
  return "none";
}

/**
 * Create a smooth saturation ceiling curve for WaveShaperNode.
 * Guarantees |output| <= ceiling (default 0.88) for any finite input, preventing hard clipping.
 * @param {number} [ceiling=0.88]
 * @param {number} [samples=2049]
 */
export function buildSoftLimiterCurve(ceiling = 0.88, samples = 2049) {
  const curve = new Float32Array(samples);
  const drive = 1.25;
  for (let i = 0; i < samples; i++) {
    const x = (i * 2) / (samples - 1) - 1;
    // Smooth tanh soft ceiling scaled to never exceed `ceiling`
    curve[i] = ceiling * Math.tanh((x * drive) / ceiling);
  }
  return curve;
}

/** Output ceiling of the master (about -4 dBFS): no sample and no true peak reaches -3 dBFS. */
export const MASTER_CEILING = 0.63;

/**
 * Master safety curve for a WaveShaperNode: exactly linear up to `knee` (no distortion in
 * normal play), then a soft approach to `ceiling`. |output| <= ceiling for every input.
 * @param {number} [knee=0.4]
 * @param {number} [ceiling=MASTER_CEILING]
 * @param {number} [samples=4097]
 */
export function buildSoftKneeCurve(knee = 0.4, ceiling = MASTER_CEILING, samples = 4097) {
  const curve = new Float32Array(samples);
  const room = Math.max(1e-3, ceiling - knee);
  for (let i = 0; i < samples; i++) {
    const x = (i * 2) / (samples - 1) - 1;
    const ax = Math.abs(x);
    const y = ax <= knee ? ax : knee + room * Math.tanh((ax - knee) / room);
    curve[i] = Math.sign(x) * Math.min(ceiling, y);
  }
  return curve;
}

/**
 * WaveShaper curve that turns a sine LFO into short, peaky pulses (the stick-slip grains
 * of the stretch creak). Output 0 for most of the cycle.
 * @param {number} [samples=1025]
 */
export function buildCreakPulseCurve(samples = 1025) {
  const curve = new Float32Array(samples);
  for (let i = 0; i < samples; i++) {
    const x = (i * 2) / (samples - 1) - 1;
    const u = x > 0.8 ? (x - 0.8) / 0.2 : 0;
    curve[i] = u * u;
  }
  return curve;
}

/**
 * Deterministic PRNG (xorshift32) for reproducible noise buffers.
 */
function createSeededNoiseData(length, seed = 0x51a7beef) {
  const data = new Float32Array(length);
  let s = seed >>> 0;
  for (let i = 0; i < length; i++) {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    s = s >>> 0;
    data[i] = (s / 0x80000000) - 1.0;
  }
  return data;
}

/**
 * Prop contacts (PROP_IMPACT) have no contact tracker of their own: this gate lets a hit
 * through on a fresh touch with a real closing speed, or on a sharp new slam during a
 * contact, and keeps a prop that rests, rolls or slides silent (the stand-in physics sends
 * one PROP_IMPACT per tick for a bowling ball that lies on the floor).
 */
export class PropContactGate {
  constructor() {
    /** @type {Map<string, { lastTime: number, lpImpulse: number }>} */
    this._pairs = new Map();
    this.stats = { hits: 0, suppressed: 0 };
  }

  reset() {
    this._pairs.clear();
  }

  /**
   * @param {any} ev PROP_IMPACT event record
   * @param {number} t seconds
   * @returns {{ impulse: number, speed: number } | null} the hit, or null
   */
  ingest(ev, t) {
    const key = `${ev.a >>> 0}:${ev.b >>> 0}`;
    const imp = Math.max(0, Number(ev.magnitude) || 0);
    const spd = Math.max(0, Number(ev.param) || 0);
    let p = this._pairs.get(key);
    const fresh = !p || t - p.lastTime > 0.085 || t < p.lastTime;
    let hit;
    if (fresh) {
      hit = spd >= 0.3;
    } else {
      hit = spd >= 0.65 && imp > Math.max(2.5 * p.lpImpulse, p.lpImpulse + 0.5);
    }
    if (!p) {
      p = { lastTime: t, lpImpulse: imp };
      this._pairs.set(key, p);
    }
    p.lpImpulse = fresh ? imp : p.lpImpulse + 0.3 * (imp - p.lpImpulse);
    p.lastTime = t;
    if (this._pairs.size > 64) {
      for (const [k, v] of this._pairs) {
        if (t - v.lastTime > 2.0) this._pairs.delete(k);
      }
    }
    if (hit) {
      this.stats.hits++;
      return { impulse: imp, speed: spd };
    }
    this.stats.suppressed++;
    return null;
  }
}

/**
 * Core Web Audio synthesiser that operates identically on AudioContext and OfflineAudioContext.
 */
export class SoundSynth {
  /**
   * @param {BaseAudioContext} ctx
   * @param {{ maxVoices?: number, volume?: number, muted?: boolean, bypassRateLimit?: boolean, extraSounds?: boolean }} [opts]
   */
  constructor(ctx, opts = {}) {
    this.ctx = ctx;
    this.maxVoices = Math.max(1, opts.maxVoices ?? MAX_SIMULTANEOUS_VOICES);
    this.volume = clamp(opts.volume ?? DEFAULT_VOLUME, 0, 1);
    this.muted = Boolean(opts.muted);
    this.bypassRateLimit = Boolean(opts.bypassRateLimit);
    this.extraEnabled = Boolean(opts.extraSounds);

    // Telemetry counters
    this.voicesStarted = 0;
    this.voicesStolen = 0;
    this.rateLimitedCount = 0;
    this.budgetRejectedCount = 0;
    this.familyBlockedCount = 0;

    /** @type {Array<{ id: number, startTime: number, endTime: number, priority: number, stop: (t: number) => void }>} */
    this.activeVoices = [];
    this._nextVoiceId = 1;
    /** @type {Map<number | string, number>} */
    this._lastEventTime = new Map();
    /** @type {number[]} start times of one-shot sounds in the last budget window */
    this._budgetStarts = [];
    /** @type {Array<{t: number, kind: string}>} the last one-shot starts (a check counts them per second) */
    this.startLog = [];

    // Master chain: family buses -> mixBus -> gentle low-pass -> compressor (catches
    //   stacked hits only) -> masterGain (volume * MASTER_TRIM) -> linear soft-knee ceiling
    //   (MASTER_CEILING) -> destination
    this.mixBus = ctx.createGain();
    this.mixBus.gain.value = 1.0;

    this.toneLowpass = ctx.createBiquadFilter();
    this.toneLowpass.type = "lowpass";
    this.toneLowpass.frequency.value = 5000;
    this.toneLowpass.Q.value = 0.5;

    this.compressor = ctx.createDynamicsCompressor();
    // A high threshold: single hits pass with their size; only stacks are caught. (The
    // node adds make-up gain from threshold and ratio: a low threshold made the old mix loud.)
    this.compressor.threshold.value = -3;
    this.compressor.knee.value = 6;
    this.compressor.ratio.value = 4;
    this.compressor.attack.value = 0.002;
    this.compressor.release.value = 0.12;

    this.masterGain = ctx.createGain();
    this.masterGain.gain.value = this.muted ? 0 : this.volume * MASTER_TRIM;

    this.limiter = ctx.createWaveShaper();
    this.limiter.curve = buildSoftKneeCurve(0.4, MASTER_CEILING);
    this.limiter.oversample = "4x";

    this.mixBus.connect(this.toneLowpass);
    this.toneLowpass.connect(this.compressor);
    this.compressor.connect(this.masterGain);
    this.masterGain.connect(this.limiter);
    this.limiter.connect(ctx.destination);

    // Family buses
    this.contactBus = ctx.createGain();
    this.stretchBus = ctx.createGain();
    this.airBus = ctx.createGain();
    this.rewardBus = ctx.createGain();
    for (const b of [this.contactBus, this.stretchBus, this.airBus, this.rewardBus]) {
      b.gain.value = 1.0;
      b.connect(this.mixBus);
    }
    // "More sounds": a softer, darker bus that is silent unless the switch is on
    this.extraBus = ctx.createGain();
    this.extraBus.gain.value = this.extraEnabled ? EXTRA_LEVEL : 0.0;
    this.extraLowpass = ctx.createBiquadFilter();
    this.extraLowpass.type = "lowpass";
    this.extraLowpass.frequency.value = 2000;
    this.extraLowpass.Q.value = 0.5;
    this.extraBus.connect(this.extraLowpass);
    this.extraLowpass.connect(this.mixBus);

    // Pre-generate deterministic 2-second noise buffer
    const sr = ctx.sampleRate || 44100;
    const noiseLen = Math.max(1024, Math.floor(sr * 2.0));
    this.noiseBuffer = ctx.createBuffer(1, noiseLen, sr);
    this.noiseBuffer.getChannelData(0).set(createSeededNoiseData(noiseLen));

    // Continuous stretch creak (silent unless a high strain changes)
    this._stretchReady = false;
    this._stretchNodes = null;
    this._initStretchVoice();

    // Continuous flight whoosh (silent below 2.5 m/s)
    this._whooshReady = false;
    this._whooshNodes = null;
    this._initWhooshVoice();
  }

  /**
   * Turn the "More sounds" family on or off.
   * @param {boolean} on
   * @param {number} [atTime]
   */
  setExtraEnabled(on, atTime) {
    this.extraEnabled = Boolean(on);
    const t = atTime ?? this.ctx.currentTime;
    try {
      this.extraBus.gain.setTargetAtTime(this.extraEnabled ? EXTRA_LEVEL : 0.0, t, 0.02);
    } catch {
      this.extraBus.gain.value = this.extraEnabled ? EXTRA_LEVEL : 0.0;
    }
  }

  _initWhooshVoice() {
    const ctx = this.ctx;
    try {
      const noiseSrc = ctx.createBufferSource();
      noiseSrc.buffer = this.noiseBuffer;
      noiseSrc.loop = true;

      const filter = ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.frequency.value = 300;
      filter.Q.value = 0.5;

      const gain = ctx.createGain();
      gain.gain.value = 0.0;

      noiseSrc.connect(filter);
      filter.connect(gain);
      gain.connect(this.airBus);

      noiseSrc.start(0, 0.31);
      this._whooshNodes = { noiseSrc, filter, gain, out: gain };
      this._whooshReady = true;
    } catch {
      this._whooshReady = false;
    }
  }

  /**
   * Drive the flight whoosh from body speed (m/s). Silent below 2.5 m/s, low and quiet above.
   * @param {number} speed m/s
   * @param {number} [feelIntensity=1.0]
   * @param {number} [atTime]
   */
  updateWhoosh(speed, feelIntensity = 1.0, atTime) {
    if (!this._whooshReady || !this._whooshNodes) return;
    const t = atTime ?? this.ctx.currentTime;
    const spd = Math.max(0, Number.isFinite(speed) ? speed : 0);
    const fInt = clamp(Number.isFinite(feelIntensity) ? feelIntensity : 1.0, 0, 1.5);
    const n = this._whooshNodes;
    if (spd < 2.5 || fInt <= 0.01) {
      n.gain.gain.setTargetAtTime(0.0, t, 0.05);
      return;
    }
    const u = clamp((spd - 2.5) / 7.5, 0, 1.0);
    n.filter.frequency.setTargetAtTime(280 + 520 * u, t, 0.04);
    n.gain.gain.setTargetAtTime(Math.pow(u, 1.5) * AIR_LEVEL * Math.min(1.2, fInt), t, 0.04);
  }

  /**
   * Schedule a deterministic whoosh point for OfflineAudioContext testing.
   * @param {number} speed
   * @param {number} atTime
   */
  scheduleWhooshPoint(speed, atTime) {
    if (!this._whooshReady || !this._whooshNodes) return;
    const spd = Math.max(0, Number.isFinite(speed) ? speed : 0);
    const n = this._whooshNodes;
    if (spd < 2.5) {
      n.gain.gain.linearRampToValueAtTime(0.0, atTime);
      return;
    }
    const u = clamp((spd - 2.5) / 7.5, 0, 1.0);
    n.filter.frequency.linearRampToValueAtTime(280 + 520 * u, atTime);
    n.gain.gain.linearRampToValueAtTime(Math.pow(u, 1.5) * AIR_LEVEL, atTime);
  }

  _initStretchVoice() {
    const ctx = this.ctx;
    try {
      // Low band of noise, cut into short stick-slip grains: a creak with no tone in it
      const noiseSrc = ctx.createBufferSource();
      noiseSrc.buffer = this.noiseBuffer;
      noiseSrc.loop = true;

      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.value = 220;
      bp.Q.value = 0.9;

      const lp = ctx.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 650;
      lp.Q.value = 0.5;

      // Make-up gain: a narrow low band of white noise is about -25 dB under full scale
      const makeup = ctx.createGain();
      makeup.gain.value = 6.0;

      const grain = ctx.createGain();
      grain.gain.value = 0.0;

      const out = ctx.createGain();
      out.gain.value = 0.0;

      // Grain clock: a sine LFO shaped into short pulses, its rate wobbled by a slow LFO
      const lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 8;
      const shaper = ctx.createWaveShaper();
      shaper.curve = buildCreakPulseCurve();
      const jitter = ctx.createOscillator();
      jitter.type = "sine";
      jitter.frequency.value = 2.3;
      const jitterDepth = ctx.createGain();
      jitterDepth.gain.value = 2.5;

      jitter.connect(jitterDepth);
      jitterDepth.connect(lfo.frequency);
      lfo.connect(shaper);
      shaper.connect(grain.gain);

      noiseSrc.connect(bp);
      bp.connect(lp);
      lp.connect(makeup);
      makeup.connect(grain);
      grain.connect(out);
      out.connect(this.stretchBus);

      noiseSrc.start(0, 0.77);
      lfo.start(0);
      jitter.start(0);

      this._stretchNodes = { noiseSrc, bp, lp, makeup, grain, out, lfo, shaper, jitter, jitterDepth, noiseGain: out };
      this._stretchReady = true;
    } catch {
      this._stretchReady = false;
    }
  }

  /**
   * Update master volume (0..1) and mute immediately. The slider keeps its meaning; the
   * fixed MASTER_TRIM keeps every position 6 dB under the old mix.
   * @param {number} volume
   * @param {boolean} muted
   * @param {number} [atTime]
   */
  setMaster(volume, muted, atTime) {
    this.volume = clamp(Number.isFinite(volume) ? volume : DEFAULT_VOLUME, 0, 1);
    this.muted = Boolean(muted);
    const t = atTime ?? this.ctx.currentTime;
    const target = this.muted ? 0 : this.volume * MASTER_TRIM;
    try {
      this.masterGain.gain.setTargetAtTime(target, t, 0.015);
    } catch {
      this.masterGain.gain.setValueAtTime(target, t);
    }
  }

  /**
   * Creak activity (0..1) from strain and its rate: only a high strain that changes creaks.
   * A strain that is held still is silent: no steady tone.
   * @param {number} strain tear_progress (smoothed), 0..1+
   * @param {number} strainRate its rate of change (1/s, smoothed)
   * @param {number} [work=1] 1 while the player pulls (grabbed), lower when Boop moves alone
   */
  static stretchActivity(strain, strainRate, work = 1) {
    const gate = smoothstep(0.6, 1.1, Number.isFinite(strain) ? strain : 0);
    const motion = clamp((Math.abs(Number.isFinite(strainRate) ? strainRate : 0) - 0.6) / 3.0, 0, 1);
    return { gate, motion, activity: gate * motion * clamp(Number.isFinite(work) ? work : 1, 0, 1) };
  }

  /**
   * Drive the stretch creak from tear_progress and its rate of change (1/s).
   * @param {number} tearProgress
   * @param {number} tearRate
   * @param {number} [atTime]
   * @param {number} [work=1]
   * @param {number} [level=1] a mode's level of the creak (the Range: 0 outside the flight)
   */
  updateStretch(tearProgress, tearRate, atTime, work = 1, level = 1) {
    if (!this._stretchReady || !this._stretchNodes) return;
    const t = atTime ?? this.ctx.currentTime;
    const n = this._stretchNodes;
    const s = SoundSynth.stretchActivity(tearProgress, tearRate, work);
    const lv = clamp(Number.isFinite(level) ? level : 1, 0, 1);
    if (s.activity < 0.02 || lv <= 0.01) {
      n.out.gain.setTargetAtTime(0.0, t, 0.06);
      return;
    }
    n.lfo.frequency.setTargetAtTime(6 + 10 * s.motion, t, 0.05);
    n.bp.frequency.setTargetAtTime(190 + 110 * s.gate, t, 0.05);
    n.out.gain.setTargetAtTime(STRETCH_LEVEL * Math.sqrt(s.activity) * lv, t, 0.05);
  }

  /**
   * Schedule stretch creak points explicitly (for OfflineAudioContext deterministic ramps).
   * @param {number} tearProgress
   * @param {number} tearRate
   * @param {number} atTime
   */
  scheduleStretchPoint(tearProgress, tearRate, atTime) {
    if (!this._stretchReady || !this._stretchNodes) return;
    const n = this._stretchNodes;
    const s = SoundSynth.stretchActivity(tearProgress, tearRate, 1);
    if (s.activity < 0.02) {
      n.out.gain.linearRampToValueAtTime(0.0, atTime);
      return;
    }
    n.lfo.frequency.linearRampToValueAtTime(6 + 10 * s.motion, atTime);
    n.bp.frequency.linearRampToValueAtTime(190 + 110 * s.gate, atTime);
    n.out.gain.linearRampToValueAtTime(STRETCH_LEVEL * Math.sqrt(s.activity), atTime);
  }

  /**
   * Allocate a voice slot, pruning finished voices and stealing lowest-priority oldest if at cap.
   * @param {number} startTime
   * @param {number} durationSec
   * @param {number} priority Higher priority voices are stolen last (1..10)
   * @param {(t: number) => void} stopFn
   */
  _registerVoice(startTime, durationSec, priority, stopFn) {
    // Prune expired voices
    for (let i = this.activeVoices.length - 1; i >= 0; i--) {
      if (this.activeVoices[i].endTime <= startTime) {
        this.activeVoices.splice(i, 1);
      }
    }
    // Steal lowest-priority oldest voice if at hard cap
    while (this.activeVoices.length >= this.maxVoices) {
      let victimIdx = 0;
      for (let i = 1; i < this.activeVoices.length; i++) {
        const cur = this.activeVoices[i];
        const best = this.activeVoices[victimIdx];
        if (cur.priority < best.priority || (cur.priority === best.priority && cur.startTime < best.startTime)) {
          victimIdx = i;
        }
      }
      const victim = this.activeVoices.splice(victimIdx, 1)[0];
      try {
        victim.stop(startTime);
      } catch {
        // already stopped
      }
      this.voicesStolen++;
    }

    this.activeVoices.push({
      id: this._nextVoiceId++,
      startTime,
      endTime: startTime + durationSec,
      priority,
      stop: stopFn,
    });
    this.voicesStarted++;
  }

  /**
   * The one gate of every one-shot sound: family switch, same-kind spacing, and the
   * budget of starts per second (sized: when the second fills up, only bigger hits start).
   * @param {number | string} kind event type, or "mind" / "reward_tick"
   * @param {string} family SOUND_FAMILY value
   * @param {number} t start time (s)
   * @param {number} [sizeDb=0] hit size relative to a middle hit
   * @returns {boolean} true when the sound may start (and is counted)
   */
  _admit(kind, family, t, sizeDb = 0) {
    if (family === SOUND_FAMILY.EXTRA && !this.extraEnabled) {
      this.familyBlockedCount++;
      return false;
    }
    if (this.bypassRateLimit) return true;
    const gap = Math.max(SOUND_BUDGET.sameKindGapSec, EVENT_RATE_LIMITS[kind] ?? 0);
    const prev = this._lastEventTime.get(kind);
    if (prev !== undefined && t - prev < gap && t >= prev) {
      this.rateLimitedCount++;
      return false;
    }
    const w0 = t - SOUND_BUDGET.windowSec;
    let k = 0;
    while (k < this._budgetStarts.length && this._budgetStarts[k] <= w0) k++;
    if (k > 0) this._budgetStarts.splice(0, k);
    const n = this._budgetStarts.length;
    if (n >= SOUND_BUDGET.maxStartsPerSecond || sizeDb < budgetSizeFloorDb(n)) {
      this.budgetRejectedCount++;
      return false;
    }
    this._budgetStarts.push(t);
    this._lastEventTime.set(kind, t);
    this._logStart(kind, t);
    return true;
  }

  _logStart(kind, t) {
    this.startLog.push({ t, kind: String(kind) });
    if (this.startLog.length > 2000) this.startLog.splice(0, 500);
  }

  /**
   * A one-shot that another module plays itself (the Range's own sounds, client/src/range_sound.js):
   * it always starts, and it takes a slot of the budget, so the contact sounds of that second
   * give way to it.
   * @param {string} kind
   * @param {number} t start time (s)
   */
  claimStart(kind, t) {
    const w0 = t - SOUND_BUDGET.windowSec;
    let k = 0;
    while (k < this._budgetStarts.length && this._budgetStarts[k] <= w0) k++;
    if (k > 0) this._budgetStarts.splice(0, k);
    this._budgetStarts.push(t);
    this._logStart(kind, t);
  }

  /** Kept for callers of the old name: same-kind spacing only (no budget slot taken). */
  _checkRateLimit(eventType, t) {
    if (this.bypassRateLimit) return true;
    const gap = Math.max(SOUND_BUDGET.sameKindGapSec, EVENT_RATE_LIMITS[eventType] ?? 0);
    const prev = this._lastEventTime.get(eventType);
    if (prev !== undefined && t - prev < gap && t >= prev) {
      this.rateLimitedCount++;
      return false;
    }
    return true;
  }

  /**
   * One contact sound for a hit. `spec.sizeDb` comes from computeHitSizeDb().
   * @param {{ kind?: number, isProp?: boolean, sizeDb: number, impulse?: number, speed?: number,
   *   party?: string, presetId?: number, sizeScale?: number }} spec
   * @param {number} [atTime]
   * @returns {boolean} true if a sound started
   */
  playContact(spec, atTime) {
    if (!spec) return false;
    const t = Math.max(this.ctx.currentTime, atTime ?? this.ctx.currentTime);
    const kind = spec.kind ?? (spec.isProp ? EVENT_TYPE.PROP_IMPACT : EVENT_TYPE.IMPACT);
    const sizeDb = Number.isFinite(spec.sizeDb) ? spec.sizeDb : 0;
    if (!this._admit(kind, SOUND_FAMILY.CONTACT, t, sizeDb)) return false;
    return spec.isProp ? this._playPropImpact(spec, t) : this._playImpact(spec, t);
  }

  /**
   * Synthesise any protocol event record (§2.4).
   * @param {any} ev Protocol EventRecord
   * @param {number} [presetId=1] Active material preset of the body
   * @param {number} [atTime] Optional explicit AudioContext time (used by OfflineAudioContext)
   * @param {number} [sizeScale=1.0] Relative size of impacting piece (1.0 = full Boop, <1 = smaller piece)
   * @returns {boolean} true if a voice was triggered
   */
  triggerEvent(ev, presetId = 1, atTime, sizeScale = 1.0) {
    if (!ev) return false;
    const t = Math.max(this.ctx.currentTime, atTime ?? this.ctx.currentTime);

    switch (ev.type) {
      case EVENT_TYPE.IMPACT:
      case EVENT_TYPE.PROP_IMPACT: {
        const isProp = ev.type === EVENT_TYPE.PROP_IMPACT;
        const impulse = Math.max(0.005, Number(ev.magnitude) || 0.25);
        const speed = Math.max(0.05, Number(ev.param) || 1.0);
        return this.playContact(
          {
            kind: ev.type,
            isProp,
            sizeDb: computeHitSizeDb(impulse, speed) - (isProp ? 2 : 0),
            impulse,
            speed,
            party: classifyParty(ev.b ?? 0),
            presetId,
            sizeScale,
          },
          t
        );
      }
      case EVENT_TYPE.TEAR: {
        const area = Math.max(0.0005, Number(ev.magnitude) || 0.004);
        const sizeDb = 6 * clamp((Math.sqrt(area) - 0.05) / 0.1, -1, 1);
        if (!this._admit(EVENT_TYPE.TEAR, SOUND_FAMILY.STRETCH, t, sizeDb)) return false;
        return this._playTear(ev, presetId, t);
      }
      case EVENT_TYPE.UNLOCK:
        if (!this._admit(EVENT_TYPE.UNLOCK, SOUND_FAMILY.REWARD, t, 3)) return false;
        return this._playUnlock(t);
      case EVENT_TYPE.SLIVER:
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, -6)) return false;
        return this._playSliver(ev, presetId, t);
      case EVENT_TYPE.STATE:
        if (!STATE_CHIRP_STATES.has(ev.a)) return false;
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, -3)) return false;
        return this._playStateChirp(ev.a, t);
      case EVENT_TYPE.TOOL:
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, 0)) return false;
        return this._playToolCue(ev.a, ev.magnitude, t);
      case EVENT_TYPE.HEAL:
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, 0)) return false;
        return this._playHeal(t);
      case EVENT_TYPE.ROLLBACK:
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, 0)) return false;
        return this._playRollback(t);
      case EVENT_TYPE.PROP_SPAWN:
      case EVENT_TYPE.PROP_REMOVE:
        if (!this._admit(ev.type, SOUND_FAMILY.EXTRA, t, -6)) return false;
        return this._playPropPop(ev.type === EVENT_TYPE.PROP_SPAWN, t);
      default:
        return false;
    }
  }

  /**
   * A Boop hit: a crisp, short transient (band-limited noise, 1..3 kHz) over a short body
   * thump (a sine that drops from about 150..400 Hz to 70..140 Hz). Small hits end within
   * 120 ms; only big hits add a low tail.
   */
  _playImpact(spec, t) {
    const ctx = this.ctx;
    const bus = this.contactBus;
    const prof = PRESET_ACOUSTICS[spec.presetId] || PRESET_ACOUSTICS[1];
    const party = PARTY_TIMBRE[spec.party] || PARTY_TIMBRE.none;
    const sizeDb = Number.isFinite(spec.sizeDb) ? spec.sizeDb : 0;
    const amp = CONTACT_LEVEL * dbToGain(sizeDb);
    const big = clamp((sizeDb - 1) / 4, 0, 1);
    const speed = Math.max(0.05, Number(spec.speed) || 1.0);
    const spdN = clamp(speed / 6, 0, 1);
    const sizePitch = computeSizePitchScale(spec.sizeScale ?? 1.0);

    // 1. Body thump
    const bodyDur = clamp(prof.bodyDecaySec * (1 + 0.5 * big), 0.05, 0.11);
    const f0 = clamp(prof.bodyHz * party.pitch * sizePitch * (1 - 0.18 * big), 70, 400);
    const f1 = clamp(prof.bodyEndHz * party.pitch * sizePitch * (1 - 0.12 * big), 60, 300);
    const body = ctx.createOscillator();
    body.type = "sine";
    body.frequency.setValueAtTime(f0, t);
    body.frequency.exponentialRampToValueAtTime(f1, t + bodyDur * 0.6);
    const bodyGain = ctx.createGain();
    bodyGain.gain.setValueAtTime(0.0001, t);
    bodyGain.gain.linearRampToValueAtTime(amp * 0.9, t + 0.0015);
    bodyGain.gain.exponentialRampToValueAtTime(0.0001, t + bodyDur);
    body.connect(bodyGain);
    bodyGain.connect(bus);

    // 2. Transient: a click (dry materials) or a slap (wet ones), band-limited to 1..3 kHz
    const clickHz = clamp(prof.clickHz * party.click * (0.9 + 0.25 * spdN), 900, 2400);
    const clickDur = clamp(prof.clickDecaySec * 6, 0.03, 0.075);
    const noise = ctx.createBufferSource();
    noise.buffer = this.noiseBuffer;
    const hp = ctx.createBiquadFilter();
    hp.type = "highpass";
    hp.frequency.value = clickHz * 0.55;
    hp.Q.value = 0.7;
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = Math.min(2800, clickHz * 1.35);
    lp.Q.value = 0.7;
    const clickGain = ctx.createGain();
    const clickAmp = amp * computeImpactSlapGain(speed, prof.wetness) * 0.9;
    clickGain.gain.setValueAtTime(0.0001, t);
    clickGain.gain.linearRampToValueAtTime(clickAmp, t + 0.0006);
    clickGain.gain.exponentialRampToValueAtTime(0.0001, t + clickDur);
    noise.connect(hp);
    hp.connect(lp);
    lp.connect(clickGain);
    clickGain.connect(bus);

    // 3. Low tail, big hits only
    let tail = null;
    let tailGain = null;
    let tailDur = 0;
    if (big > 0.01) {
      tailDur = 0.12 + 0.18 * big;
      tail = ctx.createOscillator();
      tail.type = "sine";
      tail.frequency.setValueAtTime(clamp(68 * party.pitch, 50, 80), t);
      tail.frequency.exponentialRampToValueAtTime(44, t + tailDur);
      tailGain = ctx.createGain();
      tailGain.gain.setValueAtTime(0.0001, t);
      tailGain.gain.linearRampToValueAtTime(amp * big * (0.4 + computeImpactSubGain(spec.impulse ?? 2)), t + 0.004);
      tailGain.gain.exponentialRampToValueAtTime(0.0001, t + tailDur);
      tail.connect(tailGain);
      tailGain.connect(bus);
    }

    body.start(t);
    noise.start(t, (t * 0.37) % 1.2);
    body.stop(t + bodyDur + 0.01);
    noise.stop(t + clickDur + 0.01);
    if (tail) {
      tail.start(t);
      tail.stop(t + tailDur + 0.01);
    }

    const dur = Math.max(bodyDur, clickDur, tailDur);
    this._registerVoice(t, dur + 0.01, 5, (stopAt) => {
      for (const g of [bodyGain, clickGain, tailGain]) {
        if (!g) continue;
        g.gain.cancelScheduledValues(stopAt);
        g.gain.setTargetAtTime(0.0001, stopAt, 0.004);
      }
      try {
        body.stop(stopAt + 0.02);
        noise.stop(stopAt + 0.02);
        if (tail) tail.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  /**
   * A prop hit (ball, crate, bowling ball, bat on the floor or a wall): a short rigid knock.
   * Heavier props knock lower. Every partial stays under 1.1 kHz; the click is 1..2.6 kHz.
   */
  _playPropImpact(spec, t) {
    const ctx = this.ctx;
    const bus = this.contactBus;
    const sizeDb = Number.isFinite(spec.sizeDb) ? spec.sizeDb : 0;
    const amp = PROP_LEVEL * dbToGain(sizeDb);
    const big = clamp((sizeDb - 1) / 4, 0, 1);
    const speed = Math.max(0.3, Number(spec.speed) || 1.0);
    const massEst = clamp((Number(spec.impulse) || 0.5) / speed, 0.3, 10);
    const party = spec.party === "wall" ? 1.05 : spec.party === "floor" ? 0.95 : 1.0;
    const base = clamp((430 / Math.pow(massEst, 0.25)) * party, 150, 430);
    const dur = 0.07 + 0.08 * big;

    const vGain = ctx.createGain();
    vGain.gain.setValueAtTime(0.0001, t);
    vGain.gain.linearRampToValueAtTime(amp * 0.8, t + 0.0015);
    vGain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    vGain.connect(bus);

    const osc1 = ctx.createOscillator();
    osc1.type = "triangle";
    osc1.frequency.setValueAtTime(base, t);
    osc1.frequency.exponentialRampToValueAtTime(base * 0.8, t + dur);
    const lp1 = ctx.createBiquadFilter();
    lp1.type = "lowpass";
    lp1.frequency.value = 1100;
    lp1.Q.value = 0.5;

    const osc2 = ctx.createOscillator();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(base * 2.32, t);
    const o2Gain = ctx.createGain();
    o2Gain.gain.setValueAtTime(0.25, t);
    o2Gain.gain.exponentialRampToValueAtTime(0.001, t + 0.035);

    const click = ctx.createBufferSource();
    click.buffer = this.noiseBuffer;
    const cHp = ctx.createBiquadFilter();
    cHp.type = "highpass";
    cHp.frequency.value = 1000;
    cHp.Q.value = 0.7;
    const cLp = ctx.createBiquadFilter();
    cLp.type = "lowpass";
    cLp.frequency.value = 2600;
    cLp.Q.value = 0.7;
    const cGain = ctx.createGain();
    cGain.gain.setValueAtTime(0.0001, t);
    cGain.gain.linearRampToValueAtTime(amp * 0.45, t + 0.0005);
    cGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.03);

    osc1.connect(lp1);
    lp1.connect(vGain);
    osc2.connect(o2Gain);
    o2Gain.connect(vGain);
    click.connect(cHp);
    cHp.connect(cLp);
    cLp.connect(cGain);
    cGain.connect(bus);

    osc1.start(t);
    osc2.start(t);
    click.start(t, (t * 0.53) % 1.2);
    osc1.stop(t + dur + 0.01);
    osc2.stop(t + dur + 0.01);
    click.stop(t + 0.04);

    this._registerVoice(t, dur + 0.01, 4, (stopAt) => {
      vGain.gain.cancelScheduledValues(stopAt);
      vGain.gain.setTargetAtTime(0.0001, stopAt, 0.004);
      try {
        osc1.stop(stopAt + 0.015);
        osc2.stop(stopAt + 0.015);
        click.stop(stopAt + 0.015);
      } catch {
        // ignore
      }
    });
    return true;
  }

  /** A tear: a short, low, crackly rip and a low pop as the seam lets go. */
  _playTear(ev, presetId, t) {
    const ctx = this.ctx;
    const area = Math.max(0.0005, Number(ev.magnitude) || 0.004);
    const scale = clamp(0.45 + Math.sqrt(area) * 8.5, 0.45, 1.0);
    const dur = 0.12 + scale * 0.08;

    const noise = ctx.createBufferSource();
    noise.buffer = this.noiseBuffer;
    const lp = ctx.createBiquadFilter();
    lp.type = "lowpass";
    lp.frequency.value = presetId === 2 ? 1300 : 1100;
    lp.Q.value = 0.5;
    const bp = ctx.createBiquadFilter();
    bp.type = "bandpass";
    bp.frequency.setValueAtTime(presetId === 0 ? 380 : 460, t);
    bp.frequency.exponentialRampToValueAtTime(300, t + dur);
    bp.Q.value = 0.8;

    const ripGain = ctx.createGain();
    ripGain.gain.setValueAtTime(0.0001, t);
    ripGain.gain.linearRampToValueAtTime(TEAR_LEVEL * scale, t + 0.006);
    ripGain.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    // Crackle: a square LFO on the rip gain (stick-slip of the seam)
    const modOsc = ctx.createOscillator();
    modOsc.type = "square";
    modOsc.frequency.setValueAtTime(32, t);
    modOsc.frequency.linearRampToValueAtTime(46, t + dur);
    const modDepth = ctx.createGain();
    modDepth.gain.value = TEAR_LEVEL * scale * 0.45;
    modOsc.connect(modDepth);
    modDepth.connect(ripGain.gain);

    const popOsc = ctx.createOscillator();
    popOsc.type = "sine";
    const popT = t + dur * 0.6;
    popOsc.frequency.setValueAtTime(150, popT);
    popOsc.frequency.exponentialRampToValueAtTime(60, popT + 0.07);
    const popGain = ctx.createGain();
    popGain.gain.setValueAtTime(0.0001, t);
    popGain.gain.setValueAtTime(0.0001, popT - 0.002);
    popGain.gain.linearRampToValueAtTime(TEAR_LEVEL * scale * 1.1, popT + 0.004);
    popGain.gain.exponentialRampToValueAtTime(0.0001, popT + 0.08);

    noise.connect(lp);
    lp.connect(bp);
    bp.connect(ripGain);
    ripGain.connect(this.stretchBus);
    popOsc.connect(popGain);
    popGain.connect(this.stretchBus);

    noise.start(t, (t * 0.71) % 1.1);
    modOsc.start(t);
    popOsc.start(popT);
    noise.stop(t + dur + 0.02);
    modOsc.stop(t + dur + 0.02);
    popOsc.stop(popT + 0.09);

    this._registerVoice(t, Math.max(dur, dur * 0.6 + 0.08) + 0.02, 9, (stopAt) => {
      ripGain.gain.cancelScheduledValues(stopAt);
      ripGain.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      popGain.gain.cancelScheduledValues(stopAt);
      popGain.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        noise.stop(stopAt + 0.02);
        modOsc.stop(stopAt + 0.02);
        popOsc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playSliver(ev, presetId, t) {
    const ctx = this.ctx;
    const vol = Math.max(1e-6, Number(ev.magnitude) || 1e-4);
    const scale = clamp(0.35 + Math.cbrt(vol) * 5.0, 0.35, 0.85);
    const dur = 0.085;

    const osc = ctx.createOscillator();
    osc.type = "sine";
    const fBase = presetId === 2 ? 520 : 420;
    osc.frequency.setValueAtTime(fBase, t);
    osc.frequency.exponentialRampToValueAtTime(fBase * 1.75, t + 0.025);
    osc.frequency.exponentialRampToValueAtTime(fBase * 0.75, t + dur);

    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.32 * scale, t + 0.005);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    osc.connect(g);
    g.connect(this.extraBus);
    osc.start(t);
    osc.stop(t + dur + 0.01);

    this._registerVoice(t, dur + 0.02, 4, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.004);
      try {
        osc.stop(stopAt + 0.015);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playStateChirp(newState, t) {
    // Formant-filtered synth voice blips for state transitions ("More sounds" only)
    const ctx = this.ctx;
    const recipes = {
      3: { f0: 660, f1: 320, f2: 290, dur: 0.11, formant: 1150, q: 4.5, vib: 0, gain: 0.34 }, // flinch
      4: { f0: 440, f1: 310, f2: 240, dur: 0.26, formant: 900, q: 5.0, vib: 14, gain: 0.32 }, // dazed
      5: { f0: 290, f1: 420, f2: 560, dur: 0.16, formant: 1050, q: 4.0, vib: 0, gain: 0.32 }, // get_up
      6: { f0: 360, f1: 240, f2: 175, dur: 0.18, formant: 750, q: 3.5, vib: 0, gain: 0.25 }, // limp
      7: { f0: 350, f1: 580, f2: 640, dur: 0.12, formant: 1250, q: 4.2, vib: 0, gain: 0.32 }, // held
      8: { f0: 420, f1: 720, f2: 780, dur: 0.14, formant: 1400, q: 3.5, vib: 6, gain: 0.30 }, // airborne
      9: { f0: 1120, f1: 1480, f2: 1060, dur: 0.13, formant: 2400, q: 6.5, vib: 24, gain: 0.26 }, // frozen
      10: { f0: 460, f1: 620, f2: 830, dur: 0.20, formant: 1500, q: 3.8, vib: 0, gain: 0.34 }, // happy
    };
    const r = recipes[newState];
    if (!r) return false;

    const osc = ctx.createOscillator();
    osc.type = newState === 9 ? "sine" : "triangle";
    osc.frequency.setValueAtTime(r.f0, t);
    osc.frequency.exponentialRampToValueAtTime(r.f1, t + r.dur * 0.52);
    osc.frequency.exponentialRampToValueAtTime(r.f2, t + r.dur);

    let vibOsc = null;
    if (r.vib > 0) {
      vibOsc = ctx.createOscillator();
      vibOsc.type = "sine";
      vibOsc.frequency.value = r.vib;
      const vibG = ctx.createGain();
      vibG.gain.value = newState === 4 ? 38 : 22;
      vibOsc.connect(vibG);
      vibG.connect(osc.frequency);
      vibOsc.start(t);
      vibOsc.stop(t + r.dur + 0.02);
    }

    const formant = ctx.createBiquadFilter();
    formant.type = "bandpass";
    formant.frequency.setValueAtTime(r.formant, t);
    formant.Q.value = r.q;

    // Blend formant + direct warm fundamental so chirp reads clearly across speakers
    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, t);
    env.gain.linearRampToValueAtTime(r.gain, t + 0.012);
    env.gain.setValueAtTime(r.gain * 0.85, t + r.dur * 0.65);
    env.gain.exponentialRampToValueAtTime(0.0001, t + r.dur);

    const directG = ctx.createGain();
    directG.gain.value = 0.45;
    const formG = ctx.createGain();
    formG.gain.value = 0.75;

    osc.connect(directG);
    directG.connect(env);
    osc.connect(formant);
    formant.connect(formG);
    formG.connect(env);
    env.connect(this.extraBus);

    osc.start(t);
    osc.stop(t + r.dur + 0.02);

    this._registerVoice(t, r.dur + 0.03, 6, (stopAt) => {
      env.gain.cancelScheduledValues(stopAt);
      env.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        osc.stop(stopAt + 0.02);
        if (vibOsc) vibOsc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playToolCue(toolId, strength, t) {
    const ctx = this.ctx;
    const s = clamp(Number.isFinite(strength) && strength > 0 ? strength : 0.65, 0.2, 1.0);
    const dur = toolId === 16 ? 0.24 : 0.11;

    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, t);
    env.gain.linearRampToValueAtTime(0.32 * s, t + 0.006);
    env.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    env.connect(this.extraBus);

    const osc = ctx.createOscillator();
    if (toolId === 2) {
      // Pin click
      osc.type = "triangle";
      osc.frequency.setValueAtTime(980, t);
      osc.frequency.exponentialRampToValueAtTime(420, t + 0.05);
    } else if (toolId === 15) {
      // Blade swish
      osc.type = "sawtooth";
      osc.frequency.setValueAtTime(1400, t);
      osc.frequency.exponentialRampToValueAtTime(520, t + dur);
    } else if (toolId === 16) {
      // Shockwave sub-pulse
      osc.type = "sine";
      osc.frequency.setValueAtTime(180, t);
      osc.frequency.exponentialRampToValueAtTime(38, t + dur);
    } else if (toolId === 12 || toolId === 13) {
      // Freeze / soften shimmer
      osc.type = "sine";
      osc.frequency.setValueAtTime(toolId === 12 ? 1240 : 480, t);
      osc.frequency.exponentialRampToValueAtTime(toolId === 12 ? 1680 : 340, t + dur);
    } else {
      // Poke / general tactile blip
      osc.type = "sine";
      osc.frequency.setValueAtTime(340, t);
      osc.frequency.exponentialRampToValueAtTime(185, t + dur);
    }

    const filt = ctx.createBiquadFilter();
    filt.type = "lowpass";
    filt.frequency.value = toolId === 15 ? 2800 : 1900;

    osc.connect(filt);
    filt.connect(env);
    osc.start(t);
    osc.stop(t + dur + 0.015);

    this._registerVoice(t, dur + 0.02, 5, (stopAt) => {
      env.gain.cancelScheduledValues(stopAt);
      env.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        osc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playHeal(t) {
    return this._playArpeggio([392.0, 493.88, 587.33, 783.99], 0.055, 0.14, "sine", 0.28, 8, t);
  }

  /** An unlock: one short, soft, pleasant note (no arpeggio). */
  _playUnlock(t) {
    const ctx = this.ctx;
    const dur = 0.22;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(REWARD_LEVEL, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    g.connect(this.rewardBus);
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(659.25, t);
    const osc2 = ctx.createOscillator();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(1318.5, t);
    const g2 = ctx.createGain();
    g2.gain.setValueAtTime(0.12, t);
    g2.gain.exponentialRampToValueAtTime(0.001, t + dur * 0.5);
    osc.connect(g);
    osc2.connect(g2);
    g2.connect(g);
    osc.start(t);
    osc2.start(t);
    osc.stop(t + dur + 0.01);
    osc2.stop(t + dur + 0.01);
    this._registerVoice(t, dur + 0.02, 8, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        osc.stop(stopAt + 0.02);
        osc2.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  /**
   * A money tick (reward family, on by default): a soft, very short blip. Other sessions
   * call it through AudioManager.playRewardTick(); no protocol event plays it yet.
   * @param {number} [size=0.5] 0..1
   * @param {number} [atTime]
   */
  playRewardTick(size = 0.5, atTime) {
    const t = Math.max(this.ctx.currentTime, atTime ?? this.ctx.currentTime);
    if (!this._admit("reward_tick", SOUND_FAMILY.REWARD, t, 0)) return false;
    const ctx = this.ctx;
    const s = clamp(Number.isFinite(size) ? size : 0.5, 0, 1);
    const dur = 0.05;
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, t);
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(REWARD_LEVEL * (0.4 + 0.3 * s), t + 0.002);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(g);
    g.connect(this.rewardBus);
    osc.start(t);
    osc.stop(t + dur + 0.01);
    this._registerVoice(t, dur + 0.01, 6, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.004);
      try {
        osc.stop(stopAt + 0.015);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playArpeggio(notes, stepSec, noteDur, oscType, gainLevel, priority, t) {
    const ctx = this.ctx;
    const totalDur = notes.length * stepSec + noteDur;
    const oscs = [];
    const masterV = ctx.createGain();
    masterV.gain.value = 1.0;
    masterV.connect(this.extraBus);

    for (let i = 0; i < notes.length; i++) {
      const nt = t + i * stepSec;
      const osc = ctx.createOscillator();
      osc.type = oscType;
      osc.frequency.setValueAtTime(notes[i], nt);
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, nt);
      g.gain.linearRampToValueAtTime(gainLevel, nt + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, nt + noteDur);
      osc.connect(g);
      g.connect(masterV);
      osc.start(nt);
      osc.stop(nt + noteDur + 0.01);
      oscs.push(osc);
    }

    this._registerVoice(t, totalDur + 0.02, priority, (stopAt) => {
      masterV.gain.cancelScheduledValues(stopAt);
      masterV.gain.setTargetAtTime(0.0001, stopAt, 0.006);
      for (const o of oscs) {
        try {
          o.stop(stopAt + 0.02);
        } catch {
          // ignore
        }
      }
    });
    return true;
  }

  _playRollback(t) {
    const ctx = this.ctx;
    const dur = 0.15;
    const osc = ctx.createOscillator();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(520, t);
    osc.frequency.exponentialRampToValueAtTime(240, t + 0.07);
    osc.frequency.exponentialRampToValueAtTime(420, t + dur);

    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.28, t + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    osc.connect(g);
    g.connect(this.extraBus);
    osc.start(t);
    osc.stop(t + dur + 0.015);

    this._registerVoice(t, dur + 0.02, 7, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        osc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playPropPop(isSpawn, t) {
    const ctx = this.ctx;
    const dur = 0.075;
    const osc = ctx.createOscillator();
    osc.type = "sine";
    osc.frequency.setValueAtTime(isSpawn ? 260 : 380, t);
    osc.frequency.exponentialRampToValueAtTime(isSpawn ? 480 : 190, t + dur);

    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.24, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    osc.connect(g);
    g.connect(this.extraBus);
    osc.start(t);
    osc.stop(t + dur + 0.01);

    this._registerVoice(t, dur + 0.015, 3, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.004);
      try {
        osc.stop(stopAt + 0.015);
      } catch {
        // ignore
      }
    });
    return true;
  }

  /**
   * Synthesise an expressive BoopMind voice cue ("purr"|"gasp"|"groan"|"whimper"|"sigh"|"relief_chirp").
   * "More sounds" only; counted in the budget like every one-shot.
   * @param {string} cue
   * @param {number} [atTime]
   */
  playMindCue(cue, atTime) {
    if (!cue) return false;
    const t = Math.max(this.ctx.currentTime, atTime ?? this.ctx.currentTime);
    if (!["purr", "gasp", "sigh", "groan", "whimper", "relief_chirp"].includes(cue)) return false;
    if (!this._admit("mind", SOUND_FAMILY.EXTRA, t, -6)) return false;
    const ctx = this.ctx;
    const bus = this.extraBus;

    if (cue === "purr") {
      const dur = 0.28;
      const osc = ctx.createOscillator();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(68, t);
      osc.frequency.linearRampToValueAtTime(76, t + dur * 0.5);
      osc.frequency.linearRampToValueAtTime(64, t + dur);
      const lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 24;
      const lfoGain = ctx.createGain();
      lfoGain.gain.value = 0.07;
      const lp = ctx.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 260;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(0.14, t + 0.04);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      lfo.connect(lfoGain);
      lfoGain.connect(g.gain);
      osc.connect(lp);
      lp.connect(g);
      g.connect(bus);
      osc.start(t);
      lfo.start(t);
      osc.stop(t + dur + 0.02);
      lfo.stop(t + dur + 0.02);
      this._registerVoice(t, dur + 0.02, 2, (stopAt) => {
        g.gain.cancelScheduledValues(stopAt);
        g.gain.setTargetAtTime(0.0001, stopAt, 0.008);
        try {
          osc.stop(stopAt + 0.02);
          lfo.stop(stopAt + 0.02);
        } catch {
          // ignore
        }
      });
      return true;
    }

    if (cue === "gasp" || cue === "sigh") {
      const isGasp = cue === "gasp";
      const dur = isGasp ? 0.14 : 0.32;
      const src = ctx.createBufferSource();
      src.buffer = this.noiseBuffer;
      const bp = ctx.createBiquadFilter();
      bp.type = "bandpass";
      bp.frequency.setValueAtTime(isGasp ? 900 : 1200, t);
      bp.frequency.exponentialRampToValueAtTime(isGasp ? 2200 : 480, t + dur);
      bp.Q.value = isGasp ? 3.2 : 2.0;
      const g = ctx.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(isGasp ? 0.16 : 0.11, t + (isGasp ? 0.02 : 0.05));
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      src.connect(bp);
      bp.connect(g);
      g.connect(bus);
      src.start(t, (t * 0.51) % 1.0);
      src.stop(t + dur + 0.02);
      this._registerVoice(t, dur + 0.02, 2, (stopAt) => {
        g.gain.cancelScheduledValues(stopAt);
        g.gain.setTargetAtTime(0.0001, stopAt, 0.008);
        try {
          src.stop(stopAt + 0.02);
        } catch {
          // ignore
        }
      });
      return true;
    }

    // groan | whimper | relief_chirp
    const dur = cue === "relief_chirp" ? 0.24 : 0.22;
    const osc = ctx.createOscillator();
    osc.type = cue === "groan" ? "sawtooth" : "sine";
    const f0 = cue === "groan" ? 175 : cue === "whimper" ? 540 : 480;
    const f1 = cue === "groan" ? 115 : cue === "whimper" ? 370 : 740;
    osc.frequency.setValueAtTime(f0, t);
    osc.frequency.exponentialRampToValueAtTime(f1, t + dur * 0.85);
    const filt = ctx.createBiquadFilter();
    filt.type = "bandpass";
    filt.frequency.value = cue === "groan" ? 420 : 1200;
    filt.Q.value = 2.4;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(cue === "groan" ? 0.14 : 0.15, t + 0.015);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(filt);
    filt.connect(g);
    g.connect(bus);
    osc.start(t);
    osc.stop(t + dur + 0.02);
    this._registerVoice(t, dur + 0.02, 3, (stopAt) => {
      g.gain.cancelScheduledValues(stopAt);
      g.gain.setTargetAtTime(0.0001, stopAt, 0.008);
      try {
        osc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  dispose() {
    if (this._stretchNodes) {
      for (const k of ["noiseSrc", "lfo", "jitter"]) {
        try {
          this._stretchNodes[k].stop();
        } catch {
          // ignore
        }
      }
      this._stretchNodes = null;
      this._stretchReady = false;
    }
    if (this._whooshNodes) {
      try {
        this._whooshNodes.noiseSrc.stop();
      } catch {
        // ignore
      }
      this._whooshNodes = null;
      this._whooshReady = false;
    }
  }
}

/**
 * Browser AudioManager: enforces autoplay user-gesture unlock, persists volume, mute and
 * "More sounds" in localStorage, and feeds protocol events and per-frame signals to SoundSynth.
 */
export class AudioManager {
  /**
   * @param {{ onStateChange?: (info: { unlocked: boolean, muted: boolean, volume: number, extraSounds: boolean }) => void }} [opts]
   */
  constructor(opts = {}) {
    this.onStateChange = opts.onStateChange || null;
    this.ctx = null;
    /** @type {SoundSynth | null} */
    this.synth = null;
    this.unlocked = false;

    const saved = this._loadPrefs();
    this.volume = saved.volume;
    this.muted = saved.muted;
    /** "More sounds" (off by default) */
    this.extraSounds = saved.extraSounds;

    this._lastTearProgress = 0;
    this._tpSmooth = 0;
    this._tpRate = 0;
    this._tpInit = false;
    this._bodyPresets = new Map();
    this._bodySizeScales = new Map();
    this._eventsProcessed = 0;
    this.feelIntensity = 1.0;
    /**
     * A mode's gate of Boop's contact sounds (the Range, client/src/range_mode.js): called with
     * the contact; false drops it, a number changes its size (dB). Null: every contact as usual.
     * @type {null | ((c: any) => (false | number))}
     */
    this.contactGate = null;
    /** The level of the flight whoosh (1 = as usual; the Range sets it lower, and 0 outside the flight). */
    this.airScale = 1.0;
    /** The level of the stretch creak (1 = as usual; the Range sets it lower, and 0 outside the flight). */
    this.stretchScale = 1.0;

    // C4 Modal Synth (contact bus) & C6 Vocal Tract Synth ("More sounds" bus)
    this.modalEnabled = true;
    this.vocalEnabled = true;
    this.mindAudioEnabled = true;
    this._modalStrikesSent = 0;
    this._vocalUpdatesSent = 0;
    this._mindCuesPlayed = 0;
    this._contactSoundsPlayed = 0;

    this.modalSynth = new ModalSynth();
    // The sliding/rolling texture: only with "More sounds", and quiet
    this.modalSynth.setOptions({ continuousContact: this.extraSounds, contactLevel: CONTACT_TEXTURE_LEVEL });
    this.vocalSynth = new VocalTractSynth();
    this.contactTracker = new ContactSoundTracker();
    this.propGate = new PropContactGate();
    this._contactUpdatesSent = 0;
    this._lastContactActive = false;
    this._audioSimTime = 0;
    /** The largest contact of the current snapshot, waiting for its one sound */
    this._pendingContact = null;
    this._flushScheduled = false;

    // Preload modal binary via relative module URL (safe for root & sub-path static preview)
    if (typeof fetch === "function" && typeof window !== "undefined") {
      const modesUrl = new URL("../assets/boop_modes.bin", import.meta.url).href;
      this.modalSynth.loadModes(modesUrl).catch(() => {});
    }
  }

  _loadPrefs() {
    const out = { volume: DEFAULT_VOLUME, muted: false, extraSounds: false };
    try {
      if (typeof localStorage !== "undefined") {
        const raw = localStorage.getItem(AUDIO_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          const vol = clamp(Number(parsed.volume), 0, 1);
          out.volume = Number.isFinite(vol) ? vol : DEFAULT_VOLUME;
          out.muted = Boolean(parsed.muted);
          out.extraSounds = Boolean(parsed.extraSounds);
          return out;
        }
        // Old saved settings keep their mute, and their volume can only go down to the new
        // default: an old save never makes the new mix louder than its default.
        const legacy = localStorage.getItem(LEGACY_AUDIO_STORAGE_KEY);
        if (legacy) {
          const parsed = JSON.parse(legacy);
          const vol = clamp(Number(parsed.volume), 0, 1);
          out.volume = Number.isFinite(vol) ? Math.min(vol, DEFAULT_VOLUME) : DEFAULT_VOLUME;
          out.muted = Boolean(parsed.muted);
        }
      }
    } catch {
      // ignore storage errors
    }
    return out;
  }

  _savePrefs() {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(
          AUDIO_STORAGE_KEY,
          JSON.stringify({
            volume: Number(this.volume.toFixed(3)),
            muted: this.muted,
            extraSounds: this.extraSounds,
          })
        );
      }
    } catch {
      // ignore storage errors
    }
  }

  _emitState() {
    if (this.onStateChange) {
      this.onStateChange({
        unlocked: this.unlocked,
        muted: this.muted,
        volume: this.volume,
        extraSounds: this.extraSounds,
      });
    }
  }

  /**
   * Build the synth graph on `ctx` (a live AudioContext, or an OfflineAudioContext for
   * the offline session renders). The live path calls it from `unlockFromGesture()`.
   * @param {BaseAudioContext} ctx
   * @returns {Promise<void>} resolves when both AudioWorklets are loaded and routed
   */
  attachContext(ctx) {
    this.ctx = ctx;
    this.synth = new SoundSynth(ctx, {
      volume: this.volume,
      muted: this.muted,
      extraSounds: this.extraSounds,
    });
    // Load C4 modal & C6 vocal AudioWorklets strictly after user gesture
    const modalReady = this.modalSynth
      .init(ctx)
      .then((ok) => {
        if (ok && this.synth) {
          this.modalSynth.setGain(this.modalEnabled ? MODAL_STRIKE_GAIN : 0.0);
          this.modalSynth.setOptions({ continuousContact: this.extraSounds, contactLevel: CONTACT_TEXTURE_LEVEL });
          this.modalSynth.connect(this.synth.contactBus);
        }
      })
      .catch(() => {});
    const vocalReady = this.vocalSynth
      .init(ctx)
      .then((ok) => {
        if (ok && this.synth) {
          this.vocalSynth.setGain(this._vocalGain());
          this.vocalSynth.connect(this.synth.extraBus);
        }
      })
      .catch(() => {});
    return Promise.all([modalReady, vocalReady]).then(() => {});
  }

  /**
   * Must be called inside a user gesture handler (pointerdown / keydown / button click).
   */
  unlockFromGesture() {
    if (typeof window === "undefined") return false;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return false;

    if (!this.ctx) {
      try {
        this.attachContext(new AudioCtx());
      } catch {
        return false;
      }
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    if (!this.unlocked) {
      this.unlocked = true;
      this._emitState();
    }
    return true;
  }

  /** @param {number} volume 0..1 */
  setVolume(volume) {
    this.volume = clamp(Number.isFinite(volume) ? volume : DEFAULT_VOLUME, 0, 1);
    if (this.volume > 0 && this.muted) {
      this.muted = false;
    }
    if (this.synth) this.synth.setMaster(this.volume, this.muted);
    this._savePrefs();
    this._emitState();
  }

  /** @param {boolean} muted */
  setMuted(muted) {
    this.muted = Boolean(muted);
    if (this.synth) this.synth.setMaster(this.volume, this.muted);
    this._savePrefs();
    this._emitState();
  }

  toggleMute() {
    this.setMuted(!this.muted);
  }

  _vocalGain() {
    return this.vocalEnabled && this.extraSounds ? VOCAL_GAIN : 0.0;
  }

  /**
   * "More sounds": Boop's voice, mind cues, state chirps, tool cues, arpeggios, slivers,
   * prop pops, the rollback cue and the sliding/rolling contact texture.
   * @param {boolean} on
   */
  setExtraSounds(on) {
    this.extraSounds = Boolean(on);
    if (this.synth) this.synth.setExtraEnabled(this.extraSounds);
    this.vocalSynth.setGain(this._vocalGain());
    this.modalSynth.setOptions({ continuousContact: this.extraSounds });
    if (!this.extraSounds) {
      this.vocalSynth.reset();
      if (this._lastContactActive) {
        this.modalSynth.setContact({ active: false, speed: 0, normalForce: 0 });
        this._lastContactActive = false;
      }
    }
    this._savePrefs();
    this._emitState();
  }

  /** @param {boolean} on */
  setModalEnabled(on) {
    this.modalEnabled = Boolean(on);
    this.modalSynth.setGain(this.modalEnabled ? MODAL_STRIKE_GAIN : 0.0);
    if (!this.modalEnabled) {
      this._lastContactActive = false;
      this.modalSynth.setContact({ active: false, speed: 0, normalForce: 0 });
      this.modalSynth.reset();
    }
  }

  /**
   * Supply surface triangles (`TOPOLOGY.tri`) for Paper 15 barycentric modal gains.
   * @param {Uint32Array | Int32Array | number[]} tris
   * @param {number} [nTris]
   */
  setSurfaceTriangles(tris, nTris) {
    this.modalSynth.setSurfaceTriangles(tris, nTris);
  }

  /**
   * Configure room bounds for client-side continuous contact estimation.
   * @param {number[]} roomMin
   * @param {number[]} roomMax
   */
  setRoomBounds(roomMin, roomMax) {
    if (Array.isArray(roomMin) && roomMin.length >= 3) {
      this.contactTracker.roomMin = roomMin.slice(0, 3);
    }
    if (Array.isArray(roomMax) && roomMax.length >= 3) {
      this.contactTracker.roomMax = roomMax.slice(0, 3);
    }
  }

  /**
   * Update Paper 15 modal audio options (`baryGains`, `continuousContact`, `activeModes`).
   * Continuous contact stays off unless "More sounds" is on.
   * @param {{ baryGains?: boolean, continuousContact?: boolean, activeModes?: number }} opts
   */
  setModalOptions(opts = {}) {
    const o = { ...opts };
    if (o.continuousContact !== undefined) o.continuousContact = Boolean(o.continuousContact) && this.extraSounds;
    this.modalSynth.setOptions(o);
  }

  /** @param {boolean} on */
  setVocalEnabled(on) {
    this.vocalEnabled = Boolean(on);
    this.vocalSynth.setGain(this._vocalGain());
    if (!this.vocalEnabled) this.vocalSynth.reset();
  }

  /** @param {boolean} on */
  setMindAudioEnabled(on) {
    this.mindAudioEnabled = Boolean(on);
  }

  /**
   * Keep the largest contact of this snapshot; one sound stands for all of them.
   * The events of one snapshot arrive in one synchronous loop (state.js), so a microtask
   * plays the sound right after the last of them, with no added delay.
   */
  _queueContact(c) {
    if (!this._pendingContact || c.sizeDb > this._pendingContact.sizeDb) this._pendingContact = c;
    if (!this._flushScheduled) {
      this._flushScheduled = true;
      const run = () => this.flushContacts();
      if (typeof queueMicrotask === "function") queueMicrotask(run);
      else Promise.resolve().then(run);
    }
  }

  /**
   * Play the one contact sound of the waiting snapshot (and its modal body strike).
   * @returns {boolean} true if a sound started
   */
  flushContacts() {
    this._flushScheduled = false;
    const c = this._pendingContact;
    this._pendingContact = null;
    if (!c || !this.synth || !this.unlocked) return false;
    if (this.contactGate) {
      const db = this.contactGate(c);
      if (db === false || !Number.isFinite(db)) return false;
      c.sizeDb += db;
    }
    const ok = this.synth.playContact(c);
    if (!ok) return false;
    this._contactSoundsPlayed++;
    if (c.kind === EVENT_TYPE.IMPACT && this.modalEnabled && this.modalSynth.ready) {
      const ev = c.ev;
      const px = ev.pos && Number.isFinite(ev.pos[0]) ? clamp(ev.pos[0] / 1.2, -0.85, 0.85) : 0;
      this.modalSynth.strike({
        pos: ev.pos,
        vec: ev.vec,
        impulse: 1.2 * dbToGain(c.sizeDb),
        speed: clamp(c.speed, 0.05, 6),
        presetId: c.presetId,
        pieceVolumeRatio: c.sizeScale * c.sizeScale * c.sizeScale,
        pan: px,
      });
      this._modalStrikesSent++;
    }
    return true;
  }

  /**
   * Forward one protocol event record from a SNAPSHOT.
   * @param {any} ev
   * @param {{ timeSec?: number, pos?: Float32Array | null, nVerts?: number, comVel?: Float32Array | number[] | null }} [ctx]
   */
  handleEvent(ev, ctx = {}) {
    if (!ev) return;
    this._eventsProcessed++;
    if (!this.synth || !this.unlocked) return;
    const presetId = this._bodyPresets.get(ev.body) ?? this._bodyPresets.get(0) ?? 1;
    const sizeScale = this._bodySizeScales.get(ev.body) ?? 1.0;
    const tSec = Number.isFinite(ctx.timeSec)
      ? ctx.timeSec
      : this.ctx
        ? this.ctx.currentTime
        : this._audioSimTime;

    if (ev.type === EVENT_TYPE.IMPACT) {
      // Paper 15 two-rate split: resting and sliding contacts never re-strike as a 60 Hz buzz.
      const cls = this.contactTracker.ingestImpactEvent(ev, tSec, {
        pos: ctx.pos || null,
        nVerts: ctx.nVerts || 0,
        comVel: ctx.comVel || null,
      });
      if (cls.shouldStrike) {
        const impulse = cls.strikeImpulse > 0 ? cls.strikeImpulse : Number(ev.magnitude) || 0.25;
        const speed = Math.max(0.05, Number(ev.param) || 1.0);
        this._queueContact({
          kind: EVENT_TYPE.IMPACT,
          isProp: false,
          sizeDb: computeHitSizeDb(impulse, speed),
          impulse,
          speed,
          party: classifyParty(ev.b ?? 0),
          presetId,
          sizeScale,
          ev,
        });
      }
      // Sliding / rolling texture: "More sounds" only
      if (this.extraSounds && this.modalEnabled && this.modalSynth.ready && cls.contact.active) {
        this.modalSynth.setContact({
          active: true,
          pos: cls.contact.pos,
          vec: cls.contact.vec,
          speed: cls.contact.speed,
          normalForce: cls.contact.normalForce,
          rollRatio: cls.contact.rollRatio,
          pan: cls.contact.pan,
          presetId,
        });
        this._lastContactActive = true;
        this._contactUpdatesSent++;
      }
      return;
    }

    if (ev.type === EVENT_TYPE.PROP_IMPACT) {
      const hit = this.propGate.ingest(ev, tSec);
      if (hit) {
        this._queueContact({
          kind: EVENT_TYPE.PROP_IMPACT,
          isProp: true,
          sizeDb: computeHitSizeDb(hit.impulse, hit.speed) - 2,
          impulse: hit.impulse,
          speed: hit.speed,
          party: classifyParty(ev.b ?? 0),
          presetId,
          sizeScale: 1.0,
          ev,
        });
      }
      return;
    }

    this.synth.triggerEvent(ev, presetId, undefined, sizeScale);
  }

  /**
   * Per-frame sliding/rolling contact texture ("More sounds" only): fades to silence when
   * contact ends or when the switch is off.
   * @param {{
   *   timeSec?: number,
   *   dtSec?: number,
   *   pos?: Float32Array | null,
   *   nVerts?: number,
   *   body?: any,
   *   comVel?: Float32Array | number[] | null,
   *   gravityMag?: number,
   * }} frameInfo
   */
  updateContinuousContact(frameInfo) {
    if (!this.unlocked || !this.extraSounds || !this.modalEnabled || !this.modalSynth.ready) {
      if (this._lastContactActive) {
        this.modalSynth.setContact({ active: false, speed: 0, normalForce: 0 });
        this._lastContactActive = false;
      }
      return;
    }
    const dt = Math.max(1e-4, Number.isFinite(frameInfo?.dtSec) ? frameInfo.dtSec : 1 / 60);
    this._audioSimTime = Number.isFinite(frameInfo?.timeSec) ? frameInfo.timeSec : this._audioSimTime + dt;
    const c = this.contactTracker.observeFrame({
      timeSec: this._audioSimTime,
      dtSec: dt,
      pos: frameInfo?.pos || null,
      nVerts: frameInfo?.nVerts || 0,
      body: frameInfo?.body || null,
      comVel: frameInfo?.comVel || null,
      gravityMag: frameInfo?.gravityMag ?? 9.81,
    });
    if (c.active) {
      const presetId = frameInfo?.body?.preset ?? this._bodyPresets.get(0) ?? 1;
      this.modalSynth.setContact({
        active: true,
        pos: c.pos,
        vec: c.vec,
        speed: c.speed,
        normalForce: c.normalForce,
        rollRatio: c.rollRatio,
        pan: c.pan,
        presetId,
      });
      this._lastContactActive = true;
      this._contactUpdatesSent++;
    } else if (this._lastContactActive) {
      this.modalSynth.setContact({ active: false, speed: 0, normalForce: 0 });
      this._lastContactActive = false;
      this._contactUpdatesSent++;
    }
  }

  /**
   * Stream physical torso-volume & neck-pinch control signals to the C6 Vocal Tract AudioWorklet
   * ("More sounds" only).
   * @param {{ squeakLevel: number, gruntLevel: number, gaspLevel: number, neckAreaRatio: number }} vm
   * @param {number} [pan=0]
   * @param {number} [wobbleMod=0]
   */
  updateVocalTract(vm, pan = 0, wobbleMod = 0) {
    if (!this.unlocked || !this.extraSounds || !this.vocalEnabled || !this.vocalSynth.workletLoaded || !vm) return;
    this.vocalSynth.setControl({
      squeakLevel: vm.squeakLevel,
      gruntLevel: vm.gruntLevel,
      gaspLevel: vm.gaspLevel,
      neckAreaRatio: vm.neckAreaRatio,
      wobbleMod,
      pan: clamp(pan, -0.85, 0.85),
    });
    this._vocalUpdatesSent++;
  }

  /**
   * Trigger a discrete BoopMind vocal cue ("purr", "gasp", "groan", "whimper", "sigh", "relief_chirp").
   * "More sounds" only.
   * @param {string} cue
   */
  playMindVoice(cue) {
    if (!this.unlocked || !this.synth || !this.mindAudioEnabled || !this.extraSounds || !cue) return false;
    const ok = this.synth.playMindCue(cue);
    if (ok) this._mindCuesPlayed++;
    return ok;
  }

  /**
   * A money tick for other sessions (the reward family, on by default, inside the budget).
   * @param {number} [size=0.5] 0..1
   */
  playRewardTick(size = 0.5) {
    if (!this.unlocked || !this.synth) return false;
    return this.synth.playRewardTick(size);
  }

  /**
   * Update preset cache, the stretch creak, and the flight whoosh.
   * @param {any[]} bodies
   * @param {number} dt Seconds since last update
   * @param {number} [derivedSpeed=0] Optional client-derived COM speed (m/s)
   */
  updateBodies(bodies, dt, derivedSpeed = 0) {
    if (!bodies || bodies.length === 0) return;
    let maxTear = 0;
    let maxSpeed = Math.max(0, Number.isFinite(derivedSpeed) ? derivedSpeed : 0);
    let grabbed = false;
    for (let i = 0; i < bodies.length; i++) {
      const b = bodies[i];
      this._bodyPresets.set(b.body, b.preset);
      const nPieces = Math.max(1, Number(b.n_pieces) || 1);
      this._bodySizeScales.set(b.body, nPieces > 1 ? Math.max(0.55, 1.0 / Math.sqrt(nPieces)) : 1.0);
      const tp = Number(b.tear_progress) || 0;
      if (tp > maxTear) maxTear = tp;
      const cs = Math.max(0, Number(b.core_speed) || 0);
      if (cs > maxSpeed) maxSpeed = cs;
      if ((Number(b.flags) || 0) & 1) grabbed = true;
    }
    const safeDt = Math.max(1e-3, Number.isFinite(dt) ? dt : 0.016);
    // tear_progress jitters from frame to frame (it is a max over edges): smooth it, then
    // smooth its rate, so only a real pull or release drives the creak.
    if (!this._tpInit) {
      this._tpSmooth = maxTear;
      this._tpInit = true;
    }
    const prevS = this._tpSmooth;
    this._tpSmooth += (maxTear - prevS) * (1 - Math.exp(-safeDt / 0.12));
    const rawRate = (this._tpSmooth - prevS) / safeDt;
    this._tpRate += (rawRate - this._tpRate) * (1 - Math.exp(-safeDt / 0.08));
    this._lastTearProgress = maxTear;
    const work = grabbed ? 1.0 : 0.3 * clamp((maxSpeed - 0.5) / 2.0, 0, 1);
    if (this.synth && this.unlocked) {
      this.synth.updateStretch(this._tpSmooth, this._tpRate, undefined, work, this.stretchScale);
      this.synth.updateWhoosh(maxSpeed, this.feelIntensity * this.airScale);
      if (this.modalEnabled && this.modalSynth.ready) {
        const b0 = bodies[0];
        this.modalSynth.setMaterial(b0.preset);
        this.modalSynth.setStretch(b0.tear_progress || 0);
      }
    }
  }

  getStatus() {
    return {
      unlocked: this.unlocked,
      muted: this.muted,
      volume: this.volume,
      extraSounds: this.extraSounds,
      eventsProcessed: this._eventsProcessed,
      voicesStarted: this.synth ? this.synth.voicesStarted : 0,
      voicesStolen: this.synth ? this.synth.voicesStolen : 0,
      rateLimitedCount: this.synth ? this.synth.rateLimitedCount : 0,
      budgetRejectedCount: this.synth ? this.synth.budgetRejectedCount : 0,
      familyBlockedCount: this.synth ? this.synth.familyBlockedCount : 0,
      contactSoundsPlayed: this._contactSoundsPlayed,
      propGateStats: { ...this.propGate.stats },
      contextState: this.ctx ? this.ctx.state : "uninitialized",
      modalEnabled: this.modalEnabled,
      modalReady: this.modalSynth.ready,
      modalWorkletLoaded: this.modalSynth.workletLoaded,
      modalStrikesSent: this._modalStrikesSent,
      modalBaryGains: this.modalSynth.baryGains,
      modalContinuousContact: this.modalSynth.continuousContact,
      contactUpdatesSent: this._contactUpdatesSent,
      contactActive: this._lastContactActive,
      contactTrackerStats: { ...this.contactTracker.stats },
      vocalEnabled: this.vocalEnabled,
      vocalWorkletLoaded: this.vocalSynth.workletLoaded,
      vocalUpdatesSent: this._vocalUpdatesSent,
      mindAudioEnabled: this.mindAudioEnabled,
      mindCuesPlayed: this._mindCuesPlayed,
    };
  }
}

/**
 * Encode stereo or mono Float32Array channel buffers into a standard 16-bit PCM WAV Uint8Array.
 * Pure JS (works in browser and Node).
 * @param {Float32Array[]} channels
 * @param {number} sampleRate
 * @returns {Uint8Array}
 */
export function encodeWav16(channels, sampleRate) {
  const numChannels = channels.length;
  const numFrames = channels[0].length;
  const bytesPerSample = 2;
  const blockAlign = numChannels * bytesPerSample;
  const dataSize = numFrames * blockAlign;
  const buf = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buf);

  function writeStr(off, s) {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  }

  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * blockAlign, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataSize, true);

  let off = 44;
  for (let i = 0; i < numFrames; i++) {
    for (let ch = 0; ch < numChannels; ch++) {
      const s = clamp(channels[ch][i], -1, 1);
      const pcm = s < 0 ? Math.round(s * 32768) : Math.round(s * 32767);
      view.setInt16(off, pcm, true);
      off += 2;
    }
  }
  return new Uint8Array(buf);
}

/**
 * Convert a Uint8Array into a base64 string (chunked to avoid call-stack limits).
 * @param {Uint8Array} bytes
 */
export function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, Math.min(bytes.length, i + chunk)));
  }
  return btoa(binary);
}

/**
 * Scripted M4 OfflineAudioContext self-test.
 * Feeds every protocol event type, all 4 material presets, floor/wall/prop/soft impact
 * parties, a continuous tear_progress ramp, and a dense simultaneous burst stress test
 * through SoundSynth in an OfflineAudioContext.
 *
 * Returns detailed measurements plus optional base64 16-bit PCM WAV for owner listening.
 *
 * @param {{ sampleRate?: number, includeWavBase64?: boolean }} [opts]
 */
export async function runOfflineAudioRenderTest(opts = {}) {
  const OfflineCtx = typeof OfflineAudioContext !== "undefined" ? OfflineAudioContext : null;
  if (!OfflineCtx) {
    throw new Error("OfflineAudioContext is not available in this environment");
  }

  const sampleRate = opts.sampleRate || 44100;
  const durationSec = 11.5;
  const totalFrames = Math.ceil(sampleRate * durationSec);
  const ctx = new OfflineCtx(2, totalFrames, sampleRate);
  // "More sounds" on: the self-test plays every sound once.
  const synth = new SoundSynth(ctx, { volume: 0.9, muted: false, maxVoices: MAX_SIMULTANEOUS_VOICES, extraSounds: true });

  /** @type {Array<{ name: string, startSec: number, endSec: number, preset?: number, ev?: any }>} */
  const scripted = [
    {
      name: "impact_jelly_floor",
      startSec: 0.2,
      endSec: 0.48,
      preset: 0,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 1.4, param: 3.2 },
    },
    {
      name: "impact_gummy_wall",
      startSec: 0.55,
      endSec: 0.82,
      preset: 1,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000002, magnitude: 1.1, param: 2.8 },
    },
    {
      name: "impact_rubber_prop",
      startSec: 0.9,
      endSec: 1.2,
      preset: 2,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x20000001, magnitude: 1.6, param: 4.1 },
    },
    {
      name: "impact_dough_soft",
      startSec: 1.28,
      endSec: 1.52,
      preset: 3,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x30010000, magnitude: 1.8, param: 2.4 },
    },
    {
      name: "prop_impact",
      startSec: 1.62,
      endSec: 1.86,
      preset: 1,
      ev: { type: EVENT_TYPE.PROP_IMPACT, body: 0xff, a: 0x20000001, b: 0x10000000, magnitude: 0.9, param: 2.5 },
    },
    {
      name: "tear_rip",
      startSec: 1.98,
      endSec: 2.38,
      preset: 1,
      ev: { type: EVENT_TYPE.TEAR, body: 0, a: 1, b: 0x30000001, magnitude: 0.006, param: 1.05 },
    },
    {
      name: "sliver_pop",
      startSec: 2.48,
      endSec: 2.68,
      preset: 1,
      ev: { type: EVENT_TYPE.SLIVER, body: 0, a: 3, b: 0, magnitude: 0.0002, param: 0 },
    },
    {
      name: "state_flinch",
      startSec: 2.8,
      endSec: 3.04,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 3, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "state_dazed",
      startSec: 3.22,
      endSec: 3.58,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 4, b: 3, magnitude: 0, param: 0 },
    },
    {
      name: "state_get_up",
      startSec: 3.64,
      endSec: 3.9,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 5, b: 4, magnitude: 0, param: 0 },
    },
    {
      name: "state_held",
      startSec: 4.06,
      endSec: 4.3,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 7, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "state_happy",
      startSec: 4.48,
      endSec: 4.78,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 10, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "tool_cue",
      startSec: 4.86,
      endSec: 5.1,
      preset: 1,
      ev: { type: EVENT_TYPE.TOOL, body: 0, a: 16, b: 0, magnitude: 0.9, param: 0 },
    },
    {
      name: "heal_cue",
      startSec: 5.18,
      endSec: 5.58,
      preset: 1,
      ev: { type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "unlock_cue",
      startSec: 5.66,
      endSec: 6.08,
      preset: 1,
      ev: { type: EVENT_TYPE.UNLOCK, body: 0xff, a: 15, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "rollback_cue",
      startSec: 6.16,
      endSec: 6.42,
      preset: 1,
      ev: { type: EVENT_TYPE.ROLLBACK, body: 0, a: 1, b: 100, magnitude: 0, param: 0 },
    },
    {
      name: "prop_spawn",
      startSec: 6.5,
      endSec: 6.68,
      preset: 1,
      ev: { type: EVENT_TYPE.PROP_SPAWN, body: 0xff, a: 1, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "prop_remove",
      startSec: 6.76,
      endSec: 6.94,
      preset: 1,
      ev: { type: EVENT_TYPE.PROP_REMOVE, body: 0xff, a: 1, b: 0, magnitude: 0, param: 0 },
    },
    // Impulse loudness ladder (same preset & floor party; loudness must rise strictly with impulse)
    {
      name: "impact_ladder_tap",
      startSec: 8.75,
      endSec: 9.02,
      preset: 1,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 0.15, param: 0.8 },
    },
    {
      name: "impact_ladder_medium",
      startSec: 9.10,
      endSec: 9.38,
      preset: 1,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 0.8, param: 2.2 },
    },
    {
      name: "impact_ladder_drop",
      startSec: 9.46,
      endSec: 9.76,
      preset: 1,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 3.0, param: 4.4 },
    },
    {
      name: "impact_ladder_slam",
      startSec: 9.84,
      endSec: 10.16,
      preset: 1,
      ev: { type: EVENT_TYPE.IMPACT, body: 0, a: 0x30000000, b: 0x10000000, magnitude: 10.0, param: 7.6 },
    },
  ];

  // Schedule the discrete events in time order around the burst below: a voice that is
  // scheduled for later already counts against the voice cap, so a burst scheduled after
  // later hits would steal them.
  const burstStart = 8.15;
  const triggered = [];
  const scheduleScripted = (fromSec, toSec) => {
    for (const item of scripted) {
      if (item.startSec < fromSec || item.startSec >= toSec) continue;
      const did = synth.triggerEvent(item.ev, item.preset ?? 1, item.startSec);
      triggered.push({ name: item.name, triggered: did });
    }
  };
  scheduleScripted(0, burstStart);

  // Schedule a hard pull: tear_progress 0 -> 1.2 -> 0 across 7.05..7.95s (the creak
  // sounds only while a high strain changes)
  const stretchStart = 7.05;
  const stretchPeak = 7.65;
  const stretchEnd = 7.95;
  synth.scheduleStretchPoint(0.0, 0.0, stretchStart - 0.02);
  const rampSteps = 12;
  for (let i = 1; i <= rampSteps; i++) {
    const u = i / rampSteps;
    const ts = stretchStart + u * (stretchPeak - stretchStart);
    synth.scheduleStretchPoint(u * 1.2, 1.2 / (stretchPeak - stretchStart), ts);
  }
  synth.scheduleStretchPoint(0.9, -2.5, stretchPeak + 0.14);
  synth.scheduleStretchPoint(0.0, 0.0, stretchEnd);

  // Dense simultaneous burst stress test at 8.15s (exceeds MAX_SIMULTANEOUS_VOICES to prove limiter & stealing)
  synth.bypassRateLimit = true;
  for (let k = 0; k < 20; k++) {
    synth.triggerEvent(
      {
        type: k % 4 === 0 ? EVENT_TYPE.TEAR : EVENT_TYPE.IMPACT,
        body: 0,
        a: 0x30000000,
        b: 0x10000000 + (k % 3),
        magnitude: 3.5,
        param: 7.5,
      },
      k % 4,
      burstStart + k * 0.002
    );
  }
  synth.bypassRateLimit = false;
  scheduleScripted(burstStart, Infinity);

  // Schedule fast-throw air whoosh ramp: 0 -> 7.8 -> 0 m/s across 10.35..11.15s
  const whooshStart = 10.35;
  const whooshPeak = 10.75;
  const whooshEnd = 11.15;
  synth.scheduleWhooshPoint(0.0, whooshStart - 0.02);
  synth.scheduleWhooshPoint(7.8, whooshPeak);
  synth.scheduleWhooshPoint(0.0, whooshEnd);

  const rendered = await ctx.startRendering();
  const ch0 = rendered.getChannelData(0);
  const ch1 = rendered.numberOfChannels > 1 ? rendered.getChannelData(1) : ch0;

  // Global peak & NaN/Inf scan
  let globalPeak = 0;
  let nanCount = 0;
  let infCount = 0;
  for (let i = 0; i < ch0.length; i++) {
    const a = ch0[i];
    const b = ch1[i];
    if (Number.isNaN(a) || Number.isNaN(b)) {
      nanCount++;
      continue;
    }
    if (!Number.isFinite(a) || !Number.isFinite(b)) {
      infCount++;
      continue;
    }
    const m = Math.max(Math.abs(a), Math.abs(b));
    if (m > globalPeak) globalPeak = m;
  }

  function measureWindow(name, startSec, endSec) {
    const i0 = Math.max(0, Math.floor(startSec * sampleRate));
    const i1 = Math.min(ch0.length, Math.ceil(endSec * sampleRate));
    let peak = 0;
    let sumSq = 0;
    let count = 0;
    for (let i = i0; i < i1; i++) {
      const a = ch0[i];
      const b = ch1[i];
      const m = Math.max(Math.abs(a), Math.abs(b));
      if (m > peak) peak = m;
      sumSq += 0.5 * (a * a + b * b);
      count++;
    }
    const rms = count > 0 ? Math.sqrt(sumSq / count) : 0;
    return {
      name,
      startSec,
      endSec,
      peak: Number(peak.toFixed(5)),
      rms: Number(rms.toFixed(5)),
      nonSilent: peak > 0.004 && rms > 0.0005,
    };
  }

  const windows = scripted.map((it) => measureWindow(it.name, it.startSec, it.endSec));
  windows.push(measureWindow("stretch_creak_ramp", stretchStart, stretchEnd));
  windows.push(measureWindow("limiter_burst_stress", burstStart, burstStart + 0.45));
  windows.push(measureWindow("throw_whoosh_ramp", whooshStart, whooshEnd));

  const byName = Object.fromEntries(windows.map((w) => [w.name, w]));
  const ladderNames = [
    "impact_ladder_tap",
    "impact_ladder_medium",
    "impact_ladder_drop",
    "impact_ladder_slam",
  ];
  const ladderRms = ladderNames.map((n) => byName[n]?.rms ?? 0);
  const loudnessRisesWithImpulse =
    ladderRms[0] > 0 &&
    ladderRms[1] > ladderRms[0] &&
    ladderRms[2] > ladderRms[1] &&
    ladderRms[3] > ladderRms[2] &&
    ladderRms[3] / Math.max(1e-6, ladderRms[0]) >= 2.0;

  const initialSilence = measureWindow("initial_silence", 0.0, 0.14);
  const allWindowsNonSilent = windows.every((w) => w.nonSilent);
  const peakMargin = 1.0 - globalPeak;
  const noClipping = globalPeak < 0.95 && peakMargin >= 0.05;
  const noNan = nanCount === 0 && infCount === 0;
  const voiceCapHonored = synth.voicesStolen > 0 && synth.activeVoices.length <= MAX_SIMULTANEOUS_VOICES;

  const passed =
    allWindowsNonSilent &&
    noClipping &&
    noNan &&
    initialSilence.peak < 0.001 &&
    voiceCapHonored &&
    loudnessRisesWithImpulse;

  const result = {
    passed,
    sampleRate,
    durationSec,
    globalPeak: Number(globalPeak.toFixed(5)),
    globalPeakDbfs: globalPeak > 0 ? Number((20 * Math.log10(globalPeak)).toFixed(2)) : -Infinity,
    clippingMargin: Number(peakMargin.toFixed(5)),
    noClipping,
    nanCount,
    infCount,
    noNan,
    initialSilencePeak: initialSilence.peak,
    voicesStarted: synth.voicesStarted,
    voicesStolen: synth.voicesStolen,
    voiceCapHonored,
    loudnessRisesWithImpulse,
    impulseLadderRms: Object.fromEntries(ladderNames.map((n, i) => [n, ladderRms[i]])),
    eventsFiredCount: windows.filter((w) => w.nonSilent).length,
    eventsTotalCount: windows.length,
    allWindowsNonSilent,
    windows,
    triggered,
  };

  if (opts.includeWavBase64) {
    const wavBytes = encodeWav16([ch0, ch1], sampleRate);
    result.wavBase64 = bytesToBase64(wavBytes);
    result.wavByteLength = wavBytes.byteLength;
  }

  return result;
}
