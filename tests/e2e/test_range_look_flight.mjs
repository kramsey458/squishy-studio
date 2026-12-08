// The dress of the flight pieces in the Range's look (client/src/range_look/flight.js) with no WebGL.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import * as THREE from "../../client/vendor/three/three.module.min.js";
import { FAR_SHAPES } from "../../client/src/range_look/far.js";
import { FLAT_KINDS } from "../../client/src/range_look/flats.js";
import { LookFlight, kickerPlan, mergeParts, viaductPlan } from "../../client/src/range_look/flight.js";
import { COURSES, FLIGHT_TONES, STAGES, lookOfLevel, stageLook } from "../../client/src/range_look/palette.js";

const bounds = (obj) => {
  obj.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(obj);
  for (const v of [box.min, box.max]) for (const k of ["x", "y", "z"]) assert.ok(Number.isFinite(v[k]), `a ${k} bound is not a number`);
  return box;
};

/** A LookFlight with plain materials (the real ones need a canvas). */
function flight() {
  const group = new THREE.Group();
  const lf = new LookFlight({ view: { group, flight: null }, rigs: {}, world: {} });
  const plain = new Map();
  lf._mats = new Proxy({}, { get: (_, name) => plain.get(name) || plain.set(name, new THREE.MeshBasicMaterial({ name })).get(name) });
  return lf;
}

test("each long course has its own painted world, with all that a stage has", () => {
  for (const key of ["viaduct", "field"]) {
    const look = lookOfLevel({ key });
    assert.equal(look, COURSES[key]);
    assert.equal(look.key, key);
    for (const name of Object.keys(STAGES[0])) assert.ok(name in look, `${key} has no ${name}`);
    for (const name of Object.keys(STAGES[0].ground)) assert.ok(look.ground[name], `${key} has no ground ${name}`);
    assert.equal(look.far.length, 3);
    assert.ok(FAR_SHAPES[key], `no far shapes for ${key}`);
    assert.ok(look.kit.trees in FLAT_KINDS);
    assert.ok(look.kit.landmarkAt > 0);
  }
  assert.equal(lookOfLevel({ key: "no such stage" }), stageLook(0));
  assert.equal(lookOfLevel(null), stageLook(0));
});

test("the flight kinds keep their own colours: blue lifts, teal skips", () => {
  for (const name of ["air", "cushion", "sail", "canvas"]) {
    const t = FLIGHT_TONES[name];
    assert.ok(t.shade < 0x1000000 && t.base && t.lit);
  }
  const blue = (hex) => (hex & 255) > (hex >> 16);
  assert.ok(blue(FLIGHT_TONES.air.base) && blue(FLIGHT_TONES.sail.base));
  assert.ok(!blue(FLIGHT_TONES.canvas.base));
});

test("the viaduct's arches stand apart, inside the wall and under its top", () => {
  const p = viaductPlan(16, 24);
  assert.equal(p.openings.length, 9);
  const xs = p.openings.map((o) => o.x).sort((a, b) => a - b);
  for (let i = 1; i < xs.length; i++) assert.ok(xs[i] - xs[i - 1] >= 2 * p.a + 0.9 * p.pier, "two arches are too near");
  for (const o of p.openings) {
    assert.ok(Math.abs(o.x) + p.a < p.end - 0.5, "an arch leaves the wall");
    assert.ok(o.top < (o.x === 0 ? p.top : p.sideTop) - 1.5, "an arch cuts the top of the wall");
  }
  assert.ok(p.sideTop < p.top);
});

test("a kicker's trestle stays under its deck", () => {
  for (const [a, b] of [
    [
      [44, 1.45],
      [51, 0.04],
    ],
    [
      [22, 0.04],
      [29, 1.45],
    ],
  ]) {
    const pos = [0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])];
    const L = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const k = kickerPlan(pos, Math.atan2(b[1] - a[1], b[0] - a[0]), L, 0.035);
    const tallX = a[1] > b[1] ? a[0] : b[0];
    assert.ok(Math.abs(k.tall - tallX) < 1e-9);
    assert.ok(k.tallY < 1.45 - 0.035 && k.tallY > 1.2);
    assert.ok(k.shortY >= 0.02 && k.shortY < 0.1);
    const mid = 0.5 * (a[0] + b[0]);
    assert.ok(k.under(mid) < pos[1] - 0.035);
  }
});

test("mergeParts keeps each vertex", () => {
  const g = mergeParts([new THREE.BoxGeometry(1, 1, 1), new THREE.BoxGeometry(2, 1, 1).translate(5, 0, 0)]);
  assert.equal(g.attributes.position.count, 72);
  assert.equal(g.attributes.normal.count, 72);
  g.computeBoundingBox();
  assert.equal(g.boundingBox.max.x, 6);
});

test("a fan's grate is flush with the lane and a cushion's top is at its physics", () => {
  const lf = flight();
  const fan = lf._fan(6.5);
  const box = bounds(fan);
  assert.ok(box.min.x > -7.2 && box.max.x < 7.2);
  // In the lane (where Boop slides), nothing is higher than a kerb
  let top = -Infinity;
  fan.traverse((o) => {
    const p = o.geometry?.attributes.position;
    if (!p) return;
    for (let i = 0; i < p.count; i++) if (Math.abs(p.getZ(i)) < 0.7) top = Math.max(top, p.getY(i));
  });
  assert.ok(top <= 0.03, `the grate is ${top} m over the lane`);
  assert.ok(fan.children.length <= 4, "one draw for each material");

  const b = bounds(lf._bouncer(5, 0.22));
  assert.ok(Math.abs(b.max.y - 0.22) <= 0.011);
  assert.ok(b.min.x >= -5.11 && b.max.x <= 5.11);
});

test("each Field section of the server's course gets a dress with no bad number", () => {
  const lf = flight();
  // The two templates of server/range_flight.py, as the level gives them
  const src = readFileSync(new URL("../../server/range_flight.py", import.meta.url), "utf8");
  assert.ok(src.includes("FIELD_TEMPLATES"));
  const seg = (kind, a, b, params = {}) => ({
    kind,
    pos: [0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])],
    angle: Math.atan2(b[1] - a[1], b[0] - a[0]),
    length: Math.hypot(b[0] - a[0], b[1] - a[1]),
    r: 0.035,
    params,
  });
  const tpls = [
    {
      pieces: [seg("pad", [20, 0.035], [30, 0.035]), seg("pad", [44, 1.45], [51, 0.04], { ramp: true })],
      objects: [
        { kind: "fan", x: 0, radius: 6.5, height: 32 },
        { kind: "bouncer", x: 65, half_x: 5, top: 0.22 },
      ],
    },
    {
      pieces: [seg("pad", [44, 0.035], [54, 0.035]), seg("pad", [22, 1.45], [29, 0.04], { ramp: true }), seg("plank", [60, 0.07], [62, 0.07], { mat: "wood" })],
      objects: [
        { kind: "fan", x: 2, radius: 6.5, height: 32 },
        { kind: "bouncer", x: 66, half_x: 5, top: 0.22 },
      ],
    },
  ];
  for (const tpl of tpls) {
    const g = lf._section(tpl);
    const box = bounds(g);
    assert.ok(box.min.x > -8 && box.max.x < 80, "a section leaves its 80 m");
    assert.ok(box.max.y < 4, "only a fan's masts are high");
    assert.ok(box.min.y > -0.2);
  }
});

test("the viaduct and the beacon are as large as the flight view's landmarks", () => {
  const lf = flight();
  const v = bounds(lf._viaduct(16, 24));
  assert.ok(v.max.y > 24 && v.max.y < 25.5);
  assert.ok(v.max.x - v.min.x > 100 && v.max.x - v.min.x < 130);
  const b = bounds(lf._beacon(18));
  assert.ok(b.max.y > 17 && b.max.y < 19);
});

test("the look follows the flight view: a dress for each piece, gone with its piece", () => {
  const lf = flight();
  const course = new THREE.Group();
  const fan = new THREE.Group();
  fan.userData = { kind: "fan", radius: 5.5, height: 26, ribbons: [] };
  const housing = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1));
  const ribbon = new THREE.Mesh(new THREE.PlaneGeometry(1, 1));
  fan.userData.ribbons.push({ mesh: ribbon });
  fan.add(housing, ribbon);
  fan.position.set(62, 0, 0);
  const arch = new THREE.Group();
  arch.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1)));
  arch.position.set(120, -0.1, -58);
  course.add(fan, arch);
  const slot = { group: new THREE.Group(), tplIdx: -1, fans: [] };
  const fl = {
    level: {
      landmarks: [{ kind: "viaduct_arch", x: 120, z: -58, width: 16, height: 24 }],
      field_templates: [{ pieces: [], objects: [{ kind: "bouncer", x: 10, half_x: 5, top: 0.22 }] }],
    },
    rigX: 0,
    courseGroup: course,
    _fieldPool: [slot],
  };
  lf.view.flight = fl;
  lf.update();
  assert.equal(lf.stats().course, 2);
  assert.equal(housing.visible, false);
  assert.equal(ribbon.visible, true, "the wind stays");
  assert.equal(arch.children[0].visible, false);
  assert.equal(lf.stats().sections, 0);
  // The flight view fills a slot
  const plain = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1));
  slot.group.add(plain);
  slot.tplIdx = 0;
  slot.group.position.set(40, 0, 0);
  slot.group.visible = true;
  lf.update();
  assert.equal(plain.visible, false);
  assert.equal(lf.stats().sections, 1);
  assert.equal(lf.slots[0].group.position.x, 40);
  // A new stage
  course.remove(fan);
  lf.update();
  assert.equal(lf.stats().course, 1);
  lf.setLevel(null);
  assert.equal(lf.stats().course, 0);
  assert.equal(lf.stats().sections, 0);
});
