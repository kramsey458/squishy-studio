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
 * - Button: a red cap on a gold box; it sinks and glows when pressed.
 * - Weight: an iron block on a hook under a crane arm, with a dotted line to where it lands.
 * - Seesaw: a plank on an A-frame, a cup at its low front end, an iron pad at its high back end.
 * - Conveyor: a rubber belt on legs; its gold slats run while it runs.
 * - Zip line: a wire from a post to a lower or higher post; a trolley rides it.
 *
 * The wires (contraption-1): a red cable sags from each piece's plug (a red ball) to the plug of the
 * piece that it fires. In a run a spark runs along it, and the cable lights gold behind the spark.
 * A wired piece that waits for its spark holds a slow gold pulse on its plug.
 *
 * Before a launch each piece shows its push arrow (what it will do to him), and a piece that turns
 * shows a round handle at the arrow's tip. The held piece is a ghost: green where it may stand, red
 * where it may not. In a run a piece that acted goes dark. Nothing here is text.
 *
 * The trace: his last flight as a row of ink dots, and a ring where he first came down. It is a
 * record of a real run, not a guess: it shows dim when the machine changed since that run.
 */

import * as THREE from "../vendor/three/three.module.min.js";
import { HANDLE_R, canSend, canTake, clampTurn, hasArrow, isAir, pieceCentre, pushArrow, turnOf, wireAt, wirePoint, wreckOf } from "./machine_logic.js";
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

// ---- The contraption pieces (contraption-1) ------------------------------------------------------

// The numbers of the parts (server/machine.py, HELLO.range.machine.parts) for a page with no HELLO yet
const PARTS = Object.freeze({
  button: { top: 0.35, half: 0.55 },
  weight: { hook: 0.3 },
  seesaw: { pivot: 0.9, half: 2.9, rest: -11, up: 38, thick: 0.16 },
  belt: { top: 0.42 },
  zip: { hang: 1.0, end_min: 1.0 },
});
const [LIVE_ON, LIVE_WAIT, LIVE_SWING, LIVE_DROP, LIVE_RIDE] = [1, 2, 3, 4, 5];
const WIRE_COL = Object.freeze({ idle: 0xd8452e, lit: 0xffd166, ok: 0x3f9d62, bad: 0xcf4a2f, held: 0xd8452e });
const WIRE_SEG = 32; // the cable's segments along its length (the lit part shows a whole number of them)
const POP_S = 0.4; // a part that goes off: a gold ring grows and fades in this time
const VIEW_M = 30; // a view wider than this (m) draws the sparks, rings, plugs and cables bigger by its share

function buildButton(m) {
  const g = new THREE.Group();
  add(g, new THREE.BoxGeometry(1.15, 0.16, 1.0), m.gold, 0, 0.08, 0);
  add(g, new THREE.CylinderGeometry(0.4, 0.46, 0.14, 24), m.iron, 0, 0.23, 0);
  const cap = new THREE.Group();
  cap.position.y = 0.3;
  const lens = new THREE.MeshStandardMaterial({ color: COL.red, roughness: 0.35, emissive: 0xff3b1f, emissiveIntensity: 0 });
  const top = add(cap, new THREE.CylinderGeometry(0.36, 0.38, 0.12, 28), lens, 0, 0.05, 0);
  top.userData.ownMat = true;
  g.add(cap);
  g.userData.cap = cap;
  g.userData.lens = lens;
  return g;
}

function buildWeight(m, mk) {
  const g = new THREE.Group();
  const s = Number(mk?.size) || 0.4;
  const hook = PARTS.weight.hook;
  // An upside-down L: a post to one side (the weight falls clear of it), an arm over the hook
  const p = add(g, new THREE.CylinderGeometry(POST_R, POST_R * 1.3, 1, 10), m.iron, -1.0, 0, 0);
  p.userData.post = true;
  const foot = add(g, new THREE.CylinderGeometry(0.32, 0.38, 0.08, 16), m.iron, -1.0, 0, 0);
  foot.userData.foot = true;
  add(g, new THREE.BoxGeometry(0.12, 0.7, 0.12), m.iron, -1.0, 0.0, 0);
  add(g, new THREE.BoxGeometry(1.2, 0.12, 0.12), m.iron, -0.45, 0.35, 0);
  const hookG = new THREE.Group();
  hookG.position.set(0, 0.3, 0);
  add(hookG, new THREE.TorusGeometry(0.12, 0.03, 6, 14, Math.PI * 1.4), m.steel, 0, -0.15, 0);
  g.add(hookG);
  // The block: dark iron with a gold band and a ring on its top
  const body = new THREE.Group();
  body.position.y = -hook - s;
  add(body, new THREE.BoxGeometry(2 * s, 2 * s, Math.min(0.9, 2 * s)), m.iron, 0, 0, 0);
  add(body, new THREE.BoxGeometry(2 * s + 0.02, 0.12, Math.min(0.9, 2 * s) + 0.02), m.gold, 0, 0.25 * s, 0);
  add(body, new THREE.TorusGeometry(0.14, 0.035, 6, 14), m.steel, 0, s + 0.1, 0);
  g.add(body);
  // The drop line (while he builds): where it lands
  const drop = new THREE.Group();
  const dm = new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: 0.45, depthWrite: false });
  for (let i = 0; i < 40; i++) {
    const d = new THREE.Mesh(new THREE.PlaneGeometry(0.05, 0.16), dm);
    d.position.set(0, -i * 0.35, 0.5);
    drop.add(d);
  }
  drop.position.y = -hook - 2 * s - 0.1;
  drop.userData.ownMat = true;
  g.add(drop);
  g.userData.hook = hookG;
  g.userData.body = body;
  g.userData.drop = drop;
  g.userData.size = s;
  return g;
}

function buildSeesaw(m) {
  const g = new THREE.Group();
  const P = PARTS.seesaw;
  // The pivot: a steel A-frame, and the plank on it
  for (const z of [-0.45, 0.45]) {
    const leg = add(g, new THREE.BoxGeometry(0.14, P.pivot + 0.1, 0.14), m.iron, -0.22, P.pivot / 2, z);
    leg.rotation.z = -0.25;
    const leg2 = add(g, new THREE.BoxGeometry(0.14, P.pivot + 0.1, 0.14), m.iron, 0.22, P.pivot / 2, z);
    leg2.rotation.z = 0.25;
  }
  add(g, new THREE.BoxGeometry(1.0, 0.08, 1.1), m.iron, 0, 0.04, 0);
  add(g, new THREE.CylinderGeometry(0.1, 0.1, 1.2, 12).rotateX(Math.PI / 2), m.gold, 0, P.pivot, 0);
  const plank = new THREE.Group();
  plank.position.y = P.pivot;
  plank.rotation.z = (P.rest * Math.PI) / 180;
  add(plank, new THREE.BoxGeometry(2 * P.half, P.thick, 1.0), m.wood, 0, 0, 0);
  for (let i = -4; i <= 4; i++) add(plank, new THREE.BoxGeometry(0.04, 0.02, 0.96), m.woodDark, i * 0.6, P.thick / 2 + 0.005, 0);
  // The cup at the front end (he sits in it)
  const cup = new THREE.Group();
  cup.position.set(P.half - 0.5, P.thick / 2, 0);
  const bowl = add(cup, new THREE.SphereGeometry(0.55, 20, 10, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), m.orange, 0, 0.5, 0);
  bowl.material.side = THREE.DoubleSide;
  add(cup, new THREE.TorusGeometry(0.55, 0.05, 8, 24).rotateX(Math.PI / 2), m.gold, 0, 0.5, 0);
  plank.add(cup);
  // The pad at the back end: drop something heavy here (iron with warning stripes)
  const pad = new THREE.Group();
  pad.position.set(-P.half + 0.55, P.thick / 2 + 0.06, 0);
  add(pad, new THREE.BoxGeometry(1.0, 0.12, 1.0), m.iron, 0, 0, 0);
  for (const x of [-0.3, 0, 0.3]) add(pad, new THREE.BoxGeometry(0.1, 0.02, 0.98), m.gold, x, 0.065, 0).rotation.y = 0.5;
  plank.add(pad);
  g.add(plank);
  g.userData.plank = plank;
  return g;
}

function buildConveyor(m) {
  const g = new THREE.Group();
  const top = PARTS.belt.top;
  const L = 6.0;
  for (const z of [-0.56, 0.56]) add(g, new THREE.BoxGeometry(L, 0.14, 0.08), m.iron, 0, top - 0.1, z);
  for (const x of [-2.6, -0.9, 0.9, 2.6]) for (const z of [-0.5, 0.5]) add(g, new THREE.BoxGeometry(0.1, top - 0.1, 0.1), m.steel, x, (top - 0.1) / 2, z);
  for (const x of [-L / 2 + 0.05, L / 2 - 0.05]) add(g, new THREE.CylinderGeometry(0.17, 0.17, 1.05, 16).rotateX(Math.PI / 2), m.steel, x, top - 0.17, 0);
  add(g, new THREE.BoxGeometry(L - 0.1, 0.08, 1.0), m.rubber, 0, top - 0.04, 0);
  const slats = [];
  for (let i = 0; i < 12; i++) slats.push(add(g, new THREE.BoxGeometry(0.1, 0.02, 0.92), m.gold, 0, top + 0.005, 0));
  g.userData.slats = slats;
  g.userData.beltL = L - 0.3;
  g.userData.beltPhase = 0;
  return g;
}

function buildZipline(m, mk, aDeg) {
  const g = new THREE.Group();
  post(g, m);
  const L = Number(mk?.len) || 12;
  const a = ((Number(aDeg) || 0) * Math.PI) / 180;
  const ex = L * Math.cos(a);
  const ey = L * Math.sin(a);
  add(g, new THREE.CylinderGeometry(0.16, 0.16, 0.3, 14).rotateX(Math.PI / 2), m.gold, 0, 0.12, 0);
  // The wire, and its far post (it stands on the ground under the wire's end)
  const wire = add(g, new THREE.CylinderGeometry(0.025, 0.025, L, 6), m.iron, ex / 2, ey / 2, 0);
  wire.rotation.z = a - Math.PI / 2;
  wire.castShadow = false;
  const far = add(g, new THREE.CylinderGeometry(POST_R, POST_R * 1.3, 1, 10), m.iron, ex, 0, 0);
  far.userData.farPost = ey;
  add(g, new THREE.CylinderGeometry(0.13, 0.13, 0.26, 14).rotateX(Math.PI / 2), m.gold, ex, ey + 0.1, 0);
  // The trolley: it rides the wire, he hangs from its strap
  const trolley = new THREE.Group();
  add(trolley, new THREE.BoxGeometry(0.42, 0.2, 0.26), m.orange, 0, -0.12, 0);
  add(trolley, new THREE.CylinderGeometry(0.08, 0.08, 0.3, 10).rotateX(Math.PI / 2), m.steel, 0, 0, 0);
  add(trolley, new THREE.CylinderGeometry(0.02, 0.02, 0.6, 6), m.rubber, 0, -0.5, 0);
  add(trolley, new THREE.TorusGeometry(0.1, 0.025, 6, 12), m.pink, 0, -0.85, 0);
  g.add(trolley);
  g.userData.trolley = trolley;
  g.userData.zipA = aDeg;
  g.userData.zipL = L;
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

const BUILD = { ...ZONE_BUILD, deck: buildDeck, pump: buildPump, press: buildPress, wobbler: buildWobbler, tube: buildTube, kicker: buildKicker, spring: buildSpring, ramp: buildRamp, fan: buildFan, tramp: buildTramp, balloons: buildBalloons, rocket: buildRocket, cannon: buildCannon, rollers: buildRollers, stretcher: buildStretcher, whirler: buildWhirler, button: buildButton, weight: buildWeight, seesaw: buildSeesaw, conveyor: buildConveyor, zipline: buildZipline };
// The contraption pieces keep their physics' size at each strength (a Big seesaw is not longer)
const NO_SCALE = new Set(["fan", "ramp", "tramp", "button", "weight", "seesaw", "conveyor", "zipline"]);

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
    this.hint = null; // {key, obj}: the gold ghost of the first five (first_five.js): where a piece goes
    this.hintKey = "";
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
    // The contraption (contraption-1): the wires, the sparks on them, and the parts that move
    this.wireGroup = new THREE.Group();
    this.wireGroup.name = "machine-wires";
    this.group.add(this.wireGroup);
    this.wires = new Map(); // "from-to" -> {from, to, a, b, mesh, lit}
    this.heldWire = null; // {mesh} the wire in the hand
    this.sparks = []; // [from, to, f] of the snapshot now
    this.live = {}; // id -> [state, a, b, c] (server/machine.py LIVE_*)
    this.wiredIn = new Set();
    this.sound = null; // the Range's sounds (client/src/range_sound.js): one short sound a link
    this._heard = new Set(); // the sparks and the parts that made their sound in this run
    this._sparkMeshes = [];
    this._sparkM = new THREE.MeshBasicMaterial({ color: 0xfff1b8, transparent: true, opacity: 0.95, depthTest: false });
    this._haloM = new THREE.MeshBasicMaterial({ color: 0xffb03a, transparent: true, opacity: 0.35, depthTest: false, depthWrite: false });
    this._wireM = { idle: new THREE.MeshStandardMaterial({ color: WIRE_COL.idle, roughness: 0.5 }), lit: new THREE.MeshBasicMaterial({ color: WIRE_COL.lit }) };
    this._ringM = new THREE.MeshBasicMaterial({ color: COL.gold, transparent: true, opacity: 0.8, depthTest: false, side: THREE.DoubleSide });
    this.targets = new THREE.Group(); // the plugs that a held wire may go to
    this.group.add(this.targets);
    this._pops = []; // {mesh, t}: the rings of the parts that went off
    this._k = 1; // the sparks, rings and plugs grow with the view's width (a wide view keeps them seen)
    this._wireK = 1; // the cables' thickness, in steps (a new step builds them again)
  }

  // ---- The wires ------------------------------------------------------------------------------------

  _wireGeo(a, b, r = 0.045) {
    const pts = [];
    for (let i = 0; i <= 16; i++) {
      const [x, y] = wireAt(a, b, i / 16);
      pts.push(new THREE.Vector3(this.rigX + x, this.rigY + y, 0.85));
    }
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), WIRE_SEG, r * this._wireK, 6, false);
  }

  /**
   * The wires on the track ([{from, to, a, b}] from machine_logic.wiresOf) and a wire in the hand
   * ({from, end: [x, y], target: {id, ok, cut} | null}) or null.
   */
  setWires(list, held) {
    const seen = new Set();
    this.wiredIn = new Set();
    for (const w of list || []) {
      const k = `${w.from}-${w.to}`;
      seen.add(k);
      this.wiredIn.add(w.to);
      let e = this.wires.get(k);
      const sig = `${w.a.join(",")}|${w.b.join(",")}|${this.rigX}|${this.rigY}|${this._wireK}`;
      if (!e) {
        // The cable, and a gold one over it that grows behind the spark
        e = { ...w, sig: "", mesh: new THREE.Mesh(new THREE.BufferGeometry(), this._wireM.idle), litMesh: new THREE.Mesh(new THREE.BufferGeometry(), this._wireM.lit), lit: 0 };
        e.mesh.renderOrder = 18;
        e.litMesh.renderOrder = 19;
        this.wireGroup.add(e.mesh, e.litMesh);
        this.wires.set(k, e);
      }
      if (e.sig !== sig) {
        e.mesh.geometry.dispose();
        e.mesh.geometry = this._wireGeo(w.a, w.b);
        e.litMesh.geometry.dispose();
        e.litMesh.geometry = this._wireGeo(w.a, w.b, 0.062);
        e.a = w.a;
        e.b = w.b;
        e.sig = sig;
      }
    }
    for (const [k, e] of this.wires) {
      if (seen.has(k)) continue;
      this.wireGroup.remove(e.mesh, e.litMesh);
      e.mesh.geometry.dispose();
      e.litMesh.geometry.dispose();
      this.wires.delete(k);
    }
    // The wire in the hand: from its plug to the pointer
    const from = held ? this.placed.get(held.from) : null;
    if (from && held.end) {
      const a = wirePoint(this.hello, from, from.mk);
      if (!this.heldWire) {
        this.heldWire = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ color: WIRE_COL.held, transparent: true, opacity: 0.9, depthTest: false }));
        this.heldWire.renderOrder = 34;
        this.wireGroup.add(this.heldWire);
      }
      this.heldWire.geometry.dispose();
      this.heldWire.geometry = this._wireGeo(a, held.end);
      this.heldWire.material.color.setHex(held.target ? (held.target.ok ? WIRE_COL.ok : WIRE_COL.bad) : WIRE_COL.held);
      this.heldWire.visible = true;
    } else if (this.heldWire) this.heldWire.visible = false;
    // The pieces that it may go to: a gold ring on each plug (the aimed one green, or red)
    for (const r of this.targets.children) {
      r.geometry.dispose();
      if (r.material !== this._ringM) r.material.dispose();
    }
    this.targets.clear();
    if (from) {
      for (const e of this.placed.values()) {
        if (e.id === from.id || !canTake(this.hello, e.key)) continue;
        const [x, y] = wirePoint(this.hello, e, e.mk);
        const aimed = held.target?.id === e.id;
        const ring = new THREE.Mesh(new THREE.RingGeometry(aimed ? 0.42 : 0.3, aimed ? 0.56 : 0.4, 28), aimed ? new THREE.MeshBasicMaterial({ color: held.target.ok ? WIRE_COL.ok : WIRE_COL.bad, depthTest: false }) : this._ringM);
        ring.position.set(this.rigX + x, this.rigY + y, 1.1);
        ring.scale.setScalar(this._k);
        ring.renderOrder = 35;
        this.targets.add(ring);
      }
    }
  }

  _sfx(kind) {
    this.onSfx?.(kind); // (range_mode.js: a wired piece that fires is a big moment for the Boop cam)
    const s = this.sound;
    const b = s?._bus?.();
    if (!b || !s._gate(`mc_${kind}`, kind === "spark" ? 0.09 : 0.12)) return;
    const t = b.ctx.currentTime;
    if (kind === "spark") {
      // A spark leaves: one bright, short tick
      s._noiseHit(b, t, 3400, 3.0, 0.03, 0.06);
      s._tone(b, t, 1900, 2500, 0.04, 0.035, "sine");
    } else if (kind === "fire") {
      // It reached its piece: a small dry clunk
      s._tone(b, t, 230, 140, 0.07, 0.12, "triangle");
      s._noiseHit(b, t, 950, 1.6, 0.03, 0.06);
    } else if (kind === "swing") {
      // The seesaw: one low wooden thwack
      s._tone(b, t, 120, 62, 0.12, 0.2, "triangle");
      s._noiseHit(b, t, 520, 1.1, 0.05, 0.1);
    } else if (kind === "drop") {
      s._tone(b, t, 300, 520, 0.05, 0.05, "sine");
    }
  }

  /** The plug of a placed piece: a red ball with a dark ring (the start of its wires). */
  _plug() {
    const g = new THREE.Group();
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.15, 0.22, 20), new THREE.MeshBasicMaterial({ color: 0x2b211c, transparent: true, opacity: 0.7, depthTest: false }));
    const dot = new THREE.Mesh(new THREE.CircleGeometry(0.15, 20), new THREE.MeshBasicMaterial({ color: WIRE_COL.idle, depthTest: false }));
    ring.renderOrder = 32;
    dot.renderOrder = 33;
    g.add(ring, dot);
    g.userData.dot = dot;
    return g;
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
    const obj = wk ? buildWreck(wk.mk?.[Math.max(0, Math.min((wk.mk?.length || 1) - 1, mk))]) : (BUILD[key] || buildKicker)(m, key === "ramp" ? clampTurn(this.hello, key, a) : mkSpec, clampTurn(this.hello, key, a));
    // The bigger steps of a piece are bigger (a Big piece 1.15 times, a Mega one 1.3 times), but not the fan or the ramp
    // (a breakable's blocks have their own size at each step)
    if (mk > 0 && !wk && !NO_SCALE.has(key)) obj.scale.setScalar(1 + 0.15 * mk);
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
      } else if (o.userData.farPost != null) {
        // The zip line's far post: from the ground up to the wire's end
        const top = h + o.userData.farPost;
        const len = Math.max(0.05, top - 0.1);
        o.scale.y = len;
        o.position.y = -h + len / 2;
      }
    });
    if (u.drop) {
      // The weight's drop line: down to the ground (it shows only while he builds)
      const fall = Math.max(0, h - PARTS.weight.hook - 2 * (u.size || 0.4) - 0.1);
      u.drop.children.forEach((d, i) => (d.visible = i * 0.35 < fall));
    }
    if (key === "ramp" && Math.abs((u.rampA ?? deg) - deg) > 0.5) return false; // the ramp's curve needs a new body
    if (key === "zipline" && Math.abs((u.zipA ?? deg) - deg) > 0.5) return false; // (its wire too)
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
      // Its plug: while he builds, and on a wired piece in a run (it shows what fires what)
      if (canSend(this.hello, e.key)) {
        if (!e.plug) {
          e.plug = this._plug();
          this.group.add(e.plug);
        }
        const [wx, wy] = wirePoint(this.hello, e, e.mk);
        e.plug.position.set(this.rigX + wx, this.rigY + wy, 1.05);
        e.plug.visible = !hide && (this.showArrows || Boolean(p.to?.length));
        e.plug.scale.setScalar((this.hover === p.id ? 1.3 : 1) * this._k);
      }
    }
    for (const [id, e] of this.placed) if (!seen.has(id)) this._drop(e);
  }

  _drop(e) {
    this.group.remove(e.obj, e.arrow);
    if (e.handle) this.group.remove(e.handle);
    if (e.plug) this.group.remove(e.plug);
    if (e.wait) this.group.remove(e.wait);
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

  /**
   * The gold ghost of the first five (client/src/first_five.js): where his next piece goes. It
   * pulses and takes no pointer. ``g``: {key, x, h, a, mk} or null.
   */
  setHint(g) {
    if (!g) {
      if (this.hint) this.hint.obj.visible = false;
      return;
    }
    const key = `${g.key}|${g.mk || 0}`;
    if (!this.hint || this.hintKey !== key) {
      if (this.hint) this.group.remove(this.hint.obj);
      const obj = this._make(g.key, g.a, g.mk || 0, true);
      obj.traverse((o) => {
        if (o.isMesh && o.material.color && !o.userData.ownMat) o.material.color.setHex(COL.gold);
      });
      this.hint = { key: g.key, obj };
      this.hintKey = key;
      this.group.add(obj);
    }
    this._pose(this.hint.obj, g.key, g.x, g.h || 0, g.a, g.mk || 0);
    this.hint.obj.visible = true;
  }

  /** The act of now (EXT 0x0110 {id, kind, stage, value, t}), or null. */
  setAct(act) {
    this.act = act && act.id > 0 ? act : null;
    // The contraption: the sparks now, and the parts that moved (kept until the next build)
    this.sparks = act?.sparks || [];
    if (act?.live) this.live = act.live;
  }

  update(dt, inRun) {
    this.t += dt;
    this._k = this.span ? Math.max(1, (this.span[1] - this.span[0]) / VIEW_M) : 1;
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
      this._partNow(e, u, dt, inRun);
    }
    this._wiresNow(dt, inRun);
    if (this.ghost?.obj.visible) {
      const u = this.ghost.obj.userData;
      if (u.rotor) u.rotor.rotation.y += dt * 5;
    }
    if (this.hint?.obj.visible) {
      // The hint breathes: a slow pulse of its light (no motion of the view)
      const k = 0.3 + 0.25 * (0.5 + 0.5 * Math.sin(this.t * 4.2));
      this.hint.obj.traverse((o) => {
        if (o.isMesh && o.material.transparent) o.material.opacity = k;
      });
    }
  }

  /**
   * The wide view draws a grown Boop (range_mode.js stepFar). On a part of his machine he must stand on his own
   * bottom: his centre's height over his lowest point when a drawn piece is under that point (within ``reach``
   * m), 0 while an air piece holds him, else null. ``pos``: his ``n`` vertices (x, y, z).
   */
  supportUnder(x, y, pos, n, reach = 1.2) {
    if (!this.group.visible || !this.placed.size) return null;
    // In an air piece (a zip line's trolley, a cannon) his picture grows about his centre: he stays in the piece
    if (this.act && isAir(this.hello, this.act.kind)) return 0;
    if (!pos || !(n > 3)) return null;
    let lo = Infinity;
    let sum = 0;
    for (let i = 0; i < n; i++) {
      const v = pos[3 * i + 1];
      sum += v;
      if (v < lo) lo = v;
    }
    const rb = sum / n - lo;
    if (!(rb > 0.05)) return null;
    this._ray ||= new THREE.Raycaster();
    this._ray.set(new THREE.Vector3(x, y - rb + 0.1, 0), new THREE.Vector3(0, -1, 0));
    this._ray.far = reach + 0.1;
    for (const e of this.placed.values()) {
      if (!e.obj.visible || Math.abs(e.obj.position.x - x) > 12) continue;
      for (const h of this._ray.intersectObject(e.obj, true)) {
        let o = h.object;
        while (o && o !== this.group && o.visible) o = o.parent;
        if (o === this.group) return rb;
      }
    }
    return null;
  }

  /** One piece of the contraption now: from its live state (server/machine.py LIVE_*). */
  _partNow(e, u, dt, inRun) {
    const lv = this.live[e.id] || null;
    const st = lv ? lv[0] : 0;
    const wired = this.wiredIn.has(e.id);
    const went = st === LIVE_ON || st === LIVE_SWING || st === LIVE_DROP || st === LIVE_RIDE || (e.spent && wired);
    if (st && st !== LIVE_WAIT && !this._heard.has(`p${e.id}`)) {
      // It went off now: a ring pops on it, and one short sound
      this._heard.add(`p${e.id}`);
      this._pop(e);
      this._sfx(e.key === "seesaw" ? "swing" : "fire");
    }
    if (u.cap) {
      u.cap.position.y = st === LIVE_ON ? 0.19 : 0.3;
      u.lens.emissiveIntensity = st === LIVE_ON ? 1.1 + 0.3 * Math.sin(this.t * 9) : 0;
    }
    if (e.key === "fan" && wired && !this.showArrows) {
      // A wired fan is still until its spark comes
      const on = st === LIVE_ON;
      if (u.rotor && !on) u.rotor.rotation.y -= dt * (inRun ? 13.5 : 4.5);
      if (u.column) u.column.visible = on;
    } else if (u.column) u.column.visible = true;
    if (u.slats) {
      const sp = Number(this.hello?.pieces?.conveyor?.mk?.[e.mk]?.speed) || 10;
      const run = this.showArrows ? 0.15 : !wired || st === LIVE_ON ? 1 : 0;
      u.beltPhase = (u.beltPhase + dt * sp * run) % u.beltL;
      const n = u.slats.length;
      u.slats.forEach((sl, i) => (sl.position.x = -u.beltL / 2 + ((i * u.beltL) / n + u.beltPhase) % u.beltL));
    }
    if (u.plank) u.plank.rotation.z = st === LIVE_SWING ? lv[1] : (PARTS.seesaw.rest * Math.PI) / 180;
    if (u.body) {
      const s = u.size || 0.4;
      if (st === LIVE_DROP) {
        // It fell: its block in the block world
        u.body.position.set(lv[1] - e.x, lv[2] - e.h, 0);
        u.body.rotation.z = lv[3];
      } else if (!went) {
        u.body.position.set(0, -PARTS.weight.hook - s, 0);
        u.body.rotation.z = 0;
      }
      u.hook.rotation.z = went ? 0.9 : 0;
      u.drop.visible = this.showArrows;
    }
    if (u.trolley) {
      const s = st === LIVE_RIDE ? lv[1] : this.showArrows || !lv ? 0.55 : null;
      if (s != null) {
        const a = ((u.zipA || 0) * Math.PI) / 180;
        u.trolley.position.set(s * Math.cos(a), s * Math.sin(a), 0);
      }
    }
    if (e.plug) e.plug.scale.setScalar((this.hover === e.id ? 1.3 : 1) * this._k);
    // A wired piece that waits for its spark: a slow gold pulse on its plug (fast while it holds him)
    const wait = !this.showArrows && wired && !went && (inRun || st === LIVE_WAIT);
    if (wait && !e.wait) {
      e.wait = new THREE.Mesh(new THREE.RingGeometry(0.34, 0.46, 28), new THREE.MeshBasicMaterial({ color: COL.gold, transparent: true, depthTest: false }));
      e.wait.renderOrder = 34;
      this.group.add(e.wait);
    }
    if (e.wait) {
      e.wait.visible = wait;
      if (wait) {
        const [wx, wy] = wirePoint(this.hello, e, e.mk);
        const fast = st === LIVE_WAIT;
        const k = 0.5 + 0.5 * Math.sin(this.t * (fast ? 9 : 3.2));
        e.wait.position.set(this.rigX + wx, this.rigY + wy, 1.12);
        e.wait.scale.setScalar((1 + (fast ? 0.35 : 0.18) * k) * this._k);
        e.wait.material.opacity = (fast ? 0.55 : 0.3) + 0.4 * k;
      }
    }
  }

  /** A gold ring that grows and fades on a piece that went off. */
  _pop(e) {
    const [wx, wy] = wirePoint(this.hello, e, e.mk);
    let p = this._pops.find((q) => q.t >= POP_S);
    if (!p) {
      p = { mesh: new THREE.Mesh(new THREE.RingGeometry(0.8, 1.0, 36), new THREE.MeshBasicMaterial({ color: WIRE_COL.lit, transparent: true, depthTest: false, depthWrite: false })), t: 0 };
      p.mesh.renderOrder = 36;
      this.wireGroup.add(p.mesh);
      this._pops.push(p);
    }
    p.t = 0;
    p.mesh.position.set(this.rigX + wx, this.rigY + wy, 1.15);
    p.mesh.visible = true;
  }

  /** The sparks on the wires now, the gold behind them, and the rings that pop. */
  _wiresNow(dt, inRun) {
    if (inRun && !this._wasRun) {
      // A new run: every link may sound and pop again
      this._heard.clear();
      for (const w of this.wires.values()) w.lit = 0;
    }
    this._wasRun = inRun;
    const wk = 2 ** (Math.round(Math.log2(this._k) * 2) / 2);
    if (wk !== this._wireK) {
      // The view's width went a step wider or closer: the cables at their new thickness
      this._wireK = wk;
      for (const w of this.wires.values()) {
        w.mesh.geometry.dispose();
        w.mesh.geometry = this._wireGeo(w.a, w.b);
        w.litMesh.geometry.dispose();
        w.litMesh.geometry = this._wireGeo(w.a, w.b, 0.062);
        w.sig = `${w.a.join(",")}|${w.b.join(",")}|${this.rigX}|${this.rigY}|${wk}`;
      }
    }
    if (this.showArrows) {
      // He builds: the parts and the wires are at rest again
      if (this._heard.size || Object.keys(this.live).length) {
        this.live = {};
        this._heard.clear();
      }
      for (const w of this.wires.values()) w.lit = 0;
    }
    const now = new Set();
    let n = 0;
    for (const [from, to, f] of this.sparks) {
      const w = this.wires.get(`${from}-${to}`);
      if (!w) continue;
      const k = `s${from}-${to}`;
      now.add(k);
      if (!this._heard.has(k)) {
        this._heard.add(k);
        this._sfx("spark");
      }
      w.lit = Math.max(w.lit, f);
      const [x, y] = wireAt(w.a, w.b, f);
      let m = this._sparkMeshes[n];
      if (!m) {
        m = new THREE.Group();
        const core = new THREE.Mesh(new THREE.CircleGeometry(0.17, 16), this._sparkM);
        const halo = new THREE.Mesh(new THREE.CircleGeometry(0.42, 20), this._haloM);
        core.renderOrder = 38;
        halo.renderOrder = 37;
        m.add(halo, core);
        this.wireGroup.add(m);
        this._sparkMeshes.push(m);
      }
      m.position.set(this.rigX + x, this.rigY + y, 1.2);
      m.scale.setScalar((1 + 0.25 * Math.sin(this.t * 40 + n)) * this._k);
      m.visible = true;
      n++;
    }
    for (let i = n; i < this._sparkMeshes.length; i++) this._sparkMeshes[i].visible = false;
    for (const [key, w] of this.wires) {
      // A spark that came to its end: the whole cable stays gold for this run
      if (w.lit > 0 && !now.has(`s${key}`) && this._heard.has(`s${key}`)) w.lit = 1;
      const segs = Math.round(Math.min(1, w.lit) * WIRE_SEG);
      w.litMesh.visible = segs > 0;
      w.litMesh.geometry.setDrawRange(0, segs * 6 * 6);
    }
    for (const p of this._pops) {
      if (p.t >= POP_S) continue;
      p.t += dt;
      const k = Math.min(1, p.t / POP_S);
      p.mesh.scale.setScalar((0.35 + 1.1 * k) * this._k);
      p.mesh.material.opacity = 0.9 * (1 - k);
      p.mesh.visible = p.t < POP_S;
    }
  }

  stats() {
    let lit = 0;
    for (const w of this.wires.values()) if (w.lit > 0) lit++;
    return { placed: this.placed.size, ghost: Boolean(this.ghost?.obj.visible), hint: Boolean(this.hint?.obj.visible), arrows: this.showArrows, wires: this.wires.size, lit, sparks: this.sparks.length, live: { ...this.live } };
  }
}
