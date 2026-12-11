/**
 * Boop's acts on his body (server/range_acts.py): what the player reads of a held pose.
 *
 * The server sends the state of his acts in each snapshot (protocol.js decodeRangeActsExt). This
 * module turns it into three levels for his skin and two short sounds. It has no page and no
 * drawing in it: scene.js draws the levels, range_sound.js makes the sounds.
 *
 * - ``glow``: a warm light. It is on while he is a ready ball: the next surface gives a pop. It
 *   grows with the squash of a hit.
 * - ``flash``: a pale light at the pop itself. Its strength is the energy that the pop gives back.
 * - ``brace``: the level of a brace (the red look of a stiff body). A brace has no glow: it does
 *   not pop.
 *
 * A ball that meets no surface shows no flash and makes no sound.
 */

export const ACT_FX = Object.freeze({
  readyFrom: 0.5, // a pose at this level can pop (server/range_acts.py POP_FROM)
  glowReady: 0.42, // the glow of a ready pose
  glowSquash: 0.4, // more glow at a full squash (the store)
  riseS: 0.04, // the glow comes fast
  fallS: 0.12, // and goes slower
  flashS: 0.26, // the life of the flash
  flashMin: 0.55, // the flash of the weakest pop
});

/**
 * The Far Field's TENSE and its pop (server/range_far.py) in the form of his acts: the same glow,
 * flash and sound as on a stage. ``far`` is the decoded Far Field extension, ``flags`` its bits
 * for a ready ball and for a pop. ``mem`` keeps the count of pops between frames.
 */
export function farActs(far, flags, mem) {
  if (!far) {
    mem.pop = false;
    return null;
  }
  const ball = (far.flags & flags.ARMED) !== 0;
  const pop = (far.flags & flags.POP) !== 0;
  if (pop && !mem.pop) mem.pops = ((mem.pops || 0) + 1) & 255;
  mem.pop = pop;
  const tense = Math.max(0, Math.min(1, Number(far.tense) || 0));
  if (tense < 0.01 && !ball && !pop) return null;
  return {
    curl: 0,
    brace: tense,
    pop: pop ? 1 : 0,
    store: 0, // (the Far Field sends no store: each of its pops has one strength)
    ball,
    curlKey: ball,
    braceKey: false,
    pops: mem.pops || 0,
    power: 0.7,
  };
}

export class ActFx {
  constructor() {
    this.glow = 0;
    this.flash = 0;
    this.brace = 0;
    this._pops = -1;
    this._ready = false;
    this._said = false;
    this._peak = 0;
  }

  reset() {
    this.glow = 0;
    this.flash = 0;
    this.brace = 0;
    this._pops = -1;
    this._ready = false;
    this._said = false;
    this._peak = 0;
  }

  /**
   * One frame. ``acts`` is the decoded extension of the drawn snapshot, or null.
   * @returns {{ready: boolean, kick: number}} ``ready``: he became a ready ball in this frame, the
   *   first time since the key went down (one sound for one press, not one for each bounce).
   *   ``kick``: the strength of a pop that started in this frame (0: no pop).
   */
  step(acts, dt) {
    const F = ACT_FX;
    const out = { ready: false, kick: 0 };
    const d = Math.max(0, Math.min(0.1, Number(dt) || 0));
    let want = 0;
    if (acts) {
      const ready = !!acts.ball;
      if (!acts.curlKey && !ready && !(acts.pop > 0)) this._said = false; // the key is up
      if (ready && !this._ready && !this._said) {
        out.ready = true;
        this._said = true;
      }
      this._ready = ready;
      if (ready) want = F.glowReady + F.glowSquash * acts.store;
      if (this._pops >= 0 && acts.pops !== this._pops) {
        const power = Math.max(acts.store, acts.power);
        out.kick = Math.max(0.05, Math.min(1, power));
        this._peak = F.flashMin + (1 - F.flashMin) * out.kick;
        this.flash = this._peak;
        want = 0;
        this.glow = 0;
      }
      this._pops = acts.pops;
      this.brace = acts.brace;
    } else {
      this._ready = false;
      this._said = false;
      this._pops = -1;
      this.brace = 0;
    }
    const tau = want > this.glow ? F.riseS : F.fallS;
    this.glow += (want - this.glow) * (1 - Math.exp(-d / tau));
    if (this.glow < 0.004 && want === 0) this.glow = 0;
    if (!out.kick && this.flash > 0) this.flash = Math.max(0, this.flash - (this._peak * d) / F.flashS);
    return out;
  }
}
