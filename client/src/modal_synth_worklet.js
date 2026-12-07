/**
 * Web Audio AudioWorkletProcessor for Boop's Dual-Band Modal Synthesiser
 * (C4 + Paper 15 FoleyAutomatic continuous contact & barycentric gains).
 *
 * Imports the exact same zero-allocation `ModalSynthDSP` core used in offline
 * Node tests. Never hardcodes quantum length (uses `outL.length` per MDN spec)
 * and performs zero heap allocations inside `process()`.
 */

import { ModalSynthDSP } from "./modal_synth_core.js";

/* global AudioWorkletProcessor, registerProcessor, sampleRate */

const BaseProcessor =
  typeof AudioWorkletProcessor !== "undefined"
    ? AudioWorkletProcessor
    : class FallbackProcessor {
        constructor() {
          this.port = { onmessage: null, postMessage() {} };
        }
      };

export class BoopModalWorkletProcessor extends BaseProcessor {
  constructor() {
    super();
    const sr = typeof sampleRate === "number" && sampleRate > 0 ? sampleRate : 48000;
    this.dsp = new ModalSynthDSP(sr);
    this._monoScratch = null;

    this.port.onmessage = (ev) => {
      const msg = ev && ev.data ? ev.data : null;
      if (!msg || !msg.type) return;
      switch (msg.type) {
        case "load_modes":
          if (msg.buffer) {
            this.dsp.loadModes(msg.buffer);
            this.port.postMessage({
              type: "modes_loaded",
              nModes: this.dsp.nModes,
              nSurf: this.dsp.modes ? this.dsp.modes.nSurf : 0,
            });
          }
          break;
        case "set_surface_tris":
          if (msg.tris) {
            const view = msg.tris instanceof Uint32Array ? msg.tris : new Uint32Array(msg.tris);
            this.dsp.setSurfaceTriangles(view, msg.nTris);
          }
          break;
        case "strike":
          this.dsp.strike(msg);
          break;
        case "set_contact":
          this.dsp.setContact(msg);
          break;
        case "set_options":
          if (msg.baryGains !== undefined) this.dsp.baryGainsEnabled = Boolean(msg.baryGains);
          if (msg.continuousContact !== undefined) {
            this.dsp.continuousContactEnabled = Boolean(msg.continuousContact);
            if (!this.dsp.continuousContactEnabled) {
              this.dsp.setContact({ active: false, speed: 0, normalForce: 0 });
            }
          }
          if (msg.activeModes !== undefined) this.dsp.setActiveModes(msg.activeModes);
          if (Number.isFinite(msg.contactLevel)) this.dsp.contactLevel = Math.max(0, Math.min(2, msg.contactLevel));
          break;
        case "set_material":
          this.dsp.setMaterial(msg.presetId);
          break;
        case "set_frost":
          this.dsp.setFrost(msg.value);
          break;
        case "set_stretch":
          this.dsp.setStretch(msg.value);
          break;
        case "set_piece_volume":
          this.dsp.setPieceVolume(msg.value);
          break;
        case "set_pan":
          this.dsp.setPan(msg.value);
          break;
        case "set_gain":
          this.dsp.masterGain = Number.isFinite(msg.value) ? Math.max(0, Math.min(2, msg.value)) : 0.92;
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
  registerProcessor("boop-modal-synth", BoopModalWorkletProcessor);
}
