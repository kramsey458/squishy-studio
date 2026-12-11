/**
 * Pure reactive face state machine, anchor frame math, blinking, cursor gaze,
 * continuous signal layering, and expression blending for Boop (M3).
 *
 * Zero DOM or Three.js dependencies so Node unit tests import it directly.
 * Zero per-frame heap allocations in update() and computeAnchorFrame().
 */

import { classifyImpactStrength } from "./feel_logic.js";
import { BODY_FLAG, EVENT_TYPE } from "./protocol.js";

export const BUDDY_STATE = Object.freeze({
  IDLE: 0,
  LOOK: 1,
  LEAN: 2,
  FLINCH: 3,
  DAZED: 4,
  GET_UP: 5,
  LIMP: 6,
  HELD: 7,
  AIRBORNE: 8,
  FROZEN: 9,
  HAPPY: 10,
});

export const BUDDY_STATE_NAMES = Object.freeze([
  "idle",
  "look",
  "lean",
  "flinch",
  "dazed",
  "get_up",
  "limp",
  "held",
  "airborne",
  "frozen",
  "happy",
]);

/**
 * The face of TENSE, the Far Field's body move (design values): he holds his breath. Each value
 * is the look at a full TENSE. ``cheekPuff``: the cheek ovals grow by this share (face_rig.js).
 */
export const TENSE_FACE = Object.freeze({
  tauS: 0.06, // the look comes and goes this fast (the body goes stiff in 0.05 s)
  upperLid: 0.7,
  lowerLid: 0.6,
  browHeight: -0.55, // low
  browFurrow: 0.9, // a hard V
  mouthWidth: 0.47, // a small shut mouth
  mouthCurve: -0.12,
  mouthWave: 0.12,
  cheekBlush: 1.0,
  cheekPuff: 0.75,
  shiverAmp: 0.3, // the strain
});

/** Default rest distance between origin and right/up face anchors in boop.json (~12 mm). */
export const DEFAULT_ANCHOR_REST_SPACING = 0.012;

/** Ordered list of all blended expression parameters. */
export const EXPR_KEYS = Object.freeze([
  "eyeOpen",      // 0 (closed) .. 1 (normal) .. 1.35 (wide)
  "eyeScaleX",    // horizontal sclera scale factor
  "eyeScaleY",    // vertical sclera scale factor
  "pupilScale",   // pupil radius multiplier
  "upperLid",     // 0 (retracted) .. 1 (fully closed down)
  "lowerLid",     // 0 (retracted) .. 1 (pushed up squinting)
  "squintX",      // 0..1 chevron '> <' wince eyes (flinch / impact)
  "happyArc",     // 0..1 joyful '^ ^' arc eyes (happy / heal)
  "spiralMix",    // 0..1 spinning spiral eyes (dazed)
  "freezeMix",    // 0..1 icy frost tint + rigid lock (frozen)
  "browHeight",   // -1 (low) .. +1 (high)
  "browFurrow",   // +1 (determined/angry V), -1 (worried/surprised / \)
  "browAsym",     // asymmetric brow offset/tilt (-1..+1)
  "mouthCurve",   // -1 (frown) .. +1 (smile)
  "mouthOpen",    // 0 (closed) .. 1.15 (wide open)
  "mouthWidth",   // 0.45 .. 1.35
  "mouthWave",    // 0..1 wavy/wobbly mouth (dazed / flinch / strain)
  "mouthSkew",    // -1..+1 lopsided mouth tilt (lean / dazed / limp)
  "mouthGrit",    // 0..1 visible clenched/chattering teeth
  "tongueMix",    // 0..1 cute tongue peek (limp / happy)
  "cheekBlush",   // 0..1 rosy cheek blush
  "shiverAmp",    // 0..1 micro-tremor amplitude (frozen / extreme strain)
  "gazeWeight",   // 0..1 how strongly pupils track cursor
]);

/**
 * Distinct, readable baseline expression presets for every protocol buddy state (0..10).
 */
export const STATE_PRESETS = Object.freeze({
  // 0: idle — relaxed warm oval eyes, soft gentle smile, natural cursor glance
  [BUDDY_STATE.IDLE]: Object.freeze({
    eyeOpen: 1.0,
    eyeScaleX: 1.0,
    eyeScaleY: 1.0,
    pupilScale: 1.0,
    upperLid: 0.08,
    lowerLid: 0.0,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.05,
    browFurrow: -0.05,
    browAsym: 0.0,
    mouthCurve: 0.55,
    mouthOpen: 0.0,
    mouthWidth: 0.92,
    mouthWave: 0.0,
    mouthSkew: 0.0,
    mouthGrit: 0.0,
    tongueMix: 0.0,
    cheekBlush: 0.12,
    shiverAmp: 0.0,
    gazeWeight: 0.85,
  }),

  // 1: look — curious attentive widened eyes, one raised brow, perked small curious "o"/grin
  [BUDDY_STATE.LOOK]: Object.freeze({
    eyeOpen: 1.16,
    eyeScaleX: 1.06,
    eyeScaleY: 1.12,
    pupilScale: 1.12,
    upperLid: 0.0,
    lowerLid: 0.0,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.48,
    browFurrow: -0.22,
    browAsym: 0.45,
    mouthCurve: 0.25,
    mouthOpen: 0.26,
    mouthWidth: 0.54,
    mouthWave: 0.0,
    mouthSkew: 0.08,
    mouthGrit: 0.0,
    tongueMix: 0.0,
    cheekBlush: 0.15,
    shiverAmp: 0.0,
    gazeWeight: 1.0,
  }),

  // 2: lean — alert/cautious near-miss dodge: narrowed side-glance, angled alert brows, tense slanted mouth
  [BUDDY_STATE.LEAN]: Object.freeze({
    eyeOpen: 0.82,
    eyeScaleX: 1.05,
    eyeScaleY: 0.88,
    pupilScale: 0.86,
    upperLid: 0.34,
    lowerLid: 0.24,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.12,
    browFurrow: 0.28,
    browAsym: -0.58,
    mouthCurve: -0.32,
    mouthOpen: 0.14,
    mouthWidth: 0.88,
    mouthWave: 0.18,
    mouthSkew: 0.62,
    mouthGrit: 0.25,
    tongueMix: 0.0,
    cheekBlush: 0.0,
    shiverAmp: 0.05,
    gazeWeight: 0.95,
  }),

  // 3: flinch — sharp impact wince: '> <' chevron eyes, hard furrowed V-brows, tight wavy grimace
  [BUDDY_STATE.FLINCH]: Object.freeze({
    eyeOpen: 0.1,
    eyeScaleX: 1.0,
    eyeScaleY: 0.55,
    pupilScale: 0.72,
    upperLid: 0.95,
    lowerLid: 0.85,
    squintX: 1.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: -0.45,
    browFurrow: 0.88,
    browAsym: 0.0,
    mouthCurve: -0.55,
    mouthOpen: 0.58,
    mouthWidth: 1.15,
    mouthWave: 0.38,
    mouthSkew: 0.0,
    mouthGrit: 0.92,
    tongueMix: 0.0,
    cheekBlush: 0.0,
    shiverAmp: 0.32,
    gazeWeight: 0.0,
  }),

  // 4: dazed — dizzy stunned look: spinning spiral eyes, lopsided brows, wavy slack '~' mouth
  [BUDDY_STATE.DAZED]: Object.freeze({
    eyeOpen: 1.12,
    eyeScaleX: 1.12,
    eyeScaleY: 1.12,
    pupilScale: 0.8,
    upperLid: 0.05,
    lowerLid: 0.05,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 1.0,
    freezeMix: 0.0,
    browHeight: 0.25,
    browFurrow: -0.35,
    browAsym: 0.85,
    mouthCurve: -0.18,
    mouthOpen: 0.34,
    mouthWidth: 0.96,
    mouthWave: 0.95,
    mouthSkew: -0.38,
    mouthGrit: 0.0,
    tongueMix: 0.15,
    cheekBlush: 0.22,
    shiverAmp: 0.12,
    gazeWeight: 0.0,
  }),

  // 5: get_up — determined recovery effort: focused half-squint, strong V-brows, tight gritted mouth
  [BUDDY_STATE.GET_UP]: Object.freeze({
    eyeOpen: 0.76,
    eyeScaleX: 1.04,
    eyeScaleY: 0.82,
    pupilScale: 0.92,
    upperLid: 0.38,
    lowerLid: 0.36,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: -0.34,
    browFurrow: 0.82,
    browAsym: 0.0,
    mouthCurve: -0.12,
    mouthOpen: 0.36,
    mouthWidth: 1.04,
    mouthWave: 0.0,
    mouthSkew: 0.0,
    mouthGrit: 0.88,
    tongueMix: 0.0,
    cheekBlush: 0.18,
    shiverAmp: 0.08,
    gazeWeight: 0.65,
  }),

  // 6: limp — knocked-out ragdoll: heavy droopy eyelids, low flat brows, slack open mouth + tongue peek
  [BUDDY_STATE.LIMP]: Object.freeze({
    eyeOpen: 0.32,
    eyeScaleX: 1.0,
    eyeScaleY: 0.72,
    pupilScale: 0.78,
    upperLid: 0.78,
    lowerLid: 0.12,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: -0.32,
    browFurrow: -0.15,
    browAsym: -0.22,
    mouthCurve: -0.42,
    mouthOpen: 0.48,
    mouthWidth: 0.74,
    mouthWave: 0.15,
    mouthSkew: 0.34,
    mouthGrit: 0.0,
    tongueMix: 0.95,
    cheekBlush: 0.0,
    shiverAmp: 0.0,
    gazeWeight: 0.12,
  }),

  // 7: held — surprised squirming grab: wide round eyes, high worried brows, rounded "O" mouth
  [BUDDY_STATE.HELD]: Object.freeze({
    eyeOpen: 1.24,
    eyeScaleX: 1.12,
    eyeScaleY: 1.18,
    pupilScale: 0.84,
    upperLid: 0.0,
    lowerLid: 0.0,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.72,
    browFurrow: -0.62,
    browAsym: 0.08,
    mouthCurve: -0.08,
    mouthOpen: 0.72,
    mouthWidth: 0.62,
    mouthWave: 0.12,
    mouthSkew: 0.0,
    mouthGrit: 0.0,
    tongueMix: 0.0,
    cheekBlush: 0.25,
    shiverAmp: 0.1,
    gazeWeight: 0.75,
  }),

  // 8: airborne — flying "WHOA!": huge startled eyes, tiny pinprick pupils, very high brows, big tall "AAH!"
  [BUDDY_STATE.AIRBORNE]: Object.freeze({
    eyeOpen: 1.34,
    eyeScaleX: 1.2,
    eyeScaleY: 1.28,
    pupilScale: 0.6,
    upperLid: 0.0,
    lowerLid: 0.0,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.95,
    browFurrow: -0.42,
    browAsym: 0.0,
    mouthCurve: -0.22,
    mouthOpen: 1.1,
    mouthWidth: 0.78,
    mouthWave: 0.15,
    mouthSkew: 0.0,
    mouthGrit: 0.0,
    tongueMix: 0.0,
    cheekBlush: 0.08,
    shiverAmp: 0.16,
    gazeWeight: 0.4,
  }),

  // 9: frozen — icy stiff shock: frosted cyan rigid wide eyes, no blink, stiff brows, chattering teeth
  [BUDDY_STATE.FROZEN]: Object.freeze({
    eyeOpen: 1.15,
    eyeScaleX: 1.06,
    eyeScaleY: 1.1,
    pupilScale: 0.66,
    upperLid: 0.0,
    lowerLid: 0.1,
    squintX: 0.0,
    happyArc: 0.0,
    spiralMix: 0.0,
    freezeMix: 1.0,
    browHeight: 0.55,
    browFurrow: -0.52,
    browAsym: 0.0,
    mouthCurve: -0.04,
    mouthOpen: 0.44,
    mouthWidth: 1.12,
    mouthWave: 0.05,
    mouthSkew: 0.0,
    mouthGrit: 1.0,
    tongueMix: 0.0,
    cheekBlush: 0.0,
    shiverAmp: 0.95,
    gazeWeight: 0.0,
  }),

  // 10: happy — joyful beaming: '^ ^' happy crescent eyes, lifted brows, big beaming D-smile, rosy cheeks
  [BUDDY_STATE.HAPPY]: Object.freeze({
    eyeOpen: 1.0,
    eyeScaleX: 1.08,
    eyeScaleY: 1.0,
    pupilScale: 1.1,
    upperLid: 0.0,
    lowerLid: 0.0,
    squintX: 0.0,
    happyArc: 1.0,
    spiralMix: 0.0,
    freezeMix: 0.0,
    browHeight: 0.58,
    browFurrow: -0.28,
    browAsym: 0.0,
    mouthCurve: 0.98,
    mouthOpen: 0.82,
    mouthWidth: 1.24,
    mouthWave: 0.0,
    mouthSkew: 0.0,
    mouthGrit: 0.0,
    tongueMix: 0.35,
    cheekBlush: 0.95,
    shiverAmp: 0.0,
    gazeWeight: 0.35,
  }),
});

/**
 * Clamp x to [lo, hi].
 * @param {number} x
 * @param {number} lo
 * @param {number} hi
 */
export function clamp(x, lo, hi) {
  return x < lo ? lo : x > hi ? hi : x;
}

/**
 * Create a mutable expression parameter object initialized to IDLE.
 */
export function createExprParams() {
  const out = {};
  const base = STATE_PRESETS[BUDDY_STATE.IDLE];
  for (let i = 0; i < EXPR_KEYS.length; i++) {
    const k = EXPR_KEYS[i];
    out[k] = base[k];
  }
  return out;
}

/**
 * Build a shear- and scale-preserving right-handed 4x4 affine transform
 * (column-major Float32Array[16], matching Three.js Matrix4.elements) directly
 * from three feature anchor points (origin, rightPt, upPt) plus head_centre.
 *
 * Guarantees:
 * - Never uses a rigid head transform; every feature rides its own 3 anchors.
 * - Preserves skin squash, stretch, and bounded shear so eyes/mouth stay flush.
 * - Outward normal always points away from head_centre.
 * - Strictly positive determinant (never backface-culled / inside-out).
 * - Zero heap allocations.
 *
 * @param {Float32Array | number[]} anc Flat anchor positions [x0,y0,z0, ...]
 * @param {number} idxOrigin
 * @param {number} idxRight
 * @param {number} idxUp
 * @param {number} headIdx
 * @param {number} outwardOffset Metres to offset along outward normal
 * @param {number} restSpacing Expected rest anchor spacing (~0.012 m)
 * @param {Float32Array | number[]} outMat16 Column-major 4x4 matrix output
 * @param {Float32Array | number[]} [outBasis12] Optional [ox,oy,oz, rx,ry,rz, ux,uy,uz, fx,fy,fz] unit frame for gaze
 * @returns {boolean} true if anchors were valid and output was written
 */
export function computeAnchorFrame(
  anc,
  idxOrigin,
  idxRight,
  idxUp,
  headIdx,
  outwardOffset,
  restSpacing,
  outMat16,
  outBasis12
) {
  const o3 = idxOrigin * 3;
  const r3 = idxRight * 3;
  const u3 = idxUp * 3;
  const h3 = headIdx * 3;

  const ox = anc[o3];
  const oy = anc[o3 + 1];
  const oz = anc[o3 + 2];

  const rxRaw = anc[r3] - ox;
  const ryRaw = anc[r3 + 1] - oy;
  const rzRaw = anc[r3 + 2] - oz;

  const uxRaw = anc[u3] - ox;
  const uyRaw = anc[u3 + 1] - oy;
  const uzRaw = anc[u3 + 2] - oz;

  const lenR = Math.hypot(rxRaw, ryRaw, rzRaw);
  const lenU = Math.hypot(uxRaw, uyRaw, uzRaw);
  if (lenR < 1e-6 || lenU < 1e-6 || !Number.isFinite(lenR) || !Number.isFinite(lenU)) {
    return false;
  }

  let rHatX = rxRaw / lenR;
  let rHatY = ryRaw / lenR;
  let rHatZ = rzRaw / lenR;

  const uHatRawX = uxRaw / lenU;
  const uHatRawY = uyRaw / lenU;
  const uHatRawZ = uzRaw / lenU;

  // Orthogonalize to measure shear and compute robust outward normal
  const shearDot = rHatX * uHatRawX + rHatY * uHatRawY + rHatZ * uHatRawZ;
  let uoX = uHatRawX - rHatX * shearDot;
  let uoY = uHatRawY - rHatY * shearDot;
  let uoZ = uHatRawZ - rHatZ * shearDot;
  const uoLen = Math.hypot(uoX, uoY, uoZ);
  if (uoLen < 1e-5) {
    return false;
  }
  uoX /= uoLen;
  uoY /= uoLen;
  uoZ /= uoLen;

  // Outward normal F = rHat x uOrthoHat
  let fx = rHatY * uoZ - rHatZ * uoY;
  let fy = rHatZ * uoX - rHatX * uoZ;
  let fz = rHatX * uoY - rHatY * uoX;
  const fLen = Math.hypot(fx, fy, fz);
  if (fLen < 1e-6) return false;
  fx /= fLen;
  fy /= fLen;
  fz /= fLen;

  // Bounded shear preserves skin distortion while keeping features legible
  let cShear = clamp(shearDot, -0.55, 0.55);
  const uPerp = Math.sqrt(Math.max(0.05, 1.0 - cShear * cShear));

  // Verify F points outward away from head_centre; if inverted, flip F AND rHat
  // so determinant stays strictly positive (never inside-out).
  const toSurfX = ox - anc[h3];
  const toSurfY = oy - anc[h3 + 1];
  const toSurfZ = oz - anc[h3 + 2];
  const toSurfSq = toSurfX * toSurfX + toSurfY * toSurfY + toSurfZ * toSurfZ;
  if (toSurfSq > 1e-8 && fx * toSurfX + fy * toSurfY + fz * toSurfZ < 0) {
    fx = -fx;
    fy = -fy;
    fz = -fz;
    rHatX = -rHatX;
    rHatY = -rHatY;
    rHatZ = -rHatZ;
    cShear = -cShear;
  }

  // Sheared unit up axis in the tangent plane
  const uDirX = rHatX * cShear + uoX * uPerp;
  const uDirY = rHatY * cShear + uoY * uPerp;
  const uDirZ = rHatZ * cShear + uoZ * uPerp;

  // Bounded scale along R, U, and normal thickness Z
  const invRest = 1.0 / Math.max(1e-4, restSpacing || DEFAULT_ANCHOR_REST_SPACING);
  const sx = clamp(lenR * invRest, 0.45, 2.0);
  const sy = clamp(lenU * invRest, 0.45, 2.0);
  const sz = clamp(0.5 * (sx + sy), 0.65, 1.35);

  // Column-major 4x4 matrix
  outMat16[0] = rHatX * sx;
  outMat16[1] = rHatY * sx;
  outMat16[2] = rHatZ * sx;
  outMat16[3] = 0;

  outMat16[4] = uDirX * sy;
  outMat16[5] = uDirY * sy;
  outMat16[6] = uDirZ * sy;
  outMat16[7] = 0;

  outMat16[8] = fx * sz;
  outMat16[9] = fy * sz;
  outMat16[10] = fz * sz;
  outMat16[11] = 0;

  const off = outwardOffset * sz;
  outMat16[12] = ox + fx * off;
  outMat16[13] = oy + fy * off;
  outMat16[14] = oz + fz * off;
  outMat16[15] = 1;

  if (outBasis12) {
    outBasis12[0] = ox;
    outBasis12[1] = oy;
    outBasis12[2] = oz;
    outBasis12[3] = rHatX;
    outBasis12[4] = rHatY;
    outBasis12[5] = rHatZ;
    outBasis12[6] = uoX;
    outBasis12[7] = uoY;
    outBasis12[8] = uoZ;
    outBasis12[9] = fx;
    outBasis12[10] = fy;
    outBasis12[11] = fz;
  }

  return true;
}

/**
 * Compute local 2D eye pupil gaze offset (gx, gy) in [-1, 1] from a world pointer ray
 * and an eye's orthonormal basis [ox,oy,oz, rx,ry,rz, ux,uy,uz, fx,fy,fz].
 * Zero heap allocations; writes into outXY[0..1].
 *
 * @param {Float32Array | number[]} eyeBasis12
 * @param {number[] | Float32Array | null} rayOrigin
 * @param {number[] | Float32Array | null} rayDir
 * @param {number[] | Float32Array | null} headCentre3
 * @param {Float32Array | number[]} outXY
 */
export function computeEyeGazeFromRay(eyeBasis12, rayOrigin, rayDir, headCentre3, outXY) {
  if (!rayOrigin || !rayDir) {
    outXY[0] = 0;
    outXY[1] = 0;
    return;
  }

  const ox = eyeBasis12[0];
  const oy = eyeBasis12[1];
  const oz = eyeBasis12[2];
  const rx = eyeBasis12[3];
  const ry = eyeBasis12[4];
  const rz = eyeBasis12[5];
  const ux = eyeBasis12[6];
  const uy = eyeBasis12[7];
  const uz = eyeBasis12[8];
  const fx = eyeBasis12[9];
  const fy = eyeBasis12[10];
  const fz = eyeBasis12[11];

  const hx = headCentre3 ? headCentre3[0] : ox;
  const hy = headCentre3 ? headCentre3[1] : oy;
  const hz = headCentre3 ? headCentre3[2] : oz;

  // Target point on the ray at the depth of a plane just in front of Boop's face
  const planePx = hx + fx * 0.08;
  const planePy = hy + fy * 0.08;
  const planePz = hz + fz * 0.08;

  const rdx = rayDir[0];
  const rdy = rayDir[1];
  const rdz = rayDir[2];
  const rox = rayOrigin[0];
  const roy = rayOrigin[1];
  const roz = rayOrigin[2];

  // Use closest point along the ray to the look plane (robust even at steep angles)
  const denom = rdx * fx + rdy * fy + rdz * fz;
  let t;
  if (Math.abs(denom) > 0.15) {
    t = ((planePx - rox) * fx + (planePy - roy) * fy + (planePz - roz) * fz) / denom;
    t = clamp(t, 0.08, 2.5);
  } else {
    // Fallback: closest point on ray to head centre
    t = (hx - rox) * rdx + (hy - roy) * rdy + (hz - roz) * rdz;
    t = clamp(t, 0.08, 2.5);
  }

  const tx = rox + rdx * t;
  const ty = roy + rdy * t;
  const tz = roz + rdz * t;

  let dx = tx - ox;
  let dy = ty - oy;
  let dz = tz - oz;
  const dLen = Math.hypot(dx, dy, dz);
  if (dLen < 1e-5) {
    outXY[0] = 0;
    outXY[1] = 0;
    return;
  }
  dx /= dLen;
  dy /= dLen;
  dz /= dLen;

  const localR = dx * rx + dy * ry + dz * rz;
  const localU = dx * ux + dy * uy + dz * uz;
  const localF = dx * fx + dy * fy + dz * fz;

  // Gently attenuate if pointer is behind the head
  const frontFactor = localF > -0.25 ? 1.0 : 0.35;
  let gx = clamp(localR * 1.45 * frontFactor, -1.0, 1.0);
  let gy = clamp(localU * 1.45 * frontFactor, -1.0, 1.0);
  const mag = Math.hypot(gx, gy);
  if (mag > 1.0) {
    gx /= mag;
    gy /= mag;
  }
  outXY[0] = gx;
  outXY[1] = gy;
}

/**
 * Compute eye-local gaze [-1, 1]^2 directly toward a 3D world point (used by BoopMind gazeTarget).
 * @param {Float32Array | number[]} eyeBasis12
 * @param {Float32Array | number[]} worldPos
 * @param {Float32Array | number[]} outXY
 */
export function computeEyeGazeToWorldPoint(eyeBasis12, worldPos, outXY) {
  if (!eyeBasis12 || !worldPos) {
    outXY[0] = 0;
    outXY[1] = 0;
    return;
  }
  const ox = eyeBasis12[0];
  const oy = eyeBasis12[1];
  const oz = eyeBasis12[2];
  const rx = eyeBasis12[3];
  const ry = eyeBasis12[4];
  const rz = eyeBasis12[5];
  const ux = eyeBasis12[6];
  const uy = eyeBasis12[7];
  const uz = eyeBasis12[8];
  const fx = eyeBasis12[9];
  const fy = eyeBasis12[10];
  const fz = eyeBasis12[11];

  let dx = worldPos[0] - ox;
  let dy = worldPos[1] - oy;
  let dz = worldPos[2] - oz;
  const dLen = Math.hypot(dx, dy, dz);
  if (dLen < 1e-5) {
    outXY[0] = 0;
    outXY[1] = 0;
    return;
  }
  dx /= dLen;
  dy /= dLen;
  dz /= dLen;

  const localR = dx * rx + dy * ry + dz * rz;
  const localU = dx * ux + dy * uy + dz * uz;
  const localF = dx * fx + dy * fy + dz * fz;
  const frontFactor = localF > -0.25 ? 1.0 : 0.45;
  let gx = clamp(localR * 1.45 * frontFactor, -1.0, 1.0);
  let gy = clamp(localU * 1.45 * frontFactor, -1.0, 1.0);
  const mag = Math.hypot(gx, gy);
  if (mag > 1.0) {
    gx /= mag;
    gy /= mag;
  }
  outXY[0] = gx;
  outXY[1] = gy;
}

/**
 * Per-buddy reactive face controller.
 * Manages state preset blending, discontinuity snapping, natural irregular blinking,
 * cursor gaze smoothing, continuous physics signals, and transient impact/tear/heal pulses.
 */
export class BuddyFaceController {
  /** @param {number} [seed=1337] */
  constructor(seed = 1337) {
    this._rngState = (seed >>> 0) || 1337;
    this.time = 0;

    // Expression blend vectors (pre-allocated once)
    this.target = createExprParams();
    this.current = createExprParams();
    this.out = createExprParams();

    // Blink state machine
    this.blinkPhase = 0; // 0 = open, 1 = closed
    this._blinkActive = false;
    this._blinkElapsed = 0;
    this._blinkDuration = 0.165;
    this._doubleBlinkQueued = false;
    this._nextBlinkIn = this._nextBlinkInterval();

    // Gaze smoothing (local [-1, 1] per eye)
    this.gazeL = new Float32Array(2);
    this.gazeR = new Float32Array(2);
    this._targetGazeL = new Float32Array(2);
    this._targetGazeR = new Float32Array(2);
    this.lockedGazeL = new Float32Array(2);
    this.lockedGazeR = new Float32Array(2);

    // Transient event impulses (decay over time)
    this.impactPulse = 0;   // 0..1 brief flinch/squint from impact
    this.tearPulse = 0;     // 0..1 shock wince from tear
    this.healPulse = 0;     // 0..1 joyful relief pulse from heal
    this.dazedPulse = 0;    // 0..1 post-heavy-impact dizzy recovery tail (client-derived)
    this._dazedDelay = 0;   // seconds until dazed recovery blooms after initial flinch

    // Client-derived pre-impact anticipation (falling/flying fast toward a surface)
    this.anticipationLevel = 0;
    this.anticipationDir = new Float32Array(3);
    this.feelIntensity = 1.0;

    // TENSE on the Far Field (0..1, from the server's value): he holds his breath
    this.tenseLevel = 0;
    this.tense = 0; // the smoothed value that the rig draws (the puffed cheeks)

    // Animation phases (continuous, zero allocation)
    this.spiralAngle = 0;
    this.wavePhase = 0;
    this.shiverPhase = 0;

    this.lastState = BUDDY_STATE.IDLE;
    this.initialized = false;

    // BoopMind (C13) optional overrides (null when mind sense is off -> exact old behaviour)
    this._mindBias = null;
    this._mindStateOverride = null;
    this._mindGazeTarget = null;
    this._mindGazeL = new Float32Array(2);
    this._mindGazeR = new Float32Array(2);
  }

  /** Fast deterministic PRNG (xorshift32) in [0, 1). */
  _rand() {
    let x = this._rngState;
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    this._rngState = x >>> 0;
    return (this._rngState & 0x7fffffff) / 0x80000000;
  }

  _nextBlinkInterval() {
    // Natural irregular blink interval: 2.1s .. 5.2s
    return 2.1 + this._rand() * 3.1;
  }

  /**
   * Set client-derived impact anticipation signal (0..1) and incoming surface normal.
   * @param {number} level
   * @param {number} [nx=0]
   * @param {number} [ny=1]
   * @param {number} [nz=0]
   */
  setAnticipation(level, nx = 0, ny = 1, nz = 0) {
    this.anticipationLevel = clamp(Number.isFinite(level) ? level : 0, 0, 1);
    this.anticipationDir[0] = nx;
    this.anticipationDir[1] = ny;
    this.anticipationDir[2] = nz;
  }

  /**
   * TENSE, the Far Field's body move (0..1). The face shows the state with no text: eyes shut
   * tight, low brows, a small shut mouth and puffed red cheeks. 0 gives the face of before.
   * @param {number} level
   */
  setTense(level) {
    this.tenseLevel = clamp(Number.isFinite(level) ? level : 0, 0, 1);
  }

  /**
   * Feed a protocol event record belonging to this body (or global).
   * @param {any} ev
   */
  handleEvent(ev) {
    if (!ev) return;
    if (ev.type === EVENT_TYPE.IMPACT) {
      // Scale flinch by real impulse (N*s) and relative speed (param)
      const mag = Math.max(0, Number(ev.magnitude) || 0);
      const speed = Math.max(0, Number(ev.param) || 0);
      const feelScale = clamp(this.feelIntensity ?? 1.0, 0, 1.5);
      const strength = classifyImpactStrength(mag, speed);
      const pulse = clamp(Math.max(strength * Math.min(1.2, Math.max(0.5, feelScale)), mag * 0.42 + speed * 0.12), 0.2, 1.0);
      if (pulse > this.impactPulse) {
        this.impactPulse = pulse;
      }
      // Heavy slams queue a brief dizzy recovery tail right after the initial flinch wince
      if (feelScale > 0.05 && strength >= 0.62) {
        const dazeAmp = clamp(((strength - 0.55) / 0.45) * Math.min(1.15, feelScale), 0.35, 1.0);
        if (dazeAmp > this.dazedPulse) {
          this.dazedPulse = dazeAmp;
          this._dazedDelay = 0.16;
        }
      }
      this.anticipationLevel = 0;
    } else if (ev.type === EVENT_TYPE.TEAR) {
      const area = Math.max(0, Number(ev.magnitude) || 0);
      const prog = Math.max(0, Number(ev.param) || 1.0);
      const strength = clamp(0.65 + area * 35.0 + (prog - 0.8) * 0.4, 0.65, 1.0);
      this.tearPulse = Math.max(this.tearPulse, strength);
    } else if (ev.type === EVENT_TYPE.HEAL) {
      this.healPulse = 1.0;
      this.tearPulse = 0;
      this.impactPulse = 0;
      this.dazedPulse = 0;
      this._dazedDelay = 0;
      this.anticipationLevel = 0;
    }
  }

  /**
   * Apply per-tick emotional, anticipatory, and gaze outputs from BoopMind (C13).
   * Passing `null` clears all mind overrides so the face runs identically to pre-senses behaviour.
   * @param {any} mindOut
   */
  applyMindOutput(mindOut) {
    if (!mindOut) {
      this._mindBias = null;
      this._mindStateOverride = null;
      this._mindGazeTarget = null;
      return;
    }
    const fr = mindOut.faceRequest;
    if (fr) {
      if (fr.anticipationLevel > this.anticipationLevel) {
        this.anticipationLevel = fr.anticipationLevel;
        this.anticipationDir[0] = fr.anticipationDir[0];
        this.anticipationDir[1] = fr.anticipationDir[1];
        this.anticipationDir[2] = fr.anticipationDir[2];
      }
      this._mindBias = fr.expressionBias || null;
      this._mindStateOverride = fr.stateOverride ?? null;
    } else {
      this._mindBias = null;
      this._mindStateOverride = null;
    }
    this._mindGazeTarget = mindOut.gazeTarget && mindOut.gazeTarget.active ? mindOut.gazeTarget : null;
  }

  /**
   * Advance expression blending, blinking, continuous signals, and gaze.
   * Zero heap allocations.
   *
   * @param {number} dt Seconds since last frame
   * @param {any} bodyRec Protocol BodyRecord ({ state, flags, tear_progress, core_speed })
   * @param {boolean} discontinuity True on SNAP_FLAG.DISCONTINUITY
   * @param {Float32Array | number[] | null} eyeLBasis12
   * @param {Float32Array | number[] | null} eyeRBasis12
   * @param {number[] | Float32Array | null} rayOrigin
   * @param {number[] | Float32Array | null} rayDir
   * @param {number[] | Float32Array | null} headCentre3
   */
  update(dt, bodyRec, discontinuity, eyeLBasis12, eyeRBasis12, rayOrigin, rayDir, headCentre3) {
    const safeDt = clamp(Number.isFinite(dt) ? dt : 0.016, 0, 0.12);
    this.time += safeDt;

    const bodyState = bodyRec ? bodyRec.state : BUDDY_STATE.IDLE;
    const rawState =
      this._mindStateOverride !== null && bodyState !== BUDDY_STATE.FROZEN
        ? this._mindStateOverride
        : bodyState;
    const preset = STATE_PRESETS[rawState] || STATE_PRESETS[BUDDY_STATE.IDLE];
    const flags = bodyRec ? bodyRec.flags || 0 : 0;
    const tearProg = clamp(bodyRec ? Number(bodyRec.tear_progress) || 0 : 0, 0, 1.5);
    const coreSpeed = Math.max(0, bodyRec ? Number(bodyRec.core_speed) || 0 : 0);

    const isGrabbed = (flags & BODY_FLAG.GRABBED) !== 0;
    const isTorn = (flags & BODY_FLAG.TORN) !== 0;
    const poseActive = (flags & BODY_FLAG.POSE_ACTIVE) !== 0;
    const isFrozen = rawState === BUDDY_STATE.FROZEN;

    // Reset transient pulses on discontinuity
    if (discontinuity) {
      this.impactPulse = 0;
      this.tearPulse = 0;
      this.healPulse = 0;
      this.dazedPulse = 0;
      this._dazedDelay = 0;
      this.anticipationLevel = 0;
      this._blinkActive = false;
      this.blinkPhase = 0;
      this.tense = this.tenseLevel;
    } else {
      this.tense += (this.tenseLevel - this.tense) * (1 - Math.exp(-safeDt / TENSE_FACE.tauS));
      if (this.tense < 0.004 && this.tenseLevel === 0) this.tense = 0;
      // Exponential decay of transient event pulses
      this.impactPulse *= Math.exp(-safeDt / 0.21);
      if (this.impactPulse < 0.01) this.impactPulse = 0;
      this.tearPulse *= Math.exp(-safeDt / 0.48);
      if (this.tearPulse < 0.01) this.tearPulse = 0;
      this.healPulse *= Math.exp(-safeDt / 0.55);
      if (this.healPulse < 0.01) this.healPulse = 0;
      if (this.dazedPulse > 0) {
        if (this._dazedDelay > 0) {
          this._dazedDelay = Math.max(0, this._dazedDelay - safeDt);
        } else {
          this.dazedPulse *= Math.exp(-safeDt / 0.65);
          if (this.dazedPulse < 0.015) this.dazedPulse = 0;
        }
      }
    }

    // 1. Copy base preset into target
    const tgt = this.target;
    for (let i = 0; i < EXPR_KEYS.length; i++) {
      const k = EXPR_KEYS[i];
      tgt[k] = preset[k];
    }

    // 2. Layer continuous signals on top of base preset
    // 2a. tear_progress (0..1+): escalating strain, worried brows, trembling mouth, narrowed squint
    if (tearProg > 0.15 && !isFrozen) {
      const s = clamp((tearProg - 0.15) / 0.85, 0, 1);
      const s2 = s * s;
      tgt.browFurrow = clamp(tgt.browFurrow - 0.55 * s, -1, 1); // worried inner lift
      tgt.browHeight = clamp(tgt.browHeight + 0.35 * s, -1, 1);
      tgt.upperLid = clamp(tgt.upperLid + 0.22 * s, 0, 0.92);
      tgt.lowerLid = clamp(tgt.lowerLid + 0.42 * s, 0, 0.92);
      tgt.pupilScale = clamp(tgt.pupilScale - 0.22 * s, 0.52, 1.3);
      tgt.mouthCurve = clamp(tgt.mouthCurve - 0.65 * s, -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, 0.18 + 0.56 * s2), 0, 1.15);
      tgt.mouthWidth = clamp(tgt.mouthWidth + 0.18 * s, 0.45, 1.35);
      tgt.mouthWave = clamp(Math.max(tgt.mouthWave, 0.55 * s), 0, 1);
      tgt.mouthGrit = clamp(Math.max(tgt.mouthGrit, 0.72 * s2), 0, 1);
      tgt.shiverAmp = clamp(Math.max(tgt.shiverAmp, 0.65 * s2), 0, 1);
      // Cancel happy arc under real tear strain
      tgt.happyArc *= 1 - s;
    }

    // 2b. core_speed: fast motion widens eyes / adds wind-rush excitement
    if (coreSpeed > 0.8 && !isFrozen) {
      const sp = clamp((coreSpeed - 0.8) / 5.5, 0, 1);
      tgt.eyeOpen = clamp(tgt.eyeOpen + 0.18 * sp, 0, 1.38);
      tgt.pupilScale = clamp(tgt.pupilScale - 0.16 * sp, 0.52, 1.3);
      tgt.browHeight = clamp(tgt.browHeight + 0.28 * sp, -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, 0.35 * sp), 0, 1.15);
      tgt.shiverAmp = clamp(Math.max(tgt.shiverAmp, 0.18 * sp), 0, 1);
    }

    // 2c. Body flags: GRABBED, TORN, !POSE_ACTIVE
    if (isGrabbed && rawState !== BUDDY_STATE.HELD && rawState !== BUDDY_STATE.FLINCH && !isFrozen) {
      tgt.eyeOpen = clamp(Math.max(tgt.eyeOpen, 1.16), 0, 1.35);
      tgt.browHeight = clamp(Math.max(tgt.browHeight, 0.45), -1, 1);
      tgt.browFurrow = clamp(tgt.browFurrow - 0.25, -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, 0.45), 0, 1.15);
    }
    if (isTorn && rawState !== BUDDY_STATE.HAPPY && !isFrozen) {
      // Persistent pained/worried expression accent while torn
      tgt.browFurrow = clamp(tgt.browFurrow - 0.28, -1, 1);
      tgt.browAsym = clamp(tgt.browAsym + 0.26, -1, 1);
      tgt.mouthCurve = clamp(tgt.mouthCurve - 0.28, -1, 1);
      tgt.mouthWave = clamp(Math.max(tgt.mouthWave, 0.22), 0, 1);
    }
    if (!poseActive && bodyRec && rawState === BUDDY_STATE.IDLE && !isFrozen) {
      // Ragdoll slackness even if server kept state=0 while pose rig is off
      tgt.upperLid = clamp(Math.max(tgt.upperLid, 0.48), 0, 0.95);
      tgt.browHeight = clamp(tgt.browHeight - 0.22, -1, 1);
      tgt.mouthCurve = clamp(tgt.mouthCurve - 0.35, -1, 1);
    }

    // 2d. Transient event impulses (impact, tear, heal) + anticipation & dazed recovery
    const wince = Math.max(this.impactPulse, this.tearPulse);
    const feelOn = (this.feelIntensity ?? 1.0) > 0.01;
    const brace = feelOn && !isFrozen && wince < 0.25 ? this.anticipationLevel * Math.min(1.1, this.feelIntensity) : 0;
    if (brace > 0.06) {
      // Pre-impact brace: wide braced eyes, tiny pupils, shot-up worried brows, braced gasp/grit
      const b = clamp(brace, 0, 1);
      tgt.eyeOpen = clamp(Math.max(tgt.eyeOpen, 1.18 + 0.18 * b), 0, 1.38);
      tgt.eyeScaleX = clamp(Math.max(tgt.eyeScaleX, 1.06 + 0.12 * b), 0.7, 1.3);
      tgt.eyeScaleY = clamp(Math.max(tgt.eyeScaleY, 1.12 + 0.16 * b), 0.7, 1.32);
      tgt.pupilScale = clamp(Math.min(tgt.pupilScale, 0.76 - 0.18 * b), 0.5, 1.3);
      tgt.upperLid = clamp(tgt.upperLid * (1 - 0.8 * b), 0, 0.95);
      tgt.browHeight = clamp(Math.max(tgt.browHeight, 0.65 + 0.32 * b), -1, 1);
      tgt.browFurrow = clamp(tgt.browFurrow - 0.45 * b, -1, 1);
      tgt.mouthCurve = clamp(Math.min(tgt.mouthCurve, -0.35 * b), -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, 0.58 + 0.42 * b), 0, 1.15);
      tgt.mouthGrit = clamp(Math.max(tgt.mouthGrit, 0.55 * b), 0, 1);
      tgt.shiverAmp = clamp(Math.max(tgt.shiverAmp, 0.28 * b), 0, 1);
      tgt.happyArc *= 1 - b;
    }
    if (wince > 0.05 && !isFrozen) {
      tgt.squintX = clamp(Math.max(tgt.squintX, wince > 0.45 ? wince : 0), 0, 1);
      tgt.upperLid = clamp(tgt.upperLid + wince * 0.65, 0, 0.98);
      tgt.lowerLid = clamp(tgt.lowerLid + wince * 0.55, 0, 0.95);
      tgt.browFurrow = clamp(tgt.browFurrow + wince * 0.55, -1, 1);
      tgt.mouthCurve = clamp(tgt.mouthCurve - wince * 0.45, -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, wince * 0.62), 0, 1.15);
      tgt.mouthGrit = clamp(Math.max(tgt.mouthGrit, wince * 0.8), 0, 1);
      tgt.happyArc *= 1 - wince;
      tgt.spiralMix *= 1 - wince * 0.5;
    }
    // Client-derived dazed recovery tail after a heavy slam (blooms once initial flinch wanes)
    if (feelOn && this.dazedPulse > 0.08 && this._dazedDelay <= 0 && wince < 0.46 && !isFrozen && rawState !== BUDDY_STATE.HAPPY) {
      const dz = clamp(this.dazedPulse * (1 - wince * 1.15), 0, 1);
      tgt.spiralMix = clamp(Math.max(tgt.spiralMix, dz > 0.32 ? dz : 0), 0, 1);
      tgt.browAsym = clamp(tgt.browAsym + 0.72 * dz, -1, 1);
      tgt.mouthWave = clamp(Math.max(tgt.mouthWave, 0.85 * dz), 0, 1);
      tgt.mouthSkew = clamp(tgt.mouthSkew - 0.32 * dz, -1, 1);
      tgt.mouthOpen = clamp(Math.max(tgt.mouthOpen, 0.32 * dz), 0, 1.15);
      tgt.cheekBlush = clamp(Math.max(tgt.cheekBlush, 0.24 * dz), 0, 1);
      tgt.gazeWeight *= 1 - 0.85 * dz;
    }
    if (this.healPulse > 0.05 && !isFrozen) {
      const h = this.healPulse;
      tgt.happyArc = clamp(Math.max(tgt.happyArc, h * 0.95), 0, 1);
      tgt.mouthCurve = clamp(tgt.mouthCurve + h * 0.8, -1, 1);
      tgt.cheekBlush = clamp(Math.max(tgt.cheekBlush, h * 0.85), 0, 1);
      tgt.squintX *= 1 - h;
    }

    // 2e. BoopMind affective expression bias (zero effect when mind sense is off)
    if (this._mindBias && !isFrozen) {
      const mb = this._mindBias;
      if (mb.browFurrow) tgt.browFurrow = clamp(tgt.browFurrow + mb.browFurrow * 0.65, -1, 1);
      if (mb.mouthCurve) tgt.mouthCurve = clamp(tgt.mouthCurve + mb.mouthCurve * 0.55, -1, 1);
      if (mb.cheekBlush) tgt.cheekBlush = clamp(Math.max(tgt.cheekBlush, mb.cheekBlush), 0, 1);
      if (mb.upperLid) tgt.upperLid = clamp(Math.max(tgt.upperLid, mb.upperLid), 0, 0.95);
      if (mb.shiverAmp) tgt.shiverAmp = clamp(Math.max(tgt.shiverAmp, mb.shiverAmp), 0, 1);
      if (mb.happyArc) tgt.happyArc = clamp(Math.max(tgt.happyArc, mb.happyArc), 0, 1);
      if (mb.spiralMix) tgt.spiralMix = clamp(Math.max(tgt.spiralMix, mb.spiralMix), 0, 1);
    }

    // 2f. TENSE (the Far Field): he holds his breath. It lies over each other look but the frost
    const tn = isFrozen ? 0 : this.tense;
    if (tn > 0.02) {
      const F = TENSE_FACE;
      const mix = (v, to) => v + (to - v) * tn;
      tgt.squintX = clamp(Math.max(tgt.squintX, tn > 0.45 ? tn : 0), 0, 1); // '> <': shut tight
      tgt.upperLid = clamp(Math.max(tgt.upperLid, F.upperLid * tn), 0, 0.98);
      tgt.lowerLid = clamp(Math.max(tgt.lowerLid, F.lowerLid * tn), 0, 0.95);
      tgt.browHeight = mix(tgt.browHeight, F.browHeight);
      tgt.browFurrow = mix(tgt.browFurrow, F.browFurrow);
      tgt.browAsym *= 1 - tn;
      tgt.mouthOpen = mix(tgt.mouthOpen, 0);
      tgt.mouthWidth = mix(tgt.mouthWidth, F.mouthWidth);
      tgt.mouthCurve = mix(tgt.mouthCurve, F.mouthCurve);
      tgt.mouthWave = mix(tgt.mouthWave, F.mouthWave);
      tgt.mouthSkew *= 1 - tn;
      tgt.mouthGrit *= 1 - tn;
      tgt.tongueMix *= 1 - tn;
      tgt.cheekBlush = clamp(Math.max(tgt.cheekBlush, F.cheekBlush * tn), 0, 1);
      tgt.shiverAmp = clamp(Math.max(tgt.shiverAmp, F.shiverAmp * tn), 0, 1);
      tgt.happyArc *= 1 - tn;
      tgt.spiralMix *= 1 - tn;
      tgt.gazeWeight *= 1 - tn;
    }

    // 3. Blend current -> target smoothly (or snap immediately on discontinuity / first frame)
    const snapNow = discontinuity || !this.initialized;
    const tenseMoves = Math.abs(this.tenseLevel - this.tense) > 0.08;
    const blendTau = wince > 0.4 ? 0.022 : brace > 0.35 || tenseMoves ? 0.045 : 0.09; // ultra-fast reaction on hit & brace
    const alpha = snapNow ? 1.0 : 1.0 - Math.exp(-safeDt / blendTau);
    const cur = this.current;
    for (let i = 0; i < EXPR_KEYS.length; i++) {
      const k = EXPR_KEYS[i];
      cur[k] = snapNow ? tgt[k] : cur[k] + (tgt[k] - cur[k]) * alpha;
    }
    this.initialized = true;
    this.lastState = rawState;

    // 4. Natural irregular blink timer (suppressed when frozen, flinching, dazed, happy-arc, or limp)
    const suppressBlink =
      cur.freezeMix > 0.4 ||
      cur.squintX > 0.4 ||
      cur.spiralMix > 0.4 ||
      cur.happyArc > 0.4 ||
      cur.upperLid > 0.68;

    if (suppressBlink) {
      this._blinkActive = false;
      this.blinkPhase = 0;
    } else if (this._blinkActive) {
      this._blinkElapsed += safeDt;
      const closeTime = this._blinkDuration * 0.38;
      if (this._blinkElapsed <= closeTime) {
        const u = this._blinkElapsed / closeTime;
        this.blinkPhase = u * u * (3 - 2 * u);
      } else if (this._blinkElapsed < this._blinkDuration) {
        const u = (this._blinkElapsed - closeTime) / (this._blinkDuration - closeTime);
        this.blinkPhase = 1 - u * u * (3 - 2 * u);
      } else {
        this._blinkActive = false;
        this.blinkPhase = 0;
        if (this._doubleBlinkQueued) {
          this._doubleBlinkQueued = false;
          this._nextBlinkIn = 0.14;
        } else {
          this._nextBlinkIn = this._nextBlinkInterval();
        }
      }
    } else {
      this._nextBlinkIn -= safeDt;
      if (this._nextBlinkIn <= 0) {
        this._blinkActive = true;
        this._blinkElapsed = 0;
        this._blinkDuration = 0.145 + this._rand() * 0.055;
        // ~18% chance of a natural quick double-blink
        this._doubleBlinkQueued = this._rand() < 0.18;
      }
    }

    // 5. Copy blended current to out and apply blink overlay
    const out = this.out;
    for (let i = 0; i < EXPR_KEYS.length; i++) {
      const k = EXPR_KEYS[i];
      out[k] = cur[k];
    }
    if (this.blinkPhase > 0) {
      out.upperLid = Math.max(out.upperLid, this.blinkPhase);
      out.lowerLid = Math.max(out.lowerLid, this.blinkPhase * 0.25);
    }

    // 6. Cursor gaze tracking (local, no server round trip)
    if (cur.freezeMix > 0.5) {
      // Frozen locks gaze at whatever angle it had on freeze
      this.gazeL[0] = this.lockedGazeL[0];
      this.gazeL[1] = this.lockedGazeL[1];
      this.gazeR[0] = this.lockedGazeR[0];
      this.gazeR[1] = this.lockedGazeR[1];
    } else {
      if (eyeLBasis12 && rayOrigin && rayDir) {
        computeEyeGazeFromRay(eyeLBasis12, rayOrigin, rayDir, headCentre3, this._targetGazeL);
      } else {
        this._targetGazeL[0] = 0;
        this._targetGazeL[1] = 0;
      }
      if (eyeRBasis12 && rayOrigin && rayDir) {
        computeEyeGazeFromRay(eyeRBasis12, rayOrigin, rayDir, headCentre3, this._targetGazeR);
      } else {
        this._targetGazeR[0] = 0;
        this._targetGazeR[1] = 0;
      }

      const gw = cur.gazeWeight;
      // Limp drops gaze slightly downward; pre-impact anticipation snaps gaze toward incoming surface
      const limpDroopY = rawState === BUDDY_STATE.LIMP ? -0.35 : 0.0;
      const braceLook = (this.feelIntensity ?? 1.0) > 0.01 ? clamp(this.anticipationLevel, 0, 1) : 0;
      // Incoming surface lies in direction -anticipationDir
      const antGx = clamp(-this.anticipationDir[0] * 0.85, -1, 1);
      const antGy = clamp(-this.anticipationDir[1] * 0.85, -1, 1);
      let txL = this._targetGazeL[0] * gw * (1 - braceLook) + antGx * braceLook;
      let tyL = clamp((this._targetGazeL[1] * gw + limpDroopY) * (1 - braceLook) + antGy * braceLook, -1, 1);
      let txR = this._targetGazeR[0] * gw * (1 - braceLook) + antGx * braceLook;
      let tyR = clamp((this._targetGazeR[1] * gw + limpDroopY) * (1 - braceLook) + antGy * braceLook, -1, 1);

      // BoopMind gaze target override (threat, avert, pet, curious)
      if (this._mindGazeTarget && this._mindGazeTarget.worldPos) {
        const mw = clamp(this._mindGazeTarget.weight ?? 0.85, 0, 1);
        if (eyeLBasis12) {
          computeEyeGazeToWorldPoint(eyeLBasis12, this._mindGazeTarget.worldPos, this._mindGazeL);
          txL = txL * (1 - mw) + this._mindGazeL[0] * mw;
          tyL = clamp(tyL * (1 - mw) + this._mindGazeL[1] * mw, -1, 1);
        }
        if (eyeRBasis12) {
          computeEyeGazeToWorldPoint(eyeRBasis12, this._mindGazeTarget.worldPos, this._mindGazeR);
          txR = txR * (1 - mw) + this._mindGazeR[0] * mw;
          tyR = clamp(tyR * (1 - mw) + this._mindGazeR[1] * mw, -1, 1);
        }
      }

      const gAlpha = snapNow ? 1.0 : 1.0 - Math.exp(-safeDt / 0.06);
      this.gazeL[0] += (txL - this.gazeL[0]) * gAlpha;
      this.gazeL[1] += (tyL - this.gazeL[1]) * gAlpha;
      this.gazeR[0] += (txR - this.gazeR[0]) * gAlpha;
      this.gazeR[1] += (tyR - this.gazeR[1]) * gAlpha;

      this.lockedGazeL[0] = this.gazeL[0];
      this.lockedGazeL[1] = this.gazeL[1];
      this.lockedGazeR[0] = this.gazeR[0];
      this.lockedGazeR[1] = this.gazeR[1];
    }

    // 7. Continuous micro-animation phases (spirals, mouth wave, frost shiver)
    this.spiralAngle += safeDt * 5.2;
    this.wavePhase += safeDt * (cur.spiralMix > 0.3 ? 4.5 : 8.0);
    this.shiverPhase += safeDt * 42.0;

    return out;
  }
}
