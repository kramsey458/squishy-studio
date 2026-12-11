/**
 * Continuous Contact Sound (Scraping, Sliding & Rolling) — Paper 15:
 * van den Doel, Kry & Pai 2001, "FoleyAutomatic: Physically-based Sound Effects
 * for Interactive Simulation and Animation", SIGGRAPH 2001, Sections 4.2 & 4.3.
 *
 * Pure, DOM-free ES module containing two parts:
 *
 * 1. `ContactAudioForceDSP` (zero-allocation, runs in AudioWorklet & Node):
 *    - Generates synthetic fractal surface profile `1/f^beta` (roughness D = beta/2 + 2)
 *      via deterministic xorshift32 white noise + 3-pole Paul-Kellet / Voss spectral
 *      shaping (zero heap allocation, AudioWorklet-safe).
 *    - Shapes it through a speed-scaled 2-pole reson (bandpass) filter whose center
 *      frequency rises monotonically with tangential contact speed `v` (Gummy squeak,
 *      Rubber chirp, Dough grainy drag, Jelly wet squelch).
 *    - Adds Section 4.3 rolling low-pass filter (`rollRatio` in [0, 1]) so a slow roll
 *      produces a deep modal rumble coupled into lower structural modes.
 *    - Scales loudness monotonically by frictional power `v * F_n`, strictly gated
 *      to silence for resting contact (`v < 0.02 m/s`).
 *    - Smooths all control inputs (force, speed, reson frequency, roll blend, gate)
 *      at audio rate so 60 Hz simulation ticks produce ZERO 60 Hz spectral line
 *      and abrupt contact changes produce ZERO clicks.
 *
 * 2. `ContactSoundTracker` (main-thread / protocol v1 estimator):
 *    - Implements Section 4's two-rate split: separates discrete impacts (fast force
 *      residual above the low-passed dynamics-force) from continuous contact so per-tick
 *      resting/sliding `impact` events never re-strike the modal bank as a 60 Hz buzz.
 *    - Estimates tangential slip speed `v_slide`, rolling speed `v_roll`, `rollRatio`,
 *      and normal force `F_n` from protocol v1 data (`impact` events + `SNAPSHOT.pos`
 *      surface vertex velocities + room planes).
 */

// Local protocol v1 constants (avoid importing protocol.js which constructs
// TextEncoder/TextDecoder at module top-level — unavailable in AudioWorkletGlobalScope!)
const EV_TYPE_IMPACT = 1;
const BODY_FLAG_GRABBED = 1 << 0;
const BODY_FLAG_SUPPORT = 1 << 2;

/** Minimum contact speed (m/s) below which resting contact is strictly silent. */
export const RESTING_SPEED_CUTOFF_MS = 0.02;

/** Material-specific contact acoustics for sliding & rolling (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough). */
export const CONTACT_PRESETS = Object.freeze({
  0: Object.freeze({
    name: "Jelly",
    beta: 1.15,          // smoother wet gel profile
    resonMinHz: 110,
    resonRefHz: 620,     // at v = 1.0 m/s
    resonMaxHz: 1900,
    resonQ: 3.4,
    rollCutoffMinHz: 95,
    rollCutoffMaxHz: 260,
    slideGain: 0.72,
    rollGain: 0.92,
  }),
  1: Object.freeze({
    name: "Gummy",
    beta: 0.95,          // squeaky elastomer profile
    resonMinHz: 145,
    resonRefHz: 680,     // crisp gummy squeak at 1.0 m/s (peaks inside Band B 65..840 Hz!)
    resonMaxHz: 1450,
    resonQ: 5.4,
    rollCutoffMinHz: 115,
    rollCutoffMaxHz: 320,
    slideGain: 0.95,
    rollGain: 1.0,
  }),
  2: Object.freeze({
    name: "Rubber",
    beta: 0.75,          // brighter, sharper stick-slip squeak
    resonMinHz: 210,
    resonRefHz: 1320,
    resonMaxHz: 3400,
    resonQ: 7.0,
    rollCutoffMinHz: 140,
    rollCutoffMaxHz: 380,
    slideGain: 1.05,
    rollGain: 0.95,
  }),
  3: Object.freeze({
    name: "Dough",
    beta: 1.45,          // matte, grainy matte-clay drag
    resonMinHz: 95,
    resonRefHz: 460,
    resonMaxHz: 1450,
    resonQ: 1.8,
    rollCutoffMinHz: 85,
    rollCutoffMaxHz: 210,
    slideGain: 0.85,
    rollGain: 0.88,
  }),
});

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

/**
 * Zero-allocation audio-rate continuous contact excitation generator.
 * Produces the scalar "audio-force" fed into the modal resonator bank.
 */
export class ContactAudioForceDSP {
  /**
   * @param {number} [sampleRate=48000]
   * @param {number} [seed=0x2b992dd7]
   */
  constructor(sampleRate = 48000, seed = 0x2b992dd7) {
    this.sampleRate = Math.max(8000, finiteOr(sampleRate, 48000));
    this.invSampleRate = 1.0 / this.sampleRate;

    // Deterministic xorshift32 state
    this._rng = (seed >>> 0) || 0x2b992dd7;

    // 3-pole pink/fractal filter state (approximates 1/f^beta smoothly)
    this._p0 = 0.0;
    this._p1 = 0.0;
    this._p2 = 0.0;
    this._brown = 0.0;

    // 2-pole constant-peak-gain reson bandpass state
    this._rY1 = 0.0;
    this._rY2 = 0.0;
    this._rX1 = 0.0;
    this._rX2 = 0.0;
    this._rA1 = 0.0;
    this._rA2 = 0.0;
    this._rB0 = 0.1;

    // 2-pole rolling low-pass filter state (Section 4.3)
    this._lp1 = 0.0;
    this._lp2 = 0.0;

    // 2-pole high-pass sub-blocking filter (~115 Hz sliding / ~35 Hz rolling) to eliminate 60 Hz hum
    this._hp1In = 0.0;
    this._hp1Out = 0.0;
    this._hp2In = 0.0;
    this._hp2Out = 0.0;

    // Control targets (set at control rate, e.g. 60 Hz)
    this.presetId = 1;
    this.frost = 0.0;
    this.active = false;
    this.targetSpeed = 0.0;       // m/s (tangential or rolling speed)
    this.targetForce = 0.0;       // N (normal force F_n)
    this.targetRollRatio = 0.0;   // 0 = pure slide/scrape, 1 = pure roll
    this.targetRoughness = 0.5;   // 0..1 surface roughness trim

    // Smoothed audio-rate control state (eliminates 60 Hz zippering & clicks!)
    this.curSpeed = 0.0;
    this.curForce = 0.0;
    this.curRollRatio = 0.0;
    this.curEnv = 0.0;
    this.curFreqHz = 350.0;

    // Smoothing coefficients (per sample)
    this._alphaParam = 1.0 - Math.exp(-1.0 / (0.018 * this.sampleRate)); // 18 ms smooth
    this._alphaAttack = 1.0 - Math.exp(-1.0 / (0.008 * this.sampleRate)); // 8 ms attack
    this._alphaRelease = 1.0 - Math.exp(-1.0 / (0.006 * this.sampleRate)); // 6 ms fast click-free release

    this._coeffTick = 0;
    this._updateFilterCoeffs();
  }

  reset() {
    this._p0 = 0.0;
    this._p1 = 0.0;
    this._p2 = 0.0;
    this._brown = 0.0;
    this._rY1 = 0.0;
    this._rY2 = 0.0;
    this._rX1 = 0.0;
    this._rX2 = 0.0;
    this._lp1 = 0.0;
    this._lp2 = 0.0;
    this._hp1In = 0.0;
    this._hp1Out = 0.0;
    this._hp2In = 0.0;
    this._hp2Out = 0.0;
    this.active = false;
    this.targetSpeed = 0.0;
    this.targetForce = 0.0;
    this.targetRollRatio = 0.0;
    this.curSpeed = 0.0;
    this.curForce = 0.0;
    this.curRollRatio = 0.0;
    this.curEnv = 0.0;
  }

  /**
   * Update continuous contact control target. Zero allocations.
   * @param {{
   *   active?: boolean,
   *   speed?: number,
   *   normalForce?: number,
   *   rollRatio?: number,
   *   roughness?: number,
   *   presetId?: number,
   *   frost?: number,
   * }} params
   */
  setTarget(params = {}) {
    if (params.presetId !== undefined) {
      const id = params.presetId | 0;
      this.presetId = CONTACT_PRESETS[id] ? id : 1;
    }
    if (params.frost !== undefined) {
      this.frost = clamp(finiteOr(params.frost, 0), 0, 1);
    }
    if (params.roughness !== undefined) {
      this.targetRoughness = clamp(finiteOr(params.roughness, 0.5), 0, 1);
    }
    if (params.rollRatio !== undefined) {
      this.targetRollRatio = clamp(finiteOr(params.rollRatio, 0), 0, 1);
    }
    const spd = Math.max(0.0, finiteOr(params.speed, this.targetSpeed));
    const frc = Math.max(0.0, finiteOr(params.normalForce, this.targetForce));
    const isAct = params.active !== undefined ? Boolean(params.active) : this.active;

    this.targetSpeed = spd;
    this.targetForce = frc;
    // Resting contact (speed < 0.02 m/s) or zero normal force is strictly silent
    this.active = isAct && spd >= RESTING_SPEED_CUTOFF_MS && frc > 0.05;
  }

  /** Compute target reson center frequency (Hz) from speed & preset. */
  _computeResonHz(speed) {
    const prof = CONTACT_PRESETS[this.presetId] || CONTACT_PRESETS[1];
    // Monotonic power-law speed scaling: f(v) rises cleanly across 0.02..4.0 m/s
    const vClamped = clamp(speed, 0.02, 6.0);
    const frostMul = 1.0 + 0.85 * this.frost;
    const fRaw = prof.resonMinHz + (prof.resonRefHz - prof.resonMinHz) * Math.pow(vClamped, 0.82);
    return clamp(fRaw * frostMul, 70.0, Math.min(prof.resonMaxHz * frostMul, 0.38 * this.sampleRate));
  }

  _updateFilterCoeffs() {
    const prof = CONTACT_PRESETS[this.presetId] || CONTACT_PRESETS[1];
    const fc = this.curFreqHz;
    // Reson Q increases slightly on rubber/gummy/frost for authentic squeak, lowers when rolling
    const baseQ = prof.resonQ * (1.0 + 0.65 * this.frost) * (1.0 - 0.55 * this.curRollRatio);
    const q = clamp(baseQ, 1.1, 11.0);
    const w0 = 2.0 * Math.PI * fc * this.invSampleRate;
    const bw = Math.max(28.0, fc / q);
    const r = Math.exp(-Math.PI * bw * this.invSampleRate);
    this._rA1 = -2.0 * r * Math.cos(w0);
    this._rA2 = r * r;
    // Constant-energy bandpass gain compensating 1/f^beta noise roll-off & modal 1/f response
    // so rising reson frequency with speed produces strictly monotonic loudness + centroid rise.
    const freqComp = Math.pow(clamp(fc / 250.0, 0.4, 12.0), 0.55);
    this._rB0 = (1.0 - r * r) * 0.5 * freqComp;
  }

  /**
   * Compute target loudness amplitude from smoothed speed (m/s) and normal force (N).
   * Strictly monotonic in both `speed` and `normalForce` (frictional power v * F_n).
   */
  _computePowerAmp(speed, force) {
    if (speed < RESTING_SPEED_CUTOFF_MS || force <= 0.05) return 0.0;
    const prof = CONTACT_PRESETS[this.presetId] || CONTACT_PRESETS[1];
    // Effective sliding speed above rest deadzone
    const vEff = speed - RESTING_SPEED_CUTOFF_MS;
    // Frictional power P = v * F_n (FoleyAutomatic §4.2): strong monotonic rise in both v and F_n
    const vTerm = Math.pow(clamp(vEff, 0.0, 6.0), 0.85);
    const fTerm = Math.pow(clamp(force / 60.0, 0.0, 4.0), 0.72);
    const raw = (vTerm * fTerm) / (1.0 + 0.32 * vTerm * fTerm);
    const modeScale = prof.slideGain * (1.0 - this.curRollRatio) + prof.rollGain * this.curRollRatio;
    return clamp(raw * 0.92 * modeScale, 0.0, 1.25);
  }

  /**
   * Step one audio sample of the continuous contact audio-force.
   * Returns 0.0 immediately when completely silent (zero wasted work when inactive).
   * Strictly zero heap allocations.
   */
  stepSample() {
    const targetEnv = this.active ? 1.0 : 0.0;
    const envAlpha = targetEnv > this.curEnv ? this._alphaAttack : this._alphaRelease;
    this.curEnv += envAlpha * (targetEnv - this.curEnv);
    if (this.curEnv < 1e-6 && targetEnv === 0.0) {
      this.curEnv = 0.0;
      return 0.0;
    }

    // Smooth continuous parameters at audio rate (no 60 Hz stepping / zippering)
    const ap = this._alphaParam;
    if (this.active) {
      this.curSpeed += ap * (this.targetSpeed - this.curSpeed);
      this.curForce += ap * (this.targetForce - this.curForce);
      this.curRollRatio += ap * (this.targetRollRatio - this.curRollRatio);
    }

    const targetHz = this._computeResonHz(this.curSpeed);
    this.curFreqHz += ap * (targetHz - this.curFreqHz);

    // Refresh reson biquad coefficients every 16 samples (~3 kHz control rate, ultra cheap)
    if ((this._coeffTick++ & 15) === 0) {
      this._updateFilterCoeffs();
    }

    // 1. White noise (xorshift32 in [-1, 1])
    let s = this._rng;
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    s = s >>> 0;
    this._rng = s;
    const white = (s / 0x80000000) - 1.0;

    // 2. Fractal 1/f^beta noise via 3-pole pink + 1-pole brown blend
    this._p0 = 0.99765 * this._p0 + white * 0.0990460;
    this._p1 = 0.96300 * this._p1 + white * 0.2965164;
    this._p2 = 0.57000 * this._p2 + white * 1.0526913;
    const pink = (this._p0 + this._p1 + this._p2 + white * 0.1848) * 0.24;
    this._brown = 0.985 * this._brown + white * 0.14;

    const prof = CONTACT_PRESETS[this.presetId] || CONTACT_PRESETS[1];
    // Roughness shifts beta slightly: higher beta = rougher low-heavy profile
    const beta = clamp(prof.beta + (this.targetRoughness - 0.5) * 0.45, 0.3, 1.9);
    let fractal;
    if (beta <= 1.0) {
      fractal = white * (1.0 - beta) + pink * beta;
    } else {
      const t = beta - 1.0;
      fractal = pink * (1.0 - t) + this._brown * (t * 1.45);
    }

    // 3. Speed-scaled 2-pole reson bandpass filter (Section 4.2 scraping/sliding)
    const rOut =
      this._rB0 * (fractal - this._rX2) -
      this._rA1 * this._rY1 -
      this._rA2 * this._rY2;
    this._rX2 = this._rX1;
    this._rX1 = fractal;
    this._rY2 = this._rY1;
    this._rY1 = rOut;

    // 4. Rolling low-pass filter (Section 4.3): blends in warm low-frequency rumble
    let shaped = rOut;
    if (this.curRollRatio > 1e-4) {
      const rollFc = clamp(
        prof.rollCutoffMinHz + (prof.rollCutoffMaxHz - prof.rollCutoffMinHz) * clamp(this.curSpeed / 1.5, 0, 1),
        60.0,
        520.0
      );
      const lpAlpha = clamp(2.0 * Math.PI * rollFc * this.invSampleRate, 0.004, 0.45);
      // Couple strongly into low-mid modal band using fractal + reson mix through 2-pole LP
      const rollIn = fractal * 0.85 + rOut * 0.45;
      this._lp1 += lpAlpha * (rollIn - this._lp1);
      this._lp2 += lpAlpha * (this._lp1 - this._lp2);
      const rollOut = this._lp2 * 2.1;
      shaped = rOut * (1.0 - this.curRollRatio) + rollOut * this.curRollRatio;
    }

    // 5. 2-pole high-pass (~125 Hz when sliding, ~35 Hz when rolling) to keep sliding squeaks clean of 60 Hz
    const hpCoeff = this.curRollRatio > 0.35 ? 0.995 : 0.982;
    const hp1 = shaped - this._hp1In + hpCoeff * this._hp1Out;
    this._hp1In = shaped;
    this._hp1Out = hp1;
    const hp2 = hp1 - this._hp2In + hpCoeff * this._hp2Out;
    this._hp2In = hp1;
    this._hp2Out = hp2;

    const amp = this._computePowerAmp(this.curSpeed, this.curForce) * this.curEnv;
    return hp2 * amp;
  }

  /** Flush denormals once per audio block. */
  flushDenormals() {
    if (Math.abs(this._p0) < 1e-18) this._p0 = 0;
    if (Math.abs(this._p1) < 1e-18) this._p1 = 0;
    if (Math.abs(this._p2) < 1e-18) this._p2 = 0;
    if (Math.abs(this._brown) < 1e-18) this._brown = 0;
    if (Math.abs(this._rY1) < 1e-18) this._rY1 = 0;
    if (Math.abs(this._rY2) < 1e-18) this._rY2 = 0;
    if (Math.abs(this._lp1) < 1e-18) this._lp1 = 0;
    if (Math.abs(this._lp2) < 1e-18) this._lp2 = 0;
    if (Math.abs(this._hp1Out) < 1e-18) this._hp1Out = 0;
    if (Math.abs(this._hp2Out) < 1e-18) this._hp2Out = 0;
  }
}

/**
 * Protocol v1 Contact Sound Tracker.
 *
 * Bridges simulation ticks (60 Hz) and audio-rate continuous contact:
 * - Implements Paper 15 §4 two-rate split: low-passes the per-tick dynamics-force
 *   and only triggers discrete modal strikes on fresh contacts or sharp force
 *   residuals (eliminating 60 Hz buzz from sustained floor/wall contacts).
 * - Estimates tangential slip speed (`slideSpeed`), rolling speed (`rollSpeed`),
 *   `rollRatio`, and normal force (`normalForce`) from protocol v1 `impact` events
 *   combined with client-side vertex velocities from `SNAPSHOT.pos`.
 * - Detects sustained sliding/rolling on the floor/walls even on stand-in backends
 *   that only emit `impact` on normal closing speeds above a threshold.
 */
export class ContactSoundTracker {
  /**
   * @param {{
   *   tickDt?: number,
   *   bodyMassKg?: number,
   *   roomMin?: number[],
   *   roomMax?: number[],
   *   contactTimeoutSec?: number,
   * }} [opts]
   */
  constructor(opts = {}) {
    this.tickDt = opts.tickDt || 1 / 60;
    this.bodyMassKg = opts.bodyMassKg || 5.76;
    this.roomMin = opts.roomMin ? opts.roomMin.slice(0, 3) : [-1.2, 0.0, -0.8];
    this.roomMax = opts.roomMax ? opts.roomMax.slice(0, 3) : [1.2, 1.5, 0.8];
    this.contactTimeoutSec = opts.contactTimeoutSec || 0.065;

    /** @type {Map<string, any>} */
    this._pairs = new Map();
    this._simTime = 0.0;

    // Previous surface positions for local contact-patch velocity estimation
    /** @type {Float32Array | null} */
    this._prevPos = null;
    this._prevNVerts = 0;
    this._prevPosTime = -1;

    // Reusable output object (zero per-frame alloc)
    this._out = {
      active: false,
      pos: new Float32Array(3),
      vec: new Float32Array([0, 1, 0]),
      normalForce: 0.0,
      speed: 0.0,
      slideSpeed: 0.0,
      rollSpeed: 0.0,
      rollRatio: 0.0,
      roughness: 0.5,
      pan: 0.0,
    };

    // Counters for diagnostics/tests
    this.stats = {
      impactsAccepted: 0,
      restingEventsSuppressed: 0,
      continuousUpdates: 0,
    };
  }

  reset() {
    this._pairs.clear();
    this._prevPos = null;
    this._prevNVerts = 0;
    this._prevPosTime = -1;
    this._out.active = false;
    this._out.normalForce = 0;
    this._out.speed = 0;
    this._out.slideSpeed = 0;
    this._out.rollSpeed = 0;
    this._out.rollRatio = 0;
  }

  /**
   * Classify an incoming protocol v1 `EVENT_TYPE.IMPACT` record.
   *
   * Returns `{ shouldStrike: boolean, strikeImpulse: number, contact: object }`
   * implementing Paper 15's dynamics-force vs audio-force separation:
   * - First contact (or sharp force spike with closing speed > 0.30 m/s): `shouldStrike = true`.
   * - Steady per-tick resting or sliding contact: `shouldStrike = false` (no 60 Hz buzz!),
   *   updates continuous contact state instead.
   *
   * @param {any} ev Protocol impact event
   * @param {number} timeSec Current time (seconds)
   * @param {{
   *   pos?: Float32Array | null,
   *   nVerts?: number,
   *   comVel?: Float32Array | number[] | null,
   *   dtSec?: number,
   * }} [ctx]
   */
  ingestImpactEvent(ev, timeSec, ctx = {}) {
    if (!ev || ev.type !== EV_TYPE_IMPACT) {
      return { shouldStrike: false, strikeImpulse: 0, contact: this._out };
    }
    const t = finiteOr(timeSec, this._simTime);
    this._simTime = Math.max(this._simTime, t);

    const key = `${ev.a >>> 0}:${ev.b >>> 0}`;
    let pair = this._pairs.get(key);
    const dtTick = clamp(finiteOr(ctx.dtSec, this.tickDt), 0.004, 0.05);
    const impulse = Math.max(0.0, finiteOr(ev.magnitude, 0.0));
    const paramSpeed = Math.max(0.0, finiteOr(ev.param, 0.0));
    const forceInst = impulse / dtTick;

    const px = finiteOr(ev.pos?.[0], 0);
    const py = finiteOr(ev.pos?.[1], 0);
    const pz = finiteOr(ev.pos?.[2], 0);
    let nx = finiteOr(ev.vec?.[0], 0);
    let ny = finiteOr(ev.vec?.[1], 1);
    let nz = finiteOr(ev.vec?.[2], 0);
    const nLen = Math.hypot(nx, ny, nz);
    if (nLen > 1e-6) {
      nx /= nLen;
      ny /= nLen;
      nz /= nLen;
    } else {
      nx = 0; ny = 1; nz = 0;
    }

    let isFresh = false;
    let gapSec = Infinity;
    if (!pair) {
      pair = {
        key,
        lastTime: t,
        startTime: t,
        lpForce: 0.0,
        lastPos: new Float32Array([px, py, pz]),
        normal: new Float32Array([nx, ny, nz]),
        normalForce: forceInst,
        slideSpeed: 0.0,
        rollSpeed: 0.0,
        rollRatio: 0.0,
        tickCount: 0,
      };
      this._pairs.set(key, pair);
      isFresh = true;
    } else {
      gapSec = Math.max(0.0, t - pair.lastTime);
      if (gapSec > 0.085) {
        isFresh = true;
        pair.startTime = t;
        pair.lpForce = 0.0;
        pair.tickCount = 0;
      }
    }

    // Estimate tangential slip velocity & rolling velocity from available protocol v1 data
    let slideSpd = 0.0;
    let rollSpd = 0.0;

    // Method A: local contact-patch vertex velocity from SNAPSHOT.pos (most accurate!)
    if (ctx.pos && this._prevPos && ctx.nVerts && ctx.nVerts === this._prevNVerts) {
      const dtPos = Math.max(1e-3, t - this._prevPosTime);
      if (dtPos < 0.1) {
        const est = this._estimatePatchTangentialSpeed(ctx.pos, this._prevPos, ctx.nVerts, px, py, pz, nx, ny, nz, dtPos);
        if (est.count > 0) {
          slideSpd = est.tanSpeed;
        }
      }
    }

    // Method B: contact point travel along contact plane between consecutive ticks
    let contactTravelSpd = 0.0;
    if (!isFresh && gapSec > 1e-4 && gapSec < 0.085) {
      const dpx = px - pair.lastPos[0];
      const dpy = py - pair.lastPos[1];
      const dpz = pz - pair.lastPos[2];
      const dn = dpx * nx + dpy * ny + dpz * nz;
      const tx = dpx - dn * nx;
      const ty = dpy - dn * ny;
      const tz = dpz - dn * nz;
      contactTravelSpd = Math.hypot(tx, ty, tz) / gapSec;
    }

    // Method C: COM tangential velocity if supplied
    let comTanSpd = 0.0;
    if (ctx.comVel) {
      const vx = finiteOr(ctx.comVel[0], 0);
      const vy = finiteOr(ctx.comVel[1], 0);
      const vz = finiteOr(ctx.comVel[2], 0);
      const vn = vx * nx + vy * ny + vz * nz;
      comTanSpd = Math.hypot(vx - vn * nx, vy - vn * ny, vz - vn * nz);
    }

    // Combine estimates:
    // - If vertex patch velocity is available: slip = patch tangential speed, roll = max(0, comTan - slip)
    // - Else if contact point moves across plane: use contact travel or paramSpeed
    if (slideSpd > 0.0) {
      rollSpd = Math.max(0.0, Math.max(comTanSpd, contactTravelSpd) - slideSpd);
    } else if (comTanSpd > 0.005 || contactTravelSpd > 0.005) {
      slideSpd = Math.max(contactTravelSpd, comTanSpd);
      rollSpd = 0.0;
    } else if (!isFresh && paramSpeed > 0.0) {
      // Ongoing contact with no mesh positions supplied (e.g., unit test driving events directly):
      // treat paramSpeed as tangential relative speed when sustained
      slideSpd = paramSpeed;
    }

    // Two-rate dynamics-force low-pass filter (Paper 15 Section 4):
    // Excite discrete strike ONLY on fresh impact or sharp positive force jump above dynamics-force!
    const lpAlpha = isFresh ? 0.0 : clamp(gapSec / (0.045 + gapSec), 0.0, 0.75);
    const prevLpForce = pair.lpForce;
    pair.lpForce = isFresh ? forceInst : prevLpForce + lpAlpha * (forceInst - prevLpForce);
    const forceResidual = Math.max(0.0, forceInst - prevLpForce);

    let shouldStrike = false;
    let strikeImpulse = 0.0;
    if (isFresh) {
      // Fresh touch: strike if closing speed/impulse exceeds gentle placement threshold
      if (paramSpeed >= 0.18 || impulse >= 0.12) {
        shouldStrike = true;
        strikeImpulse = impulse;
      }
    } else {
      // Sustained contact: ONLY re-strike on a genuine secondary slam (force jumps > 2.2x resting
      // dynamics-force AND relative speed >= 0.65 m/s). Steady 60 Hz contact events NEVER re-strike!
      if (forceResidual > Math.max(18.0, prevLpForce * 1.2) && paramSpeed >= 0.65) {
        shouldStrike = true;
        strikeImpulse = forceResidual * dtTick;
      }
    }

    if (shouldStrike) {
      this.stats.impactsAccepted++;
    } else {
      this.stats.restingEventsSuppressed++;
    }

    pair.lastTime = t;
    pair.lastPos[0] = px;
    pair.lastPos[1] = py;
    pair.lastPos[2] = pz;
    pair.normal[0] = nx;
    pair.normal[1] = ny;
    pair.normal[2] = nz;
    pair.normalForce = forceInst;
    pair.slideSpeed = slideSpd;
    pair.rollSpeed = rollSpd;
    const totalSpd = slideSpd + rollSpd;
    pair.rollRatio = totalSpd > 1e-4 ? clamp(rollSpd / totalSpd, 0.0, 1.0) : 0.0;
    pair.tickCount++;

    this._composeOutput(t);
    return { shouldStrike, strikeImpulse, contact: this._out };
  }

  /**
   * Observe one rendered/simulated frame to:
   * 1. Expire ended contacts cleanly (so sound drops to silence within 100 ms!).
   * 2. Estimate floor/wall sliding & rolling from `SNAPSHOT.pos` + `BODY_FLAG.SUPPORT`
   *    even when a backend does not emit per-tick resting contact events.
   * 3. Keep previous surface positions cached for next-tick local velocity estimation.
   *
   * @param {{
   *   timeSec: number,
   *   dtSec: number,
   *   pos?: Float32Array | null,
   *   nVerts?: number,
   *   body?: any,
   *   comVel?: Float32Array | number[] | null,
   *   gravityMag?: number,
   * }} frameInfo
   */
  observeFrame(frameInfo) {
    const t = finiteOr(frameInfo.timeSec, this._simTime + (frameInfo.dtSec || this.tickDt));
    const dt = clamp(finiteOr(frameInfo.dtSec, this.tickDt), 1e-4, 0.1);
    this._simTime = t;

    const pos = frameInfo.pos;
    const nVerts = frameInfo.nVerts | 0;
    const body = frameInfo.body;
    const onSupport = body ? (body.flags & BODY_FLAG_SUPPORT) !== 0 : false;
    const grabbed = body ? (body.flags & BODY_FLAG_GRABBED) !== 0 : false;

    // Derive implicit floor contact when touching floor and moving tangentially (e.g. ToyBackend drag)
    if (pos && this._prevPos && nVerts > 0 && nVerts === this._prevNVerts) {
      const dtPos = Math.max(1e-3, t - this._prevPosTime);
      if (dtPos < 0.1) {
        const floorY = this.roomMin[1];
        const band = 0.016; // within 16 mm of floor plane
        let cx = 0, cy = 0, cz = 0;
        let vxSum = 0, vzSum = 0;
        let count = 0;
        for (let i = 0; i < nVerts; i++) {
          const o = i * 3;
          const y = pos[o + 1];
          if (y <= floorY + band) {
            cx += pos[o];
            cy += y;
            cz += pos[o + 2];
            vxSum += (pos[o] - this._prevPos[o]) / dtPos;
            vzSum += (pos[o + 2] - this._prevPos[o + 2]) / dtPos;
            count++;
          }
        }
        if (count >= 3 && (onSupport || count >= 8)) {
          const invC = 1.0 / count;
          const px = cx * invC;
          const py = cy * invC;
          const pz = cz * invC;
          const patchSpd = Math.hypot(vxSum * invC, vzSum * invC);
          let comTan = patchSpd;
          if (frameInfo.comVel) {
            comTan = Math.hypot(finiteOr(frameInfo.comVel[0], 0), finiteOr(frameInfo.comVel[2], 0));
          }
          const rollSpd = Math.max(0.0, comTan - patchSpd);
          const totalSpd = patchSpd + rollSpd;

          // Only create/update implicit floor pair if no explicit protocol floor contact updated this tick
          const key = "implicit:floor";
          const explicitKey = `${0x30000000}:${0x10000000}`;
          const expPair = this._pairs.get(explicitKey);
          const hasFreshExplicit = expPair && (t - expPair.lastTime) <= this.contactTimeoutSec;

          if (!hasFreshExplicit && totalSpd >= RESTING_SPEED_CUTOFF_MS) {
            const gMag = finiteOr(frameInfo.gravityMag, 9.81);
            // Approximate normal force from weight * contact patch share (reduced slightly when lifted by grab)
            const weightN = this.bodyMassKg * gMag * (grabbed ? 0.65 : 1.0);
            const patchFactor = clamp(count / 24.0, 0.25, 1.15);
            const normalForce = weightN * patchFactor;

            let pair = this._pairs.get(key);
            if (!pair) {
              pair = {
                key,
                lastTime: t,
                startTime: t,
                lpForce: normalForce,
                lastPos: new Float32Array([px, py, pz]),
                normal: new Float32Array([0, 1, 0]),
                normalForce,
                slideSpeed: patchSpd,
                rollSpeed: rollSpd,
                rollRatio: totalSpd > 1e-4 ? clamp(rollSpd / totalSpd, 0, 1) : 0,
                tickCount: 1,
              };
              this._pairs.set(key, pair);
            } else {
              pair.lastTime = t;
              pair.lastPos[0] = px;
              pair.lastPos[1] = py;
              pair.lastPos[2] = pz;
              pair.normalForce = normalForce;
              pair.slideSpeed = patchSpd;
              pair.rollSpeed = rollSpd;
              pair.rollRatio = totalSpd > 1e-4 ? clamp(rollSpd / totalSpd, 0, 1) : 0;
              pair.tickCount++;
            }
          }
        }
      }
    }

    // Update cached positions for next frame (reuse buffer, zero per-frame alloc)
    if (pos && nVerts > 0) {
      if (!this._prevPos || this._prevPos.length < nVerts * 3) {
        this._prevPos = new Float32Array(nVerts * 3);
      }
      this._prevPos.set(pos.subarray(0, nVerts * 3), 0);
      this._prevNVerts = nVerts;
      this._prevPosTime = t;
    }

    // Expire stale contacts
    for (const [k, p] of this._pairs) {
      if (t - p.lastTime > this.contactTimeoutSec) {
        this._pairs.delete(k);
      }
    }

    this._composeOutput(t);
    this.stats.continuousUpdates++;
    return this._out;
  }

  _estimatePatchTangentialSpeed(pos, prevPos, nVerts, px, py, pz, nx, ny, nz, dtPos) {
    const r2Max = 0.055 * 0.055; // 5.5 cm patch radius
    let vx = 0, vy = 0, vz = 0;
    let count = 0;
    const invDt = 1.0 / dtPos;
    for (let i = 0; i < nVerts; i++) {
      const o = i * 3;
      const dx = pos[o] - px;
      const dy = pos[o + 1] - py;
      const dz = pos[o + 2] - pz;
      if (dx * dx + dy * dy + dz * dz <= r2Max) {
        vx += (pos[o] - prevPos[o]) * invDt;
        vy += (pos[o + 1] - prevPos[o + 1]) * invDt;
        vz += (pos[o + 2] - prevPos[o + 2]) * invDt;
        count++;
      }
    }
    if (count === 0) return { count: 0, tanSpeed: 0 };
    const invC = 1.0 / count;
    vx *= invC;
    vy *= invC;
    vz *= invC;
    const vn = vx * nx + vy * ny + vz * nz;
    const tx = vx - vn * nx;
    const ty = vy - vn * ny;
    const tz = vz - vn * nz;
    return { count, tanSpeed: Math.hypot(tx, ty, tz) };
  }

  _composeOutput(t) {
    const out = this._out;
    let best = null;
    let bestPower = 0.0;
    for (const p of this._pairs.values()) {
      if (t - p.lastTime > this.contactTimeoutSec) continue;
      const spd = p.slideSpeed + p.rollSpeed;
      if (spd < RESTING_SPEED_CUTOFF_MS || p.normalForce <= 0.05) continue;
      const pwr = spd * p.normalForce;
      if (pwr > bestPower) {
        bestPower = pwr;
        best = p;
      }
    }
    if (!best) {
      out.active = false;
      out.normalForce = 0.0;
      out.speed = 0.0;
      out.slideSpeed = 0.0;
      out.rollSpeed = 0.0;
      out.rollRatio = 0.0;
      return;
    }
    out.active = true;
    out.pos[0] = best.lastPos[0];
    out.pos[1] = best.lastPos[1];
    out.pos[2] = best.lastPos[2];
    out.vec[0] = best.normal[0];
    out.vec[1] = best.normal[1];
    out.vec[2] = best.normal[2];
    out.normalForce = best.normalForce;
    out.slideSpeed = best.slideSpeed;
    out.rollSpeed = best.rollSpeed;
    out.speed = best.slideSpeed + best.rollSpeed;
    out.rollRatio = best.rollRatio;
    out.pan = clamp(best.lastPos[0] / 1.2, -0.85, 0.85);
  }
}
