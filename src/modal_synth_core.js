/**
 * Dual-Band Volumetric Modal Synthesis DSP Core (C4 + Paper 15 FoleyAutomatic).
 *
 * Pure zero-allocation ES module imported identically by:
 *   1. `client/src/modal_synth_worklet.js` (Web Audio AudioWorkletProcessor)
 *   2. Node offline audio verification & WAV rendering tests
 *
 * Implements:
 * - BMOD v1 binary parser (produced by `assets/boop/build_modes.py`)
 * - Barycentric surface mode-shape interpolation ("audio-texture", Paper 15 §2)
 *   with click-free audio-rate gain smoothing as the contact point moves
 * - Continuous contact sound (Paper 15 §4.2–4.3): fractal 1/f^beta noise through
 *   a speed-scaled reson bandpass + rolling low-pass filter, fed through the exact
 *   same modal resonator bank, silent when resting (< 0.02 m/s), silent within
 *   100 ms after contact ends, zero 60 Hz buzz under per-tick contact events
 * - Hard-hit micro-collision bursts within 15 ms (Paper 15 §4.1, Rubber/frost)
 * - Dynamic active mode budget for graceful load degradation (Paper 15 §2)
 * - Band A (24 exact structural wobble modes, 3..21 Hz) -> AM/FM wobble modulator + chest sub-thump
 * - Band B (40 log-spaced audible modes, 65..840 Hz) -> coupled-form IIR resonator bank
 * - Unconditionally stable 2x2 rotation resonators allowing audio-rate pitch sweeps
 * - Live material preset sqrt(E), frost ice-chime stiffening & Q boost, stretch stiffening,
 *   and Weyl torn-piece volume pitch shift (V_piece / V_0)^(-1/3)
 * - Zero heap allocations inside processBlock(), strike(), and setContact()
 * - Strict soft-ceiling tanh limiter (|out| < 0.88, < -1.1 dBFS) and denormal flushing
 */

import { ContactAudioForceDSP } from "./contact_sound.js";
import { ModalGainSampler } from "./modal_gains.js";

export const BMOD_MAGIC = 0x444f4d42; // "BMOD" little-endian
export const BMOD_VERSION = 1;
export const MAX_MODES = 64;
const MAX_PULSES = 4;
const MAX_MICRO_BURSTS = 4;

/** Acoustic tuning per material preset (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough). */
export const MODAL_PRESETS = Object.freeze({
  0: Object.freeze({
    name: "Jelly",
    ePa: 25_000,
    freqScale: Math.sqrt(25_000 / 80_000), // 0.559017
    qBandA: 8.5,
    qBandB: 9.0,
    contactMs: 4.2,
    wobbleDepth: 0.28,
    subMix: 0.34,
    brightTilt: 0.72,
    gainScale: 1.05,
  }),
  1: Object.freeze({
    name: "Gummy",
    ePa: 80_000,
    freqScale: 1.0,
    qBandA: 5.8,
    qBandB: 6.5,
    contactMs: 2.8,
    wobbleDepth: 0.18,
    subMix: 0.28,
    brightTilt: 1.0,
    gainScale: 1.0,
  }),
  2: Object.freeze({
    name: "Rubber",
    ePa: 200_000,
    freqScale: Math.sqrt(200_000 / 80_000), // 1.581139
    qBandA: 9.0,
    qBandB: 12.0,
    contactMs: 1.6,
    wobbleDepth: 0.12,
    subMix: 0.24,
    brightTilt: 1.25,
    gainScale: 0.96,
  }),
  3: Object.freeze({
    name: "Dough",
    ePa: 400_000,
    freqScale: Math.sqrt(400_000 / 80_000), // 2.236068
    qBandA: 2.0,
    qBandB: 2.3,
    contactMs: 5.8,
    wobbleDepth: 0.05,
    subMix: 0.40,
    brightTilt: 0.32,
    gainScale: 0.82,
  }),
});

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

function pad4(n) {
  return (n + 3) & ~3;
}

/**
 * Worklet-safe UTF-8 decoder (AudioWorkletGlobalScope in Chromium does not expose TextDecoder).
 * @param {Uint8Array} bytes
 */
function decodeUtf8(bytes) {
  if (typeof TextDecoder === "function") {
    return new TextDecoder("utf-8").decode(bytes);
  }
  let out = "";
  for (let i = 0; i < bytes.length; ) {
    const b0 = bytes[i++];
    if (b0 < 0x80) {
      out += String.fromCharCode(b0);
    } else if ((b0 & 0xe0) === 0xc0 && i < bytes.length) {
      const b1 = bytes[i++];
      out += String.fromCharCode(((b0 & 0x1f) << 6) | (b1 & 0x3f));
    } else if ((b0 & 0xf0) === 0xe0 && i + 1 < bytes.length) {
      const b1 = bytes[i++];
      const b2 = bytes[i++];
      out += String.fromCharCode(((b0 & 0x0f) << 12) | ((b1 & 0x3f) << 6) | (b2 & 0x3f));
    } else if ((b0 & 0xf8) === 0xf0 && i + 2 < bytes.length) {
      const b1 = bytes[i++];
      const b2 = bytes[i++];
      const b3 = bytes[i++];
      const cp = (((b0 & 0x07) << 18) | ((b1 & 0x3f) << 12) | ((b2 & 0x3f) << 6) | (b3 & 0x3f)) - 0x10000;
      out += String.fromCharCode(0xd800 + (cp >> 10), 0xdc00 + (cp & 0x3ff));
    }
  }
  return out;
}

/**
 * Parse a BMOD v1 ArrayBuffer or Uint8Array into typed array views.
 *
 * @param {ArrayBuffer | ArrayBufferView} input
 */
export function parseModesBinary(input) {
  const buf = input instanceof ArrayBuffer ? input : input.buffer;
  const byteOffset = input instanceof ArrayBuffer ? 0 : input.byteOffset;
  const byteLength = input instanceof ArrayBuffer ? input.byteLength : input.byteLength;
  if (byteLength < 12) {
    throw new Error(`BMOD buffer too short (${byteLength} B)`);
  }
  const view = new DataView(buf, byteOffset, byteLength);
  const magic = view.getUint32(0, true);
  if (magic !== BMOD_MAGIC) {
    throw new Error(`Invalid BMOD magic: 0x${magic.toString(16)}`);
  }
  const version = view.getUint32(4, true);
  if (version !== BMOD_VERSION) {
    throw new Error(`Unsupported BMOD version: ${version}`);
  }
  const hdrLen = view.getUint32(8, true);
  const base = 12 + pad4(hdrLen);
  if (base > byteLength) {
    throw new Error("Truncated BMOD header");
  }
  const headerJson = decodeUtf8(new Uint8Array(buf, byteOffset + 12, hdrLen));
  const header = JSON.parse(headerJson);
  const off = header.offsets;
  const nModes = header.n_modes | 0;
  const nSurf = header.n_surf | 0;

  const makeF32 = (relOff, count) => {
    const abs = byteOffset + base + relOff;
    if ((abs & 3) === 0) return new Float32Array(buf, abs, count);
    const copy = new Float32Array(count);
    for (let i = 0; i < count; i++) copy[i] = view.getFloat32(base + relOff + i * 4, true);
    return copy;
  };
  const makeU32 = (relOff, count) => {
    const abs = byteOffset + base + relOff;
    if ((abs & 3) === 0) return new Uint32Array(buf, abs, count);
    const copy = new Uint32Array(count);
    for (let i = 0; i < count; i++) copy[i] = view.getUint32(base + relOff + i * 4, true);
    return copy;
  };

  const freqHz = makeF32(off.freq_hz, nModes);
  const band = new Uint8Array(buf, byteOffset + base + off.band, nModes);
  const modeScale = makeF32(off.mode_scale, nModes);
  const surfVertIds = makeU32(off.surf_vert_ids, nSurf);
  const surfPos = makeF32(off.surf_pos, nSurf * 3);
  const surfPart = new Uint8Array(buf, byteOffset + base + off.surf_part, nSurf);
  const phiI8 = new Int8Array(buf, byteOffset + base + off.phi_i8, nSurf * nModes * 3);

  return {
    header,
    nModes,
    nBandA: header.n_band_a | 0,
    nBandB: header.n_band_b | 0,
    nSurf,
    freqHz,
    band,
    modeScale,
    surfVertIds,
    surfPos,
    surfPart,
    phiI8,
  };
}

/**
 * Find the surface vertex index closest to world/rest 3D point `pos3`.
 *
 * @param {ReturnType<typeof parseModesBinary>} modes
 * @param {number[] | Float32Array} pos3
 * @returns {number} Surface vertex index in [0, nSurf - 1]
 */
export function findNearestSurfaceVertex(modes, pos3) {
  const sp = modes.surfPos;
  const n = modes.nSurf;
  const px = finiteOr(pos3?.[0], 0);
  const py = finiteOr(pos3?.[1], 0.2);
  const pz = finiteOr(pos3?.[2], 0);
  let bestIdx = 0;
  let bestD2 = Infinity;
  for (let i = 0; i < n; i++) {
    const o = i * 3;
    const dx = sp[o] - px;
    const dy = sp[o + 1] - py;
    const dz = sp[o + 2] - pz;
    const d2 = dx * dx + dy * dy + dz * dz;
    if (d2 < bestD2) {
      bestD2 = d2;
      bestIdx = i;
    }
  }
  return bestIdx;
}

/**
 * Zero-allocation coupled-form Dual-Band Modal Synthesis DSP engine
 * with Paper 15 barycentric gains, continuous sliding/rolling contact,
 * hard-hit micro-collision bursts, and dynamic mode budget.
 * Safe to run inside an AudioWorkletProcessor or offline in Node.
 */
export class ModalSynthDSP {
  /**
   * @param {number} [sampleRate=48000]
   */
  constructor(sampleRate = 48000) {
    this.sampleRate = Math.max(8000, finiteOr(sampleRate, 48000));
    this.invSampleRate = 1.0 / this.sampleRate;

    // Loaded modal table
    this.modes = null;
    this.nModes = 0;
    this.activeModes = 0;
    this.nBandA = 0;
    this.nBandB = 0;

    // Feature switches (Paper 15)
    this.baryGainsEnabled = true;
    this.continuousContactEnabled = true;
    /** Linear level of the sliding/rolling texture only (strikes keep their level) */
    this.contactLevel = 1.0;

    // Live physical state parameters
    this.presetId = 1; // Gummy
    this.frost = 0.0;
    this.stretch = 0.0;
    this.pieceVolumeRatio = 1.0;
    this.pan = 0.0;
    this.masterGain = 0.92;
    this.limiterCeiling = 0.88;

    // Pre-allocated resonator bank arrays (fixed size MAX_MODES, zero GC)
    this.f0 = new Float32Array(MAX_MODES);
    this.band = new Uint8Array(MAX_MODES);
    this.x = new Float32Array(MAX_MODES);
    this.y = new Float32Array(MAX_MODES);
    this.c = new Float32Array(MAX_MODES);
    this.s = new Float32Array(MAX_MODES);
    this.radWeight = new Float32Array(MAX_MODES);

    // Pre-allocated 4-slot Hertzian contact pulse bank (zero GC, incremental sin oscillator)
    this.pulseActive = new Uint8Array(MAX_PULSES);
    this.pulseSample = new Int32Array(MAX_PULSES);
    this.pulseLen = new Int32Array(MAX_PULSES);
    this.pulseSin = new Float32Array(MAX_PULSES);
    this.pulseCos = new Float32Array(MAX_PULSES);
    this.pulseDSin = new Float32Array(MAX_PULSES);
    this.pulseDCos = new Float32Array(MAX_PULSES);
    this.pulseModeGain = new Float32Array(MAX_PULSES * MAX_MODES);
    this.pulseSubAmp = new Float32Array(MAX_PULSES);
    this._nextPulseSlot = 0;

    // Pre-allocated hard-hit micro-collision bursts (Paper 15 §4.1: top 4 Band-B modes within 15 ms)
    this._microActive = new Uint8Array(MAX_MICRO_BURSTS);
    this._microDelay = new Int32Array(MAX_MICRO_BURSTS);
    this._microMode = new Int32Array(MAX_MICRO_BURSTS);
    this._microAmp = new Float32Array(MAX_MICRO_BURSTS);
    this._microRng = 0x9e3779b9;

    // Barycentric surface sampler & reusable projection scratch (zero GC)
    this.gainSampler = new ModalGainSampler();
    this._stencilVerts = new Int32Array(3);
    this._stencilWeights = new Float32Array(3);
    this._projScratch = new Float32Array(MAX_MODES);

    // Paper 15 Continuous contact audio-force & click-free smoothed modal gains
    this.contactDsp = new ContactAudioForceDSP(this.sampleRate);
    this.contactTargetGain = new Float32Array(MAX_MODES);
    this.contactCurGain = new Float32Array(MAX_MODES);
    this.contactSubTarget = 0.0;
    this.contactSubCur = 0.0;
    this._alphaContactGain = 1.0 - Math.exp(-1.0 / (0.012 * this.sampleRate)); // 12 ms smooth (zero clicks!)
    this._contactDampFactor = Math.exp(-1.0 / (0.014 * this.sampleRate)); // 14 ms floor contact damping
    this._contactDampHoldSamples = 0;
    this._impactRingHoldSamples = 0;

    // Smoothed stereo pan to guarantee click-free pan changes during sliding
    this._curPan = 0.0;
    this._alphaPan = 1.0 - Math.exp(-1.0 / (0.012 * this.sampleRate));

    // Sub-bass body thump coupled resonator (tracks Band A excitation -> tactile 45..95 Hz weight)
    this.subX = 0.0;
    this.subY = 0.0;
    this.subC = 0.0;
    this.subS = 0.0;

    // High-pass DC blocker state
    this._dcPrevIn = 0.0;
    this._dcPrevOut = 0.0;

    // Exposed live telemetry (wobble envelope for vocal-tract / feel coupling)
    this.lastWobbleLevel = 0.0;
    this._coeffsDirty = true;
  }

  /**
   * Load parsed modes object (from `parseModesBinary`) or raw ArrayBuffer.
   * @param {ReturnType<typeof parseModesBinary> | ArrayBuffer | ArrayBufferView} modesOrBuf
   */
  loadModes(modesOrBuf) {
    const parsed =
      modesOrBuf instanceof ArrayBuffer || ArrayBuffer.isView(modesOrBuf)
        ? parseModesBinary(modesOrBuf)
        : modesOrBuf;
    const count = Math.min(MAX_MODES, parsed.nModes | 0);
    this.modes = parsed;
    this.nModes = count;
    this.activeModes = count;
    this.nBandA = Math.min(count, parsed.nBandA | 0);
    this.nBandB = Math.max(0, count - this.nBandA);
    this.gainSampler.setModes(parsed);

    this.f0.fill(0);
    this.band.fill(0);
    this.radWeight.fill(0);

    for (let m = 0; m < count; m++) {
      this.f0[m] = parsed.freqHz[m];
      this.band[m] = parsed.band[m];
      // Radiation efficiency rises gently with frequency (1/sqrt(f) balances Weyl density)
      if (parsed.band[m] === 0) {
        this.radWeight[m] = 1.0 / (1.0 + 0.08 * parsed.freqHz[m]);
      } else {
        const fNorm = Math.max(40.0, parsed.freqHz[m]) / 200.0;
        this.radWeight[m] = 1.0 / Math.pow(fNorm, 0.32);
      }
    }
    this.reset();
    this._coeffsDirty = true;
    this._updateCoefficients();
  }

  /**
   * Provide surface triangle topology for exact triangle-barycentric gain interpolation.
   * @param {Uint32Array | Int32Array | number[]} tris
   * @param {number} [nTris]
   */
  setSurfaceTriangles(tris, nTris) {
    this.gainSampler.setSurfaceTriangles(tris, nTris);
  }

  /**
   * Set dynamic active mode count for graceful CPU degradation (Paper 15 §2).
   * @param {number} count
   */
  setActiveModes(count) {
    if (this.nModes === 0) return;
    const minModes = Math.min(this.nBandA + 8, this.nModes);
    const next = clamp(count | 0, minModes, this.nModes);
    for (let m = next; m < this.nModes; m++) {
      this.x[m] = 0;
      this.y[m] = 0;
      this.contactCurGain[m] = 0;
    }
    this.activeModes = next;
  }

  /** Clear all active resonator energy without releasing buffers. */
  reset() {
    this.x.fill(0);
    this.y.fill(0);
    this.pulseActive.fill(0);
    this.pulseSample.fill(0);
    this.pulseLen.fill(0);
    this.pulseModeGain.fill(0);
    this.pulseSubAmp.fill(0);
    this._microActive.fill(0);
    this.contactTargetGain.fill(0);
    this.contactCurGain.fill(0);
    this.contactSubTarget = 0.0;
    this.contactSubCur = 0.0;
    this._contactDampHoldSamples = 0;
    this._impactRingHoldSamples = 0;
    this.contactDsp.reset();
    this.subX = 0.0;
    this.subY = 0.0;
    this._dcPrevIn = 0.0;
    this._dcPrevOut = 0.0;
    this.lastWobbleLevel = 0.0;
  }

  /** @param {number} presetId 0 Jelly, 1 Gummy, 2 Rubber, 3 Dough */
  setMaterial(presetId) {
    const id = presetId | 0;
    this.presetId = MODAL_PRESETS[id] ? id : 1;
    this.contactDsp.presetId = this.presetId;
    this._coeffsDirty = true;
  }

  /** @param {number} frost [0, 1] */
  setFrost(frost) {
    this.frost = clamp(finiteOr(frost, 0), 0, 1);
    this.contactDsp.frost = this.frost;
    this._coeffsDirty = true;
  }

  /** @param {number} stretch tear_progress [0, 1.5] */
  setStretch(stretch) {
    this.stretch = clamp(finiteOr(stretch, 0), 0, 1.5);
    this._coeffsDirty = true;
  }

  /** @param {number} volumeRatio V_piece / V_0 in [0.02, 2.0] */
  setPieceVolume(volumeRatio) {
    this.pieceVolumeRatio = clamp(finiteOr(volumeRatio, 1.0), 0.02, 2.0);
    this._coeffsDirty = true;
  }

  /** @param {number} pan [-1, 1] */
  setPan(pan) {
    this.pan = clamp(finiteOr(pan, 0), -1, 1);
  }

  /** Compute current combined pitch multiplier from material, frost, stretch, and piece volume. */
  getPitchScale() {
    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];
    const sMat = prof.freqScale;
    const sFrost = 1.0 + 2.4 * this.frost;
    const sStretch = Math.sqrt(1.0 + 0.75 * this.stretch);
    const sPiece = Math.pow(this.pieceVolumeRatio, -1.0 / 3.0);
    return sMat * sFrost * sStretch * sPiece;
  }

  _updateCoefficients() {
    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];
    const pitchScale = this.getPitchScale();
    const maxFreq = 0.42 * this.sampleRate;
    const invSr = this.invSampleRate;
    const frost = this.frost;
    // Frost dramatically boosts Q toward crystalline ice chimes (up to ~46)
    const qA = prof.qBandA * (1.0 + 1.8 * frost);
    const qBBase = prof.qBandB * (1.0 - frost) + 46.0 * frost;

    for (let m = 0; m < this.nModes; m++) {
      const fm = clamp(this.f0[m] * pitchScale, 1.0, maxFreq);
      const isBandA = this.band[m] === 0;
      // High-frequency modes damp slightly faster in soft tissue (Kelvin-Voigt viscosity)
      const viscFactor = isBandA ? 1.0 : 1.0 / (1.0 + (1.0 - frost) * 0.0008 * fm);
      let qm = Math.max(1.2, (isBandA ? qA : qBBase) * viscFactor);
      // No narrow ringing above 600 Hz (docs/FEEL.md, "Sound", no screech): Q 9 at 600 Hz,
      // 5 at 3 kHz. Frost may triple it (the ice chime): it still falls 20 dB in 32 ms or less.
      if (!isBandA && fm > 600) qm = Math.min(qm, (4.0 + 3000 / fm) * (1.0 + 2.0 * frost));
      const r = Math.exp((-Math.PI * fm * invSr) / qm);
      const w = 2.0 * Math.PI * fm * invSr;
      this.c[m] = r * Math.cos(w);
      this.s[m] = r * Math.sin(w);
    }

    // Sub-bass body thump resonator (tracks material stiffness & piece size, 48..115 Hz)
    const subF = clamp(56.0 * Math.pow(pitchScale, 0.55), 36.0, 140.0);
    const subQ = clamp(2.2 + 0.25 * prof.qBandA * (1.0 - 0.5 * frost), 1.6, 5.0);
    const subR = Math.exp((-Math.PI * subF * invSr) / subQ);
    const subW = 2.0 * Math.PI * subF * invSr;
    this.subC = subR * Math.cos(subW);
    this.subS = subR * Math.sin(subW);

    this._coeffsDirty = false;
  }

  /**
   * Update continuous sliding / rolling contact excitation (Paper 15 §4.2–4.3).
   * Modal gains are blended barycentrically at `pos` and smoothly slewed at audio
   * rate inside `processBlock()`, guaranteeing zero clicks even on abrupt position jumps.
   * Zero heap allocations.
   *
   * @param {{
   *   active?: boolean,
   *   pos?: number[] | Float32Array,
   *   vec?: number[] | Float32Array,
   *   speed?: number,
   *   normalForce?: number,
   *   rollRatio?: number,
   *   roughness?: number,
   *   pan?: number,
   *   presetId?: number,
   *   frost?: number,
   * }} params
   */
  setContact(params = {}) {
    if (!this.modes || this.nModes === 0) return;
    if (params.presetId !== undefined) this.setMaterial(params.presetId);
    if (params.frost !== undefined) this.setFrost(params.frost);
    if (params.pan !== undefined) this.setPan(params.pan);

    if (!this.continuousContactEnabled) {
      this.contactDsp.setTarget({ active: false, speed: 0, normalForce: 0 });
      return;
    }

    const wasSilent = !this.contactDsp.active && this.contactDsp.curEnv < 1e-4;
    const prevActive = this.contactDsp.active;

    this.contactDsp.setTarget({
      active: params.active,
      speed: params.speed,
      normalForce: params.normalForce,
      rollRatio: params.rollRatio,
      roughness: params.roughness,
      presetId: this.presetId,
      frost: this.frost,
    });

    if (!this.contactDsp.active) {
      // Contact ended or resting: trigger post-contact damping hold (~110 ms) so
      // contact-excited modes decay cleanly to silence within 100 ms.
      if (prevActive || this.contactDsp.curEnv > 1e-4) {
        this._contactDampHoldSamples = Math.round(0.115 * this.sampleRate);
      }
      this.contactSubTarget = 0.0;
      for (let m = 0; m < this.nModes; m++) {
        this.contactTargetGain[m] = 0.0;
      }
      return;
    }

    // Active sliding/rolling contact: keep physical contact-patch damping engaged
    this._contactDampHoldSamples = Math.round(0.115 * this.sampleRate);

    // Direction: normal + slight tangential coupling so both transverse & shear modes speak
    let vx = finiteOr(params.vec?.[0], 0);
    let vy = finiteOr(params.vec?.[1], 1);
    let vz = finiteOr(params.vec?.[2], 0);
    const vLen = Math.hypot(vx, vy, vz);
    if (vLen > 1e-6) {
      vx /= vLen;
      vy /= vLen;
      vz /= vLen;
    } else {
      vx = 0; vy = 1; vz = 0;
    }

    const sv = this._stencilVerts;
    const sw = this._stencilWeights;
    this.gainSampler.sampleStencil(params.pos, sv, sw, this.baryGainsEnabled);
    this.gainSampler.projectModeShapes(sv, sw, vx, vy, vz, this._projScratch, this.nModes);

    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];
    const pitchScale = this.getPitchScale();
    const roll = this.contactDsp.targetRollRatio;
    const speedNorm = clamp(this.contactDsp.targetSpeed / 0.5, 0.1, 6.0);
    // Higher speed tilts contact energy toward higher Band-B modes (crisp squeak!);
    // rolling shifts energy into lower Band-B modes + gentle sub rumble.
    const tiltExp = clamp((prof.brightTilt - 0.55) + 0.95 * Math.log2(speedNorm) - 1.35 * roll, -1.1, 1.85);

    let bandBRms2 = 0.0;
    let bandAEnergy = 0.0;
    const proj = this._projScratch;
    const tgt = this.contactTargetGain;

    for (let m = 0; m < this.nModes; m++) {
      const p = proj[m];
      const fm = this.f0[m] * pitchScale;
      if (this.band[m] === 0) {
        // Band-A infrasonic wobble coupled only during rolling (silent on pure slide)
        tgt[m] = p * this.radWeight[m] * (0.048 * roll);
        bandAEnergy += p * p;
      } else {
        // Keep pure sliding clean of 60 Hz hum (smooth fade-in from 85 Hz to 125 Hz)
        const slideSubMask = roll < 0.25 ? clamp((fm - 85.0) / 40.0, 0.0, 1.0) : 1.0;
        const fRatio = Math.max(0.4, this.f0[m] / 220.0);
        const tilt = Math.pow(fRatio, tiltExp);
        // Rolling emphasizes lower audible modes (< 260 Hz)
        const rollShape = roll > 0.01 ? 1.0 - roll * clamp((this.f0[m] - 220.0) / 600.0, 0.0, 0.85) : 1.0;
        const g = p * this.radWeight[m] * tilt * rollShape * slideSubMask;
        tgt[m] = g;
        bandBRms2 += g * g;
      }
    }

    // Normalize contact gain scale cleanly across body regions while preserving spatial timbre
    const localComp = Math.sqrt(bandBRms2 + 0.06);
    const scaleB = (0.065 * prof.gainScale) / Math.pow(localComp, 0.55);
    for (let m = this.nBandA; m < this.nModes; m++) {
      tgt[m] *= scaleB;
    }

    // Sub-bass rumble drive (ONLY for rolling — zero 56 Hz hum during sliding!)
    this.contactSubTarget =
      roll > 0.15
        ? Math.min(1.4, Math.sqrt(bandAEnergy + 0.15)) *
          prof.subMix *
          (0.055 * roll) *
          (1.0 - 0.7 * this.frost)
        : 0.0;

    // If starting from complete silence, preload current gains so initial onset has no lag/bleed
    if (wasSilent) {
      for (let m = 0; m < this.nModes; m++) {
        this.contactCurGain[m] = tgt[m];
      }
      this.contactSubCur = this.contactSubTarget;
      this._curPan = this.pan;
    }
  }

  /**
   * Excite the modal bank with a physical impact at world/rest `pos`, unit
   * direction `vec`, and impulse magnitude (N*s). Zero heap allocations.
   *
   * @param {{
   *   pos?: number[] | Float32Array,
   *   vec?: number[] | Float32Array,
   *   surfIdx?: number,
   *   impulse?: number,
   *   speed?: number,
   *   pan?: number,
   *   frost?: number,
   *   stretch?: number,
   *   pieceVolumeRatio?: number,
   *   presetId?: number,
   * }} params
   * @returns {number} Primary surface vertex index excited (-1 if no modes loaded)
   */
  strike(params = {}) {
    if (!this.modes || this.nModes === 0) return -1;

    if (params.presetId !== undefined) this.setMaterial(params.presetId);
    if (params.frost !== undefined) this.setFrost(params.frost);
    if (params.stretch !== undefined) this.setStretch(params.stretch);
    if (params.pieceVolumeRatio !== undefined) this.setPieceVolume(params.pieceVolumeRatio);
    if (params.pan !== undefined) this.setPan(params.pan);

    if (this._coeffsDirty) {
      this._updateCoefficients();
    }

    const modes = this.modes;
    const sv = this._stencilVerts;
    const sw = this._stencilWeights;
    let surfIdx;

    if (Number.isInteger(params.surfIdx) && params.surfIdx >= 0 && params.surfIdx < modes.nSurf) {
      surfIdx = params.surfIdx;
      sv[0] = sv[1] = sv[2] = surfIdx;
      sw[0] = 1.0;
      sw[1] = sw[2] = 0.0;
    } else {
      surfIdx = this.gainSampler.sampleStencil(params.pos, sv, sw, this.baryGainsEnabled);
    }

    let vx = finiteOr(params.vec?.[0], 0);
    let vy = finiteOr(params.vec?.[1], 1);
    let vz = finiteOr(params.vec?.[2], 0);
    const vLen = Math.hypot(vx, vy, vz);
    if (vLen > 1e-6) {
      vx /= vLen;
      vy /= vLen;
      vz /= vLen;
    } else {
      vx = 0;
      vy = 1;
      vz = 0;
    }

    const impulse = Math.max(0.01, finiteOr(params.impulse, 1.0));
    const speed = Math.max(0.05, finiteOr(params.speed, 2.0));
    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];

    // Monotonic sub-linear impulse loudness scaling (loudness rises cleanly with impulse)
    const impGain = (Math.log1p(impulse * 1.15) / Math.log1p(12.0)) * 1.15 * prof.gainScale;
    const speedFactor = clamp(0.7 + 0.12 * speed, 0.7, 1.45);

    // Hertzian contact pulse length: softer materials have wider pulse (low-pass!),
    // frozen material snaps down to crisp 0.45 ms chime attack.
    const contactMs = Math.max(
      0.42,
      (prof.contactMs * (1.0 - 0.84 * this.frost)) / Math.pow(speedFactor, 0.35)
    );
    const pulseSamples = clamp(Math.round((contactMs * 0.001) * this.sampleRate), 8, 512);
    // Normalize half-sine pulse integral: sum_{k=0}^{L-1} sin(pi*(k+0.5)/L) ~= 2*L/pi
    const invPulseArea = Math.PI / (2.0 * pulseSamples);

    const slot = this._nextPulseSlot;
    this._nextPulseSlot = (slot + 1) % MAX_PULSES;
    this.pulseActive[slot] = 1;
    this.pulseSample[slot] = 0;
    this.pulseLen[slot] = pulseSamples;

    // Precompute incremental sin/cos rotation for zero-trig half-sine pulse evaluation
    const dTheta = Math.PI / pulseSamples;
    const theta0 = 0.5 * dTheta;
    this.pulseSin[slot] = Math.sin(theta0);
    this.pulseCos[slot] = Math.cos(theta0);
    this.pulseDSin[slot] = Math.sin(dTheta);
    this.pulseDCos[slot] = Math.cos(dTheta);

    // Protect free impact ring from contact-patch damping for 320 ms
    this._impactRingHoldSamples = Math.round(0.32 * this.sampleRate);

    this.gainSampler.projectModeShapes(sv, sw, vx, vy, vz, this._projScratch, this.nModes);

    const baseGainOff = slot * MAX_MODES;
    const proj = this._projScratch;
    const brightTilt = prof.brightTilt * (1.0 + 1.4 * this.frost) * Math.pow(speedFactor, 0.35);

    let bandAEnergy = 0.0;
    let bandBRmsSum = 0.0;
    // Track top-4 strongest Band-B modes for hard-hit micro-collision bursts (Paper 15 §4.1)
    let top0 = this.nBandA, top1 = this.nBandA, top2 = this.nBandA, top3 = this.nBandA;
    let mag0 = -1, mag1 = -1, mag2 = -1, mag3 = -1;

    for (let m = 0; m < this.nModes; m++) {
      const p = proj[m];
      if (this.band[m] === 0) {
        const gA = p * impGain * this.radWeight[m] * 0.16 * invPulseArea;
        this.pulseModeGain[baseGainOff + m] = gA;
        bandAEnergy += p * p;
      } else {
        const fRatio = Math.max(1.0, this.f0[m] / 120.0);
        const tilt = Math.pow(fRatio, clamp(brightTilt - 1.0, -0.75, 0.65));
        const rawB = p * this.radWeight[m] * tilt;
        this.pulseModeGain[baseGainOff + m] = rawB;
        bandBRmsSum += rawB * rawB;
        const absB = rawB < 0 ? -rawB : rawB;
        if (absB > mag0) {
          mag3 = mag2; top3 = top2;
          mag2 = mag1; top2 = top1;
          mag1 = mag0; top1 = top0;
          mag0 = absB; top0 = m;
        } else if (absB > mag1) {
          mag3 = mag2; top3 = top2;
          mag2 = mag1; top2 = top1;
          mag1 = absB; top1 = m;
        } else if (absB > mag2) {
          mag3 = mag2; top3 = top2;
          mag2 = absB; top2 = m;
        } else if (absB > mag3) {
          mag3 = absB; top3 = m;
        }
      }
    }

    // Gentle local-compliance normalization so heavy core (forehead/belly) and floppy
    // extremities (hand/foot) both sit in an expressive listening window while preserving
    // true spatial timbre and relative compliance feel.
    const localComp = Math.sqrt(bandBRmsSum + 0.04);
    const bodyScale = (0.48 * impGain * invPulseArea) / Math.pow(localComp, 0.55);
    for (let m = this.nBandA; m < this.nModes; m++) {
      this.pulseModeGain[baseGainOff + m] *= bodyScale;
    }

    // Paper 15 §4.1: Hard hits on Rubber or frosted surface fire micro-collision bursts
    // at the 4 dominant modal frequencies within 15 ms after the main pulse.
    const hardness = (this.presetId === 2 ? 0.65 : 0.0) + this.frost * 0.95;
    if (hardness >= 0.35 && impulse >= 1.2 && this.nBandB >= 4) {
      const topModes0 = top0;
      const topModes1 = top1;
      const topModes2 = top2;
      const topModes3 = top3;
      const baseMicroAmp = 0.055 * clamp(hardness, 0.35, 1.0) * impGain;
      const delaysMs0 = 2.8;
      const delaysMs1 = 6.1;
      const delaysMs2 = 9.9;
      const delaysMs3 = 13.7;
      this._scheduleMicro(0, Math.round(delaysMs0 * 0.001 * this.sampleRate), topModes0, baseMicroAmp * 1.0);
      this._scheduleMicro(1, Math.round(delaysMs1 * 0.001 * this.sampleRate), topModes1, baseMicroAmp * 0.72);
      this._scheduleMicro(2, Math.round(delaysMs2 * 0.001 * this.sampleRate), topModes2, baseMicroAmp * 0.50);
      this._scheduleMicro(3, Math.round(delaysMs3 * 0.001 * this.sampleRate), topModes3, baseMicroAmp * 0.34);
    }

    // Sub-bass chest thump driven by Band-A compliance & impulse.
    // On hard hits (impulse >= 2.0 N*s), apply a smooth low-frequency boost up to +12 dB (4.0x)
    // so heavy slams carry unmistakable sub-bass weight while staying safely below 0 dBFS.
    const hardHitNorm = clamp((impulse - 1.5) / 4.5, 0, 1);
    const bassBoost = 1.0 + 3.0 * hardHitNorm * hardHitNorm; // 1.0x (0 dB) .. 4.0x (+12 dB)
    const subDrive =
      Math.min(1.6, Math.sqrt(bandAEnergy + 0.12)) *
      impGain *
      prof.subMix *
      (1.0 - 0.85 * this.frost) *
      0.34 *
      bassBoost *
      invPulseArea;
    this.pulseSubAmp[slot] = subDrive;

    return surfIdx;
  }

  _scheduleMicro(slot, delaySamples, modeIdx, amp) {
    // Deterministic slight sign alternation
    let r = this._microRng;
    r ^= r << 13;
    r ^= r >>> 17;
    r ^= r << 5;
    this._microRng = r >>> 0;
    const sign = (r & 1) ? 1.0 : -1.0;
    this._microActive[slot] = 1;
    this._microDelay[slot] = Math.max(1, delaySamples);
    this._microMode[slot] = modeIdx;
    this._microAmp[slot] = amp * sign;
  }

  /**
   * Render `numFrames` stereo samples into pre-allocated `outL` and `outR`.
   * Strictly zero heap allocations!
   *
   * @param {Float32Array} outL
   * @param {Float32Array} outR
   * @param {number} [numFrames=outL.length]
   */
  processBlock(outL, outR, numFrames = outL.length) {
    if (this._coeffsDirty) {
      this._updateCoefficients();
    }
    const nModes = this.activeModes > 0 ? this.activeModes : this.nModes;
    if (nModes === 0) {
      for (let i = 0; i < numFrames; i++) {
        outL[i] = 0;
        outR[i] = 0;
      }
      return;
    }

    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];
    const wobbleDepth = prof.wobbleDepth * (1.0 - 0.85 * this.frost);
    const nBandA = Math.min(this.nBandA, nModes);

    const x = this.x;
    const y = this.y;
    const c = this.c;
    const s = this.s;
    const pActive = this.pulseActive;
    const pSample = this.pulseSample;
    const pLen = this.pulseLen;
    const pSin = this.pulseSin;
    const pCos = this.pulseCos;
    const pDSin = this.pulseDSin;
    const pDCos = this.pulseDCos;
    const pModeGain = this.pulseModeGain;
    const pSubAmp = this.pulseSubAmp;

    const mActive = this._microActive;
    const mDelay = this._microDelay;
    const mMode = this._microMode;
    const mAmp = this._microAmp;

    const contactDsp = this.contactDsp;
    const cTgt = this.contactTargetGain;
    const cCur = this.contactCurGain;
    const alphaCG = this._alphaContactGain;
    const dampContact = this._contactDampFactor;

    const ceil = this.limiterCeiling;
    const invCeil = 1.0 / ceil;
    const masterGain = this.masterGain;
    const targetPan = this.pan;
    const alphaPan = this._alphaPan;
    let curPan = this._curPan;

    let subX = this.subX;
    let subY = this.subY;
    const subC = this.subC;
    const subS = this.subS;
    let cSubCur = this.contactSubCur;
    const cSubTgt = this.contactSubTarget;
    let dcPrevIn = this._dcPrevIn;
    let dcPrevOut = this._dcPrevOut;
    let wobblePeak = 0.0;
    let contactDampHold = this._contactDampHoldSamples;
    let impactRingHold = this._impactRingHoldSamples;

    // Fast block-level check for active pulses / micro-bursts / continuous contact
    let anyPulse = pActive[0] | pActive[1] | pActive[2] | pActive[3];
    let anyMicro = mActive[0] | mActive[1] | mActive[2] | mActive[3];
    const hasContact = this.continuousContactEnabled && (contactDsp.active || contactDsp.curEnv > 0.0);
    const contactLevel = this.contactLevel;

    // Block-level smooth pan (or per-sample if pan is changing)
    const panChanging = Math.abs(targetPan - curPan) > 1e-4;
    let angle = (curPan + 1.0) * (Math.PI * 0.25);
    let panL = Math.cos(angle) * masterGain;
    let panR = Math.sin(angle) * masterGain;

    for (let n = 0; n < numFrames; n++) {
      let subExc = 0.0;

      // 1a. Active Hertzian contact pulses (zero-trig incremental sin rotation)
      if (anyPulse) {
        let stillPulse = 0;
        for (let slot = 0; slot < MAX_PULSES; slot++) {
          if (pActive[slot] === 0) continue;
          const env = pSin[slot];
          const off = slot * MAX_MODES;
          for (let m = 0; m < nModes; m++) {
            y[m] += pModeGain[off + m] * env;
          }
          subExc += pSubAmp[slot] * env;
          const nextK = pSample[slot] + 1;
          if (nextK >= pLen[slot]) {
            pActive[slot] = 0;
          } else {
            pSample[slot] = nextK;
            const sn = env * pDCos[slot] + pCos[slot] * pDSin[slot];
            const cn = pCos[slot] * pDCos[slot] - env * pDSin[slot];
            pSin[slot] = sn;
            pCos[slot] = cn;
            stillPulse = 1;
          }
        }
        anyPulse = stillPulse;
      }

      // 1b. Hard-hit micro-collision bursts (Paper 15 §4.1)
      if (anyMicro) {
        let stillMicro = 0;
        for (let slot = 0; slot < MAX_MICRO_BURSTS; slot++) {
          if (mActive[slot] === 0) continue;
          const rem = mDelay[slot] - 1;
          if (rem <= 0) {
            const mi = mMode[slot];
            if (mi >= 0 && mi < nModes) {
              y[mi] += mAmp[slot];
            }
            mActive[slot] = 0;
          } else {
            mDelay[slot] = rem;
            stillMicro = 1;
          }
        }
        anyMicro = stillMicro;
      }

      // 1c. Continuous sliding/rolling audio-force through smoothly blended barycentric modal gains
      let asperityDirect = 0.0;
      if (hasContact) {
        const uContact = contactDsp.stepSample() * contactLevel;
        cSubCur += alphaCG * (cSubTgt - cSubCur);
        if (uContact !== 0.0) {
          for (let m = 0; m < nModes; m++) {
            const g = cCur[m] + alphaCG * (cTgt[m] - cCur[m]);
            cCur[m] = g;
            y[m] += g * uContact;
          }
          subExc += cSubCur * uContact;
          // Subtle high-frequency surface micro-asperity shimmer (scales with slide speed, 0 when rolling)
          asperityDirect = uContact * (1.0 - contactDsp.curRollRatio) * 0.022;
        } else {
          for (let m = 0; m < nModes; m++) {
            cCur[m] += alphaCG * (cTgt[m] - cCur[m]);
          }
        }
      }

      // Physical surface contact damping during sliding/rolling and post-contact release
      // (disabled while a free impact is ringing so impacts retain full preset Q!)
      let applyContactDamp = false;
      if (impactRingHold > 0) {
        impactRingHold--;
      } else if (contactDampHold > 0) {
        applyContactDamp = true;
        if (!contactDsp.active) contactDampHold--;
      }

      // 2. Band A: 24 infrasonic structural wobble modes
      let wob = 0.0;
      if (applyContactDamp) {
        for (let m = 0; m < nBandA; m++) {
          const xm = x[m];
          const ym = y[m];
          const cm = c[m];
          const sm = s[m];
          const xn = (cm * xm - sm * ym) * dampContact;
          const yn = (sm * xm + cm * ym) * dampContact;
          x[m] = xn;
          y[m] = yn;
          wob += xn;
        }
      } else {
        for (let m = 0; m < nBandA; m++) {
          const xm = x[m];
          const ym = y[m];
          const cm = c[m];
          const sm = s[m];
          const xn = cm * xm - sm * ym;
          const yn = sm * xm + cm * ym;
          x[m] = xn;
          y[m] = yn;
          wob += xn;
        }
      }
      const absWob = wob < 0 ? -wob : wob;
      if (absWob > wobblePeak) wobblePeak = absWob;

      // 3. Band B: audible spatial modes (modulated subtly by real Band-A body wobble!)
      let body = 0.0;
      if (applyContactDamp) {
        for (let m = nBandA; m < nModes; m++) {
          const xm = x[m];
          const ym = y[m];
          const cm = c[m];
          const sm = s[m];
          const xn = (cm * xm - sm * ym) * dampContact;
          const yn = (sm * xm + cm * ym) * dampContact;
          x[m] = xn;
          y[m] = yn;
          body += xn;
        }
      } else {
        for (let m = nBandA; m < nModes; m++) {
          const xm = x[m];
          const ym = y[m];
          const cm = c[m];
          const sm = s[m];
          const xn = cm * xm - sm * ym;
          const yn = sm * xm + cm * ym;
          x[m] = xn;
          y[m] = yn;
          body += xn;
        }
      }

      // 4. Sub-bass chest thump resonator
      let subXn = subC * subX - subS * subY;
      let subYn = subS * subX + subC * subY + subExc;
      if (applyContactDamp) {
        subXn *= dampContact;
        subYn *= dampContact;
      }
      subX = subXn;
      subY = subYn;

      // Couple Band-A wobble as gentle amplitude undulation on audible modes
      const am = 1.0 + clamp(wob * wobbleDepth, -0.32, 0.32);
      const raw = body * am + subXn + asperityDirect;

      // 1-pole DC blocker (~18 Hz) to keep audio clean of infrasonic DC offset
      const hp = raw - dcPrevIn + 0.9976 * dcPrevOut;
      dcPrevIn = raw;
      dcPrevOut = hp;

      if (panChanging) {
        curPan += alphaPan * (targetPan - curPan);
        angle = (curPan + 1.0) * (Math.PI * 0.25);
        panL = Math.cos(angle) * masterGain;
        panR = Math.sin(angle) * masterGain;
      }

      // Smooth tanh ceiling limiter guaranteeing |sample| < ceiling (< 0 dBFS)
      outL[n] = ceil * Math.tanh(hp * panL * invCeil);
      outR[n] = ceil * Math.tanh(hp * panR * invCeil);
    }

    // Denormal flush once per quantum
    for (let m = 0; m < nModes; m++) {
      if (Math.abs(x[m]) < 1e-18) x[m] = 0;
      if (Math.abs(y[m]) < 1e-18) y[m] = 0;
      if (Math.abs(cCur[m]) < 1e-18) cCur[m] = 0;
    }
    if (Math.abs(subX) < 1e-18) subX = 0;
    if (Math.abs(subY) < 1e-18) subY = 0;
    if (hasContact) contactDsp.flushDenormals();

    this.subX = subX;
    this.subY = subY;
    this.contactSubCur = cSubCur;
    this._curPan = curPan;
    this._dcPrevIn = dcPrevIn;
    this._dcPrevOut = dcPrevOut;
    this._contactDampHoldSamples = contactDampHold;
    this._impactRingHoldSamples = impactRingHold;
    this.lastWobbleLevel = wobblePeak;
  }
}
