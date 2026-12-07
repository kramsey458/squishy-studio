/**
 * Pure mobile touch-picking, flick-velocity, and trauma-synced vibration helpers
 * (zero DOM/Three.js required so Node tests verify every rule directly).
 */

import { clamp, classifyImpactStrength } from "./feel_logic.js";

/**
 * Compute a forgiving touch pick radius in CSS pixels that scales with viewport size.
 * Covers a real finger pad on 390px phones (~43 px) through tablets (64 px).
 * @param {number} viewportWidth
 * @param {number} viewportHeight
 */
export function computeTouchPickRadiusPx(viewportWidth, viewportHeight) {
  const minDim = Math.max(1, Math.min(Number(viewportWidth) || 390, Number(viewportHeight) || 844));
  return clamp(minDim * 0.11, 32, 64);
}

/**
 * Multiply two column-major 4x4 matrices: out = a * b (standard Three.js Matrix4 layout).
 * @param {ArrayLike<number>} a
 * @param {ArrayLike<number>} b
 * @param {Float32Array} out
 */
export function multiplyMat4(a, b, out) {
  for (let col = 0; col < 4; col++) {
    const b0 = b[col * 4];
    const b1 = b[col * 4 + 1];
    const b2 = b[col * 4 + 2];
    const b3 = b[col * 4 + 3];
    out[col * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
    out[col * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
    out[col * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
    out[col * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
  }
  return out;
}

const _vpMat = new Float32Array(16);

/**
 * Find the nearest non-parked surface vertex within `radiusPx` of `(clientX, clientY)`.
 *
 * - If any surface vertex projects directly under the finger (within `directRadiusPx`),
 *   prefers the front-most vertex (smallest NDC z) so touching Boop grabs the front skin.
 * - Otherwise picks the closest surface vertex in screen space within `radiusPx`
 *   (fat-finger forgiveness).
 *
 * Accepts either a Three.js `camera` + canvas `rect` (fast, zero-allocation path) or
 * a custom `projectFn(x, y, z) => { x, y, z? }` (used in unit tests).
 *
 * @param {{
 *   clientX: number,
 *   clientY: number,
 *   radiusPx: number,
 *   nVerts: number,
 *   pos: Float32Array | number[] | null,
 *   piece?: Uint16Array | number[] | null,
 *   camera?: { projectionMatrix?: { elements?: ArrayLike<number> }, matrixWorldInverse?: { elements?: ArrayLike<number> } } | null,
 *   rect?: { left: number, top: number, width: number, height: number } | null,
 *   projectFn?: ((x: number, y: number, z: number) => { x: number, y: number, z?: number }) | null,
 *   directRadiusPx?: number,
 * }} opts
 * @returns {{ vertex: number, distPx: number, direct: boolean } | null}
 */
export function pickNearestTouchVertex(opts) {
  const { clientX, clientY, radiusPx, nVerts, pos, piece, camera, rect, projectFn } = opts;
  if (!pos || !nVerts || nVerts <= 0 || radiusPx <= 0) return null;

  const r2 = radiusPx * radiusPx;
  const directR = opts.directRadiusPx ?? 10;
  const directR2 = directR * directR;

  let bestDirectVert = -1;
  let bestDirectZ = Infinity;
  let bestDirectD2 = Infinity;

  let bestHaloVert = -1;
  let bestHaloD2 = r2;

  const hasMat = Boolean(
    camera?.projectionMatrix?.elements &&
      camera?.matrixWorldInverse?.elements &&
      rect &&
      rect.width > 0 &&
      rect.height > 0
  );

  if (hasMat) {
    multiplyMat4(camera.projectionMatrix.elements, camera.matrixWorldInverse.elements, _vpMat);
    const m0 = _vpMat[0], m1 = _vpMat[1], m2 = _vpMat[2], m3 = _vpMat[3];
    const m4 = _vpMat[4], m5 = _vpMat[5], m6 = _vpMat[6], m7 = _vpMat[7];
    const m8 = _vpMat[8], m9 = _vpMat[9], m10 = _vpMat[10], m11 = _vpMat[11];
    const m12 = _vpMat[12], m13 = _vpMat[13], m14 = _vpMat[14], m15 = _vpMat[15];
    const rLeft = rect.left;
    const rTop = rect.top;
    const halfW = rect.width * 0.5;
    const halfH = rect.height * 0.5;

    for (let i = 0; i < nVerts; i++) {
      if (piece && piece[i] === 0xffff) continue;
      const o = i * 3;
      const x = pos[o];
      const y = pos[o + 1];
      const z = pos[o + 2];
      const cw = m3 * x + m7 * y + m11 * z + m15;
      if (cw <= 1e-4) continue;
      const invW = 1.0 / cw;
      const ndcX = (m0 * x + m4 * y + m8 * z + m12) * invW;
      const ndcY = (m1 * x + m5 * y + m9 * z + m13) * invW;
      const ndcZ = (m2 * x + m6 * y + m10 * z + m14) * invW;
      if (ndcZ < -1.0 || ndcZ > 1.0) continue;

      const sx = rLeft + (ndcX + 1.0) * halfW;
      const sy = rTop + (1.0 - ndcY) * halfH;
      const dx = sx - clientX;
      const dy = sy - clientY;
      const d2 = dx * dx + dy * dy;
      if (d2 > r2) continue;

      if (d2 <= directR2) {
        if (ndcZ < bestDirectZ - 1e-4 || (Math.abs(ndcZ - bestDirectZ) <= 1e-4 && d2 < bestDirectD2)) {
          bestDirectVert = i;
          bestDirectZ = ndcZ;
          bestDirectD2 = d2;
        }
      } else if (d2 < bestHaloD2) {
        bestHaloVert = i;
        bestHaloD2 = d2;
      }
    }
  } else if (typeof projectFn === "function") {
    for (let i = 0; i < nVerts; i++) {
      if (piece && piece[i] === 0xffff) continue;
      const o = i * 3;
      const p = projectFn(pos[o], pos[o + 1], pos[o + 2]);
      if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
      const dx = p.x - clientX;
      const dy = p.y - clientY;
      const d2 = dx * dx + dy * dy;
      if (d2 > r2) continue;
      const pz = Number.isFinite(p.z) ? p.z : 0;
      if (d2 <= directR2) {
        if (pz < bestDirectZ - 1e-4 || (Math.abs(pz - bestDirectZ) <= 1e-4 && d2 < bestDirectD2)) {
          bestDirectVert = i;
          bestDirectZ = pz;
          bestDirectD2 = d2;
        }
      } else if (d2 < bestHaloD2) {
        bestHaloVert = i;
        bestHaloD2 = d2;
      }
    }
  } else {
    return null;
  }

  if (bestDirectVert >= 0) {
    return { vertex: bestDirectVert, distPx: Math.sqrt(bestDirectD2), direct: true };
  }
  if (bestHaloVert >= 0) {
    return { vertex: bestHaloVert, distPx: Math.sqrt(bestHaloD2), direct: false };
  }
  return null;
}

/**
 * Estimate recent touch flick velocity in CSS pixels/second from a trail of `{ tMs, x, y }`.
 * Looks back up to `windowMs` (default 75 ms) so a quick swipe before liftoff reads strongly.
 * @param {Array<{ tMs: number, x: number, y: number }>} trail
 * @param {number} [windowMs=75]
 */
export function computeTouchFlickVelocity(trail, windowMs = 75) {
  if (!trail || trail.length < 2) {
    return { vx: 0, vy: 0, speed: 0 };
  }
  const latest = trail[trail.length - 1];
  let oldest = trail[trail.length - 2];
  for (let i = trail.length - 2; i >= 0; i--) {
    if (latest.tMs - trail[i].tMs <= windowMs) {
      oldest = trail[i];
    } else {
      break;
    }
  }
  const dtSec = Math.max(0.008, (latest.tMs - oldest.tMs) * 0.001);
  const vx = (latest.x - oldest.x) / dtSec;
  const vy = (latest.y - oldest.y) / dtSec;
  return { vx, vy, speed: Math.hypot(vx, vy) };
}

/**
 * Trauma-synchronized haptic vibration controller for hits (`navigator.vibrate`).
 *
 * Follows the exact same trauma law as `CameraFeelRig`:
 * - small hit adds +0.10..0.20 trauma, hard hit adds up to +0.52 (clamped 0..1)
 * - linear trauma decay at 1.35 / s
 * - tactile pulse intensity scales with `trauma^2`
 * - strictly gated behind the Boop Senses switch, reducedMotion, feel intensity, and a user gesture.
 */
export class HitVibrationController {
  /**
   * @param {{
   *   vibrateFn?: ((pattern: number | number[]) => boolean) | null,
   *   minIntervalMs?: number,
   * }} [opts]
   */
  constructor(opts = {}) {
    this.vibrateFn =
      opts.vibrateFn !== undefined
        ? opts.vibrateFn
        : typeof navigator !== "undefined" && typeof navigator.vibrate === "function"
          ? (pat) => navigator.vibrate(pat)
          : null;
    this.minIntervalMs = opts.minIntervalMs ?? 65;

    this.enabled = true;
    this.intensity = 1.0;
    this.reducedMotion = false;
    this.hasUserGesture = false;

    this.trauma = 0;
    this.traumaDecayPerSec = 1.35;
    this._lastUpdateMs = 0;
    this._lastVibrateMs = -Infinity;
    this.vibrateCount = 0;
    /** @type {number | number[] | null} */
    this.lastPattern = null;
  }

  /** @param {boolean} on */
  setEnabled(on) {
    this.enabled = Boolean(on);
    if (!this.enabled) {
      this.trauma = 0;
    }
  }

  /** @param {{ intensity?: number, reducedMotion?: boolean }} feel */
  setFeel(feel) {
    if (!feel) return;
    if (feel.intensity !== undefined) this.intensity = clamp(Number(feel.intensity) || 0, 0, 1.5);
    if (feel.reducedMotion !== undefined) this.reducedMotion = Boolean(feel.reducedMotion);
    if (this.reducedMotion || this.intensity <= 0.01) {
      this.trauma = 0;
    }
  }

  noteUserGesture() {
    this.hasUserGesture = true;
  }

  reset() {
    this.trauma = 0;
    this._lastUpdateMs = 0;
  }

  /**
   * Process an impact or tear event and fire `navigator.vibrate` when active.
   * @param {{
   *   magnitude?: number,
   *   param?: number,
   *   impactMin?: number,
   *   isProp?: boolean,
   *   isTear?: boolean,
   *   nowMs?: number,
   * }} ev
   * @returns {number | number[] | null}
   */
  onHit(ev) {
    const nowMs = ev?.nowMs ?? (typeof performance !== "undefined" ? performance.now() : Date.now());
    if (this._lastUpdateMs > 0 && nowMs > this._lastUpdateMs) {
      const dtSec = Math.min(2.0, (nowMs - this._lastUpdateMs) * 0.001);
      this.trauma = Math.max(0, this.trauma - this.traumaDecayPerSec * dtSec);
    }
    this._lastUpdateMs = nowMs;

    if (!this.enabled || this.reducedMotion || this.intensity <= 0.01 || !this.hasUserGesture) {
      return null;
    }

    const isTear = Boolean(ev?.isTear);
    const isProp = Boolean(ev?.isProp);
    const s = isTear
      ? clamp(0.52 * Math.sqrt(Math.max(0.0005, ev?.magnitude || 0.004) / 0.005), 0.25, 1.0)
      : classifyImpactStrength(ev?.magnitude ?? 0, ev?.param ?? 0, ev?.impactMin ?? 0.02);

    if (s < 0.10) return null;

    const propScale = isProp ? 0.48 : 1.0;
    const addTrauma = (0.10 + 0.42 * s) * propScale * Math.min(1.25, this.intensity);
    this.trauma = clamp(this.trauma + addTrauma, 0, 1);

    const v = this.trauma * this.trauma * Math.min(1.2, this.intensity);
    if (v < 0.015) return null;
    if (nowMs - this._lastVibrateMs < this.minIntervalMs) return null;

    // Gentle, short tactile pulses (respecting owner's taste: crisp feel, never jarring)
    /** @type {number | number[]} */
    const pattern =
      isTear || v >= 0.50
        ? [Math.round(14 + v * 10), 22, Math.round(9 + v * 7)]
        : Math.round(8 + v * 18);

    this._lastVibrateMs = nowMs;
    this.lastPattern = pattern;
    this.vibrateCount += 1;

    if (this.vibrateFn) {
      try {
        this.vibrateFn(pattern);
      } catch {
        // Ignore browser vibration denials
      }
    }
    return pattern;
  }
}

/** Nominal click/tap launch speeds (m/s) per prop tool id (3=ball, 4=crate, 5=bowling). */
export const PROP_THROW_SPEEDS = Object.freeze({
  3: 6.2,
  4: 5.4,
  5: 5.8,
});

/** Prop bounding radii (m) matching server/toy_backend.py _PROP_DEFAULTS. */
export const PROP_RADII = Object.freeze({
  3: 0.065,
  4: 0.095,
  5: 0.095,
});

/**
 * Compute the camera-side launch position along the ray from `rayOrigin` toward `aimPt`,
 * clamped cleanly inside the room so the prop flies across the room into `aimPt`.
 *
 * @param {ArrayLike<number>} rayOrigin
 * @param {ArrayLike<number>} rayDir
 * @param {ArrayLike<number>} aimPt
 * @param {number} propRadius
 * @param {ArrayLike<number>} roomMin
 * @param {ArrayLike<number>} roomMax
 * @returns {[number, number, number]}
 */
export function computeCameraSideSpawnPoint(rayOrigin, rayDir, aimPt, propRadius, roomMin, roomMax) {
  const margin = Math.max(0.04, propRadius + 0.035);
  const loX = roomMin[0] + margin;
  const loY = roomMin[1] + margin;
  const loZ = roomMin[2] + margin;
  const hiX = roomMax[0] - margin;
  const hiY = roomMax[1] - margin;
  const hiZ = roomMax[2] - margin;

  const dx = aimPt[0] - rayOrigin[0];
  const dy = aimPt[1] - rayOrigin[1];
  const dz = aimPt[2] - rayOrigin[2];
  const distToAim = Math.hypot(dx, dy, dz);
  if (distToAim < 1e-4) {
    return [
      clamp(aimPt[0], loX, hiX),
      clamp(aimPt[1], loY, hiY),
      clamp(aimPt[2], loZ, hiZ),
    ];
  }

  const ux = dx / distToAim;
  const uy = dy / distToAim;
  const uz = dz / distToAim;

  // Find earliest t along ray from camera where ray enters the padded room box
  let tEnter = 0.05;
  let tExit = distToAim;
  const axes = [
    [rayOrigin[0], ux, loX, hiX],
    [rayOrigin[1], uy, loY, hiY],
    [rayOrigin[2], uz, loZ, hiZ],
  ];
  for (let i = 0; i < 3; i++) {
    const [o, d, lo, hi] = axes[i];
    if (Math.abs(d) < 1e-6) {
      continue;
    }
    let t0 = (lo - o) / d;
    let t1 = (hi - o) / d;
    if (t0 > t1) {
      const tmp = t0;
      t0 = t1;
      t1 = tmp;
    }
    if (t0 > tEnter) tEnter = t0;
    if (t1 < tExit) tExit = t1;
  }

  // Stand back 0.65 m in front of aimPt toward the camera, but stay inside the room
  const desiredT = Math.max(tEnter, distToAim - 0.68);
  const tSpawn = clamp(desiredT, Math.min(tEnter, distToAim), Math.max(tEnter, distToAim - 0.14));
  return [
    clamp(rayOrigin[0] + ux * tSpawn, loX, hiX),
    clamp(rayOrigin[1] + uy * tSpawn, loY, hiY),
    clamp(rayOrigin[2] + uz * tSpawn, loZ, hiZ),
  ];
}

/**
 * Compute gravity-compensated launch velocity so a prop fired from `startPos`
 * hits `aimPt` cleanly under live `gravity`.
 *
 * @param {ArrayLike<number>} startPos
 * @param {ArrayLike<number>} aimPt
 * @param {ArrayLike<number>} gravity
 * @param {number} [launchSpeed=6.2]
 * @param {number} [speedCap=8.5]
 * @returns {[number, number, number]}
 */
export function computeTapThrowVelocity(startPos, aimPt, gravity, launchSpeed = 6.2, speedCap = 8.5) {
  const dx = aimPt[0] - startPos[0];
  const dy = aimPt[1] - startPos[1];
  const dz = aimPt[2] - startPos[2];
  const dist = Math.hypot(dx, dy, dz);
  if (dist < 1e-4) return [0, 0, -Math.min(launchSpeed, speedCap)];

  const spd = Math.max(1.5, Math.min(launchSpeed, speedCap));
  const tFlight = clamp(dist / spd, 0.04, 0.42);
  const gx = gravity ? Number(gravity[0]) || 0 : 0;
  const gy = gravity ? Number(gravity[1]) || 0 : -9.81;
  const gz = gravity ? Number(gravity[2]) || 0 : 0;

  let vx = (dx - 0.5 * gx * tFlight * tFlight) / tFlight;
  let vy = (dy - 0.5 * gy * tFlight * tFlight) / tFlight;
  let vz = (dz - 0.5 * gz * tFlight * tFlight) / tFlight;

  const vMag = Math.hypot(vx, vy, vz);
  if (vMag > speedCap && vMag > 1e-6) {
    const s = speedCap / vMag;
    vx *= s;
    vy *= s;
    vz *= s;
  }
  return [vx, vy, vz];
}

/**
 * Sample a predicted parabolic ballistic arc `p(t) = p0 + v*t + 0.5*g*t^2`,
 * stopping early at the first room boundary or optional `stopDist` along the arc.
 *
 * @param {ArrayLike<number>} startPos
 * @param {ArrayLike<number>} vel
 * @param {ArrayLike<number>} gravity
 * @param {ArrayLike<number>} roomMin
 * @param {ArrayLike<number>} roomMax
 * @param {{ steps?: number, maxTime?: number, propRadius?: number }} [opts]
 * @returns {{ points: Array<[number, number, number]>, hitBoundary: boolean }}
 */
export function computeBallisticArc(startPos, vel, gravity, roomMin, roomMax, opts = {}) {
  const steps = Math.max(4, Math.min(48, opts.steps ?? 18));
  const maxTime = clamp(opts.maxTime ?? 0.45, 0.05, 1.5);
  const r = Math.max(0.01, opts.propRadius ?? 0.065);
  const loX = roomMin[0] + r;
  const loY = roomMin[1] + r;
  const loZ = roomMin[2] + r;
  const hiX = roomMax[0] - r;
  const hiY = roomMax[1] - r;
  const hiZ = roomMax[2] - r;

  const gx = gravity ? Number(gravity[0]) || 0 : 0;
  const gy = gravity ? Number(gravity[1]) || 0 : -9.81;
  const gz = gravity ? Number(gravity[2]) || 0 : 0;

  /** @type {Array<[number, number, number]>} */
  const points = [[startPos[0], startPos[1], startPos[2]]];
  let hitBoundary = false;

  for (let i = 1; i <= steps; i++) {
    const t = (i / steps) * maxTime;
    const x = startPos[0] + vel[0] * t + 0.5 * gx * t * t;
    const y = startPos[1] + vel[1] * t + 0.5 * gy * t * t;
    const z = startPos[2] + vel[2] * t + 0.5 * gz * t * t;
    if (x <= loX || x >= hiX || y <= loY || y >= hiY || z <= loZ || z >= hiZ) {
      points.push([clamp(x, loX, hiX), clamp(y, loY, hiY), clamp(z, loZ, hiZ)]);
      hitBoundary = true;
      break;
    }
    points.push([x, y, z]);
  }
  return { points, hitBoundary };
}

