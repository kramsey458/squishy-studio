/**
 * Pooled, zero-allocation Three.js VFX system for Squishy Studio (M2/M3):
 * - Tear bursts & sliver puffs (single InstancedMesh particle pool)
 * - Shockwave rings & domes (shockwave tool, poke ripple, pin lock, sticky splat)
 * - Heal reassembly sweep & STATUS busy shimmer
 * - Local blade slash trail ribbon
 * - Ambient world-state room cues (flipped gravity chevrons, zero-g floating motes)
 */

import * as THREE from "../vendor/three/three.module.min.js";
import {
  DECAL_KIND,
  ImpactDecalPool,
  ImpactStarPool,
  MAX_IMPACT_DECALS,
  MAX_IMPACT_STARS,
  MAX_MOTION_TRAIL_POINTS,
  MotionTrailBuffer,
  classifyImpactStrength,
  computeContactShadowParams,
} from "./feel_logic.js";
import { EVENT_TYPE } from "./protocol.js";
import {
  BladeTrailBuffer,
  HealTransitionState,
  MAX_BLADE_POINTS,
  MAX_PARTICLES,
  MAX_SHOCKWAVES,
  PARTICLE_KIND,
  ParticlePool,
  ShockwavePool,
} from "./vfx_logic.js";

const MAX_CONTACT_SHADOWS = 16;
const MAX_DIZZY_STARS = 6;

const _mat4 = new THREE.Matrix4();
const _pos = new THREE.Vector3();
const _scale = new THREE.Vector3();
const _quat = new THREE.Quaternion();
const _spinQuat = new THREE.Quaternion();
const _up = new THREE.Vector3(0, 1, 0);
const _zAxis = new THREE.Vector3(0, 0, 1);
const _dir = new THREE.Vector3();
const _side = new THREE.Vector3();
const _camDir = new THREE.Vector3();
const _col = new THREE.Color();
const _shadowOut = { visible: false, y: 0.002, radius: 0.14, opacity: 0, flipped: false };

/**
 * Procedural soft radial contact-shadow texture (dark grounded core, feathered penumbra).
 */
function createContactShadowTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  const grad = ctx.createRadialGradient(64, 64, 6, 64, 64, 62);
  grad.addColorStop(0.0, "rgba(15, 23, 42, 0.92)");
  grad.addColorStop(0.45, "rgba(15, 23, 42, 0.56)");
  grad.addColorStop(0.78, "rgba(15, 23, 42, 0.16)");
  grad.addColorStop(1.0, "rgba(15, 23, 42, 0.0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Procedural radial impact splat / contact ring texture (soft ring + organic droplets).
 */
function createImpactDecalTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 128, 128);

  // Soft central contact impression
  const core = ctx.createRadialGradient(64, 64, 4, 64, 64, 42);
  core.addColorStop(0.0, "rgba(255, 255, 255, 0.52)");
  core.addColorStop(0.58, "rgba(255, 255, 255, 0.24)");
  core.addColorStop(0.84, "rgba(255, 255, 255, 0.55)");
  core.addColorStop(1.0, "rgba(255, 255, 255, 0.0)");
  ctx.fillStyle = core;
  ctx.beginPath();
  ctx.arc(64, 64, 44, 0, Math.PI * 2);
  ctx.fill();

  // Organic outer micro-splat dots around contact rim
  for (let i = 0; i < 12; i++) {
    const ang = (i / 12) * Math.PI * 2 + (i % 3) * 0.17;
    const dist = 42 + (i % 4) * 3.8;
    const r = 3.2 + (i % 3) * 1.9;
    ctx.fillStyle = "rgba(255, 255, 255, 0.62)";
    ctx.beginPath();
    ctx.arc(64 + Math.cos(ang) * dist, 64 + Math.sin(ang) * dist, r, 0, Math.PI * 2);
    ctx.fill();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Procedural hollow-center radial kinetic impact burst texture:
 * transparent center so Boop's squashed silhouette is NEVER washed out, with crisp
 * outward radial speed spikes framing the contact perimeter on the floor/wall.
 */
function createImpactStarTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 128, 128);

  // Subtle luminous ring at contact perimeter (hollow center r < 22 px stays clear)
  const ring = ctx.createRadialGradient(64, 64, 18, 64, 64, 42);
  ring.addColorStop(0.0, "rgba(255, 255, 255, 0.0)");
  ring.addColorStop(0.35, "rgba(255, 250, 238, 0.52)");
  ring.addColorStop(0.68, "rgba(255, 245, 224, 0.25)");
  ring.addColorStop(1.0, "rgba(255, 255, 255, 0.0)");
  ctx.fillStyle = ring;
  ctx.beginPath();
  ctx.arc(64, 64, 44, 0, Math.PI * 2);
  ctx.fill();

  // Crisp outward-radiating kinetic spikes starting OUTSIDE the hollow center
  const spikes = 12;
  ctx.fillStyle = "rgba(255, 252, 244, 0.92)";
  for (let i = 0; i < spikes; i++) {
    const ang = (i / spikes) * Math.PI * 2;
    const innerR = i % 2 === 0 ? 22 : 26;
    const outerR = i % 2 === 0 ? 61 : 47;
    const halfW = i % 2 === 0 ? 4.4 : 2.8;
    ctx.save();
    ctx.translate(64, 64);
    ctx.rotate(ang);
    ctx.beginPath();
    ctx.moveTo(innerR, -halfW);
    ctx.lineTo(outerR, 0);
    ctx.lineTo(innerR, halfW);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Create a lightweight MeshBasicMaterial with per-instance opacity (`aAlpha` attribute)
 * so all pooled decals or shadows render in 1 single draw call.
 */
function createInstancedAlphaMaterial(mapTex, cacheKey, colorHex = 0xffffff) {
  const mat = new THREE.MeshBasicMaterial({
    color: colorHex,
    map: mapTex,
    transparent: true,
    opacity: 1.0,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  mat.customProgramCacheKey = () => cacheKey;
  mat.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
attribute float aAlpha;
varying float vAlpha;`
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
vAlpha = aAlpha;`
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
varying float vAlpha;`
      )
      .replace(
        "#include <map_fragment>",
        `#include <map_fragment>
diffuseColor.a *= vAlpha;`
      );
  };
  return mat;
}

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

    // 6. Pooled short-lived impact splat/dent decals (1 InstancedMesh draw call)
    this.decals = new ImpactDecalPool(MAX_IMPACT_DECALS);
    this._decalAlphas = new Float32Array(MAX_IMPACT_DECALS);
    const decalGeo = new THREE.PlaneGeometry(2.0, 2.0);
    const decalAlphaAttr = new THREE.InstancedBufferAttribute(this._decalAlphas, 1);
    decalAlphaAttr.setUsage(THREE.DynamicDrawUsage);
    decalGeo.setAttribute("aAlpha", decalAlphaAttr);
    const decalMat = createInstancedAlphaMaterial(
      createImpactDecalTexture(),
      "squishy_impact_decal_v1",
      0xffffff
    );
    this.decalMesh = new THREE.InstancedMesh(decalGeo, decalMat, MAX_IMPACT_DECALS);
    this.decalMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.decalMesh.frustumCulled = false;
    this.decalMesh.renderOrder = 6;
    this.decalMesh.count = 0;
    for (let i = 0; i < MAX_IMPACT_DECALS; i++) {
      _mat4.makeScale(0, 0, 0);
      this.decalMesh.setMatrixAt(i, _mat4);
      this.decalMesh.setColorAt(i, _col.setHex(0xffffff));
    }
    this.decalMesh.instanceMatrix.needsUpdate = true;
    if (this.decalMesh.instanceColor) {
      this.decalMesh.instanceColor.setUsage(THREE.DynamicDrawUsage);
      this.decalMesh.instanceColor.needsUpdate = true;
    }
    this.group.add(this.decalMesh);

    // 7. Pooled dynamic grounding contact shadows for bodies + props (1 InstancedMesh draw call)
    this._shadowAlphas = new Float32Array(MAX_CONTACT_SHADOWS);
    const shadowGeo = new THREE.PlaneGeometry(2.0, 2.0);
    const shadowAlphaAttr = new THREE.InstancedBufferAttribute(this._shadowAlphas, 1);
    shadowAlphaAttr.setUsage(THREE.DynamicDrawUsage);
    shadowGeo.setAttribute("aAlpha", shadowAlphaAttr);
    const shadowMat = createInstancedAlphaMaterial(
      createContactShadowTexture(),
      "squishy_contact_shadow_v1",
      0xffffff
    );
    this.contactShadowMesh = new THREE.InstancedMesh(shadowGeo, shadowMat, MAX_CONTACT_SHADOWS);
    this.contactShadowMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.contactShadowMesh.frustumCulled = false;
    this.contactShadowMesh.renderOrder = 4;
    this.contactShadowMesh.count = 0;
    for (let i = 0; i < MAX_CONTACT_SHADOWS; i++) {
      _mat4.makeScale(0, 0, 0);
      this.contactShadowMesh.setMatrixAt(i, _mat4);
    }
    this.contactShadowMesh.instanceMatrix.needsUpdate = true;
    this.group.add(this.contactShadowMesh);
    this._contactShadowsActive = 0;

    // 8. Pooled fast-throw motion wake ribbon (0 draw range at rest, 1 draw call when flying fast)
    this.motionTrail = new MotionTrailBuffer(MAX_MOTION_TRAIL_POINTS);
    const maxTrailVerts = MAX_MOTION_TRAIL_POINTS * 2;
    this._trailPos = new Float32Array(maxTrailVerts * 3);
    this._trailCol = new Float32Array(maxTrailVerts * 3);
    const trailIndices = [];
    for (let i = 0; i < MAX_MOTION_TRAIL_POINTS - 1; i++) {
      const v0 = i * 2;
      trailIndices.push(v0, v0 + 1, v0 + 2, v0 + 1, v0 + 3, v0 + 2);
    }
    this.motionTrailGeo = new THREE.BufferGeometry();
    const tpAttr = new THREE.BufferAttribute(this._trailPos, 3);
    tpAttr.setUsage(THREE.DynamicDrawUsage);
    const tcAttr = new THREE.BufferAttribute(this._trailCol, 3);
    tcAttr.setUsage(THREE.DynamicDrawUsage);
    this.motionTrailGeo.setAttribute("position", tpAttr);
    this.motionTrailGeo.setAttribute("color", tcAttr);
    this.motionTrailGeo.setIndex(trailIndices);
    this.motionTrailGeo.setDrawRange(0, 0);
    this.motionTrailGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);
    this.motionTrailMat = new THREE.MeshBasicMaterial({
      vertexColors: true,
      transparent: true,
      opacity: 0.62,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    this.motionTrailMesh = new THREE.Mesh(this.motionTrailGeo, this.motionTrailMat);
    this.motionTrailMesh.frustumCulled = false;
    this.motionTrailMesh.renderOrder = 11;
    this.group.add(this.motionTrailMesh);
    this._streakAccum = 0;

    // 9. Crisp 80 ms impact starburst flash pool (1 InstancedMesh draw call, 0 at rest)
    this.stars = new ImpactStarPool(MAX_IMPACT_STARS);
    this._starAlphas = new Float32Array(MAX_IMPACT_STARS);
    const starGeo = new THREE.PlaneGeometry(2.0, 2.0);
    const starAlphaAttr = new THREE.InstancedBufferAttribute(this._starAlphas, 1);
    starAlphaAttr.setUsage(THREE.DynamicDrawUsage);
    starGeo.setAttribute("aAlpha", starAlphaAttr);
    const starMat = createInstancedAlphaMaterial(
      createImpactStarTexture(),
      "squishy_impact_star_v2",
      0xffffff
    );
    // NormalBlending + depthTest keeps Boop's squashed silhouette cleanly ON TOP of floor/wall bursts
    starMat.blending = THREE.NormalBlending;
    starMat.depthTest = true;
    starMat.depthWrite = false;
    this.starMesh = new THREE.InstancedMesh(starGeo, starMat, MAX_IMPACT_STARS);
    this.starMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.starMesh.frustumCulled = false;
    this.starMesh.renderOrder = 7;
    this.starMesh.count = 0;
    for (let i = 0; i < MAX_IMPACT_STARS; i++) {
      _mat4.makeScale(0, 0, 0);
      this.starMesh.setMatrixAt(i, _mat4);
      this.starMesh.setColorAt(i, _col.setHex(0xffffff));
    }
    this.starMesh.instanceMatrix.needsUpdate = true;
    if (this.starMesh.instanceColor) {
      this.starMesh.instanceColor.setUsage(THREE.DynamicDrawUsage);
      this.starMesh.instanceColor.needsUpdate = true;
    }
    this.group.add(this.starMesh);

    // 10. Orbiting dizzy recovery stars above Boop's head (1 InstancedMesh, hidden unless dazed)
    const dStarShape = new THREE.Shape();
    for (let i = 0; i < 10; i++) {
      const a = (i / 10) * Math.PI * 2 - Math.PI / 2;
      const r = i % 2 === 0 ? 0.017 : 0.0075;
      if (i === 0) dStarShape.moveTo(Math.cos(a) * r, Math.sin(a) * r);
      else dStarShape.lineTo(Math.cos(a) * r, Math.sin(a) * r);
    }
    dStarShape.closePath();
    const dStarGeo = new THREE.ExtrudeGeometry(dStarShape, { depth: 0.004, bevelEnabled: false });
    dStarGeo.center();
    const dStarMat = new THREE.MeshBasicMaterial({ color: 0xfacc15 });
    this.dizzyStarMesh = new THREE.InstancedMesh(dStarGeo, dStarMat, MAX_DIZZY_STARS);
    this.dizzyStarMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    this.dizzyStarMesh.frustumCulled = false;
    this.dizzyStarMesh.renderOrder = 18;
    this.dizzyStarMesh.count = 0;
    for (let i = 0; i < MAX_DIZZY_STARS; i++) {
      _mat4.makeScale(0, 0, 0);
      this.dizzyStarMesh.setMatrixAt(i, _mat4);
    }
    this.dizzyStarMesh.instanceMatrix.needsUpdate = true;
    this.group.add(this.dizzyStarMesh);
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
        m.userData.baseX = cx;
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
        f1,
        f2,
        f3,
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
   * Handle protocol events that drive VFX (impact, prop_impact, tear, sliver, heal, tool, prop_spawn, prop_remove).
   * @param {any} ev
   * @param {{ skinHex: number, interiorHex: number, bodyCenter: number[], propColorHex?: number, presetId?: number, feelIntensity?: number, reducedMotion?: boolean, impactMin?: number }} ctx
   */
  handleEvent(ev, ctx) {
    if (!ev) return;
    const pos = ev.pos || ctx.bodyCenter || [0, 0.25, 0];
    const vec = ev.vec || [0, 1, 0];
    const intensity = ctx.feelIntensity ?? 1.0;
    const presetId = ctx.presetId ?? 1;

    if (ev.type === EVENT_TYPE.IMPACT || ev.type === EVENT_TYPE.PROP_IMPACT) {
      if (intensity <= 0.01) return;
      const isProp = ev.type === EVENT_TYPE.PROP_IMPACT;
      const strength = classifyImpactStrength(ev.magnitude, ev.param, ctx.impactMin ?? 0.02);
      if (strength <= 0.02) return;
      if (!isProp && strength >= 0.32) {
        // Clear approach speed ribbon on solid contact so it never lingers as a spike behind Boop's squashed head
        this.motionTrail.clear();
      }

      // 1. Normal-oriented radial dust skirt + preset-tinted droplet burst
      this.particles.spawnImpactBurst(
        pos,
        vec,
        strength,
        ev.param || 1.5,
        isProp ? (ctx.propColorHex ?? 0xf59e0b) : ctx.skinHex,
        presetId,
        intensity,
        isProp
      );

      // 2. Contact shockwave ring(s) oriented flush with surface normal (no dome haze over Boop!)
      if (strength >= 0.14) {
        const ringRad = (0.10 + strength * 0.28) * Math.min(1.3, intensity);
        const ringDur = 0.20 + strength * 0.18;
        const ringCol = isProp ? 0xf59e0b : strength > 0.60 ? 0xfef3c7 : ctx.skinHex;
        const liftPos = [pos[0] + vec[0] * 0.004, pos[1] + vec[1] * 0.004, pos[2] + vec[2] * 0.004];
        this.shockwaves.spawn(liftPos, vec, ringRad, ringDur, ringCol, false);
        if (!isProp && strength >= 0.60) {
          // Secondary outer tinted elastic floor/wall ripple
          this.shockwaves.spawn(liftPos, vec, ringRad * 1.44, ringDur * 1.45, ctx.skinHex, false);
        }
      }

      // 3. Hollow-center kinetic starburst framing the contact perimeter (flush on floor/wall, compact at prop seam)
      const otherTag = ((ev.b ?? 0) >>> 28) & 0xf;
      if (!ctx.reducedMotion && strength >= 0.28) {
        const isPropSeam = isProp || otherTag === 2;
        const starCol = isPropSeam ? 0xfbbf24 : strength >= 0.68 ? 0xffedd5 : ctx.skinHex;
        this.stars.spawn(pos, vec, strength, starCol, intensity, isPropSeam);
      }

      // 4. Short-lived splat/scuff decal when impacting a room surface (party tag 1)
      if (otherTag === 1 && strength >= 0.15) {
        const decalCol = isProp ? 0x475569 : presetId === 3 ? 0xc29754 : ctx.skinHex;
        const decalKind = isProp ? DECAL_KIND.SCUFF : presetId === 3 ? DECAL_KIND.DENT : DECAL_KIND.SPLAT;
        this.decals.spawn(pos, vec, strength, decalCol, decalKind, intensity);
      }
      return;
    }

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
   * @param {any} [feelCtx] Optional feel context ({ bodyBounds, bodyImpactPulses, props, propRadii, comVel, skinHex, intensity, reducedMotion, discontinuity })
   */
  update(dt, gravity, roomMin, roomMax, bodyCenter, camera, skinMaterial, feelCtx = null) {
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
        const kind = p.kind[i];
        if (
          kind === PARTICLE_KIND.IMPACT_DROP ||
          kind === PARTICLE_KIND.SPEED_STREAK ||
          kind === PARTICLE_KIND.TEAR
        ) {
          const vx = p.vel[o3];
          const vy = p.vel[o3 + 1];
          const vz = p.vel[o3 + 2];
          const vLen = Math.hypot(vx, vy, vz);
          if (vLen > 0.25) {
            _dir.set(vx / vLen, vy / vLen, vz / vLen);
            _quat.setFromUnitVectors(_zAxis, _dir);
            const stretch = kind === PARTICLE_KIND.SPEED_STREAK
              ? Math.min(4.2, 1.4 + vLen * 0.65)
              : Math.min(2.6, 1.0 + vLen * 0.35);
            const slim = 1.0 / Math.sqrt(stretch);
            _scale.set(s * slim, s * slim, s * stretch);
          } else {
            _quat.identity();
            _scale.set(s, s, s);
          }
        } else {
          _quat.identity();
          _scale.set(s, s, s);
        }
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
      // The room can be narrower than the default 2.4 m (the room follows the screen):
      // keep the columns on the back wall, between the side walls.
      const halfW = roomMin && roomMax ? (roomMax[0] - roomMin[0]) * 0.5 : 1.2;
      const midX = roomMin && roomMax ? (roomMax[0] + roomMin[0]) * 0.5 : 0.0;
      const sx = Math.min(1, halfW / 1.2);
      const backZ = roomMin ? roomMin[2] + 0.015 : -0.785;
      for (let i = 0; i < meshes.length; i++) {
        const m = meshes[i];
        m.position.x = midX + m.userData.baseX * sx;
        m.position.z = backZ;
        let y = m.userData.baseY + shift;
        if (y > 1.38) y -= 1.2;
        m.position.y = y;
      }
    }

    this.zeroGMotes.visible = isZeroG;
    if (isZeroG) {
      const seeds = this.zeroGMotes.userData.seeds;
      // Fit motes strictly inside the active room (e.g., 1.3 m upright phone room)
      const minX = (roomMin ? roomMin[0] : -1.2) + 0.1;
      const maxX = (roomMax ? roomMax[0] : 1.2) - 0.1;
      const minY = (roomMin ? roomMin[1] : 0.0) + 0.12;
      const maxY = (roomMax ? roomMax[1] : 1.5) - 0.12;
      const minZ = (roomMin ? roomMin[2] : -0.8) + 0.1;
      const maxZ = (roomMax ? roomMax[2] : 0.8) - 0.1;
      const spanX = Math.max(0.1, maxX - minX);
      const spanY = Math.max(0.1, maxY - minY);
      const spanZ = Math.max(0.1, maxZ - minZ);
      for (let i = 0; i < seeds.length; i++) {
        const s = seeds[i];
        const t = this.worldTime * s.speed + s.phase;
        const bx = minX + s.f1 * spanX + Math.sin(t * 0.7) * 0.05;
        const by = minY + s.f2 * spanY + Math.cos(t * 0.9) * 0.06;
        const bz = minZ + s.f3 * spanZ + Math.sin(t * 0.5 + 1.0) * 0.04;
        _pos.set(
          Math.max(minX, Math.min(maxX, bx)),
          Math.max(minY, Math.min(maxY, by)),
          Math.max(minZ, Math.min(maxZ, bz))
        );
        _quat.setFromAxisAngle(_up, t);
        const sc = 0.75 + 0.35 * Math.sin(t * 1.4);
        _scale.setScalar(sc);
        _mat4.compose(_pos, _quat, _scale);
        this.zeroGMotes.setMatrixAt(i, _mat4);
      }
      this.zeroGMotes.instanceMatrix.needsUpdate = true;
    }

    // 6. Pooled short-lived impact splat/dent decals (1 InstancedMesh draw call)
    this.decals.step(safeDt);
    let dWritten = 0;
    if (this.decals.activeCount > 0) {
      const dec = this.decals;
      for (let i = 0; i < dec.capacity; i++) {
        if (!dec.active[i]) continue;
        const o3 = i * 3;
        _pos.set(dec.pos[o3], dec.pos[o3 + 1], dec.pos[o3 + 2]);
        _dir.set(dec.normal[o3], dec.normal[o3 + 1], dec.normal[o3 + 2]).normalize();
        _quat.setFromUnitVectors(_zAxis, _dir);
        _spinQuat.setFromAxisAngle(_zAxis, dec.spin[i]);
        _quat.multiply(_spinQuat);
        const r = dec.radius[i];
        _scale.set(r, r, 1);
        _mat4.compose(_pos, _quat, _scale);
        this.decalMesh.setMatrixAt(dWritten, _mat4);
        _col.setRGB(dec.color[o3], dec.color[o3 + 1], dec.color[o3 + 2]);
        this.decalMesh.setColorAt(dWritten, _col);
        this._decalAlphas[dWritten] = dec.curAlpha[i];
        dWritten++;
      }
      this.decalMesh.count = dWritten;
      this.decalMesh.instanceMatrix.needsUpdate = true;
      if (this.decalMesh.instanceColor) this.decalMesh.instanceColor.needsUpdate = true;
      this.decalMesh.geometry.attributes.aAlpha.needsUpdate = true;
    } else {
      this.decalMesh.count = 0;
    }

    // 7. Pooled grounding contact shadows for bodies + props (1 InstancedMesh draw call)
    let sWritten = 0;
    if (feelCtx && (feelCtx.intensity ?? 1.0) > 0.01) {
      const minYRoom = roomMin ? roomMin[1] : 0.0;
      const maxYRoom = roomMax ? roomMax[1] : 1.5;
      const fInt = feelCtx.intensity ?? 1.0;

      // Soft bodies
      const bBounds = feelCtx.bodyBounds;
      const bPulses = feelCtx.bodyImpactPulses;
      if (bBounds) {
        for (let b = 0; b < bBounds.length && sWritten < MAX_CONTACT_SHADOWS; b++) {
          const bb = bBounds[b];
          if (!bb || bb.count === 0) continue;
          const pulse = bPulses ? bPulses[b] || 0 : 0;
          const sh = computeContactShadowParams(
            bb.minY,
            bb.maxY,
            bb.radiusXZ,
            minYRoom,
            maxYRoom,
            gy,
            gMag,
            pulse,
            fInt,
            _shadowOut
          );
          if (!sh.visible) continue;
          _pos.set(bb.comX, sh.y, bb.comZ);
          _dir.set(0, sh.flipped ? -1 : 1, 0);
          _quat.setFromUnitVectors(_zAxis, _dir);
          _scale.set(sh.radius, sh.radius, 1);
          _mat4.compose(_pos, _quat, _scale);
          this.contactShadowMesh.setMatrixAt(sWritten, _mat4);
          this._shadowAlphas[sWritten] = sh.opacity;
          sWritten++;
        }
      }

      // Props
      const props = feelCtx.props;
      const propRadii = feelCtx.propRadii;
      if (props) {
        for (let i = 0; i < props.length && sWritten < MAX_CONTACT_SHADOWS; i++) {
          const pr = props[i];
          const pRad = propRadii ? propRadii.get(pr.prop) ?? 0.08 : 0.08;
          const sh = computeContactShadowParams(
            pr.pos[1] - pRad,
            pr.pos[1] + pRad,
            pRad * 0.95,
            minYRoom,
            maxYRoom,
            gy,
            gMag,
            0,
            fInt * 0.82,
            _shadowOut
          );
          if (!sh.visible) continue;
          _pos.set(pr.pos[0], sh.y, pr.pos[2]);
          _dir.set(0, sh.flipped ? -1 : 1, 0);
          _quat.setFromUnitVectors(_zAxis, _dir);
          _scale.set(sh.radius, sh.radius, 1);
          _mat4.compose(_pos, _quat, _scale);
          this.contactShadowMesh.setMatrixAt(sWritten, _mat4);
          this._shadowAlphas[sWritten] = sh.opacity;
          sWritten++;
        }
      }
    }
    this._contactShadowsActive = sWritten;
    this.contactShadowMesh.count = sWritten;
    if (sWritten > 0) {
      this.contactShadowMesh.instanceMatrix.needsUpdate = true;
      this.contactShadowMesh.geometry.attributes.aAlpha.needsUpdate = true;
    }

    // 8. Fast-throw motion wake ribbon & speed streaks
    const fInt = feelCtx ? (feelCtx.intensity ?? 1.0) : 1.0;
    const reduced = Boolean(feelCtx && feelCtx.reducedMotion);
    if (feelCtx && (feelCtx.discontinuity || fInt <= 0.01 || reduced)) {
      this.motionTrail.clear();
    } else if (feelCtx && feelCtx.comPos && feelCtx.comVel) {
      const vx = feelCtx.comVel[0];
      const vy = feelCtx.comVel[1];
      const vz = feelCtx.comVel[2];
      const spd = Math.hypot(vx, vy, vz);
      if (spd > 2.0) {
        this.motionTrail.pushPoint(feelCtx.comPos[0], feelCtx.comPos[1], feelCtx.comPos[2], spd);
        this._streakAccum += safeDt * spd;
        if (spd > 3.2 && this._streakAccum > 0.09) {
          this._streakAccum = 0;
          this.particles.spawnSpeedStreak(feelCtx.comPos, feelCtx.comVel, feelCtx.skinHex ?? 0xff7f5c);
          if (spd > 5.5) {
            this.particles.spawnSpeedStreak(feelCtx.comPos, feelCtx.comVel, feelCtx.skinHex ?? 0xff7f5c);
          }
        }
      }
    }

    const tCount = this.motionTrail.step(safeDt);
    if (tCount >= 2 && fInt > 0.01 && !reduced) {
      const pts = this.motionTrail.pts;
      const ages = this.motionTrail.ages;
      const speeds = this.motionTrail.speeds;
      const maxAge = this.motionTrail.maxAge;
      _camDir.set(0, 0, -1).applyQuaternion(camera.quaternion);
      _col.setHex(feelCtx?.skinHex ?? 0xff7f5c);

      for (let i = 0; i < tCount; i++) {
        const o = i * 3;
        const px = pts[o];
        const py = pts[o + 1];
        const pz = pts[o + 2];
        const nextIdx = Math.min(tCount - 1, i + 1) * 3;
        const prevIdx = Math.max(0, i - 1) * 3;
        _dir.set(
          pts[nextIdx] - pts[prevIdx],
          pts[nextIdx + 1] - pts[prevIdx + 1],
          pts[nextIdx + 2] - pts[prevIdx + 2]
        );
        if (_dir.lengthSq() < 1e-8) _dir.set(1, 0, 0);
        else _dir.normalize();
        _side.crossVectors(_dir, _camDir);
        if (_side.lengthSq() < 1e-8) _side.set(0, 1, 0);
        else _side.normalize();

        const lifeFrac = Math.max(0, 1 - ages[i] / maxAge);
        const spdFrac = Math.min(1, Math.max(0, (speeds[i] - 2.0) / 5.5));
        const taper = Math.sin((i / Math.max(1, tCount - 1)) * Math.PI);
        const halfW = (0.022 + 0.072 * spdFrac) * lifeFrac * (0.28 + 0.72 * taper) * Math.min(1.25, fInt);

        const v0 = i * 6;
        this._trailPos[v0] = px + _side.x * halfW;
        this._trailPos[v0 + 1] = py + _side.y * halfW;
        this._trailPos[v0 + 2] = pz + _side.z * halfW;
        this._trailPos[v0 + 3] = px - _side.x * halfW;
        this._trailPos[v0 + 4] = py - _side.y * halfW;
        this._trailPos[v0 + 5] = pz - _side.z * halfW;

        const whiten = 0.55 + 0.45 * lifeFrac;
        const cr = _col.r * (1 - whiten) + whiten;
        const cg = _col.g * (1 - whiten) + whiten;
        const cb = _col.b * (1 - whiten) + whiten;
        this._trailCol[v0] = cr;
        this._trailCol[v0 + 1] = cg;
        this._trailCol[v0 + 2] = cb;
        this._trailCol[v0 + 3] = cr * 0.85;
        this._trailCol[v0 + 4] = cg * 0.85;
        this._trailCol[v0 + 5] = cb * 0.85;
      }
      this.motionTrailGeo.attributes.position.needsUpdate = true;
      this.motionTrailGeo.attributes.color.needsUpdate = true;
      this.motionTrailGeo.setDrawRange(0, (tCount - 1) * 6);
    } else {
      this.motionTrailGeo.setDrawRange(0, 0);
    }

    // 9. Crisp impact starburst flash pool (1 InstancedMesh, 0 at rest)
    this.stars.step(safeDt);
    let stWritten = 0;
    if (this.stars.activeCount > 0 && fInt > 0.01 && !reduced) {
      const st = this.stars;
      for (let i = 0; i < st.capacity; i++) {
        if (!st.active[i]) continue;
        const o3 = i * 3;
        _pos.set(st.pos[o3], st.pos[o3 + 1], st.pos[o3 + 2]);
        if (st.billboard[i]) {
          // Compact mid-air prop-contact seam spark
          _quat.copy(camera.quaternion);
        } else {
          // Flush with floor/wall contact normal so Boop's squashed pancake sits crisply on top
          _dir.set(st.normal[o3], st.normal[o3 + 1], st.normal[o3 + 2]).normalize();
          _quat.setFromUnitVectors(_zAxis, _dir);
        }
        _spinQuat.setFromAxisAngle(_zAxis, st.spin[i]);
        _quat.multiply(_spinQuat);
        const r = st.curRadius[i];
        _scale.set(r, r, 1);
        _mat4.compose(_pos, _quat, _scale);
        this.starMesh.setMatrixAt(stWritten, _mat4);
        _col.setRGB(st.color[o3], st.color[o3 + 1], st.color[o3 + 2]);
        this.starMesh.setColorAt(stWritten, _col);
        this._starAlphas[stWritten] = st.curAlpha[i];
        stWritten++;
      }
      this.starMesh.count = stWritten;
      this.starMesh.instanceMatrix.needsUpdate = true;
      if (this.starMesh.instanceColor) this.starMesh.instanceColor.needsUpdate = true;
      this.starMesh.geometry.attributes.aAlpha.needsUpdate = true;
    } else {
      this.starMesh.count = 0;
    }

    // 10. Orbiting dizzy stars above Boop's head during dazed recovery
    let dzWritten = 0;
    const dazeAmt = feelCtx ? (feelCtx.dazedStrength ?? 0) : 0;
    const headPos = feelCtx ? feelCtx.headPos : null;
    if (dazeAmt > 0.22 && headPos && fInt > 0.01 && !reduced) {
      const orbitR = 0.088;
      const starCount = 3;
      const sc = Math.min(1.15, (dazeAmt - 0.15) * 1.35) * Math.min(1.2, fInt);
      for (let k = 0; k < starCount && dzWritten < MAX_DIZZY_STARS; k++) {
        const ang = this.worldTime * 4.8 + (k / starCount) * Math.PI * 2;
        const bob = Math.sin(this.worldTime * 7.5 + k * 2.1) * 0.012;
        _pos.set(
          headPos[0] + Math.cos(ang) * orbitR,
          headPos[1] + 0.115 + bob,
          headPos[2] + Math.sin(ang) * orbitR
        );
        _quat.copy(camera.quaternion);
        _spinQuat.setFromAxisAngle(_zAxis, ang * 1.4);
        _quat.multiply(_spinQuat);
        _scale.setScalar(sc);
        _mat4.compose(_pos, _quat, _scale);
        this.dizzyStarMesh.setMatrixAt(dzWritten, _mat4);
        dzWritten++;
      }
      this.dizzyStarMesh.count = dzWritten;
      this.dizzyStarMesh.instanceMatrix.needsUpdate = true;
    } else {
      this.dizzyStarMesh.count = 0;
    }
  }

  getStats() {
    return {
      activeParticles: this.particles.activeCount,
      peakActiveParticles: this.particles.peakActiveCount,
      totalSpawnedParticles: this.particles.totalSpawned,
      activeDecals: this.decals.activeCount,
      totalSpawnedDecals: this.decals.totalSpawned,
      activeStars: this.stars.activeCount,
      dizzyStarsActive: this.dizzyStarMesh.count,
      contactShadowsActive: this._contactShadowsActive,
      motionTrailPoints: this.motionTrail.count,
      healActive: this.healState.healActive,
      busyActive: this.healState.busyActive,
      bladeTrailPoints: this.bladeTrail.count,
      activeShockwaves: this.shockwaves.slots.filter((s) => s.active).length,
      gravityFlipCuesVisible: this.gravityFlipGroup.visible,
      zeroGMotesVisible: this.zeroGMotes.visible,
    };
  }
}
