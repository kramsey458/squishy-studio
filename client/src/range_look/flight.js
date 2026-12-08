/**
 * The Range's look: the flight pieces of the long courses (client/src/range_flight_view.js).
 *
 * The flight view draws its pieces as plain blocks, and it leaves their dress to the look. This
 * module reads what the flight view built (``view.flight``) and gives each piece a body in the
 * Range's materials:
 *
 * - An updraft fan: a flush steel grate in the lane with a frame in the blue of lift, and three
 *   blower drums behind the lane. The flight view's rising ribbons stay: they are the wind.
 * - A skip cushion: a quilted teal mat on a rubber skirt.
 * - A bounce pad and a kicker: the pad of the stages (rubber, with the orange top). A kicker
 *   stands on an oak trestle.
 * - The viaduct: the flight view's one arch becomes a gate in a line of brick arches.
 * - The fan's beacon: a wind sock on a mast.
 * - The glide suit: a sail with battens and a spar, canvas on the first tier and blue on the
 *   second.
 * - The lane past the world's deck (the Open Field): the world's own lane and kerbs.
 *
 * Each kind keeps its own colour in each place (palette.js FLIGHT_TONES): blue lifts, teal skips,
 * orange bounces. The look hides the plain blocks and never moves or removes them, so the flight
 * view's own code stays as it is. A piece of the dress is as large as the physics of its piece:
 * the look changes no contact.
 *
 * The camera of a long course shows 60 to 80 m of the course: one metre is about 25 pixels. The
 * dress is thus made of large shapes. Small detail is not worth its triangles there.
 */

import * as THREE from "../../vendor/three/three.module.min.js";
import { mesh, roundedBox, roundedCylinder, setTones } from "./materials.js";
import { FLIGHT_TONES } from "./palette.js";

const SHOULDER = -0.07; // the ground behind the lane lies this far under the lane's top (world.js GROUND_DROP)
const LANE_HALF = 0.8; // world.js LANE_HALF_Z
const PAD_DEPTH = 0.95; // range_flight_view.js: a pad's depth across the lane
const FIELD_SLOTS = 5; // range_flight_view.js FIELD_POOL

// The sail is thin cloth: the sun comes through it, and its shade side is never darker than its
// shade tone. Round d2: its underside, the side that the player sees, was near black in the green
// light from the grass, and the cloth's colour is the sign of the suit's tier.
const SAIL_GLSL = `{
  vec3 lookFn = normalize(cross(dFdx(vLookWp), dFdy(vLookWp)));
  if (dot(lookFn, cameraPosition - vLookWp) < 0.0) lookFn = -lookFn;
  float lookThru = max(0.0, dot(-lookFn, uLookSunDir));
  gl_FragColor.rgb += uToneBase * uLookSunCol * (0.55 * lookThru);
  gl_FragColor.rgb = max(gl_FragColor.rgb, uToneShade * 0.9);
}`;

const at = (g, x, y, z) => g.translate(x, y, z);

/** One geometry from many (position, normal, uv): a piece is one draw for each material. */
export function mergeParts(geos) {
  const parts = geos.map((g) => (g.index ? g.toNonIndexed() : g));
  let n = 0;
  for (const g of parts) n += g.attributes.position.count;
  const pos = new Float32Array(3 * n);
  const nor = new Float32Array(3 * n);
  const uv = new Float32Array(2 * n);
  let o = 0;
  for (const g of parts) {
    const c = g.attributes.position.count;
    pos.set(g.attributes.position.array.subarray(0, 3 * c), 3 * o);
    if (g.attributes.normal) nor.set(g.attributes.normal.array.subarray(0, 3 * c), 3 * o);
    if (g.attributes.uv) uv.set(g.attributes.uv.array.subarray(0, 2 * c), 2 * o);
    o += c;
  }
  for (const g of geos) g.dispose();
  for (const g of parts) g.dispose();
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  out.setAttribute("normal", new THREE.BufferAttribute(nor, 3));
  out.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  return out;
}

/** The mirror of a geometry across z = 0, with its faces turned the right way (not indexed). */
function mirrorZ(src) {
  const g = (src.index ? src.toNonIndexed() : src.clone()).scale(1, 1, -1);
  for (const name of ["position", "normal", "uv"]) {
    const a = g.attributes[name];
    if (!a) continue;
    const n = a.itemSize;
    const arr = a.array;
    for (let i = 0; i + 3 * n <= arr.length; i += 3 * n) {
      for (let k = 0; k < n; k++) {
        const t = arr[i + n + k];
        arr[i + n + k] = arr[i + 2 * n + k];
        arr[i + 2 * n + k] = t;
      }
    }
    a.needsUpdate = true;
  }
  return g;
}

/** A beam of ``w`` x ``d`` from (x0, y0) to (x1, y1) at the depth ``z``. */
function beam(x0, y0, x1, y1, w, d, z) {
  const g = roundedBox(Math.hypot(x1 - x0, y1 - y0) + w, w, d, Math.min(0.015, 0.3 * w), 1);
  g.rotateZ(Math.atan2(y1 - y0, x1 - x0));
  return at(g, 0.5 * (x0 + x1), 0.5 * (y0 + y1), z);
}

/**
 * The outline of the viaduct's wall for a gate of ``width`` x ``height`` (m): the gate's opening
 * and ``sides`` lower arches on each side. Pure numbers, for the builder and its test.
 */
export function viaductPlan(width, height, sides = 4) {
  const half = 0.5 * width; // the gate block's half width
  const a = 0.28 * width; // an opening's half width
  const pier = half - a;
  const pitch = 2 * a + pier;
  const sideTop = 0.79 * height;
  const openings = [{ x: 0, spring: 0.56 * height, top: 0.56 * height + a }];
  for (let k = 0; k < sides; k++) {
    for (const sg of [-1, 1]) openings.push({ x: sg * (half + a + k * pitch), spring: 0.4 * height, top: 0.4 * height + a });
  }
  return { half, a, pier, pitch, sideTop, top: height, end: half + sides * pitch, openings };
}

/** The four corners of a kicker's cheek and the height of the deck's underside (pure numbers). */
export function kickerPlan(pos, angle, length, r) {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const ax = pos[0] - 0.5 * length * c;
  const ay = pos[1] - 0.5 * length * s;
  const bx = pos[0] + 0.5 * length * c;
  const by = pos[1] + 0.5 * length * s;
  const under = (x) => ay + ((by - ay) * (x - ax)) / (bx - ax) - r - 0.08;
  // The tall end and the short end
  const tall = ay >= by ? ax : bx;
  const short = ay >= by ? bx : ax;
  return { ax, ay, bx, by, under, tall, short, tallY: under(tall), shortY: Math.max(0.02, under(short)) };
}

const hideAll = (o) => {
  for (const ch of o.children) ch.visible = false;
  if (o.isMesh) o.visible = false;
};

export class LookFlight {
  /** @param {import("./index.js").RangeLook} look */
  constructor(look) {
    this.look = look;
    this.view = look.view;
    this.group = new THREE.Group();
    this.group.name = "look-flight";
    this.view.group.add(this.group);
    this.course = []; // {src: the flight view's object, obj: its dress}
    this.slots = Array.from({ length: FIELD_SLOTS }, () => {
      const g = new THREE.Group();
      g.visible = false;
      this.group.add(g);
      return { group: g, tpl: -1, cache: new Map() };
    });
    this.protos = new Map(); // a Field section's dress, by its template's number
    this.tier = 0;
    this._mats = null;
    this._wings = false;
    this._lane = false;
    this.warmSet = null;
    this._warmN = 0;
  }

  /**
   * Draw the suit's materials for some frames, too small to see: the GPU builds their shaders
   * then, and not at the first launch with the suit (round d3: one frame of 167 ms there).
   */
  warm() {
    this._warmN = 3;
  }

  _stepWarm() {
    if (!this.warmSet) return;
    const on = this._warmN > 0;
    if (!on && !this.warmSet[0].visible) return;
    if (on) this._warmN -= 1;
    const f = this.view.frame;
    for (const w of this.warmSet) {
      w.visible = on;
      if (on) w.position.set(f?.cx || 0, f?.cy || 0, 0);
    }
  }

  /** The materials of the flight pieces (the rig's shared ones, and the flight tones). */
  get m() {
    if (this._mats) return this._mats;
    const r = this.look.rigs;
    this._mats = {
      iron: r._mastMat(),
      steel: r._collarMat(),
      air: r.mat("enamel", { bump: 0, key: "air", tones: FLIGHT_TONES.air }),
      cushion: r.mat("rubber", { bump: 0, key: "cushion", tones: FLIGHT_TONES.cushion }),
      rubber: r.mat("rubber"),
      pad: r.mat("pad", { bump: 0 }),
      timber: r.mat("timber"),
      wood: r.mat("wood"),
      concrete: r.mat("concrete"),
      cream: r.mat("cream", { bump: 0 }),
      leather: r.mat("leather", { bump: 0 }),
      brass: r.mat("brass", { bump: 0 }),
      // The viaduct stands 58 m behind the lane: large courses, no bump
      brick: r.mat("brick", { bump: 0, key: "viaduct", scale: 0.3, macro: 0.22 }),
      coping: r.mat("concrete", { bump: 0, key: "coping", scale: 0.5, tones: { shade: 0x8d8a80, base: 0xcfc9b8, lit: 0xf2ecda } }),
      sail: r.mat("cream", { bump: 0, key: "sail", tones: FLIGHT_TONES.sail, extra: { final: SAIL_GLSL } }),
    };
    return this._mats;
  }

  _pack(g, mat, geos, opts) {
    if (geos.length) g.add(mesh(mergeParts(geos), mat, opts));
  }

  // ---- The pieces ---------------------------------------------------------------------

  /** An updraft fan of half length ``R`` along the lane. Its top is flush: nothing to trip on. */
  _fan(R) {
    const g = new THREE.Group();
    const iron = [];
    const steel = [];
    const air = [];
    const cream = [];
    // The grate in the lane
    iron.push(at(roundedBox(2 * R, 0.03, 1.5, 0.008, 1), 0, 0, 0));
    const nb = Math.max(4, Math.round((2 * R) / 0.9));
    for (let i = 0; i <= nb; i++) steel.push(at(roundedBox(0.07, 0.02, 1.44, 0.006, 1), -R + (2 * R * i) / nb, 0.018, 0));
    for (const z of [-0.36, 0, 0.36]) steel.push(at(roundedBox(2 * R, 0.02, 0.05, 0.006, 1), 0, 0.018, z));
    // Its frame, in the blue of lift
    for (const z of [-LANE_HALF, LANE_HALF]) air.push(at(roundedBox(2 * R + 0.3, 0.1, 0.14, 0.03, 2), 0, 0.02, z));
    for (const sx of [-1, 1]) air.push(at(roundedBox(0.2, 0.07, 1.74, 0.025, 2), sx * (R + 0.05), 0.02, 0));
    // Three blowers behind the lane, each with its duct to the grate
    const rd = 0.2 * R;
    const zd = -(LANE_HALF + 0.45 + rd);
    for (const fx of [-0.62, 0, 0.62]) {
      const x = fx * R;
      iron.push(at(roundedBox(2.3 * rd, 0.3, 2.3 * rd, 0.04, 1), x, SHOULDER + 0.15, zd));
      iron.push(at(roundedBox(0.9 * rd, 0.26, 0.5, 0.04, 1), x, SHOULDER + 0.13, -(LANE_HALF + 0.34))); // it ends at the lane's edge
      air.push(at(roundedCylinder(rd, 1.25, 0.06, 28), x, SHOULDER + 0.3 + 0.625, zd));
      steel.push(at(roundedCylinder(1.03 * rd, 0.09, 0.02, 28), x, SHOULDER + 0.85, zd));
      steel.push(at(roundedCylinder(1.12 * rd, 0.14, 0.04, 28), x, SHOULDER + 1.6, zd));
      const dome = new THREE.SphereGeometry(0.96 * rd, 24, 6, 0, 2 * Math.PI, 0, 0.5 * Math.PI);
      dome.scale(1, 0.34, 1);
      steel.push(at(dome, x, SHOULDER + 1.64, zd));
    }
    // A mast at each end: where the column of air begins and ends
    for (const sx of [-1, 1]) {
      cream.push(at(roundedCylinder(0.06, 3.4, 0.02, 10), sx * (R + 0.1), SHOULDER + 1.7, -(LANE_HALF + 0.25)));
      air.push(at(roundedCylinder(0.13, 0.3, 0.04, 12), sx * (R + 0.1), SHOULDER + 3.45, -(LANE_HALF + 0.25)));
    }
    this._pack(g, this.m.iron, iron);
    this._pack(g, this.m.steel, steel);
    this._pack(g, this.m.air, air);
    this._pack(g, this.m.cream, cream);
    return g;
  }

  /** A skip cushion of half length ``hx``: its top is at ``top`` over the lane, as its physics. */
  _bouncer(hx, top) {
    const g = new THREE.Group();
    const h = Math.max(0.14, top);
    const n = Math.max(2, Math.round((2 * hx) / 1.25));
    const seg = (2 * hx) / n;
    const pillows = [];
    for (let i = 0; i < n; i++) pillows.push(at(roundedBox(seg - 0.03, h - 0.04, 1.3, Math.min(0.085, 0.45 * (h - 0.04)), 3), -hx + (i + 0.5) * seg, 0.04 + 0.5 * (h - 0.04), 0));
    const piping = [];
    for (const z of [-0.5, 0.5]) piping.push(at(roundedBox(2 * hx - 0.12, 0.02, 0.05, 0.008, 1), 0, h, z));
    this._pack(g, this.m.rubber, [at(roundedBox(2 * hx + 0.2, 0.06, 1.42, 0.02, 1), 0, 0.03, 0)]);
    this._pack(g, this.m.cushion, pillows);
    this._pack(g, this.m.cream, piping, { cast: false });
    return g;
  }

  /** The parts of a pad or a plank of a Field section, in the section's own coordinates. */
  _fieldPiece(pc, out) {
    const ang = Number(pc.angle) || 0;
    const L = Number(pc.length) || 1;
    const r = Number(pc.r) || 0.035;
    const prm = pc.params || {};
    const px = Number(pc.pos[0]);
    const py = Number(pc.pos[1]);
    const place = (geo, dy = 0, dx = 0) => {
      geo.translate(dx, dy, 0);
      geo.rotateZ(ang);
      return at(geo, px, py, 0);
    };
    const ramp = Boolean(prm.ramp) && Math.abs(ang) > 0.04;
    if (pc.kind === "pad") {
      out.rubber.push(place(roundedBox(L, 2 * r, PAD_DEPTH, 0.012, 1)));
      out.pad.push(place(roundedBox(L - 0.08, 0.05, 0.9, 0.014, 2), r + 0.015));
    } else {
      const w = Math.max(2 * r, Number(prm.w) || 0.14);
      const side = Number(prm.side) || 0;
      (prm.mat === "wood" ? out.wood : out.concrete).push(place(roundedBox(L, w, 1.0, 0.02, 1), side ? side * (0.5 * w - r) : 0));
    }
    if (!ramp) return;
    // A kicker stands on an oak trestle: two cheeks with a window, three ties, a deck board
    const k = kickerPlan([px, py], ang, L, r);
    out.timber.push(place(roundedBox(L, 0.08, 1.0, 0.015, 1), -r - 0.04));
    const dir = Math.sign(k.short - k.tall) || 1;
    const shape = new THREE.Shape();
    shape.moveTo(k.tall, SHOULDER);
    shape.lineTo(k.short, SHOULDER);
    shape.lineTo(k.short, k.shortY);
    shape.lineTo(k.tall, k.tallY);
    shape.closePath();
    const m = 0.2;
    if (k.tallY > 0.9) {
      // The window: its far side is where the cheek is still 0.5 m tall
      const x0 = k.tall + dir * m;
      const slope = (k.under(k.short) - k.under(k.tall)) / (k.short - k.tall);
      const x1 = k.tall + (0.5 + m - k.tallY) / slope;
      if (dir * (x1 - x0) > 0.6) {
        const hole = new THREE.Path();
        hole.moveTo(x0, 0.13);
        hole.lineTo(x1, 0.13);
        hole.lineTo(x1, k.under(x1) - m);
        hole.lineTo(x0, k.under(x0) - m);
        hole.closePath();
        shape.holes.push(hole);
        const xm = 0.5 * (x0 + x1);
        for (const z of [-0.44, 0.44]) {
          out.timber.push(beam(xm, 0.13, xm, k.under(xm) - m, 0.09, 0.07, z));
          out.timber.push(beam(xm, 0.13, x0, k.under(x0) - m, 0.07, 0.06, z));
        }
      }
    }
    for (const z of [-0.475, 0.405]) out.timber.push(new THREE.ExtrudeGeometry(shape, { depth: 0.07, bevelEnabled: false }).translate(0, 0, z));
    // The ties are high: Boop goes under the deck between the cheeks, and nothing is in his way there
    for (const f of [0.04, 0.3]) {
      const x = k.tall + f * (k.short - k.tall);
      const y = k.under(x) - 0.06;
      if (y > 0.75) out.timber.push(at(roundedBox(0.1, 0.1, 0.9, 0.015, 1), x, y, 0));
    }
    // A steel lip at the tall end of the deck
    out.steel.push(place(roundedBox(0.07, 2 * r + 0.14, 1.02, 0.015, 1), -0.04, (k.ay >= k.by ? -1 : 1) * (0.5 * L - 0.02)));
  }

  /** The dress of one Field section (a template of the level: its pieces and its objects). */
  _section(tpl) {
    const g = new THREE.Group();
    const out = { rubber: [], pad: [], wood: [], concrete: [], timber: [], steel: [] };
    for (const pc of tpl.pieces || []) this._fieldPiece(pc, out);
    for (const name of Object.keys(out)) this._pack(g, this.m[name], out[name]);
    for (const o of tpl.objects || []) {
      let sub = null;
      if (o.kind === "fan") sub = this._fan(Number(o.radius) || 5.5);
      else if (o.kind === "bouncer") sub = this._bouncer(Number(o.half_x) || 3.5, Number(o.top) || 0.22);
      if (!sub) continue;
      sub.position.set(Number(o.x || 0), 0, Number(o.z || 0));
      g.add(sub);
    }
    return g;
  }

  /** The viaduct: a gate of ``width`` x ``height`` (the flight view's arch) in a line of lower arches. */
  _viaduct(width, height) {
    const g = new THREE.Group();
    const p = viaductPlan(width, height);
    const low = -2; // the wall goes into the land (the land rises and rolls 58 m behind the lane)
    const wall = new THREE.Shape();
    wall.moveTo(-p.end, low);
    wall.lineTo(p.end, low);
    wall.lineTo(p.end, p.sideTop);
    wall.lineTo(p.half, p.sideTop);
    wall.lineTo(p.half, p.top);
    wall.lineTo(-p.half, p.top);
    wall.lineTo(-p.half, p.sideTop);
    wall.lineTo(-p.end, p.sideTop);
    wall.closePath();
    for (const o of p.openings) {
      const hole = new THREE.Path();
      hole.moveTo(o.x - p.a, low + 0.5);
      hole.lineTo(o.x - p.a, o.spring);
      hole.absarc(o.x, o.spring, p.a, Math.PI, 0, true);
      hole.lineTo(o.x + p.a, low + 0.5);
      hole.closePath();
      wall.holes.push(hole);
    }
    const D = 3.2;
    const body = new THREE.ExtrudeGeometry(wall, { depth: D, bevelEnabled: false, curveSegments: 12 }).translate(0, 0, -0.5 * D);
    g.add(mesh(body, this.m.brick, { cast: false, receive: false }));
    const stone = [];
    stone.push(at(roundedBox(width + 2.4, 1.1, D + 0.8, 0.1, 1), 0, p.top + 0.5, 0)); // the gate's cap
    stone.push(at(roundedBox(width + 0.7, 0.6, D + 0.4, 0.08, 1), 0, p.sideTop + 0.2, 0)); // the deck line across the gate
    const run = p.end - p.half;
    for (const sg of [-1, 1]) stone.push(at(roundedBox(run + 0.6, 0.7, D + 0.6, 0.08, 1), sg * (p.half + 0.5 * run), p.sideTop + 0.3, 0));
    // A stone impost on each pier, where its arch springs
    for (const o of p.openings) {
      for (const sg of [-1, 1]) stone.push(at(roundedBox(0.5, 0.45, D + 0.3, 0.05, 1), o.x + sg * (p.a + 0.12), o.spring, 0));
    }
    g.add(mesh(mergeParts(stone), this.m.coping, { cast: false, receive: false }));
    return g;
  }

  /** The fan's beacon: a wind sock on a mast of ``h`` m, blown along the course. */
  _beacon(h) {
    const g = new THREE.Group();
    const pole = at(roundedCylinder(0.14, h + 1.5, 0.03, 12), 0, 0.5 * (h + 1.5) - 1.5, 0);
    const air = [];
    const cream = [];
    for (let i = 0; i < 4; i++) {
      const band = new THREE.CylinderGeometry(0.66 - 0.11 * (i + 1), 0.66 - 0.11 * i, 0.95, 16);
      band.translate(0, 0.475 + 0.95 * i, 0);
      band.rotateZ(-(0.5 * Math.PI + 0.16));
      (i % 2 ? cream : air).push(at(band, 0.3, h - 1.0, 0));
    }
    const hoop = new THREE.TorusGeometry(0.68, 0.05, 8, 20);
    hoop.rotateY(0.5 * Math.PI);
    this._pack(g, this.m.cream, [pole, ...cream], { cast: false });
    this._pack(g, this.m.air, air, { cast: false });
    this._pack(g, this.m.steel, [at(hoop, 0.3, h - 1.0, 0)], { cast: false });
    return g;
  }

  // ---- The glide suit and the far lane (changed in place: the flight view keeps them) ----

  _dressWings(fl) {
    // A swept sail (shape x = along his body, shape y = the span). In the side view the span
    // stands up from his back: a swept sail with a point reads as a wing there, a square one
    // read as a flag (round d1)
    const s = new THREE.Shape();
    s.moveTo(0.14, 0);
    s.quadraticCurveTo(0.1, 0.28, 0.02, 0.5); // the leading edge, a little bowed
    s.quadraticCurveTo(-0.005, 0.55, -0.045, 0.53); // a round tip
    s.quadraticCurveTo(-0.04, 0.445, -0.115, 0.36); // the sail hangs in between its battens
    s.quadraticCurveTo(-0.1025, 0.27, -0.17, 0.18);
    s.quadraticCurveTo(-0.155, 0.09, -0.22, 0);
    s.closePath();
    const sail = new THREE.ExtrudeGeometry(s, { depth: 0.012, bevelEnabled: false, curveSegments: 8 }).translate(0, 0, -0.006).toNonIndexed();
    sail.rotateX(0.5 * Math.PI); // the span on +z, as the flight view's own wing
    const frame = () => {
      const parts = [];
      // Two battens and the spar of the leading edge: they show on each side of the sail
      for (const [sp, le, te] of [
        [0.18, 0.105, -0.17],
        [0.36, 0.062, -0.115],
      ]) {
        parts.push(at(roundedBox(le - te, 0.03, 0.014, 0.005, 1), 0.5 * (le + te), 0, sp));
      }
      for (const [x0, z0, x1, z1] of [
        [0.14, 0, 0.092, 0.26],
        [0.092, 0.26, 0.02, 0.5],
      ]) {
        const spar = new THREE.CylinderGeometry(0.012, 0.012, Math.hypot(x1 - x0, z1 - z0) + 0.012, 8);
        spar.rotateX(0.5 * Math.PI);
        spar.rotateY(Math.atan2(x1 - x0, z1 - z0));
        parts.push(at(spar, 0.5 * (x0 + x1), 0, 0.5 * (z0 + z1)));
      }
      return mergeParts(parts);
    };
    this.wingFrames = [];
    for (const [wing, flip] of [
      [fl.wingL, 1],
      [fl.wingR, -1],
    ]) {
      if (!wing) continue;
      hideAll(wing); // the flight view's tip strake
      wing.visible = true;
      wing.geometry.dispose();
      wing.geometry = flip > 0 ? sail : mirrorZ(sail);
      wing.material = this.m.sail;
      wing.castShadow = true;
      const one = frame();
      const fg = flip > 0 ? one : mirrorZ(one);
      if (flip < 0) one.dispose();
      const fm = new THREE.Mesh(fg, this.m.brass);
      fm.castShadow = true;
      wing.add(fm);
      this.wingFrames.push(fm);
    }
    // The pack on his back
    const pack = fl.wingsGroup.children.find((o) => o.isMesh && o !== fl.wingL && o !== fl.wingR);
    if (pack) {
      pack.geometry.dispose();
      pack.geometry = roundedBox(0.26, 0.06, 0.15, 0.02, 2);
      pack.material = this.m.leather;
    }
    this.tier = 0;
    const geo = new THREE.PlaneGeometry(1, 1);
    this.warmSet = [this.m.sail, this.m.brass, this.m.timber, this.m.leather].map((mat) => {
      const w = new THREE.Mesh(geo, mat);
      w.visible = false;
      w.frustumCulled = false;
      w.castShadow = true;
      w.scale.setScalar(1e-4);
      this.group.add(w);
      return w;
    });
    this.warm();
  }

  /** The suit's tier shows in its cloth: canvas and oak, then the blue sail and brass, then violet. */
  _wingTier(fl) {
    const c = fl.wingMat?.color;
    // range_flight_view.js gives the tier (wingTier); an older view sets only the colour: blue is the second
    const tier = Number.isFinite(fl.wingTier) && fl.wingTier > 0 ? Math.min(3, fl.wingTier) : c && c.b > c.r ? 2 : 1;
    if (tier === this.tier) return;
    this.tier = tier;
    setTones(this.m.sail, tier >= 3 ? FLIGHT_TONES.comet : tier >= 2 ? FLIGHT_TONES.sail : FLIGHT_TONES.canvas);
    for (const f of this.wingFrames || []) f.material = tier >= 2 ? this.m.brass : this.m.timber;
  }

  _dressLane(fl) {
    const world = this.look.world;
    const [deck, ...kerbs] = fl.endlessLane.children;
    if (deck?.isMesh) {
      deck.material.map?.dispose();
      deck.material.dispose();
      deck.material = world.laneMat;
      deck.receiveShadow = true;
    }
    for (const k of kerbs) {
      if (!k.isMesh) continue;
      if (k.material !== world.kerbMat) k.material.dispose();
      k.material = world.kerbMat;
    }
  }

  // ---- The flight view's state, each frame ------------------------------------------------

  /** Hide a fan's plain housing. Its ribbons of wind and its faint column stay: they show where the lift is. */
  _hidePlain(fan) {
    const keep = new Set((fan.userData.ribbons || []).map((r) => r.mesh));
    for (const ch of fan.children) if (!keep.has(ch) && !ch.material?.transparent) ch.visible = false;
  }

  _drop(obj) {
    this.group.remove(obj);
    obj.traverse((o) => o.geometry?.dispose?.());
  }

  /** A new stage: the dress of the stage before goes. */
  setLevel() {
    for (const e of this.course) this._drop(e.obj);
    this.course = [];
    for (const s of this.slots) {
      for (const g of s.cache.values()) s.group.remove(g);
      s.cache.clear();
      s.tpl = -1;
      s.group.visible = false;
    }
    for (const g of this.protos.values()) g.traverse((o) => o.geometry?.dispose?.());
    this.protos.clear();
  }

  _syncCourse(fl) {
    const lv = fl.level;
    this.course = this.course.filter((e) => {
      if (e.src.parent === fl.courseGroup) return true;
      this._drop(e.obj);
      return false;
    });
    for (const ch of fl.courseGroup.children) {
      if (ch.userData.lookDress) continue;
      ch.userData.lookDress = true;
      let obj = null;
      if (ch.userData.kind === "fan") {
        obj = this._fan(Number(ch.userData.radius) || 4.5);
        this._hidePlain(ch);
      } else if (ch.userData.kind === "bouncer") {
        obj = this._bouncer(Number(ch.userData.halfX) || 2.5, Number(ch.userData.top) || 0.22);
        hideAll(ch);
      } else if (ch.isGroup) {
        const lm = (lv?.landmarks || []).find((l) => Math.abs(fl.rigX + Number(l.x || 0) - ch.position.x) < 0.05 && Math.abs(Number(l.z ?? -58) - ch.position.z) < 0.05);
        if (lm?.kind === "viaduct_arch") obj = this._viaduct(Number(lm.width) || 16, Number(lm.height) || 24);
        else if (lm?.kind === "fan_beacon") obj = this._beacon(Number(lm.height) || 18);
        if (obj) hideAll(ch);
      }
      if (!obj) continue;
      obj.position.copy(ch.position);
      this.group.add(obj);
      this.course.push({ src: ch, obj });
    }
  }

  _syncField(fl) {
    const pool = fl._fieldPool || [];
    const tpls = fl.level?.field_templates || [];
    for (let i = 0; i < this.slots.length; i++) {
      const my = this.slots[i];
      const slot = pool[i];
      if (!slot || !tpls.length) {
        my.group.visible = false;
        continue;
      }
      for (const ch of slot.group.children) {
        if (ch.userData.lookHid) continue;
        ch.userData.lookHid = true;
        if (ch.userData.kind === "fan") this._hidePlain(ch);
        else hideAll(ch);
      }
      if (my.tpl !== slot.tplIdx) {
        for (const g of my.cache.values()) g.visible = false;
        my.tpl = slot.tplIdx;
        if (slot.tplIdx >= 0 && tpls[slot.tplIdx]) {
          let g = my.cache.get(slot.tplIdx);
          if (!g) {
            // One build of each template: a slot shows a copy with the same geometry
            if (!this.protos.has(slot.tplIdx)) this.protos.set(slot.tplIdx, this._section(tpls[slot.tplIdx]));
            g = this.protos.get(slot.tplIdx).clone();
            my.cache.set(slot.tplIdx, g);
            my.group.add(g);
          }
          g.visible = true;
        }
      }
      my.group.position.copy(slot.group.position);
      my.group.visible = slot.group.visible && my.tpl >= 0;
    }
  }

  /** Each frame while the Range shows (after the flight view's own update). */
  update() {
    const fl = this.view.flight;
    if (!fl) return;
    if (!this._wings && fl.wingsGroup && fl.wingL && fl.wingR) {
      this._wings = true;
      this._dressWings(fl);
    }
    if (!this._lane && fl.endlessLane) {
      this._lane = true;
      this._dressLane(fl);
    }
    if (this._wings) this._wingTier(fl);
    this._stepWarm();
    this._syncCourse(fl);
    this._syncField(fl);
  }

  /** For the picture job and the tests. */
  stats() {
    return {
      course: this.course.length,
      sections: this.slots.filter((s) => s.group.visible).length,
      built: this.protos.size,
      tier: this.tier,
    };
  }
}
