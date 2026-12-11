/**
 * Pure, allocation-free VFX simulation logic (no DOM or Three.js dependencies)
 * so Node unit tests can exercise particle pooling, burst scaling, shockwave
 * rings, blade slash trails, and heal/busy transitions directly.
 */

import { computeImpactParticleCount } from "./feel_logic.js";

export const MAX_PARTICLES = 256;
export const MAX_SHOCKWAVES = 14;
export const MAX_BLADE_POINTS = 28;

export const PARTICLE_KIND = Object.freeze({
  TEAR: 0,
  SLIVER: 1,
  HEAL: 2,
  PROP: 3,
  TOOL: 4,
  IMPACT_DUST: 5,
  IMPACT_DROP: 6,
  SPEED_STREAK: 7,
});

/** Deterministic Mulberry32 PRNG for reproducible particle bursts. */
function makeRng(seed = 20261206) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Extract normalized RGB [0..1] into out array at offset.
 * @param {number} hex
 * @param {Float32Array} out
 * @param {number} off
 */
function hexToRgbInto(hex, out, off) {
  out[off] = ((hex >> 16) & 0xff) / 255;
  out[off + 1] = ((hex >> 8) & 0xff) / 255;
  out[off + 2] = (hex & 0xff) / 255;
}

/**
 * Compute an orthonormal tangent pair (tx,ty,tz), (bx,by,bz) for a unit vector.
 */
function buildTangentBasis(nx, ny, nz, out) {
  const ax = Math.abs(ny) < 0.9 ? 0 : 1;
  const ay = Math.abs(ny) < 0.9 ? 1 : 0;
  const az = 0;
  // t = normalize(cross(a, n))
  let tx = ay * nz - az * ny;
  let ty = az * nx - ax * nz;
  let tz = ax * ny - ay * nx;
  const tl = Math.hypot(tx, ty, tz) || 1;
  tx /= tl;
  ty /= tl;
  tz /= tl;
  // b = cross(n, t)
  const bx = ny * tz - nz * ty;
  const by = nz * tx - nx * tz;
  const bz = nx * ty - ny * tx;
  out[0] = tx;
  out[1] = ty;
  out[2] = tz;
  out[3] = bx;
  out[4] = by;
  out[5] = bz;
}

export class ParticlePool {
  /**
   * @param {number} [capacity]
   * @param {number} [seed]
   */
  constructor(capacity = MAX_PARTICLES, seed = 4242) {
    this.capacity = capacity;
    this.rng = makeRng(seed);
    this.cursor = 0;
    this.activeCount = 0;
    this.peakActiveCount = 0;
    this.totalSpawned = 0;

    this.active = new Uint8Array(capacity);
    this.kind = new Uint8Array(capacity);
    this.pos = new Float32Array(capacity * 3);
    this.vel = new Float32Array(capacity * 3);
    this.color = new Float32Array(capacity * 3);
    this.age = new Float32Array(capacity);
    this.life = new Float32Array(capacity);
    this.baseSize = new Float32Array(capacity);
    this.curSize = new Float32Array(capacity);
    this.gravScale = new Float32Array(capacity);
    this.drag = new Float32Array(capacity);

    this._basis = new Float32Array(6);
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
        if (this.activeCount > this.peakActiveCount) {
          this.peakActiveCount = this.activeCount;
        }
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
   * Spawn a burst of droplets along `vec` on a `tear` event, scaled by tear area (m^2).
   * @param {number[]} pos
   * @param {number[]} vec
   * @param {number} area
   * @param {number} skinHex
   * @param {number} interiorHex
   */
  spawnTearBurst(pos, vec, area, skinHex = 0xff7f5c, interiorHex = 0xc92a49) {
    const a = Math.max(0.0004, Number.isFinite(area) ? area : 0.004);
    const areaScale = Math.min(2.2, Math.max(0.55, Math.sqrt(a / 0.004)));
    const count = Math.min(44, Math.max(12, Math.round(18 * areaScale)));

    let nx = vec ? vec[0] : 1;
    let ny = vec ? vec[1] : 0;
    let nz = vec ? vec[2] : 0;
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
    buildTangentBasis(nx, ny, nz, this._basis);
    const tx = this._basis[0];
    const ty = this._basis[1];
    const tz = this._basis[2];
    const bx = this._basis[3];
    const by = this._basis[4];
    const bz = this._basis[5];

    const spreadR = 0.022 * areaScale;
    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const side = i % 2 === 0 ? 1 : -1;
      const ang = this.rng() * Math.PI * 2;
      const rad = (0.2 + 0.8 * this.rng()) * spreadR;
      const ca = Math.cos(ang);
      const sa = Math.sin(ang);

      this.pos[o3] = pos[0] + (tx * ca + bx * sa) * rad + nx * side * 0.004;
      this.pos[o3 + 1] = pos[1] + (ty * ca + by * sa) * rad + ny * side * 0.004;
      this.pos[o3 + 2] = pos[2] + (tz * ca + bz * sa) * rad + nz * side * 0.004;

      const normalSpeed = (0.45 + this.rng() * 1.15) * areaScale * side;
      const tangSpeed = (0.25 + this.rng() * 0.75) * areaScale;
      this.vel[o3] = nx * normalSpeed + (tx * ca + bx * sa) * tangSpeed;
      this.vel[o3 + 1] = ny * normalSpeed + (ty * ca + by * sa) * tangSpeed + 0.35 * this.rng();
      this.vel[o3 + 2] = nz * normalSpeed + (tz * ca + bz * sa) * tangSpeed;

      this.kind[idx] = PARTICLE_KIND.TEAR;
      this.age[idx] = 0;
      this.life[idx] = 0.38 + this.rng() * 0.42;
      this.baseSize[idx] = (0.0065 + this.rng() * 0.0075) * Math.min(1.4, areaScale);
      this.curSize[idx] = this.baseSize[idx];
      this.gravScale[idx] = 0.65;
      this.drag[idx] = 1.6;
      hexToRgbInto(i % 3 === 0 ? skinHex : interiorHex, this.color, o3);
    }
    return count;
  }

  /**
   * Spawn a particle puff replacing a parked sliver piece (`sliver` event, type 10).
   * @param {number[]} pos
   * @param {number[]} vel
   * @param {number} volume
   * @param {number} skinHex
   * @param {number} interiorHex
   */
  spawnSliverPuff(pos, vel, volume, skinHex = 0xff7f5c, interiorHex = 0xc92a49) {
    const v = Math.max(1e-6, Number.isFinite(volume) ? volume : 0.00015);
    const vScale = Math.min(1.9, Math.max(0.6, Math.cbrt(v / 0.00015)));
    const count = Math.min(28, Math.max(10, Math.round(16 * vScale)));

    const vx = vel ? vel[0] : 0;
    const vy = vel ? vel[1] : 0.4;
    const vz = vel ? vel[2] : 0;

    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const theta = this.rng() * Math.PI * 2;
      const phi = Math.acos(2 * this.rng() - 1);
      const sp = Math.sin(phi);
      const dx = sp * Math.cos(theta);
      const dy = Math.cos(phi);
      const dz = sp * Math.sin(theta);

      const off = 0.012 * vScale * this.rng();
      this.pos[o3] = pos[0] + dx * off;
      this.pos[o3 + 1] = pos[1] + dy * off;
      this.pos[o3 + 2] = pos[2] + dz * off;

      const burst = (0.35 + this.rng() * 0.75) * vScale;
      this.vel[o3] = vx * 0.55 + dx * burst;
      this.vel[o3 + 1] = vy * 0.55 + dy * burst + 0.25;
      this.vel[o3 + 2] = vz * 0.55 + dz * burst;

      this.kind[idx] = PARTICLE_KIND.SLIVER;
      this.age[idx] = 0;
      this.life[idx] = 0.42 + this.rng() * 0.36;
      this.baseSize[idx] = (0.007 + this.rng() * 0.009) * vScale;
      this.curSize[idx] = this.baseSize[idx];
      this.gravScale[idx] = 0.35;
      this.drag[idx] = 2.8;
      hexToRgbInto(i % 2 === 0 ? skinHex : interiorHex, this.color, o3);
    }
    return count;
  }

  /**
   * Spawn rising/converging heal reassembly sparkles around Boop.
   * @param {number[]} center
   * @param {number} [accentHex]
   */
  spawnHealSwirl(center, accentHex = 0x5eead4) {
    const count = 28;
    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const ang = (i / count) * Math.PI * 2 + this.rng() * 0.3;
      const r = 0.14 + this.rng() * 0.14;
      const yOff = -0.14 + this.rng() * 0.34;
      this.pos[o3] = center[0] + Math.cos(ang) * r;
      this.pos[o3 + 1] = Math.max(0.02, center[1] + yOff);
      this.pos[o3 + 2] = center[2] + Math.sin(ang) * r;

      // Swirl inward and upward
      this.vel[o3] = -Math.cos(ang) * 0.28 - Math.sin(ang) * 0.22;
      this.vel[o3 + 1] = 0.38 + this.rng() * 0.34;
      this.vel[o3 + 2] = -Math.sin(ang) * 0.28 + Math.cos(ang) * 0.22;

      this.kind[idx] = PARTICLE_KIND.HEAL;
      this.age[idx] = 0;
      this.life[idx] = 0.48 + this.rng() * 0.3;
      this.baseSize[idx] = 0.007 + this.rng() * 0.006;
      this.curSize[idx] = this.baseSize[idx];
      this.gravScale[idx] = -0.05;
      this.drag[idx] = 1.4;
      hexToRgbInto(i % 3 === 0 ? 0xffffff : accentHex, this.color, o3);
    }
    return count;
  }

  /**
   * Spawn pop/dissolve particles for prop spawn or remove events.
   * @param {number[]} pos
   * @param {number} colorHex
   * @param {boolean} isRemove
   */
  spawnPropEffect(pos, colorHex = 0xf59e0b, isRemove = false) {
    const count = isRemove ? 14 : 10;
    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const ang = (i / count) * Math.PI * 2 + this.rng() * 0.25;
      const elev = (this.rng() - 0.35) * 1.4;
      const dx = Math.cos(ang);
      const dz = Math.sin(ang);
      const speed = isRemove ? 0.55 + this.rng() * 0.5 : 0.35 + this.rng() * 0.35;

      this.pos[o3] = pos[0] + dx * 0.025;
      this.pos[o3 + 1] = Math.max(0.02, pos[1] + elev * 0.025);
      this.pos[o3 + 2] = pos[2] + dz * 0.025;

      this.vel[o3] = dx * speed;
      this.vel[o3 + 1] = 0.25 + elev * speed * 0.6;
      this.vel[o3 + 2] = dz * speed;

      this.kind[idx] = PARTICLE_KIND.PROP;
      this.age[idx] = 0;
      this.life[idx] = isRemove ? 0.35 + this.rng() * 0.22 : 0.24 + this.rng() * 0.16;
      this.baseSize[idx] = isRemove ? 0.0085 : 0.0065;
      this.curSize[idx] = this.baseSize[idx];
      this.gravScale[idx] = isRemove ? 0.45 : 0.15;
      this.drag[idx] = 2.6;
      hexToRgbInto(i % 3 === 0 ? 0xffffff : colorHex, this.color, o3);
    }
    return count;
  }

  /**
   * Spawn feedback particles for a `tool` event (type 4).
   * @param {number} toolId
   * @param {number[]} pos
   * @param {number[]} vec
   * @param {number} magnitude
   */
  spawnToolBurst(toolId, pos, vec, magnitude = 0.8) {
    const mag = Math.max(0.25, Math.min(1.5, Number.isFinite(magnitude) ? magnitude : 0.8));
    let hexA = 0x38bdf8;
    let hexB = 0xffffff;
    let count = 10;
    let speed = 0.75 * mag;
    let grav = 0.25;

    if (toolId === 1) {
      // poke
      hexA = 0xf59e0b;
      hexB = 0xfef08a;
      count = 10;
    } else if (toolId === 2) {
      // pin
      hexA = 0xe11d48;
      hexB = 0xfda4af;
      count = 8;
      speed = 0.45;
    } else if (toolId === 10 || toolId === 11) {
      // fan / vortex
      hexA = toolId === 10 ? 0x06b6d4 : 0x8b5cf6;
      hexB = 0xcffafe;
      count = 12;
      grav = 0.0;
    } else if (toolId === 12) {
      // freeze_ray
      hexA = 0x7dd3fc;
      hexB = 0xf0f9ff;
      count = 12;
      grav = -0.05;
    } else if (toolId === 13) {
      // soften_ray
      hexA = 0xf472b6;
      hexB = 0xfde68a;
      count = 10;
      grav = 0.3;
    } else if (toolId === 14) {
      // sticky
      hexA = 0x84cc16;
      hexB = 0xd9f99d;
      count = 14;
      grav = 0.55;
    } else if (toolId === 15) {
      // blade
      hexA = 0xef4444;
      hexB = 0xfef2f2;
      count = 14;
      speed = 1.05 * mag;
    } else if (toolId === 16) {
      // shockwave
      hexA = 0x38bdf8;
      hexB = 0xfbbf24;
      count = 24;
      speed = 1.45 * mag;
      grav = 0.1;
    }

    const vx = vec ? vec[0] : 0;
    const vy = vec ? vec[1] : 1;
    const vz = vec ? vec[2] : 0;

    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const theta = this.rng() * Math.PI * 2;
      const phi = Math.acos(2 * this.rng() - 1);
      const sp = Math.sin(phi);
      const dx = sp * Math.cos(theta);
      const dy = Math.cos(phi);
      const dz = sp * Math.sin(theta);

      this.pos[o3] = pos[0] + dx * 0.014;
      this.pos[o3 + 1] = Math.max(0.01, pos[1] + dy * 0.014);
      this.pos[o3 + 2] = pos[2] + dz * 0.014;

      const s = speed * (0.45 + 0.75 * this.rng());
      this.vel[o3] = dx * s + vx * 0.25;
      this.vel[o3 + 1] = dy * s + vy * 0.25;
      this.vel[o3 + 2] = dz * s + vz * 0.25;

      this.kind[idx] = PARTICLE_KIND.TOOL;
      this.age[idx] = 0;
      this.life[idx] = 0.28 + this.rng() * 0.28;
      this.baseSize[idx] = (0.0055 + this.rng() * 0.0055) * Math.min(1.3, mag);
      this.curSize[idx] = this.baseSize[idx];
      this.gravScale[idx] = grav;
      this.drag[idx] = 2.4;
      hexToRgbInto(i % 2 === 0 ? hexA : hexB, this.color, o3);
    }
    return count;
  }

  /**
   * Spawn a normal-oriented radial dust skirt + preset-tinted jelly/gummy droplet burst
   * on an `impact` or `prop_impact` event, strictly scaled by strength & feel intensity.
   *
   * @param {number[]} pos Contact world position
   * @param {number[]} normal Unit contact normal pointing away from the surface
   * @param {number} strength Normalized impact strength [0, 1]
   * @param {number} speed Relative contact speed m/s
   * @param {number} [skinHex=0xff7f5c]
   * @param {number} [presetId=1]
   * @param {number} [intensity=1.0]
   * @param {boolean} [isProp=false]
   * @returns {number} count spawned
   */
  spawnImpactBurst(
    pos,
    normal,
    strength,
    speed = 2.0,
    skinHex = 0xff7f5c,
    presetId = 1,
    intensity = 1.0,
    isProp = false
  ) {
    const count = computeImpactParticleCount(strength, intensity, isProp);
    if (count <= 0 || !pos) return 0;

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

    buildTangentBasis(nx, ny, nz, this._basis);
    const tx = this._basis[0];
    const ty = this._basis[1];
    const tz = this._basis[2];
    const bx = this._basis[3];
    const by = this._basis[4];
    const bz = this._basis[5];

    // Jelly throws more droplets; Dough throws dusty crumbs; props throw crisp sparks/dust
    const dropletFrac = isProp ? 0.25 : presetId === 0 ? 0.62 : presetId === 1 ? 0.45 : presetId === 2 ? 0.28 : 0.35;
    const dustHex = presetId === 3 ? 0xe7d6b5 : 0xe2e8f0;
    const sparkHex = isProp ? 0xfbbf24 : 0xffffff;
    const spdScale = Math.min(1.6, Math.max(0.5, 0.55 + strength * 0.75 + Math.min(8.5, speed) * 0.04));

    for (let i = 0; i < count; i++) {
      const idx = this._allocSlot();
      const o3 = idx * 3;
      const ang = (i / count) * Math.PI * 2 + (this.rng() - 0.5) * 0.45;
      const ca = Math.cos(ang);
      const sa = Math.sin(ang);
      const isDroplet = this.rng() < dropletFrac;

      const radOff = (0.012 + this.rng() * 0.032) * (0.65 + strength * 0.7);
      const lift = 0.008 + this.rng() * 0.012;
      this.pos[o3] = pos[0] + (tx * ca + bx * sa) * radOff + nx * lift;
      this.pos[o3 + 1] = pos[1] + (ty * ca + by * sa) * radOff + ny * lift;
      this.pos[o3 + 2] = pos[2] + (tz * ca + bz * sa) * radOff + nz * lift;

      if (isDroplet) {
        // Bouncy preset-tinted droplet arcing outward and off the surface
        const tangSpd = (0.48 + this.rng() * 1.15) * spdScale;
        const normSpd = (0.42 + this.rng() * 0.95) * spdScale;
        this.vel[o3] = (tx * ca + bx * sa) * tangSpd + nx * normSpd;
        this.vel[o3 + 1] = (ty * ca + by * sa) * tangSpd + ny * normSpd;
        this.vel[o3 + 2] = (tz * ca + bz * sa) * tangSpd + nz * normSpd;

        this.kind[idx] = PARTICLE_KIND.IMPACT_DROP;
        this.life[idx] = 0.28 + this.rng() * 0.34;
        this.baseSize[idx] = (0.0055 + this.rng() * 0.0065) * (0.72 + strength * 0.55);
        this.gravScale[idx] = 0.85;
        this.drag[idx] = 1.45;
        hexToRgbInto(isProp && i % 2 === 0 ? sparkHex : skinHex, this.color, o3);
      } else {
        // Low-angle radial contact dust puff hugging the floor/wall
        const tangSpd = (0.58 + this.rng() * 1.05) * spdScale;
        const normSpd = (0.12 + this.rng() * 0.32) * spdScale;
        this.vel[o3] = (tx * ca + bx * sa) * tangSpd + nx * normSpd;
        this.vel[o3 + 1] = (ty * ca + by * sa) * tangSpd + ny * normSpd;
        this.vel[o3 + 2] = (tz * ca + bz * sa) * tangSpd + nz * normSpd;

        this.kind[idx] = PARTICLE_KIND.IMPACT_DUST;
        this.life[idx] = 0.24 + this.rng() * 0.26;
        this.baseSize[idx] = (0.007 + this.rng() * 0.009) * (0.75 + strength * 0.6);
        this.gravScale[idx] = 0.14;
        this.drag[idx] = 3.8;
        hexToRgbInto(i % 4 === 0 ? sparkHex : dustHex, this.color, o3);
      }
      this.age[idx] = 0;
      this.curSize[idx] = this.baseSize[idx];
    }
    return count;
  }

  /**
   * Spawn 1-2 crisp air-streak particles behind a fast-thrown body.
   * @param {number[]} pos
   * @param {number[]} vel
   * @param {number} [skinHex=0xff7f5c]
   */
  spawnSpeedStreak(pos, vel, skinHex = 0xff7f5c) {
    if (!pos || !vel) return 0;
    const speed = Math.hypot(vel[0], vel[1], vel[2]);
    if (speed < 3.2) return 0;
    const idx = this._allocSlot();
    const o3 = idx * 3;
    const jx = (this.rng() - 0.5) * 0.14;
    const jy = (this.rng() - 0.5) * 0.14;
    const jz = (this.rng() - 0.5) * 0.10;
    this.pos[o3] = pos[0] + jx;
    this.pos[o3 + 1] = Math.max(0.03, pos[1] + jy);
    this.pos[o3 + 2] = pos[2] + jz;

    this.vel[o3] = -vel[0] * 0.12;
    this.vel[o3 + 1] = -vel[1] * 0.12;
    this.vel[o3 + 2] = -vel[2] * 0.12;

    this.kind[idx] = PARTICLE_KIND.SPEED_STREAK;
    this.age[idx] = 0;
    this.life[idx] = 0.16 + this.rng() * 0.10;
    this.baseSize[idx] = 0.0055 + Math.min(0.004, (speed - 3.2) * 0.0008);
    this.curSize[idx] = this.baseSize[idx];
    this.gravScale[idx] = 0.0;
    this.drag[idx] = 4.5;
    hexToRgbInto(this.rng() < 0.5 ? 0xffffff : skinHex, this.color, o3);
    return 1;
  }

  /**
   * Advance all active particles in-place. Zero allocations.
   * @param {number} dt
   * @param {number[]} gravity
   * @param {number[]} roomMin
   * @param {number[]} roomMax
   */
  step(dt, gravity, roomMin, roomMax) {
    if (this.activeCount === 0) return;
    const gx = gravity ? gravity[0] : 0;
    const gy = gravity ? gravity[1] : -9.81;
    const gz = gravity ? gravity[2] : 0;
    const minX = roomMin ? roomMin[0] : -1.2;
    const minY = roomMin ? roomMin[1] : 0.0;
    const minZ = roomMin ? roomMin[2] : -0.8;
    const maxX = roomMax ? roomMax[0] : 1.2;
    const maxY = roomMax ? roomMax[1] : 1.5;
    const maxZ = roomMax ? roomMax[2] : 0.8;

    const cap = this.capacity;
    let alive = 0;
    for (let i = 0; i < cap; i++) {
      if (!this.active[i]) continue;
      const age = this.age[i] + dt;
      const life = this.life[i];
      if (age >= life) {
        this.active[i] = 0;
        this.curSize[i] = 0;
        continue;
      }
      this.age[i] = age;
      const o3 = i * 3;
      const gs = this.gravScale[i];
      const damp = Math.max(0, 1 - this.drag[i] * dt);

      let vx = (this.vel[o3] + gx * gs * dt) * damp;
      let vy = (this.vel[o3 + 1] + gy * gs * dt) * damp;
      let vz = (this.vel[o3 + 2] + gz * gs * dt) * damp;

      let px = this.pos[o3] + vx * dt;
      let py = this.pos[o3 + 1] + vy * dt;
      let pz = this.pos[o3 + 2] + vz * dt;

      if (py < minY + 0.006) {
        py = minY + 0.006;
        vy = Math.abs(vy) * 0.35;
        vx *= 0.72;
        vz *= 0.72;
      } else if (py > maxY - 0.006) {
        py = maxY - 0.006;
        vy = -Math.abs(vy) * 0.35;
      }
      if (px < minX + 0.006) {
        px = minX + 0.006;
        vx = Math.abs(vx) * 0.4;
      } else if (px > maxX - 0.006) {
        px = maxX - 0.006;
        vx = -Math.abs(vx) * 0.4;
      }
      if (pz < minZ + 0.006) {
        pz = minZ + 0.006;
        vz = Math.abs(vz) * 0.4;
      } else if (pz > maxZ - 0.006) {
        pz = maxZ - 0.006;
        vz = -Math.abs(vz) * 0.4;
      }

      this.pos[o3] = px;
      this.pos[o3 + 1] = py;
      this.pos[o3 + 2] = pz;
      this.vel[o3] = vx;
      this.vel[o3 + 1] = vy;
      this.vel[o3 + 2] = vz;

      const t = age / life;
      // Pop up slightly on birth, smoothly shrink to zero at death
      const scaleCurve = t < 0.15 ? 0.5 + (t / 0.15) * 0.5 : 1.0 - (t - 0.15) / 0.85;
      this.curSize[i] = this.baseSize[i] * Math.max(0, scaleCurve);
      alive++;
    }
    this.activeCount = alive;
  }
}

export class ShockwavePool {
  constructor(capacity = MAX_SHOCKWAVES) {
    this.capacity = capacity;
    this.cursor = 0;
    this.slots = new Array(capacity);
    for (let i = 0; i < capacity; i++) {
      this.slots[i] = {
        active: false,
        pos: [0, 0, 0],
        normal: [0, 1, 0],
        age: 0,
        duration: 0.4,
        maxRadius: 0.35,
        color: 0x38bdf8,
        withDome: false,
      };
    }
  }

  /**
   * @param {number[]} pos
   * @param {number[]} normal
   * @param {number} maxRadius
   * @param {number} duration
   * @param {number} color
   * @param {boolean} [withDome]
   */
  spawn(pos, normal, maxRadius, duration, color, withDome = false) {
    let slot = null;
    for (let i = 0; i < this.capacity; i++) {
      const idx = (this.cursor + i) % this.capacity;
      if (!this.slots[idx].active) {
        slot = this.slots[idx];
        this.cursor = (idx + 1) % this.capacity;
        break;
      }
    }
    if (!slot) {
      slot = this.slots[this.cursor];
      this.cursor = (this.cursor + 1) % this.capacity;
    }
    slot.active = true;
    slot.pos[0] = pos[0];
    slot.pos[1] = pos[1];
    slot.pos[2] = pos[2];
    const nx = normal ? normal[0] : 0;
    const ny = normal ? normal[1] : 1;
    const nz = normal ? normal[2] : 0;
    const nl = Math.hypot(nx, ny, nz);
    if (nl > 1e-5) {
      slot.normal[0] = nx / nl;
      slot.normal[1] = ny / nl;
      slot.normal[2] = nz / nl;
    } else {
      slot.normal[0] = 0;
      slot.normal[1] = 1;
      slot.normal[2] = 0;
    }
    slot.age = 0;
    slot.duration = Math.max(0.1, duration);
    slot.maxRadius = Math.max(0.04, maxRadius);
    slot.color = color;
    slot.withDome = withDome;
  }

  step(dt) {
    let activeCount = 0;
    for (let i = 0; i < this.capacity; i++) {
      const s = this.slots[i];
      if (!s.active) continue;
      s.age += dt;
      if (s.age >= s.duration) {
        s.active = false;
      } else {
        activeCount++;
      }
    }
    return activeCount;
  }

  clear() {
    for (let i = 0; i < this.capacity; i++) {
      this.slots[i].active = false;
    }
  }
}

export class HealTransitionState {
  constructor() {
    this.healActive = false;
    this.healAge = 0;
    this.healDuration = 0.72;
    this.healCenter = [0, 0.21, 0];

    this.busyActive = false;
    this.busyIntensity = 0;
    this.busyPhase = 0;

    this.out = {
      visible: false,
      healProgress: 0,
      sweepY: 0,
      ringOpacity: 0,
      emissivePulse: 0,
      busyGlow: 0,
    };
  }

  triggerHeal(center = [0, 0.21, 0]) {
    this.healActive = true;
    this.healAge = 0;
    this.healCenter[0] = center[0];
    this.healCenter[1] = center[1];
    this.healCenter[2] = center[2];
  }

  setBusy(active) {
    const wasBusy = this.busyActive;
    this.busyActive = Boolean(active);
    if (wasBusy && !this.busyActive && !this.healActive) {
      // Smooth short settle sweep when returning from solver busy pause
      this.healActive = true;
      this.healAge = this.healDuration * 0.35;
    }
  }

  step(dt) {
    if (this.healActive) {
      this.healAge += dt;
      if (this.healAge >= this.healDuration) {
        this.healActive = false;
        this.healAge = 0;
      }
    }

    const busyTarget = this.busyActive ? 1.0 : 0.0;
    const rate = this.busyActive ? 10.0 : 6.0;
    this.busyIntensity += (busyTarget - this.busyIntensity) * Math.min(1, dt * rate);
    if (this.busyIntensity < 0.005) this.busyIntensity = 0;
    this.busyPhase += dt * 4.5;

    let healProgress = 0;
    let ringOpacity = 0;
    let emissivePulse = 0;
    let sweepY = this.healCenter[1];
    if (this.healActive) {
      healProgress = Math.min(1, this.healAge / this.healDuration);
      // Smooth bell opacity curve, rising sweep from floor to top of head
      ringOpacity = Math.sin(healProgress * Math.PI);
      emissivePulse = Math.pow(1 - healProgress, 1.4) * 0.55;
      sweepY = 0.01 + healProgress * 0.44;
    }
    const busyGlow = this.busyIntensity * (0.55 + 0.45 * Math.sin(this.busyPhase));
    if (busyGlow > 0.01 && !this.healActive) {
      sweepY = 0.21 + 0.16 * Math.sin(this.busyPhase * 0.7);
    }

    this.out.visible = this.healActive || this.busyIntensity > 0.01;
    this.out.healProgress = healProgress;
    this.out.sweepY = sweepY;
    this.out.ringOpacity = Math.max(ringOpacity * 0.85, busyGlow * 0.55);
    this.out.emissivePulse = Math.max(emissivePulse, busyGlow * 0.25);
    this.out.busyGlow = busyGlow;
    return this.out;
  }
}

export class BladeTrailBuffer {
  constructor(capacity = MAX_BLADE_POINTS) {
    this.capacity = capacity;
    this.count = 0;
    this.maxAge = 0.36;
    this.pts = new Float32Array(capacity * 3);
    this.ages = new Float32Array(capacity);
    this.stroking = false;
  }

  /**
   * Append a new world point along the local blade drag path.
   * @param {number} x
   * @param {number} y
   * @param {number} z
   */
  pushPoint(x, y, z) {
    this.stroking = true;
    if (this.count > 0) {
      const lo = (this.count - 1) * 3;
      const dist = Math.hypot(x - this.pts[lo], y - this.pts[lo + 1], z - this.pts[lo + 2]);
      if (dist < 0.008) return false;
    }
    if (this.count >= this.capacity) {
      // Shift left by 1
      this.pts.copyWithin(0, 3, this.capacity * 3);
      this.ages.copyWithin(0, 1, this.capacity);
      this.count = this.capacity - 1;
    }
    const o = this.count * 3;
    this.pts[o] = x;
    this.pts[o + 1] = y;
    this.pts[o + 2] = z;
    this.ages[this.count] = 0;
    this.count++;
    return true;
  }

  endStroke() {
    this.stroking = false;
  }

  clear() {
    this.count = 0;
    this.stroking = false;
  }

  step(dt) {
    if (this.count === 0) return 0;
    let firstAlive = 0;
    for (let i = 0; i < this.count; i++) {
      this.ages[i] += dt;
    }
    while (firstAlive < this.count && this.ages[firstAlive] >= this.maxAge) {
      firstAlive++;
    }
    if (firstAlive > 0) {
      const rem = this.count - firstAlive;
      if (rem > 0) {
        this.pts.copyWithin(0, firstAlive * 3, this.count * 3);
        this.ages.copyWithin(0, firstAlive, this.count);
      }
      this.count = rem;
    }
    return this.count;
  }
}
