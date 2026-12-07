/**
 * The Range's few sounds (docs/RANGE.md section 9, proof 3): each one tied to what the player did,
 * short, low and soft (the owner's rule: crisp, not spammy). They go through the sound engine's
 * compressor, so the master volume and the mute apply. Boop's own hits keep their contact sounds.
 *
 * - launch: the Sling's band (a soft low thwip) or the Spring Cannon (a short thump);
 * - break: a barrier gives way (a noise crunch tuned by its material);
 * - bell: the bell rings (two soft partials that fade in about a second);
 * - ko: a knock-out (two falling tones); pop: a limb pop (one quick pop);
 * - clear: the stage is cleared (two rising notes).
 */

const LEVEL = 0.22;
const BREAK_TONE = Object.freeze({ glass: 3200, cardboard: 700, wood: 1100, brick: 520 });

export class RangeSound {
  /** @param {any} audio  the page's AudioManager (client/src/audio.js) */
  constructor(audio) {
    this.audio = audio;
    this._last = new Map();
    this._noise = null;
  }

  _bus() {
    const a = this.audio;
    if (!a || !a.ctx || !a.unlocked || !a.synth) return null;
    return { ctx: a.ctx, out: a.synth.compressor || a.synth.masterGain || a.ctx.destination };
  }

  /** At most one sound of a kind in ``gap`` seconds. */
  _gate(kind, gap) {
    const now = performance.now() / 1000;
    if (now - (this._last.get(kind) ?? -1e9) < gap) return false;
    this._last.set(kind, now);
    return true;
  }

  _noiseBuffer(ctx) {
    if (this._noise && this._noise.sampleRate === ctx.sampleRate) return this._noise;
    const n = Math.floor(ctx.sampleRate * 0.4);
    const buf = ctx.createBuffer(1, n, ctx.sampleRate);
    const d = buf.getChannelData(0);
    let seed = 12345;
    for (let i = 0; i < n; i++) {
      seed = (seed * 1103515245 + 12345) & 0x7fffffff;
      d[i] = (seed / 0x7fffffff) * 2 - 1;
    }
    this._noise = buf;
    return buf;
  }

  _tone(b, t, f0, f1, dur, level, type = "sine") {
    const { ctx, out } = b;
    const o = ctx.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(f0, t);
    o.frequency.exponentialRampToValueAtTime(Math.max(20, f1), t + dur);
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(level, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g);
    g.connect(out);
    o.start(t);
    o.stop(t + dur + 0.02);
  }

  _noiseHit(b, t, freq, q, dur, level) {
    const { ctx, out } = b;
    const src = ctx.createBufferSource();
    src.buffer = this._noiseBuffer(ctx);
    const f = ctx.createBiquadFilter();
    f.type = "bandpass";
    f.frequency.setValueAtTime(freq, t);
    f.Q.value = q;
    const g = ctx.createGain();
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(level, t + 0.004);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    src.connect(f);
    f.connect(g);
    g.connect(out);
    src.start(t);
    src.stop(t + dur + 0.02);
  }

  launch(launcher, pull) {
    const b = this._bus();
    if (!b || !this._gate("launch", 0.2)) return;
    const t = b.ctx.currentTime;
    const p = Math.max(0.2, Math.min(1, pull));
    if (launcher === "cannon") {
      this._tone(b, t, 120, 48, 0.16, LEVEL * (0.7 + 0.5 * p));
      this._noiseHit(b, t, 900, 0.8, 0.05, LEVEL * 0.35);
    } else {
      this._tone(b, t, 180 + 120 * p, 90, 0.12, LEVEL * 0.55, "triangle");
    }
  }

  breakBarrier(mat) {
    const b = this._bus();
    if (!b || !this._gate("break", 0.15)) return;
    const t = b.ctx.currentTime;
    const f = BREAK_TONE[mat] ?? 800;
    this._noiseHit(b, t, f, 1.1, 0.26, LEVEL * 0.9);
    this._noiseHit(b, t + 0.03, f * 0.55, 1.4, 0.18, LEVEL * 0.45);
    if (mat === "glass") this._tone(b, t, 4200, 3600, 0.25, LEVEL * 0.12);
  }

  bell(strength) {
    const b = this._bus();
    if (!b || !this._gate("bell", 0.3)) return;
    const t = b.ctx.currentTime;
    const k = Math.max(0.35, Math.min(1, strength));
    this._tone(b, t, 660, 655, 1.1, LEVEL * 0.45 * k);
    this._tone(b, t, 1585, 1580, 0.7, LEVEL * 0.18 * k);
  }

  ko() {
    const b = this._bus();
    if (!b || !this._gate("ko", 0.5)) return;
    const t = b.ctx.currentTime;
    this._tone(b, t, 520, 300, 0.14, LEVEL * 0.6, "triangle");
    this._tone(b, t + 0.13, 390, 210, 0.2, LEVEL * 0.5, "triangle");
  }

  pop() {
    const b = this._bus();
    if (!b || !this._gate("pop", 0.3)) return;
    const t = b.ctx.currentTime;
    this._tone(b, t, 640, 190, 0.07, LEVEL * 0.7);
  }

  clear() {
    const b = this._bus();
    if (!b || !this._gate("clear", 1.0)) return;
    const t = b.ctx.currentTime;
    this._tone(b, t, 523, 523, 0.14, LEVEL * 0.4, "triangle");
    this._tone(b, t + 0.12, 784, 784, 0.22, LEVEL * 0.4, "triangle");
  }
}
