/**
 * Real physical Range barrier slabs & near-miss crack visuals (client/src/range_slabs.js).
 *
 * - Renders every live rigid barrier piece driven by the server's EXT_RANGE_SLABS (0x0102)
 *   snapshot stream:
 *     * cardboard: hinged 2-leaf folded corrugated door panels pivoting with slab.fold_rad
 *     * glass:     translucent icy fractured panes & sharp glinting shards
 *     * wood:      timber/shutter planks with dark grain bands & freshly splintered ends
 *     * brick:     staggered terracotta masonry blocks & individual loose tumbling bricks
 * - Renders unmistakable near-miss structural cracks/dents/loose bricks on intact barriers
 *   from SCENE.range.damage (damage >= 45% of need_n). A barrier keeps the cracks of the failed
 *   tries of its stage (crackMarks); a break or a clear takes them away.
 *
 * Keeps range_view.js edits tiny (only 3 hook lines) and works identically with RangeLook
 * enabled or disabled (?look=off). Zero camera motion, zero text over play space.
 */

import * as THREE from "../vendor/three/three.module.min.js";

const SLAB_FLAG_SHARD = 1 << 0;
const SLAB_FLAG_FOLDED = 1 << 1;
const SLAB_FLAG_ASLEEP = 1 << 2;
const SLAB_FLAG_HIT_BOOP = 1 << 3;

const DEPTH = 1.0;

const PALETTE = Object.freeze({
  cardboardOuter: 0xc89e64,
  cardboardInner: 0xdfc496,
  cardboardEdge: 0x7c5b30,
  glassBody: 0x9cd6ec,
  glassEdge: 0xe6f8ff,
  woodBody: 0x97663b,
  woodGrain: 0x6b4222,
  woodSplinter: 0xd9b382,
  brickTones: [0xa64d38, 0xb55841, 0x91402e, 0xad523c],
  brickMortar: 0xd8cfc0,
  crackInk: 0x1e1814,
  crackGlass: 0xf4fcff,
  crackGlassCore: 0x67b8d6,
});

function disposeObj(obj) {
  obj.traverse?.((c) => {
    if (c.isMesh && c.geometry && !c.userData?.sharedGeo) c.geometry.dispose();
    if (c.isLineSegments && c.geometry && !c.userData?.sharedGeo) c.geometry.dispose();
  });
}

/**
 * Barriers keep their damage (server/range_hit.py). ``carryMax``: the most that the carried damage
 * counts (a share of the whole need). ``spread``: where the crack of each kept try is drawn, as a
 * share of the barrier's length from its own hit place. The same launch hits the same place, so
 * the cracks of equal tries would hide each other: the spread makes each new one show beside the
 * last. ``from``, ``full``: the shares of the need where a crack starts to show and is at its
 * largest (range_look/pieces.js PIECES has the same two numbers).
 */
export const CARRY = Object.freeze({ carryMax: 0.7, spread: Object.freeze([0, 0.2, -0.2, 0.36, -0.36, 0.1]), from: 0.45, full: 0.95 });

/**
 * The cracks to draw on one barrier of length ``len`` (m), from its entry in SCENE.range.damage:
 * [{slot, share, t, side}]. The kept cracks come first (slot "k0", "k1", ...), then the crack of
 * this run's hit (slot "live"). Each kept crack is at least as large as the carried damage says:
 * all of them grow while the barrier gets weaker, and at ``carryMax`` they are at their largest.
 */
export function crackMarks(info, len) {
  const out = [];
  const L = Math.max(0.5, Number(len) || 2);
  const carry = Math.max(0, Math.min(CARRY.carryMax, Number(info?.carry) || 0));
  const grown = carry > 0 ? CARRY.from + (CARRY.full - CARRY.from) * (carry / CARRY.carryMax) : 0;
  const marks = Array.isArray(info?.marks) ? info.marks : [];
  marks.forEach((m, i) => {
    if (!Array.isArray(m) || i >= CARRY.spread.length) return;
    const t0 = Number(m[0]) || 0;
    const lim = 0.5 * L - 0.04;
    out.push({
      slot: `k${i}`,
      share: Math.max(CARRY.from, Math.min(0.99, Math.max(Number(m[1]) || 0, grown))),
      t: Math.max(-lim, Math.min(lim, t0 + CARRY.spread[i] * L)),
      side: Number(m[2]) < 0 ? -1 : 1,
    });
  });
  const share = Number(info?.share) || 0;
  if (share >= CARRY.from) {
    const t = Number.isFinite(Number(info?.t)) ? Number(info.t) : (Number(info?.hit_t) || 0) * L;
    out.push({ slot: "live", share, t, side: Number(info?.side) || -1 });
  }
  return out;
}

export class RangeSlabsView {
  /** @param {import("./range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "range-slabs";
    view.group.add(this.group);

    /** @type {Map<number, {root: THREE.Group, mat: string, flags: number, topWing?: THREE.Group, botWing?: THREE.Group, lastFold: number}>} */
    this.slabs = new Map();
    /** @type {Map<string, {key: string, share: number, hitT: number, side: number, group: THREE.Group, parent: THREE.Object3D}>} */
    this.cracks = new Map();

    // Shared unit geometries & reusable materials (zero shader churn at break time)
    this._boxGeo = new THREE.BoxGeometry(1, 1, 1);
    this._boxGeo.userData = { sharedGeo: true };
    this._mats = {
      cardOuter: new THREE.MeshStandardMaterial({ color: PALETTE.cardboardOuter, roughness: 0.9, metalness: 0.0 }),
      cardInner: new THREE.MeshStandardMaterial({ color: PALETTE.cardboardInner, roughness: 0.92, metalness: 0.0 }),
      cardEdge: new THREE.MeshStandardMaterial({ color: PALETTE.cardboardEdge, roughness: 0.95, metalness: 0.0 }),
      glassBody: new THREE.MeshStandardMaterial({
        color: PALETTE.glassBody,
        roughness: 0.07,
        metalness: 0.14,
        transparent: true,
        opacity: 0.56,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
      glassEdge: new THREE.MeshStandardMaterial({
        color: PALETTE.glassEdge,
        roughness: 0.15,
        metalness: 0.05,
        transparent: true,
        opacity: 0.88,
      }),
      woodBody: new THREE.MeshStandardMaterial({ color: PALETTE.woodBody, roughness: 0.84, metalness: 0.0 }),
      woodGrain: new THREE.MeshStandardMaterial({ color: PALETTE.woodGrain, roughness: 0.9, metalness: 0.0 }),
      woodSplinter: new THREE.MeshStandardMaterial({ color: PALETTE.woodSplinter, roughness: 0.88, metalness: 0.0 }),
      bricks: PALETTE.brickTones.map(
        (hex) => new THREE.MeshStandardMaterial({ color: hex, roughness: 0.88, metalness: 0.0 })
      ),
      mortar: new THREE.MeshStandardMaterial({ color: PALETTE.brickMortar, roughness: 0.94, metalness: 0.0 }),
      crackInk: new THREE.MeshBasicMaterial({ color: PALETTE.crackInk }),
      crackGlass: new THREE.MeshBasicMaterial({ color: PALETTE.crackGlass, transparent: true, opacity: 0.92 }),
      crackGlassCore: new THREE.MeshBasicMaterial({ color: PALETTE.crackGlassCore, transparent: true, opacity: 0.65 }),
    };
  }

  /** Number of live physical server slabs currently rendered (counted in view.debrisLive()). */
  liveCount() {
    return this.slabs.size;
  }

  /** Number of intact barriers currently carrying visible cracks (for tests/proofs). */
  crackedCount() {
    return new Set([...this.cracks.values()].map((c) => c.barrier)).size;
  }

  /** Number of cracks drawn now, on all the barriers (a barrier keeps one for each failed try). */
  crackCount() {
    return this.cracks.size;
  }

  /** True if any active slab has physically collided with Boop (SLAB_FLAG_HIT_BOOP = 1 << 3). */
  hasBoopHit() {
    for (const entry of this.slabs.values()) {
      if ((entry.flags & SLAB_FLAG_HIT_BOOP) !== 0) return true;
    }
    return false;
  }

  /** Sync real physical slabs from interpolated EXT_RANGE_SLABS snapshot array. */
  syncSlabs(slabs) {
    if (!Array.isArray(slabs) || slabs.length === 0) {
      if (this.slabs.size > 0) this.clearSlabs();
      return;
    }
    const seen = new Set();
    for (let i = 0; i < slabs.length; i++) {
      const s = slabs[i];
      if (!s) continue;
      seen.add(s.id);
      let entry = this.slabs.get(s.id);
      if (!entry) {
        entry = this._makeSlabMesh(s);
        this.view.look?.slab?.(entry, s); // the look gives the piece its shape and material
        this.slabs.set(s.id, entry);
        this.group.add(entry.root);
      }
      entry.flags = Number(s.flags) || 0;
      entry.root.position.set(s.pos[0], s.pos[1], s.pos[2]);
      entry.root.quaternion.set(s.quat[0], s.quat[1], s.quat[2], s.quat[3]);
      if (entry.topWing && entry.botWing) {
        const f = Number(s.fold_rad) || 0;
        if (Math.abs(f - entry.lastFold) > 1e-4) {
          entry.lastFold = f;
          const halfA = 0.5 * f;
          entry.topWing.rotation.z = -halfA;
          entry.botWing.rotation.z = halfA;
        }
      }
    }
    for (const [id, entry] of this.slabs) {
      if (!seen.has(id)) {
        this.group.remove(entry.root);
        disposeObj(entry.root);
        this.slabs.delete(id);
      }
    }
  }

  _makeSlabMesh(s) {
    const root = new THREE.Group();
    root.name = `range-slab-${s.mat}-${s.id}`;
    const hx = Math.max(0.015, Number(s.half?.[0]) || 0.06);
    const hy = Math.max(0.02, Number(s.half?.[1]) || 0.25);
    const hz = Math.max(0.02, Number(s.half?.[2]) || 0.35);
    const dx = 2 * hx;
    const dy = 2 * hy;
    const dz = 2 * hz;
    const mat = String(s.mat || "brick");
    const flags = Number(s.flags) || 0;

    if (mat === "cardboard" && (flags & SLAB_FLAG_FOLDED)) {
      // Hinged 2-leaf corrugated door panel folding along its central horizontal crease
      const leafH = Math.max(0.04, hy);
      const thick = Math.max(0.028, Math.min(0.065, dx * 0.72));
      const mkLeaf = (dirSign) => {
        const pivot = new THREE.Group();
        const outer = new THREE.Mesh(this._boxGeo, this._mats.cardOuter);
        outer.scale.set(thick, leafH, dz);
        outer.position.set(0, dirSign * 0.5 * leafH, 0);
        outer.castShadow = true;
        outer.receiveShadow = true;
        pivot.add(outer);
        const liner = new THREE.Mesh(this._boxGeo, this._mats.cardInner);
        liner.scale.set(thick * 0.36, leafH * 0.94, dz * 0.94);
        liner.position.set(thick * 0.42, dirSign * 0.5 * leafH, 0);
        pivot.add(liner);
        const flute = new THREE.Mesh(this._boxGeo, this._mats.cardEdge);
        flute.scale.set(thick * 1.06, 0.022, dz * 1.01);
        flute.position.set(0, dirSign * leafH, 0);
        pivot.add(flute);
        return pivot;
      };
      const topWing = mkLeaf(1);
      const botWing = mkLeaf(-1);
      // Dark crease line at hinge
      const crease = new THREE.Mesh(this._boxGeo, this._mats.cardEdge);
      crease.scale.set(thick * 1.15, 0.024, dz * 1.02);
      root.add(topWing, botWing, crease);
      const f = Number(s.fold_rad) || 0.35;
      topWing.rotation.z = -0.5 * f;
      botWing.rotation.z = 0.5 * f;
      return { root, mat, flags, topWing, botWing, lastFold: f };
    }

    if (mat === "glass") {
      // Translucent fractured glass pane or sharp shard with bright icy chamfer edges
      const thick = Math.max(0.022, Math.min(0.055, dx));
      const body = new THREE.Mesh(this._boxGeo, this._mats.glassBody);
      body.scale.set(thick, dy, dz);
      body.castShadow = false;
      root.add(body);
      const rimTop = new THREE.Mesh(this._boxGeo, this._mats.glassEdge);
      rimTop.scale.set(thick * 1.18, 0.018, dz * 1.01);
      rimTop.position.y = hy;
      const rimBot = new THREE.Mesh(this._boxGeo, this._mats.glassEdge);
      rimBot.scale.set(thick * 1.18, 0.018, dz * 1.01);
      rimBot.position.y = -hy;
      const rimFront = new THREE.Mesh(this._boxGeo, this._mats.glassEdge);
      rimFront.scale.set(thick * 1.16, dy * 0.96, 0.016);
      rimFront.position.z = hz;
      root.add(rimTop, rimBot, rimFront);
      return { root, mat, flags, lastFold: 0 };
    }

    if (mat === "wood") {
      // Sturdy timber plank with wood-grain stripe and pale broken-wood splintered ends
      const body = new THREE.Mesh(this._boxGeo, this._mats.woodBody);
      body.scale.set(dx, dy * 0.94, dz);
      body.castShadow = true;
      body.receiveShadow = true;
      root.add(body);
      const grain = new THREE.Mesh(this._boxGeo, this._mats.woodGrain);
      grain.scale.set(dx * 1.03, dy * 0.14, dz * 1.01);
      grain.position.y = ((s.id % 3) - 1) * 0.22 * hy;
      root.add(grain);
      const endTop = new THREE.Mesh(this._boxGeo, this._mats.woodSplinter);
      endTop.scale.set(dx * 0.92, Math.min(0.045, dy * 0.12), dz * 0.92);
      endTop.position.y = hy * 0.97;
      const endBot = new THREE.Mesh(this._boxGeo, this._mats.woodSplinter);
      endBot.scale.set(dx * 0.92, Math.min(0.045, dy * 0.12), dz * 0.92);
      endBot.position.y = -hy * 0.97;
      root.add(endTop, endBot);
      return { root, mat, flags, lastFold: 0 };
    }

    // Brick: staggered masonry block (2x2 brick course) or individual loose tumbling brick
    const brickMat = this._mats.bricks[s.id % this._mats.bricks.length];
    if (flags & SLAB_FLAG_SHARD) {
      const brick = new THREE.Mesh(this._boxGeo, brickMat);
      brick.scale.set(dx, dy, dz);
      brick.castShadow = true;
      brick.receiveShadow = true;
      root.add(brick);
      const mortar = new THREE.Mesh(this._boxGeo, this._mats.mortar);
      mortar.scale.set(dx * 0.96, 0.016, dz * 0.96);
      mortar.position.y = -hy * 0.95;
      root.add(mortar);
    } else {
      // Multi-brick masonry course slab with visible mortar bed joint & offset bricks
      const mortarCore = new THREE.Mesh(this._boxGeo, this._mats.mortar);
      mortarCore.scale.set(dx * 0.92, dy * 0.96, dz * 0.94);
      mortarCore.castShadow = true;
      mortarCore.receiveShadow = true;
      root.add(mortarCore);
      const rows = dy >= 0.45 ? 3 : 2;
      const rowH = dy / rows;
      for (let r = 0; r < rows; r++) {
        const yRow = -hy + (r + 0.5) * rowH;
        const mRow = this._mats.bricks[(s.id + r) % this._mats.bricks.length];
        const b = new THREE.Mesh(this._boxGeo, mRow);
        b.scale.set(dx * 1.04, rowH * 0.84, dz * 1.02);
        b.position.set(((r % 2) - 0.5) * 0.018, yRow, 0);
        b.castShadow = true;
        b.receiveShadow = true;
        root.add(b);
      }
    }
    return { root, mat, flags, lastFold: 0 };
  }

  /**
   * The cracks of the barriers that stand, from SCENE.range.damage: the crack of this run's
   * hardest hit, and the cracks that the barrier keeps from the failed tries before it
   * (crackMarks). A barrier with no entry is whole.
   */
  syncDamage(damageMap) {
    const dmg = damageMap && typeof damageMap === "object" ? damageMap : {};
    const wanted = new Set();
    for (const [bkey, info] of Object.entries(dmg)) {
      const it = this.view.byKey?.get(bkey);
      if (!it || it.kind !== "barrier" || it.broken || !it.group) continue;
      const L = Math.max(0.5, Number(it.len) || 2.0);
      for (const m of crackMarks(info, L)) {
        const key = `${bkey}#${m.slot}`;
        wanted.add(key);
        const cur = this.cracks.get(key);
        if (cur && cur.parent === it.group && Math.abs(cur.share - m.share) < 0.04 && Math.abs(cur.hitT - m.t) < 0.04) continue;
        if (cur) {
          cur.parent?.remove(cur.group);
          disposeObj(cur.group);
          this.cracks.delete(key);
        }
        const overlay = this._buildCrackOverlay(it, m.share, m.t, m.side);
        this.view.look?.crack?.(overlay, it, m.share, m.t, m.side); // the look draws the crack
        it.group.add(overlay);
        this.cracks.set(key, { key, barrier: bkey, share: m.share, hitT: m.t, side: m.side, group: overlay, parent: it.group });
      }
    }
    for (const [key, cur] of this.cracks) {
      if (!wanted.has(key)) {
        cur.parent?.remove(cur.group);
        disposeObj(cur.group);
        this.cracks.delete(key);
      }
    }
  }

  _buildCrackOverlay(it, share, hitT, side) {
    const g = new THREE.Group();
    g.name = `range-crack-${it.key}`;
    const L = Math.max(0.5, Number(it.len) || 2.0);
    const pad = Math.min(0.52, 0.25 * L);
    const cx = Math.max(-0.5 * L + pad, Math.min(0.5 * L - pad, hitT));
    const sev = Math.max(0, Math.min(1, (share - 0.45) / 0.50)); // 0 at 45% -> 1 at 95%
    const zFront = 0.5 * DEPTH + 0.026;
    const wFace = 0.145; // sits proud of 0.24 m barrier face along local +/-y

    const addCrackBar = (x0, y0, x1, y1, z, thick, mat) => {
      const dx = x1 - x0;
      const dy = y1 - y0;
      const len = Math.hypot(dx, dy);
      if (len < 1e-4) return;
      const m = new THREE.Mesh(this._boxGeo, mat);
      m.scale.set(len, thick, 0.014);
      m.position.set(0.5 * (x0 + x1), 0.5 * (y0 + y1), z);
      m.rotation.z = Math.atan2(dy, dx);
      g.add(m);
    };

    if (it.mat === "glass") {
      // Crisp bright spiderweb radial fracture star + concentric stress rings
      const rad = (0.38 + 0.42 * sev) * Math.min(1.4, 0.45 * L);
      const rays = 8 + Math.round(4 * sev);
      const hub = new THREE.Mesh(this._boxGeo, this._mats.crackGlassCore);
      hub.scale.set(0.11 + 0.06 * sev, 0.11 + 0.06 * sev, DEPTH * 0.92);
      hub.position.set(cx, 0, 0);
      g.add(hub);
      for (let k = 0; k < rays; k++) {
        const a = (k / rays) * Math.PI * 2 + (k % 2 ? 0.18 : -0.1);
        const rRay = rad * (0.65 + 0.35 * ((k * 37) % 10) / 10);
        const ex = cx + Math.cos(a) * rRay;
        const ey = Math.max(-wFace * 0.92, Math.min(wFace * 0.92, Math.sin(a) * rRay * 0.55));
        addCrackBar(cx, 0, ex, ey, zFront, 0.018 + 0.008 * sev, this._mats.crackGlass);
        addCrackBar(cx, 0, ex, ey, -zFront, 0.016, this._mats.crackGlass);
        // Also fracture rays across the z face facing the approaching body
        const ez = Math.sin(a) * Math.min(0.45 * DEPTH, rRay * 0.65);
        const mSide = new THREE.Mesh(this._boxGeo, this._mats.crackGlass);
        mSide.scale.set(Math.hypot(ex - cx, ez), 0.018, 0.018);
        mSide.position.set(0.5 * (cx + ex), side * wFace, 0.5 * ez);
        mSide.rotation.y = -Math.atan2(ez, ex - cx);
        g.add(mSide);
      }
      return g;
    }

    if (it.mat === "cardboard") {
      // Deep horizontal fold crease + bent/dented flap along impact line
      const span = 0.42 + 0.32 * sev;
      addCrackBar(cx - span, -0.09, cx, 0.09, zFront, 0.032 + 0.016 * sev, this._mats.crackInk);
      addCrackBar(cx, 0.09, cx + span, -0.07, zFront, 0.030 + 0.014 * sev, this._mats.crackInk);
      // Creased protruding cardboard dent flap on the far side of the impact
      const flap = new THREE.Mesh(this._boxGeo, this._mats.cardInner);
      flap.scale.set(0.45 + 0.25 * sev, 0.045, DEPTH * 0.88);
      flap.position.set(cx, -side * (wFace + 0.035 + 0.04 * sev), 0);
      flap.rotation.z = -side * (0.24 + 0.28 * sev);
      flap.castShadow = true;
      g.add(flap);
      const tearBand = new THREE.Mesh(this._boxGeo, this._mats.cardEdge);
      tearBand.scale.set(0.045, 0.26, DEPTH * 1.04);
      tearBand.position.set(cx, 0, 0);
      g.add(tearBand);
      return g;
    }

    if (it.mat === "wood") {
      // Jagged dark split running through the timber + angled splinter chips
      const span = 0.36 + 0.44 * sev;
      const pts = [
        [cx - span, -0.08],
        [cx - 0.35 * span, 0.05],
        [cx, -0.03],
        [cx + 0.4 * span, 0.09],
        [cx + span, -0.06],
      ];
      for (let i = 0; i < pts.length - 1; i++) {
        addCrackBar(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], zFront, 0.028 + 0.014 * sev, this._mats.crackInk);
      }
      for (let k = -1; k <= 1; k += 2) {
        const spl = new THREE.Mesh(this._boxGeo, this._mats.woodSplinter);
        spl.scale.set(0.28 + 0.16 * sev, 0.045, 0.22);
        spl.position.set(cx + k * 0.16, -side * (wFace + 0.04), k * 0.18);
        spl.rotation.z = k * (0.22 + 0.2 * sev);
        spl.castShadow = true;
        g.add(spl);
      }
      return g;
    }

    // Brick: stepped dark mortar zig-zag fissure + 2-3 dislodged loose bricks jutting outward!
    const span = 0.45 + 0.48 * sev;
    const zig = [
      [cx - span, -0.10],
      [cx - 0.55 * span, -0.10],
      [cx - 0.55 * span, 0.02],
      [cx - 0.12 * span, 0.02],
      [cx - 0.12 * span, 0.10],
      [cx + 0.38 * span, 0.10],
      [cx + 0.38 * span, -0.04],
      [cx + span, -0.04],
    ];
    for (let i = 0; i < zig.length - 1; i++) {
      addCrackBar(zig[i][0], zig[i][1], zig[i + 1][0], zig[i + 1][1], zFront, 0.030 + 0.014 * sev, this._mats.crackInk);
    }
    const nLoose = sev > 0.45 ? 3 : 2;
    for (let k = 0; k < nLoose; k++) {
      const loose = new THREE.Mesh(this._boxGeo, this._mats.bricks[k % this._mats.bricks.length]);
      loose.scale.set(0.22, 0.13, 0.34);
      const offX = cx + (k - 0.5 * (nLoose - 1)) * 0.28;
      const offZ = (k % 2 === 0 ? 1 : -1) * 0.24;
      loose.position.set(offX, -side * (wFace + 0.055 + 0.05 * sev), offZ);
      loose.rotation.set(0.08 * (k - 1), 0.12 * (k % 2 ? 1 : -1), -side * (0.12 + 0.14 * sev));
      loose.castShadow = true;
      g.add(loose);
    }
    return g;
  }

  clearSlabs() {
    for (const entry of this.slabs.values()) {
      this.group.remove(entry.root);
      disposeObj(entry.root);
    }
    this.slabs.clear();
  }

  clearCracks() {
    for (const cur of this.cracks.values()) {
      cur.parent?.remove(cur.group);
      disposeObj(cur.group);
    }
    this.cracks.clear();
  }

  clear() {
    this.clearSlabs();
    this.clearCracks();
  }
}
