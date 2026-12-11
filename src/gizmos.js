/**
 * Procedural prop materials, zero-latency per-tool cursor gizmos for all 14
 * pointer tools, animated snapshot markers (pin, grab, anchor, fan wind lines,
 * vortex swirl, freeze/soften ray beams), and sticky-plane sheen textures.
 *
 * All per-frame updates are strictly allocation-free.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { MARKER_KIND, MOD, PROP_FLAG } from "./protocol.js";

const _vA = new THREE.Vector3();
const _vB = new THREE.Vector3();
const _vC = new THREE.Vector3();
const _quat = new THREE.Quaternion();
const _up = new THREE.Vector3(0, 1, 0);
const _zAxis = new THREE.Vector3(0, 0, 1);

/**
 * Create a rounded box BufferGeometry whose half-extents (hx, hy, hz) include `round`.
 */
export function createRoundedBoxGeometry(hx, hy, hz, round) {
  const r = Math.min(Math.max(0, round || 0), hx * 0.95, hy * 0.95, hz * 0.95);
  if (r <= 1e-4) {
    return new THREE.BoxGeometry(hx * 2, hy * 2, hz * 2);
  }
  const segs = 10;
  const geo = new THREE.BoxGeometry(hx * 2, hy * 2, hz * 2, segs, segs, segs);
  const pos = geo.attributes.position;
  const norm = geo.attributes.normal;
  const ix = Math.max(0, hx - r);
  const iy = Math.max(0, hy - r);
  const iz = Math.max(0, hz - r);
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const cx = Math.max(-ix, Math.min(ix, x));
    const cy = Math.max(-iy, Math.min(iy, y));
    const cz = Math.max(-iz, Math.min(iz, z));
    let dx = x - cx;
    let dy = y - cy;
    let dz = z - cz;
    const len = Math.hypot(dx, dy, dz);
    if (len > 1e-6) {
      dx /= len;
      dy /= len;
      dz /= len;
      pos.setXYZ(i, cx + dx * r, cy + dy * r, cz + dz * r);
      norm.setXYZ(i, dx, dy, dz);
    }
  }
  pos.needsUpdate = true;
  norm.needsUpdate = true;
  return geo;
}

// ---- Cached procedural textures for props & sticky planes ----

const _texCache = {};

function getBallTexture() {
  if (_texCache.ball) return _texCache.ball;
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 128;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, 256, 128);
  // Crisp twin playful studio bands
  ctx.fillStyle = "rgba(255, 255, 255, 0.9)";
  ctx.fillRect(0, 50, 256, 28);
  ctx.fillStyle = "rgba(20, 28, 44, 0.16)";
  ctx.fillRect(0, 46, 256, 4);
  ctx.fillRect(0, 78, 256, 4);
  // Bright equatorial accent stripe
  ctx.fillStyle = "#fff7ed";
  ctx.fillRect(0, 56, 256, 16);
  // Polka dots on hemispheres
  ctx.fillStyle = "rgba(255, 255, 255, 0.35)";
  for (let x = 24; x < 256; x += 48) {
    ctx.beginPath();
    ctx.arc(x, 24, 9, 0, Math.PI * 2);
    ctx.arc(x + 24, 104, 9, 0, Math.PI * 2);
    ctx.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.ball = tex;
  return tex;
}

function getCrateTexture() {
  if (_texCache.crate) return _texCache.crate;
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  // Warm birch wood planks
  ctx.fillStyle = "#e8c088";
  ctx.fillRect(0, 0, 256, 256);
  ctx.fillStyle = "rgba(130, 82, 34, 0.10)";
  for (let y = 0; y < 256; y += 32) {
    if ((y / 32) % 2 === 0) ctx.fillRect(0, y, 256, 16);
  }
  ctx.strokeStyle = "rgba(110, 68, 26, 0.32)";
  ctx.lineWidth = 2;
  for (let y = 32; y < 256; y += 32) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(256, y);
    ctx.stroke();
  }
  // Diagonal brace
  ctx.strokeStyle = "#c88d4b";
  ctx.lineWidth = 26;
  ctx.beginPath();
  ctx.moveTo(22, 234);
  ctx.lineTo(234, 22);
  ctx.stroke();
  ctx.strokeStyle = "rgba(92, 56, 22, 0.35)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(12, 222);
  ctx.lineTo(222, 12);
  ctx.moveTo(34, 244);
  ctx.lineTo(244, 34);
  ctx.stroke();
  // Outer frame border
  ctx.strokeStyle = "#b97b3b";
  ctx.lineWidth = 34;
  ctx.strokeRect(17, 17, 222, 222);
  ctx.strokeStyle = "rgba(86, 52, 20, 0.45)";
  ctx.lineWidth = 3;
  ctx.strokeRect(34, 34, 188, 188);
  // Corner nails
  ctx.fillStyle = "#475569";
  for (const [nx, ny] of [
    [18, 18],
    [238, 18],
    [18, 238],
    [238, 238],
  ]) {
    ctx.beginPath();
    ctx.arc(nx, ny, 5, 0, Math.PI * 2);
    ctx.fill();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.crate = tex;
  return tex;
}

function getBowlingTexture() {
  if (_texCache.bowling) return _texCache.bowling;
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 128;
  const ctx = c.getContext("2d");
  const grad = ctx.createLinearGradient(0, 0, 256, 128);
  grad.addColorStop(0, "#1e293b");
  grad.addColorStop(0.35, "#334155");
  grad.addColorStop(0.65, "#1e1b4b");
  grad.addColorStop(1, "#0f172a");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 256, 128);
  // Subtle pearlescent swirl streaks
  ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
  ctx.lineWidth = 6;
  for (let i = 0; i < 6; i++) {
    ctx.beginPath();
    ctx.moveTo(0, 14 + i * 20);
    ctx.bezierCurveTo(85, i * 22 - 6, 170, i * 18 + 26, 256, 16 + i * 20);
    ctx.stroke();
  }
  // Three classic grip holes
  ctx.fillStyle = "#020617";
  ctx.strokeStyle = "rgba(148, 163, 184, 0.4)";
  ctx.lineWidth = 2;
  for (const [hx, hy, hr] of [
    [118, 42, 7],
    [136, 42, 7],
    [127, 64, 8],
  ]) {
    ctx.beginPath();
    ctx.arc(hx, hy, hr, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.bowling = tex;
  return tex;
}

function getBatTexture() {
  if (_texCache.bat) return _texCache.bat;
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 256;
  const ctx = c.getContext("2d");
  // Glossy sporty barrel
  const grad = ctx.createLinearGradient(0, 0, 0, 256);
  grad.addColorStop(0, "#f59e0b");
  grad.addColorStop(0.55, "#fde68a");
  grad.addColorStop(0.65, "#4f46e5");
  grad.addColorStop(1, "#1e1b4b");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 256);
  // Sporty barrel accent stripes
  ctx.fillStyle = "#4338ca";
  ctx.fillRect(0, 56, 128, 14);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 74, 128, 6);
  // Wrapped grip tape at bottom
  ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
  ctx.lineWidth = 3;
  for (let y = 172; y < 256; y += 12) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(128, y + 8);
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.bat = tex;
  return tex;
}

function getTestPropTexture() {
  if (_texCache.test) return _texCache.test;
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 128;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#e0f2fe";
  ctx.fillRect(0, 0, 128, 128);
  ctx.fillStyle = "#38bdf8";
  for (let y = 0; y < 128; y += 32) {
    for (let x = 0; x < 128; x += 32) {
      if (((x + y) / 32) % 2 === 0) ctx.fillRect(x, y, 32, 32);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.test = tex;
  return tex;
}

/**
 * Glossy translucent lime goo sheen texture for SCENE.sticky_surfaces planes.
 */
export function createStickyPlaneTexture() {
  if (_texCache.sticky) return _texCache.sticky;
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  const grad = ctx.createRadialGradient(128, 128, 24, 128, 128, 150);
  grad.addColorStop(0, "rgba(163, 230, 53, 0.56)");
  grad.addColorStop(0.75, "rgba(132, 204, 22, 0.42)");
  grad.addColorStop(1, "rgba(101, 163, 13, 0.62)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 256, 256);

  // Tacky glossy goo blobs & specular highlights
  for (let i = 0; i < 28; i++) {
    const x = ((i * 67 + 23) % 220) + 18;
    const y = ((i * 97 + 41) % 220) + 18;
    const r = 8 + (i % 5) * 5;
    ctx.fillStyle = "rgba(190, 242, 100, 0.45)";
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "rgba(255, 255, 255, 0.55)";
    ctx.beginPath();
    ctx.arc(x - r * 0.3, y - r * 0.3, r * 0.28, 0, Math.PI * 2);
    ctx.fill();
  }
  // Sticky border rim
  ctx.strokeStyle = "rgba(190, 242, 100, 0.85)";
  ctx.lineWidth = 6;
  ctx.strokeRect(4, 4, 248, 248);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  _texCache.sticky = tex;
  return tex;
}

/**
 * Create a styled Three.js prop mesh from SCENE.props[] entry with distinct
 * materials per prop kind and a pre-allocated held-prop highlight aura.
 * @param {any} p
 */
export function createStyledPropMesh(p) {
  let geo;
  const size = p.size || [0.06, 0.06, 0.06];
  if (p.shape === "sphere") {
    geo = new THREE.SphereGeometry(Math.max(0.01, size[0]), 24, 16);
  } else if (p.shape === "capsule") {
    geo = new THREE.CapsuleGeometry(Math.max(0.01, size[0]), Math.max(0.01, size[1] * 2), 10, 20);
  } else {
    geo = createRoundedBoxGeometry(
      Math.max(0.01, size[0]),
      Math.max(0.01, size[1]),
      Math.max(0.01, size[2]),
      p.round || 0
    );
  }

  const kind = p.kind ?? 0;
  let mat;
  if (kind === 0) {
    // Bouncy ball: glossy striped toy rubber
    mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(p.colour || "#ef4444"),
      map: getBallTexture(),
      roughness: 0.22,
      metalness: 0.02,
      clearcoat: 0.78,
      clearcoatRoughness: 0.14,
    });
  } else if (kind === 1) {
    // Crate: warm wooden planks + corner braces
    mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color("#ffffff"),
      map: getCrateTexture(),
      roughness: 0.74,
      metalness: 0.04,
    });
  } else if (kind === 2) {
    // Bowling ball: heavy glossy lacquered dark marble
    mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color("#ffffff"),
      map: getBowlingTexture(),
      roughness: 0.14,
      metalness: 0.12,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
    });
  } else if (kind === 3) {
    // Bat: sporty wrapped barrel
    mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color("#ffffff"),
      map: getBatTexture(),
      roughness: 0.34,
      metalness: 0.05,
      clearcoat: 0.55,
      clearcoatRoughness: 0.18,
    });
  } else {
    // Test / calibration shape
    mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(p.colour || "#38bdf8"),
      map: getTestPropTexture(),
      roughness: 0.42,
      metalness: 0.08,
    });
  }

  const mesh = new THREE.Mesh(geo, mat);
  mesh.castShadow = true;
  mesh.receiveShadow = true;

  // Pre-allocated held-prop highlight aura (toggled when PROP_FLAG.HELD is set)
  const auraMat = new THREE.MeshBasicMaterial({
    color: 0x38bdf8,
    transparent: true,
    opacity: 0.26,
    side: THREE.BackSide,
    depthWrite: false,
  });
  const aura = new THREE.Mesh(geo, auraMat);
  aura.scale.setScalar(1.13);
  aura.visible = false;
  aura.renderOrder = 10;
  mesh.add(aura);

  mesh.userData = {
    kind,
    colorHex: new THREE.Color(p.colour || "#f59e0b").getHex(),
    aura,
    auraMat,
    spawnAge: 0,
    spawnDuration: 0.22,
    lastPos: [0, 0.25, 0],
  };
  return mesh;
}

/**
 * Update a prop mesh's pop-in animation and held-prop highlight without allocations.
 * @param {THREE.Mesh} mesh
 * @param {any} propSnap
 * @param {number} dt
 * @param {number} timeSec
 */
export function updatePropVisuals(mesh, propSnap, dt, timeSec) {
  const ud = mesh.userData;
  const isHeld = (propSnap.flags & PROP_FLAG.HELD) !== 0;
  const isNew = (propSnap.flags & PROP_FLAG.NEW) !== 0;
  if (isNew) {
    ud.spawnAge = 0;
  }

  // Elastic pop-in scale
  if (ud.spawnAge < ud.spawnDuration) {
    ud.spawnAge = Math.min(ud.spawnDuration, ud.spawnAge + dt);
    const t = ud.spawnAge / ud.spawnDuration;
    const overshoot = t < 0.7 ? 0.2 + (t / 0.7) * 0.9 : 1.1 - ((t - 0.7) / 0.3) * 0.1;
    mesh.scale.setScalar(overshoot);
  } else if (mesh.scale.x !== 1) {
    mesh.scale.setScalar(1);
  }

  // Held-prop highlight aura + subtle emissive glow
  if (ud.aura) {
    ud.aura.visible = isHeld;
    if (isHeld) {
      const pulse = 1.11 + 0.04 * Math.sin(timeSec * 8.0);
      ud.aura.scale.setScalar(pulse);
      ud.auraMat.opacity = 0.24 + 0.1 * Math.sin(timeSec * 8.0);
    }
  }
  if (mesh.material && mesh.material.emissive) {
    if (isHeld) {
      mesh.material.emissive.setHex(0x0ea5e9);
      mesh.material.emissiveIntensity = 0.22;
    } else if (mesh.material.emissiveIntensity !== 0) {
      mesh.material.emissiveIntensity = 0;
    }
  }

  ud.lastPos[0] = propSnap.pos[0];
  ud.lastPos[1] = propSnap.pos[1];
  ud.lastPos[2] = propSnap.pos[2];
}

// ---- Zero-latency local cursor & per-tool gizmo rig ----

export class ToolCursorRig {
  constructor() {
    this.group = new THREE.Group();
    this.group.visible = false;
    this.animTime = 0;
    this.gizmos = {};

    this._buildGrabGizmo();
    this._buildPokeGizmo();
    this._buildPinGizmo();
    this._buildPropGhosts();
    this._buildBatGizmo();
    this._buildFanGizmo();
    this._buildVortexGizmo();
    this._buildRayGizmos();
    this._buildStickyGizmo();
    this._buildBladeGizmo();
    this._buildShockwaveGizmo();
  }

  _reg(toolId, obj) {
    obj.visible = false;
    this.group.add(obj);
    this.gizmos[toolId] = obj;
  }

  _buildGrabGizmo() {
    const g = new THREE.Group();
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0x2563eb,
      transparent: true,
      opacity: 0.9,
      depthTest: false,
    });
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.026, 0.0032, 10, 28), ringMat);
    ring.renderOrder = 20;
    g.add(ring);

    // 4 stylized grip finger tabs arranged around the grab ring
    const fingers = [];
    const fGeo = new THREE.CapsuleGeometry(0.0035, 0.011, 4, 8);
    for (let i = 0; i < 4; i++) {
      const f = new THREE.Mesh(fGeo, ringMat);
      const ang = (i / 4) * Math.PI * 2 + Math.PI * 0.25;
      f.position.set(Math.cos(ang) * 0.032, Math.sin(ang) * 0.032, 0);
      f.rotation.z = ang + Math.PI * 0.5;
      f.renderOrder = 21;
      g.add(f);
      fingers.push({ mesh: f, ang });
    }
    const dot = new THREE.Mesh(
      new THREE.SphereGeometry(0.006, 10, 8),
      new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false })
    );
    dot.renderOrder = 22;
    g.add(dot);
    g.userData = { ring, ringMat, fingers, dot };
    this._reg(0, g);
  }

  _buildPokeGizmo() {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.92, depthTest: false });
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.022, 0.0028, 8, 24), mat);
    ring.renderOrder = 20;
    g.add(ring);
    const dart = new THREE.Mesh(new THREE.ConeGeometry(0.009, 0.028, 12), mat);
    dart.rotation.x = -Math.PI / 2;
    dart.position.z = 0.016;
    dart.renderOrder = 21;
    g.add(dart);
    g.userData = { ring, dart, mat };
    this._reg(1, g);
  }

  _buildPinGizmo() {
    const g = new THREE.Group();
    const steelMat = new THREE.MeshBasicMaterial({ color: 0xe2e8f0, depthTest: false });
    const headMat = new THREE.MeshBasicMaterial({ color: 0xef4444, depthTest: false });
    const nailObj = new THREE.Group();
    // Flat broad nail cap + steel head + tapered spike angled toward impact point
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.014, 0.004, 14), headMat);
    cap.position.set(0, 0.026, 0);
    cap.renderOrder = 22;
    const head = new THREE.Mesh(new THREE.CylinderGeometry(0.013, 0.011, 0.004, 14), steelMat);
    head.position.set(0, 0.022, 0);
    head.renderOrder = 21;
    const shaft = new THREE.Mesh(new THREE.CylinderGeometry(0.0036, 0.0014, 0.028, 10), steelMat);
    shaft.position.set(0, 0.009, 0);
    shaft.renderOrder = 20;
    nailObj.add(shaft, head, cap);
    nailObj.rotation.z = -0.52;
    nailObj.position.set(0.003, 0.003, 0.008);

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.021, 0.0024, 8, 24),
      new THREE.MeshBasicMaterial({ color: 0xfb7185, transparent: true, opacity: 0.85, depthTest: false })
    );
    ring.renderOrder = 19;
    g.add(ring, nailObj);
    g.userData = { nailObj, ring };
    this._reg(2, g);
  }

  _buildPropGhosts() {
    // 3: bouncy ball ghost
    const ballG = new THREE.Group();
    const bMat = new THREE.MeshBasicMaterial({
      color: 0xef4444,
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
    });
    const bSphere = new THREE.Mesh(new THREE.SphereGeometry(0.065, 18, 12), bMat);
    const bWire = new THREE.Mesh(
      new THREE.TorusGeometry(0.067, 0.0024, 8, 28),
      new THREE.MeshBasicMaterial({ color: 0xfca5a5, transparent: true, opacity: 0.85, depthTest: false })
    );
    bWire.renderOrder = 20;
    ballG.add(bSphere, bWire);
    this._reg(3, ballG);

    // 4: crate ghost
    const crateG = new THREE.Group();
    const cMat = new THREE.MeshBasicMaterial({
      color: 0xe09f5a,
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
    });
    const cBox = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.16, 0.16), cMat);
    const cEdges = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(0.162, 0.162, 0.162)),
      new THREE.LineBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.9 })
    );
    crateG.add(cBox, cEdges);
    this._reg(4, crateG);

    // 5: bowling ball ghost
    const bowlG = new THREE.Group();
    const bwMat = new THREE.MeshBasicMaterial({
      color: 0x475569,
      transparent: true,
      opacity: 0.34,
      depthWrite: false,
    });
    const bwSphere = new THREE.Mesh(new THREE.SphereGeometry(0.095, 18, 12), bwMat);
    const bwRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.097, 0.0028, 8, 28),
      new THREE.MeshBasicMaterial({ color: 0x94a3b8, transparent: true, opacity: 0.85, depthTest: false })
    );
    bwRing.renderOrder = 20;
    bowlG.add(bwSphere, bwRing);
    this._reg(5, bowlG);
  }

  _buildBatGizmo() {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({
      color: 0x6366f1,
      transparent: true,
      opacity: 0.38,
      depthWrite: false,
    });
    const cap = new THREE.Mesh(new THREE.CapsuleGeometry(0.028, 0.28, 8, 16), mat);
    cap.rotation.z = -0.35;
    const wire = new THREE.Mesh(
      new THREE.TorusGeometry(0.032, 0.0025, 8, 24),
      new THREE.MeshBasicMaterial({ color: 0xa5b4fc, transparent: true, opacity: 0.9, depthTest: false })
    );
    wire.renderOrder = 20;
    g.add(cap, wire);
    g.userData = { cap, mat };
    this._reg(6, g);
  }

  _buildFanGizmo() {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color: 0x06b6d4, transparent: true, opacity: 0.9, depthTest: false });
    const housing = new THREE.Mesh(new THREE.TorusGeometry(0.036, 0.0035, 8, 24), mat);
    housing.renderOrder = 20;
    g.add(housing);
    const rotor = new THREE.Group();
    const bladeGeo = new THREE.BoxGeometry(0.058, 0.008, 0.002);
    for (let i = 0; i < 3; i++) {
      const b = new THREE.Mesh(bladeGeo, mat);
      b.rotation.z = (i * Math.PI) / 3;
      b.renderOrder = 20;
      rotor.add(b);
    }
    g.add(rotor);
    g.userData = { rotor };
    this._reg(10, g);
  }

  _buildVortexGizmo() {
    const g = new THREE.Group();
    const matA = new THREE.MeshBasicMaterial({ color: 0x8b5cf6, transparent: true, opacity: 0.9, depthTest: false });
    const matB = new THREE.MeshBasicMaterial({ color: 0x2dd4bf, transparent: true, opacity: 0.85, depthTest: false });
    const outer = new THREE.Mesh(new THREE.TorusGeometry(0.038, 0.003, 8, 24, Math.PI * 1.45), matA);
    const inner = new THREE.Mesh(new THREE.TorusGeometry(0.022, 0.0028, 8, 20, Math.PI * 1.45), matB);
    inner.rotation.z = Math.PI;
    outer.renderOrder = 20;
    inner.renderOrder = 21;
    g.add(outer, inner);
    g.userData = { outer, inner };
    this._reg(11, g);
  }

  _buildRayGizmos() {
    // 12: freeze_ray
    const fg = new THREE.Group();
    const fMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.92, depthTest: false });
    const fRing = new THREE.Mesh(new THREE.TorusGeometry(0.026, 0.0028, 8, 24), fMat);
    fRing.renderOrder = 20;
    fg.add(fRing);
    const barGeo = new THREE.BoxGeometry(0.044, 0.0032, 0.002);
    for (let i = 0; i < 3; i++) {
      const bar = new THREE.Mesh(barGeo, fMat);
      bar.rotation.z = (i * Math.PI) / 3;
      bar.renderOrder = 20;
      fg.add(bar);
    }
    const fCore = new THREE.Mesh(
      new THREE.SphereGeometry(0.011, 10, 8),
      new THREE.MeshBasicMaterial({ color: 0xe0f2fe, transparent: true, opacity: 0.8, depthTest: false })
    );
    fCore.visible = false;
    fCore.renderOrder = 21;
    fg.add(fCore);
    fg.userData = { core: fCore, ring: fRing };
    this._reg(12, fg);

    // 13: soften_ray
    const sg = new THREE.Group();
    const sMat = new THREE.MeshBasicMaterial({ color: 0xec4899, transparent: true, opacity: 0.92, depthTest: false });
    const sRing1 = new THREE.Mesh(new THREE.TorusGeometry(0.028, 0.003, 8, 24), sMat);
    const sRing2 = new THREE.Mesh(
      new THREE.TorusGeometry(0.015, 0.0025, 8, 20),
      new THREE.MeshBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.9, depthTest: false })
    );
    sRing1.renderOrder = 20;
    sRing2.renderOrder = 21;
    const sCore = new THREE.Mesh(
      new THREE.SphereGeometry(0.011, 10, 8),
      new THREE.MeshBasicMaterial({ color: 0xfde68a, transparent: true, opacity: 0.85, depthTest: false })
    );
    sCore.visible = false;
    sCore.renderOrder = 21;
    sg.add(sRing1, sRing2, sCore);
    sg.userData = { core: sCore, ring1: sRing1, ring2: sRing2 };
    this._reg(13, sg);
  }

  _buildStickyGizmo() {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color: 0x84cc16, transparent: true, opacity: 0.9, depthTest: false });
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.028, 0.0035, 8, 24), mat);
    ring.renderOrder = 20;
    g.add(ring);
    const dropGeo = new THREE.SphereGeometry(0.0065, 10, 8);
    for (let i = 0; i < 4; i++) {
      const a = (i / 4) * Math.PI * 2 + 0.4;
      const d = new THREE.Mesh(dropGeo, mat);
      d.position.set(Math.cos(a) * 0.036, Math.sin(a) * 0.036, 0);
      d.renderOrder = 20;
      g.add(d);
    }
    this._reg(14, g);
  }

  _buildBladeGizmo() {
    const g = new THREE.Group();
    const edgeMat = new THREE.MeshBasicMaterial({ color: 0xef4444, transparent: true, opacity: 0.95, depthTest: false });
    const steelMat = new THREE.MeshBasicMaterial({ color: 0xf8fafc, transparent: true, opacity: 0.95, depthTest: false });
    const blade = new THREE.Mesh(new THREE.BoxGeometry(0.068, 0.008, 0.002), steelMat);
    blade.rotation.z = -0.7;
    blade.renderOrder = 21;
    const slash = new THREE.Mesh(new THREE.BoxGeometry(0.076, 0.0035, 0.0015), edgeMat);
    slash.rotation.z = -0.7;
    slash.position.set(0.003, -0.003, 0);
    slash.renderOrder = 20;
    g.add(slash, blade);
    g.userData = { blade, slash };
    this._reg(15, g);
  }

  _buildShockwaveGizmo() {
    const g = new THREE.Group();
    const matA = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.92, depthTest: false });
    const matB = new THREE.MeshBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.85, depthTest: false });
    const outer = new THREE.Mesh(new THREE.TorusGeometry(0.036, 0.003, 8, 28), matA);
    const inner = new THREE.Mesh(new THREE.TorusGeometry(0.018, 0.0025, 8, 20), matB);
    outer.renderOrder = 20;
    inner.renderOrder = 21;
    g.add(outer, inner);
    g.userData = { outer, inner };
    this._reg(16, g);
  }

  /**
   * Update cursor visibility, pose, and active animation (zero allocations).
   */
  update(visible, worldPos, acting, toolId, modifiers, cameraQuat, dt) {
    this.animTime += Math.min(0.05, Math.max(0.001, dt || 1 / 60));
    if (!visible || !worldPos) {
      this.group.visible = false;
      return;
    }
    this.group.visible = true;
    this.group.position.set(worldPos[0], worldPos[1], worldPos[2]);
    // Prop placement ghosts & bat stay upright in world space; reticles face the camera
    const isWorldAligned = toolId === 3 || toolId === 4 || toolId === 5 || toolId === 6;
    if (isWorldAligned) {
      this.group.quaternion.identity();
    } else {
      this.group.quaternion.copy(cameraQuat);
    }

    const activeGizmo = this.gizmos[toolId] || this.gizmos[0];
    for (const key in this.gizmos) {
      this.gizmos[key].visible = this.gizmos[key] === activeGizmo;
    }

    const t = this.animTime;
    if (toolId === 0) {
      const { ring, ringMat, fingers, dot } = activeGizmo.userData;
      const shiftHeld = (modifiers & MOD.SHIFT) !== 0;
      const color = shiftHeld ? 0xd97706 : acting ? 0x0ea5e9 : 0x2563eb;
      ringMat.color.setHex(color);
      ring.scale.setScalar(acting ? 0.86 : 1.0);
      const rad = acting ? 0.023 : 0.032;
      for (let i = 0; i < fingers.length; i++) {
        const f = fingers[i];
        f.mesh.position.set(Math.cos(f.ang) * rad, Math.sin(f.ang) * rad, 0);
      }
      dot.visible = acting;
    } else if (toolId === 1) {
      const { dart } = activeGizmo.userData;
      dart.position.z = acting ? -0.008 : 0.016;
    } else if (toolId === 2) {
      const { nailObj, ring } = activeGizmo.userData;
      // Plunge the nail inward when clicking to hammer it in
      nailObj.position.set(acting ? 0.0 : 0.004, acting ? 0.0 : 0.004, acting ? -0.004 : 0.010);
      ring.scale.setScalar(acting ? 0.78 : 1.0);
    } else if (toolId === 6) {
      const { cap, mat } = activeGizmo.userData;
      mat.opacity = acting ? 0.62 : 0.34;
      cap.rotation.z = acting ? -0.75 : -0.35;
    } else if (toolId === 10) {
      activeGizmo.userData.rotor.rotation.z = t * (acting ? 14 : 6);
    } else if (toolId === 11) {
      activeGizmo.userData.outer.rotation.z = t * 4.5;
      activeGizmo.userData.inner.rotation.z = -t * 6.5;
    } else if (toolId === 12) {
      activeGizmo.userData.core.visible = acting;
      activeGizmo.userData.ring.rotation.z = t * 1.4;
    } else if (toolId === 13) {
      activeGizmo.userData.core.visible = acting;
      const s = 1 + 0.14 * Math.sin(t * 6.0);
      activeGizmo.userData.ring2.scale.setScalar(s);
    } else if (toolId === 15) {
      const sc = acting ? 1.25 : 0.95;
      activeGizmo.scale.setScalar(sc);
    } else if (toolId === 16) {
      const p = 0.85 + 0.32 * ((t * 1.8) % 1);
      activeGizmo.userData.outer.scale.setScalar(p);
      activeGizmo.userData.inner.scale.setScalar(acting ? 1.35 : 0.95);
    }
  }
}

// ---- Animated Snapshot Marker Pool (PIN, GRAB, ANCHOR, FAN, VORTEX, RAY_HIT) ----

export class MarkerPoolRig {
  constructor() {
    this.group = new THREE.Group();
    this.pool = [];
    this.animTime = 0;

    // Shared marker geometries
    this._geoDotA = new THREE.SphereGeometry(0.013, 12, 10);
    this._geoDotB = new THREE.SphereGeometry(0.011, 12, 10);
    this._geoAnchor = new THREE.OctahedronGeometry(0.016, 0);
    this._geoRod = new THREE.CylinderGeometry(0.0042, 0.0042, 1.0, 8);
    this._geoBeam = new THREE.CylinderGeometry(0.012, 0.007, 1.0, 10, 1, true);
    this._geoFanHousing = new THREE.TorusGeometry(0.052, 0.0065, 10, 24);
    this._geoFanBlade = new THREE.BoxGeometry(0.088, 0.013, 0.003);
    this._geoWindLine = new THREE.CylinderGeometry(0.0028, 0.0028, 0.09, 6);
    this._geoVortexCore = new THREE.SphereGeometry(0.022, 12, 10);
    this._geoVortexRing = new THREE.TorusGeometry(0.068, 0.0042, 8, 26, Math.PI * 1.45);
    this._geoRayHalo = new THREE.SphereGeometry(0.032, 14, 10);
    // Physical 3D Nail geometries (Goal 2)
    this._geoNailHead = new THREE.CylinderGeometry(0.024, 0.022, 0.007, 18);
    this._geoNailStud = new THREE.SphereGeometry(0.008, 10, 8);
    this._geoNailWasher = new THREE.TorusGeometry(0.023, 0.0044, 8, 20);
    this._geoNailShaft = new THREE.CylinderGeometry(0.0052, 0.002, 0.06, 10);
    this._geoNailWallShaft = new THREE.CylinderGeometry(0.0036, 0.0036, 1.0, 8);
    this._geoNailWallShadow = new THREE.CircleGeometry(0.036, 20);
    this._geoNailStressRing = new THREE.TorusGeometry(0.030, 0.0036, 8, 24);
    this._geoNailPinch = new THREE.SphereGeometry(0.009, 10, 8);
  }

  _ensurePool(count) {
    while (this.pool.length < count) {
      const root = new THREE.Group();
      root.visible = false;

      // Physical 3D Nail visuals (MARKER_KIND.PIN): steel head, crimson washer, tapered spike,
      // taut strain band that shifts amber -> crimson and quivers under high pull load!
      const nailGroup = new THREE.Group();
      const nailBody = new THREE.Group();
      const nailSteelMat = new THREE.MeshStandardMaterial({
        color: 0xf1f5f9,
        roughness: 0.20,
        metalness: 0.42,
        emissive: 0x475569,
        emissiveIntensity: 0.25,
      });
      const nailStudMat = new THREE.MeshStandardMaterial({
        color: 0xffffff,
        roughness: 0.18,
        metalness: 0.2,
        emissive: 0xe2e8f0,
        emissiveIntensity: 0.35,
      });
      const nailWasherMat = new THREE.MeshStandardMaterial({
        color: 0xf43f5e,
        roughness: 0.28,
        metalness: 0.14,
        emissive: 0xe11d48,
        emissiveIntensity: 0.22,
      });
      // Nail axis runs along local +Y (head at +0.026, tip buried at -0.032)
      const nailHead = new THREE.Mesh(this._geoNailHead, nailSteelMat);
      nailHead.position.y = 0.026;
      nailHead.castShadow = true;
      const nailStud = new THREE.Mesh(this._geoNailStud, nailStudMat);
      nailStud.position.y = 0.030;
      const nailWasher = new THREE.Mesh(this._geoNailWasher, nailWasherMat);
      nailWasher.rotation.x = Math.PI / 2;
      nailWasher.position.y = 0.022;
      const nailShaft = new THREE.Mesh(this._geoNailShaft, nailSteelMat);
      nailShaft.position.y = -0.003;
      nailShaft.castShadow = true;
      nailBody.add(nailShaft, nailWasher, nailHead, nailStud);
      nailGroup.add(nailBody);

      const nailStressMat = new THREE.MeshBasicMaterial({
        color: 0xef4444,
        transparent: true,
        opacity: 0.0,
        depthWrite: false,
      });
      const nailStressRing = new THREE.Mesh(this._geoNailStressRing, nailStressMat);
      nailStressRing.rotation.x = Math.PI / 2;
      nailStressRing.position.y = 0.024;
      nailStressRing.visible = false;
      nailBody.add(nailStressRing);

      const nailCordMat = new THREE.MeshStandardMaterial({
        color: 0xf59e0b,
        roughness: 0.35,
        emissive: 0xf59e0b,
        emissiveIntensity: 0.25,
      });
      const nailCord = new THREE.Mesh(this._geoRod, nailCordMat);
      nailCord.visible = false;
      const nailPinch = new THREE.Mesh(this._geoNailPinch, nailCordMat);
      nailPinch.visible = false;
      // Back-wall mounting pin & soft shadow so nails held "in the air" read clearly as pinned to the back wall
      const nailWallShaftMat = new THREE.MeshStandardMaterial({
        color: 0xcbd5e1,
        roughness: 0.35,
        metalness: 0.45,
        transparent: true,
        opacity: 0.72,
      });
      const nailWallShaft = new THREE.Mesh(this._geoNailWallShaft, nailWallShaftMat);
      nailWallShaft.rotation.x = Math.PI / 2;
      nailWallShaft.visible = false;
      const nailWallShadowMat = new THREE.MeshBasicMaterial({
        color: 0x0f172a,
        transparent: true,
        opacity: 0.24,
        depthWrite: false,
      });
      const nailWallShadow = new THREE.Mesh(this._geoNailWallShadow, nailWallShadowMat);
      nailWallShadow.visible = false;
      nailGroup.add(nailCord, nailPinch, nailWallShaft, nailWallShadow);
      nailGroup.visible = false;
      root.add(nailGroup);

      // Tether visuals (GRAB / ANCHOR)
      const tetherGroup = new THREE.Group();
      const matA = new THREE.MeshStandardMaterial({ color: 0x2563eb, roughness: 0.3 });
      const matB = new THREE.MeshStandardMaterial({ color: 0x60a5fa, roughness: 0.3 });
      const matRod = new THREE.MeshStandardMaterial({ color: 0x3b82f6, roughness: 0.35 });
      const sphereA = new THREE.Mesh(this._geoDotA, matA);
      const sphereB = new THREE.Mesh(this._geoDotB, matB);
      const anchorGem = new THREE.Mesh(this._geoAnchor, matB);
      anchorGem.visible = false;
      const rod = new THREE.Mesh(this._geoRod, matRod);
      tetherGroup.add(sphereA, sphereB, anchorGem, rod);
      root.add(tetherGroup);

      // Fan visuals (housing, spinning blades, 5 animated wind lines along emitter direction)
      const fanGroup = new THREE.Group();
      const fanMat = new THREE.MeshStandardMaterial({ color: 0x0891b2, roughness: 0.3, metalness: 0.2 });
      const fanHousing = new THREE.Mesh(this._geoFanHousing, fanMat);
      fanHousing.rotation.x = Math.PI / 2;
      fanGroup.add(fanHousing);
      const fanRotor = new THREE.Group();
      for (let i = 0; i < 3; i++) {
        const b = new THREE.Mesh(this._geoFanBlade, fanMat);
        b.rotation.z = (i * Math.PI) / 3;
        b.rotation.x = Math.PI / 2;
        fanRotor.add(b);
      }
      fanGroup.add(fanRotor);
      const windLines = [];
      const windMat = new THREE.MeshBasicMaterial({
        color: 0x67e8f9,
        transparent: true,
        opacity: 0.72,
        depthWrite: false,
      });
      for (let i = 0; i < 5; i++) {
        const wl = new THREE.Mesh(this._geoWindLine, windMat);
        const ang = (i / 5) * Math.PI * 2;
        wl.userData = {
          rad: i === 0 ? 0.0 : 0.036,
          ang,
          phase: i * 0.2,
        };
        fanGroup.add(wl);
        windLines.push(wl);
      }
      fanGroup.visible = false;
      root.add(fanGroup);

      // Vortex visuals (core + 3 animated orbiting swirl arcs around emitter axis)
      const vortexGroup = new THREE.Group();
      const vCoreMat = new THREE.MeshBasicMaterial({
        color: 0x8b5cf6,
        transparent: true,
        opacity: 0.82,
        depthWrite: false,
      });
      const vCore = new THREE.Mesh(this._geoVortexCore, vCoreMat);
      vortexGroup.add(vCore);
      const vortexRings = [];
      const ringColors = [0x8b5cf6, 0x2dd4bf, 0xc084fc];
      for (let i = 0; i < 3; i++) {
        const rMat = new THREE.MeshBasicMaterial({
          color: ringColors[i],
          transparent: true,
          opacity: 0.78,
          side: THREE.DoubleSide,
          depthWrite: false,
        });
        const ring = new THREE.Mesh(this._geoVortexRing, rMat);
        ring.rotation.x = Math.PI / 2;
        ring.position.y = (i - 1) * 0.045;
        ring.scale.setScalar(0.75 + i * 0.35);
        vortexGroup.add(ring);
        vortexRings.push(ring);
      }
      vortexGroup.visible = false;
      root.add(vortexGroup);

      // Ray beam visuals (RAY_HIT: target=ray start -> point=ray hit)
      const rayGroup = new THREE.Group();
      const beamMat = new THREE.MeshBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.65,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      const beam = new THREE.Mesh(this._geoBeam, beamMat);
      beam.renderOrder = 12;
      const coreBeamMat = new THREE.MeshBasicMaterial({
        color: 0xffffff,
        transparent: true,
        opacity: 0.85,
        depthWrite: false,
      });
      const coreBeam = new THREE.Mesh(this._geoRod, coreBeamMat);
      coreBeam.renderOrder = 13;
      const hitHaloMat = new THREE.MeshBasicMaterial({
        color: 0x7dd3fc,
        transparent: true,
        opacity: 0.55,
        depthWrite: false,
      });
      const hitHalo = new THREE.Mesh(this._geoRayHalo, hitHaloMat);
      hitHalo.renderOrder = 13;
      rayGroup.add(beam, coreBeam, hitHalo);
      rayGroup.visible = false;
      root.add(rayGroup);

      this.group.add(root);
      this.pool.push({
        root,
        nailGroup,
        nailBody,
        nailWasherMat,
        nailStressRing,
        nailStressMat,
        nailCord,
        nailCordMat,
        nailPinch,
        nailWallShaft,
        nailWallShadow,
        tetherGroup,
        sphereA,
        sphereB,
        anchorGem,
        rod,
        matA,
        matB,
        matRod,
        fanGroup,
        fanRotor,
        windLines,
        vortexGroup,
        vortexRings,
        rayGroup,
        beam,
        beamMat,
        coreBeam,
        hitHalo,
        hitHaloMat,
      });
    }
  }

  /**
   * Update all snapshot markers with zero per-frame allocations.
   * @param {any[]} markers
   * @param {number} dt
   * @param {number} activeToolId
   * @param {number[] | null} [roomMin]
   * @param {number[] | null} [roomMax]
   */
  update(markers, dt, activeToolId, roomMin = null, roomMax = null) {
    this.animTime += Math.min(0.05, Math.max(0.001, dt || 1 / 60));
    this._ensurePool(markers.length);
    const t = this.animTime;

    for (let i = 0; i < this.pool.length; i++) {
      const slot = this.pool[i];
      if (i >= markers.length) {
        slot.root.visible = false;
        continue;
      }
      const m = markers[i];
      if (m.kind === MARKER_KIND.CHARGE) {
        // The charge of a charged throw is a 2D ring on the aim overlay (input.js), not a 3D gizmo.
        // Its target field holds numbers (charge, speed, hold time), not a point.
        slot.root.visible = false;
        continue;
      }
      slot.root.visible = true;
      slot.nailGroup.visible = false;
      slot.tetherGroup.visible = false;
      slot.fanGroup.visible = false;
      slot.vortexGroup.visible = false;
      slot.rayGroup.visible = false;

      const rMinX = roomMin ? roomMin[0] : -1.2;
      const rMaxX = roomMax ? roomMax[0] : 1.2;
      const rMinY = roomMin ? roomMin[1] : 0.0;
      const rMaxY = roomMax ? roomMax[1] : 1.5;
      const rMinZ = roomMin ? roomMin[2] : -0.8;
      const rMaxZ = roomMax ? roomMax[2] : 0.8;
      const clampX = (x, pad) => Math.max(rMinX + pad, Math.min(rMaxX - pad, x));
      const clampY = (y, pad) => Math.max(rMinY + pad, Math.min(rMaxY - pad, y));
      const clampZ = (z, pad) => Math.max(rMinZ + pad, Math.min(rMaxZ - pad, z));

      if (m.kind === MARKER_KIND.PIN) {
        // Physical 3D Nail pinned at m.target, holding stretched flesh at m.point!
        slot.nailGroup.visible = true;
        _vA.set(clampX(m.point[0], 0.02), clampY(m.point[1], 0.02), clampZ(m.point[2], 0.02)); // flesh vertex
        _vB.set(clampX(m.target[0], 0.025), clampY(m.target[1], 0.025), clampZ(m.target[2], 0.025)); // nail anchor
        _vC.subVectors(_vA, _vB);
        const stretch = _vC.length();
        const load = Math.min(1.0, stretch / 0.16);

        // Orient nail outward from nearest room surface when nailed near a wall/floor, else toward +Z
        let nx = 0;
        let ny = 0;
        let nz = 1;
        if (_vB.y < rMinY + 0.09) {
          nx = 0; ny = 1; nz = 0;
        } else if (_vB.y > rMaxY - 0.09) {
          nx = 0; ny = -1; nz = 0;
        } else if (_vB.x < rMinX + 0.09) {
          nx = 1; ny = 0; nz = 0;
        } else if (_vB.x > rMaxX - 0.09) {
          nx = -1; ny = 0; nz = 0;
        } else if (_vB.z < rMinZ + 0.09) {
          nx = 0; ny = 0; nz = 1;
        } else if (_vB.z > rMaxZ - 0.09) {
          nx = 0; ny = 0; nz = -1;
        }
        // When pinned in open air, extend steel shaft + drop shadow onto the back wall so depth reads clearly
        const distBack = _vB.z - (rMinZ + 0.004);
        if (nz === 1 && distBack > 0.05) {
          slot.nailWallShaft.visible = true;
          slot.nailWallShaft.position.set(_vB.x, _vB.y, rMinZ + 0.004 + distBack * 0.5);
          slot.nailWallShaft.scale.set(1, distBack, 1);
          slot.nailWallShadow.visible = true;
          slot.nailWallShadow.position.set(_vB.x, _vB.y, rMinZ + 0.006);
        } else {
          slot.nailWallShaft.visible = false;
          slot.nailWallShadow.visible = false;
        }
        // Subtle taut tremor on the nail head as pull approaches the rip-out force limit
        let jitterX = 0;
        let jitterY = 0;
        if (load > 0.35) {
          const jAmp = (load - 0.35) * 0.0085;
          jitterX = Math.sin(t * 58.0 + m.slot * 2.1) * jAmp;
          jitterY = Math.cos(t * 64.0 + m.slot * 1.3) * jAmp;
        }
        slot.nailBody.position.set(_vB.x + jitterX, _vB.y + jitterY, _vB.z);
        _vC.set(nx, ny, nz).normalize();
        _quat.setFromUnitVectors(_up, _vC);
        slot.nailBody.quaternion.copy(_quat);

        // Shift washer & stress ring glow from calm crimson -> hot warning red under heavy load
        if (load > 0.35) {
          const hot = (load - 0.35) / 0.65;
          slot.nailWasherMat.emissive.setHex(0xff2a2a);
          slot.nailWasherMat.emissiveIntensity = 0.25 + hot * 1.1;
          slot.nailStressRing.visible = true;
          const pulse = 1.0 + hot * (0.35 + 0.25 * Math.sin(t * 24.0));
          slot.nailStressRing.scale.setScalar(pulse);
          slot.nailStressMat.opacity = 0.25 + hot * 0.65;
        } else {
          slot.nailWasherMat.emissiveIntensity = 0.0;
          slot.nailStressRing.visible = false;
        }

        // Taut elastic strain cord between nail anchor and stretched flesh
        _vC.subVectors(_vA, _vB);
        if (stretch > 0.009) {
          slot.nailCord.visible = true;
          slot.nailPinch.visible = true;
          slot.nailPinch.position.copy(_vA);
          slot.nailCord.position.copy(_vB).addScaledVector(_vC, 0.5);
          // Thins as it pulls taut, color shifts amber -> orange -> crimson!
          const thick = Math.max(0.55, 1.35 - load * 0.72);
          slot.nailCord.scale.set(thick, stretch, thick);
          _quat.setFromUnitVectors(_up, _vC.normalize());
          slot.nailCord.quaternion.copy(_quat);
          const cordCol = load < 0.45 ? 0xf59e0b : load < 0.78 ? 0xf97316 : 0xef4444;
          slot.nailCordMat.color.setHex(cordCol);
          slot.nailCordMat.emissive.setHex(cordCol);
          slot.nailCordMat.emissiveIntensity = 0.2 + load * 0.9;
        } else {
          slot.nailCord.visible = false;
          slot.nailPinch.visible = false;
        }
      } else if (m.kind === MARKER_KIND.FAN) {
        slot.fanGroup.visible = true;
        const fx = clampX(m.point[0], 0.065);
        const fy = clampY(m.point[1], 0.065);
        const fz = clampZ(m.point[2], 0.065);
        slot.fanGroup.position.set(fx, fy, fz);
        _vC.set(m.target[0], m.target[1], m.target[2]);
        if (_vC.lengthSq() < 1e-6) _vC.set(1, 0, 0);
        else _vC.normalize();
        _quat.setFromUnitVectors(_up, _vC);
        slot.fanGroup.quaternion.copy(_quat);
        slot.fanRotor.rotation.y = t * 14.0;
        for (let k = 0; k < slot.windLines.length; k++) {
          const wl = slot.windLines[k];
          const ud = wl.userData;
          const prog = (t * 2.2 + ud.phase) % 1.0;
          const dist = 0.05 + prog * 0.44;
          wl.position.set(Math.cos(ud.ang) * ud.rad, dist, Math.sin(ud.ang) * ud.rad);
          // Hide any wind streak that would poke outside the room walls
          const wx = fx + _vC.x * (dist + 0.05);
          const wy = fy + _vC.y * (dist + 0.05);
          const wz = fz + _vC.z * (dist + 0.05);
          wl.visible =
            wx >= rMinX + 0.02 && wx <= rMaxX - 0.02 &&
            wy >= rMinY + 0.02 && wy <= rMaxY - 0.02 &&
            wz >= rMinZ + 0.02 && wz <= rMaxZ - 0.02;
          const s = Math.sin(prog * Math.PI);
          wl.scale.set(1, 0.5 + s * 1.1, 1);
        }
      } else if (m.kind === MARKER_KIND.VORTEX) {
        slot.vortexGroup.visible = true;
        slot.vortexGroup.position.set(clampX(m.point[0], 0.1), clampY(m.point[1], 0.1), clampZ(m.point[2], 0.1));
        _vC.set(m.target[0], m.target[1], m.target[2]);
        if (_vC.lengthSq() < 1e-6) _vC.set(0, 1, 0);
        else _vC.normalize();
        _quat.setFromUnitVectors(_up, _vC);
        slot.vortexGroup.quaternion.copy(_quat);
        for (let k = 0; k < slot.vortexRings.length; k++) {
          const ring = slot.vortexRings[k];
          ring.rotation.z = t * (5.5 + k * 2.2) * (k % 2 === 0 ? 1 : -1);
          const sc = 0.72 + k * 0.34 + 0.08 * Math.sin(t * 4.0 + k);
          ring.scale.setScalar(sc);
        }
      } else if (m.kind === MARKER_KIND.RAY_HIT) {
        // §2.4: point = ray hit point, target = ray start
        slot.rayGroup.visible = true;
        _vA.set(m.target[0], m.target[1], m.target[2]); // start
        _vB.set(clampX(m.point[0], 0.02), clampY(m.point[1], 0.02), clampZ(m.point[2], 0.02)); // hit
        _vC.subVectors(_vB, _vA);
        const len = _vC.length();
        // Color by active ray tool (12 freeze cyan, 13 soften magenta-amber; fallback via slot parity)
        const isSoften = activeToolId === 13 || (activeToolId !== 12 && m.slot === 1);
        const beamCol = isSoften ? 0xf472b6 : 0x38bdf8;
        const haloCol = isSoften ? 0xfbbf24 : 0xbae6fd;
        slot.beamMat.color.setHex(beamCol);
        slot.hitHaloMat.color.setHex(haloCol);
        slot.hitHalo.position.copy(_vB);
        slot.hitHalo.scale.setScalar(0.85 + 0.25 * Math.sin(t * 14.0));

        if (len > 0.004) {
          slot.beam.visible = true;
          slot.coreBeam.visible = true;
          _quat.setFromUnitVectors(_up, _vC.normalize());
          const midX = (_vA.x + _vB.x) * 0.5;
          const midY = (_vA.y + _vB.y) * 0.5;
          const midZ = (_vA.z + _vB.z) * 0.5;
          slot.beam.position.set(midX, midY, midZ);
          slot.beam.quaternion.copy(_quat);
          const pulseW = 1.0 + 0.22 * Math.sin(t * 18.0);
          slot.beam.scale.set(pulseW, len, pulseW);

          slot.coreBeam.position.set(midX, midY, midZ);
          slot.coreBeam.quaternion.copy(_quat);
          slot.coreBeam.scale.set(0.85, len, 0.85);
        } else {
          slot.beam.visible = false;
          slot.coreBeam.visible = false;
        }
      } else {
        // PIN (0), GRAB (1), ANCHOR (2)
        slot.tetherGroup.visible = true;
        let colA = 0x2563eb;
        let colB = 0x38bdf8;
        if (m.kind === MARKER_KIND.PIN) {
          colA = 0xe11d48;
          colB = 0xfb7185;
        } else if (m.kind === MARKER_KIND.ANCHOR) {
          colA = 0xd97706;
          colB = 0xfbbf24;
        }
        slot.matA.color.setHex(colA);
        slot.matB.color.setHex(colB);
        slot.matRod.color.setHex(colB);

        _vA.set(clampX(m.point[0], 0.02), clampY(m.point[1], 0.02), clampZ(m.point[2], 0.02));
        _vB.set(clampX(m.target[0], 0.025), clampY(m.target[1], 0.025), clampZ(m.target[2], 0.025));
        slot.sphereA.position.copy(_vA);
        const isAnchor = m.kind === MARKER_KIND.ANCHOR;
        slot.sphereB.visible = !isAnchor;
        slot.anchorGem.visible = isAnchor;
        if (isAnchor) {
          slot.anchorGem.position.copy(_vB);
          slot.anchorGem.rotation.y = t * 2.2;
        } else {
          slot.sphereB.position.copy(_vB);
        }

        _vC.subVectors(_vB, _vA);
        const len = _vC.length();
        if (len > 0.004) {
          slot.rod.visible = true;
          slot.rod.position.copy(_vA).addScaledVector(_vC, 0.5);
          slot.rod.scale.set(1, len, 1);
          _quat.setFromUnitVectors(_up, _vC.normalize());
          slot.rod.quaternion.copy(_quat);
        } else {
          slot.rod.visible = false;
        }
      }
    }
  }
}
