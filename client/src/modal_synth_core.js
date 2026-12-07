/**
 * Dual-Band Volumetric Modal Synthesis DSP Core (C4).
 *
 * Pure zero-allocation ES module imported identically by:
 *   1. `client/src/modal_synth_worklet.js` (Web Audio AudioWorkletProcessor)
 *   2. Node offline audio verification & WAV rendering tests
 *
 * Implements:
 * - BMOD v1 binary parser (produced by `assets/boop/build_modes.py`)
 * - Spatial 3D directional impulse projection: g_m = dot(vec, Phi[v*, m]) * amp
 * - Band A (24 exact structural wobble modes, 3..21 Hz) -> AM/FM wobble modulator + chest sub-thump
 * - Band B (40 log-spaced audible modes, 65..840 Hz) -> coupled-form IIR resonator bank
 * - Unconditionally stable 2x2 rotation resonators allowing audio-rate pitch sweeps
 * - Live material preset sqrt(E), frost ice-chime stiffening & Q boost, stretch stiffening,
 *   and Weyl torn-piece volume pitch shift (V_piece / V_0)^(-1/3)
 * - Zero heap allocations inside processBlock() and strike()
 * - Strict soft-ceiling tanh limiter (|out| < 0.88, < -1.1 dBFS) and denormal flushing
 */

export const BMOD_MAGIC = 0x444f4d42; // "BMOD" little-endian
export const BMOD_VERSION = 1;
export const MAX_MODES = 64;
const MAX_PULSES = 4;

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
 * Zero-allocation coupled-form Dual-Band Modal Synthesis DSP engine.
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
    this.nBandA = 0;
    this.nBandB = 0;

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

    // Pre-allocated 4-slot Hertzian contact pulse bank (allows overlapping hits without GC)
    this.pulseActive = new Uint8Array(MAX_PULSES);
    this.pulseSample = new Int32Array(MAX_PULSES);
    this.pulseLen = new Int32Array(MAX_PULSES);
    this.pulseModeGain = new Float32Array(MAX_PULSES * MAX_MODES);
    this.pulseSubAmp = new Float32Array(MAX_PULSES);
    this._nextPulseSlot = 0;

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
    this.nBandA = Math.min(count, parsed.nBandA | 0);
    this.nBandB = Math.max(0, count - this.nBandA);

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

  /** Clear all active resonator energy without releasing buffers. */
  reset() {
    this.x.fill(0);
    this.y.fill(0);
    this.pulseActive.fill(0);
    this.pulseSample.fill(0);
    this.pulseLen.fill(0);
    this.pulseModeGain.fill(0);
    this.pulseSubAmp.fill(0);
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
    this._coeffsDirty = true;
  }

  /** @param {number} frost [0, 1] */
  setFrost(frost) {
    this.frost = clamp(finiteOr(frost, 0), 0, 1);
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
      const qm = Math.max(1.2, (isBandA ? qA : qBBase) * viscFactor);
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
   * @returns {number} Surface vertex index excited (-1 if no modes loaded)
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
    const surfIdx =
      Number.isInteger(params.surfIdx) && params.surfIdx >= 0 && params.surfIdx < modes.nSurf
        ? params.surfIdx
        : findNearestSurfaceVertex(modes, params.pos);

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

    const baseGainOff = slot * MAX_MODES;
    const phiBase = surfIdx * modes.nModes * 3;
    const phiI8 = modes.phiI8;
    const modeScale = modes.modeScale;
    const brightTilt = prof.brightTilt * (1.0 + 1.4 * this.frost) * Math.pow(speedFactor, 0.35);

    let bandAEnergy = 0.0;
    let bandBRmsSum = 0.0;
    for (let m = 0; m < this.nModes; m++) {
      const po = phiBase + m * 3;
      const sc = modeScale[m] * (1.0 / 127.0);
      const proj = (phiI8[po] * vx + phiI8[po + 1] * vy + phiI8[po + 2] * vz) * sc;
      if (this.band[m] === 0) {
        const gA = proj * impGain * this.radWeight[m] * 0.16 * invPulseArea;
        this.pulseModeGain[baseGainOff + m] = gA;
        bandAEnergy += proj * proj;
      } else {
        const fRatio = Math.max(1.0, this.f0[m] / 120.0);
        const tilt = Math.pow(fRatio, clamp(brightTilt - 1.0, -0.75, 0.65));
        const rawB = proj * this.radWeight[m] * tilt;
        this.pulseModeGain[baseGainOff + m] = rawB;
        bandBRmsSum += rawB * rawB;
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
    const nModes = this.nModes;
    if (nModes === 0) {
      for (let i = 0; i < numFrames; i++) {
        outL[i] = 0;
        outR[i] = 0;
      }
      return;
    }

    const prof = MODAL_PRESETS[this.presetId] || MODAL_PRESETS[1];
    const wobbleDepth = prof.wobbleDepth * (1.0 - 0.85 * this.frost);
    const nBandA = this.nBandA;

    const x = this.x;
    const y = this.y;
    const c = this.c;
    const s = this.s;
    const pActive = this.pulseActive;
    const pSample = this.pulseSample;
    const pLen = this.pulseLen;
    const pModeGain = this.pulseModeGain;
    const pSubAmp = this.pulseSubAmp;

    // Constant-power stereo pan
    const angle = (this.pan + 1.0) * (Math.PI * 0.25);
    const panL = Math.cos(angle) * this.masterGain;
    const panR = Math.sin(angle) * this.masterGain;
    const ceil = this.limiterCeiling;
    const invCeil = 1.0 / ceil;

    let subX = this.subX;
    let subY = this.subY;
    const subC = this.subC;
    const subS = this.subS;
    let dcPrevIn = this._dcPrevIn;
    let dcPrevOut = this._dcPrevOut;
    let wobblePeak = 0.0;

    for (let n = 0; n < numFrames; n++) {
      // 1. Evaluate active Hertzian contact pulses & inject into resonator velocities
      let subExc = 0.0;
      for (let slot = 0; slot < MAX_PULSES; slot++) {
        if (pActive[slot] === 0) continue;
        const k = pSample[slot];
        const len = pLen[slot];
        const env = Math.sin((Math.PI * (k + 0.5)) / len);
        const off = slot * MAX_MODES;
        for (let m = 0; m < nModes; m++) {
          y[m] += pModeGain[off + m] * env;
        }
        subExc += pSubAmp[slot] * env;
        if (k + 1 >= len) {
          pActive[slot] = 0;
        } else {
          pSample[slot] = k + 1;
        }
      }

      // 2. Band A: 24 infrasonic structural wobble modes
      let wob = 0.0;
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
      const absWob = wob < 0 ? -wob : wob;
      if (absWob > wobblePeak) wobblePeak = absWob;

      // 3. Band B: 40 audible spatial modes (modulated subtly by real Band-A body wobble!)
      let body = 0.0;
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

      // 4. Sub-bass chest thump resonator
      const subXn = subC * subX - subS * subY;
      const subYn = subS * subX + subC * subY + subExc;
      subX = subXn;
      subY = subYn;

      // Couple Band-A wobble as gentle amplitude undulation on audible modes
      const am = 1.0 + clamp(wob * wobbleDepth, -0.32, 0.32);
      const raw = body * am + subXn;

      // 1-pole DC blocker (~18 Hz) to keep audio clean of infrasonic DC offset
      const hp = raw - dcPrevIn + 0.9976 * dcPrevOut;
      dcPrevIn = raw;
      dcPrevOut = hp;

      // Smooth tanh ceiling limiter guaranteeing |sample| < ceiling (< 0 dBFS)
      const limitedL = ceil * Math.tanh(hp * panL * invCeil);
      const limitedR = ceil * Math.tanh(hp * panR * invCeil);
      outL[n] = limitedL;
      outR[n] = limitedR;
    }

    // Denormal flush once per quantum
    for (let m = 0; m < nModes; m++) {
      if (Math.abs(x[m]) < 1e-18) x[m] = 0;
      if (Math.abs(y[m]) < 1e-18) y[m] = 0;
    }
    if (Math.abs(subX) < 1e-18) subX = 0;
    if (Math.abs(subY) < 1e-18) subY = 0;

    this.subX = subX;
    this.subY = subY;
    this._dcPrevIn = dcPrevIn;
    this._dcPrevOut = dcPrevOut;
    this.lastWobbleLevel = wobblePeak;
  }
}
