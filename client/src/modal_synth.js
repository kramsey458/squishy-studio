/**
 * Main-thread wrapper for Boop's Dual-Band Volumetric Modal Synthesiser (C4).
 *
 * Clean API for wiring into `client/src/audio.js` / `main.js`:
 *   - `init(audioCtx, workletUrl?)` -> registers AudioWorkletNode (`boop-modal-synth`)
 *   - `loadModes(urlOrBuffer)` -> fetches or accepts `client/assets/boop_modes.bin`,
 *     transfers a copy to the audio thread and keeps local metadata for fast lookup
 *   - `strike({ pos, vec, impulse, speed, pan, frost, stretch, pieceVolumeRatio, presetId })`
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
    this.ready = false;
    this.workletLoaded = false;

    // Mirror state on main thread for inspection and pre-init buffering
    this.presetId = 1;
    this.frost = 0.0;
    this.stretch = 0.0;
    this.pieceVolumeRatio = 1.0;
    this.pan = 0.0;
    this.gain = 0.92;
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

    // Push any already-loaded modes & state immediately
    if (this._rawModesBuffer) {
      this._postModesToWorklet(this._rawModesBuffer);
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
      this._syncParamsToWorklet();
    }
    return this.modes.header;
  }

  _postModesToWorklet(rawBuf) {
    if (!this.node) return;
    const copy = rawBuf.slice(0);
    this.node.port.postMessage({ type: "load_modes", buffer: copy }, [copy]);
  }

  _syncParamsToWorklet() {
    if (!this.node) return;
    this.node.port.postMessage({ type: "set_material", presetId: this.presetId });
    this.node.port.postMessage({ type: "set_frost", value: this.frost });
    this.node.port.postMessage({ type: "set_stretch", value: this.stretch });
    this.node.port.postMessage({ type: "set_piece_volume", value: this.pieceVolumeRatio });
    this.node.port.postMessage({ type: "set_pan", value: this.pan });
    this.node.port.postMessage({ type: "set_gain", value: this.gain });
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
   * Render a scripted sequence of strikes offline via `ModalSynthDSP` (exact same
   * DSP as the AudioWorklet) into stereo Float32Arrays.
   *
   * @param {Array<{ timeSec: number, strike: Parameters<ModalSynthDSP["strike"]>[0] }>} events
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
        dsp.strike(sorted[evIdx].strike);
        evIdx++;
      }
      dsp.processBlock(blkL, blkR, len);
      left.set(blkL.subarray(0, len), pos);
      right.set(blkR.subarray(0, len), pos);
    }
    return { left, right, sampleRate };
  }
}
