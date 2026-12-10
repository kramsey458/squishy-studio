/**
 * The toys that Boop wears, in 3D: the balloon bundle and the rocket (server/toybox.py BodyToys).
 *
 * - The balloons: five balloons in the blue of lift on strings from his right hand. The bundle
 *   trails behind the hand and sways. When the bundle pops, the balloons burst into shreds that fall.
 * - The rocket: a cream tube with steel fins on his back, along his body (pelvis to head). Four lamp
 *   rings on the tube are its fuel: they go dark from the top as the fuel burns, and the last one
 *   blinks when the fuel is low. While it burns, a flame comes out of its tail (a bigger flame for a
 *   bigger booster). A toy rocket falls off when its fuel ends. The booster of the kit stays on, dark.
 *
 * The same view serves the Range and the play room: the caller gives the world centre of each
 * surface part each frame. Nothing here is text, and nothing changes a contact.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { MATERIALS } from "./range_look/palette.js";
import { mesh, roundedBox } from "./range_look/materials.js";

const LIFT_BLUES = [0x4aa3ea, 0x7fb1c2, 0x2f6076, 0x4aa3ea, 0x9fd6f2]; // the fan's blue of lift
const N_BALLOONS = 5;
const STRING_M = 0.75; // from the hand to the bundle
const SHREDS = 14;

function std(tri, opts = {}) {
  return new THREE.MeshStandardMaterial({ color: tri.base ?? tri, roughness: tri.rough ?? 0.5, metalness: tri.metal ?? 0, ...opts });
}

export class BodyToysView {
  /** ``parent``: a three.js group in world units. ``scale``: the size of the toys against the Range's. */
  constructor(parent, scale = 1) {
    this.root = new THREE.Group();
    this.root.name = "body-toys";
    parent.add(this.root);
    this.scale = scale;
    this.state = { balloons: "", rocket: "", popped: 0, burns: 0 };
    this._seen = null; // {popped, burns} at the last state
    this._bundle = null; // the bundle's world point (it trails)
    this._bundleV = new THREE.Vector3();
    this._time = 0;
    this._popT = -1;
    this._mats = {
      balloons: LIFT_BLUES.map((c) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.28, metalness: 0.05 })),
      string: new THREE.LineBasicMaterial({ color: 0xe4dcc6 }),
      cream: std(MATERIALS.cream),
      oxide: std(MATERIALS.oxide),
      steel: std(MATERIALS.steel),
      // Plain blending: an added flame goes white on the room's pale wall
      flame: new THREE.MeshBasicMaterial({ color: 0xf47a1c, transparent: true, opacity: 0.88, depthWrite: false }),
      core: new THREE.MeshBasicMaterial({ color: 0xffd25e, transparent: true, opacity: 0.95, depthWrite: false }),
      lampOn: new THREE.MeshBasicMaterial({ color: 0xffc23a }),
      lampLow: new THREE.MeshBasicMaterial({ color: 0xff5a32 }),
      lampOff: std({ base: 0x3b3431, rough: 0.7 }), // a dark ring: no fuel there
    };
    this.fuel = 1; // the rocket's fuel share (setFuel), 1 when nothing says
    this.tier = 1; // the booster tier: the flame's size
    this.drawn = 1; // his drawn size against his true size (the Far Field draws him bigger)
    this._buildBalloons();
    this._buildRocket();
    this._buildShreds();
  }

  _buildBalloons() {
    const g = new THREE.Group();
    g.visible = false;
    this.balloons = g;
    this.balloonMeshes = [];
    const geo = new THREE.SphereGeometry(0.17, 20, 14);
    geo.scale(1, 1.2, 1);
    const knot = new THREE.ConeGeometry(0.03, 0.05, 8);
    knot.translate(0, -0.22, 0);
    for (let i = 0; i < N_BALLOONS; i++) {
      const b = new THREE.Group();
      b.add(mesh(geo, this._mats.balloons[i]));
      b.add(mesh(knot, this._mats.balloons[i], { cast: false }));
      g.add(b);
      this.balloonMeshes.push(b);
    }
    // The strings: one line from the hand to each knot (2 points each)
    const sg = new THREE.BufferGeometry();
    sg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(N_BALLOONS * 6), 3));
    this.strings = new THREE.LineSegments(sg, this._mats.string);
    this.strings.frustumCulled = false;
    g.add(this.strings);
    // The places of the balloons in the bundle (fixed: the same bundle each time)
    this._offsets = [
      [0, 0.26, 0],
      [-0.2, 0.12, 0.08],
      [0.2, 0.14, -0.06],
      [-0.1, -0.06, -0.12],
      [0.12, -0.04, 0.12],
    ];
    this.root.add(g);
  }

  _buildRocket() {
    const g = new THREE.Group();
    g.visible = false;
    this.rocket = g;
    const m = this._mats;
    const tube = new THREE.CylinderGeometry(0.075, 0.075, 0.46, 18);
    g.add(mesh(tube, m.cream));
    const nose = new THREE.ConeGeometry(0.075, 0.16, 18);
    nose.translate(0, 0.31, 0);
    g.add(mesh(nose, m.oxide));
    // The fuel lamps: four rings, the top one first to go dark
    this.lamps = [];
    for (const y of [0.165, 0.055, -0.055, -0.165]) {
      const band = mesh(new THREE.CylinderGeometry(0.081, 0.081, 0.045, 18), m.lampOn, { cast: false });
      band.position.y = y;
      g.add(band);
      this.lamps.push(band);
    }
    const nozzle = new THREE.CylinderGeometry(0.05, 0.075, 0.08, 14);
    nozzle.translate(0, -0.27, 0);
    g.add(mesh(nozzle, m.steel));
    for (let k = 0; k < 3; k++) {
      const fin = mesh(roundedBox(0.012, 0.16, 0.12, 0.004, 1), m.steel);
      const a = (k * 2 * Math.PI) / 3 + 0.5;
      fin.position.set(0.1 * Math.cos(a), -0.17, 0.1 * Math.sin(a));
      fin.rotation.y = -a;
      g.add(fin);
    }
    // The flame: an outer cone and a hot core, out of the tail
    const flame = new THREE.Group();
    const outer = new THREE.ConeGeometry(0.075, 0.5, 14, 1, true);
    outer.rotateX(Math.PI);
    outer.translate(0, -0.56, 0);
    const inner = new THREE.ConeGeometry(0.04, 0.3, 12, 1, true);
    inner.rotateX(Math.PI);
    inner.translate(0, -0.46, 0);
    flame.add(mesh(outer, m.flame, { cast: false, receive: false }));
    const hot = mesh(inner, m.core, { cast: false, receive: false });
    hot.renderOrder = 1; // the hot core shows through the outer flame
    flame.add(hot);
    flame.visible = false;
    g.add(flame);
    this.flame = flame;
    this.root.add(g);
  }

  /** His drawn size against his true size: the toys grow with him, or they hide inside his body. */
  setDrawnSize(g) {
    this.drawn = Number.isFinite(g) && g > 0 ? g : 1;
  }

  /** The fuel of the rocket on his back now (0..1) and the booster tier (1..3: the flame's size). */
  setFuel(fuel, tier = 1) {
    this.fuel = Math.max(0, Math.min(1, Number(fuel)));
    if (!Number.isFinite(this.fuel)) this.fuel = 1;
    this.tier = Math.max(1, Math.min(3, Number(tier) || 1));
  }

  _buildShreds() {
    const g = new THREE.Group();
    g.visible = false;
    this.shreds = [];
    const geo = new THREE.PlaneGeometry(0.07, 0.05);
    for (let i = 0; i < SHREDS; i++) {
      const s = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: LIFT_BLUES[i % LIFT_BLUES.length], roughness: 0.4, side: THREE.DoubleSide, transparent: true }));
      g.add(s);
      this.shreds.push({ mesh: s, v: new THREE.Vector3(), spin: new THREE.Vector3() });
    }
    this.shredGroup = g;
    this.root.add(g);
  }

  /**
   * The toys on Boop now (SCENE ... toybox.body): {balloons: "lift"|"", rocket: ""|"ready"|"burn",
   * popped, burns}. Returns the events since the last state: {pop, burn} for the sounds.
   */
  setState(st) {
    const s = st || { balloons: "", rocket: "", popped: 0, burns: 0 };
    const ev = { pop: false, burn: false };
    if (this._seen) {
      ev.pop = Number(s.popped || 0) > this._seen.popped;
      ev.burn = Number(s.burns || 0) > this._seen.burns;
    }
    this._seen = { popped: Number(s.popped || 0), burns: Number(s.burns || 0) };
    if (ev.pop && this.balloons.visible) this._startPop();
    if (s.balloons !== "lift") this._bundle = null;
    this.state = { ...s };
    return ev;
  }

  _startPop() {
    this._popT = 0;
    this.shredGroup.visible = true;
    const c = this._bundle || new THREE.Vector3();
    let k = 0;
    for (const sh of this.shreds) {
      // Fixed spread (no random numbers: the same pop each time)
      const a = (k * 2.399) % (2 * Math.PI);
      const up = 0.4 + 0.6 * ((k * 0.618) % 1);
      sh.mesh.position.set(c.x + 0.12 * Math.cos(a), c.y + 0.1 * up, c.z + 0.12 * Math.sin(a));
      sh.v.set(2.2 * Math.cos(a), 1.6 * up, 1.4 * Math.sin(a)).multiplyScalar(this.scale);
      sh.spin.set(7 * Math.cos(3 * a), 9 * up, 5 * Math.sin(2 * a));
      sh.mesh.material.opacity = 1;
      sh.mesh.scale.setScalar(this.scale);
      k += 1;
    }
  }

  /** Hide all (the Range or the room goes away). */
  hide() {
    this.balloons.visible = false;
    this.rocket.visible = false;
    this.shredGroup.visible = false;
    this._bundle = null;
  }

  /**
   * Each frame. ``centre(i)``: the world centre of surface part i (0 head, 1 torso, 2 pelvis, 3 arm_l,
   * 4 arm_r), or null when Boop is not there. ``ceil``: the room's top (y), or null: the bundle
   * stays under it and spreads out along it.
   */
  update(dt, centre, ceil = null) {
    const d = Math.max(0, Math.min(0.1, dt || 0));
    this._time += d;
    const head = centre?.(0);
    const torso = centre?.(1);
    const pelvis = centre?.(2);
    const arm = centre?.(4);
    const there = Boolean(head && torso && pelvis && arm);
    const k = this.scale * this.drawn;
    // The balloons: from the hand (beyond the arm's centre), the bundle trails and sways
    const lift = there && this.state.balloons === "lift";
    this.balloons.visible = lift;
    if (lift) {
      const hand = new THREE.Vector3(arm[0] + 0.6 * (arm[0] - torso[0]), arm[1] + 0.6 * (arm[1] - torso[1]), arm[2] + 0.1 * k);
      const want = new THREE.Vector3(hand.x, hand.y + STRING_M * k, hand.z);
      const top = Number.isFinite(ceil) ? ceil - 0.5 * k : Infinity;
      if (want.y > top) {
        // Under a ceiling the bundle lies to the side of the hand (the strings keep their length)
        const dy = Math.max(0.05 * k, top - hand.y);
        want.y = hand.y + dy;
        want.x = hand.x - Math.sqrt(Math.max(0, (STRING_M * k) ** 2 - dy * dy));
      }
      if (!this._bundle) {
        this._bundle = want.clone();
        this._bundleV.set(0, 0, 0);
      }
      // A soft spring to the place over the hand: the bundle lags behind a fast hand
      const acc = want.clone().sub(this._bundle).multiplyScalar(40).addScaledVector(this._bundleV, -7);
      this._bundleV.addScaledVector(acc, d);
      this._bundle.addScaledVector(this._bundleV, d);
      const off = this._bundle.clone().sub(hand);
      const far = STRING_M * k * 1.15;
      if (off.length() > far) this._bundle.copy(hand).addScaledVector(off.normalize(), far);
      if (this._bundle.y > top) this._bundle.y = top;
      const pos = this.strings.geometry.attributes.position;
      for (let i = 0; i < N_BALLOONS; i++) {
        const o = this._offsets[i];
        const sway = 0.03 * Math.sin(1.7 * this._time + 1.3 * i);
        const b = this.balloonMeshes[i];
        b.position.set(this._bundle.x + (o[0] + sway) * k, this._bundle.y + o[1] * k, this._bundle.z + o[2] * k);
        b.scale.setScalar(k);
        b.rotation.z = 0.5 * o[0] + sway;
        pos.setXYZ(2 * i, hand.x, hand.y, hand.z);
        pos.setXYZ(2 * i + 1, b.position.x, b.position.y - 0.22 * k, b.position.z);
      }
      pos.needsUpdate = true;
    }
    // The pop's shreds fall and fade
    if (this._popT >= 0) {
      this._popT += d;
      const t = this._popT;
      for (const sh of this.shreds) {
        sh.v.y -= 9.8 * k * d;
        sh.v.multiplyScalar(Math.exp(-2.5 * d));
        sh.mesh.position.addScaledVector(sh.v, d);
        sh.mesh.rotation.x += sh.spin.x * d;
        sh.mesh.rotation.y += sh.spin.y * d;
        sh.mesh.rotation.z += sh.spin.z * d;
        sh.mesh.material.opacity = Math.max(0, 1 - t / 0.9);
      }
      if (t > 0.9) {
        this._popT = -1;
        this.shredGroup.visible = false;
      }
    }
    // The rocket: on his back, along pelvis -> head. His back is away from his belly: from the arms
    // (left) and the line pelvis -> head (up), the front is left x up. Belly down in a glide, the
    // rocket sits on top of him and shows. With no arm to read, it sits behind him (from the camera).
    const r = this.state.rocket;
    this.rocket.visible = there && (r === "ready" || r === "burn" || r === "empty");
    if (this.rocket.visible) {
      const up = new THREE.Vector3(head[0] - pelvis[0], head[1] - pelvis[1], head[2] - pelvis[2]);
      if (up.lengthSq() < 1e-8) up.set(0, 1, 0);
      up.normalize();
      this.rocket.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), up);
      const armL = centre?.(3);
      const back = new THREE.Vector3(0, 0, -1);
      if (armL) {
        const left = new THREE.Vector3(armL[0] - arm[0], armL[1] - arm[1], armL[2] - arm[2]);
        const front = left.cross(up);
        if (front.lengthSq() > 1e-6) back.copy(front.normalize().negate());
      }
      this.rocket.position.set(torso[0] + 0.17 * k * back.x, torso[1] + 0.17 * k * back.y, torso[2] + 0.17 * k * back.z);
      this.rocket.scale.setScalar(k);
      const burn = r === "burn";
      this.flame.visible = burn;
      if (burn) {
        const f = 1 + 0.18 * Math.sin(53 * this._time) + 0.1 * Math.sin(31 * this._time + 1);
        const big = 1 + 0.3 * (this.tier - 1);
        this.flame.scale.set(big, f * big, big);
      }
      // The fuel lamps: lit from the bottom up to the fuel's level, the last one red and blinking when low
      const fuel = r === "empty" ? 0 : this.fuel;
      const lit = Math.ceil(fuel * 4 - 1e-6);
      const low = fuel > 0 && fuel < 0.25;
      const blink = low && Math.sin(this._time * 2 * Math.PI * 2.5) < 0;
      for (let i = 0; i < 4; i++) {
        const on = 3 - i < lit && !(low && blink);
        this.lamps[i].material = on ? (low ? this._mats.lampLow : this._mats.lampOn) : this._mats.lampOff;
      }
    }
  }

  stats() {
    return {
      balloons: this.balloons.visible,
      rocket: this.rocket.visible,
      flame: this.rocket.visible && this.flame.visible,
      shreds: this.shredGroup.visible,
    };
  }
}
