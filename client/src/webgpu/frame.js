// SPDX-License-Identifier: Apache-2.0
/**
 * Galilean co-moving frame for WebGpuNedoSolver.
 *
 * Direct JavaScript port of physics/frame.py (Squishy Studio).
 * The solver operates in a frame translating with the body:
 *   x_world = x_solver + offset
 *   v_world = v_solver + velocity
 * Room planes, gravity, grab targets, and pins transform inversely so DAT sees
 * only deformation relative to the body's bulk motion.
 */

export const COLLIDER_CULL_RADIUS = 0.05;
export const FRAME_VELOCITIES = Object.freeze(["mean", "midrange"]);

export class MovingFrame {
  /**
   * @param {{
   *   dt?: number,
   *   dampingRate?: number,
   *   refreshSpeed?: number,
   *   activateSpeed?: number | null,
   *   period?: number,
   *   speedCap?: number | null,
   * }} [opts]
   */
  constructor(opts = {}) {
    this.dt = opts.dt ?? (1.0 / 300.0);
    this.dampingRate = opts.dampingRate ?? 0.0;
    this.refreshSpeed = opts.refreshSpeed ?? 0.0;
    // Activation threshold: default min(0.5 * refreshSpeed, 0.25 m/s) so early free-fall
    // never exceeds Boop's closest rest gap (3.14 mm) before the frame engages, while still
    // turning cleanly off at rest.
    this.activateSpeed = opts.activateSpeed !== undefined
      ? opts.activateSpeed
      : (this.refreshSpeed > 0 ? Math.min(0.5 * this.refreshSpeed, 0.25) : 0.0);
    this.period = Math.max(1, Math.round(opts.period ?? 5));
    this.speedCap = opts.speedCap !== undefined ? opts.speedCap : 14.4;
    this.offset = [0.0, 0.0, 0.0];
    this.velocity = [0.0, 0.0, 0.0];
  }

  /**
   * Build a MovingFrame from solver config (matches MovingFrame.for_settings in physics/frame.py).
   * @param {object} config
   * @param {number} [frameDt]
   */
  static forConfig(config, frameDt = 1.0 / 60.0) {
    const dt = config.dt ?? (1.0 / 300.0);
    const ratio = frameDt / dt;
    const period = Math.abs(ratio - Math.round(ratio)) < 1e-6 ? Math.round(ratio) : 1;
    const bodyRadius = config.bodyRadius ?? 0.002;
    const queryRadius = config.queryRadius ?? 0.02;
    const datGamma = config.datGamma ?? 0.85;
    const refreshSpeed = (datGamma * queryRadius) / (2.0 * dt);
    const cull = Math.max(COLLIDER_CULL_RADIUS, bodyRadius + queryRadius);
    const speedCap = config.frameSpeedCap !== undefined
      ? config.frameSpeedCap
      : (cull - bodyRadius) / dt;
    return new MovingFrame({
      dt,
      dampingRate: config.dampingRate ?? 0.0,
      refreshSpeed,
      period,
      speedCap,
    });
  }

  reset() {
    this.offset = [0.0, 0.0, 0.0];
    this.velocity = [0.0, 0.0, 0.0];
  }

  get moving() {
    return this.velocity[0] !== 0 || this.velocity[1] !== 0 || this.velocity[2] !== 0;
  }

  /** True at substep indices where the frame velocity is chosen. */
  due(stepIndex) {
    return (stepIndex % this.period) === 0;
  }

  /**
   * Cut `count` substeps starting at `stepIndex` at frame-choice boundaries so
   * step(5) and five step(1) calls choose the frame velocity at the same moments.
   * @returns {Array<{choose: boolean, substeps: number}>}
   */
  schedule(stepIndex, count) {
    const parts = [];
    let index = Math.trunc(stepIndex);
    let left = Math.trunc(count);
    while (left > 0) {
      const rem = this.period - (index % this.period);
      const chunk = Math.min(left, rem);
      parts.push({ choose: this.due(index), substeps: chunk });
      index += chunk;
      left -= chunk;
    }
    return parts;
  }

  /**
   * Choose the frame velocity for a body whose target world velocity is `target`.
   * @param {number[]} target
   * @returns {[number, number, number]}
   */
  choose(target) {
    const vx = Number(target[0]);
    const vy = Number(target[1]);
    const vz = Number(target[2]);
    const speed = Math.hypot(vx, vy, vz);
    if (!Number.isFinite(speed) || speed < this.activateSpeed) {
      return [0.0, 0.0, 0.0];
    }
    if (this.speedCap !== null && speed > this.speedCap) {
      const s = this.speedCap / speed;
      return [vx * s, vy * s, vz * s];
    }
    return [vx, vy, vz];
  }

  /**
   * Advance the frame over `count` substeps. Returns offsets of length `count + 1`
   * (start offset and offset after each substep), in float64.
   * @param {number} count
   * @returns {Array<[number, number, number]>}
   */
  advance(count) {
    const damping = this.dampingRate > 0 ? Math.exp(-this.dampingRate * this.dt) : 1.0;
    const offsets = [[this.offset[0], this.offset[1], this.offset[2]]];
    let ox = this.offset[0], oy = this.offset[1], oz = this.offset[2];
    let vx = this.velocity[0], vy = this.velocity[1], vz = this.velocity[2];
    const stepMul = this.dt * damping;
    for (let k = 0; k < count; k++) {
      ox += stepMul * vx;
      oy += stepMul * vy;
      oz += stepMul * vz;
      vx *= damping;
      vy *= damping;
      vz *= damping;
      offsets.push([ox, oy, oz]);
    }
    this.offset = [ox, oy, oz];
    this.velocity = [vx, vy, vz];
    return offsets;
  }

  /** Save a snapshot of offset and velocity (for rollback on mid-batch overflow). */
  cloneState() {
    return {
      offset: [this.offset[0], this.offset[1], this.offset[2]],
      velocity: [this.velocity[0], this.velocity[1], this.velocity[2]],
    };
  }

  restoreState(saved) {
    this.offset = [saved.offset[0], saved.offset[1], saved.offset[2]];
    this.velocity = [saved.velocity[0], saved.velocity[1], saved.velocity[2]];
  }
}
