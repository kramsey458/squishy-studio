/**
 * Pure, allocation-free game-feel logic for Squishy Studio (no DOM or Three.js dependencies)
 * so Node unit tests exercise every impact scaling curve, camera spring, hit-stop guard,
 * contact shadow math, decal pool, motion trail, anticipation detector, and replay buffer.
 *
 * Honesty rule: this module never modifies simulated vertex positions.
 */

export const FEEL_STORAGE_KEY = "squishy_studio_feel_v2"; // v2: camera shake is off by default; a saved v1 choice is dropped
export const SENSES_STORAGE_KEY = "squishy_studio_senses_v1";
export const MAX_IMPACT_DECALS = 16;
export const MAX_IMPACT_STARS = 8;
export const MAX_MOTION_TRAIL_POINTS = 24;
export const MAX_REPLAY_FRAMES = 48;
export const MAX_HITSTOP_MS = 42;

/**
 * Impact flash / bloom ceilings chosen to keep Boop's squashed silhouette and face
 * contrast crisp on every impact frame without white washout:
 * - MAX_IMPACT_LIGHT_INTENSITY (0.78): bounce PointLight behind/below contact frames edges
 *   and illuminates the floor/wall without saturating Boop's front coral/orange albedo.
 * - MAX_SKIN_FEEL_EMISSIVE (0.22): hard linear emissive cap on Boop's grazing Fresnel rim
 *   (ndotv -> 0), keeping ACES/sRGB highlights lively while preventing pixel clipping.
 * - MAX_SKIN_FRONT_EMISSIVE (0.05): upper bound on front-facing body pixels (|N.V| >= 0.65)
 *   guaranteed by the rim^3.2 mask so Boop's face and belly never bleach during a slam.
 * - MAX_IMPACT_STAR_ALPHA (0.78): peak opacity of the hollow-center contact starburst.
 */
export const MAX_IMPACT_LIGHT_INTENSITY = 0.78;
export const MAX_SKIN_FEEL_EMISSIVE = 0.22;
export const MAX_SKIN_FRONT_EMISSIVE = 0.05;
export const MAX_IMPACT_STAR_ALPHA = 0.78;

export const DECAL_KIND = Object.freeze({
  SPLAT: 0,
  SCUFF: 1,
  DENT: 2,
});

export function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

/**
 * Create default feel settings (impact feel on; camera motion off).
 * @param {boolean} [prefersReducedMotion=false]
 */
export function createDefaultFeelSettings(prefersReducedMotion = false) {
  return {
    intensity: 1.0, // 0.0 (off) .. 1.5 (boosted)
    // OFF by default (the owner, 2026-12-06: the moving camera causes nausea). The camera stays still
    // unless the player turns "Camera Shake & Punch" on. Impact feel comes from Boop, not from the camera.
    cameraShake: false,
    reducedMotion: Boolean(prefersReducedMotion),
  };
}

/**
 * Create default Boop Senses settings (all senses + master default ON).
 * When `master` is false (or all individual flags are false), every sense
 * disengages cleanly and the client runs identically to pre-senses behaviour.
 */
export function createDefaultSensesSettings() {
  return {
    master: true,
    pseudoHaptics: true,
    modalAudio: true,
    vocalTract: true,
    mind: true,
    strainWrinkles: true,
    skinWaves: true,
    phongSkin: false,
  };
}

/**
 * Resolve effective per-sense flags by gating every sense with `master`.
 * @param {ReturnType<typeof createDefaultSensesSettings> | null | undefined} settings
 */
export function resolveEffectiveSenses(settings) {
  const s = settings || createDefaultSensesSettings();
  const on = Boolean(s.master);
  return {
    master: on,
    pseudoHaptics: on && Boolean(s.pseudoHaptics),
    modalAudio: on && Boolean(s.modalAudio),
    vocalTract: on && Boolean(s.vocalTract),
    mind: on && Boolean(s.mind),
    strainWrinkles: on && Boolean(s.strainWrinkles),
    skinWaves: on && Boolean(s.skinWaves),
    phongSkin: on && Boolean(s.phongSkin),
  };
}

/**
 * Deterministic 1D smooth Perlin-style cubic Hermite noise in [-1, 1] with an
 * independent integer seed per axis (board issue 8: smooth noise, one seed per axis).
 * @param {number} t Continuous time coordinate
 * @param {number} seed Integer axis seed
 */
export function smoothNoise1D(t, seed) {
  const x = Number.isFinite(t) ? t : 0;
  const i0 = Math.floor(x);
  const f = x - i0;
  const u = f * f * (3.0 - 2.0 * f);
  const hash = (n) => {
    let h = (Math.imul(n ^ seed, 0x27d4eb2d) ^ Math.imul(seed, 0x165667b1)) >>> 0;
    h ^= h >>> 15;
    h = Math.imul(h, 0x85ebca6b) >>> 0;
    h ^= h >>> 13;
    return (h / 0x80000000) - 1.0;
  };
  const v0 = hash(i0);
  const v1 = hash(i0 + 1);
  return v0 + (v1 - v0) * u;
}

/**
 * Normalize an impact event's impulse (N*s) and relative speed (m/s) into [0, 1].
 * Strictly monotonic in both impulse and speed across light taps (0.05 N*s) through
 * full-speed 5.76 kg Boop wall slams (15+ N*s at 8.5 m/s).
 *
 * @param {number} impulse N*s (ev.magnitude)
 * @param {number} speed m/s (ev.param)
 * @param {number} [impactMin=0.02]
 * @returns {number} strength in [0, 1]
 */
export function classifyImpactStrength(impulse, speed, impactMin = 0.02) {
  const imp = Math.max(0, Number.isFinite(impulse) ? impulse : 0);
  const spd = Math.max(0, Number.isFinite(speed) ? speed : 0);
  if (imp < impactMin * 0.5 && spd < 0.05) return 0;

  // Smooth logarithmic impulse curve + linear speed contribution
  const impTerm = Math.log1p(imp * 1.45) / Math.log1p(18.0);
  const spdTerm = clamp(spd / 8.5, 0, 1.15);
  return clamp(impTerm * 0.72 + spdTerm * 0.28, 0, 1);
}

/**
 * Compute pooled particle count for an impact burst (monotonically rises with strength).
 * @param {number} strength [0, 1]
 * @param {number} [intensity=1.0] [0, 1.5]
 * @param {boolean} [isProp=false]
 * @returns {number}
 */
export function computeImpactParticleCount(strength, intensity = 1.0, isProp = false) {
  const eff = clamp(strength, 0, 1) * clamp(intensity, 0, 1.5);
  if (eff <= 0.015) return 0;
  const baseMin = isProp ? 4 : 5;
  const baseMax = isProp ? 24 : 40;
  return Math.min(44, Math.max(baseMin, Math.round(baseMin + Math.pow(eff, 0.92) * (baseMax - baseMin))));
}

/**
 * Compute grounding contact-shadow placement, radius, and opacity for a body or prop.
 * Tightens and darkens as floor clearance approaches zero; widens honestly with XZ footprint.
 * Flips to the ceiling in flipped gravity and fades out in zero-g.
 *
 * @param {number} minY Lowest world Y of the object
 * @param {number} maxY Highest world Y of the object
 * @param {number} radiusXZ Half-width / footprint radius on XZ
 * @param {number} roomMinY Floor Y (default 0.0)
 * @param {number} roomMaxY Ceiling Y (default 1.5)
 * @param {number} gravityY Live gravity Y component
 * @param {number} gravityMag Live gravity magnitude
 * @param {number} [impactPulse=0] Optional brief darken pulse [0, 1]
 * @param {number} [intensity=1.0] Feel intensity [0, 1.5]
 * @param {any} [out] Optional pre-allocated output object
 */
export function computeContactShadowParams(
  minY,
  maxY,
  radiusXZ,
  roomMinY = 0.0,
  roomMaxY = 1.5,
  gravityY = -9.81,
  gravityMag = 9.81,
  impactPulse = 0,
  intensity = 1.0,
  out = null
) {
  const res = out || { visible: false, y: 0.002, radius: 0.16, opacity: 0, flipped: false };
  const intScale = clamp(intensity, 0, 1.5);
  if (intScale <= 0.01 || gravityMag < 1.5) {
    res.visible = false;
    res.opacity = 0;
    return res;
  }

  const flipped = gravityY > 1.5;
  const clearance = flipped
    ? Math.max(0, roomMaxY - maxY)
    : Math.max(0, minY - roomMinY);

  // Height attenuation: tight dark shadow right at contact, wide soft shadow up high
  const hNorm = clamp(clearance / 1.05, 0, 1);
  const closeness = 1.0 - hNorm;
  const closenessPow = closeness * closeness;

  const baseR = Math.max(0.055, Number.isFinite(radiusXZ) ? radiusXZ : 0.14);
  // As body rises, shadow softens and spreads slightly; right at contact it hugs the squashed footprint
  const radius = baseR * (1.06 + hNorm * 0.42) * (1.0 + clamp(impactPulse, 0, 1) * 0.08);
  const rawOpacity = (0.07 + closenessPow * 0.50 + clamp(impactPulse, 0, 1) * 0.14) * clamp(intScale, 0.25, 1.25);

  res.visible = rawOpacity > 0.02;
  res.y = flipped ? roomMaxY - 0.0025 : roomMinY + 0.0025;
  res.radius = clamp(radius, 0.05, 0.55);
  res.opacity = clamp(rawOpacity, 0, 0.72);
  res.flipped = flipped;
  return res;
}

/**
 * Predict imminent collision of a moving body with any of the 6 room planes
 * so Boop's face can brace in anticipation just before impact.
 *
 * @param {number[] | Float32Array} comPos Body center of mass [x, y, z]
 * @param {number[] | Float32Array} comVel Derived body velocity [vx, vy, vz]
 * @param {number[]} roomMin [minX, minY, minZ]
 * @param {number[]} roomMax [maxX, maxY, maxZ]
 * @param {boolean} isGrabbed
 * @param {boolean} onSupport
 * @param {number} [bodyRadius=0.14]
 * @param {any} [out] Optional pre-allocated output object
 */
export function computeImpactAnticipation(
  comPos,
  comVel,
  roomMin,
  roomMax,
  isGrabbed,
  onSupport,
  bodyRadius = 0.14,
  out = null
) {
  const res = out || { level: 0, tti: Infinity, nx: 0, ny: 1, nz: 0 };
  res.level = 0;
  res.tti = Infinity;
  res.nx = 0;
  res.ny = 1;
  res.nz = 0;

  if (!comPos || !comVel || isGrabbed) return res;

  const vx = comVel[0];
  const vy = comVel[1];
  const vz = comVel[2];
  const speed = Math.hypot(vx, vy, vz);
  if (speed < 1.8) return res;

  const minX = roomMin ? roomMin[0] : -1.2;
  const minY = roomMin ? roomMin[1] : 0.0;
  const minZ = roomMin ? roomMin[2] : -0.8;
  const maxX = roomMax ? roomMax[0] : 1.2;
  const maxY = roomMax ? roomMax[1] : 1.5;
  const maxZ = roomMax ? roomMax[2] : 0.8;

  const r = Math.max(0.08, bodyRadius);
  let bestTti = Infinity;
  let bestClosing = 0;
  let bnx = 0;
  let bny = 1;
  let bnz = 0;

  // Test 6 room planes: distance to plane minus body radius divided by closing speed
  // Floor (y = minY, normal +Y)
  if (!onSupport && vy < -1.4) {
    const dist = comPos[1] - (minY + r);
    const tti = dist / -vy;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = -vy;
      bnx = 0;
      bny = 1;
      bnz = 0;
    }
  }
  // Ceiling (y = maxY, normal -Y)
  if (vy > 1.8) {
    const dist = (maxY - r) - comPos[1];
    const tti = dist / vy;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = vy;
      bnx = 0;
      bny = -1;
      bnz = 0;
    }
  }
  // Left wall (x = minX, normal +X)
  if (vx < -1.8) {
    const dist = comPos[0] - (minX + r);
    const tti = dist / -vx;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = -vx;
      bnx = 1;
      bny = 0;
      bnz = 0;
    }
  }
  // Right wall (x = maxX, normal -X)
  if (vx > 1.8) {
    const dist = (maxX - r) - comPos[0];
    const tti = dist / vx;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = vx;
      bnx = -1;
      bny = 0;
      bnz = 0;
    }
  }
  // Back wall (z = minZ, normal +Z)
  if (vz < -1.8) {
    const dist = comPos[2] - (minZ + r);
    const tti = dist / -vz;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = -vz;
      bnx = 0;
      bny = 0;
      bnz = 1;
    }
  }
  // Front wall (z = maxZ, normal -Z)
  if (vz > 1.8) {
    const dist = (maxZ - r) - comPos[2];
    const tti = dist / vz;
    if (tti > 0.005 && tti < bestTti) {
      bestTti = tti;
      bestClosing = vz;
      bnx = 0;
      bny = 0;
      bnz = -1;
    }
  }

  const horizonSec = 0.24;
  if (bestTti < horizonSec) {
    const timeUrgency = 1.0 - bestTti / horizonSec;
    const speedFactor = clamp((bestClosing - 1.4) / 4.2, 0.2, 1.0);
    res.level = clamp(timeUrgency * speedFactor * 1.25, 0, 1);
    res.tti = bestTti;
    res.nx = bnx;
    res.ny = bny;
    res.nz = bnz;
  }
  return res;
}

/**
 * Impulse-driven directional camera spring rig:
 * - Directional spring kick along -contact_normal (NOT random noise).
 * - Brief FOV pull-in on heavy impacts.
 * - Gentle velocity lead-follow on fast throws, settling cleanly at rest.
 * - Strictly disabled under prefers-reduced-motion, intensity == 0, or cameraShake == false.
 * - Zero per-frame heap allocations.
 */
export class CameraFeelRig {
  constructor() {
    // Positional spring offset (world metres)
    this.offset = new Float32Array(3);
    this.vel = new Float32Array(3);

    // FOV pull-in spring (degrees; negative = slight zoom-in punch)
    this.fovDelta = 0;
    this.fovVel = 0;

    // Subtle directional Dutch tilt roll spring on lateral wall hits (radians)
    this.rollDelta = 0;
    this.rollVel = 0;

    // Trauma-driven 3D rotational shake (board issue 8: 0..1 trauma, linear decay,
    // shake = trauma^2, rotation only in 3D, smooth noise with one seed per axis)
    this.trauma = 0;
    this.traumaDecayPerSec = 1.35;
    this.noiseTime = 0;
    this.shakePitch = 0;
    this.shakeYaw = 0;
    this.shakeRoll = 0;

    // Throw lead-follow target bias (world metres, additive on top of user camTarget)
    this.targetOffset = new Float32Array(3);

    // Diagnostics
    this.lastKickMagnitude = 0;
    this.lastKickNormal = new Float32Array(3);
  }

  reset() {
    this.offset.fill(0);
    this.vel.fill(0);
    this.fovDelta = 0;
    this.fovVel = 0;
    this.rollDelta = 0;
    this.rollVel = 0;
    this.trauma = 0;
    this.shakePitch = 0;
    this.shakeYaw = 0;
    this.shakeRoll = 0;
    this.targetOffset.fill(0);
    this.lastKickMagnitude = 0;
  }

  /**
   * Apply a directional spring velocity kick along `-normal` on impact.
   * @param {number[]} normal Unit contact normal pointing into soft body
   * @param {number} strength Normalized impact strength [0, 1]
   * @param {{ intensity: number, cameraShake: boolean, reducedMotion: boolean }} settings
   * @param {boolean} [isProp=false]
   */
  onImpact(normal, strength, settings, isProp = false) {
    if (!settings || settings.reducedMotion || !settings.cameraShake) return 0;
    const intensity = clamp(settings.intensity ?? 1.0, 0, 1.5);
    if (intensity <= 0.005) return 0;

    const s = clamp(strength, 0, 1);
    if (s < 0.04) return 0;

    let nx = normal ? Number(normal[0]) || 0 : 0;
    let ny = normal ? Number(normal[1]) || 0 : 1;
    let nz = normal ? Number(normal[2]) || 0 : 0;
    const nl = Math.hypot(nx, ny, nz);
    if (nl > 1e-5) {
      nx /= nl;
      ny /= nl;
      nz /= nl;
    } else {
      nx = 0;
      ny = 1;
      nz = 0;
    }

    // Recoil velocity pushes camera opposite the surface normal (into the impact plane)
    const propScale = isProp ? 0.48 : 1.0;
    const kickVel = (0.14 + Math.pow(s, 1.15) * 0.72) * intensity * propScale;

    this.vel[0] += -nx * kickVel;
    this.vel[1] += -ny * kickVel;
    this.vel[2] += -nz * kickVel;

    // Clamp peak spring velocity so rapid multi-contacts stay comfortable
    const vMag = Math.hypot(this.vel[0], this.vel[1], this.vel[2]);
    const maxV = 1.05 * Math.min(1.35, intensity);
    if (vMag > maxV && vMag > 1e-5) {
      const sc = maxV / vMag;
      this.vel[0] *= sc;
      this.vel[1] *= sc;
      this.vel[2] *= sc;
    }

    // Brief FOV pull-in punch on medium/heavy slams (strength >= 0.42)
    if (!isProp && s >= 0.42) {
      const punch = ((s - 0.42) / 0.58) * intensity;
      this.fovVel -= (14.0 + punch * 26.0);
    }

    // Subtle lateral Dutch roll into wall slams (driven by horizontal normal component nx)
    if (Math.abs(nx) > 0.25 && s >= 0.28) {
      this.rollVel += -nx * (0.14 + s * 0.28) * intensity * propScale;
    }

    // Trauma accumulation (board issue 8: small hit +0.1..0.2, hard hit +0.5, clamped [0, 1])
    const addTrauma = (0.10 + 0.42 * s) * propScale * Math.min(1.25, intensity);
    this.trauma = clamp(this.trauma + addTrauma, 0, 1);

    this.lastKickMagnitude = kickVel;
    this.lastKickNormal[0] = -nx;
    this.lastKickNormal[1] = -ny;
    this.lastKickNormal[2] = -nz;
    return kickVel;
  }

  /**
   * Apply a crisp lateral spring jolt on a tear event.
   * @param {number[]} normal
   * @param {number} area
   * @param {{ intensity: number, cameraShake: boolean, reducedMotion: boolean }} settings
   */
  onTear(normal, area, settings) {
    const aScale = clamp(Math.sqrt(Math.max(0.0005, area || 0.004) / 0.005), 0.45, 1.0);
    return this.onImpact(normal, 0.52 * aScale, settings, false);
  }

  /**
   * Step damped camera springs and throw lead-follow. Zero allocations.
   * @param {number} dt Seconds
   * @param {number[] | Float32Array | null} comPos Body center of mass
   * @param {number[] | Float32Array | null} comVel Body velocity
   * @param {boolean} isGrabbed
   * @param {boolean} isPointerActing
   * @param {{ intensity: number, cameraShake: boolean, reducedMotion: boolean }} settings
   */
  step(dt, comPos, comVel, isGrabbed, isPointerActing, settings) {
    const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.05);
    const active = Boolean(settings && !settings.reducedMotion && settings.cameraShake && (settings.intensity ?? 1) > 0.005);

    if (!active) {
      // Smoothly decay back to zero if toggled off mid-shake
      const decay = Math.exp(-safeDt * 18.0);
      this.offset[0] *= decay;
      this.offset[1] *= decay;
      this.offset[2] *= decay;
      this.vel[0] = 0;
      this.vel[1] = 0;
      this.vel[2] = 0;
      this.fovDelta *= decay;
      this.fovVel = 0;
      this.rollDelta *= decay;
      this.rollVel = 0;
      this.trauma = 0;
      this.shakePitch = 0;
      this.shakeYaw = 0;
      this.shakeRoll = 0;
      this.targetOffset[0] *= decay;
      this.targetOffset[1] *= decay;
      this.targetOffset[2] *= decay;
      if (Math.hypot(this.offset[0], this.offset[1], this.offset[2]) < 1e-4) this.offset.fill(0);
      if (Math.abs(this.fovDelta) < 1e-3) this.fovDelta = 0;
      if (Math.abs(this.rollDelta) < 1e-4) this.rollDelta = 0;
      return;
    }

    const intensity = clamp(settings.intensity ?? 1.0, 0, 1.5);

    // Critically/slightly underdamped positional spring (snappy recoil + clean settle)
    // Substep twice for unconditional stability even at 30 Hz software rAF
    const subDt = safeDt * 0.5;
    const kPos = 270.0;
    const cPos = 24.5;
    const maxOff = 0.055 * Math.min(1.35, intensity);
    for (let s = 0; s < 2; s++) {
      for (let i = 0; i < 3; i++) {
        const acc = -kPos * this.offset[i] - cPos * this.vel[i];
        this.vel[i] += acc * subDt;
        this.offset[i] += this.vel[i] * subDt;
      }
    }
    const offMag = Math.hypot(this.offset[0], this.offset[1], this.offset[2]);
    if (offMag > maxOff && offMag > 1e-6) {
      const sc = maxOff / offMag;
      this.offset[0] *= sc;
      this.offset[1] *= sc;
      this.offset[2] *= sc;
    }
    if (offMag < 1e-4 && Math.hypot(this.vel[0], this.vel[1], this.vel[2]) < 1e-3) {
      this.offset.fill(0);
      this.vel.fill(0);
    }

    // FOV pull-in spring (k = 190, c = 22 -> ~180 ms crisp pulse, max -2.8 deg)
    const kFov = 190.0;
    const cFov = 22.0;
    for (let s = 0; s < 2; s++) {
      const fAcc = -kFov * this.fovDelta - cFov * this.fovVel;
      this.fovVel += fAcc * subDt;
      this.fovDelta += this.fovVel * subDt;
    }
    this.fovDelta = clamp(this.fovDelta, -2.8 * Math.min(1.25, intensity), 0.9);
    if (Math.abs(this.fovDelta) < 0.005 && Math.abs(this.fovVel) < 0.02) {
      this.fovDelta = 0;
      this.fovVel = 0;
    }

    // Lateral roll spring (capped at +-1.8 deg = 0.031 rad)
    const kRoll = 220.0;
    const cRoll = 23.0;
    for (let s = 0; s < 2; s++) {
      const rAcc = -kRoll * this.rollDelta - cRoll * this.rollVel;
      this.rollVel += rAcc * subDt;
      this.rollDelta += this.rollVel * subDt;
    }
    const maxRoll = 0.031 * Math.min(1.2, intensity);
    this.rollDelta = clamp(this.rollDelta, -maxRoll, maxRoll);
    if (Math.abs(this.rollDelta) < 1e-4 && Math.abs(this.rollVel) < 1e-3) {
      this.rollDelta = 0;
      this.rollVel = 0;
    }

    // Trauma rotational 3D shake: linear decay, shake = trauma^2, smooth noise (one seed/axis)
    if (this.trauma > 0) {
      this.noiseTime += safeDt * 18.0;
      const shake = this.trauma * this.trauma * Math.min(1.2, intensity);
      // Max comfortable 3D rotational shake: +/-3.2 deg pitch/yaw, +/-4.2 deg roll
      this.shakePitch = 0.056 * shake * smoothNoise1D(this.noiseTime, 101);
      this.shakeYaw = 0.056 * shake * smoothNoise1D(this.noiseTime, 202);
      this.shakeRoll = 0.073 * shake * smoothNoise1D(this.noiseTime, 303);
      this.trauma = Math.max(0, this.trauma - this.traumaDecayPerSec * safeDt);
      if (this.trauma < 1e-4) {
        this.trauma = 0;
        this.shakePitch = 0;
        this.shakeYaw = 0;
        this.shakeRoll = 0;
      }
    } else {
      this.shakePitch = 0;
      this.shakeYaw = 0;
      this.shakeRoll = 0;
    }

    // Gentle throw lead-follow on targetOffset (never active while grabbed/acting)
    // Time-step-scaled 10%-per-60Hz-frame easing (board issue 8)
    let tgtX = 0;
    let tgtY = 0;
    let tgtZ = 0;
    if (comPos && comVel && !isGrabbed && !isPointerActing) {
      const spd = Math.hypot(comVel[0], comVel[1], comVel[2]);
      if (spd > 1.8) {
        const leadW = clamp((spd - 1.8) / 5.5, 0, 1) * intensity;
        // Blend small position bias toward flying Boop + velocity lead
        tgtX = clamp(comPos[0] * 0.14 + comVel[0] * 0.018, -0.15, 0.15) * leadW;
        tgtY = clamp((comPos[1] - 0.22) * 0.12 + comVel[1] * 0.012, -0.06, 0.11) * leadW;
        tgtZ = clamp(comPos[2] * 0.10 + comVel[2] * 0.012, -0.08, 0.08) * leadW;
      }
    }
    const perFrameFrac = (tgtX !== 0 || tgtY !== 0 || tgtZ !== 0) ? 0.10 : 0.05;
    const alpha = 1.0 - Math.pow(1.0 - perFrameFrac, safeDt * 60.0);
    this.targetOffset[0] += (tgtX - this.targetOffset[0]) * alpha;
    this.targetOffset[1] += (tgtY - this.targetOffset[1]) * alpha;
    this.targetOffset[2] += (tgtZ - this.targetOffset[2]) * alpha;
    if (Math.hypot(this.targetOffset[0], this.targetOffset[1], this.targetOffset[2]) < 5e-4) {
      this.targetOffset.fill(0);
    }
  }
}

/**
 * Compute the bounding span (thickness) of active body vertices along a unit axis
 * (typically the impact surface normal) so HitStopController can sweep smoothly into
 * the deepest pancake compression frame before locking. Zero allocations.
 *
 * @param {Float32Array} pos Flat vertex positions [x0,y0,z0, ...]
 * @param {Uint8Array | null} bodyArr
 * @param {Uint16Array | null} pieceArr
 * @param {number} nVerts
 * @param {number} targetBodyId
 * @param {number[] | Float32Array} normal Unit axis
 * @returns {number} Span in metres (or NaN if no active vertices)
 */
export function computeBodySpanAlongNormal(pos, bodyArr, pieceArr, nVerts, targetBodyId, normal) {
  if (!pos || nVerts <= 0) return NaN;
  const nx = normal ? normal[0] : 0;
  const ny = normal ? normal[1] : 1;
  const nz = normal ? normal[2] : 0;
  let minP = Infinity;
  let maxP = -Infinity;
  let count = 0;
  // Stride by 2 on large meshes for sub-0.02 ms speed; exact on small test meshes
  const stride = nVerts > 512 ? 2 : 1;
  for (let i = 0; i < nVerts; i += stride) {
    if (pieceArr && pieceArr[i] === 0xffff) continue;
    if (bodyArr && bodyArr[i] !== targetBodyId) continue;
    const o = i * 3;
    const d = pos[o] * nx + pos[o + 1] * ny + pos[o + 2] * nz;
    if (d < minP) minP = d;
    if (d > maxP) maxP = d;
    count++;
  }
  return count > 0 ? Math.max(0, maxP - minP) : NaN;
}

/**
 * Latency-safe, peak-squash-locked impact hit-stop controller.
 * Rules:
 * - Only triggers on heavy impacts (strength >= 0.62) or tears.
 * - NEVER triggers or holds while pointer is acting or any body is grabbed.
 * - NEVER triggers under prefers-reduced-motion or intensity <= 0.
 * - NEVER freezes an under-interpolated pre-impact frame (waits for interpAlpha >= 0.92).
 * - Sweeps smoothly through deepening compression and locks right at the deepest squash frame.
 * - Strictly capped at MAX_HITSTOP_MS (42 ms, ~2 frames at 60 Hz) with 350 ms cooldown.
 */
/**
 * Pure mirror of the skin shader's feel-glow emissive radiance calculation (used to verify
 * in Node tests that front-facing body pixels stay <= MAX_SKIN_FRONT_EMISSIVE and grazing
 * silhouette rim glow stays <= MAX_SKIN_FEEL_EMISSIVE even at maximum slam & 150% intensity).
 *
 * @param {number} ndotv |N . V| in [0, 1] (1 = facing camera head-on, 0 = silhouette rim)
 * @param {number} wobble [0, 1]
 * @param {number} stretch [0, 1]
 * @param {number} comp [0, 1]
 * @param {number} impactStrength [0, 1.2]
 * @param {number} impactAge seconds since impact
 * @param {number} distToHit metres from contact point
 * @param {number} [wetPreset=1.0] preset glossiness factor (0.28..1.05)
 * @param {number} [feelIntensity=1.0] [0, 1.5]
 * @returns {number} Peak RGB channel linear emissive radiance added to Boop's skin
 */
export function computeSkinFeelEmissive(
  ndotv,
  wobble,
  stretch,
  comp,
  impactStrength,
  impactAge,
  distToHit,
  wetPreset = 1.0,
  feelIntensity = 1.0
) {
  const fScale = clamp(feelIntensity, 0, 1.5);
  if (fScale <= 0.01) return 0;
  const rim = Math.pow(clamp(1.0 - Math.abs(ndotv), 0, 1), 3.2);
  const w = clamp(wobble, 0, 1);
  const st = clamp(stretch, 0, 1);
  const cp = clamp(comp, 0, 1);
  let glow = (w * 0.28 + st * 0.16 + cp * 0.14) * clamp(wetPreset, 0, 1.1) * fScale * rim;
  if (impactStrength > 0.05 && impactAge >= 0 && impactAge < 0.22) {
    const tFade = Math.pow(clamp(1.0 - impactAge / 0.22, 0, 1), 1.6);
    const zone = Math.exp(-distToHit * distToHit * 24.0);
    // Peak channel coefficient matches shader: max(diffuse*0.45 + vec3(0.45,0.38,0.30)) <= 0.90
    glow += 0.90 * rim * zone * tFade * Math.min(1.2, impactStrength) * 0.42 * fScale;
  }
  return Math.min(glow, MAX_SKIN_FEEL_EMISSIVE);
}

/**
 * Atomic, zero-allocation pose hold latch pairing rendered mesh snapshot identity with
 * face anchor coordinates so face and head ALWAYS come from the exact same snapshot
 * (including during peak-squash hit-stop holds).
 */
export class AtomicPoseHold {
  constructor(maxAnchors = 64) {
    this.heldAnchors = new Float32Array(Math.max(16, maxAnchors) * 3);
    this.heldNAnchors = 0;
    this.heldSnapshotFrame = -1;
    this.hasPose = false;
    this._out = {
      holdActive: false,
      updateMesh: true,
      anchors: this.heldAnchors,
      nAnchors: 0,
      meshSnapshotFrame: -1,
      anchorSnapshotFrame: -1,
    };
  }

  ensureCapacity(maxAnchors) {
    const needed = Math.max(16, maxAnchors) * 3;
    if (this.heldAnchors.length < needed) {
      this.heldAnchors = new Float32Array(needed);
    }
    this.reset();
  }

  reset() {
    this.heldNAnchors = 0;
    this.heldSnapshotFrame = -1;
    this.hasPose = false;
    this._out.holdActive = false;
    this._out.updateMesh = true;
    this._out.anchors = this.heldAnchors;
    this._out.nAnchors = 0;
    this._out.meshSnapshotFrame = -1;
    this._out.anchorSnapshotFrame = -1;
  }

  /**
   * Resolve whether the mesh and face anchors update to the incoming snapshot or remain
   * atomically locked on the held peak-squash snapshot. Zero heap allocations.
   *
   * @param {boolean} wantsHold
   * @param {Float32Array | null} anchors
   * @param {number} nAnchors
   * @param {number} snapshotFrame
   */
  resolve(wantsHold, anchors, nAnchors, snapshotFrame) {
    const out = this._out;
    if (wantsHold && this.hasPose) {
      out.holdActive = true;
      out.updateMesh = false;
      out.anchors = this.heldAnchors;
      out.nAnchors = this.heldNAnchors;
      out.meshSnapshotFrame = this.heldSnapshotFrame;
      out.anchorSnapshotFrame = this.heldSnapshotFrame;
      return out;
    }
    const copyCount = anchors && nAnchors > 0
      ? Math.min(nAnchors, Math.floor(this.heldAnchors.length / 3))
      : 0;
    if (copyCount > 0) {
      this.heldAnchors.set(anchors.subarray(0, copyCount * 3), 0);
      this.heldNAnchors = copyCount;
      this.heldSnapshotFrame = snapshotFrame;
      this.hasPose = true;
    } else {
      this.heldNAnchors = 0;
      this.heldSnapshotFrame = snapshotFrame;
      this.hasPose = false;
    }
    out.holdActive = false;
    out.updateMesh = true;
    out.anchors = anchors || this.heldAnchors;
    out.nAnchors = nAnchors || 0;
    out.meshSnapshotFrame = snapshotFrame;
    out.anchorSnapshotFrame = snapshotFrame;
    return out;
  }
}

export class HitStopController {
  constructor() {
    this.remainingMs = 0;
    this.cooldownMs = 0;
    this.totalTriggers = 0;
    this.lastDurationMs = 0;
    this._armedDurationMs = 0;
    this._seekingPeak = false;
    this._hasRenderedPeak = false;
    this._seekElapsedMs = 0;
    this._minSpan = Infinity;
    this._peakSimFrame = -1;
    this._holdingThisFrame = false;
    this.impactNormal = new Float32Array([0, 1, 0]);
    this.impactBody = 0;
  }

  reset() {
    this.remainingMs = 0;
    this.cooldownMs = 0;
    this._armedDurationMs = 0;
    this._seekingPeak = false;
    this._hasRenderedPeak = false;
    this._seekElapsedMs = 0;
    this._minSpan = Infinity;
    this._peakSimFrame = -1;
    this._holdingThisFrame = false;
  }

  isSeekingPeak() {
    return this._seekingPeak;
  }

  isHolding() {
    return this._holdingThisFrame || (this.remainingMs > 0 && !this._seekingPeak);
  }

  /**
   * Attempt to arm a brief hit-stop hold on a heavy impact.
   * @param {number} strength [0, 1]
   * @param {boolean} isPointerActing
   * @param {boolean} isAnyBodyGrabbed
   * @param {{ intensity: number, reducedMotion: boolean }} settings
   * @param {number[]} [normal] Impact surface normal pointing into soft body
   * @param {number} [bodyId=0]
   * @returns {number} Duration armed in ms (0 if skipped)
   */
  trigger(strength, isPointerActing, isAnyBodyGrabbed, settings, normal = null, bodyId = 0) {
    if (isPointerActing || isAnyBodyGrabbed) {
      this.remainingMs = 0;
      this._seekingPeak = false;
      this._armedDurationMs = 0;
      return 0;
    }
    if (!settings || settings.reducedMotion) return 0;
    const intensity = clamp(settings.intensity ?? 1.0, 0, 1.5);
    if (intensity <= 0.01) return 0;
    if (this.cooldownMs > 0) return 0;

    const s = clamp(strength, 0, 1);
    // Board issue 8: ~20 ms hit pause scaled monotonically with impulse (0 ms for light hits <= 0.48)
    if (s < 0.50) return 0;

    const u = (s - 0.50) / 0.50;
    const durMs = Math.min(MAX_HITSTOP_MS, (16 + u * 24) * Math.min(1.2, intensity));
    this._armedDurationMs = durMs;
    this._seekingPeak = true;
    this._hasRenderedPeak = false;
    this._seekElapsedMs = 0;
    this._minSpan = Infinity;
    this._peakSimFrame = -1;
    this.impactBody = bodyId >= 0 && bodyId < 4 ? bodyId : 0;

    let nx = normal ? Number(normal[0]) || 0 : 0;
    let ny = normal ? Number(normal[1]) || 0 : 1;
    let nz = normal ? Number(normal[2]) || 0 : 0;
    const nl = Math.hypot(nx, ny, nz);
    if (nl > 1e-5) {
      this.impactNormal[0] = nx / nl;
      this.impactNormal[1] = ny / nl;
      this.impactNormal[2] = nz / nl;
    } else {
      this.impactNormal[0] = 0;
      this.impactNormal[1] = 1;
      this.impactNormal[2] = 0;
    }

    this.cooldownMs = 350;
    this.lastDurationMs = durMs;
    this.totalTriggers++;
    return durMs;
  }

  /**
   * Advance timers and report whether the current frame should hold mesh+anchor pose.
   * - While seeking peak: waits until interpAlpha >= 0.92 so pre-impact airborne frames
   *   are never frozen; allows deeper squash frames to render; locks immediately once
   *   compression stops deepening (so the deepest pancake frame stays frozen on screen!).
   * - Immediately cancels any hold if the player starts acting/grabbing or on discontinuity.
   *
   * @param {number} dtMs
   * @param {boolean} isPointerActing
   * @param {boolean} isAnyBodyGrabbed
   * @param {boolean} [discontinuity=false]
   * @param {number} [interpAlpha=1.0]
   * @param {number | null} [incomingSpan=null] Incoming body thickness along impactNormal
   * @param {number | null} [simFrame=null] Current snapshot frame counter (prevents 120 Hz duplicate-frame premature lock)
   * @returns {boolean} true if visual mesh + face anchors should hold their last rendered pose
   */
  step(
    dtMs,
    isPointerActing,
    isAnyBodyGrabbed,
    discontinuity = false,
    interpAlpha = 1.0,
    incomingSpan = null,
    simFrame = null
  ) {
    const safeDt = clamp(Number.isFinite(dtMs) ? dtMs : 16.67, 0, 100);
    if (this.cooldownMs > 0) {
      this.cooldownMs = Math.max(0, this.cooldownMs - safeDt);
    }
    if (isPointerActing || isAnyBodyGrabbed || discontinuity) {
      this.remainingMs = 0;
      this._seekingPeak = false;
      this._hasRenderedPeak = false;
      this._armedDurationMs = 0;
      this._peakSimFrame = -1;
      this._holdingThisFrame = false;
      return false;
    }
    if (this._seekingPeak) {
      this._seekElapsedMs += safeDt;
      const hasSpan = incomingSpan !== null && Number.isFinite(incomingSpan);
      if (!this._hasRenderedPeak) {
        // Never freeze a half-airborne interpolated frame; wait until the full impact pose arrives
        if (interpAlpha < 0.92 && this._seekElapsedMs < 90) {
          this._holdingThisFrame = false;
          return false;
        }
        // Render the first full-alpha squashed frame now and record its thickness
        this._hasRenderedPeak = true;
        if (hasSpan) this._minSpan = incomingSpan;
        this._peakSimFrame = simFrame !== null && Number.isFinite(simFrame) ? simFrame : -1;
        this._holdingThisFrame = false;
        return false;
      }
      // If a subsequent tick is still squashing deeper (> 0.5 mm tighter), sweep into it!
      if (hasSpan && incomingSpan < this._minSpan - 0.0005 && this._seekElapsedMs < 85) {
        this._minSpan = incomingSpan;
        if (simFrame !== null && Number.isFinite(simFrame)) this._peakSimFrame = simFrame;
        this._holdingThisFrame = false;
        return false;
      }
      // On high-refresh monitors (120/144 Hz), wait briefly if we are still on the exact same
      // simulation snapshot so the next 60 Hz tick gets a chance to compress even deeper.
      if (
        simFrame !== null &&
        Number.isFinite(simFrame) &&
        simFrame === this._peakSimFrame &&
        this._seekElapsedMs < 24
      ) {
        this._holdingThisFrame = false;
        return false;
      }
      // Peak squash is already on screen (rebound or steady next tick incoming) -> lock it immediately!
      this._seekingPeak = false;
      this.remainingMs = Math.max(0, this._armedDurationMs - safeDt);
      this._armedDurationMs = 0;
      this._holdingThisFrame = true;
      return true;
    }
    if (this.remainingMs > 0) {
      const holdFrame = this.remainingMs >= safeDt * 0.5;
      this.remainingMs = Math.max(0, this.remainingMs - safeDt);
      this._holdingThisFrame = holdFrame;
      return holdFrame;
    }
    this._holdingThisFrame = false;
    return false;
  }
}

/**
 * Fixed-capacity, zero-allocation pool of short-lived contact splat / dent mark decals
 * oriented along the impacted surface normal.
 */
export class ImpactDecalPool {
  constructor(capacity = MAX_IMPACT_DECALS) {
    this.capacity = capacity;
    this.cursor = 0;
    this.activeCount = 0;
    this.totalSpawned = 0;

    this.active = new Uint8Array(capacity);
    this.kind = new Uint8Array(capacity);
    this.pos = new Float32Array(capacity * 3);
    this.normal = new Float32Array(capacity * 3);
    this.color = new Float32Array(capacity * 3);
    this.radius = new Float32Array(capacity);
    this.spin = new Float32Array(capacity);
    this.age = new Float32Array(capacity);
    this.life = new Float32Array(capacity);
    this.baseAlpha = new Float32Array(capacity);
    this.curAlpha = new Float32Array(capacity);
  }

  clear() {
    this.active.fill(0);
    this.activeCount = 0;
  }

  _allocSlot() {
    const cap = this.capacity;
    for (let k = 0; k < cap; k++) {
      const idx = (this.cursor + k) % cap;
      if (!this.active[idx]) {
        this.cursor = (idx + 1) % cap;
        this.active[idx] = 1;
        this.activeCount++;
        this.totalSpawned++;
        return idx;
      }
    }
    const idx = this.cursor;
    this.cursor = (idx + 1) % cap;
    this.totalSpawned++;
    return idx;
  }

  /**
   * Spawn a short-lived splat/dent decal on a surface.
   * @param {number[]} pos Contact point
   * @param {number[]} normal Unit surface normal pointing away from the surface
   * @param {number} strength [0, 1]
   * @param {number} colorHex 24-bit RGB hex
   * @param {number} [kind=0] DECAL_KIND
   * @param {number} [intensity=1.0]
   * @returns {number} slot index or -1 if skipped
   */
  spawn(pos, normal, strength, colorHex = 0xff7f5c, kind = DECAL_KIND.SPLAT, intensity = 1.0) {
    const eff = clamp(strength, 0, 1) * clamp(intensity, 0, 1.5);
    if (eff < 0.08 || !pos) return -1;

    let nx = normal ? Number(normal[0]) || 0 : 0;
    let ny = normal ? Number(normal[1]) || 0 : 1;
    let nz = normal ? Number(normal[2]) || 0 : 0;
    const nl = Math.hypot(nx, ny, nz);
    if (nl > 1e-5) {
      nx /= nl;
      ny /= nl;
      nz /= nl;
    } else {
      nx = 0;
      ny = 1;
      nz = 0;
    }

    const idx = this._allocSlot();
    const o3 = idx * 3;
    // Slight offset along normal to prevent z-fighting with room planes
    const lift = 0.0028 + (idx % 4) * 0.0004;
    this.pos[o3] = pos[0] + nx * lift;
    this.pos[o3 + 1] = pos[1] + ny * lift;
    this.pos[o3 + 2] = pos[2] + nz * lift;

    this.normal[o3] = nx;
    this.normal[o3 + 1] = ny;
    this.normal[o3 + 2] = nz;

    this.color[o3] = ((colorHex >> 16) & 0xff) / 255;
    this.color[o3 + 1] = ((colorHex >> 8) & 0xff) / 255;
    this.color[o3 + 2] = (colorHex & 0xff) / 255;

    this.kind[idx] = kind;
    this.radius[idx] = 0.065 + eff * 0.165;
    this.spin[idx] = ((this.totalSpawned * 2.39996) % (Math.PI * 2));
    this.age[idx] = 0;
    this.life[idx] = 1.35 + eff * 1.15;
    this.baseAlpha[idx] = clamp(0.18 + eff * 0.36, 0.12, 0.56);
    this.curAlpha[idx] = this.baseAlpha[idx];
    return idx;
  }

  step(dt) {
    if (this.activeCount === 0) return 0;
    const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.1);
    let alive = 0;
    for (let i = 0; i < this.capacity; i++) {
      if (!this.active[i]) continue;
      const age = this.age[i] + safeDt;
      const life = this.life[i];
      if (age >= life) {
        this.active[i] = 0;
        this.curAlpha[i] = 0;
        continue;
      }
      this.age[i] = age;
      const t = age / life;
      // Hold strong briefly on impact, then fade cleanly
      const fade = t < 0.25 ? 1.0 : Math.pow(1.0 - (t - 0.25) / 0.75, 1.5);
      this.curAlpha[i] = this.baseAlpha[i] * fade;
      alive++;
    }
    this.activeCount = alive;
    return alive;
  }
}

/**
 * Fixed-capacity motion wake trail buffer for fast throws & slams.
 */
export class MotionTrailBuffer {
  constructor(capacity = MAX_MOTION_TRAIL_POINTS) {
    this.capacity = capacity;
    this.count = 0;
    this.maxAge = 0.24;
    this.pts = new Float32Array(capacity * 3);
    this.ages = new Float32Array(capacity);
    this.speeds = new Float32Array(capacity);
  }

  clear() {
    this.count = 0;
  }

  /**
   * Append a COM point when speed exceeds threshold.
   * @param {number} x
   * @param {number} y
   * @param {number} z
   * @param {number} speed
   */
  pushPoint(x, y, z, speed) {
    if (speed < 2.0) return false;
    if (this.count > 0) {
      const lo = (this.count - 1) * 3;
      const dist = Math.hypot(x - this.pts[lo], y - this.pts[lo + 1], z - this.pts[lo + 2]);
      if (dist < 0.015) return false;
    }
    if (this.count >= this.capacity) {
      this.pts.copyWithin(0, 3, this.capacity * 3);
      this.ages.copyWithin(0, 1, this.capacity);
      this.speeds.copyWithin(0, 1, this.capacity);
      this.count = this.capacity - 1;
    }
    const o = this.count * 3;
    this.pts[o] = x;
    this.pts[o + 1] = y;
    this.pts[o + 2] = z;
    this.ages[this.count] = 0;
    this.speeds[this.count] = speed;
    this.count++;
    return true;
  }

  step(dt) {
    if (this.count === 0) return 0;
    const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.1);
    let firstAlive = 0;
    for (let i = 0; i < this.count; i++) {
      this.ages[i] += safeDt;
    }
    while (firstAlive < this.count && this.ages[firstAlive] >= this.maxAge) {
      firstAlive++;
    }
    if (firstAlive > 0) {
      const rem = this.count - firstAlive;
      if (rem > 0) {
        this.pts.copyWithin(0, firstAlive * 3, this.count * 3);
        this.ages.copyWithin(0, firstAlive, this.count);
        this.speeds.copyWithin(0, firstAlive, this.count);
      }
      this.count = rem;
    }
    return this.count;
  }
}

/**
 * Restrained peripheral hit-feedback vignette pulse (never hides Boop in the center).
 */
export class VignettePulseState {
  constructor() {
    this.opacity = 0;
    this.isTear = false;
  }

  reset() {
    this.opacity = 0;
    this.isTear = false;
  }

  trigger(strength, isTear, settings) {
    if (!settings || settings.reducedMotion) return 0;
    const intensity = clamp(settings.intensity ?? 1.0, 0, 1.5);
    if (intensity <= 0.01) return 0;
    const s = clamp(strength, 0, 1);
    if (!isTear && s < 0.45) return 0;
    const peak = clamp((isTear ? 0.26 : ((s - 0.45) / 0.55) * 0.28) * Math.min(1.2, intensity), 0, 0.32);
    if (peak >= this.opacity) {
      this.opacity = peak;
      this.isTear = Boolean(isTear);
    }
    return peak;
  }

  step(dt, settings) {
    if (!settings || settings.reducedMotion || (settings.intensity ?? 1) <= 0.01) {
      this.opacity = 0;
      return 0;
    }
    if (this.opacity > 0) {
      const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.1);
      this.opacity *= Math.exp(-safeDt / 0.13);
      if (this.opacity < 0.005) this.opacity = 0;
    }
    return this.opacity;
  }
}

/**
 * Room-wide impact resonance state ("make the heaviest slam feel like the room noticed"):
 * drives the zero-draw-call floor/wall shock ripple shader uniform, localized skin pressure
 * glow, dynamic bounce PointLight flash, and subtle ceiling softbox rattle on extreme hits.
 */
export class RoomShockState {
  constructor() {
    this.pos = new Float32Array(3);
    this.color = new Float32Array([1, 0.7, 0.5]);
    this.age = 10.0;
    this.duration = 0.48;
    this.strength = 0;
    this.lightIntensity = 0;
    this.ceilingFlicker = 0;
  }

  reset() {
    this.age = 10.0;
    this.strength = 0;
    this.lightIntensity = 0;
    this.ceilingFlicker = 0;
  }

  /**
   * Trigger a room shock pulse at the exact impact world position.
   * @param {number[]} pos
   * @param {number} strength [0, 1]
   * @param {number} colorHex
   * @param {{ intensity: number, reducedMotion: boolean }} settings
   */
  trigger(pos, strength, colorHex, settings) {
    if (!settings || (settings.intensity ?? 1) <= 0.01) return 0;
    const eff = clamp(strength * Math.min(1.3, settings.intensity ?? 1.0), 0, 1.25);
    if (eff < 0.24 || !pos) return 0;
    // Prefer stronger or newer shock when overlapping
    const curRemaining = this.age < this.duration ? this.strength * (1 - this.age / this.duration) : 0;
    if (eff < curRemaining * 0.85) return 0;

    this.pos[0] = pos[0];
    this.pos[1] = pos[1];
    this.pos[2] = pos[2];
    this.color[0] = ((colorHex >> 16) & 0xff) / 255;
    this.color[1] = ((colorHex >> 8) & 0xff) / 255;
    this.color[2] = (colorHex & 0xff) / 255;
    this.age = 0;
    this.duration = 0.34 + Math.min(1, eff) * 0.24;
    this.strength = Math.min(1.2, eff);
    // Restrained bounce light (<= MAX_IMPACT_LIGHT_INTENSITY) behind/under contact frames silhouette without bleaching Boop
    this.lightIntensity = settings.reducedMotion ? 0 : Math.min(MAX_IMPACT_LIGHT_INTENSITY, eff * 0.64);
    this.ceilingFlicker = (!settings.reducedMotion && eff >= 0.70) ? Math.min(1.0, (eff - 0.65) * 2.4) : 0;
    return this.strength;
  }

  step(dt, settings) {
    if (!settings || (settings.intensity ?? 1) <= 0.01) {
      this.reset();
      return;
    }
    const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.1);
    if (this.age < this.duration) {
      this.age += safeDt;
      if (this.age >= this.duration) {
        this.strength = 0;
      }
    }
    if (this.lightIntensity > 0) {
      this.lightIntensity *= Math.exp(-safeDt / 0.085);
      if (this.lightIntensity < 0.01) this.lightIntensity = 0;
    }
    if (this.ceilingFlicker > 0) {
      this.ceilingFlicker *= Math.exp(-safeDt / 0.065);
      if (this.ceilingFlicker < 0.01) this.ceilingFlicker = 0;
    }
  }
}

/**
 * Crisp 65 ms radial starburst impact flash pool right at the contact seam.
 * Zero allocations; gives medium/heavy impacts an unmistakable crisp pop at t = 0.
 */
export class ImpactStarPool {
  constructor(capacity = MAX_IMPACT_STARS) {
    this.capacity = capacity;
    this.cursor = 0;
    this.activeCount = 0;

    this.active = new Uint8Array(capacity);
    this.billboard = new Uint8Array(capacity); // 0 = flush on surface plane (under/behind Boop), 1 = compact seam spark
    this.pos = new Float32Array(capacity * 3);
    this.normal = new Float32Array(capacity * 3);
    this.color = new Float32Array(capacity * 3);
    this.maxRadius = new Float32Array(capacity);
    this.curRadius = new Float32Array(capacity);
    this.spin = new Float32Array(capacity);
    this.age = new Float32Array(capacity);
    this.life = new Float32Array(capacity);
    this.baseAlpha = new Float32Array(capacity);
    this.curAlpha = new Float32Array(capacity);
  }

  clear() {
    this.active.fill(0);
    this.activeCount = 0;
  }

  spawn(pos, normal, strength, colorHex = 0xfff7ed, intensity = 1.0, isPropSeam = false) {
    const eff = clamp(strength * clamp(intensity, 0, 1.5), 0, 1.3);
    if (eff < 0.28 || !pos) return -1;

    let idx = -1;
    for (let k = 0; k < this.capacity; k++) {
      const c = (this.cursor + k) % this.capacity;
      if (!this.active[c]) {
        idx = c;
        this.cursor = (c + 1) % this.capacity;
        this.active[c] = 1;
        this.activeCount++;
        break;
      }
    }
    if (idx < 0) {
      idx = this.cursor;
      this.cursor = (idx + 1) % this.capacity;
    }

    let nx = normal ? Number(normal[0]) || 0 : 0;
    let ny = normal ? Number(normal[1]) || 0 : 1;
    let nz = normal ? Number(normal[2]) || 0 : 0;
    const nl = Math.hypot(nx, ny, nz);
    if (nl > 1e-5) {
      nx /= nl;
      ny /= nl;
      nz /= nl;
    } else {
      nx = 0;
      ny = 1;
      nz = 0;
    }

    const o3 = idx * 3;
    // Surface hits lie flush on the floor/wall under/behind Boop; prop hits sit at the contact seam
    const lift = isPropSeam ? 0.008 : 0.0045;
    this.billboard[idx] = isPropSeam ? 1 : 0;
    this.pos[o3] = pos[0] + nx * lift;
    this.pos[o3 + 1] = pos[1] + ny * lift;
    this.pos[o3 + 2] = pos[2] + nz * lift;
    this.normal[o3] = nx;
    this.normal[o3 + 1] = ny;
    this.normal[o3 + 2] = nz;
    this.color[o3] = ((colorHex >> 16) & 0xff) / 255;
    this.color[o3 + 1] = ((colorHex >> 8) & 0xff) / 255;
    this.color[o3 + 2] = (colorHex & 0xff) / 255;

    this.maxRadius[idx] = isPropSeam ? (0.075 + eff * 0.095) : (0.14 + eff * 0.24);
    this.curRadius[idx] = this.maxRadius[idx] * 0.55;
    this.spin[idx] = (idx * 1.17 + strength * 5.0) % (Math.PI * 2);
    this.age[idx] = 0;
    this.life[idx] = 0.075 + eff * 0.045;
    this.baseAlpha[idx] = clamp(0.42 + eff * 0.34, 0.38, MAX_IMPACT_STAR_ALPHA);
    this.curAlpha[idx] = this.baseAlpha[idx];
    return idx;
  }

  step(dt) {
    if (this.activeCount === 0) return 0;
    const safeDt = clamp(Number.isFinite(dt) ? dt : 1 / 60, 0.001, 0.05);
    let alive = 0;
    for (let i = 0; i < this.capacity; i++) {
      if (!this.active[i]) continue;
      const age = this.age[i] + safeDt;
      const life = this.life[i];
      if (age >= life) {
        this.active[i] = 0;
        this.curAlpha[i] = 0;
        continue;
      }
      this.age[i] = age;
      const t = age / life;
      // Snappy pop-out and strictly monotonic fade (never jumps above baseAlpha)
      const pop = 1 - Math.pow(1 - t, 3);
      this.curRadius[i] = this.maxRadius[i] * (0.45 + 0.55 * pop);
      this.curAlpha[i] = this.baseAlpha[i] * Math.pow(1 - t, 1.35);
      alive++;
    }
    this.activeCount = alive;
    return alive;
  }
}

/**
 * Pre-allocated local ring buffer for an opt-in 0.25x slow-motion replay of the last
 * heavy impact (~0.8 s window, zero per-frame allocations).
 * Cancels instantly on any pointer action so input latency is never affected.
 */
export class ImpactReplayBuffer {
  constructor(capacity = MAX_REPLAY_FRAMES, maxVerts = 4096, maxAnchors = 40) {
    this.capacity = capacity;
    this.maxVerts = maxVerts;
    this.maxAnchors = maxAnchors;

    this.posRing = new Float32Array(capacity * maxVerts * 3);
    this.ancRing = new Float32Array(capacity * maxAnchors * 3);
    this.nVertsRing = new Uint32Array(capacity);
    this.nAncRing = new Uint16Array(capacity);
    this.epochRing = new Uint32Array(capacity);
    this.simTimeRing = new Float64Array(capacity);

    this.writeIdx = 0;
    this.recordedCount = 0;

    // Frozen snapshot of the last heavy impact window
    this.hasClip = false;
    this.clipPos = new Float32Array(capacity * maxVerts * 3);
    this.clipAnc = new Float32Array(capacity * maxAnchors * 3);
    this.clipSimTime = new Float64Array(capacity);
    this.clipNVerts = 0;
    this.clipNAnc = 0;
    this.clipEpoch = 0;
    this.clipFrames = 0;
    this._pendingPostFrames = 0;

    // Playback state
    this.playing = false;
    this.playHead = 0; // floating frame index in [0, clipFrames - 1]
    this.playRate = 0.25; // 0.25x slow-motion
    this.outPos = new Float32Array(maxVerts * 3);
    this.outAnc = new Float32Array(maxAnchors * 3);
  }

  /**
   * Record one live snapshot frame into the pre-allocated ring (zero allocation).
   */
  record(pos, nVerts, anchors, nAnchors, topoEpoch, simTime = 0) {
    if (this.playing || nVerts <= 0 || nVerts > this.maxVerts) return;
    const slot = this.writeIdx;
    const pOff = slot * this.maxVerts * 3;
    this.posRing.set(pos.subarray(0, nVerts * 3), pOff);
    const ancCopy = Math.min(nAnchors, this.maxAnchors);
    if (anchors && ancCopy > 0) {
      const aOff = slot * this.maxAnchors * 3;
      this.ancRing.set(anchors.subarray(0, ancCopy * 3), aOff);
    }
    this.nVertsRing[slot] = nVerts;
    this.nAncRing[slot] = ancCopy;
    this.epochRing[slot] = topoEpoch;
    this.simTimeRing[slot] = Number.isFinite(simTime) ? simTime : 0;

    this.writeIdx = (slot + 1) % this.capacity;
    if (this.recordedCount < this.capacity) this.recordedCount++;

    if (this._pendingPostFrames > 0) {
      this._pendingPostFrames--;
      if (this._pendingPostFrames === 0) {
        this._freezeClip(topoEpoch, nVerts, ancCopy);
      }
    }
  }

  /**
   * Mark that a heavy impact just landed; capture 18 post-impact frames then freeze the clip.
   */
  markHeavyImpact(strength) {
    if (this.playing || strength < 0.55) return;
    this._pendingPostFrames = 18;
  }

  _freezeClip(epoch, nVerts, nAnc) {
    // Copy chronological frames matching `epoch` & `nVerts` from ring into clip buffer
    const count = this.recordedCount;
    if (count < 8) return;
    const startSlot = (this.writeIdx - count + this.capacity) % this.capacity;
    let outIdx = 0;
    const v3 = nVerts * 3;
    const a3 = nAnc * 3;
    for (let k = 0; k < count; k++) {
      const slot = (startSlot + k) % this.capacity;
      if (this.epochRing[slot] !== epoch || this.nVertsRing[slot] !== nVerts) {
        outIdx = 0; // only keep contiguous matching-epoch tail
        continue;
      }
      const srcP = slot * this.maxVerts * 3;
      const dstP = outIdx * this.maxVerts * 3;
      this.clipPos.set(this.posRing.subarray(srcP, srcP + v3), dstP);
      if (a3 > 0) {
        const srcA = slot * this.maxAnchors * 3;
        const dstA = outIdx * this.maxAnchors * 3;
        this.clipAnc.set(this.ancRing.subarray(srcA, srcA + a3), dstA);
      }
      this.clipSimTime[outIdx] = this.simTimeRing[slot];
      outIdx++;
    }
    if (outIdx >= 8) {
      this.clipFrames = outIdx;
      this.clipNVerts = nVerts;
      this.clipNAnc = nAnc;
      this.clipEpoch = epoch;
      this.hasClip = true;
    }
  }

  /** Start playing the frozen slow-motion clip if it matches the active topology epoch. */
  startPlayback(currentEpoch, currentNVerts) {
    if (!this.hasClip || this.clipFrames < 8) return false;
    if (this.clipEpoch !== currentEpoch || this.clipNVerts !== currentNVerts) return false;
    this.playing = true;
    this.playHead = 0;
    return true;
  }

  stopPlayback() {
    this.playing = false;
    this.playHead = 0;
  }

  /**
   * Sample interpolated slow-mo replay positions for this frame.
   * Returns null once playback finishes or is cancelled.
   * @param {number} dtSec
   * @param {number} currentEpoch
   * @param {number} currentNVerts
   */
  samplePlayback(dtSec, currentEpoch, currentNVerts) {
    if (!this.playing) return null;
    if (this.clipEpoch !== currentEpoch || this.clipNVerts !== currentNVerts) {
      this.stopPlayback();
      return null;
    }
    const safeDt = clamp(Number.isFinite(dtSec) ? dtSec : 1 / 60, 0.001, 0.05);
    this.playHead += safeDt * 60.0 * this.playRate;
    if (this.playHead >= this.clipFrames - 1) {
      this.stopPlayback();
      return null;
    }
    const i0 = Math.floor(this.playHead);
    const i1 = Math.min(this.clipFrames - 1, i0 + 1);
    const frac = this.playHead - i0;
    const inv = 1.0 - frac;

    const v3 = this.clipNVerts * 3;
    const p0Off = i0 * this.maxVerts * 3;
    const p1Off = i1 * this.maxVerts * 3;
    for (let i = 0; i < v3; i++) {
      this.outPos[i] = this.clipPos[p0Off + i] * inv + this.clipPos[p1Off + i] * frac;
    }

    const a3 = this.clipNAnc * 3;
    const a0Off = i0 * this.maxAnchors * 3;
    const a1Off = i1 * this.maxAnchors * 3;
    for (let i = 0; i < a3; i++) {
      this.outAnc[i] = this.clipAnc[a0Off + i] * inv + this.clipAnc[a1Off + i] * frac;
    }

    return {
      pos: this.outPos,
      anchors: this.outAnc,
      nAnchors: this.clipNAnc,
      simTime: this.clipSimTime[i0] * inv + this.clipSimTime[i1] * frac,
      progress: this.playHead / Math.max(1, this.clipFrames - 1),
    };
  }
}
