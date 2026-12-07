/**
 * Main-thread wrapper for Boop's Dual-Band Volumetric Modal Synthesiser
 * (C4 + Paper 15 FoleyAutomatic continuous sliding/rolling & barycentric gains).
 *
 * Clean API for wiring into `client/src/audio.js` / `main.js`:
 *   - `init(audioCtx, workletUrl?)` -> registers AudioWorkletNode (`boop-modal-synth`)
 *   - `loadModes(urlOrBuffer)` -> fetches or accepts `client/assets/boop_modes.bin`,
 *     transfers a copy to the audio thread and keeps local metadata for fast lookup
 *   - `setSurfaceTriangles(tris, nTris)` -> supplies surface triangles for exact barycentric gains
 *   - `strike({ pos, vec, impulse, speed, pan, frost, stretch, pieceVolumeRatio, presetId })`
 *   - `setContact({ active, pos, vec, speed, normalForce, rollRatio, roughness, pan, presetId, frost })`
 *   - `setOptions({ baryGains, continuousContact, activeModes })`
 *   - `setMaterial(presetId)`, `setFrost(v)`, `setStretch(v)`, `setPieceVolume(ratio)`, `setPan(p)`
 *   - `connect(dest)`, `disconnect()`, `reset()`
 *   - `renderOffline(scriptEvents, durationSec, sampleRate)` -> renders directly through
 *     `ModalSynthDSP` in Node or browser without requiring AudioWorklet support
 */

import { ModalSynthDSP, parseModesBinary } from "./modal_synth_core.js";

export class ModalSynth {
  /**
   * @param {{ sampleRate?: number, workletUrl?: string }} [opts]
   */
  constructor(opts = {}) {
    this.sampleRate = opts.sampleRate || 48000;
    this.workletUrl = opts.workletUrl || new URL("./modal_synth_worklet.js", import.meta.url).href;

    /** @type {BaseAudioContext | null} */
    this.ctx = null;
    /** @type {AudioWorkletNode | null} */
    this.node = null;
    /** @type {GainNode | null} */
    this.output = null;

    this.modes = null;
    this._rawModesBuffer = null;
    this._surfaceTris = null;
    this._surfaceNTris = 0;
    this.ready = false;
    this.workletLoaded = false;

    // Mirror state on main thread for inspection and pre-init buffering
    this.presetId = 1;
    this.frost = 0.0;
    this.stretch = 0.0;
    this.pieceVolumeRatio = 1.0;
    this.pan = 0.0;
    this.gain = 0.92;
    this.baryGains = true;
    this.continuousContact = true;
    /** Linear level of the sliding/rolling texture only (0..2) */
    this.contactLevel = 1.0;
  }

  /**
   * Attach to an AudioContext and load the AudioWorklet module.
   *
   * @param {BaseAudioContext} audioCtx
   * @param {string} [workletUrl]
   */
  async init(audioCtx, workletUrl = this.workletUrl) {
    this.ctx = audioCtx;
    this.sampleRate = audioCtx.sampleRate || this.sampleRate;
    this.output = audioCtx.createGain();
    this.output.gain.value = 1.0;

    if (!audioCtx.audioWorklet || typeof AudioWorkletNode === "undefined") {
      this.workletLoaded = false;
      return false;
    }

    await audioCtx.audioWorklet.addModule(workletUrl);
    this.node = new AudioWorkletNode(audioCtx, "boop-modal-synth", {
      numberOfInputs: 0,
      numberOfOutputs: 1,
      outputChannelCount: [2],
    });
    this.node.connect(this.output);
    this.workletLoaded = true;

    // Push any already-loaded modes, surface triangles & state immediately
    if (this._rawModesBuffer) {
      this._postModesToWorklet(this._rawModesBuffer);
    }
    if (this._surfaceTris && this._surfaceNTris > 0) {
      this._postSurfaceTrisToWorklet(this._surfaceTris, this._surfaceNTris);
    }
    this._syncParamsToWorklet();
    return true;
  }

  /**
   * Load `boop_modes.bin` from a URL string or directly from an ArrayBuffer / Uint8Array.
   *
   * @param {string | ArrayBuffer | ArrayBufferView} urlOrBuffer
   */
  async loadModes(urlOrBuffer) {
    let rawBuf;
    if (typeof urlOrBuffer === "string") {
      const resp = await fetch(urlOrBuffer);
      if (!resp.ok) {
        throw new Error(`Failed to fetch modal table (${resp.status}): ${urlOrBuffer}`);
      }
      rawBuf = await resp.arrayBuffer();
    } else if (urlOrBuffer instanceof ArrayBuffer) {
      rawBuf = urlOrBuffer;
    } else if (ArrayBuffer.isView(urlOrBuffer)) {
      rawBuf = urlOrBuffer.buffer.slice(
        urlOrBuffer.byteOffset,
        urlOrBuffer.byteOffset + urlOrBuffer.byteLength
      );
    } else {
      throw new TypeError("loadModes expects a URL string, ArrayBuffer, or TypedArray");
    }

    this._rawModesBuffer = rawBuf;
    this.modes = parseModesBinary(rawBuf);
    this.ready = true;

    if (this.node) {
      this._postModesToWorklet(rawBuf);
      if (this._surfaceTris && this._surfaceNTris > 0) {
        this._postSurfaceTrisToWorklet(this._surfaceTris, this._surfaceNTris);
      }
      this._syncParamsToWorklet();
    }
    return this.modes.header;
  }

  /**
   * Supply surface triangles (`TOPOLOGY.tri`) for exact triangle-barycentric gain lookup.
   * @param {Uint32Array | Int32Array | number[]} tris
   * @param {number} [nTris]
   */
  setSurfaceTriangles(tris, nTris) {
    if (!tris || tris.length < 3) return;
    const count = nTris != null ? (nTris | 0) : Math.floor(tris.length / 3);
    const copy = new Uint32Array(count * 3);
    for (let i = 0; i < count * 3; i++) copy[i] = tris[i] >>> 0;
    this._surfaceTris = copy;
    this._surfaceNTris = count;
    if (this.node) {
      this._postSurfaceTrisToWorklet(copy, count);
    }
  }

  _postModesToWorklet(rawBuf) {
    if (!this.node) return;
    const copy = rawBuf.slice(0);
    this.node.port.postMessage({ type: "load_modes", buffer: copy }, [copy]);
  }

  _postSurfaceTrisToWorklet(tris, nTris) {
    if (!this.node) return;
    const copy = tris.slice(0);
    this.node.port.postMessage({ type: "set_surface_tris", tris: copy.buffer, nTris }, [copy.buffer]);
  }

  _syncParamsToWorklet() {
    if (!this.node) return;
    this.node.port.postMessage({ type: "set_material", presetId: this.presetId });
    this.node.port.postMessage({ type: "set_frost", value: this.frost });
    this.node.port.postMessage({ type: "set_stretch", value: this.stretch });
    this.node.port.postMessage({ type: "set_piece_volume", value: this.pieceVolumeRatio });
    this.node.port.postMessage({ type: "set_pan", value: this.pan });
    this.node.port.postMessage({ type: "set_gain", value: this.gain });
    this.node.port.postMessage({
      type: "set_options",
      baryGains: this.baryGains,
      continuousContact: this.continuousContact,
      contactLevel: this.contactLevel,
    });
  }

  /**
   * Excite the modal resonator bank from an impact / poke / tear event.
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
   */
  strike(params = {}) {
    if (params.presetId !== undefined) this.presetId = params.presetId | 0;
    if (params.frost !== undefined) this.frost = params.frost;
    if (params.stretch !== undefined) this.stretch = params.stretch;
    if (params.pieceVolumeRatio !== undefined) this.pieceVolumeRatio = params.pieceVolumeRatio;
    if (params.pan !== undefined) this.pan = params.pan;

    if (!this.node) return false;
    this.node.port.postMessage({
      type: "strike",
      pos: params.pos ? [params.pos[0], params.pos[1], params.pos[2]] : undefined,
      vec: params.vec ? [params.vec[0], params.vec[1], params.vec[2]] : undefined,
      surfIdx: params.surfIdx,
      impulse: params.impulse,
      speed: params.speed,
      pan: params.pan,
      frost: params.frost,
      stretch: params.stretch,
      pieceVolumeRatio: params.pieceVolumeRatio,
      presetId: params.presetId,
    });
    return true;
  }

  /**
   * Update continuous sliding / rolling contact excitation (Paper 15 §4.2–4.3).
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
    if (!this.node) return false;
    this.node.port.postMessage({
      type: "set_contact",
      active: Boolean(params.active),
      pos: params.pos ? [params.pos[0], params.pos[1], params.pos[2]] : undefined,
      vec: params.vec ? [params.vec[0], params.vec[1], params.vec[2]] : undefined,
      speed: params.speed,
      normalForce: params.normalForce,
      rollRatio: params.rollRatio,
      roughness: params.roughness,
      pan: params.pan,
      presetId: params.presetId,
      frost: params.frost,
    });
    return true;
  }

  /**
   * Toggle Paper 15 options (barycentric gains, continuous contact, active mode budget).
   * @param {{ baryGains?: boolean, continuousContact?: boolean, activeModes?: number, contactLevel?: number }} opts
   */
  setOptions(opts = {}) {
    if (opts.baryGains !== undefined) this.baryGains = Boolean(opts.baryGains);
    if (opts.continuousContact !== undefined) this.continuousContact = Boolean(opts.continuousContact);
    if (Number.isFinite(opts.contactLevel)) this.contactLevel = Math.max(0, Math.min(2, opts.contactLevel));
    this.node?.port.postMessage({
      type: "set_options",
      baryGains: this.baryGains,
      continuousContact: this.continuousContact,
      activeModes: opts.activeModes,
      contactLevel: this.contactLevel,
    });
  }

  /** @param {number} presetId */
  setMaterial(presetId) {
    this.presetId = presetId | 0;
    this.node?.port.postMessage({ type: "set_material", presetId: this.presetId });
  }

  /** @param {number} value [0, 1] */
  setFrost(value) {
    this.frost = value;
    this.node?.port.postMessage({ type: "set_frost", value });
  }

  /** @param {number} value [0, 1.5] */
  setStretch(value) {
    this.stretch = value;
    this.node?.port.postMessage({ type: "set_stretch", value });
  }

  /** @param {number} ratio V_piece / V_0 */
  setPieceVolume(ratio) {
    this.pieceVolumeRatio = ratio;
    this.node?.port.postMessage({ type: "set_piece_volume", value: ratio });
  }

  /** @param {number} pan [-1, 1] */
  setPan(pan) {
    this.pan = pan;
    this.node?.port.postMessage({ type: "set_pan", value: pan });
  }

  /** @param {number} value [0, 2] */
  setGain(value) {
    this.gain = value;
    this.node?.port.postMessage({ type: "set_gain", value });
  }

  reset() {
    this.node?.port.postMessage({ type: "reset" });
  }

  /** @param {AudioNode} dest */
  connect(dest) {
    if (this.output && dest) {
      this.output.connect(dest);
    }
  }

  disconnect() {
    try {
      this.output?.disconnect();
    } catch {
      // ignore
    }
  }

  /**
   * Render a scripted sequence of strikes and/or contact updates offline via
   * `ModalSynthDSP` (exact same DSP as the AudioWorklet) into stereo Float32Arrays.
   *
   * @param {Array<{ timeSec: number, strike?: any, contact?: any }>} events
   * @param {number} durationSec
   * @param {number} [sampleRate=48000]
   * @param {number} [blockSize=128]
   */
  renderOffline(events, durationSec, sampleRate = this.sampleRate, blockSize = 128) {
    if (!this.modes) {
      throw new Error("ModalSynth.renderOffline requires loadModes() first");
    }
    const dsp = new ModalSynthDSP(sampleRate);
    dsp.loadModes(this.modes);
    if (this._surfaceTris && this._surfaceNTris > 0) {
      dsp.setSurfaceTriangles(this._surfaceTris, this._surfaceNTris);
    }
    dsp.baryGainsEnabled = this.baryGains;
    dsp.continuousContactEnabled = this.continuousContact;
    dsp.contactLevel = this.contactLevel;
    dsp.setMaterial(this.presetId);
    dsp.setFrost(this.frost);
    dsp.setStretch(this.stretch);
    dsp.setPieceVolume(this.pieceVolumeRatio);
    dsp.setPan(this.pan);
    dsp.masterGain = this.gain;

    const totalSamples = Math.max(blockSize, Math.ceil(durationSec * sampleRate));
    const left = new Float32Array(totalSamples);
    const right = new Float32Array(totalSamples);
    const blkL = new Float32Array(blockSize);
    const blkR = new Float32Array(blockSize);

    const sorted = events.slice().sort((a, b) => a.timeSec - b.timeSec);
    let evIdx = 0;

    for (let pos = 0; pos < totalSamples; pos += blockSize) {
      const len = Math.min(blockSize, totalSamples - pos);
      const tEnd = (pos + len) / sampleRate;
      while (evIdx < sorted.length && sorted[evIdx].timeSec < tEnd) {
        const item = sorted[evIdx];
        if (item.strike) dsp.strike(item.strike);
        if (item.contact) dsp.setContact(item.contact);
        evIdx++;
      }
      dsp.processBlock(blkL, blkR, len);
      left.set(blkL.subarray(0, len), pos);
      right.set(blkR.subarray(0, len), pos);
    }
    return { left, right, sampleRate };
  }
}
