// SPDX-License-Identifier: Apache-2.0
/**
 * Range physics measures, smooth impact slow-motion pacing, real moving
 * launcher surfaces, and kinematic breakable box barrier control for
 * WebGpuNedoSolver (docs/RANGE.md §5–§6).
 *
 * Pure ES module with zero DOM/WebGL/screen dependencies so it can be
 * imported both by WebGPU tests/harnesses and by Node unit tests.
 */

export const PART_NAMES = Object.freeze([
  "head",
  "torso",
  "pelvis",
  "arm_l",
  "arm_r",
  "leg_l",
  "leg_r",
]);

export const LIMB_NAMES = Object.freeze(["arm_l", "arm_r", "leg_l", "leg_r"]);

export const CORE_PART_INDICES = Object.freeze([0, 1, 2]); // head, torso, pelvis -> knock-out
export const LIMB_PART_INDICES = Object.freeze([3, 4, 5, 6]); // arms, legs -> limb pop

/** Design values from docs/RANGE.md §5–§6 (before real-solver calibration). */
export const RANGE_DV_LIMITS = Object.freeze({
  crushWindowSec: 0.050, // 3 ticks at 60 Hz
  tearHoldSec: 0.033,    // 2 ticks at 60 Hz
  crushBareJPerKg: Object.freeze({
    head: 85,
    torso: 95,
    pelvis: 95,
    arm_l: 55,
    arm_r: 55,
    leg_l: 65,
    leg_r: 65,
  }),
  tearBareRatio: Object.freeze({
    arm_l: 1.70,
    arm_r: 1.70,
    leg_l: 1.75,
    leg_r: 1.75,
  }),
  gearFactors: Object.freeze([1.0, 1.6, 2.4]), // tier 0 (bare), tier 1, tier 2
  slingSpeeds: Object.freeze([14, 20, 26]),
  cannonSpeeds: Object.freeze([18, 26, 34]),
  cannonStrokeM: 0.30,
  slingStrokeM: 1.80,
});

export function gearFactorForTier(tier = 0) {
  const idx = Math.max(0, Math.min(RANGE_DV_LIMITS.gearFactors.length - 1, Math.trunc(Number(tier) || 0)));
  return RANGE_DV_LIMITS.gearFactors[idx];
}

/**
 * Effective crush limits (J/kg over 50 ms) for a given gear load-out
 * `{ helmet: 0|1|2, chestPad: 0|1|2, kneepads: 0|1|2 }`.
 */
export function effectiveCrushLimits(gear = {}, bareLimits = RANGE_DV_LIMITS.crushBareJPerKg) {
  const fHead = gearFactorForTier(gear.helmet ?? 0);
  const fChest = gearFactorForTier(gear.chestPad ?? 0);
  const fKnees = gearFactorForTier(gear.kneepads ?? 0);
  return {
    head: bareLimits.head * fHead,
    torso: bareLimits.torso * fChest,
    pelvis: bareLimits.pelvis * fChest,
    arm_l: bareLimits.arm_l,
    arm_r: bareLimits.arm_r,
    leg_l: bareLimits.leg_l * fKnees,
    leg_r: bareLimits.leg_r * fKnees,
  };
}

/**
 * Effective limb tear limits (stretch ratio held >= 33 ms) for a gear load-out.
 */
export function effectiveTearLimits(gear = {}, bareLimits = RANGE_DV_LIMITS.tearBareRatio) {
  const fKnees = gearFactorForTier(gear.kneepads ?? 0);
  return {
    arm_l: bareLimits.arm_l,
    arm_r: bareLimits.arm_r,
    leg_l: bareLimits.leg_l * fKnees,
    leg_r: bareLimits.leg_r * fKnees,
  };
}

/**
 * Smooth impact slow-motion and GPU-budget substep pacer.
 *
 * Keeps every display frame strictly inside the desktop GPU budget by capping
 * the number of split substeps executed per display frame during hard impacts,
 * spreading split substeps cleanly across frames (bullet-time squash) with
 * smooth ramp-in and ramp-out. Never moves the camera and keeps the contact
 * substep `dtSub = baseDt / needSplit` converged (unclamped force).
 */
export class ImpactSlowMotionPacer {
  constructor(opts = {}) {
    this.baseDt = opts.baseDt ?? (1.0 / 300.0);
    this.tickHz = opts.tickHz ?? 60;
    this.baseSubsteps = opts.baseSubsteps ?? Math.max(1, Math.round((1.0 / this.tickHz) / this.baseDt));
    this.maxDispPerSubstep = opts.maxDispPerSubstep ?? 0.034; // m: half of r=8 DAT reach (68 mm)
    this.maxImpactSubstepsPerFrame = opts.maxImpactSubstepsPerFrame ?? 1;
    this.targetGpuMs = opts.targetGpuMs ?? (1000 / this.tickHz) * 0.72; // leave >=28% headroom for render
    this.flightQueryRadius = opts.flightQueryRadius ?? 0.020;
    this.impactQueryRadius = opts.impactQueryRadius ?? 0.008;
    this.maxSplit = opts.maxSplit ?? 8;
    this.speedThreshold = opts.speedThreshold ?? 12.0; // m/s
    this.rampInLeadSec = opts.rampInLeadSec ?? 0.026;
    this.holdOutFrames = opts.holdOutFrames ?? 3;
    this.rampOutStep = opts.rampOutStep ?? 0.12;
    this.rampOutAlpha = opts.rampOutAlpha ?? 0.28;

    this.timeScale = 1.0;
    this._smoothScale = 1.0;
    this.curSplit = 1;
    this.lockedImpactSplit = 1;
    this._ewmaSubstepMs = 2.0;
    this._holdCounter = 0;
    this._wasInContact = false;
    this._history = [];
  }

  reset() {
    this.timeScale = 1.0;
    this._smoothScale = 1.0;
    this.curSplit = 1;
    this.lockedImpactSplit = 1;
    this._ewmaSubstepMs = 2.0;
    this._holdCounter = 0;
    this._wasInContact = false;
    this._history = [];
  }

  /**
   * Feed back the last display frame's measured GPU time so hard pancake-squash
   * frames automatically throttle substeps/frame to stay inside `targetGpuMs`.
   */
  observeFrameGpuMs(gpuMs, nSubsteps) {
    if (!(gpuMs > 0) || !(nSubsteps > 0)) return;
    const perSub = gpuMs / nSubsteps;
    // Fast attack on load spikes (reacts in 1 frame), smooth decay after rebound
    const alpha = perSub > this._ewmaSubstepMs ? 0.72 : 0.20;
    this._ewmaSubstepMs = this._ewmaSubstepMs * (1.0 - alpha) + perSub * alpha;
  }

  _budgetSubsteps(cap) {
    if (!(this.targetGpuMs > 0) || !(this._ewmaSubstepMs > 0)) return cap;
    const est = Math.floor(this.targetGpuMs / this._ewmaSubstepMs);
    return Math.max(1, Math.min(cap, est));
  }

  requiredSplitForSpeed(speed) {
    if (!Number.isFinite(speed) || speed <= this.speedThreshold) return 1;
    return Math.min(this.maxSplit, Math.max(1, Math.ceil((speed * this.baseDt) / this.maxDispPerSubstep)));
  }

  /**
   * Plan the next display frame's substep size and substep count.
   *
   * @param {object} state
   * @param {{min:number[], max:number[]}} state.aabb - World AABB of Boop
   * @param {number[]} state.vmin - Min world velocity [vx, vy, vz]
   * @param {number[]} state.vmax - Max world velocity [vx, vy, vz]
   * @param {Array<{axis:'x'|'y', pos:number, dir:1|-1}>} [state.surfaces] - Active impact planes
   *   (`dir: 1` means Boop approaches from `< pos` moving `+axis`, e.g. right wall/vertical barrier;
   *    `dir: -1` means Boop approaches from `> pos` moving `-axis`, e.g. floor/horizontal roof)
   * @param {boolean} [state.inContact] - True if currently in active contact with any rigid surface
   */
  planFrame({ aabb, vmin, vmax, surfaces = [], inContact = false } = {}) {
    let minTtc = Infinity;
    let maxApproachSpeed = 0;
    let minGap = Infinity;

    if (aabb && vmin && vmax) {
      for (const surf of surfaces) {
        const ax = surf.axis === "y" ? 1 : 0;
        const dir = surf.dir >= 0 ? 1 : -1;
        const gap = dir > 0 ? (surf.pos - aabb.max[ax]) : (aabb.min[ax] - surf.pos);
        const vApp = dir > 0 ? vmax[ax] : (-vmin[ax]);
        if (gap < minGap) minGap = gap;
        if (vApp > 0.5) {
          const ttc = Math.max(0, gap) / vApp;
          if (ttc < minTtc) minTtc = ttc;
          if (vApp > maxApproachSpeed && gap <= Math.max(0.12, vApp * (this.rampInLeadSec + 0.02))) {
            maxApproachSpeed = vApp;
          }
        }
      }
    }

    const bodySpeed = (vmin && vmax)
      ? Math.max(
          Math.abs(vmin[0]), Math.abs(vmax[0]),
          Math.abs(vmin[1]), Math.abs(vmax[1])
        )
      : 0;
    const nearSurface = minGap <= 0.06;
    const contactActive = Boolean(inContact || (nearSurface && (maxApproachSpeed > this.speedThreshold || this._wasInContact)));

    // Determine required convergence split for approaching / active impact
    let needSplit = 1;
    if (contactActive) {
      needSplit = Math.max(
        this.lockedImpactSplit,
        this.requiredSplitForSpeed(Math.max(maxApproachSpeed, bodySpeed))
      );
      this.lockedImpactSplit = needSplit;
      this._holdCounter = this.holdOutFrames;
      this._wasInContact = true;
    } else if (minTtc <= this.rampInLeadSec && maxApproachSpeed > this.speedThreshold) {
      needSplit = this.requiredSplitForSpeed(maxApproachSpeed);
      if (minTtc <= 0.018) {
        this.lockedImpactSplit = Math.max(this.lockedImpactSplit, needSplit);
      }
    } else {
      this._wasInContact = false;
      if (this._holdCounter > 0) {
        this._holdCounter -= 1;
        needSplit = this.lockedImpactSplit;
      } else {
        this.lockedImpactSplit = 1;
        needSplit = 1;
      }
    }

    let chosenSplit = 1;
    let nSubsteps = this.baseSubsteps;
    const impactCap = this._budgetSubsteps(Math.min(this.maxImpactSubstepsPerFrame, Math.max(1, this.baseSubsteps)));

    if (contactActive) {
      // Hard impact: lock to converged split and cap GPU substeps per display frame (1 on hard hits)
      chosenSplit = needSplit;
      nSubsteps = impactCap;
      this._smoothScale = (nSubsteps / chosenSplit) / this.baseSubsteps;
      this.timeScale = this._smoothScale;
    } else if (minTtc <= this.rampInLeadSec && needSplit > 1) {
      // Smooth anticipation ramp-in before contact (smoothstep on ttc):
      // Pre-throttles to `impactCap` (1 substep) before wall touch so the first contact frame never spikes!
      const u = Math.max(0, Math.min(1, (this.rampInLeadSec - minTtc) / Math.max(1e-4, this.rampInLeadSec - 0.012)));
      const smooth = u * u * (3 - 2 * u);
      const impactScale = (impactCap / needSplit) / this.baseSubsteps;
      this._smoothScale = Math.min(this._smoothScale, 1.0 - smooth * (1.0 - impactScale));
      chosenSplit = minTtc <= 0.022 ? needSplit : Math.max(1, Math.min(needSplit, Math.ceil(1 + smooth * (needSplit - 1))));
      const rawSubs = Math.round(this._smoothScale * this.baseSubsteps * chosenSplit);
      const preContactCap = (minTtc <= 0.022 || chosenSplit > 1)
        ? impactCap
        : Math.max(impactCap, Math.min(this.baseSubsteps, Math.ceil(this.baseSubsteps * (1.0 - 0.7 * smooth))));
      const budgetCap = this._budgetSubsteps(preContactCap);
      nSubsteps = Math.max(1, Math.min(budgetCap, rawSubs));
      this.timeScale = (nSubsteps / chosenSplit) / this.baseSubsteps;
    } else if (this._holdCounter > 0 && this.lockedImpactSplit > 1) {
      // Post-rebound slow-mo hold (shows elastic pop-off cleanly)
      chosenSplit = this.lockedImpactSplit;
      nSubsteps = Math.min(impactCap, Math.max(1, Math.round(this._smoothScale * this.baseSubsteps * chosenSplit)));
      this.timeScale = (nSubsteps / chosenSplit) / this.baseSubsteps;
    } else if (this._smoothScale < 0.999) {
      // Smooth ramp-out back to 1.0x real time without ever exceeding GPU budget
      const delta = Math.min(this.rampOutStep, (1.0 - this._smoothScale) * this.rampOutAlpha + 0.035);
      this._smoothScale = Math.min(1.0, this._smoothScale + delta);
      if (this._smoothScale >= 0.96) {
        this._smoothScale = 1.0;
        chosenSplit = 1;
        nSubsteps = this._budgetSubsteps(this.baseSubsteps);
        this.timeScale = nSubsteps / this.baseSubsteps;
      } else {
        // Use split=2 during lower half of ramp-out for finer timeScale steps, then split=1
        chosenSplit = this._smoothScale < 0.40 ? 2 : 1;
        const cap = chosenSplit > 1 ? impactCap : this._budgetSubsteps(this.baseSubsteps);
        nSubsteps = Math.max(1, Math.min(cap, Math.round(this._smoothScale * this.baseSubsteps * chosenSplit)));
        this.timeScale = (nSubsteps / chosenSplit) / this.baseSubsteps;
      }
    } else {
      chosenSplit = 1;
      nSubsteps = this._budgetSubsteps(this.baseSubsteps);
      this._smoothScale = 1.0;
      this.timeScale = nSubsteps / this.baseSubsteps;
    }

    this.curSplit = chosenSplit;
    const dtSub = this.baseDt / chosenSplit;
    const simDt = nSubsteps * dtSub;
    const queryRadius = (chosenSplit > 1 || contactActive || minTtc <= this.rampInLeadSec)
      ? this.impactQueryRadius
      : this.flightQueryRadius;
    const plan = {
      dtSub,
      curSplit: chosenSplit,
      nSubsteps,
      timeScale: this.timeScale,
      simDt,
      queryRadius,
      inSlowMo: this.timeScale < 0.999,
      contactActive,
      minTtc: Number.isFinite(minTtc) ? minTtc : null,
      cameraMoved: false,
    };
    this._history.push(plan);
    return plan;
  }

  get history() {
    return this._history;
  }
}

/**
 * Section 6(a): Per-part crush load tracker.
 * Computes exact simulated-time-weighted moving mean of specific elastic energy
 * (J/kg) per body part over `windowSec` (default 50 ms = 3 ticks at 60 Hz), so
 * a single-substep spike never kills and impact slow-motion never biases crush.
 */
export class PartCrushTracker {
  constructor(opts = {}) {
    this.windowSec = opts.windowSec ?? RANGE_DV_LIMITS.crushWindowSec;
    this.partNames = opts.partNames ? opts.partNames.slice() : PART_NAMES.slice();
    this.nParts = this.partNames.length;
    this.samples = []; // { tStart, tEnd, dt, vals: Float64Array(nParts) }
    this.currentMean = new Float64Array(this.nParts);
    this.peakMean = new Float64Array(this.nParts);
    this.peakInstant = new Float64Array(this.nParts);
    this.peakMeanTime = new Float64Array(this.nParts);
    this.simTime = 0;
  }

  reset() {
    this.samples.length = 0;
    this.currentMean.fill(0);
    this.peakMean.fill(0);
    this.peakInstant.fill(0);
    this.peakMeanTime.fill(0);
    this.simTime = 0;
  }

  /**
   * Record one interval `[tEnd - dt, tEnd]` with specific elastic energies `partEnergyPerKg` (J/kg).
   */
  push(dt, partEnergyPerKg) {
    if (!(dt > 0)) return this.snapshot();
    const tStart = this.simTime;
    const tEnd = tStart + dt;
    this.simTime = tEnd;

    const vals = new Float64Array(this.nParts);
    for (let p = 0; p < this.nParts; p++) {
      const v = Math.max(0, Number(partEnergyPerKg[p]) || 0);
      vals[p] = v;
      if (v > this.peakInstant[p]) this.peakInstant[p] = v;
    }
    this.samples.push({ tStart, tEnd, dt, vals });

    // Prune samples entirely older than [tEnd - windowSec, tEnd]
    const winStart = tEnd - this.windowSec;
    while (this.samples.length > 0 && this.samples[0].tEnd <= winStart - 1e-12) {
      this.samples.shift();
    }

    // Exact integral over [winStart, tEnd] divided by windowSec (so partial startup
    // before 50 ms cannot inflate an early 1-substep spike into a full-window mean!)
    const invW = 1.0 / this.windowSec;
    for (let p = 0; p < this.nParts; p++) {
      let integral = 0;
      for (let i = 0; i < this.samples.length; i++) {
        const s = this.samples[i];
        const a = Math.max(s.tStart, winStart);
        const b = s.tEnd;
        if (b > a) integral += s.vals[p] * (b - a);
      }
      const mean = integral * invW;
      this.currentMean[p] = mean;
      if (mean > this.peakMean[p]) {
        this.peakMean[p] = mean;
        this.peakMeanTime[p] = tEnd;
      }
    }
    return this.snapshot();
  }

  snapshot() {
    const current = {};
    const peak50ms = {};
    const peakInstant = {};
    for (let p = 0; p < this.nParts; p++) {
      const name = this.partNames[p];
      current[name] = this.currentMean[p];
      peak50ms[name] = this.peakMean[p];
      peakInstant[name] = this.peakInstant[p];
    }
    return { simTime: this.simTime, current, peak50ms, peakInstant };
  }

  /**
   * Evaluate peak 50 ms crush loads against effective limits (knock-out vs limb pop).
   */
  evaluate(gear = {}, bareLimits = RANGE_DV_LIMITS.crushBareJPerKg) {
    const limits = effectiveCrushLimits(gear, bareLimits);
    let knockedOut = false;
    let poppedLimbs = [];
    let worstPart = null;
    let worstRatio = 0;
    const ratios = {};
    for (let p = 0; p < this.nParts; p++) {
      const name = this.partNames[p];
      const lim = limits[name];
      const ratio = lim > 0 ? this.peakMean[p] / lim : 0;
      ratios[name] = ratio;
      if (ratio > worstRatio) {
        worstRatio = ratio;
        worstPart = name;
      }
      if (ratio > 1.0) {
        if (p <= 2) knockedOut = true;
        else poppedLimbs.push(name);
      }
    }
    return {
      whole: !knockedOut && poppedLimbs.length === 0,
      knockedOut,
      poppedLimbs,
      worstPart,
      worstRatio,
      ratios,
      limits,
      peak50ms: this.snapshot().peak50ms,
    };
  }
}

/**
 * Section 6(b): Compute instantaneous limb bone stretch ratios from Morton positions
 * and canonical `limb_bones` metadata exported by `export_weights.py`.
 */
export function computeLimbStretchRatios(positionsMorton, limbBones) {
  const out = {};
  for (const limb of LIMB_NAMES) {
    const b = limbBones && limbBones[limb];
    if (!b || !b.root_verts_morton?.length || !b.tip_verts_morton?.length || !(b.rest_length > 0)) {
      out[limb] = 1.0;
      continue;
    }
    let rx = 0, ry = 0, rz = 0;
    const rv = b.root_verts_morton;
    for (let i = 0; i < rv.length; i++) {
      const idx = rv[i] * 3;
      rx += positionsMorton[idx];
      ry += positionsMorton[idx + 1];
      rz += positionsMorton[idx + 2];
    }
    rx /= rv.length; ry /= rv.length; rz /= rv.length;

    let tx = 0, ty = 0, tz = 0;
    const tv = b.tip_verts_morton;
    for (let i = 0; i < tv.length; i++) {
      const idx = tv[i] * 3;
      tx += positionsMorton[idx];
      ty += positionsMorton[idx + 1];
      tz += positionsMorton[idx + 2];
    }
    tx /= tv.length; ty /= tv.length; tz /= tv.length;

    const dx = tx - rx, dy = ty - ry, dz = tz - rz;
    const len = Math.sqrt(dx * dx + dy * dy + dz * dz);
    out[limb] = len / b.rest_length;
  }
  return out;
}

/**
 * Section 6(b): Limb tear tracker — bone stretch ratio held continuously for `holdSec`
 * (default 33 ms = 2 ticks at 60 Hz).
 */
export class LimbTearTracker {
  constructor(limbBones, opts = {}) {
    this.limbBones = limbBones || {};
    this.holdSec = opts.holdSec ?? RANGE_DV_LIMITS.tearHoldSec;
    this.samples = []; // { tStart, tEnd, ratios }
    this.currentHeld = { arm_l: 1.0, arm_r: 1.0, leg_l: 1.0, leg_r: 1.0 };
    this.peakHeld = { arm_l: 1.0, arm_r: 1.0, leg_l: 1.0, leg_r: 1.0 };
    this.peakInstant = { arm_l: 1.0, arm_r: 1.0, leg_l: 1.0, leg_r: 1.0 };
    this.simTime = 0;
  }

  reset() {
    this.samples.length = 0;
    for (const l of LIMB_NAMES) {
      this.currentHeld[l] = 1.0;
      this.peakHeld[l] = 1.0;
      this.peakInstant[l] = 1.0;
    }
    this.simTime = 0;
  }

  pushPositions(dt, positionsMorton) {
    const ratios = computeLimbStretchRatios(positionsMorton, this.limbBones);
    return this.pushRatios(dt, ratios);
  }

  pushRatios(dt, ratios) {
    if (!(dt > 0)) return this.snapshot();
    const tStart = this.simTime;
    const tEnd = tStart + dt;
    this.simTime = tEnd;

    const copy = {};
    for (const l of LIMB_NAMES) {
      const r = Number(ratios[l]) || 1.0;
      copy[l] = r;
      if (r > this.peakInstant[l]) this.peakInstant[l] = r;
    }
    this.samples.push({ tStart, tEnd, ratios: copy });

    const winStart = tEnd - this.holdSec;
    while (this.samples.length > 0 && this.samples[0].tEnd <= winStart - 1e-12) {
      this.samples.shift();
    }

    const covered = tEnd >= this.holdSec - 1e-9;
    for (const l of LIMB_NAMES) {
      if (!covered) {
        this.currentHeld[l] = 1.0;
        continue;
      }
      let minR = Infinity;
      for (let i = 0; i < this.samples.length; i++) {
        if (this.samples[i].tEnd > winStart + 1e-12) {
          const r = this.samples[i].ratios[l];
          if (r < minR) minR = r;
        }
      }
      const held = Number.isFinite(minR) ? minR : 1.0;
      this.currentHeld[l] = held;
      if (held > this.peakHeld[l]) this.peakHeld[l] = held;
    }
    return this.snapshot();
  }

  snapshot() {
    return {
      simTime: this.simTime,
      currentHeld: { ...this.currentHeld },
      peakHeld: { ...this.peakHeld },
      peakInstant: { ...this.peakInstant },
    };
  }

  evaluate(gear = {}, bareLimits = RANGE_DV_LIMITS.tearBareRatio) {
    const limits = effectiveTearLimits(gear, bareLimits);
    const poppedLimbs = [];
    let worstLimb = null;
    let worstRatio = 0;
    const ratios = {};
    for (const l of LIMB_NAMES) {
      const r = this.peakHeld[l] / limits[l];
      ratios[l] = r;
      if (r > worstRatio) {
        worstRatio = r;
        worstLimb = l;
      }
      if (this.peakHeld[l] > limits[l]) poppedLimbs.push(l);
    }
    return {
      whole: poppedLimbs.length === 0,
      poppedLimbs,
      worstLimb,
      worstRatio,
      ratios,
      limits,
      peakHeld: { ...this.peakHeld },
      peakInstant: { ...this.peakInstant },
    };
  }
}

/**
 * Section 6(c): Real moving launch surface (Sling = long soft stroke,
 * Spring Cannon = short hard 0.30 m stroke).
 *
 * Uses a smooth zero-jerk cosine velocity ramp:
 *   v(t) = vTarget * 0.5 * (1 - cos(pi * t / T)),   T = 2 * strokeM / vTarget
 *   s(t) = strokeM * (t / T - sin(pi * t / T) / pi)
 * or constant acceleration (`profile: "const_accel"`):
 *   s(t) = strokeM * (t / T)^2,   T = 2 * strokeM / vTarget
 * Once t >= T the surface detaches cleanly (`[0, 0, 0, 0]`) so Boop flies off freely.
 */
export class MovingLauncherSurface {
  constructor({
    kind = "cannon",
    targetSpeed = 26.0,
    strokeM = null,
    angleRad = 0.0,
    startD = 0.0,
    profile = "cosine",
  } = {}) {
    this.kind = kind;
    this.targetSpeed = Math.max(0.1, Number(targetSpeed));
    this.strokeM = strokeM != null
      ? Math.max(0.05, Number(strokeM))
      : (kind === "sling" ? RANGE_DV_LIMITS.slingStrokeM : RANGE_DV_LIMITS.cannonStrokeM);
    this.nx = Math.cos(angleRad);
    this.ny = Math.sin(angleRad);
    this.startD = Number(startD) || 0.0;
    this.profile = profile;
    this.durationSec = (2.0 * this.strokeM) / this.targetSpeed;
    this.peakAccel = profile === "const_accel"
      ? (this.targetSpeed * this.targetSpeed) / (2.0 * this.strokeM)
      : (Math.PI / 4.0) * (this.targetSpeed * this.targetSpeed) / this.strokeM;
  }

  /**
   * Compute exact start plane coordinate flush behind Boop's trailing vertex
   * along launch normal `(nx, ny)` so contact starts with zero penetration.
   */
  static startPlaneBehindBody(positionsMorton, angleRad = 0.0, clearance = 0.0015) {
    const nx = Math.cos(angleRad);
    const ny = Math.sin(angleRad);
    let minS = Infinity;
    const n = positionsMorton.length / 3;
    for (let i = 0; i < n; i++) {
      const s = positionsMorton[i * 3] * nx + positionsMorton[i * 3 + 1] * ny;
      if (s < minS) minS = s;
    }
    return minS - clearance;
  }

  displacementAt(t) {
    if (t <= 0) return 0;
    if (t >= this.durationSec) return this.strokeM;
    const u = t / this.durationSec;
    if (this.profile === "const_accel") {
      return this.strokeM * u * u;
    }
    return this.strokeM * (u - Math.sin(Math.PI * u) / Math.PI);
  }

  velocityAt(t) {
    if (t <= 0 || t >= this.durationSec) return 0;
    const u = t / this.durationSec;
    if (this.profile === "const_accel") {
      return this.targetSpeed * u;
    }
    return this.targetSpeed * 0.5 * (1.0 - Math.cos(Math.PI * u));
  }

  /**
   * Return `[plane_d, nx, ny, disp_n]` for substep `[tPrev, tPrev + dt]`,
   * or `[0, 0, 0, 0]` once the stroke finishes and releases Boop.
   */
  pusherVecForSubstep(tPrev, dt) {
    if (tPrev >= this.durationSec) return [0, 0, 0, 0];
    const tNext = Math.min(this.durationSec, tPrev + dt);
    const s0 = this.displacementAt(tPrev);
    const s1 = this.displacementAt(tNext);
    return [this.startD + s1, this.nx, this.ny, s1 - s0];
  }
}

/**
 * Section 6(d): Kinematic box barrier controller.
 * Accumulates summed normal impulse `sum(Fn * dt)` each substep and clears the
 * barrier on the exact substep where the sum reaches `impulseNeedNs`.
 */
export class KinematicBarrierController {
  constructor({
    box = [0, 0, 0, 0],
    impulseNeedNs = 50.0,
    faceMode = "normal", // "normal" | "+x" | "-y" | "-x" | "+y"
  } = {}) {
    this.initialBox = box.slice(0, 4);
    this.activeBox = box.slice(0, 4);
    this.impulseNeedNs = Math.max(0.0, Number(impulseNeedNs) || 0.0);
    this.faceMode = faceMode;
    this.reset();
  }

  reset() {
    this.activeBox = this.initialBox.slice(0, 4);
    this.broken = false;
    this.breakSubstep = null;
    this.breakSimTime = null;
    this.summedImpulseNs = 0.0;
    this.peakForceN = 0.0;
    this.contactSubsteps = 0;
  }

  _extractNormalForce(barrierForce) {
    if (!barrierForce) return 0.0;
    const [fx, fy, fn] = barrierForce;
    if (this.faceMode === "+x") return Math.max(0.0, fx);
    if (this.faceMode === "-x") return Math.max(0.0, -fx);
    if (this.faceMode === "-y") return Math.max(0.0, -fy);
    if (this.faceMode === "+y") return Math.max(0.0, fy);
    return Math.max(0.0, fn);
  }

  /**
   * Update accumulator for one completed substep.
   * Uses `momentumImpulseNs` (whole-body normal impulse including unilateral DAT reaction)
   * when provided and in contact with the barrier, falling back to penalty `Fn * dt`.
   * Returns `{ brokeNow, broken, activeBox, forceN, impulseStepNs, summedImpulseNs }`.
   */
  observeSubstep({ barrierForce, barrierContacts = 0, momentumImpulseNs = null, dt, substepIndex = 0, simTime = 0.0 }) {
    if (this.broken) {
      return {
        brokeNow: false,
        broken: true,
        activeBox: [0, 0, 0, 0],
        forceN: 0,
        impulseStepNs: 0,
        summedImpulseNs: this.summedImpulseNs,
      };
    }
    const penaltyForceN = this._extractNormalForce(barrierForce);
    const inContact = barrierContacts > 0 || penaltyForceN > 0;
    // When whole-body momentum impulse is supplied, use pure Newton's 2nd law impulse
    // during active contact (captures both penalty & unilateral DAT reaction without
    // double-counting static resting penalty once momentum transfer ceases).
    let impulseStepNs = 0.0;
    if (momentumImpulseNs != null) {
      impulseStepNs = inContact ? Math.max(0.0, momentumImpulseNs) : 0.0;
    } else {
      impulseStepNs = penaltyForceN * dt;
    }
    const forceN = dt > 0 ? impulseStepNs / dt : penaltyForceN;
    if (impulseStepNs > 0) {
      this.contactSubsteps += 1;
      if (forceN > this.peakForceN) this.peakForceN = forceN;
      this.summedImpulseNs += impulseStepNs;
    }
    let brokeNow = false;
    if (this.impulseNeedNs > 0 && this.summedImpulseNs >= this.impulseNeedNs) {
      this.broken = true;
      this.breakSubstep = substepIndex;
      this.breakSimTime = simTime;
      this.activeBox = [0, 0, 0, 0];
      brokeNow = true;
    }
    return {
      brokeNow,
      broken: this.broken,
      activeBox: this.activeBox.slice(),
      forceN,
      impulseStepNs,
      summedImpulseNs: this.summedImpulseNs,
    };
  }
}
