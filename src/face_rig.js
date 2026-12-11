/**
 * Expressive Three.js reactive face rig for Boop (M3).
 *
 * Driven strictly from the 3-anchor feature frames computed by face_logic.js
 * (never a rigid head transform), preserving squash, stretch, and bounded shear.
 * Pre-allocates all geometries, materials, and scratch arrays once at creation:
 * zero per-frame heap allocations.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import {
  BuddyFaceController,
  DEFAULT_ANCHOR_REST_SPACING,
  TENSE_FACE,
  clamp,
  computeAnchorFrame,
} from "./face_logic.js";

const MOUTH_SEGS = 16;
const MOUTH_PTS = MOUTH_SEGS + 1;
const LID_COLS = 8;
const LID_ROWS = 3;

const _tmpColorA = new THREE.Color();
const _tmpColorB = new THREE.Color();
const _skinColor = new THREE.Color(0xff7f5c);
const _lidColor = new THREE.Color(0xe66a49);
const _whiteColor = new THREE.Color(0xffffff);
const _frostScleraColor = new THREE.Color(0xdcf5ff);
const _normalIrisColor = new THREE.Color(0x28344f);
const _frostIrisColor = new THREE.Color(0x38bdf8);
const _normalTeethColor = new THREE.Color(0xf8fafc);
const _frostTeethColor = new THREE.Color(0xdbf4ff);

/**
 * Create a curved ellipsoid-hugging eyelid patch geometry (pre-allocated).
 * Updated in-place each frame as upper/lower lid coverage changes.
 */
function createLidPatchGeometry() {
  const nVerts = (LID_COLS + 1) * (LID_ROWS + 1);
  const pos = new Float32Array(nVerts * 3);
  const norm = new Float32Array(nVerts * 3);
  const indices = [];
  for (let r = 0; r < LID_ROWS; r++) {
    for (let c = 0; c < LID_COLS; c++) {
      const i0 = r * (LID_COLS + 1) + c;
      const i1 = i0 + 1;
      const i2 = i0 + (LID_COLS + 1);
      const i3 = i2 + 1;
      indices.push(i0, i2, i1, i1, i2, i3);
    }
  }
  const geo = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(pos, 3);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  const normAttr = new THREE.BufferAttribute(norm, 3);
  normAttr.setUsage(THREE.DynamicDrawUsage);
  geo.setAttribute("position", posAttr);
  geo.setAttribute("normal", normAttr);
  geo.setIndex(indices);
  return { geo, pos, norm, posAttr, normAttr };
}

/**
 * Update an eyelid patch + lash rim along the front surface of the sclera ellipsoid.
 * Zero allocations.
 */
function updateLidPatch(patch, lashPatch, isUpper, coverage, tilt, rx, ry, rz) {
  const cov = clamp(coverage, 0, 1);
  const visible = cov > 0.035;
  if (!visible) return false;

  const pos = patch.pos;
  const norm = patch.norm;
  const lPos = lashPatch.pos;
  const lNorm = lashPatch.norm;

  const lidZBoost = 0.0013;
  const lashZBoost = 0.0019;
  const lashThick = 0.0022;

  for (let c = 0; c <= LID_COLS; c++) {
    const u = -1 + 2 * (c / LID_COLS); // -1..+1
    const x = u * rx * 1.03;
    const xNorm = clamp(x / (rx * 1.06), -0.98, 0.98);
    const yBound = ry * Math.sqrt(Math.max(0.02, 1 - xNorm * xNorm));

    // Edge position along y with optional angry/droopy slant
    const slantOffset = tilt * u * ry * 0.28;
    let yOuter;
    let yEdge;
    if (isUpper) {
      yOuter = yBound * 1.03;
      yEdge = clamp(ry * (1.02 - 2.02 * cov) + slantOffset, -yBound * 1.02, yOuter - 0.0005);
    } else {
      yOuter = -yBound * 1.03;
      yEdge = clamp(ry * (-1.02 + 1.55 * cov) + slantOffset, yOuter + 0.0005, yBound * 0.6);
    }

    // Fill hood rows from outer rim to eyelid edge
    for (let r = 0; r <= LID_ROWS; r++) {
      const frac = r / LID_ROWS; // 0 = outer rim, 1 = lash edge
      const y = isUpper ? yOuter + (yEdge - yOuter) * frac : yEdge + (yOuter - yEdge) * frac;
      const yn = clamp(y / (ry * 1.06), -0.98, 0.98);
      const radial2 = xNorm * xNorm + yn * yn;
      const zDome = rz * Math.sqrt(Math.max(0.02, 1 - Math.min(0.98, radial2)));
      const idx = (r * (LID_COLS + 1) + c) * 3;
      pos[idx] = x;
      pos[idx + 1] = y;
      pos[idx + 2] = zDome + lidZBoost;

      // Approximate ellipsoid outward normal
      const nx = x / (rx * rx);
      const ny = y / (ry * ry);
      const nz = Math.max(0.15, zDome) / (rz * rz);
      const inv = 1 / (Math.hypot(nx, ny, nz) || 1);
      norm[idx] = nx * inv;
      norm[idx + 1] = ny * inv;
      norm[idx + 2] = nz * inv;
    }

    // Dark crisp lash rim strip right along yEdge
    const yTop = isUpper ? yEdge + lashThick : yEdge + lashThick * 0.35;
    const yBot = isUpper ? yEdge - lashThick * 0.35 : yEdge - lashThick;
    const ynE = clamp(yEdge / (ry * 1.06), -0.98, 0.98);
    const zEdge = rz * Math.sqrt(Math.max(0.02, 1 - Math.min(0.98, xNorm * xNorm + ynE * ynE))) + lashZBoost;

    const li0 = c * 3;
    const li1 = (LID_COLS + 1 + c) * 3;
    lPos[li0] = x;
    lPos[li0 + 1] = yTop;
    lPos[li0 + 2] = zEdge;
    lNorm[li0] = 0;
    lNorm[li0 + 1] = 0;
    lNorm[li0 + 2] = 1;

    lPos[li1] = x;
    lPos[li1 + 1] = yBot;
    lPos[li1 + 2] = zEdge;
    lNorm[li1] = 0;
    lNorm[li1 + 1] = 0;
    lNorm[li1 + 2] = 1;
  }

  patch.posAttr.needsUpdate = true;
  patch.normAttr.needsUpdate = true;
  lashPatch.posAttr.needsUpdate = true;
  lashPatch.normAttr.needsUpdate = true;
  return true;
}

function createLashStripGeometry() {
  const nVerts = (LID_COLS + 1) * 2;
  const pos = new Float32Array(nVerts * 3);
  const norm = new Float32Array(nVerts * 3);
  const indices = [];
  for (let c = 0; c < LID_COLS; c++) {
    const i0 = c;
    const i1 = c + 1;
    const i2 = LID_COLS + 1 + c;
    const i3 = i2 + 1;
    indices.push(i0, i2, i1, i1, i2, i3);
  }
  const geo = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(pos, 3);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  const normAttr = new THREE.BufferAttribute(norm, 3);
  normAttr.setUsage(THREE.DynamicDrawUsage);
  geo.setAttribute("position", posAttr);
  geo.setAttribute("normal", normAttr);
  geo.setIndex(indices);
  return { geo, pos, norm, posAttr, normAttr };
}

/**
 * Create a 2.5-turn Archimedean spiral TubeGeometry for dazed eyes (created once).
 */
function createSpiralGeometry() {
  const pts = [];
  const turns = 2.4;
  const steps = 44;
  const maxR = 0.0128;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const angle = t * turns * Math.PI * 2;
    const r = 0.0012 + t * (maxR - 0.0012);
    pts.push(new THREE.Vector3(Math.cos(angle) * r, Math.sin(angle) * r, 0.0014));
  }
  const curve = new THREE.CatmullRomCurve3(pts);
  return new THREE.TubeGeometry(curve, 52, 0.00165, 6, false);
}

/**
 * Create a pre-allocated 2-row ribbon BufferGeometry of length MOUTH_PTS.
 */
function createMouthStripGeometry() {
  const nVerts = MOUTH_PTS * 2;
  const pos = new Float32Array(nVerts * 3);
  const norm = new Float32Array(nVerts * 3);
  for (let i = 0; i < nVerts; i++) {
    norm[i * 3 + 2] = 1;
  }
  const indices = [];
  for (let i = 0; i < MOUTH_SEGS; i++) {
    const i0 = i * 2;
    const i1 = i0 + 1;
    const i2 = i0 + 2;
    const i3 = i0 + 3;
    indices.push(i0, i1, i2, i2, i1, i3);
  }
  const geo = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(pos, 3);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  geo.setAttribute("position", posAttr);
  geo.setAttribute("normal", new THREE.BufferAttribute(norm, 3));
  geo.setIndex(indices);
  return { geo, pos, posAttr };
}

/**
 * Write a thick ribbon along curve (xs[0..N], ys[0..N], zs[0..N]) into a pre-allocated strip.
 */
function writeLipRibbon(strip, xs, ys, zs, halfThick) {
  const pos = strip.pos;
  for (let i = 0; i < MOUTH_PTS; i++) {
    const iPrev = i > 0 ? i - 1 : 0;
    const iNext = i < MOUTH_SEGS ? i + 1 : MOUTH_SEGS;
    const tx = xs[iNext] - xs[iPrev];
    const ty = ys[iNext] - ys[iPrev];
    const tLen = Math.hypot(tx, ty) || 1;
    const nx = -ty / tLen;
    const ny = tx / tLen;

    const o0 = i * 6;
    pos[o0] = xs[i] + nx * halfThick;
    pos[o0 + 1] = ys[i] + ny * halfThick;
    pos[o0 + 2] = zs[i];

    pos[o0 + 3] = xs[i] - nx * halfThick;
    pos[o0 + 4] = ys[i] - ny * halfThick;
    pos[o0 + 5] = zs[i];
  }
  strip.posAttr.needsUpdate = true;
}

/**
 * One complete expressive Three.js face rig for a single buddy body.
 */
export class BoopFaceRig {
  /** @param {number} [seed=1337] */
  constructor(seed = 1337) {
    this.controller = new BuddyFaceController(seed);
    this.group = new THREE.Group();
    this.group.visible = false;

    // Shared materials per rig (so frost / preset tinting can be per-body!)
    this.scleraMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      roughness: 0.14,
      metalness: 0.0,
    });
    this.irisMat = new THREE.MeshStandardMaterial({
      color: 0x28344f,
      roughness: 0.2,
      metalness: 0.04,
    });
    this.pupilMat = new THREE.MeshStandardMaterial({
      color: 0x131722,
      roughness: 0.08,
      metalness: 0.06,
    });
    this.shineMat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    this.inkMat = new THREE.MeshStandardMaterial({
      color: 0x222638,
      roughness: 0.42,
      metalness: 0.02,
      side: THREE.DoubleSide,
    });
    this.lidMat = new THREE.MeshStandardMaterial({
      color: 0xe66a49,
      roughness: 0.36,
      metalness: 0.0,
      side: THREE.DoubleSide,
    });
    this.blushMat = new THREE.MeshBasicMaterial({
      color: 0xff6b8b,
      transparent: true,
      opacity: 0.0,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    this.cavityMat = new THREE.MeshStandardMaterial({
      color: 0xb83254,
      roughness: 0.45,
      side: THREE.DoubleSide,
    });
    this.teethMat = new THREE.MeshStandardMaterial({
      color: 0xf8fafc,
      roughness: 0.25,
      side: THREE.DoubleSide,
    });
    this.tongueMat = new THREE.MeshStandardMaterial({
      color: 0xff7799,
      roughness: 0.35,
    });

    // Shared spiral geometry
    this._spiralGeo = createSpiralGeometry();

    // Build Left (+X, side=+1) and Right (-X, side=-1) eyes
    this.eyeL = this._createEye(+1);
    this.eyeR = this._createEye(-1);
    this.group.add(this.eyeL.root, this.eyeR.root);

    // Build parametric mouth
    this.mouth = this._createMouth();
    this.group.add(this.mouth.root);

    // Pre-allocated scratch buffers (zero per-frame allocations)
    this._matL = new Float32Array(16);
    this._matR = new Float32Array(16);
    this._matM = new Float32Array(16);
    this._basisL = new Float32Array(12);
    this._basisR = new Float32Array(12);
    this._headCentre = new Float32Array(3);
    this._mouthX = new Float32Array(MOUTH_PTS);
    this._mouthYTop = new Float32Array(MOUTH_PTS);
    this._mouthYBot = new Float32Array(MOUTH_PTS);
    this._mouthZLip = new Float32Array(MOUTH_PTS);
  }

  /**
   * Match eyelid hood colour subtly to the buddy's active material preset.
   * @param {number} skinHex
   */
  setSkinColor(skinHex) {
    _skinColor.setHex(skinHex);
    // Slightly deeper tone of the body skin for crisp eyelid definition
    _lidColor.copy(_skinColor).multiplyScalar(0.86);
    this.lidMat.color.copy(_lidColor);
  }

  /** @param {1 | -1} side +1 for eye_l (+X), -1 for eye_r (-X) */
  _createEye(side) {
    const root = new THREE.Group();
    root.matrixAutoUpdate = false;

    const inner = new THREE.Group();
    root.add(inner);

    // 1. Standard sclera + iris/pupil/catchlights + curved eyelids
    const normalGroup = new THREE.Group();
    const sclera = new THREE.Mesh(new THREE.SphereGeometry(0.0155, 20, 14), this.scleraMat);
    sclera.scale.set(0.95, 1.08, 0.45);
    normalGroup.add(sclera);

    const pupilGroup = new THREE.Group();
    pupilGroup.position.set(0, 0, 0.0056);

    const iris = new THREE.Mesh(new THREE.SphereGeometry(0.0094, 16, 12), this.irisMat);
    iris.scale.set(0.94, 1.04, 0.34);
    pupilGroup.add(iris);

    const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.0072, 16, 12), this.pupilMat);
    pupil.scale.set(0.94, 1.04, 0.36);
    pupil.position.set(0, 0, 0.0014);
    pupilGroup.add(pupil);

    const shine1 = new THREE.Mesh(new THREE.SphereGeometry(0.0031, 10, 8), this.shineMat);
    shine1.position.set(0.0029, 0.0033, 0.0034);
    pupilGroup.add(shine1);

    const shine2 = new THREE.Mesh(new THREE.SphereGeometry(0.00145, 8, 6), this.shineMat);
    shine2.position.set(-0.0024, -0.0026, 0.0032);
    pupilGroup.add(shine2);

    normalGroup.add(pupilGroup);

    const upperLidPatch = createLidPatchGeometry();
    const upperLashPatch = createLashStripGeometry();
    const upperLidMesh = new THREE.Mesh(upperLidPatch.geo, this.lidMat);
    const upperLashMesh = new THREE.Mesh(upperLashPatch.geo, this.inkMat);
    upperLidMesh.visible = false;
    upperLashMesh.visible = false;
    normalGroup.add(upperLidMesh, upperLashMesh);

    const lowerLidPatch = createLidPatchGeometry();
    const lowerLashPatch = createLashStripGeometry();
    const lowerLidMesh = new THREE.Mesh(lowerLidPatch.geo, this.lidMat);
    const lowerLashMesh = new THREE.Mesh(lowerLashPatch.geo, this.inkMat);
    lowerLidMesh.visible = false;
    lowerLashMesh.visible = false;
    normalGroup.add(lowerLidMesh, lowerLashMesh);

    inner.add(normalGroup);

    // 2. Flinch chevron '> <' eye
    const chevronGroup = new THREE.Group();
    chevronGroup.position.set(0, 0, 0.0045);
    const barGeo = new THREE.CapsuleGeometry(0.0029, 0.0145, 5, 10);
    const topBar = new THREE.Mesh(barGeo, this.inkMat);
    const botBar = new THREE.Mesh(barGeo, this.inkMat);
    // Point apex inward: eyeL (side=+1, at +X) apex points -X ('<'); eyeR (side=-1, at -X) apex points +X ('>')
    const apexX = -side * 0.0035;
    topBar.position.set(apexX + side * 0.0045, 0.0042, 0);
    topBar.rotation.z = Math.PI / 2 + side * 0.44;
    botBar.position.set(apexX + side * 0.0045, -0.0042, 0);
    botBar.rotation.z = Math.PI / 2 - side * 0.44;
    chevronGroup.add(topBar, botBar);
    chevronGroup.visible = false;
    inner.add(chevronGroup);

    // 3. Happy crescent '^ ^' arc eye
    const happyGroup = new THREE.Group();
    happyGroup.position.set(0, -0.0035, 0.0048);
    const arcMesh = new THREE.Mesh(
      new THREE.TorusGeometry(0.0124, 0.0031, 10, 22, Math.PI * 0.86),
      this.inkMat
    );
    arcMesh.rotation.z = Math.PI * 0.07;
    happyGroup.add(arcMesh);
    // Rounded end caps
    const capGeo = new THREE.SphereGeometry(0.0031, 10, 8);
    for (const a of [Math.PI * 0.07, Math.PI * 0.93]) {
      const cap = new THREE.Mesh(capGeo, this.inkMat);
      cap.position.set(Math.cos(a) * 0.0124, Math.sin(a) * 0.0124, 0);
      happyGroup.add(cap);
    }
    happyGroup.visible = false;
    inner.add(happyGroup);

    // 4. Dazed spinning spiral eye
    const spiralGroup = new THREE.Group();
    spiralGroup.position.set(0, 0, 0.0042);
    const spiralBackdrop = new THREE.Mesh(new THREE.SphereGeometry(0.0155, 20, 14), this.scleraMat);
    spiralBackdrop.scale.set(0.98, 1.04, 0.36);
    const spiralMesh = new THREE.Mesh(this._spiralGeo, this.inkMat);
    spiralMesh.position.set(0, 0, 0.0046);
    if (side < 0) spiralMesh.scale.x = -1;
    spiralGroup.add(spiralBackdrop, spiralMesh);
    spiralGroup.visible = false;
    inner.add(spiralGroup);

    // 5. Expressive Eyebrow
    const brow = new THREE.Mesh(new THREE.CapsuleGeometry(0.0029, 0.0155, 5, 10), this.inkMat);
    brow.rotation.z = Math.PI / 2;
    brow.position.set(0, 0.0215, 0.0048);
    inner.add(brow);

    // 6. Cheek blush oval (below-outer of eye)
    const blush = new THREE.Mesh(new THREE.CircleGeometry(0.0105, 18), this.blushMat);
    blush.scale.set(1.28, 0.65, 1);
    blush.position.set(side * 0.0085, -0.0175, 0.0012);
    blush.visible = false;
    inner.add(blush);

    return {
      side,
      root,
      inner,
      normalGroup,
      sclera,
      pupilGroup,
      iris,
      pupil,
      upperLidPatch,
      upperLashPatch,
      upperLidMesh,
      upperLashMesh,
      lowerLidPatch,
      lowerLashPatch,
      lowerLidMesh,
      lowerLashMesh,
      chevronGroup,
      happyGroup,
      spiralGroup,
      spiralMesh,
      brow,
      blush,
    };
  }

  _createMouth() {
    const root = new THREE.Group();
    root.matrixAutoUpdate = false;

    const inner = new THREE.Group();
    root.add(inner);

    const upperLip = createMouthStripGeometry();
    const lowerLip = createMouthStripGeometry();
    const cavity = createMouthStripGeometry();
    const teeth = createMouthStripGeometry();

    const upperLipMesh = new THREE.Mesh(upperLip.geo, this.inkMat);
    const lowerLipMesh = new THREE.Mesh(lowerLip.geo, this.inkMat);
    const cavityMesh = new THREE.Mesh(cavity.geo, this.cavityMat);
    const teethMesh = new THREE.Mesh(teeth.geo, this.teethMat);
    cavityMesh.visible = false;
    teethMesh.visible = false;

    // Rounded lip corner caps
    const capGeo = new THREE.SphereGeometry(0.00235, 10, 8);
    const cornerL = new THREE.Mesh(capGeo, this.inkMat);
    const cornerR = new THREE.Mesh(capGeo, this.inkMat);

    // Subtle teeth vertical divider bars for clenched/chattering grit
    const toothBars = [];
    const barGeo = new THREE.BoxGeometry(0.0011, 0.0065, 0.0012);
    for (let i = 0; i < 3; i++) {
      const b = new THREE.Mesh(barGeo, this.inkMat);
      b.visible = false;
      toothBars.push(b);
      inner.add(b);
    }

    // Cute rosy tongue oval (limp peek & happy smile)
    const tongue = new THREE.Mesh(new THREE.SphereGeometry(0.0062, 14, 10), this.tongueMat);
    tongue.scale.set(1.15, 0.72, 0.35);
    tongue.visible = false;

    inner.add(cavityMesh, teethMesh, tongue, upperLipMesh, lowerLipMesh, cornerL, cornerR);
    return {
      root,
      inner,
      upperLip,
      lowerLip,
      cavity,
      teeth,
      upperLipMesh,
      lowerLipMesh,
      cavityMesh,
      teethMesh,
      cornerL,
      cornerR,
      toothBars,
      tongue,
    };
  }

  /**
   * Forward a protocol event belonging to this body.
   * @param {any} ev
   */
  handleEvent(ev) {
    this.controller.handleEvent(ev);
  }

  /** @param {number} intensity */
  setFeelIntensity(intensity) {
    this.controller.feelIntensity = intensity;
  }

  /**
   * Feed client-derived impact anticipation signal.
   * @param {number} level
   * @param {number} [nx=0]
   * @param {number} [ny=1]
   * @param {number} [nz=0]
   */
  setAnticipation(level, nx = 0, ny = 1, nz = 0) {
    this.controller.setAnticipation(level, nx, ny, nz);
  }

  /**
   * TENSE, the Far Field's body move (0..1): the face holds its breath (face_logic.js TENSE_FACE).
   * @param {number} level
   */
  setTense(level) {
    this.controller.setTense(level);
  }

  /**
   * Apply BoopMind (C13) output to this face rig's controller.
   * @param {any} mindOut
   */
  applyMindOutput(mindOut) {
    this.controller.applyMindOutput(mindOut);
  }

  /**
   * Update anchor transforms and animated expression visuals for one frame.
   * Zero heap allocations.
   *
   * @param {number} dt Seconds since last frame
   * @param {Float32Array} anchors Flat SNAPSHOT anchor buffer
   * @param {number} base Anchor index offset for this body (SCENE.bodies[].anchor_first)
   * @param {any} bodyRec SNAPSHOT BodyRecord
   * @param {boolean} discontinuity True when SNAP_FLAG.DISCONTINUITY fired
   * @param {number[] | null} rayOrigin Pointer world ray origin
   * @param {number[] | null} rayDir Pointer world ray unit direction
   */
  update(dt, anchors, base, bodyRec, discontinuity, rayOrigin, rayDir) {
    // 1. Place eyeL, eyeR, and mouth strictly from their 3-anchor triplets (no rigid head transform!)
    const okL = computeAnchorFrame(
      anchors,
      base + 1,
      base + 2,
      base + 3,
      base + 0,
      0.0026,
      DEFAULT_ANCHOR_REST_SPACING,
      this._matL,
      this._basisL
    );
    const okR = computeAnchorFrame(
      anchors,
      base + 4,
      base + 5,
      base + 6,
      base + 0,
      0.0026,
      DEFAULT_ANCHOR_REST_SPACING,
      this._matR,
      this._basisR
    );
    const okM = computeAnchorFrame(
      anchors,
      base + 7,
      base + 8,
      base + 9,
      base + 0,
      0.0030,
      DEFAULT_ANCHOR_REST_SPACING,
      this._matM,
      null
    );

    if (okL) {
      this.eyeL.root.matrix.fromArray(this._matL);
      this.eyeL.root.matrixWorldNeedsUpdate = true;
    }
    if (okR) {
      this.eyeR.root.matrix.fromArray(this._matR);
      this.eyeR.root.matrixWorldNeedsUpdate = true;
    }
    if (okM) {
      this.mouth.root.matrix.fromArray(this._matM);
      this.mouth.root.matrixWorldNeedsUpdate = true;
    }

    this._headCentre[0] = anchors[base * 3];
    this._headCentre[1] = anchors[base * 3 + 1];
    this._headCentre[2] = anchors[base * 3 + 2];

    // 2. Step expression logic
    const p = this.controller.update(
      dt,
      bodyRec,
      discontinuity,
      okL ? this._basisL : null,
      okR ? this._basisR : null,
      rayOrigin,
      rayDir,
      this._headCentre
    );

    // 3. Frost & blush material tints
    const fMix = clamp(p.freezeMix, 0, 1);
    _tmpColorA.copy(_whiteColor).lerp(_frostScleraColor, fMix);
    this.scleraMat.color.copy(_tmpColorA);
    _tmpColorB.copy(_normalIrisColor).lerp(_frostIrisColor, fMix);
    this.irisMat.color.copy(_tmpColorB);
    _tmpColorA.copy(_normalTeethColor).lerp(_frostTeethColor, fMix);
    this.teethMat.color.copy(_tmpColorA);

    const blushOp = clamp(p.cheekBlush * 0.52, 0, 0.6);
    this.blushMat.opacity = blushOp;
    this.eyeL.blush.visible = blushOp > 0.03;
    this.eyeR.blush.visible = blushOp > 0.03;
    // TENSE: the cheeks puff (the ovals grow and go round)
    const puff = 1 + TENSE_FACE.cheekPuff * clamp(this.controller.tense, 0, 1);
    this.eyeL.blush.scale.set(1.28 * puff, 0.65 * puff * (1 + 0.45 * (puff - 1)), 1);
    this.eyeR.blush.scale.copy(this.eyeL.blush.scale);

    // 4. Micro-shiver offset (frozen chatter / high strain)
    const shiv = p.shiverAmp * 0.0014;
    const shivX = shiv > 1e-5 ? Math.sin(this.controller.shiverPhase) * shiv : 0;
    const shivY = shiv > 1e-5 ? Math.cos(this.controller.shiverPhase * 1.37) * shiv * 0.55 : 0;

    // 5. Apply eye visuals
    this._applyEye(this.eyeL, p, this.controller.gazeL, shivX, shivY);
    this._applyEye(this.eyeR, p, this.controller.gazeR, -shivX, shivY);

    // 6. Apply parametric mouth visuals
    this._applyMouth(p, shivX, shivY);
  }

  _applyEye(eye, p, gaze, shivX, shivY) {
    eye.inner.position.set(shivX, shivY, 0);

    const showChevron = p.squintX > 0.38;
    const showHappy = !showChevron && p.happyArc > 0.38;
    const showSpiral = !showChevron && !showHappy && p.spiralMix > 0.38;
    const showNormal = !showChevron && !showHappy && !showSpiral;

    eye.normalGroup.visible = showNormal;
    eye.chevronGroup.visible = showChevron;
    eye.happyGroup.visible = showHappy;
    eye.spiralGroup.visible = showSpiral;

    const openFactor = clamp(0.82 + 0.18 * p.eyeOpen, 0.72, 1.25);
    const sx = p.eyeScaleX * openFactor;
    const sy = p.eyeScaleY * openFactor;

    if (showNormal) {
      const rx = 0.0155 * 0.95 * sx;
      const ry = 0.0155 * 1.08 * sy;
      const rz = 0.0155 * 0.45;
      eye.sclera.scale.set(0.95 * sx, 1.08 * sy, 0.45);

      const ps = clamp(p.pupilScale, 0.5, 1.25);
      eye.pupilGroup.scale.set(ps, ps, 1);
      const gx = gaze[0] * rx * 0.44;
      const gy = gaze[1] * ry * 0.40;
      eye.pupilGroup.position.set(gx, gy, 0.0056);

      // Eyelid slant: furrowed/determined tilts inward down; limp droops outer corner
      const lidTilt = eye.side * clamp(p.browFurrow * 0.55, -0.5, 0.5);
      const upVis = updateLidPatch(
        eye.upperLidPatch,
        eye.upperLashPatch,
        true,
        p.upperLid,
        lidTilt,
        rx,
        ry,
        rz
      );
      eye.upperLidMesh.visible = upVis;
      eye.upperLashMesh.visible = upVis;

      const loVis = updateLidPatch(
        eye.lowerLidPatch,
        eye.lowerLashPatch,
        false,
        p.lowerLid,
        -lidTilt * 0.35,
        rx,
        ry,
        rz
      );
      eye.lowerLidMesh.visible = loVis;
      eye.lowerLashMesh.visible = loVis;
    } else if (showChevron) {
      const cScale = clamp(0.75 + 0.35 * p.squintX, 0.6, 1.15);
      eye.chevronGroup.scale.setScalar(cScale);
    } else if (showHappy) {
      const hScale = clamp(0.75 + 0.32 * p.happyArc, 0.6, 1.15);
      eye.happyGroup.scale.setScalar(hScale);
    } else if (showSpiral) {
      const spScale = clamp(0.8 + 0.28 * p.spiralMix, 0.7, 1.15);
      eye.spiralGroup.scale.setScalar(spScale);
      const dir = eye.side > 0 ? -1 : 1;
      eye.spiralMesh.rotation.z = dir * this.controller.spiralAngle;
      // Subtle cartoon dizzy wobble
      const wobX = Math.cos(this.controller.spiralAngle * 0.75) * 0.0014 * eye.side;
      const wobY = Math.sin(this.controller.spiralAngle * 0.75) * 0.0014;
      eye.spiralMesh.position.set(wobX, wobY, 0.0046);
    }

    // Eyebrow height & angle
    // eyeL is side=+1 (+X), eyeR is side=-1 (-X)
    const asymH = eye.side * p.browAsym * 0.0038;
    const browY = 0.0218 + p.browHeight * 0.0052 + asymH;
    const browRot = Math.PI / 2 + eye.side * p.browFurrow * 0.46 + p.browAsym * 0.22;
    eye.brow.position.set(0, browY, 0.0050);
    eye.brow.rotation.z = browRot;
  }

  _applyMouth(p, shivX, shivY) {
    const m = this.mouth;
    m.inner.position.set(shivX * 0.85, shivY * 1.1, 0);

    const xs = this._mouthX;
    const yTop = this._mouthYTop;
    const yBot = this._mouthYBot;
    const zLip = this._mouthZLip;

    const halfW = 0.0162 * clamp(p.mouthWidth, 0.45, 1.35);
    const openAmt = clamp(p.mouthOpen, 0, 1.18);
    const openH = openAmt * 0.0124;
    const curve = clamp(p.mouthCurve, -1, 1);
    const dSmile = clamp((curve - 0.25) / 0.65, 0, 1);
    const topCurve = curve * (1 - 0.58 * dSmile * Math.min(1, openAmt));
    const botCurve = curve * (1 + 0.35 * dSmile * Math.min(1, openAmt));
    const waveAmp = p.mouthWave * 0.0034;
    const wavePhase = this.controller.wavePhase;
    const skewAmp = p.mouthSkew * 0.0042;
    const yCornerBase = 0.0032 * curve;

    for (let i = 0; i < MOUTH_PTS; i++) {
      const u = -1 + 2 * (i / MOUTH_SEGS);
      const env = Math.max(0, 1 - u * u);
      const openShape = openAmt > 0.01 ? Math.pow(env, 0.52) : 0;
      const wave = waveAmp > 1e-5 ? waveAmp * Math.sin(u * Math.PI * 2.0 + wavePhase) * env : 0;
      const yCorner = yCornerBase + skewAmp * u;

      xs[i] = u * halfW;
      yTop[i] = yCorner - 0.0068 * topCurve * env + wave + openH * (0.50 - 0.20 * dSmile) * openShape;
      yBot[i] = yCorner - 0.0068 * botCurve * env + wave - openH * (0.50 + 0.20 * dSmile) * openShape;
      // Gentle wrap around the curved lower head front
      zLip[i] = 0.0026 - 0.0018 * u * u;
    }

    // Update lip outlines + rounded corner caps
    const lipHalfThick = openAmt > 0.08 ? 0.0020 : 0.00235;
    writeLipRibbon(m.upperLip, xs, yTop, zLip, lipHalfThick);
    writeLipRibbon(m.lowerLip, xs, yBot, zLip, lipHalfThick);

    m.cornerL.position.set(xs[0], yTop[0], zLip[0]);
    m.cornerR.position.set(xs[MOUTH_SEGS], yTop[MOUTH_SEGS], zLip[MOUTH_SEGS]);

    // Cavity fill (visible whenever mouth is open)
    const isOpen = openAmt > 0.06;
    m.cavityMesh.visible = isOpen;
    if (isOpen) {
      const cPos = m.cavity.pos;
      for (let i = 0; i < MOUTH_PTS; i++) {
        const o = i * 6;
        const zc = zLip[i] - 0.0009;
        cPos[o] = xs[i];
        cPos[o + 1] = yTop[i];
        cPos[o + 2] = zc;
        cPos[o + 3] = xs[i];
        cPos[o + 4] = yBot[i];
        cPos[o + 5] = zc;
      }
      m.cavity.posAttr.needsUpdate = true;
    }

    // Clenched / chattering teeth band
    const showTeeth = isOpen && p.mouthGrit > 0.22;
    m.teethMesh.visible = showTeeth;
    if (showTeeth) {
      const tPos = m.teeth.pos;
      const inset = 0.14;
      for (let i = 0; i < MOUTH_PTS; i++) {
        const o = i * 6;
        const zt = zLip[i] - 0.0004;
        const yt = yTop[i] - (yTop[i] - yBot[i]) * inset;
        const yb = yBot[i] + (yTop[i] - yBot[i]) * inset;
        tPos[o] = xs[i] * 0.92;
        tPos[o + 1] = yt;
        tPos[o + 2] = zt;
        tPos[o + 3] = xs[i] * 0.92;
        tPos[o + 4] = yb;
        tPos[o + 5] = zt;
      }
      m.teeth.posAttr.needsUpdate = true;

      // Vertical tooth-divider bars
      const midIdx = MOUTH_SEGS >> 1;
      const midH = Math.max(0.0025, (yTop[midIdx] - yBot[midIdx]) * 0.72);
      const midY = 0.5 * (yTop[midIdx] + yBot[midIdx]);
      const barUs = [-0.42, 0.0, 0.42];
      for (let k = 0; k < 3; k++) {
        const bar = m.toothBars[k];
        bar.visible = true;
        bar.position.set(barUs[k] * halfW * 0.85, midY, zLip[midIdx] - 0.0001);
        bar.scale.set(1, midH / 0.0065, 1);
      }
    } else {
      for (let k = 0; k < 3; k++) m.toothBars[k].visible = false;
    }

    // Tongue (limp slack peek or joyful happy smile)
    const showTongue = isOpen && !showTeeth && p.tongueMix > 0.18;
    m.tongue.visible = showTongue;
    if (showTongue) {
      const midIdx = MOUTH_SEGS >> 1;
      const tScale = clamp(p.tongueMix, 0.2, 1.0);
      const isLimpPeek = p.mouthSkew > 0.15;
      const tx = isLimpPeek ? halfW * 0.28 : 0;
      const ty = yBot[midIdx] + (isLimpPeek ? -0.0012 : 0.0028);
      m.tongue.position.set(tx, ty, zLip[midIdx] - 0.0002);
      m.tongue.scale.set(1.15 * tScale, 0.78 * tScale, 0.35);
    }
  }
}
