/**
 * The wrecking courses on the page (server/wreck.py): the blocks, the ropes, the fall arcs and the
 * puffs of each break.
 *
 * - The blocks come in the snapshot's extension EXT_WRECK (0x0110). This file reads it itself from
 *   ``snap.extensions`` and moves each block between the last two snapshots by its id.
 * - Each material is one InstancedMesh with its own small painted texture (the craft look): glass,
 *   brick, wood, crate, barrel, stone, steel. Debris is the same material, smaller.
 * - The fall arcs (the plan before the shot): a tall structure shows a faint dotted quarter circle
 *   from its top to the ground in front of it. That is where its top lands if it topples. A
 *   structure that the arc reaches is in its chain. No text, no numbers.
 * - Events: a break gives a short puff of its material, a barrel a puff of paint. The sound is one
 *   short sound for a group (client/src/range_sound.js wreck), never one for each block.
 *
 * No camera motion. Nothing is written over the play space.
 */

import * as THREE from "../vendor/three/three.module.min.js";

export const EXT_WRECK = 0x0111;
// (the order of server/wreck_pieces.py MATERIALS: rock and water are the world's, server/range_smash.py)
export const MATS = ["glass", "brick", "wood", "crate", "barrel", "stone", "steel", "rock", "water"];
const DEPTH = 0.7;
const CAP = 900;
const FL_AWAKE = 1;
const FL_DEBRIS = 2;
const FL_HIT = 8;
const FL_BACK = 16; // a fixed part behind the lane (a crane's post): Boop passes it
export const FL_WORLD = 32; // a block of the world along his track (server/range_smash.py)
export const FL_DEEP = 64; // a house's shell: as deep as the house
// A house's shell spans the house's depth (client/src/smash_view.js draws its back wall there)
export const HOUSE_Z0 = -6;
export const HOUSE_Z1 = 1;
const EV_BREAK = 1;
const EV_BURST = 2;
const EV_SNAP = 3;
const EV_FELL = 4;
const PUFF_MAX = 160;
// The structures that show a fall arc: tall ones that can topple
const ARC_KINDS = new Set(["tower", "pillar", "stilts", "scaffold", "wall", "fence", "shelf"]);

export const COLORS = Object.freeze({
  glass: 0x9cd6ec,
  brick: 0xb55841,
  wood: 0xa8743f,
  crate: 0xd9b27a,
  barrel: 0xd9483b,
  stone: 0x9a968c,
  steel: 0x4a5563,
  rock: 0xc2603a,
  water: 0x3d9be0,
});
const PUFF_COLORS = Object.freeze({
  glass: [0.85, 0.96, 1.0],
  brick: [0.78, 0.45, 0.33],
  wood: [0.85, 0.66, 0.42],
  crate: [0.9, 0.78, 0.55],
  barrel: [1.0, 0.45, 0.3],
  stone: [0.7, 0.68, 0.64],
  steel: [0.6, 0.65, 0.7],
  rock: [0.85, 0.5, 0.35],
  water: [0.55, 0.82, 1.0],
});
const PAINT = [
  [1.0, 0.36, 0.3],
  [1.0, 0.8, 0.25],
  [0.35, 0.75, 1.0],
  [0.55, 0.9, 0.45],
];

function canvas(w, h) {
  if (typeof OffscreenCanvas !== "undefined") return new OffscreenCanvas(w, h);
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

/** A small painted face for each material (the craft look: flat paint and ink lines). */
export function paintTexture(mat) {
  const c = canvas(64, 64);
  const g = c.getContext("2d");
  const hex = `#${COLORS[mat].toString(16).padStart(6, "0")}`;
  g.fillStyle = hex;
  g.fillRect(0, 0, 64, 64);
  g.strokeStyle = "rgba(40,24,14,0.55)";
  g.lineWidth = 3;
  if (mat === "brick") {
    g.fillStyle = "rgba(255,240,220,0.18)";
    g.fillRect(4, 4, 56, 10);
    g.strokeStyle = "rgba(232,220,200,0.9)";
    g.strokeRect(1.5, 1.5, 61, 61);
  } else if (mat === "wood") {
    g.strokeStyle = "rgba(90,52,24,0.45)";
    g.lineWidth = 2;
    for (let k = 0; k < 4; k++) {
      g.beginPath();
      g.moveTo(0, 10 + 14 * k);
      g.bezierCurveTo(20, 6 + 14 * k, 40, 16 + 14 * k, 64, 10 + 14 * k);
      g.stroke();
    }
    g.strokeStyle = "rgba(60,34,16,0.6)";
    g.lineWidth = 3;
    g.strokeRect(1.5, 1.5, 61, 61);
  } else if (mat === "crate") {
    g.strokeRect(3, 3, 58, 58);
    g.beginPath();
    g.moveTo(6, 6);
    g.lineTo(58, 58);
    g.stroke();
    g.lineWidth = 1.5;
    g.beginPath();
    g.moveTo(3, 22);
    g.lineTo(61, 22);
    g.moveTo(3, 42);
    g.lineTo(61, 42);
    g.stroke();
  } else if (mat === "barrel") {
    g.fillStyle = "rgba(255,255,255,0.22)";
    g.fillRect(8, 0, 10, 64);
    g.fillStyle = "#3b2f2a";
    g.fillRect(0, 10, 64, 6);
    g.fillRect(0, 48, 64, 6);
    g.fillStyle = "#ffd84a";
    g.beginPath();
    g.arc(40, 32, 8, 0, Math.PI * 2);
    g.fill();
  } else if (mat === "stone") {
    g.fillStyle = "rgba(255,255,255,0.12)";
    g.fillRect(6, 6, 52, 12);
    g.strokeStyle = "rgba(50,48,44,0.5)";
    g.strokeRect(2, 2, 60, 60);
    g.lineWidth = 1.5;
    g.beginPath();
    g.moveTo(14, 40);
    g.lineTo(26, 34);
    g.lineTo(30, 46);
    g.stroke();
  } else if (mat === "steel") {
    g.strokeStyle = "rgba(200,210,220,0.5)";
    g.lineWidth = 2;
    g.strokeRect(2, 2, 60, 60);
    g.fillStyle = "rgba(220,230,240,0.6)";
    for (const [x, y] of [[8, 8], [56, 8], [8, 56], [56, 56]]) {
      g.beginPath();
      g.arc(x, y, 2.5, 0, Math.PI * 2);
      g.fill();
    }
  } else if (mat === "rock") {
    g.strokeStyle = "rgba(90,34,18,0.55)";
    g.lineWidth = 2;
    for (let k = 0; k < 4; k++) {
      g.beginPath();
      g.moveTo(0, 12 + 14 * k);
      g.lineTo(64, 9 + 14 * k + (k % 2) * 5);
      g.stroke();
    }
    g.strokeStyle = "rgba(70,26,12,0.6)";
    g.lineWidth = 3;
    g.strokeRect(1.5, 1.5, 61, 61);
  } else if (mat === "water") {
    g.fillStyle = "rgba(255,255,255,0.35)";
    for (let k = 0; k < 3; k++) {
      g.beginPath();
      g.ellipse(18 + 14 * k, 18 + 12 * (k % 2), 9, 3, 0, 0, Math.PI * 2);
      g.fill();
    }
    g.strokeStyle = "rgba(220,244,255,0.9)";
    g.lineWidth = 3;
    g.strokeRect(1.5, 1.5, 61, 61);
  } else if (mat === "glass") {
    g.fillStyle = "rgba(255,255,255,0.55)";
    g.beginPath();
    g.moveTo(8, 50);
    g.lineTo(22, 50);
    g.lineTo(44, 10);
    g.lineTo(30, 10);
    g.closePath();
    g.fill();
    g.strokeStyle = "rgba(240,252,255,0.95)";
    g.lineWidth = 3;
    g.strokeRect(1.5, 1.5, 61, 61);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Decode the payload of EXT_WRECK (server/wreck.py pack_ext). */
export function decodeWreck(payload) {
  if (!payload || payload.byteLength < 8) return null;
  const dv = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const n = dv.getUint16(0, true);
  const nr = dv.getUint16(2, true);
  const ne = dv.getUint16(4, true);
  const epoch = dv.getUint16(6, true);
  let off = 8;
  if (payload.byteLength < off + 24 * n + 16 * nr + 16 * ne) return null;
  const blocks = new Map();
  for (let k = 0; k < n; k++, off += 24) {
    blocks.set(dv.getUint16(off, true), {
      mat: dv.getUint8(off + 2),
      fl: dv.getUint8(off + 3),
      x: dv.getFloat32(off + 4, true),
      y: dv.getFloat32(off + 8, true),
      a: dv.getFloat32(off + 12, true),
      hx: dv.getFloat32(off + 16, true),
      hy: dv.getFloat32(off + 20, true),
    });
  }
  const ropes = [];
  for (let k = 0; k < nr; k++, off += 16) {
    ropes.push([dv.getFloat32(off, true), dv.getFloat32(off + 4, true), dv.getFloat32(off + 8, true), dv.getFloat32(off + 12, true)]);
  }
  const events = [];
  for (let k = 0; k < ne; k++, off += 16) {
    events.push({
      k: dv.getUint8(off),
      mat: MATS[dv.getUint8(off + 1)] || "brick",
      link: dv.getUint8(off + 2),
      x: dv.getFloat32(off + 4, true),
      y: dv.getFloat32(off + 8, true),
      m: dv.getFloat32(off + 12, true),
    });
  }
  return { epoch, blocks, ropes, events };
}

/** The decoded wreck of a snapshot, once (it is kept on the snapshot). */
/** The solver's origin in the world (his track's moving origin, EXT_RANGE_FAR): the blocks are in the solver's frame. */
function originOf(snap) {
  const f = snap?.far;
  return f ? [Number(f.x0) || 0, Number(f.y0) || 0] : [0, 0];
}

function wreckOf(snap) {
  if (!snap) return null;
  if (snap._wreck !== undefined) return snap._wreck;
  let out = null;
  const exts = snap.extensions || [];
  for (let i = 0; i < exts.length; i++) {
    if (exts[i].id === EXT_WRECK) {
      out = decodeWreck(exts[i].payload);
      break;
    }
  }
  snap._wreck = out;
  return out;
}

/**
 * The wreck of a snapshot for the replay (client/src/range_replay.js): a copy of its blocks and
 * ropes with no events (a replay frame shows the blocks, it does not break them again). One copy
 * for each snapshot. Null when the snapshot has no wreck.
 */
export function wreckRecord(snap) {
  if (!snap) return null;
  if (snap._wreckRec !== undefined) return snap._wreckRec;
  let rec = null;
  for (const e of snap.extensions || []) {
    if (e.id !== EXT_WRECK || !e.payload || e.payload.byteLength < 8) continue;
    const copy = new Uint8Array(e.payload);
    copy[4] = 0; // no events
    copy[5] = 0;
    rec = { extensions: [{ id: EXT_WRECK, payload: copy }], server_time: 0, far: snap.far ? { x0: snap.far.x0, y0: snap.far.y0 } : null };
    break;
  }
  snap._wreckRec = rec;
  return rec;
}

/**
 * The depth (across the lane) and the place across it of a drawn block: a house's shell spans the
 * house, a block of the world is as chunky as it is large, debris is thinner. The page draws the
 * world's structures whole with the same numbers (client/src/smash_view.js).
 */
export function blockDepth(fl, mat, id, hx, hy) {
  const debris = (fl & FL_DEBRIS) !== 0;
  if (fl & FL_BACK) return [0.2, -0.5 * DEPTH - 0.25];
  if (debris) return [DEPTH * (0.35 + 0.3 * (((id * 2654435761) >>> 0) / 4294967296)), ((((id * 40503) >>> 0) % 100) / 100 - 0.5) * DEPTH * 0.5];
  if (fl & FL_DEEP) return [HOUSE_Z1 - HOUSE_Z0, 0.5 * (HOUSE_Z0 + HOUSE_Z1)];
  if (fl & FL_WORLD) return [Math.min(3.2, Math.max(0.8, 2.2 * Math.max(hx, hy))), 0];
  return [mat === "glass" ? 0.08 : DEPTH, 0];
}

/** A block's tone: a small change for each block of a yard; the world's blocks keep one tone. */
export function blockTone(fl, id) {
  if (fl & (FL_WORLD | FL_DEEP)) return 1 - ((fl & FL_HIT) !== 0 && !(fl & FL_DEBRIS) ? 0.1 : 0);
  const r = (((id * 2246822519) >>> 0) % 1000) / 1000;
  return 0.9 + 0.16 * r - ((fl & FL_HIT) !== 0 && !(fl & FL_DEBRIS) ? 0.12 : 0);
}

/** The material of one kind of block (the yards' blocks and the world's whole structures share it). */
export function blockMaterial(mat) {
  const glass = mat === "glass";
  const water = mat === "water";
  return new THREE.MeshStandardMaterial({
    color: 0xffffff,
    map: paintTexture(mat),
    roughness: glass || water ? 0.1 : mat === "steel" ? 0.5 : 0.85,
    metalness: glass ? 0.1 : mat === "steel" ? 0.4 : 0.0,
    transparent: glass || water,
    opacity: glass ? 0.62 : water ? 0.8 : 1,
    depthWrite: !glass,
  });
}

function lerpAngle(a0, a1, t) {
  let d = a1 - a0;
  while (d > Math.PI) d -= 2 * Math.PI;
  while (d < -Math.PI) d += 2 * Math.PI;
  return a0 + d * t;
}

export class WreckView {
  /**
   * @param {THREE.Group} parent  the Range's group
   * @param {THREE.Texture|null} glow  the soft dot of the Range's sparks
   */
  constructor(parent, glow = null) {
    this.group = new THREE.Group();
    this.group.name = "wreck";
    parent.add(this.group);
    const geo = new THREE.BoxGeometry(1, 1, 1);
    this.meshes = {};
    for (const mat of MATS) {
      const glass = mat === "glass";
      const m = blockMaterial(mat);
      const im = new THREE.InstancedMesh(geo, m, CAP);
      im.count = 0;
      im.castShadow = !glass;
      im.receiveShadow = true;
      im.frustumCulled = false;
      im.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      im.renderOrder = glass ? 3 : 0;
      im.setColorAt(0, new THREE.Color(1, 1, 1)); // the per-block tone: made now, so the shader has it from the first frame
      this.group.add(im);
      this.meshes[mat] = im;
    }
    // Ropes: line pairs
    const rg = new THREE.BufferGeometry();
    rg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(64 * 6), 3));
    this.ropes = new THREE.LineSegments(rg, new THREE.LineBasicMaterial({ color: 0x3b3027 }));
    this.ropes.frustumCulled = false;
    this.group.add(this.ropes);
    // Fall arcs: dotted quarter circles
    this.arcs = new THREE.Group();
    this.group.add(this.arcs);
    // The arcs' dots: small flat discs that face the side view (Points were too faint to read)
    this._arcDot = new THREE.CircleGeometry(0.055, 12);
    this._arcMat = new THREE.MeshBasicMaterial({ color: 0xfff6e0, transparent: true, opacity: 0.85, depthWrite: false });
    this._arcBarMat = new THREE.MeshBasicMaterial({ color: 0xfff6e0, transparent: true, opacity: 0.8, depthWrite: false });
    this._arcKey = "";
    // Puffs: one Points pool
    const pp = new Float32Array(PUFF_MAX * 3);
    const pc = new Float32Array(PUFF_MAX * 3);
    const pgeo = new THREE.BufferGeometry();
    pgeo.setAttribute("position", new THREE.BufferAttribute(pp, 3));
    pgeo.setAttribute("color", new THREE.BufferAttribute(pc, 3));
    this.puffPts = new THREE.Points(
      pgeo,
      new THREE.PointsMaterial({ size: 0.14, vertexColors: true, transparent: true, depthWrite: false, map: glow || null, blending: THREE.AdditiveBlending })
    );
    this.puffPts.frustumCulled = false;
    this.puffPts.renderOrder = 6;
    this.group.add(this.puffPts);
    this.puffs = Array.from({ length: PUFF_MAX }, () => ({ p: [0, -99, 0], v: [0, 0, 0], t: 0, life: 0, c: [1, 1, 1] }));
    this._puffNext = 0;
    this._m4 = new THREE.Matrix4();
    this._q = new THREE.Quaternion();
    this._e = new THREE.Euler();
    this._v = new THREE.Vector3();
    this._s = new THREE.Vector3();
    this._col = new THREE.Color();
    this._seen = new WeakSet();
    this.sound = null;
    this.live = 0;
    this.epoch = -1;
    this.scene = null;
    this.planning = true;
  }

  /** The scene's ``range.wreck`` (server/wreck.py scene): the structures for the fall arcs. */
  setScene(w) {
    this.scene = w && w.on ? w : null;
    const key = this.scene ? `${this.scene.epoch}|${this.scene.structs.map((s) => `${s.name}:${s.x0}`).join(",")}` : "";
    if (key === this._arcKey) return;
    this._arcKey = key;
    for (const c of [...this.arcs.children]) {
      this.arcs.remove(c);
      if (c.geometry !== this._arcDot) c.geometry?.dispose?.();
      c.dispose?.();
    }
    if (!this.scene) return;
    const fy = Number(this.scene.floor_y) || 0;
    for (const s of this.scene.structs) {
      if (!ARC_KINDS.has(s.kind)) continue;
      const h = Number(s.y1) - fy;
      const w = Number(s.x1) - Number(s.x0);
      if (h < 1.2 || h < 1.3 * w) continue;
      // The top's path if it topples forward about its front foot: a quarter circle of radius h,
      // one dot each 0.22 m of its length
      const steps = Math.max(8, Math.round((h * Math.PI) / 2 / 0.22));
      const dots = new THREE.InstancedMesh(this._arcDot, this._arcMat, steps);
      const m4 = new THREE.Matrix4();
      for (let k = 1; k <= steps; k++) {
        const t = (k / steps) * (Math.PI / 2);
        m4.makeTranslation(Number(s.x1) + h * Math.sin(t), fy + h * Math.cos(t) + 0.04, DEPTH * 0.5 + 0.06);
        dots.setMatrixAt(k - 1, m4);
      }
      dots.frustumCulled = false;
      dots.renderOrder = 5;
      this.arcs.add(dots);
      // The landing mark: a short bar on the ground where the top lands
      const bar = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.05, DEPTH + 0.1), this._arcBarMat);
      bar.position.set(Number(s.x1) + h, fy + 0.025, 0);
      bar.renderOrder = 5;
      this.arcs.add(bar);
    }
  }

  clear() {
    for (const mat of MATS) this.meshes[mat].count = 0;
    this.ropes.geometry.setDrawRange(0, 0);
    for (const p of this.puffs) p.life = 0;
    this.live = 0;
  }

  /** Hide the arcs while he flies: they are the plan, not the show. */
  setPlanning(on) {
    this.planning = Boolean(on);
  }

  /**
   * @param {number} dt  seconds
   * @param {any} prevSnap  state.prevSnap
   * @param {any} currSnap  state.currSnap
   * @param {number} nowMs  performance.now()
   */
  update(dt, prevSnap, currSnap, nowMs) {
    const cw = wreckOf(currSnap);
    this.group.visible = Boolean(cw);
    this._stepPuffs(dt);
    this.arcs.visible = Boolean(cw) && this.planning;
    if (!cw) {
      this.live = 0;
      return;
    }
    // Events: each snapshot once (two may come between frames), at their true places
    for (const sn of [prevSnap, currSnap]) {
      if (!sn || this._seen.has(sn)) continue;
      this._seen.add(sn);
      const w = wreckOf(sn);
      if (w && w.events.length) this._events(w.events, originOf(sn));
    }
    const [cx0, cy0] = originOf(currSnap);
    const [px0, py0] = originOf(prevSnap);
    const pw = wreckOf(prevSnap);
    let alpha = 1;
    if (pw && pw.epoch === cw.epoch && prevSnap && currSnap && currSnap.server_time > prevSnap.server_time) {
      const spanMs = Math.max(4, (currSnap.server_time - prevSnap.server_time) * 1000);
      alpha = Math.min(1, Math.max(0.05, (nowMs - (currSnap.recvMs || nowMs)) / spanMs));
    }
    const counts = {};
    for (const mat of MATS) counts[mat] = 0;
    const m4 = this._m4;
    let live = 0;
    for (const [id, b1] of cw.blocks) {
      const mat = MATS[b1.mat] || "brick";
      const im = this.meshes[mat];
      const k = counts[mat];
      if (k >= CAP) continue;
      let x = b1.x + cx0;
      let y = b1.y + cy0;
      let a = b1.a;
      const b0 = alpha < 0.999 && pw ? pw.blocks.get(id) : null;
      if (b0) {
        x = b0.x + px0 + (x - b0.x - px0) * alpha;
        y = b0.y + py0 + (y - b0.y - py0) * alpha;
        a = lerpAngle(b0.a, b1.a, alpha);
      }
      const [dz, zOff] = blockDepth(b1.fl, mat, id, b1.hx, b1.hy);
      this._q.setFromEuler(this._e.set(0, 0, a));
      this._v.set(x, y, zOff);
      this._s.set(2 * b1.hx, 2 * b1.hy, dz);
      m4.compose(this._v, this._q, this._s);
      im.setMatrixAt(k, m4);
      // A small change of tone for each block (and a darker tone for a hit one)
      const lum = blockTone(b1.fl, id);
      this._col.setRGB(lum, lum, lum);
      im.setColorAt(k, this._col);
      counts[mat] = k + 1;
      live += 1;
    }
    for (const mat of MATS) {
      const im = this.meshes[mat];
      im.count = counts[mat];
      im.instanceMatrix.needsUpdate = true;
      if (im.instanceColor) im.instanceColor.needsUpdate = true;
    }
    this.live = live;
    // Ropes
    const rp = this.ropes.geometry.attributes.position.array;
    const nr = Math.min(64, cw.ropes.length);
    for (let k = 0; k < nr; k++) {
      const r = cw.ropes[k];
      rp.set([r[0] + cx0, r[1] + cy0, 0, r[2] + cx0, r[3] + cy0, 0], 6 * k);
    }
    this.ropes.geometry.setDrawRange(0, 2 * nr);
    this.ropes.geometry.attributes.position.needsUpdate = true;
    this.epoch = cw.epoch;
  }

  _events(evs, [ox, oy] = [0, 0]) {
    // One sound for the group: the strongest event of this snapshot
    let best = null;
    for (const e of evs) {
      const ex = e.x + ox;
      const ey = e.y + oy;
      if (e.k === EV_BREAK) this._puff(ex, ey, PUFF_COLORS[e.mat] || [1, 1, 1], 6 + Math.min(6, Math.round(e.m)), 2.2);
      else if (e.k === EV_BURST && e.mat === "water") {
        for (let j = 0; j < 3; j++) this._puff(ex, ey, PUFF_COLORS.water, 10, 5.5); // a splash
      } else if (e.k === EV_BURST) {
        for (let j = 0; j < 4; j++) this._puff(ex, ey, PAINT[j], 7, 4.5);
      } else if (e.k === EV_SNAP) this._puff(ex, ey, [0.7, 0.6, 0.45], 4, 1.2);
      else if (e.k === EV_FELL) this._puff(ex, ey, PUFF_COLORS[e.mat] || [1, 1, 1], 3, 0.8);
      const rank = e.k === EV_BURST ? 3 : e.k === EV_BREAK ? 2 : e.k === EV_FELL ? 1 : 0;
      if (rank >= 2) this.lastBreak = [ex, ey]; // the place of the run's last break (the rest view holds it)
      if (!best || rank > best.rank || (rank === best.rank && e.m > best.e.m)) best = { rank, e };
    }
    if (best && this.sound?.wreck) {
      const e = best.e;
      const kind = e.k === EV_BURST ? "burst" : e.k === EV_BREAK ? "break" : "fall";
      this.sound.wreck(kind, e.mat, Math.min(1, 0.4 + 0.1 * e.m + 0.1 * e.link));
    }
  }

  _puff(x, y, c, n, speed) {
    for (let k = 0; k < n; k++) {
      const s = this.puffs[this._puffNext];
      this._puffNext = (this._puffNext + 1) % PUFF_MAX;
      const a = Math.random() * Math.PI * 2;
      const sp = speed * (0.3 + 0.7 * Math.random());
      s.p = [x + (Math.random() - 0.5) * 0.2, y + (Math.random() - 0.5) * 0.2, (Math.random() - 0.5) * DEPTH];
      s.v = [Math.cos(a) * sp, Math.abs(Math.sin(a)) * sp * 0.8 + 0.6, (Math.random() - 0.5) * 0.8];
      s.t = 0;
      s.life = 0.45 + 0.35 * Math.random();
      s.c = c;
    }
  }

  _stepPuffs(dt) {
    const P = this.puffPts.geometry.attributes.position.array;
    const C = this.puffPts.geometry.attributes.color.array;
    for (let i = 0; i < PUFF_MAX; i++) {
      const s = this.puffs[i];
      if (s.life > 0 && s.t < s.life) {
        s.t += dt;
        s.v[1] -= 5 * dt;
        s.v[0] *= 1 - 2.5 * dt;
        s.p[0] += s.v[0] * dt;
        s.p[1] += s.v[1] * dt;
        s.p[2] += s.v[2] * dt;
        const f = Math.max(0, 1 - s.t / s.life);
        P[3 * i] = s.p[0];
        P[3 * i + 1] = s.p[1];
        P[3 * i + 2] = s.p[2];
        C[3 * i] = s.c[0] * f;
        C[3 * i + 1] = s.c[1] * f;
        C[3 * i + 2] = s.c[2] * f;
      } else {
        P[3 * i + 1] = -999;
        C[3 * i] = C[3 * i + 1] = C[3 * i + 2] = 0;
      }
    }
    this.puffPts.geometry.attributes.position.needsUpdate = true;
    this.puffPts.geometry.attributes.color.needsUpdate = true;
  }
}
