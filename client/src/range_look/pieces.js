/**
 * The real pieces of a broken barrier and the cracks of a near miss, in the Range's look (2026-12-08).
 *
 * client/src/range_slabs.js draws each piece that the sim throws (server/range_hit.py) and the mark
 * of a hit that did not break a barrier. It owns where they are. This module gives them their
 * shape and material:
 *
 * - cardboard: two leaves of corrugated board on their crease, each with a torn edge and the
 *   board's flutes on each cut face;
 * - glass: a pane with broken corners or a pointed shard, clear, with a bright edge and one glint;
 * - timber: a plank with pale splinters at both broken ends;
 * - brick: a block of real bricks in their mortar, or one brick with mortar on its bed face.
 *
 * A crack must read in the frame of the start, where a barrier is a strip of 30 px: a fissure of
 * ink with a pale chipped edge along the strip, and pieces that the hit pushed out of the far side
 * (they change the outline). Glass gets white frost and rays.
 *
 * A piece keeps the sim's size and place. No piece here has a part in the physics.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { LOOK_U, glass, mesh, roundedBox, solid } from "./materials.js";
import { MARKS, MATERIALS } from "./palette.js";

const FLAG_SHARD = 1;
const DEPTH = 1.0; // m: a barrier's depth across the lane (range_view.js)

/**
 * ``joint``: the mortar joint between two bricks (m). A crack shows from ``crackFrom`` of the
 * barrier's need and is full at ``crackFull``; its fissure is ``lineM`` thick and from ``minM`` to
 * ``maxM`` long. ``halfW``: half of a barrier's thickness (m).
 */
export const PIECES = Object.freeze({ joint: 0.024, crackFrom: 0.45, crackFull: 0.95, lineM: 0.05, minM: 0.9, maxM: 2.6, halfW: 0.12 });

/** How bad a near miss is: 0 at ``crackFrom`` of the need, 1 at ``crackFull``. */
export function crackSeverity(share) {
  return Math.max(0, Math.min(1, ((Number(share) || 0) - PIECES.crackFrom) / (PIECES.crackFull - PIECES.crackFrom)));
}

function rnd(i) {
  const h = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return h - Math.floor(h);
}

/**
 * The fissure of a near miss on a barrier of ``mat`` and length ``len`` (m), hit at ``hitT`` (m
 * from its middle). Returns {x0, x1, cx, pts}: ``pts`` are [along, across] in m, in the barrier's
 * frame. The fissure stays on the barrier: near an end it grows to the other side.
 */
export function crackPath(mat, sev, len, hitT) {
  const P = PIECES;
  const L = Math.max(0.5, Number(len) || 2);
  const lo = -0.5 * L + 0.04;
  const hi = 0.5 * L - 0.04;
  const full = Math.min(hi - lo, P.minM + (P.maxM - P.minM) * Math.max(0, Math.min(1, sev)));
  const cx = Math.max(lo, Math.min(hi, Number(hitT) || 0));
  let x0 = Math.max(lo, cx - 0.5 * full);
  const x1 = Math.min(hi, x0 + full);
  x0 = Math.max(lo, x1 - full);
  const w = P.halfW;
  const pts = [];
  if (mat === "cardboard") {
    // One fold: a V over the strip, with its point at the hit
    pts.push([x0, -0.8 * w], [cx - 0.05, 0.75 * w], [cx + 0.05, 0.75 * w], [x1, -0.65 * w]);
  } else if (mat === "wood") {
    // A split along the grain, with small steps
    const n = Math.max(3, Math.round((x1 - x0) / 0.35));
    for (let i = 0; i <= n; i++) pts.push([x0 + ((x1 - x0) * i) / n, (i % 2 ? 0.32 : -0.28) * w * (0.6 + 0.8 * rnd(i))]);
  } else {
    // Brick (and each other solid): steps along the joints
    const n = Math.max(3, Math.round((x1 - x0) / 0.3));
    let y = -0.72 * w;
    pts.push([x0, y]);
    for (let i = 1; i <= n; i++) {
      const x = x0 + ((x1 - x0) * i) / n;
      pts.push([x, y]);
      if (i < n) {
        y = (i % 2 ? 0.1 + 0.62 * rnd(i) : -0.1 - 0.62 * rnd(i + 7)) * w;
        pts.push([x, y]);
      }
    }
  }
  return { x0, x1, cx, pts };
}

/** The warm-up's set: each material, and one piece of each shape [material, flags, half sizes]. */
export const WARM_MATS = Object.freeze(["cardboard", "glass", "wood", "brick"]);
export const WARM_PIECES = Object.freeze([
  ["cardboard", 2, [0.02, 0.5, 0.5]],
  ["glass", 0, [0.02, 0.5, 0.5]],
  ["glass", FLAG_SHARD, [0.02, 0.2, 0.2]],
  ["wood", 0, [0.05, 0.9, 0.2]],
  ["brick", 0, [0.12, 0.4, 0.5]],
  ["brick", FLAG_SHARD, [0.06, 0.1, 0.1]],
]);

/** The parts of one piece, for the tests: {kind, bricks}. */
export function pieceKind(mat, flags, half) {
  const shard = (Number(flags) & FLAG_SHARD) !== 0;
  if (mat === "cardboard") return { kind: "leaf", bricks: 0 };
  if (mat === "glass") return { kind: shard ? "shard" : "pane", bricks: 0 };
  if (mat === "wood") return { kind: "plank", bricks: 0 };
  if (shard) return { kind: "brick", bricks: 1 };
  const rows = 2 * (Number(half?.[1]) || 0.3) >= 0.45 ? 3 : 2;
  return { kind: "course", bricks: rows * 2 + Math.floor(rows / 2) };
}

/** A flat shape in (z, y), one unit thick along x, from -0.5 to 0.5. */
function slabOf(points) {
  const shape = new THREE.Shape(points.map(([z, y]) => new THREE.Vector2(z, y)));
  const g = new THREE.ExtrudeGeometry(shape, { depth: 1, bevelEnabled: false, steps: 1 });
  const side = g.groups.find((gr) => gr.materialIndex === 1) || { start: g.attributes.position.count, count: 0 };
  // The shape's plane becomes the piece's (z, y) plane, and the extrusion its thickness
  g.rotateY(Math.PI / 2).translate(-0.5, 0, 0);
  const p = g.attributes.position;
  const card = new Float32Array(2 * p.count);
  for (let i = 0; i < p.count; i++) {
    card[2 * i] = i >= side.start && i < side.start + side.count ? 1 : 0;
    card[2 * i + 1] = p.getX(i) > 0 ? 1 : -1;
  }
  g.setAttribute("aCard", new THREE.BufferAttribute(card, 2));
  g.clearGroups();
  g.computeVertexNormals();
  return g;
}

export class LookPieces {
  /** ``rigs``: the look's rigs (its cardboard material has the board's section). */
  constructor(rigs) {
    this.rigs = rigs;
    this._g = new Map();
    this._m = null;
    this._warmSet = null;
    this._warmN = 0;
  }

  _mats() {
    if (this._m) return this._m;
    const B = MATERIALS.brick;
    const tone = (k) => ({ shade: new THREE.Color(B.shade).multiplyScalar(k).getHex(), base: new THREE.Color(B.base).multiplyScalar(k).getHex(), lit: new THREE.Color(B.lit).multiplyScalar(k).getHex(), rough: B.rough, metal: 0 });
    const basic = (hex, opacity) => new THREE.MeshBasicMaterial({ color: hex, transparent: opacity < 1, opacity, depthWrite: opacity >= 1 });
    const pane = glass({ opacity: 0.5 });
    pane.side = THREE.DoubleSide;
    this._m = {
      card: this.rigs._debrisCard(),
      crease: solid("cardboard", { space: "object", picture: "plain", key: "crease", bump: 0, tones: { shade: 0x4a3218, base: 0x6f4d26, lit: 0x8a6238 } }),
      pane,
      edge: basic(MATERIALS.glass.lit, 0.92),
      glint: basic(0xffffff, 0.34),
      wood: solid("wood", { space: "object", key: "piece" }),
      fresh: solid("wood", { space: "object", picture: "plain", key: "fresh", tones: { shade: 0x9c7446, base: 0xd9b382, lit: 0xf5e0b4 } }),
      bricks: [1, 0.86, 1.12].map((k, i) => solid("brick", { space: "object", picture: "plain", key: `piece${i}`, tones: tone(k) })),
      mortar: solid("concrete", { space: "object", picture: "plain", key: "mortar", tones: { shade: 0x8f8778, base: 0xcbc2b0, lit: 0xf0e9da } }),
      ink: basic(MARKS.ink, 1),
      frost: basic(0xffffff, 0.3),
      ray: basic(MARKS.chalk, 0.95),
      chip: {
        brick: basic(MATERIALS.brick.lit, 1),
        wood: basic(0xf5e0b4, 1),
        cardboard: basic(MATERIALS.cardboard.lit, 1),
      },
    };
    return this._m;
  }

  // ---- The warm-up ----------------------------------------------------------------

  /**
   * Build the shader programs of the pieces, the cracks, the debris and the done goal's board
   * before the first break.
   * One of each shape stays under ``parent``, hidden and very small. The Range's first frame builds
   * the programs of each mesh in the scene in the background (shader_warm.js), the hidden ones
   * too. The set also shows for three frames, for a GPU with no background build and for a new
   * light. Before 2026-12-08 the first door break built three programs in the flight and held
   * the page for about 120 ms.
   */
  warm(parent) {
    if (!this._warmSet && parent) this._warmSet = this._buildWarm(parent);
    this._warmN = 3;
  }

  /** Each frame: the warm set shows at ``(x, y)`` while it is due. */
  stepWarm(x, y) {
    const g = this._warmSet;
    if (!g) return;
    const on = this._warmN > 0;
    if (!on && !g.visible) return;
    if (on) this._warmN -= 1;
    g.visible = on;
    if (on) g.position.set(Number(x) || 0, Number(y) || 0, 0);
  }

  _buildWarm(parent) {
    const g = new THREE.Group();
    g.name = "look-pieces-warm";
    g.visible = false;
    g.scale.setScalar(1e-3);
    WARM_PIECES.forEach(([mat, flags, half], i) => {
      const root = new THREE.Group();
      const entry = { root, mat, flags, topWing: new THREE.Group(), botWing: new THREE.Group() };
      root.add(entry.topWing, entry.botWing);
      this.dressSlab(entry, { id: i, half, flags });
      g.add(root);
    });
    for (const mat of WARM_MATS) {
      const mark = new THREE.Group();
      this.dressCrack(mark, { mat, len: 2 }, 0.9, 0, -1);
      g.add(mark);
    }
    for (const m of this.rigs.warmBreak(WARM_MATS)) g.add(m);
    parent.add(g);
    return g;
  }

  _geo(key, make) {
    let g = this._g.get(key);
    if (!g) {
      g = make();
      this._g.set(key, g);
    }
    return g;
  }

  /** A mesh of this module: its geometry is shared, so the slab view must not dispose it. */
  _mesh(geo, mat, cast = true) {
    const m = mesh(geo, mat, { cast, receive: cast });
    m.userData.sharedGeo = true;
    m.userData.lookPiece = true;
    return m;
  }

  _box() {
    return this._geo("box", () => new THREE.BoxGeometry(1, 1, 1));
  }

  // ---- The pieces ------------------------------------------------------------------

  /**
   * Dress one piece. ``entry``: the slab view's record {root, mat, flags, topWing, botWing};
   * ``s``: the sim's slab {id, half: [thickness, length, depth] / 2, flags}.
   */
  dressSlab(entry, s) {
    const root = entry?.root;
    if (!root || root.userData.lookDone) return;
    root.userData.lookDone = true;
    const M = this._mats();
    const id = Number(s?.id) || 0;
    const dx = 2 * Math.max(0.015, Number(s?.half?.[0]) || 0.06);
    const dy = 2 * Math.max(0.02, Number(s?.half?.[1]) || 0.25);
    const dz = 2 * Math.max(0.02, Number(s?.half?.[2]) || 0.35);
    const what = pieceKind(entry.mat, entry.flags, s?.half);
    root.traverse((c) => {
      if (c.isMesh) c.visible = false;
    });
    if (what.kind === "leaf" && entry.topWing && entry.botWing) {
      const thick = Math.max(0.03, Math.min(0.065, dx * 0.72));
      const leafH = 0.5 * dy;
      [entry.topWing, entry.botWing].forEach((wing, k) => {
        const leaf = this._mesh(this._geo(`leaf${(id + k) % 4}`, () => this._leafGeo((id + k) % 4)), M.card);
        leaf.scale.set(thick, leafH, dz);
        if (k) leaf.rotation.x = Math.PI; // the lower leaf hangs from the crease
        wing.add(leaf);
      });
      const crease = this._mesh(this._box(), M.crease);
      crease.scale.set(thick * 1.25, 0.03, dz * 0.98);
      root.add(crease);
    } else if (what.kind === "pane" || what.kind === "shard") {
      const pts = this._panePoints(what.kind === "shard" ? 4 + (id % 3) : id % 4);
      const thick = Math.max(0.018, Math.min(0.04, dx * 0.5));
      const body = this._mesh(this._geo(`pane${what.kind}${id % 4}`, () => slabOf(pts)), M.pane, false);
      body.scale.set(thick, dy, dz);
      body.renderOrder = 3;
      root.add(body);
      // The bright edge: the two edges that the light takes, and one glint over the face
      for (const k of [0, 1]) {
        const [z0, y0] = pts[k];
        const [z1, y1] = pts[(k + 1) % pts.length];
        const len = Math.hypot((z1 - z0) * dz, (y1 - y0) * dy);
        const e = this._mesh(this._box(), M.edge, false);
        e.scale.set(thick * 1.3, len, 0.022);
        e.position.set(0, 0.5 * (y0 + y1) * dy, 0.5 * (z0 + z1) * dz);
        e.rotation.x = Math.atan2((z1 - z0) * dz, (y1 - y0) * dy);
        e.renderOrder = 4;
        root.add(e);
      }
      const gl = this._mesh(this._box(), M.glint, false);
      gl.scale.set(thick * 1.12, 0.6 * Math.min(dy, dz), 0.05);
      gl.rotation.x = 0.62;
      gl.renderOrder = 4;
      root.add(gl);
    } else if (what.kind === "plank") {
      const plank = this._mesh(this._geo("plank", () => roundedBox(1, 1, 1, 0.035, 1)), M.wood);
      plank.scale.set(dx, dy * 0.9, dz);
      root.add(plank);
      // The broken ends: pale splinters of each length
      const n = 4;
      for (const end of [1, -1]) {
        for (let i = 0; i < n; i++) {
          const r = rnd(id * 13 + i * 5 + (end > 0 ? 0 : 3));
          const len = dy * (0.07 + 0.16 * r);
          const sp = this._mesh(this._geo("splinter", () => this._splinterGeo()), M.fresh);
          sp.scale.set(len, dx * (0.55 + 0.4 * rnd(i + id)), (dz / n) * 0.92);
          sp.rotation.z = end * 0.5 * Math.PI;
          sp.position.set((rnd(i * 3 + id) - 0.5) * dx * 0.3, end * (0.45 * dy + 0.5 * len - 0.01), -0.5 * dz + ((i + 0.5) * dz) / n);
          root.add(sp);
        }
      }
    } else if (what.kind === "brick") {
      const brick = this._mesh(this._geo("brick", () => roundedBox(1, 1, 1, 0.07, 1)), M.bricks[id % 3]);
      brick.scale.set(dx, dy, dz);
      root.add(brick);
      // Mortar stays on one bed face
      const bed = this._mesh(this._geo("bed", () => roundedBox(1, 1, 1, 0.3, 1)), M.mortar);
      bed.scale.set(dx * 0.84, 0.035, dz * (0.6 + 0.3 * rnd(id)));
      bed.position.set(0, (id % 2 ? 1 : -1) * (0.5 * dy + 0.006), (rnd(id + 4) - 0.5) * 0.12 * dz);
      root.add(bed);
    } else {
      // A block of the wall: bricks in two or three courses, a half brick's step between them
      const J = PIECES.joint;
      const rows = dy >= 0.45 ? 3 : 2;
      const rowH = dy / rows;
      const core = this._mesh(this._box(), M.mortar);
      core.scale.set(dx * 0.84, dy + 0.02, dz * 0.95);
      root.add(core);
      const geo = this._geo("brick", () => roundedBox(1, 1, 1, 0.07, 1));
      let n = 0;
      for (let r = 0; r < rows; r++) {
        const y = -0.5 * dy + (r + 0.5) * rowH;
        const cuts = r % 2 ? [-0.5, -0.25, 0.25, 0.5] : [-0.5, 0, 0.5];
        for (let i = 0; i + 1 < cuts.length; i++) {
          const b = this._mesh(geo, M.bricks[(id + n) % 3]);
          n += 1;
          b.scale.set(dx, rowH - J, (cuts[i + 1] - cuts[i]) * dz - J);
          b.position.set((rnd(id * 7 + n) - 0.5) * 0.012, y, 0.5 * (cuts[i] + cuts[i + 1]) * dz);
          root.add(b);
        }
      }
    }
  }

  /** A leaf of board: its crease at y = 0, its torn edge at y = 1 (unit size). */
  _leafGeo(kind) {
    const pts = [
      [-0.5, 0],
      [0.5, 0],
      [0.5, 0.46 + 0.1 * rnd(kind)],
      [0.47, 0.62],
    ];
    // The torn edge: deep and shallow bites from the one side to the other, and one corner gone
    const n = 7;
    for (let i = 0; i <= n; i++) {
      const z = 0.5 - i / n + (i > 0 && i < n ? (rnd(kind * 9 + i) - 0.5) * 0.07 : 0);
      const bite = (i % 2 ? 0.05 : 0.2) + 0.2 * rnd(kind * 5 + i * 3) + (i >= n - 1 && kind % 2 ? 0.22 : 0);
      pts.push([z, 1 - bite]);
    }
    pts.push([-0.5, 0.5 + 0.12 * rnd(kind + 2)]);
    return slabOf(pts);
  }

  /** A pane with broken corners (kinds 0 to 3) or a pointed shard (kinds 4 to 6), in (z, y). */
  _panePoints(kind) {
    if (kind >= 4) {
      const k = kind - 4;
      return [
        [-0.5 + 0.2 * k, 0.5],
        [0.5, 0.18 - 0.2 * k],
        [0.12 - 0.15 * k, -0.5],
        [-0.3, -0.05],
      ];
    }
    const r = (i) => rnd(kind * 11 + i);
    return [
      [-0.5 + 0.3 * r(0), 0.5],
      [0.5 - 0.12 * r(1), 0.5 - 0.3 * r(2)],
      [0.5, -0.1 - 0.25 * r(3)],
      [0.22 - 0.3 * r(4), -0.5],
      [-0.5, -0.5 + 0.34 * r(5)],
      [-0.4 - 0.1 * r(6), 0.05],
    ];
  }

  /** A wedge along +x that ends in a point. */
  _splinterGeo() {
    const g = roundedBox(1, 1, 1, 0.1, 1);
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const k = 1 - 0.9 * Math.max(0, p.getX(i) + 0.5);
      p.setY(i, p.getY(i) * k);
      p.setZ(i, p.getZ(i) * k);
    }
    g.computeVertexNormals();
    return g;
  }

  // ---- The crack of a near miss ---------------------------------------------------

  /**
   * Dress the mark of a hit that did not break the barrier ``it``. ``group``: the slab view's
   * mark (a child of the barrier, x along it, y through it); ``share``: the hit's share of the
   * need; ``hitT``: where, in m from the middle; ``side``: the side that Boop came from (-1 or 1).
   */
  dressCrack(group, it, share, hitT, side) {
    if (!group || group.userData.lookDone) return;
    group.userData.lookDone = true;
    const M = this._mats();
    for (const c of group.children) c.visible = false;
    const P = PIECES;
    const mat = String(it?.mat || "brick");
    const sev = crackSeverity(share);
    const far = this._farSide(it, side); // the pieces go out of the side away from Boop
    const z = 0.5 * DEPTH + 0.034;
    const path = crackPath(mat, sev, it?.len, hitT);
    const bar = (x0, y0, x1, y1, thick, material, zz = z) => {
      const len = Math.hypot(x1 - x0, y1 - y0);
      if (len < 1e-4) return;
      const m = this._mesh(this._box(), material, false);
      m.scale.set(len + thick * 0.6, thick, 0.012);
      m.position.set(0.5 * (x0 + x1), 0.5 * (y0 + y1), zz);
      m.rotation.z = Math.atan2(y1 - y0, x1 - x0);
      m.renderOrder = 4;
      group.add(m);
    };
    if (mat === "glass") {
      // Frost over the hit, and rays along the pane
      const r = Math.min(0.5 * (path.x1 - path.x0), 0.3 + 0.6 * sev);
      const frost = this._mesh(this._box(), M.frost, false);
      frost.scale.set(2 * r, 2 * P.halfW, 0.012);
      frost.position.set(path.cx, 0, z);
      frost.renderOrder = 4;
      group.add(frost);
      const rays = 6 + Math.round(4 * sev);
      for (let k = 0; k < rays; k++) {
        const a = (k / rays) * Math.PI * 2 + 0.3 * rnd(k);
        const len = r * (0.55 + 0.45 * rnd(k + 3)) * (1 + 0.6 * sev);
        const ex = path.cx + Math.cos(a) * len;
        const ey = Math.max(-0.9 * P.halfW, Math.min(0.9 * P.halfW, Math.sin(a) * len * 0.5));
        bar(path.cx, 0, Math.max(path.x0, Math.min(path.x1, ex)), ey, 0.022 + 0.012 * sev, M.ray, z + 0.004);
      }
      return;
    }
    // The fissure: ink, with a pale chipped edge beside it
    const t = P.lineM * (0.8 + 0.5 * sev);
    const chip = M.chip[mat] || M.chip.brick;
    for (let i = 0; i + 1 < path.pts.length; i++) {
      const [x0, y0] = path.pts[i];
      const [x1, y1] = path.pts[i + 1];
      const len = Math.hypot(x1 - x0, y1 - y0) || 1;
      const nx = (-(y1 - y0) / len) * t * 0.62;
      const ny = ((x1 - x0) / len) * t * 0.62;
      bar(x0 + nx, y0 + ny, x1 + nx, y1 + ny, t * 0.5, chip, z);
      bar(x0, y0, x1, y1, t, M.ink, z + 0.004);
    }
    // What the hit pushed out of the far side
    const out = (m, x, push, turn) => {
      m.position.set(x, far * (P.halfW + push), (rnd(x * 31) - 0.5) * 0.5);
      m.rotation.z = far * turn;
      group.add(m);
    };
    if (mat === "wood") {
      for (let k = 0; k < 2 + Math.round(2 * sev); k++) {
        const sp = this._mesh(this._geo("splinter", () => this._splinterGeo()), M.fresh);
        const len = 0.22 + 0.2 * rnd(k) + 0.12 * sev;
        sp.scale.set(len, 0.06, 0.16);
        out(sp, path.cx + (k - 1) * 0.2, 0.3 * len, (k % 2 ? 1 : -1) * (0.5 + 0.5 * rnd(k + 2)) + 0.5 * Math.PI);
      }
    } else if (mat === "cardboard") {
      const flap = this._mesh(this._box(), M.chip.cardboard);
      flap.scale.set(0.42 + 0.3 * sev, 0.05, DEPTH * 0.85);
      out(flap, path.cx, 0.06 + 0.06 * sev, -(0.35 + 0.3 * sev));
      flap.position.z = 0;
    } else {
      const n = 3 + Math.round(3 * sev);
      const geo = this._geo("brick", () => roundedBox(1, 1, 1, 0.07, 1));
      for (let k = 0; k < n; k++) {
        const b = this._mesh(geo, M.bricks[k % 3]);
        b.scale.set(0.24, 0.2, 0.46);
        const x = path.x0 + ((path.x1 - path.x0) * (k + 0.5)) / n;
        const near = 1 - Math.min(1, Math.abs(x - path.cx) / (0.5 * (path.x1 - path.x0) + 0.01));
        out(b, x, -0.04 + (0.05 + 0.1 * sev) * (0.4 + 0.6 * near) + 0.03 * rnd(k), (rnd(k + 5) - 0.5) * (0.2 + 0.3 * sev));
      }
    }
  }

  /**
   * The side of the barrier ``it`` away from Boop, along the mark's y (-1 or 1). Boop's own place
   * tells it. With no place, the sim's ``side`` does.
   */
  _farSide(it, side) {
    const g = it?.group;
    const b = LOOK_U.uLookBoop.value;
    if (g && Number.isFinite(b.x) && Number.isFinite(b.y)) {
      const a = g.rotation.z;
      const d = (b.x - g.position.x) * -Math.sin(a) + (b.y - g.position.y) * Math.cos(a);
      if (Math.abs(d) > 0.02) return d > 0 ? -1 : 1;
    }
    return side > 0 ? -1 : 1;
  }

  dispose() {
    for (const g of this._g.values()) g.dispose();
    this._g.clear();
  }
}
