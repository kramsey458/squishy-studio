/**
 * The Range's look: the injury. When a part of Boop gives out, the picture says what broke, where
 * and why, before any card. The server sends the facts (RANGE events: a part gave out, a part's
 * load passed a step, and where the part was hit). This module draws them. It changes no result.
 *
 * The beat at the break:
 * - the picture holds for a short time (post.js ``hold``): the frame of the break stays in the eye
 * - the hurt place flashes, then stays dark, wet and dented (boop.js: the ``aLookHurt`` attribute)
 * - his own material bursts from the place in globs and lumps, which stick where they land
 * - a smear of his material stays on the thing that hurt him: the reason
 * - the place caves in (boop.js moves the skin's vertices inward by the same attribute)
 * - he leaks: drops fall from the place along his flight, and a pool grows under him at rest
 *
 * The body after it:
 * - a knock-out (head, torso, pelvis): the bruise and the dent stay, his face goes slack. The
 *   server keeps him limp.
 * - a torn limb: the limb leaves his body. Strands of his material stretch between the stump and
 *   the limb, get thin and snap. The stump shows his inside. The limb falls and lies in the world.
 *   His face stays in pain.
 * - a hard hit that he survives: the same beat, smaller, with no hold. The mark stays for the run,
 *   so the player learns the limit.
 *
 * The card waits (marks.js: ``rg-wait``) until he rests.
 *
 * No camera motion comes from here, and no text or number.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { BOOP_FAMILY, supportUnder } from "./boop.js";
import { MARKS } from "./palette.js";
import { BOOP_MARK } from "../range_logic.js";
import { heroLift, stretchMatrix } from "../range_far.js";

/** RANGE event kinds (server/range_world.py RANGE_EV_*). */
export const HURT_EV = Object.freeze({ START: 1, END: 2, GAVE: 6, LOAD: 7, LAUNCHED: 8, WHERE: 9 });

export const HURT = Object.freeze({
  nearFrom: 0.75, // a survived hit from this share of the limit gives the small beat
  // The bruise's radius for each part (m): head, torso, pelvis, arms, legs
  radius: [0.085, 0.125, 0.115, 0.06, 0.06, 0.07, 0.07],
  cardRestS: 0.6, // he rests this long before the card may show
  cardMinS: 1.8, // the card never shows sooner after the break
  cardMaxS: 4.5, // and not later, if he is slow by then
  cardSlowMps: 2.5, // slower than this he only slides or rolls: the card may come
  cardLastS: 14, // a limp Boop can fly far on a long course: the card never waits longer
  restMps: 0.35,
});

/**
 * A hurt Boop at rest is easy to find (playtest of 2026-12-08: he lay at 20 to 25 px, red or orange
 * on orange boards, among splats of his own colour). The camera does not zoom, so the picture does
 * the work, with one light and one dark thing, as the gauge does:
 * - ``rim``: a pale line of light along his outline (boop.js: ``uHurtRim``);
 * - a soft dark patch on the boards under him (``patchM`` long, ``patchA`` strong) and a deep pool;
 * - the ring of the planning view (BOOP_MARK, chalk on ink), when he is small in the frame: it
 *   closes on him one time from ``ringIn`` times its size and stays. ``viewM``: the play view's
 *   width; the ring comes in from ``fromZoom`` to ``fullZoom`` times that width;
 * - a still spotlight (post.js ``spot``), as the iris of an old film: the picture round him goes
 *   down by ``spot``, and his place stays and gets a little light. The lit place ends at the ring
 *   (``spotRing`` times its radius) and is never smaller than ``spotM`` (m). The squint check of
 *   round r1 put a flag and the red pieces before him: a thin ring is nothing to a squinted eye,
 *   a lit place with a clear edge is.
 * All of it comes when he is slower than ``slowMps`` for ``afterS``, in ``inS``, and goes when he
 * moves or a new run starts. (A torn Boop that still stands sways: he is slow, not at rest.)
 */
export const HURT_FIND = Object.freeze({ afterS: 0.3, slowMps: 0.9, inS: 0.55, rim: 1.25, patchM: 1.7, patchA: 0.55, viewM: 10, fromZoom: 1.1, fullZoom: 1.45, ringA: 0.95, ringIn: 1.5, spot: 0.4, spotM: 0.42, spotRing: 1.08 });

/** The find ring at view zoom ``zoom`` and at ``k`` (0 to 1) of its way in: {alpha, scale}. */
/**
 * The lit place's radius, as a share of the picture's height. ``frame``: the view's frame
 * ({w, h} in m). The place ends just outside the ring (which has one size on the screen).
 */
export function spotRadius(frame) {
  const F = HURT_FIND;
  const w = Number(frame?.w) || F.viewM;
  const h = Number(frame?.h) || (w * 9) / 16;
  return (F.spotRing * Math.max(F.spotM, BOOP_MARK.rM * (w / F.viewM))) / h;
}

/**
 * The spotlight's strength. ``x``, ``y``: his place in the picture (-1 to 1 each way); ``k``: how
 * far the rest read is in (0 to 1). When the player pans away from him, the picture gets its full
 * light again: a dark picture with no lit place in it tells nothing.
 */
export function spotStrength(x, y, k) {
  const out = Math.max(Math.abs(Number(x) || 0), Math.abs(Number(y) || 0));
  return HURT_FIND.spot * Math.max(0, Math.min(1, k)) * Math.max(0, Math.min(1, (1.05 - out) / 0.2));
}

export function findRingAt(zoom, k) {
  const F = HURT_FIND;
  const z = Math.max(1, Number(zoom) || 1);
  const far = Math.max(0, Math.min(1, (z - F.fromZoom) / (F.fullZoom - F.fromZoom)));
  const kk = Math.max(0, Math.min(1, Number(k) || 0));
  const e = 1 - (1 - kk) ** 3;
  return { alpha: F.ringA * far * e, scale: z * (1 + F.ringIn * (1 - e)) };
}

// The raw end of a torn limb is never wider than the limb (m). The sim gives the radius of the seam
// ring, and that ring is wide while the limb stretches: the end cap was then as large as the limb
// itself, and the limb read as a red lump (round h3).
const LIMB_END_R = [0.02, 0.05];
const limbEndR = (r, was = 0.04) => Math.max(LIMB_END_R[0], Math.min(LIMB_END_R[1], Number(r) || was));

const GLOBS = 220;
const SMEARS = 10;
const STRANDS = 6;
const G = 9.81;

// ---------------------------------------------------------------------------
// Pure parts (tests/e2e/test_range_look_hurt.mjs)
// ---------------------------------------------------------------------------

/**
 * The beat of an injury. ``kind``: "ko", "pop" or "near"; ``share``: the strain over the limit.
 * Returns {globs, lumps, size (a factor of a glob), flash, gain, radius (a factor), hold (s),
 * after (s before the hold), smear (m)}.
 */
export function beatOf(kind, share) {
  const s = Math.max(0, Number(share) || 0);
  if (kind === "ko") return { globs: 40, lumps: 4, size: 1.25, flash: 1, gain: 1, radius: 1, hold: 0.115, after: 0.034, smear: 0.46 };
  if (kind === "pop") return { globs: 30, lumps: 3, size: 1.1, flash: 1, gain: 0.95, radius: 0.8, hold: 0.1, after: 0.07, smear: 0.34 };
  // A survived hit: from the first sign at nearFrom to nearly the full beat at the limit
  const k = Math.max(0, Math.min(1, (s - HURT.nearFrom) / (1 - HURT.nearFrom)));
  return { globs: Math.round(4 + 8 * k), lumps: 0, size: 0.9, flash: 0.45 + 0.3 * k, gain: 0.3 + 0.3 * k, radius: 0.7, hold: 0, after: 0, smear: 0.14 + 0.1 * k };
}

/**
 * The hold of a tear waits for a frame that reads as a tear. At a launcher the frames of the first
 * 0.2 s after the break show only the launcher's squash, pale from the flash: his body is flat and
 * the limb is a pale shape beside it. The raw faces and his own shape show later.
 * ``gapM``: the limb's raw end is this far from the stump (the strands are long then);
 * ``minS``: the limb is apart and the flash at a hit is local by then; ``freeS``: this long after
 * the launcher let him go, the squash is over and the flash is low; ``lastS``: after this the hold
 * does not come (a hold far from its hit reads as a fault).
 */
export const TEAR_HOLD = Object.freeze({ gapM: 0.12, minS: 0.1, freeS: 0.3, lastS: 0.5 });

/**
 * Does this frame read as a tear? ``age``: seconds after the break; ``pending``: torn parts with no
 * limb of their own yet; ``gaps``: for each torn limb, the distance (m) from its raw end to its
 * stump; ``free``: seconds after the launcher let him go. Returns "wait", "hold" or "skip".
 */
export function tearReads({ age, pending = 0, gaps = [], free = Infinity }) {
  const T = TEAR_HOLD;
  if (!(age <= T.lastS)) return "skip";
  if (pending > 0 || !gaps.length || age < T.minS) return "wait";
  if (!(Math.max(...gaps) >= T.gapM)) return "wait";
  return free >= T.freeS ? "hold" : "wait";
}

/**
 * Paint the bruise round ``at`` into ``out`` (2 floats for each vertex: the bruise, the "gone" flag):
 * ``gain`` at the place, 0 from ``radius`` on. A vertex keeps its darker value. Returns the largest
 * weight that this call gave.
 */
export function hurtWeights(pos, n, at, radius, gain, out) {
  let best = 0;
  const r2 = radius * radius;
  for (let i = 0; i < n; i++) {
    const dx = pos[3 * i] - at[0];
    const dy = pos[3 * i + 1] - at[1];
    const dz = pos[3 * i + 2] - at[2];
    const d2 = (dx * dx + dy * dy + dz * dz) / r2;
    if (d2 >= 1) continue;
    const w = gain * (1 - d2) * (1 - d2);
    if (w > out[2 * i]) out[2 * i] = w;
    if (w > best) best = w;
  }
  return best;
}

/** The vertex of ``part`` (any part when part < 0) nearest to ``at``, or -1. */
export function nearestVert(pos, n, at, surf, part) {
  let best = -1;
  let bd = Infinity;
  for (let i = 0; i < n; i++) {
    if (part >= 0 && surf[i] !== part) continue;
    const dx = pos[3 * i] - at[0];
    const dy = pos[3 * i + 1] - at[1];
    const dz = pos[3 * i + 2] - at[2];
    const d = dx * dx + dy * dy + dz * dz;
    if (d < bd) {
      bd = d;
      best = i;
    }
  }
  return best;
}

/** The triangles (index triples) with all three vertices in ``part``. */
export function partTriangles(idx, count, surf, part) {
  const out = [];
  for (let t = 0; t + 2 < count; t += 3) {
    const a = idx[t];
    const b = idx[t + 1];
    const c = idx[t + 2];
    if (surf[a] === part && surf[b] === part && surf[c] === part) out.push(a, b, c);
  }
  return Uint32Array.from(out);
}

/** All surface vertex indices belonging to ``part`` in ascending order (matches server LimbAsset.surf_local). */
export function partVerts(surf, part) {
  const out = [];
  for (let i = 0; i < surf.length; i++) if (surf[i] === part) out.push(i);
  return Uint32Array.from(out);
}

/** Local-indexed triangles for a detached soft-body limb mesh, aligned 1-to-1 with partVerts(surf, part). */
export function partLocalTriangles(idx, count, surf, part) {
  const verts = partVerts(surf, part);
  const map = new Map();
  for (let i = 0; i < verts.length; i++) map.set(verts[i], i);
  const tris = [];
  for (let t = 0; t + 2 < count; t += 3) {
    const a = idx[t];
    const b = idx[t + 1];
    const c = idx[t + 2];
    if (surf[a] === part && surf[b] === part && surf[c] === part) {
      tris.push(map.get(a), map.get(b), map.get(c));
    }
  }
  return { verts, tris: Uint32Array.from(tris) };
}

/** The vertices of the triangles that join ``part`` to another part (both sides of the seam). */
export function seamVerts(idx, count, surf, part) {
  const seen = new Set();
  for (let t = 0; t + 2 < count; t += 3) {
    const a = idx[t];
    const b = idx[t + 1];
    const c = idx[t + 2];
    const k = (surf[a] === part) + (surf[b] === part) + (surf[c] === part);
    if (k === 0 || k === 3) continue;
    seen.add(a);
    seen.add(b);
    seen.add(c);
  }
  return Uint32Array.from(seen);
}

/** The centre and the mean radius of ``verts`` in ``pos``: [x, y, z, r]. */
export function ringOf(pos, verts) {
  const n = verts.length;
  if (!n) return [0, 0, 0, 0];
  let x = 0;
  let y = 0;
  let z = 0;
  for (let k = 0; k < n; k++) {
    x += pos[3 * verts[k]];
    y += pos[3 * verts[k] + 1];
    z += pos[3 * verts[k] + 2];
  }
  x /= n;
  y /= n;
  z /= n;
  let r = 0;
  for (let k = 0; k < n; k++) r += Math.hypot(pos[3 * verts[k]] - x, pos[3 * verts[k] + 1] - y, pos[3 * verts[k] + 2] - z);
  return [x, y, z, r / n];
}

/**
 * The fine skin's values from the coarse skin's (phong_skin.js: a fine vertex lies in a tetrahedron
 * of four vertices of the body). ``coarse`` and ``out`` have 2 floats for each vertex.
 * ``toSurf``: for each vertex of the body its index in the coarse skin, or -1 for a vertex inside
 * him (null: the two counts are the same). A vertex inside him has no say.
 */
export function fineHurt(tetVerts, tetBary, nFine, coarse, nCoarse, out, toSurf = null) {
  for (let i = 0; i < nFine; i++) {
    let a = 0;
    let b = 0;
    let w = 0;
    for (let k = 0; k < 4; k++) {
      const tv = tetVerts[4 * i + k];
      const g = tetBary[4 * i + k];
      const v = toSurf ? (tv >= 0 && tv < toSurf.length ? toSurf[tv] : -1) : tv;
      if (!(v >= 0 && v < nCoarse) || !(g > 0)) continue;
      a += g * coarse[2 * v];
      b += g * coarse[2 * v + 1];
      w += g;
    }
    out[2 * i] = w > 0 ? a / w : 0;
    out[2 * i + 1] = w > 0 ? b / w : 0;
  }
  return out;
}

/**
 * May the card show? ``sinceS``: time since the break; ``restS``: how long he has been at rest;
 * ``speedMps``: his speed now. The card never covers a body that still flies.
 */
export function cardMayShow(sinceS, restS, speedMps = 0) {
  if (sinceS >= HURT.cardLastS) return true;
  if (sinceS >= HURT.cardMaxS && speedMps < HURT.cardSlowMps) return true;
  return sinceS >= HURT.cardMinS && restS >= HURT.cardRestS;
}

// ---------------------------------------------------------------------------
// The drawn parts
// ---------------------------------------------------------------------------

/** A soft round spot (white, clear at its edge). */
function softTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const q = g.createRadialGradient(64, 64, 6, 64, 64, 64);
  q.addColorStop(0, "rgba(255,255,255,1)");
  q.addColorStop(0.55, "rgba(255,255,255,0.62)");
  q.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = q;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

function splatTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d");
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  g.fillStyle = "#fff";
  // A body with lobes, then thrown drops
  for (let k = 0; k < 13; k++) {
    const a = (k / 13) * Math.PI * 2 + rnd() * 0.5;
    const d = 26 + 30 * rnd();
    g.beginPath();
    g.arc(128 + Math.cos(a) * d, 128 + Math.sin(a) * d, 26 + 22 * rnd(), 0, Math.PI * 2);
    g.fill();
  }
  g.beginPath();
  g.arc(128, 128, 50, 0, Math.PI * 2);
  g.fill();
  for (let k = 0; k < 16; k++) {
    const a = rnd() * Math.PI * 2;
    const d = 84 + 36 * rnd();
    g.beginPath();
    g.arc(128 + Math.cos(a) * d, 128 + Math.sin(a) * d, 3 + 7 * rnd(), 0, Math.PI * 2);
    g.fill();
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** A torn end: a low dome with a ragged surface (his inside). Its local +Y points out of the body. */
function tornGeometry() {
  const geo = new THREE.IcosahedronGeometry(1, 2);
  const p = geo.attributes.position;
  let seed = 3;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < p.count; i++) {
    const y = p.getY(i);
    const k = 1 + (rnd() - 0.5) * 0.34 * (y > -0.2 ? 1 : 0.2);
    p.setXYZ(i, p.getX(i) * k, y * 0.62 * k + (y > 0.3 ? rnd() * 0.25 : 0), p.getZ(i) * k);
  }
  geo.computeVertexNormals();
  return geo;
}

/**
 * The Far Field draws Boop with a matrix of his own: the stretch of his speed and a larger size in
 * flight (range_far.js stretchMatrix, HERO). A lost limb is a thing in the world: it lies where the
 * server puts it, at the size of his picture (a limb at its true size is a dot beside a Boop that
 * is drawn 6 times as large). This is the share of his matrix that a limb takes at a distance from
 * where it tore: all of it at the tear (one picture: the limb, the strands and the stump meet),
 * and none far from him (the limb lies at its true place). The drawn distance grows with the true
 * distance for a picture of him up to 14 times his size.
 */
export const LIMB_FOLLOW_M = 0.6;
export function limbFollow(distM) {
  const u = Math.max(0, Number(distM) || 0) / LIMB_FOLLOW_M;
  return 1 / (1 + Math.pow(u, 1.4));
}

/** Give a group a frame (a column-major matrix), or its own identity again with null. */
function setFrame(g, m) {
  if (!g) return;
  if (m) {
    g.matrixAutoUpdate = false;
    g.matrix.fromArray(m);
  } else if (!g.matrixAutoUpdate) {
    g.matrixAutoUpdate = true;
    g.position.set(0, 0, 0);
    g.quaternion.identity();
    g.scale.set(1, 1, 1);
    g.updateMatrix();
  } else return;
  g.matrixWorldNeedsUpdate = true;
}

const _fm = new Array(16).fill(0);
const _v = new THREE.Vector3();
const _q = new THREE.Quaternion();
const _s = new THREE.Vector3();
const _m = new THREE.Matrix4();
const _up = new THREE.Vector3(0, 1, 0);
const _c = new THREE.Color();

export class HurtLook {
  /** @param {import("./index.js").RangeLook} look */
  constructor(look) {
    this.look = look;
    this.view = look.view;
    this.studio = look.studio;
    // On his body: the stumps, their strands (frame(): the matrix of his drawn body)
    this.group = new THREE.Group();
    this.group.name = "look-hurt";
    this.view.group.add(this.group);
    // In the world: the drops, the smears, the pool, the marks that find him (frame(): the solver's frame)
    this.big = 1; // the size of his picture on the Far Field (frame()): the drops and a lost limb have it
    this.world = new THREE.Group();
    this.world.name = "look-hurt-world";
    this.view.group.add(this.world);
    this.t = 0;
    this.where = new Map(); // part -> {at, dir, hit, t}
    this.limbs = [];
    this.stumps = [];
    this._pendingTears = new Map(); // part -> {t0} waiting for server pre-snap stretch to sever
    this.hurtT = -1; // the time of the break of this run, or -1
    this.kind = ""; // "ko" or "pop": the break of this run
    this.restS = 0;
    this.flash = 0;
    this.beats = 0;
    this.gave = []; // [part, "ko" | "pop"] of this run
    this.nearHit = 0; // the hardest survived hit of this run (its share of the limit)
    this.nearAt = new Float64Array(7).fill(-1);
    this._holdAt = -1;
    this._holdN = 0;
    this._holdTear = null; // {t0, n}: the hold of a tear waits for its frame (tearReads)
    this._freeT = -Infinity; // the time when the launcher let him go (the start, then the stop of its plate)
    this.heldAt = -1; // the hold of this run came this long after the break (s), or -1
    this._vel = [0, 0];
    this._com = null;
    this._face = null; // {state, bias, until}
    this._dirty = false;
    this.skin = new THREE.Color(0xff7f5c);
    this.inner = new THREE.Color(0xc92a49);
    this._build();
  }

  _build() {
    // Globs of his material
    this.globMat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.3, clearcoat: 0.6, clearcoatRoughness: 0.2 });
    this.globMesh = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 1), this.globMat, GLOBS);
    this.globMesh.name = "look-hurt-globs";
    this.globMesh.frustumCulled = false;
    this.globMesh.castShadow = true;
    this.globMesh.count = 0;
    this.globMesh.setColorAt(0, _c.setRGB(1, 1, 1));
    this.world.add(this.globMesh);
    this.globs = Array.from({ length: GLOBS }, () => ({ live: false, stuck: false, p: new THREE.Vector3(), v: new THREE.Vector3(), r: 0.01, spin: 0 }));
    this._globNext = 0;
    // Smears on the thing that hurt him
    const tex = splatTexture();
    this.smears = [];
    for (let i = 0; i < SMEARS; i++) {
      const m = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 1),
        new THREE.MeshLambertMaterial({ map: tex, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 })
      );
      m.visible = false;
      m.renderOrder = 3;
      this.world.add(m);
      this.smears.push(m);
    }
    this._smearNext = 0;
    // The pool under him at rest
    this.pool = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshPhysicalMaterial({ map: tex, transparent: true, depthWrite: false, roughness: 0.18, clearcoat: 0.7, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 })
    );
    this.pool.visible = false;
    this.pool.renderOrder = 3;
    this.world.add(this.pool);
    this.drips = []; // {vert | stump, t0, next}
    // A hurt Boop at rest: the dark under him and the ring that finds him (HURT_FIND)
    this.patch = new THREE.Mesh(
      new THREE.PlaneGeometry(1, 1),
      new THREE.MeshBasicMaterial({ map: softTexture(), color: MARKS.ink, transparent: true, opacity: 0, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 })
    );
    this.patch.rotation.x = -Math.PI / 2;
    this.patch.visible = false;
    this.patch.renderOrder = 2;
    this.world.add(this.patch);
    const B = BOOP_MARK;
    const ring = (r0, r1, col, alpha, order) => {
      const m = new THREE.Mesh(
        new THREE.RingGeometry(r0, r1, 48),
        new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0, depthWrite: false, depthTest: false, toneMapped: false, side: THREE.DoubleSide })
      );
      m.renderOrder = order;
      m.frustumCulled = false;
      m.userData.alpha = alpha;
      return m;
    };
    this.findRing = new THREE.Group();
    this.findRing.add(ring(B.rM - 0.5 * B.lineM - B.rimM, B.rM + 0.5 * B.lineM + B.rimM, MARKS.ink, 0.85, 6), ring(B.rM - 0.5 * B.lineM, B.rM + 0.5 * B.lineM, MARKS.chalk, 1, 7));
    this.findRing.visible = false;
    this.world.add(this.findRing);
    this.findK = 0; // 0 to 1: how far the rest read is in
    this._endT = -1; // the look's time at the run's end (runEnd)
    this._replaying = false;
    this._kept = null; // the marks as they were when a replay started
    this._slowS = 0; // he is slower than HURT_FIND.slowMps for this long (s)
    // The inside of him: the stump, the limb's torn end, the strands
    this.innerMat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.28, clearcoat: 0.8, clearcoatRoughness: 0.15 });
    this.limbMat = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: 0.4, clearcoat: 0.35, clearcoatRoughness: 0.4, side: THREE.DoubleSide });
    this.tornGeo = tornGeometry();
    const sg = new THREE.CylinderGeometry(0.55, 1, 1, 6, 1);
    sg.translate(0, 0.5, 0); // from its root at 0 along +Y
    this.strandGeo = sg;
    this.strands = [];
    for (let i = 0; i < STRANDS * 2; i++) {
      const m = new THREE.Mesh(sg, this.innerMat);
      m.visible = false;
      m.castShadow = true;
      this.group.add(m);
      this.strands.push({ m, on: false });
    }
    // One very small mesh for each material that shows first in the frame of a break (warm)
    const plane = new THREE.PlaneGeometry(1, 1);
    this.warmSet = [
      new THREE.Mesh(plane, this.smears[0].material),
      new THREE.Mesh(plane, this.pool.material),
      new THREE.Mesh(sg, this.innerMat),
      new THREE.Mesh(this.tornGeo, this.limbMat),
    ];
    for (const m of this.warmSet) {
      m.visible = false;
      m.frustumCulled = false;
      m.castShadow = true;
      m.scale.setScalar(1e-4);
      this.group.add(m);
    }
    this._warmN = 0;
    this.warmOff = false; // the picture job sets it, to measure a break with no warm-up
  }

  /**
   * Build the shaders of the injury before a break needs them: its materials are drawn for some
   * frames, a tenth of a millimetre large, inside Boop. Without it the first knock-out and the
   * first tear after a new stage or a new quality level each build their shaders in the frame
   * of the beat.
   */
  warm() {
    if (!this.warmOff) this._warmN = 3;
  }

  _stepWarm(com) {
    const live = this._warmN > 0 && this.hurtT < 0;
    const on = live && Boolean(com);
    for (const m of this.warmSet) {
      m.visible = on;
      if (on) m.position.set(com[0], com[1], 0);
    }
    if (on) this._warmN -= 1;
    else if (!live) this._warmN = 0;
  }

  /** His colours and gloss now (scene.js PRESET_STYLES through the skin material, boop.js BOOP_FAMILY). */
  _colours() {
    const st = this.studio;
    const fam = BOOP_FAMILY[st.currentPreset] || BOOP_FAMILY[1];
    if (st.skinMaterial?.color) this.skin.copy(st.skinMaterial.color);
    if (st.interiorMaterial?.color) this.inner.copy(st.interiorMaterial.color);
    else this.inner.copy(this.skin).multiplyScalar(0.62);
    this.globMat.roughness = Math.min(0.5, fam.roughness);
    this.globMat.clearcoat = Math.max(0.4, fam.clearcoat);
    this.limbMat.color.copy(this.skin);
    this.limbMat.roughness = fam.roughness;
    this.limbMat.clearcoat = fam.clearcoat;
    this.limbMat.clearcoatRoughness = fam.clearcoatRoughness;
    this.innerMat.color.copy(this.inner).lerp(this.skin, 0.25);
    this.innerMat.envMapIntensity = this.limbMat.envMapIntensity = this.globMat.envMapIntensity = fam.env;
  }

  // ---- The skin's attribute ----------------------------------------------------

  /** The 2 floats for each vertex on both of his skins (the coarse one and the fine one). */
  _attrs() {
    const st = this.studio;
    const sb = st.surfaceBuffers;
    if (!sb || !st.skinGeo) return null;
    let a = st.skinGeo.getAttribute("aLookHurt");
    if (!a || a.count !== sb.maxVerts) {
      a = new THREE.BufferAttribute(new Float32Array(sb.maxVerts * 2), 2);
      a.setUsage(THREE.DynamicDrawUsage);
      st.skinGeo.setAttribute("aLookHurt", a);
    }
    let f = null;
    const pg = st.phongSkinGeo;
    const tv = pg?.getAttribute("aTetVerts");
    if (pg && tv) {
      f = pg.getAttribute("aLookHurt");
      if (!f || f.count !== tv.count) {
        f = new THREE.BufferAttribute(new Float32Array(tv.count * 2), 2);
        f.setUsage(THREE.DynamicDrawUsage);
        pg.setAttribute("aLookHurt", f);
      }
    }
    // The fine skin names the body's vertices; the coarse skin has only those of his surface
    const asset = st.phongDeformer?.asset;
    if (asset?.surfVertIds && this._toSurfOf !== asset) {
      this._toSurfOf = asset;
      this._toSurf = new Int32Array(asset.nVerts).fill(-1);
      for (let s = 0; s < asset.surfVertIds.length; s++) this._toSurf[asset.surfVertIds[s]] = s;
    }
    return { coarse: a, fine: f, tetVerts: tv, tetBary: pg?.getAttribute("aTetBary") };
  }

  _push() {
    const at = this._attrs();
    if (!at) return;
    at.coarse.needsUpdate = true;
    if (at.fine && at.tetVerts && at.tetBary) {
      fineHurt(at.tetVerts.array, at.tetBary.array, at.tetVerts.count, at.coarse.array, at.coarse.count, at.fine.array, this._toSurf || null);
      at.fine.needsUpdate = true;
    }
    this._dirty = true;
  }

  // ---- Events --------------------------------------------------------------------

  /** A RANGE event from the server (range_mode.js hands each one on). */
  event(ev) {
    const v = Array.isArray(ev?.vec) ? ev.vec : [0, 0, 0];
    const a = Number(ev?.a);
    if (a === HURT_EV.START) {
      this.clear();
      this._freeT = this.t;
    } else if (a === HURT_EV.LAUNCHED) {
      this._freeT = this.t;
    } else if (a === HURT_EV.WHERE) {
      const p = Array.isArray(ev.pos) ? ev.pos : [0, 0, 0];
      this.where.set(Math.round(v[0]), { at: [Number(p[0]), Number(p[1]), Number(p[2])], dir: [Number(v[1]) || 0, Number(v[2]) || 0], hit: Number(ev.magnitude) > 0.5, t: this.t });
    } else if (a === HURT_EV.GAVE) {
      const how = Number(v[2]) >= 1.5 ? "tear" : "crush";
      this._gave(Math.round(v[0]), v[1] > 0.5 ? "ko" : "pop", Number(ev.magnitude) || 1, how);
    } else if (a === HURT_EV.LOAD) {
      const part = Math.round(v[0]);
      const share = Number(ev.magnitude) || 0;
      if (share >= HURT.nearFrom && share < 1 && this.hurtT < 0 && part >= 0 && part < 7 && share > this.nearAt[part] + 0.04) {
        this.nearAt[part] = share;
        this._beat(part, "near", share);
      }
    }
  }

  _whereOf(part) {
    const w = this.where.get(part);
    if (w && this.t - w.t <= 0.25) return w;
    const c = this.view._centW;
    return { at: [c[3 * part], c[3 * part + 1], c[3 * part + 2]], dir: [0, 0], hit: false, t: this.t };
  }

  _gave(part, kind, share, how = "tear") {
    if (!(part >= 0 && part < 7)) return;
    if (this.hurtT < 0) {
      this.hurtT = this.t;
      this.kind = kind;
      this.restS = 0;
      this._card(true);
    } else if (kind === "ko") this.kind = "ko";
    this.gave.push([part, kind]);
    this._beat(part, kind, share);
    if (kind === "pop") {
      if (how === "tear" && this._holdAt >= 0) {
        // The hold of a tear comes when the limb is apart, not at a fixed time (tearReads)
        if (!this._holdTear) this._holdTear = { t0: this.t, n: this._holdN };
        this._holdAt = -1;
      }
      if (how === "tear") {
        // Keep the limb attached on Main Boop while server pre-snap stretch runs; _syncSimLimbs
        // hides Main Boop's limb and spawns the real soft-body limb mesh the instant it severs!
        this._pendingTears.set(part, { t0: this.t });
      } else {
        // Crush-break (e.g. broken leg on landing): keep visibly attached on the deformed mesh
        // so it crumples, bends the wrong way, and drags while leaking drops!
        const pos = this._pos;
        const surf = this.view.parts.surf;
        if (pos && surf.length) {
          const w = this._whereOf(part);
          const n = Math.min(surf.length, Math.floor(pos.length / 3));
          const vi = nearestVert(pos, n, w.at, surf, part);
          if (vi >= 0) this.drips.push({ vert: vi, stump: null, t0: this.t, next: this.t + 0.05 });
        }
      }
    }
    // His face: a wince, then a slack face (knocked out) or lasting pain (a torn/broken limb)
    this._face = this.kind === "ko" ? { kind: "ko", t0: this.t } : { kind: "pain", t0: this.t };
  }

  /** The beat at a part: the flash, the bruise, the globs, the smear, the hold. */
  _beat(part, kind, share) {
    const pos = this._pos;
    const surf = this.view.parts.surf;
    const at = this._attrs();
    if (!pos || !at || !surf.length) return;
    this._colours();
    const n = Math.min(surf.length, Math.floor(pos.length / 3), at.coarse.count);
    const w = this._whereOf(part);
    const beat = beatOf(kind, share);
    // A strain with no contact (the push of a launcher) leaves a faint mark and no burst
    if (kind === "near" && !w.hit) {
      beat.globs = 0;
      beat.gain *= 0.5;
    } else if (kind === "near") this.nearHit = Math.max(this.nearHit, share);
    const radius = HURT.radius[part] * beat.radius;
    let place = w.at;
    // The bruise is on his skin: at the contact, or at the nearest skin of the part
    if (hurtWeights(pos, n, place, radius, beat.gain, at.coarse.array) < beat.gain * 0.45) {
      const i = nearestVert(pos, n, place, surf, part);
      if (i >= 0) {
        place = [pos[3 * i], pos[3 * i + 1], pos[3 * i + 2]];
        hurtWeights(pos, n, place, radius, beat.gain, at.coarse.array);
      }
    }
    this._push();
    this.flash = Math.max(this.flash, beat.flash);
    this.beats += 1;
    // The burst goes away from the thing that hit him, and a little with his own motion
    const dx = w.hit ? w.dir[0] : 0;
    const dy = w.hit ? w.dir[1] : 1;
    if (beat.globs > 0) this._burst(place, [dx, dy], beat.globs, kind === "near" ? 2.8 : 5.2, beat.size, beat.lumps);
    // He leaks from the place (a torn limb leaks from its stump: _tear)
    if (kind === "ko") this.drips.push({ vert: nearestVert(pos, n, place, surf, part), stump: null, t0: this.t, next: this.t + 0.05 });
    if (w.hit) this._smear(w.at, w.dir, beat.smear);
    if (beat.hold > 0) {
      this._holdAt = this.t + beat.after;
      this._holdN = beat.hold;
    }
    if (kind === "near" && !this._face) this._face = { kind: "wince", t0: this.t };
  }

  _burst(at, dir, n, speed, size = 1, lumps = 0) {
    const base = Math.atan2(dir[1], dir[0]);
    for (let k = 0; k < n + lumps; k++) {
      const g = this.globs[this._globNext];
      this._globNext = (this._globNext + 1) % GLOBS;
      const lump = k >= n;
      const a = base + (Math.random() - 0.5) * 2.5;
      const sp = speed * (0.35 + 0.65 * Math.random()) * (lump ? 0.55 : 1);
      g.live = true;
      g.stuck = false;
      g.r = size * (lump ? 0.042 + 0.02 * Math.random() : 0.015 + 0.032 * Math.random() * Math.random());
      g.p.set(at[0] + (Math.random() - 0.5) * 0.04, at[1] + (Math.random() - 0.5) * 0.04, at[2] + (Math.random() - 0.5) * 0.12);
      g.v.set(Math.cos(a) * sp + 0.35 * this._vel[0], Math.sin(a) * sp + 0.9 + 0.35 * this._vel[1], (Math.random() - 0.5) * 1.1);
      g.inner = Math.random() < 0.4;
    }
    this._globsDirty = true;
  }

  /** One drop that leaves him at ``p`` with a part of his own speed. */
  _drop(p, r) {
    const g = this.globs[this._globNext];
    this._globNext = (this._globNext + 1) % GLOBS;
    g.live = true;
    g.stuck = false;
    g.r = r;
    g.inner = Math.random() < 0.6;
    g.p.set(p[0], p[1], p[2] + (Math.random() - 0.5) * 0.05);
    g.v.set(0.55 * this._vel[0] + (Math.random() - 0.5) * 0.5, 0.55 * this._vel[1] + (Math.random() - 0.5) * 0.5, (Math.random() - 0.5) * 0.3);
    this._globsDirty = true;
  }

  _dripAt(d) {
    if (d.stump?.at) return [d.stump.at.x, d.stump.at.y, d.stump.at.z];
    const pos = this._pos;
    return pos && d.vert >= 0 && 3 * d.vert + 2 < pos.length ? [pos[3 * d.vert], pos[3 * d.vert + 1], pos[3 * d.vert + 2]] : null;
  }

  /** He leaks: a stream of drops at first, then slow drops. A pool grows under him at rest. */
  _stepDrips(dt) {
    for (const d of this.drips) {
      const age = this.t - d.t0;
      if (this.t < d.next || age > 12) continue;
      d.next = this.t + (age < 1.5 ? 0.04 + 0.05 * Math.random() : 0.3 + 0.35 * Math.random());
      const p = this._dripAt(d);
      if (p) this._drop(p, age < 1.5 ? 0.014 + 0.02 * Math.random() : 0.012 + 0.01 * Math.random());
    }
    const d0 = this.drips[0];
    if (!d0 || Math.hypot(this._vel[0], this._vel[1]) > HURT.restMps) return;
    const m = this.pool;
    if (m.visible) {
      // A piece of a barrier pushed him away from his pool: the pool stays there as a mark, and
      // a new pool starts under him
      const p = this._dripAt(d0);
      if (p && Math.abs(p[0] - m.position.x) > Math.max(0.6, 1.3 * m.scale.x)) {
        const k = this.smears[this._smearNext];
        this._smearNext = (this._smearNext + 1) % SMEARS;
        k.material.color.copy(m.material.color);
        k.material.opacity = 0.92;
        k.rotation.copy(m.rotation);
        k.position.copy(m.position);
        k.scale.copy(m.scale);
        k.userData.wall = null;
        k.userData.t0 = this.t;
        k.visible = true;
        m.visible = false;
      }
    }
    if (!m.visible) {
      const p = this._dripAt(d0);
      if (!p) return;
      const y = this._support(p[0], p[1] + 0.05);
      if (p[1] - y > 0.3) return; // he hangs over a gap: no pool
      // Deep and wet: a pool of his own light colour was lost on warm boards
      m.material.color.copy(this.inner).lerp(this.skin, 0.3).multiplyScalar(0.55);
      m.material.envMapIntensity = this.globMat.envMapIntensity;
      m.rotation.set(-Math.PI / 2, 0, Math.random() * Math.PI * 2);
      m.position.set(p[0], y + 0.009, Math.max(-0.45, Math.min(0.45, p[2])));
      m.visible = true;
      this._poolS = 0;
    }
    this._poolS += dt;
    const s = 0.14 + 0.5 * (1 - Math.exp(-this._poolS / 1.3));
    m.scale.set(s, s, 1);
  }

  /** His material on the thing that hurt him. ``dir``: from the thing into Boop. */
  _smear(at, dir, size) {
    const m = this.smears[this._smearNext];
    this._smearNext = (this._smearNext + 1) % SMEARS;
    const floorY = this.view.rigY;
    m.material.color.copy(this.skin).lerp(this.inner, 0.35).multiplyScalar(0.9);
    m.material.opacity = 0.92;
    m.rotation.set(0, 0, Math.random() * Math.PI * 2);
    if (dir[1] > 0.6) {
      // A floor or the top of a plank: the smear lies on it
      const y = supportUnder(this.look.rigs.tops, at[0], at[1] + 0.08, floorY);
      m.rotation.set(-Math.PI / 2, 0, Math.random() * Math.PI * 2);
      m.position.set(at[0], y + 0.006, Math.max(-0.5, Math.min(0.5, at[2])));
      m.scale.set(size * 1.5, size * 1.5, 1);
      m.userData.wall = null;
      m.userData.t0 = this.t;
    } else {
      // If a nearby barrier already shattered on this frame, do not leave a smear floating in mid-air
      const items = this.view.items;
      if (items && typeof items.values === "function") {
        for (const it of items.values()) {
          if (it.broken && it.group && Math.abs(it.group.position.x - at[0]) < 1.35) return;
        }
      }
      // A wall, a beam, a ceiling: on the face toward the camera, a little into the thing
      m.position.set(at[0] - dir[0] * size * 0.42, at[1] - dir[1] * size * 0.42, 0.512);
      m.scale.set(size, size, 1);
      // The thing can break and leave: then its smear goes with it (_stepSmears)
      m.userData.wall = { at: [at[0], at[1]], dir: [dir[0], dir[1]], t0: this.t };
      m.userData.t0 = this.t;
    }
    m.visible = true;
  }

  /** A smear on a thing that Boop went through (it broke) has no thing to be on: it goes. */
  _stepSmears() {
    const c = this._com;
    if (!c) return;
    const items = this.view.items;
    for (const m of this.smears) {
      const w = m.userData.wall;
      if (!m.visible || !w) continue;
      if (items && typeof items.values === "function") {
        let gone = false;
        for (const it of items.values()) {
          if (it.broken && it.group && Math.abs(it.group.position.x - w.at[0]) < 1.35) {
            gone = true;
            break;
          }
        }
        if (gone) {
          m.visible = false;
          continue;
        }
      }
      if (this.t - w.t0 > 1.2) continue;
      if ((c[0] - w.at[0]) * -w.dir[0] + (c[1] - w.at[1]) * -w.dir[1] > 0.5) m.visible = false;
    }
  }

  // ---- A torn limb ---------------------------------------------------------------

  /** Create a real soft-body detached limb driven directly by the server EXT_DETACHED_LIMBS vertex stream. */
  _attachSimLimb(dl) {
    const part = dl.part;
    if (this.limbs.some((l) => l.part === part)) return null;
    const pos = this._pos;
    const st = this.studio;
    const sb = st.surfaceBuffers;
    const surf = this.view.parts.surf;
    const at = this._attrs();
    if (!sb || !at || !surf.length || part < 3) return null;
    this._colours();
    const idx = sb.skinIndices;
    const count = sb.skinIndexCount;
    const { verts, tris } = partLocalTriangles(idx, count, surf, part);
    const seamAll = seamVerts(idx, count, surf, part);
    if (tris.length < 9 || verts.length !== dl.n_surf) return null;
    // Use trunk-side seam vertices for the stump ring so collapsed detached verts never shrink its radius
    const trunkSeam = Uint32Array.from(Array.from(seamAll).filter((v) => surf[v] !== part));
    const stumpRingVerts = trunkSeam.length >= 3 ? trunkSeam : seamAll;

    const posBuf = new Float32Array(dl.pos.length);
    posBuf.set(dl.pos);
    const posAttr = new THREE.BufferAttribute(posBuf, 3);
    posAttr.setUsage(THREE.DynamicDrawUsage);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", posAttr);
    geo.setIndex(new THREE.BufferAttribute(tris, 1));
    geo.computeVertexNormals();

    const mesh = new THREE.Mesh(geo, this.limbMat);
    mesh.name = `look-hurt-sim-limb-${part}`;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.frustumCulled = false;
    // The limb, its torn end and its short strands have a frame of their own (frame())
    const holder = new THREE.Group();
    holder.name = `look-hurt-limb-${part}`;
    this.view.group.add(holder);
    holder.add(mesh);

    // Torn raw inner end cap (positioned directly in world space from dl.seam_end / dl.seam_axis)
    const cap = new THREE.Mesh(this.tornGeo, this.innerMat);
    cap.castShadow = true;
    cap.frustumCulled = false;
    holder.add(cap);

    const endWorld = new THREE.Vector3(dl.seam_end[0], dl.seam_end[1], dl.seam_end[2]);
    const axisWorld = new THREE.Vector3(dl.seam_axis[0], dl.seam_axis[1], dl.seam_axis[2]).normalize();
    const rad = limbEndR(dl.seam_radius);
    cap.position.copy(endWorld).addScaledVector(axisWorld, -rad * 0.25);
    cap.quaternion.setFromUnitVectors(_up, axisWorld);
    cap.scale.setScalar(rad * 1.02);

    const limb = {
      sim: true,
      holder,
      mesh,
      cap,
      posAttr,
      part,
      endWorld,
      axisWorld,
      rad,
      at: [endWorld.x, endWorld.y, endWorld.z],
      prevAt: [endWorld.x, endWorld.y, endWorld.z],
      rest: false,
      restS: 0,
      age: 0,
    };
    this.limbs.push(limb);
    this._pendingTears.delete(part);

    // Hide the severed limb's vertices on Main Boop (both coarse & fine skin) and bruise the seam
    const arr = at.coarse.array;
    const n = Math.min(surf.length, at.coarse.count);
    for (let i = 0; i < n; i++) if (surf[i] === part) arr[2 * i + 1] = 1;
    for (const v of seamAll) arr[2 * v] = Math.max(arr[2 * v], 0.92);
    this._push();

    // Raw inner stump on Main Boop at the trunk-side seam ring
    const ring = pos ? ringOf(pos, stumpRingVerts) : [endWorld.x, endWorld.y, endWorld.z, rad];
    const stump = { part, seam: stumpRingVerts, mesh: new THREE.Mesh(this.tornGeo, this.innerMat), r: ring[3] || rad };
    stump.mesh.castShadow = true;
    this.group.add(stump.mesh);
    this.stumps.push(stump);
    this._placeStump(stump);
    this.drips.push({ vert: -1, stump, t0: this.t, next: this.t + 0.05 });

    // Material-dependent snapping strands between Main Boop's real stump and the detached limb's real torn end
    const preset = this.studio.currentPreset;
    const snapBase = preset === 3 ? 0.10 : preset === 0 ? 0.18 : preset === 2 ? 0.26 : 0.22;
    let k = 0;
    for (const s of this.strands) {
      if (s.on || k >= STRANDS) continue;
      const a = (k / STRANDS) * Math.PI * 2 + Math.random();
      const rr = (stump.r || rad) * (0.25 + 0.5 * Math.random());
      Object.assign(s, {
        on: true,
        limb,
        stump,
        off: [Math.cos(a) * rr, Math.sin(a) * rr],
        r0: 0.01 + 0.009 * Math.random(),
        l0: 0.05,
        snapAt: Math.min(0.32, snapBase * (0.75 + 0.5 * Math.random())),
        snapT: -1,
        age: 0,
        mate: null,
        side: 0,
      });
      k += 1;
    }
    this._hideGear();
    return limb;
  }

  /** The hold of a tear: on the first frame that reads as a tear (tearReads). */
  _stepTearHold(post) {
    const h = this._holdTear;
    if (!h) return;
    const gaps = [];
    for (const st of this.stumps) {
      const limb = this.limbs.find((l) => l.sim && l.part === st.part);
      if (limb && st.at) gaps.push(limb.endWorld.distanceTo(st.at));
    }
    const r = tearReads({ age: this.t - h.t0, pending: this._pendingTears.size, gaps, free: this.t - this._freeT });
    if (r === "wait") return;
    if (r === "hold") {
      post.hold(h.n);
      this.heldAt = this.t - h.t0;
    }
    this._holdTear = null;
  }

  /** Sync all detached soft-body limbs from the latest interpolated server snapshot stream. */
  _syncSimLimbs(detachedLimbs, dt) {
    if (!Array.isArray(detachedLimbs) || !detachedLimbs.length) return;
    for (const dl of detachedLimbs) {
      if (!dl || dl.body !== 0 || !dl.pos || !dl.pos.length) continue;
      let limb = this.limbs.find((l) => l.part === dl.part);
      if (!limb) limb = this._attachSimLimb(dl);
      if (!limb || !limb.sim) continue;
      if (limb.posAttr.array.length !== dl.pos.length) continue;
      limb.posAttr.array.set(dl.pos);
      limb.posAttr.needsUpdate = true;
      limb.mesh.geometry.computeVertexNormals();
      limb.mesh.geometry.computeBoundingSphere();
      // Compute world centroid for stats() and rest tracking
      let cx = 0;
      let cy = 0;
      let cz = 0;
      const nv = dl.n_surf || Math.floor(dl.pos.length / 3);
      for (let i = 0; i < nv; i++) {
        cx += dl.pos[3 * i];
        cy += dl.pos[3 * i + 1];
        cz += dl.pos[3 * i + 2];
      }
      if (nv > 0) {
        cx /= nv;
        cy /= nv;
        cz /= nv;
      }
      if (dt > 1e-4) {
        const sp = Math.hypot(cx - limb.prevAt[0], cy - limb.prevAt[1], cz - limb.prevAt[2]) / dt;
        limb.restS = sp < 0.25 ? limb.restS + dt : 0;
        limb.rest = limb.restS >= 0.35;
      }
      limb.prevAt[0] = limb.at[0];
      limb.prevAt[1] = limb.at[1];
      limb.prevAt[2] = limb.at[2];
      limb.at[0] = cx;
      limb.at[1] = cy;
      limb.at[2] = cz;
      limb.age += dt;
      // Update torn inner end cap & world seam anchor for strands
      limb.endWorld.set(dl.seam_end[0], dl.seam_end[1], dl.seam_end[2]);
      limb.axisWorld.set(dl.seam_axis[0], dl.seam_axis[1], dl.seam_axis[2]);
      if (limb.axisWorld.lengthSq() > 1e-8) limb.axisWorld.normalize();
      else limb.axisWorld.set(0, 1, 0);
      const rad = limbEndR(dl.seam_radius, limb.rad);
      limb.rad = rad;
      limb.radSim = Number(dl.seam_radius) || 0; // for a check: the sim's own value
      limb.cap.position.copy(limb.endWorld).addScaledVector(limb.axisWorld, -rad * 0.25);
      limb.cap.quaternion.setFromUnitVectors(_up, limb.axisWorld);
      limb.cap.scale.setScalar(rad * 1.02);
    }
  }

  _hideGear() {
    const v = this.view;
    for (const l of this.limbs) {
      if (l.part >= 5 && v.knees?.[l.part - 5]) v.knees[l.part - 5].visible = false;
      if (v.warm) v.warm[l.part] = 0;
    }
  }

  _placeStump(stump) {
    const pos = this._pos;
    if (!pos) return;
    const ring = ringOf(pos, stump.seam);
    const c = this.view._centW;
    // Out of the body: from the trunk's centre to the seam
    const tx = 0.5 * (c[3] + c[6]);
    const ty = 0.5 * (c[4] + c[7]);
    const tz = 0.5 * (c[5] + c[8]);
    _v.set(ring[0] - tx, ring[1] - ty, ring[2] - tz).normalize();
    stump.axis = stump.axis || new THREE.Vector3();
    stump.axis.copy(_v);
    stump.at = stump.at || new THREE.Vector3();
    stump.at.set(ring[0], ring[1], ring[2]);
    stump.r = ring[3];
    stump.mesh.position.copy(stump.at).addScaledVector(_v, -ring[3] * 0.3);
    stump.mesh.quaternion.setFromUnitVectors(_up, _v);
    stump.mesh.scale.setScalar(Math.max(0.02, ring[3] * 1.02));
  }

  // ---- Each frame ---------------------------------------------------------------

  /** ``pos``: the snapshot's vertices as drawn; ``com``: Boop's centre [x, y]; ``detachedLimbs``: server soft-body limbs. */
  update(dt, pos, com, detachedLimbs = null) {
    this._pos = pos && pos.length >= 3 ? pos : null;
    const post = this.look.post;
    // The body says it: no stars round his head, no spark puff at a part (range_view.js)
    const view = this.view;
    if (view.sparkPts) view.sparkPts.visible = false;
    view.koT = -1;
    for (const st of view.stars || []) st.visible = false;
    // Nor the play room's three small dizzy stars (vfx.js): at the Range's scale they are specks
    const dizzy = this.studio.vfx?.dizzyStarMesh;
    if (dizzy) dizzy.visible = false;
    if (this._warmN > 0 || this.warmSet[0].visible) this._stepWarm(com);
    if (post.holding) return; // the picture holds: so does all of this
    const step = Math.min(0.05, Math.max(0, dt));
    this.t += step;
    if (com && this._com && step > 0) {
      const k = Math.min(1, step / 0.05);
      this._vel[0] += ((com[0] - this._com[0]) / step - this._vel[0]) * k;
      this._vel[1] += ((com[1] - this._com[1]) / step - this._vel[1]) * k;
    }
    this._com = com ? [com[0], com[1]] : null;
    if (this._holdAt >= 0 && this.t >= this._holdAt) {
      post.hold(this._holdN);
      this.heldAt = this.hurtT >= 0 ? this.t - this.hurtT : 0;
      this._holdAt = -1;
    }
    // The flash goes fast, the bruise stays
    this.flash *= Math.exp(-step / 0.11);
    if (this.flash < 0.004) this.flash = 0;
    const U = this.look.boop.U;
    if (U.uHurtFlash) U.uHurtFlash.value = this.flash;
    this._syncSimLimbs(detachedLimbs, step);
    this._stepTearHold(post);
    this._stepDrips(step);
    this._stepSmears();
    this._stepGlobs(step);
    this._stepLimbs(step);
    for (const s of this.stumps) this._placeStump(s);
    this._stepStrands(step);
    if (this.limbs.length) this._hideGear();
    this._stepFace();
    // The card waits until he rests
    if (this.hurtT >= 0) {
      const sp = Math.hypot(this._vel[0], this._vel[1]);
      this.restS = sp < HURT.restMps ? this.restS + step : 0;
      if (this._waiting && cardMayShow(this.t - this.hurtT, this.restS, sp)) this._card(false);
    }
    this._stepFind(step);
  }

  /**
   * The frames of the injury's parts (range_view.js, each frame). ``frameM``: the solver's frame in
   * the world (the Far Field's moving origin). ``bodyM``: the matrix of his drawn body (his stretch
   * and his size). ``com``: his centre in the solver's frame. ``fb``: the numbers of his picture
   * ({ox, oy, g, floorY}: the origin, his drawn size, the ground under him in the solver's
   * frame). With no ``frameM`` each part has the view's own frame, as on a stage.
   */
  frame(frameM, bodyM, com, fb = null) {
    const body = frameM ? bodyM || frameM : null;
    setFrame(this.group, body);
    setFrame(this.world, frameM || null);
    // The drops have the size of his picture
    const big = frameM && fb ? Math.max(1, Number(fb.g) || 1) : 1;
    if (Math.abs(big - this.big) > 1e-3) this._globsDirty = true;
    this.big = big;
    for (const l of this.limbs) {
      if (!l.holder) continue;
      if (!frameM) {
        setFrame(l.holder, null);
        continue;
      }
      // The limb's own frame: its true place, at the size of his picture, on the ground under it
      let own = frameM;
      if (big > 1.001) {
        own = stretchMatrix(fb.ox, fb.oy, l.at, 1, 0, 1, big, heroLift(l.at[1] - (Number(fb.floorY) || 0)));
      }
      let w = 0;
      if (com && body !== frameM) {
        const r = Math.hypot(l.at[0] - com[0], l.at[1] - com[1]);
        if (l.r0 === undefined) l.r0 = r; // where it tore
        w = limbFollow(r - l.r0);
      }
      for (let i = 0; i < 16; i++) _fm[i] = own[i] + w * (body[i] - own[i]);
      setFrame(l.holder, _fm);
    }
  }

  /** The run ended: the replay's clip ends at this time of the look. */
  runEnd() {
    this._endT = this.t;
  }

  /**
   * A replay of the run's last ``durationS`` starts or stops (range_replay.js). The injury itself
   * stays as it is. The marks that came in the clip (a smear, the pool) go back and come again
   * from the replayed events, and the rest read is off: the replay has its own frame. At the
   * replay's end each mark is as it was.
   */
  replay(on, durationS = 0) {
    if (on && !this._replaying) {
      const cut = (this._endT >= 0 ? this._endT : this.t) - Math.max(0, Number(durationS) || 0);
      const p = this.pool;
      this._kept = {
        smears: this.smears.map((m) => ({ visible: m.visible, position: m.position.clone(), rotation: m.rotation.clone(), scale: m.scale.clone(), color: m.material.color.clone(), opacity: m.material.opacity, wall: m.userData.wall, t0: m.userData.t0 })),
        next: this._smearNext,
        pool: { visible: p.visible, position: p.position.clone(), rotation: p.rotation.clone(), scale: p.scale.clone(), s: this._poolS },
      };
      for (const m of this.smears) if (m.visible && Number(m.userData.t0) > cut) m.visible = false;
      // The pool grows only at rest, and a run ends at rest: it came in the clip
      p.visible = false;
      this._poolS = 0;
    } else if (!on && this._replaying && this._kept) {
      const k = this._kept;
      this.smears.forEach((m, i) => {
        const o = k.smears[i];
        m.visible = o.visible;
        m.position.copy(o.position);
        m.rotation.copy(o.rotation);
        m.scale.copy(o.scale);
        m.material.color.copy(o.color);
        m.material.opacity = o.opacity;
        m.userData.wall = o.wall;
        m.userData.t0 = o.t0;
      });
      this._smearNext = k.next;
      const p = this.pool;
      p.visible = k.pool.visible;
      p.position.copy(k.pool.position);
      p.rotation.copy(k.pool.rotation);
      p.scale.copy(k.pool.scale);
      this._poolS = k.pool.s;
      this._kept = null;
    }
    this._replaying = Boolean(on);
    if (on) this._slowS = 0;
  }

  /** A hurt Boop at rest: the rim, the dark under him and the ring (HURT_FIND). */
  _stepFind(step) {
    const F = HURT_FIND;
    const com = this._com;
    this._slowS = !this._replaying && this.hurtT >= 0 && Math.hypot(this._vel[0], this._vel[1]) < F.slowMps ? this._slowS + step : 0;
    const on = this._slowS >= F.afterS && Boolean(com);
    this.findK = on ? Math.min(1, this.findK + step / F.inS) : Math.max(0, this.findK - step / 0.15);
    const k = this.findK;
    const U = this.look.boop.U;
    if (U.uHurtRim) U.uHurtRim.value = F.rim * k * k;
    const show = k > 0.005 && Boolean(com);
    this.patch.visible = show;
    this.findRing.visible = show;
    const post = this.look.post;
    if (!show) {
      post.spot(0.5, 0.5, 0.06, 0);
      return;
    }
    // The spotlight: his place in the picture (the page's camera)
    const cam = this.studio.camera;
    if (cam) {
      _v.set(com[0], com[1], 0);
      this.view.group.localToWorld(_v);
      _v.project(cam);
      post.spot(0.5 + 0.5 * _v.x, 0.5 + 0.5 * _v.y, spotRadius(this.view.frame), spotStrength(_v.x, _v.y, k));
    }
    const y = this._support(com[0], com[1] + 0.05);
    this.patch.visible = com[1] - y < 0.7; // over a gap: no ground to darken
    this.patch.position.set(com[0], y + 0.007, 0);
    this.patch.scale.set(F.patchM, 1.5, 1);
    this.patch.material.opacity = F.patchA * k;
    const r = findRingAt((this.view.frame?.w || F.viewM) / F.viewM, k);
    this.findRing.visible = r.alpha > 0.01;
    this.findRing.position.set(com[0], com[1], 0.34);
    this.findRing.scale.set(r.scale, r.scale, 1);
    for (const m of this.findRing.children) m.material.opacity = m.userData.alpha * r.alpha;
  }

  _support(x, y) {
    return supportUnder(this.look.rigs.tops, x, y, this.view.rigY);
  }

  _stepGlobs(dt) {
    let n = 0;
    let moved = this._globsDirty;
    for (const g of this.globs) {
      if (!g.live) continue;
      if (!g.stuck) {
        moved = true;
        g.v.y -= G * dt;
        g.p.addScaledVector(g.v, dt);
        const sy = this._support(g.p.x, g.p.y + 0.06);
        if (g.p.y - g.r * 0.3 <= sy && g.v.y < 0) {
          g.stuck = true;
          g.p.y = sy + g.r * 0.2;
          g.spin = Math.random() * 6.28;
        }
      }
      const R = g.r * (this.big || 1); // the size of his picture on the Far Field (frame())
      if (g.stuck) {
        _q.setFromAxisAngle(_up, g.spin);
        _s.set(R * 2.1, R * 0.24, R * 1.8);
      } else {
        const sp = g.v.length();
        const k = Math.min(1, sp / 7);
        _q.setFromUnitVectors(_up, _v.copy(g.v).multiplyScalar(1 / Math.max(1e-6, sp)));
        _s.set(R * (1 - 0.18 * k), R * (1 + 0.5 * k), R * (1 - 0.18 * k));
      }
      _m.compose(g.p, _q, _s);
      this.globMesh.setMatrixAt(n, _m);
      this.globMesh.setColorAt(n, g.inner ? _c.copy(this.inner).lerp(this.skin, 0.45) : _c.copy(this.skin));
      n += 1;
    }
    if (moved || n !== this.globMesh.count) {
      this.globMesh.count = n;
      this.globMesh.instanceMatrix.needsUpdate = true;
      if (this.globMesh.instanceColor) this.globMesh.instanceColor.needsUpdate = true;
    }
    this._globsDirty = false;
  }

  _stepLimbs(dt) {
    for (const l of this.limbs) {
      if (l.sim) continue; // driven directly by server soft-body DetachedLimb vertex stream
      l.age += dt;
      if (l.rest) continue;
      const m = l.mesh;
      if (l.age < 0.16) {
        // The strands still hold: he pulls the limb along
        const k = Math.min(1, dt * 28);
        l.v.x += (l.carry * this._vel[0] + l.kick.x - l.v.x) * k;
        l.v.y += (l.carry * this._vel[1] + l.kick.y - l.v.y) * k;
      }
      l.v.y -= G * dt;
      m.position.addScaledVector(l.v, dt);
      // It does not pass him: what stops him stops it too (the limb has no contacts of its own)
      const cx = this._com ? this._com[0] : m.position.x;
      const ahead = (m.position.x - cx) * Math.sign(l.v.x || 1);
      if (l.age > 0.3 && ahead > 0.75) {
        m.position.x = cx + 0.75 * Math.sign(l.v.x || 1);
        l.v.x *= -0.22;
        l.w *= -0.5;
      }
      m.position.z += (0 - m.position.z) * Math.min(1, dt * 2);
      m.rotation.z += l.w * dt;
      const sy = this._support(m.position.x, m.position.y + 0.1);
      if (m.position.y - l.half <= sy && l.v.y < 0) {
        m.position.y = sy + l.half;
        if (l.v.y < -1.2) {
          l.v.y *= -0.28;
          l.v.x *= 0.6;
          l.w *= 0.5;
        } else {
          l.v.y = 0;
          l.v.x *= Math.max(0, 1 - 6 * dt);
          // It comes to lie along the ground
          const lie = Math.atan2(l.axis.y, l.axis.x);
          const want = Math.round((m.rotation.z + lie) / Math.PI) * Math.PI - lie;
          m.rotation.z += (want - m.rotation.z) * Math.min(1, dt * 9);
          l.w *= Math.max(0, 1 - 8 * dt);
          if (Math.abs(l.v.x) < 0.05 && Math.abs(want - m.rotation.z) < 0.02) l.rest = true;
        }
      }
    }
  }

  _stepStrands(dt) {
    for (const s of this.strands) {
      if (!s.on) {
        s.m.visible = false;
        continue;
      }
      s.age += dt;
      const st = s.stump;
      const l = s.limb;
      if (s.side === 1) {
        if (l.sim) {
          s.m.position.copy(l.endWorld);
          s.m.quaternion.setFromUnitVectors(_up, l.axisWorld);
        }
        continue; // the limb's own end: it rides on the limb
      }
      // From the stump (a place on its ring) to the limb's torn end
      _q.setFromUnitVectors(_up, st.axis);
      const a = _v.set(s.off[0], 0, s.off[1]).applyQuaternion(_q).add(st.at).clone();
      const b = l.sim
        ? l.endWorld.clone()
        : _v.copy(l.end).applyQuaternion(l.mesh.quaternion).add(l.mesh.position).clone();
      const d = b.sub(a);
      const len = d.length();
      if (s.snapT < 0 && (len > s.snapAt || s.age > 0.35)) {
        s.snapT = s.age;
        s.snapLen = Math.min(len, s.snapAt, 0.28);
        // The other half stays on the limb as a short end
        const mate = this.strands.find((x) => !x.on);
        if (mate) {
          Object.assign(mate, { on: true, side: 1, limb: l, stump: st });
          if (l.sim) {
            (l.holder || this.group).add(mate.m);
            mate.m.position.copy(l.endWorld);
            mate.m.quaternion.setFromUnitVectors(_up, l.axisWorld);
          } else {
            l.mesh.add(mate.m);
            mate.m.position.copy(l.end);
            mate.m.quaternion.setFromUnitVectors(_up, l.axis);
          }
          mate.m.scale.set(s.r0 * 0.8, 0.025 + 0.03 * Math.random(), s.r0 * 0.8);
          mate.m.visible = true;
        }
      }
      s.m.visible = true;
      s.m.position.copy(a);
      if (s.snapT < 0) {
        const drawLen = Math.min(len, s.snapAt);
        const thin = s.r0 * Math.sqrt(s.l0 / Math.max(s.l0, drawLen));
        s.m.quaternion.setFromUnitVectors(_up, d.multiplyScalar(1 / Math.max(1e-6, len)));
        s.m.scale.set(Math.max(0.0035, thin), Math.max(0.005, drawLen), Math.max(0.0035, thin));
      } else {
        // It springs back quickly to a short ragged stub hanging from the stump
        const u = Math.min(1, (s.age - s.snapT) / 0.08);
        const stub = 0.024 + 0.024 * ((s.off[0] * 31.7) % 1 + 1) * 0.5;
        const ln = Math.min(s.snapLen, 0.28) * 0.45 * (1 - u) + stub * u;
        _v.copy(st.axis).multiplyScalar(1 - 0.6 * u).add(_s.set(0, -0.6 * u, 0)).normalize();
        s.m.quaternion.setFromUnitVectors(_up, _v);
        s.m.scale.set(s.r0 * (0.5 + 0.4 * u), ln, s.r0 * (0.5 + 0.4 * u));
      }
    }
  }

  // ---- His face ------------------------------------------------------------------

  /** Take the face of body 0 one time: after the mind's request, the injury has the last word. */
  _wrapFace() {
    const st = this.studio;
    const rig = st.faceRigByBodyId?.get?.(0) || st.faceRigs?.[0];
    if (!rig || rig === this._rig || !rig.controller) return;
    this._rig = rig;
    const orig = rig.applyMindOutput.bind(rig);
    rig.applyMindOutput = (out) => {
      orig(out);
      const f = this._faceNow;
      if (!f) return;
      rig.controller._mindStateOverride = f.state;
      rig.controller._mindBias = f.bias;
    };
  }

  _stepFace() {
    const f = this._face;
    if (!f) {
      this._faceNow = null;
      return;
    }
    this._wrapFace();
    const age = this.t - f.t0;
    // face_logic.js BUDDY_STATE: 3 flinch (a hard wince), 6 limp (slack, heavy lids, the tongue)
    if (f.kind === "wince") {
      if (age > 0.5) {
        this._face = null;
        this._faceNow = null;
        return;
      }
      this._faceNow = { state: 3, bias: { browFurrow: 0.8, mouthCurve: -0.6 } };
    } else if (f.kind === "ko" && age > 0.4) {
      this._faceNow = { state: 6, bias: { upperLid: 0.95, mouthCurve: -0.7, browFurrow: -0.4 } };
    } else {
      this._faceNow = { state: 3, bias: { browFurrow: 1, mouthCurve: -1, shiverAmp: f.kind === "pain" ? 0.9 : 0.4 } };
    }
  }

  // ---- The card ------------------------------------------------------------------

  _card(wait) {
    this._waiting = wait;
    if (typeof document === "undefined") return;
    document.querySelector(".rg-card")?.classList.toggle("rg-wait", wait);
  }

  // ---- Reset -----------------------------------------------------------------------

  /** A new run, a new stage, the seat again: he is whole. */
  clear() {
    for (const g of this.globs) g.live = false;
    this.globMesh.count = 0;
    for (const m of this.smears) m.visible = false;
    this.pool.visible = false;
    this.drips = [];
    for (const s of this.strands) {
      s.on = false;
      s.side = 0;
      s.m.visible = false;
      if (s.m.parent !== this.group) this.group.add(s.m);
    }
    for (const l of this.limbs) {
      if (l.holder) this.view.group.remove(l.holder);
      else {
        this.group.remove(l.mesh);
        if (l.cap) this.group.remove(l.cap);
      }
      l.mesh.geometry.dispose();
    }
    for (const s of this.stumps) this.group.remove(s.mesh);
    const v = this.view;
    if (this.limbs.length && v.knees && v.gearLv) for (const k of v.knees) k.visible = v.gearLv.kneepads > 0;
    this.limbs = [];
    this.stumps = [];
    this._pendingTears.clear();
    this.where.clear();
    this.nearAt.fill(-1);
    this.gave = [];
    this.nearHit = 0;
    this.hurtT = -1;
    this.kind = "";
    this.flash = 0;
    this.beats = 0;
    this._holdAt = -1;
    this._holdTear = null;
    this.heldAt = -1;
    this.findK = 0;
    this._slowS = 0;
    this._endT = -1;
    this._kept = null; // the marks are gone: a replay that stops now puts nothing back
    this.look.post?.spot(0.5, 0.5, 0.06, 0);
    this.patch.visible = false;
    this.findRing.visible = false;
    if (this.look.boop.U.uHurtRim) this.look.boop.U.uHurtRim.value = 0;
    this._face = null;
    this._faceNow = null;
    if (this.look.boop.U.uHurtFlash) this.look.boop.U.uHurtFlash.value = 0;
    if (this.view.sparkPts) this.view.sparkPts.visible = true;
    if (this.studio.vfx?.dizzyStarMesh) this.studio.vfx.dizzyStarMesh.visible = true;
    if (this._dirty) {
      const at = this._attrs();
      if (at) {
        at.coarse.array.fill(0);
        at.coarse.needsUpdate = true;
        if (at.fine) {
          at.fine.array.fill(0);
          at.fine.needsUpdate = true;
        }
      }
      this._dirty = false;
    }
    this._card(false);
  }

  /** For the picture job and the tests. */
  stats() {
    return {
      kind: this.kind,
      gave: this.gave.slice(),
      near: this.nearHit,
      since: this.hurtT >= 0 ? this.t - this.hurtT : -1,
      beats: this.beats,
      globs: this.globMesh.count,
      smears: this.smears.filter((m) => m.visible).length,
      pool: this.pool.visible ? this.pool.scale.x : 0,
      limbs: this.limbs.map((l) => ({
        part: l.part,
        sim: Boolean(l.sim),
        rest: l.rest,
        at: l.sim ? [l.at[0], l.at[1]] : [l.mesh.position.x, l.mesh.position.y],
      })),
      simLimbs: this.limbs.filter((l) => l.sim).length,
      stumps: this.stumps.length,
      strands: this.strands.filter((s) => s.on).length,
      face: this._faceNow ? this._faceNow.state : null,
      waiting: Boolean(this._waiting),
      rest: this.restS,
      find: this.findK,
      ring: this.findRing.visible ? this.findRing.children[1].material.opacity : 0,
      heldAt: this.heldAt,
      free: Number.isFinite(this._freeT) ? this.t - this._freeT : -1,
    };
  }
}
