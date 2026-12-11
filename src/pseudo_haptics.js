/**
 * Non-linear viscoelastic soft-body pseudo-haptics & tear-snap recoil (C1).
 *
 * Pure zero-DOM ES module shared between the browser input controller and
 * Node unit tests. Computes Control/Display (C/D) cursor gain, a yield detent
 * notch ahead of tearing, stick-slip micro-texture, frost/glue surface feel,
 * and ballistic snap-release recoil on EVENT_TYPE.TEAR — driven strictly by
 * protocol v1 signals (MARKER_KIND.GRAB, BodyRecord.tear_progress, VERTEX_ATTR,
 * EVENT_TYPE.TEAR).
 *
 * Safety invariants:
 * - Strictly bounded gain in [MIN_GAIN, MAX_GAIN] (cursor can never freeze or explode)
 * - Frame-rate independent (exact exponential / analytic dt integration)
 * - Zero NaN/Inf on arbitrary inputs
 * - Immediate neutral reset on blur, Escape, or cancel
 * - Clean intensity scaling [0..1.5] and hard off switch (enabled = false -> 1.0x pass-through)
 */

export const PSEUDO_HAPTICS_DEFAULTS = Object.freeze({
  enabled: true,
  intensity: 1.0,
  pointerLockPreferred: false,
  minGain: 0.18,
  maxGain: 2.2,
  detentCenter: 0.85,
  detentWidth: 0.055,
  detentDepth: 0.38,
  snapDurationSec: 0.09,
  snapGainBoost: 0.9,
  snapImpulsePxPerSec: 180.0,
  stickSlipMinTear: 0.72,
  stickSlipMaxTear: 1.02,
  stickSlipFreqHz: 24.0,
  stickSlipMaxPx: 1.6,
  ghostMaxLagPx: 96.0,
  ghostReturnTauSec: 0.065,
});

/**
 * Per-preset viscoelastic resistance tuning (0 Jelly, 1 Gummy, 2 Rubber, 3 Dough).
 * Spaced in Young's modulus E order (25, 80, 200, 400 kPa) so adjacent presets
 * differ in displayed stiffness (1 / loadGain) by ~31-36% (> 2.3x the 13.4% JND
 * of Lecuyer et al. 2000) across 2-20 cm extensions, including the ~9% PSE bias.
 */
export const PRESET_HAPTIC_PROFILE = Object.freeze({
  0: Object.freeze({ name: "Jelly", ePa: 25_000, k0: 1.0, ke: 1.6, kp: 1.2, kv: 0.1, recoilScale: 0.92 }),
  1: Object.freeze({ name: "Gummy", ePa: 80_000, k0: 1.3, ke: 2.5, kp: 1.55, kv: 0.22, recoilScale: 1.0 }),
  2: Object.freeze({ name: "Rubber", ePa: 200_000, k0: 1.7, ke: 3.6, kp: 1.85, kv: 0.16, recoilScale: 1.18 }),
  3: Object.freeze({ name: "Dough", ePa: 400_000, k0: 2.22, ke: 4.8, kp: 1.95, kv: 0.5, recoilScale: 0.65 }),
});

/** Stiffness JND from Lecuyer et al. 2000 (virtual vs real springs, 27 subjects). */
export const STIFFNESS_JND = 0.134;

function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

function finiteOr(x, fallback) {
  return Number.isFinite(x) ? x : fallback;
}

/**
 * Monotonic viscoelastic loading gain g_load(extension, extensionRate, tearProgress, preset).
 * Strictly decreases as spring extension, positive stretch rate, or tear progress increases.
 *
 * @param {number} extension Grab spring extension |target - point| in metres (>= 0)
 * @param {number} extensionRate Rate of extension d(extension)/dt in m/s
 * @param {number} tearProgress BodyRecord.tear_progress in [0, 1.5]
 * @param {number} [preset=1] Material preset id (0..3)
 * @returns {number} Gain in (0, 1]
 */
export function computeLoadGain(extension, extensionRate, tearProgress, preset = 1, stiffnessRatio = 1.0) {
  const prof = PRESET_HAPTIC_PROFILE[preset] || PRESET_HAPTIC_PROFILE[1];
  const e = Math.max(0, finiteOr(extension, 0));
  const ratePos = clamp(Math.max(0, finiteOr(extensionRate, 0)), 0, 3.0);
  const p = clamp(finiteOr(tearProgress, 0), 0, 1.5);
  const kScale = clamp(finiteOr(stiffnessRatio, 1.0), 0.72, 1.45);
  const denom = prof.k0 * kScale + prof.ke * kScale * e + prof.kp * p * p + prof.kv * ratePos;
  return 1.0 / denom;
}

/**
 * Yield detent notch centered near tearProgress = 0.85.
 * Creates an unmistakable tactile "hard ridge" right before material failure.
 *
 * @param {number} tearProgress
 * @param {{ detentCenter?: number, detentWidth?: number, detentDepth?: number }} [cfg]
 * @returns {number} Multiplier in [1 - detentDepth, 1]
 */
export function computeDetentFactor(tearProgress, cfg = PSEUDO_HAPTICS_DEFAULTS) {
  const p = clamp(finiteOr(tearProgress, 0), 0, 1.5);
  const center = finiteOr(cfg.detentCenter, PSEUDO_HAPTICS_DEFAULTS.detentCenter);
  const width = Math.max(0.01, finiteOr(cfg.detentWidth, PSEUDO_HAPTICS_DEFAULTS.detentWidth));
  const depth = clamp(finiteOr(cfg.detentDepth, PSEUDO_HAPTICS_DEFAULTS.detentDepth), 0, 0.75);
  const z = (p - center) / width;
  return 1.0 - depth * Math.exp(-0.5 * z * z);
}

/**
 * Surface material modulation from VERTEX_ATTR frost and glue in [0, 1].
 * Frost feels slick (up to 1.25x); glue feels syrupy/heavy (down to 0.45x).
 *
 * @param {number} frost [0, 1]
 * @param {number} glue [0, 1]
 * @returns {number} Multiplier in [0.35, 1.35]
 */
export function computeMaterialFactor(frost, glue) {
  const f = clamp(finiteOr(frost, 0), 0, 1);
  const g = clamp(finiteOr(glue, 0), 0, 1);
  return clamp(1.0 + 0.25 * f - 0.55 * g, 0.35, 1.35);
}

/**
 * Stick-slip micro-texture envelope in [0, 1] active right before tearing.
 * Smoothly vanishes outside [stickSlipMinTear, stickSlipMaxTear].
 *
 * @param {number} tearProgress
 * @param {{ stickSlipMinTear?: number, stickSlipMaxTear?: number }} [cfg]
 * @returns {number}
 */
export function computeStickSlipEnvelope(tearProgress, cfg = PSEUDO_HAPTICS_DEFAULTS) {
  const p = finiteOr(tearProgress, 0);
  const lo = finiteOr(cfg.stickSlipMinTear, PSEUDO_HAPTICS_DEFAULTS.stickSlipMinTear);
  const hi = finiteOr(cfg.stickSlipMaxTear, PSEUDO_HAPTICS_DEFAULTS.stickSlipMaxTear);
  if (p <= lo || p >= hi || hi <= lo) return 0;
  const u = (p - lo) / (hi - lo);
  return Math.sin(Math.PI * u);
}

/**
 * Pure hysteretic instantaneous C/D gain before intensity blending & clamping.
 *
 * @param {{
 *   extension: number,
 *   extensionRate?: number,
 *   tearProgress: number,
 *   frost?: number,
 *   glue?: number,
 *   preset?: number,
 *   loading?: boolean,
 * }} params
 * @param {typeof PSEUDO_HAPTICS_DEFAULTS} [cfg]
 */
export function computeInstantGain(params, cfg = PSEUDO_HAPTICS_DEFAULTS) {
  const gLoad = computeLoadGain(
    params.extension,
    params.extensionRate ?? 0,
    params.tearProgress,
    params.preset ?? 1
  );
  const gMat = computeMaterialFactor(params.frost ?? 0, params.glue ?? 0);
  const loading = params.loading !== false;
  if (loading) {
    const gDetent = computeDetentFactor(params.tearProgress, cfg);
    return gLoad * gDetent * gMat;
  }
  // Unloading: reduced resistance so relaxing the stretch feels springy/elastic
  return (0.65 + 0.35 * gLoad) * gMat;
}

/**
 * Stateful, frame-rate independent pseudo-haptics controller for pointer input.
 * Zero per-step heap allocations when reusing its internal output object.
 */
export class PseudoHapticsController {
  /**
   * @param {Partial<typeof PSEUDO_HAPTICS_DEFAULTS>} [opts]
   */
  constructor(opts = {}) {
    this.cfg = { ...PSEUDO_HAPTICS_DEFAULTS, ...opts };
    this.enabled = Boolean(this.cfg.enabled);
    this.intensity = clamp(finiteOr(this.cfg.intensity, 1.0), 0, 1.5);
    this.pointerLockPreferred = Boolean(this.cfg.pointerLockPreferred);

    // Internal continuous state
    this.activeGrab = false;
    this.prevExtension = 0;
    this.filteredRate = 0;
    this.lastPullDirX = 1;
    this.lastPullDirY = 0;
    this.stickSlipPhase = 0;

    // Snap-release recoil state (exact analytic integration over dt)
    this.snapTimer = 0;
    this.snapDuration = this.cfg.snapDurationSec;
    this.snapDirX = 1;
    this.snapDirY = 0;
    this.snapPeakBoost = 0;
    this.snapPeakImpulse = 0;

    // Ghost-cursor accumulated offset (used when pointer lock is off)
    this.ghostOffsetX = 0;
    this.ghostOffsetY = 0;

    // Last diagnostics
    this.currentGain = 1.0;
    this.currentDetent = 1.0;
    this.currentMaterialFactor = 1.0;
    this.isLoading = false;

    // Pre-allocated step output (zero GC per frame)
    this._out = {
      dx: 0,
      dy: 0,
      gain: 1.0,
      loadGain: 1.0,
      detentFactor: 1.0,
      materialFactor: 1.0,
      snapGain: 1.0,
      jitterX: 0,
      jitterY: 0,
      recoilX: 0,
      recoilY: 0,
      ghostOffsetX: 0,
      ghostOffsetY: 0,
      isSnapping: false,
      isLoading: false,
      flickBypass: 0,
    };
  }

  /** @param {boolean} on */
  setEnabled(on) {
    this.enabled = Boolean(on);
    if (!this.enabled) {
      this.reset();
    }
  }

  /** @param {number} val [0..1.5] */
  setIntensity(val) {
    this.intensity = clamp(finiteOr(val, 1.0), 0, 1.5);
    if (this.intensity <= 0) {
      this.reset();
    }
  }

  /** @param {boolean} on */
  setPointerLockPreferred(on) {
    this.pointerLockPreferred = Boolean(on);
  }

  /** Immediate safe reset (called on window blur, Escape, cancel, or disable). */
  reset() {
    this.activeGrab = false;
    this.prevExtension = 0;
    this.filteredRate = 0;
    this.stickSlipPhase = 0;
    this.snapTimer = 0;
    this.snapPeakBoost = 0;
    this.snapPeakImpulse = 0;
    this.ghostOffsetX = 0;
    this.ghostOffsetY = 0;
    this.currentGain = 1.0;
    this.currentDetent = 1.0;
    this.currentMaterialFactor = 1.0;
    this.isLoading = false;
  }

  /** Safe handler for window blur (§3.1 safety). */
  onBlur() {
    this.reset();
  }

  /** Safe handler for Escape / cancel key. */
  onEscape() {
    this.reset();
  }

  /**
   * Notify that a grab ended normally (release). Keeps an active tear-snap
   * recoil alive if one just triggered, otherwise clears active load.
   */
  onGrabEnd() {
    this.activeGrab = false;
    this.prevExtension = 0;
    this.filteredRate = 0;
    this.stickSlipPhase = 0;
  }

  /**
   * Trigger snap-release recoil when EVENT_TYPE.TEAR arrives during/right after a grab.
   *
   * @param {{
   *   pullDirX?: number,
   *   pullDirY?: number,
   *   tearProgress?: number,
   *   preset?: number,
   *   strength?: number,
   * }} [info]
   */
  onTear(info = {}) {
    if (!this.enabled || this.intensity <= 0) return;
    const prof = PRESET_HAPTIC_PROFILE[info.preset ?? 1] || PRESET_HAPTIC_PROFILE[1];
    let ux = finiteOr(info.pullDirX, this.lastPullDirX);
    let uy = finiteOr(info.pullDirY, this.lastPullDirY);
    const mag = Math.hypot(ux, uy);
    if (mag > 1e-6) {
      ux /= mag;
      uy /= mag;
    } else {
      ux = this.lastPullDirX;
      uy = this.lastPullDirY;
    }
    const strength = clamp(finiteOr(info.strength, 1.0), 0.25, 1.4);
    this.snapDirX = ux;
    this.snapDirY = uy;
    this.snapDuration = Math.max(0.02, this.cfg.snapDurationSec);
    this.snapTimer = this.snapDuration;
    this.snapPeakBoost = this.cfg.snapGainBoost * prof.recoilScale * strength;
    this.snapPeakImpulse = this.cfg.snapImpulsePxPerSec * prof.recoilScale * strength;
    this.activeGrab = false;
    this.stickSlipPhase = 0;
  }

  /**
   * Advance pseudo-haptics by dt seconds and transform raw hand delta (dx, dy)
   * into virtual cursor delta (out.dx, out.dy).
   *
   * @param {{
   *   dx?: number,
   *   dy?: number,
   *   dt?: number,
   *   grabActive?: boolean,
   *   extension?: number,
   *   extensionRate?: number,
   *   pullDirX?: number,
   *   pullDirY?: number,
   *   tearProgress?: number,
   *   frost?: number,
   *   glue?: number,
   *   preset?: number,
   * }} input
   */
  step(input = {}) {
    const out = this._out;
    const rawDx = finiteOr(input.dx, 0);
    const rawDy = finiteOr(input.dy, 0);
    const dt = clamp(finiteOr(input.dt, 1 / 60), 0, 0.1);

    // Hard off-switch or zero intensity -> exact 1.0x pass-through
    if (!this.enabled || this.intensity <= 0) {
      out.dx = rawDx;
      out.dy = rawDy;
      out.gain = 1.0;
      out.loadGain = 1.0;
      out.detentFactor = 1.0;
      out.materialFactor = 1.0;
      out.snapGain = 1.0;
      out.jitterX = 0;
      out.jitterY = 0;
      out.recoilX = 0;
      out.recoilY = 0;
      out.ghostOffsetX = 0;
      out.ghostOffsetY = 0;
      out.isSnapping = false;
      out.isLoading = false;
      out.flickBypass = 0;
      this.currentGain = 1.0;
      return out;
    }

    const grabActive = Boolean(input.grabActive);
    const ext = Math.max(0, finiteOr(input.extension, 0));
    const tearProg = clamp(finiteOr(input.tearProgress, 0), 0, 1.5);
    const frost = clamp(finiteOr(input.frost, 0), 0, 1);
    const glue = clamp(finiteOr(input.glue, 0), 0, 1);
    const preset = input.preset ?? 1;
    const stiffnessRatio = clamp(finiteOr(input.stiffnessRatio, 1.0), 0.72, 1.45);
    const intensity = this.intensity;

    // Resolve unit pull direction
    let ux = finiteOr(input.pullDirX, 0);
    let uy = finiteOr(input.pullDirY, 0);
    const uMag = Math.hypot(ux, uy);
    if (uMag > 1e-6) {
      ux /= uMag;
      uy /= uMag;
      this.lastPullDirX = ux;
      this.lastPullDirY = uy;
    } else {
      const dMag = Math.hypot(rawDx, rawDy);
      if (dMag > 1e-6) {
        ux = rawDx / dMag;
        uy = rawDy / dMag;
        this.lastPullDirX = ux;
        this.lastPullDirY = uy;
      } else {
        ux = this.lastPullDirX;
        uy = this.lastPullDirY;
      }
    }

    // Extension rate (explicit or exponentially smoothed derivative, dt-invariant)
    let extRate = 0;
    if (Number.isFinite(input.extensionRate)) {
      extRate = input.extensionRate;
      this.filteredRate = extRate;
    } else if (grabActive && this.activeGrab && dt > 1e-5) {
      const instRate = (ext - this.prevExtension) / dt;
      const alpha = 1.0 - Math.exp(-dt / 0.04);
      this.filteredRate += (instRate - this.filteredRate) * alpha;
      extRate = this.filteredRate;
    } else {
      this.filteredRate = 0;
      extRate = 0;
    }
    this.prevExtension = grabActive ? ext : 0;
    this.activeGrab = grabActive;

    // Evaluate snap-release recoil (exact analytic integral over [t0, t1])
    let snapGain = 1.0;
    let recoilX = 0;
    let recoilY = 0;
    let isSnapping = false;
    if (this.snapTimer > 0 && dt > 0) {
      isSnapping = true;
      const t0 = this.snapTimer;
      const t1 = Math.max(0, t0 - dt);
      const stepDt = t0 - t1;
      // Average linear ramp value u_avg = (t0 + t1) / (2 * duration)
      // Integrating u(t) dt = u_avg * stepDt is exact for any subdivision of dt!
      const uAvg = (t0 + t1) / (2.0 * this.snapDuration);
      snapGain = 1.0 + this.snapPeakBoost * uAvg * intensity;
      const recoilDist = this.snapPeakImpulse * uAvg * stepDt * intensity;
      recoilX = this.snapDirX * recoilDist;
      recoilY = this.snapDirY * recoilDist;
      this.snapTimer = t1;
    } else if (this.snapTimer > 0) {
      isSnapping = true;
      const u = this.snapTimer / this.snapDuration;
      snapGain = 1.0 + this.snapPeakBoost * u * intensity;
    }

    // Evaluate grab viscoelastic C/D gain
    let loadGain = 1.0;
    let detentFactor = 1.0;
    let materialFactor = 1.0;
    let rawGain = 1.0;
    let isLoading = false;
    let jitterX = 0;
    let jitterY = 0;
    let flickBypass = 0;

    if (grabActive && !isSnapping) {
      const proj = rawDx * ux + rawDy * uy;
      // Treat near-zero hand motion as loading if extension is present (matches steady tension)
      isLoading = proj >= -1e-6;
      loadGain = computeLoadGain(ext, extRate, tearProg, preset, stiffnessRatio);
      detentFactor = isLoading ? computeDetentFactor(tearProg, this.cfg) : 1.0;
      materialFactor = computeMaterialFactor(frost, glue);
      rawGain = isLoading
        ? loadGain * detentFactor * materialFactor
        : (0.65 + 0.35 * loadGain) * materialFactor;

      // Resistance is for slow, careful pulls; speed is power.
      // At high pointer speed, smoothly release C/D resistance so fast yanks & flicks
      // reach the server at full speed with near-zero virtual cursor lag.
      const speedPx = dt > 1e-5 ? Math.hypot(rawDx, rawDy) / dt : 0;
      const speedWorld = Number.isFinite(input.pointerSpeedWorld) ? Math.max(0, input.pointerSpeedWorld) : 0;
      const uPx = clamp((speedPx - 450) / (1400 - 450), 0, 1);
      const uW = clamp((speedWorld - 0.8) / (2.5 - 0.8), 0, 1);
      const u = Math.max(uPx, uW);
      flickBypass = u * u * (3.0 - 2.0 * u);
      if (flickBypass > 0) {
        rawGain = rawGain + (1.0 - rawGain) * flickBypass;
      }

      // Stick-slip micro-texture perpendicular to pull axis (fades out on fast flicks)
      const env = computeStickSlipEnvelope(tearProg, this.cfg);
      if (env > 0 && dt > 0 && flickBypass < 0.999) {
        const prevSin = Math.sin(this.stickSlipPhase);
        this.stickSlipPhase += 2.0 * Math.PI * this.cfg.stickSlipFreqHz * dt;
        // Keep phase bounded to avoid precision loss over long sessions
        if (this.stickSlipPhase > 1e5) {
          this.stickSlipPhase %= 2.0 * Math.PI;
        }
        const currSin = Math.sin(this.stickSlipPhase);
        const motionWeight = clamp(0.35 + Math.hypot(rawDx, rawDy) / 6.0, 0.35, 1.0);
        const amp = this.cfg.stickSlipMaxPx * env * motionWeight * intensity * (1.0 - flickBypass);
        // Delta of oscillator so cursor jitters cleanly around path without drifting
        const dOsc = (currSin - prevSin) * amp;
        jitterX = -uy * dOsc;
        jitterY = ux * dOsc;
      }
    } else {
      this.stickSlipPhase = 0;
    }

    // Blend with intensity and enforce hard bounds [minGain, maxGain]
    const unblendedGain = isSnapping ? snapGain : rawGain;
    const blendedGain = 1.0 + (unblendedGain - 1.0) * (isSnapping ? 1.0 : intensity);
    const gain = clamp(blendedGain, this.cfg.minGain, this.cfg.maxGain);

    // Apply anisotropic snap gain along snap axis, or isotropic viscoelastic gain during grab
    let outDx;
    let outDy;
    if (isSnapping) {
      const along = rawDx * this.snapDirX + rawDy * this.snapDirY;
      const perpX = rawDx - along * this.snapDirX;
      const perpY = rawDy - along * this.snapDirY;
      outDx = this.snapDirX * (along * gain) + perpX + recoilX;
      outDy = this.snapDirY * (along * gain) + perpY + recoilY;
    } else {
      outDx = rawDx * gain + jitterX;
      outDy = rawDy * gain + jitterY;
    }

    // Update no-lock ghost cursor lag offset (bounded & smooth exponential return on release)
    if (grabActive || isSnapping) {
      this.ghostOffsetX += outDx - rawDx;
      this.ghostOffsetY += outDy - rawDy;
      if (flickBypass > 0 && dt > 0) {
        const catchup = Math.exp(-dt * 30.0 * flickBypass);
        this.ghostOffsetX *= catchup;
        this.ghostOffsetY *= catchup;
      }
      const gMag = Math.hypot(this.ghostOffsetX, this.ghostOffsetY);
      if (gMag > this.cfg.ghostMaxLagPx) {
        const s = this.cfg.ghostMaxLagPx / gMag;
        this.ghostOffsetX *= s;
        this.ghostOffsetY *= s;
      }
    } else if (dt > 0) {
      const decay = Math.exp(-dt / Math.max(0.005, this.cfg.ghostReturnTauSec));
      this.ghostOffsetX *= decay;
      this.ghostOffsetY *= decay;
      if (Math.hypot(this.ghostOffsetX, this.ghostOffsetY) < 0.05) {
        this.ghostOffsetX = 0;
        this.ghostOffsetY = 0;
      }
    }

    this.currentGain = gain;
    this.currentDetent = detentFactor;
    this.currentMaterialFactor = materialFactor;
    this.isLoading = isLoading;

    out.dx = outDx;
    out.dy = outDy;
    out.gain = gain;
    out.loadGain = loadGain;
    out.detentFactor = detentFactor;
    out.materialFactor = materialFactor;
    out.snapGain = snapGain;
    out.jitterX = jitterX;
    out.jitterY = jitterY;
    out.recoilX = recoilX;
    out.recoilY = recoilY;
    out.ghostOffsetX = this.ghostOffsetX;
    out.ghostOffsetY = this.ghostOffsetY;
    out.isSnapping = isSnapping;
    out.isLoading = isLoading;
    out.flickBypass = flickBypass;
    return out;
  }
}
