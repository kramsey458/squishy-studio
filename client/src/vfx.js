/**
 * Pooled, zero-allocation Three.js VFX system for Squishy Studio (M2/M3):
 * - Tear bursts & sliver puffs (single InstancedMesh particle pool)
 * - Shockwave rings & domes (shockwave tool, poke ripple, pin lock, sticky splat)
 * - Heal reassembly sweep & STATUS busy shimmer
 * - Local blade slash trail ribbon
 * - Ambient world-state room cues (flipped gravity chevrons, zero-g floating motes)
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { EVENT_TYPE } from "./protocol.js";
import {
  BladeTrailBuffer,
  HealTransitionState,
  MAX_BLADE_POINTS,
  MAX_PARTICLES,
  MAX_SHOCKWAVES,
  ParticlePool,
  ShockwavePool,
} from "./vfx_logic.js";

const _mat4 = new THREE.Matrix4();
const _pos = new THREE.Vector3();
const _scale = new THREE.Vector3();
const _quat = new THREE.Quaternion();
const _up = new THREE.Vector3(0, 1, 0);
const _zAxis = new THREE.Vector3(0, 0, 1);
const _dir = new THREE.Vector3();
const _side = new THREE.Vector3();
const _camDir = new THREE.Vector3();
const _col = new THREE.Color();

export class StudioVfx {
  constructor() {
    this.group = new THREE.Group();

    // 1. Pooled instanced particles (zero per-frame allocations)
    this.particles = new ParticlePool(MAX_PARTICLES);
    const pGeo = new THREE.IcosahedronGeometry(1.0, 0);
    const pMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.3,
      metalness: 0.05,
    });
    this.particleMesh = new THREE.InstancedMesh(pGeo, pMat, MAX_PARTICLES);
    this.particleMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.particleMesh.frustumCulled = false;
    this.particleMesh.count = 0;
    // Initialize instance colors once so Three.js allocates the buffer up front
    for (let i = 0; i < MAX_PARTICLES; i++) {
      _mat4.makeScale(0, 0, 0);
      this.particleMesh.setMatrixAt(i, _mat4);
      this.particleMesh.setColorAt(i, _col.setHex(0xffffff));
    }
    this.particleMesh.instanceMatrix.needsUpdate = true;
    if (this.particleMesh.instanceColor) {
      this.particleMesh.instanceColor.setUsage(THREE.DynamicDrawUsage);
      this.particleMesh.instanceColor.needsUpdate = true;
    }
    this.group.add(this.particleMesh);

    // 2. Pooled shockwave rings & optional pressure domes
    this.shockwaves = new ShockwavePool(MAX_SHOCKWAVES);
    this.shockwaveMeshes = [];
    const ringGeo = new THREE.RingGeometry(0.76, 1.0, 32);
    const domeGeo = new THREE.SphereGeometry(1.0, 20, 14);
    for (let i = 0; i < MAX_SHOCKWAVES; i++) {
      const slotGroup = new THREE.Group();
      slotGroup.visible = false;
      const ringMat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.85,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const ring = new THREE.Mesh(ringGeo, ringMat);
      ring.renderOrder = 14;
      slotGroup.add(ring);

      const domeMat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.22,
        wireframe: false,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const dome = new THREE.Mesh(domeGeo, domeMat);
      dome.renderOrder = 13;
      dome.visible = false;
      slotGroup.add(dome);

      this.group.add(slotGroup);
      this.shockwaveMeshes.push({ group: slotGroup, ring, ringMat, dome, domeMat });
    }

    // 3. Heal & STATUS busy transition visual
    this.healState = new HealTransitionState();
    this.healGroup = new THREE.Group();
    this.healGroup.visible = false;
    this.healRingMat = new THREE.MeshBasicMaterial({
      color: 0x2dd4bf,
      transparent: true,
      opacity: 0.0,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.healRing = new THREE.Mesh(new THREE.TorusGeometry(0.24, 0.011, 10, 36), this.healRingMat);
    this.healRing.rotation.x = Math.PI / 2;
    this.healRing.renderOrder = 15;
    this.healGroup.add(this.healRing);

    this.healAuraMat = new THREE.MeshBasicMaterial({
      color: 0x5eead4,
      transparent: true,
      opacity: 0.0,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.healAura = new THREE.Mesh(
      new THREE.CylinderGeometry(0.22, 0.22, 0.14, 28, 1, true),
      this.healAuraMat
    );
    this.healAura.renderOrder = 14;
    this.healGroup.add(this.healAura);
    this.group.add(this.healGroup);

    // 4. Local blade slash trail ribbon (pre-allocated triangle strip)
    this.bladeTrail = new BladeTrailBuffer(MAX_BLADE_POINTS);
    const maxRibbonVerts = MAX_BLADE_POINTS * 2;
    this._bladePos = new Float32Array(maxRibbonVerts * 3);
    this._bladeCol = new Float32Array(maxRibbonVerts * 3);
    const bladeIndices = [];
    for (let i = 0; i < MAX_BLADE_POINTS - 1; i++) {
      const v0 = i * 2;
      const v1 = v0 + 1;
      const v2 = v0 + 2;
      const v3 = v0 + 3;
      bladeIndices.push(v0, v1, v2, v1, v3, v2);
    }
    this.bladeGeo = new THREE.BufferGeometry();
    const bpAttr = new THREE.BufferAttribute(this._bladePos, 3);
    bpAttr.setUsage(THREE.DynamicDrawUsage);
    const bcAttr = new THREE.BufferAttribute(this._bladeCol, 3);
    bcAttr.setUsage(THREE.DynamicDrawUsage);
    this.bladeGeo.setAttribute("position", bpAttr);
    this.bladeGeo.setAttribute("color", bcAttr);
    this.bladeGeo.setIndex(bladeIndices);
    this.bladeGeo.setDrawRange(0, 0);
    this.bladeGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);
    this.bladeMat = new THREE.MeshBasicMaterial({
      vertexColors: true,
      transparent: true,
      opacity: 0.88,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.bladeMesh = new THREE.Mesh(this.bladeGeo, this.bladeMat);
    this.bladeMesh.frustumCulled = false;
    this.bladeMesh.renderOrder = 16;
    this.group.add(this.bladeMesh);

    // 5. World-state cues: gravity flip wall chevrons & zero-g floating motes
    this.worldTime = 0;
    this.gravityFlipGroup = this._createGravityFlipCues();
    this.gravityFlipGroup.visible = false;
    this.group.add(this.gravityFlipGroup);

    this.zeroGMotesCount = 24;
    this.zeroGMotes = this._createZeroGMotes();
    this.zeroGMotes.visible = false;
    this.group.add(this.zeroGMotes);
  }

  _createGravityFlipCues() {
    const g = new THREE.Group();
    const chevMat = new THREE.MeshBasicMaterial({
      color: 0x8b5cf6,
      transparent: true,
      opacity: 0.42,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    // Upward chevron shape
    const shape = new THREE.Shape();
    shape.moveTo(-0.07, -0.02);
    shape.lineTo(0, 0.045);
    shape.lineTo(0.07, -0.02);
    shape.lineTo(0.052, -0.036);
    shape.lineTo(0, 0.015);
    shape.lineTo(-0.052, -0.036);
    shape.closePath();
    const geo = new THREE.ShapeGeometry(shape);

    const cols = [-0.85, 0.0, 0.85];
    const rows = [0.28, 0.68, 1.08];
    const meshes = [];
    for (const cx of cols) {
      for (const cy of rows) {
        const m = new THREE.Mesh(geo, chevMat);
        m.position.set(cx, cy, -0.785);
        m.userData.baseY = cy;
        g.add(m);
        meshes.push(m);
      }
    }
    g.userData = { meshes, mat: chevMat };
    return g;
  }

  _createZeroGMotes() {
    const geo = new THREE.OctahedronGeometry(0.011, 0);
    const mat = new THREE.MeshBasicMaterial({
      color: 0x0ea5e9,
      transparent: true,
      opacity: 0.45,
      depthWrite: false,
    });
    const inst = new THREE.InstancedMesh(geo, mat, this.zeroGMotesCount);
    inst.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    inst.frustumCulled = false;
    const seeds = [];
    for (let i = 0; i < this.zeroGMotesCount; i++) {
      const f1 = ((i * 73) % 97) / 97;
      const f2 = ((i * 41) % 89) / 89;
      const f3 = ((i * 29) % 83) / 83;
      seeds.push({
        x: -1.02 + f1 * 2.04,
        y: 0.14 + f2 * 1.18,
        z: -0.62 + f3 * 1.12,
        phase: i * 1.13,
        speed: 0.45 + (i % 5) * 0.16,
      });
    }
    inst.userData = { seeds };
    return inst;
  }

  /**
   * Handle protocol events that drive VFX (tear, sliver, heal, tool, prop_spawn, prop_remove).
   * @param {any} ev
   * @param {{ skinHex: number, interiorHex: number, bodyCenter: number[], propColorHex?: number }} ctx
   */
  handleEvent(ev, ctx) {
    if (!ev) return;
    const pos = ev.pos || ctx.bodyCenter || [0, 0.25, 0];
    const vec = ev.vec || [0, 1, 0];

    if (ev.type === EVENT_TYPE.TEAR) {
      this.particles.spawnTearBurst(pos, vec, ev.magnitude, ctx.skinHex, ctx.interiorHex);
      this.shockwaves.spawn(pos, vec, 0.14, 0.28, ctx.interiorHex, false);
    } else if (ev.type === EVENT_TYPE.SLIVER) {
      this.particles.spawnSliverPuff(pos, vec, ev.magnitude, ctx.skinHex, ctx.interiorHex);
      this.shockwaves.spawn(pos, [0, 1, 0], 0.11, 0.26, ctx.skinHex, false);
    } else if (ev.type === EVENT_TYPE.HEAL) {
      const center = ctx.bodyCenter || [0, 0.21, 0];
      this.healState.triggerHeal(center);
      this.particles.spawnHealSwirl(center, 0x2dd4bf);
    } else if (ev.type === EVENT_TYPE.PROP_SPAWN) {
      const col = ctx.propColorHex ?? 0xf59e0b;
      this.particles.spawnPropEffect(pos, col, false);
      this.shockwaves.spawn(pos, [0, 1, 0], 0.15, 0.28, col, false);
    } else if (ev.type === EVENT_TYPE.PROP_REMOVE) {
      const col = ctx.propColorHex ?? 0x94a3b8;
      this.particles.spawnPropEffect(pos, col, true);
      this.shockwaves.spawn(pos, [0, 1, 0], 0.16, 0.28, col, false);
    } else if (ev.type === EVENT_TYPE.TOOL) {
      const toolId = ev.a;
      this.particles.spawnToolBurst(toolId, pos, vec, ev.magnitude);
      if (toolId === 16) {
        // Shockwave: bold expanding ring + translucent pressure dome
        const radius = 0.36 + 0.26 * Math.min(1.2, Math.max(0.2, ev.magnitude || 0.8));
        this.shockwaves.spawn(pos, [0, 1, 0], radius, 0.48, 0x38bdf8, true);
        this.shockwaves.spawn(pos, vec, radius * 0.82, 0.4, 0xfbbf24, false);
      } else if (toolId === 1) {
        this.shockwaves.spawn(pos, vec, 0.13, 0.22, 0xf59e0b, false);
      } else if (toolId === 2) {
        this.shockwaves.spawn(pos, vec, 0.09, 0.22, 0xe11d48, false);
      } else if (toolId === 14) {
        this.shockwaves.spawn(pos, vec, 0.24, 0.32, 0x84cc16, false);
      } else if (toolId === 15) {
        this.shockwaves.spawn(pos, vec, 0.14, 0.22, 0xef4444, false);
      }
    }
  }

  /**
   * Local immediate shockwave trigger when clicking with shockwave tool (zero latency).
   * @param {number[]} worldPos
   */
  triggerLocalShockwave(worldPos) {
    if (!worldPos) return;
    this.shockwaves.spawn(worldPos, [0, 1, 0], 0.42, 0.44, 0x38bdf8, true);
  }

  /**
   * Set STATUS busy transition state (§1.6).
   * @param {boolean} busy
   */
  setBusy(busy) {
    this.healState.setBusy(busy);
  }

  /**
   * Step and update all VFX GPU meshes. Zero per-frame heap allocations.
   * @param {number} dt
   * @param {number[]} gravity
   * @param {number[]} roomMin
   * @param {number[]} roomMax
   * @param {number[]} bodyCenter
   * @param {THREE.Camera} camera
   * @param {THREE.MeshPhysicalMaterial} skinMaterial
   */
  update(dt, gravity, roomMin, roomMax, bodyCenter, camera, skinMaterial) {
    const safeDt = Math.min(0.05, Math.max(0.001, dt));
    this.worldTime += safeDt;

    // 1. Particles
    this.particles.step(safeDt, gravity, roomMin, roomMax);
    const p = this.particles;
    let written = 0;
    if (p.activeCount > 0) {
      for (let i = 0; i < p.capacity; i++) {
        if (!p.active[i]) continue;
        const o3 = i * 3;
        const s = p.curSize[i];
        _pos.set(p.pos[o3], p.pos[o3 + 1], p.pos[o3 + 2]);
        _scale.set(s, s, s);
        _quat.identity();
        _mat4.compose(_pos, _quat, _scale);
        this.particleMesh.setMatrixAt(written, _mat4);
        _col.setRGB(p.color[o3], p.color[o3 + 1], p.color[o3 + 2]);
        this.particleMesh.setColorAt(written, _col);
        written++;
      }
      this.particleMesh.count = written;
      this.particleMesh.instanceMatrix.needsUpdate = true;
      if (this.particleMesh.instanceColor) {
        this.particleMesh.instanceColor.needsUpdate = true;
      }
    } else {
      this.particleMesh.count = 0;
    }

    // 2. Shockwaves
    this.shockwaves.step(safeDt);
    for (let i = 0; i < MAX_SHOCKWAVES; i++) {
      const s = this.shockwaves.slots[i];
      const m = this.shockwaveMeshes[i];
      if (!s.active) {
        m.group.visible = false;
        continue;
      }
      m.group.visible = true;
      const t = Math.min(1, s.age / s.duration);
      const easeOut = 1 - Math.pow(1 - t, 3);
      const rad = 0.02 + easeOut * s.maxRadius;
      const alpha = Math.pow(1 - t, 1.5);

      m.group.position.set(s.pos[0], s.pos[1], s.pos[2]);
      _dir.set(s.normal[0], s.normal[1], s.normal[2]).normalize();
      _quat.setFromUnitVectors(_zAxis, _dir);
      m.ring.quaternion.copy(_quat);
      m.ring.scale.setScalar(rad);
      m.ringMat.color.setHex(s.color);
      m.ringMat.opacity = alpha * 0.85;

      if (s.withDome) {
        m.dome.visible = true;
        m.dome.scale.setScalar(rad * 0.92);
        m.domeMat.color.setHex(s.color);
        m.domeMat.opacity = alpha * 0.24;
      } else {
        m.dome.visible = false;
      }
    }

    // 3. Heal & Busy transition
    const hs = this.healState.step(safeDt);
    if (hs.visible) {
      this.healGroup.visible = true;
      const cx = bodyCenter ? bodyCenter[0] : this.healState.healCenter[0];
      const cz = bodyCenter ? bodyCenter[2] : this.healState.healCenter[2];
      this.healGroup.position.set(cx, hs.sweepY, cz);
      const pulseScale = 0.88 + 0.24 * Math.sin(hs.healProgress * Math.PI);
      this.healRing.scale.setScalar(hs.healActive ? pulseScale : 1.0);
      this.healRingMat.color.setHex(hs.busyGlow > 0.1 && !this.healState.healActive ? 0x60a5fa : 0x2dd4bf);
      this.healRingMat.opacity = hs.ringOpacity;
      this.healAuraMat.color.setHex(hs.busyGlow > 0.1 && !this.healState.healActive ? 0x93c5fd : 0x5eead4);
      this.healAuraMat.opacity = hs.ringOpacity * 0.28;
    } else {
      this.healGroup.visible = false;
    }
    if (skinMaterial && skinMaterial.emissive) {
      if (hs.emissivePulse > 0.005) {
        skinMaterial.emissive.setHex(this.healState.healActive ? 0x2dd4bf : 0x60a5fa);
        skinMaterial.emissiveIntensity = hs.emissivePulse;
      } else if (skinMaterial.emissiveIntensity !== 0) {
        skinMaterial.emissiveIntensity = 0;
      }
    }

    // 4. Local blade slash trail ribbon
    const bCount = this.bladeTrail.step(safeDt);
    if (bCount >= 2) {
      const pts = this.bladeTrail.pts;
      const ages = this.bladeTrail.ages;
      const maxAge = this.bladeTrail.maxAge;
      _camDir.set(0, 0, -1).applyQuaternion(camera.quaternion);

      for (let i = 0; i < bCount; i++) {
        const o = i * 3;
        const px = pts[o];
        const py = pts[o + 1];
        const pz = pts[o + 2];
        const nextIdx = Math.min(bCount - 1, i + 1) * 3;
        const prevIdx = Math.max(0, i - 1) * 3;
        _dir.set(pts[nextIdx] - pts[prevIdx], pts[nextIdx + 1] - pts[prevIdx + 1], pts[nextIdx + 2] - pts[prevIdx + 2]);
        if (_dir.lengthSq() < 1e-8) _dir.set(1, 0, 0);
        else _dir.normalize();
        _side.crossVectors(_dir, _camDir);
        if (_side.lengthSq() < 1e-8) _side.set(0, 1, 0);
        else _side.normalize();

        const lifeFrac = Math.max(0, 1 - ages[i] / maxAge);
        const taper = Math.sin((i / Math.max(1, bCount - 1)) * Math.PI);
        const halfW = 0.018 * lifeFrac * (0.25 + 0.75 * taper);

        const v0 = i * 6;
        this._bladePos[v0] = px + _side.x * halfW;
        this._bladePos[v0 + 1] = py + _side.y * halfW;
        this._bladePos[v0 + 2] = pz + _side.z * halfW;
        this._bladePos[v0 + 3] = px - _side.x * halfW;
        this._bladePos[v0 + 4] = py - _side.y * halfW;
        this._bladePos[v0 + 5] = pz - _side.z * halfW;

        // Bright white-crimson slash core fading to red
        const r = 1.0;
        const g = 0.25 + 0.72 * lifeFrac;
        const b = 0.25 + 0.72 * lifeFrac * lifeFrac;
        this._bladeCol[v0] = r;
        this._bladeCol[v0 + 1] = g;
        this._bladeCol[v0 + 2] = b;
        this._bladeCol[v0 + 3] = 0.95;
        this._bladeCol[v0 + 4] = 0.15 * lifeFrac;
        this._bladeCol[v0 + 5] = 0.2 * lifeFrac;
      }
      this.bladeGeo.attributes.position.needsUpdate = true;
      this.bladeGeo.attributes.color.needsUpdate = true;
      this.bladeGeo.setDrawRange(0, (bCount - 1) * 6);
    } else {
      this.bladeGeo.setDrawRange(0, 0);
    }

    // 5. Ambient world-state cues (gravity flip & zero-g)
    const gy = gravity ? gravity[1] : -9.81;
    const gMag = gravity ? Math.hypot(gravity[0], gravity[1], gravity[2]) : 9.81;
    const isFlipped = gy > 1.5;
    const isZeroG = gMag < 1.5;

    this.gravityFlipGroup.visible = isFlipped;
    if (isFlipped) {
      const { meshes, mat } = this.gravityFlipGroup.userData;
      const shift = (this.worldTime * 0.24) % 0.4;
      mat.opacity = 0.32 + 0.14 * Math.sin(this.worldTime * 3.2);
      for (let i = 0; i < meshes.length; i++) {
        const m = meshes[i];
        let y = m.userData.baseY + shift;
        if (y > 1.38) y -= 1.2;
        m.position.y = y;
      }
    }

    this.zeroGMotes.visible = isZeroG;
    if (isZeroG) {
      const seeds = this.zeroGMotes.userData.seeds;
      for (let i = 0; i < seeds.length; i++) {
        const s = seeds[i];
        const t = this.worldTime * s.speed + s.phase;
        _pos.set(
          s.x + Math.sin(t * 0.7) * 0.06,
          s.y + Math.cos(t * 0.9) * 0.08,
          s.z + Math.sin(t * 0.5 + 1.0) * 0.05
        );
        _quat.setFromAxisAngle(_up, t);
        const sc = 0.75 + 0.35 * Math.sin(t * 1.4);
        _scale.setScalar(sc);
        _mat4.compose(_pos, _quat, _scale);
        this.zeroGMotes.setMatrixAt(i, _mat4);
      }
      this.zeroGMotes.instanceMatrix.needsUpdate = true;
    }
  }

  getStats() {
    return {
      activeParticles: this.particles.activeCount,
      totalSpawnedParticles: this.particles.totalSpawned,
      healActive: this.healState.healActive,
      busyActive: this.healState.busyActive,
      bladeTrailPoints: this.bladeTrail.count,
      activeShockwaves: this.shockwaves.slots.filter((s) => s.active).length,
      gravityFlipCuesVisible: this.gravityFlipGroup.visible,
      zeroGMotesVisible: this.zeroGMotes.visible,
    };
  }
}
