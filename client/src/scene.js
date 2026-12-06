/**
 * Three.js WebGL2 scene for Squishy Studio:
 * - Toy lab room (2.4 x 1.6 x 1.5 m, crisp grid floor, studio lighting, soft shadows,
 *   camera-side wall z = +0.8 not drawn).
 * - Boop dual-material soft body (skin + torn interior, pre-allocated once to HELLO.limits,
 *   client-computed smooth normals honoring weld groups and sharp material rims).
 * - Anchor-driven expressive face rig(s).
 * - Props (sphere, rounded box, capsule) from SCENE & SNAPSHOT.
 * - Markers (pin, grab, anchor, fan, vortex, ray hit) from SNAPSHOT.
 * - Zero-latency local cursor and held-tool gizmo.
 * - Local orbit/zoom camera + fixed filmstrip camera presets.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { SurfaceBuffers } from "./normals.js";
import { MARKER_KIND } from "./protocol.js";

export const CAMERA_PRESETS = Object.freeze({
  default: { pos: [0.0, 0.42, 1.32], target: [0.0, 0.23, 0.0] },
  front: { pos: [0.0, 0.36, 1.18], target: [0.0, 0.22, 0.0] },
  three_quarter: { pos: [0.62, 0.48, 1.08], target: [0.0, 0.22, 0.0] },
  side: { pos: [1.06, 0.36, 0.06], target: [0.0, 0.22, 0.0] },
  top: { pos: [0.0, 1.32, 0.36], target: [0.0, 0.16, 0.0] },
  closeup: { pos: [0.04, 0.35, 0.56], target: [0.0, 0.29, 0.02] },
  tear: { pos: [0.34, 0.32, 0.62], target: [0.06, 0.22, 0.0] },
});

const PRESET_STYLES = {
  0: {
    // Jelly
    skin: 0x38d9a9,
    interior: 0x0f8a6d,
    roughness: 0.18,
    metalness: 0.02,
    clearcoat: 0.85,
    clearcoatRoughness: 0.12,
  },
  1: {
    // Gummy (default)
    skin: 0xff7f5c,
    interior: 0xc92a49,
    roughness: 0.32,
    metalness: 0.0,
    clearcoat: 0.5,
    clearcoatRoughness: 0.25,
  },
  2: {
    // Rubber
    skin: 0x4f86f7,
    interior: 0x24479e,
    roughness: 0.46,
    metalness: 0.02,
    clearcoat: 0.25,
    clearcoatRoughness: 0.38,
  },
  3: {
    // Dough
    skin: 0xf0be67,
    interior: 0xb86b28,
    roughness: 0.84,
    metalness: 0.0,
    clearcoat: 0.0,
    clearcoatRoughness: 0.9,
  },
};

const _vA = new THREE.Vector3();
const _vB = new THREE.Vector3();
const _vC = new THREE.Vector3();
const _vHead = new THREE.Vector3();
const _vR = new THREE.Vector3();
const _vU = new THREE.Vector3();
const _vF = new THREE.Vector3();
const _mat4 = new THREE.Matrix4();
const _quat = new THREE.Quaternion();
const _up = new THREE.Vector3(0, 1, 0);

/**
 * Create a rounded box BufferGeometry whose half-extents (hx, hy, hz) include `round`.
 * @param {number} hx
 * @param {number} hy
 * @param {number} hz
 * @param {number} round
 */
function createRoundedBoxGeometry(hx, hy, hz, round) {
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

/**
 * Generate a crisp procedural studio grid texture for the 2.4 m x 1.6 m floor.
 */
function createFloorTexture(roomW, roomD) {
  const canvas = document.createElement("canvas");
  canvas.width = 1200;
  canvas.height = 800;
  const ctx = canvas.getContext("2d");

  // Warm-cool studio alabaster mat base
  const grad = ctx.createRadialGradient(600, 400, 40, 600, 400, 680);
  grad.addColorStop(0, "#f2f5f9");
  grad.addColorStop(1, "#dde4ee");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  const pxPerM = canvas.width / roomW; // 500 px / m
  const minorStep = 0.05 * pxPerM; // 25 px
  const majorStep = 0.2 * pxPerM; // 100 px

  // Minor grid lines (5 cm)
  ctx.strokeStyle = "rgba(130, 150, 175, 0.22)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = 0; x <= canvas.width; x += minorStep) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, canvas.height);
  }
  for (let y = 0; y <= canvas.height; y += minorStep) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(canvas.width, y + 0.5);
  }
  ctx.stroke();

  // Major grid lines (20 cm)
  ctx.strokeStyle = "rgba(95, 118, 148, 0.42)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  for (let x = 0; x <= canvas.width; x += majorStep) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, canvas.height);
  }
  for (let y = 0; y <= canvas.height; y += majorStep) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(canvas.width, y + 0.5);
  }
  ctx.stroke();

  // Subtle center studio ring & crosshairs for depth reading
  ctx.strokeStyle = "rgba(85, 115, 155, 0.35)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(canvas.width / 2, canvas.height / 2, 0.25 * pxPerM, 0, Math.PI * 2);
  ctx.stroke();

  ctx.strokeStyle = "rgba(85, 115, 155, 0.22)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(canvas.width / 2, canvas.height / 2, 0.5 * pxPerM, 0, Math.PI * 2);
  ctx.stroke();

  // Room perimeter frame
  ctx.strokeStyle = "rgba(85, 110, 140, 0.55)";
  ctx.lineWidth = 6;
  ctx.strokeRect(3, 3, canvas.width - 6, canvas.height - 6);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/**
 * Subtle studio panel wall texture.
 */
function createWallTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 512;
  const ctx = canvas.getContext("2d");

  const grad = ctx.createLinearGradient(0, 0, 0, 512);
  grad.addColorStop(0, "#eef2f8");
  grad.addColorStop(0.88, "#e3e9f2");
  grad.addColorStop(0.92, "#cfd8e6");
  grad.addColorStop(1, "#c4cfdf");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 512);

  // Subtle lab wall seam lines
  ctx.strokeStyle = "rgba(120, 140, 168, 0.16)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let x = 128; x < 512; x += 128) {
    ctx.moveTo(x, 0);
    ctx.lineTo(x, 468);
  }
  ctx.moveTo(0, 468);
  ctx.lineTo(512, 468);
  ctx.stroke();

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

/**
 * Create one expressive face rig placed strictly from anchor points.
 */
function createFaceRig() {
  const group = new THREE.Group();
  group.visible = false;

  const scleraMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    roughness: 0.16,
    metalness: 0.0,
  });
  const pupilMat = new THREE.MeshStandardMaterial({
    color: 0x1e2230,
    roughness: 0.12,
    metalness: 0.05,
  });
  const shineMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
  const browMat = new THREE.MeshStandardMaterial({
    color: 0x2b2f42,
    roughness: 0.55,
  });
  const mouthMat = new THREE.MeshStandardMaterial({
    color: 0x2b2538,
    roughness: 0.45,
  });
  const mouthInnerMat = new THREE.MeshStandardMaterial({
    color: 0xd64b68,
    roughness: 0.35,
  });

  function makeEye() {
    const eye = new THREE.Group();
    const sclera = new THREE.Mesh(new THREE.SphereGeometry(0.0155, 18, 14), scleraMat);
    sclera.scale.set(0.92, 1.08, 0.46);
    sclera.castShadow = false;
    eye.add(sclera);

    const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.0086, 14, 12), pupilMat);
    pupil.scale.set(0.92, 1.05, 0.45);
    pupil.position.set(0, -0.0005, 0.0052);
    eye.add(pupil);

    const shine = new THREE.Mesh(new THREE.SphereGeometry(0.0032, 10, 8), shineMat);
    shine.position.set(0.0032, 0.0036, 0.0085);
    eye.add(shine);

    const brow = new THREE.Mesh(new THREE.CapsuleGeometry(0.0024, 0.012, 4, 8), browMat);
    brow.rotation.z = Math.PI / 2;
    brow.position.set(0, 0.0215, 0.002);
    eye.add(brow);

    return { root: eye, sclera, pupil, shine, brow };
  }

  const eyeL = makeEye();
  const eyeR = makeEye();
  group.add(eyeL.root, eyeR.root);

  // Mouth with switchable expression shapes
  const mouthRoot = new THREE.Group();

  // Gentle curved smile (torus arc)
  const smileGeo = new THREE.TorusGeometry(0.014, 0.0028, 10, 20, Math.PI * 0.72);
  const smileMesh = new THREE.Mesh(smileGeo, mouthMat);
  smileMesh.rotation.z = Math.PI * 1.14;
  smileMesh.position.set(0, 0.009, 0.002);
  mouthRoot.add(smileMesh);

  // Surprised / grabbed / airborne "O" mouth
  const openGroup = new THREE.Group();
  const openRing = new THREE.Mesh(new THREE.TorusGeometry(0.0105, 0.003, 10, 20), mouthMat);
  const openFill = new THREE.Mesh(new THREE.CircleGeometry(0.0095, 16), mouthInnerMat);
  openFill.position.z = -0.0005;
  openGroup.add(openRing, openFill);
  openGroup.position.set(0, 0, 0.002);
  openGroup.visible = false;
  mouthRoot.add(openGroup);

  // Flat / strained / limp mouth
  const flatMesh = new THREE.Mesh(new THREE.CapsuleGeometry(0.0028, 0.020, 4, 10), mouthMat);
  flatMesh.rotation.z = Math.PI / 2;
  flatMesh.position.set(0, 0, 0.002);
  flatMesh.visible = false;
  mouthRoot.add(flatMesh);

  group.add(mouthRoot);
  return { group, eyeL, eyeR, mouthRoot, smileMesh, openGroup, flatMesh };
}

/**
 * Place a face feature from (origin, rightPt, upPt, headCentre).
 */
function placeFeatureFromAnchors(obj, anc, idxOrigin, idxRight, idxUp, headIdx, outwardOffset) {
  _vHead.set(anc[headIdx * 3], anc[headIdx * 3 + 1], anc[headIdx * 3 + 2]);
  _vA.set(anc[idxOrigin * 3], anc[idxOrigin * 3 + 1], anc[idxOrigin * 3 + 2]);
  _vB.set(anc[idxRight * 3], anc[idxRight * 3 + 1], anc[idxRight * 3 + 2]);
  _vC.set(anc[idxUp * 3], anc[idxUp * 3 + 1], anc[idxUp * 3 + 2]);

  _vR.subVectors(_vB, _vA);
  _vU.subVectors(_vC, _vA);
  if (_vR.lengthSq() < 1e-10 || _vU.lengthSq() < 1e-10) return;
  _vR.normalize();
  _vF.crossVectors(_vR, _vU);
  if (_vF.lengthSq() < 1e-10) return;
  _vF.normalize();

  // Guarantee outward normal away from head centre
  const toSurfX = _vA.x - _vHead.x;
  const toSurfY = _vA.y - _vHead.y;
  const toSurfZ = _vA.z - _vHead.z;
  if (_vF.x * toSurfX + _vF.y * toSurfY + _vF.z * toSurfZ < 0) {
    _vF.negate();
  }
  _vU.crossVectors(_vF, _vR).normalize();
  _vR.crossVectors(_vU, _vF).normalize();

  _mat4.makeBasis(_vR, _vU, _vF);
  obj.quaternion.setFromRotationMatrix(_mat4);
  obj.position.copy(_vA).addScaledVector(_vF, outwardOffset);
}

export class StudioScene {
  /**
   * @param {HTMLCanvasElement} canvas
   */
  constructor(canvas) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      powerPreference: "high-performance",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(window.innerWidth, window.innerHeight, false);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.08;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;

    this.rendererInfo = this._readRendererInfo();

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xdbe3ee);

    this.camera = new THREE.PerspectiveCamera(
      40,
      window.innerWidth / Math.max(1, window.innerHeight),
      0.03,
      20.0
    );

    // Local orbit camera state
    this.camTarget = new THREE.Vector3(...CAMERA_PRESETS.default.target);
    this.camPos = new THREE.Vector3(...CAMERA_PRESETS.default.pos);
    this.camSpherical = new THREE.Spherical();
    this._syncSphericalFromPos();
    this._applyCamera();

    // Room bounds (default from §1.1, updated on HELLO)
    this.roomMin = [-1.2, 0.0, -0.8];
    this.roomMax = [1.2, 1.5, 0.8];

    this.roomGroup = new THREE.Group();
    this.stickyMeshes = new Map();
    this.scene.add(this.roomGroup);

    this._setupLights();
    this._buildRoom();

    // Soft-body buffers & meshes (allocated once on HELLO)
    /** @type {SurfaceBuffers | null} */
    this.surfaceBuffers = null;
    /** @type {THREE.BufferGeometry | null} */
    this.skinGeo = null;
    /** @type {THREE.BufferGeometry | null} */
    this.interiorGeo = null;
    /** @type {THREE.Mesh | null} */
    this.skinMesh = null;
    /** @type {THREE.Mesh | null} */
    this.interiorMesh = null;
    /** @type {Float32Array | null} */
    this.skinColors = null;
    /** @type {Float32Array | null} */
    this.interiorColors = null;
    this.currentPreset = 1;

    this.skinMaterial = new THREE.MeshPhysicalMaterial({
      color: PRESET_STYLES[1].skin,
      vertexColors: true,
      roughness: PRESET_STYLES[1].roughness,
      metalness: PRESET_STYLES[1].metalness,
      clearcoat: PRESET_STYLES[1].clearcoat,
      clearcoatRoughness: PRESET_STYLES[1].clearcoatRoughness,
    });
    this.interiorMaterial = new THREE.MeshPhysicalMaterial({
      color: PRESET_STYLES[1].interior,
      vertexColors: true,
      roughness: 0.24,
      metalness: 0.0,
      clearcoat: 0.65,
      clearcoatRoughness: 0.18,
      side: THREE.DoubleSide,
    });

    // Face rigs (up to max_bodies)
    this.faceRigs = [];
    this.faceGroup = new THREE.Group();
    this.scene.add(this.faceGroup);

    // Props
    this.propGroup = new THREE.Group();
    this.propMeshes = new Map();
    this.scene.add(this.propGroup);

    // Markers (pooled)
    this.markerGroup = new THREE.Group();
    this.scene.add(this.markerGroup);
    this.markerPool = [];

    // Zero-latency local cursor + held tool gizmo
    this.cursorGroup = this._createCursorGizmo();
    this.scene.add(this.cursorGroup);
  }

  _readRendererInfo() {
    const gl = this.renderer.getContext();
    const ext = gl.getExtension("WEBGL_debug_renderer_info");
    const vendor = ext
      ? String(gl.getParameter(ext.UNMASKED_VENDOR_WEBGL))
      : String(gl.getParameter(gl.VENDOR));
    const renderer = ext
      ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL))
      : String(gl.getParameter(gl.RENDERER));
    const webglVersion = String(gl.getParameter(gl.VERSION));
    return { vendor, renderer, webglVersion };
  }

  _setupLights() {
    const hemi = new THREE.HemisphereLight(0xffffff, 0xc3d1e4, 0.85);
    hemi.position.set(0, 1.5, 0);
    this.scene.add(hemi);

    const key = new THREE.DirectionalLight(0xfffaf2, 1.35);
    key.position.set(0.95, 1.75, 1.25);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.camera.near = 0.2;
    key.shadow.camera.far = 4.5;
    key.shadow.camera.left = -1.45;
    key.shadow.camera.right = 1.45;
    key.shadow.camera.top = 1.35;
    key.shadow.camera.bottom = -1.0;
    key.shadow.bias = -0.0008;
    key.shadow.normalBias = 0.012;
    key.shadow.radius = 3.0;
    this.scene.add(key);

    const rim = new THREE.DirectionalLight(0xd9e8ff, 0.65);
    rim.position.set(-1.1, 1.2, -0.6);
    this.scene.add(rim);

    const fill = new THREE.PointLight(0xfff4e8, 0.35, 4.0);
    fill.position.set(0.0, 1.38, 0.3);
    this.scene.add(fill);
  }

  _buildRoom() {
    while (this.roomGroup.children.length) {
      this.roomGroup.remove(this.roomGroup.children[0]);
    }
    this.stickyMeshes.clear();

    const w = this.roomMax[0] - this.roomMin[0];
    const h = this.roomMax[1] - this.roomMin[1];
    const d = this.roomMax[2] - this.roomMin[2];
    const cx = (this.roomMin[0] + this.roomMax[0]) * 0.5;
    const cy = (this.roomMin[1] + this.roomMax[1]) * 0.5;
    const cz = (this.roomMin[2] + this.roomMax[2]) * 0.5;

    const floorTex = createFloorTexture(w, d);
    const wallTex = createWallTexture();

    const floorMat = new THREE.MeshStandardMaterial({
      map: floorTex,
      roughness: 0.72,
      metalness: 0.02,
    });
    const wallMat = new THREE.MeshStandardMaterial({
      map: wallTex,
      roughness: 0.85,
      metalness: 0.0,
    });
    const ceilingMat = new THREE.MeshStandardMaterial({
      color: 0xf4f7fb,
      roughness: 0.9,
    });

    // Plane 0: floor y = roomMin[1]
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(w, d), floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.set(cx, this.roomMin[1], cz);
    floor.receiveShadow = true;
    this.roomGroup.add(floor);

    // Plane 1: ceiling y = roomMax[1]
    const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(w, d), ceilingMat);
    ceiling.rotation.x = Math.PI / 2;
    ceiling.position.set(cx, this.roomMax[1], cz);
    this.roomGroup.add(ceiling);

    // Recessed studio ceiling softboxes (purely decorative)
    const panelMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    for (const sx of [-0.48, 0.48]) {
      const panel = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.42), panelMat);
      panel.rotation.x = Math.PI / 2;
      panel.position.set(cx + sx, this.roomMax[1] - 0.002, cz);
      this.roomGroup.add(panel);
    }

    // Plane 2: left wall x = roomMin[0]
    const leftWall = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wallMat);
    leftWall.rotation.y = Math.PI / 2;
    leftWall.position.set(this.roomMin[0], cy, cz);
    leftWall.receiveShadow = true;
    this.roomGroup.add(leftWall);

    // Plane 3: right wall x = roomMax[0]
    const rightWall = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wallMat);
    rightWall.rotation.y = -Math.PI / 2;
    rightWall.position.set(this.roomMax[0], cy, cz);
    rightWall.receiveShadow = true;
    this.roomGroup.add(rightWall);

    // Plane 4: back wall z = roomMin[2]
    const backWall = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wallMat);
    backWall.position.set(cx, cy, this.roomMin[2]);
    backWall.receiveShadow = true;
    this.roomGroup.add(backWall);

    // Plane 5 (front wall z = roomMax[2]) is deliberately NOT drawn (§2.9).

    // Subtle corner trim lines for depth clarity
    const lineMat = new THREE.LineBasicMaterial({ color: 0xb4c2d4 });
    const cornerPts = [
      // Back-left vertical
      new THREE.Vector3(this.roomMin[0], this.roomMin[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMin[0], this.roomMax[1], this.roomMin[2]),
      // Back-right vertical
      new THREE.Vector3(this.roomMax[0], this.roomMin[1], this.roomMin[2]),
      new THREE.Vector3(this.roomMax[0], this.roomMax[1], this.roomMin[2]),
      // Back-bottom horizontal
      new THREE.Vector3(this.roomMin[0], this.roomMin[1] + 0.001, this.roomMin[2]),
      new THREE.Vector3(this.roomMax[0], this.roomMin[1] + 0.001, this.roomMin[2]),
    ];
    this.roomGroup.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(cornerPts), lineMat));

    // Sticky-surface overlays (hidden until plane id appears in SCENE.sticky_surfaces)
    const stickyMat = new THREE.MeshPhysicalMaterial({
      color: 0xa3e635,
      roughness: 0.15,
      transparent: true,
      opacity: 0.34,
      depthWrite: false,
    });
    const specs = [
      { id: 0, w, h: d, pos: [cx, this.roomMin[1] + 0.002, cz], rot: [-Math.PI / 2, 0, 0] },
      { id: 1, w, h: d, pos: [cx, this.roomMax[1] - 0.002, cz], rot: [Math.PI / 2, 0, 0] },
      { id: 2, w: d, h, pos: [this.roomMin[0] + 0.002, cy, cz], rot: [0, Math.PI / 2, 0] },
      { id: 3, w: d, h, pos: [this.roomMax[0] - 0.002, cy, cz], rot: [0, -Math.PI / 2, 0] },
      { id: 4, w, h, pos: [cx, cy, this.roomMin[2] + 0.002], rot: [0, 0, 0] },
    ];
    for (const s of specs) {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(s.w - 0.04, s.h - 0.04), stickyMat);
      m.position.set(...s.pos);
      m.rotation.set(...s.rot);
      m.visible = false;
      this.roomGroup.add(m);
      this.stickyMeshes.set(s.id, m);
    }
  }

  _createCursorGizmo() {
    const g = new THREE.Group();
    g.visible = false;

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(0.024, 0.0028, 10, 28),
      new THREE.MeshBasicMaterial({ color: 0x2563eb, transparent: true, opacity: 0.85, depthTest: false })
    );
    ring.renderOrder = 20;
    g.add(ring);

    const dot = new THREE.Mesh(
      new THREE.SphereGeometry(0.006, 12, 10),
      new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false })
    );
    dot.renderOrder = 21;
    g.add(dot);

    g.userData = { ring, dot };
    return g;
  }

  /**
   * Allocate GPU buffers once to HELLO.limits (§2.1).
   * @param {any} hello
   */
  configureFromHello(hello) {
    if (hello.room && Array.isArray(hello.room.min) && Array.isArray(hello.room.max)) {
      this.roomMin = hello.room.min.slice(0, 3);
      this.roomMax = hello.room.max.slice(0, 3);
      this._buildRoom();
    }

    const limits = hello.limits || {};
    const maxVerts = Math.max(1024, limits.max_verts || 20000);
    const maxTris = Math.max(1024, limits.max_tris || 40000);
    const maxBodies = Math.max(1, limits.max_bodies || 4);

    if (
      !this.surfaceBuffers ||
      this.surfaceBuffers.maxVerts !== maxVerts ||
      this.surfaceBuffers.maxTris !== maxTris
    ) {
      if (this.skinMesh) {
        this.scene.remove(this.skinMesh);
        this.skinGeo.dispose();
      }
      if (this.interiorMesh) {
        this.scene.remove(this.interiorMesh);
        this.interiorGeo.dispose();
      }

      this.surfaceBuffers = new SurfaceBuffers(maxVerts, maxTris);
      this.skinColors = new Float32Array(maxVerts * 3).fill(1.0);
      this.interiorColors = new Float32Array(maxVerts * 3).fill(1.0);

      const sharedPosAttr = new THREE.BufferAttribute(this.surfaceBuffers.weldedPos, 3);
      sharedPosAttr.setUsage(THREE.DynamicDrawUsage);

      this.skinGeo = new THREE.BufferGeometry();
      this.skinGeo.setAttribute("position", sharedPosAttr);
      const skinNormAttr = new THREE.BufferAttribute(this.surfaceBuffers.skinNormals, 3);
      skinNormAttr.setUsage(THREE.DynamicDrawUsage);
      this.skinGeo.setAttribute("normal", skinNormAttr);
      this.skinGeo.setAttribute("color", new THREE.BufferAttribute(this.skinColors, 3));
      this.skinGeo.setIndex(new THREE.BufferAttribute(this.surfaceBuffers.skinIndices, 1));
      this.skinGeo.setDrawRange(0, 0);
      this.skinGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);

      this.interiorGeo = new THREE.BufferGeometry();
      this.interiorGeo.setAttribute("position", sharedPosAttr);
      const intNormAttr = new THREE.BufferAttribute(this.surfaceBuffers.interiorNormals, 3);
      intNormAttr.setUsage(THREE.DynamicDrawUsage);
      this.interiorGeo.setAttribute("normal", intNormAttr);
      this.interiorGeo.setAttribute("color", new THREE.BufferAttribute(this.interiorColors, 3));
      this.interiorGeo.setIndex(new THREE.BufferAttribute(this.surfaceBuffers.interiorIndices, 1));
      this.interiorGeo.setDrawRange(0, 0);
      this.interiorGeo.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0.5, 0), 3.0);

      this.skinMesh = new THREE.Mesh(this.skinGeo, this.skinMaterial);
      this.skinMesh.castShadow = true;
      this.skinMesh.receiveShadow = true;
      this.skinMesh.frustumCulled = false;

      this.interiorMesh = new THREE.Mesh(this.interiorGeo, this.interiorMaterial);
      this.interiorMesh.castShadow = true;
      this.interiorMesh.receiveShadow = true;
      this.interiorMesh.frustumCulled = false;

      this.scene.add(this.skinMesh, this.interiorMesh);
    }

    // Ensure enough face rigs
    while (this.faceRigs.length < maxBodies) {
      const rig = createFaceRig();
      this.faceRigs.push(rig);
      this.faceGroup.add(rig.group);
    }

    if (typeof hello.default_preset === "number") {
      this._applyPresetStyle(hello.default_preset);
    }
  }

  /**
   * Synchronize props and sticky surfaces from SCENE (§2.6).
   * @param {any} sceneMsg
   */
  applyScene(sceneMsg) {
    if (!sceneMsg) return;
    if (sceneMsg.settings && typeof sceneMsg.settings.preset === "number") {
      this._applyPresetStyle(sceneMsg.settings.preset);
    }

    // Sticky surfaces
    const stickySet = new Set(sceneMsg.sticky_surfaces || []);
    for (const [planeId, mesh] of this.stickyMeshes) {
      mesh.visible = stickySet.has(planeId);
    }

    // Props
    const liveIds = new Set();
    for (const p of sceneMsg.props || []) {
      liveIds.add(p.id);
      if (!this.propMeshes.has(p.id)) {
        const mesh = this._createPropMesh(p);
        mesh.visible = false;
        this.propGroup.add(mesh);
        this.propMeshes.set(p.id, mesh);
      }
    }
    for (const [id, mesh] of this.propMeshes) {
      if (!liveIds.has(id)) {
        this.propGroup.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.dispose();
        this.propMeshes.delete(id);
      }
    }
  }

  _createPropMesh(p) {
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
    const mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(p.colour || "#ff7a59"),
      roughness: 0.36,
      metalness: 0.08,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    return mesh;
  }

  _applyPresetStyle(presetId) {
    const style = PRESET_STYLES[presetId] || PRESET_STYLES[1];
    this.currentPreset = presetId;
    this.skinMaterial.color.setHex(style.skin);
    this.skinMaterial.roughness = style.roughness;
    this.skinMaterial.metalness = style.metalness;
    this.skinMaterial.clearcoat = style.clearcoat;
    this.skinMaterial.clearcoatRoughness = style.clearcoatRoughness;
    this.interiorMaterial.color.setHex(style.interior);
  }

  /**
   * Update soft-body geometry, face rigs, props, and markers for one rendered frame.
   * @param {import("./state.js").ClientState} state
   * @param {any} frame
   */
  updateFromFrame(state, frame) {
    if (!this.surfaceBuffers || !this.skinGeo || !this.interiorGeo) return;

    // 1. Rebuild index buffers on topology change
    if (state.topoDirty) {
      this.surfaceBuffers.rebuildIndices(state.tri, state.triMaterial, state.nTris);
      this.skinGeo.index.needsUpdate = true;
      this.skinGeo.setDrawRange(0, this.surfaceBuffers.skinIndexCount);
      this.interiorGeo.index.needsUpdate = true;
      this.interiorGeo.setDrawRange(0, this.surfaceBuffers.interiorIndexCount);
      state.topoDirty = false;
      state.vattrDirty = true;
    }

    // 2. Update preset style from primary buddy record if changed
    if (frame.bodies && frame.bodies.length > 0) {
      const p0 = frame.bodies[0].preset;
      if (p0 !== this.currentPreset) {
        this._applyPresetStyle(p0);
      }
    }

    // 3. Update vertex colors from restPos shading + VERTEX_ATTR (frost, soften, glue, damage)
    if (state.vattrDirty) {
      this._updateVertexColors(state);
      state.vattrDirty = false;
    }

    // 4. Weld positions and recompute per-material smooth normals
    this.surfaceBuffers.updatePositionsAndNormals(frame.pos, state.weld, state.nVerts);
    this.skinGeo.attributes.position.needsUpdate = true;
    this.skinGeo.attributes.normal.needsUpdate = true;
    if (this.surfaceBuffers.interiorIndexCount > 0) {
      this.interiorGeo.attributes.normal.needsUpdate = true;
    }

    // 5. Update anchor-driven face rig(s)
    this._updateFaces(state, frame);

    // 6. Update props
    const seenProps = new Set();
    for (const p of frame.props) {
      const mesh = this.propMeshes.get(p.prop);
      if (!mesh) continue;
      mesh.visible = true;
      mesh.position.set(p.pos[0], p.pos[1], p.pos[2]);
      mesh.quaternion.set(p.quat[0], p.quat[1], p.quat[2], p.quat[3]);
      seenProps.add(p.prop);
    }
    for (const [id, mesh] of this.propMeshes) {
      if (!seenProps.has(id)) mesh.visible = false;
    }

    // 7. Update snapshot markers (pin, grab, anchor, fan, vortex, ray hit)
    this._updateMarkers(frame.markers);
  }

  _updateVertexColors(state) {
    const n = state.nVerts;
    const sc = this.skinColors;
    const ic = this.interiorColors;
    const rp = state.restPos;
    const va = state.vattr;

    for (let i = 0; i < n; i++) {
      const o3 = i * 3;
      const o4 = i * 4;
      const yNorm = Math.min(1, Math.max(0, rp[o3 + 1] / 0.42));
      // Gentle vertical soft-toy shading gradient
      let r = 0.90 + 0.10 * yNorm;
      let g = 0.89 + 0.11 * yNorm;
      let b = 0.90 + 0.10 * yNorm;

      const frost = va[o4] / 255;
      const soften = va[o4 + 1] / 255;
      const glue = va[o4 + 2] / 255;
      const damage = va[o4 + 3] / 255;

      if (frost > 0) {
        r = r * (1 - frost * 0.55) + 0.72 * (frost * 0.55);
        g = g * (1 - frost * 0.55) + 0.96 * (frost * 0.55);
        b = b * (1 - frost * 0.55) + 1.0 * (frost * 0.55);
      }
      if (soften > 0) {
        r = r * (1 - soften * 0.4) + 1.0 * (soften * 0.4);
        g = g * (1 - soften * 0.4) + 0.78 * (soften * 0.4);
        b = b * (1 - soften * 0.4) + 0.88 * (soften * 0.4);
      }
      if (glue > 0) {
        r = r * (1 - glue * 0.5) + 0.75 * (glue * 0.5);
        g = g * (1 - glue * 0.5) + 0.98 * (glue * 0.5);
        b = b * (1 - glue * 0.5) + 0.35 * (glue * 0.5);
      }
      if (damage > 0) {
        r = Math.min(1, r + damage * 0.25);
        g = Math.max(0.3, g - damage * 0.45);
        b = Math.max(0.3, b - damage * 0.45);
      }

      sc[o3] = r;
      sc[o3 + 1] = g;
      sc[o3 + 2] = b;

      // Subtle fleshy/jelly depth variation for interior material
      const radial = Math.min(1, Math.hypot(rp[o3], rp[o3 + 2]) / 0.12);
      const shade = 0.82 + 0.18 * (1 - radial);
      ic[o3] = shade;
      ic[o3 + 1] = shade * 0.92;
      ic[o3 + 2] = shade * 0.94;
    }

    this.skinGeo.attributes.color.needsUpdate = true;
    this.interiorGeo.attributes.color.needsUpdate = true;
  }

  _updateFaces(state, frame) {
    const bodiesMeta = state.scene?.bodies || [{ id: 0, kind: "buddy", anchor_first: 0 }];
    const anchorCount = (state.hello?.anchors || []).length || 10;
    const bodySnapMap = new Map(frame.bodies.map((b) => [b.body, b]));

    let rigIdx = 0;
    for (const bm of bodiesMeta) {
      if (bm.kind !== "buddy" || rigIdx >= this.faceRigs.length) continue;
      const rig = this.faceRigs[rigIdx++];
      const base = bm.anchor_first || 0;
      if (base + anchorCount > frame.nAnchors || anchorCount < 10) {
        rig.group.visible = false;
        continue;
      }
      rig.group.visible = true;
      const anc = frame.anchors;
      // Order: 0 head_centre, 1 eye_l, 2 eye_l_right, 3 eye_l_up,
      //        4 eye_r, 5 eye_r_right, 6 eye_r_up, 7 mouth, 8 mouth_right, 9 mouth_up
      placeFeatureFromAnchors(rig.eyeL.root, anc, base + 1, base + 2, base + 3, base + 0, 0.0028);
      placeFeatureFromAnchors(rig.eyeR.root, anc, base + 4, base + 5, base + 6, base + 0, 0.0028);
      placeFeatureFromAnchors(rig.mouthRoot, anc, base + 7, base + 8, base + 9, base + 0, 0.0032);

      // Simple state-driven expressions (M1; rich reactive face arrives in M3)
      const bSnap = bodySnapMap.get(bm.id);
      const st = bSnap ? bSnap.state : 0;
      const strain = bSnap ? Math.min(1, bSnap.tear_progress || 0) : 0;

      const surprised = st === 7 || st === 8 || st === 3;
      const strained = strain > 0.55 || st === 4 || st === 6;

      rig.smileMesh.visible = !surprised && !strained;
      rig.openGroup.visible = surprised && !strained;
      rig.flatMesh.visible = strained;

      const eyeScaleY = st === 6 ? 0.65 : surprised ? 1.15 : 1.0;
      const pupilScale = surprised ? 0.84 : strained ? 0.78 : 1.0;
      rig.eyeL.sclera.scale.set(0.92, 1.08 * eyeScaleY, 0.46);
      rig.eyeR.sclera.scale.set(0.92, 1.08 * eyeScaleY, 0.46);
      rig.eyeL.pupil.scale.set(0.92 * pupilScale, 1.05 * pupilScale, 0.45);
      rig.eyeR.pupil.scale.set(0.92 * pupilScale, 1.05 * pupilScale, 0.45);

      // Eyebrow tilt (eyeL is +X, eyeR is -X)
      const browTilt = strained ? 0.35 : surprised ? -0.22 : 0.06;
      rig.eyeL.brow.rotation.z = Math.PI / 2 - browTilt;
      rig.eyeR.brow.rotation.z = Math.PI / 2 + browTilt;
    }
    for (let i = rigIdx; i < this.faceRigs.length; i++) {
      this.faceRigs[i].group.visible = false;
    }
  }

  _ensureMarkerPool(count) {
    while (this.markerPool.length < count) {
      const group = new THREE.Group();
      const sphereA = new THREE.Mesh(
        new THREE.SphereGeometry(0.014, 14, 10),
        new THREE.MeshStandardMaterial({ color: 0x2563eb, roughness: 0.3 })
      );
      const sphereB = new THREE.Mesh(
        new THREE.SphereGeometry(0.011, 14, 10),
        new THREE.MeshStandardMaterial({ color: 0x60a5fa, roughness: 0.3 })
      );
      const rod = new THREE.Mesh(
        new THREE.CylinderGeometry(0.004, 0.004, 1.0, 8),
        new THREE.MeshStandardMaterial({ color: 0x3b82f6, roughness: 0.35 })
      );
      group.add(sphereA, sphereB, rod);
      group.visible = false;
      this.markerGroup.add(group);
      this.markerPool.push({ group, sphereA, sphereB, rod });
    }
  }

  _updateMarkers(markers) {
    this._ensureMarkerPool(markers.length);
    for (let i = 0; i < this.markerPool.length; i++) {
      const slot = this.markerPool[i];
      if (i >= markers.length) {
        slot.group.visible = false;
        continue;
      }
      const m = markers[i];
      slot.group.visible = true;

      let colA = 0x2563eb;
      let colB = 0x60a5fa;
      if (m.kind === MARKER_KIND.PIN) {
        colA = 0xe11d48;
        colB = 0xfb7185;
      } else if (m.kind === MARKER_KIND.GRAB) {
        colA = 0x2563eb;
        colB = 0x38bdf8;
      } else if (m.kind === MARKER_KIND.ANCHOR) {
        colA = 0xd97706;
        colB = 0xfbbf24;
      } else if (m.kind === MARKER_KIND.FAN || m.kind === MARKER_KIND.VORTEX) {
        colA = 0x0d9488;
        colB = 0x5eead4;
      } else if (m.kind === MARKER_KIND.RAY_HIT) {
        colA = 0x7c3aed;
        colB = 0xc4b5fd;
      }
      slot.sphereA.material.color.setHex(colA);
      slot.sphereB.material.color.setHex(colB);
      slot.rod.material.color.setHex(colB);

      _vA.set(m.point[0], m.point[1], m.point[2]);
      _vB.set(m.target[0], m.target[1], m.target[2]);
      slot.sphereA.position.copy(_vA);
      slot.sphereB.position.copy(_vB);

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

  /**
   * Update zero-latency local cursor / held-tool gizmo (§6).
   * @param {boolean} visible
   * @param {number[] | null} worldPos
   * @param {boolean} acting
   * @param {number} toolId
   */
  updateLocalCursor(visible, worldPos, acting, toolId) {
    if (!visible || !worldPos) {
      this.cursorGroup.visible = false;
      return;
    }
    this.cursorGroup.visible = true;
    this.cursorGroup.position.set(worldPos[0], worldPos[1], worldPos[2]);
    this.cursorGroup.quaternion.copy(this.camera.quaternion);
    const { ring, dot } = this.cursorGroup.userData;
    const scale = acting ? 1.28 : 0.92;
    ring.scale.setScalar(scale);
    let color = 0x2563eb;
    if (toolId === 2) color = 0xe11d48; // pin
    else if (toolId === 15) color = 0xef4444; // blade
    else if (toolId === 3 || toolId === 4 || toolId === 5) color = 0xf59e0b; // props
    ring.material.color.setHex(acting ? 0x0ea5e9 : color);
    dot.visible = acting;
  }

  // ---- Camera API ----

  _syncSphericalFromPos() {
    const offset = _vA.subVectors(this.camPos, this.camTarget);
    this.camSpherical.setFromVector3(offset);
  }

  _applyCamera() {
    this.camPos.setFromSpherical(this.camSpherical).add(this.camTarget);
    this.camera.position.copy(this.camPos);
    this.camera.lookAt(this.camTarget);
    this.camera.updateMatrixWorld();
  }

  /**
   * Orbit camera locally (never sent to server).
   * @param {number} deltaX
   * @param {number} deltaY
   */
  orbitBy(deltaX, deltaY) {
    this.camSpherical.theta -= deltaX * 0.0065;
    this.camSpherical.phi = Math.max(
      0.18,
      Math.min(Math.PI * 0.48, this.camSpherical.phi - deltaY * 0.0065)
    );
    this._applyCamera();
  }

  /**
   * Pan camera target locally within room bounds.
   * @param {number} deltaX
   * @param {number} deltaY
   */
  panBy(deltaX, deltaY) {
    const speed = this.camSpherical.radius * 0.0012;
    const right = _vR.setFromMatrixColumn(this.camera.matrixWorld, 0);
    const up = _vU.setFromMatrixColumn(this.camera.matrixWorld, 1);
    this.camTarget.addScaledVector(right, -deltaX * speed);
    this.camTarget.addScaledVector(up, deltaY * speed);
    this.camTarget.x = Math.max(this.roomMin[0] * 0.7, Math.min(this.roomMax[0] * 0.7, this.camTarget.x));
    this.camTarget.y = Math.max(0.05, Math.min(this.roomMax[1] - 0.15, this.camTarget.y));
    this.camTarget.z = Math.max(this.roomMin[2] * 0.7, Math.min(this.roomMax[2] * 0.7, this.camTarget.z));
    this._applyCamera();
  }

  /**
   * Zoom camera locally.
   * @param {number} delta
   */
  zoomBy(delta) {
    this.camSpherical.radius = Math.max(
      0.42,
      Math.min(2.35, this.camSpherical.radius * (1 + delta * 0.0012))
    );
    this._applyCamera();
  }

  /** @param {string} name */
  setCameraPreset(name) {
    const preset = CAMERA_PRESETS[name] || CAMERA_PRESETS.default;
    this.setCamera(preset.pos, preset.target);
  }

  /**
   * @param {number[]} pos
   * @param {number[]} target
   */
  setCamera(pos, target) {
    this.camPos.set(pos[0], pos[1], pos[2]);
    this.camTarget.set(target[0], target[1], target[2]);
    this._syncSphericalFromPos();
    this._applyCamera();
  }

  /**
   * Compute world ray from CSS pixel coordinates.
   * @param {number} clientX
   * @param {number} clientY
   */
  getRayFromClientPoint(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    const ndcX = ((clientX - rect.left) / Math.max(1, rect.width)) * 2 - 1;
    const ndcY = -(((clientY - rect.top) / Math.max(1, rect.height)) * 2 - 1);

    const origin = this.camera.position;
    _vA.set(ndcX, ndcY, 0.5).unproject(this.camera).sub(origin).normalize();
    _vF.set(0, 0, -1).applyQuaternion(this.camera.quaternion).normalize();

    return {
      origin: [origin.x, origin.y, origin.z],
      dir: [_vA.x, _vA.y, _vA.z],
      camForward: [_vF.x, _vF.y, _vF.z],
    };
  }

  /**
   * Intersect ray with plane passing through `planePoint` with normal `camForward`.
   */
  intersectViewPlane(ray, planePoint, depthOffset = 0) {
    const px = planePoint[0] + ray.camForward[0] * depthOffset;
    const py = planePoint[1] + ray.camForward[1] * depthOffset;
    const pz = planePoint[2] + ray.camForward[2] * depthOffset;
    const denom =
      ray.dir[0] * ray.camForward[0] +
      ray.dir[1] * ray.camForward[1] +
      ray.dir[2] * ray.camForward[2];
    if (Math.abs(denom) < 1e-5) return null;
    const t =
      ((px - ray.origin[0]) * ray.camForward[0] +
        (py - ray.origin[1]) * ray.camForward[1] +
        (pz - ray.origin[2]) * ray.camForward[2]) /
      denom;
    if (t <= 0) return null;
    return [
      ray.origin[0] + ray.dir[0] * t,
      ray.origin[1] + ray.dir[1] * t,
      ray.origin[2] + ray.dir[2] * t,
    ];
  }

  /**
   * Project a world point to CSS pixels for test hooks.
   * @param {number} x
   * @param {number} y
   * @param {number} z
   */
  projectToScreen(x, y, z) {
    const rect = this.canvas.getBoundingClientRect();
    _vA.set(x, y, z).project(this.camera);
    return {
      x: rect.left + (_vA.x * 0.5 + 0.5) * rect.width,
      y: rect.top + (-_vA.y * 0.5 + 0.5) * rect.height,
    };
  }

  resize() {
    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h, false);
  }

  render() {
    this.renderer.render(this.scene, this.camera);
  }
}
