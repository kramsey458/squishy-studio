/**
 * The Range's few sounds (docs/RANGE.md section 9, proof 3): each one tied to what the player did,
 * short, low and soft (the owner's rule: crisp, not spammy). They go through the sound engine's
 * compressor, so the master volume and the mute apply. Boop's own hits keep their contact sounds.
 *
 * - launch: the Sling's band (a soft low thwip) or the Spring Cannon (a short thump);
 * - break: a barrier gives way (a crunch of its material over a short low thump);
 * - bell: the bell rings (two soft partials that fade in about a second);
 * - ko: a knock-out (two falling tones); pop: a limb pop (one quick pop);
 * - clear: the stage is cleared (two rising notes).
 *
 * On the Range these sounds are in front: Boop's contact sounds pass a gate (one landing thump,
 * at most two fading bounces, client/src/range_logic.js RangeContactGate) and the air is low.
 * Each sound takes a slot of the engine's budget (SoundSynth.claimStart), so the starts of a
 * second stay countable and the contacts give way to them.
 */

const LEVEL = 0.42;
// The crunch of each material: the band of its noise (Hz), its length (s), its Q, and the thump under it
const BREAK = Object.freeze({
  glass: { f: 3400, dur: 0.3, q: 0.9, thump: 0.55, ping: [4300, 3700] },
  cardboard: { f: 650, dur: 0.2, q: 1.3, thump: 0.8 },
  wood: { f: 1250, dur: 0.18, q: 1.6, thump: 0.9, crack: 2600 },
  brick: { f: 480, dur: 0.32, q: 0.8, thump: 1.0 },
});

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

  /** At most one sound of a kind in ``gap`` seconds. A sound that starts takes a slot of the budget. */
  _gate(kind, gap) {
    const now = performance.now() / 1000;
    if (now - (this._last.get(kind) ?? -1e9) < gap) return false;
    this._last.set(kind, now);
    const a = this.audio;
    if (a?.ctx && a.synth?.claimStart) a.synth.claimStart(`range_${kind}`, a.ctx.currentTime);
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
    if (!b || !this._gate("break", 0.12)) return;
    const t = b.ctx.currentTime;
    const m = BREAK[mat] || BREAK.brick;
    // The low thump: the barrier's mass giving way
    this._tone(b, t, 110, 42, 0.2, LEVEL * m.thump);
    // The crunch of the material: a bright attack, then a lower body
    this._noiseHit(b, t, m.f, m.q, m.dur, LEVEL * 1.1);
    this._noiseHit(b, t + 0.025, m.f * 0.5, m.q * 1.2, m.dur * 0.7, LEVEL * 0.55);
    if (m.crack) this._noiseHit(b, t, m.crack, 4.0, 0.05, LEVEL * 0.6);
    if (m.ping) this._tone(b, t + 0.01, m.ping[0], m.ping[1], 0.28, LEVEL * 0.14);
  }

  /**
   * The wrecking courses (client/src/wreck_view.js): one short sound for a group of breaks.
   * ``kind``: "break" (a crunch of ``mat``), "burst" (a barrel: a soft low pop) or "fall" (a block
   * that topples whole: a low knock). ``k`` (0..1) sets its level: a chain does not get louder,
   * it only gets more sounds, at most one each 0.16 s.
   */
  wreck(kind, mat, k = 1) {
    const b = this._bus();
    if (!b || !this._gate("wreck", 0.16)) return;
    const t = b.ctx.currentTime;
    const lv = LEVEL * Math.max(0.3, Math.min(1, k));
    if (kind === "burst") {
      this._tone(b, t, 150, 55, 0.18, lv * 0.9);
      this._noiseHit(b, t, 900, 0.7, 0.12, lv * 0.6);
      return;
    }
    if (kind === "fall") {
      this._tone(b, t, 95, 45, 0.2, lv * 0.8);
      this._noiseHit(b, t, 380, 0.9, 0.1, lv * 0.35);
      return;
    }
    const m = BREAK[mat === "crate" ? "cardboard" : mat === "barrel" ? "wood" : mat] || BREAK.brick;
    this._tone(b, t, 110, 42, 0.16, lv * m.thump * 0.8);
    this._noiseHit(b, t, m.f, m.q, m.dur * 0.8, lv);
    if (m.crack) this._noiseHit(b, t, m.crack, 4.0, 0.04, lv * 0.5);
    if (m.ping) this._tone(b, t + 0.01, m.ping[0], m.ping[1], 0.2, lv * 0.12);
  }

  bell(strength) {
    const b = this._bus();
    if (!b || !this._gate("bell", 0.3)) return;
    const t = b.ctx.currentTime;
    const k = Math.max(0.35, Math.min(1, strength));
    this._tone(b, t, 660, 655, 1.1, LEVEL * 0.45 * k);
    this._tone(b, t, 1585, 1580, 0.7, LEVEL * 0.18 * k);
  }

  /**
   * The toy box (client/src/toybox.js): ``place`` is a soft, low wooden knock when a toy goes down.
   * One short sound, no tune.
   */
  toy(kind) {
    const b = this._bus();
    if (!b || !this._gate(`toy_${kind}`, 0.12)) return;
    const t = b.ctx.currentTime;
    if (kind === "place") {
      this._tone(b, t, 150, 85, 0.07, LEVEL * 0.32, "triangle");
      this._noiseHit(b, t, 700, 1.5, 0.03, LEVEL * 0.18);
    } else if (kind === "pop") {
      // The balloons pop: one short, dry snap (not a bang)
      this._noiseHit(b, t, 1800, 2.2, 0.04, LEVEL * 0.3);
      this._tone(b, t, 240, 120, 0.05, LEVEL * 0.12, "triangle");
    } else if (kind === "burn") {
      // The rocket lights: a low, soft rush that fades with the burn
      this._noiseHit(b, t, 320, 0.8, 0.5, LEVEL * 0.26);
      this._tone(b, t, 70, 55, 0.35, LEVEL * 0.16);
    }
  }

  /**
   * Boop's acts (act_fx.js). ``ready``: a pose is deep enough for a pop, one soft tick. ``kick``:
   * the pop itself, a short springy thump, louder and higher with its strength (0..1).
   */
  act(kind, strength = 0.5) {
    const b = this._bus();
    if (!b || !this._gate(`act_${kind}`, kind === "kick" ? 0.1 : 0.3)) return;
    const t = b.ctx.currentTime;
    const k = Math.max(0, Math.min(1, Number(strength) || 0));
    if (kind === "kick") {
      this._tone(b, t, 120 + 50 * k, 250 + 130 * k, 0.085, LEVEL * (0.3 + 0.38 * k), "triangle");
      this._noiseHit(b, t, 620, 1.1, 0.03, LEVEL * (0.1 + 0.14 * k));
    } else {
      this._tone(b, t, 300, 372, 0.04, LEVEL * 0.1, "triangle");
    }
  }

  /**
   * The Far Field's short sounds (docs/RANGE.md "The Far Field"): one for each thing that the player
   * did or met. ``strength`` 0..1. The three touchdowns share one gate: a chain of skips is a
   * rhythm, not a spray.
   */
  far(kind, strength = 0.5) {
    const b = this._bus();
    const touch = kind === "bounce" || kind === "skip" || kind === "slide";
    if (!b || !this._gate(touch ? "far_touch" : `far_${kind}`, touch ? 0.16 : 0.3)) return;
    const t = b.ctx.currentTime;
    const k = 0.45 + 0.55 * Math.max(0, Math.min(1, Number(strength) || 0));
    if (kind === "bounce") {
      // A springy up-chirp: he is stiff, or the meadow is a trampoline
      this._tone(b, t, 105, 190, 0.09, LEVEL * 0.42 * k, "triangle");
      this._noiseHit(b, t, 500, 1.2, 0.03, LEVEL * 0.14 * k);
    } else if (kind === "skip") {
      // A flat stone on water: one short, wet tick
      this._noiseHit(b, t, 1100, 2.6, 0.04, LEVEL * 0.3 * k);
      this._tone(b, t, 420, 300, 0.05, LEVEL * 0.14 * k);
    } else if (kind === "slide") {
      this._noiseHit(b, t, 520, 0.7, 0.11, LEVEL * 0.2 * k);
    } else if (kind === "swallow") {
      // The pond takes him: a low plop
      this._tone(b, t, 170, 58, 0.17, LEVEL * 0.5 * k);
      this._noiseHit(b, t + 0.01, 460, 0.9, 0.1, LEVEL * 0.26 * k);
    } else if (kind === "catch") {
      // The band stretches: a low creak that rises
      this._tone(b, t, 82, 150, 0.24, LEVEL * 0.3, "triangle");
    } else if (kind === "fling") {
      // The band lets go: one twang
      this._tone(b, t, 230, 105, 0.15, LEVEL * 0.46, "triangle");
      this._noiseHit(b, t, 1400, 2.0, 0.03, LEVEL * 0.16);
    } else if (kind === "rail") {
      // The rail takes him: a soft rise
      this._tone(b, t, 66, 150, 0.5, LEVEL * 0.26);
      this._noiseHit(b, t, 380, 0.7, 0.4, LEVEL * 0.16);
    }
  }

  /** A knock-out: the low, dull thud of his body, a short wet crunch and one crack inside. No tune. */
  ko() {
    const b = this._bus();
    if (!b || !this._gate("ko", 0.5)) return;
    const t = b.ctx.currentTime;
    this._tone(b, t, 96, 40, 0.2, LEVEL * 0.95);
    this._noiseHit(b, t, 420, 1.4, 0.09, LEVEL * 0.75);
    this._noiseHit(b, t + 0.018, 1500, 5.0, 0.035, LEVEL * 0.4);
  }

  /** A torn limb: his material creaks as it stretches, then a low snap with a wet end. */
  pop() {
    const b = this._bus();
    if (!b || !this._gate("pop", 0.3)) return;
    const t = b.ctx.currentTime;
    this._noiseHit(b, t, 260, 3.0, 0.11, LEVEL * 0.55);
    this._tone(b, t + 0.07, 210, 60, 0.09, LEVEL * 0.9);
    this._noiseHit(b, t + 0.07, 900, 2.0, 0.05, LEVEL * 0.6);
  }

  clear() {
    const b = this._bus();
    if (!b || !this._gate("clear", 1.0)) return;
    const t = b.ctx.currentTime;
    this._tone(b, t, 523, 523, 0.14, LEVEL * 0.4, "triangle");
    this._tone(b, t + 0.12, 784, 784, 0.22, LEVEL * 0.4, "triangle");
  }

  /**
   * A new medal: one short, soft, two-note cue, one time for a run (also when the run gave more
   * medals). ``after``: seconds to wait, so that it comes after the clear's notes and not on them.
   */
  medal(after = 0) {
    const b = this._bus();
    if (!b || !this._gate("medal", 1.5)) return;
    const t = b.ctx.currentTime + Math.max(0, Number(after) || 0);
    this._tone(b, t, 659, 659, 0.07, LEVEL * 0.3, "triangle");
    this._tone(b, t + 0.075, 988, 988, 0.11, LEVEL * 0.3, "triangle");
  }
}
