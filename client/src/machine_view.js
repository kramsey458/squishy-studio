/**
 * His machine on his track, in 3D (server/machine.py, client/src/machine.js).
 *
 * Each piece is made in code from boxes, tubes and balls in bright toy colours, at its physics' size:
 * - Bounce pad: an orange deck on a trestle, tilted to throw him along its arrow.
 * - Spring: an orange plate on a fat steel coil.
 * - Ramp: a curved wooden ramp, its lip at the angle of its arrow.
 * - Fan: a grate with a spinning rotor and a faint column of air as tall as its reach.
 * - Trampoline: a round black mat on a blue ring with legs.
 * - Balloons: a bunch of balloons on a post.
 * - Rocket ring: a hoop with a rocket in it, pointed along its arrow.
 * - Cannon: a barrel with a catch funnel at its back, on a post, pointed along its arrow.
 * - Rollers: two big rubber rollers, one over the other, in a steel frame.
 * - Stretcher: a fork with a rubber band, on a post, pointed along its arrow.
 * - Whirler: a hub on a post with a long arm and a cup; the arm lets go along its arrow.
 * - Platform: a plank deck on steel legs; ground pieces stand on it.
 * - Pump: a red tank with a hose and a gold nozzle; its handle pumps.
 * - Press: a steel frame with a heavy orange plate that slams down.
 * - Wobbler: a green jelly plate on four springs; it shakes, then throws.
 * - Tube: a clear blue tube on a post, pointed along its arrow.
 * - The breakables (glass wall, crate stack, blast barrels, brick tower): their real blocks come from
 *   the block world (client/src/wreck_view.js). Here only the held one shows, as a ghost of its blocks.
 *
 * Before a launch each piece shows its push arrow (what it will do to him), and a piece that turns
 * shows a round handle at the arrow's tip. The held piece is a ghost: green where it may stand, red
 * where it may not. In a run a piece that acted goes dark. Nothing here is text.
 *
 * The trace: his last flight as a row of ink dots, and a ring where he first came down. It is a
 * record of a real run, not a guess: it shows dim when the machine changed since that run.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { HANDLE_R, clampTurn, hasArrow, isAir, pieceCentre, pushArrow, turnOf, wreckOf } from "./machine_logic.js";
import { ZONE_BUILD } from "./zone_pieces.js";

const COL = Object.freeze({
  orange: 0xf47a1c,
  steel: 0x5f6b7a,
  iron: 0x343c47,
  wood: 0xa8743f,
  woodDark: 0x7d5230,
  blue: 0x2f7fd6,
  rubber: 0x23272e,
  chalk: 0xfff4dc,
  gold: 0xf6b93b,
  red: 0xe2433a,
  pink: 0xff7fb0,
  teal: 0x19b8a6,
  purple: 0x8b5cf6,
  ok: 0x3f9d62,
  bad: 0xcf4a2f,
  air: 0x9fdcff,
});
const BALLOON = [0xffc233, 0xff6b5c, 0x6bd2ff, 0xb48cff, 0x5ee08a];
// The trace of the last flight: dot size and gap as parts of the view's width, the most dots, and
// the dots' strength for a machine as it was in that run (fresh) and for one that changed since
const TRACE = Object.freeze({ dot: 0.0021, gap: 0.0085, max: 2600, fresh: 0.62, stale: 0.26, ring: 0.022 });
const POST_R = 0.07;

function mat(color, rough = 0.55, metal = 0) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal });
}

/** A piece's own set of materials (a spent piece darkens its own, not the others'). */
function matsFor() {
  return {
    orange: mat(COL.orange, 0.42),
    steel: mat(COL.steel, 0.38, 0.6),
    iron: mat(COL.iron, 0.5, 0.45),
    wood: mat(COL.wood, 0.72),
    woodDark: mat(COL.woodDark, 0.75),
    blue: mat(COL.blue, 0.45),
    rubber: mat(COL.rubber, 0.6),
    red: mat(COL.red, 0.45),
    gold: mat(COL.gold, 0.4, 0.2),
    pink: mat(COL.pink, 0.5),
    teal: mat(COL.teal, 0.5),
    purple: mat(COL.purple, 0.5),
    jelly: new THREE.MeshStandardMaterial({ color: 0x5ee08a, roughness: 0.2, transparent: true, opacity: 0.85 }),
    glass: new THREE.MeshStandardMaterial({ color: 0x6bd2ff, roughness: 0.1, transparent: true, opacity: 0.42, side: THREE.DoubleSide, depthWrite: false }),
    chalk: mat(COL.chalk, 0.6),
  };
}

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

function add(g, geo, m, x = 0, y = 0, z = 0) {
  const o = new THREE.Mesh(geo, m);
  o.position.set(x, y, z);
  o.castShadow = true;
  o.receiveShadow = true;
  g.add(o);
  return o;
}

/** A post from the ground up to an air piece (its height changes with the piece). */
function post(g, m) {
  const p = add(g, new THREE.CylinderGeometry(POST_R, POST_R * 1.3, 1, 10), m.iron);
  p.userData.post = true;
  const foot = add(g, new THREE.CylinderGeometry(0.32, 0.38, 0.08, 16), m.iron);
  foot.userData.foot = true;
  return p;
}

// ---- The bodies ---------------------------------------------------------------------------

function buildKicker(m) {
  const g = new THREE.Group();
  add(g, new THREE.BoxGeometry(1.6, 0.12, 1.2), m.woodDark, 0, 0.06, 0);
  for (const x of [-0.6, 0.6]) add(g, new THREE.BoxGeometry(0.12, 0.4, 1.0), m.wood, x, 0.26, 0);
  const deck = new THREE.Group();
  deck.position.set(0, 0.42, 0);
  add(deck, new THREE.BoxGeometry(1.8, 0.1, 1.3), m.orange, 0, 0.05, 0);
  for (const x of [-0.6, 0, 0.6]) add(deck, new THREE.BoxGeometry(0.06, 0.02, 1.25), m.gold, x, 0.11, 0);
  g.add(deck);
  g.userData.deck = deck;
  return g;
}

function buildSpring(m) {
  const g = new THREE.Group();
  add(g, new THREE.BoxGeometry(1.2, 0.08, 1.1), m.iron, 0, 0.04, 0);
  const coil = new THREE.Group();
  coil.position.y = 0.08;
  for (const z of [-0.25, 0.25]) add(coil, new THREE.TubeGeometry(new Helix(0.2, 0.5, 4), 64, 0.04, 8), m.steel, 0, 0, z);
  g.add(coil);
  const top = add(g, new THREE.BoxGeometry(1.2, 0.1, 1.1), m.orange, 0, 0.63, 0);
  g.userData.coil = coil;
  g.userData.top = top;
  return g;
}

function rampShape(aDeg) {
  const a = (Math.max(10, aDeg) * Math.PI) / 180;
  const L = 4.0;
  const R = L / Math.sin(a);
  const s = new THREE.Shape();
  s.moveTo(-L / 2, 0);
  const n = 18;
  for (let i = 0; i <= n; i++) {
    const t = (i / n) * a;
    s.lineTo(-L / 2 + R * Math.sin(t), R * (1 - Math.cos(t)));
  }
  s.lineTo(L / 2, 0);
  s.lineTo(-L / 2, 0);
  return s;
}

function buildRamp(m, aDeg) {
  const g = new THREE.Group();
  const geo = new THREE.ExtrudeGeometry(rampShape(aDeg), { depth: 1.3, bevelEnabled: false });
  geo.translate(0, 0, -0.65);
  add(g, geo, m.wood, 0, 0, 0);
  g.userData.rampA = aDeg;
  return g;
}

function buildFan(m, mk) {
  const g = new THREE.Group();
  const R = Number(mk?.radius) || 1.6;
  const H = Number(mk?.height) || 12;
  add(g, new THREE.CylinderGeometry(R, R * 1.05, 0.22, 28), m.blue, 0, 0.11, 0);
  add(g, new THREE.CylinderGeometry(R * 0.86, R * 0.86, 0.04, 28), m.iron, 0, 0.23, 0);
  const rotor = new THREE.Group();
  rotor.position.y = 0.27;
  for (let i = 0; i < 5; i++) {
    const b = add(rotor, new THREE.BoxGeometry(R * 0.8, 0.03, 0.22), m.steel, 0, 0, 0);
    b.geometry.translate(R * 0.4, 0, 0);
    b.rotation.y = (i / 5) * Math.PI * 2;
    b.rotation.x = 0.35;
  }
  g.add(rotor);
  const col = new THREE.Mesh(
    new THREE.CylinderGeometry(R, R, H, 24, 1, true),
    new THREE.MeshBasicMaterial({ color: COL.air, transparent: true, opacity: 0.12, depthWrite: false, side: THREE.DoubleSide }),
  );
  col.position.y = 0.3 + H / 2;
  col.userData.ownMat = true;
  g.add(col);
  g.userData.rotor = rotor;
  g.userData.column = col;
  return g;
}

function buildTramp(m) {
  const g = new THREE.Group();
  const deck = 0.62;
  add(g, new THREE.TorusGeometry(1.6, 0.07, 10, 40).rotateX(Math.PI / 2), m.blue, 0, deck, 0);
  const mat0 = add(g, new THREE.CylinderGeometry(1.5, 1.5, 0.03, 36), m.rubber, 0, deck - 0.01, 0);
  for (let i = 0; i < 4; i++) {
    const a = (i / 4) * Math.PI * 2 + Math.PI / 4;
    add(g, new THREE.CylinderGeometry(0.05, 0.05, deck, 8), m.steel, 1.45 * Math.cos(a), deck / 2, 1.0 * Math.sin(a));
  }
  g.userData.mat = mat0;
  return g;
}

function buildBalloons(m) {
  const g = new THREE.Group();
  post(g, m);
  const bunch = new THREE.Group();
  const spots = [[0, 0.55, 0], [-0.38, 0.35, 0.15], [0.38, 0.38, -0.1], [-0.15, 0.85, -0.2], [0.22, 0.9, 0.18]];
  spots.forEach(([x, y, z], i) => {
    const b = add(bunch, new THREE.SphereGeometry(0.3, 18, 14), mat(BALLOON[i % BALLOON.length], 0.35), x, y, z);
    b.scale.set(1, 1.18, 1);
    add(bunch, new THREE.CylinderGeometry(0.008, 0.008, y, 4), m.iron, x * 0.5, y / 2 - 0.1, z * 0.5);
  });
  add(bunch, new THREE.SphereGeometry(0.09, 10, 8), m.gold, 0, -0.1, 0);
  g.add(bunch);
  g.userData.bunch = bunch;
  return g;
}

function buildRocket(m) {
  const g = new THREE.Group();
  post(g, m);
  const aim = new THREE.Group();
  add(aim, new THREE.TorusGeometry(0.75, 0.07, 10, 36).rotateY(Math.PI / 2), m.gold);
  const body = add(aim, new THREE.CylinderGeometry(0.16, 0.16, 0.9, 16).rotateZ(-Math.PI / 2), m.red, 0, 0, 0);
  add(aim, new THREE.ConeGeometry(0.16, 0.32, 16).rotateZ(-Math.PI / 2), m.chalk || mat(COL.chalk), 0.61, 0, 0);
  for (const s of [-1, 1]) add(aim, new THREE.BoxGeometry(0.22, 0.02, 0.22), m.steel, -0.38, 0, s * 0.12).rotation.x = s * 0.6;
  const flame = new THREE.Mesh(new THREE.ConeGeometry(0.13, 0.55, 12).rotateZ(Math.PI / 2), new THREE.MeshBasicMaterial({ color: 0xffb03a, transparent: true, opacity: 0.0 }));
  flame.position.x = -0.72;
  flame.userData.ownMat = true;
  aim.add(flame);
  g.add(aim);
  g.userData.aim = aim;
  g.userData.flame = flame;
  g.userData.body = body;
  return g;
}

function buildCannon(m) {
  const g = new THREE.Group();
  post(g, m);
  add(g, new THREE.SphereGeometry(0.28, 14, 10), m.iron, 0, 0, 0);
  const aim = new THREE.Group();
  const barrel = new THREE.Group();
  add(barrel, new THREE.CylinderGeometry(0.42, 0.5, 1.7, 22, 1, true).rotateZ(-Math.PI / 2), m.purple, 0.25, 0, 0).material.side = THREE.DoubleSide;
  add(barrel, new THREE.TorusGeometry(0.44, 0.07, 8, 24).rotateY(Math.PI / 2), m.gold, 1.1, 0, 0);
  // The catch funnel at the back: he goes in here
  add(barrel, new THREE.CylinderGeometry(0.5, 1.0, 0.7, 22, 1, true).rotateZ(-Math.PI / 2), m.steel, -0.95, 0, 0).material.side = THREE.DoubleSide;
  aim.add(barrel);
  g.add(aim);
  g.userData.aim = aim;
  g.userData.barrel = barrel;
  return g;
}

function buildRollers(m) {
  const g = new THREE.Group();
  const gap = 0.55;
  const r = 0.42;
  const lo = new THREE.Group();
  lo.position.set(0, r, 0);
  const hi = new THREE.Group();
  hi.position.set(0, r + 2 * r + gap, 0);
  for (const roll of [lo, hi]) {
    add(roll, new THREE.CylinderGeometry(r, r, 1.4, 24).rotateX(Math.PI / 2), m.rubber);
    for (let i = 0; i < 6; i++) {
      const s = add(roll, new THREE.BoxGeometry(0.05, 0.05, 1.42), m.gold, 0, 0, 0);
      const a = (i / 6) * Math.PI * 2;
      s.position.set(r * Math.cos(a), r * Math.sin(a), 0);
    }
    g.add(roll);
  }
  const top = r + 2 * r + gap + r + 0.12;
  for (const z of [-0.78, 0.78]) {
    add(g, new THREE.BoxGeometry(0.16, top, 0.1), m.steel, -0.55, top / 2, z);
    add(g, new THREE.BoxGeometry(0.16, top, 0.1), m.steel, 0.55, top / 2, z);
    add(g, new THREE.BoxGeometry(1.3, 0.12, 0.1), m.orange, 0, top, z);
  }
  g.userData.rolls = [lo, hi];
  return g;
}

function buildStretcher(m) {
  const g = new THREE.Group();
  post(g, m);
  const aim = new THREE.Group();
  // A fork: two prongs that point back (he passes between them), a band across their tips
  add(aim, new THREE.BoxGeometry(0.5, 0.16, 0.16), m.teal, 0.25, 0, 0);
  for (const s of [-1, 1]) {
    const prong = add(aim, new THREE.BoxGeometry(0.9, 0.12, 0.12), m.teal, -0.3, s * 0.42, 0);
    prong.rotation.z = -s * 0.5;
  }
  const band = add(aim, new THREE.CylinderGeometry(0.05, 0.05, 1.5, 10), m.pink, -0.7, 0, 0);
  g.add(aim);
  g.userData.aim = aim;
  g.userData.band = band;
  return g;
}

function buildWhirler(m) {
  const g = new THREE.Group();
  post(g, m);
  add(g, new THREE.CylinderGeometry(0.35, 0.35, 0.3, 20).rotateX(Math.PI / 2), m.gold, 0, 0, -0.35);
  const arm = new THREE.Group();
  arm.position.z = -0.1;
  add(arm, new THREE.BoxGeometry(2.6, 0.16, 0.12), m.orange, 1.3, 0, 0);
  add(arm, new THREE.TorusGeometry(0.36, 0.08, 8, 20, Math.PI * 1.3).rotateZ(Math.PI * 0.85), m.blue, 2.6, 0, 0);
  add(arm, new THREE.BoxGeometry(1.0, 0.1, 0.1), m.steel, -0.5, 0, 0);
  add(arm, new THREE.SphereGeometry(0.22, 12, 10), m.iron, -1.0, 0, 0);
  g.add(arm);
  g.userData.arm = arm;
  return g;
}

function buildDeck(m) {
  const g = new THREE.Group();
  // The slab: its top at the piece's h (y 0 here)
  add(g, new THREE.BoxGeometry(8.0, 0.35, 2.6), m.wood, 0, -0.175, 0);
  for (let i = -3; i <= 3; i++) add(g, new THREE.BoxGeometry(0.05, 0.02, 2.5), m.woodDark, i * 1.12, 0.006, 0);
  add(g, new THREE.BoxGeometry(8.0, 0.08, 0.1), m.orange, 0, -0.3, 1.31);
  for (const x of [-3.5, 3.5]) {
    for (const z of [-1.0, 1.0]) {
      const leg = add(g, new THREE.BoxGeometry(0.18, 1, 0.18), m.iron, x, -1, z);
      leg.userData.leg = true;
    }
  }
  return g;
}

function buildPump(m) {
  const g = new THREE.Group();
  add(g, new THREE.BoxGeometry(1.7, 0.1, 1.1), m.iron, 0, 0.05, 0);
  add(g, new THREE.CylinderGeometry(0.34, 0.34, 0.95, 20), m.red, -0.45, 0.58, 0);
  add(g, new THREE.CircleGeometry(0.16, 20), m.chalk, -0.45, 0.7, 0.35);
  const plunger = new THREE.Group();
  plunger.position.set(-0.45, 1.05, 0);
  add(plunger, new THREE.CylinderGeometry(0.04, 0.04, 0.5, 8), m.steel, 0, 0.2, 0);
  add(plunger, new THREE.BoxGeometry(0.6, 0.08, 0.08), m.iron, 0, 0.45, 0);
  g.add(plunger);
  // The hose to the nozzle that points up (he goes over it)
  const hose = new THREE.CatmullRomCurve3([new THREE.Vector3(-0.45, 0.25, 0.2), new THREE.Vector3(0, 0.08, 0.35), new THREE.Vector3(0.45, 0.1, 0.2), new THREE.Vector3(0.45, 0.45, 0)]);
  add(g, new THREE.TubeGeometry(hose, 24, 0.06, 8), m.rubber);
  add(g, new THREE.CylinderGeometry(0.06, 0.13, 0.3, 12), m.gold, 0.45, 0.6, 0);
  g.userData.plunger = plunger;
  return g;
}

function buildPress(m) {
  const g = new THREE.Group();
  const H = 2.7;
  add(g, new THREE.BoxGeometry(2.4, 0.16, 1.4), m.iron, 0, 0.08, 0);
  for (const x of [-1.1, 1.1]) for (const z of [-0.6, 0.6]) add(g, new THREE.BoxGeometry(0.16, H, 0.16), m.steel, x, H / 2, z);
  add(g, new THREE.BoxGeometry(2.5, 0.22, 1.4), m.steel, 0, H, 0);
  const plate = new THREE.Group();
  plate.position.y = 2.25;
  add(plate, new THREE.BoxGeometry(1.9, 0.32, 1.15), m.orange, 0, 0, 0);
  add(plate, new THREE.BoxGeometry(0.2, 0.45, 0.2), m.iron, 0, 0.35, 0);
  for (const x of [-0.6, 0, 0.6]) add(plate, new THREE.BoxGeometry(0.06, 0.02, 1.1), m.gold, x, -0.17, 0);
  g.add(plate);
  g.userData.plate = plate;
  return g;
}

function buildWobbler(m) {
  const g = new THREE.Group();
  add(g, new THREE.BoxGeometry(2.3, 0.1, 1.3), m.iron, 0, 0.05, 0);
  for (const x of [-0.8, 0.8]) for (const z of [-0.4, 0.4]) add(g, new THREE.TubeGeometry(new Helix(0.1, 0.3, 3), 32, 0.025, 6), m.steel, x, 0.1, z);
  const jelly = new THREE.Group();
  jelly.position.y = 0.52;
  const slab = add(jelly, new THREE.BoxGeometry(2.3, 0.26, 1.35, 6, 2, 4), m.jelly, 0, 0, 0);
  slab.userData.ownMat = false;
  g.add(jelly);
  g.userData.jelly = jelly;
  return g;
}

function buildTube(m) {
  const g = new THREE.Group();
  post(g, m);
  const aim = new THREE.Group();
  const tube = add(aim, new THREE.CylinderGeometry(0.55, 0.62, 3.6, 28, 1, true).rotateZ(-Math.PI / 2), m.glass, 0, 0, 0);
  tube.castShadow = false;
  for (const x of [-1.8, 1.8]) add(aim, new THREE.TorusGeometry(0.6, 0.07, 8, 28).rotateY(Math.PI / 2), m.gold, x, 0, 0);
  add(aim, new THREE.BoxGeometry(0.3, 0.3, 0.3), m.iron, 0, -0.62, 0);
  g.add(aim);
  g.userData.aim = aim;
  g.userData.tube = tube;
  return g;
}

// The breakables' colours (the same as the block world's, client/src/wreck_view.js)
const WRECK_COL = Object.freeze({ glass: 0x9cd6ec, brick: 0xb55841, wood: 0xa8743f, crate: 0xd9b27a, barrel: 0xd9483b, stone: 0x9a968c, steel: 0x4a5563 });

/** A breakable as its blocks (HELLO.range.machine.pieces[key].wreck.mk[i].blocks: [mat, cx, cy, hx, hy]). */
function buildWreck(shape) {
  const g = new THREE.Group();
  const mats = {};
  for (const [mat, cx, cy, hx, hy] of shape?.blocks || []) {
    const m = (mats[mat] ||= new THREE.MeshStandardMaterial({ color: WRECK_COL[mat] ?? 0xcccccc, roughness: 0.6 }));
    const depth = mat === "glass" ? 0.08 : 0.7;
    const b = new THREE.Mesh(new THREE.BoxGeometry(2 * hx * 0.97, 2 * hy * 0.97, depth), m);
    b.position.set(cx, cy, 0);
    g.add(b);
  }
  return g;
}

// (the places' own pieces: client/src/zone_pieces.js)
const BUILD = { ...ZONE_BUILD, deck: buildDeck, pump: buildPump, press: buildPress, wobbler: buildWobbler, tube: buildTube, kicker: buildKicker, spring: buildSpring, ramp: buildRamp, fan: buildFan, tramp: buildTramp, balloons: buildBalloons, rocket: buildRocket, cannon: buildCannon, rollers: buildRollers, stretcher: buildStretcher, whirler: buildWhirler };

// ---- The arrow --------------------------------------------------------------------------------

function buildArrow() {
  const g = new THREE.Group();
  const m = new THREE.MeshBasicMaterial({ color: COL.chalk, transparent: true, opacity: 0.92, depthTest: false });
  const edge = new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: 0.55, depthTest: false });
  const shaft = new THREE.Mesh(new THREE.PlaneGeometry(1, 0.12), m);
  const head = new THREE.Mesh(new THREE.CircleGeometry(0.26, 3), m);
  const shaftE = new THREE.Mesh(new THREE.PlaneGeometry(1, 0.2), edge);
  const headE = new THREE.Mesh(new THREE.CircleGeometry(0.36, 3), edge);
  for (const o of [shaftE, headE, shaft, head]) {
    o.renderOrder = o === shaft || o === head ? 31 : 30;
    g.add(o);
  }
  g.userData = { shaft, head, shaftE, headE, m };
  g.renderOrder = 30;
  return g;
}

function setArrow(arrow, len, color) {
  const u = arrow.userData;
  const L = Math.max(0.3, len - 0.3);
  u.shaft.scale.x = L;
  u.shaft.position.x = L / 2;
  u.shaftE.scale.x = L + 0.08;
  u.shaftE.position.x = L / 2;
  u.head.position.x = L + 0.12;
  u.headE.position.x = L + 0.12;
  u.m.color.setHex(color);
}

function buildHandle() {
  const g = new THREE.Group();
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.2, 0.3, 24), new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: 0.7, depthTest: false }));
  const dot = new THREE.Mesh(new THREE.CircleGeometry(0.2, 24), new THREE.MeshBasicMaterial({ color: COL.gold, depthTest: false }));
  ring.renderOrder = 32;
  dot.renderOrder = 33;
  g.add(ring, dot);
  g.userData.dot = dot;
  return g;
}

export class MachineView {
  /** @param {import("./range_view.js").RangeView} view */
  constructor(view) {
    this.view = view;
    this.group = new THREE.Group();
    this.group.name = "machine";
    view.group.add(this.group);
    this.hello = null;
    this.placed = new Map(); // id -> {key, x, h, a, mk, obj, arrow, handle, spent}
    this.ghost = null; // {key, mk, obj, arrow}
    this.ghostKey = "";
    this.t = 0;
    this.act = null; // the act of the snapshot now (EXT 0x0110)
    this.showArrows = false;
    this.hover = -1;
    this.grabbed = -1;
    this.rigX = 0;
    this.rigY = 0;
    this._spinT = new Map(); // id -> the rollers' turn
    this.span = null; // [x0, x1] world metres in view (machine.js sets it each frame)
    this.traceShown = true;
    this._trace = null; // {pts, land, end, sig}
    this._traceFresh = true;
    this._traceBuilt = "";
    this.traceGroup = new THREE.Group();
    this.traceGroup.name = "machine-trace";
    this.group.add(this.traceGroup);
    const dotM = new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: TRACE.fresh, depthTest: false, depthWrite: false });
    this.dots = new THREE.InstancedMesh(new THREE.CircleGeometry(1, 10), dotM, TRACE.max);
    this.dots.count = 0;
    this.dots.frustumCulled = false;
    this.dots.renderOrder = 20;
    this.traceGroup.add(this.dots);
    const ringM = new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: 0.55, side: THREE.DoubleSide, depthWrite: false });
    const fillM = new THREE.MeshBasicMaterial({ color: COL.chalk, transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false });
    this.landRing = new THREE.Group();
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.78, 1.0, 40), ringM);
    const fill = new THREE.Mesh(new THREE.CircleGeometry(0.78, 40), fillM);
    for (const o of [fill, ring]) {
      o.rotation.x = -Math.PI / 2;
      o.renderOrder = 19;
      this.landRing.add(o);
    }
    this.landRing.userData = { ringM, fillM };
    this.traceGroup.add(this.landRing);
    this.traceGroup.visible = false;
    this._dotX = new Float32Array(TRACE.max); // the world x of each built dot, in the flight's order
    this._dotN = 0;
    this._ringX = null;
    this.revealX = Infinity; // the after-run tour shows the trace up to here (range_mode.js)
  }

  /**
   * His last flight on the track (SCENE.range.machine.trace {pts: [[d, h]...], land, land_h, end, sig})
   * or null. ``fresh``: the machine is as it was in that flight (its sig is the scene's sig).
   */
  setTrace(trace, fresh) {
    const t = trace && Array.isArray(trace.pts) && trace.pts.length > 1 ? trace : null;
    if (t !== this._trace) {
      this._trace = t;
      this._traceBuilt = "";
    }
    this._traceFresh = Boolean(fresh);
  }

  _drawTrace(inRun) {
    const t = this._trace;
    const span = this.span;
    const show = Boolean(t && span && this.traceShown && !inRun);
    this.traceGroup.visible = show;
    if (!show) return;
    const w = Math.max(4, span[1] - span[0]);
    const op = this._traceFresh ? TRACE.fresh : TRACE.stale;
    this.dots.material.opacity = op;
    this.landRing.userData.ringM.opacity = op * 0.9;
    this.landRing.userData.fillM.opacity = op * 0.55;
    // Rebuild the dots when the zoom steps or the view leaves the built window
    const zoomStep = Math.round(Math.log2(w) * 4);
    const mid = 0.5 * (span[0] + span[1]);
    const built = this._traceWin;
    const key = `${zoomStep}`;
    if (!(this._traceBuilt === key && built && mid > built[0] + 0.5 * w && mid < built[1] - 0.5 * w)) {
      this._traceBuilt = key;
      this._buildTrace(t, span, w);
    }
    this._reveal();
  }

  /** The after-run tour (machine_tour.js) draws the trace up to revealX only (world x). */
  _reveal() {
    const rx = Number.isFinite(this.revealX) ? this.revealX : Infinity;
    const xs = this._dotX;
    let n = this._dotN;
    if (rx !== Infinity) {
      let i = 0;
      while (i < n && xs[i] <= rx) i++;
      n = i;
    }
    this.dots.count = n;
    this.landRing.visible = this._ringX !== null && this._ringX <= rx;
  }

  _buildTrace(t, span, w) {
    const gap = Math.max(0.12, TRACE.gap * w);
    const r = Math.max(0.03, TRACE.dot * w);
    const lo = span[0] - 1.5 * w - this.rigX;
    const hi = span[1] + 1.5 * w - this.rigX;
    this._traceWin = [lo + this.rigX, hi + this.rigX];
    const m4 = new THREE.Matrix4();
    const pts = t.pts;
    let n = 0;
    let carry = 0;
    for (let i = 1; i < pts.length && n < TRACE.max; i++) {
      const [x0, y0] = pts[i - 1];
      const [x1, y1] = pts[i];
      const seg = Math.hypot(x1 - x0, y1 - y0);
      if (seg < 1e-6) continue;
      if (Math.max(x0, x1) < lo || Math.min(x0, x1) > hi) {
        carry = (carry + seg) % gap;
        continue;
      }
      let s0 = gap - carry;
      while (s0 <= seg && n < TRACE.max) {
        const f = s0 / seg;
        const x = x0 + (x1 - x0) * f;
        const y = y0 + (y1 - y0) * f;
        if (x >= lo && x <= hi) {
          m4.makeScale(r, r, 1).setPosition(this.rigX + x, this.rigY + Math.max(0.05, y), 0.95);
          this._dotX[n] = this.rigX + x;
          this.dots.setMatrixAt(n++, m4);
        }
        s0 += gap;
      }
      carry = (seg - (s0 - gap)) % gap;
    }
    this._dotN = n;
    this.dots.instanceMatrix.needsUpdate = true;
    const land = Number(t.land);
    this._ringX = Number.isFinite(land) ? this.rigX + land : null;
    if (this._ringX !== null) {
      const k = Math.max(0.55, TRACE.ring * w);
      this.landRing.position.set(this._ringX, this.rigY + (Number(t.land_h) || 0) + 0.03, 0.2);
      this.landRing.scale.set(k, 1, k);
    }
  }

  setHello(hello) {
    this.hello = hello;
  }

  _make(key, a, mk, ghost) {
    const m = matsFor();
    const spec = this.hello?.pieces?.[key];
    const mkSpec = spec?.mk?.[Math.max(0, Math.min((spec?.mk?.length || 1) - 1, mk))] || null;
    const wk = wreckOf(this.hello, key);
    const obj = wk ? buildWreck(wk.mk?.[Math.max(0, Math.min((wk.mk?.length || 1) - 1, mk))]) : (BUILD[key] || buildKicker)(m, key === "ramp" ? clampTurn(this.hello, key, a) : mkSpec);
    // The bigger steps of a piece are bigger (a Big piece 1.15 times, a Mega one 1.3 times), but not the fan or the ramp
    // (a breakable's blocks have their own size at each step)
    if (mk > 0 && !wk && key !== "fan" && key !== "ramp" && key !== "tramp") obj.scale.setScalar(1 + 0.15 * mk);
    obj.userData.mats = m;
    obj.traverse((o) => {
      if (o.isMesh && !o.userData.ownMat) o.userData.base = o.material.color?.getHex?.();
    });
    if (ghost) {
      obj.traverse((o) => {
        if (o.isMesh) {
          o.material = o.material.clone();
          o.material.transparent = true;
          o.material.opacity = 0.55;
          o.material.depthWrite = false;
          o.castShadow = false;
        }
      });
    }
    return obj;
  }

  _pose(obj, key, x, h, a, mk) {
    obj.position.set(this.rigX + x, this.rigY + (Number(h) || 0), 0);
    const u = obj.userData;
    const deg = turnOf(this.hello, key) ? clampTurn(this.hello, key, a) : 0;
    const r = (deg * Math.PI) / 180;
    if (u.deck) u.deck.rotation.z = r - Math.PI / 2 + 0.0; // the deck faces its arrow
    if (key === "kicker" && u.deck) u.deck.rotation.z = Math.max(-1.2, -(Math.PI / 2 - r) * 0.6);
    if (u.aim) u.aim.rotation.z = r;
    if (u.arm && !this._armLive(obj)) u.arm.rotation.z = r - Math.PI / 2;
    // A post down to the ground for an air piece
    obj.traverse((o) => {
      if (o.userData.post) {
        const s = 1 / (obj.scale.y || 1);
        const len = Math.max(0.05, h * s - 0.3);
        o.scale.y = len;
        o.position.y = -0.3 - len / 2;
      } else if (o.userData.foot) {
        o.position.y = -h / (obj.scale.y || 1) + 0.04;
      } else if (o.userData.leg) {
        const len = Math.max(0.05, h - 0.35);
        o.scale.y = len;
        o.position.y = -0.35 - len / 2;
      }
    });
    if (key === "ramp" && Math.abs((u.rampA ?? deg) - deg) > 0.5) return false; // the ramp's curve needs a new body
    return true;
  }

  _armLive() {
    return false;
  }

  _arrowFor(entry, ghostOk = null) {
    const { key, a, mk } = entry;
    const arr = pushArrow(this.hello, key, a, mk);
    const [cx, cy] = pieceCentre(this.hello, entry);
    const g = entry.arrow;
    g.position.set(this.rigX + cx, this.rigY + cy, 1.0);
    g.rotation.z = Math.atan2(arr.dy, arr.dx);
    setArrow(g, arr.len, ghostOk == null ? COL.chalk : ghostOk ? 0xc6f5d2 : 0xffc2b5);
    if (entry.handle) {
      const r = HANDLE_R[key] ?? 1.6;
      const deg = clampTurn(this.hello, key, a);
      entry.handle.position.set(this.rigX + cx + r * Math.cos((deg * Math.PI) / 180), this.rigY + cy + r * Math.sin((deg * Math.PI) / 180), 1.05);
    }
  }

  /**
   * The pieces on the track. ``pieces``: [{id, key, x, h, a}] (a moved piece at its new place);
   * ``mk``: {key: strength}; ``hidden``: the id of a piece the pointer holds (its ghost shows instead).
   */
  setPieces(pieces, mk, rigX, rigY, hidden = -1) {
    this.rigX = rigX;
    this.rigY = rigY;
    const seen = new Set();
    for (const p of pieces || []) {
      seen.add(p.id);
      const k = Number(mk?.[p.key]) || 0;
      let e = this.placed.get(p.id);
      if (e && (e.key !== p.key || e.mk !== k)) {
        this._drop(e);
        e = null;
      }
      if (!e) {
        e = { id: p.id, key: p.key, x: p.x, h: p.h, a: p.a, mk: k, obj: this._make(p.key, p.a, k, false), arrow: buildArrow(), handle: turnOf(this.hello, p.key) ? buildHandle() : null, spent: false };
        this.group.add(e.obj, e.arrow);
        if (e.handle) this.group.add(e.handle);
        this.placed.set(p.id, e);
      }
      e.x = p.x;
      e.h = p.h;
      e.a = p.a;
      if (!this._pose(e.obj, e.key, e.x, e.h, e.a, e.mk)) {
        this.group.remove(e.obj);
        e.obj = this._make(e.key, e.a, e.mk, false);
        this.group.add(e.obj);
        this._pose(e.obj, e.key, e.x, e.h, e.a, e.mk);
        this._setSpent(e, e.spent);
      }
      this._arrowFor(e);
      const hide = p.id === hidden;
      // A placed breakable is drawn by its real blocks (client/src/wreck_view.js), not twice
      e.obj.visible = !hide && !wreckOf(this.hello, e.key);
      e.arrow.visible = this.showArrows && !hide && hasArrow(this.hello, e.key);
      if (e.handle) e.handle.visible = this.showArrows && !hide && (this.hover === p.id || this.grabbed === p.id);
    }
    for (const [id, e] of this.placed) if (!seen.has(id)) this._drop(e);
  }

  _drop(e) {
    this.group.remove(e.obj, e.arrow);
    if (e.handle) this.group.remove(e.handle);
    e.obj.traverse((o) => {
      if (o.isMesh) {
        o.geometry.dispose();
        o.material.dispose?.();
      }
    });
    this.placed.delete(e.id);
  }

  /** The pieces that acted in this run go dark (SCENE.range.machine.spent). */
  setSpent(ids) {
    const set = new Set(ids || []);
    for (const e of this.placed.values()) {
      const on = set.has(e.id);
      if (on !== e.spent) this._setSpent(e, on);
    }
  }

  _setSpent(e, on) {
    e.spent = on;
    e.obj.traverse((o) => {
      if (o.isMesh && o.userData.base != null) o.material.color.setHex(o.userData.base).multiplyScalar(on ? 0.42 : 1);
    });
  }

  /** The held piece: {key, x, h, a, mk, ok}, or null. */
  setGhost(g) {
    if (!g) {
      if (this.ghost) this.ghost.obj.visible = this.ghost.arrow.visible = false;
      return;
    }
    const key = `${g.key}|${g.mk}|${g.key === "ramp" ? Math.round(clampTurn(this.hello, g.key, g.a)) : 0}`;
    if (!this.ghost || this.ghostKey !== key) {
      if (this.ghost) {
        this.group.remove(this.ghost.obj, this.ghost.arrow);
      }
      this.ghost = { key: g.key, mk: g.mk, obj: this._make(g.key, g.a, g.mk, true), arrow: buildArrow() };
      this.ghostKey = key;
      this.group.add(this.ghost.obj, this.ghost.arrow);
    }
    const e = this.ghost;
    e.x = g.x;
    e.h = g.h;
    e.a = g.a;
    this._pose(e.obj, g.key, g.x, g.h, g.a, g.mk);
    e.obj.visible = true;
    e.arrow.visible = hasArrow(this.hello, g.key);
    const tint = g.ok ? COL.ok : COL.bad;
    e.obj.traverse((o) => {
      if (o.isMesh && o.material.color && !o.userData.ownMat) o.material.color.setHex(tint);
    });
    this._arrowFor(e, g.ok);
  }

  /** The act of now (EXT 0x0110 {id, kind, stage, value, t}), or null. */
  setAct(act) {
    this.act = act && act.id > 0 ? act : null;
  }

  update(dt, inRun) {
    this.t += dt;
    this._drawTrace(inRun);
    const act = this.act;
    for (const e of this.placed.values()) {
      const u = e.obj.userData;
      const live = act && act.id === e.id;
      if (u.rotor) u.rotor.rotation.y += dt * (inRun ? 14 : 5);
      if (u.column) u.column.material.opacity = 0.08 + 0.04 * Math.sin(this.t * 3 + e.x);
      if (u.rolls) {
        const sp = (this._spinT.get(e.id) || 0) + dt * (live ? 22 : 1.2);
        this._spinT.set(e.id, sp);
        u.rolls[0].rotation.z = -sp;
        u.rolls[1].rotation.z = sp;
      }
      if (u.coil) {
        const k = live ? Math.max(0.35, Math.min(1, act.t / 0.12)) : 1;
        u.coil.scale.y = k;
        u.top.position.y = 0.13 + 0.5 * k;
      }
      if (e.key === "kicker" && u.deck) {
        const deg = clampTurn(this.hello, "kicker", e.a);
        const rest = Math.max(-1.2, -(Math.PI / 2 - (deg * Math.PI) / 180) * 0.6);
        u.deck.rotation.z = live ? rest + 0.5 * Math.sin(Math.min(1, act.t / 0.2) * Math.PI) : rest;
      }
      if (u.barrel) u.barrel.position.x = live && act.stage === 2 ? -0.35 * Math.exp(-act.t * 8) : 0;
      if (u.flame) u.flame.material.opacity = live || (act && act.kind === "rocket" && act.id === e.id) ? 0.9 : 0;
      if (u.band) u.band.scale.y = live && act.stage === 1 ? 1.4 : 1;
      if (u.arm) {
        const deg = clampTurn(this.hello, "whirler", e.a);
        u.arm.rotation.z = live ? act.value : (deg * Math.PI) / 180 - Math.PI / 2;
      }
      if (u.plunger) u.plunger.position.y = 1.05 + (live && act.stage === 0 ? -0.3 * Math.abs(Math.sin(act.t * 14)) : 0);
      if (u.plate) {
        // Down fast for the slam, held while he is flat, then back up
        const down = live ? (act.stage === 0 ? Math.min(1, act.t / 0.1) : act.stage === 1 ? 1 : Math.max(0, 1 - (act.t % 1) * 3)) : 0;
        u.plate.position.y = 2.25 - 1.45 * down;
      }
      if (u.jelly) {
        const k = live && act.stage === 0 ? Math.min(1, 0.2 + act.t / 0.9) : 0;
        const at = live ? act.t : 0; // (no act: the jelly rests)
        u.jelly.position.y = 0.52 + 0.08 * k * Math.sin(at * 2 * Math.PI * 6.5) + (live && act.stage === 1 ? 0.15 : 0);
        u.jelly.scale.set(1 + 0.05 * k * Math.sin(at * 41), 1 - 0.15 * k * Math.sin(at * 41), 1);
      }
      if (u.tube) u.tube.material.opacity = live && act.stage >= 1 ? 0.7 : 0.42;
      if (u.bunch) u.bunch.visible = !e.spent;
      if (u.bunch) u.bunch.position.y = 0.06 * Math.sin(this.t * 1.6 + e.x);
    }
    if (this.ghost?.obj.visible) {
      const u = this.ghost.obj.userData;
      if (u.rotor) u.rotor.rotation.y += dt * 5;
    }
  }

  stats() {
    return { placed: this.placed.size, ghost: Boolean(this.ghost?.obj.visible), arrows: this.showArrows };
  }
}
