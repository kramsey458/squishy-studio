/**
 * Web Audio AudioWorkletProcessor for Boop's Physical Vocal-Tract Synth (C6).
 *
 * Imports the exact same zero-allocation `VocalTractDSP` core used in offline
 * Node tests. Honors dynamic quantum sizes (`outL.length`) with zero heap
 * allocations inside `process()`.
 */

import { VocalTractDSP } from "./vocal_tract.js";

/* global AudioWorkletProcessor, registerProcessor, sampleRate */

const BaseProcessor =
  typeof AudioWorkletProcessor !== "undefined"
    ? AudioWorkletProcessor
    : class FallbackProcessor {
        constructor() {
          this.port = { onmessage: null, postMessage() {} };
        }
      };

export class BoopVocalTractWorkletProcessor extends BaseProcessor {
  constructor() {
    super();
    const sr = typeof sampleRate === "number" && sampleRate > 0 ? sampleRate : 48000;
    this.dsp = new VocalTractDSP(sr);
    this._monoScratch = null;

    this.port.onmessage = (ev) => {
      const msg = ev && ev.data ? ev.data : null;
      if (!msg || !msg.type) return;
      switch (msg.type) {
        case "control":
          this.dsp.setControl(msg);
          break;
        case "set_gain":
          this.dsp.masterGain = Number.isFinite(msg.value) ? Math.max(0, Math.min(2, msg.value)) : 0.72;
          break;
        case "reset":
          this.dsp.reset();
          break;
        default:
          break;
      }
    };
  }

  /**
   * AudioWorklet render quantum callback. Zero heap allocations.
   * @param {Float32Array[][]} _inputs
   * @param {Float32Array[][]} outputs
   * @returns {boolean}
   */
  process(_inputs, outputs) {
    const outBus = outputs && outputs[0];
    if (!outBus || outBus.length === 0) return true;
    const outL = outBus[0];
    if (!outL) return true;
    const n = outL.length;
    let outR = outBus.length > 1 && outBus[1] ? outBus[1] : null;
    if (!outR) {
      if (!this._monoScratch || this._monoScratch.length < n) {
        this._monoScratch = new Float32Array(n);
      }
      outR = this._monoScratch;
    }
    this.dsp.processBlock(outL, outR, n);
    return true;
  }
}

if (typeof registerProcessor === "function") {
  registerProcessor("boop-vocal-tract", BoopVocalTractWorkletProcessor);
}
