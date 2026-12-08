/**
 * The toys of the toy box on the Range, in 3D (server/toybox.py, client/src/toybox.js).
 *
 * - A placed toy has the body of its kind in the Range's materials (client/src/range_look/): a fan
 *   is a steel grate with the blue frame of lift and a low blower, and its rising ribbons show the
 *   reach of its air; a bounce pad is a kicker on an oak trestle, its orange deck slopes down to
 *   the goal: the slope shows where it throws; a mattress is a thick quilted foam mat on a rubber
 *   skirt; a spring is a steel plate with an orange deck on two fat coils: it kicks straight up.
 *   With no look (``?look=off``) each toy keeps the same shape in plain colours.
 * - The ghost: the toy that the pointer holds, in chalk where it may stand and in red where it may
 *   not. While the pointer holds a toy, red strips on the lane show where no toy may stand.
 *
 * A toy's size is its physics' size. Nothing here is text, and nothing changes a contact.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { makeFanGroup, makeRibbonTexture } from "./range_flight_view.js";
import { mesh, roundedBox } from "./range_look/materials.js";
import { MARKS } from "./range_look/palette.js";

const LANE_HALF = 0.8;
const BAD = 0xcf4a2f; // range_look/ui_css.js UI.hurt
const PAD_R = 0.035; // server/room_build.py KINDS pad r

/** The geometry of a placed toy in its own frame (x along the lane from its centre, y up from the floor). */
export function toyShape(toy, spec) {
  const r = spec?.range || {};
  if (toy === "fan") return { radius: Number(r.radius) || 1.4, height: Number(r.height) || 7 };
  if (toy === "pad") {
    const L = Number(r.length) || 1.3;
    const a = Number(r.angle) || -0.5;
    const low = Number(r.low) || 0.04;
    const dy = 0.5 * L * Math.sin(a);
    return { length: L, angle: a, yc: low - dy, tall: low - 2 * dy };
  }
  if (toy === "mattress") {
    const L = Number(r.length) || 2.4;
    const top = (Number(r.core_y) || -0.1) + 0.2 + (Number(r.soft) || 0.38);
    return { length: L, top };
  }
  if (toy === "spring") return { length: Number(r.length) || 0.9, height: Number(r.height) || 0.32, ramp: Number(r.ramp ?? 0.3) || 0 };
  return {};
}

/** A coil spring's centre line: ``turns`` turns of radius ``rad`` from y 0 to y ``h``. */
class Helix extends THREE.Curve {
  constructor(rad, h, turns) {
    super();
    this.rad = rad;
    this.h = h;
    this.turns = turns;
  }

  getPoint(t, out = new THREE.Vector3()) {
    const a = 2 * Math.PI * this.turns * t;
    return out.set(this.rad * Math.cos(a), this.h * t, this.rad * Math.sin(a));
  }
}

export class ToyboxView {
  /** @param {import("./range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "toybox";
    view.group.add(this.group);
    this.box = null;
    this.placed = new Map(); // id -> {toy, x, obj}
    this.ghost = null;
    this.ghostKey = "";
    this.zones = new THREE.Group();
    this.zones.visible = false;
    this.group.add(this.zones);
    this._zonesKey = "";
    this._ribbonTex = view.flight?._ribbonTex || null; // made on the first fan (a canvas texture)
    this._fans = [];
    this._time = 0;
    this._plainMats = null;
  }

  setBox(box) {
    this.box = box;
  }

  get look() {
    return this.view.look || null;
  }

  _plain() {
    if (this._plainMats) return this._plainMats;
    const m = (color, rough = 0.6, metal = 0) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });
    this._plainMats = {
      iron: m(0x343c47, 0.5, 0.5),
      steel: m(0x596675, 0.36, 0.7),
      air: m(0x2f6076, 0.34, 0.25),
      rubber: m(0x2b3038, 0.55),
      pad: m(0xf47a1c, 0.4),
      timber: m(0x7d5230, 0.7),
      wood: m(0x9a6a3c, 0.72),
      concrete: m(0xb3b0a8, 0.9),
      foam: m(0xdba9bb, 0.82),
      cream: m(0xe4dcc6, 0.6),
    };
    return this._plainMats;
  }

  _mats() {
    const lk = this.look;
    if (!lk) return this._plain();
    const m = lk.flight.m;
    if (!m.foam) m.foam = lk.rigs.mat("foam");
    return m;
  }

  // ---- The bodies of the toys ---------------------------------------------------

  _fan(shape, ghost) {
    const g = new THREE.Group();
    if (!this._ribbonTex) this._ribbonTex = makeRibbonTexture();
    const air = makeFanGroup(shape.radius, shape.height, this._ribbonTex);
    air.traverse((o) => {
      if (o.isMesh) o.userData.ownMat = true; // a fan's air has materials of its own
    });
    if (!ghost) {
      g.add(this._fanBody(shape.radius));
      // This body replaces the plain grate; the ribbons and the faint column stay: they are the wind
      const keep = new Set((air.userData.ribbons || []).map((r) => r.mesh));
      for (const ch of air.children) if (!keep.has(ch) && !ch.material?.transparent) ch.visible = false;
    }
    g.add(air);
    this._fans.push(air);
    g.userData.air = air;
    return g;
  }

  /**
   * A toy fan's body: a steel grate flush with the lane in a frame of the blue of lift, and one low
   * blower behind the lane with its duct. Small and flat: the course fan's three tall drums and
   * masts read as a wall at this size (round 1 of the pictures), and Boop must see the way over it.
   */
  _fanBody(R) {
    const g = new THREE.Group();
    const m = this._mats();
    const add = (geo, mat, x, y, z, opts) => {
      const o = mesh(geo, mat, opts);
      o.position.set(x, y, z);
      g.add(o);
      return o;
    };
    add(roundedBox(2 * R, 0.03, 1.5, 0.008, 1), m.iron, 0, 0, 0);
    const nb = Math.max(4, Math.round((2 * R) / 0.35));
    for (let i = 0; i <= nb; i++) add(roundedBox(0.05, 0.02, 1.44, 0.006, 1), m.steel, -R + (2 * R * i) / nb, 0.02, 0);
    for (const z of [-LANE_HALF, LANE_HALF]) add(roundedBox(2 * R + 0.24, 0.08, 0.12, 0.025, 2), m.air, 0, 0.02, z);
    for (const sx of [-1, 1]) add(roundedBox(0.16, 0.06, 1.72, 0.02, 2), m.air, sx * (R + 0.04), 0.02, 0);
    // The blower: a low drum lying along the lane behind it, and its duct to the grate
    const zd = -(LANE_HALF + 0.42);
    const drum = new THREE.CylinderGeometry(0.26, 0.26, 1.2 * R, 28);
    drum.rotateZ(0.5 * Math.PI);
    add(drum, m.air, 0, 0.2, zd);
    for (const sx of [-1, 1]) {
      const cap = new THREE.CylinderGeometry(0.29, 0.29, 0.08, 28);
      cap.rotateZ(0.5 * Math.PI);
      add(cap, m.steel, sx * 0.6 * R, 0.2, zd);
    }
    add(roundedBox(0.9 * R, 0.16, 0.34, 0.03, 1), m.iron, 0, 0.08, -(LANE_HALF + 0.12));
    return g;
  }

  _pad(shape) {
    const g = new THREE.Group();
    const pc = { kind: "pad", pos: [0, shape.yc], angle: shape.angle, length: shape.length, r: PAD_R, params: { ramp: true } };
    const m = this._mats();
    if (this.look) {
      const out = { rubber: [], pad: [], wood: [], concrete: [], timber: [], steel: [] };
      this.look.flight._fieldPiece(pc, out);
      for (const name of Object.keys(out)) this.look.flight._pack(g, m[name], out[name]);
      return g;
    }
    const deck = new THREE.Group();
    deck.position.set(0, shape.yc, 0);
    deck.rotation.z = shape.angle;
    deck.add(mesh(roundedBox(shape.length, 2 * PAD_R, 0.95, 0.012, 1), m.rubber));
    const top = mesh(roundedBox(shape.length - 0.08, 0.05, 0.9, 0.014, 2), m.pad);
    top.position.y = PAD_R + 0.015;
    deck.add(top);
    g.add(deck);
    g.add(this._wedge(shape, m.timber));
    return g;
  }

  /** The solid under a pad's deck: a wedge from the floor to the deck (the plain look and the ghost). */
  _wedge(shape, mat) {
    const hx = 0.5 * shape.length * Math.cos(shape.angle);
    const s = new THREE.Shape();
    const under = (x) => shape.yc + Math.tan(shape.angle) * x - PAD_R;
    s.moveTo(-hx, 0);
    s.lineTo(hx, 0);
    s.lineTo(hx, Math.max(0.01, under(hx)));
    s.lineTo(-hx, under(-hx));
    s.closePath();
    const geo = new THREE.ExtrudeGeometry(s, { depth: 0.9, bevelEnabled: false }).translate(0, 0, -0.45);
    return mesh(geo, mat);
  }

  _mattress(shape) {
    const g = new THREE.Group();
    const m = this._mats();
    const L = shape.length + 0.2;
    const top = shape.top;
    const skirt = mesh(roundedBox(L + 0.1, 0.08, 1.2, 0.025, 1), m.rubber);
    skirt.position.y = 0.04;
    g.add(skirt);
    // Two thick pillows side by side, quilted by their rounded edges: a crash mat reads at once
    const n = 2;
    const w = L / n;
    // Not as deep as the lane, and its top 6 cm under the soft face: Boop lies on it in the view, not
    // behind its front edge (round 1 of the pictures)
    const vt = top - 0.06;
    for (let i = 0; i < n; i++) {
      const p = mesh(roundedBox(w - 0.04, vt - 0.07, 1.1, Math.min(0.14, 0.4 * (vt - 0.07)), 3), m.foam);
      p.position.set(-0.5 * L + (i + 0.5) * w, 0.07 + 0.5 * (vt - 0.07), 0);
      g.add(p);
    }
    const piping = [];
    for (const z of [-0.46, 0.46]) {
      const t = mesh(roundedBox(L - 0.2, 0.025, 0.05, 0.01, 1), m.cream, { cast: false });
      t.position.set(0, vt - 0.02, z);
      piping.push(t);
    }
    g.add(...piping);
    return g;
  }

  /**
   * A spring: a rubber foot on the lane, two fat steel coils and a steel plate with the orange deck
   * of a bounce on top (orange throws). The deck's top is the contact's top. On the Range a rubber
   * ramp at each end goes from the lane up to the plate (``shape.ramp``: its length; the room: 0).
   */
  _spring(shape) {
    const g = new THREE.Group();
    const m = this._mats();
    const L = shape.length;
    const h = shape.height;
    const foot = mesh(roundedBox(L + 0.06, 0.04, 0.9, 0.012, 1), m.rubber);
    foot.position.y = 0.02;
    g.add(foot);
    const plateY = h - 0.05;
    for (const x of [-0.25 * L, 0.25 * L]) {
      const coil = mesh(new THREE.TubeGeometry(new Helix(0.13, plateY - 0.04, 4.5), 90, 0.022, 8, false), m.steel);
      coil.position.set(x, 0.04, 0);
      g.add(coil);
    }
    const plate = mesh(roundedBox(L, 0.05, 0.86, 0.012, 1), m.steel);
    plate.position.y = plateY;
    g.add(plate);
    const deck = mesh(roundedBox(L - 0.08, 0.025, 0.78, 0.01, 1), m.pad);
    deck.position.y = h - 0.0125;
    g.add(deck);
    g.userData.deck = deck; // a spent spring's deck goes dark (setSpent)
    const R = Number(shape.ramp) || 0;
    if (R > 0) {
      for (const side of [-1, 1]) {
        const s = new THREE.Shape();
        s.moveTo(0, 0);
        s.lineTo(R, 0);
        s.lineTo(R, plateY - 0.02);
        s.closePath();
        const geo = new THREE.ExtrudeGeometry(s, { depth: 0.86, bevelEnabled: false }).translate(-R, 0, -0.43);
        const ramp = mesh(geo, m.rubber);
        ramp.position.x = -0.5 * L;
        if (side > 0) {
          ramp.scale.x = -1;
          ramp.position.x = 0.5 * L;
        }
        g.add(ramp);
      }
    }
    return g;
  }

  _body(toy, ghost = false) {
    const spec = this.box?.toys?.[toy];
    const shape = toyShape(toy, spec);
    if (toy === "fan") return this._fan(shape, ghost);
    if (toy === "pad") return ghost ? this._ghostPad(shape) : this._pad(shape);
    if (toy === "mattress") return this._mattress(shape);
    if (toy === "spring") return this._spring(shape);
    return new THREE.Group();
  }

  /**
   * A toy of the play room (client/src/room_pieces.js): the Range toy's body in Range units. The
   * caller scales it by the room scale. ``opts.range`` replaces numbers of the toy's Range shape,
   * ``opts.shape`` numbers of the shape itself. ``opts.lift``: the height of a fan's housing (the
   * room fan's contact shape stands over the floor, so its grate sits on a plinth).
   */
  roomBody(toy, opts = {}) {
    const spec = this.box?.toys?.[toy];
    const shape = { ...toyShape(toy, { range: { ...(spec?.range || {}), ...(opts.range || {}) } }), ...(opts.shape || {}) };
    const ghost = Boolean(opts.ghost);
    if (toy === "fan") {
      const g = this._fan(shape, ghost);
      const lift = Number(opts.lift) || 0;
      if (lift > 0) {
        for (const ch of g.children) ch.position.y += lift;
        const plinth = mesh(roundedBox(2 * shape.radius + 0.3, lift, 1.5, Math.min(0.03, 0.3 * lift), 1), this._mats().iron);
        plinth.position.y = 0.5 * lift;
        g.add(plinth);
      }
      return g;
    }
    if (toy === "pad") return ghost ? this._ghostPad(shape) : this._pad(shape);
    if (toy === "mattress") return this._mattress(shape);
    if (toy === "spring") return this._spring(shape);
    return new THREE.Group();
  }

  /** Let go of a body that ``roomBody`` made (its geometry, its own materials, its air). */
  release(obj) {
    obj.parent?.remove(obj);
    this._drop(obj);
  }

  _ghostPad(shape) {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color: MARKS.chalk });
    g.add(this._wedge(shape, mat));
    const deck = new THREE.Mesh(roundedBox(shape.length, 0.1, 0.95, 0.02, 1), mat);
    deck.position.set(0, shape.yc + 0.02, 0);
    deck.rotation.z = shape.angle;
    g.add(deck);
    return g;
  }

  // ---- The placed toys --------------------------------------------------------------

  /** The build of the stage: ``pieces`` [{id, toy, x}] in rig x. ``rigX``/``rigY``: the rig's origin. */
  setBuild(pieces, rigX, rigY, hideId = null) {
    const seen = new Set();
    for (const p of pieces || []) {
      seen.add(p.id);
      let e = this.placed.get(p.id);
      if (!e || e.toy !== p.toy) {
        if (e) this._drop(e.obj);
        e = { toy: p.toy, x: p.x, obj: this._body(p.toy) };
        this.group.add(e.obj);
        this.placed.set(p.id, e);
      }
      e.x = p.x;
      e.obj.position.set(rigX + Number(p.x), rigY, 0);
      e.obj.visible = p.id !== hideId;
    }
    for (const [id, e] of this.placed) {
      if (!seen.has(id)) {
        this._drop(e.obj);
        this.placed.delete(id);
      }
    }
  }

  /**
   * The springs that fired in this run (SCENE.range.toybox.spent: toy ids). A spring fires once in
   * a run: its orange deck (orange throws) goes dark rubber until the next launch.
   */
  setSpent(ids) {
    const spent = new Set(ids || []);
    const m = this._mats();
    for (const [id, e] of this.placed) {
      const deck = e.obj.userData?.deck;
      if (deck) deck.material = spent.has(id) ? m.rubber : m.pad;
    }
  }

  _drop(obj) {
    this.group.remove(obj);
    const air = obj.userData?.air;
    if (air) this._fans = this._fans.filter((f) => f !== air);
    obj.traverse((o) => {
      o.geometry?.dispose?.();
      // The look's materials are shared: only a ghost's own materials go
      if (o.userData?.ownMat) {
        o.material?.map?.dispose?.();
        o.material?.dispose?.();
      }
    });
  }

  clear() {
    for (const e of this.placed.values()) this._drop(e.obj);
    this.placed.clear();
    this.setGhost(null);
    this.setZones(null);
  }

  // ---- The ghost and the no-place strips ----------------------------------------------

  /** The toy that the pointer holds: {toy, x, ok} (rig x) or null. */
  setGhost(g, rigX = 0, rigY = 0) {
    if (!g) {
      if (this.ghost) {
        this._drop(this.ghost);
        this.ghost = null;
        this.ghostKey = "";
      }
      return;
    }
    if (this.ghostKey !== g.toy) {
      if (this.ghost) this._drop(this.ghost);
      this.ghost = this._body(g.toy, true);
      this.ghost.traverse((o) => {
        if (!o.isMesh) return;
        const own = new THREE.MeshBasicMaterial({
          color: MARKS.chalk,
          map: o.material?.map || null,
          transparent: true,
          opacity: o.material?.transparent ? Math.min(0.5, (o.material.opacity || 0.4) + 0.1) : 0.42,
          depthWrite: false,
          side: THREE.DoubleSide,
        });
        o.material = own;
        o.userData.ownMat = true;
        o.castShadow = false;
        o.receiveShadow = false;
        o.renderOrder = 5;
      });
      this.group.add(this.ghost);
      this.ghostKey = g.toy;
    }
    this.ghost.position.set(rigX + Number(g.x), rigY + 0.005, 0.02);
    const col = g.ok ? MARKS.chalk : BAD;
    this.ghost.traverse((o) => {
      if (o.isMesh && o.material?.color) o.material.color.setHex(col);
    });
  }

  /** The red strips where no toy may stand ([[x0, x1], ...] in rig x, and the course's ends), or null. */
  setZones(rules, rigX = 0, rigY = 0, x0 = -6, x1 = 40) {
    if (!rules) {
      this.zones.visible = false;
      return;
    }
    const key = `${JSON.stringify(rules.no_place)}|${rules.x_min}|${rules.x_max}|${rigX}|${rigY}`;
    if (key !== this._zonesKey) {
      this._zonesKey = key;
      for (const ch of this.zones.children.slice()) {
        this.zones.remove(ch);
        ch.geometry.dispose();
      }
      const spans = [...(rules.no_place || [])];
      spans.push([Number(rules.x_max), Math.max(Number(rules.x_max) + 1, x1)]);
      spans.push([Math.min(x0, Number(rules.x_min) - 1), Number(rules.x_min)]);
      if (!this._zoneMat) {
        this._zoneMat = new THREE.MeshBasicMaterial({ color: BAD, transparent: true, opacity: 0.34, depthWrite: false });
      }
      for (const [a, b] of spans) {
        if (!(b > a)) continue;
        const m = new THREE.Mesh(new THREE.PlaneGeometry(b - a, 2 * LANE_HALF), this._zoneMat);
        m.rotation.x = -0.5 * Math.PI;
        m.position.set(rigX + 0.5 * (a + b), rigY + 0.012, 0);
        m.renderOrder = 4;
        this.zones.add(m);
      }
    }
    this.zones.visible = true;
  }

  /** Each frame while the Range shows: the fans' air rises. */
  update(dt) {
    this._time += Math.max(0, Math.min(0.1, dt || 0));
    for (const fg of this._fans) {
      for (const rb of fg.userData.ribbons || []) rb.mat.map.offset.y = -(this._time * rb.speed + rb.phase);
    }
  }

  stats() {
    return { placed: this.placed.size, ghost: this.ghostKey || null, zones: this.zones.visible ? this.zones.children.length : 0 };
  }
}
