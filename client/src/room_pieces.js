/**
 * The pieces of the room builder in the 3D view (docs/PROTOCOL.md section 11).
 *
 * Each piece is drawn with the outline of its contact shape (a 2D capsule or
 * a circle, server/room_build.py) through the full depth of the room. So what
 * the player sees is what Boop hits. Looks:
 *
 * - plank: warm wood
 * - spikes: a dark board with steel spikes on both faces
 * - pad: coral rubber that squashes when something hits it
 * - peg: a brass rod with a cap at the front
 * - fan: a dark blower with turning rotors and soft air lines along its jet
 *
 * Size and strength show on the piece itself, with no numbers: a bigger piece is
 * thicker (a fan: bigger, with a wider and longer jet); a stronger fan has faster,
 * longer and brighter air lines and faster rotors; a stronger pad has a hotter colour.
 *
 * No text and no numbers in the play space (docs/GAME.md). A selected piece
 * gets a blue outline, round handles at its ends, a square size grip at its top
 * corner, and (a fan, a pad) a strength arrow out of its face.
 *
 * A toy of the toy box (``params.toy``, server/toybox.py) has the body of the same toy on the
 * Range at the room's scale (client/src/toybox_view.js roomBody). It stands on the floor: the
 * player moves it along the floor and takes it back. A fan and a pad have the size square and the
 * strength arrow (a fan's arrow also aims it): the body grows with the size and a fan tilts.
 */
import * as THREE from "../vendor/three/three.module.min.js";
import {
  FALLBACK_KINDS,
  handlePoints,
  pieceHalfLength,
  piecePower,
  pieceRadius,
  pieceSize,
  tuneLimits,
} from "./room_build_logic.js";

const PARTY_PLANE_TAG = 0x10000000;
const PIECE_PLANE_BASE = 256;
const STREAKS_PER_FAN = 10;
const GOOD_AIR = 0x3b82f6; // the ghost colours (this.mats.ghost, ghostBad)
const BAD_AIR = 0xef4444;

/** 0 at the weakest strength of a kind, 1 at the strongest (a log scale), 0.5-ish at 1. */
function powerShare(kind, power, tune) {
  const [lo, hi] = tuneLimits(tune).power[kind] || [1, 1];
  if (!(hi > lo)) return 0.5;
  return Math.max(0, Math.min(1, Math.log(power / lo) / Math.log(hi / lo)));
}
const SPIKE_ALONG_M = 0.07;
const SPIKE_ACROSS_M = 0.14;

/** The piece id of an impact party code, or -1 (a piece is the room plane 256 + id). */
export function pieceIdOfParty(code) {
  if (((code >>> 0) & 0xf0000000) >>> 0 !== PARTY_PLANE_TAG) return -1;
  const plane = code & 0xffff;
  return plane >= PIECE_PLANE_BASE ? plane - PIECE_PLANE_BASE : -1;
}

/** The 2D outline of a capsule of half length hl and radius r (a stadium), in the piece frame. */
function stadiumShape(hl, r) {
  const s = new THREE.Shape();
  s.moveTo(-hl, -r);
  s.lineTo(hl, -r);
  s.absarc(hl, 0, r, -Math.PI / 2, Math.PI / 2, false);
  s.lineTo(-hl, r);
  s.absarc(-hl, 0, r, Math.PI / 2, (3 * Math.PI) / 2, false);
  return s;
}

/** A capsule slab through the depth, centred on the origin (x along the piece, y across, z depth). */
function slabGeometry(hl, r, depth) {
  const geo = new THREE.ExtrudeGeometry(stadiumShape(Math.max(1e-4, hl), r), {
    depth,
    bevelEnabled: false,
    curveSegments: 6,
  });
  geo.translate(0, 0, -depth * 0.5);
  return geo;
}

export class RoomPieces {
  /**
   * @param {THREE.Scene} scene3
   */
  constructor(scene3) {
    this.group = new THREE.Group();
    this.group.name = "room-pieces";
    scene3.add(this.group);
    this.zMin = -0.8;
    this.zMax = 0.8;
    /** @type {Map<number, any>} id -> entry */
    this.entries = new Map();
    this.kinds = FALLBACK_KINDS;
    this.tune = null;
    this.room = null;
    this.selectedId = -1;
    this.hoverId = -1;
    this.time = 0;

    this.mats = {
      wood: new THREE.MeshStandardMaterial({ color: 0xc99560, roughness: 0.72, metalness: 0.0 }),
      board: new THREE.MeshStandardMaterial({ color: 0x3f4a5c, roughness: 0.6, metalness: 0.15 }),
      steel: new THREE.MeshStandardMaterial({ color: 0xdfe6ef, roughness: 0.28, metalness: 0.75 }),
      rubber: new THREE.MeshStandardMaterial({ color: 0xff6b5e, roughness: 0.5, metalness: 0.0 }),
      rubberTop: new THREE.MeshStandardMaterial({ color: 0xffb0a4, roughness: 0.45, metalness: 0.0 }),
      brass: new THREE.MeshStandardMaterial({ color: 0xc9a046, roughness: 0.32, metalness: 0.8 }),
      fanBody: new THREE.MeshStandardMaterial({ color: 0x2b3442, roughness: 0.55, metalness: 0.25 }),
      fanBlade: new THREE.MeshStandardMaterial({ color: 0x9fb3c8, roughness: 0.4, metalness: 0.35 }),
      air: new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.55, depthWrite: false }),
      select: new THREE.LineBasicMaterial({ color: 0x2563eb, depthTest: true }),
      hover: new THREE.LineBasicMaterial({ color: 0x60a5fa, transparent: true, opacity: 0.8 }),
      handle: new THREE.MeshBasicMaterial({ color: 0x2563eb }),
      handleRing: new THREE.MeshBasicMaterial({ color: 0xffffff }),
      ghost: new THREE.MeshBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.38, depthWrite: false }),
      ghostBad: new THREE.MeshBasicMaterial({ color: 0xef4444, transparent: true, opacity: 0.3, depthWrite: false }),
    };
    this.geos = {
      spike: new THREE.ConeGeometry(0.016, 0.05, 6),
      handle: new THREE.SphereGeometry(0.034, 14, 10),
      handleRing: new THREE.SphereGeometry(0.046, 14, 10),
      grip: new THREE.BoxGeometry(0.06, 0.06, 0.02),
      gripRing: new THREE.BoxGeometry(0.084, 0.084, 0.016),
      arrowHead: new THREE.ConeGeometry(0.034, 0.075, 14),
      blade: new THREE.BoxGeometry(0.11, 0.012, 0.03),
    };
    this.geos.spike.translate(0, 0.025, 0);

    this.handles = new THREE.Group();
    this.handles.visible = false;
    this.group.add(this.handles);
    this.aimLine = new THREE.Line(new THREE.BufferGeometry(), this.mats.select);
    this.aimLine.visible = false;
    this.group.add(this.aimLine);

    this.ghost = null;
    this.ghostKey = "";
    /** The toy box's body maker (a ToyboxView with no look) and HELLO.range.toybox: set by room_build.js. */
    this.toyKit = null;
  }

  /** The limits of size and strength (SCENE.room.tune) and the live room (for the handles). */
  setTune(tune, room) {
    this.tune = tune || null;
    this.room = room || null;
  }

  /** The depth of the room (the pieces go through it). */
  setDepth(zMin, zMax) {
    if (zMin === this.zMin && zMax === this.zMax) return;
    this.zMin = zMin;
    this.zMax = zMax;
    for (const e of this.entries.values()) this._dropEntry(e);
    this.entries.clear();
    this._lastPieces = null;
  }

  /** The z of the front faces (the pointer works on this plane). */
  get frontZ() {
    return this.zMax - 0.012;
  }

  /**
   * Show the pieces of SCENE.pieces.
   * @param {any[]} pieces
   * @param {Record<string, any>} [kinds] SCENE.room.kinds
   */
  sync(pieces, kinds) {
    if (kinds) this.kinds = kinds;
    const seen = new Set();
    for (const p of pieces || []) {
      if (!p || typeof p.id !== "number") continue;
      seen.add(p.id);
      const toyKey = p.params?.toy ? `|${p.params.toy}|${this._roomTop()}` : "";
      const key = `${p.kind}|${p.pos[0]}|${p.pos[1]}|${p.angle}|${p.length}|${p.on}|${p.size}|${p.power}${toyKey}`;
      const old = this.entries.get(p.id);
      if (old && old.key === key) continue;
      if (old) this._dropEntry(old);
      const e = this._makeEntry(p);
      e.key = key;
      this.entries.set(p.id, e);
    }
    for (const [id, e] of this.entries) {
      if (!seen.has(id)) {
        this._dropEntry(e);
        this.entries.delete(id);
      }
    }
    this._refreshMarks();
  }

  _depth() {
    return Math.max(0.1, this.zMax - this.zMin - 0.02);
  }

  /** A faint material for the air of a toy fan's ghost (one of each colour, kept). */
  _ghostAir(color) {
    this._ghostAirs = this._ghostAirs || {};
    if (!this._ghostAirs[color]) {
      this._ghostAirs[color] = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.08, depthWrite: false, side: THREE.DoubleSide });
    }
    return this._ghostAirs[color];
  }

  /** The ceiling's y (a room fan's air shows up to it). */
  _roomTop() {
    return Number(this.room?.max?.[1]) || 1.5;
  }

  /**
   * The meshes of a toy: the toy's body at the room scale, on the floor at the piece's x. The
   * entry's ``body`` is a hidden box round the toy: the outline of the selection and the hover.
   */
  _makeToyEntry(p, ghostMat) {
    const kit = this.toyKit;
    const toy = p.params.toy;
    // A tuned fan or pad: the whole toy at its size (the pad's length grows with it)
    const grow = kit.grow ? kit.grow(toy, p.size) : 1;
    const k = kit.scale * grow;
    const floor = Number(this.room?.min?.[1]) || 0;
    const root = new THREE.Group();
    root.position.set(p.pos[0], floor, (this.zMin + this.zMax) * 0.5);
    const opts = { ghost: Boolean(ghostMat) };
    if (toy === "fan") {
      // The room fan's contact shape stands r over the floor: its grate sits on a plinth of that
      // height, and its air shows up to the ceiling (an aimed fan: its reach in the room)
      const r = pieceRadius(p, this.kinds);
      const tilt = Number(p.angle) || 0;
      opts.lift = r / k;
      const up = (this._roomTop() - floor - r) / Math.max(0.5, Math.cos(tilt));
      opts.shape = { height: Math.max(0.3, Math.min(up, 3.6 * grow) / k) };
      root.rotation.z = tilt;
    } else if (toy === "pad") {
      opts.range = { length: p.length / k, low: 0.04 / kit.scale };
    } else if (toy === "spring") {
      // The deck's top is the contact's top (a pad: its line and its radius)
      // The room spring has no ramps (its plate is low: no gap to slide into)
      opts.range = { length: p.length / k, height: (Number(p.pos[1]) + pieceRadius(p, this.kinds) - floor) / k, ramp: 0 };
    } else if (toy === "mattress") {
      const core = (Number(this.kinds?.foam?.r) || 0.2) * pieceSize(p);
      opts.shape = { length: p.length / k, top: (core + Number(p.params.soft || 0.26)) / k };
    }
    const obj = kit.view.roomBody(toy, opts);
    const side = toy === "pad" && Number(p.params.side) < 0 ? -1 : 1;
    obj.scale.set(k * side, k, k);
    if (ghostMat) {
      // The ghost's air is faint: the body shows the place, the air only its reach
      const air = ghostMat === this.mats.ghostBad ? this._ghostAir(BAD_AIR) : this._ghostAir(GOOD_AIR);
      obj.traverse((o) => {
        if (!o.isMesh) return;
        const thin = Boolean(o.material?.transparent);
        if (o.userData.ownMat) {
          o.material?.dispose?.();
          o.userData.ownMat = false;
        }
        o.material = thin ? air : ghostMat;
        o.castShadow = false;
        o.receiveShadow = false;
        o.renderOrder = 5;
      });
    }
    root.add(obj);
    const half = kit.half(toy, p.size);
    const tall = ({ fan: 0.45, pad: 0.34, mattress: 0.4, spring: 0.25 }[toy] || 0.4) * grow;
    const geo = new THREE.BoxGeometry(2 * half, tall, Math.min(1.2, this._depth()));
    const body = new THREE.Mesh(geo, this.mats.select);
    body.visible = false;
    body.position.y = 0.5 * tall;
    root.add(body);
    const e = {
      id: p.id,
      piece: p,
      root,
      owned: [geo],
      ownedMats: [],
      body,
      squash: 0,
      rotors: [],
      spin: 0,
      streaks: null,
      outline: null,
      toy,
      toyObj: obj,
    };
    if (p.on === false && !ghostMat) root.visible = false;
    this.group.add(root);
    return e;
  }

  /** Build the meshes of one piece. */
  _makeEntry(p, ghostMat = null) {
    if (p.params?.toy && this.toyKit) return this._makeToyEntry(p, ghostMat);
    const r = pieceRadius(p, this.kinds);
    const hl = Math.max(0, pieceHalfLength(p));
    const size = pieceSize(p);
    const power = piecePower(p);
    const depth = this._depth();
    const root = new THREE.Group();
    root.position.set(p.pos[0], p.pos[1], (this.zMin + this.zMax) * 0.5);
    root.rotation.z = p.angle || 0;
    const owned = [];
    const own = (g) => {
      owned.push(g);
      return g;
    };
    const mesh = (geo, mat, cast = true) => {
      const m = new THREE.Mesh(geo, ghostMat || mat);
      m.castShadow = cast && !ghostMat;
      m.receiveShadow = !ghostMat;
      return m;
    };
    let body = null;
    const e = {
      id: p.id,
      piece: p,
      root,
      owned,
      ownedMats: [],
      body,
      squash: 0,
      rotors: [],
      spin: 26,
      streaks: null,
      outline: null,
    };

    if (p.kind === "peg") {
      const g = own(new THREE.CylinderGeometry(r, r, depth, 18));
      g.rotateX(Math.PI / 2);
      body = mesh(g, this.mats.brass);
      root.add(body);
      if (!ghostMat) {
        const cap = mesh(own(new THREE.CylinderGeometry(r * 1.7, r * 1.7, 0.02, 20).rotateX(Math.PI / 2)), this.mats.brass);
        cap.position.z = depth * 0.5;
        root.add(cap);
      }
    } else if (p.kind === "fan") {
      body = mesh(own(slabGeometry(hl, r, depth)), this.mats.fanBody);
      root.add(body);
      if (!ghostMat) {
        // Rotors across the depth on the blowing face (+y in the piece frame).
        const n = Math.max(2, Math.round(depth / 0.4));
        for (let i = 0; i < n; i++) {
          const z = -depth * 0.5 + (depth * (i + 0.5)) / n;
          const rotor = new THREE.Group();
          rotor.position.set(0, r + 0.006 * size, z);
          rotor.scale.setScalar(size);
          for (let k = 0; k < 3; k++) {
            const blade = new THREE.Mesh(this.geos.blade, this.mats.fanBlade);
            blade.rotation.y = (k * 2 * Math.PI) / 3;
            blade.position.set(Math.cos((k * 2 * Math.PI) / 3) * 0.04, 0, -Math.sin((k * 2 * Math.PI) / 3) * 0.04);
            rotor.add(blade);
          }
          root.add(rotor);
          e.rotors.push(rotor);
        }
        // Air lines along the jet: short segments that drift out and fade. The jet's width
        // and reach grow with the size (server/room_build.py: reach and mouth width times the
        // size); a stronger fan's lines move faster, are longer and brighter.
        const lim = tuneLimits(this.tune);
        const share = powerShare("fan", power, this.tune);
        const count = Math.round(STREAKS_PER_FAN * Math.min(2.5, Math.max(1, Math.sqrt(size))));
        const pos = new Float32Array(count * 6);
        const g = own(new THREE.BufferGeometry());
        g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
        const airMat = this.mats.air.clone();
        airMat.opacity = 0.25 + 0.6 * share;
        e.ownedMats.push(airMat);
        const lines = new THREE.LineSegments(g, airMat);
        lines.frustumCulled = false;
        root.add(lines);
        const speed = Math.min(4, Math.max(0.25, Math.sqrt(power)));
        e.spin = 26 * Math.min(4, Math.max(0.3, Math.sqrt(power)));
        e.streaks = {
          pos,
          geo: g,
          seeds: Array.from({ length: count }, (_, i) => ({
            t: (i / count + 0.37 * i) % 1,
            lat: ((i * 0.618) % 1) - 0.5,
            z: -depth * 0.5 + depth * ((i * 0.381 + 0.2) % 1),
          })),
          r,
          reach: lim.fan.reach * size,
          mouthW: lim.fan.mouth_w * size,
          spread: lim.fan.spread,
          speed,
        };
      }
    } else {
      let mat = p.kind === "spikes" ? this.mats.board : this.mats.wood;
      if (p.kind === "pad") {
        // The pad's strength in its colour: dull at the weakest, coral at 1, hot red at the strongest.
        const share = powerShare("pad", power, this.tune);
        const share1 = powerShare("pad", 1, this.tune);
        mat = this.mats.rubber.clone();
        const dull = new THREE.Color(0xc9a9a4);
        const base = new THREE.Color(0xff6b5e);
        const hot = new THREE.Color(0xff1f4b);
        if (share <= share1) mat.color.copy(dull).lerp(base, share1 > 0 ? share / share1 : 1);
        else mat.color.copy(base).lerp(hot, (share - share1) / Math.max(1e-6, 1 - share1));
        mat.emissive = new THREE.Color(0xff2a3a).multiplyScalar(Math.max(0, share - share1) * 0.35);
        e.ownedMats.push(mat);
      }
      body = mesh(own(slabGeometry(hl, r, depth)), mat);
      root.add(body);
      if (!ghostMat && p.kind === "pad") {
        // A light top skin on the face that throws (both faces throw, the top reads as "bouncy").
        const top = mesh(own(new THREE.BoxGeometry(hl * 2, 0.006, depth)), this.mats.rubberTop, false);
        top.position.y = r - 0.002;
        body.add(top);
      }
      if (!ghostMat && p.kind === "spikes") {
        const along = Math.max(1, Math.floor((hl * 2) / SPIKE_ALONG_M));
        const across = Math.max(1, Math.floor(depth / SPIKE_ACROSS_M));
        const count = along * across * 2;
        const inst = new THREE.InstancedMesh(this.geos.spike, this.mats.steel, count);
        inst.castShadow = true;
        const m4 = new THREE.Matrix4();
        const q = new THREE.Quaternion();
        const up = new THREE.Quaternion();
        const down = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI);
        const s = new THREE.Vector3(1, 1, 1);
        const v = new THREE.Vector3();
        let k = 0;
        for (let side = 0; side < 2; side++) {
          q.copy(side === 0 ? up : down);
          for (let i = 0; i < along; i++) {
            const x = -hl + (hl * 2 * (i + 0.5)) / along;
            for (let j = 0; j < across; j++) {
              const z = -depth * 0.5 + (depth * (j + 0.5)) / across + (i % 2 ? SPIKE_ACROSS_M * 0.25 : 0);
              v.set(x, side === 0 ? r - 0.004 : -r + 0.004, Math.min(depth * 0.5 - 0.01, z));
              m4.compose(v, q, s);
              inst.setMatrixAt(k++, m4);
            }
          }
        }
        inst.instanceMatrix.needsUpdate = true;
        body.add(inst);
      }
    }
    e.body = body;
    if (p.on === false && !ghostMat) root.visible = false;
    this.group.add(root);
    return e;
  }

  _dropEntry(e) {
    this.group.remove(e.root);
    if (e.toyObj) this.toyKit?.view.release(e.toyObj);
    if (e.outline) e.outline.geometry.dispose();
    for (const g of e.owned) g.dispose();
    for (const m of e.ownedMats || []) m.dispose();
    e.root.traverse((o) => {
      if (o.isInstancedMesh) o.dispose();
    });
  }

  /** Blue outline on the selected piece, light blue on the piece under the pointer, and the handles. */
  setSelected(id) {
    if (id === this.selectedId) return;
    this.selectedId = id;
    this._refreshMarks();
  }

  setHover(id) {
    if (id === this.hoverId) return;
    this.hoverId = id;
    this._refreshMarks();
  }

  _refreshMarks() {
    for (const e of this.entries.values()) {
      const want = e.id === this.selectedId ? "select" : e.id === this.hoverId ? "hover" : "";
      if ((e.outlineKind || "") === want) continue;
      if (e.outline) {
        e.root.remove(e.outline);
        e.outline.geometry.dispose();
        e.outline = null;
      }
      e.outlineKind = want;
      if (want && e.body) {
        const edges = new THREE.EdgesGeometry(e.body.geometry, 30);
        e.outline = new THREE.LineSegments(edges, want === "select" ? this.mats.select : this.mats.hover);
        e.outline.scale.copy(e.body.scale);
        e.outline.position.copy(e.body.position);
        e.root.add(e.outline);
      }
    }
    // Handles of the selected piece, at the front plane (in front of the faces).
    while (this.handles.children.length) this.handles.remove(this.handles.children[0]);
    this.aimLine.visible = false;
    const sel = this.entries.get(this.selectedId);
    if (!sel) {
      this.handles.visible = false;
      return;
    }
    const p = sel.piece;
    // A toy: the fan and the pad have the size square and the strength arrow (handlePoints)
    const hp = handlePoints(p, this.kinds, this.tune, this.room);
    const z = this.zMax + 0.01;
    // The strength arrow (a fan: place 1, a pad: place 3): a line out of the face, a head at the tip.
    const tip = p.kind === "fan" ? hp[1] : p.kind === "pad" ? hp[3] : null;
    hp.forEach((h, i) => {
      if (!h) return;
      if (i === 2) {
        // The size grip: a square (the round handles move ends; the square scales)
        const ring = new THREE.Mesh(this.geos.gripRing, this.mats.handleRing);
        ring.position.set(h[0], h[1], z - 0.004);
        ring.rotation.z = p.angle || 0;
        const dot = new THREE.Mesh(this.geos.grip, this.mats.handle);
        dot.position.set(h[0], h[1], z);
        dot.rotation.z = p.angle || 0;
        this.handles.add(ring, dot);
        return;
      }
      if (h === tip) {
        const head = new THREE.Mesh(this.geos.arrowHead, this.mats.handle);
        head.position.set(h[0], h[1], z);
        head.rotation.z = Math.atan2(h[1] - p.pos[1], h[0] - p.pos[0]) - Math.PI / 2;
        this.handles.add(head);
        return;
      }
      const ring = new THREE.Mesh(this.geos.handleRing, this.mats.handleRing);
      ring.position.set(h[0], h[1], z - 0.004);
      const dot = new THREE.Mesh(this.geos.handle, this.mats.handle);
      dot.position.set(h[0], h[1], z);
      this.handles.add(ring, dot);
    });
    if (tip) {
      const a = p.angle || 0;
      const r = pieceRadius(p, this.kinds);
      const fx = p.pos[0] - Math.sin(a) * r;
      const fy = p.pos[1] + Math.cos(a) * r;
      const g = this.aimLine.geometry;
      const sx = p.kind === "fan" ? p.pos[0] : fx;
      const sy = p.kind === "fan" ? p.pos[1] : fy;
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array([sx, sy, z, tip[0], tip[1], z]), 3));
      g.attributes.position.needsUpdate = true;
      g.computeBoundingSphere();
      this.aimLine.visible = true;
    }
    this.handles.visible = true;
  }

  /**
   * The piece the player is about to place (null: none).
   * @param {null | {kind:string, pos:number[], angle:number, length:number}} spec
   * @param {boolean} [ok=true]
   */
  setGhost(spec, ok = true) {
    const key = spec
      ? `${spec.kind}|${spec.pos[0]}|${spec.pos[1]}|${spec.angle}|${spec.length}|${spec.size}|${spec.power}|${ok}`
      : "";
    if (key === this.ghostKey) return;
    // A toy's ghost keeps its body while it slides along the floor: only its x changes
    const toyShapeKey = spec?.params?.toy ? `${spec.params.toy}|${spec.angle}|${spec.length}|${ok}|${this._roomTop()}` : "";
    if (toyShapeKey && this.ghost?.toyShapeKey === toyShapeKey) {
      this.ghostKey = key;
      this.ghost.root.position.x = spec.pos[0];
      return;
    }
    this.ghostKey = key;
    if (this.ghost) {
      this._dropEntry(this.ghost);
      this.ghost = null;
    }
    if (spec) {
      this.ghost = this._makeEntry({ ...spec, id: -1, on: true }, ok ? this.mats.ghost : this.mats.ghostBad);
      this.ghost.root.renderOrder = 5;
      this.ghost.toyShapeKey = toyShapeKey;
    }
  }

  /** A hit on a piece: a pad squashes (bigger hits squash more). */
  onImpact(pid, magnitude) {
    const e = this.entries.get(pid);
    if (!e || e.piece.kind !== "pad" || e.toy) return;
    e.squash = Math.min(1, Math.max(e.squash, 0.25 + Math.min(0.75, (magnitude || 0) * 0.4)));
  }

  /**
   * Per frame: rotors turn, air lines drift, squashed pads spring back.
   * @param {number} dt seconds
   */
  update(dt) {
    const d = Math.min(0.1, Math.max(0, dt || 0));
    this.time += d;
    this.toyKit?.view.update(d); // the toy fans' air rises
    for (const e of this.entries.values()) {
      if (e.squash > 0 && e.body) {
        e.squash = Math.max(0, e.squash - d * 4.5);
        // Squash across the face and spread a little along it (no snap: a smooth spring back).
        const s = e.squash * e.squash;
        e.body.scale.set(1 + s * 0.08, 1 - s * 0.38, 1);
        if (e.outline) e.outline.scale.copy(e.body.scale);
      }
      if (e.rotors.length) {
        for (const rot of e.rotors) rot.rotation.y += d * e.spin;
      }
      if (e.streaks && e.root.visible) this._driftStreaks(e, d);
    }
  }

  _driftStreaks(e, d) {
    const st = e.streaks;
    const pos = st.pos;
    for (let i = 0; i < st.seeds.length; i++) {
      const sd = st.seeds[i];
      // A line crosses the whole reach in a time set by the strength only: a big jet looks as lively.
      sd.t += d * 0.55 * st.speed;
      if (sd.t > 1) sd.t -= 1;
      const y0 = st.r + 0.02 + sd.t * st.reach;
      const len = (0.16 + 0.12 * (1 - sd.t)) * Math.min(2.5, Math.max(0.6, st.speed)) * Math.max(1, Math.sqrt(st.reach / 2.6));
      const width = st.mouthW + sd.t * st.reach * st.spread;
      const x = sd.lat * width * 1.4;
      const o = i * 6;
      pos[o] = x;
      pos[o + 1] = y0;
      pos[o + 2] = sd.z;
      pos[o + 3] = x;
      pos[o + 4] = y0 + len;
      pos[o + 5] = sd.z;
    }
    st.geo.attributes.position.needsUpdate = true;
  }

  dispose() {
    for (const e of this.entries.values()) this._dropEntry(e);
    this.entries.clear();
    if (this.ghost) this._dropEntry(this.ghost);
    this.group.parent?.remove(this.group);
  }
}
