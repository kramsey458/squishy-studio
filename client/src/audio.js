/**
 * Procedural Web Audio synthesiser for Squishy Studio (M4).
 *
 * - Zero audio files: every sound is synthesized from physics events and signals.
 * - Same graph-building code (SoundSynth) runs in live AudioContext and OfflineAudioContext.
 * - Master DynamicsCompressor + smooth ceiling WaveShaper guarantees peak < 1.0 (no clipping).
 * - Hard voice cap with priority/oldest voice stealing and per-event rate limiting.
 * - Autoplay-compliant AudioManager with localStorage persistence for volume & mute.
 * - Includes deterministic offline render self-test and 16-bit PCM WAV encoder.
 */

import { ContactSoundTracker } from "./contact_sound.js";
import { ModalSynth } from "./modal_synth.js";
import { EVENT_TYPE } from "./protocol.js";
import { VocalTractSynth } from "./vocal_tract.js";

export const AUDIO_STORAGE_KEY = "squishy_studio_audio_v1";
export const MAX_SIMULTANEOUS_VOICES = 16;

/** Acoustic profiles per material preset (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough). */
export const PRESET_ACOUSTICS = Object.freeze({
  0: Object.freeze({
    name: "Jelly",
    baseFreq: 132,
    endFreq: 56,
    pitchBounce: 0.14,
    decaySec: 0.21,
    filterHz: 680,
    filterQ: 5.5,
    noiseMix: 0.34,
    wetness: 0.85,
    oscType: "sine",
  }),
  1: Object.freeze({
    name: "Gummy",
    baseFreq: 162,
    endFreq: 74,
    pitchBounce: 0.06,
    decaySec: 0.14,
    filterHz: 920,
    filterQ: 2.2,
    noiseMix: 0.28,
    wetness: 0.35,
    oscType: "triangle",
  }),
  2: Object.freeze({
    name: "Rubber",
    baseFreq: 215,
    endFreq: 138,
    pitchBounce: 0.32,
    decaySec: 0.22,
    filterHz: 1550,
    filterQ: 4.0,
    noiseMix: 0.18,
    wetness: 0.1,
    oscType: "sine",
  }),
  3: Object.freeze({
    name: "Dough",
    baseFreq: 96,
    endFreq: 42,
    pitchBounce: 0.0,
    decaySec: 0.085,
    filterHz: 460,
    filterQ: 1.0,
    noiseMix: 0.42,
    wetness: 0.05,
    oscType: "triangle",
  }),
});

/** Per-event minimum spacing in seconds to prevent contact storms from flooding the mix. */
export const EVENT_RATE_LIMITS = Object.freeze({
  [EVENT_TYPE.IMPACT]: 0.032,
  [EVENT_TYPE.TEAR]: 0.05,
  [EVENT_TYPE.STATE]: 0.06,
  [EVENT_TYPE.TOOL]: 0.04,
  [EVENT_TYPE.HEAL]: 0.08,
  [EVENT_TYPE.ROLLBACK]: 0.08,
  [EVENT_TYPE.UNLOCK]: 0.08,
  [EVENT_TYPE.PROP_SPAWN]: 0.035,
  [EVENT_TYPE.PROP_REMOVE]: 0.035,
  [EVENT_TYPE.SLIVER]: 0.04,
  [EVENT_TYPE.PROP_IMPACT]: 0.032,
});

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

/**
 * Pure monotonic loudness curve for impact events: rises smoothly with impulse (N*s)
 * and relative speed (m/s). Exported for unit tests and offline audio validation.
 * @param {number} impulse N*s
 * @param {number} speed m/s
 */
export function computeImpactLoudness(impulse, speed) {
  const imp = Math.max(0.02, Number.isFinite(impulse) ? impulse : 0.25);
  const spd = Math.max(0.05, Number.isFinite(speed) ? speed : 1.0);
  const impNorm = Math.log1p(imp * 1.35) / Math.log1p(18.0);
  const spdNorm = clamp(spd / 8.5, 0, 1.1);
  return clamp(0.11 + impNorm * 0.62 + spdNorm * 0.16, 0.10, 0.88);
}

/**
 * Dedicated sub-bass body thump gain driven by impulse (N*s).
 * @param {number} impulse N*s
 */
export function computeImpactSubGain(impulse) {
  const imp = Math.max(0.02, Number.isFinite(impulse) ? impulse : 0.25);
  const impNorm = Math.log1p(imp * 1.4) / Math.log1p(16.0);
  return clamp(0.05 + impNorm * 0.56, 0.05, 0.62);
}

/**
 * Wet slap / transient crack gain driven by relative contact speed (m/s) and material wetness.
 * @param {number} speed m/s
 * @param {number} wetness [0, 1]
 */
export function computeImpactSlapGain(speed, wetness = 0.35) {
  const spd = Math.max(0.05, Number.isFinite(speed) ? speed : 1.0);
  const spdNorm = clamp(spd / 8.0, 0, 1.15);
  return clamp((0.06 + spdNorm * 0.44) * (0.75 + clamp(wetness, 0, 1) * 0.55), 0.05, 0.64);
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
 * Core Web Audio synthesiser that operates identically on AudioContext and OfflineAudioContext.
 */
export class SoundSynth {
  /**
   * @param {BaseAudioContext} ctx
   * @param {{ maxVoices?: number, volume?: number, muted?: boolean, bypassRateLimit?: boolean }} [opts]
   */
  constructor(ctx, opts = {}) {
    this.ctx = ctx;
    this.maxVoices = Math.max(4, opts.maxVoices ?? MAX_SIMULTANEOUS_VOICES);
    this.volume = clamp(opts.volume ?? 0.75, 0, 1);
    this.muted = Boolean(opts.muted);
    this.bypassRateLimit = Boolean(opts.bypassRateLimit);

    // Telemetry counters
    this.voicesStarted = 0;
    this.voicesStolen = 0;
    this.rateLimitedCount = 0;

    /** @type {Array<{ id: number, startTime: number, endTime: number, priority: number, stop: (t: number) => void }>} */
    this.activeVoices = [];
    this._nextVoiceId = 1;
    /** @type {Map<number, number>} */
    this._lastEventTime = new Map();

    // Master chain: mixBus -> compressor -> softLimiter -> masterGain -> destination
    this.mixBus = ctx.createGain();
    this.mixBus.gain.value = 0.85;

    this.compressor = ctx.createDynamicsCompressor();
    this.compressor.threshold.value = -12;
    this.compressor.knee.value = 8;
    this.compressor.ratio.value = 12;
    this.compressor.attack.value = 0.0015;
    this.compressor.release.value = 0.08;

    this.limiter = ctx.createWaveShaper();
    this.limiter.curve = buildSoftLimiterCurve(0.88);
    this.limiter.oversample = "2x";

    this.masterGain = ctx.createGain();
    this.masterGain.gain.value = this.muted ? 0 : this.volume;

    this.mixBus.connect(this.compressor);
    this.compressor.connect(this.limiter);
    this.limiter.connect(this.masterGain);
    this.masterGain.connect(ctx.destination);

    // Pre-generate deterministic 2-second noise buffer
    const sr = ctx.sampleRate || 44100;
    const noiseLen = Math.max(1024, Math.floor(sr * 2.0));
    this.noiseBuffer = ctx.createBuffer(1, noiseLen, sr);
    this.noiseBuffer.getChannelData(0).set(createSeededNoiseData(noiseLen));

    // Continuous stretch-creak voice (silent until tear_progress rises)
    this._stretchReady = false;
    this._stretchNodes = null;
    this._initStretchVoice();

    // Continuous fast-throw air whoosh voice (silent below 2.0 m/s)
    this._whooshReady = false;
    this._whooshNodes = null;
    this._initWhooshVoice();
  }

  _initWhooshVoice() {
    const ctx = this.ctx;
    try {
      const noiseSrc = ctx.createBufferSource();
      noiseSrc.buffer = this.noiseBuffer;
      noiseSrc.loop = true;

      const filter = ctx.createBiquadFilter();
      filter.type = "bandpass";
      filter.frequency.value = 260;
      filter.Q.value = 1.8;

      const gain = ctx.createGain();
      gain.gain.value = 0.0;

      noiseSrc.connect(filter);
      filter.connect(gain);
      gain.connect(this.mixBus);

      noiseSrc.start(0, 0.31);
      this._whooshNodes = { noiseSrc, filter, gain };
      this._whooshReady = true;
    } catch {
      this._whooshReady = false;
    }
  }

  /**
   * Drive continuous fast-throw air whoosh from body speed (m/s). Silent below 2.0 m/s.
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
    if (spd < 2.0 || fInt <= 0.01) {
      n.gain.gain.setTargetAtTime(0.0, t, 0.035);
      return;
    }
    const u = clamp((spd - 2.0) / 6.5, 0, 1.0);
    const freq = 220 + u * 720;
    const amp = Math.pow(u, 1.25) * 0.22 * Math.min(1.2, fInt);
    n.filter.frequency.setTargetAtTime(freq, t, 0.025);
    n.filter.Q.setTargetAtTime(1.6 + u * 1.4, t, 0.03);
    n.gain.gain.setTargetAtTime(amp, t, 0.025);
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
    if (spd < 2.0) {
      n.gain.gain.linearRampToValueAtTime(0.0, atTime);
      return;
    }
    const u = clamp((spd - 2.0) / 6.5, 0, 1.0);
    n.filter.frequency.linearRampToValueAtTime(220 + u * 720, atTime);
    n.gain.gain.linearRampToValueAtTime(Math.pow(u, 1.25) * 0.24, atTime);
  }

  _initStretchVoice() {
    const ctx = this.ctx;
    try {
      const noiseSrc = ctx.createBufferSource();
      noiseSrc.buffer = this.noiseBuffer;
      noiseSrc.loop = true;

      const noiseFilter = ctx.createBiquadFilter();
      noiseFilter.type = "bandpass";
      noiseFilter.frequency.value = 340;
      noiseFilter.Q.value = 7.5;

      const noiseGain = ctx.createGain();
      noiseGain.gain.value = 0.0;

      // Rubbery creak oscillator with FM/AM flutter
      const toneOsc = ctx.createOscillator();
      toneOsc.type = "sawtooth";
      toneOsc.frequency.value = 120;

      const toneFilter = ctx.createBiquadFilter();
      toneFilter.type = "bandpass";
      toneFilter.frequency.value = 420;
      toneFilter.Q.value = 6.0;

      const toneGain = ctx.createGain();
      toneGain.gain.value = 0.0;

      // Creak LFO modulates tone frequency for organic rubber/jelly stick-slip creak
      const lfo = ctx.createOscillator();
      lfo.type = "sine";
      lfo.frequency.value = 14;
      const lfoDepth = ctx.createGain();
      lfoDepth.gain.value = 18;
      lfo.connect(lfoDepth);
      lfoDepth.connect(toneOsc.frequency);

      noiseSrc.connect(noiseFilter);
      noiseFilter.connect(noiseGain);
      noiseGain.connect(this.mixBus);

      toneOsc.connect(toneFilter);
      toneFilter.connect(toneGain);
      toneGain.connect(this.mixBus);

      noiseSrc.start(0);
      toneOsc.start(0);
      lfo.start(0);

      this._stretchNodes = {
        noiseSrc,
        noiseFilter,
        noiseGain,
        toneOsc,
        toneFilter,
        toneGain,
        lfo,
        lfoDepth,
      };
      this._stretchReady = true;
    } catch {
      this._stretchReady = false;
    }
  }

  /**
   * Update master volume (0..1) and mute immediately.
   * @param {number} volume
   * @param {boolean} muted
   * @param {number} [atTime]
   */
  setMaster(volume, muted, atTime) {
    this.volume = clamp(Number.isFinite(volume) ? volume : 0.75, 0, 1);
    this.muted = Boolean(muted);
    const t = atTime ?? this.ctx.currentTime;
    const target = this.muted ? 0 : this.volume;
    try {
      this.masterGain.gain.setTargetAtTime(target, t, 0.015);
    } catch {
      this.masterGain.gain.setValueAtTime(target, t);
    }
  }

  /**
   * Drive the continuous stretch-creak voice from tear_progress (0..1+) and rate of change (1/s).
   * @param {number} tearProgress
   * @param {number} tearRate
   * @param {number} [atTime]
   */
  updateStretch(tearProgress, tearRate, atTime) {
    if (!this._stretchReady || !this._stretchNodes) return;
    const t = atTime ?? this.ctx.currentTime;
    const prog = clamp(Number.isFinite(tearProgress) ? tearProgress : 0, 0, 1.4);
    const rate = clamp(Math.abs(Number.isFinite(tearRate) ? tearRate : 0), 0, 8.0);
    const n = this._stretchNodes;

    // Silent when unstrained
    if (prog < 0.12 && rate < 0.08) {
      n.noiseGain.gain.setTargetAtTime(0.0, t, 0.025);
      n.toneGain.gain.setTargetAtTime(0.0, t, 0.025);
      return;
    }

    const strain = clamp((prog - 0.1) / 0.9, 0, 1.15);
    const rateBoost = clamp(rate * 0.45, 0, 1.0);
    const activity = clamp(strain * 0.65 + strain * rateBoost * 0.65 + rateBoost * 0.18, 0, 1.0);

    const freqNoise = 280 + strain * 1050 + rateBoost * 320;
    const freqTone = 95 + strain * 210 + rateBoost * 45;
    const lfoHz = 11 + strain * 22 + rateBoost * 14;

    n.noiseFilter.frequency.setTargetAtTime(freqNoise, t, 0.025);
    n.toneOsc.frequency.setTargetAtTime(freqTone, t, 0.025);
    n.toneFilter.frequency.setTargetAtTime(freqTone * 2.8, t, 0.025);
    n.lfo.frequency.setTargetAtTime(lfoHz, t, 0.025);
    n.lfoDepth.gain.setTargetAtTime(10 + strain * 34, t, 0.025);

    n.noiseGain.gain.setTargetAtTime(activity * 0.16, t, 0.02);
    n.toneGain.gain.setTargetAtTime(activity * 0.13, t, 0.02);
  }

  /**
   * Schedule stretch creak points explicitly (for OfflineAudioContext deterministic ramps).
   * @param {number} tearProgress
   * @param {number} tearRate
   * @param {number} atTime
   */
  scheduleStretchPoint(tearProgress, tearRate, atTime) {
    if (!this._stretchReady || !this._stretchNodes) return;
    const prog = clamp(tearProgress, 0, 1.4);
    const rate = clamp(Math.abs(tearRate), 0, 8.0);
    const n = this._stretchNodes;
    if (prog < 0.12 && rate < 0.08) {
      n.noiseGain.gain.linearRampToValueAtTime(0.0, atTime);
      n.toneGain.gain.linearRampToValueAtTime(0.0, atTime);
      return;
    }
    const strain = clamp((prog - 0.1) / 0.9, 0, 1.15);
    const rateBoost = clamp(rate * 0.45, 0, 1.0);
    const activity = clamp(strain * 0.65 + strain * rateBoost * 0.65 + rateBoost * 0.18, 0, 1.0);
    const freqNoise = 280 + strain * 1050 + rateBoost * 320;
    const freqTone = 95 + strain * 210 + rateBoost * 45;
    const lfoHz = 11 + strain * 22 + rateBoost * 14;

    n.noiseFilter.frequency.linearRampToValueAtTime(freqNoise, atTime);
    n.toneOsc.frequency.linearRampToValueAtTime(freqTone, atTime);
    n.toneFilter.frequency.linearRampToValueAtTime(freqTone * 2.8, atTime);
    n.lfo.frequency.linearRampToValueAtTime(lfoHz, atTime);
    n.lfoDepth.gain.linearRampToValueAtTime(10 + strain * 34, atTime);
    n.noiseGain.gain.linearRampToValueAtTime(activity * 0.18, atTime);
    n.toneGain.gain.linearRampToValueAtTime(activity * 0.15, atTime);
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

  _checkRateLimit(eventType, t) {
    if (this.bypassRateLimit) return true;
    const minDt = EVENT_RATE_LIMITS[eventType] ?? 0.03;
    const prev = this._lastEventTime.get(eventType);
    if (prev !== undefined && t - prev < minDt) {
      this.rateLimitedCount++;
      return false;
    }
    this._lastEventTime.set(eventType, t);
    return true;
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
    if (!this._checkRateLimit(ev.type, t)) return false;

    switch (ev.type) {
      case EVENT_TYPE.IMPACT:
        return this._playImpact(ev, presetId, t, sizeScale);
      case EVENT_TYPE.PROP_IMPACT:
        return this._playPropImpact(ev, t);
      case EVENT_TYPE.TEAR:
        return this._playTear(ev, presetId, t);
      case EVENT_TYPE.SLIVER:
        return this._playSliver(ev, presetId, t);
      case EVENT_TYPE.STATE:
        return this._playStateChirp(ev.a, t);
      case EVENT_TYPE.TOOL:
        return this._playToolCue(ev.a, ev.magnitude, t);
      case EVENT_TYPE.HEAL:
        return this._playHeal(t);
      case EVENT_TYPE.UNLOCK:
        return this._playUnlock(t);
      case EVENT_TYPE.ROLLBACK:
        return this._playRollback(t);
      case EVENT_TYPE.PROP_SPAWN:
        return this._playPropPop(true, t);
      case EVENT_TYPE.PROP_REMOVE:
        return this._playPropPop(false, t);
      default:
        return false;
    }
  }

  _playImpact(ev, presetId, t, sizeScale = 1.0) {
    const ctx = this.ctx;
    const prof = PRESET_ACOUSTICS[presetId] || PRESET_ACOUSTICS[1];
    const party = classifyParty(ev.b ?? 0);

    const impulse = Math.max(0.02, Number(ev.magnitude) || 0.25);
    const speed = Math.max(0.05, Number(ev.param) || 1.0);
    const loud = computeImpactLoudness(impulse, speed);
    const subGainAmt = computeImpactSubGain(impulse);
    const slapGainAmt = computeImpactSlapGain(speed, prof.wetness);
    const sizePitch = computeSizePitchScale(sizeScale);
    const bright = clamp(0.72 + speed * 0.20 + Math.log1p(impulse) * 0.14, 0.7, 2.5);

    // Party surface modifier: floor = deeper solid thump, wall = resonant mid-panel, prop = crisp knock
    let partyPitch = 1.0;
    let partyCutoff = 1.0;
    let partyKnock = 0.0;
    if (party === "floor") {
      partyPitch = 0.86;
      partyCutoff = 0.92;
    } else if (party === "wall") {
      partyPitch = 1.18;
      partyCutoff = 1.28;
      partyKnock = 0.22;
    } else if (party === "prop") {
      partyPitch = 1.26;
      partyCutoff = 1.55;
      partyKnock = 0.44;
    } else if (party === "soft") {
      partyPitch = 0.82;
      partyCutoff = 0.74;
    }

    const dur = prof.decaySec + 0.05 + clamp(Math.log1p(impulse) * 0.03, 0, 0.09);

    // 1. Sub-bass body thump (scales with impulse; +low-end punch on hard hits per issue 8)
    const hardBassBoost = 1.0 + clamp((impulse - 2.0) / 5.0, 0, 1) * 0.55;
    const subDur = clamp(0.08 + Math.log1p(impulse) * 0.045, 0.08, 0.23);
    const subOsc = ctx.createOscillator();
    subOsc.type = "sine";
    const subStart = clamp(96 * partyPitch * sizePitch, 54, 155);
    const subEnd = clamp(36 * partyPitch * sizePitch, 28, 72);
    subOsc.frequency.setValueAtTime(subStart, t);
    subOsc.frequency.exponentialRampToValueAtTime(subEnd, t + subDur * 0.78);
    const subGain = ctx.createGain();
    subGain.gain.setValueAtTime(0.0001, t);
    subGain.gain.linearRampToValueAtTime(clamp(subGainAmt * 0.72 * hardBassBoost, 0.04, 0.76), t + 0.0025);
    subGain.gain.exponentialRampToValueAtTime(0.0001, t + subDur);
    subOsc.connect(subGain);
    subGain.connect(this.mixBus);

    // 2. Material resonant body tone (pitch follows material & piece size)
    const voiceGain = ctx.createGain();
    voiceGain.gain.setValueAtTime(0.0001, t);
    voiceGain.gain.linearRampToValueAtTime(loud * 0.56, t + 0.002);
    voiceGain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    voiceGain.connect(this.mixBus);

    const osc = ctx.createOscillator();
    osc.type = prof.oscType;
    const f0 = clamp(prof.baseFreq * partyPitch * sizePitch * (0.9 + bright * 0.16), 44, 1100);
    const f1 = clamp(prof.endFreq * partyPitch * sizePitch, 32, 560);
    osc.frequency.setValueAtTime(f0, t);
    osc.frequency.exponentialRampToValueAtTime(f1, t + prof.decaySec * 0.62);
    if (prof.pitchBounce > 0.02) {
      osc.frequency.exponentialRampToValueAtTime(f1 * (1 + prof.pitchBounce), t + prof.decaySec * 0.95);
    }

    const bodyFilter = ctx.createBiquadFilter();
    bodyFilter.type = "lowpass";
    bodyFilter.frequency.setValueAtTime(clamp(prof.filterHz * partyCutoff * bright, 220, 6800), t);
    bodyFilter.frequency.exponentialRampToValueAtTime(clamp(prof.filterHz * 0.45, 160, 2200), t + dur);
    bodyFilter.Q.value = prof.filterQ;

    osc.connect(bodyFilter);
    bodyFilter.connect(voiceGain);

    // 3. Wet slap / transient contact crack (scales with relative contact speed)
    const slapDur = clamp(0.045 + prof.wetness * 0.065, 0.045, 0.12);
    const noise = ctx.createBufferSource();
    noise.buffer = this.noiseBuffer;
    const nFilter = ctx.createBiquadFilter();
    nFilter.type = prof.wetness > 0.3 ? "bandpass" : "lowpass";
    nFilter.frequency.setValueAtTime(clamp(prof.filterHz * 1.25 * partyCutoff * bright, 280, 6200), t);
    if (prof.wetness > 0.3) {
      nFilter.frequency.exponentialRampToValueAtTime(clamp(260 * sizePitch, 180, 520), t + slapDur);
      nFilter.Q.value = 2.6 + prof.wetness * 3.0;
    }
    const nGain = ctx.createGain();
    nGain.gain.setValueAtTime(0.0001, t);
    nGain.gain.linearRampToValueAtTime(slapGainAmt * (0.45 + prof.noiseMix * 0.55), t + 0.0018);
    nGain.gain.exponentialRampToValueAtTime(0.0001, t + slapDur);
    noise.connect(nFilter);
    nFilter.connect(nGain);
    nGain.connect(this.mixBus);

    // 4. Optional crisp surface knock overtone for wall/prop hits
    let knockOsc = null;
    if (partyKnock > 0.05) {
      knockOsc = ctx.createOscillator();
      knockOsc.type = "triangle";
      knockOsc.frequency.setValueAtTime(clamp((party === "prop" ? 640 : 410) * bright * sizePitch, 220, 2400), t);
      knockOsc.frequency.exponentialRampToValueAtTime(190, t + 0.055);
      const kGain = ctx.createGain();
      kGain.gain.setValueAtTime(0.0001, t);
      kGain.gain.linearRampToValueAtTime(loud * partyKnock * 0.34, t + 0.0015);
      kGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.06);
      knockOsc.connect(kGain);
      kGain.connect(this.mixBus);
      knockOsc.start(t);
      knockOsc.stop(t + 0.07);
    }

    // 5. Elastic jelly/gummy wobble modulation + heavy-slam room bass resonance tail
    let wobbleLfo = null;
    if (prof.wetness >= 0.35 && impulse >= 0.4) {
      wobbleLfo = ctx.createOscillator();
      wobbleLfo.type = "sine";
      wobbleLfo.frequency.value = presetId === 0 ? 11.5 : 14.5;
      const wobDepth = ctx.createGain();
      wobDepth.gain.setValueAtTime(f1 * (presetId === 0 ? 0.16 : 0.09), t);
      wobDepth.gain.exponentialRampToValueAtTime(0.5, t + dur);
      wobbleLfo.connect(wobDepth);
      wobDepth.connect(osc.frequency);
      wobbleLfo.start(t);
      wobbleLfo.stop(t + dur + 0.01);
    }
    let roomOsc = null;
    if (impulse >= 2.2 && (party === "floor" || party === "wall")) {
      const rDur = 0.22;
      roomOsc = ctx.createOscillator();
      roomOsc.type = "sine";
      roomOsc.frequency.setValueAtTime(party === "floor" ? 58 : 74, t);
      roomOsc.frequency.exponentialRampToValueAtTime(34, t + rDur);
      const rGain = ctx.createGain();
      const rAmp = clamp((Math.log1p(impulse) / Math.log1p(18)) * 0.28, 0.06, 0.28);
      rGain.gain.setValueAtTime(0.0001, t);
      rGain.gain.linearRampToValueAtTime(rAmp, t + 0.008);
      rGain.gain.exponentialRampToValueAtTime(0.0001, t + rDur);
      roomOsc.connect(rGain);
      rGain.connect(this.mixBus);
      roomOsc.start(t);
      roomOsc.stop(t + rDur + 0.01);
    }

    subOsc.start(t);
    osc.start(t);
    noise.start(t, (t * 0.37) % 1.2);
    subOsc.stop(t + subDur + 0.01);
    osc.stop(t + dur + 0.01);
    noise.stop(t + slapDur + 0.015);

    this._registerVoice(t, Math.max(dur, subDur) + 0.02, 5, (stopAt) => {
      subGain.gain.cancelScheduledValues(stopAt);
      subGain.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      voiceGain.gain.cancelScheduledValues(stopAt);
      voiceGain.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      nGain.gain.cancelScheduledValues(stopAt);
      nGain.gain.setTargetAtTime(0.0001, stopAt, 0.005);
      try {
        subOsc.stop(stopAt + 0.02);
        osc.stop(stopAt + 0.02);
        noise.stop(stopAt + 0.02);
        if (knockOsc) knockOsc.stop(stopAt + 0.02);
        if (wobbleLfo) wobbleLfo.stop(stopAt + 0.02);
        if (roomOsc) roomOsc.stop(stopAt + 0.02);
      } catch {
        // ignore
      }
    });
    return true;
  }

  _playPropImpact(ev, t) {
    const ctx = this.ctx;
    const party = classifyParty(ev.b ?? 0);
    const impulse = Math.max(0.02, Number(ev.magnitude) || 0.2);
    const speed = Math.max(0.05, Number(ev.param) || 1.0);
    const loud = clamp(0.16 + Math.pow(impulse, 0.5) * 0.32 + speed * 0.045, 0.14, 0.78);

    // Rigid prop clack/knock: two short inharmonic modal tones + tight click burst
    const baseHz = party === "floor" ? 290 : party === "wall" ? 380 : 520;
    const dur = 0.11;

    const vGain = ctx.createGain();
    vGain.gain.setValueAtTime(0.0001, t);
    vGain.gain.linearRampToValueAtTime(loud * 0.48, t + 0.002);
    vGain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    vGain.connect(this.mixBus);

    const osc1 = ctx.createOscillator();
    osc1.type = "triangle";
    osc1.frequency.setValueAtTime(baseHz, t);
    osc1.frequency.exponentialRampToValueAtTime(baseHz * 0.62, t + dur);

    const osc2 = ctx.createOscillator();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(baseHz * 2.38, t);
    osc2.frequency.exponentialRampToValueAtTime(baseHz * 1.45, t + dur * 0.7);
    const o2Gain = ctx.createGain();
    o2Gain.gain.value = 0.45;

    const click = ctx.createBufferSource();
    click.buffer = this.noiseBuffer;
    const cFilt = ctx.createBiquadFilter();
    cFilt.type = "bandpass";
    cFilt.frequency.value = clamp(1400 + speed * 420, 900, 4800);
    cFilt.Q.value = 2.4;
    const cGain = ctx.createGain();
    cGain.gain.setValueAtTime(loud * 0.36, t);
    cGain.gain.exponentialRampToValueAtTime(0.0001, t + 0.035);

    osc1.connect(vGain);
    osc2.connect(o2Gain);
    o2Gain.connect(vGain);
    click.connect(cFilt);
    cFilt.connect(cGain);
    cGain.connect(this.mixBus);

    osc1.start(t);
    osc2.start(t);
    click.start(t, (t * 0.53) % 1.2);
    osc1.stop(t + dur + 0.01);
    osc2.stop(t + dur + 0.01);
    click.stop(t + 0.045);

    this._registerVoice(t, dur + 0.02, 4, (stopAt) => {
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

  _playTear(ev, presetId, t) {
    const ctx = this.ctx;
    const area = Math.max(0.0005, Number(ev.magnitude) || 0.004);
    const scale = clamp(0.45 + Math.sqrt(area) * 8.5, 0.45, 1.0);
    const dur = 0.16 + scale * 0.13;

    // Bandpass noise rip with rapid zip/tear amplitude modulation
    const noise = ctx.createBufferSource();
    noise.buffer = this.noiseBuffer;
    const bp = ctx.createBiquadFilter();
    bp.type = "bandpass";
    const startHz = presetId === 0 ? 520 : presetId === 3 ? 420 : 680;
    bp.frequency.setValueAtTime(startHz, t);
    bp.frequency.exponentialRampToValueAtTime(startHz * 3.1, t + dur * 0.72);
    bp.frequency.exponentialRampToValueAtTime(startHz * 0.9, t + dur);
    bp.Q.value = 3.2;

    const ripGain = ctx.createGain();
    ripGain.gain.setValueAtTime(0.0001, t);
    ripGain.gain.linearRampToValueAtTime(0.46 * scale, t + 0.015);
    ripGain.gain.setValueAtTime(0.42 * scale, t + dur * 0.65);
    ripGain.gain.exponentialRampToValueAtTime(0.0001, t + dur);

    // AM flutter for granular rip texture
    const modOsc = ctx.createOscillator();
    modOsc.type = "square";
    modOsc.frequency.setValueAtTime(38, t);
    modOsc.frequency.linearRampToValueAtTime(64, t + dur);
    const modDepth = ctx.createGain();
    modDepth.gain.value = 0.16 * scale;
    modOsc.connect(modDepth);
    modDepth.connect(ripGain.gain);

    // Wet snap-pop transient as the seam finishes splitting
    const popOsc = ctx.createOscillator();
    popOsc.type = "sine";
    const popT = t + dur * 0.58;
    popOsc.frequency.setValueAtTime(240, popT);
    popOsc.frequency.exponentialRampToValueAtTime(72, popT + 0.08);
    const popGain = ctx.createGain();
    popGain.gain.setValueAtTime(0.0001, t);
    popGain.gain.setValueAtTime(0.0001, popT - 0.002);
    popGain.gain.linearRampToValueAtTime(0.38 * scale, popT + 0.004);
    popGain.gain.exponentialRampToValueAtTime(0.0001, popT + 0.09);

    noise.connect(bp);
    bp.connect(ripGain);
    ripGain.connect(this.mixBus);
    popOsc.connect(popGain);
    popGain.connect(this.mixBus);

    noise.start(t, (t * 0.71) % 1.1);
    modOsc.start(t);
    popOsc.start(popT);
    noise.stop(t + dur + 0.02);
    modOsc.stop(t + dur + 0.02);
    popOsc.stop(popT + 0.1);

    this._registerVoice(t, dur + 0.05, 9, (stopAt) => {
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
    g.connect(this.mixBus);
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
    // Charming original formant-filtered synth voice blips for expressive state transitions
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
    env.connect(this.mixBus);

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
    env.connect(this.mixBus);

    const osc = ctx.createOscillator();
    if (toolId === 2) {
      // Pin click
      osc.type = "triangle";
      osc.frequency.setValueAtTime(980, t);
      osc.frequency.exponentialRampToValueAtTime(420, t + 0.05);
    } else if (toolId === 15) {
      // Blade metallic swish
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

  _playUnlock(t) {
    return this._playArpeggio([523.25, 659.25, 783.99, 1046.5], 0.06, 0.15, "triangle", 0.30, 8, t);
  }

  _playArpeggio(notes, stepSec, noteDur, oscType, gainLevel, priority, t) {
    const ctx = this.ctx;
    const totalDur = notes.length * stepSec + noteDur;
    const oscs = [];
    const masterV = ctx.createGain();
    masterV.gain.value = 1.0;
    masterV.connect(this.mixBus);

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
    g.connect(this.mixBus);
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
    g.connect(this.mixBus);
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
   * Synthesise an expressive BoopMind voice cue ("purr"|"gasp"|"groan"|"whimper"|"sigh"|"relief_chirp")
   * routed through mixBus -> compressor -> softLimiter and governed by MAX_SIMULTANEOUS_VOICES.
   * @param {string} cue
   * @param {number} [atTime]
   */
  playMindCue(cue, atTime) {
    if (!cue) return false;
    const t = Math.max(this.ctx.currentTime, atTime ?? this.ctx.currentTime);
    if (!this._checkRateLimit(EVENT_TYPE.STATE, t)) return false;
    const ctx = this.ctx;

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
      g.connect(this.mixBus);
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
      g.connect(this.mixBus);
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

    if (cue === "groan" || cue === "whimper" || cue === "relief_chirp") {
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
      g.connect(this.mixBus);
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
    return false;
  }

  dispose() {
    if (this._stretchNodes) {
      for (const k of ["noiseSrc", "toneOsc", "lfo"]) {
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
 * Browser AudioManager: enforces autoplay user-gesture unlock, persists volume/mute
 * in localStorage, and feeds protocol events & continuous tear_progress to SoundSynth.
 */
export class AudioManager {
  /**
   * @param {{ onStateChange?: (info: { unlocked: boolean, muted: boolean, volume: number }) => void }} [opts]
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

    this._lastTearProgress = 0;
    this._bodyPresets = new Map();
    this._bodySizeScales = new Map();
    this._eventsProcessed = 0;
    this.feelIntensity = 1.0;

    // C4 Modal Synth & C6 Vocal Tract Synth (routed through SoundSynth.mixBus -> compressor -> softLimiter)
    this.modalEnabled = true;
    this.vocalEnabled = true;
    this.mindAudioEnabled = true;
    this._lastModalStrikeMs = -Infinity;
    this._modalStrikesSent = 0;
    this._vocalUpdatesSent = 0;
    this._mindCuesPlayed = 0;

    this.modalSynth = new ModalSynth();
    this.vocalSynth = new VocalTractSynth();
    this.contactTracker = new ContactSoundTracker();
    this._contactUpdatesSent = 0;
    this._lastContactActive = false;
    this._audioSimTime = 0;

    // Preload modal binary via relative module URL (safe for root & sub-path static preview)
    if (typeof fetch === "function" && typeof window !== "undefined") {
      const modesUrl = new URL("../assets/boop_modes.bin", import.meta.url).href;
      this.modalSynth.loadModes(modesUrl).catch(() => {});
    }
  }

  _loadPrefs() {
    try {
      if (typeof localStorage !== "undefined") {
        const raw = localStorage.getItem(AUDIO_STORAGE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          const vol = clamp(Number(parsed.volume), 0, 1);
          return {
            volume: Number.isFinite(vol) ? vol : 0.75,
            muted: Boolean(parsed.muted),
          };
        }
      }
    } catch {
      // ignore storage errors
    }
    return { volume: 0.75, muted: false };
  }

  _savePrefs() {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(
          AUDIO_STORAGE_KEY,
          JSON.stringify({ volume: Number(this.volume.toFixed(3)), muted: this.muted })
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
      });
    }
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
        this.ctx = new AudioCtx();
        this.synth = new SoundSynth(this.ctx, {
          volume: this.volume,
          muted: this.muted,
        });
        // Load C4 modal & C6 vocal AudioWorklets strictly after user gesture; route into SoundSynth.mixBus
        this.modalSynth
          .init(this.ctx)
          .then((ok) => {
            if (ok && this.synth) {
              this.modalSynth.setGain(this.modalEnabled ? 0.88 : 0.0);
              this.modalSynth.connect(this.synth.mixBus);
            }
          })
          .catch(() => {});
        this.vocalSynth
          .init(this.ctx)
          .then((ok) => {
            if (ok && this.synth) {
              this.vocalSynth.setGain(this.vocalEnabled ? 0.68 : 0.0);
              this.vocalSynth.connect(this.synth.mixBus);
            }
          })
          .catch(() => {});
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
    this.volume = clamp(Number.isFinite(volume) ? volume : 0.75, 0, 1);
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

  /** @param {boolean} on */
  setModalEnabled(on) {
    this.modalEnabled = Boolean(on);
    this.modalSynth.setGain(this.modalEnabled ? 0.88 : 0.0);
    if (!this.modalEnabled) {
      this.contactTracker.reset();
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
   * @param {{ baryGains?: boolean, continuousContact?: boolean, activeModes?: number }} opts
   */
  setModalOptions(opts = {}) {
    this.modalSynth.setOptions(opts);
  }

  /** @param {boolean} on */
  setVocalEnabled(on) {
    this.vocalEnabled = Boolean(on);
    this.vocalSynth.setGain(this.vocalEnabled ? 0.68 : 0.0);
    if (!this.vocalEnabled) this.vocalSynth.reset();
  }

  /** @param {boolean} on */
  setMindAudioEnabled(on) {
    this.mindAudioEnabled = Boolean(on);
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

    // Paper 15 two-rate split: classify per-tick IMPACT events so resting/sliding contacts
    // drive continuous audio-force instead of re-striking as a 60 Hz buzz.
    if (ev.type === EVENT_TYPE.IMPACT && this.modalEnabled && this.modalSynth.ready) {
      const tSec = Number.isFinite(ctx.timeSec)
        ? ctx.timeSec
        : this.ctx
          ? this.ctx.currentTime
          : this._audioSimTime;
      const cls = this.contactTracker.ingestImpactEvent(ev, tSec, {
        pos: ctx.pos || null,
        nVerts: ctx.nVerts || 0,
        comVel: ctx.comVel || null,
      });

      if (cls.shouldStrike) {
        this.synth.triggerEvent(ev, presetId, undefined, sizeScale);
        const nowMs = this.ctx ? this.ctx.currentTime * 1000 : performance.now();
        const minGapMs = (EVENT_RATE_LIMITS[EVENT_TYPE.IMPACT] || 0.032) * 1000;
        if (nowMs - this._lastModalStrikeMs >= minGapMs) {
          this._lastModalStrikeMs = nowMs;
          const px = ev.pos && Number.isFinite(ev.pos[0]) ? clamp(ev.pos[0] / 1.2, -0.85, 0.85) : 0;
          this.modalSynth.strike({
            pos: ev.pos,
            vec: ev.vec,
            impulse: cls.strikeImpulse > 0 ? cls.strikeImpulse : ev.magnitude,
            speed: ev.param,
            presetId,
            pieceVolumeRatio: sizeScale * sizeScale * sizeScale,
            pan: px,
          });
          this._modalStrikesSent++;
        }
      }

      if (cls.contact.active) {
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

    this.synth.triggerEvent(ev, presetId, undefined, sizeScale);
  }

  /**
   * Per-frame continuous contact update from live protocol v1 surface positions & body state
   * (drives floor/wall sliding squeaks and rolling rumbles, and fades cleanly to silence when contact ends).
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
    if (!this.unlocked || !this.modalEnabled || !this.modalSynth.ready) {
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
   * Stream physical torso-volume & neck-pinch control signals to the C6 Vocal Tract AudioWorklet.
   * @param {{ squeakLevel: number, gruntLevel: number, gaspLevel: number, neckAreaRatio: number }} vm
   * @param {number} [pan=0]
   * @param {number} [wobbleMod=0]
   */
  updateVocalTract(vm, pan = 0, wobbleMod = 0) {
    if (!this.unlocked || !this.vocalEnabled || !this.vocalSynth.workletLoaded || !vm) return;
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
   * @param {string} cue
   */
  playMindVoice(cue) {
    if (!this.unlocked || !this.synth || !this.mindAudioEnabled || !cue) return false;
    const ok = this.synth.playMindCue(cue);
    if (ok) this._mindCuesPlayed++;
    return ok;
  }

  /**
   * Update preset cache, continuous stretch creak voice, and fast-throw air whoosh.
   * @param {any[]} bodies
   * @param {number} dt Seconds since last update
   * @param {number} [derivedSpeed=0] Optional client-derived COM speed (m/s)
   */
  updateBodies(bodies, dt, derivedSpeed = 0) {
    if (!bodies || bodies.length === 0) return;
    let maxTear = 0;
    let maxSpeed = Math.max(0, Number.isFinite(derivedSpeed) ? derivedSpeed : 0);
    for (let i = 0; i < bodies.length; i++) {
      const b = bodies[i];
      this._bodyPresets.set(b.body, b.preset);
      const nPieces = Math.max(1, Number(b.n_pieces) || 1);
      this._bodySizeScales.set(b.body, nPieces > 1 ? Math.max(0.55, 1.0 / Math.sqrt(nPieces)) : 1.0);
      const tp = Number(b.tear_progress) || 0;
      if (tp > maxTear) maxTear = tp;
      const cs = Math.max(0, Number(b.core_speed) || 0);
      if (cs > maxSpeed) maxSpeed = cs;
    }
    const safeDt = Math.max(1e-3, Number.isFinite(dt) ? dt : 0.016);
    const rate = (maxTear - this._lastTearProgress) / safeDt;
    this._lastTearProgress = maxTear;
    if (this.synth && this.unlocked) {
      this.synth.updateStretch(maxTear, rate);
      this.synth.updateWhoosh(maxSpeed, this.feelIntensity);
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
      eventsProcessed: this._eventsProcessed,
      voicesStarted: this.synth ? this.synth.voicesStarted : 0,
      voicesStolen: this.synth ? this.synth.voicesStolen : 0,
      rateLimitedCount: this.synth ? this.synth.rateLimitedCount : 0,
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
  const synth = new SoundSynth(ctx, { volume: 0.9, muted: false, maxVoices: MAX_SIMULTANEOUS_VOICES });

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
      startSec: 3.12,
      endSec: 3.48,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 4, b: 3, magnitude: 0, param: 0 },
    },
    {
      name: "state_get_up",
      startSec: 3.58,
      endSec: 3.84,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 5, b: 4, magnitude: 0, param: 0 },
    },
    {
      name: "state_held",
      startSec: 3.94,
      endSec: 4.18,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 7, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "state_happy",
      startSec: 4.28,
      endSec: 4.58,
      preset: 1,
      ev: { type: EVENT_TYPE.STATE, body: 0, a: 10, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "tool_cue",
      startSec: 4.7,
      endSec: 4.95,
      preset: 1,
      ev: { type: EVENT_TYPE.TOOL, body: 0, a: 16, b: 0, magnitude: 0.9, param: 0 },
    },
    {
      name: "heal_cue",
      startSec: 5.05,
      endSec: 5.45,
      preset: 1,
      ev: { type: EVENT_TYPE.HEAL, body: 0, a: 0, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "unlock_cue",
      startSec: 5.55,
      endSec: 5.98,
      preset: 1,
      ev: { type: EVENT_TYPE.UNLOCK, body: 0xff, a: 15, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "rollback_cue",
      startSec: 6.08,
      endSec: 6.34,
      preset: 1,
      ev: { type: EVENT_TYPE.ROLLBACK, body: 0, a: 1, b: 100, magnitude: 0, param: 0 },
    },
    {
      name: "prop_spawn",
      startSec: 6.44,
      endSec: 6.62,
      preset: 1,
      ev: { type: EVENT_TYPE.PROP_SPAWN, body: 0xff, a: 1, b: 0, magnitude: 0, param: 0 },
    },
    {
      name: "prop_remove",
      startSec: 6.72,
      endSec: 6.9,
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

  // Schedule every discrete event
  const triggered = [];
  for (const item of scripted) {
    const did = synth.triggerEvent(item.ev, item.preset ?? 1, item.startSec);
    triggered.push({ name: item.name, triggered: did });
  }

  // Schedule continuous tear_progress ramp: 0 -> 0.96 -> 0 across 7.05..7.95s
  const stretchStart = 7.05;
  const stretchPeak = 7.65;
  const stretchEnd = 7.95;
  synth.scheduleStretchPoint(0.0, 0.0, stretchStart - 0.02);
  const rampSteps = 12;
  for (let i = 1; i <= rampSteps; i++) {
    const u = i / rampSteps;
    const ts = stretchStart + u * (stretchPeak - stretchStart);
    synth.scheduleStretchPoint(u * 0.96, 0.96 / (stretchPeak - stretchStart), ts);
  }
  synth.scheduleStretchPoint(0.45, 1.5, stretchPeak + 0.14);
  synth.scheduleStretchPoint(0.0, 0.0, stretchEnd);

  // Dense simultaneous burst stress test at 8.15s (exceeds MAX_SIMULTANEOUS_VOICES to prove limiter & stealing)
  const burstStart = 8.15;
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
